"""Planilhas civis com fontes mínimas e recálculo local."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
import unittest
from unittest.mock import patch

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

    def test_matriz_reabre_quando_muda_conjunto_de_documentos(self):
        def decisao(matrizes, decisoes):
            info = {"origem_recurso": {"tipo": "sem_uniao", "matriz_riscos": matrizes},
                    "decisoes": decisoes}
            _, _, registros, _, _ = C._preparar({}, [self.grupo], info, self.base)
            return registros["matriz-riscos"]

        inicial = decisao(["099"], [])
        aceita = {**inicial, "decisao": "manter", "justificativa": "Conferida matriz 099"}
        self.assertEqual(decisao(["099"], [aceita])["decisao"], "manter")
        nova = decisao(["099", "100"], [aceita])
        self.assertEqual(nova["decisao"], "a decidir")
        self.assertFalse(nova.get("justificativa"))
        self.assertIn("100", nova["motivo"])

    def test_conferencia_final_rejeita_aba_ou_decisao_documental_excluida(self):
        import json
        import sei_montagem as M

        planilhas = {}
        for papel in M.PAPEIS:
            alvo = self.pasta / f"{papel}.xlsx"
            planilhas[papel] = alvo
            with closing(Workbook()) as wb:
                wb.remove(wb.active)
                for nome in (("Memorial",) if papel == "memoria" else C.ABAS_PDF):
                    wb.create_sheet(nome)
                C._identificacao(wb, self.info["numero"], papel, 1, "lote")
                if papel != "memoria":
                    orc = wb["Orçamento"]
                    orc["A3"], orc["K3"], orc["L3"] = "s1", 80, "normal"
                    orc["E4"], orc["K4"] = "TOTAL GERAL", 80
                    wb["ABC"]["C2"], wb["ABC"]["C3"] = 80, 80
                    wb["Cronograma"]["A2"] = "Bloco"
                    decisoes = wb.create_sheet("DECISÕES")
                    decisoes.append(["ID", "Descrição", "Motivo", "Decisão", "Justificativa"])
                    decisoes.append(["art-orcamento", None, None, "manter", "Documento 41"])
                    decisoes.append(["matriz-riscos", None, None, "manter", "Documento 42"])
                    decisoes.append(["escolha-1", None, None, "manter", None, None, None, None, "s1", True])
                wb.save(alvo)
        (self.pasta / "resultado.json").write_text(json.dumps({
            "modalidade": C.MODALIDADE, "numero": self.info["numero"], "rev": 1, "lote": "lote",
            "decididos": [{"id": "art-orcamento"}, {"id": "matriz-riscos"},
                          {"id": "escolha-1", "decisao": "manter"}],
        }))
        originais = {papel: planilhas[papel].read_bytes() for papel in ("onerado", "desonerado")}
        with patch.object(M, "recalcular", side_effect=lambda arquivo: arquivo):
            self.assertEqual(C.conferir_final_civil(planilhas)["erros"], 0)
            for linha, esperado in ((4, "escolha-1"), (3, "matriz-riscos"),
                                    (2, "art-orcamento"), (None, "DECISÕES")):
                with self.subTest(ausente=esperado):
                    for papel in ("onerado", "desonerado"):
                        planilhas[papel].write_bytes(originais[papel])
                        with closing(load_workbook(planilhas[papel])) as wb:
                            if linha is None:
                                del wb["DECISÕES"]
                            else:
                                wb["DECISÕES"].delete_rows(linha)
                            wb.save(planilhas[papel])
                    conferencia = C.conferir_final_civil(planilhas)
                    self.assertEqual(conferencia["erros"], 2)
                    self.assertTrue(all(esperado in msg for msg in conferencia["mensagens"]))
            for celula, valor in (("J4", False), ("J4", "Não"), ("D4", "alterar"), ("D4", "retirar")):
                with self.subTest(celula=celula, valor=valor):
                    for papel in ("onerado", "desonerado"):
                        planilhas[papel].write_bytes(originais[papel])
                        with closing(load_workbook(planilhas[papel])) as wb:
                            wb["DECISÕES"][celula] = valor
                            wb.save(planilhas[papel])
                    conferencia = C.conferir_final_civil(planilhas)
                    self.assertEqual(conferencia["erros"], 2, conferencia)
                    self.assertTrue(all("pendência(s) em Decisões" in m for m in conferencia["mensagens"]))

    def test_pdf_civil_mantem_mapa_referenciado(self):
        import sei_montagem as M

        planilhas = {}
        for papel in M.PAPEIS:
            with closing(Workbook()) as wb:
                wb.active.title = "Orçamento"
                wb.active["A1"] = "=Mapa!F2"
                wb.create_sheet(C.IDENTIFICACAO)
                wb.create_sheet("Mapa")["F2"] = 32
                planilhas[papel] = self.pasta / f"{papel}.xlsx"
                wb.save(planilhas[papel])

        def exportar(arquivo, saida):
            with closing(load_workbook(arquivo)) as wb:
                self.assertEqual(wb["Mapa"]["F2"].value, 32)
                self.assertEqual(wb["Orçamento"]["A1"].value, "=Mapa!F2")
            return saida

        with patch("sei_orcamento.exportar_pdf", side_effect=exportar):
            self.assertEqual(len(M.pdfs(self.pasta, planilhas)), 3)

    def test_grupos_equivalentes_e_memorial_de_itens_vigentes(self):
        segundo = {**self.item, "id": "s2", "bloco": None, "grupo": "Elétrica"}
        primeiro = {**self.item, "bloco": "Geral", "grupo": "ELETRICA"}
        info = {"origem_recurso": {"tipo": "sem_uniao"}}
        itens, *_ = C._preparar({}, [{**self.grupo, "itens": [primeiro, segundo]}], info, self.base)
        self.assertEqual(len({(i["bloco"], i["grupo"]) for i in itens}), 1)
        with closing(Workbook()) as wb:
            ws = C._memorial(wb, {"servicos": [primeiro, segundo]}, [itens[1]])
            self.assertEqual({row[0] for row in list(ws.values)[1:]}, {"s2"})

    def test_competencia_bdi_aceita_abreviatura_e_mes_ano(self):
        self.assertEqual(C._mes_da_pasta("AGO_2026"), "2026-08")
        self.assertEqual(C._mes_da_pasta("08-2026"), "2026-08")
        pasta = self.pasta / "AGO_2026"
        pasta.mkdir()
        with closing(Workbook()) as wb:
            ws = wb.active
            ws.title = "BDI Desonerado P.U."
            ws["G24"], ws["H24"] = "CPRB", 0.045
            ws["F26"], ws["H26"] = "BDI DESONERADO", 1.27
            ws["N26"], ws["P26"] = "BDI REDUZIDO DESONERADO", 1.23
            wb.save(pasta / "Demonstrativo.xlsx")
        dados = C.ler_bdi_civil(self.pasta, "2026-08", "desonerado", "P.U.")
        self.assertIn(["CPRB", 0.045, "H24"], dados["parametros"])

    def test_checagem_final_rejeita_escopo_e_documentacao_em_aberto(self):
        alvo = self.pasta / "conferencia.xlsx"
        with closing(Workbook()) as wb:
            wb.remove(wb.active)
            for nome in C.ABAS_PDF:
                wb.create_sheet(nome)
            C._identificacao(wb, self.info["numero"], "onerado", 1, "lote")
            orc = wb["Orçamento"]
            orc["A3"], orc["K3"], orc["L3"] = "s1", 80, "normal"
            orc["E4"], orc["K4"] = "TOTAL GERAL", 80
            wb["ABC"]["C2"], wb["ABC"]["C3"] = 80, 80
            wb["Cronograma"]["A2"] = "Bloco"
            decisoes = wb.create_sheet("DECISÕES")
            decisoes["A1"] = "ID"
            decisoes.append(["art-orcamento", None, None, "a decidir"])
            decisoes.append(["apoio-equipe", None, None, "a decidir"])
            wb.save(alvo)
            dados = C._checagem(alvo, "onerado", exigir_documentacao=True)
            self.assertEqual(dados["pendencias_escopo"], 2)
            decisoes["D2"], decisoes["E2"] = "manter", "ART registrada no documento 41"
            decisoes.delete_rows(3)
            wb.save(alvo)
        self.assertEqual(C._checagem(alvo, "onerado", exigir_documentacao=True)["pendencias_escopo"], 0)

    def test_checagem_final_rejeita_confirmacao_legada_sem_evidencia_oficial(self):
        alvo = self.pasta / "confirmacao.xlsx"
        escolha = {**self._sugerir_codigo(), "referencia": dict(self.item["referencia"])}
        evidencia_antiga = escolha.pop("evidencia_escolha")
        escolha["referencia"]["descricao"] = "Equipamento fornecido somente para área externa"
        revisao = {"modalidade": C.MODALIDADE, "numero": self.info["numero"], "rev": 1, "lote": "lote",
                   "decididos": [escolha]}
        with closing(Workbook()) as wb:
            wb.remove(wb.active)
            for nome in C.ABAS_PDF:
                wb.create_sheet(nome)
            C._identificacao(wb, revisao["numero"], "onerado", revisao["rev"], revisao["lote"])
            orc = wb["Orçamento"]
            orc["A3"], orc["K3"], orc["L3"] = "s1", 80, "normal"
            orc["E4"], orc["K4"] = "TOTAL GERAL", 80
            wb["ABC"]["C2"], wb["ABC"]["C3"] = 80, 80
            wb["Cronograma"]["A2"] = "Bloco"
            decisoes = wb.create_sheet("DECISÕES")
            decisoes.append(["ID"])
            decisoes.append(["art-orcamento", None, None, "manter", "ART no documento 41"])
            decisoes.append(["escolha-1", None, None, "manter", None, None, None, None, "s1", True])
            wb.save(alvo)
        self.assertEqual(C._checagem(alvo, "onerado", exigir_documentacao=True, revisao=revisao)
                         ["pendencias_escopo"], 1)
        for evidencia, pendencias in ((evidencia_antiga, 1), (C.evidencia_escolha(escolha["referencia"]), 0)):
            with self.subTest(evidencia=evidencia):
                escolha["evidencia_escolha"] = evidencia
                self.assertEqual(C._checagem(alvo, "onerado", exigir_documentacao=True, revisao=revisao)
                                 ["pendencias_escopo"], pendencias)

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

    def _sugerir_codigo(self):
        escolha = {"confianca": "alta", "justificativa": "Fornecimento na mesma unidade."}
        self.item.update(estado="sugerido", escolha=escolha, decisao_id="escolha-1")
        self.item["referencia"].update(descricao="Equipamento fornecido", un="un", descricao_truncada=True)
        self.grupo["decididos"].append({
            "id": "escolha-1", "servico_id": "s1", "servico": self.item,
            "motivo": "Confira o código escolhido automaticamente", "escolha": escolha,
            "referencia": self.item["referencia"],
        })
        return {"id": "escolha-1", "decisao": "manter", "valor_robo": 2,
                "evidencia_escolha": C.evidencia_escolha(self.item["referencia"])}

    def test_codigo_sugerido_marcado_no_orcamento_e_incluido_no_total(self):
        confirmacao = self._sugerir_codigo()
        for gravadas, estado, marca in (
            ([], "sugerido", "Código sugerido"),
            ([confirmacao], "confirmado", "Código confirmado"),
        ):
            with self.subTest(estado=estado):
                info = {**self.info, "origem_recurso": {"tipo": "sem_uniao"}, "decisoes": gravadas}
                itens, comps, decisoes, cotacoes, _ = C._preparar({}, [self.grupo], info, self.base)
                self.assertEqual(itens[0]["estado"], estado)
                with closing(Workbook()) as wb:
                    _, _, _, total, completo = C._orcamento(
                        wb, itens, comps, decisoes, cotacoes, {}, "onerado", info, self.bdi["onerado"])
                    self.assertTrue(completo)
                    self.assertEqual(total, Decimal("24.02"))
                    self.assertEqual(wb["Orçamento"]["H4"].value, Decimal("10.12"))
                    self.assertIn(marca, wb["Orçamento"]["N4"].value)

    def test_juntada_exige_confirmar_codigo_sugerido(self):
        import sei_montagem as M

        confirmacao = self._sugerir_codigo()
        info = {**self.info, "equipe": [{"descricao": "Encarregado", "pessoas": 1, "horas_por_mes": 20}],
                "canteiro": [{"descricao": "Locação de contêiner", "unidades": 1}]}
        apoios, faltas = C.servicos_de_apoio(info)
        self.assertFalse(faltas)
        for apoio in apoios:
            self.grupo["itens"].append({**apoio, "custos": {"onerado": 50, "desonerado": 45},
                                        "bdi_tipo": "normal"})
        art = {"id": "art-orcamento", "decisao": "manter", "justificativa": "ART no documento 41"}

        pendente = self.montar(1, **info, decisoes=[art])
        self.assertFalse(pendente["comparaveis"])
        self.assertIsNone(pendente["vantajoso"])
        sugestao = next(d for d in pendente["decididos"] if d["id"] == "escolha-1")
        self.assertTrue(sugestao["exige_confirmacao"])
        self.assertEqual(sugestao["decisao"], "a decidir")
        item = next(i for i in pendente["itens"] if i["id"] == "s1")
        self.assertEqual((item["estado"], item["quant"]), ("sugerido", 2))
        bloqueio = M.conferir_final(pendente["planilhas"])
        self.assertTrue(bloqueio["coerentes"], bloqueio)
        self.assertEqual(bloqueio["erros"], 2, bloqueio)
        self.assertTrue(all("1 pendência(s) em Decisões" in m for m in bloqueio["mensagens"]))

        confirmada = self.montar(2, **info, decisoes=[art, confirmacao])
        self.assertTrue(confirmada["comparaveis"])
        self.assertEqual(confirmada["total_onerado"], pendente["total_onerado"])
        self.assertEqual(confirmada["total_desonerado"], pendente["total_desonerado"])
        liberacao = M.conferir_final(confirmada["planilhas"])
        self.assertTrue(liberacao["coerentes"], liberacao)
        self.assertEqual(liberacao["erros"], 0, liberacao)

    def test_escolha_preserva_medicao_legada_com_precedencia_sem_confirmar_codigo(self):
        confirmacao = self._sugerir_codigo()
        legada = {"id": "escolha-1", "decisao": "alterar", "novo_valor": 7,
                  "justificativa": "Medição corrigida", "rev": 2, "valor_robo": 2}
        for revisao, gravada, quant, justificativa, estado, decisao in (
            (1, legada, 7, "Medição corrigida", "sugerido", "a decidir"),
            (3, legada, 9, "Devolução", "sugerido", "a decidir"),
            (1, {**confirmacao, "correcao_quantidade": legada}, 7, "Medição corrigida", "confirmado", "manter"),
        ):
            with self.subTest(revisao=revisao, decisao=decisao):
                devolucao = {"papel": "onerado", "rev": revisao, "cotacoes": {}, "itens": {
                    "s1": {"base": C._base_item(self.item), "campos": {"quant": 9, "justificativa": "Devolução"}},
                }}
                info = {"origem_recurso": {"tipo": "sem_uniao"}, "decisoes": [gravada], "devolucoes": [devolucao]}
                itens, _, decisoes, _, _ = C._preparar({}, [self.grupo], info, self.base)
                self.assertEqual((itens[0]["quant"], itens[0]["justificativa"], itens[0]["estado"]),
                                 (quant, justificativa, estado))
                self.assertEqual(decisoes["escolha-1"]["decisao"], decisao)
                self.assertEqual(decisoes["escolha-1"]["valor"], 2)
                self.assertEqual(decisoes["escolha-1"]["quantidade_revisada"], quant)

    def test_confirmacao_reabre_quando_muda_evidencia_da_mesma_referencia(self):
        confirmacao = self._sugerir_codigo()
        original = dict(self.item["referencia"])
        for mudanca, esperado in (
            ({"descricao": "  EQUIPAMENTO   fornecido "}, "manter"),
            ({"descricao": "Equipamento fornecido somente para área externa"}, "a decidir"),
            ({"un": "m"}, "a decidir"),
            ({"descricao_truncada": False}, "a decidir"),
        ):
            with self.subTest(mudanca=mudanca):
                self.item["referencia"].update({**original, **mudanca})
                info = {"origem_recurso": {"tipo": "sem_uniao"}, "decisoes": [confirmacao]}
                itens, _, decisoes, _, _ = C._preparar({}, [self.grupo], info, self.base)
                self.assertEqual(decisoes["escolha-1"]["decisao"], esperado)
                self.assertEqual(itens[0]["estado"], "confirmado" if esperado == "manter" else "sugerido")

    def test_correcao_de_escolha_cai_quando_muda_medicao_de_origem(self):
        confirmacao = self._sugerir_codigo()
        correcao = {"id": "escolha-1", "decisao": "alterar", "valor_robo": 2,
                    "novo_valor": 7, "justificativa": "Medição corrigida"}
        for gravada in (correcao, {**confirmacao, "correcao_quantidade": correcao}):
            for medicao, esperado in ((Decimal("2.04"), 7), (20, 20)):
                with self.subTest(decisao=gravada["decisao"], medicao=medicao):
                    self.item["quant"] = medicao
                    info = {"origem_recurso": {"tipo": "sem_uniao"}, "decisoes": [gravada]}
                    itens, _, decisoes, _, _ = C._preparar({}, [self.grupo], info, self.base)
                    self.assertEqual(itens[0]["quant"], esperado)
                    decisao = decisoes["escolha-1"]
                    if medicao == 20:
                        self.assertEqual((itens[0]["estado"], decisao["decisao"]), ("sugerido", "a decidir"))
                        self.assertNotIn("quantidade_revisada", decisao)
                    else:
                        self.assertEqual(decisao["quantidade_revisada"], 7)
                        self.assertEqual(decisao["decisao"], "manter" if gravada["decisao"] == "manter" else "a decidir")

    def test_reaplica_pesquisa_devolvida_com_assinatura_anterior_ao_truncamento(self):
        from sei_composicao_edificacao import _referencia_recortada

        ref = _referencia_recortada({**self.item["referencia"], "descricao": "Insumo", "un": "un"})
        legado = {k: v for k, v in ref.items() if k != "descricao_truncada"}
        regimes = ["onerado"]
        self.grupo["cotacoes"] = [{"id": "ct", "tipo": "servico", "referencia": ref, "regimes": regimes,
                                   "servicos": ["s1"]}]
        pesquisa = {"pesquisa": {"I": "Pesquisa oficial registrada no documento 23"},
                    "complementar": {"parametro": "II", "preco": 42, "data": "2026-09-01",
                                     "documento": "24", "acesso": "2026-09-02 10:00"}}
        info = {"origem_recurso": {"tipo": "sem_uniao"}, "data_edital": "2026-12-09", "devolucoes": [
            {"papel": "onerado", "rev": 1, "itens": {}, "cotacoes": {"ct": pesquisa}},
        ]}
        for referencia_assinada in (legado, {**legado, "descricao_truncada": True},
                                    {**legado, "descricao_truncada": False}):
            pesquisa["base_pesquisa"] = C.assinatura([referencia_assinada, regimes, "sem_uniao", self.base])
            for campos, reaplica in (({"descricao_truncada": False}, True), ({"descricao_truncada": True}, True),
                                     ({"descricao": "Insumo com outra especificação"}, False)):
                with self.subTest(referencia_assinada=referencia_assinada, campos=campos):
                    self.grupo["cotacoes"][0]["referencia"] = {**ref, **campos}
                    _, _, _, cotacoes, _ = C._preparar({}, [self.grupo], info, self.base)
                    self.assertEqual(cotacoes["ct"].get("origem") == "Devolução onerado R1", reaplica)
                    self.assertEqual(cotacoes["ct"]["preco"], 42 if reaplica else None)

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
        mapa = w["Mapa"]
        colunas = {c.value: c.column for c in mapa[1]}
        campos = {"Composição analítica": "1 un do insumo", "Justificativa técnica": "Especificação do projeto"}
        for parametro in ("I", "II", "III", "IV"):
            campos[f"Pesquisa {parametro}: documento e motivo da ausência/inadequação"] = f"Busca {parametro} registrada"
        for n in range(1, 4):
            campos.update({f"Fornecedor {n}": f"Empresa {n}", f"Justificativa da escolha {n}": "Atende ao objeto",
                           f"Data {n}": "2026-09-01", f"Preço {n}": 5,
                           f"Documento de origem / solicitação {n}": f"doc-{n}"})
        for campo, valor in campos.items():
            mapa.cell(2, colunas[campo], valor)
        arquivo = self.pasta / "devolvida.xlsx"
        w.save(arquivo)
        w.close()
        devolucao = C.ler_devolucao_civil(arquivo, r)
        r = self.montar(2, grupos=grupos, devolucoes=[devolucao], data_edital="2026-12-09")
        self.assertEqual([i["custos"]["onerado"] for i in r["itens"]], [10, 15])
        self.assertEqual([i["custos"]["desonerado"] for i in r["itens"]], [10, 15])
        self.assertEqual(r["conferencia"]["onerado"]["abc"], r["total_onerado"])
        self.assertIsNone(r["vantajoso"])

    def test_jpr_art_bdi_verba_e_reajuste(self):
        from sei_normas_edificacao import AVISO_ORIGEM_NAO_CONFIRMADA

        self.bdi["onerado"]["parametros"] = [["ISS", .02, "H1"], ["Administração Central", .05, "H2"]]
        self.bdi["desonerado"]["parametros"] = [["ISS", .04, "H1"], ["Administração Central", .05, "H2"]]
        self.grupo["itens"].append(dict(self.item, id="v1", un="vb", descricao="Verba para instalações"))
        r = self.montar(origem_recurso={"tipo": "nao_identificado"})
        jpr = Path(r["justificativa_preco_referencial"])
        self.assertEqual(jpr.parent, self.pasta / "R1")
        texto = jpr.read_text(encoding="utf-8")
        self.assertEqual(r["origem_recurso"]["tipo"], "nao_confirmado")
        self.assertIn(AVISO_ORIGEM_NAO_CONFIRMADA, r["alertas"])
        self.assertIn(AVISO_ORIGEM_NAO_CONFIRMADA, texto)
        self.assertNotIn("origem-recurso", {d["id"] for d in r["decididos"]})
        for trecho in ("Valor por bloco", "SINAPI", "BDI e encargos", "Declaração de compatibilidade", "____"):
            self.assertIn(trecho, texto)
        self.assertEqual({i["id"] for i in r["itens"]}, {"s1"})
        self.assertTrue(any("verba" in d["motivo"].lower() for d in r["decididos"]))
        self.assertTrue(any("ART" in d["motivo"] for d in r["decididos"]))
        self.assertTrue(any("só pelo ISS" in a for a in r["alertas"]))
        from jasei.unidades.gercon import texto_orcamento
        self.assertIn("índice de reajuste", texto_orcamento(self.info["numero"], r))
        w = load_workbook(r["planilhas"]["onerado"])
        self.addCleanup(w.close)
        self.assertEqual(w["Orçamento"]["N2"].value, "Fonte do preço unitário")
        self.assertIn("SINAPI", w["Orçamento"]["N4"].value)

    def test_devolucao_nao_eleva_custo_sinapi(self):
        self.item["referencia"]["precos"] = dict(self.item["custos"])
        r = self.montar(origem_recurso={"tipo": "uniao"})
        arquivo = self.pasta / "devolvida.xlsx"
        w = load_workbook(r["planilhas"]["onerado"])
        w["Orçamento"]["H4"] = 12
        w["Orçamento"]["M4"] = "Aumentar preço"
        w.save(arquivo)
        w.close()
        with self.assertRaisesRegex(ValueError, "mediana"):
            C.ler_devolucao_civil(arquivo, r)

    def test_preco_excepcional_exige_memoria_e_aprovacao(self):
        r = self.montar()
        arquivo = self.pasta / "devolvida.xlsx"
        w = load_workbook(r["planilhas"]["onerado"])
        w["Orçamento"]["H4"] = 10
        w["Orçamento"]["M4"] = "Ajuste motivado"
        w.save(arquivo)
        with self.assertRaisesRegex(ValueError, "memória e aprovação"):
            C.ler_devolucao_civil(arquivo, r)
        w["Orçamento"]["P4"] = "Cálculo no documento 9"
        w["Orçamento"]["Q4"] = "Aprovação no documento 10"
        w.save(arquivo)
        w.close()
        dev = C.ler_devolucao_civil(arquivo, r)
        self.assertEqual(dev["itens"]["s1"]["campos"]["preco_revisado"], 10)

    def test_metodo_cotacao_varia_com_dispersao_e_excecao(self):
        from sei_normas_edificacao import avaliar_cotacao
        cot = {"pesquisa": dict.fromkeys(("I", "II", "III", "IV"), "Pesquisa documentada"),
               "composicao": "Composição", "justificativa_tecnica": "Justificativa técnica",
               "fornecedores": [{"fornecedor": f"Empresa {i}", "justificativa": "Objeto compatível",
                                "documento": f"doc{i}", "data": "2026-10-01", "preco": preco}
                               for i, preco in enumerate((10, 11, 15))]}
        self.assertIsNone(avaliar_cotacao(cot, "2026-12-09")["preco"])
        cot["fornecedores"][2].update(decisao_preco="manter", analise_preco="Preço conferido com o escopo")
        self.assertEqual(avaliar_cotacao(cot, "2026-12-09")["preco"], 12)
        cot["fornecedores"][2]["decisao_preco"] = "excluir"
        self.assertIsNone(avaliar_cotacao(cot, "2026-12-09")["preco"])
        cot.update(justificativa_excecao="Fornecedores adicionais não atendem à especificação",
                   aprovacao_excecao="Aprovação doc. 9")
        self.assertEqual(avaliar_cotacao(cot, "2026-12-09")["preco"], 10)

    def test_mapa_cotacao_tres_fornecedores_prazos_e_mediana(self):
        from sei_normas_edificacao import avaliar_cotacao
        cotacao = {"id": "c1", "tipo": "servico", "preco": None, "especificacao": self.item["descricao"],
                   "un": "un", "regimes": list(self.bdi), "servicos": ["s1"], "referencia": {},
                   "pesquisa": {"I": "Consulta ao SINAPI sem referência adequada", "II": "", "III": "", "IV": ""},
                   "composicao": "1 h de trabalho", "justificativa_tecnica": "Objeto singular"}
        self.grupo["cotacoes"] = [cotacao]
        self.item.update(custos={}, cotacoes=["c1"], referencia={})
        r = self.montar(origem_recurso={"tipo": "uniao"}, data_edital="2026-12-09")
        w = load_workbook(r["planilhas"]["onerado"])
        self.addCleanup(w.close)
        cabecalho = next(w["Mapa"].values)
        for n in range(1, 4):
            self.assertIn(f"Fornecedor {n}", cabecalho)
        fornecedores = [{"fornecedor": str(i), "justificativa": "Atende à especificação", "documento": f"doc-{i}",
                         "data": data, "preco": preco} for i, (data, preco) in
                        enumerate([("2026-06-08", 100), ("2026-06-09", 10), ("2026-07-01", 12)])]
        cotacao["fornecedores"] = fornecedores
        self.assertIsNone(avaliar_cotacao(cotacao, "2026-12-09")["preco"])
        self.assertEqual(r["cotacoes_abertas"], 1)
        cotacao["pesquisa"].update(II="Busca documentada II", III="Busca documentada III", IV="Busca documentada IV")
        r = avaliar_cotacao(cotacao, "2026-12-09")
        self.assertIsNone(r["preco"])
        self.assertTrue(any("6 meses" in alerta for alerta in r["alertas"]))
        fornecedores[0]["data"] = "2026-06-09"
        for fornecedor in fornecedores:
            fornecedor.update(decisao_preco="manter", analise_preco="Escopo e condições conferidos")
        self.assertEqual(avaliar_cotacao(cotacao, "2026-12-09")["preco"], 12)

    def test_pendencia_de_escopo_ou_bdi_bloqueia_vantajoso_e_juntada(self):
        self.grupo["decididos"] = [{
            "id": "dec-gen", "servico_id": "s_gen",
            "servico": {**self.item, "id": "s_gen", "un": "cj", "descricao": "Conjunto de bombas"},
            "motivo": "Serviço ou unidade genérica requer decisão",
        }]
        r = self.montar()
        self.assertFalse(r["comparaveis"])
        self.assertIsNone(r["vantajoso"])
        self.assertGreater(C.conferir_final_civil(r["planilhas"])["erros"], 0)

        r_ret = self.montar(2, decisoes=[{"id": "dec-gen", "decisao": "retirar", "justificativa": "Excluído"}])
        self.assertFalse(r_ret["comparaveis"])
        self.assertIsNone(r_ret["vantajoso"])
        self.assertGreater(C.conferir_final_civil(r_ret["planilhas"])["erros"], 0)
        self.assertIn("apoio-equipe", {d["id"] for d in r_ret["decididos"]})

        self.grupo["decididos"] = []
        self.item["descricao"] = "Fornecimento de material elétrico"
        r_bdi = self.montar(3)
        self.assertFalse(r_bdi["comparaveis"])
        self.assertIsNone(r_bdi["vantajoso"])
        self.assertGreater(C.conferir_final_civil(r_bdi["planilhas"])["erros"], 0)

    def test_ordem_entre_decisao_e_devolucao_por_revisao_e_confirmacao(self):
        self.grupo["decididos"] = [{"id": "d1", "servico_id": "s1", "servico": self.item, "motivo": "Conferir"}]
        dec_r1 = {"id": "d1", "decisao": "alterar", "novo_valor": 8, "justificativa": "Medido 8 na R1",
                  "rev": 1, "quando": "2026-12-09T10:00:00", "valor_robo": 2}
        r2 = self.montar(2, decisoes=[dec_r1])
        self.assertEqual(r2["itens"][0]["quant"], 8)
        arq = self.pasta / "dev_r2.xlsx"
        w = load_workbook(r2["planilhas"]["onerado"])
        w["Orçamento"]["G4"] = 10
        w["Orçamento"]["M4"] = "Ajustado para 10 na R2"
        w.save(arq)
        w.close()
        dev_r2 = C.ler_devolucao_civil(arq, r2)
        dev_r2["quando"] = "2026-12-09T11:00:00"
        r3 = self.montar(3, decisoes=[dec_r1], devolucoes=[dev_r2])
        self.assertEqual(r3["itens"][0]["quant"], 10)

        # Decisão posterior na R2 deve prevalecer sobre devolução da R1.
        r1 = self.montar(4)
        arq1 = self.pasta / "dev_r1.xlsx"
        w1 = load_workbook(r1["planilhas"]["onerado"])
        w1["Orçamento"]["G4"] = 7
        w1["Orçamento"]["M4"] = "Devolução R1"
        w1.save(arq1)
        w1.close()
        dev_r1 = C.ler_devolucao_civil(arq1, r1)
        dev_r1["rev"] = 1
        dev_r1["quando"] = "2026-12-09T10:00:00"
        dec_r2 = {"id": "d1", "decisao": "alterar", "novo_valor": 12, "justificativa": "Atualizado na R2",
                  "rev": 2, "quando": "2026-12-09T11:00:00", "valor_robo": 2}
        r5 = self.montar(5, decisoes=[dec_r2], devolucoes=[dev_r1])
        self.assertEqual(r5["itens"][0]["quant"], 12)

    def test_classificacao_bdi_precedencia_e_descricao_ambigua(self):
        self.assertEqual(C._tipo_bdi({"descricao": "Fornecimento de equipamentos instalados"}, None), "a decidir")
        self.assertEqual(C._tipo_bdi({"descricao": "Fornecimento de equipamento", "fornecimento_relevante": False}, None),
                         "normal")
        self.assertEqual(C._tipo_bdi({"descricao": "Fornecimento de equipamentos instalados",
                                      "fornecimento_relevante": True}, None), "reduzido")
        self.assertEqual(C._tipo_bdi({"descricao": "Instalação de tomada", "bdi_tipo": "reduzido"}, None), "reduzido")
        self.assertEqual(C._tipo_bdi({"descricao": "Fornecimento e instalação de tomada elétrica"}, None), "normal")
        self.assertEqual(C._tipo_bdi({"descricao": "Fornecimento de equipamento"}, None), "reduzido")

    def test_aba_origem_preserva_rastreabilidade_dos_itens(self):
        r = C.montar_edificacao(
            self.pasta / "R1",
            {"excluidas": [{"id": "ex1", "motivo": "Fora do escopo", "origem": "034:1:1"}]},
            [self.grupo], self.info, self.base, self.bdi,
        )
        w = load_workbook(r["planilhas"]["onerado"])
        self.addCleanup(w.close)
        linhas = list(w["ORIGEM"].values)
        self.assertEqual(linhas[0], ("Serviço ID", "Descrição", "Origem da quantidade", "Origem do preço", "Correção"))
        linha_s1 = next((row for row in linhas[1:] if row[0] == "s1"), None)
        self.assertIsNotNone(linha_s1)
        self.assertIn("123", str(linha_s1[3]))
        self.assertTrue(any(row[0] == "SINAPI" and row[1] == "Edição da referência" for row in linhas[1:]))
        self.assertTrue(any(row[0] == "ex1" for row in linhas[1:]))


class TestIdentidadeDecisaoBase(unittest.TestCase):
    def test_trocar_base_de_precos_muda_a_identidade(self):
        from sei_montagem import _vinculos_decisoes_normativas
        def linhas(tabela):
            return {"desonerado": {"DRENAGEM": [(9, "9.1", "Tubo DN 300", "m", tabela, "300", 10.0, "DRENAGEM!A9")]}}
        a = _vinculos_decisoes_normativas(linhas("SEINFRA base SINAPI"))[0]
        b = _vinculos_decisoes_normativas(linhas("SEINFRA base GOINFRA"))[0]
        self.assertNotEqual(a["desonerado", "DRENAGEM!A9"], b["desonerado", "DRENAGEM!A9"])
        self.assertEqual(a, _vinculos_decisoes_normativas(linhas("SEINFRA  base sinapi"))[0])
