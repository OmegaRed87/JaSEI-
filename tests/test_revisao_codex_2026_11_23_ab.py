import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


class TestRevisaoCodex20261123AB(unittest.TestCase):
    def test_a1_quadros_de_calculo_fora_do_limite_de_imagens(self):
        regra = (BASE / ".claude/regras/desenhos_e_imagens.md").read_text(encoding="utf-8")
        self.assertIn("necessários para preencher `calculos_entrada.json`", regra)
        self.assertIn("não entram nesse limite", regra)


if __name__ == "__main__":
    unittest.main()
