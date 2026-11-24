import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


class TestRevisaoCodex20261123Y(unittest.TestCase):
    def test_a1_profundidade_e_cobertura_na_incremental(self):
        manual = (BASE / "CLAUDE.md").read_text(encoding="utf-8")
        inc = (BASE / ".claude/regras/incremental.md").read_text(encoding="utf-8")
        for texto in (manual, inc):
            self.assertIn('salvo triagem: depois de uma triagem, grave "completa"', texto)
        self.assertIn("obrigatório no serviço de análise minuciosa", manual)
        self.assertIn("retira a `cobertura` herdada se houver documento novo ou reaberto", manual)


if __name__ == "__main__":
    unittest.main()
