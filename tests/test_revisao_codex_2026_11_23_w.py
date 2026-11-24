import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


class TestRevisaoCodex20261123W(unittest.TestCase):
    def test_a1_incremental_le_por_documento(self):
        inc = (BASE / ".claude/regras/incremental.md").read_text(encoding="utf-8")
        rap = (BASE / ".claude/commands/atualizar-analise.md").read_text(encoding="utf-8")
        for texto in (inc, rap):
            self.assertNotIn("disse que não leu algum documento, a leitura completa", texto)
            self.assertNotIn("diga que não leu algum documento (aí vale a leitura completa", texto)
        self.assertIn("mesmo se o original faltar na coleta atual", inc)
        self.assertIn("Se a anterior foi triagem, a leitura completa do processo é agora.", inc)


if __name__ == "__main__":
    unittest.main()
