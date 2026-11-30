"""2026-11-30: OCR retomável por página (cache_ocr/): o que já foi lido não é refeito nem se perde sem saldo."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_caixa as C


class Pg:
    rotation = 0
    rect = None

    def __init__(self, i):
        self.i = i


TEXTO = "texto de que para com os as em no na ao por se " * 2


class OcrRetomadaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(C, "BASE", Path(self.tmp.name)), patch.object(C, "liberar_mupdf", lambda: None)]
        for p in self.patches:
            p.start()
        self.lidas = []

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _ocr(self, pg):
        self.lidas.append(pg.i)
        return f"{TEXTO}{pg.i}"

    def test_retoma_so_as_que_faltam_e_apaga_no_fim(self):
        pdf = [Pg(0), Pg(1), Pg(2)]
        with patch.object(C, "_ocr_pagina", self._ocr), patch.object(C, "OCR_PAGINAS", 1):
            saida, parou = C.ocr_das_paginas(pdf, [0, 1, 2], chave="abc")
        self.assertEqual((sorted(saida), parou, self.lidas), ([0], 1, [0]))
        self.lidas.clear()
        with patch.object(C, "_ocr_pagina", self._ocr):
            saida, parou = C.ocr_das_paginas(pdf, [0, 1, 2], chave="abc")
        self.assertEqual(self.lidas, [1, 2])                      # a 1ª veio do cache
        self.assertEqual((sorted(saida), parou), ([0, 1, 2], None))
        self.assertIn("0", saida[0])
        self.assertFalse(C._ocr_arquivo("abc").exists())          # terminou: cache apagado

    def test_sem_saldo_devolve_o_que_ja_foi_lido(self):
        pdf = [Pg(0), Pg(1)]
        with patch.object(C, "_ocr_pagina", self._ocr), patch.object(C, "OCR_PAGINAS", 1):
            C.ocr_das_paginas(pdf, [0, 1], chave="xyz")
        with patch.object(C, "_OCR_GASTO", [C.OCR_SEGUNDOS_VARREDURA]):
            saida, parou = C._ocr_com_saldo(pdf, [0, 1], chave="xyz")
        self.assertEqual((sorted(saida), parou), ([0], 1))
        with patch.object(C, "_OCR_GASTO", [C.OCR_SEGUNDOS_VARREDURA]):
            self.assertIsNone(C._ocr_com_saldo(pdf, [0, 1], chave="nada"))

    def test_anexo_com_ocr_interrompido_e_relido(self):
        t = {"tipo": "pdf", "texto": "[OCR parou na página 31 de 80: limite de 30 páginas ou 90 s]\n--- página 1 ---\nx"}
        with patch.object(C, "ocr_disponivel", lambda: True):
            self.assertFalse(C.cache_valido(t))


if __name__ == "__main__":
    unittest.main()
