"""Revisão do sei_plano.entrar: login que falha fecha a aba que abriu; a aba que espera o código do e-mail fica."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import sei_plano


def pagina(pede_codigo):
    page = MagicMock()
    page.url = "https://claude.ai/login"
    page.goto = AsyncMock()
    page.close = AsyncMock()
    page.is_closed.return_value = False
    campo = MagicMock()
    campo.count = AsyncMock(return_value=1)
    campo.first.fill = AsyncMock()
    codigo = MagicMock()
    codigo.count = AsyncMock(return_value=1 if pede_codigo else 0)
    page.locator.side_effect = lambda sel: codigo if sel == sei_plano.CAMPO_CODIGO else campo
    botao = MagicMock()
    botao.count = AsyncMock(return_value=1)
    botao.first.click = AsyncMock()
    page.get_by_role.return_value = botao
    return page


def rodar(page, verificacao=True):
    pw = MagicMock()
    pw.__aenter__ = AsyncMock(return_value=MagicMock())
    pw.__aexit__ = AsyncMock(return_value=False)

    async def esperar(cond, segundos):
        return await cond()
    with patch("playwright.async_api.async_playwright", return_value=pw), \
            patch.object(sei_plano, "conectar", AsyncMock(return_value=MagicMock(contexts=[MagicMock()]))), \
            patch.object(sei_plano, "nova_aba", AsyncMock(return_value=page)), \
            patch.object(sei_plano, "passar_verificacao", AsyncMock(return_value=verificacao)), \
            patch.object(sei_plano, "guardar_tela", AsyncMock(return_value="")), \
            patch.object(sei_plano, "texto_da", AsyncMock(return_value="")), \
            patch.object(sei_plano, "esperar", esperar):
        return asyncio.run(sei_plano.entrar("a@b.com"))


class AbaTests(unittest.TestCase):
    def test_verificacao_parada_fecha_a_aba(self):
        page = pagina(False)
        self.assertEqual(rodar(page, verificacao=False)[0], 1)
        page.close.assert_awaited()

    def test_codigo_que_nao_aparece_fecha_a_aba(self):
        page = pagina(False)
        self.assertEqual(rodar(page)[0], 1)
        page.close.assert_awaited()

    def test_aba_do_codigo_fica_aberta(self):
        page = pagina(True)
        self.assertEqual(rodar(page)[0], 5)
        page.close.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
