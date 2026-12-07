import unittest
from unittest.mock import patch

from tests import test_pensar_turno as turno
from jasei import menu as MN, nucleo as N, pensar as PJ, redacao as RD


RESUMO = "O SCC é da GERPFC."


class PensarDocumento(unittest.TestCase):
    def test_resumo_cabe_em_1500_e_traz_o_ponto(self):
        hist = {
            "turnos": [
                {"quem": "pessoa", "texto": "Minha pergunta não entra."},
                {"quem": "claude", "texto": "Veja o Regimento. Detalhes não entram."},
                *[{"quem": "claude", "texto": "Texto longo " * 200}] * 10,
            ],
            "pontos": [{"ponto": RESUMO}],
        }
        resumo = PJ.resumo_para_documento(hist)
        self.assertLessEqual(len(resumo), 1500)
        self.assertIn("GERPFC", resumo)
        self.assertIn("Veja o Regimento.", resumo)
        self.assertNotIn("Detalhes não entram", resumo)
        self.assertNotIn("Minha pergunta", resumo)

    def test_sem_permissao_px_nao_ve_botao(self):
        caso = turno.PensarTurno()
        self.addCleanup(caso.doCleanups)
        caso.setUp()
        with patch.object(PJ.US, "permitido", side_effect=lambda nivel, *, botao: botao != "px:"):
            PJ.turno(turno.CHAT, turno.D, "qual é a regra?")
        self.assertNotIn("pjd:", caso.botoes())

    def _abrir_orientacao(self):
        self.enterContext(PJ.sei_unidades.usar(turno.UNIDADE))
        self.enterContext(patch.dict(vars(N.ATUAL), chat=turno.CHAT))
        self.enterContext(patch.dict(N.ESPERAS, clear=True))
        self.enterContext(patch.dict(PJ.PARA_DOCUMENTO, clear=True))
        self.enterContext(patch.object(PJ.US, "nivel_de", return_value="servidor"))
        self.enterContext(patch.object(PJ.US, "permitido", return_value=True))
        self.enterContext(patch.object(PJ.US, "unidades_do_chat", return_value=[turno.UNIDADE]))
        self.enterContext(patch.object(PJ.US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(PJ.PG, "restritos_ocultos", return_value=set()))
        self.enterContext(patch.object(N, "identificacao_processo", return_value=turno.NUMERO))
        enviar = self.enterContext(patch.object(N, "enviar"))
        self.iniciar = self.enterContext(patch.object(RD, "iniciar_redacao"))
        self.gravar = self.enterContext(patch.object(RD, "gravar_minuta"))
        self.minuta = {"id": f"{turno.D}_1_abcdef", "numero": turno.NUMERO, "tipo": "Despacho"}
        self.enterContext(patch.object(RD, "ler_minuta", return_value=self.minuta))
        hist = {"turnos": [{"quem": "claude", "texto": RESUMO}], "pontos": []}
        with patch.object(PJ, "carregar", return_value=hist), patch.object(RD, "menu_produzir") as abrir:
            PJ.levar_para_documento(turno.D)
            abrir.assert_called_once()
        RD.pedir_orientacao(self.minuta)
        self.assertIn(f"Da conversa 🤔: {RESUMO}", enviar.call_args.args[0])
        self.assertIn(f"mg:pj:{self.minuta['id']}", str(enviar.call_args.kwargs["botoes"]))

    def test_usar_a_conversa_vira_pedido_usuario(self):
        self._abrir_orientacao()
        mid = self.minuta["id"]
        RD.tratar_botao_minuta("mg", f"pj:{mid}", None)
        self.assertEqual(self.minuta["pedido_usuario"], RESUMO)
        self.gravar.assert_called_once_with(self.minuta)
        self.iniciar.assert_called_once_with(mid)

    def test_orientacao_digitada_complementa_a_conversa(self):
        self._abrir_orientacao()
        self.assertTrue(MN.responder_pergunta("Cite o artigo 17."))
        self.assertEqual(self.minuta["pedido_usuario"], RESUMO + "\n\nCite o artigo 17.")
        self.gravar.assert_called_once_with(self.minuta)
        self.iniciar.assert_called_once_with(self.minuta["id"])
