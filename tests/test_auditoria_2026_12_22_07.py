"""Regressões de levantamento, devolução e tabelas de preços."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, local
from unittest.mock import patch

from openpyxl import Workbook

import sei_levantamento_edificacao as L
import sei_normas_edificacao as N
import sei_orcamento as O
import sei_planilha_edificacao as C
import sei_quantitativos_infra as Q
import sei_tabelas as T
import sei_tabelas_unidade as U
from tests.test_quantitativos_infra import CAB
from tests.test_tabelas_unidade import sintetico_sinapi, insumos_sinapi

MES = "2026-08"
LINHA = "1;A;Pavimentação;101;SICRO;Pintura de ligação;Rua A;{};{};0;{}"


class TestAuditoria07(unittest.TestCase):
    def setUp(self):
        self.p = Path(self.enterContext(TemporaryDirectory()))
        for nome in ("INDICE", "DL", "BIBLIOTECA", "ANALITICO", "PASTA_UNIDADE"):
            self.enterContext(patch.object(T, nome, self.p / nome))
        T.DL.mkdir()
        self.info = dict(origem_recurso={"tipo": "nao_confirmado"}, numero="23180000017442", prazo=3,
                         escopo_civil=Q.escopo({"demanda": {"escopo": "tudo"}}, {}))

    def ler(self, quant, *unidades):
        linhas = []
        for i, un in enumerate(unidades or ("m²",)):
            texto = L._numerar([CAB, LINHA.format(un, quant, quant)])
            pagina = dict(arquivo=f"{i}.csv", documento=str(i), pagina=1, texto=texto)
            linhas.extend(L._tabela_residual(pagina, saldo=False))
        return L._conciliar_escopo(linhas, self.info["escopo_civil"])

    def montar(self, lev, preco=True):
        ref = {"101": [10, "Pintura de ligação", "m2", 10]} if preco else {}
        T._gravar_indice("SICRO", MES, {r: {"composicao": ref} for r in C.REGIMES})
        grupos, db, _, _ = Q.orcar(lev["servicos"], self.info)
        itens, comps, dec, cots, _ = C._preparar(lev, grupos, self.info, db)
        wb = Workbook()
        self.addCleanup(wb.close)
        mapa = C._mapa(wb, cots, infra=self.info["escopo_civil"]["infraestrutura"])
        taxas = {"normal": Decimal("0.20"), "reduzido": Decimal("0.10")}
        _, _, _, total, _ = C._orcamento(wb, itens, comps, dec, cots, mapa, "onerado", self.info, taxas)
        C._identificacao(wb, self.info["numero"], "onerado", 1, "lote", N.MODALIDADE_QUADRO_INFRA)
        r = dict(numero=self.info["numero"], modalidade=N.MODALIDADE_QUADRO_INFRA, rev=1, lote="lote",
                 planilhas={"onerado": "obra.xlsx"}, cotacoes=list(cots.values()), itens=itens,
                 decididos=list(dec.values()))
        return wb, r, total

    def devolver(self, wb, r):
        x = self.p / "devolucao.xlsx"
        wb.save(x)
        self.info["devolucoes"] = [C.ler_devolucao_civil(x, r)]

    def test_01_saldo_parcial(self):
        demanda = dict(escopo="parcial", o_que_entra="somente grupo Drenagem")
        texto = L._numerar([CAB, "1;A;Drenagem;001;SINAPI;Tubo;Rua A;m;1000;700;300",
                            LINHA.format("m²", 50, 50)])
        for pedido, esperado in (("tudo", 1000), ("remanescente", 300)):
            esc = Q.escopo({"demanda": demanda}, {"escopo": pedido})
            pagina = dict(arquivo="a.csv", documento="1", pagina=1, texto=texto)
            item, = L._conciliar_escopo(L._tabela_residual(pagina, saldo=esc["saldo"]), esc)["servicos"]
            self.assertEqual(item["quant"], esperado)

    def test_02_correcao_vinculada_a_medicao(self):
        wb, r, total = self.montar(self.ler(100))
        self.assertEqual(total, 1200)
        wb["Orçamento"]["G4"] = 90
        self.devolver(wb, r)
        self.assertEqual(self.montar(self.ler(100))[2], 1080)
        wb, atual, total = self.montar(self.ler(160))
        self.assertEqual((wb["Orçamento"]["G4"].value, total), (160, 1920))
        pendencia, = [d for d in atual["decididos"] if "90" in d["motivo"]]
        self.assertEqual((pendencia["decisao"], pendencia["valor"]), ("a decidir", 160))
        self.info["decisoes"] = [dict(id=pendencia["id"], decisao="alterar", novo_valor=90,
                                     justificativa="Conferido", valor_robo=160, rev=2)]
        self.assertEqual(self.montar(self.ler(160))[2], 1080)
        self.assertEqual(self.montar(self.ler(161))[2], 1932)
        self.info.pop("decisoes")
        next(iter(self.info["devolucoes"][0]["itens"].values())).pop("base_quant")
        wb, _, total = self.montar(self.ler(160))
        self.assertEqual(total, 1080)
        self.assertIn("sem medição", wb["ORIGEM"]["E2"].value)

    def test_03_unidades_equivalentes(self):
        for un in ("m²", "m^2"):
            _, r, total = self.montar(self.ler(50, "m²", un))
            self.assertEqual(total, 600)
            item, = r["itens"]
            self.assertEqual((item["quant"], len(item["origens"])), (50, 2))

    def test_04_bdi_so_do_ramo(self):

        def preco(codigo):
            dados = {"GOINFRA": T.indice_goinfra(MES)}
            return O.oficial_do_item(dados, "GOINFRA REF.", codigo, "onerado")[0][0]

        T._gravar_indice("GOINFRA_INFRA", MES, {"onerado": {"servico": {"40470": [120, "Piso", "m2"]}}})
        self.assertEqual(preco("40470"), 120)
        T._gravar_indice("GOINFRA_PROJETOS", MES, {"onerado": {"servico": {"P1": [120, "Projeto", "m2"]}},
                                                  "_bdi": {"onerado": .2}})
        self.assertEqual((preco("40470"), preco("P1")), (120, 100))

    def test_05_nova_tentativa_goinfra(self):
        arqs = [dict(arquivo=a, mes=MES, grupo="infra") for a in ("SERVICOS.xls", "MATERIAL.xls")]
        T._gravar_json(T.DL / "manifest.json", {"goinfra": {"mes": {"infra": MES}, "arquivos": arqs}})
        meta = dict(mes=MES, regime="onerado", bdi=None)
        with patch.object(T, "converter_xlsx", side_effect=["s", None, "s", "m"]), \
                patch.object(T, "ler_goinfra", side_effect=lambda x: (meta, {x: [120 if x == "s" else 25]})), \
                patch.object(T, "_indexar_extras", return_value=[]):
            self.assertTrue(T.processar_pendentes()["erros"])
            self.assertEqual(T.indice("GOINFRA_INFRA", MES)["onerado"]["servico"]["s"][0], 120)   # o lido já serve
            self.assertFalse(T.processar_pendentes()["erros"])
        d = T.indice("GOINFRA_INFRA", MES)["onerado"]
        self.assertEqual((d["servico"]["s"][0], d["material"]["m"][0]), (120, 25))

    def test_06_revisao_sicro(self):
        x = self.p / "GO Relatório Sintético de Composições.xlsx"

        def baixar(dest):
            wb = Workbook()
            wb.active.append(["Código", "Descrição", "Unidade", "Custo"])
            wb.active.append(["1234567", "Piso", "m2", valor])
            wb.save(x)
            wb.close()
            a = dict(tipo="obras", mes=MES, revisado=rev, url=url, extraidos=[str(x)])
            return dict(mes={"obras": MES}, arquivos=[a])

        with patch.object(T, "organizar_como_gercon"):
            for rev, url, valor, novidades in ((False, "a", 10, 1), (True, "a", 25, 1),
                                               (True, "b", 30, 1), (True, "b", 30, 0)):
                ed = dict(mes=MES, revisado=rev, urls=[url])
                with patch.dict(T.FONTES, sicro=(lambda: {"obras": ed}, baixar)):
                    r = T.atualizar(["sicro"])
                self.assertFalse(r["erros"])
                self.assertEqual(T.indice("SICRO", MES)["onerado"]["composicao"]["1234567"][0], valor)
                self.assertEqual(len(r["novidades"]), novidades)

    def test_07_consultas_simultaneas(self):
        barreira, thread, indice = Barrier(2, timeout=5), local(), T.indice

        def consultar(fonte, mes):
            d = indice(fonte, mes)
            if not hasattr(thread, "consultou"):
                thread.consultou = True
                barreira.wait()
            return d

        x = self.p / "SINAPI_Referência.xlsx"
        wb = Workbook()
        wb.active.title = "ISD"
        wb.active["B11"], wb.active["N11"] = 101, 12
        wb.save(x)
        wb.close()
        pacote = dict(mes=MES, arquivos=[{"extraidos": [str(x)]}])
        with patch.dict(os.environ, JASEI_ORCAMENTO_LOCAL="0"), patch.object(T, "indice", consultar), \
                patch.object(T, "baixar_sinapi", return_value=pacote) as req, ThreadPoolExecutor(2) as pool:
            resultados = list(pool.map(T.garantir_sinapi, [MES, MES]))
        self.assertEqual(req.call_count, 1)
        self.assertEqual([d["onerado"]["insumo"]["101"][0] for d in resultados], [12, 12])

    def test_08_parcela_divergente_com_saldo(self):
        base = dict(descricao="Piso", grupo="Piso", bloco="A", un="m²", localizacao="Sala A", linha="1", pagina=1)
        a = dict(base, id="a", documento="043", tipo="parcela", memoria="piso", operacao="produto",
                 operandos=["2", "3"], valor="7")
        b = dict(base, id="b", documento="034", tipo="residual", coluna="saldo", valor="30")
        r = L._conciliar_escopo([a, b], {"saldo": True})
        self.assertEqual(r["servicos"][0]["quant"], 30)
        self.assertEqual([v["quant"] for v in r["divergencias"][0]["valores"]], [6, 7])

    def test_09_decisao_no_mapa(self):
        self.info["data_edital"] = "2026-04-18"
        lev = self.ler(50)
        wb, r, _ = self.montar(lev, False)
        self.assertIsNone(r["cotacoes"][0]["preco"])
        ws = wb["Mapa"]
        cab = [c.value for c in ws[1]]
        self.assertIn(N.DECISAO_REFERENCIA_MAPA, cab)
        ws.cell(2, cab.index(N.DECISAO_REFERENCIA_MAPA) + 1, "manter")
        for i in (13, 14):
            ws.cell(2, i, "Ausência registrada")
        for k, v in dict(parametro="III", documento="Contrato 10", preco=80, data="2026-03-01",
                         acesso="2026-04-10", memoria="Preço vigente conforme aditivo.").items():
            ws.cell(2, cab.index(N.CAMPOS_COMPLEMENTARES[k]) + 1, v)
        self.devolver(wb, r)
        _, atual, total = self.montar(lev, False)
        self.assertEqual((atual["cotacoes"][0]["preco"], total), (80, 4800))

    def test_10_justificativa_literal(self):
        wb = Workbook()
        self.addCleanup(wb.close)
        cot = dict(tipo="servico", especificacao="Piso", un="m²", referencia_item="P1")
        chave = next(k for k, v in N.CAMPOS_MAPA.items() if v == "Justificativa técnica")
        cot[chave] = "=1+1"
        N.escrever_mapa(wb, {"a": cot})
        c = wb["Mapa"].cell(2, N.titulos_mapa().index("Justificativa técnica") + 1)
        self.assertEqual((c.value, c.data_type), ("=1+1", "s"))

    def test_11_encargos_ausentes(self):
        rel = "6-SINAPI/SINAPI_2024_06"
        p = T.PASTA_UNIDADE / rel
        sintetico_sinapi(p / "SINTETICO.xlsx", "ENCARGOS SOCIAIS SOBRE PREÇOS DA MÃO-DE-OBRA", [(88316, "Servente", 21)])
        insumos_sinapi(p / "INSUMOS.xlsx", "ENCARGOS SOCIAIS", [(38605, "Abertura", 180)])
        for fonte in ("SINAPI", "SINAPI_CIVIL"):
            d = U._ler_edicao(fonte, T.PASTA_UNIDADE, rel, "2024-06")
            self.assertEqual(d["onerado"]["composicao"]["88316"][0], 21)
            self.assertNotIn("38605", d["onerado"].get("insumo", {}))
            self.assertTrue(any("INSUMOS" in a for a in d["_falhas"] + d["_alertas"]))
