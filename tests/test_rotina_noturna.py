"""Calendário da rotina noturna."""
import unittest
from unittest.mock import patch

import sei_bot


class TodasAsNoitesTests(unittest.TestCase):
    """11/12/2026 (dono): a rotina roda todas as noites, inclusive sexta, sábado e véspera de feriado."""

    def test_todas_as_noites(self):
        from datetime import date, timedelta
        N = sei_bot.N
        self.assertEqual(set(N.ROTINA_DIAS), set(range(7)))
        with patch.object(N, "dia_com_expediente", lambda d: False):     # até véspera de feriado
            for i in range(7):
                self.assertTrue(N.noite_de_expediente(date(2026, 12, 7) + timedelta(days=i)))


if __name__ == "__main__":
    unittest.main()
