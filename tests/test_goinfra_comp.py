import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_goinfra_comp as g
import sei_tabelas

REAL = Path("/tmp/claude-1000/-home-gustavo/8176f1ba-b97d-4d2c-8592-ce058aeeec95/scratchpad/tab-goinfra")


def _civil(caminho):
    """Dois serviços civis sintéticos: 20100 (só mão de obra, código numérico) e 180305 (B + C, insumo '0004')."""
    ws = openpyxl.Workbook().active
    ws.title = "Relatório"
    base = "Tabela de preços: 337 - OBRAS CIVIS - ABRIL/2026 - SEM DESONERAÇÃO"
    ws.append([base] + [None] * 15 + ["Data base: 01/04/2026"])
    ws.append(["Serviço: 20100 - DEMOLIÇÃO MANUAL"] + [None] * 15 + ["Unidade: m2    "])
    ws.append(["Código Auxiliar", None, None, "(B) Mãos-de-obra", None, None, "Eq. Salarial", None, "Sal/Hora",
        None, None,
               "Encargos(%)", None, None, "Consumo", None, None, None, None, "Custo Horário"])
    ws.append([4, None, None, "PEDREIRO", None, None, 11.56, None, 29.14, None, None, 152.14, None, None, 0.0225,
               None, None, None, None, 0.65])
    ws.append(["(B) Total: "] + [None] * 15 + [0.65])
    ws.append(["Custo direto total (A) + (B) + (C) + (D) + (E)"] + [None] * 15 + [0.65])
    ws.append(["BDI: 0,00%"] + [None] * 15 + [0])
    ws.append(["Preço unitário total"] + [None] * 15 + [0.65])
    ws.append([base] + [None] * 15 + ["Data base: 01/04/2026"])
    ws.append(["Serviço: 180305 - PORTÃO"] + [None] * 15 + ["Unidade: m2    "])
    ws.append(["Código Auxiliar", None, None, "(B) Mãos-de-obra", None, None, "Eq. Salarial", None, "Sal/Hora",
        None, None,
               "Encargos(%)", None, None, "Consumo", None, None, None, None, "Custo Horário"])
    ws.append(["0004 ", None, None, "PEDREIRO", None, None, 11.56, None, 29.14, None, None, 152.14, None, None, 1.2,
               None, None, None, None, 34.97])
    ws.append(["(B) Total: "] + [None] * 15 + [34.97])
    ws.append(["Código Auxiliar", None, None, "(C) Materiais", None, None, None, None, None, "Unidade", None, None,
               "Valor unitário", None, None, "Consumo", None, None, None, None, "Valor total"])
    ws.append(["0104 ", None, None, "AREIA", None, None, None, None, None, "m3    ", None, None, 100.0, None, None, 0.5,
               None, None, None, None, 50.0])
    ws.append(["2672 ", None, None, "TELA", None, None, None, None, None, "m2    ", None, None, "#REF!", None, None, 1,
               None, None, None, None, 36.43])
    ws.append(["(C) Total: "] + [None] * 15 + [86.43])
    ws.append(["Custo direto total (A) + (B) + (C) + (D) + (E)"] + [None] * 15 + [121.4])
    ws.append(["BDI: 0,00%"] + [None] * 15 + [0])
    ws.append(["Preço unitário total"] + [None] * 15 + [121.4])
    ws.parent.save(caminho)


def _infra(caminho):
    """Um serviço infra com (A), (B), (D), (E), (F) e (G): produção 2."""
    ws = openpyxl.Workbook().active
    ws.title = "Relatório"
    ws.append(["Tabela de preços: 276 - OUT/24 - SEM DESONERAÇÃO"] + [None] * 25 + ["Data base: 01/10/2024"])
    ws.append(["Serviço: 41871   BOCA DE BDTC D=0,80M"] + [None] * 25 + ["Unidade: un    "])
    ws.append(["(A)Equipamento", None, None, None, None, None, None, None, "Código Auxiliar", None, "Ut. Pr", None,
        None,
               None, "Ut. Impr", None, None, None, "Vl. Hr. Prod", None, None, None, None, None, "Vl. Hr. Imp", None,
               None, None, None, None, None, "Consumo", None, None, None, None, "Custo Horário"])
    ws.append(["CARREGADEIRA", None, None, None, None, None, None, None, "30007 ", None, 1, None, None, None, 0.5, None,
               None, None, 100.0, None, None, None, None, None, 40.0, None, None, None, None, None, None, 2, None, None,
               None, None, 220.0])
    ws.append(["(A)Total:"] + [None] * 32 + [220.0])
    ws.append(["(B)Mão-de-Obra", None, None, None, None, None, None, None, "Código Auxiliar", None, "Eq. Salarial",
        None,
               None, None, None, None, "Sal/Hora", None, None, None, None, None, "Encargos(%)", None, None, None, None,
               None, None, "Consumo", None, None, None, None, None, None, "Custo Horário"])
    ws.append(["SERVENTE", None, None, None, None, None, None, None, "20031 ", None, 6.87, None, None, None, None, None,
               21.73, None, None, None, None, None, 216.44, None, None, None, None, None, None, 4, None, None, None,
               None, None, None, 86.92])
    ws.append(["(B)Total:"] + [None] * 32 + [86.92])
    ws.append(["(D) Produção da Equipe"] + [None] * 25 + [2])
    ws.append(["(E) Custo Unitário da Execução [(A) + (B) + (C)] / (D)"] + [None] * 25 + [153.46])
    ws.append(["(G)Serviços", *[None] * 10, "Código Auxiliar", None, None,
               None, "Unid.", None, None, None, "Custo Unitário", None, None, None, None, None, None, None, "Consumo",
               None, None, None, None, None, None, None, None, "Custo Unitário"])
    ws.append(["ARGAMASSA 1:4", None, None, None, None, None, None, None, None, None, None, "47018 ", None, None, None,
               "m3    ", None, None, None, 410.43, None, None, None, None, None, None, None, 0.09, None, None,
               None, None,
               None, None, None, None, 36.93])
    ws.append(["(G)Total:"] + [None] * 32 + [36.93])
    ws.append(["Custo Direto Total (E) + (F) + (G) + (H):"] + [None] * 32 + [190.39])
    ws.append(["BDI: 27,21%"] + [None] * 32 + [51.8])
    ws.append(["Preço unitário total: "] + [None] * 32 + [242.19])
    ws.parent.save(caminho)


class TestGoinfraComp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        p = mock.patch.object(sei_tabelas, "ANALITICO", self.dir / "analitico")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_civil(self):
        _civil(self.dir / "c.xlsx")
        g.indexar(self.dir / "c.xlsx", "civil", "2026-04", "onerado")
        c = g.abrir("civil", "2026-04", "20100")
        self.assertEqual(c["codigo"], "020100")
        self.assertEqual((c["total"], c["oficial"], c["alertas"]), (0.65, 0.65, []))
        self.assertEqual(c["itens"][0]["codigo"], "0004")          # zero à esquerda do insumo restaurado
        self.assertEqual(c["bdi"], 0.0)
        self.assertNotIn("producao", c)
        self.assertIsNone(g.abrir("civil", "2026-04", "999999"))
        self.assertIsNone(g.abrir("civil", "2026-04", "20100", "desonerado"))

    def test_civil_erro_da_planilha_vira_alerta(self):
        _civil(self.dir / "c.xlsx")
        g.indexar(self.dir / "c.xlsx", "civil", "2026-04", "onerado")
        c = g.abrir("civil", "2026-04", "180305")
        self.assertIn("#REF!", " ".join(c["alertas"]))
        self.assertIsNone(c["itens"][-1]["preco"])
        self.assertEqual([i["secao"] for i in c["itens"]], ["B", "C", "C"])
        self.assertEqual(c["unidade"], "m2")
        self.assertIn("linha", c["origem"])

    def test_infra_producao_e_servico_auxiliar(self):
        _infra(self.dir / "i.xlsx")
        g.indexar(self.dir / "i.xlsx", "infra", "2024-10", "onerado")
        c = g.abrir("infra", "2024-10", "41871")
        self.assertEqual((c["producao"], c["bdi"], c["preco"], c["oficial"]), (2.0, 0.2721, 242.19, 190.39))
        eq, mo, aux = c["itens"]
        self.assertEqual((eq["preco"], eq["coeficiente"], eq["parcial"]), (120.0, 1.0, 110.0))   # 1×100 + 0,5×40
        self.assertEqual((mo["coeficiente"], mo["parcial"]), (2.0, 43.46))
        self.assertEqual((aux["tipo"], aux["secao"], aux["parcial"]), ("C", "G", 36.93))
        self.assertEqual(c["total"], 190.39)
        self.assertEqual(c["alertas"], [])

    def test_soma_diferente_gera_alerta(self):
        _infra(self.dir / "i.xlsx")
        g.indexar(self.dir / "i.xlsx", "infra", "2024-10", "onerado")
        arq = g._arq("infra", "2024-10")
        d = g._carregar("infra", "2024-10")
        d["onerado"]["41871"]["cd"] = 500.0
        arq.write_text(__import__("json").dumps(d), encoding="utf-8")
        self.assertTrue(any("difere" in a for a in g.abrir("infra", "2024-10", "41871")["alertas"]))

    def test_regimes_no_mesmo_arquivo(self):
        _civil(self.dir / "c.xlsx")
        g.indexar(self.dir / "c.xlsx", "civil", "2026-04", "onerado")
        g.indexar(self.dir / "c.xlsx", "civil", "2026-04", "desonerado")
        self.assertIsNotNone(g.abrir("civil", "2026-04", "20100", "desonerado"))
        self.assertIsNotNone(g.abrir("civil", "2026-04", "20100", "onerado"))

    def test_garantir_localiza_converte_sem_tocar_na_unidade(self):
        unid = self.dir / "unidade"
        ed = unid / "3-GOINFRA_CIVIL" / "GO_CIV_2026_04"
        (ed / "ONERADA" / "PDF").mkdir(parents=True)
        (ed / "DESONERADA" / "PDF").mkdir(parents=True)
        (ed / "ONERADA" / "PDF" / "GOINFRA_CIVIL_2026_04_ONE_COM.xls").write_bytes(b"x")
        (ed / "DESONERADA" / "PDF" / "GOINFRA_CIVIL_2026_04_DES_COM.pdf").write_bytes(b"x")

        def converter(xls):
            _civil(Path(xls).with_suffix(".xlsx"))
            return Path(xls).with_suffix(".xlsx")

        with mock.patch.object(sei_tabelas, "PASTA_UNIDADE", unid), \
                mock.patch.object(sei_tabelas, "converter_xlsx", converter), \
                mock.patch.object(g, "LOCK", self.dir / "trava.lock"):
            idx, mot = g.garantir("civil", "2026-04", "onerado")
            self.assertIn("020100", idx)
            self.assertEqual(mot, "")
            self.assertEqual(sorted(p.name for p in ed.rglob("*.xlsx")), [])      # nada gravado na unidade
            idx, mot = g.garantir("civil", "2026-04", "desonerado")
            self.assertIsNone(idx)
            self.assertIn("PDF", mot)
            self.assertIn("não está", g.garantir("civil", "2025-02", "onerado")[1])
            self.assertIsNone(g.garantir("infra", "2026-04", "onerado")[0])

    def test_garantir_data_base_diferente_do_mes_nao_grava(self):
        unid = self.dir / "unidade"
        pasta = unid / "3-GOINFRA_CIVIL" / "GO_CIV_2026_05" / "ONERADA"
        pasta.mkdir(parents=True)
        (pasta / "GOINFRA_CIVIL_2026_05_ONE_COM.xls").write_bytes(b"x")

        def converter(xls):                                     # o relatório é de abril (data-base 01/04/2026)
            _civil(Path(xls).with_suffix(".xlsx"))
            return Path(xls).with_suffix(".xlsx")

        with mock.patch.object(sei_tabelas, "PASTA_UNIDADE", unid), \
                mock.patch.object(sei_tabelas, "converter_xlsx", converter), \
                mock.patch.object(g, "LOCK", self.dir / "trava.lock"):
            idx, mot = g.garantir("civil", "2026-05", "onerado")
        self.assertIsNone(idx)
        self.assertIn("04/2026", mot)
        self.assertFalse(g._arq("civil", "2026-05").exists())

    def test_relatorio_sem_servico_nao_grava(self):
        ws = openpyxl.Workbook().active
        ws.title = "Relatório"
        ws.append(["outro leiaute"])
        ws.parent.save(self.dir / "v.xlsx")
        with self.assertRaisesRegex(ValueError, "formato conhecido"):
            g.indexar(self.dir / "v.xlsx", "civil", "2026-04", "onerado")
        self.assertFalse(g._arq("civil", "2026-04").exists())

    def test_localizar_escolhe_regime_e_prefere_fora_de_originais(self):
        unid = self.dir / "unidade"
        ed = unid / "3-GOINFRA_CIVIL" / "GO_CIV_2023_05"
        nomes = ["ONERADA/GOINFRA_CIVIL_2023_05_ONE_CP.xls", "ONERADA/Originais/Composições - T1.xls",
                 "ONERADA/GOINFRA_CIVIL_2023_05_ONE_SER.xls", "DESONERADA/GOINFRA_CIVIL_2023_05_DES_CP.xls",
                 "DESONERADA/Originais/Composições - T2.xls"]
        for n in nomes:
            (ed / n).parent.mkdir(parents=True, exist_ok=True)
            (ed / n).write_bytes(b"x")
        with mock.patch.object(sei_tabelas, "PASTA_UNIDADE", unid):
            self.assertEqual(g._localizar("civil", "2023-05", "onerado")[0].name, "GOINFRA_CIVIL_2023_05_ONE_CP.xls")
            self.assertEqual(g._localizar("civil", "2023-05", "desonerado")[0].name,
                             "GOINFRA_CIVIL_2023_05_DES_CP.xls")
            (ed / nomes[0]).unlink()
            self.assertEqual(g._localizar("civil", "2023-05", "onerado")[0].name, "Composições - T1.xls")

    def test_texto_civil_e_infra(self):
        _civil(self.dir / "c.xlsx")
        _infra(self.dir / "i.xlsx")
        g.indexar(self.dir / "c.xlsx", "civil", "2026-04", "onerado")
        g.indexar(self.dir / "i.xlsx", "infra", "2024-10", "onerado")
        tc = g.texto(g.abrir("civil", "2026-04", "20100"))
        self.assertIn("020100", tc)
        self.assertIn("PEDREIRO", tc)
        ti = g.texto(g.abrir("infra", "2024-10", "41871"))
        self.assertIn("ARGAMASSA", ti)
        self.assertIn("produção da equipe: 2", ti)
        self.assertIn("242,19", ti)

    def test_infra_sem_bdi_nem_preco_gera_alerta(self):
        _infra(self.dir / "i.xlsx")
        g.indexar(self.dir / "i.xlsx", "infra", "2024-10", "onerado")
        d = g._carregar("infra", "2024-10")
        d["onerado"]["41871"].update(bdi=None, pr=None)
        g._arq("infra", "2024-10").write_text(__import__("json").dumps(d), encoding="utf-8")
        self.assertTrue(any("BDI" in a for a in g.abrir("infra", "2024-10", "41871")["alertas"]))

    @unittest.skipUnless((REAL / "c2/GOINFRA_CIVIL_2026_04_ONE_COM.xlsx").exists(), "sem o relatório real")
    def test_real_civil_020100(self):
        g.indexar(REAL / "c2/GOINFRA_CIVIL_2026_04_ONE_COM.xlsx", "civil", "2026-04", "onerado")
        c = g.abrir("civil", "2026-04", "020100")
        self.assertEqual((c["total"], c["oficial"], c["alertas"]), (5.34, 5.34, []))


if __name__ == "__main__":
    unittest.main()
