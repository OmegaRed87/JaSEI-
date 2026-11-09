"""Sugestões do Claude (sei_montagem): o pedido leva os itens da planilha-modelo e o código sugerido só fica se
existir no índice da data-base."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M

INDICE = {"SINAPI_2026-09": {"onerado": {"composicao": {"95875": [2.1, "TRANSPORTE COM CAMINHÃO", "M3XKM"]}}},
          "SICRO_2026-07": {"onerado": {"composicao": {"4805751": [10.0, "Escavação", "m³"]}}}}


def indice(fonte, mes):
    return INDICE.get(f"{fonte}_{mes}")


class TestSugestoes(unittest.TestCase):
    def test_validar_descarta_codigo_inexistente(self):
        sug = {"itens_sugeridos": [
            {"descricao": "Transporte", "un": "m3xkm", "quant": 10, "origem": "x", "tabela": "SINAPI", "cod": "95875"},
            {"descricao": "Inventado", "un": "un", "quant": 1, "origem": "x", "tabela": "SINAPI", "cod": "99999"},
            {"descricao": "Escavação", "un": "m³", "quant": 5, "origem": "x", "tabela": "SICRO REF.", "cod": "4805751"}]}
        with mock.patch("sei_tabelas.indice", side_effect=indice):
            v = M.validar_sugestoes(sug, {"SINAPI": "2026-09", "SICRO": "2026-07"})
        it = v["itens_sugeridos"]
        self.assertEqual(it[0]["cod"], "95875")
        self.assertEqual(it[0]["preco_tabela"], 2.1)
        self.assertIsNone(it[1]["cod"])
        self.assertIn("sem código", it[1]["situacao"])
        self.assertEqual(it[2]["cod"], "4805751")

    def test_pedido_tem_itens_do_modelo(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "GAP "
            for c, v in zip("ABCDEG", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "QUANT."]):
                ws[f"{c}7"] = v
            ws["A12"], ws["B12"], ws["C12"], ws["D12"] = "4.1.1", "SICRO REF.", "4805751", "=VLOOKUP(C12,x,2,0)"
            ws["L12"] = "Estimado 1% do volume de escavação"
            wb.save(d / "onerado.xlsx")
            (d / "levantamento.json").write_text(json.dumps({"gap": {"trechos": []}}), encoding="utf-8")
            (d / "resultado.json").write_text(json.dumps({"nao_coube": ["PAV"]}), encoding="utf-8")
            alvo = M.pedir_sugestoes(d, {"SICRO": "2026-07"})
            ped = json.loads((d / "sugestoes_pedido.json").read_text(encoding="utf-8"))
        self.assertEqual(alvo.name, "sugestoes.json")
        self.assertEqual(ped["itens_do_modelo"], [{"aba": "GAP", "item": "4.1.1", "tabela": "SICRO REF.",
                                                   "cod": "4805751", "memoria": "Estimado 1% do volume de escavação"}])
        self.assertEqual(ped["nao_coube"], ["PAV"])
        self.assertTrue(any("SICRO_2026-07.json" in i for i in ped["indices"]))


if __name__ == "__main__":
    unittest.main()
