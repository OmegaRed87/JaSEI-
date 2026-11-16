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

    def test_cota_guardada_so_pelo_email_ainda_e_achada(self):
        """Arquivos guardados antes desta mudança têm só o e-mail no nome."""
        outra = {"email": "b@y.org", "org": "Lab", "plano": "team"}
        trocou, cota, _ = self.conferir(PRO, outra, {"b@y.org.json": {"obs_janela": [9.9]}})
        self.assertTrue(trocou)
        self.assertEqual(cota, {"obs_janela": [9.9]})


if __name__ == "__main__":
    unittest.main()
