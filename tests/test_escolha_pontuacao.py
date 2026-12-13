"""2026-12-08.12 (dono): a escolha da conta pesa uso e virada da semana e da janela de 5 h."""
import unittest
from datetime import datetime, timedelta

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.contas_claude as CC
from jasei.ia import seletor

AGORA = datetime(2026, 12, 8, 17, 0)


def av(pid, usado, h_sem, janela=None, h_jan=None, teto=0.7, folga=0.1):
    return {"pid": pid, "usado": usado, "virada": AGORA + timedelta(hours=h_sem), "janela": janela,
            "janela_fim": AGORA + timedelta(hours=h_jan) if h_jan else None, "teto_janela": teto,
            "agora": AGORA, "reta": False, "folga": folga}


def ordem(*avs):
    def chave(a):
        leitura = {"janela": a["janela"], "janela_vira": a["janela_fim"],
                   "semana": a["usado"], "semana_vira": a["virada"]}
        return seletor._chave(leitura, AGORA, {"reta": a["reta"], "janela": a["teto_janela"]},
                             {"janela": a["folga"], "semana": a["folga"]}, a["usado"])

    return [a["pid"] for a in sorted(avs, key=chave)]


class Escolha(unittest.TestCase):
    def test_semana_que_vira_antes_vem_primeiro(self):
        self.assertEqual(["conta3", "conta1"], ordem(av("conta1", 0.07, 52), av("conta3", 0.85, 8)))

    def test_janela_aberta_com_sobra_vem_antes_de_abrir_janela_nova(self):
        self.assertEqual(["conta2", "conta1"], ordem(av("conta1", 0.3, 24), av("conta2", 0.3, 96, janela=0.2, h_jan=3)))

    def test_janela_no_teto_nao_conta_como_prazo(self):
        self.assertEqual(["conta1", "conta2"], ordem(av("conta1", 0.3, 24), av("conta2", 0.3, 96, janela=0.7, h_jan=1)))

    def test_semana_que_vira_antes_da_janela_vence(self):
        self.assertEqual(["conta1", "conta2"], ordem(av("conta1", 0.3, 2), av("conta2", 0.3, 96, janela=0.2, h_jan=4)))

    def test_semana_esgotada_nao_tem_prazo(self):
        self.assertEqual(datetime.max, CC.prazo_de_perda(av("codex", 1.0, 5)))


if __name__ == "__main__":
    unittest.main()
