"""Código SICRO lido como número da planilha (407819) casa com o da tabela ("0407819"): conferência, revisão R+1,
referência desonerada e sugestões do Claude."""
import unittest
from unittest import mock

import sei_montagem as M
import sei_orcamento as O

ITEM = [12.5, "Armação de aço CA-50", "kg"]
IDX = {"_mes": "2026-07", "onerado": {"composicao": {"0407819": ITEM, "4805751": [3.0, "Outro", "m"]}},
       "desonerado": {}}


class TestSicroZero(unittest.TestCase):
    def test_oficial_do_item_completa_o_zero(self):
        of = {"SICRO": IDX}
        self.assertEqual(O.oficial_do_item(of, "SICRO REF.", "407819", "onerado")[0], ITEM)
        self.assertEqual(O.oficial_do_item(of, "DNIT", "407819", "onerado")[0], ITEM)
        self.assertEqual(O.oficial_do_item(of, "SICRO REF.", "4805751", "onerado")[0][0], 3.0)   # 7 dígitos: igual
        self.assertIsNone(O.oficial_do_item(of, "SICRO REF.", "999", "onerado"))

    def test_sinapi_nao_ganha_zero(self):
        of = {"SINAPI": {"_mes": "2026-07", "onerado": {"composicao": {"0407819": ITEM}}}}
        self.assertIsNone(O.oficial_do_item(of, "SINAPI REF.", "407819", "onerado"))

    def test_sem_referencia_desonerada(self):
        self.assertTrue(O.sem_referencia_desonerada({"SICRO": IDX}, "SICRO REF.", "407819"))

    def test_simular_revisao(self):
        res = {"regime": "onerado", "lista": [{"aba": "GAP", "item": "4.3.1", "tabela": "SICRO REF.",
                                               "codigo": "407819", "descricao": "", "un": "kg", "dt": None,
                                               "quant": 100.0, "unit": 12.0, "fator": 1.0, "parcial": 1200.0,
                                               "usa_dt": False}]}
        r = O.simular_revisao(res, {"SICRO": IDX})
        self.assertEqual(r["atualizados"], 1)
        self.assertEqual(r["itens"][0]["unit_novo"], 12.5)

    def test_validar_sugestoes_sicro(self):
        sug = {"itens_sugeridos": [{"tabela": "SICRO", "cod": "407819"}, {"tabela": "DNIT", "cod": 407819},
                                   {"tabela": "SICRO", "cod": "123"}]}
        with mock.patch("sei_tabelas.indice", lambda n, m: IDX if n == "SICRO" else None):
            M.validar_sugestoes(sug, {"SICRO": "2026-07"})
        a, b, c = sug["itens_sugeridos"]
        self.assertEqual(a["preco_tabela"], 12.5)
        self.assertEqual(b["preco_tabela"], 12.5)
        self.assertIsNone(c["cod"])


if __name__ == "__main__":
    unittest.main()
