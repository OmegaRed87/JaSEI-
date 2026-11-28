"""2026-11-28.4: processo lido em outra caixa usa a leitura incremental (só abre o que falta no cache comum)."""
import unittest
from unittest import mock

import sei_caixa as C


class CacheEntreCaixas(unittest.TestCase):
    def test_algum_documento_no_cache_comum(self):
        docs = [{"id": "1", "riscado": False}, {"id": "2", "riscado": False}]
        with mock.patch.object(C, "ler_cache", side_effect=lambda i: {"t": i} if i == "2" else None), \
             mock.patch.object(C, "cache_valido", side_effect=bool):
            self.assertTrue(C.coletado_em_outra_caixa(docs))

    def test_nada_no_cache_ou_so_riscado(self):
        docs = [{"id": "1", "riscado": True}, {"id": "2", "riscado": False}]
        with mock.patch.object(C, "ler_cache", side_effect=lambda i: {"t": i} if i == "1" else None), \
             mock.patch.object(C, "cache_valido", side_effect=bool):
            self.assertFalse(C.coletado_em_outra_caixa(docs))


if __name__ == "__main__":
    unittest.main()
