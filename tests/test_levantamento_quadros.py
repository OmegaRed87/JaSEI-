"""Leitura dos quadros do projetista (sei_levantamento): planilha de cálculo da GAP e nota de pavimentação,
com os rótulos reais da João Leite (rev 03)."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_levantamento as L


def planilha_gap(pasta, desloca=0, secao2=0.8, quebra=False):
    wb = openpyxl.Workbook()
    wb.active.title = "Resumos"
    ws = wb.create_sheet("Planilha de Cálculo")
    r = 7 + desloca
    ws.cell(r, 1, "TRECHO")
    ws.cell(r, 6, "LOGRADOURO")
    ws.cell(r, 9, "MATERIAL")
    ws.cell(r, 11, "COMP.\n(m)" if quebra else "COMP.")
    ws.cell(r, 14, "PROFUNDID. DA VALA")
    ws.cell(r, 22, "SEÇÃO")
    ws.cell(r, 29, "CLASSIFICAÇÃO DO TUBO")
    ws.cell(r + 2, 14, "M")
    ws.cell(r + 2, 15, "J")
    ws.cell(r + 3, 6, "Rede 1 ")
    linhas = [("1", "2", 72.57, 1, 1.25, 0.6), ("2", "3", 101.13, 1.25, 1.35, secao2)]
    for i, (a, b, comp, pm, pj, sec) in enumerate(linhas):
        k = r + 4 + i
        for c, v in ((1, "PV"), (2, a), (3, "-"), (4, "PV"), (5, b), (6, "Av. João Leite"), (9, "PEAD"),
                     (11, comp), (14, pm), (15, pj), (24, sec), (29, "PA1")):
            ws.cell(k, c, v)
    arq = Path(pasta) / "GAP_REDE 1_rev 03.xlsx"
    wb.save(arq)
    return arq


class TestQuadros(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_le_trechos_gap(self):
        t = L.ler_notas_gap(planilha_gap(self.p))
        self.assertEqual(len(t), 2)
        self.assertEqual(t[0]["comp"], 72.57)
        self.assertEqual(t[0]["secao"], 0.6)
        self.assertEqual(t[0]["classe"], "PA1")
        self.assertEqual(t[0]["prof_mont"], 1.0)
        self.assertEqual(t[0]["prof_jus"], 1.25)
        self.assertEqual(t[0]["de"], "PV 1")
        self.assertEqual(t[0]["para"], "PV 2")
        self.assertEqual(t[0]["rede"], "1")
        self.assertEqual(t[0]["tipo"], "simples")
        self.assertIn("linha 11", t[0]["origem"])

    def test_secao_tripla(self):
        t = L.ler_notas_gap(planilha_gap(self.p, secao2="3x0,90"))
        self.assertEqual(t[1]["secao"], 0.9)
        self.assertEqual(t[1]["tipo"], "tripla")

    def test_quantidade_de_tubos_em_coluna_propria(self):
        arq = planilha_gap(self.p, secao2=0.9)
        wb = openpyxl.load_workbook(arq)
        wb["Planilha de Cálculo"].cell(12, 22, 3)        # V = nº de tubos, X = diâmetro (João Leite rede 1)
        wb.save(arq)
        t = L.ler_notas_gap(arq)
        self.assertEqual((t[0]["secao"], t[0]["tipo"]), (0.6, "simples"))
        self.assertEqual((t[1]["secao"], t[1]["tipo"]), (0.9, "tripla"))

    def test_cabecalho_com_quebra_de_linha(self):
        t = L.ler_notas_gap(planilha_gap(self.p, desloca=2, quebra=True))
        self.assertEqual([x["comp"] for x in t], [72.57, 101.13])

    def test_nota_pav(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "NOTA"
        ws["A2"], ws["H2"] = "LOCALIZAÇÃO", "TRECHO"
        for c, v in zip("BCDEFGHIJ", ["LARGURA\nDA PISTA (m)", "Ø TUBOS (cm)", "COMPRIMENTO\nDO CORTE (m)",
                                       "LARGURA DO CORTE (cm)", "Área (m²)", "ABAULAMENTO\nDA PISTA", "INICIO", "FIM",
                                       "Detalhamento"]):
            ws[f"{c}3"] = v
        ws.append(["Av. João Leite", "9 (Duplicada)", 40, 16.97, 72, 12.2184, "Simples", "BL 1", "PV 2", "Tipo 2"])
        ws.append(["Rua Cotovia", "14", 60, 105.25, 108, 113.67, "DUPLO", "PV-22", "PV-20", "Tipo 2"])
        arq = Path(self.p) / "PAV_QUANTITATIVO.xlsx"
        wb.save(arq)
        t = L.ler_nota_pav(arq)
        self.assertEqual(len(t), 2)
        self.assertEqual(t[0]["largura"], 9.0)
        self.assertEqual(t[0]["local"], "Av. João Leite")
        self.assertEqual(t[0]["comp"], 16.97)
        self.assertAlmostEqual(t[0]["area"], 12.2184)
        self.assertEqual(t[1]["caimento"], "DUPLO")
        self.assertIn("linha 5", t[1]["origem"])


if __name__ == "__main__":
    unittest.main()
