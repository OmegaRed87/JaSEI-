import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_relatorio_diario as D


class ListaTests(unittest.TestCase):
    """02/12 (pedido do dono): mesmo processo duas vezes na janela sai uma vez só; chegada sem a linha de prioridade."""

    def test_repetido_sai_uma_vez(self):
        b = D.lista("T", [{"n": 1}, {"n": 1}, {"n": 2}], lambda x: f"proc {x['n']}")
        self.assertEqual(len(b), 3)
        self.assertIn("🔁 2 vezes na janela", b[1])
        self.assertNotIn("vezes", b[2])

    def test_chegada_sem_prioridade(self):
        x = {"numero": "26.18.000001012-6", "entrada": "reabertura", "prioridade": "alta", "atribuido": "Sim"}
        self.assertNotIn("Prioridade", D.linha_chegada(x))


if __name__ == "__main__":
    unittest.main()
