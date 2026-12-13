"""A cota é da organização e do plano, não do e-mail.

Em 10/11/2026 o mesmo e-mail passou de Pro para Team. O robô só trocava a cota quando o e-mail mudava: seguiu com as
medidas do plano antigo e mostrava "49 % da semana, teto de 20 % atingido" de um limite que já não existia.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

PRO = {"email": "a@x.com", "org": "Pessoal", "plano": "pro"}
TEAM = {"email": "a@x.com", "org": "Claude Teams", "plano": "team"}
MEDIDAS = {"obs_semana": [181.6], "leituras_semana": [{"pct": 0.41}], "semanal": "ativo"}




class SemanaTests(unittest.TestCase):

    def test_semana_medida_pela_subida_e_nao_pelo_total(self):
        """Leituras reais de 16–17/11: a conta chegou com 60 % de uso de outros; o total dava 10,4, a subida dá ~67."""
        c = {"reset_semanal": "dom 20:00", "leituras_semana": [
            {"em": "2026-11-16T18:33:00", "pct": 0.60, "uso_robo": 1.31},
            {"em": "2026-11-17T08:30:00", "pct": 0.63, "uso_robo": 4.58},
            {"em": "2026-11-17T10:44:00", "pct": 0.65, "uso_robo": 4.67},
            {"em": "2026-11-17T17:13:00", "pct": 0.70, "uso_robo": 5.56},
            {"em": "2026-11-17T20:27:00", "pct": 0.75, "uso_robo": 7.73},
            {"em": "2026-11-17T21:24:00", "pct": 0.78, "uso_robo": 7.73}]}
        from datetime import datetime
        tam, fonte = sei_bot.Q.tamanho_semana(c, datetime(2026, 11, 18, 10, 0))
        self.assertEqual(fonte, "medido")
        self.assertAlmostEqual(tam, (4.67 - 1.31) / 0.05, places=3)


if __name__ == "__main__":
    unittest.main()
