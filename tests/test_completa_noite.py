"""M-20261107-3: dia da completa com a rotina à meia-noite."""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot


class CompletaTests(unittest.TestCase):
    def test_dias(self):
        with patch.object(sei_bot.N, "COMPLETA_DIAS", (0, 1, 2, 3, 4)):
            self.assertTrue(sei_bot.RT.completa_nesta_noite(datetime(2026, 11, 6, 0, 0)))    # sexta 00:00
            self.assertTrue(sei_bot.RT.completa_nesta_noite(datetime(2026, 11, 5, 23, 50)))  # quinta à noite → sexta
            self.assertFalse(sei_bot.RT.completa_nesta_noite(datetime(2026, 11, 6, 23, 50)))  # sexta à noite → sábado
            self.assertFalse(sei_bot.RT.completa_nesta_noite(datetime(2026, 11, 7, 0, 5)))    # sábado
            self.assertTrue(sei_bot.RT.completa_nesta_noite(datetime(2026, 11, 9, 0, 0)))     # segunda


if __name__ == "__main__":
    unittest.main()
