"""Informações da obra dadas no bot (sei_montagem.ler_info / preencher(info=…)): prazo, distâncias de transporte,
bocas de lobo e preliminares sem objeto vão para o RESUMO/PRELIMINARES; o que não foi informado fica como premissa
da planilha-modelo e é listado no alerta. Layout imita a João Leite R07."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_montagem as M
from tests.test_montagem_planilha import TRES, lev, modelo


def com_resumo(arq):
    wb = openpyxl.load_workbook(arq)
    rs = wb["RESUMO"]
    for c, v in {"F3": "BDI =", "G3": "=(BDI!C19)-1", "K9": "DURAÇÃO (MÊS)", "K10": "OBRA", "L10": 6,
                 "N3": "DISTÂNCIAS DE TRANSPORTE (KM)", "N4": "LOCAL", "O4": 1, "N5": "ATERRO SANITÁRIO", "O5": 16.8,
                 "N6": "BRITA", "O6": 21.8, "N7": "CASCALHO", "O7": 12.2, "N8": "CBUQ", "O8": 20.8,
                 "N10": "BOCA DE LOBO (UN)", "N11": "SIMPLES", "O11": 16, "N12": "DUPLA", "O12": "=37+6",
                 "N13": "TRIPLA", "O13": "=50+10",
                 "K20": "DATA BASE: DNIT JULHO 2026 / SINAPI AGOSTO 2026 - ONERADA"}.items():
        rs[c] = v
    p = wb.create_sheet("PRELIMINARES")
    for c, v in {"B6": "ITEM", "D6": "CÓD.", "E6": "DISCRIMINAÇÃO DOS SERVIÇOS", "H6": "QUANT."}.items():
        p[c] = v
    linhas = [(18, "1.3", "ADMINISTRAÇÃO", None), (19, "1.3.1", "ENGENHEIRO", "=ROUND(RESUMO!$L$10,2)"),
              (31, "1.4", "ELABORAÇÃO DE LAUDOS AMBIENTAIS E ATENDIMENTO", None), (32, "1.4.1", "x", 0.5),
              (33, "1.4.2", "y", 0.5), (34, "1.4.3", "z", 150),
              (37, "1.5", "ELABORAÇÃO ESTUDO DE TRÁFEGO (ESTIMADO)", None), (38, "1.5.1", "x", 0.5),
              (41, "1.6", "ELABORAÇÃO DE ESTUDO DE IMPACTO DE VIZINHANÇA", None), (42, "1.6.1", "x", 0.5)]
    for r, item, desc, q in linhas:
        p[f"B{r}"], p[f"E{r}"], p[f"H{r}"] = item, desc, q
    wb.save(arq)
    return arq


class TestLerInfo(unittest.TestCase):
    def test_linhas_chave_valor(self):
        info, erros = M.ler_info("Prazo: 8\nbrita: 21,5 km\nBL dupla: 40\nLaudos: não\ntráfego: sim\n"
                                 "obra: Rua 10 - Setor Oeste\nEIV:\nxpto: 3\ncbuq: abc")
        self.assertEqual(info, {"prazo": 8.0, "dt_brita": 21.5, "bl_dupla": 40.0, "laudos": False, "trafego": True,
                                "obra": "Rua 10 - Setor Oeste", "eiv": None})
        self.assertEqual(len(erros), 2)                   # chave desconhecida e número ilegível


class TestAplicarInfo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, info):
        r = M.preencher(com_resumo(modelo(self.p)), lev(TRES), self.p / "s.xlsx", obra="RUA X", regime="onerado",
                        info=info)
        return r, openpyxl.load_workbook(r["saida"])

    def test_informado_vai_para_o_resumo_e_preliminares(self):
        r, wb = self.rodar({"prazo": 8.0, "dt_brita": 25.0, "dt_aterro": 10.0, "bl_dupla": 40.0, "laudos": False,
                            "trafego": True})
        rs, p = wb["RESUMO"], wb["PRELIMINARES"]
        self.assertEqual((rs["L10"].value, rs["O6"].value, rs["O5"].value, rs["O12"].value), (8.0, 25.0, 10.0, 40.0))
        self.assertEqual([p[f"H{r}"].value for r in (32, 33, 34)], [0, 0, 0])
        self.assertEqual((p["H38"].value, p["H42"].value, p["H19"].value), (0.5, 0.5, "=ROUND(RESUMO!$L$10,2)"))
        orig = {(e["aba"].strip(), e["celula"]): e["origem"] for e in r["escritas"]}
        self.assertIn("informado no bot", orig[("RESUMO", "L10")])
        self.assertIn("não se aplica", orig[("PRELIMINARES", "H32")])
        prem = next(a for a in r["alertas"] if a.startswith("Premissas da planilha-modelo"))
        self.assertIn("cascalho", prem.lower())
        self.assertNotIn("brita", prem.lower())

    def test_sem_info_tudo_e_premissa(self):
        r, wb = self.rodar(None)
        self.assertEqual(wb["RESUMO"]["L10"].value, 6)
        prem = next(a for a in r["alertas"] if a.startswith("Premissas da planilha-modelo"))
        self.assertIn("prazo", prem.lower())

    def test_data_base_diferente_do_modelo_avisa(self):
        r, _ = self.rodar({"data_base": "SINAPI SETEMBRO 2026"})
        self.assertTrue(any("data-base" in a.lower() and "setembro" in a.lower() for a in r["alertas"]))
        r, _ = self.rodar({"data_base": "sinapi agosto 2026"})
        self.assertFalse(any("data-base" in a.lower() for a in r["alertas"]))


if __name__ == "__main__":
    unittest.main()
