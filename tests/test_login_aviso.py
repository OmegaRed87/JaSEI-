"""M-20261107-2: login automático registrado; aviso depois de 2 falhas; para com a credencial recusada."""
import json
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

import sei_bot
import sei_unidades


class LoginTests(unittest.TestCase):
    def setUp(self):
        sei_bot.SC.LOGIN.update(falhas=0, avisou=False, recusada=False)
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "envios").mkdir()
        self.eventos, self.avisos = [], []

    def tearDown(self):
        sei_bot.SC.LOGIN.update(falhas=0, avisou=False, recusada=False)
        self.tmp.cleanup()

    def tentar(self, res):
        (self.base / "envios" / "_preparar.json").write_text(json.dumps({"acao": "entrar", **res}), encoding="utf-8")
        with patch.object(sei_unidades, "BASE", self.base), patch.object(sei_bot.SC, "tem_credencial", return_value=True), \
                patch.object(sei_bot.subprocess, "run", return_value=CompletedProcess([], 0 if res["ok"] else 1, "", "")), \
                patch.object(sei_bot.N, "evento", side_effect=lambda t, **k: self.eventos.append((t, k))), \
                patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.avisos.append(t)):
            return sei_bot.SC.entrar_no_sei(avisar=False)

    def test_avisa_na_segunda_falha_e_uma_vez(self):
        self.tentar({"ok": False, "mensagem": "o login não terminou em 40 s"})
        self.assertEqual(self.avisos, [])
        self.tentar({"ok": False, "mensagem": "o login não terminou em 40 s"})
        self.tentar({"ok": False, "mensagem": "o login não terminou em 40 s"})
        self.assertEqual(len(self.avisos), 1)
        self.assertTrue(all(t == "login" for t, _ in self.eventos))
        self.assertTrue(self.tentar({"ok": True, "mensagem": "Entrei no SEI"}))
        self.assertIn("Entrei de novo", self.avisos[-1])

    def test_credencial_recusada_para_de_tentar(self):
        self.tentar({"ok": False, "mensagem": "o SEI recusou o login: Usuário ou senha inválida"})
        self.assertTrue(sei_bot.SC.LOGIN["recusada"])
        self.assertEqual(len(self.avisos), 1)
        n = len(self.eventos)
        self.assertFalse(self.tentar({"ok": True, "mensagem": "Entrei"}))     # nem chama o login
        self.assertIn("aguardando login manual", self.eventos[n][1]["motivo"])

    def test_resultado_de_outra_acao_nao_confirma_login(self):
        self.assertFalse(self.tentar({"acao": "iniciar", "ok": True, "mensagem": "Processo criado"}))
        self.assertFalse(self.eventos[-1][1]["ok"])

    def test_chrome_ocupado_tenta_de_novo(self):
        (self.base / "envios" / "_preparar.json").write_text(json.dumps({"acao": "entrar", "ok": True, "mensagem": "Entrei"}),
                                                            encoding="utf-8")
        rodadas = [CompletedProcess([], 6, "", ""), CompletedProcess([], 0, "", "")]
        with patch.object(sei_unidades, "BASE", self.base), patch.object(sei_bot.SC, "tem_credencial", return_value=True), \
                patch.object(sei_bot.subprocess, "run", side_effect=rodadas) as run, \
                patch.object(sei_bot.SC, "LOGIN_ESPERA_OCUPADO_S", 0), \
                patch.object(sei_bot.N, "evento", side_effect=lambda t, **k: self.eventos.append((t, k))), \
                patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.avisos.append(t)):
            self.assertTrue(sei_bot.SC.entrar_no_sei(avisar=False))
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
