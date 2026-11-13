"""2026-11-12.9: editar o conteúdo de documento sem assinatura por trocas exatas (sei_preparar.aplicar_trocas)."""
import unittest

import sei_preparar as P


class AplicarTrocasTests(unittest.TestCase):
    SECOES = [{"nome": "a", "html": "<p>memorial, p&aacute;g. 97 e p&aacute;g. 179</p>"},
              {"nome": "b", "html": "<p>sem página</p>"}, {"nome": "c", "html": "<p>notas (p&aacute;g. 97)</p>"}]

    def test_troca_numa_passada_e_so_as_secoes_que_mudam(self):
        novas = P.aplicar_trocas(self.SECOES, [{"de": "p&aacute;g. 97", "para": "p&aacute;g. 89", "vezes": 2},
                                               {"de": "p&aacute;g. 179", "para": "p&aacute;g. 97"}])
        self.assertEqual({"a": "<p>memorial, p&aacute;g. 89 e p&aacute;g. 97</p>",      # o 97 novo não vira 89
                          "c": "<p>notas (p&aacute;g. 89)</p>"}, novas)

    def test_contagem_diferente_nao_altera_nada(self):
        for trocas in ([{"de": "p&aacute;g. 97", "para": "x"}],                  # aparece 2 vezes, esperava 1
                       [{"de": "não existe", "para": "x"}], [],
                       [{"de": "sem", "para": "1"}, {"de": "sem", "para": "2"}]):
            with self.assertRaises(P.Parou):
                P.aplicar_trocas(self.SECOES, trocas)


if __name__ == "__main__":
    unittest.main()
