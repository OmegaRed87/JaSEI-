"""Reta final com dia fixo: tem de parar antes da virada, mesmo se o reinício mudar de dia.

O dia fixo é independente do reinício do plano. Sem trava, bastaria a virada mudar de dia
para a reta final abrir a semana nova inteira sem teto — e a reta final é justamente onde o
robô gasta sem limite diário.
"""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import sei_bot


class RetaFinalTests(unittest.TestCase):
    def test_comeca_na_ultima_ocorrencia_do_dia_fixo_antes_da_virada(self):
        reinicio = datetime(2026, 11, 7, 13, 0)      # sábado 13:00
        with patch.object(sei_bot, "RETA_FINAL_INICIO", "sab 00:00"):
            ini = sei_bot.inicio_reta_final(reinicio)
        self.assertEqual(datetime(2026, 11, 7, 0, 0), ini, "devia abrir na meia-noite do próprio sábado")
        self.assertLess(ini, reinicio)

    def test_nunca_comeca_depois_da_virada(self):
        """Dia fixo igual ao do reinício, mas em hora posterior: tem de recuar, não avançar."""
        reinicio = datetime(2026, 11, 7, 13, 0)      # sábado 13:00
        with patch.object(sei_bot, "RETA_FINAL_INICIO", "sab 20:00"), \
             patch.object(sei_bot, "RETA_FINAL_MAX_H", 48):
            ini = sei_bot.inicio_reta_final(reinicio)
        self.assertLess(ini, reinicio, "a reta final começaria depois da virada que deveria fechar")

    def test_trava_impede_a_reta_final_de_abrir_a_semana_toda(self):
        """Se a virada mudar de dia, o dia fixo pode cair muito antes: a trava segura."""
        reinicio = datetime(2026, 11, 11, 10, 0)     # quarta 10:00
        with patch.object(sei_bot, "RETA_FINAL_INICIO", "sab 00:00"), \
             patch.object(sei_bot, "RETA_FINAL_MAX_H", 48):
            ini = sei_bot.inicio_reta_final(reinicio)
        self.assertEqual(reinicio - timedelta(hours=48), ini)
        self.assertLessEqual((reinicio - ini).total_seconds() / 3600, 48)

    def test_sem_dia_fixo_mantem_a_vespera_a_noite(self):
        """Configuração vazia volta ao comportamento antigo, derivado do reinício."""
        reinicio = datetime(2026, 11, 7, 13, 0)
        with patch.object(sei_bot, "RETA_FINAL_INICIO", ""), \
             patch.object(sei_bot, "ROTINA_HORA", "20:00"):
            ini = sei_bot.inicio_reta_final(reinicio)
        self.assertEqual(datetime(2026, 11, 6, 20, 0), ini)

    def test_na_reta_final_responde_ao_dia_fixo(self):
        cota = {"reset_semanal": "sab 13:00", "semanal": "ativo"}
        with patch.object(sei_bot, "RETA_FINAL_INICIO", "sab 00:00"), \
             patch.object(sei_bot, "ler_cota", return_value=cota):
            self.assertTrue(sei_bot.na_reta_final(datetime(2026, 11, 7, 6, 0), cota),
                            "sábado 06:00 está entre a meia-noite e a virada")
            self.assertFalse(sei_bot.na_reta_final(datetime(2026, 11, 6, 23, 0), cota),
                             "sexta 23:00 ainda não é reta final")


if __name__ == "__main__":
    unittest.main()
