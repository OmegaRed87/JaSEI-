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
                with patch.object(sei_bot.Q, "ler_cota", return_value=COTA):
                    self.assertAlmostEqual(esperado, sei_bot.Q.teto_semana(quando, COTA), places=4)

    def test_a_tabela_nao_muda_quando_a_virada_muda_de_dia(self):
        """Mesma distância da virada, mesmo teto — qualquer que seja o dia do reinício."""
        for reset in ("sab 13:00", "sex 09:00", "qua 02:00"):
            cota = {"reset_semanal": reset, "semanal": "ativo"}
            with self.subTest(reset=reset):
                with patch.object(sei_bot.Q, "ler_cota", return_value=cota):
                    r = sei_bot.Q.proximo_reset_semanal(c=cota)
                    self.assertAlmostEqual(0.80, sei_bot.Q.teto_semana(r - timedelta(hours=20), cota), places=4)
                    self.assertAlmostEqual(0.20, sei_bot.Q.teto_semana(r - timedelta(hours=100), cota), places=4)

    def test_faixas_do_teto_saem_da_mesma_tabela_do_calculo(self):
        """O texto do /cota não pode divergir do que o teto aplica de fato."""
        with patch.object(sei_bot.Q, "ler_cota", return_value=COTA):
            faixas = sei_bot.Q.faixas_do_teto()
        self.assertTrue(faixas, "sem faixas não há o que anunciar")
        for horas, teto in faixas:
            quando = sei_bot.Q.proximo_reset_semanal(c=COTA) - timedelta(hours=horas + 1)
            with self.subTest(horas=horas):
                self.assertAlmostEqual(teto, sei_bot.Q.teto_semana(quando, COTA), places=4)

    def test_sem_reinicio_conhecido_nao_ha_teto(self):
        cota = {"semanal": "ativo"}
        with patch.object(sei_bot.Q, "ler_cota", return_value=cota), \
             patch.object(sei_bot.N, "RESET_SEMANAL", ""):
            self.assertIsNone(sei_bot.Q.teto_semana(datetime(2026, 11, 10, 18, 0), cota))


if __name__ == "__main__":
    unittest.main()


class LiberaTetoTests(unittest.TestCase):
    def test_renova_quando_o_teto_passa_o_uso_nao_amanha_cedo(self):
        """25/11/2026: 73 % usados, virada seg 04:00 — "renova amanhã 08:00" mentia (amanhã o teto seria 40 %)."""
        Q, c, agora = sei_bot.Q, {"reset_semanal": "seg 04:00", "semanal": "ativo"}, datetime(2026, 11, 25, 17, 43)
        with patch.object(Q, "fracao_semana", return_value=0.73), patch.object(Q, "piso_semana", return_value=None):
            self.assertEqual(Q.libera_teto(agora, c), datetime(2026, 11, 29, 5))   # faixa de 80 % (menos de 24 h), passo de 1 h
            self.assertIn("teto do dia", Q.cota_batida(agora, c)[0])
            self.assertEqual(Q.cota_batida(agora, c)[1], datetime(2026, 11, 29, 5))


class JanelasNoturnasTests(unittest.TestCase):
    """Quantos limites de 5 h ainda cabem nas noites até o reinício: é o que decide o piso contra perda."""

    def contar(self, quando, reset, inicio, fim):
        cota = {"reset_semanal": reset, "semanal": "ativo"}
        with patch.multiple(sei_bot.N, ROTINA_HORA=inicio, ROTINA_FIM=fim, RETA_FINAL_H=15, JANELA_CLAUDE_H=5,
                            ROTINA_DIAS=tuple(range(7)), dia_com_expediente=lambda d: True):   # aqui só as horas
            return sei_bot.Q.janelas_noturnas_ate_reset(quando, cota)

    def test_2026_11_27_so_noites_com_rotina_e_a_reta_final(self):
        """22:00–06:00 dom a qui; virada sábado 13:00. De quarta 12h: quarta e quinta (2+2) + sexta 22h, que é a reta
        final e vai até a virada (15 h = 3); sábado fica fora (a noite de sexta já chega à virada)."""
        cota = {"reset_semanal": "sab 13:00", "semanal": "ativo"}
        with patch.multiple(sei_bot.N, ROTINA_HORA="22:00", ROTINA_FIM="06:00", RETA_FINAL_H=15, JANELA_CLAUDE_H=5,
                            ROTINA_DIAS=(6, 0, 1, 2, 3), dia_com_expediente=lambda d: d.weekday() < 5):
            self.assertEqual(7, sei_bot.Q.janelas_noturnas_ate_reset(datetime(2026, 11, 25, 12, 0), cota))

    def test_noite_que_comeca_a_meia_noite_tem_7_horas(self):
        """Com a rotina de 00:00 a 07:00, cada noite era contada até as 07:00 do dia seguinte (31 h): o robô achava
        que sobravam noites de sobra e segurava as análises aprofundadas."""
        self.assertEqual(2, self.contar(datetime(2026, 11, 16, 2, 0), "ter 22:00", "00:00", "07:00"))   # só a de terça
        self.assertEqual(6, self.contar(datetime(2026, 11, 14, 2, 0), "ter 22:00", "00:00", "07:00"))   # dom, seg, ter

    def test_noite_que_atravessa_a_meia_noite(self):
        """20:00–07:00, reinício sábado 13:00: quinta (11 h = 3) + sexta, que entra na reta final e vai até o reinício (4)."""
        self.assertEqual(7, self.contar(datetime(2026, 11, 12, 12, 0), "sab 13:00", "20:00", "07:00"))
