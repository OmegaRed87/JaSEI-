"""Espera persistente, fronteiras entre etapas e publicação na rotina noturna."""
import json
from datetime import datetime, timedelta
from unittest.mock import Mock

import sei_unidades
from jasei import analise as AN, antigravity as AG, comandos as CM, nucleo as N, rotinas as RT
from test_ia_f4_fluxos import BaseF4, NUMERO, oferta
from dados_analise import cartao


PRIMEIRA = "26.18.000000002-1"
TERCEIRA = "26.18.000000003-1"
VIRADA = datetime(2026, 12, 10, 1)
NOITE = "noite 2026-12-09"
DENTRO_DA_ROTINA = AN.dentro_da_rotina
PAUSA = dict(ok=False, motivo="Teto de cota", espera_ate=VIRADA)


class NoiteF4(BaseF4):
    def setUp(self):
        super().setUp()
        self.consultar = self.mock(AN.piloto, "consultar", return_value=oferta())
        self.relogio = self.mock(RT, "datetime", wraps=datetime)
        self.relogio.now.return_value = VIRADA - timedelta(minutes=20)
        self.mock(N, "ROTINA_ATIVA", new=True)
        self.mock(N, "ROTINA_HORA", new="22:00")
        self.mock(N, "ROTINA_FIM", new="06:00")
        self.mock(N, "Painel", return_value=Mock(chat=1))
        self.mock(CM, "varredura_rodando", return_value=False)
        self.mock(N, "em_thread", side_effect=lambda fn, *a, **kw: fn(*a, **kw))
        self.mock(N.tarefa, "ocupada", return_value=False)
        self.mock(N.tarefa, "dono", new=None)
        self.mock(N.tarefa, "parar", new=False)
        self.mock(N.tarefa, "consumir_parada_local", return_value=False)
        self.mock(CM, "gerar_planilha_silenciosa")
        self.mock(AN, "dentro_da_rotina", side_effect=lambda *a, agora=None, **kw: (
            agora or VIRADA).hour < 6 or (agora or VIRADA).hour >= 22)
        RT.ROTINA.update(em_curso=True, ultima=NOITE, etapa="analise", inicio="2026-12-09T22:00:00")

    def pausas(self):
        return [c.kwargs for c in N.evento.call_args_list if c.args[0] == "uso_noite_parada"]

    def falhas_dos_itens(self, etapa):
        return [c.kwargs["processo"] for c in N.evento.call_args_list
                if c.kwargs.get("onde") == "rotina_item" and c.kwargs.get("etapa") == etapa]

    def simular_publicacoes(self):
        # Estes casos usam "1"/"2" como geração da inscrição, não como data.
        publicados = set()
        self.mock(AN, "pasta_em_caixa", return_value=self.pasta)
        self.mock(AN, "_fila_noite_validada", side_effect=lambda n, q: (sei_unidades.ativa(), n, q) in publicados)

        def publicar(numero, *_):
            publicados.add((sei_unidades.ativa(), numero, AN.ler_fila_da_noite()[numero]))
            return True, ""
        return publicar

    def test_perder_slot_claude_gemini_ou_codex_na_saida_preserva_a_rotina(self):
        numeros = [NUMERO, PRIMEIRA, TERCEIRA, "26.18.000000004-4", "26.18.000000005-5"]
        estados = [self.gravar(f"estado-{i}.json", {}) for i in range(len(numeros))]
        self.mock(CM, "unidades_coletadas", return_value=[sei_unidades.ativa()])
        self.mock(RT, "ocupar_na_rotina", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(AN, "fila_revisoes_saida", return_value=[
            ("hoje", n, "saida", "", estado) for n, estado in zip(numeros, estados)])
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN.FP, "ceder", return_value=True)
        self.mock(AN, "_entradas_revisao", return_value=[])
        self.mock(AN, "instrucao_de", return_value="revise")
        self.mock(AN, "_saida_avulsa_valida", return_value=True)
        self.mock(AN, "metadados_ia_avulsa", return_value={})
        contas = [("conta1", "claude"), ("agy", "gemini"), ("codex", "codex"),
                  ("conta1", "claude"), ("conta1", "claude")]
        self.decidir.side_effect = [{**oferta(conta=conta, fabricante=fab), "tarefa": "revisao"}
                                   for conta, fab in contas]
        executar = self.mock(AN, "executar_arquivos_avulsos", side_effect=[
            AG.SlotIndisponivel(fab) for _, fab in contas[:3]
        ] + [RuntimeError("falha a preparar saída"), {"revisao.json": "{}"}])
        self.mock(N.modulo_resumo(), "revisao_cartao", return_value={})
        profundas = self.mock(RT, "aprofundar_ate_o_fim", return_value=(0, 0))
        pontos = self.mock(RT.PZ, "conferir_pontos_da_noite")
        self.mock(RT, "manutencao_da_rotina", return_value="")

        RT.rotina_continuar()

        self.assertEqual([c.args[0] for c in executar.call_args_list], numeros)
        self.assertEqual(self.falhas_dos_itens("saidas"), numeros[:-1])
        self.assertTrue(all(not json.loads(arq.read_text()) for arq in estados[:-1]))
        self.assertIn("saida_revisada", json.loads(estados[-1].read_text()))
        profundas.assert_called_once()
        pontos.assert_called_once()
        self.assertEqual(RT.ROTINA["etapa"], "fim")

    def test_excecoes_por_item_preservam_a_fila_e_o_proximo_lote(self):
        fila = {NUMERO: "1", PRIMEIRA: "1", TERCEIRA: "1"}
        arq = self.gravar("fila.json", {"processos": fila})
        self.mock(AN, "arq_fila_noite", return_value=arq)
        self.mock(AN, "inscrever_triagens_antigas", return_value=[])
        self.mock(AN, "_classificar_fila_da_noite", return_value=({n: i for i, n in enumerate(fila)}, []))
        self.mock(AN, "_chave_fila_da_pasta", return_value=0)
        falhas_e_sucesso = [AG.SlotIndisponivel("perdeu oferta"), RuntimeError("falha"), (True, "")]
        publicar = self.simular_publicacoes()
        falhas = iter(falhas_e_sucesso[:2])

        def analisar_item(n, *_):
            if falha := next(falhas, None):
                raise falha
            return publicar(n)

        analisar = self.mock(AN, "analisar_processo_agora", side_effect=analisar_item)
        AN.analisar_fila_da_noite(tarefa_ocupada=True)
        self.assertEqual(json.loads(arq.read_text())["processos"], {NUMERO: "1", PRIMEIRA: "1"})
        self.assertEqual(self.falhas_dos_itens("fila"), [NUMERO, PRIMEIRA])

        analisar.side_effect = falhas_e_sucesso
        self.assertEqual(AN._executar_lote("completa", "", [(n, self.pasta) for n in fila], Mock(),
                                          lambda: True, na_rotina=True), (0, ""))
        self.assertEqual(self.falhas_dos_itens("novidades"), [NUMERO, PRIMEIRA])

    def test_excecoes_em_profundas_e_pontos_preservam_os_proximos_itens(self):
        numeros = [NUMERO, PRIMEIRA, TERCEIRA]
        falhas_e_sucesso = [AG.SlotIndisponivel("perdeu oferta"), RuntimeError("falha")]
        self.mock(RT, "candidatos_minuciosa", return_value=[("DIRPPO", n) for n in numeros])
        self.mock(RT, "_candidato_profunda_ainda_pendente", return_value=True)
        self.mock(RT.FP, "ceder", return_value=True)
        self.mock(AN, "analisar_processo_agora", side_effect=falhas_e_sucesso + [(True, "")])
        self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (1, 3))
        self.assertEqual(self.falhas_dos_itens("profundas"), numeros[:2])
        self.assertFalse(AN.PROFUNDA_AUTO.ativa)

        pontos = {AN.so_digitos(n): {"pontos": [{"chat": 1}]} for n in numeros}
        self.mock(RT.PZ.PM, "_ler_json", side_effect=[pontos, {}, {}, {}])
        self.mock(RT.PZ, "_caminho_conferido", return_value=self.base / "ponto.json")
        self.mock(RT.PZ, "_atualizar_fila")
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(RT.PZ, "_conferir", side_effect=falhas_e_sucesso + [{"procede": "sim"}])
        self.assertEqual(RT.PZ._conferir_fila(), 1)
        self.assertEqual(self.falhas_dos_itens("pontos"), numeros[:2])
        self.assertEqual(json.loads((self.base / "ponto.json").read_text())["procede"], "sim")

    def test_falha_em_novidades_de_uma_unidade_preserva_as_outras(self):
        from contextlib import nullcontext

        self.ativa.return_value = False
        self.mock(sei_unidades, "usar", return_value=nullcontext())
        self.mock(CM, "unidades_coletadas", return_value=["PRIMEIRA", "SEGUNDA"])
        self.mock(RT, "completa_registrada", return_value=1)
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(N.analise_da_fila, "liberar")
        self.mock(CM.FP, "aguardar_vaga", return_value=True)
        self.mock(CM.FP, "ceder", return_value=True)
        analisar = self.mock(CM, "analisar_novos_da_unidade", side_effect=[False, None])
        self.assertTrue(CM.rotina_outras_unidades(seguir_sem_sei=True))
        self.assertEqual([c.args[0] for c in analisar.call_args_list], ["PRIMEIRA", "SEGUNDA"])

    def test_saida_invalida_no_legado_preserva_as_etapas_seguintes(self):
        self.ativa.return_value = False
        self.mock(CM, "unidades_coletadas", return_value=[sei_unidades.ativa()])
        self.mock(RT, "ocupar_na_rotina", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(AN, "fila_revisoes_saida", return_value=[("hoje", NUMERO, "saida", "", self.base / "e.json")])
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN.FP, "ceder", return_value=True)
        self.mock(AN, "_executar_saida_avulsa", return_value=(0, "JSON inválido"))
        aprofundar = self.mock(RT, "aprofundar_ate_o_fim", return_value=(0, 0))
        pontos = self.mock(RT.PZ, "conferir_pontos_da_noite")
        manutencao = self.mock(RT, "manutencao_da_rotina", return_value="")
        self.mock(RT.Q, "ler_cota", return_value={})
        RT.rotina_continuar()
        aprofundar.assert_called_once()
        pontos.assert_called_once()
        manutencao.assert_called_once()

    def test_espera_reinicia_e_retoma_na_extensao_depois_do_corte(self):
        self.mock(AN, "dentro_da_rotina", new=DENTRO_DA_ROTINA)
        extensao = self.gravar("extensao.json", {"noite": "2026-12-09", "ate": "2026-12-10T09:00"})
        self.mock(AN, "ARQ_ROTINA_ESTENDIDA", new=extensao)
        hora = VIRADA.replace(hour=7)
        relogio = self.mock(AN, "datetime", wraps=datetime)
        relogio.now.return_value = self.relogio.now.return_value = hora - timedelta(minutes=20)
        RT.gravar_rotina(etapa="saidas")
        RT.pausar_rotina_ia(AN.EsperaIA({**PAUSA, "espera_ate": hora}, item=NUMERO))
        ex, rot = RT.ler_interrupcao()
        RT.ROTINA.clear()
        RT.retomar_depois_de_reiniciar(ex, rot)
        relogio.now.return_value = self.relogio.now.return_value = hora
        renovar = self.mock(RT, "ler_uso_de_todas")
        self.mock(N.tarefa, "ocupar", return_value=True)
        continuar = self.mock(RT, "rotina_continuar", side_effect=lambda **_: RT.gravar_rotina(
            em_curso=False, etapa="fim", espera_ia=None))
        RT.retomar_espera_relogio(hora)
        renovar.assert_called_once_with(frescas=True)
        continuar.assert_called_once()

    def test_contexto_recusado_para_o_lote_antes_da_analise_principal(self):
        comandos = self.base / ".claude" / "commands"
        comandos.mkdir(parents=True)
        (comandos / "contexto-relacionados.md").write_text("Resuma os relacionados")
        self.gravar("dados.json", {"relacionados_sei": [{"processo": PRIMEIRA}]})
        relacionado = self.base / PRIMEIRA
        relacionado.mkdir()
        (relacionado / "resumo.txt").write_text("Resumo")
        self.mock(AN, "achar_pasta_relacionada", return_value=relacionado)
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.decidir.side_effect = [PAUSA, oferta()]
        self.mock(AN, "instrucao_de", return_value="Analise")
        rodar = self.mock(AN.AG, "rodar", return_value=(1, "não devia rodar", self.pasta))
        _, espera = AN._executar_lote("completa", "", [(NUMERO, self.pasta)], None, lambda: True)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertEqual((espera.item, espera.etapa), (NUMERO, "novidades"))
        self.assertEqual([c.args[0] for c in self.decidir.call_args_list], ["contexto"])
        rodar.assert_not_called()

    def test_lote_noturno_cede_vaga_entre_novidades(self):
        ordem = []
        analisar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, *_a, **_kw: (
            ordem.append(n), (True, ""))[1])
        self.mock(AN.FP, "ceder", side_effect=lambda *_a: ordem.append("cedeu") or True)
        with N.usar_tarefa(N.analise_da_fila):
            self.assertEqual(AN._executar_lote("completa", "", [(NUMERO, self.pasta), (PRIMEIRA, self.pasta)],
                                              None, lambda: True), (0, ""))
        self.assertEqual(analisar.call_count, 2)
        self.assertEqual(ordem, [NUMERO, "cedeu", PRIMEIRA])

    def test_comando_negado_nas_novidades_da_rotina_vai_para_repescagem(self):
        self.gravar("dados.json", {"numero": NUMERO})
        mensagem = "comando negado; sem tempo ou cota para repetir"
        self.mock(N.tarefa, "grupo", new="rotina")
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "instrucao_de", return_value="Analise")
        self.mock(AN.AG, "rodar", return_value=(1, mensagem, self.pasta))
        self.mock(N, "LEITURA_USO_MIN", new=30)
        self.mock(RT, "_ultima_leitura_uso", new=VIRADA - timedelta(minutes=10))
        relogio = self.mock(AN, "datetime", wraps=datetime)
        relogio.now.return_value = self.relogio.now.return_value = VIRADA
        self.mock(AN, "contar_sem_analise", return_value=1)
        self.mock(AN, "novidades_pendentes", return_value=[NUMERO])
        self.assertIsInstance(AN._analisar_caixa_em_lotes(manter_tarefa=True, na_rotina=True), AN.EsperaIA)
        self.assertIsNone(RT.ROTINA.get("espera_ia"))     # 12/12 (dono): sem IA, segue o resto da rotina
        adiado, = [c.kwargs for c in N.evento.call_args_list if c.args[0] == "fila_noite_adiada"]
        self.assertEqual((adiado["processo"], adiado["etapa"], adiado["motivo"]), (NUMERO, "novidades", mensagem))
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])

    def test_triagem_pula_recusado_e_segundo_item_pode_ser_analisado(self):
        espera = AN.EsperaIA(PAUSA, item=NUMERO, tarefa="analise")
        analisar = self.mock(AN, "analisar_processo_agora", side_effect=[(False, espera), (True, "")])
        adiar = self.mock(RT, "adiar_fila_sem_ia")
        resultado = AN._executar_lote("triagem", "", [(NUMERO, self.pasta), (PRIMEIRA, self.pasta)],
                                      None, lambda: True)
        self.assertEqual(resultado, (0, ""))
        self.assertEqual([NUMERO, PRIMEIRA], [c.args[0] for c in analisar.call_args_list])
        espera, etapa = adiar.call_args.args
        self.assertEqual((espera.item, etapa), (NUMERO, "triagem"))

    def test_caixa_avanca_para_o_lote_seguinte_de_triagem(self):
        (self.base / "_sem_analise.txt").write_text(f"{NUMERO}\t{self.pasta}\n{PRIMEIRA}\t{self.pasta}\n")
        self.mock(CM, "pasta_mais_recente", return_value=self.base)
        self.mock(AN, "contar_sem_analise", side_effect=[2, 2, 1])
        espera = AN.EsperaIA(PAUSA, item=NUMERO, tarefa="analise")
        analisar = self.mock(AN, "analisar_processo_agora", side_effect=[(False, espera), (True, "")])
        self.assertIsNone(AN._analisar_caixa_em_lotes(pular_novidades=True, lote=1, manter_tarefa=True))
        self.assertEqual([NUMERO, PRIMEIRA], [c.args[0] for c in analisar.call_args_list])

    def test_sem_analise_recusado_ganha_a_nova_chance_com_a_ponta(self):
        """28/12/2026: três processos da GERCON repetiram a noite toda no modelo leve, sem subir."""
        chamadas = []

        def uma(numero, painel, comando, manual, travado, pedido_ia, dados, **opcoes):
            chamadas.append((pedido_ia, opcoes.get("restricoes")))
            if len(chamadas) == 1:
                dados["motivo"] = "A cobertura não identifica as lacunas."
                return False, "A IA terminou sem gravar uma análise válida."
            return True, ""
        self.mock(AN, "_analisar_processo_agora", side_effect=uma)
        self.mock(AN, "_pode_analisar_automaticamente", return_value=True)
        self.assertEqual((0, ""), AN._executar_lote("triagem", "", [(NUMERO, self.pasta)], None, lambda: True))
        self.assertEqual([(None, None), (None, {"camada": "ponta"})], chamadas)


    def test_recusa_no_meio_do_lote_noturno_e_adiada_depois_dos_itens_validos(self):
        pastas = {n: self.base / n for n in (PRIMEIRA, NUMERO, TERCEIRA)}
        for numero, p in pastas.items():
            p.mkdir(exist_ok=True)
            N._gravar_json_atomico(p / "dados.json", {"numero": numero})
        self.mock(AN, "pasta_do_processo", side_effect=pastas.get)
        self.mock(AN, "preparar_contexto_relacionados")
        self.mock(AN, "instrucao_de", return_value="Analise")
        self.mock(AN, "aplicar_calculos")
        self.mock(AN, "carimbar_modelo")
        self.mock(AN.AG, "rodar", return_value=(0, "", self.pasta))
        self.mock(AN.AG, "ler_analise", return_value=cartao())

        def publicar(area, numero, pasta, **_):
            N._gravar_json_atomico(pasta / "analise.json", cartao())
            return True

        self.mock(AN.AG, "importar", side_effect=publicar)
        self.decidir.side_effect = [oferta(), PAUSA, oferta()]
        self.mock(AN, "contar_sem_analise", side_effect=[3, 0])
        self.mock(AN, "novidades_pendentes", return_value=list(pastas))
        triagem = self.mock(AN, "_alvos_pendentes")
        self.mock(CM, "rotina_outras_unidades", side_effect=lambda **_: AN._analisar_caixa_em_lotes(
            manter_tarefa=True, na_rotina=True))
        RT.analisar_caixas_na_rotina()
        self.assertEqual(self.decidir.call_count, 3)
        triagem.assert_not_called()
        self.assertTrue((pastas[PRIMEIRA] / "analise.json").exists())
        self.assertTrue((pastas[TERCEIRA] / "analise.json").exists())
        _, rot = RT.ler_interrupcao()
        self.assertIsNone(rot["espera_ia"])                # 12/12 (dono): não pausa; registra e segue
        adiado, = [c.kwargs for c in N.evento.call_args_list if c.args[0] == "fila_noite_adiada"]
        self.assertEqual((adiado["noite"], adiado["etapa"], adiado["processo"]), (NOITE, "novidades", NUMERO))
        self.assertEqual(adiado["unidade"], sei_unidades.ativa())
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])
        self.assertEqual(len(self.pausas()), 0)

    def test_fila_leve_remove_apenas_publicados_e_adia_recusa_no_fim(self):
        fila = self.gravar("fila.json", {"processos": {PRIMEIRA: "1", NUMERO: "2", TERCEIRA: "3"}})
        self.mock(AN, "arq_fila_noite", return_value=fila)
        self.mock(AN, "_classificar_fila_da_noite", return_value=({PRIMEIRA: 0, NUMERO: 1}, []))
        self.mock(AN, "inscrever_triagens_antigas", return_value=[])
        publicar = self.simular_publicacoes()
        executar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, _: (
            publicar(n) if n == PRIMEIRA else (False, AN.EsperaIA(PAUSA, item=NUMERO))))
        self.assertIsNone(AN.analisar_fila_da_noite(tarefa_ocupada=True))
        self.assertEqual(executar.call_count, 2)
        self.assertEqual(json.loads(fila.read_text())["processos"], {NUMERO: "2", TERCEIRA: "3"})

    def test_pre_checa_fila_uma_vez_sem_abrir_painel_quando_nenhuma_conta_cabe(self):
        entradas = {NUMERO: "2026-12-09T22:00:00", PRIMEIRA: "2026-12-09T22:00:00"}
        fila = self.gravar("fila.json", {"processos": entradas, "triagens_separadas": True})
        self.mock(AN, "arq_fila_noite", return_value=fila)
        self.mock(AN, "inscrever_triagens_antigas", return_value=[])
        self.gravar("dados.json", {"numero": NUMERO})
        localizar = self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        analisar = self.mock(AN, "analisar_processo_agora")
        self.consultar.return_value = PAUSA
        espera = AN.analisar_fila_da_noite(tarefa_ocupada=True)
        self.assertEqual((espera.etapa, espera.espera_ate), ("fila", VIRADA))
        self.consultar.assert_called_once_with("analise", interativo=False, tamanho={"arquivos": 0, "bytes": 0})
        # Uma leitura para classificar e outra para verificar o porte antes de adiar tudo.
        self.assertEqual([c.args[0] for c in localizar.call_args_list], list(entradas) * 2)
        analisar.assert_not_called()
        N.Painel.assert_not_called()
        self.assertEqual(json.loads(fila.read_text())["processos"], entradas)

    def test_jsons_invalidos_pulam_so_o_processo_na_inscricao_ordenacao_e_fila(self):
        self.mock(sei_unidades, "raiz", return_value=self.base)
        dia = self.base / "caixa" / "2026-12-09"
        dia.mkdir(parents=True)
        (dia / "_indice.tsv").touch()
        entradas, pastas = {}, {}
        formatos = ["[]", "null", "{"]
        for i, (arquivo, texto) in enumerate((a, t) for a in ("dados.json", "analise.json") for t in formatos):
            numero = f"26.18.00000000{i+2}-1"
            pasta = dia / numero
            pasta.mkdir()
            (pasta / "dados.json").write_text(json.dumps({"numero": numero}))
            (pasta / "analise.json").write_text(json.dumps({"profundidade": "triagem", "pedido": "Pedido"}))
            (pasta / arquivo).write_text(texto)
            pastas[numero] = pasta
            entradas[numero] = "2026-12-09T22:00:00"
        pastas[NUMERO] = dia / NUMERO
        pastas[NUMERO].mkdir()
        (pastas[NUMERO] / "dados.json").write_text(json.dumps({"numero": NUMERO}))
        (pastas[NUMERO] / "analise.json").write_text(json.dumps({"profundidade": "triagem", "pedido": "Pedido"}))
        self.assertEqual(AN.inscrever_triagens_antigas(), [NUMERO])
        self.assertEqual(set(self.falhas_dos_itens("fila")), set(entradas))
        self.assertIn(NUMERO, AN.ler_triagens_antigas())

        AN.guardar_para_a_noite([NUMERO])
        N._gravar_json_atomico(AN.arq_fila_noite(), {"triagens_separadas": True,
                                                  "processos": {**AN.ler_fila_da_noite(), **entradas}})
        self.mock(AN, "pasta_do_processo", side_effect=pastas.get)
        def publicar(n, *args, **kwargs):
            N._gravar_json_atomico(pastas[n] / "analise.json", cartao())
            return True, ""

        analisar = self.mock(AN, "analisar_processo_agora", side_effect=publicar)
        AN.analisar_fila_da_noite(tarefa_ocupada=True)
        self.assertEqual([c.args[0] for c in analisar.call_args_list], [NUMERO])
        self.assertEqual(AN.ler_fila_da_noite(), entradas)
        analisar.reset_mock()
        AN._executar_lote("completa", "", pastas.items(), Mock(), lambda: True, na_rotina=True)
        self.assertEqual([c.args[0] for c in analisar.call_args_list], [NUMERO])
        self.assertEqual(set(self.falhas_dos_itens("novidades")), set(entradas))

    def test_fila_pula_recusados_uma_vez_e_devolve_menor_espera_quando_nenhum_cabe(self):
        # 12/12 (dono): o 26.18.000003464-5 (4.300 páginas) travou a fila da noite das 01:16 às 06:00
        fila = self.gravar("fila.json", {"processos": {NUMERO: "2", PRIMEIRA: "1"}})
        self.mock(AN, "arq_fila_noite", return_value=fila)
        classificar = self.mock(AN, "_classificar_fila_da_noite", return_value=({NUMERO: 0, PRIMEIRA: 1}, []))
        self.mock(AN, "inscrever_triagens_antigas", return_value=[])
        self.mock(AN, "dentro_da_rotina", return_value=True)
        publicar = self.simular_publicacoes()
        executar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, _: (
            publicar(n) if n == PRIMEIRA else (False, AN.EsperaIA(PAUSA, item=NUMERO))))
        self.assertIsNone(AN.analisar_fila_da_noite(tarefa_ocupada=True))
        self.assertEqual([c.args[0] for c in executar.call_args_list], [NUMERO, PRIMEIRA])
        self.assertEqual(json.loads(fila.read_text())["processos"], {NUMERO: "2"})

        quatro = {NUMERO: "2", PRIMEIRA: "1", TERCEIRA: "3", "26.18.000000004-4": "4"}
        quatro[PRIMEIRA] = "5"
        N._gravar_json_atomico(fila, {"processos": quatro})
        classificar.return_value = ({n: i for i, n in enumerate(quatro)}, [])
        executar = self.mock(AN, "analisar_processo_agora",
                             side_effect=[(False, AN.EsperaIA(
                                 {**PAUSA, "espera_ate": VIRADA + timedelta(minutes=3-i)}, item=n))
                                 for i, n in enumerate(quatro)])
        espera = AN.analisar_fila_da_noite(tarefa_ocupada=True)
        self.assertEqual(espera.item, list(quatro)[-1])
        self.assertEqual(executar.call_count, 4)

    def test_fila_de_gerest_nao_bloqueia_as_outras_caixas_nem_na_repescagem(self):
        quarta = "26.18.000000004-4"
        processos = {"GEREST": [PRIMEIRA, NUMERO], "GERCON": [TERCEIRA], "GERAAM": [quarta]}
        filas = {sigla: self.gravar(f"{sigla}.json", {"processos": dict.fromkeys(numeros, "1")})
                 for sigla, numeros in processos.items()}
        self.mock(CM, "unidades_coletadas", return_value=list(processos))
        self.mock(CM, "completar_pedidos_curtos")
        self.mock(RT, "completa_registrada", return_value=1)
        self.mock(N, "ANALISE_ATIVA", new=True)
        self.mock(N, "ANALISAR_APOS_VARREDURA", new=False)
        self.mock(N, "analise_da_fila", new=N.Tarefa())
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(CM.FP, "aguardar_vaga", return_value=True)
        self.mock(CM.FP, "ceder", return_value=True)
        self.mock(AN.piloto, "ligado", return_value=False)
        self.mock(AN, "arq_fila_noite", side_effect=lambda: filas[sei_unidades.ativa()])
        self.gravar("dados.json", {"numero": NUMERO})
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "inscrever_triagens_antigas", return_value=[])
        publicar = self.simular_publicacoes()
        executar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, _: (
            (False, AN.EsperaIA(PAUSA, item=n)) if n == NUMERO else publicar(n)))
        continuar = self.mock(RT, "rotina_continuar")

        RT.analisar_caixas_na_rotina()

        continuar.assert_called_once_with(da_fila=True)
        self.assertEqual([c.args[0] for c in executar.call_args_list], [PRIMEIRA, NUMERO, TERCEIRA, quarta])
        self.assertEqual(json.loads(filas["GEREST"].read_text())["processos"], {NUMERO: "1"})
        self.assertEqual(RT.ROTINA["caixas_feitas"], list(processos))
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])
        self.assertIsNone(RT.ROTINA.get("espera_ia"))

        self.mock(RT, "REPESCAR_NOS_TESTES", new=True)
        self.mock(RT.time, "sleep")
        rodadas = iter([True, False])
        self.mock(AN, "dentro_da_rotina", side_effect=lambda margem_min=0: (
            next(rodadas) if margem_min == RT.REPESCAGEM_MIN + 5 else True))
        for sigla in ("GERCON", "GERAAM"):
            filas[sigla].write_text(json.dumps({"processos": dict.fromkeys(processos[sigla], "2")}))
        executar.reset_mock()

        RT._repescar_sem_ia()

        self.assertEqual([c.args[0] for c in executar.call_args_list], [NUMERO, TERCEIRA, quarta])
        self.assertEqual(json.loads(filas["GEREST"].read_text())["processos"], {NUMERO: "1"})
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])

    def test_profundas_adiam_primeira_recusa_e_analisam_as_duas_seguintes(self):
        numeros = [NUMERO, PRIMEIRA, TERCEIRA]
        self.mock(RT, "candidatos_minuciosa", return_value=[("DIRPPO", n) for n in numeros])
        self.mock(RT, "_candidato_profunda_ainda_pendente", return_value=True)
        self.mock(RT.FP, "ceder", return_value=True)
        executar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, *_a, **_kw: (
            (False, AN.EsperaIA(PAUSA, item=n)) if n == NUMERO else (True, "")))

        self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (2, 3))
        self.assertEqual([c.args[0] for c in executar.call_args_list], numeros)
        adiado, = [c.kwargs for c in N.evento.call_args_list if c.args[0] == "fila_noite_adiada"]
        self.assertEqual((adiado["etapa"], adiado["processo"], adiado["unidade"]), ("profundas", NUMERO, "DIRPPO"))
        self.assertEqual(RT.ROTINA["repescar"], ["profundas"])

    def test_profundas_monta_uma_vez_e_revalida_so_o_processo_escolhido(self):
        self.mock(sei_unidades, "raiz", return_value=self.base)
        unidade = sei_unidades.ativa()
        self.mock(CM, "unidades_coletadas", return_value=[unidade])
        self.mock(RT.FP, "ceder", return_value=True)
        dia = self.base / "caixa" / "2026-12-09"
        dia.mkdir(parents=True)
        (dia / "_indice.tsv").touch()
        pastas = {}
        for n in (NUMERO, PRIMEIRA, TERCEIRA):
            pasta = dia / n
            pasta.mkdir()
            (pasta / "dados.json").write_text(json.dumps({"numero": n, "andamentos": [], "documentos": []}))
            (pasta / "analise.json").write_text(json.dumps({"profundidade": "completa", "pedido": "Pedido",
                                                           "classificacao": "Vistoria / laudo técnico"}))
            pastas[n] = pasta
        N._gravar_json_atomico(RT.arq_profundas(), {})
        listar = self.mock(RT, "_candidatos_da_unidade", wraps=RT._candidatos_da_unidade)
        validar = self.mock(RT, "_candidato_profunda_ainda_pendente", wraps=RT._candidato_profunda_ainda_pendente)

        def executar(n, *args, **kwargs):
            if n == NUMERO:
                (pastas[PRIMEIRA] / "analise.json").write_text(json.dumps({"profundidade": "minuciosa", "pedido": "Feito"}))
                return False, AN.EsperaIA(PAUSA, item=n)
            return True, ""

        analisar = self.mock(AN, "analisar_processo_agora", side_effect=executar)
        self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (1, 3))
        listar.assert_called_once()
        self.assertEqual([c.args[0] for c in validar.call_args_list], [NUMERO, PRIMEIRA, TERCEIRA])
        self.assertEqual([c.args[0] for c in analisar.call_args_list], [NUMERO, TERCEIRA])
        RT.candidatos_minuciosa()
        listar.assert_called_once()
        RT.registrar_profunda(pastas[PRIMEIRA])
        self.assertEqual(RT.candidatos_minuciosa(), [(unidade, NUMERO), (unidade, TERCEIRA)])
        self.assertEqual(listar.call_count, 2)

    def test_profundas_passam_por_quatro_recusas_antes_de_analisar(self):
        numeros = [PRIMEIRA, NUMERO, TERCEIRA, "26.18.000000004-4", "26.18.000000005-5"]
        self.mock(RT, "candidatos_minuciosa", return_value=[("DIRPPO", n) for n in numeros])
        self.mock(RT, "_candidato_profunda_ainda_pendente", return_value=True)
        self.mock(RT.FP, "ceder", return_value=True)
        executar = self.mock(AN, "analisar_processo_agora", side_effect=lambda n, *_a, **_kw: (
            (True, "") if n == numeros[-1] else (False, AN.EsperaIA(PAUSA, item=n))))

        self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (1, 5))
        self.assertEqual([c.args[0] for c in executar.call_args_list], numeros)
        executar.reset_mock()
        executar.side_effect = lambda n, *_a, **_kw: (False, AN.EsperaIA(
            {**PAUSA, "espera_ate": VIRADA - timedelta(minutes=numeros.index(n))}, item=n))
        with self.assertRaises(AN.EsperaIA) as recusa:
            RT.aprofundar_ate_o_fim(Mock())
        self.assertEqual((recusa.exception.item, recusa.exception.etapa), (numeros[-1], "profundas"))
        self.assertEqual(recusa.exception.progresso_profundas, (0, 5))
        self.assertEqual([c.args[0] for c in executar.call_args_list], numeros)

    def test_reinicio_rele_e_retoma_uma_vez_na_virada(self):
        RT.gravar_rotina(etapa="saidas")
        RT.pausar_rotina_ia(AN.EsperaIA(PAUSA, item=NUMERO, etapa="saidas"))
        ex, rot = RT.ler_interrupcao()
        RT.ROTINA.clear()
        RT.retomar_depois_de_reiniciar(ex, rot)
        renovar = self.mock(RT, "ler_uso_de_todas")
        ocupar = self.mock(N.tarefa, "ocupar", return_value=True)

        def continuar(**_):
            RT.registrar_retomada_ia(NUMERO)
            RT.registrar_retomada_ia(NUMERO)
            RT.gravar_rotina(em_curso=False, espera_ia=None, etapa="fim")

        continuar_mock = self.mock(RT, "rotina_continuar", side_effect=continuar)
        RT.retomar_espera_relogio(VIRADA.replace(hour=0))
        renovar.assert_not_called()
        RT.retomar_espera_relogio(VIRADA)
        RT.retomar_espera_relogio(VIRADA)
        renovar.assert_called_once_with(frescas=True)
        ocupar.assert_called_once()
        continuar_mock.assert_called_once_with(pular_saidas=False, pular_profundas=False)
        self.assertEqual([e["etapa"] for e in self.pausas()], ["saidas", "retomou"])

    def test_virada_depois_da_noite_reavalia_em_ate_meia_hora(self):
        agora = VIRADA.replace(hour=4, minute=44)
        self.relogio.now.return_value = agora
        self.mock(N, "LEITURA_USO_MIN", new=60)
        distante = agora + timedelta(days=2)
        tentativa = (agora + timedelta(minutes=30)).isoformat()
        for previsao in (distante, agora + timedelta(minutes=40)):
            with self.subTest(previsao=previsao):
                RT.pausar_rotina_ia(AN.EsperaIA({**PAUSA, "espera_ate": previsao.isoformat()}))
                self.assertEqual(RT.ROTINA["espera_ia"]["espera_ate"], tentativa)
                self.assertEqual(RT.ROTINA["espera_ia"]["previsao_virada"], previsao.isoformat())
        _, rot = RT.ler_interrupcao()
        legado = rot["espera_ia"]
        legado.pop("previsao_virada")
        legado["espera_ate"] = distante.isoformat()
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia(rot)
        espera = RT.ler_interrupcao()[1]["espera_ia"]
        self.assertEqual(espera["espera_ate"], tentativa)
        self.assertEqual(espera["previsao_virada"], distante.isoformat())

    def test_prazo_vencido_ou_invalido_respeita_intervalo_apos_reinicio_e_nova_recusa(self):
        agora = VIRADA.replace(hour=4, minute=44)
        proxima = agora + timedelta(minutes=5)
        self.mock(N, "LEITURA_USO_MIN", new=1)
        self.mock(RT, "_ultima_leitura_uso", new=agora - timedelta(hours=1))
        renovar = self.mock(RT, "ler_uso_de_todas")
        self.mock(N.tarefa, "ocupar", return_value=True)

        def recusar(**_):
            prazo = RT.proxima_leitura_uso(self.relogio.now())
            self.assertEqual(prazo, self.relogio.now())
            RT.pausar_rotina_ia(AN.EsperaIA({**PAUSA, "espera_ate": prazo}, item=NUMERO))

        self.mock(RT, "rotina_continuar", side_effect=recusar)
        for prazo in (agora.isoformat(), "inválido"):
            with self.subTest(prazo=prazo):
                renovar.reset_mock()
                self.relogio.now.return_value = agora
                RT.ROTINA.clear()
                espera = {"etapa": "saidas", "etapa_rotina": "saidas", "noite": NOITE, "espera_ate": prazo}
                RT._restaurar_esperas_ia({"ultima": NOITE, "etapa": "saidas", "espera_ia": espera})
                self.assertEqual(RT.ROTINA["espera_ia"]["espera_ate"], proxima.isoformat())
                RT.retomar_espera_relogio(agora + timedelta(seconds=30))
                renovar.assert_not_called()
                self.relogio.now.return_value = proxima
                RT.retomar_espera_relogio(proxima)
                RT.retomar_espera_relogio(proxima + timedelta(seconds=30))
                renovar.assert_called_once_with(frescas=True)
                self.assertEqual(RT.ROTINA["espera_ia"]["espera_ate"], (proxima + timedelta(minutes=5)).isoformat())

    def test_reinicio_normaliza_esperas_da_minuciosa_e_retoma_fundo(self):
        agora = VIRADA.replace(hour=4, minute=44)
        proxima = agora + timedelta(minutes=30)
        distante = agora + timedelta(days=3)
        unidade = sei_unidades.ativa()
        espera = {"noite": NOITE, "unidade": unidade, "item": NUMERO, "espera_ate": distante.isoformat()}
        self.relogio.now.return_value = agora
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia({"em_curso": True, "etapa": "analise",
                                "espera_fundo_ia": {**espera, "etapa": "fundo"},
                                "espera_continua_ia": {**espera, "etapa": "continua"}})

        salvo = RT.ler_interrupcao()[1]
        self.assertTrue(salvo["em_curso"])
        self.assertFalse(RT.ROTINA.get("em_curso"))
        for campo in ("espera_fundo_ia", "espera_continua_ia"):
            self.assertEqual(salvo[campo]["espera_ate"], proxima.isoformat())
            self.assertEqual(salvo[campo]["previsao_virada"], distante.isoformat())

        renovar = self.mock(RT, "ler_uso_de_todas")
        self.mock(RT, "candidatos_minuciosa", return_value=[(unidade, NUMERO)])
        tentar = self.mock(RT, "minuciosa_de_fundo", return_value="ok")
        RT._fundo_pelo_piloto({})
        renovar.assert_not_called()
        tentar.assert_not_called()
        self.relogio.now.return_value = proxima
        RT._fundo_pelo_piloto({})
        renovar.assert_called_once_with(frescas=True)
        tentar.assert_called_once_with(NUMERO, "fundo")

    def test_reinicio_respeita_o_corte_do_fundo_e_a_janela_da_continua(self):
        agora = VIRADA.replace(hour=5, minute=50)
        fim = agora.replace(hour=6, minute=0)
        self.relogio.now.return_value = agora
        espera = {"noite": NOITE, "espera_ate": (agora + timedelta(days=3)).isoformat()}
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia({"espera_fundo_ia": espera, "espera_continua_ia": espera})

        self.assertLess(datetime.fromisoformat(RT.ROTINA["espera_fundo_ia"]["espera_ate"]), fim)
        self.assertEqual(RT.ROTINA["espera_continua_ia"]["espera_ate"],
                         (agora + timedelta(minutes=30)).isoformat())

    def test_reinicio_de_dia_encurta_so_a_espera_da_continua(self):
        # Astra 3ª revisão: reinício às 06h05 deixava a contínua parada ~54 h.
        agora = VIRADA.replace(hour=6, minute=5)
        self.relogio.now.return_value = agora
        espera = {"noite": NOITE, "espera_ate": (agora + timedelta(hours=54)).isoformat()}
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia({"espera_fundo_ia": espera, "espera_continua_ia": espera})

        self.assertEqual(RT.ROTINA["espera_continua_ia"]["espera_ate"],
                         (agora + timedelta(minutes=30)).isoformat())
        self.assertEqual(RT.ROTINA["espera_fundo_ia"], espera)

    def test_minuciosa_reconsulta_seletor_na_proxima_tentativa_do_manifesto(self):
        from jasei.ia import etapas

        agora = VIRADA.replace(hour=4, minute=44)
        distante = agora + timedelta(days=2)
        proxima = agora + timedelta(minutes=30)
        relogio = self.mock(AN, "datetime", wraps=datetime)
        relogio.now.return_value = self.relogio.now.return_value = agora
        self.mock(sei_unidades, "BASE", new=self.base)
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        def preparar(*args, **kwargs):
            N.evento("cad", processo=NUMERO)
            return "Faça a análise minuciosa"

        instrucao = self.mock(AN, "instrucao_de", side_effect=preparar)
        inventario = self.mock(RT, "inventario_minuciosa", side_effect=AssertionError("Inventário antes da admissão"))
        self.mock(AN, "preparar_contexto_relacionados")
        self.consultar.side_effect = [{**PAUSA, "espera_ate": distante},
                                      {**PAUSA, "espera_ate": distante, "motivo": "Reavaliada"}]
        self.gravar("dados.json", {"documentos": [{"nome": "Ofício", "id": 1, "arquivo": "oficio.txt"}]})
        (self.pasta / "documentos").mkdir()
        (self.pasta / "documentos" / "oficio.txt").write_text("Objeto do pedido")

        def analisar():
            with self.assertRaises(AN.EsperaIA) as recusa:
                AN._minuciosa_por_etapas(NUMERO, self.pasta, None, None, {}, manual=False, interativo=False)
            return recusa.exception

        RT.pausar_rotina_ia(analisar())
        manifesto = etapas.ler(NUMERO, RT.TAREFA_MINUCIOSA)
        self.assertEqual(manifesto["espera_ate"], proxima.isoformat())
        self.assertEqual(manifesto["previsao_virada"], distante.isoformat())
        self.assertEqual(RT.ROTINA["espera_ia"]["espera_ate"], manifesto["espera_ate"])
        relogio.now.return_value = proxima - timedelta(seconds=1)
        self.assertEqual(analisar().proxima_tentativa, proxima)
        self.consultar.assert_called_once_with("minuciosa", interativo=False,
                                               tamanho={"arquivos": 1, "bytes": 16}, restricoes=None)
        relogio.now.return_value = proxima
        self.assertEqual(analisar().motivo, "Reavaliada")
        self.assertEqual(self.consultar.call_count, 2)
        self.decidir.assert_not_called()
        instrucao.assert_not_called()
        inventario.assert_not_called()
        self.assertFalse(any(c.args[0] == "cad" for c in N.evento.call_args_list))

    def test_analise_recusada_antes_de_preparar_relacionados(self):
        self.gravar("dados.json", {"numero": NUMERO})
        self.gravar("documentos/a.txt", "Oficio")
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "tarefa_da_analise", return_value="analise")
        preparar = self.mock(AN, "preparar_contexto_relacionados")
        self.consultar.return_value = PAUSA
        ok, espera = AN.analisar_processo_agora(NUMERO)
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.consultar.assert_called_once_with("analise", interativo=False, restricoes=None,
                                               tamanho={"arquivos": 1, "bytes": 8})
        preparar.assert_not_called()
        self.decidir.assert_not_called()

    def test_recusa_em_duas_noites_avisa_uma_vez_mesmo_em_outra_unidade(self):
        enviar = self.mock(N, "enviar", return_value=1)
        oferta_perto = {"conta": "conta2", "modelo": "opus", "previsto": {"janela": .30, "semana": .08},
                        "folga": {"janela": .25, "semana": .10}}
        espera = AN.EsperaIA({**PAUSA, "melhor_oferta": oferta_perto}, item=NUMERO, tarefa="minuciosa",
                              tamanho={"arquivos": 25, "bytes": 10000})
        espera.unidade = "DIRPPO"
        RT.seguir_sem_ia(espera)
        RT.adiar_fila_sem_ia(espera, "fila")
        enviar.assert_not_called()
        arq = self.base / "estado" / "_avisos_recusa_ia.json"
        chave = next(iter(json.loads(arq.read_text())))
        arq.write_text(json.dumps({chave: {"noites": ["noite 2026-12-01"], "avisado": False}}))
        RT.adiar_fila_sem_ia(espera, "fila")        # noites separadas não contam
        enviar.assert_not_called()
        RT.ROTINA["ultima"] = "noite 2026-12-10"
        RT.adiar_fila_sem_ia(espera, "fila")
        self.assertEqual(enviar.call_args.kwargs, {"chat": N.CHAT_ID, "html": True})
        mensagem = enviar.call_args.args[0]
        for trecho in ("DIRPPO", NUMERO, "análise detalhada", "segunda noite seguida", "Tento de novo sozinho"):
            self.assertIn(trecho, mensagem)
        salvo = json.loads((self.base / "estado" / "_avisos_recusa_ia.json").read_text())
        self.assertEqual(list(salvo.values()), [{"noites": [NOITE, "noite 2026-12-10"], "avisado": True}])
        espera.unidade = "GEREST"
        RT.ROTINA["ultima"] = "noite 2026-12-11"
        RT.seguir_sem_ia(espera)
        self.assertEqual(enviar.call_count, 1)

    def test_erro_nas_novidades_nao_inicia_triagem(self):
        self.mock(AN, "contar_sem_analise", return_value=1)
        self.mock(AN, "novidades_pendentes", return_value=[NUMERO])
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        lote = self.mock(AN, "_executar_lote", return_value=(1, "novidade falhou"))
        self.assertIs(AN._analisar_caixa_em_lotes(manter_tarefa=True, na_rotina=True), False)
        self.assertEqual([c.args[0] for c in lote.call_args_list], ["completa"])

    def test_novidade_recusada_deixa_a_mesma_caixa_tentar_triagem_e_fila(self):
        self.mock(N, "ANALISE_ATIVA", new=True)
        self.mock(N, "ANALISAR_APOS_VARREDURA", new=True)
        self.mock(AN, "contar_sem_analise", return_value=1)
        self.mock(AN, "novidades_pendentes", return_value=[NUMERO])
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "_alvos_pendentes", side_effect=[[(PRIMEIRA, self.pasta)], []] * 2)
        novidade = AN.EsperaIA(PAUSA, item=NUMERO, etapa="novidades")
        triagem = AN.EsperaIA(PAUSA, item=PRIMEIRA, etapa="triagem")
        lote = self.mock(AN, "_executar_lote", side_effect=[(1, novidade), (1, triagem)] * 2)
        guardada = AN.EsperaIA(PAUSA, item=TERCEIRA, etapa="fila")

        def fila_coube(*, progresso, **_):
            progresso.add("fila")

        tentar_fila = self.mock(AN, "analisar_fila_da_noite", side_effect=fila_coube)
        self.assertIsNone(CM.analisar_novos_da_unidade(sei_unidades.ativa(), na_rotina=True))
        tentar_fila.side_effect = None
        tentar_fila.return_value = guardada
        self.assertIs(CM.analisar_novos_da_unidade(sei_unidades.ativa(), na_rotina=True), novidade)
        self.assertEqual(tentar_fila.call_count, 2)
        self.assertEqual([c.args[0] for c in lote.call_args_list], ["completa", "triagem"] * 2)

    def test_novidades_ordenam_juntos_os_novos_e_os_movimentados(self):
        caixa = self.base / "caixa" / "2026-12-09"
        caixa.mkdir(parents=True)
        movimentado = caixa / PRIMEIRA
        movimentado.mkdir()
        self.mock(sei_unidades, "raiz", return_value=self.base)
        self.mock(AN, "pasta_do_processo", side_effect={NUMERO: self.pasta, PRIMEIRA: movimentado}.get)
        self.mock(AN, "contar_sem_analise", return_value=0)
        for pasta in (self.pasta, movimentado):
            (pasta / "dados.json").write_text("{}")
        analise = movimentado / "analise_anterior.json"
        analise.write_text(json.dumps({"pedido": "Responder", "prioridade_motivo": "decisao_prazo"}))
        (caixa / "_novidades.json").write_text(json.dumps({
            "novos": [{"numero": NUMERO}], "com_andamento": [{"numero": PRIMEIRA}],
        }))
        tentar = self.mock(AN, "analisar_processo_agora", return_value=(True, ""))
        AN._analisar_caixa_em_lotes(so_novidades=True, manter_tarefa=True)
        self.assertEqual([c.args[0] for c in tentar.call_args_list], [PRIMEIRA, NUMERO])

    def test_fundo_tenta_a_proxima_profunda_depois_de_recusa(self):
        self.mock(AN, "contar_sem_analise", return_value=0)
        unidade = sei_unidades.ativa()
        self.ativa.side_effect = lambda tarefa: tarefa == "minuciosa"
        self.mock(RT, "candidatos_minuciosa", return_value=[(unidade, NUMERO), (unidade, PRIMEIRA)])
        recusa = AN.EsperaIA(PAUSA, item=NUMERO)
        respostas = iter([recusa, "ok"])
        tentar = self.mock(RT, "minuciosa_de_fundo", side_effect=lambda *_: next(respostas))
        RT._fundo_pelo_piloto({})
        self.assertEqual([c.args[0] for c in tentar.call_args_list], [NUMERO, PRIMEIRA])
        self.assertIsNone(RT.ROTINA.get("espera_fundo_ia"))
        respostas = iter([recusa, AN.EsperaIA({**PAUSA, "espera_ate": VIRADA - timedelta(minutes=10)}, item=PRIMEIRA)])
        RT._fundo_pelo_piloto({})
        self.assertEqual(RT.ROTINA["espera_fundo_ia"]["item"], PRIMEIRA)

    def test_continua_tenta_a_proxima_profunda_antes_de_esperar(self):
        unidade = sei_unidades.ativa()
        self.mock(RT, "MINUC", new={})
        self.mock(RT, "_painel_minuc")
        self.mock(N, "enviar")
        self.mock(RT, "gravar_execucao")
        self.mock(RT, "candidatos_minuciosa", side_effect=[
            [(unidade, NUMERO), (unidade, PRIMEIRA)], [(unidade, NUMERO), (unidade, PRIMEIRA)],
            [(unidade, NUMERO)], [(unidade, NUMERO)],
        ])
        respostas = iter([AN.EsperaIA(PAUSA, item=NUMERO), "ok"])
        tentar = self.mock(RT, "minuciosa_de_fundo", side_effect=lambda *_, **__: next(respostas))

        def esperar(*_):
            self.assertEqual([c.args[0] for c in tentar.call_args_list], [NUMERO, PRIMEIRA])
            self.assertEqual(RT.ROTINA["espera_continua_ia"]["item"], NUMERO)
            RT.MINUC["parar"] = True

        dormir = self.mock(RT, "_esperar", side_effect=esperar)
        RT._minuciosa_continua()
        dormir.assert_called_once()
        self.assertEqual(RT.MINUC["feitos"], 1)

    def test_repescagem_propaga_adiamento_e_continua_nas_outras_caixas(self):
        # 12/12 (dono): o que ficou sem IA é tentado de novo no fim da rotina até o fim do horário
        self.mock(RT, "REPESCAR_NOS_TESTES", new=True)
        RT.ROTINA.update(em_curso=True, ultima=NOITE, repescar=[])
        RT.seguir_sem_ia(AN.EsperaIA(PAUSA, item=NUMERO, etapa="novidades"))
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])
        self.mock(RT.time, "sleep")
        self.mock(AN, "dentro_da_rotina", return_value=True)
        unidades = ["GEREST", "GERCON", "GERAAM"]
        self.mock(CM, "unidades_coletadas", return_value=unidades)
        espera = AN.EsperaIA(PAUSA, item=NUMERO, etapa="novidades")
        respostas = iter([espera, None, None, None, None, None])
        analisar = self.mock(CM, "analisar_novos_da_unidade", side_effect=lambda *a, **kw: next(respostas))
        RT._repescar_sem_ia()
        self.assertEqual([c.args[0] for c in analisar.call_args_list], unidades * 2)
        self.assertEqual(RT.ROTINA["repescar"], [])

    def test_repescagem_para_no_fim_do_horario(self):
        self.mock(RT, "REPESCAR_NOS_TESTES", new=True)
        RT.ROTINA.update(em_curso=True, ultima=NOITE, repescar=["caixas"])
        self.mock(AN, "dentro_da_rotina", return_value=False)
        analisar = self.mock(CM, "analisar_novos_da_unidade")
        RT._repescar_sem_ia()
        analisar.assert_not_called()
        self.assertEqual(RT.ROTINA["repescar"], ["caixas"])

    def test_saidas_sem_ia_seguem_para_o_fim(self):
        self.mock(CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        self.mock(RT, "ocupar_na_rotina", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(RT, "aprofundar_ate_o_fim", return_value=(0, 0))
        self.mock(RT.PZ, "conferir_pontos_da_noite")
        self.mock(RT, "manutencao_da_rotina", return_value="")
        self.mock(RT.Q, "ler_cota", return_value={})
        etapas = []

        def revisar(*args, **kwargs):
            etapas.append((sei_unidades.ativa(), RT.ROTINA.get("saidas_feitas")))
            if len(etapas) == 1:
                return 1, [], AN.EsperaIA(PAUSA, item=NUMERO, etapa="saidas")
            return 1, [], False

        revisar_mock = self.mock(AN, "revisar_saidas", side_effect=revisar)
        RT.rotina_continuar()
        self.assertEqual(etapas, [("GEREST", None), ("GERCON", None)])
        self.assertIsNone(RT.ROTINA.get("saidas_feitas"))
        self.assertIsNone(RT.ROTINA.get("espera_ia"))
        self.assertEqual(RT.ROTINA.get("etapa"), "fim")
        self.assertEqual(RT.ROTINA["repescar"], ["saidas"])
        RT.ROTINA["em_curso"] = True
        self.mock(RT, "REPESCAR_NOS_TESTES", new=True)
        self.mock(RT.time, "sleep")
        RT._repescar_sem_ia()
        self.assertEqual(etapas[-1], ("GEREST", None))
        self.assertEqual(revisar_mock.call_count, 3)
        self.assertEqual(RT.ROTINA["saidas_feitas"], NOITE)
        self.assertEqual(RT.ROTINA["repescar"], [])

    def test_revisao_recusada_pula_para_a_proxima_saida_da_caixa(self):
        estados = [self.gravar("saida1.json", {}), self.gravar("saida2.json", {})]
        self.mock(AN, "fila_revisoes_saida", return_value=[
            ("hoje", NUMERO, "saida", "", estados[0]), ("ontem", PRIMEIRA, "saida", "", estados[1])])
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN.FP, "ceder", return_value=True)
        espera = AN.EsperaIA(PAUSA, item=NUMERO)
        rodar = self.mock(AN, "_executar_saida_avulsa", side_effect=[(1, espera), (0, "")])
        self.mock(N, "modulo_resumo", return_value=Mock(revisao_cartao=Mock(return_value={})))
        self.assertEqual(AN.revisar_saidas(limite=1, na_rotina=True), (1, [], espera))
        self.assertEqual([c.args[0] for c in rodar.call_args_list], [NUMERO, PRIMEIRA])
        self.assertNotIn("saida_revisada", json.loads(estados[0].read_text()))
        self.assertIn("saida_revisada", json.loads(estados[1].read_text()))

    def test_repescagem_nao_fecha_saidas_recusadas_ao_atingir_limite_da_caixa(self):
        unidade = sei_unidades.ativa()
        self.mock(N, "ROTINA_REVISOES_SAIDA", new=1)
        self.mock(CM, "unidades_coletadas", return_value=[unidade])
        RT.ROTINA.update(revisoes_por_caixa={unidade: 1}, revisoes_validas=1)
        revisar = self.mock(AN, "revisar_saidas")
        self.assertEqual(RT._revisar_saidas_da_noite(NOITE, retomar=True), (1, 0))
        revisar.assert_not_called()
        self.assertIsNone(RT.ROTINA.get("saidas_feitas"))

    def test_remessa_publicada_antes_de_reiniciar_nao_roda_de_novo(self):
        estado = self.gravar("estado.json", {})
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "entradas_processo_avulso", return_value=[])
        self.mock(AN, "instrucao_de", return_value="revise")
        self.mock(AN.FP, "ceder", return_value=True)
        self.mock(AN, "_saida_avulsa_valida", side_effect=lambda d, *_: isinstance(d, dict) and d.get("valida"))
        self.mock(AN, "metadados_ia_avulsa", return_value={})
        self.mock(N, "modulo_resumo", return_value=Mock(revisao_cartao=Mock(return_value={})))
        self.mock(AN, "fila_revisoes_saida", return_value=[
            ("2026-12-09", NUMERO, "saida", "2026-12-09|DESTINO", estado),
        ])
        executar = self.mock(AN, "executar_arquivos_avulsos", return_value={"revisao.json": '{"valida":true,"remessa_chave":"2026-12-09|DESTINO"}'})
        self.assertEqual(AN.revisar_saidas(na_rotina=True), (1, [], False))
        estado.write_text("{}")  # simula reinício entre publicar a revisão e marcar a fila
        self.assertEqual(AN.revisar_saidas(na_rotina=True), (1, [], False))
        executar.assert_called_once()
        self.assertEqual(json.loads(estado.read_text())["remessas_revisadas"], ["2026-12-09|DESTINO"])

    def test_corte_diurno_preserva_recuperacao_existente(self):
        renovar = self.mock(RT, "ler_uso_de_todas")
        ocupar = self.mock(N.tarefa, "ocupar")
        self.mock(N, "dia_com_expediente", return_value=True)
        self.mock(N, "ROTINA_DIAS", new=tuple(range(7)))
        self.mock(N, "RECUPERAR_ATE", new="12:00")
        self.mock(AN, "rotina_estendida", return_value=False)
        manha = VIRADA.replace(hour=7)
        RT.pausar_rotina_ia(AN.EsperaIA(PAUSA, item=NUMERO, etapa="novidades"))
        RT.retomar_espera_relogio(manha)
        renovar.assert_not_called()
        ocupar.assert_not_called()
        self.assertEqual(RT.noite_pendente(manha).isoformat(), "2026-12-09")
        RT.gravar_rotina(etapa="profundas", parou_em="profundas")
        self.assertIsNone(RT.noite_pendente(manha))
