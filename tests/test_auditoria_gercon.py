"""Correções da auditoria do módulo GERCON (T15): tolerância e arredondamento, mês da data-base, mesma obra,
versão aprovada, papel/revisão pelo nome, números do levantamento e assinatura de reuso do 📐 Orçar projeto."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import patch

import openpyxl

import sei_bot
import sei_levantamento as L
import sei_montagem as M
import sei_orcamento as O
import sei_unidades as U
from tests.test_bot_orcar_projeto import DIG, NUM, Base
from tests.test_montagem_planilha import TRES, lev, modelo


def planilha_item(pasta, quant, parcial, bdi=0.2):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PAV I"
    ws["J3"], ws["K3"] = "BDI =", bdi
    for c, v in zip("ABCDEFGL", ["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS", "UN", "DT (km)", "QUANT.",
                                 "MEMÓRIA DE CÁLCULO"]):
        ws[f"{c}7"] = v
    for c, v in zip("HIJK", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"]):
        ws[f"{c}8"] = v
    for c, v in zip("ABCDEGHIJL", ["1.1", "COMP.", "CP 01", "ESCAVAÇÃO", "M3", quant, 100.0, 120.0, parcial, "mem"]):
        ws[f"{c}9"] = v
    arq = Path(pasta) / "o.xlsx"
    wb.save(arq)
    return arq


class TestTolerancia(unittest.TestCase):
    def conferir(self, quant, parcial):
        with tempfile.TemporaryDirectory() as tmp:
            return O.conferir(planilha_item(tmp, quant, parcial))

    def test_r2_meio_para_cima(self):
        self.assertEqual(O.r2(3.355), 3.36)
        self.assertEqual(O.r2(2.675), 2.68)

    def test_parcial_246650_x_246800_acusa(self):                     # 2056,67 × 120 = 246.800,40
        achados = self.conferir(2056.67, 246650.0)["achados"]
        self.assertTrue(any(a["nivel"] == "erro" and "parcial" in a["texto"] for a in achados), achados)

    def test_parcial_exato_passa(self):
        achados = self.conferir(2056.67, 246800.4)["achados"]
        self.assertFalse(any(a["nivel"] == "erro" for a in achados), achados)

    def test_simulacao_usa_a_forma_do_parcial(self):
        it = {"aba": "A", "item": "1", "tabela": "SINAPI REF.", "codigo": "1", "descricao": "", "un": "", "dt": 10,
              "quant": 2, "unit": 1.0, "fator": 1.0, "parcial": 2.0, "usa_dt": False}
        novos = {"SINAPI": {"onerado": {"composicao": {"1": [2.0, "", ""]}}, "_mes": "2026-09"}}
        r = O.simular_revisao({"regime": "onerado", "lista": [it]}, novos)
        self.assertEqual(r["itens"][0]["parcial_novo"], 4.0)          # sem DT, como o parcial original

    def test_sem_cabecalho_e_sem_bdi(self):
        wb = openpyxl.Workbook()
        wb.active["A1"] = "nada"
        with tempfile.TemporaryDirectory() as tmp:
            wb.save(Path(tmp) / "x.xlsx")
            achados = O.conferir(Path(tmp) / "x.xlsx")["achados"]
        self.assertTrue(any(a["nivel"] == "erro" and "nenhuma aba" in a["texto"] for a in achados))

    def test_regime_assumido_e_milhar(self):
        achados = self.conferir(1.0, 120.0)["achados"]
        self.assertTrue(any("regime não identificado; conferido como onerado" in a["texto"] for a in achados))
        self.assertEqual(O.num("1.234,56"), 1234.56)


class TestMes(unittest.TestCase):
    def test_cinco_formatos(self):
        for txt in ("AGOSTO/2026", "ago/26", "AGO 2026", "08/2026", "2026-08"):
            self.assertEqual(O.mes_declarado(txt), "2026-08", txt)
        self.assertEqual(O.mes_declarado("MARCO/2026"), "2026-03")
        self.assertIsNone(O.mes_declarado("sem data"))

    def test_fonte_com_mes_nao_entendido_avisa(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"], ws["B1"] = "SINAPI", "mês corrente"
        for c, v in zip("ABCDEG", ["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO", "UN", "QUANT."]):
            ws[f"{c}7"] = v
        for c, v in zip("HIJ", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL"]):
            ws[f"{c}8"] = v
        with tempfile.TemporaryDirectory() as tmp:
            wb.save(Path(tmp) / "x.xlsx")
            achados = O.conferir(Path(tmp) / "x.xlsx")["achados"]
        self.assertTrue(any("data-base não interpretada" in a["texto"] for a in achados), achados)


class TestMontagem(unittest.TestCase):
    def test_mesma_obra_compara_o_local_inteiro(self):
        with tempfile.TemporaryDirectory() as tmp:
            wb = openpyxl.load_workbook(modelo(Path(tmp)))
            wb["RESUMO"]["K19"] = "LOCAL: Av. Anhanguera - Trecho A"
            self.assertFalse(M.mesma_obra(wb, "Av. Anhanguera - Trecho B"))
            self.assertTrue(M.mesma_obra(wb, "AV. ANHANGUERA - TRECHO A"))

    def test_papel_so_em_planilha(self):
        self.assertIsNone(M.papel_do_nome("memorial descritivo.pdf"))
        self.assertIsNone(M.papel_do_nome("rede des 01.dwg"))
        self.assertEqual(M.papel_do_nome("Orcamento_Onerado.xlsx"), "onerado")

    def test_revisao_no_nome(self):
        self.assertEqual(M._rev_do_nome("Orcamento R 2026.xls"), -1)
        self.assertEqual(M._rev_do_nome("Orcamento_R07.xls"), 7)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Orcamento_Onerado.xls").write_bytes(b"x")          # sem "R": entra
            self.assertIn("onerado", M.modelos_da_obra(tmp))
            (Path(tmp) / "Orcamento_Onerado_R02.xls").write_bytes(b"x")
            self.assertEqual(M.modelos_da_obra(tmp)["onerado"].name, "Orcamento_Onerado_R02.xls")


class TestAprovadaLimpa(unittest.TestCase):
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

    def test_revisar_limpa_a_aprovada(self):
        mods = {}
        for papel in M.PAPEIS:
            (self.p / papel).mkdir()
            mods[papel] = modelo(self.p / papel)
        M.montar_orcamento(NUM, [], mods, "RUA X", 1, lev=lev(TRES))
        for papel in M.PAPEIS:
            M.marcar_aprovada(DIG, self.p / "obra" / DIG / "R1" / f"{papel}.xlsx", papel, "telegram")
        self.assertIn("aprovada", M.estado_obra(DIG))
        M.revisar(NUM, [], lev=lev(TRES[:2]))
        est = M.estado_obra(DIG)
        self.assertNotIn("aprovada", est)
        self.assertEqual(est["rev"], 2)


class TestNumeros(unittest.TestCase):
    def test_numero(self):
        self.assertEqual(L.numero("1.234,56"), 1234.56)
        self.assertEqual(L.numero("PV-12"), 12.0)
        self.assertEqual(L.numero("-3,5"), -3.5)
        self.assertEqual(L.numero("9 (Duplicada)"), 9.0)

    def test_resumo_gap_le_a_secao(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Resumos"
        ws["A1"], ws["B1"], ws["C1"] = "LOGRADOURO", "3x0,90", "0,60"
        ws["A2"], ws["B2"], ws["C2"] = "Rua A", 10, 5
        ws["A3"] = "TOTAL"
        with tempfile.TemporaryDirectory() as tmp:
            wb.save(Path(tmp) / "r.xlsx")
            r = L.ler_resumo_gap(Path(tmp) / "r.xlsx")
        self.assertEqual({k: v for k, v in r.items() if k != "_logradouros"}, {0.9: 10, 0.6: 5})


class TestAssinatura(Base):
    def test_segunda_chamada_com_os_mesmos_arquivos_nao_refaz(self):
        res = self.obra()
        (self.p / "a.dwg").write_bytes(b"AC1027")
        chamadas = []

        def modelos(d):                          # depois da rodada o modelo passa a ser a última revisão
            chamadas.append(1)
            return {p: self.p / f"m{len(chamadas)}.xls" for p in M.PAPEIS}
        for i in (1, 2, 3):
            (self.p / f"m{i}.xls").write_bytes(b"x" * i)
        with patch.object(sei_bot, "arquivos_do_projeto", return_value=[self.p / "a.dwg"]), \
                patch.object(sei_bot, "modelos_para_orcar", side_effect=modelos), \
                patch.object(sei_bot, "numero_do_processo", return_value=NUM), \
                patch.object(sei_bot, "sugestoes_do_claude", return_value={}), \
                patch.object(M, "revisar", return_value={**res, "rev": 2}) as rev:
            sei_bot.orcar_projeto(DIG)
            sei_bot.orcar_projeto(DIG)
            self.assertEqual(rev.call_count, 1)
        self.assertTrue(any("nada mudou" in t.lower() for t, _ in self.msgs))


if __name__ == "__main__":
    unittest.main()
