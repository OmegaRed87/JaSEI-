"""2026-12-01.5: pedido do administrador pelo Telegram ignora as travas do plano (teto, pausa semanal, manhã);
o limite real e a regra temporária da conta continuam valendo. Rotinas seguem com as travas."""
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

N, Q, RO, FP = sei_bot.N, sei_bot.Q, sei_bot.RO, sei_bot.FP


class PedidoAdminSemTravas(unittest.TestCase):
    def setUp(self):
        N.ATUAL.pedido_admin = False
        self.addCleanup(setattr, N.ATUAL, "pedido_admin", False)
        for p in (patch.object(Q.CC, "arq", return_value=Path("/nao/existe.json")),
                  patch.object(Q, "pausa_semanal", return_value="o limite semanal pausou as análises"),
                  patch.object(Q, "ler_cota", return_value={}),
                  patch.object(Q, "_limite_lido", return_value=(None, None)),
                  patch.dict(Q.PLANO, {"dados": {}}, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_rotina_continua_com_a_trava(self):
        self.assertFalse(Q.cota_permite()[0])

    def test_pedido_do_admin_passa(self):
        N.ATUAL.pedido_admin = True
        self.assertEqual(Q.cota_permite(), (True, ""))

    def test_limite_real_continua_valendo_para_o_admin(self):
        N.ATUAL.pedido_admin = True
        with patch.dict(Q.PLANO, {"dados": {"sessao_pct": 1.0, "sessao_reinicia": "2999-01-01T10:00:00"}}):
            self.assertFalse(Q.cota_permite()[0])

    def test_em_thread_leva_a_marca(self):
        N.ATUAL.pedido_admin = True
        visto = []
        pronto = threading.Event()
        N.em_thread(lambda: (visto.append(N.pedido_do_admin()), pronto.set()))
        pronto.wait(5)
        self.assertEqual(visto, [True])

    def test_atendimento_marca_so_o_admin_e_limpa_depois(self):
        vistos = []
        with patch.object(RO, "tratar", side_effect=lambda m: vistos.append(N.pedido_do_admin())):
            RO.atender_update({"message": {"chat": {"id": N.CHAT_ID}, "text": "oi"}})
            RO.atender_update({"message": {"chat": {"id": 123456}, "text": "oi"}})
        self.assertEqual(vistos, [True, False])
        self.assertFalse(N.pedido_do_admin())


if __name__ == "__main__":
    unittest.main()
