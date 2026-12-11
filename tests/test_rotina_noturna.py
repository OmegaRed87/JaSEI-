import types
"""Rotina noturna à meia-noite: a abertura de janela tem de olhar o dia da ROTINA, não o de agora.

COTA_ABRIR_JANELA_AS dispara pouco antes de ROTINA_HORA. Com a rotina às 20:00 os dois caíam
no mesmo dia; com a rotina à meia-noite, o disparo das 23:55 acontece na véspera. Conferir
agora.weekday() contra ROTINA_DIAS passaria a barrar todas as noites, sem erro nenhum à vista.
"""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot


def _tenta(agora, dias, abrir="23:55", rotina="00:00"):
    """Devolve True se a janela seria aberta nesse instante."""
    chamou = []
    with patch.object(sei_bot.N, "COTA_ABRIR_JANELA_AS", abrir), \
         patch.object(sei_bot.N, "ROTINA_HORA", rotina), \
         patch.object(sei_bot.N, "ROTINA_DIAS", dias), \
         patch.object(sei_bot.N, "ROTINA_ATIVA", True), \
         patch.object(sei_bot.N, "ANALISE_ATIVA", True), \
         patch.object(sei_bot.Q, "ler_cota", return_value={}), \
         patch.object(sei_bot.Q, "janela_atual", return_value=None), \
         patch.object(sei_bot.AN, "achar_claude", return_value="/usr/bin/claude"), \
         patch.object(sei_bot.Q, "gravar_cota", lambda *a, **k: None), \
         patch.object(sei_bot.Q, "cota_permite", return_value=(True, "")), \
         patch.object(sei_bot.Q, "registrar_uso_claude", lambda *a, **k: None), \
         patch.object(sei_bot.subprocess, "run",      # M-20261107-7: devolve um resultado, como o subprocess real
                      lambda *a, **k: chamou.append(a) or types.SimpleNamespace(returncode=0, stdout="", stderr="")):
        sei_bot.Q.abrir_janela_se_preciso(agora)
    return bool(chamou)

# 2026-11-08 é um domingo; 09 segunda … 13 sexta.
DOM, SEG, QUI, SEX, SAB = (datetime(2026, 11, d, 23, 55) for d in (8, 9, 12, 13, 14))


class AberturaDeJanelaTests(unittest.TestCase):
    def test_vespera_de_noite_de_rotina_abre_a_janela(self):
        """Rotina de segunda a sexta à meia-noite: a janela abre domingo a quinta, às 23:55."""
        for quando in (DOM, SEG, QUI):
            with self.subTest(dia=quando.strftime("%a")):
                self.assertTrue(_tenta(quando, (0, 1, 2, 3, 4)),
                                "véspera de noite de rotina deveria abrir a janela")

    def test_vespera_sem_rotina_nao_abre(self):
        for quando in (SEX, SAB):
            with self.subTest(dia=quando.strftime("%a")):
                self.assertFalse(_tenta(quando, (0, 1, 2, 3, 4)),
                                 "não há rotina na madrugada seguinte: não deveria abrir")

    def test_rotina_no_mesmo_dia_continua_funcionando(self):
        """Com a rotina às 20:00 e o disparo às 19:55, não há virada de dia."""
        seg_1955 = datetime(2026, 11, 9, 19, 55)
        self.assertTrue(_tenta(seg_1955, (6, 0, 1, 2, 3), abrir="19:55", rotina="20:00"))
        self.assertFalse(_tenta(datetime(2026, 11, 13, 19, 55), (6, 0, 1, 2, 3),
                                abrir="19:55", rotina="20:00"), "sexta não é dia de rotina")

    def test_fora_do_intervalo_nao_abre(self):
        self.assertFalse(_tenta(datetime(2026, 11, 8, 22, 0), (0, 1, 2, 3, 4)))


if __name__ == "__main__":
    unittest.main()


class TodasAsNoitesTests(unittest.TestCase):
    """11/12/2026 (dono): a rotina roda todas as noites, inclusive sexta, sábado e véspera de feriado."""

    def test_todas_as_noites(self):
        from datetime import date, timedelta
        N = sei_bot.N
        self.assertEqual(set(N.ROTINA_DIAS), set(range(7)))
        with patch.object(N, "dia_com_expediente", lambda d: False):     # até véspera de feriado
            for i in range(7):
                self.assertTrue(N.noite_de_expediente(date(2026, 12, 7) + timedelta(days=i)))
