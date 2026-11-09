"""'L. PAV ', 'L. REC.' e ramais (sei_montagem.preencher): estacas e tráfego lidos do DWG de pavimentação; o que o
projeto não traz (ramais, segmentos de restauração, quantitativo do projetista) fica como escolha do orçamentista
quando a planilha-modelo é da mesma obra, e é zerado quando é de outra. Layout imita a João Leite R07."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_levantamento as L
import sei_montagem as M
from tests.test_montagem_planilha import TRES, lev, modelo

JL = "AV. JOÃO LEITE - SETOR SANTA GENOVEVA - GOIÂNIA"


def com_pav_rec(arq):
    wb = openpyxl.load_workbook(arq)
    p = wb.create_sheet("L. PAV ")
    for c, v in {"A14": "RUA AVENIDA", "B14": "ESTAQUEAMENTO", "H14": "COMP. (m)", "I14": "Largura Útil L",
                 "L14": "Trafego"}.items():
        p[c] = v
    for r, nome, f in ((16, "AV JOÃO LEITE-LD", 16.09), (17, "AV. JOÃO LEITE-LE", 13.07)):
        for c, v in zip("ABCDEFG", [nome, 0, "-", 29, "+", f, "m"]):
            p[f"{c}{r}"] = v
        p[f"H{r}"], p[f"I{r}"], p[f"L{r}"] = f"=ROUND(D{r}*20+F{r},2)", 9, "leve"
    p["A18"], p["H18"] = "TOTAIS", "=ROUND(SUM(H16:H17),2)"
    p["G19"], p["H19"], p["J19"] = "QUANT. CONFORME PROJETO", 1546.59, 13919.27
    r = wb.create_sheet("L. REC.")
    for c, v in {"A13": "AV. JOÃO LEITE", "B13": "SOLUÇÃO", "C13": "LADO", "D13": "KM INICIAL", "E13": "KM FINAL",
                 "F13": "COMP. (m)", "G13": "Largura Média"}.items():
        r[c] = v
    for k, (sol, lado, a, b, larg) in enumerate([(1, "dir.", 0, 380, 9.06), (3, "esq.", 380, 480, 9)]):
        for c, v in zip("ABCDEFG", [f"Segmento 0{k + 1}", sol, lado, a, b, b - a, larg]):
            r[f"{c}{15 + k}"] = v
        r[f"H{15 + k}"] = f"=ROUND(F{15 + k}*G{15 + k},2)"
    r["A17"], r["F17"] = "TOTAIS", "=ROUND(SUM(F15:F16),2)"
    wb.save(arq)
    return arq


EIXOS = [{"nome": "AV. JOÃO LEITE - LE", "inicio": 0.0, "final": 593.069, "origem": "DWG PAV.dwg, perfil LE"},
         {"nome": "AV JOÃO LEITE - LD", "inicio": 0.0, "final": 596.09, "origem": "DWG PAV.dwg, perfil LD"}]


class TestPavRec(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, obra, eixos=(), trafego=None, ramal=False, trechos=TRES):
        lv = lev(trechos)
        lv["pav"].update(eixos=list(eixos), trafego=trafego)
        r = M.preencher(com_pav_rec(modelo(self.p, ramal=ramal)), lv, self.p / "s.xlsx", obra=obra, regime="onerado")
        return r, openpyxl.load_workbook(r["saida"])

    def origem(self, r, aba, cel):
        return next((e["origem"] for e in r["escritas"] if e["aba"].strip() == aba and e["celula"] == cel), None)

    def test_estacas_e_trafego_do_dwg_pelo_lado(self):
        r, wb = self.rodar("RUA X", EIXOS, "médio")
        p = wb["L. PAV "]
        self.assertEqual([p[f"{c}16"].value for c in "BDF"], [0, 29, 16.09])
        self.assertEqual([p[f"{c}17"].value for c in "BDF"], [0, 29, 13.07])
        self.assertEqual((p["L16"].value, p["H16"].value), ("médio", "=ROUND(D16*20+F16,2)"))
        self.assertIn("perfil LD", self.origem(r, "L. PAV", "F16"))

    def test_outra_obra_sem_eixo_zera_e_apaga_quantitativo(self):
        r, wb = self.rodar("RUA X")
        p = wb["L. PAV "]
        self.assertEqual((p["D16"].value, p["F16"].value), (0, 0))
        self.assertIsNone(p["H19"].value)
        self.assertTrue(any("QUANT. CONFORME PROJETO" in a for a in r["alertas"]))
        self.assertEqual(wb["L. REC."]["F15"].value, 0)
        self.assertTrue(any("L. REC." in a and "zerados" in a for a in r["alertas"]))

    def test_mesma_obra_sem_dado_do_projeto_e_escolha_do_orcamentista(self):
        r, wb = self.rodar(JL, ramal=True)
        self.assertEqual(wb["L. PAV "]["F16"].value, 16.09)
        self.assertEqual(wb["L. PAV "]["H19"].value, 1546.59)
        self.assertEqual(wb["L. REC."]["F15"].value, 380)
        self.assertEqual(wb["L. GAP "]["F10"].value, 50.0)                 # ramal medido pelo orçamentista
        for aba, cel in (("L. PAV", "F16"), ("L. PAV", "H19"), ("L. REC.", "F15"), ("L. GAP", "F10")):
            self.assertIn("escolha do orçamentista", self.origem(r, aba, cel) or "", (aba, cel))
        self.assertFalse(any("zerad" in a for a in r["alertas"]))

    def test_mesma_obra_comprimento_diferente_vai_para_divergencias(self):
        r, wb = self.rodar(JL, trechos=[("1", "2", 130.0), ("2", "3", 74.34), ("3", "4", 74.39)])
        self.assertEqual(wb["L. GAP "]["F7"].value, 130.0)                 # o projeto vale; o modelo fica registrado
        d = [[c.value for c in row] for row in wb["DIVERGÊNCIAS"].iter_rows(min_row=2)]
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0][1], d[0][2], d[0][6]), (130.0, 126.2, "escolha do orçamentista"))


def txt(t, p, cam):
    return {"cam": cam, "esp": "modelo", "t": "TEXT", "p": p, "txt": t}


class TestEixosDwg(unittest.TestCase):
    def test_eixos_pelos_perfis(self):
        ents = [txt("PERFIL AV JOÃO LEITE - LD", (0, 1000), "F-VT-TITULO"),
                txt("PIV= EST.0+0,000", (10, 900), "F-VT-NOTAVEL"), txt("PIV= EST.29+16,090", (600, 960), "F-VT-NOTAVEL"),
                txt("PERFIL AV. JOÃO LEITE - LE", (0, 600), "F-VT-TITULO"),
                txt("PIV=EST.2+5.000 COTA PIV=698.500", (60, 500), "F-VT-NOTAVEL"),
                txt("PIV= EST.29+13,069", (600, 560), "F-VT-NOTAVEL"), txt("PIV= EST.0+0,000", (10, 520), "F-VT-NOTAVEL"),
                txt("INÍCIO=EST.0+0,000", (5, 5), "F-HZ-NOTAVEL"), txt("TRÁFEGO MÉDIO", (50, 50), "0")]
        m = L.medir_pav({"ents": ents}, {"pavimento": ["ASFALTO"]}, "PAV.dwg")
        self.assertEqual([(e["nome"], e["inicio"], round(e["final"], 3)) for e in m["eixos"]],
                         [("AV JOÃO LEITE - LD", 0, 596.09), ("AV. JOÃO LEITE - LE", 0, 593.069)])
        self.assertEqual(m["trafego"], "médio")


if __name__ == "__main__":
    unittest.main()
