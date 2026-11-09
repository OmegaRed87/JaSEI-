"""Deslocamento de referências ao inserir/apagar linhas da planilha-modelo (sei_montagem)."""
import unittest

import sei_montagem as M


class TestDesloca(unittest.TestCase):
    def test_celula_apagada_vira_ref(self):
        # apagar as linhas 9 e 10 (fim=10, delta=-2)
        self.assertEqual(M._desloca_formula("=A9*2", "L", "L", 10, -2), "=#REF!*2")
        self.assertEqual(M._desloca_formula("=A12+A8", "L", "L", 10, -2), "=A10+A8")

    def test_intervalo_todo_apagado_vira_ref(self):
        self.assertEqual(M._desloca_formula("=SUM(A9:A10)", "L", "L", 10, -2), "=SUM(#REF!)")
        self.assertEqual(M._desloca_formula("=SUM(A5:A10)", "L", "L", 10, -2), "=SUM(A5:A8)")

    def test_nome_definido_nao_e_celula(self):
        self.assertEqual(M._desloca_formula("=LUCRO2026*A12", "L", "L", 10, 3), "=LUCRO2026*A15")

    def test_intervalo_de_linhas_inteiras(self):
        self.assertEqual(M._desloca_formula("=SUM(12:$14)", "L", "L", 10, 3), "=SUM(15:$17)")
        self.assertEqual(M._desloca_formula("=SUM(A:A)", "L", "L", 10, 3), "=SUM(A:A)")


if __name__ == "__main__":
    unittest.main()
