import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_bot as B
import sei_portal
from tests.test_portal import DWG, PDF, REQ, disco_com_espaco


class PortalAprovacaoAdminTests(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory())) / "portal"
        self.enterContext(patch.object(sei_portal, "PASTA", self.pasta))
        self.enterContext(patch.dict(sei_portal._novos, clear=True))
        self.enterContext(disco_com_espaco())

    def enviar_pedido(self, **campos):
        criado = sei_portal.criar_pedido({**REQ, **campos}, "192.0.2.1")
        ident, token = criado["id"], criado["token"]
        for doc in criado["documentos"]:
            if not (doc["obrigatorio"] or doc["id"] == "art-galeria"):
                continue
            ext = doc["ext"][0]
            conteudo = DWG if ext == "dwg" else PDF
            sei_portal.receber_parte(ident, token, doc["id"], 0, 0, len(conteudo), f"teste.{ext}",
                                     BytesIO(conteudo), len(conteudo))
        sei_portal.enviar_pedido(ident, token)
        return self.pasta / "fila" / ident

    def test_envio_espera_admin_e_aprovacao_libera_a_fila_uma_vez(self):
        pasta = self.enviar_pedido()
        self.assertEqual(sei_portal.ler_pedido(pasta)["estado"], "aguardando_admin")
        self.assertIsNone(sei_portal.proximo_da_fila())

        aprovado = sei_portal.aprovar(pasta.name, 123)
        self.assertEqual((aprovado["estado"], aprovado["aprovado_por"]), ("recebido", 123))
        self.assertEqual(datetime.fromisoformat(aprovado["aprovado_em"]).isoformat(timespec="seconds"),
                         aprovado["aprovado_em"])
        self.assertEqual(sei_portal.proximo_da_fila(), pasta)
        self.assertIsNone(sei_portal.aprovar(pasta.name, 456))
        self.assertIsNone(sei_portal.recusar(pasta.name, 456))
        self.assertEqual(sei_portal.ler_pedido(pasta), aprovado)

    def test_recusa_move_pedido_e_arquivos(self):
        pasta = self.enviar_pedido()
        arquivos = set(p.name for p in pasta.iterdir())
        recusado = sei_portal.recusar(pasta.name, 123)
        destino = self.pasta / "recusados" / pasta.name

        self.assertFalse(pasta.exists())
        self.assertEqual(set(p.name for p in destino.iterdir()), arquivos)
        self.assertEqual(sei_portal.ler_pedido(destino), recusado)
        self.assertEqual((recusado["estado"], recusado["recusado_por"]), ("recusado", 123))
        self.assertEqual(datetime.fromisoformat(recusado["recusado_em"]).isoformat(timespec="seconds"),
                         recusado["recusado_em"])
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123))
        self.assertIsNone(sei_portal.proximo_da_fila())

    def test_decisoes_ignoram_ident_invalido_ou_inexistente(self):
        for decidir in (sei_portal.aprovar, sei_portal.recusar):
            for ident in ("../outro", "20261202-deadbeef\n", "20261202-deadbeef"):
                with self.subTest(decidir=decidir.__name__, ident=ident):
                    self.assertIsNone(decidir(ident, 123))
        self.assertFalse(self.pasta.exists())

    def test_reaprovacao_continua_aguardando_analista(self):
        pasta = self.enviar_pedido(reaprovacao=True, processo="26.18.1-0")
        self.assertEqual(sei_portal.ler_pedido(pasta)["estado"], "aguardando_analista")
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123))
        self.assertIsNone(sei_portal.recusar(pasta.name, 123))
        self.assertIsNone(sei_portal.proximo_da_fila())

    def test_botoes_do_portal_sao_exclusivos_do_admin(self):
        for acao in ("ok", "no"):
            botao = f"ptl:{acao}:20261202-deadbeef"
            self.assertTrue(B.US.permitido("admin", botao=botao))
            for sem_caixa in (False, True):
                with patch.object(B.US, "sem_caixa", return_value=sem_caixa):
                    for nivel in B.US.NIVEIS:
                        with self.subTest(acao=acao, nivel=nivel, sem_caixa=sem_caixa):
                            self.assertFalse(B.US.permitido(nivel, botao=botao))

    def test_cartao_escapa_html_e_avisa_o_admin_uma_vez(self):
        pasta = self.enviar_pedido(empreendimento="<b>x</b>", outro_projeto="<i>y</i>")
        with patch.object(B.N, "enviar") as enviar, patch.object(B.N.tarefa, "ocupada", return_value=True):
            B.E.portal_relogio(None)
            B.E.portal_relogio(None)
        enviar.assert_called_once()
        texto, = enviar.call_args.args
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", texto)
        self.assertNotIn("<b>x</b>", texto)
        self.assertIn("galeria, &lt;i&gt;y&lt;/i&gt;", texto)
        self.assertTrue(enviar.call_args.kwargs["html"])
        self.assertEqual(enviar.call_args.kwargs["chat"], B.N.CHAT_ID)
        self.assertEqual(enviar.call_args.kwargs["botoes"], {"inline_keyboard": [[
            B.N.b("✅ Abrir no SEI", f"ptl:ok:{pasta.name}"), B.N.b("❌ Recusar", f"ptl:no:{pasta.name}"),
        ]]})
        self.assertTrue(sei_portal.ler_pedido(pasta)["avisado_admin"])

    def test_decisao_edita_o_cartao_sem_botoes(self):
        aprovado = self.enviar_pedido()
        recusado = self.enviar_pedido()
        with patch.object(B.N, "chat_atual", return_value=123), patch.object(B.N, "editar") as editar:
            B.E.decidir_portal(f"ok:{aprovado.name}", 1)
            editar.assert_called_once_with(1, "✅ Aprovado. Abro o processo no SEI assim que o robô estiver livre.")
            editar.reset_mock()
            B.E.decidir_portal(f"no:{recusado.name}", 2)
            editar.assert_called_once_with(2, f"❌ Recusado. Nada foi aberto; os arquivos estão em portal/recusados/{recusado.name}.")
            editar.reset_mock()
            B.E.decidir_portal(f"no:{aprovado.name}", 1)
            editar.assert_called_once_with(1, "Este pedido já foi decidido ou não existe mais.")
