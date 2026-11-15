"""Revisão no nome da planilha (R07, REV04, Rev.05, rev 3) e desempate pela data de modificação."""
import os
import tempfile
import unittest
from pathlib import Path

import sei_montagem as M


class TestRevDoNome(unittest.TestCase):
    def test_formatos(self):
        for nome, rev in (("Orçamento R07.xlsx", 7), ("Orcamento R.7.xlsx", 7), ("Orçamento REV04.xlsx", 4),
                          ("Orçamento Rev.05.xlsx", 5), ("orcamento rev 3.xlsx", 3), ("Orçamento R 2026.xlsx", -1),
                          ("Orçamento.xlsx", -1), ("PREV04.xlsx", -1)):
            self.assertEqual(M._rev_do_nome(nome), rev, nome)

    def test_empate_pega_o_mais_recente(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a" / "Orçamento onerado.xlsx", Path(d) / "b" / "Orçamento onerado.xlsx"
            for i, arq in enumerate((b, a)):          # "a" (primeiro no rglob) é o mais recente
                arq.parent.mkdir()
                arq.write_bytes(b"x")
                os.utime(arq, (1000 + i * 100, 1000 + i * 100))
            self.assertEqual(M.modelos_da_obra(d)["onerado"], a)
            os.utime(b, (5000, 5000))
            self.assertEqual(M.modelos_da_obra(d)["onerado"], b)

    def test_sem_sha(self):
        self.assertFalse(hasattr(M, "_sha"))


if __name__ == "__main__":
    unittest.main()
