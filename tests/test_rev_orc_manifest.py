"""manifest.json das tabelas: gravado por inteiro (temporário + troca) e, se ilegível, tratado como vazio (só causa
novo download/indexação) em vez de derrubar a atualização da noite."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import sei_tabelas as T


class TestManifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name)
        for nome, v in (("DL", self.d), ("INDICE", self.d / "indice"), ("ANALITICO", self.d / "analitico"),
                        ("BIBLIOTECA", self.d / "bib"), ("FONTES", {})):
            pt = mock.patch.object(T, nome, v)
            pt.start()
            self.addCleanup(pt.stop)
        (self.d / "manifest.json").write_text('{"sinapi": {"mes": "2026-10", "arqu', encoding="utf-8")

    def test_atualizar_com_manifest_cortado(self):
        out = io.StringIO()
        with redirect_stdout(out):
            r = T.atualizar(so=[])
        self.assertEqual(r["novidades"], [])
        self.assertIn("manifest", out.getvalue())

    def test_pendentes_com_manifest_cortado(self):
        with mock.patch.object(T, "_indexar_extras", return_value=[]), redirect_stdout(io.StringIO()):
            r = T.processar_pendentes()
        self.assertEqual(r, {"feitos": [], "erros": []})

    def test_atualizar_grava_inteiro(self):
        def baixa(dest):
            return {"mes": "2026-11", "arquivos": []}
        with mock.patch.object(T, "FONTES", {"sinapi": (lambda: {"mes": "2026-11"}, baixa)}), \
                mock.patch.object(T, "organizar_como_gercon"), mock.patch.object(T, "_indexar_manifest"), \
                mock.patch.object(T.json, "dumps", return_value='{"x": "\ud800"}'), redirect_stdout(io.StringIO()):
            with self.assertRaises(UnicodeEncodeError):          # falha no meio da escrita no disco
                T.atualizar(so=["sinapi"])
        self.assertEqual((self.d / "manifest.json").read_text(encoding="utf-8"),
                         '{"sinapi": {"mes": "2026-10", "arqu')     # o anterior fica intacto
        self.assertEqual(sorted(a.name for a in self.d.iterdir()), ["manifest.json"])


if __name__ == "__main__":
    unittest.main()
