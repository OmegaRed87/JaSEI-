"""Uso do plano lido dos dados que a página consulta (/api/organizations/<id>/usage), não da tela.

Desde 10/11/2026 a tela do claude.ai travava o Chrome em segundo plano do Pi antes de mostrar os percentuais, e toda
leitura terminava em "demorou demais para carregar". Os exemplos são respostas reais de 11/11/2026.
"""
import unittest
from datetime import datetime, timezone

import sei_plano


def daqui(*utc):
    """Horário UTC no horário local, como o robô grava."""
    return datetime(*utc, tzinfo=timezone.utc).astimezone().replace(tzinfo=None).isoformat(timespec="minutes")


class LerDadosTests(unittest.TestCase):
    def test_sessao_e_semana(self):
        d = {"five_hour": {"utilization": 21.0, "resets_at": "2026-11-11T12:50:00.408068+00:00"},
             "seven_day": {"utilization": 7.0, "resets_at": "2026-11-18T01:00:00.408089+00:00"},
             "seven_day_opus": None, "limits": []}
        self.assertEqual(sei_plano.ler_dados(d), {
            "sessao_pct": 0.21, "sessao_reinicia": daqui(2026, 11, 11, 12, 50),
            "semana_pct": 0.07, "semana_reinicia": daqui(2026, 11, 18, 1, 0)})

    def test_sem_sessao_em_curso_e_horario_no_minuto_mais_proximo(self):
        d = {"five_hour": {"utilization": 0.0, "resets_at": None},
             "seven_day": {"utilization": 41.0, "resets_at": "2026-11-14T15:59:59.886301+00:00"}}
        self.assertEqual(sei_plano.ler_dados(d), {
            "sessao_pct": 0.0, "semana_pct": 0.41, "semana_reinicia": daqui(2026, 11, 14, 16, 0)})

    def test_plano_sem_limite_semanal(self):
        d = {"five_hour": {"utilization": 120.0, "resets_at": "2026-11-11T12:50:00+00:00"}, "seven_day": None}
        self.assertEqual(sei_plano.ler_dados(d), {"sessao_pct": 1.0, "sessao_reinicia": daqui(2026, 11, 11, 12, 50)})

    def test_resposta_que_nao_e_de_uso(self):
        for d in (None, [], {"type": "error", "error": {"type": "permission_error"}},
                  {"five_hour": None, "seven_day": None}):
            self.assertEqual(sei_plano.ler_dados(d), {})


if __name__ == "__main__":
    unittest.main()
