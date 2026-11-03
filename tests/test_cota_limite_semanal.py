"""Teto do uso semanal medido em horas até a virada, não em dias da semana.

Contado assim, ele acompanha o reinício sozinho: quando o plano mudou de sexta para sábado,
a tabela não precisou mudar. Em dias de calendário, cada mudança da virada exigia reajuste —
e o texto do /cota já tinha ficado para trás uma vez por causa disso.
"""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import sei_bot

COTA = {"reset_semanal": "sab 13:00", "semanal": "ativo"}   # virada: sábado 13:00


class TetoSemanalTests(unittest.TestCase):
    def test_teto_sobe_conforme_a_virada_se_aproxima(self):
        """Com a virada no sábado 13:00, o teto reproduz o que os dias davam antes."""
        for quando, esperado in (
            (datetime(2026, 11, 7, 18, 0), 0.20),   # sábado 18:00, recém-virado
            (datetime(2026, 11, 9, 18, 0), 0.20),   # segunda
            (datetime(2026, 11, 10, 18, 0), 0.20),  # terça
            (datetime(2026, 11, 11, 18, 0), 0.40),  # quarta
            (datetime(2026, 11, 12, 18, 0), 0.60),  # quinta
            (datetime(2026, 11, 13, 18, 0), 0.80),  # sexta
        ):
            with self.subTest(quando=quando.strftime("%a %d/%m %H:%M")):
                with patch.object(sei_bot, "ler_cota", return_value=COTA):
                    self.assertAlmostEqual(esperado, sei_bot.teto_semana(quando, COTA), places=4)

    def test_a_tabela_nao_muda_quando_a_virada_muda_de_dia(self):
        """Mesma distância da virada, mesmo teto — qualquer que seja o dia do reinício."""
        for reset in ("sab 13:00", "sex 09:00", "qua 02:00"):
            cota = {"reset_semanal": reset, "semanal": "ativo"}
            with self.subTest(reset=reset):
                with patch.object(sei_bot, "ler_cota", return_value=cota):
                    r = sei_bot.proximo_reset_semanal(c=cota)
                    self.assertAlmostEqual(0.80, sei_bot.teto_semana(r - timedelta(hours=20), cota), places=4)
                    self.assertAlmostEqual(0.20, sei_bot.teto_semana(r - timedelta(hours=100), cota), places=4)

    def test_faixas_do_teto_saem_da_mesma_tabela_do_calculo(self):
        """O texto do /cota não pode divergir do que o teto aplica de fato."""
        with patch.object(sei_bot, "ler_cota", return_value=COTA):
            faixas = sei_bot.faixas_do_teto()
        self.assertTrue(faixas, "sem faixas não há o que anunciar")
        for horas, teto in faixas:
            quando = sei_bot.proximo_reset_semanal(c=COTA) - timedelta(hours=horas + 1)
            with self.subTest(horas=horas):
                self.assertAlmostEqual(teto, sei_bot.teto_semana(quando, COTA), places=4)

    def test_sem_reinicio_conhecido_nao_ha_teto(self):
        cota = {"semanal": "ativo"}
        with patch.object(sei_bot, "ler_cota", return_value=cota), \
             patch.object(sei_bot, "RESET_SEMANAL", ""):
            self.assertIsNone(sei_bot.teto_semana(datetime(2026, 11, 10, 18, 0), cota))


if __name__ == "__main__":
    unittest.main()
