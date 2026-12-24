"""Paradas locais e confirmação global, com Telegram e SEI simulados."""
import threading
import time
import unittest
from uuid import UUID
from contextlib import ExitStack
from unittest.mock import Mock, patch

from jasei import antigravity as AG, comandos as CM, menu as MN, nucleo as N
from jasei import roteador as RO, rotinas as RT, usuarios as US


class PararStatusTests(unittest.TestCase):
    def setUp(self):
        pilha = self.enterContext(ExitStack())
        self.nivel = pilha.enter_context(patch.object(US, "nivel_de", return_value="admin"))
        self.enviar = pilha.enter_context(patch.object(N, "enviar", return_value=42))
        self.editar = pilha.enter_context(patch.object(N, "editar", return_value=42))
        for objeto, nomes in ((N, ("api", "registrar", "conversa", "verificar_sessao")),
                              (RT, ("avisar_rotina_em_curso", "resolver_queda", "gravar_rotina")),
                              (MN, ("garantir_teclado", "cancelar_senha_assinatura")),
                              (RO.PJ, ("sair",))):
            for nome in nomes:
                pilha.enter_context(patch.object(objeto, nome))
        pilha.enter_context(patch.object(US, "sem_caixa", return_value=False))
        pilha.enter_context(patch.object(US, "ler_usuarios", return_value={"recusados": []}))
        pilha.enter_context(patch.object(CM.SC, "chrome_na_porta", return_value=False))
        pilha.enter_context(patch.object(CM, "pasta_mais_recente", return_value=None))
        pilha.enter_context(patch.object(N, "modulo_resumo", side_effect=OSError))
        pilha.enter_context(patch.object(CM.D, "linha_dom_status", return_value=[]))
        pilha.enter_context(patch.object(CM.FP, "linhas", return_value=[]))
        pilha.enter_context(patch.object(CM, "linhas_atividades", return_value=[]))
        pilha.enter_context(patch.object(CM, "atividade_recente", return_value=([], "")))
        pilha.enter_context(patch.object(CM, "fundo_pausado_ate", return_value=0))
        pilha.enter_context(patch.object(N, "ANALISE_ATIVA", False))
        pilha.enter_context(patch.dict(N.KILL, ativo=False))
        pilha.enter_context(patch.dict(RT.MINUC, ativa=False, parar=False))
        pilha.enter_context(patch.dict(RT.FUNDO, atual="", proc=None, parado=False))
        pilha.enter_context(patch.dict(RT.ROTINA, em_curso=False))
        pilha.enter_context(patch.dict(RT.RECUPERACAO, parada=None))
        self.pausar_fundo = pilha.enter_context(patch.object(CM, "pausar_fundo"))
        for nome in ("tarefa", "analise_da_fila", "analise_de_fundo"):
            pilha.enter_context(patch.object(N, nome, N.Tarefa()))
        pilha.enter_context(patch.object(N, "PAINEIS", {}))
        pilha.enter_context(patch.object(CM, "CONFIRMACOES_PARAR", {}))
        pilha.enter_context(patch.object(AG, "EM_USO", set()))
        pilha.enter_context(patch.object(AG, "TRABALHOS_EM_USO", {}))

    def toque(self, dado):
        RO.tratar_botao({"id": "toque", "data": dado, "message": {"chat": {"id": 123}, "message_id": 42}})

    def trabalho(self, tarefa, nome):
        painel = N.Painel(nome)
        self.assertTrue(tarefa.ocupar(nome, painel))
        tarefa.proc = Mock()
        return painel

    def test_situacao_termina_com_versao_e_horario(self):
        with patch.object(N, "VERSAO", "2026-12-06.1"), \
                patch.object(CM.FP, "linhas", return_value=["<b>Fila de pedidos</b>"]):
            CM.cmd_status()
        texto = self.enviar.call_args.args[0]
        self.assertLess(texto.index("O que estou fazendo agora"), texto.index("Login no SEI"))
        self.assertLess(texto.index("Login no SEI"), texto.index("Fila de pedidos"))
        self.assertRegex(texto.splitlines()[-1],
                         r"<i>Versão 2026-12-06\.1 · Atualizado em \d{2}/\d{2}/\d{4} às \d{2}:\d{2}</i>")

    def test_mostra_cada_conta_trabalhando_so_ao_administrador(self):
        painel = self.trabalho(N.tarefa, "Varredura")
        painel.chat = N.CHAT_ID
        N.analise_da_fila.ocupar("análise de 26.18.000000001-1")
        N.analise_de_fundo.ocupar("análise da caixa")
        self.addCleanup(N.analise_da_fila.liberar)
        self.addCleanup(N.analise_de_fundo.liberar)
        agora = time.time()
        uso = {"b": {"conta": "conta3", "vaga": N.analise_de_fundo, "unidade": "GERCON", "desde": agora - 60},
               "a": {"conta": "conta1", "vaga": N.analise_da_fila, "unidade": "GEREST", "desde": agora - 180}}
        resumo = Mock(formatar_numero=lambda n: "26.18.000000001-1")
        with patch.object(CM.AN.piloto, "_POR_IDENT", uso), patch.object(N, "modulo_resumo", return_value=resumo):
            texto = painel.montar()
            self.assertIn("2 análises ao mesmo tempo", texto)
            self.assertIn("🧠 <b>Claude 1</b> · Analisando 26.18.000000001-1\n▰▰▰▰▰▰▰▰▰▱ 90 % · GEREST · há ", texto)
            self.assertLess(texto.index("Claude 1"), texto.index("Claude 3"))
            painel.chat = -1
            self.assertNotIn("Claude", painel.montar())
            uso.pop("b")
            painel.chat = N.CHAT_ID
            self.assertNotIn("Claude", painel.montar())

    def test_painel_para_so_a_propria_analise(self):
        painel = self.trabalho(N.tarefa, "Análise A")
        self.trabalho(N.analise_da_fila, "Análise B")
        painel.atualizar()
        dado = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]["callback_data"]
        self.assertEqual(dado, f"go:parar:{painel.id}")
        RT.ROTINA["em_curso"] = True
        RT.RECUPERACAO["parada"] = threading.Event()
        RT.FUNDO.update(atual="processo C", proc=Mock())
        self.toque(dado)
        self.assertTrue(N.tarefa.parar)
        N.tarefa.proc.send_signal.assert_called_once()
        self.assertFalse(N.analise_da_fila.parar)
        with N.usar_tarefa(N.analise_da_fila):
            self.assertFalse(N.tarefa_interrompida())
        N.analise_da_fila.proc.send_signal.assert_not_called()
        self.assertTrue(RT.ROTINA["em_curso"])
        self.assertFalse(RT.RECUPERACAO["parada"].is_set())
        RT.FUNDO["proc"].kill.assert_not_called()
        RT.resolver_queda.assert_not_called()
        self.pausar_fundo.assert_not_called()
        self.assertIn("O resto continua.", self.enviar.call_args.args[0])
        painel.concluir("Fim")
        self.assertNotIn(painel.id, N.PAINEIS)
        self.toque(dado)
        self.assertEqual(self.enviar.call_args.args[0], "Esse trabalho já terminou.")

    def test_botao_antigo_com_zero_um_ou_dois_trabalhos(self):
        with patch.object(CM, "cmd_status") as status:
            self.toque("go:parar")
            status.assert_called_once()
            status.reset_mock()
            self.trabalho(N.tarefa, "Análise A")
            self.toque("go:parar")
            self.assertTrue(N.tarefa.consumir_parada_local())
            status.assert_not_called()
            self.trabalho(N.analise_da_fila, "Análise B")
            self.toque("go:parar")
            status.assert_called_once()
            self.assertFalse(N.tarefa.parar)
            self.assertFalse(N.analise_da_fila.parar)

    def test_status_lista_trabalhos_e_restringe_botoes(self):
        painel = self.trabalho(N.tarefa, "Pedido A")
        self.trabalho(N.analise_da_fila, "Análise B")
        self.trabalho(N.analise_de_fundo, "Análise C")
        profunda = Mock()
        RT.FUNDO.update(atual="processo D", proc=profunda, inicio=10)
        RT.MINUC.update(ativa=True, painel=N.Painel("Aprofundadas"), atual="processo E")
        RT.ROTINA.update(em_curso=True, etapa="analise")
        RT.RECUPERACAO["parada"] = threading.Event()
        AG.EM_USO.update(("agy2", "codex"))
        AG.TRABALHOS_EM_USO.update(agy2=(N.tarefa, N.tarefa.inicio, "gemini"),
                                   codex=(N.analise_da_fila, N.analise_da_fila.inicio, "codex"))
        CM.cmd_status()
        texto = self.enviar.call_args.args[0]
        for trecho in ("O que estou fazendo agora", "Pedido A", "Análise B", "Análise C", "processo D",
                       "processo E", "Rotina", "Recuperação", "Gemini 2", "Codex"):
            self.assertIn(trecho, texto)
        linhas = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertIn([N.b("🛑 Parar TUDO", "ks:pedir")], linhas)
        paradas = [b for linha in linhas for b in linha if b["callback_data"].startswith("go:parar:")]
        self.assertEqual(len(paradas), 9)
        self.assertIn(N.b("🛑 Parar Tarefa", f"go:parar:{painel.id}"), paradas)
        for botao in paradas:
            self.assertLessEqual(len(botao["text"]), 20)
            self.assertLessEqual(len(botao["callback_data"].encode()), 64)
        self.toque(next(b["callback_data"] for b in paradas if b["text"] == "🛑 Parar Prof. fundo"))
        profunda.kill.assert_called_once()
        self.assertFalse(RT.MINUC["parar"])
        self.toque(next(b["callback_data"] for b in paradas if b["text"] == "🛑 Parar Codex 1"))
        self.assertTrue(N.analise_da_fila.parar)
        self.assertFalse(N.tarefa.parar)
        self.nivel.return_value = "analista"
        CM.cmd_status()
        linhas = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertFalse(any(b["callback_data"].startswith(("ks:", "go:parar")) for linha in linhas for b in linha))

    def test_confirmacao_global_e_permissoes(self):
        tokens = [UUID(digito * 32) for digito in "123"]
        with (patch.object(CM, "cmd_parar") as parar, patch.object(CM, "finalizar_tudo") as travar,
              patch.object(N, "em_thread", side_effect=lambda fn: fn()),
              patch.object(CM.uuid, "uuid4", side_effect=tokens)):
            def confirmar():
                self.toque("ks:pedir")
                linhas = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
                return {linha[0]["text"]: linha[0]["callback_data"] for linha in linhas}

            botoes = confirmar()
            parar.assert_not_called()
            travar.assert_not_called()
            self.toque(botoes["✖️ Cancelar"])
            self.toque(botoes["🛑 Sim, parar tudo"])
            parar.assert_not_called()
            travar.assert_not_called()
            botoes = confirmar()
            self.toque(botoes["🛑 Sim, parar tudo"])
            parar.assert_called_once_with("")
            travar.assert_not_called()
            botoes = confirmar()
            self.toque(botoes["🔒 Parar e travar"])
            travar.assert_called_once()
            parar.assert_called_once()
            self.nivel.return_value = "analista"
            with patch.object(US, "avisar_bloqueio") as bloqueio:
                for dado in ("ks:pedir", botoes["🛑 Sim, parar tudo"], botoes["🔒 Parar e travar"]):
                    self.toque(dado)
                self.assertEqual(bloqueio.call_count, 3)
            parar.assert_called_once()
            travar.assert_called_once()

    def test_comando_e_texto_parar_abrem_confirmacao_ou_status(self):
        with patch.object(CM, "botao_kill") as confirmar, patch.object(CM, "cmd_status") as status:
            for texto in ("/parar", "parar"):
                msg = {"chat": {"id": 123, "type": "private"}, "text": texto}
                self.nivel.return_value = "admin"
                RO.tratar(msg)
                self.nivel.return_value = "analista"
                RO.tratar(msg)
            self.assertEqual(confirmar.call_count, 2)
            self.assertEqual(status.call_count, 2)
            confirmar.assert_called_with("pedir")

    def test_lote_mostra_o_processo_atual_e_o_tempo_dele(self):
        # 23/12/2026 (dono): "análise da GEREST há 4 horas" era o lote inteiro
        painel = N.Painel("Análise das novidades · GEREST", "🧠")
        painel.inicio -= 4 * 3600
        painel.atualizar(None, etapa="🧠 A IA está lendo")
        for i, (numero, _) in N.percorrer_lote(painel, [("A", 1), ("B", 2)]):
            if i:
                painel.item = (*painel.item[:3], painel.item[3] - 180)
                painel.atualizar(None, etapa="🧠 outra etapa")
                self.assertIn(f"<b>2 de 2</b> · B · há {N.duracao(180)}", painel.montar())
                self.assertIn(f"Tempo total: {N.duracao(4 * 3600)} · faltam cerca de", painel.montar())
                self.assertIn("<b>50 %</b>", painel.montar())
                painel.faixa = (0.5, 0.2)                 # 2º lote das triagens: a barra segue de onde estava
                self.assertIn("<b>60 %</b>", painel.montar())
                break
        self.assertNotIn("do lote", painel.montar())
        self.assertEqual([0], [i for i, _ in N.percorrer_lote(None, [("A", 1)])])

    def test_teclado_antigo_ainda_abre_status(self):
        with patch.object(CM, "cmd_status") as status:
            for texto in ("⏳ Situação", "⏳ Status"):
                MN.texto_livre(texto)
        self.assertEqual(status.call_count, 2)
