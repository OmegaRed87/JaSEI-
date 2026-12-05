"""Testes de sei_recape: orçamento de recapeamento por área com índices, ANP e BDI sintéticos."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_recape
import sei_tabelas
from tests.test_ligante import _anp

BDI = {"onerado": {"obra": [0.22], "reduzido": [0.1898]}, "desonerado": {"obra": [0.2563], "reduzido": [0.2253]},
       "edicao": "2026-04", "arquivo": "12 - BDI INFRA/BDI_TCU_MÉDIO_2026_04.xlsx"}
MICRO_GO = "MICRORREVESTIMENTO À FRIO - 1,0cm S/COMP. (BC) (PAV.URB.)"
GOINFRA = {"_bdi": {"onerado": 0.25, "desonerado": 0.25},
           "onerado": {"servico": {
               "44052": [5.0, "REGULARIZAÇÃO DO SUB-LEITO", "m2"], "40315": [5.0, "ESCAVAÇÃO E CARGA JAZIDA", "m3"],
               "44102": [2.5, "TRANSPORTE DE MATERIAL DE JAZIDA", "m3km"], "44150": [25.0, "ESTABILIZAÇÃO", "m3"],
               "44200": [1.25, "IMPRIMAÇÃO", "m2"], "44201": [0.5, "PINTURA DE LIGAÇÃO", "m2"],
               "44204": [500.0, "CBUQ", "m3"], "44301": [2.5, "TRANSPORTE LOCAL DE MASSA ASFÁLTICA", "TKM"],
               "40470": [150.0, "FRESAGEM CONTÍNUA Á FRIO", "m3"], "44010": [2.5, "CARGA DE ENTULHOS", "m3"],
               "44011": [5.0, "TRANSPORTE DE ENTULHOS", "m3km"], "44208": [5.0, "LAMA ASFÁLTICA FINA", "m2"],
               "44211": [7.5, MICRO_GO, "m2"]}},
           "desonerado": {"servico": {"44211": [8.75, MICRO_GO, "m2"]}}}
SICRO = {"_composicao_desonerada": False,
         "onerado": {"composicao": {"4011410": [6.0, "Microrrevestimento a frio 1,5 cm", "m²"]}},
         "desonerado": {"composicao": {"4011410": [6.0, "Microrrevestimento a frio 1,5 cm", "m²"]}}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        raiz = Path(self.tmp.name)
        self._salvo = sei_tabelas.PASTA_UNIDADE, sei_tabelas.INDICE
        sei_tabelas.PASTA_UNIDADE, sei_tabelas.INDICE = raiz / "unidade", raiz / "indice"
        sei_tabelas.INDICE.mkdir()
        (sei_tabelas.INDICE / "GOINFRA_INFRA_2026-08.json").write_text(json.dumps(GOINFRA))
        (sei_tabelas.INDICE / "SICRO_2026-07.json").write_text(json.dumps(SICRO))
        _anp(sei_tabelas.PASTA_UNIDADE, "2026_08")      # CM-30 6,09; CAP 3,83; RC1C-E 3,49; RR-1C 2,69 (R$/kg)
        self.bdi = mock.patch("sei_bdi.bdi_da_unidade", return_value=BDI)
        self.bdi.start()

    def tearDown(self):
        self.bdi.stop()
        sei_tabelas.PASTA_UNIDADE, sei_tabelas.INDICE = self._salvo
        self.tmp.cleanup()

    def item(self, r, codigo):
        return next(i for i in r["itens"] if i["codigo"] == codigo)


class TestQuantidadesEUnidades(Base):
    def test_fresagem_recape_unidades_conferidas(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        fres = self.item(r, "40470")
        self.assertEqual((fres["unidade"], fres["quantidade"]), ("m3", 30))           # 1000 m² × 3 cm
        self.assertEqual(self.item(r, "44011")["quantidade"], 600)                      # 30 m³ × 20 km
        self.assertEqual(self.item(r, "44204")["quantidade"], 30)                       # m³, não t
        cap = next(i for i in r["itens"] if i["tabela"] == "ANP" and "50/70" in i["descricao"])
        self.assertEqual((cap["unidade"], cap["quantidade"]), ("kg", 4320))             # 30 m³ × 2,4 × 6 % em kg
        self.assertEqual(cap["custo"], 3.83)
        self.assertEqual(cap["bdi"], 0.1898)                                            # reduzido
        self.assertEqual(cap["preco"], 4.56)                                            # 3,83 × 1,1898
        self.assertEqual(cap["total"], 19699.2)                                         # ~R$ 19,7 mil, não R$ 4
        rr = next(i for i in r["itens"] if i["tabela"] == "ANP" and "RR" in i["descricao"])
        self.assertEqual(rr["quantidade"], 500)
        self.assertEqual(self.item(r, "44301")["quantidade"], 1800)                     # 72 t × 25 km

    def test_goinfra_tira_bdi_da_tabela_e_poe_o_da_unidade(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        cbuq = self.item(r, "44204")
        self.assertEqual(cbuq["custo"], 400.0)                                          # 500 / 1,25
        self.assertEqual(cbuq["bdi"], 0.22)
        self.assertEqual(cbuq["preco"], 488.0)
        self.assertEqual(cbuq["total"], 14640.0)
        self.assertIn("GOINFRA_INFRA_2026-08", cbuq["origem"])

    def test_reconstrucao_empolamento_so_no_transporte(self):
        r = sei_recape.orcar(100, "reconstrucao", "2026-08", "onerado")
        self.assertEqual(self.item(r, "40315")["quantidade"], 35)                       # 100 × 0,35
        self.assertEqual(self.item(r, "44150")["quantidade"], 35)                       # compactado, sem empolamento
        self.assertEqual(self.item(r, "44102")["quantidade"], 1312.5)                   # 35 × 1,25 × 30 km
        self.assertEqual(self.item(r, "44204")["quantidade"], 5)
        cm30 = next(i for i in r["itens"] if i["tabela"] == "ANP" and "CM-30" in i["descricao"])
        self.assertEqual((cm30["quantidade"], cm30["custo"]), (120, 6.09))
        cap = next(i for i in r["itens"] if i["tabela"] == "ANP" and "50/70" in i["descricao"])
        self.assertEqual(cap["quantidade"], 720)                                        # 5 m³ × 2,4 × 6 % = 0,72 t

    def test_micro_e_lama(self):
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado")
        self.assertEqual(self.item(r, "4011410")["custo"], 6.0)                         # SICRO sem BDI
        self.assertIn("SICRO_2026-07", self.item(r, "4011410")["origem"])
        rc = next(i for i in r["itens"] if i["tabela"] == "ANP")
        self.assertEqual((rc["quantidade"], rc["custo"]), (2360, 3.49))
        r = sei_recape.orcar(1000, "lama", "2026-08", "onerado")
        rl = next(i for i in r["itens"] if i["tabela"] == "ANP")
        self.assertEqual(rl["quantidade"], 600)
        self.assertIsNone(rl["preco"])                                    # RL-1C fora da planilha sintética
        self.assertTrue(any("RL-1C" in a for a in r["alertas"]))

    def test_premissa_alteravel_e_listada(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado", fresagem_cm=5, dt_entulho_km=10)
        self.assertEqual(self.item(r, "40470")["quantidade"], 50)
        self.assertEqual(self.item(r, "44011")["quantidade"], 500)
        nomes = {p["nome"]: p for p in r["premissas"]}
        self.assertEqual(nomes["fresagem_cm"]["valor"], 5)
        self.assertIn("informado", nomes["fresagem_cm"]["origem"])
        self.assertIn("Orçamento Recapeamento 2025 - GOINFRA.xlsx", nomes["dt_massa_km"]["origem"])
        with self.assertRaises(TypeError):
            sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado", fresagen_cm=5)

    def test_totais(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        self.assertAlmostEqual(r["total"], sum(i["total"] for i in r["itens"]), places=2)
        self.assertEqual(r["por_m2"], round(r["total"] / 1000, 2))


class TestFaltas(Base):
    def test_codigo_ausente_fica_sem_preco(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "desonerado")
        cbuq = self.item(r, "44204")
        self.assertIsNone(cbuq["preco"])
        self.assertIsNone(cbuq["total"])
        self.assertTrue(any("44204" in a for a in r["alertas"]))

    def test_micro_desonerado_cai_na_goinfra(self):
        r = sei_recape.orcar(1000, "micro", "2026-08", "desonerado")    # SICRO não publica desonerada
        self.assertFalse(any(i["codigo"] == "4011410" for i in r["itens"]))
        go = self.item(r, "44211")
        self.assertEqual(go["custo"], 7.0)                               # 8,75 / 1,25
        self.assertIsNotNone(go["preco"])
        self.assertTrue(any("4011410" in a and "44211" in a for a in r["alertas"]))

    def test_sem_bdi_da_unidade_avisa(self):
        with mock.patch("sei_bdi.bdi_da_unidade", return_value=None):
            r = sei_recape.orcar(1000, "lama", "2026-08", "onerado")
        self.assertIsNone(self.item(r, "44208")["preco"])
        self.assertTrue(any("BDI" in a for a in r["alertas"]))
        with mock.patch("sei_bdi.bdi_da_unidade", return_value=None):
            r = sei_recape.orcar(1000, "lama", "2026-08", "onerado", bdi=0.22, bdi_reduzido=0.1898)
        self.assertEqual(self.item(r, "44208")["preco"], 4.88)                          # 5/1,25 × 1,22

    def test_indice_mais_novo_ate_a_data_base(self):
        r = sei_recape.orcar(1000, "lama", "2026-10", "onerado")
        self.assertEqual(self.item(r, "44208")["custo"], 4.0)
        self.assertTrue(any("08/2026" in a for a in r["alertas"]))
        r = sei_recape.orcar(1000, "lama", "2026-05", "onerado")
        self.assertIsNone(self.item(r, "44208")["preco"])

    def test_unidade_diferente_no_indice_nao_precifica(self):
        g = json.loads(json.dumps(GOINFRA))
        g["onerado"]["servico"]["44204"][2] = "t"
        (sei_tabelas.INDICE / "GOINFRA_INFRA_2026-08.json").write_text(json.dumps(g))
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        self.assertIsNone(self.item(r, "44204")["preco"])
        self.assertTrue(any("unidade" in a for a in r["alertas"]))

    def test_frete_do_ligante_opcional(self):
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado", dt_ligante_km=448, indice_pav=548.765)
        fr = next(i for i in r["itens"] if i["tabela"] == "DNIT" and i["unidade"] == "t")
        self.assertEqual(fr["quantidade"], 2.36)
        self.assertAlmostEqual(fr["custo"], 284.87, places=2)
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado", dt_ligante_km=448)
        fr = next(i for i in r["itens"] if i["tabela"] == "DNIT" and i["unidade"] == "t")
        self.assertIsNone(fr["preco"])

    def test_solucao_invalida(self):
        with self.assertRaises(ValueError):
            sei_recape.orcar(1000, "tapa_buraco", "2026-08", "onerado")


class TestSaidas(Base):
    def test_alerta_so_das_tabelas_usadas(self):
        r = sei_recape.orcar(1000, "lama", "2026-08", "onerado")
        self.assertFalse(any("SICRO" in a for a in r["alertas"]))

    def test_planilha_com_formulas(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        destino = Path(self.tmp.name) / "recape.xlsx"
        sei_recape.planilha(r, destino)
        wb = openpyxl.load_workbook(destino)
        ws = wb["Orçamento"]
        formulas = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)
                    and c.value.startswith("=")]
        self.assertTrue(any("ROUND" in f for f in formulas))
        self.assertTrue(any(f.startswith("=SUM(") for f in formulas))
        self.assertIn("Premissas", wb.sheetnames)

    def test_texto_simples(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        t = sei_recape.texto(r)
        self.assertIn("por m²", t)
        self.assertIn("1.000 m²", t)
        self.assertNotIn("None", t)


if __name__ == "__main__":
    unittest.main()


class TestRodada1(Base):
    """Um teste por achado da revisão 1 (I1–I5, M0–M3, M5, M6) e pela regra de fonte do microrrevestimento."""

    def test_I1_regime_sem_bdi_na_edicao_nao_quebra(self):
        vazio = dict(BDI, desonerado={"obra": [], "reduzido": []}, _alertas=["12 - BDI INFRA/x.xlsx: #REF! em D19"])
        with mock.patch("sei_bdi.bdi_da_unidade", return_value=vazio):
            r = sei_recape.orcar(1000, "lama", "2026-08", "desonerado")
            self.assertIsNone(self.item(r, "44208")["preco"])
            self.assertTrue(any("BDI" in a and "desonerado" in a for a in r["alertas"]))
            self.assertTrue(any("#REF!" in a for a in r["alertas"]))     # _alertas do sei_bdi repassados

    def test_I1_bdi_informado_nao_consulta_a_pasta(self):
        with mock.patch("sei_bdi.bdi_da_unidade") as consulta:
            r = sei_recape.orcar(1000, "lama", "2026-08", "onerado", bdi=0.22, bdi_reduzido=0.1898)
        consulta.assert_not_called()
        self.assertEqual(self.item(r, "44208")["preco"], 4.88)

    def test_I2_goinfra_sem_bdi_embutido_nao_precifica(self):
        g = json.loads(json.dumps(GOINFRA))
        del g["_bdi"]
        (sei_tabelas.INDICE / "GOINFRA_INFRA_2026-08.json").write_text(json.dumps(g))
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        self.assertIsNone(self.item(r, "44204")["preco"])
        self.assertTrue(any("BDI embutido" in a for a in r["alertas"]))

    def test_I3_sem_frete_avisa(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        self.assertTrue(any("sem frete" in a for a in r["alertas"]))
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado", dt_ligante_km=448, indice_pav=548.765)
        self.assertFalse(any("sem frete" in a for a in r["alertas"]))

    def test_I4_micro_avisa_transporte_da_brita(self):
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado")
        self.assertTrue(any("transporte da brita" in a for a in r["alertas"]))

    def test_I5_texto_e_planilha_sem_nome_interno(self):
        r = sei_recape.orcar(1000, "reconstrucao", "2026-08", "onerado")
        t = sei_recape.texto(r)
        for interno in ("dt_", "_km", "taxa_", "ligante_imprimacao", "bdi_reduzido", "cbuq_"):
            self.assertNotIn(interno, t)
        self.assertIn("Distância até a jazida", t)
        destino = Path(self.tmp.name) / "r.xlsx"
        sei_recape.planilha(r, destino)
        rotulos = [c.value for c in openpyxl.load_workbook(destino)["Premissas"]["A"]]
        self.assertIn("Distância até a jazida", rotulos)
        self.assertFalse(any("_" in str(v) for v in rotulos))

    def test_M0_M3_reconstrucao_avisa_o_que_confirmar(self):
        a = sei_recape.orcar(1000, "reconstrucao", "2026-08", "onerado")["alertas"]
        self.assertTrue(any("escavação" in x and "a confirmar" in x for x in a))
        self.assertTrue(any("pintura de ligação" in x.lower() and "a confirmar" in x for x in a))

    def test_M1_carga_do_fresado_inclusa_na_fresagem(self):
        r = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")
        self.assertFalse(any(i["codigo"] == "44010" for i in r["itens"]))
        self.assertIn("40470", self.item(r, "40470")["memoria"])
        self.assertIn("caminhão", self.item(r, "40470")["memoria"])

    def test_M2_transporte_do_fresado_a_confirmar(self):
        a = sei_recape.orcar(1000, "fresagem_recape", "2026-08", "onerado")["alertas"]
        self.assertTrue(any("fresado" in x and "a confirmar" in x for x in a))

    def test_M5_area_invalida(self):
        for area in (0, -10):
            with self.assertRaises(ValueError):
                sei_recape.orcar(area, "lama", "2026-08", "onerado")

    def test_M6_texto_da_reconstrucao_diz_o_que_ficou_fora(self):
        t = sei_recape.texto(sei_recape.orcar(1000, "reconstrucao", "2026-08", "onerado"))
        self.assertIn("remoção do pavimento antigo", t)
        self.assertIn("bota-fora", t)

    def test_micro_fonte_sicro_por_padrao_e_goinfra_por_premissa(self):
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado")
        self.assertEqual(r["itens"][0]["codigo"], "4011410")
        self.assertTrue(any("art. 15, inciso I e § 1º" in p["origem"]
                            and "quando não há recursos da União" in p["origem"] for p in r["premissas"]))
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado", tabela_micro="GOINFRA")
        go = self.item(r, "44211")
        self.assertEqual(go["custo"], 6.0)
        rc = next(i for i in r["itens"] if i["tabela"] == "ANP")
        self.assertEqual(rc["quantidade"], 1400)                         # 1,4 kg/m² do modelo para a 44211
        self.assertTrue(any("1,0 cm" in a for a in r["alertas"]))         # espessura diferente da SICRO
        self.assertIn("1,0 cm", sei_recape.texto(r))

    def test_micro_goinfra_com_descricao_de_outro_servico_nao_precifica(self):
        g = json.loads(json.dumps(GOINFRA))
        g["onerado"]["servico"]["44211"][1] = "LAMA ASFÁLTICA GROSSA"
        (sei_tabelas.INDICE / "GOINFRA_INFRA_2026-08.json").write_text(json.dumps(g))
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado", tabela_micro="GOINFRA")
        self.assertEqual(r["itens"][0]["codigo"], "4011410")             # cai na SICRO, avisando
        self.assertTrue(any("44211" in a and "não é de microrrevestimento" in a for a in r["alertas"]))
        s = json.loads(json.dumps(SICRO))
        s["onerado"]["composicao"] = {}
        (sei_tabelas.INDICE / "SICRO_2026-07.json").write_text(json.dumps(s))
        r = sei_recape.orcar(1000, "micro", "2026-08", "onerado", tabela_micro="GOINFRA")  # sem queda possível
        self.assertIsNone(self.item(r, "44211")["preco"])
        self.assertTrue(any("não é de microrrevestimento" in a for a in r["alertas"]))
