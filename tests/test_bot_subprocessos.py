import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sei_bot
import sei_unidades as U


class SubprocessosTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.N, "BASE", self.base)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_coleta_recebe_unidade_no_ambiente(self):
        with U.usar("GERCON"):
            env = sei_bot.N.env_unidade()
        self.assertEqual(env["SEI_UNIDADE"], "GERCON")
        self.assertEqual(sei_bot.N.env_unidade("GERAAM")["SEI_UNIDADE"], "GERAAM")

    def test_segundo_plano_passa_unidade(self):
        visto = {}
        proc = MagicMock(stdout=[], returncode=0)
        proc.wait.return_value = 0

        def popen(cmd, **k):
            visto["env"], visto["cwd"] = k["env"], k["cwd"]
            return proc
        feito = threading.Event()
        with patch.object(sei_bot.subprocess, "Popen", side_effect=popen), \
             patch.object(sei_bot.N, "KILL", {"ativo": False}), \
             patch.object(sei_bot.N, "em_thread", side_effect=lambda f, *a, _entregar_tarefa=False, **k: f(*a, **k)), \
             patch.object(sei_bot.threading, "Thread",
                          side_effect=lambda target, **k: MagicMock(start=lambda: target())):
            with U.usar("GERCON"):
                sei_bot.N.rodar_em_segundo_plano("teste", ["x"], lambda *a: feito.set())
        self.assertEqual(visto["env"]["SEI_UNIDADE"], "GERCON")
        self.assertEqual(visto["cwd"], self.base)

    def test_claude_roda_na_raiz_da_unidade(self):
        self.assertEqual(sei_bot.N.cwd_claude("GERCON"), U.raiz("GERCON"))

    def test_gerest_claude_continua_na_base(self):
        self.assertEqual(sei_bot.N.cwd_claude("GEREST"), self.base)
        with U.usar("GEREST"):
            self.assertEqual(sei_bot.N.cwd_claude(), self.base)

    def test_thread_herda_unidade(self):
        visto = {}
        pronto = threading.Event()

        def f():
            visto["u"] = U.ativa()
            pronto.set()
        with patch.object(sei_bot.N, "chat_atual", return_value=1), U.usar("GERCON"):
            sei_bot.N.em_thread(f)
        pronto.wait(5)
        self.assertEqual(visto["u"], "GERCON")

    def test_analise_ganha_campo_unidade(self):
        arq = self.base / "analise.json"
        arq.write_text(json.dumps({"classificacao": "Outros"}), encoding="utf-8")
        with patch.object(sei_bot.R, "avisar_pessoal_da_analise"), patch.object(sei_bot.RT, "registrar_profunda"), \
             U.usar("GERCON"):
            sei_bot.AN.carimbar_arquivo(arq, profunda=False)
        self.assertEqual(json.loads(arq.read_text(encoding="utf-8"))["unidade"], "GERCON")

    def test_estado_da_rotina_por_unidade(self):
        with U.usar("GERCON"):
            self.assertEqual(sei_bot.RT.arq_profundas().parent, U.raiz("GERCON") / "estado")
            self.assertEqual(sei_bot.RD.pasta_minutas(), U.raiz("GERCON") / "minutas")
        self.assertEqual(sei_bot.RT.arq_profundas().parent, self.base / "estado")


if __name__ == "__main__":
    unittest.main()
