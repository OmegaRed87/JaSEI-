"""Testes de sei_bdi: BDI adotado pela unidade (pasta sintética) e conferência com a planilha."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_bdi
import sei_tabelas


def _civil(raiz, pasta, regime, nome, abas):
    """abas = {nome da aba: (obra, reduzido)} em fator (1 + BDI), no leiaute das planilhas da unidade."""
    d = raiz / "11-BDI CIVIL" / pasta / f"BDI {regime}"
    d.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for aba, (obra, red) in abas.items():
        ws = wb.create_sheet(aba)
        for col, rot, v in (("B", "BDI DESONERADO", 1.2726), ("F", f"BDI {regime}", obra),
                            ("J", "BDI REDUZIDO DESONERADO", 1), ("N", f"BDI REDUZIDO {regime}", red)):
            ws[f"{col}26"] = rot
            ws.cell(26, ws[f"{col}26"].column + 2, v)
    ws = wb.create_sheet("BDI 3,0% acórdão GAP")
    for col, rot in (("B", "BDI A"), ("F", "BDI B"), ("J", "BDI C"), ("N", "BDI D")):
        ws[f"{col}26"] = rot
        ws.cell(26, ws[f"{col}26"].column + 2, 1.03)
    wb.save(d / nome)


def _infra(raiz, ed, onerada, deson):
    d = raiz / "12 - BDI INFRA"
    d.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for aba, (obra, red) in ((f"BDI SEINFRA {ed[5:]}_{ed[:4]}_ONERADA", onerada),
                             (f"BDI SEINFRA {ed[5:]}_{ed[:4]}_DESON", deson)):
        ws = wb.create_sheet(aba)
        ws["B19"], ws["D19"], ws["F19"], ws["H19"] = "BDI ONERADO", obra, "BDI REDUZIDO ONERADO", red
    ws = wb.create_sheet("BDI  3,0% acórdão GAP")
    ws["B19"], ws["D19"], ws["F19"], ws["H19"] = "BDI ONERADO", 1.03, "BDI REDUZIDO ONERADO", 1.03
    wb.save(d / f"BDI_TCU_MÉDIO_{ed.replace('-', '_')}.xlsx")


class TestBdi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self._antigo = sei_tabelas.PASTA_UNIDADE
        sei_tabelas.PASTA_UNIDADE = self.raiz
        _infra(self.raiz, "2025-12", (1.22, 1.1528), (1.2563, 1.186))
        _infra(self.raiz, "2026-04", (1.22, 1.1898), (1.2563, 1.2253))
        _civil(self.raiz, "11. JANEIRO-26", "ONERADO", "a.xlsx", {"G": (1.2354, 1.1865), "P.U.": (1.2319, 1.1865)})
        _civil(self.raiz, "12. JULHO-26", "ONERADO", "b.xlsx", {"G": (1.2354, 1.1865), "P.U.": (1.2319, 1.1865)})
        _civil(self.raiz, "12. JULHO-26", "DESONERADO", "c.xlsx", {"G": (1.2632, 1.2172), "P.U.": (1.2686, 1.2218)})

    def tearDown(self):
        sei_tabelas.PASTA_UNIDADE = self._antigo
        self.tmp.cleanup()

    def test_infra_edicao_e_valores(self):
        r = sei_bdi.bdi_da_unidade("infra", "2026-05")
        self.assertEqual(r["edicao"], "2026-04")
        self.assertEqual(r["onerado"], {"obra": [0.22], "reduzido": [0.1898]})
        self.assertEqual(r["desonerado"], {"obra": [0.2563], "reduzido": [0.2253]})
        self.assertIn("2026_04", r["arquivo"])
        self.assertNotIn("_aviso", r)

    def test_aba_legada_so_pela_palavra_gap(self):
        """'GAP' no meio de outra palavra (MEGAPAV) não tira a aba; a do acórdão GAP continua fora."""
        arq = self.raiz / "12 - BDI INFRA" / "BDI_TCU_MÉDIO_2026_04.xlsx"
        wb = openpyxl.load_workbook(arq)
        wb["BDI SEINFRA 04_2026_ONERADA"].title = "BDI MEGAPAV 04_2026_ONERADA"
        wb.save(arq)
        r = sei_bdi.bdi_da_unidade("infra", "2026-05")
        self.assertEqual(r["onerado"], {"obra": [0.22], "reduzido": [0.1898]})

    def test_infra_mes_anterior(self):
        r = sei_bdi.bdi_da_unidade("infra", "2026-01")
        self.assertEqual(r["edicao"], "2025-12")
        self.assertEqual(r["onerado"]["reduzido"], [0.1528])

    def test_mais_antiga_com_aviso(self):
        r = sei_bdi.bdi_da_unidade("infra", "2024-01")
        self.assertEqual(r["edicao"], "2025-12")
        self.assertIn("_aviso", r)

    def test_civil_varios_valores_por_regime(self):
        r = sei_bdi.bdi_da_unidade("civil", "2026-08")
        self.assertEqual(r["edicao"], "2026-07")
        self.assertEqual(r["onerado"], {"obra": [0.2319, 0.2354], "reduzido": [0.1865]})
        self.assertEqual(r["desonerado"], {"obra": [0.2632, 0.2686], "reduzido": [0.2172, 0.2218]})

    def test_civil_edicao_pelo_nome_da_pasta(self):
        self.assertEqual(sei_bdi.bdi_da_unidade("civil", "2026-03")["edicao"], "2026-01")

    def test_sem_pasta(self):
        sei_tabelas.PASTA_UNIDADE = self.raiz / "nao-existe"
        self.assertIsNone(sei_bdi.bdi_da_unidade("infra", "2026-05"))
        self.assertIsNone(sei_bdi.bdi_da_unidade("civil", "2026-05"))

    def test_conferir_confere(self):
        self.assertEqual(sei_bdi.conferir_bdi({(0.22, 0.1898)}, "onerado", "infra", "2026-05"), [])
        self.assertEqual(sei_bdi.conferir_bdi({(0.2354, 0.1865), (0.2319, None)}, "onerado", "civil", "2026-07"), [])

    def test_conferir_diverge(self):
        r = sei_bdi.conferir_bdi({(0.2454, 0.1898)}, "onerado", "infra", "2026-05")
        self.assertEqual(len(r), 1)
        nivel, msg = r[0]
        self.assertEqual(nivel, "atenção")
        self.assertIn("24,54", msg)
        self.assertIn("2026-04", msg)
        self.assertIn("BDI_TCU", msg)

    def test_conferir_sem_dados(self):
        self.assertEqual(sei_bdi.conferir_bdi({(0.5, None)}, "onerado", "infra", "2026-05")[0][0], "atenção")
        sei_tabelas.PASTA_UNIDADE = self.raiz / "nao-existe"
        self.assertEqual(sei_bdi.conferir_bdi({(0.5, None)}, "onerado", "infra", "2026-05"), [])


class TestBdiBordas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self._antigo = sei_tabelas.PASTA_UNIDADE
        sei_tabelas.PASTA_UNIDADE = self.raiz

    def tearDown(self):
        sei_tabelas.PASTA_UNIDADE = self._antigo
        self.tmp.cleanup()

    def test_pasta_com_dois_arquivos_acento_e_erro_de_grafia(self):
        _civil(self.raiz, "2. ABRIL-24", "DESONERADO", "a.xlsx", {"B": (1.2815, 1.1979)})
        _civil(self.raiz, "2. ABRIL-24", "DESONERADO", "b_JULHO2024.xlsx", {"B": (1.2817, 1.1979)})
        _civil(self.raiz, "7. MARÇO-25", "ONERADO", "c.xlsx", {"B": (1.2222, 1.1443)})
        _civil(self.raiz, "5. NOVEMBO-24", "ONERADO", "d.xlsx", {"B": (1.22, 1.1422)})
        r = sei_bdi.bdi_da_unidade("civil", "2024-04")
        # valores dos dois arquivos, somados e sem repetir
        self.assertEqual(r["desonerado"], {"obra": [0.2815, 0.2817], "reduzido": [0.1979]})
        self.assertEqual(r["onerado"], {"obra": [], "reduzido": []})   # edição só com um regime
        self.assertEqual(sei_bdi.bdi_da_unidade("civil", "2025-03")["edicao"], "2025-03")
        self.assertEqual(sei_bdi.bdi_da_unidade("civil", "2024-12")["edicao"], "2024-11")

    def test_arquivo_trocado_vale_pela_pasta(self):
        _civil(self.raiz, "6. JANEIRO-25", "ONERADO", "BDI ONERADO_NOVEMBRO_2024.xlsx", {"B": (1.22, 1.1422)})
        r = sei_bdi.bdi_da_unidade("civil", "2025-02")
        self.assertEqual(r["edicao"], "2025-01")
        self.assertIn("6. JANEIRO-25", r["arquivo"])

    def test_arquivo_temporario_e_corrompido_viram_alerta(self):
        _civil(self.raiz, "12. JULHO-26", "ONERADO", "b.xlsx", {"B": (1.2354, 1.1865)})
        d = self.raiz / "11-BDI CIVIL" / "12. JULHO-26" / "BDI ONERADO"
        (d / "~$b.xlsx").write_bytes(b"x")
        (d / "ruim.xlsx").write_bytes(b"nao e xlsx")
        r = sei_bdi.bdi_da_unidade("civil", "2026-07")
        self.assertEqual(r["onerado"], {"obra": [0.2354], "reduzido": [0.1865]})
        self.assertEqual(len(r["_alertas"]), 1)
        self.assertIn("ruim.xlsx", r["_alertas"][0])
        self.assertFalse(any("~$" in a for a in r["_alertas"]))
        msgs = [m for _, m in sei_bdi.conferir_bdi({(0.2354, 0.1865)}, "onerado", "civil", "2026-07")]
        self.assertEqual(len(msgs), 1)
        self.assertIn("ruim.xlsx", msgs[0])

    def test_celula_com_erro_vira_alerta_com_local(self):
        _civil(self.raiz, "12. JULHO-26", "ONERADO", "b.xlsx", {"B": (1.2354, 1.1865)})
        arq = self.raiz / "11-BDI CIVIL" / "12. JULHO-26" / "BDI ONERADO" / "b.xlsx"
        wb = openpyxl.load_workbook(arq)
        wb["B"]["P26"] = "#REF!"
        wb.save(arq)
        r = sei_bdi.bdi_da_unidade("civil", "2026-07")
        self.assertEqual(r["onerado"]["obra"], [])
        self.assertTrue(any("P26" in a and "b.xlsx" in a and "B" in a for a in r["_alertas"]))

    def test_xlsx_solto_na_edicao_alerta(self):
        d = self.raiz / "11-BDI CIVIL" / "12. JULHO-26"
        d.mkdir(parents=True)
        wb = openpyxl.Workbook()
        wb.save(d / "solto.xlsx")
        r = sei_bdi.bdi_da_unidade("civil", "2026-07")
        self.assertEqual(r["arquivo"], "11-BDI CIVIL/12. JULHO-26")
        self.assertTrue(any("solto.xlsx" in a for a in r["_alertas"]))


_REAL = sei_tabelas.PASTA_UNIDADE / "12 - BDI INFRA" / "BDI_TCU_MÉDIO_2026_04.xlsx"


@unittest.skipUnless(_REAL.exists(), "pasta da unidade ausente")
class TestBdiReal(unittest.TestCase):
    def test_valores_do_brief(self):
        r = sei_bdi.bdi_da_unidade("infra", "2026-04")
        self.assertEqual((r["onerado"], r["desonerado"]),
                         ({"obra": [0.22], "reduzido": [0.1898]}, {"obra": [0.2563], "reduzido": [0.2253]}))
        r = sei_bdi.bdi_da_unidade("infra", "2025-12")
        self.assertEqual((r["onerado"]["reduzido"], r["desonerado"]["reduzido"]), ([0.1528], [0.186]))
        r = sei_bdi.bdi_da_unidade("civil", "2026-07")
        self.assertEqual(r["onerado"], {"obra": [0.2319, 0.2354], "reduzido": [0.1865]})
        self.assertEqual(r["desonerado"], {"obra": [0.2632, 0.2686], "reduzido": [0.2172, 0.2218]})


if __name__ == "__main__":
    unittest.main()
