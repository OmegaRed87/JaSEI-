"""2026-12-09 (dono): margem de 10 pontos para chamadas de dia e o Diário; pausa da conta em teto + 10."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jasei import nucleo as N
from jasei.ia import cotas, pausas

AGORA = datetime(2026, 12, 9, 14, 0)        # quarta de dia: degrau 48 %


def leitura(janela, semana):
    return {"janela": janela, "semana": semana, "valida": True,
            "janela_vira": AGORA + timedelta(hours=2), "semana_vira": datetime(2026, 12, 14, 4, 0)}


class MargemTests(unittest.TestCase):
    def test_dia_interativo_e_dom_tem_margem_lote_nao(self):
        self.assertEqual(cotas.margem("analise", True, False), 0.10)
        self.assertEqual(cotas.margem("dom", False, True), 0.10)
        self.assertEqual(cotas.margem("analise", False, False), 0.0)
        self.assertEqual(cotas.margem("analise", True, True), 0.0)
        base = cotas.tetos(leitura(0.1, 0.1), AGORA, noite=False, interativo=True)
        com = cotas.tetos(leitura(0.1, 0.1), AGORA, noite=False, interativo=True, margem=0.10)
        self.assertAlmostEqual(com["semana"], base["semana"] + 0.10)
        self.assertAlmostEqual(com["janela"], N.TETO_JANELA_DIA + 0.10)


class PausaTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.base / "estado").mkdir()
        self.enterContext(patch.object(N, "BASE", self.base))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(pausas.catalogo, "ler", return_value={"contas": {"conta3": {}, "conta1": {}}}))

    def test_pausa_so_quem_passou_avisa_uma_vez_e_admin_libera(self):
        degrau = cotas.tetos(leitura(0, 0), AGORA, noite=False, interativo=True)["semana"]
        leituras = {"conta3": leitura(0.30, degrau + 0.10), "conta1": leitura(0.30, degrau + 0.05)}
        novas = pausas.verificar(AGORA, leituras)
        self.assertEqual(set(novas), {"conta3"})
        self.assertTrue(pausas.pausada("conta3", AGORA))
        self.assertFalse(pausas.pausada("conta1", AGORA))
        self.enviar.assert_not_called()          # 12/12 (dono): a pausa vai só para o resumo de uso das IAs
        pausas.verificar(AGORA, leituras)
        self.enviar.assert_not_called()
        pausas.liberar("conta3")
        self.assertFalse(pausas.pausada("conta3", AGORA))

    def test_pausa_vence_na_virada(self):
        degrau = cotas.tetos(leitura(0, 0), AGORA, noite=False, interativo=True)["semana"]
        pausas.verificar(AGORA, {"conta3": leitura(0.30, degrau + 0.12)})
        self.assertFalse(pausas.pausada("conta3", datetime(2026, 12, 14, 4, 1)))

    def test_janela_acima_de_80_de_dia_pausa(self):
        pausas.verificar(AGORA, {"conta1": leitura(0.81, 0.10)})
        self.assertTrue(pausas.pausada("conta1", AGORA))


class FimDaPausaTests(PausaTests):
    def test_pausa_acaba_quando_o_degrau_da_noite_sobe(self):
        degrau = cotas.tetos(leitura(0, 0), AGORA, noite=False, interativo=True)["semana"]
        l = leitura(0.30, degrau + 0.12)
        pausas.verificar(AGORA, {"conta3": l})
        self.assertTrue(pausas.pausada("conta3", AGORA, l))
        noite = datetime(2026, 12, 9, 23, 0)     # degrau da noite: 64 %
        l_noite = {**l, "janela_vira": noite + timedelta(hours=2)}
        self.assertIsNone(pausas.pausada("conta3", noite, l_noite))
        self.assertIsNone(pausas.pausada("conta3", noite))


if __name__ == "__main__":
    unittest.main()
