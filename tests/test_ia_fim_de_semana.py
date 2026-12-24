"""Tetos da janela, rampa semanal e reta final do piloto."""
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from jasei.ia import cotas


VIRA = datetime(2026, 12, 14, 4)
RETA = VIRA - timedelta(hours=10)


def tetos(agora, *, conta="conta1", vira=VIRA, janela_vira=None, interativo=False, **opcoes):
    leitura = {"conta": conta, "semana_vira": vira, "janela_vira": janela_vira}
    return cotas.tetos(leitura, agora, noite=cotas.noite(agora), interativo=interativo, **opcoes)


class TetosTest(unittest.TestCase):
    def test_janela_humana_em_qualquer_hora(self):
        for hora in (5, 12, 23):
            agora = datetime(2026, 12, 10, hora)
            self.assertEqual(tetos(agora, interativo=True)["janela"], 0.99)

    def test_janela_automatica_diurna_ignora_configuracao_e_margem(self):
        agora = datetime(2026, 12, 10, 12)
        self.assertEqual(tetos(agora, lote_dia=0.97, margem=0.10)["janela"], 0.40)

    def test_janela_automatica_noturna_ate_as_oito(self):
        agora = datetime(2026, 12, 10, 4)
        self.assertEqual(tetos(agora, janela_vira=agora.replace(hour=8))["janela"], 0.90)

    def test_janela_automatica_noturna_que_atravessa_as_oito(self):
        agora = datetime(2026, 12, 10, 4)
        fim = agora.replace(hour=8, minute=1)
        for conta in ("conta2", "agy", "codex"):
            self.assertEqual(tetos(agora, conta=conta, janela_vira=fim)["janela"], 0.40)
        self.assertEqual(tetos(agora)["janela"], 0.40)  # janela nova abriria até as 09:00

    def test_uso_maximo_so_no_claude_e_vence_sozinho(self):
        dia = datetime(2026, 12, 24, 12)
        vira = datetime(2026, 12, 26, 17)
        with patch.object(cotas.N, "USO_MAXIMO_CLAUDE", ("2026-12-23T18:00", "2026-12-25T05:00")):
            for conta in ("conta1", "conta2"):
                self.assertEqual(tetos(dia, conta=conta, vira=vira), {"janela": 0.99, "semana": 0.99, "reta": True})
            self.assertEqual(tetos(dia, conta="codex2", vira=vira)["janela"], 0.40)
            depois = tetos(datetime(2026, 12, 25, 5), conta="conta2", vira=vira)
            self.assertLessEqual(depois["semana"], 0.65)
            self.assertFalse(depois["reta"])
        with patch.object(cotas.N, "USO_MAXIMO_CLAUDE", None):
            self.assertEqual(tetos(dia, vira=vira)["janela"], 0.40)

    def test_folga_temporaria_de_uma_conta(self):
        vira, dia = datetime(2026, 12, 28, 4), datetime(2026, 12, 24, 12)
        with (patch.object(cotas.N, "USO_MAXIMO_CLAUDE", ("2026-12-23T18:00", "2026-12-25T05:00")),
              patch.object(cotas.N, "TETO_JANELA_CONTA", {"conta3": (0.90, "2026-12-24T10:00", "2026-12-24T20:00")})):
            for interativo in (False, True):
                self.assertEqual(tetos(dia, conta="conta3", vira=vira, interativo=interativo)["janela"], 0.90)
                self.assertEqual(tetos(dia, conta="conta4", vira=vira, interativo=interativo)["janela"], 0.99)
                for hora in (9, 20):
                    fora = tetos(dia.replace(hour=hora), conta="conta3", vira=vira, interativo=interativo)
                    self.assertEqual(fora["janela"], 0.99)

    def test_rampa_semanal(self):
        inicio = VIRA - timedelta(days=7)
        self.assertEqual(tetos(inicio)["semana"], 0.15)
        self.assertAlmostEqual(tetos(inicio + (RETA - inicio) / 2)["semana"], 0.50)
        self.assertAlmostEqual(tetos(RETA - timedelta(seconds=1))["semana"], 0.85, places=5)

    def test_conta_compartilhada_e_limite_humano(self):
        agora = RETA - timedelta(hours=1)
        self.assertEqual(tetos(agora, conta="conta2")["semana"], 0.65)
        self.assertEqual(tetos(agora, conta="conta2", interativo=True)["semana"], 0.99)
        self.assertEqual(tetos(agora, conta="conta2", vira=None)["semana"], 0.50)
        self.assertEqual(tetos(agora, conta="conta1", vira=None)["semana"], 0.50)
        with patch.dict(cotas.N.TETO_SEMANA_AUTO_CONTA, conta2=0.40):
            self.assertEqual(tetos(agora, conta="conta2", vira=None)["semana"], 0.40)

    def test_virada_passada_projeta_a_proxima_e_aplica_a_rampa(self):
        agora = VIRA + timedelta(hours=3)
        limite = tetos(agora, conta="conta2", vira=VIRA - timedelta(days=14))
        self.assertEqual(limite, tetos(agora, conta="conta2", vira=VIRA + timedelta(days=7)))
        self.assertAlmostEqual(limite["semana"], 0.15 + 0.70 * 3 / 158)
        self.assertFalse(limite["reta"])

    def test_reta_final_tira_limite_da_conta_e_muda_teto_da_janela(self):
        casos = (
            (RETA, 0.70),
            (VIRA - timedelta(hours=5, seconds=1), 0.90),
            (VIRA - timedelta(hours=5), 0.99),
        )
        for agora, janela in casos:
            with self.subTest(agora=agora):
                self.assertEqual(tetos(agora, conta="conta2"), {"janela": janela, "semana": 0.99, "reta": True})
        self.assertFalse(tetos(VIRA)["reta"])
        vira_diurna = datetime(2026, 12, 11, 17)
        self.assertEqual(tetos(vira_diurna - timedelta(hours=5), vira=vira_diurna)["janela"], 0.99)
