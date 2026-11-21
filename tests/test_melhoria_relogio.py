"""🧭 Avaliação semanal: começa 5 min depois do reinício semanal lido do plano, e acompanha a mudança do reinício."""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot
import jasei.rotinas as RT


def _dispara(agora, reset_txt):
    cota = {"reset_semanal": reset_txt, "semanal": "ativo"}
    with patch.object(RT.Q, "ler_cota", return_value=cota), \
         patch.object(RT.Q, "controle_semanal", return_value=True), \
         patch.object(RT.Q, "janela_atual", return_value=None), \
         patch.object(RT, "ROTINA", {}), \
         patch.object(RT.N.tarefa, "ocupada", return_value=False), \
         patch.object(RT.R, "varredura_em_curso", return_value=False), \
         patch.object(RT, "noite_pendente", return_value=False), \
         patch.object(RT, "ler_melhoria", return_value={"feitas": []}), \
         patch.object(RT, "gravar_melhoria"), \
         patch.object(RT.N, "em_thread") as th:
        RT.melhoria_relogio(agora)
    return th.call_args[0][2] if th.called else None


class MelhoriaRelogioTests(unittest.TestCase):
    def test_segunda_0405_dispara_com_reset_seg_0400(self):
        self.assertEqual(_dispara(datetime(2026, 11, 23, 4, 5), "seg 04:00"), "2026-W48")

    def test_antes_dos_5_min_nao_dispara(self):
        self.assertIsNone(_dispara(datetime(2026, 11, 23, 4, 3), "seg 04:00"))

    def test_sabado_nao_dispara_mais_com_reset_na_segunda(self):
        self.assertIsNone(_dispara(datetime(2026, 11, 21, 13, 20), "seg 04:00"))

    def test_acompanha_reset_em_outro_dia(self):
        self.assertEqual(_dispara(datetime(2026, 11, 25, 22, 10), "qua 22:00"), "2026-W48")

    def test_robo_fora_do_ar_tenta_ate_2_dias_depois(self):
        self.assertIsNotNone(_dispara(datetime(2026, 11, 25, 10, 0), "seg 04:00"))
        self.assertIsNone(_dispara(datetime(2026, 11, 26, 4, 10), "seg 04:00"))


if __name__ == "__main__":
    unittest.main()
