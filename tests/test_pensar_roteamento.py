import unittest
from unittest.mock import Mock, call, patch

from jasei import comandos as CM, menu as MN, nucleo as N, pensar as PJ
from jasei import pergunte as PG, roteador as RO, usuarios as US


CHAT = 125
D = "26180000000010"
NUMERO = "26.18.000000001-0"
OUTRO = "26.18.000000009-0"


class PensarRoteamento(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(vars(N.ATUAL), chat=CHAT))
        self.enterContext(patch.dict(N.ESPERAS, clear=True))
        self.enterContext(PJ.sei_unidades.usar("GERCON"))
        self.enterContext(patch.object(US, "nivel_de", return_value="servidor"))
        self.enterContext(patch.object(US, "unidades_do_chat", return_value=["GERCON"]))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(PJ, "carregar", return_value={"turnos": []}))
        self.enterContext(patch.object(N, "identificacao_processo", return_value=NUMERO))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.pergunte = self.enterContext(patch.object(PG, "responder_ja_sei"))
        self.enterContext(patch.object(MN.D, "texto_do_diario", return_value=False))
        self.timer = self.enterContext(patch.object(PJ.threading, "Timer", side_effect=lambda *_: Mock()))
        PJ.abrir(D)
        self.addCleanup(PJ.sair, CHAT)
        self.enviar.reset_mock()

    def disparar_timer(self):
        _, funcao, args = self.timer.call_args.args
        funcao(*args)

    def test_texto_livre_vai_para_a_conversa(self):
        with patch.object(PJ, "receber", create=True) as receber:
            MN.texto_livre("isso é comigo?")
        receber.assert_called_once_with("isso é comigo?")
        self.pergunte.assert_not_called()

    def test_numero_de_outro_processo_encerra(self):
        with patch.object(CM, "cmd_processo") as processo, patch.object(PJ, "turno", create=True) as turno:
            MN.texto_livre(OUTRO)
        processo.assert_called_once_with(f"/processo {OUTRO}")
        turno.assert_not_called()
        self.assertIsNone(PJ.em_conversa(CHAT))
        self.enviar.assert_called_once_with(f"💬 Conversa sobre {NUMERO} encerrada.", chat=CHAT)

    def test_mesmo_processo_vai_para_a_conversa(self):
        with patch.object(PJ, "receber", create=True) as receber:
            MN.texto_livre(NUMERO)
        receber.assert_called_once_with(NUMERO)

    def test_documento_e_busca_mantem_conversa(self):
        with patch.object(MN.SC, "abrir_documento_sei") as documento, patch.object(CM, "cmd_buscar") as buscar:
            MN.texto_livre("SEI nº 12345678")
            MN.texto_livre(f"buscar {OUTRO}")
        documento.assert_called_once_with("12345678")
        buscar.assert_called_once_with(f"/buscar {OUTRO}")
        self.assertEqual(PJ.em_conversa(CHAT), D)

    def test_tres_mensagens_em_20s_viram_um_turno(self):
        with patch.object(PJ, "turno", create=True) as turno:
            with PJ.sei_unidades.usar("GEREST"):
                for texto in ("oi", "nesse processo", "é comigo?"):
                    PJ.receber(texto)
                self.timer.assert_called_once()
                self.assertEqual(self.timer.call_args.args[0], 20)
                turno.assert_not_called()
                turno.side_effect = lambda *_: self.assertEqual(PJ.sei_unidades.ativa(), "GERCON")
                self.disparar_timer()
        turno.assert_called_once_with(CHAT, D, "oi\nnesse processo\né comigo?")

    def test_mensagem_durante_resposta_vai_para_proximo_turno(self):
        def responder(chat, digitos, texto):
            if texto == "isso é comigo?":
                PJ.receber("e o prazo?")
                self.disparar_timer()
                self.assertEqual(turno.call_count, 1)
                PJ.receber("quem assina?")
        with patch.object(PJ, "turno", side_effect=responder, create=True) as turno:
            PJ.receber("isso é comigo?")
            self.disparar_timer()
        self.assertEqual(turno.call_args_list, [
            call(CHAT, D, "isso é comigo?"), call(CHAT, D, "e o prazo?\nquem assina?"),
        ])

    def test_conversa_vencida_cai_no_pergunte_com_aviso(self):
        N.ESPERAS[CHAT]["ate"] = 0
        MN.texto_livre("isso é comigo?")
        self.pergunte.assert_called_once_with("isso é comigo?")
        self.assertNotIn(CHAT, N.ESPERAS)
        self.assertIn(f"A conversa sobre {NUMERO} tinha encerrado", self.enviar.call_args.args[0])

    def test_receber_renova_a_espera(self):
        with patch.object(PJ.time, "time", return_value=N.ESPERAS[CHAT]["ate"] - 1) as agora:
            PJ.receber("e o prazo?")
            self.assertEqual(N.ESPERAS[CHAT]["ate"], agora.return_value + 300)

    def test_parada_ha_5_min_fecha_com_aviso_e_botao(self):
        PJ.fechar_paradas()
        self.assertEqual(PJ.em_conversa(CHAT), D)
        ate = N.ESPERAS[CHAT]["ate"]
        self.enviar.side_effect = lambda *_, **k: self.assertEqual(N.chat_atual(), k["chat"])
        with patch.dict(vars(N.ATUAL), chat=999), patch.object(PJ.time, "time", return_value=ate + 1):
            PJ.fechar_paradas()
            PJ.fechar_paradas()
            self.assertEqual(N.chat_atual(), 999)
        self.assertNotIn(CHAT, N.ESPERAS)
        self.enviar.assert_called_once()
        self.assertIn("5 minutos", self.enviar.call_args.args[0])
        self.assertIn(f"pj:{D}:GERCON", str(self.enviar.call_args.kwargs["botoes"]))

    def test_quem_perdeu_acesso_nao_recebe_o_aviso(self):
        N.ESPERAS[CHAT]["ate"] = 0
        self.acesso.return_value = False
        PJ.fechar_paradas()
        self.assertNotIn(CHAT, N.ESPERAS)
        self.enviar.assert_not_called()

    def test_mensagem_logo_apos_o_prazo_nao_se_perde(self):
        N.ESPERAS[CHAT]["ate"] = PJ.time.time() - 2
        with patch.object(N, "registrar"), patch.object(MN, "texto_livre") as livre, \
                patch.object(MN, "responder_pergunta") as tardia:
            RO.tratar({"chat": {"id": CHAT}, "text": "e o prazo?"})
        tardia.assert_not_called()
        livre.assert_called_once()

    def test_voltar_de_outra_caixa_abre_o_cartao_na_caixa_da_conversa(self):
        for caixa, outra in (("GERCON", False), ("GEREST", True)):
            with self.subTest(caixa=caixa), patch.object(N, "api"), patch.object(N, "registrar"), \
                    patch.object(US, "unidades_do_chat", return_value=["GERCON", "GEREST"]), \
                    patch.object(MN, "trabalhar_como") as cartao, patch.object(PJ, "abrir") as abrir:
                RO.tratar_botao({"id": "1", "data": f"pj:{D}:{caixa}", "message": {"chat": {"id": CHAT}, "message_id": 7}})
                self.assertEqual((cartao.called, abrir.called), (outra, not outra))

    def test_outra_pergunta_em_aberto_nao_e_fechada(self):
        N.ESPERAS[CHAT] = {"acao": "prazo", "extra": D, "ate": 0}
        PJ.fechar_paradas()
        self.assertIn(CHAT, N.ESPERAS)
        self.enviar.assert_not_called()

    def test_prazo_nao_corre_durante_a_resposta(self):
        fim = PJ.time.time() + 3600
        def responder(*_):
            with patch.object(PJ.time, "time", return_value=fim):
                PJ.fechar_paradas()
                self.assertEqual(PJ.em_conversa(CHAT), D)
                PJ.abrir(D)                      # reabrir o cartão no meio também não liga o prazo
                self.assertEqual(N.ESPERAS[CHAT]["ate"], float("inf"))
        with patch.object(PJ, "turno", side_effect=responder):
            PJ.receber("e o prazo?")
            self.disparar_timer()
        self.assertAlmostEqual(N.ESPERAS[CHAT]["ate"], PJ.time.time() + 300, delta=5)

    def test_timer_cancelado_nao_dispara_a_nova_conversa(self):
        with patch.object(PJ, "turno") as turno:
            PJ.receber("pergunta antiga")
            _, disparo_antigo, args_antigos = self.timer.call_args.args
            PJ.sair(CHAT)
            PJ.abrir("26180000000090")
            PJ.receber("pergunta nova")
            disparo_antigo(*args_antigos)
            turno.assert_not_called()
            self.disparar_timer()
        turno.assert_called_once_with(CHAT, "26180000000090", "pergunta nova")

    def test_inicio_e_go_encerram_sem_aviso(self):
        with patch.object(N, "api"), patch.object(N, "registrar"), \
                patch.object(RO.RT, "avisar_rotina_em_curso"), patch.object(MN, "mostrar_menu"), \
                patch.object(RO, "tratar"):
            for dado in ("aj:inicio", "go:status"):
                with self.subTest(dado=dado):
                    PJ.abrir(D)
                    self.enviar.reset_mock()
                    RO.tratar_botao({"id": "1", "data": dado, "message": {"chat": {"id": CHAT}}})
                    self.assertNotIn(CHAT, N.ESPERAS)
                    self.enviar.assert_not_called()

    def test_cartao_de_outro_processo_e_troca_de_caixa_encerram(self):
        for dado in ("pc:26180000000090", "sx:GEREST"):
            with self.subTest(dado=dado):
                PJ.abrir(D)
                with patch.object(N, "api"), patch.object(N, "registrar"), \
                        patch.object(CM, "enviar_cartao"), patch.object(MN, "mostrar_menu"), \
                        patch.object(US, "definir_unidade_ativa"), \
                        patch.object(US, "unidades_do_chat", return_value=["GERCON", "GEREST"]):
                    RO.tratar_botao({"id": "1", "data": dado, "message": {"chat": {"id": CHAT}}})
                self.assertNotIn(CHAT, N.ESPERAS)

    def test_perda_de_acesso_antes_do_timer_barra_turno(self):
        with patch.object(PJ, "turno", create=True) as turno:
            PJ.receber("e o prazo?")
            self.acesso.return_value = False
            self.disparar_timer()
        turno.assert_not_called()
        self.assertNotIn(CHAT, N.ESPERAS)
        self.enviar.assert_called_once_with(US.NEGADO_RESTRITO, chat=CHAT)
