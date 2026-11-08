"""Pendências da multiunidade fase 1: limpeza em todas as unidades e rótulos da unidade ativa."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import sei_manutencao
import sei_resumo
import sei_unidades


class LimpezaTodasUnidadesTests(unittest.TestCase):
    def test_documentos_de_outra_unidade_entram_na_limpeza(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            un = base / "unidades" / "GERCON"
            (base / "estado").mkdir()
            (un / "estado").mkdir(parents=True)
            docs = un / "caixa" / "2026-09-01" / "26_18_000000001-0" / "documentos"
            docs.mkdir(parents=True)
            (un / "estado" / "26_18_000000001-0.json").write_text(json.dumps(
                {"em_caixa": False, "saida": {"data": "01/09/2026 10:00"}}), encoding="utf-8")
            antes = sei_manutencao.BASE
            sei_manutencao.BASE = base
            try:
                cands = [p for _, p in sei_manutencao.candidatos_limpeza()]
            finally:
                sei_manutencao.BASE = antes
            self.assertIn(docs, cands)

    def test_pdf_fica_se_outra_unidade_ainda_tem_o_processo(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "cache_pdf").mkdir()
            pdf = base / "cache_pdf" / "26_18_000000001-0.pdf"
            pdf.write_bytes(b"%PDF")
            velho = time.time() - 90 * 86400
            os.utime(pdf, (velho, velho))
            (base / "estado").mkdir()
            (base / "estado" / "26_18_000000001-0.json").write_text(json.dumps(
                {"em_caixa": False, "saida": {"data": "01/01/2026 10:00"}}), encoding="utf-8")
            (base / "unidades" / "GERCON" / "estado").mkdir(parents=True)
            (base / "unidades" / "GERCON" / "estado" / "26_18_000000001-0.json").write_text(
                json.dumps({"em_caixa": True}), encoding="utf-8")
            antes = sei_manutencao.BASE
            sei_manutencao.BASE = base
            try:
                cands = [p for _, p in sei_manutencao.candidatos_limpeza()]
            finally:
                sei_manutencao.BASE = antes
            self.assertNotIn(pdf, cands)


class RotulosDaUnidadeTests(unittest.TestCase):
    def test_trajeto_e_rotulos_seguem_a_unidade(self):
        with sei_unidades.usar("GERCON"):
            self.assertEqual(sei_resumo.UNIDADE, "SEINFRA/GERCON")
            self.assertEqual(sei_resumo.un(), "GERCON")
            txt = "\n".join(sei_resumo.linhas_do_tramite({"saiu": True, "para": "concluído", "de": "DIRPPO",
                                                           "quem": "Fulano"}))
            self.assertIn("GERCON", txt)
            self.assertNotIn("GEREST", txt)
        self.assertEqual(sei_resumo.UNIDADE, "SEINFRA/GEREST")


if __name__ == "__main__":
    unittest.main()
