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

try:
    import playwright.async_api  # noqa: F401  (o real, quando instalado)
except ImportError:              # sem playwright: stub mínimo para importar o sei_caixa
    playwright = types.ModuleType("playwright")
    playwright_async = types.ModuleType("playwright.async_api")
    playwright_async.async_playwright = object()
    playwright_async.TimeoutError = TimeoutError
    playwright.async_api = playwright_async
    sys.modules["playwright"] = playwright
    sys.modules["playwright.async_api"] = playwright_async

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


    def test_conferencia_de_calculos_acompanha_a_analise(self):
        """2026-11-13: sem isso, a aprofundada do dia seguinte saía sem as contas refeitas (26.18.000001902-6)."""
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)):
            antiga = Path(tmp) / "caixa" / "2026-11-01" / "26_18_000000001-0"
            hoje = Path(tmp) / "caixa" / "2026-11-02" / "26_18_000000001-0"
            antiga.mkdir(parents=True)
            for nome in ("analise.json", "calculos_entrada.json", "conferencia_calculos.json", "conferencia_calculos.xlsx"):
                (antiga / nome).write_text("{}")
            C.copiar_extras(antiga, hoje)
            for nome in ("calculos_entrada.json", "conferencia_calculos.json", "conferencia_calculos.xlsx"):
                self.assertTrue((hoje / nome).exists(), nome)


if __name__ == "__main__":
    unittest.main()
