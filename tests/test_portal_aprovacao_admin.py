import json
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
    def previa(self, pasta):
        return json.loads(sei_portal.preparar_abertura(pasta).read_text())["versao_portal"][:20]

    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory())) / "portal"
        self.enterContext(patch.object(sei_portal, "PASTA", self.pasta))
        self.enterContext(patch.dict(sei_portal._novos, clear=True))
        self.enterContext(disco_com_espaco())

    def enviar_pedido(self, *, outros=False, **campos):
        criado = sei_portal.criar_pedido({**REQ, **campos}, "192.0.2.1")
        ident, token = criado["id"], criado["token"]
        for doc in criado["documentos"]:
            if not (doc["obrigatorio"] or doc["id"] == "art-galeria" or (outros and doc["id"] == "outros")):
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

        self.assertIsNone(sei_portal.aprovar(pasta.name, 123))
        aprovado = sei_portal.aprovar(pasta.name, 123, self.previa(pasta))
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

    def test_alterar_o_nivel_invalida_a_previa(self):
        pasta = self.enviar_pedido()
        versao = self.previa(pasta)
        arquivo = pasta / "novo.json"
        novo = json.loads(arquivo.read_text(encoding="utf-8"))
        novo["classificacao"][0]["nivel"] = "Público"
        arquivo.write_text(json.dumps(novo), encoding="utf-8")
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123, versao))
        self.assertIsNone(sei_portal.proximo_da_fila())

    def test_trocar_o_arquivo_apos_aprovacao_bloqueia_o_envio(self):
        pasta = self.enviar_pedido()
        self.assertTrue(sei_portal.aprovar(pasta.name, 123, self.previa(pasta)))
        novo = json.loads((pasta / "novo.json").read_text(encoding="utf-8"))
        Path(novo["classificacao"][-1]["caminho"]).write_bytes(b"outro documento")
        with self.assertRaises(ValueError):
            sei_portal.preparar_abertura(pasta)

    def test_reserva_de_abertura_so_e_concedida_uma_vez(self):
        pasta = self.enviar_pedido()
        self.assertTrue(sei_portal.aprovar(pasta.name, 123, self.previa(pasta)))
        self.assertTrue(sei_portal.reservar_abertura(pasta))
        self.assertIsNone(sei_portal.reservar_abertura(pasta))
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
        for acao in ("ok", "no", "nv"):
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
        versao = json.loads((pasta / "novo.json").read_text())["versao_portal"][:20]
        self.assertIn("Restrito", texto)
        self.assertIn("Público", texto)
        self.assertEqual(enviar.call_args.kwargs["botoes"], {"inline_keyboard": [[
            B.N.b("✅ Abrir no SEI", f"ptl:ok:{pasta.name}:{versao}"), B.N.b("❌ Recusar", f"ptl:no:{pasta.name}"),
        ], [B.N.b("🔒 Rever níveis", f"ptl:nv:{pasta.name}:{versao}:1")]]})
        self.assertTrue(sei_portal.ler_pedido(pasta)["avisado_admin"])

    def test_outros_exige_nivel_e_atualiza_a_previa_antes_da_decisao(self):
        pasta = self.enviar_pedido(outros=True)
        anterior = self.previa(pasta)
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123, anterior))
        with patch.object(B.N, "chat_atual", return_value=123), patch.object(B.N, "editar") as editar, \
                patch.object(B.N, "enviar", return_value=2) as enviar, patch.object(B.N.tarefa, "ocupada", return_value=True):
            B.E.portal_relogio(None)
            teclado = enviar.call_args.kwargs["botoes"]["inline_keyboard"]
            self.assertNotIn("ptl:ok", str(teclado))
            B.E.decidir_portal(teclado[0][0]["callback_data"].removeprefix("ptl:"), 1)
            self.assertIn("Documento Complementar", editar.call_args.args[1])
            botao = editar.call_args.kwargs["botoes"]["inline_keyboard"][0][1]["callback_data"]
            self.assertLessEqual(len(botao.encode()), 64)
            B.E.decidir_portal(botao.removeprefix("ptl:"), 1)
            assinatura = self.previa(pasta)
            self.assertNotEqual(assinatura, anterior)
            self.assertIn(f"ptl:ok:{pasta.name}:{assinatura}", str(enviar.call_args.kwargs["botoes"]))
        novo = json.loads((pasta / "novo.json").read_text())
        self.assertEqual(novo["classificacao"][-1]["nivel"], "Restrito")
        self.assertEqual(novo["classificacao"][-1]["nivel_por"], 123)
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123, anterior))
        self.assertTrue(sei_portal.aprovar(pasta.name, 123, assinatura))
        self.assertIsNone(sei_portal.rever_niveis(pasta.name, assinatura, escolha=(1, "Público", 123)))

    def test_editar_nivel_de_categoria_definida_invalida_o_primeiro_cartao(self):
        pasta = self.enviar_pedido()
        anterior = self.previa(pasta)
        novo = sei_portal.rever_niveis(pasta.name, anterior, escolha=(1, "Sigiloso", 123))
        self.assertEqual(novo["classificacao"][0]["nivel"], "Sigiloso")
        self.assertIsNone(sei_portal.aprovar(pasta.name, 123, anterior))
        self.assertIsNone(sei_portal.rever_niveis(pasta.name, anterior, escolha=(1, "Público", 123)))
        self.assertTrue(sei_portal.aprovar(pasta.name, 123, self.previa(pasta)))

    def test_decisao_edita_o_cartao_sem_botoes(self):
        aprovado = self.enviar_pedido()
        recusado = self.enviar_pedido()
        with patch.object(B.N, "chat_atual", return_value=123), patch.object(B.N, "editar") as editar:
            B.E.decidir_portal(f"ok:{aprovado.name}:{self.previa(aprovado)}", 1)
            editar.assert_called_once_with(1, "✅ Aprovado. Abro o processo no SEI assim que o robô estiver livre.")
            editar.reset_mock()
            B.E.decidir_portal(f"no:{recusado.name}", 2)
            editar.assert_called_once_with(2, f"❌ Recusado. Nada foi aberto; os arquivos estão em portal/recusados/{recusado.name}.")
            editar.reset_mock()
            B.E.decidir_portal(f"no:{aprovado.name}", 1)
            editar.assert_called_once_with(1, "Este pedido já foi decidido ou não existe mais.")
