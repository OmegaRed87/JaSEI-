import unittest
from unittest.mock import Mock, call, patch

from jasei import comandos as CM, nucleo as N, pensar as PJ, roteador as RO, usuarios as US


D = "26180000000010"
NUMERO = "26.18.000000001-0"


class PensarBotao(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(vars(N.ATUAL), chat=125))
        self.enterContext(patch.dict(N.ESPERAS, clear=True))
        self.enterContext(patch.object(US, "nivel_de", side_effect={125: "servidor", 127: "observador"}.get))
        self.caixas = self.enterContext(patch.object(US, "unidades_do_chat", return_value=["GERCON"]))
        self.enterContext(patch.object(PJ.sei_unidades, "ativa", return_value="GERCON"))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(US, "avisar_bloqueio"))
        self.carregar = self.enterContext(patch.object(PJ, "carregar", return_value={"turnos": []}))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "identificacao_processo", return_value=NUMERO))

    def botoes_cartao(self, tem_analise):
        with patch.object(CM, "analise_nao_e_opus", return_value=False), \
                patch.object(CM, "minuta_com_justificativas", return_value=""), \
                patch.object(CM, "botoes_mais_acoes", return_value={"inline_keyboard": []}):
            return [b for linha in CM.botoes_processo(D, tem_analise)["inline_keyboard"] for b in linha]

    def test_observador_nao_ve_o_botao(self):
        with patch.dict(vars(N.ATUAL), chat=127):
            rotulos = [b["text"] for b in self.botoes_cartao(True)]
        self.assertNotIn("💬 Pensar junto", rotulos)

    def test_servidor_ve_o_botao_mesmo_sem_analise(self):
        botoes = self.botoes_cartao(False)
        dados = [b["callback_data"] for b in botoes]
        self.assertEqual(botoes[dados.index(f"px:{D}") + 1], N.b("💬 Pensar junto", f"pj:{D}"))

    def test_permissoes_dos_botoes(self):
        for prefixo in ("pj", "pjs", "pjn", "pjo", "pjd", "pjv"):
            for nivel in ("admin", "diretor", "gerente", "servidor", "observador"):
                with self.subTest(prefixo=prefixo, nivel=nivel):
                    esperado = nivel == "admin" or (nivel != "observador" and prefixo != "pjv")
                    self.assertEqual(US.permitido(nivel, botao=f"{prefixo}:{D}"), esperado)

    def test_abrir_grava_espera_e_nao_chama_claude(self):
        with patch.object(PJ.time, "time", return_value=100), \
                patch.object(PJ.PG.subprocess, "Popen") as executar:
            PJ.abrir(D)
        executar.assert_not_called()
        self.assertEqual(N.ESPERAS[125], {"acao": "pensar", "extra": D, "unidade": "GERCON", "ate": 1900})
        N.identificacao_processo.assert_called_once_with(NUMERO)
        self.enviar.assert_called_once_with(
            f"💬 <b>Pensar junto</b> · {NUMERO}\n"
            "Escreva sua dúvida sobre este processo. Enquanto a conversa estiver aberta, suas mensagens vêm para cá.",
            html=True, botoes={"inline_keyboard": [[N.b("✖️ Sair", f"pjs:{D}")],
                                                    [N.b("◀️ Cartão", f"pc:{D}"), N.b("🏠 Início", "aj:inicio")]]},
        )

    def test_abrir_processo_restrito_nega(self):
        self.acesso.return_value = False
        PJ.abrir(D)
        self.assertNotIn(125, N.ESPERAS)
        self.enviar.assert_called_once_with(US.NEGADO_RESTRITO)
        self.carregar.assert_not_called()

    def test_abrir_barra_suspenso_e_quem_perdeu_a_caixa(self):
        for nivel, caixas in (("suspenso", ["GERCON"]), ("servidor", ["GEREST"])):
            with self.subTest(nivel=nivel), patch.object(US, "nivel_de", return_value=nivel):
                self.caixas.return_value = caixas
                PJ.abrir(D)
                self.assertNotIn(125, N.ESPERAS)
        self.carregar.assert_not_called()

    def test_abrir_mostra_data_contagem_e_botao_de_recomecar(self):
        self.carregar.return_value["turnos"] = [{"em": "2026-11-30T12:00:00"}, {"em": "2026-12-01T12:00:00"}]
        with patch.object(N, "editar") as editar:
            PJ.abrir(D, msg_id=33)
        msg_id, texto = editar.call_args.args
        self.assertEqual(msg_id, 33)
        self.assertIn("Continuando a conversa de 30/11 (2 mensagens)", texto)
        linhas = editar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertIn(N.b("🔄 Começar de novo", f"pjn:{D}"), linhas[0])

    def test_recomecar_apaga_o_historico_antes_de_abrir(self):
        with patch.object(PJ, "apagar") as apagar:
            historico = Mock()
            historico.attach_mock(apagar, "apagar")
            historico.attach_mock(self.carregar, "carregar")
            PJ.recomecar(D)
        self.assertEqual(historico.mock_calls, [call.apagar(125, D), call.carregar(125, D)])
        self.assertEqual(N.ESPERAS[125]["extra"], D)

    def test_recomecar_sem_acesso_preserva_historico(self):
        self.acesso.return_value = False
        with patch.object(PJ, "apagar") as apagar:
            PJ.recomecar(D)
        apagar.assert_not_called()
        self.assertNotIn(125, N.ESPERAS)

    def test_sair_apaga_a_espera_com_aviso(self):
        N.ESPERAS[125] = {"acao": "pensar", "extra": D}
        PJ.sair(125, "Conversa encerrada.")
        self.assertNotIn(125, N.ESPERAS)
        self.enviar.assert_called_once_with("Conversa encerrada.", chat=125)

    def test_roteador_despacha_botoes_da_conversa(self):
        with patch.object(N, "api"), patch.object(N, "registrar"), \
                patch.object(RO.RT, "avisar_rotina_em_curso"), patch.object(RO.FP, "entrada"), \
                patch.object(PJ, "apagar") as apagar, patch.object(N, "editar") as editar:
            for prefixo in ("pj", "pjn", "pjs"):
                RO.tratar_botao({"id": "1", "data": f"{prefixo}:{D}",
                                "message": {"chat": {"id": 125}, "message_id": 33}})
        self.assertEqual(editar.call_count, 1)
        apagar.assert_called_once_with(125, D)
        self.assertNotIn(125, N.ESPERAS)
