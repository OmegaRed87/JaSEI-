"""A cota é da organização e do plano, não do e-mail.

Em 10/11/2026 o mesmo e-mail passou de Pro para Team. O robô só trocava a cota quando o e-mail mudava: seguiu com as
medidas do plano antigo e mostrava "49 % da semana, teto de 20 % atingido" de um limite que já não existia.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

PRO = {"email": "a@x.com", "org": "Pessoal", "plano": "pro"}
TEAM = {"email": "a@x.com", "org": "Claude Teams", "plano": "team"}
MEDIDAS = {"obs_semana": [181.6], "leituras_semana": [{"pct": 0.41}], "semanal": "ativo"}


class TrocaDePlanoTests(unittest.TestCase):
    def conferir(self, antes, nova, guardadas=None):
        """Roda conferir_conta numa pasta temporária. Devolve (trocou, cota em uso, cotas guardadas {arquivo: cota})."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "conta.json").write_text(json.dumps(antes), encoding="utf-8")
            (d / "cota.json").write_text(json.dumps(MEDIDAS), encoding="utf-8")
            (d / "cotas").mkdir()
            for nome, c in (guardadas or {}).items():
                (d / "cotas" / nome).write_text(json.dumps(c), encoding="utf-8")
            with patch.multiple(sei_bot.Q, ARQ_CONTA=d / "conta.json", ARQ_COTA=d / "cota.json", PASTA_COTAS=d / "cotas",
                                ARQ_CLAUDE=d / "claude.json", conta_logada=lambda: dict(nova),
                                ler_plano_auto=lambda **k: None), \
                    patch.multiple(sei_bot.N, enviar=lambda *a, **k: None, evento=lambda *a, **k: None), \
                    patch.dict(sei_bot.Q.PLANO):
                trocou = sei_bot.Q.conferir_conta()
            return (trocou, json.loads((d / "cota.json").read_text(encoding="utf-8")),
                    {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (d / "cotas").iterdir()})

    def test_mesmo_email_plano_novo_comeca_do_zero(self):
        trocou, cota, guardadas = self.conferir(PRO, TEAM)
        self.assertTrue(trocou)
        self.assertEqual(cota, {})                                   # nada medido no Pro vale para o Team
        self.assertEqual(list(guardadas.values()), [MEDIDAS])        # as medidas do Pro ficam guardadas

    def test_volta_ao_plano_anterior_recupera_as_medidas(self):
        _, _, guardadas = self.conferir(PRO, TEAM)
        trocou, cota, _ = self.conferir(TEAM, PRO, guardadas)
        self.assertTrue(trocou)
        self.assertEqual(cota, MEDIDAS)

    def test_mesma_conta_nao_troca(self):
        trocou, cota, guardadas = self.conferir(PRO, PRO)
        self.assertFalse(trocou)
        self.assertEqual((cota, guardadas), (MEDIDAS, {}))

    def test_resposta_sem_plano_ou_organizacao_nao_conta_como_troca(self):
        trocou, cota, _ = self.conferir(PRO, {"email": "a@x.com", "org": "", "plano": ""})
        self.assertFalse(trocou)
        self.assertEqual(cota, MEDIDAS)

    def test_cota_guardada_so_pelo_email_nao_e_herdada(self):
        """2026-11-18.2: o arquivo antigo (só e-mail no nome) era de outro plano; em 16/11 a conta Team herdou a janela
        medida no Pro de outubro."""
        outra = {"email": "b@y.org", "org": "Lab", "plano": "team"}
        trocou, cota, _ = self.conferir(PRO, outra, {"b@y.org.json": {"obs_janela": [9.9]}})
        self.assertTrue(trocou)
        self.assertEqual(cota, {})


class SemanaTests(unittest.TestCase):
    def test_team_tem_limite_semanal(self):
        """Conta Team nova não pausa o Claude na primeira leitura da semana: o controle já vale."""
        with patch.object(sei_bot.N, "LIMITE_SEMANAL", None):
            self.assertTrue(sei_bot.Q.limite_semanal())
            self.assertTrue(sei_bot.Q.controle_semanal({}))

    def test_semana_medida_pela_subida_e_nao_pelo_total(self):
        """Leituras reais de 16–17/11: a conta chegou com 60 % de uso de outros; o total dava 10,4, a subida dá ~67."""
        c = {"reset_semanal": "dom 20:00", "leituras_semana": [
            {"em": "2026-11-16T18:33:00", "pct": 0.60, "uso_robo": 1.31},
            {"em": "2026-11-17T08:30:00", "pct": 0.63, "uso_robo": 4.58},
            {"em": "2026-11-17T10:44:00", "pct": 0.65, "uso_robo": 4.67},
            {"em": "2026-11-17T17:13:00", "pct": 0.70, "uso_robo": 5.56},
            {"em": "2026-11-17T20:27:00", "pct": 0.75, "uso_robo": 7.73},
            {"em": "2026-11-17T21:24:00", "pct": 0.78, "uso_robo": 7.73}]}
        from datetime import datetime
        tam, fonte = sei_bot.Q.tamanho_semana(c, datetime(2026, 11, 18, 10, 0))
        self.assertEqual(fonte, "medido")
        self.assertAlmostEqual(tam, (4.67 - 1.31) / 0.05, places=3)


if __name__ == "__main__":
    unittest.main()
