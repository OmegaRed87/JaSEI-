"""2026-12-07.19: o OCR documento a documento respeita o teto por processo (OCR_SEGUNDOS_PROCESSO)."""
import unittest
from unittest.mock import patch

import sei_caixa as C


class OcrTetoProcesso(unittest.TestCase):
    def setUp(self):
        self.gasto, self.proc = C._OCR_GASTO[0], C._OCR_PROCESSO[0]

    def tearDown(self):
        C._OCR_GASTO[0], C._OCR_PROCESSO[0] = self.gasto, self.proc

    def test_processo_sem_saldo_nao_faz_ocr(self):
        C._OCR_GASTO[0], C._OCR_PROCESSO[0] = 0.0, C.OCR_SEGUNDOS_PROCESSO
        with patch.object(C, "ocr_das_paginas") as ocr:
            self.assertIsNone(C._ocr_com_saldo(object(), [0, 1]))
        ocr.assert_not_called()

    def test_saldo_e_o_menor_dos_dois_tetos_e_soma_nos_dois(self):
        C._OCR_GASTO[0], C._OCR_PROCESSO[0] = 0.0, C.OCR_SEGUNDOS_PROCESSO - 40
        with patch.object(C, "ocr_das_paginas", return_value=({}, None)) as ocr:
            C._ocr_com_saldo(object(), [0])
        self.assertAlmostEqual(ocr.call_args.args[2], 40, delta=1)
        self.assertGreaterEqual(C._OCR_PROCESSO[0], C.OCR_SEGUNDOS_PROCESSO - 40)


if __name__ == "__main__":
    unittest.main()
