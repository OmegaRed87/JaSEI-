import unittest
from unittest.mock import patch

import jasei.comandos as CM


class OrdemDaRotina(unittest.TestCase):
    def test_dirppo_vai_para_o_fim_sem_mudar_as_demais(self):
        with patch.object(CM, "unidades_coletadas", return_value=["DIRPPO", "GEREST", "GERCON", "GERAAM"]):
            self.assertEqual(CM.unidades_da_rotina(), ["GEREST", "GERCON", "GERAAM", "DIRPPO"])

    def test_sem_dirppo_ligada(self):
        with patch.object(CM, "unidades_coletadas", return_value=["GEREST", "GERCON"]):
            self.assertEqual(CM.unidades_da_rotina(), ["GEREST", "GERCON"])


if __name__ == "__main__":
    unittest.main()
