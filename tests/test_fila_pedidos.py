import json
import signal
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
        self.enterContext(patch.object(N, "pedidos_extras", tuple(N.Tarefa() for _ in range(2))))
        self.enterContext(patch.object(N, "minutas_extras", tuple(N.Tarefa() for _ in range(2))))
        self.memoria = self.enterContext(patch.object(B.RT, "_memoria_livre_mb", return_value=0))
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

        with (
            patch.object(B.AN, 'achar_claude', return_value='claude'),
            patch.object(B.PG, '_responder_ja_sei', side_effect=pergunta),
        ):
            N.ATUAL.chat = 1
            with U.usar("GERCON"):
                B.PG.responder_ja_sei("primeira")
            self.pedir(2, "segundo", lambda: vistos.append(("segundo", N.chat_atual(), U.ativa())),
                       unidade="DIRPPO")
            self.assertEqual(vistos, [])
            self.assertEqual(self.mensagens(1)[0],
                             "📋 Pedido na fila · 1º lugar\npergunta ao Já SEI!\nAviso quando começar.")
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
        self.assertIn("📋 Pedido já na fila · 2º lugar\nanálise 1\nAviso quando começar.", self.mensagens(1))

    def test_admin_ve_andamento_e_fila_com_html_e_botoes(self):
        N.tarefa.ocupar("processo <reservado>")
        US.nome_de.side_effect = lambda chat: f"Pessoa <{chat}>"
        self.pedir(1, f"leitura & {PROCESSO}", Mock())
        self.pedir(2, "outra leitura", Mock())
        self.pedir(900, "meu <pedido>", Mock())
        self.assertEqual(len(self.mensagens(900)), 3)
        primeiro = self.mensagens(900)[0]
        self.assertIn(f"1º · leitura &amp; {PROCESSO} · Pessoa &lt;1&gt;", primeiro)
        aviso = self.mensagens(900)[-1]
        self.assertTrue(aviso.startswith("📋 Pedido na fila"))
        self.assertIn("processo &lt;reservado&gt;", aviso)
        self.assertIn("meu &lt;pedido&gt;", aviso)
        self.assertLess(aviso.index("1º · leitura"), aviso.index("2º · outra"))
        self.assertLess(aviso.index("2º · outra"), aviso.index("3º · meu"))
        opcoes = self.enviar.call_args.kwargs
        self.assertTrue(opcoes["html"])
        self.assertEqual(opcoes["botoes"]["inline_keyboard"],
                         [[N.b("✖️ Cancelar", f"fp:{p.id}")] for p in FP.pendentes])

        self.assertEqual(self.mensagens(2), ["📋 Pedido na fila · 2º lugar\noutra leitura\nAviso quando começar."])
        self.assertNotIn("outra leitura", self.mensagens(1)[0])
        self.assertNotIn("reservado", self.mensagens(1)[0])

    def test_falha_no_aviso_do_admin_nao_impede_o_pedido(self):
        def enviar(_, *, chat, **opcoes):
            if chat == N.CHAT_ID:
                raise OSError("falha simulada")
            return 1

        self.enviar.side_effect = enviar
        N.tarefa.ocupar("rotina")
        executar = Mock()
        self.pedir(1, "análise", executar)
        N.tarefa.liberar()
        self.esperar_fila()
        executar.assert_called_once()

    def test_duas_vagas_e_terceiro_passa_pedido_que_espera_a_principal(self):
        self.memoria.return_value = 5000
        N.tarefa.ocupar("rotina")
        comecar = threading.Barrier(3, timeout=3)
        encerrar = [threading.Event(), threading.Event()]
        vagas = []
        seguintes = [Mock(), Mock()]
        threads = []

        def executar(i):
            vaga = N.tarefa_atual()
            self.assertTrue(vaga.ocupar(f"pedido {i}"))
            vagas.append(vaga)
            comecar.wait()
            encerrar[i].wait(5)

        try:
            for i in range(2):
                thread = threading.Thread(target=self.pedir, args=(i + 1, f"paralelo {i}", lambda i=i: executar(i)),
                                          kwargs={"paralelo": True})
                thread.start()
                threads.append(thread)
            comecar.wait()
            self.assertCountEqual(vagas, N.pedidos_extras)
            self.assertEqual(self.mensagens(), [])
            self.pedir(1, "espera a principal", seguintes[0])
            self.pedir(3, "terceiro", seguintes[1], paralelo=True,
                       ao_sair_da_fila=(acabou := threading.Event()).set)
            self.assertEqual([p.rotulo for p in FP.pendentes], ["espera a principal", "terceiro"])
            encerrar[0].set()
            self.assertTrue(acabou.wait(3))
            seguintes[1].assert_called_once()
            seguintes[0].assert_not_called()
        finally:
            for evento in encerrar:
                evento.set()
            for thread in threads:
                thread.join(5)
        N.tarefa.liberar()
        self.esperar_fila()
        seguintes[0].assert_called_once()

    def test_mesmo_processo_espera_pedido_ativo_ou_pendente(self):
        N.tarefa.ocupar("rotina")
        primeiro, segundo = Mock(), Mock()
        self.pedir(1, "primeiro", primeiro, processos=(PROCESSO,))
        self.memoria.return_value = 5000
        self.pedir(2, "mesmo processo", segundo, paralelo=True, processos=(PROCESSO,))
        segundo.assert_not_called()
        self.assertEqual(len(FP.pendentes), 2)
        N.tarefa.liberar()
        self.esperar_fila()
        primeiro.assert_called_once()
        segundo.assert_called_once()

        N.tarefa.ocupar("rotina")
        rodou = threading.Event()

        def paralelo():
            self.assertTrue(N.tarefa_atual().ocupar("paralelo sem número no nome"))
            self.pedir(2, "mesmo processo da vaga extra", rodou.set, paralelo=True, processos=(PROCESSO,))
            self.assertFalse(rodou.is_set())

        self.pedir(1, "em andamento", paralelo, paralelo=True, processos=(PROCESSO,))
        # O pedido também pode começar na outra extra, depois de liberado o processo.
        self.assertTrue(rodou.wait(3))
        self.esperar_fila()

    def test_varredura_so_bloqueia_pedido_com_processo_da_mesma_unidade(self):
        self.memoria.return_value = 5000
        self.assertTrue(N.tarefa.ocupar("[GERCON] varredura completa da caixa"))
        executar = Mock()
        with patch.object(B.CM, "varredura_rodando", return_value=True) as varrendo:
            self.pedir(1, "mesma unidade", executar, paralelo=True, processos=(PROCESSO,))
            executar.assert_not_called()
            self.assertEqual(len(FP.pendentes), 1)
            self.pedir(2, "sem processo", executar, paralelo=True)
            self.pedir(3, "outra unidade", executar, unidade="DIRPPO", paralelo=True,
                       processos=("26180000000022",))
            self.assertEqual(executar.call_count, 2)
            varrendo.return_value = False
            with FP.trava:
                FP.trava.notify_all()
            self.esperar_fila()
        self.assertEqual(executar.call_count, 3)
        self.assertTrue(N.tarefa.ocupada())

    def test_coleta_reconhece_verificacao_e_varias_caixas(self):
        with patch.object(B.CM, "varredura_rodando", return_value=True):
            for nome, mesma, outra in (("[GERCON] varredura da caixa", True, False),
                                       ("[GERCON] varredura das caixas", True, True),
                                       ("[GERCON] verificação de movimentações na caixa", True, True),
                                       ("[GERCON] redigindo o documento", False, False)):
                with self.subTest(nome=nome), patch.object(N.tarefa, "_nome", nome):
                    self.assertEqual((FP._em_coleta("GERCON"), FP._em_coleta("DIRPPO")), (mesma, outra))

    def test_reinicio_pedido_nao_prende_pedido_paralelo(self):
        self.memoria.return_value = 5000
        self.assertTrue(N.tarefa.ocupar("rotina da noite"))
        executar = Mock()
        with patch.object(N, "reinicio_pedido", return_value=True):
            self.pedir(1, "pergunta", executar, paralelo=True)
        executar.assert_called_once()

    def test_automatica_recusa_processo_de_pedido_reservado_ativo_ou_pendente(self):
        pedido = FP.Pedido(1, "GERCON", "pedido", Mock(), ("pedido",), (PROCESSO,), None, "servidor")
        chave = "GERCON", PROCESSO

        def conferir():
            for vaga in N.vagas_automaticas():
                self.assertFalse(vaga.ocupar("minuta", chave_analise=chave))
                self.assertFalse(vaga.ocupar(f"análise de {PROCESSO}"))
                self.assertFalse(vaga.ocupada())
                self.assertTrue(vaga.ocupar("outro processo", chave_analise=("GERCON", "26180000000022")))
                vaga.liberar()

        with U.usar("GERCON"), FP.trava, patch.object(FP.local, "reserva", pedido, create=True):
            for vaga in (N.tarefa, *N.pedidos_extras):
                with self.subTest(vaga=vaga):
                    FP._reservar(pedido, vaga)
                    try:
                        conferir()
                        self.assertTrue(vaga.ocupar("pedido"))
                    finally:
                        FP._soltar(vaga)
                    conferir()
                    vaga.liberar()
            with patch.object(FP, "pendentes", [pedido]), patch.object(FP, "tem_preferencia", return_value=False):
                conferir()
            self.assertTrue(N.analise_de_fundo.ocupar("minuta", chave_analise=chave))
            N.analise_de_fundo.liberar()

    def test_extra_so_considera_conflitos_a_frente(self):
        N.tarefa.ocupar("rotina")
        for processos in ((), (PROCESSO,)):
            with self.subTest(processos=processos), FP.trava:
                pedidos = [FP.Pedido(1, "GERCON", "pedido", Mock(), ("pedido",), processos,
                                     None, "servidor", confirmado=True, paralelo=True) for _ in range(3)]
                primeiro, segundo, novo = pedidos
                with patch.object(FP, "pendentes", [primeiro, segundo]):
                    self.assertEqual(FP._proximo(5000), (0, N.pedidos_extras[0]))
                    self.assertIsNone(FP._vaga_extra(segundo, 5000))
                    self.assertIsNone(FP._vaga_extra(novo, 5000))

    def test_abrir_caminho_nao_interrompe_trabalho_seguinte(self):
        vaga = N.minutas_extras[0]
        anterior, seguinte = Mock(), Mock()
        interromper = vaga.interromper

        def trocar():
            with FP.trava:
                if vaga.trava.acquire(blocking=False):
                    vaga.trava.release()
                    vaga.liberar()
                    vaga.ocupar("seguinte", chave_analise=("GERCON", "26180000000022"))
                    vaga.proc = seguinte

        def interromper_durante_troca(**opcoes):
            thread = threading.Thread(target=trocar)
            thread.start()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            return interromper(**opcoes)

        with U.usar("GERCON"), patch.object(N.time, "time", return_value=100):
            vaga.ocupar("anterior", chave_analise=("GERCON", PROCESSO))
            vaga.proc = anterior
            with patch.object(vaga, "interromper", side_effect=interromper_durante_troca):
                FP._abrir_caminho((PROCESSO,))
            trocar()
        anterior.send_signal.assert_called_once_with(signal.SIGINT)
        seguinte.send_signal.assert_not_called()
        self.assertEqual(vaga.nome.rsplit(" ", 1)[-1], "seguinte")
        self.assertFalse(vaga.parar)

    def test_thread_nova_usa_e_libera_so_a_vaga_do_pedido(self):
        self.memoria.return_value = 5000
        N.tarefa.ocupar("rotina")
        dados = []

        def responder(_):
            vaga = N.tarefa_atual()
            dados.append((vaga, N.tarefa_atual(), N.chat_atual(), U.ativa(), vaga.dono))
            thread_pronta.set()

        thread_pronta = threading.Event()
        with patch.object(B.PG, "_responder_ja_sei", side_effect=responder):
            N.ATUAL.chat = 2
            with U.usar("GERCON"):
                B.PG.responder_ja_sei("Uma pergunta sem processo")
            self.assertTrue(thread_pronta.wait(3))
        vaga, atual, chat, unidade, thread = dados[0]
        thread.join(3)
        self.assertIs(vaga, atual)
        self.assertIn(vaga, N.pedidos_extras)
        self.assertEqual((chat, unidade), (2, "GERCON"))
        self.assertFalse(vaga.ocupada())
        self.assertTrue(N.tarefa.ocupada())

    def test_pedido_de_navegador_depois_da_ia_usa_a_fila_principal(self):
        self.memoria.return_value = 5000
        N.tarefa.ocupar("coleta", chrome=True)
        vagas = []

        def abrir():
            vagas.append(N.tarefa_atual())

        def redigir():
            self.assertIn(N.tarefa_atual(), N.pedidos_extras)
            FP.pedir("criar no SEI", abrir, processos=(PROCESSO,))

        self.pedir(900, "redação", redigir, processos=(PROCESSO,), paralelo=True)
        self.assertEqual([p.rotulo for p in FP.pendentes], ["criar no SEI"])
        self.assertEqual(vagas, [])
        N.tarefa.liberar()
        self.esperar_fila()
        self.assertEqual(vagas, [N.tarefa])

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
        novas = (*N.pedidos_extras, *N.minutas_extras)
        for vaga in novas:
            vaga._nome = "trabalho"
            vaga.proc = Mock()
        with (patch.object(B.CM, "gravar_kill"), patch.object(B.CM, "matar_filhos", return_value=True),
              patch.object(B.RT, "parar_recuperacao"), patch.object(B.RT, "resolver_queda"),
              patch.dict(B.RT.ROTINA, em_curso=False), patch.dict(B.RT.RETOMADA, msg=None),
              patch.dict(B.RT.RECUPERACAO, msg=None), patch.dict(B.RT.MINUC),
              patch.dict(B.D.DOM), patch.dict(B.RT.FUNDO)):
            N.ATUAL.chat = 900
            B.CM.finalizar_tudo()
        for vaga in novas:
            self.assertTrue(vaga.parar)
            vaga.proc.send_signal.assert_called_once_with(signal.SIGKILL)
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
        aviso = "⚠️ Seu pedido saiu da fila quando reiniciei.\nanálise\nFaça o pedido de novo."
        self.assertEqual(self.mensagens(1).count(aviso), 1)
        self.assertEqual(json.loads(FP.arquivo().read_text()), [])
        executar.assert_not_called()
