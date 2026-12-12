import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import sei_caixa
import sei_unidades as U


class CaixaUnidadeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_caixa, "BASE", self.base)]
        for p in self.patches:
            p.start()
        self.env = os.environ.pop("SEI_UNIDADE", None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.environ.pop("SEI_UNIDADE", None)
        if self.env:
            os.environ["SEI_UNIDADE"] = self.env
        self.tmp.cleanup()

    def test_argumento_unidade_define_raiz(self):
        op = sei_caixa.opcoes_da_linha(["--unidade", "GERCON", "26.18.000001400-8"])
        self.assertEqual(op["unidade"], "GERCON")
        self.assertEqual(op["args"], ["26.18.000001400-8"])
        self.assertEqual(os.environ["SEI_UNIDADE"], "GERCON")
        self.assertEqual(sei_caixa.pasta_do_dia().parent.parent, U.raiz("GERCON"))

    def test_sem_unidade_continua_gerest(self):
        op = sei_caixa.opcoes_da_linha(["--leve"])
        self.assertEqual(op["unidade"], "GEREST")
        self.assertEqual(op["args"], ["--leve"])
        self.assertEqual(sei_caixa.pasta_do_dia().parent.parent, self.base)

    def test_unidade_sem_acesso_sai_com_7(self):
        with patch.object(sei_caixa, "detectar_unidade", AsyncMock(return_value="SEINFRA/GEREST")), \
             patch.object(sei_caixa, "trocar_unidade", AsyncMock(return_value=False)):
            codigo = asyncio.run(sei_caixa.entrar_na_unidade(object(), "GERCON"))
        self.assertEqual(codigo, 7)

    def test_sem_link_recarrega_uma_vez_e_sai_com_8(self):
        page = Mock(reload=AsyncMock())
        with (patch.object(sei_caixa, "detectar_unidade", return_value="SEINFRA/GEREST"),
              patch.object(sei_caixa, "contar_na_tela", return_value=0)):
            codigo = asyncio.run(sei_caixa.entrar_na_unidade(page, "GERCON"))
        page.reload.assert_awaited_once()
        self.assertEqual(codigo, 8)

    def test_select_vazio_nao_prova_falta_de_acesso(self):
        page = Mock(reload=AsyncMock())
        with (patch.object(sei_caixa, "detectar_unidade", return_value="SEINFRA/GEREST"),
              patch.object(sei_caixa, "contar_na_tela", return_value=1),
              patch.object(sei_caixa, "avaliar", side_effect=[[], [["SEINFRA/GEREST", "1"]]])):
            codigo = asyncio.run(sei_caixa.entrar_na_unidade(page, "GERCON"))
        page.reload.assert_awaited_once()
        self.assertEqual(codigo, 7)

    def test_unidade_ja_ativa_nao_troca(self):
        troca = AsyncMock(return_value=True)
        with patch.object(sei_caixa, "detectar_unidade", AsyncMock(return_value="SEINFRA/GEREST")), \
             patch.object(sei_caixa, "trocar_unidade", troca):
            codigo = asyncio.run(sei_caixa.entrar_na_unidade(object(), "GEREST"))
        self.assertIsNone(codigo)
        troca.assert_not_called()


if __name__ == "__main__":
    unittest.main()
