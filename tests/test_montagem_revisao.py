"""Revisão nova do projeto (sei_montagem.revisar): comparação entre levantamentos, base = versão aprovada com as
edições do orçamentista, células trocadas pintadas e aba COMPARATIVO."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M
from tests.test_montagem_planilha import TRES, lev, modelo

NUM = "23.18.000001744-2"
DIG = "23180000017442"


class TestRevisao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.patches = [mock.patch.object(M, "pasta_obra", lambda dig: self.p / "obra" / dig),
                        mock.patch.object(M, "recalcular", side_effect=lambda x: x),
                        mock.patch.object(M, "total_geral", return_value=1.0),
                        mock.patch("sei_orcamento.conferir", return_value={"achados": []})]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        self.tmp.cleanup()

    def r1(self):
        mods = {}
        for papel in M.PAPEIS:
            (self.p / papel).mkdir(exist_ok=True)
            mods[papel] = modelo(self.p / papel)
        return M.montar_orcamento(NUM, [], mods, "RUA X", 1, lev=lev(TRES))

    def test_comparar(self):
        ant = lev([("1", "2", 100.0), ("2", "3", 50.0)])
        novo = lev([("1", "2", 110.0), ("3", "4", 30.0)])
        c = M.comparar(ant, novo)
        self.assertEqual([x["item"] for x in c["entram"]], ["Trecho PV 3–PV 4"])
        self.assertEqual([x["item"] for x in c["saem"]], ["Trecho PV 2–PV 3"])
        self.assertEqual([(x["antes"], x["depois"], x["dif_pct"]) for x in c["mudam"]], [(100.0, 110.0, 10.0)])

    def test_revisao_preserva_edicao(self):
        self.r1()
        aprovada = self.p / "aprovada_onerado.xlsx"
        shutil.copy(self.p / "obra" / DIG / "R1" / "onerado.xlsx", aprovada)
        wb = openpyxl.load_workbook(aprovada)
        wb["GAP "]["L12"] = "Ajuste do orçamentista: 1 % de escavação manual"
        wb.save(aprovada)
        M.marcar_aprovada(DIG, aprovada, "onerado", "telegram")
        novo = [("1", "2", 72.57), ("2", "3", 120.0), ("3", "4", 55.77)]
        r = M.revisar(NUM, [], lev=lev(novo))
        self.assertEqual(r["rev"], 2)
        wb = openpyxl.load_workbook(self.p / "obra" / DIG / "R2" / "onerado.xlsx")
        self.assertEqual(wb["GAP "]["L12"].value, "Ajuste do orçamentista: 1 % de escavação manual")
        ws = wb["L. GAP "]
        self.assertEqual(ws["F8"].value, 120.0)
        self.assertEqual(ws["F8"].fill.fgColor.rgb[-6:], "FFFF00")
        self.assertNotEqual((ws["F7"].fill.fgColor.rgb or "")[-6:], "FFFF00")
        self.assertIn("COMPARATIVO", wb.sheetnames)
        self.assertEqual(len(r["comparativo"]["mudam"]), 1)

    def test_revisao_mantem_correcao_do_orcamentista_em_trecho_que_nao_mudou(self):
        self.r1()
        aprovada = self.p / "aprovada_onerado.xlsx"
        shutil.copy(self.p / "obra" / DIG / "R1" / "onerado.xlsx", aprovada)
        wb = openpyxl.load_workbook(aprovada)
        wb["L. GAP "]["F7"] = 70.0                       # o orçamentista corrigiu o trecho PV 1–PV 2
        wb.save(aprovada)
        M.marcar_aprovada(DIG, aprovada, "onerado", "telegram")
        r = M.revisar(NUM, [], lev=lev([("1", "2", 72.57), ("2", "3", 120.0), ("3", "4", 55.77)]))
        ws = openpyxl.load_workbook(self.p / "obra" / DIG / "R2" / "onerado.xlsx")["L. GAP "]
        self.assertEqual(ws["F7"].value, 70.0)
        self.assertEqual(ws["F8"].value, 120.0)
        self.assertTrue(any("orçamentista" in a and "F7" in a for a in r["alertas"]))

    def test_sem_aprovada_usa_ultima_do_robo(self):
        self.r1()
        r = M.revisar(NUM, [], lev=lev(TRES[:2]))
        self.assertEqual(r["base"]["onerado"], str(self.p / "obra" / DIG / "R1" / "onerado.xlsx"))
        self.assertEqual(M.estado_obra(DIG)["rev"], 2)

    def test_revisao_do_desenho(self):
        self.assertEqual(M.revisao_do_desenho("JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg"), "03")
        self.assertEqual(M.revisao_do_desenho("Orcamento_R03.xls"), "03")
        self.assertEqual(M.revisao_do_desenho("Matriz de Riscos REV. 02.xls"), "02")
        self.assertIsNone(M.revisao_do_desenho("planta.dwg"))



class TestApoioDoRobo(unittest.TestCase):
    def test_premissas_do_modelo(self):
        with tempfile.TemporaryDirectory() as tmp:
            wb = openpyxl.Workbook()
            rs = wb.active
            rs.title = "RESUMO"
            rs["N3"] = "DISTÂNCIAS DE TRANSPORTE (KM)"
            rs["N4"], rs["O4"] = "LOCAL", 1
            rs["N5"], rs["O5"] = "ATERRO SANITÁRIO", 16.8
            rs["N6"], rs["O6"] = "BRITA", 21.8
            rs["N10"] = "BOCA DE LOBO (UN)"
            rs["N11"], rs["O11"] = "SIMPLES", 16
            rs["K10"], rs["L10"] = "OBRA", 6
            arq = Path(tmp) / "m.xlsx"
            wb.save(arq)
            p = M.premissas_do_modelo(arq)
        self.assertIn(("DT aterro sanitário (km)", 16.8), p)
        self.assertIn(("DT brita (km)", 21.8), p)
        self.assertIn(("Boca de lobo simples (un)", 16), p)

    def test_papel_do_nome(self):
        self.assertEqual(M.papel_do_nome("2.05_Anexo V_Orcamento_Desonerado_R07.xls"), "desonerado")
        self.assertEqual(M.papel_do_nome("Orcamento_Onerado_editado.xlsx"), "onerado")
        self.assertEqual(M.papel_do_nome("2.08_Anexo VIII_Memorial de Cálculo_R07.xls"), "memoria")
        self.assertIsNone(M.papel_do_nome("foto.xlsx"))

    def test_conferir_final(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            plan = {}
            for papel in M.PAPEIS:
                shutil.copy(modelo(d), d / f"{papel}.xlsx")
                plan[papel] = d / f"{papel}.xlsx"
            achados = {"achados": [{"nivel": "erro"}, {"nivel": "info"}]}
            with mock.patch.object(M, "recalcular", side_effect=lambda x: x), \
                    mock.patch("sei_orcamento.conferir", return_value=achados):
                r = M.conferir_final(plan)
        self.assertEqual(r["erros"], 2)                  # 1 erro no onerado + 1 no desonerado
        self.assertTrue(r["coerentes"])


if __name__ == "__main__":
    unittest.main()
