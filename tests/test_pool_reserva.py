"""2026-12-08.10 (dono): troca manual feita por outro processo não deixa a chamada antiga bloquear a conta nova,
e de dia o pool (Gemini/Codex) segue quando todas as contas passaram só do ritmo da semana."""
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.analise as AN
import jasei.contas_claude as CC
import jasei.cota_claude as Q


def av(pid, pode=False, ritmo=False, folga=-0.01):
    return {"pid": pid, "pode": pode, "ritmo": ritmo, "folga": folga, "reta": False, "virada": None}


class ReservaDoPool(unittest.TestCase):
    def test_dia_so_gemini_codex_no_ritmo_maior_folga_primeiro(self):
        avs = [av("conta1", ritmo=True, folga=0.0), av("agy", ritmo=True, folga=-0.04),
               av("codex2", ritmo=True, folga=-0.05), av("agy2", ritmo=True, folga=0.0), av("codex")]
        self.assertEqual(["agy2", "agy", "codex2"], [a["pid"] for a in CC.reserva_do_pool(avs, noite=False)])

    def test_noite_vale_o_degrau(self):
        self.assertEqual([], CC.reserva_do_pool([av("agy2", ritmo=True)], noite=True))

    def test_escolher_motor_usa_reserva_sem_claude_livre(self):
        gemini = [av("agy", ritmo=True, folga=-0.04), av("agy2", ritmo=True, folga=0.0)]
        with (patch.object(AN, "_avaliar_gemini_rodizio", return_value=(None, False, gemini)),
              patch.object(CC, "ler", return_value={"perfis": [{"id": "conta1"}], "auto": True}),
              patch.object(CC, "restricao", return_value=""),
              patch.object(CC, "avaliar", return_value=av("conta1"))):
            self.assertEqual("agy2", AN.escolher_motor(False, True, "rodizio", "agy"))
        with (patch.object(AN, "_avaliar_gemini_rodizio", return_value=(None, False, gemini)),
              patch.object(CC, "ler", return_value={"perfis": [{"id": "conta1"}], "auto": True}),
              patch.object(CC, "restricao", return_value=""),
              patch.object(CC, "avaliar", return_value=av("conta1", pode=True, folga=0.2))):
            self.assertEqual("claude", AN.escolher_motor(False, True, "rodizio", "agy"))   # Claude livre: fica nele


class ProcessoQueEstourouClaude(unittest.TestCase):
    def test_vai_para_gemini_mesmo_com_claude_livre(self):
        gemini = [av("agy", pode=True, folga=0.1)]
        with (patch.object(AN, "_avaliar_gemini_rodizio", return_value=(None, False, gemini)),
              patch.object(CC, "ler", return_value={"perfis": [{"id": "conta3"}], "auto": True}),
              patch.object(CC, "restricao", return_value=""),
              patch.object(CC, "avaliar", return_value=av("conta3", pode=True, folga=0.5)),
              patch.object(AN, "estourou_claude", return_value=True)):
            self.assertEqual("agy", AN.escolher_motor(True, True, "rodizio", "agy", numero="26.18.000003840-3"))


class TrocaDeOutroProcesso(unittest.TestCase):
    def test_ultima_troca_le_o_arquivo(self):
        with patch.object(CC, "trocou_em", 10.0), patch.object(CC, "ler", return_value={"trocou_em": 500.0}):
            self.assertEqual(500.0, CC.ultima_troca())

    def test_chamada_anterior_a_troca_nao_bloqueia_a_conta_nova(self):
        with (patch.object(CC, "trocou_em", 0.0), patch.object(CC, "ler", return_value={"trocou_em": 500.0}), patch.object(CC, "ativo", return_value="conta1"),
              patch.object(Q, "registrar_consumo") as consumo, patch.object(Q, "gravar_cota") as gravar):
            Q.registrar_uso_claude(400.0, "limit reached, resets 5pm", True, 4.5, "minuciosa")
        consumo.assert_not_called()
        gravar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
