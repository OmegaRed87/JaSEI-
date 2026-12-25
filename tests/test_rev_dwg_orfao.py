"""Revisão do sei_dwg: o dwgread não fica órfão quando o tempo estoura, e a morte por sinal (falta de memória) não
vira erro definitivo."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_dwg

MARCA = "sleep 2077"                         # número improvável: só os processos deste teste


def vivos():
    r = subprocess.run(["pgrep", "-x", "-f", MARCA], capture_output=True, text=True)   # -x: só o sleep, não quem cita o texto
    return [int(p) for p in r.stdout.split()]


class DwgOrfaoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "bin").mkdir()
        falso = d / "bin" / "dwgread"
        falso.write_text(f"#!/bin/sh\nexec {MARCA}\n")
        falso.chmod(0o755)
        (d / "cache").mkdir()
        (d / "docs").mkdir()
        (d / "f.dwg").write_bytes(b"AC1032" + b"x" * 100)
        self.d = d
        self.remendos = [patch.dict(os.environ, {"PATH": f"{d / 'bin'}:{os.environ['PATH']}"}),
                         patch.object(sei_dwg, "CACHE", d / "cache")]
        for r in self.remendos:
            r.start()

    def tearDown(self):
        for pid in vivos():
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        for r in self.remendos:
            r.stop()
        self.tmp.cleanup()

    def test_leitor_limita_o_proprio_tempo(self):
        chamadas = []

        def falso_run(cmd, **k):
            chamadas.append(cmd)
            raise subprocess.TimeoutExpired(cmd, 1)
        with patch.object(sei_dwg.subprocess, "run", falso_run), self.assertRaises(RuntimeError):
            sei_dwg.do_json(self.d / "f.dwg")
        # --foreground: o timeout fica no grupo do leitor, e o killpg de processar() alcança o dwgread
        self.assertEqual(chamadas[0][:7], ["timeout", "--foreground", "-k", "10", str(sei_dwg.TIMEOUT_DWGREAD), "nice", "-n"])

    def ler_com_erro(self, erro):
        """Quantas vezes o leitor roda em duas leituras seguidas que falham com este erro."""
        doc, arquivo = {"id": "9", "ordem": 1}, self.d / "f.dwg"
        falso = self.d / "leitor"
        falso.write_text(f"#!/bin/sh\necho x >> {self.d / 'vezes'}\necho 'erro: {erro}' >&2\nexit 1\n")
        falso.chmod(0o755)
        with patch.object(sei_dwg.sys, "executable", str(falso)):
            for _ in range(2):
                self.assertIn(erro, sei_dwg.processar(doc, str(arquivo), self.d / "docs", 700)["erro"])
        return len((self.d / "vezes").read_text().split())

    def test_desenho_com_defeito_nao_e_relido_a_cada_tentativa(self):
        defeito = "JSON do DWG com objeto grande demais ou malformado"
        self.assertEqual(1, self.ler_com_erro(defeito))
        falha = self.d / "cache" / "9" / "falha.txt"
        velha = time.time() - sei_dwg.REPETIR_FALHA - 60
        os.utime(falha, (velha, velha))
        self.assertEqual(2, self.ler_com_erro(defeito))         # um dia depois, mais uma vez
        (self.d / "f.dwg").write_bytes(b"AC1032" + b"y" * 200)
        self.assertEqual(3, self.ler_com_erro(defeito))         # arquivo trocado, mais uma vez

    def test_falha_passageira_e_tentada_de_novo(self):
        self.assertEqual(2, self.ler_com_erro("No space left on device"))

    def test_tempo_estourado_nao_deixa_dwgread_orfao(self):
        with patch.object(sei_dwg, "max", lambda *a: 3, create=True):     # sem o piso de 60 s, para o teste ser curto
            r = sei_dwg.processar({"id": "999", "ordem": 1, "nome": "x.dwg"}, str(self.d / "f.dwg"), self.d / "docs", 3)
        self.assertIn("erro", r)
        time.sleep(1)
        self.assertEqual(vivos(), [])


if __name__ == "__main__":
    unittest.main()
