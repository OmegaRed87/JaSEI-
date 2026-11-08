"""M-20261107-1: a varredura não troca a análise profunda do dia pela análise antiga de outra coleta."""
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa as C
import sei_unidades as U


class ExtrasTests(unittest.TestCase):
    def test_profunda_do_dia_nao_e_sobrescrita(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)):
            antiga = Path(tmp) / "caixa" / "2026-11-01" / "26_18_000000001-0"
            hoje = Path(tmp) / "caixa" / "2026-11-02" / "26_18_000000001-0"
            antiga.mkdir(parents=True)
            hoje.mkdir(parents=True)
            (antiga / "analise.json").write_text(json.dumps({"profundidade": "triagem"}))
            velho = time.time() - 3600
            os.utime(antiga / "analise.json", (velho, velho))
            (hoje / "analise.json").write_text(json.dumps({"profundidade": "minuciosa"}))
            C.copiar_extras(antiga, hoje)
            self.assertEqual(json.loads((hoje / "analise.json").read_text())["profundidade"], "minuciosa")

    def test_pasta_nova_recebe_a_analise_anterior(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)):
            antiga = Path(tmp) / "caixa" / "2026-11-01" / "26_18_000000001-0"
            hoje = Path(tmp) / "caixa" / "2026-11-02" / "26_18_000000001-0"
            antiga.mkdir(parents=True)
            (antiga / "analise.json").write_text(json.dumps({"profundidade": "completa"}))
            C.copiar_extras(antiga, hoje)
            self.assertEqual(json.loads((hoje / "analise.json").read_text())["profundidade"], "completa")


if __name__ == "__main__":
    unittest.main()
