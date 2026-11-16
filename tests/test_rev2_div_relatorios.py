"""Revisão 2: relatório diário por unidade e unidade lida na hora (não no import)."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_relatorio as S
import sei_relatorio_diario as D
import sei_unidades as U


def gravar_logs(base):
    proc, varr = [], []

    def sweep(ini, nums, minutos, unidade=None):
        extra = {"unidade": unidade} if unidade else {}
        for i, n in enumerate(nums, 1):
            proc.append({"varredura": ini.isoformat(timespec="seconds"), "n": i, "de": len(nums), "processo": n,
                         "modo": "aberto", **extra})
        varr.append({"fim": (ini + timedelta(minutes=minutos)).isoformat(timespec="seconds"), "total_min": minutos,
                     "completa": True, "dia": ini.date().isoformat(), **extra})
    gerest = [f"26.18.{i:09d}-0" for i in range(400)]
    gercon = [f"26.25.{i:09d}-0" for i in range(80)]
    for dia in (12, 13):
        sweep(datetime(2026, 11, dia, 0, 0), gerest, 120)                     # histórico antigo: sem "unidade"
        sweep(datetime(2026, 11, dia, 2, 30), gercon, 30, "GERCON")
    (base / "logs").mkdir(parents=True)
    (base / "logs/processos.jsonl").write_text("\n".join(map(json.dumps, proc)) + "\n")
    (base / "logs/varreduras.jsonl").write_text("\n".join(map(json.dumps, varr)) + "\n")


class VarredurasPorUnidadeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.p = patch.object(D, "BASE", self.base)
        self.p.start()
        gravar_logs(self.base)

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_gerest_so_ve_as_suas_e_as_antigas_sem_unidade(self):
        with U.usar("GEREST"):
            vs = D.varreduras()
            ini, fim = D.janela(agora=datetime(2026, 11, 13, 6, 0))
        self.assertEqual([v["inicio"].hour for v in vs], [0, 0])
        self.assertEqual(len(fim["processos"] - ini["processos"]), 0)
        self.assertEqual(len(ini["processos"] - fim["processos"]), 0)

    def test_gercon_so_ve_as_da_gercon(self):
        with U.usar("GERCON"):
            vs = D.varreduras()
        self.assertEqual([(v["inicio"].hour, len(v["processos"])) for v in vs], [(2, 80), (2, 80)])


class UnidadeNaHoraTests(unittest.TestCase):
    def test_unidade_e_re_remessa_seguem_a_unidade_ativa(self):
        with U.usar("GERCON"):
            self.assertIn("GERCON", D.UNIDADE)
            self.assertIn("GERCON", S.UNIDADE)
            self.assertIn("GERCON", S.RE_REMESSA.pattern)
            self.assertIn("GERCON", S.re_remessa().pattern)
        with U.usar("GEREST"):
            self.assertIn("GEREST", D.UNIDADE)
            self.assertIn("GEREST", S.re_remessa().pattern)


if __name__ == "__main__":
    unittest.main()
