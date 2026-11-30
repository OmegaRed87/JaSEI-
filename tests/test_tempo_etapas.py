"""2026-11-30: tempo por etapa da coleta (exclusivo: a etapa de fora não conta o tempo das de dentro)."""
import unittest
from unittest.mock import patch

import sei_caixa as C


class TempoEtapasTests(unittest.TestCase):
    def setUp(self):
        C.ETAPAS.clear()
        C._PILHA_ETAPAS.clear()

    def test_exclusivo_sync_async_e_excecao(self):
        relogio = iter([0.0, 1.0, 4.0, 10.0, 20.0, 22.0])   # fora entra 0; dentro 1→4; fora sai 10; erro 20→22

        @C.medir_etapa("dentro")
        def dentro():
            return 1

        @C.medir_etapa("fora")
        async def fora():
            return dentro()

        @C.medir_etapa("erro")
        def falha():
            raise RuntimeError("x")

        with patch.object(C.time, "monotonic", lambda: next(relogio)):
            with self.assertRaises(StopIteration) as fim:      # roda a corrotina sem laço (o laço também lê o relógio)
                fora().send(None)
            self.assertEqual(fim.exception.value, 1)
            with self.assertRaises(RuntimeError):
                falha()
        self.assertEqual(C.ETAPAS, {"dentro": 3.0, "fora": 7.0, "erro": 2.0})
        self.assertEqual(C._PILHA_ETAPAS, [])

    def test_funcoes_da_coleta_estao_medidas(self):
        for f in (C.abrir_processo, C.ler_andamentos, C.gerar_pdf_processo, C.ler_documento, C.ocr_das_paginas,
                  C.texto_de_escritorio, C.gerar_imagens, C.gravar_processo):
            self.assertTrue(hasattr(f, "__wrapped__"), f.__name__)


if __name__ == "__main__":
    unittest.main()
