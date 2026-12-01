"""2026-12-01.4: folha indisponível escrita sem parênteses no número SEI contava como pendente (26.18.000000196-8)."""
import unittest

import sei_bot  # noqa: F401  (carrega o robô como nos outros testes)
import jasei.rotinas as RT


class MesmaFolha(unittest.TestCase):
    def test_numero_sem_parenteses_e_folha_sem_numero(self):
        ind = {"projeto de galeria de águas pluviais 9076350, folha ?/?"}
        self.assertTrue(RT._mesma_folha("Projeto de Galeria de Águas Pluviais (9076350), folha ?/?", ind))

    def test_numero_sem_parenteses_com_pagina(self):
        ind = {"planta 6930588, folha 01/04 (pág. 14)"}
        self.assertTrue(RT._mesma_folha("Planta (6930588), folha 1/4 (01/04, pág. 14)", ind))

    def test_outro_documento_nao_casa(self):
        ind = {"projeto de galeria de águas pluviais 9076350, folha ?/?"}
        self.assertFalse(RT._mesma_folha("Projeto de Galeria de Águas Pluviais (9779920), folha ?/?", ind))

    def test_mesmo_documento_outra_pagina_nao_casa(self):
        ind = {"planta (6930588), folha 01/04 (pág. 14)"}
        self.assertFalse(RT._mesma_folha("Planta (6930588), folha 2/4 (02/04, pág. 15)", ind))


if __name__ == "__main__":
    unittest.main()
