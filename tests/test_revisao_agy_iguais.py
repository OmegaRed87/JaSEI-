"""Regressões da revisão das quatro caixas. SEI, Claude e Telegram simulados."""
import json
import signal
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import sei_bot
import sei_caixa as C
import sei_unidades as U

N, RT, CM, AN, SC = sei_bot.N, sei_bot.RT, sei_bot.CM, sei_bot.AN, sei_bot.SC
NOITE = date(2026, 11, 29)
NUMERO = "26.18.000000001-1"


class RevisaoAgyIguais(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.base / "estado").mkdir()
        for obj, nome, valor in (
            (N, "BASE", self.base), (U, "BASE", self.base),
            (N, "tarefa", N.Tarefa()), (N, "analise_da_fila", N.Tarefa()), (N, "analise_de_fundo", N.Tarefa()),
            (N, "enviar", Mock()), (N, "evento", Mock()), (N, "Painel", Mock(side_effect=lambda *_: Mock())),
            (CM, "unidades_coletadas", lambda: ["DIRPPO", "GEREST", "GERCON"]),
            (AN, "dentro_da_rotina", Mock(return_value=True)),
        ):
            self.enterContext(patch.object(obj, nome, valor))
        self.enterContext(patch.dict(N.KILL, ativo=False))

    def test_1_parar_sinaliza_a_varredura_e_o_claude_e_cancela_a_fila(self):
        analise_iniciada, interrompida = threading.Event(), threading.Event()
        claude = Mock()
        navegador = Mock(stdout=[])
        sinais = []

        def analisar(sigla, **kwargs):
            self.assertEqual(sigla, "DIRPPO")
            N.tarefa_atual().proc = claude
            analise_iniciada.set()
            self.assertTrue(interrompida.wait(2))

        def esperar():
            self.assertTrue(analise_iniciada.wait(2))
            self.assertIs(N.tarefa.proc, navegador)
            self.assertTrue(N.tarefa.chrome)
            self.assertIn("GEREST", N.tarefa.nome)
            self.assertFalse(N.tarefa.ocupar("pedido concorrente"))
            CM.cmd_parar("")
            sinais.extend([N.tarefa.parar, N.analise_da_fila.parar])
            interrompida.set()
            return 130

        navegador.wait.side_effect = esperar
        with (patch.object(N.subprocess, "Popen", side_effect=[Mock(stdout=[], wait=Mock(return_value=0)), navegador]) as abre,
              patch.object(CM, "analisar_novos_da_unidade", side_effect=analisar) as analisa,
              patch.object(CM, "pausar_fundo"), patch.object(RT, "resolver_queda")):
            self.assertFalse(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        self.assertEqual(sinais, [True, True])
        navegador.send_signal.assert_called_once_with(signal.SIGINT)
        claude.send_signal.assert_called_once_with(signal.SIGINT)
        self.assertEqual(abre.call_count, 2)
        self.assertEqual(analisa.call_count, 1)
        self.assertFalse(N.tarefa.ocupada())
        self.assertFalse(N.analise_da_fila.ocupada())

    def test_1_status_mostra_paineis_e_botao_de_parar(self):
        N.tarefa.ocupar("varredura DIRPPO", chrome=True)
        N.analise_da_fila.ocupar("análise GEREST")
        with (patch.object(CM.US, "nivel_de", return_value="admin"),
              patch.object(CM.US, "permitido", return_value=True),
              patch.object(SC, "chrome_na_porta", return_value=False),
              patch.object(CM.D, "linha_dom_status", return_value=[]),
              patch.object(N, "ANALISE_ATIVA", False),
              patch.object(CM, "linhas_atividades", return_value=[]),
              patch.object(CM, "atividade_recente", return_value=([], "")),
              patch.object(CM, "fundo_pausado_ate", return_value=0)):
            CM.cmd_status()
        texto = N.enviar.call_args.args[0]
        self.assertIn("varredura DIRPPO", texto)
        self.assertIn("análise GEREST", texto)
        botoes = [b for linha in N.enviar.call_args.kwargs["botoes"]["inline_keyboard"] for b in linha]
        self.assertEqual({b["text"] for b in botoes if b["callback_data"].startswith("go:parar:")},
                         {"⏹️ Parar Tarefa", "⏹️ Parar Anál. fila"})

    def test_1_kill_tem_o_mesmo_alcance_e_a_trava_impede_outro_claude(self):
        for tarefa in (N.tarefa, N.analise_da_fila):
            tarefa.ocupar("tarefa ativa")
            tarefa.proc = Mock()
        with (patch.object(CM, "gravar_kill"), patch.object(CM, "matar_filhos"),
              patch.object(RT, "resolver_queda"), patch.dict(RT.ROTINA, em_curso=False),
              patch.dict(RT.RETOMADA, msg=None), patch.dict(RT.RECUPERACAO, msg=None),
              patch.dict(RT.FUNDO), patch.dict(RT.MINUC), patch.dict(CM.D.DOM)):
            CM.finalizar_tudo()
        for tarefa in (N.tarefa, N.analise_da_fila):
            self.assertTrue(tarefa.parar)
            tarefa.proc.send_signal.assert_called_once_with(signal.SIGKILL)
        N.KILL["ativo"] = False
        inicio, libera, entrou = threading.Event(), threading.Event(), threading.Event()

        def segunda():
            inicio.set()
            with N.vez_do_claude(lambda: False) as livre:
                if livre:
                    entrou.set()
            libera.set()

        with N.vez_do_claude(lambda: False) as livre:
            self.assertTrue(livre)
            thread = threading.Thread(target=segunda, daemon=True)
            thread.start()
            self.assertTrue(inicio.wait(2))
            self.assertFalse(entrou.wait(0.05))
        self.assertTrue(libera.wait(2))
        self.assertTrue(entrou.is_set())
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())

    def test_1_sonda_minima_da_cota_pode_rodar_em_paralelo(self):
        evento = json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"five_hour": {"utilization": 0.15}}}})
        resultado = Mock(stdout=evento, returncode=0)
        with (N.vez_do_claude(lambda: False), patch.object(AN, "achar_claude", return_value="claude"),
              patch.object(AN, "ambiente_claude", return_value={}),
              patch.object(N.subprocess, "run", return_value=resultado) as iniciar):
            self.assertEqual(RT.Q.ler_uso_pelo_claude_code()["sessao_pct"], 0.15)
        self.assertIn("haiku", iniciar.call_args.args[0])

    def test_2_login_com_vaga_reservada_preserva_o_processo_do_claude(self):
        N.tarefa.ocupar("varredura", chrome=True)
        N.analise_da_fila.ocupar("análise")
        login, claude = Mock(returncode=0), Mock()
        N.analise_da_fila.proc = claude
        envios = self.base / "envios"
        envios.mkdir()
        (envios / "_preparar.json").write_text('{"acao": "entrar", "ok": true}', encoding="utf-8")

        def comunicar(**kwargs):
            self.assertIs(N.tarefa.proc, login)
            self.assertIs(N.analise_da_fila.proc, claude)
            self.assertTrue(N.tarefa.chrome)
            return "", None

        login.communicate.side_effect = comunicar
        with (patch.object(SC, "tem_credencial", return_value=True), patch.dict(SC.LOGIN, recusada=False, avisou=False),
              patch.object(SC.subprocess, "Popen", return_value=login) as abre):
            self.assertFalse(SC.entrar_no_sei(avisar=False))
            self.assertTrue(SC.entrar_no_sei(avisar=False, vaga_reservada=True))
        abre.assert_called_once()
        self.assertIsNone(N.tarefa.proc)
        self.assertIs(N.analise_da_fila.proc, claude)

    def test_3_retomada_notifica_leitura_registrada_mas_ainda_nao_anunciada(self):
        with U.usar("DIRPPO"):
            RT.marcar_completa(NOITE)
        with (patch.object(CM, "unidades_coletadas", return_value=["DIRPPO"]),
              patch.object(CM, "coletar_unidade") as coleta,
              patch.object(CM, "enviar_novidades") as novidades,
              patch.object(CM.R, "avisar_relacionados_novos") as relacionados,
              patch.object(N, "ANALISE_ATIVA", False),
              patch.object(CM, "gerar_planilha_silenciosa")):
            for _ in range(2):
                self.assertTrue(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        coleta.assert_not_called()
        novidades.assert_called_once_with(dia=NOITE.isoformat())
        relacionados.assert_called_once_with(dia=NOITE.isoformat())
        with U.usar("DIRPPO"):
            self.assertTrue(RT.completa_notificada(NOITE))

    def test_4_recuperacao_interrompida_volta_a_ser_oferecida_apos_reinicio(self):
        agora = datetime(2026, 11, 30, 10)
        marca = f"noite {NOITE}"
        arq = self.base / "estado" / "_rotina.json"
        arq.write_text(json.dumps({"recuperada": marca, "recuperacao_em_curso": marca}), encoding="utf-8")
        with (patch.dict(RT.RECUPERACAO, noite=None), patch.object(N, "ROTINA_ATIVA", True),
              patch.object(N, "dia_com_expediente", return_value=True),
              patch.object(AN, "rotina_estendida", return_value=None)):
            self.assertEqual(RT.noite_pendente(agora), NOITE)

    def test_4_recuperacao_usa_dados_de_hoje_e_checkpoint_da_noite(self):
        with (patch.object(C, "date", wraps=date) as relogio,
              patch.dict(C.os.environ, SEI_DATA_DA_NOITE=str(NOITE), SEI_RECUPERACAO_DIURNA="1")):
            relogio.today.return_value = date(2026, 11, 30)
            self.assertEqual(C.pastas_da_coleta(completa=True),
                             (self.base / "caixa" / "2026-11-30", self.base / "caixa" / "2026-11-29"))

    def test_4_e_8_fila_diurna_usa_painel_atual_e_atualiza_planilha_sem_lote(self):
        analisados = []
        fila = {NUMERO: "2026-11-29T17:00:00"}

        def analisar(numero, painel):
            self.assertIs(N.tarefa_atual().painel, painel)
            analisados.append((U.ativa(), numero))
            return True, ""

        with (N.usar_tarefa(N.analise_da_fila), U.usar("DIRPPO"),
              patch.object(N, "ANALISE_ATIVA", True), patch.object(N, "ANALISAR_APOS_VARREDURA", False),
              patch.object(AN, "achar_claude", return_value=True), patch.object(AN, "dentro_da_rotina", return_value=False),
              patch.object(AN, "ler_fila_da_noite", return_value=fila),
              patch.object(AN, "pendentes_da_noite", return_value=fila),
              patch.object(AN.CC, "permite_com_troca", return_value=(True, "")),
              patch.object(AN, "_analisar_caixa_em_lotes") as lote,
              patch.object(AN, "analisar_processo_agora", side_effect=analisar),
              patch.object(CM, "gerar_planilha_silenciosa", side_effect=lambda: analisados.append("planilha"))):
            CM.analisar_novos_da_unidade("DIRPPO", recuperacao_diurna=True)
        lote.assert_not_called()
        self.assertEqual(analisados, [("DIRPPO", NUMERO), "planilha"])
        self.assertIn("DIRPPO", N.Painel.call_args.args[0])

    def test_5_paineis_distintos_e_cota_para_as_proximas_caixas(self):
        vistos = []

        def revisar(limite, *, painel, na_rotina):
            vistos.append((U.ativa(), painel))
            self.assertTrue(na_rotina)
            self.assertIs(N.tarefa.painel, painel)
            return 0, [], U.ativa() == "GEREST"

        with (patch.dict(RT.ROTINA, em_curso=True, ultima="noite teste"),
              patch.object(AN, "revisar_saidas", side_effect=revisar),
              patch.object(RT, "aprofundar_ate_o_fim", return_value=(0, 0)),
              patch.object(RT, "manutencao_da_rotina", return_value=""),
              patch.object(RT.Q, "ler_cota"), patch.object(RT.Q, "linhas_plano_status", return_value=[])):
            RT.rotina_continuar()
        self.assertEqual([sigla for sigla, _ in vistos], ["DIRPPO", "GEREST"])
        self.assertIsNot(vistos[0][1], vistos[1][1])

    def test_5_fim_da_rotina_e_parada_sao_verificados_entre_itens(self):
        arq = self.base / "estado" / "proc.json"
        arq.write_text("{}", encoding="utf-8")
        fila = [("", NUMERO, "saida", "", arq)] * 2
        with (patch.object(AN, "fila_revisoes_saida", return_value=fila),
              patch.object(AN, "dentro_da_rotina", side_effect=[True, False]),
              patch.object(AN, "pasta_do_processo", return_value=self.base),
              patch.object(N, "modulo_resumo", return_value=Mock(revisao_cartao=lambda _: {})),
              patch.object(AN, "_executar_saida_avulsa", return_value=(0, "")) as executar):
            self.assertEqual(AN.revisar_saidas(painel=Mock(), na_rotina=True), (1, [], True))
        executar.assert_called_once()

    def test_5_claude_nao_abre_depois_do_prazo_da_revisao(self):
        N.tarefa.prazo_claude = 0
        with patch.object(N.subprocess, "Popen") as abre:
            codigo, _, _ = AN._rodar_claude("revisar-processo.md")
        self.assertEqual(codigo, -3)
        abre.assert_not_called()

    def test_6_chrome_fechado_reabre_e_falha_global_aborta_sem_analisar_caixa_falha(self):
        with (patch.object(CM, "coletar_unidade", side_effect=[(0, None), (4, None), (4, None)]) as coleta,
              patch.object(SC, "reabrir_chrome_fechado", return_value=True) as reabrir,
              patch.object(N, "verificar_sessao", return_value=0),
              patch.object(CM, "analisar_novos_da_unidade") as analisa,
              patch.object(SC, "avisar_erro_admin")):
            self.assertFalse(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        reabrir.assert_called_once_with(vaga_reservada=True)
        self.assertEqual([c.args[0] for c in coleta.call_args_list], ["DIRPPO", "GEREST", "GEREST"])
        self.assertEqual([c.args[0] for c in analisa.call_args_list], ["DIRPPO"])

    def test_7_leve_mantem_reserva_e_login_recusado_mostra_botao(self):
        vistas = []

        def leve(sigla, hm, tentativa):
            self.assertTrue(N.tarefa.ocupada())
            self.assertFalse(N.tarefa.ocupar("outra tarefa"))
            vistas.append(sigla)
            return 0 if sigla == "DIRPPO" else 3

        with (patch.object(RT, "_conferencia_leve_unidade", side_effect=leve),
              patch.object(N, "ENTRAR_SOZINHO", True),
              patch.object(SC, "tem_credencial", return_value=True),
              patch.object(SC, "entrar_no_sei", return_value=False)):
            RT.conferencia_leve("09:00")
        self.assertEqual(vistas, ["DIRPPO", "GEREST"])
        self.assertIn("go:entrar", str(N.enviar.call_args.kwargs["botoes"]))
        self.assertFalse(N.tarefa.ocupada())

    def test_9_vaga_disputada_nao_penaliza_a_triagem_por_uma_hora(self):
        with (patch.object(N, "ANALISE_ATIVA", True), patch.dict(RT.ROTINA, em_curso=False),
              patch.dict(RT.MINUC, ativa=False), patch.dict(RT.FUNDO, atual=""),
              patch.object(RT.time, "sleep", side_effect=[None, None, StopIteration]),
              patch.object(CM, "fundo_pausado_ate", return_value=0),
              patch.object(AN, "achar_claude", return_value=True),
              patch.object(AN, "contar_sem_analise", return_value=1),
              patch.object(RT.Q, "plano_atualizado"),
              patch.object(RT.Q, "fundo_permite", return_value=(True, "")),
              patch.object(RT.Q, "cota_permite", return_value=(True, "")),
              patch.object(RT, "triagem_prioritaria", side_effect=[False, True]) as triagem):
            with self.assertRaises(StopIteration):
                RT.laco_fundo()
        self.assertEqual(triagem.call_count, 2)

    def test_9_retomada_avulsa_restabelece_unidade_registrada(self):
        for tarefa, opcao in (("varredura da caixa", "varrer"), ("análise da caixa", "analise_avulsa")):
            with (U.usar("GEREST"), patch.dict(RT.RETOMADA, msg=None), patch.dict(RT.ROTINA),
                  patch.object(N, "em_thread", side_effect=lambda *_, _entregar_tarefa=False: vistas.append(U.ativa())),
                  patch.object(CM, "cmd_varrer", side_effect=lambda _: vistas.append(U.ativa())),
                  patch.object(CM, "trocar_botoes")):
                vistas = []
                RT.retomar_depois_de_reiniciar({"tarefa": f"[GERCON] {tarefa}"}, {})
                RT.escolher_retomada(opcao)
                self.assertEqual(vistas, ["GERCON"])
                N.tarefa.liberar()
