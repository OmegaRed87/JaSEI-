"""Reta final medida em horas antes da virada.

Contada do reinício para trás, ela acompanha a virada sozinha: quando o plano mudou de sexta
para sábado, nada precisou ser reajustado. Um dia fixo ("sábado 00:00") não teria essa
propriedade — se a virada mudasse de dia, poderia cair depois dela e abrir a semana nova sem
teto diário, que é justamente o que a reta final suspende.
"""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import sei_bot


class RetaFinalTests(unittest.TestCase):
    def test_comeca_as_horas_configuradas_antes_da_virada(self):
        reinicio = datetime(2026, 11, 7, 13, 0)          # sábado 13:00
        with patch.object(sei_bot.N, "RETA_FINAL_H", 15):
            self.assertEqual(datetime(2026, 11, 6, 22, 0), sei_bot.Q.inicio_reta_final(reinicio))

    def test_acompanha_a_virada_quando_ela_muda_de_dia(self):
        """A mesma configuração serve a qualquer reinício: é sempre a mesma distância."""
        with patch.object(sei_bot.N, "RETA_FINAL_H", 15):
            for reinicio in (datetime(2026, 11, 7, 13, 0),    # sábado 13:00
                             datetime(2026, 11, 6, 9, 0),     # sexta 09:00
                             datetime(2026, 11, 11, 2, 30)):  # quarta 02:30
                with self.subTest(reinicio=reinicio):
                    ini = sei_bot.Q.inicio_reta_final(reinicio)
                    self.assertEqual(15.0, (reinicio - ini).total_seconds() / 3600)
                    self.assertLess(ini, reinicio)

    def test_nunca_abre_mais_que_um_ciclo(self):
        """Valor exagerado não pode fazer a reta final cobrir a semana inteira."""
        reinicio = datetime(2026, 11, 7, 13, 0)
        with patch.object(sei_bot.N, "RETA_FINAL_H", 999):
            ini = sei_bot.Q.inicio_reta_final(reinicio)
        self.assertLessEqual((reinicio - ini).total_seconds() / 3600, 168)

    def test_na_reta_final_usa_a_mesma_conta(self):
        cota = {"reset_semanal": "sab 13:00", "semanal": "ativo"}
        with patch.object(sei_bot.N, "RETA_FINAL_H", 15), \
             patch.object(sei_bot.Q, "ler_cota", return_value=cota):
            self.assertTrue(sei_bot.Q.na_reta_final(datetime(2026, 11, 6, 23, 0), cota),
                            "sexta 23:00 está dentro das 15 h antes da virada")
            self.assertFalse(sei_bot.Q.na_reta_final(datetime(2026, 11, 6, 21, 0), cota),
                             "sexta 21:00 ainda está fora")


if __name__ == "__main__":
    unittest.main()
