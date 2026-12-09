"""Planilhas civis com fontes mínimas e recálculo local."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import Workbook, load_workbook

import sei_planilha_edificacao as C


class TestPlanilhaEdificacao(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.info = {"numero": "23.18.000001744-2", "prazo": 3}
        self.base = {"SINAPI": "2026-08", "GOINFRA_CIVIS": "2026-06"}
        self.bdi = {r: {"mes": "2026-07", "normal": Decimal(n), "reduzido": Decimal("0.1865")}
                    for r, n in (("onerado", "0.2319"), ("desonerado", "0.27"))}
        self.item = {"id": "s1", "bloco": "A", "grupo": "Elétrica", "descricao": "Fornecimento de equipamento",
                     "un": "un", "quant": 2, "custos": {"onerado": 10.12, "desonerado": 9.13},
                     "referencia": {"codigo": "123", "fonte": "SINAPI", "mes": "2026-08"},
                     "parcelas": [{"origem": {"documento": "34", "pagina": 2, "linha": i}, "quant": 1}
                                  for i in (1, 2)]}
        self.grupo = {"itens": [self.item], "composicoes": [], "cotacoes": [], "decididos": []}

    def montar(self, rev=1, *, grupos=None, **info):
        return C.montar_edificacao(self.pasta / f"R{rev}", {}, grupos or [self.grupo], {**self.info, **info},
                                   self.base, self.bdi)

    def test_bdi_escolhe_edicao_anterior_e_modalidade_do_modelo(self):
        for mes, nome in (("07", "JULHO"), ("09", "SETEMBRO")):
            pasta = self.pasta / f"{mes}. {nome}-26" / "BDI ONERADO"
            pasta.mkdir(parents=True)
            wb = Workbook()
            for aba, fator in ((wb.active, 1.2354), (wb.create_sheet(), 1.2319)):
                aba.title = "BDI Onerado " + ("GLOBAL" if fator == 1.2354 else "P.U.")
                aba["F26"], aba["H26"] = "BDI ONERADO", fator
                aba["N26"], aba["P26"] = "BDI REDUZIDO ONERADO", 1.1865
            wb.save(pasta / "BDI.xlsx")
        bdi = C.ler_bdi_civil(self.pasta, "2026-08", "onerado", "P.U.")
        self.assertEqual(bdi["mes"], "2026-07")
        self.assertEqual((bdi["normal"], bdi["reduzido"]), (Decimal("0.2319"), Decimal("0.1865")))
        self.bdi["onerado"] = C.ler_bdi_civil(self.pasta, "2026-06", "onerado", "P.U.")
        self.assertIsNone(self.montar()["vantajoso"])

    def test_planilha_civil_editavel_dois_regimes(self):
        r = self.montar()
        self.assertEqual(set(r["planilhas"]), {"onerado", "desonerado", "memoria"})
        for papel in ("onerado", "desonerado"):
            p = r["planilhas"][papel]
            with self.subTest(papel=papel):
                w = load_workbook(p)
                self.addCleanup(w.close)
                self.assertFalse(w._external_links)
                self.assertTrue({"Orçamento", "Composições", "Memorial", "BDI", "ABC", "Cronograma", "Mapa",
                                 "ORIGEM", "DECISÕES", "AVISOS", "DIVERGÊNCIAS"} <= set(w.sheetnames))
                self.assertEqual(w["Memorial"].max_row, 3)
                self.assertIsInstance(w["Orçamento"]["H4"].value, (int, float))
                self.assertEqual(w["Orçamento"]["I4"].data_type, "f")
                self.assertEqual(w["Orçamento"]["K4"].data_type, "f")
                self.assertIn("SINAPI", str(list(w["ORIGEM"].values)))
                self.assertEqual(r["conferencia"][papel]["total"], r[f"total_{papel}"])

    def test_bdi_reduzido_abc_e_cronograma_fecham(self):
        self.grupo["itens"].append({**self.item, "id": "s2", "quant": 11})
        r = self.montar()
        w = load_workbook(r["planilhas"]["onerado"], data_only=True)
        self.addCleanup(w.close)
        self.assertEqual(w["Orçamento"]["I4"].value, 0.1865)
        abc = [row[2] for row in list(w["ABC"].values)[1:-1]]
        self.assertEqual(abc, sorted(abc, reverse=True))
        cron = list(w["Cronograma"].values)
        self.assertIn("premissa", cron[0][0].lower())
        self.assertAlmostEqual(sum(cron[2][2:]), r["total_onerado"])

    def test_prazo_e_equipe_controlam_administracao_e_canteiro(self):
        r = self.montar(equipe=[{"descricao": "Engenheiro", "horas_por_mes": 40, "pessoas": 2}])
        eng = next(i for i in r["itens"] if i["descricao"] == "Engenheiro")
        self.assertEqual(Decimal(str(eng["quant"])), 240)
        r = self.montar(2, prazo=None)
        self.assertTrue({"administração local", "canteiro"} <=
                        {d["descricao"].lower() for d in r["decididos"]})

    def test_devolucao_recalcula_cotacao_compartilhada(self):
        ref = {"descricao": "Insumo", "un": "un", "precos": {}}
        grupos = []
        for i, coef in enumerate((2, 3), 1):
            regimes = list(self.bdi) if i == 1 else ["onerado"]
            servico = f"s{i}"
            comp = {"id": f"c{i}", "por_regime": {r: {"depois": [
                {"coeficiente": coef, "referencia": ref if r in regimes else {
                    **ref, "precos": {"desonerado": 5}}, "fonte_coeficiente": "Referência técnica"}]}
                for r in self.bdi}}
            item = {**self.item, "id": servico, "descricao": "Instalação elétrica", "composicao_id": f"c{i}",
                    "cotacoes": [f"ct{i}"]}
            cotacao = {"id": f"ct{i}", "tipo": "insumo", "preco": None, "especificacao": "Insumo", "un": "un",
                       "referencia": ref, "servicos": [servico], "regimes": regimes}
            grupos.append({"itens": [item], "composicoes": [comp], "cotacoes": [cotacao], "decididos": []})
        r = self.montar(grupos=grupos)
        self.assertEqual(r["cotacoes_abertas"], 1)
        self.assertIsNone(r["vantajoso"])
        from jasei.unidades.gercon import texto_orcamento
        cartao = texto_orcamento(self.info["numero"], r)
        self.assertIn("cotação aberta", cartao)
        self.assertIn("julho/2026", cartao)
        origem = r["planilhas"]["onerado"]
        w = load_workbook(origem)
        w["Mapa"]["F2"] = 5
        arquivo = self.pasta / "devolvida.xlsx"
        w.save(arquivo)
        w.close()
        devolucao = C.ler_devolucao_civil(arquivo, r)
        r = self.montar(2, grupos=grupos, devolucoes=[devolucao])
        self.assertEqual([i["custos"]["onerado"] for i in r["itens"]], [10, 15])
        self.assertEqual([i["custos"]["desonerado"] for i in r["itens"]], [10, 15])
        self.assertEqual(r["conferencia"]["onerado"]["abc"], r["total_onerado"])
        self.assertEqual(r["vantajoso"], "onerado")
