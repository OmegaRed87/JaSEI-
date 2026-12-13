"""🧭 Avaliação semanal: começa 5 min depois do reinício semanal do plano que o robô viu passar, e acompanha a
mudança do reinício (2026-11-22.2: reinício confirmado, chave por reinício, hora fixa nos dias de recuperação)."""
import unittest
from datetime import datetime
from unittest.mock import patch

import sei_bot  # noqa: F401
import jasei.rotinas as RT


def _dispara(agora, reset_txt, estado, semanal=True):
    virada = RT.Q.proximo_reset_semanal(agora, {"reset_semanal": reset_txt})
    leituras = {"conta1": {"semana": 0.10, "semana_vira": virada}} if semanal else {}
    with patch("jasei.ia.catalogo.ler_piloto", return_value={}), \
         patch.object(RT.AN.piloto, "contas_com_login", return_value={"conta1"}), \
         patch.object(RT.AN.piloto, "leituras_com_login", return_value=leituras), \
         patch.object(RT, "ROTINA", {}), \
         patch.object(RT.N.tarefa, "ocupada", return_value=False), \
         patch.object(RT.R, "varredura_em_curso", return_value=False), \
         patch.object(RT, "noite_pendente", return_value=False), \
         patch.object(RT, "ler_melhoria", side_effect=lambda: estado), \
         patch.object(RT, "gravar_melhoria", side_effect=lambda d: estado.update(d)), \
         patch.object(RT.N, "em_thread") as th:
        RT.melhoria_relogio(agora)
    if th.called:
        estado.setdefault("feitas", []).append(th.call_args[0][3] or th.call_args[0][2])
        return th.call_args[0][2]
    return None


def _visto(antes, reset_txt):
    """Estado de um robô que já estava no ar antes do reinício (viu o reinício agendado)."""
    e = {"feitas": []}
    _dispara(antes, reset_txt, e)
    return e


class MelhoriaRelogioTests(unittest.TestCase):
    def test_segunda_0405_dispara_com_reset_seg_0400(self):
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertEqual(_dispara(datetime(2026, 11, 23, 4, 5), "seg 04:00", e), "2026-W48")

    def test_antes_dos_5_min_nao_dispara(self):
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertIsNone(_dispara(datetime(2026, 11, 23, 4, 3), "seg 04:00", e))

    def test_sabado_nao_dispara_mais_com_reset_na_segunda(self):
        e = _visto(datetime(2026, 11, 20, 12, 0), "seg 04:00")
        self.assertIsNone(_dispara(datetime(2026, 11, 21, 13, 20), "seg 04:00", e))

    def test_acompanha_reset_em_outro_dia(self):
        e = _visto(datetime(2026, 11, 24, 12, 0), "qua 22:00")
        self.assertEqual(_dispara(datetime(2026, 11, 25, 22, 10), "qua 22:00", e), "2026-W48")

    def test_robo_fora_do_ar_tenta_ate_2_dias_depois(self):
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertIsNotNone(_dispara(datetime(2026, 11, 25, 10, 0), "seg 04:00", e))
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertIsNone(_dispara(datetime(2026, 11, 26, 4, 10), "seg 04:00", e))

    def test_mudanca_do_reinicio_nao_inventa_reinicio_passado(self):
        # o plano reinicia no sábado; na terça passa a dizer "seg 04:00": a segunda anterior não houve
        e = _visto(datetime(2026, 11, 20, 12, 0), "sab 13:00")
        self.assertIsNotNone(_dispara(datetime(2026, 11, 21, 13, 5), "sab 13:00", e))
        self.assertIsNone(_dispara(datetime(2026, 11, 24, 10, 0), "seg 04:00", e))

    def test_mudanca_descoberta_depois_do_horario_antigo(self):
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertIsNone(_dispara(datetime(2026, 11, 23, 4, 5), "qua 04:00", e))
        self.assertNotIn("ultimo_reset", e)
        self.assertIsNotNone(_dispara(datetime(2026, 11, 25, 4, 5), "qua 04:00", e))

    def test_percentual_semanal_sem_virada_usa_calendario_fixo(self):
        e = {"feitas": []}
        self.assertIsNone(_dispara(datetime(2026, 11, 21, 13, 10), "", e))
        self.assertEqual(_dispara(datetime(2026, 11, 21, 13, 20), "", e), "2026-W47")

    def test_dois_reinicios_na_mesma_semana_iso_sao_dois(self):
        e = _visto(datetime(2026, 11, 22, 12, 0), "seg 04:00")
        self.assertIsNotNone(_dispara(datetime(2026, 11, 23, 4, 5), "seg 04:00", e))
        _dispara(datetime(2026, 11, 24, 12, 0), "sab 13:00", e)          # plano muda para sábado
        self.assertIsNotNone(_dispara(datetime(2026, 11, 28, 13, 5), "sab 13:00", e))

    def test_sem_limite_semanal_respeita_a_hora_fixa_nos_dias_de_recuperacao(self):
        e = {"feitas": []}
        self.assertIsNone(_dispara(datetime(2026, 11, 23, 8, 0), "", e, semanal=False))
        self.assertIsNotNone(_dispara(datetime(2026, 11, 23, 13, 20), "", e, semanal=False))


if __name__ == "__main__":
    unittest.main()
