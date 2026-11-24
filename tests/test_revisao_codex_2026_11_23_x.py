import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


class TestRevisaoCodex20261123X(unittest.TestCase):
    def test_a1_rapida_parte_da_analise_anterior(self):
        rap = (BASE / ".claude/commands/atualizar-analise.md").read_text(encoding="utf-8")
        self.assertIn("se a pasta da coleta só tiver `analise_anterior.json`, parta dele", rap)
        self.assertIn("Se não houver `analise.json` nem `analise_anterior.json`, faça uma análise padrão curta.", rap)


if __name__ == "__main__":
    unittest.main()
