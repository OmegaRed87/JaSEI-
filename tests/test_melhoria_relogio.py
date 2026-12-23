"""🧭 Avaliação dos agentes: uma por fim de semana, qualquer que seja a virada das contas (dono, 23/12/2026)."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import sei_bot  # noqa: F401
import jasei.rotinas as RT


def _dispara(agora, estado, ocupada=False):
    with patch.object(RT, "ROTINA", {}), \
         patch.object(RT.N.tarefa, "ocupada", return_value=ocupada), \
         patch.object(RT.R, "varredura_em_curso", return_value=False), \
         patch.object(RT, "noite_pendente", return_value=False), \
         patch.object(RT, "ler_melhoria", side_effect=lambda: estado), \
         patch.object(RT, "gravar_melhoria", side_effect=lambda d: estado.update(d)), \
         patch.object(RT.N, "em_thread") as th:
        RT.melhoria_relogio(agora)
    if not th.called:
        return None
    estado.setdefault("feitas", []).append(th.call_args[0][3])
    return th.call_args[0][2]


class MelhoriaRelogioTests(unittest.TestCase):
    def test_uma_por_semana_e_so_no_fim_de_semana(self):
        # estado real de 23/12: a semana W52 já consta como feita pelas viradas das contas
        estado = {"feitas": ["2026-W52", "2026-12-22T23:00:00"], "ultimo_reset": "2026-12-26T17:00:00"}
        agora, disparos = datetime(2026, 12, 23, 18), []
        while agora < datetime(2027, 1, 4):
            if _dispara(agora, estado):
                disparos.append(agora)
            agora += timedelta(minutes=30)
        self.assertEqual(disparos, [datetime(2026, 12, 26, 13, 30), datetime(2027, 1, 2, 13, 30)])

    def test_horario_do_sabado(self):
        self.assertIsNone(_dispara(datetime(2026, 12, 26, 13, 14), {}))
        self.assertEqual(_dispara(datetime(2026, 12, 26, 13, 15), {}), "2026-W52")
        self.assertIsNone(_dispara(datetime(2026, 12, 26, 23, 30), {}))

    def test_sabado_ocupado_fica_para_o_domingo(self):
        estado = {}
        self.assertIsNone(_dispara(datetime(2026, 12, 26, 14), estado, ocupada=True))
        self.assertEqual(_dispara(datetime(2026, 12, 27, 14), estado), "2026-W52")
        self.assertIsNone(_dispara(datetime(2026, 12, 27, 15), estado))


if __name__ == "__main__":
    unittest.main()
