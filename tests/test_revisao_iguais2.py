"""Regressões da segunda revisão com SEI, Claude e Telegram simulados."""
import importlib
import json
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_revisao_agy_iguais as fixtures

N, RT, CM, AN, SC, U = fixtures.N, fixtures.RT, fixtures.CM, fixtures.AN, fixtures.SC, fixtures.U
NOITE, NUMERO = fixtures.NOITE, fixtures.NUMERO


class RevisaoIguais2(TestCase):
    setUp = fixtures.RevisaoAgyIguais.setUp

    def test_leve_descarta_horario_que_expirou_esperando_a_vaga(self):
        prazo = datetime(2026, 11, 30, 10)
        N.tarefa.ocupar("pedido em curso")
        with (patch.object(RT, "datetime", wraps=datetime) as relogio,
              patch.object(RT, "time", wraps=RT.time) as tempo,
              patch.dict(RT.ROTINA, em_curso=False),
              patch.object(RT, "_conferencia_leve_unidade") as ler):
            relogio.now.side_effect = [prazo - timedelta(seconds=1), prazo]
            RT.conferencia_leve("09:00", prazo=prazo)
        tempo.sleep.assert_called_once_with(2)
        ler.assert_not_called()
        self.assertEqual(N.evento.call_args.kwargs["etapa"], "horario_perdido")
        self.assertEqual(N.evento.call_args.kwargs["horario"], "09:00")

    def test_parada_do_consumidor_chega_a_leitura_antes_da_liberacao(self):
        parou = threading.Event()
        liberar = N.analise_da_fila.liberar
        interromper = N.tarefa.interromper

        def interromper_leitura():
            interromper()
            parou.set()

        def resetar():
            liberar()
            N.analise_da_fila.parar = False

        def ler(sigla, **kwargs):
            if sigla != "DIRPPO":
                self.assertTrue(parou.wait(2))
                return -2, None
            return 0, None

        def analisar(*args, **kwargs):
            N.tarefa_atual().parar = True

        with (patch.object(CM, "coletar_unidade", side_effect=ler),
              patch.object(CM, "analisar_novos_da_unidade", side_effect=analisar),
              patch.object(N.analise_da_fila, "liberar", side_effect=resetar),
              patch.object(N.tarefa, "interromper", side_effect=interromper_leitura),
              patch.object(SC, "avisar_erro_admin") as avisar):
            self.assertFalse(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        self.assertTrue(parou.is_set())
        avisar.assert_not_called()

    def test_login_reservado_le_stdout_e_rejeita_json_antigo_de_sucesso(self):
        N.tarefa.ocupar("varredura", chrome=True)
        envios = self.base / "envios"
        envios.mkdir()
        (envios / "_preparar.json").write_text('{"ok":true,"mensagem":"login anterior"}', encoding="utf-8")
        proc = Mock(returncode=1, communicate=Mock(return_value=("O SEI recusou a credencial", None)))
        with (patch.object(SC, "tem_credencial", return_value=True),
              patch.dict(SC.LOGIN, falhas=0, recusada=False, avisou=False),
              patch.object(N.subprocess, "Popen", return_value=proc)):
            self.assertFalse(SC.entrar_no_sei(avisar=False, vaga_reservada=True))
            self.assertTrue(SC.LOGIN["recusada"])
        self.assertIsNone(N.tarefa.proc)

    def test_parada_antes_do_popen_fecha_painel_sem_executar_callback(self):
        for kill in (False, True):
            with self.subTest(kill=kill), patch.dict(N.KILL, ativo=kill):
                N.tarefa.ocupar("varredura", chrome=True)
                N.tarefa.parar = not kill
                painel = Mock(msg=123)
                fim = Mock()
                with patch.object(N.subprocess, "Popen") as abre:
                    self.assertFalse(N.rodar_em_segundo_plano("varredura", ["python", "coleta.py"], fim,
                                                            painel=painel, sincrono=True, vaga_reservada=True))
                painel.concluir.assert_called_once()
                self.assertEqual(painel.concluir.call_args.args[1], "🛑")
                fim.assert_not_called()
                abre.assert_not_called()
                N.tarefa.liberar()

    def test_cancelamento_durante_leitura_com_codigo_zero_nao_marca_nem_alardeia(self):
        for kill in (False, True):
            with self.subTest(kill=kill), patch.dict(N.KILL, ativo=False):
                def esperar():
                    if kill:
                        N.KILL["ativo"] = True
                    else:
                        N.tarefa.interromper()
                    return 0

                proc = Mock(stdout=["[1/2] processo"], wait=Mock(side_effect=esperar))
                painel = Mock(msg=123)
                with (patch.object(N, "Painel", return_value=painel),
                      patch.object(N.subprocess, "Popen", return_value=proc) as abrir,
                      patch.object(SC, "avisar_erro_admin") as avisar,
                      patch.object(CM, "analisar_novos_da_unidade") as analisar):
                    self.assertFalse(CM.rotina_outras_unidades(completa=True, noite=NOITE))
                abrir.assert_called_once()
                avisar.assert_not_called()
                analisar.assert_not_called()
                self.assertEqual(painel.concluir.call_args.args[1], "🛑")
                with U.usar("DIRPPO"):
                    self.assertIsNone(RT.completa_registrada(NOITE))

    def test_codigo_zero_com_lista_incompleta_nao_vale_como_leitura(self):
        resultados = [Mock(stdout=["LISTA INCOMPLETA: teste"], wait=Mock(return_value=0)),
                      Mock(stdout=[], wait=Mock(return_value=0))]
        with (patch.object(CM, "unidades_coletadas", return_value=["DIRPPO", "GEREST"]),
              patch.object(N.subprocess, "Popen", side_effect=resultados),
              patch.object(CM, "analisar_novos_da_unidade") as analisa):
            self.assertTrue(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        self.assertEqual([c.args[0] for c in analisa.call_args_list], ["GEREST"])
        with U.usar("DIRPPO"):
            self.assertIsNone(RT.completa_registrada(NOITE))

    def test_codigo_seis_espera_o_chrome_e_tenta_a_mesma_caixa(self):
        with (patch.object(CM, "coletar_unidade", side_effect=[(6, None), (0, None), (0, None), (0, None)]) as ler,
              patch.object(SC, "chrome_em_uso", side_effect=[True, False]),
              patch.object(CM.time, "sleep") as esperar,
              patch.object(CM, "analisar_novos_da_unidade")):
            self.assertTrue(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        self.assertEqual([c.args[0] for c in ler.call_args_list], ["DIRPPO", "DIRPPO", "GEREST", "GERCON"])
        self.assertEqual(esperar.call_count, 2)

    def test_sessao_perdida_para_as_leituras_mas_nao_a_rotina_e_avisa(self):
        with (patch.dict(RT.ROTINA, em_curso=True),
              patch.object(CM, "coletar_unidade", side_effect=[(0, None), (2, {"ultimas": ["PARADO: sessão caiu"]})]) as ler,
              patch.object(RT, "sei_pronto_para_rotina", return_value=2),
              patch.object(CM, "analisar_novos_da_unidade") as analisa,
              patch.object(RT, "rotina_continuar") as continua):
            RT.analisar_caixas_na_rotina(noite_completa=NOITE)
        continua.assert_called_once_with(da_fila=True)
        self.assertEqual([c.args[0] for c in ler.call_args_list], ["DIRPPO", "GEREST"])
        self.assertEqual([c.args[0] for c in analisa.call_args_list], ["DIRPPO", "GERCON"])
        self.assertIn("go:entrar", str(N.enviar.call_args.kwargs["botoes"]))

    def test_recuperacao_tem_limite_e_limpa_estado_na_falha_na_parada_e_no_kill(self):
        marca = f"noite {NOITE}"
        for evento in ("sem vaga", "falha", "parar", "kill", "exceção"):
            with (self.subTest(evento=evento), patch.dict(N.KILL, ativo=False), patch.dict(RT.ROTINA),
                  patch.dict(RT.RECUPERACAO, msg=None, noite=NOITE, escolhido=False),
                  patch.object(RT, "datetime", wraps=datetime) as relogio,
                  patch.object(CM, "varredura_rodando", return_value=evento == "sem vaga"),
                  patch.object(CM, "pausar_fundo"), patch.object(RT, "resolver_queda"),
                  patch.object(CM, "gravar_kill"), patch.object(CM, "matar_filhos"),
                  patch.dict(RT.MINUC), patch.dict(RT.FUNDO), patch.dict(CM.D.DOM),
                  patch.dict(RT.RETOMADA, msg=None)):
                relogio.now.return_value = datetime(2026, 11, 30, 10)
                RT.gravar_rotina(recuperacao_em_curso=marca)

                def rodar(**kwargs):
                    self.assertEqual(RT.ROTINA["recuperacao_em_curso"], marca)
                    if evento == "parar":
                        CM.cmd_parar("")
                    if evento == "kill":
                        CM.finalizar_tudo()
                    if evento in ("parar", "kill"):
                        self.assertTrue(kwargs["cancelada"].is_set())
                    if evento == "exceção":
                        raise RuntimeError("sintético")
                    return False

                with patch.object(CM, "rotina_outras_unidades", side_effect=rodar) as recupera:
                    if evento == "sem vaga":
                        with patch.object(RT.time, "monotonic", side_effect=[0, 60]):
                            RT.escolher_recuperacao("agora")
                        recupera.assert_not_called()
                    elif evento == "exceção":
                        with self.assertRaises(RuntimeError):
                            RT.escolher_recuperacao("agora")
                    else:
                        RT.escolher_recuperacao("agora")
                self.assertEqual(json.loads((self.base / "estado" / "_rotina.json").read_text())["recuperacao_em_curso"], "")

    def test_marcador_antigo_nao_esconde_retomada_de_tarefa_manual(self):
        with (patch.dict(RT.ROTINA), patch.dict(RT.RETOMADA),
              patch.object(N, "em_thread"), patch.object(RT.Q, "periodo_atual", return_value="diurna")):
            RT.retomar_depois_de_reiniciar({"tarefa": "[GERCON] varredura da caixa"},
                                           {"recuperacao_em_curso": "noite 2026-11-23"})
        self.assertIn("rz:varrer", str(N.enviar.call_args.kwargs["botoes"]))

    def test_reload_do_resumo_e_serializado_e_independe_da_caixa(self):
        modulo = SimpleNamespace(__file__=__file__, __name__="sei_resumo")
        entrou, aguarda, fim_segunda = threading.Event(), threading.Event(), threading.Event()
        chamadas = []

        def reload(_):
            chamadas.append(U.ativa())
            entrou.set()
            self.assertTrue(aguarda.wait(2))
            return modulo

        def ler(sigla, fim=None):
            with U.usar(sigla):
                N._recarregar(modulo)
            if fim:
                fim.set()

        with patch.dict(N._MODULO_LIDO_EM, clear=True), patch.object(importlib, "reload", side_effect=reload):
            primeira = threading.Thread(target=ler, args=("DIRPPO",), daemon=True)
            segunda = threading.Thread(target=ler, args=("GERCON", fim_segunda), daemon=True)
            primeira.start()
            self.assertTrue(entrou.wait(2))
            segunda.start()
            self.assertFalse(fim_segunda.wait(0.05))
            aguarda.set()
            primeira.join(2)
            segunda.join(2)
        self.assertEqual(chamadas, ["DIRPPO"])
        self.assertTrue(fim_segunda.is_set())

    def test_retomada_sem_sei_envia_avisos_e_confirma_antes_dos_lotes(self):
        with (U.usar("DIRPPO"), patch.dict(RT.ROTINA, em_curso=True), patch.object(CM, "unidades_coletadas", return_value=["DIRPPO"]),
              patch.object(N, "ANALISE_ATIVA", True), patch.object(N, "ANALISAR_APOS_VARREDURA", True),
              patch.object(AN, "achar_claude", return_value=True),
              patch.object(AN, "novidades_pendentes", return_value=[NUMERO]),
              patch.object(CM, "gerar_planilha_silenciosa"),
              patch.object(AN, "analisar_fila_da_noite"),
              patch.object(CM, "enviar_novidades", return_value=True) as novidades,
              patch.object(CM.R, "avisar_relacionados_novos", return_value=True) as relacionados):
            RT.marcar_completa(NOITE)

            def interromper_lote(**opcoes):
                self.assertTrue(RT.completa_notificada(NOITE))
                self.assertEqual(opcoes["dia_novidades"], NOITE.isoformat())
                N.tarefa_atual().parar = True

            with patch.object(AN, "_analisar_caixa_em_lotes", side_effect=interromper_lote):
                self.assertFalse(CM.rotina_outras_unidades(completa=True, noite=NOITE, preparar=lambda: False,
                                                          seguir_sem_sei=True))
            with patch.object(AN, "_analisar_caixa_em_lotes"):
                self.assertTrue(CM.rotina_outras_unidades(noite=NOITE))
        novidades.assert_called_once_with(dia=NOITE.isoformat())
        relacionados.assert_called_once_with(dia=NOITE.isoformat())

    def test_aviso_falhado_continua_pendente(self):
        with (U.usar("DIRPPO"), patch.object(CM, "unidades_coletadas", return_value=["DIRPPO"]),
              patch.object(N, "ANALISE_ATIVA", False), patch.object(CM, "gerar_planilha_silenciosa"),
              patch.object(CM, "enviar_novidades", return_value=True),
              patch.object(CM.R, "avisar_relacionados_novos", return_value=False)):
            RT.marcar_completa(NOITE)
            self.assertTrue(CM.rotina_outras_unidades(noite=NOITE))
            self.assertFalse(RT.completa_notificada(NOITE))

    def test_revisao_noturna_sem_saidas_nao_publica_painel(self):
        painel = Mock()
        with patch.object(AN, "fila_revisoes_saida", return_value=[]):
            self.assertEqual(AN.revisar_saidas(painel=painel, na_rotina=True), (0, [], False))
        painel.concluir.assert_not_called()

    def test_novidades_pendentes_consulta_data_arquivada_apos_a_leve(self):
        caminho = self.base / "caixa" / str(NOITE)
        hoje = caminho.with_name("2026-11-30")
        for pasta, dados in ((caminho, {"novos": [{"numero": NUMERO}]}), (hoje, {"novos": []})):
            pasta.mkdir(parents=True)
            (pasta / "_novidades.json").write_text(json.dumps(dados), encoding="utf-8")
        (hoje / "dados.json").write_text("{}", encoding="utf-8")
        with U.usar("GEREST"), patch.object(AN, "pasta_do_processo", return_value=hoje):
            self.assertEqual(AN.novidades_pendentes(), [])
            self.assertEqual(AN.novidades_pendentes(dia=str(NOITE)), [NUMERO])

    def test_lotes_da_noite_param_no_prazo_e_aceitam_data_das_novidades(self):
        with (patch.object(AN, "fim_da_noite", return_value=datetime(2026, 11, 30, 6)),
              patch.object(AN, "dentro_da_rotina", side_effect=[True, True, False]),
              patch.object(AN, "contar_sem_analise", return_value=2),
              patch.object(AN, "novidades_pendentes", return_value=[NUMERO]) as pendentes,
              patch.object(AN, "carimbar_lote"),
              patch.object(AN, "instrucao_de", return_value="instrução") as instrucao,
              patch.object(AN, "rodar_claude", return_value=(0, "")) as claude,
              patch.object(CM, "gerar_planilha_silenciosa")):
            AN._analisar_caixa_em_lotes(manter_tarefa=True, na_rotina=True, dia_novidades=str(NOITE))
        pendentes.assert_called_once_with(dia=str(NOITE))
        instrucao.assert_called_once_with("analisar-caixa.md", str(NOITE))
        claude.assert_called_once()
        self.assertIsNone(N.tarefa.prazo_claude)

    def test_transicao_da_rotina_impede_continuacao_de_analise_manual(self):
        def continuar(*, da_fila):
            self.assertTrue(da_fila)
            self.assertTrue(RT.ROTINA["analisando_caixas"])
            AN.analisar_caixa_em_lotes()

        with (patch.dict(RT.ROTINA, em_curso=True), patch.object(N, "em_thread") as agenda,
              patch.object(CM, "rotina_outras_unidades", return_value=True),
              patch.object(AN, "_analisar_caixa_em_lotes"),
              patch.object(RT, "rotina_continuar", side_effect=continuar) as continua):
            RT.analisar_caixas_na_rotina()
            self.assertFalse(RT.ROTINA.get("analisando_caixas"))
        continua.assert_called_once_with(da_fila=True)
        agenda.assert_not_called()

    def test_pergunte_enfileira_imediatamente_quando_o_claude_esta_ocupado(self):
        PG = CM.PG
        FP = PG.FP
        with (patch.object(AN, "achar_claude", return_value="claude"),
              patch.object(PG, "_responder_ja_sei") as responder,
              patch.object(N, "em_thread", side_effect=lambda alvo, _entregar_tarefa=False: alvo()),
              patch.object(N.ATUAL, "chat", N.CHAT_ID, create=True)):
            try:
                with N.vez_do_claude(lambda: False, aguardar=False) as livre:
                    self.assertTrue(livre)
                    PG.responder_ja_sei("teste")
                    self.assertIn("entrou na fila", N.enviar.call_args.args[0])
                    responder.assert_not_called()
                    with FP.trava:
                        worker = FP.worker
                self.assertIsNotNone(worker)
                worker.join(timeout=3)
                self.assertFalse(worker.is_alive())
                responder.assert_called_once_with("teste")
            finally:
                FP.esvaziar()
                with FP.trava:
                    worker = FP.worker
                if worker:
                    worker.join(timeout=3)
                    self.assertFalse(worker.is_alive())

    def test_fundo_revalida_rotina_e_cota_ao_receber_a_trava(self):
        for origem, ativa in (("fundo", True), ("continua", False)):
            with self.subTest(origem=origem), patch.dict(RT.ROTINA, em_curso=False), patch.dict(RT.FUNDO):
                @contextmanager
                def vez(_):
                    RT.ROTINA["em_curso"] = ativa
                    yield True

                with (patch.object(RT, "_cota_minuciosa_de_fundo", side_effect=[True, True, False]),
                      patch.object(RT, "_documentos_da_pasta", return_value=({}, [])),
                      patch.object(AN, "instrucao_de"), patch.object(AN, "comando_claude"),
                      patch.object(N, "vez_do_claude", vez),
                      patch.object(N.subprocess, "Popen") as iniciar):
                    res = RT._minuciosa_de_fundo(None, NUMERO, origem, self.base)
                self.assertEqual(res, "parado" if ativa else "reservada")
                iniciar.assert_not_called()

    def test_status_nao_repete_o_processo_da_analise_da_fila(self):
        N.analise_da_fila.proc = SimpleNamespace(pid=22)
        with (patch.object(CM, "processos_do_robo", return_value=[(22, "duplicado", 3), (23, "outro", 3)]),
              patch.object(CM.Q, "ler_cota"), patch.object(CM.Q, "cota_batida", return_value=None),
              patch.object(AN, "rotina_estendida", return_value=None)):
            linhas = "\n".join(CM.linhas_atividades(datetime.now()))
        self.assertNotIn("duplicado", linhas)
        self.assertIn("outro", linhas)
