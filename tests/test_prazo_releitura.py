"""2026-12-08.7: a releitura no SEI antes da análise tem prazo pelo número de documentos."""
import unittest

import sei_bot

AN = sei_bot.AN


class PrazoReleituraTests(unittest.TestCase):
    def test_pequeno_fica_nos_15_min(self):
        self.assertEqual(AN.prazo_releitura_s(5), 900)

    def test_grande_cresce_ate_90_min(self):
        self.assertEqual(AN.prazo_releitura_s(61), 61 * 45)          # 3840-3: 35 min medidos, 45 min de prazo
        self.assertEqual(AN.prazo_releitura_s(500), 90 * 60)


if __name__ == "__main__":
    unittest.main()
