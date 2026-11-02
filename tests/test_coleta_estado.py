import json
import sys
import tempfile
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

import sei_caixa


class ColetaEstadoTests(unittest.TestCase):
    def test_marcar_estado_preserves_previous_file_if_replace_fails(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            estado = base / "estado"
            estado.mkdir()
            path = estado / "25_18_000003980_3.json"
            path.write_text(json.dumps({"numero": "old", "chaves": []}), encoding="utf-8")
            with patch.object(sei_caixa, "BASE", base), patch.object(sei_caixa.os, "replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    sei_caixa.marcar_estado("25.18.000003980-3", em_caixa=True)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["numero"], "old")


if __name__ == "__main__":
    unittest.main()
