"""Testes de sei_ligante: planilha mensal da ANP da unidade (pasta sintética) e frete da Portaria DNIT 1.977/2017."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_ligante
import sei_orcamento
import sei_tabelas

# (código, descrição da linha MB, produto da memória, custo ANP R$/kg, referencial)
EAI = "EMULSÃO ASFÁLTICA PARA SERVIÇO DE IMPRIMAÇÃO"
PRODUTOS = [("MB 01", EAI, EAI, 2.32970778689307, "Goiás"),
            ("MB 02", "ASFALTOS DILUÍDOS CM-30", "ASFALTOS DILUÍDOS CM-30", 6.093652119976704, "Centro-Oeste"),
            ("MB 03", "CIMENTO ASFALTICO DE PETROLEO A GRANEL (CAP) 50/70", "CAP 50/70", 3.83232835802764, "Goiás"),
            ("MB 04", "EMULSÕES ASF. MOD. POR POLÍMEROS RC1C-E", "EMULSÕES ASF. MOD. POR POLÍMEROS RC1C-E",
             3.49155200500337, "Goiás"),
            ("MB 05", "EMULSÃO ASFÁLTICA RR 1-C", "EMULSÕES ASFÁLTICAS RR-1C", 2.690701401494029, "Centro Oeste")]


def _anp(raiz, ed, tributos=(0, 0, 0), molde=False, nome=None):
    """Planilha no leiaute da unidade desde 2022: MB na linha 7 em diante, memória com cabeçalho 'Referencial'."""
    d = raiz / "1-ANP" / f"ANP_{ed}"
    d.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A6"], ws["B6"], ws["I6"], ws["J6"] = "CÓDIGO", "DESCRIÇÃO", "UNIDADE", "CUSTO"
    rotulos = ("Data", "ANP", "Custo / t", "ICMS", "PIS", "COFINS")
    for cel, v in zip(("A18", "B18", "E18", "F18", "G18", "H18"), rotulos):
        ws[cel] = v
    ws["B19"], ws["C19"], ws["D19"] = "Produto", "Custo / Kg", "Referencial"
    ws["F19"], ws["G19"], ws["H19"] = tributos
    fator = 1 / (1 - sum(tributos))
    for i, (cod, desc, prod, custo, ref) in enumerate(PRODUTOS):
        ws.cell(7 + i, 1, cod)
        ws.cell(7 + i, 2, desc + " (COLETADO ANP)")
        ws.cell(7 + i, 9, "kg")
        ws.cell(7 + i, 10, "#VALUE!" if molde else round(custo * fator, 2))
        ws.cell(20 + i, 2, prod)
        ws.cell(20 + i, 3, "a" if molde else custo)
        ws.cell(20 + i, 4, ref)
    wb.save(d / (nome or f"ANP_{ed}.xlsx"))
    return d


class TestPrecos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self._pasta = sei_tabelas.PASTA_UNIDADE
        sei_tabelas.PASTA_UNIDADE = self.raiz

    def tearDown(self):
        sei_tabelas.PASTA_UNIDADE = self._pasta
        self.tmp.cleanup()

    def test_nome_com_chave_vazia_nao_identifica_produto(self):
        dados = {"MB 03": {"produto": "CAP 50/70", "descricao": "Cimento asfáltico"}}
        for nome in ("", " - / "):
            with self.subTest(nome=nome):
                self.assertIsNone(sei_ligante.codigo_do_produto(dados, nome))

    def test_le_precos_referencial_e_tributos_da_planilha(self):
        _anp(self.raiz, "2026_08")
        p = sei_ligante.precos("2026-08")
        self.assertEqual(p["MB 03"]["preco_kg"], 3.83)
        self.assertEqual(p["MB 03"]["produto"], "CAP 50/70")
        self.assertEqual(p["MB 03"]["referencial"], "GO")
        self.assertEqual(p["MB 02"]["referencial"], "Centro-Oeste")
        self.assertEqual(p["MB 05"]["referencial"], "Centro-Oeste")          # "Centro Oeste" sem hífen
        self.assertEqual(p["MB 03"]["tributos"], {"icms": 0, "pis": 0, "cofins": 0})
        self.assertIn("1-ANP/ANP_2026_08/ANP_2026_08.xlsx", p["MB 03"]["origem"])
        self.assertIn("J9", p["MB 03"]["origem"])
        self.assertEqual(p["_edicao"], "2026-08")
        self.assertNotIn("_aviso", p)

    def test_tributos_lidos_nao_fixos(self):
        _anp(self.raiz, "2023_05", tributos=(0.17, 0.0065, 0.03))
        p = sei_ligante.precos("2023-05")
        self.assertEqual(p["MB 03"]["tributos"], {"icms": 0.17, "pis": 0.0065, "cofins": 0.03})
        self.assertEqual(p["MB 03"]["preco_kg"], 4.83)                       # 3,8323 / (1 − 0,2065)

    def test_molde_vazio_usa_edicao_anterior_e_avisa(self):
        _anp(self.raiz, "2026_06")
        _anp(self.raiz, "2026_09", molde=True)
        dados, motivo = sei_ligante.ler(self.raiz / "1-ANP/ANP_2026_09/ANP_2026_09.xlsx")
        self.assertIsNone(dados)
        self.assertIn("J7", motivo)
        p = sei_ligante.precos("2026-10")
        self.assertEqual(p["_edicao"], "2026-06")
        self.assertIn("09/2026", p["_aviso"])
        self.assertIn("06/2026", p["_aviso"])

    def test_revisao_r01_prevalece(self):
        _anp(self.raiz, "2025_09", tributos=(0.17, 0, 0))
        _anp(self.raiz, "2025_09", tributos=(0.19, 0, 0), nome="ANP_2025_09 - R01.xlsx")
        p = sei_ligante.precos("2025-09")
        self.assertEqual(p["MB 03"]["tributos"]["icms"], 0.19)
        self.assertIn("R01", p["MB 03"]["origem"])

    def test_sem_pasta_ou_so_edicoes_posteriores(self):
        self.assertIsNone(sei_ligante.precos("2026-08"))
        _anp(self.raiz, "2026_08")
        self.assertIsNone(sei_ligante.precos("2026-07"))

    def test_procura_por_produto(self):
        _anp(self.raiz, "2026_08")
        p = sei_ligante.precos("2026-08")
        self.assertEqual(sei_ligante.codigo_do_produto(p, "CAP 50/70"), "MB 03")
        self.assertEqual(sei_ligante.codigo_do_produto(p, "RR-1C"), "MB 05")
        self.assertEqual(sei_ligante.codigo_do_produto(p, "RC1C-E"), "MB 04")
        self.assertIsNone(sei_ligante.codigo_do_produto(p, "RL-1C"))


class TestFrete(unittest.TestCase):
    def test_exemplo_da_unidade_2023(self):
        f = sei_ligante.frete(448, indice_atual=548.765)
        self.assertIsNone(f["aviso"])
        self.assertEqual(sei_orcamento.r2(f["valor"] / 0.83 * 1.1179), 383.68)

    def test_vias(self):
        self.assertAlmostEqual(sei_ligante.frete(100, "pavimentada", 270.237)["valor"], 26.939 + 25.3)
        self.assertAlmostEqual(sei_ligante.frete(100, "primario", 270.237)["valor"], 26.939 + 29.9)
        self.assertAlmostEqual(sei_ligante.frete(100, "natural", 270.237)["valor"], 26.939 + 41.2)
        with self.assertRaises(ValueError):
            sei_ligante.frete(100, "trilho")

    def test_sem_indice_devolve_base_e_avisa(self):
        f = sei_ligante.frete(100)
        self.assertAlmostEqual(f["valor"], 52.239)
        self.assertIn("julho de 2014", f["aviso"])


ARQ_REAL = sei_tabelas.PASTA_UNIDADE / "1-ANP/ANP_2026_08/ANP_2026_08.xlsx"


@unittest.skipUnless(ARQ_REAL.exists(), "pasta da unidade ausente")
class TestReal(unittest.TestCase):
    def test_agosto_2026(self):
        p = sei_ligante.precos("2026-08")
        cap, cm30, rr1c = (p[sei_ligante.codigo_do_produto(p, n)] for n in ("CAP 50/70", "CM-30", "RR-1C"))
        self.assertEqual((cap["preco_kg"], cap["referencial"]), (3.83, "GO"))
        self.assertEqual((cm30["preco_kg"], cm30["referencial"]), (6.09, "Centro-Oeste"))
        self.assertEqual(rr1c["preco_kg"], 2.69)
        self.assertEqual(cap["tributos"], {"icms": 0, "pis": 0, "cofins": 0})

    def test_setembro_2026_molde_cai_em_agosto(self):
        p = sei_ligante.precos("2026-09")
        self.assertEqual(p["_edicao"], "2026-08")


if __name__ == "__main__":
    unittest.main()
