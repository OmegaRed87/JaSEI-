"""Teto do limite semanal: os dias têm de seguir o reinício do plano, não a sexta.

O /cota dizia "de segunda a quinta" em texto fixo. Isso valia enquanto o plano renovava na
sexta; com a renovação no sábado a frase passou a mentir para quem lê, enquanto o cálculo
real (teto_semana) já caminhava pelo dia certo.
"""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot


class TetoSemanalTests(unittest.TestCase):
    def test_dias_do_teto_seguem_o_reinicio(self):
        for reset, esperado in (
            ("sab 13:00", ["terça", "quarta", "quinta", "sexta"]),   # o plano hoje
            ("sex 09:00", ["segunda", "terça", "quarta", "quinta"]),  # como era antes
            ("dom 10:00", ["quarta", "quinta", "sexta", "sábado"]),
        ):
            with self.subTest(reset=reset):
                with patch.object(sei_bot, "ler_cota", return_value={"reset_semanal": reset, "semanal": "ativo"}):
                    self.assertEqual(esperado, sei_bot.dias_do_teto())

    def test_o_ultimo_dia_do_teto_e_a_vespera_do_reinicio(self):
        """O teto chega a 80% no dia anterior à renovação; depois entra a reta final."""
        with patch.object(sei_bot, "ler_cota", return_value={"reset_semanal": "sab 13:00", "semanal": "ativo"}):
            dias = sei_bot.dias_do_teto()
        self.assertEqual("sexta", dias[-1], "o teto tem de fechar na véspera do reinício")

    def test_teto_do_dia_bate_com_os_dias_anunciados(self):
        """O texto do /cota e o cálculo do teto não podem divergir: é a mesma regra."""
        cota = {"reset_semanal": "sab 13:00", "semanal": "ativo"}
        with patch.object(sei_bot, "ler_cota", return_value=cota):
            dias = sei_bot.dias_do_teto()
            # terça 20%, quarta 40%, quinta 60%, sexta 80% — contando do sábado 13:00
            for i, (dia, pc) in enumerate(zip(dias, (0.20, 0.40, 0.60, 0.80))):
                quando = datetime(2026, 11, 10 + i, 18, 0)   # 10/11/2026 é uma terça
                with self.subTest(dia=dia):
                    self.assertEqual(sei_bot.NOMES_DIAS[quando.weekday()], dia)
                    self.assertAlmostEqual(pc, sei_bot.teto_semana(quando, cota), places=4)


if __name__ == "__main__":
    unittest.main()
