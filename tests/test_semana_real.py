"""M-20261107-6: renovação semanal fora do horário (duas leituras com queda ≥ 20 pp)."""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot


class SemanaTests(unittest.TestCase):
    def test_duas_leituras_confirmam(self):
        c = {"leituras_semana": [{"pct": 0.80}, {"pct": 0.83}]}
        with patch.object(sei_bot.N, "evento"):
            self.assertFalse(sei_bot.Q.detectar_renovacao_semanal(c, 0.09, "2026-11-03T15:14:00"))
            self.assertIn("semana_renovou_candidata", c)
            self.assertTrue(sei_bot.Q.detectar_renovacao_semanal(c, 0.10, "2026-11-03T16:00:00"))
        self.assertEqual(c["semana_inicio_real"], "2026-11-03T15:14:00")

    def test_leitura_isolada_nao_confirma(self):
        c = {"leituras_semana": [{"pct": 0.80}]}
        with patch.object(sei_bot.N, "evento"):
            sei_bot.Q.detectar_renovacao_semanal(c, 0.05, "2026-11-03T15:14:00")
            c["leituras_semana"].append({"pct": 0.05})
            self.assertFalse(sei_bot.Q.detectar_renovacao_semanal(c, 0.82, "2026-11-03T15:30:00"))
        self.assertNotIn("semana_inicio_real", c)

    def test_inicio_real_dentro_da_semana(self):
        c = {"semana_inicio_real": "2026-11-03T15:14:00"}
        base, reinicio = datetime(2026, 10, 31, 13), datetime(2026, 11, 7, 13)
        self.assertEqual(sei_bot.Q._inicio_real(base, reinicio, c), datetime(2026, 11, 3, 15, 14))
        self.assertEqual(sei_bot.Q._inicio_real(datetime(2026, 11, 7, 13), datetime(2026, 11, 14, 13), c),
                         datetime(2026, 11, 7, 13))      # semana seguinte: o marco antigo não vale


if __name__ == "__main__":
    unittest.main()


class LeituraPendenteTests(unittest.TestCase):
    def test_ler_sai_das_pendencias(self):
        a = {"pendencias": ["Ler o Despacho 572 (11744287), não lido", "📐 Ler a vistoria 10439015",
                            "Reitera-se o item 2.1: apresentar a ART"], "confianca": "média — faltou documento"}
        self.assertEqual(sei_bot.AN.mover_leituras_para_confianca(a), 2)
        self.assertEqual(a["pendencias"], ["Reitera-se o item 2.1: apresentar a ART"])
        self.assertIn("não lido nesta análise: Ler o Despacho 572", a["confianca"])
