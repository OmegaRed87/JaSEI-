"""2026-12-09 (dono): trabalho automático no fim de semana para a conta que vira em seguida."""
from datetime import datetime
import unittest
from unittest.mock import patch

from jasei import nucleo as N, cota_claude as Q
from jasei.ia import cotas

VIRA = datetime(2026, 12, 14, 4, 0)       # segunda 04h (conta3); reta final começa domingo 18h


def teto(agora, *, interativo=False, noite=False):
    with patch.object(Q, "noite_com_rotina", side_effect=lambda d: d.weekday() in (6, 0, 1, 2, 3)):
        return cotas.tetos({"semana_vira": VIRA}, agora, noite=noite, interativo=interativo)["semana"]


class FimDeSemanaTests(unittest.TestCase):
    def test_sobe_de_80_a_90_entre_sexta_e_domingo(self):
        self.assertEqual(teto(datetime(2026, 12, 11, 6, 0)), N.TETO_ULTIMA_NOITE)
        self.assertAlmostEqual(teto(datetime(2026, 12, 12, 6, 0)), 0.85)
        self.assertAlmostEqual(teto(datetime(2026, 12, 13, 6, 0)), N.TETO_RETA)
        self.assertAlmostEqual(teto(datetime(2026, 12, 13, 12, 0)), N.TETO_RETA)

    def test_pedido_de_servidor_e_noite_de_quinta_seguem_o_degrau(self):
        self.assertEqual(teto(datetime(2026, 12, 12, 6, 0), interativo=True), N.TETO_ULTIMA_NOITE)
        self.assertEqual(teto(datetime(2026, 12, 10, 23, 0), noite=True), N.TETO_ULTIMA_NOITE)

    def test_conta_que_vira_no_meio_da_semana_nao_muda(self):
        with patch.object(Q, "noite_com_rotina", side_effect=lambda d: d.weekday() in (6, 0, 1, 2, 3)):
            vira = datetime(2026, 12, 16, 4, 0)    # quarta
            agora = datetime(2026, 12, 12, 10, 0)
            leitura = {"semana_vira": vira}
            self.assertEqual(cotas.tetos(leitura, agora, noite=False, interativo=False)["semana"],
                             Q.teto_ate_virada(agora, vira))


if __name__ == "__main__":
    unittest.main()
