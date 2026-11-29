import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import sei_bot as B
import sei_unidades as U
from jasei import fila_pedidos as FP

N, US = B.N, B.US
PROCESSO = "26180000000011"


class FilaPedidosTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(N, "BASE", base))
        self.enterContext(patch.object(N, "tarefa", N.Tarefa()))
        self.enterContext(patch.object(N, "analise_da_fila", N.Tarefa()))
        self.enterContext(patch.object(N, "analise_de_fundo", N.Tarefa()))
        self.enterContext(patch.object(N, "ATUAL", threading.local()))
        self.enterContext(patch.object(N, "CHAT_ID", 900))
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.niveis = {1: "servidor", 2: "servidor", 3: "servidor", 900: "admin"}
        self.enterContext(patch.object(US, "nivel_de", side_effect=self.niveis.get))
        self.enterContext(patch.object(US, "unidades_do_chat", return_value=["GEREST", "GERCON", "DIRPPO"]))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=1))
        self.enterContext(patch.object(N, "api", side_effect=AssertionError("Telegram em teste")))
        self.evento = self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(US, "nome_de", side_effect=lambda chat: f"Pessoa {chat}"))
        self.addCleanup(self.limpar)

    def limpar(self):
        FP.esvaziar()
        N.tarefa.liberar()
        self.esperar_fila()

    def esperar_fila(self):
        with FP.trava:
            worker = FP.worker
        if worker:
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())

    def pedir(self, chat, rotulo, funcao, *, unidade="GERCON", **opcoes):
        N.ATUAL.chat = chat
        with U.usar(unidade):
            return FP.pedir(rotulo, funcao, **opcoes)

    def mensagens(self, chat=None):
        return [c.args[0] for c in self.enviar.call_args_list if chat is None or c.kwargs.get("chat") == chat]

    def test_pedido_real_enfileira_e_libera_na_ordem_com_chat_e_unidade(self):
        self.assertTrue(N.tarefa.ocupar("rotina"))
        vistos = []

        def pergunta(texto):
            vistos.append((texto, N.chat_atual(), U.ativa()))

        with (patch.object(B.AN, "achar_claude", return_value="claude"),
              patch.object(B.Q, "pausa_semanal", return_value=False),
              patch.object(B.PG, "_responder_ja_sei", side_effect=pergunta)):
            N.ATUAL.chat = 1
            with U.usar("GERCON"):
                B.PG.responder_ja_sei("primeira")
            self.pedir(2, "segundo", lambda: vistos.append(("segundo", N.chat_atual(), U.ativa())),
                       unidade="DIRPPO")
            self.assertEqual(vistos, [])
            self.assertEqual(self.mensagens(1)[0],
                             "📋 Seu pedido (pergunta ao Já SEI!) entrou na fila: é o 1º. Aviso quando começar.")
            botao = self.enviar.call_args_list[0].kwargs["botoes"]["inline_keyboard"][0][0]
            self.assertEqual(botao["text"], "✖️ Cancelar")
            N.tarefa.liberar()
            self.esperar_fila()
        self.assertEqual(vistos, [("primeira", 1, "GERCON"), ("segundo", 2, "DIRPPO")])
        self.assertIn("▶️ Começando seu pedido: segundo.", self.mensagens(2))
        self.assertEqual(N.chat_atual(), 2)

    def test_roteador_enfileira_varredura_e_botao_cancela(self):
        N.tarefa.ocupar("rotina")
        msg = {"chat": {"id": 900, "type": "private"}, "text": f"/varrer {PROCESSO}"}
        with (patch.object(B.MN, "garantir_teclado"), patch.object(N, "registrar"),
              patch.dict(B.RT.ROTINA, em_curso=False), patch.object(N, "api") as api,
              patch.object(N, "rodar_em_segundo_plano") as rodar):
            B.RO.tratar(msg)
            botao = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]
            B.RO.tratar_botao({"id": "teste", "data": botao["callback_data"],
                              "message": {"chat": {"id": 900}, "message_id": 1}})
        api.assert_called_once()
        self.assertEqual(FP.pendentes, [])
        self.assertTrue(self.mensagens(900)[-1].startswith("✖️ Pedido cancelado"))
        rodar.assert_not_called()

    def test_cancelamento_e_situacao_por_chat(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        self.pedir(1, "análise", executar)
        self.pedir(2, "leitura", executar)
        primeiro, segundo = (p.id for p in FP.pendentes)
        self.assertIn("2º · leitura · Pessoa 2", "\n".join(FP.linhas(2, False)))
        self.assertNotIn("Pessoa 1", "\n".join(FP.linhas(2, False)))
        self.assertIn("1º · análise · Pessoa 1", "\n".join(FP.linhas(900, True)))
        FP.cancelar(primeiro, 2)
        self.assertEqual(len(FP.pendentes), 2)
        FP.cancelar(primeiro, 1)
        FP.cancelar(segundo, 900)
        self.assertEqual(FP.pendentes, [])
        self.assertIn("✖️ Pedido cancelado (análise).", self.mensagens(1))
        self.assertIn("✖️ Pedido cancelado (leitura).", self.mensagens(2))
        executar.assert_not_called()

    def test_limite_e_duplicata_por_funcao_e_processo(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        for final in range(4):
            self.pedir(1, f"análise {final}", executar, processos=(f"2618000000001{final}",))
        self.pedir(1, "a mesma análise", executar, processos=("26.18.000000001-1",))
        self.assertEqual(len(FP.pendentes), 3)
        self.assertIn("📋 Você já tem 3 pedidos na fila. Aguarde ou cancele um deles.", self.mensagens(1))
        self.assertIn("📋 Seu pedido (análise 1) já está na fila: é o 2º.", self.mensagens(1))

    def test_falha_nao_trava(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        def falhar():
            N.tarefa.ocupar("pedido com falha")
            raise ValueError("simulada")

        self.pedir(1, "falha", falhar)
        self.pedir(2, "seguinte", executar)
        N.tarefa.liberar()
        self.esperar_fila()
        executar.assert_called_once_with()
        self.assertTrue(any(c.kwargs.get("onde") == "fila de pedidos" for c in self.evento.call_args_list))

    def test_finalizar_tudo_esvazia_e_avisa(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        self.pedir(1, "análise", executar)
        self.pedir(2, "leitura", executar)
        with (patch.object(B.CM, "gravar_kill"), patch.object(B.CM, "matar_filhos", return_value=True),
              patch.object(B.RT, "parar_recuperacao"), patch.object(B.RT, "resolver_queda"),
              patch.dict(B.RT.ROTINA, em_curso=False), patch.dict(B.RT.RETOMADA, msg=None),
              patch.dict(B.RT.RECUPERACAO, msg=None), patch.dict(B.RT.MINUC),
              patch.dict(B.D.DOM), patch.dict(B.RT.FUNDO)):
            N.ATUAL.chat = 900
            B.CM.finalizar_tudo()
        self.assertEqual(FP.pendentes, [])
        self.assertIn("🛑 Pedido cancelado (análise).", self.mensagens(1))
        self.assertIn("🛑 Pedido cancelado (leitura).", self.mensagens(2))
        executar.assert_not_called()

    def test_rotina_cede_entre_varreduras(self):
        vistos = []

        def conferir(sigla, *args):
            vistos.append(sigla)
            if sigla == "GEREST":
                self.pedir(1, "análise", lambda: vistos.append("pedido"))
            return 0

        with (patch.object(B.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"]),
              patch.object(B.RT, "_conferencia_leve_unidade", side_effect=conferir),
              patch.dict(B.RT.ROTINA, em_curso=False)):
            B.RT.conferencia_leve()
        self.esperar_fila()
        self.assertEqual(vistos, ["GEREST", "pedido", "GERCON"])

    def test_chegada_com_claude_ocupado_e_preferencia_antes_de_nova_tarefa(self):
        vistos = []
        with N.vez_do_claude(lambda: False) as livre:
            self.assertTrue(livre)
            self.pedir(1, "análise", lambda: vistos.append("pedido"))
            self.assertFalse(N.tarefa.ocupar("automática"))
            self.assertEqual(vistos, [])
        self.esperar_fila()
        self.assertEqual(vistos, ["pedido"])

    def test_revalida_nivel_processo_e_unidade(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        for chat in (1, 2, 3):
            self.pedir(chat, "análise", executar, processos=(PROCESSO,))
        self.niveis[1] = "observador"
        self.acesso.side_effect = lambda chat, n: chat != 2
        US.unidades_do_chat.side_effect = lambda chat: ["GEREST"] if chat == 3 else ["GERCON"]
        N.tarefa.liberar()
        self.esperar_fila()
        executar.assert_not_called()
        self.acesso.assert_called_once_with(2, PROCESSO)
        for chat in (1, 2, 3):
            self.assertTrue(any("Seu acesso mudou" in msg for msg in self.mensagens(chat)))

    def test_reinicio_avisa_sem_reexecutar(self):
        N.tarefa.ocupar("rotina")
        executar = Mock()
        self.pedir(1, "análise", executar)
        estado = FP.arquivo().read_text()
        self.assertEqual(json.loads(estado), [{"chat": 1, "rotulo": "análise"}])
        # Simula outro processo do robô, que tem a lista em memória vazia.
        FP.esvaziar()
        FP.arquivo().write_text(estado)
        FP.avisar_reinicio()
        FP.avisar_reinicio()
        aviso = "⚠️ Reiniciei e perdi seu pedido (análise). Faça o pedido de novo."
        self.assertEqual(self.mensagens(1).count(aviso), 1)
        self.assertEqual(json.loads(FP.arquivo().read_text()), [])
        executar.assert_not_called()
