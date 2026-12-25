"""Recuperação de uma aba do SEI em erro, sem abrir o navegador."""
import unittest
from unittest.mock import AsyncMock, Mock, patch

import sei_caixa as caixa
from jasei import sei_chrome as SC


class PingErroTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.aba = Mock(url=caixa.URL_INICIAL, title=AsyncMock(return_value="502 Bad Gateway"),
                        goto=AsyncMock(), evaluate=AsyncMock(return_value=False))
        self.abas = [self.aba]
        navegador = Mock(contexts=[Mock(pages=self.abas)])
        pw = self.enterContext(patch.object(caixa, "async_playwright"))
        pw.return_value.__aenter__.return_value.chromium.connect_over_cdp = AsyncMock(return_value=navegador)
        self.enterContext(patch.object(caixa, "janela_principal", return_value=self.aba))
        self.enterContext(patch.object(caixa, "voltar_controle"))
        self.unidade = self.enterContext(patch.object(caixa, "detectar_unidade", return_value="GEREST"))
        self.enterContext(patch("builtins.print"))

    async def test_titulo_de_processo_com_502_nao_recarrega(self):
        for titulo in ("SEI - Processo 502/2026", "SEI - 26.18.000000502-3", "Ofício 503"):
            self.aba.title.return_value = titulo
            self.assertEqual(await caixa.ping(), 0)
        self.aba.goto.assert_not_awaited()
        self.aba.title.return_value = "goiania.go.gov.br | 502: Bad gateway"
        await caixa.ping()
        self.aba.goto.assert_awaited_once()

    async def test_reabre_uma_vez_e_confere_a_sessao(self):
        self.assertEqual(await caixa.ping(), 0)
        self.aba.goto.assert_awaited_once()
        self.assertEqual(self.aba.goto.await_args.args, (caixa.URL_INICIAL,))
        self.unidade.assert_awaited_once()

    async def test_erro_de_rede_persistente_nao_dispara_login(self):
        self.aba.title.return_value = caixa.SEI_HOST
        self.aba.evaluate.return_value = True
        self.unidade.return_value = None
        with patch.object(SC, "entrar_no_sei") as entrar:
            self.assertEqual(SC.recuperar_sessao(await caixa.ping()), 7)
            entrar.assert_not_called()
        self.aba.goto.assert_awaited_once()

    async def test_preserva_outras_abas_e_respeita_trava(self):
        self.abas.append(Mock(url=caixa.URL_INICIAL))
        await caixa.ping()
        self.abas.pop()
        with patch.object(caixa, "travar", return_value=False), patch.object(caixa.sys, "argv", ["sei_caixa.py", "--ping"]):
            self.assertEqual(await caixa.main(), 6)
        self.aba.goto.assert_not_awaited()
