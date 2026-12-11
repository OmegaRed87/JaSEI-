"""Teto do uso semanal medido em horas até a virada, não em dias da semana.

Contado assim, ele acompanha o reinício sozinho: quando o plano mudou de sexta para sábado,
a tabela não precisou mudar. Em dias de calendário, cada mudança da virada exigia reajuste —
e o texto do /cota já tinha ficado para trás uma vez por causa disso.
"""
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot

COTA = {"reset_semanal": "sab 13:00", "semanal": "ativo"}   # virada: sábado 13:00


class TetoSemanalTests(unittest.TestCase):
    def test_teto_sobe_por_noite_ate_80_e_reta_final_90_depois_100(self):
        """2026-12-04.10 (dono): virada sábado 13:00, rotina dom–qui 22h. Última noite (qui) 80 %, um degrau de 16 %
        a menos por noite antes dela (de dia, o da noite que passou); reta final de 10 h: 90 % e, nas últimas 5 h, 100 %."""
        for quando, esperado in (
            (datetime(2026, 11, 7, 18, 0), 0.16),   # sábado 18:00, recém-virado (nunca abaixo de um degrau)
            (datetime(2026, 11, 9, 18, 0), 0.16),   # segunda de dia: o degrau da noite de domingo
            (datetime(2026, 11, 10, 18, 0), 0.32),  # terça de dia
            (datetime(2026, 11, 11, 18, 0), 0.48),  # quarta de dia
            (datetime(2026, 11, 12, 18, 0), 0.64),  # quinta de dia
            (datetime(2026, 11, 12, 23, 0), 0.80),  # quinta à noite: a última noite de rotina
            (datetime(2026, 11, 13, 18, 0), 0.80),  # sexta (sem rotina)
            (datetime(2026, 11, 14, 4, 0), 0.90),   # sábado 04:00: reta final, 1ª janela
            (datetime(2026, 11, 14, 9, 0), 1.00),   # sábado 09:00: últimas 5 h
        ):
            with self.subTest(quando=quando.strftime("%a %d/%m %H:%M")), \
                    patch.multiple(sei_bot.N, ROTINA_HORA="22:00", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False, RETA_FINAL_H=10,
                                   TETO_ULTIMA_NOITE=0.80, TETO_RETA=0.90,
                                   dia_com_expediente=lambda d: d.weekday() < 5), \
                    patch.object(sei_bot.Q, "ler_cota", return_value=COTA):
                self.assertAlmostEqual(esperado, sei_bot.Q.teto_semana(quando, COTA), places=4)

    def test_reta_final_igual_para_qualquer_virada(self):
        """A reta final é medida da virada para trás: 90 % e depois 100 %, qualquer que seja o dia do reinício."""
        for reset in ("sab 13:00", "sex 09:00", "qua 02:00"):
            cota = {"reset_semanal": reset, "semanal": "ativo"}
            with self.subTest(reset=reset), patch.object(sei_bot.Q, "ler_cota", return_value=cota):
                r = sei_bot.Q.proximo_reset_semanal(c=cota)
                self.assertAlmostEqual(0.90, sei_bot.Q.teto_semana(r - timedelta(hours=7), cota), places=4)
                self.assertAlmostEqual(1.00, sei_bot.Q.teto_semana(r - timedelta(hours=3), cota), places=4)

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
        with patch.object(Q, "fracao_semana", return_value=0.73), patch.object(Q, "piso_semana", return_value=None), \
                patch.multiple(sei_bot.N, ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False):   # calendário antigo (dom–qui)
            # 2026-12-04.10: a noite de quinta 26/11 é a última de rotina antes da reta final (dom 18:00) → 80 %
            self.assertEqual(Q.libera_teto(agora, c), datetime(2026, 11, 26, 22))
            self.assertIn("teto do dia", Q.cota_batida(agora, c)[0])
            self.assertEqual(Q.cota_batida(agora, c)[1], datetime(2026, 11, 26, 22))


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
                            ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False, dia_com_expediente=lambda d: d.weekday() < 5):
            self.assertEqual(7, sei_bot.Q.janelas_noturnas_ate_reset(datetime(2026, 11, 25, 12, 0), cota))

    def test_noite_que_comeca_a_meia_noite_tem_7_horas(self):
        """Com a rotina de 00:00 a 07:00, cada noite era contada até as 07:00 do dia seguinte (31 h): o robô achava
        que sobravam noites de sobra e segurava as análises aprofundadas."""
        self.assertEqual(2, self.contar(datetime(2026, 11, 16, 2, 0), "ter 22:00", "00:00", "07:00"))   # só a de terça
        self.assertEqual(6, self.contar(datetime(2026, 11, 14, 2, 0), "ter 22:00", "00:00", "07:00"))   # dom, seg, ter

    def test_noite_que_atravessa_a_meia_noite(self):
        """20:00–07:00, reinício sábado 13:00: quinta (11 h = 3) + sexta, que entra na reta final e vai até o reinício (4)."""
        self.assertEqual(7, self.contar(datetime(2026, 11, 12, 12, 0), "sab 13:00", "20:00", "07:00"))


class RetaFinalDeDiaTests(unittest.TestCase):
    """2026-12-04.10 (dono): na reta final de qualquer conta a fila de aprofundadas anda também de dia."""

    def test_fundo_de_dia_so_com_conta_em_reta(self):
        Q, CC = sei_bot.Q, sei_bot.Q.CC
        dia = datetime(2026, 12, 4, 15, 0)
        contas = [{"pid": "conta2", "pode": True, "reta": False}, {"pid": "conta3", "pode": True, "reta": True}]
        with patch.object(sei_bot.N, "ANALISE_ATIVA", True), patch.object(Q, "ler_cota", return_value=COTA), \
                patch.object(CC, "arq", return_value=Path(__file__)), patch.object(CC, "ativo", return_value="conta2"), \
                patch.object(CC, "nome", side_effect=lambda pid: pid), patch.object(CC, "usar") as usar, \
                patch.object(Q.AN, "gemini_no_rodizio", return_value=False):
            with patch.object(CC, "ordem", return_value=contas):
                pode, motivo = Q.fundo_permite(dia)
            self.assertTrue(pode)
            self.assertIn("conta3", motivo)
            usar.assert_called_once_with("conta3", por="reta final")      # o trabalho vai para a conta da reta
            with patch.object(CC, "ordem", return_value=contas[:1]):
                self.assertFalse(Q.fundo_permite(dia)[0])                   # sem reta: de dia, nada automático


class TodasAsNoitesTetoTests(unittest.TestCase):
    """11/12/2026: rotina todas as noites → o teto semanal sobe 1/7 de 80 % por noite e chega a 80 % na véspera da reta."""

    def test_teto_sobe_por_noite(self):
        Q, c = sei_bot.Q, {"reset_semanal": "seg 04:00", "semanal": "ativo"}
        with patch.multiple(sei_bot.N, ROTINA_DIAS=tuple(range(7)), ROTINA_FERIADOS=True, TETO_ULTIMA_NOITE=0.80):
            self.assertAlmostEqual(Q.passo_noite(), 0.80 / 7)
            self.assertAlmostEqual(Q.teto_semana(datetime(2026, 11, 29, 5, 43), c), 0.80, places=3)
