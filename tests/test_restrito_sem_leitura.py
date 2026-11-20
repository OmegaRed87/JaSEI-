"""m10 (20/11/2026): processo em que nenhum documento abriu por falta de acesso passa a contar como restrito."""
import unittest

import sei_caixa as C


class RestritoSemLeituraTests(unittest.TestCase):
    def test_tudo_sem_acesso_vira_restrito(self):
        reg = {}
        C.marcar_restrito_sem_leitura(reg, {1: {"tipo": "sem_acesso"}, 2: {"tipo": "cancelado"}})
        self.assertTrue(reg["acesso_restrito"])

    def test_algum_lido_nao_marca(self):
        reg = {}
        C.marcar_restrito_sem_leitura(reg, {1: {"tipo": "sem_acesso"}, 2: {"tipo": next(iter(C.LIDOS))}})
        self.assertNotIn("acesso_restrito", reg)

    def test_nao_troca_restricao_do_sei(self):
        reg = {"acesso_restrito": "Sigiloso"}
        C.marcar_restrito_sem_leitura(reg, {1: {"tipo": "sem_acesso"}})
        self.assertEqual("Sigiloso", reg["acesso_restrito"])


if __name__ == "__main__":
    unittest.main()
