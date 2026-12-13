"""20/11/2026: o uso do plano vem do rate_limit_event do Claude Code, não do claude.ai no Chrome do SEI."""
import json
import unittest
from unittest.mock import MagicMock, patch

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.cota_claude as Q

EVENTO = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {
    "five_hour": {"utilization": 0.05, "resetsAt": 1795215000, "status": "allowed"},
    "seven_day": {"utilization": 0.54, "resetsAt": 1795417200, "status": "allowed"}}}}


class UsoPeloClaudeCodeTests(unittest.TestCase):
    def test_evento_vira_leitura(self):
        d = Q.uso_do_evento(EVENTO)
        self.assertEqual((0.05, 0.54), (d["sessao_pct"], d["semana_pct"]))
        self.assertTrue(d["ok"] and d["sessao_reinicia"] and d["semana_reinicia"])

    def test_evento_sem_janelas_nao_serve(self):
        self.assertIsNone(Q.uso_do_evento({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed"}}))

    def test_le_do_stream_json_sem_chrome(self):
        saida = "\n".join([json.dumps({"type": "system"}), json.dumps(EVENTO), json.dumps({"type": "result"})])
        with patch.object(Q.subprocess, "run", return_value=MagicMock(stdout=saida, returncode=0)) as run:
            d = Q.ler_uso_pelo_claude_code(env={}, conta="conta1")
        self.assertEqual(0.54, d["semana_pct"])
        self.assertNotIn("sei_plano.py", " ".join(map(str, run.call_args.args[0])))

    def test_sem_evento_e_falha(self):
        with patch.object(Q.subprocess, "run", return_value=MagicMock(stdout="{}", returncode=1)):
            self.assertFalse(Q.ler_uso_pelo_claude_code(env={}, conta="conta1")["ok"])


if __name__ == "__main__":
    unittest.main()
