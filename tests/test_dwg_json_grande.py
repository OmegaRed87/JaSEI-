"""2026-11-12: o JSON do dwgread é lido aos poucos (desenho grande passava do limite e ficava sem leitura)."""
import inspect
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_dwg

DESENHO = {"created_by": "x", "HEADER": {"INSUNITS": 6, "v": [1.5, -2e3, "a,b:c]"]}, "CLASSES": [{"n": 12345}],
           "OBJECTS": [{"entity": "LINE", "start": [123456.789, 2], "end": [0, 0], "size": 99, "handle": [0, 1, 7]},
                       {"entity": "SOLID", "handle": [0, 1, 8]},
                       {"object": "LAYER", "name": "é ]\"}{", "handle": [0, 1, 9]},
                       {"entity": "DIMENSION_LINEAR", "act_measurement": 1234567890.25},
                       {"object": "DICTIONARY", "name": "fora"}],
           "Security": {"k": 0}}
ESPERADO = [{"entity": "LINE", "start": [123456.789, 2], "end": [0, 0], "handle": [0, 1, 7]},
            {"object": "LAYER", "name": "é ]\"}{", "handle": [0, 1, 9]},
            {"entity": "DIMENSION_LINEAR", "act_measurement": 1234567890.25}]


class JsonGrande(unittest.TestCase):
    def ler(self, texto, bloco):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "d.json"
            arq.write_text(texto, encoding="latin-1")
            with mock.patch.object(sei_dwg, "BLOCO_JSON", bloco):
                return sei_dwg.ler_json_grande(arq)

    def test_igual_ao_json_inteiro_com_qualquer_corte_de_bloco(self):
        texto = json.dumps(DESENHO, indent=2, ensure_ascii=False)
        for bloco in (61, 64, 97, 1000, 4 << 20):    # bloco pequeno corta números e textos no meio
            header, objs = self.ler(texto, bloco)
            self.assertEqual(header, DESENHO["HEADER"], bloco)
            self.assertEqual(objs, ESPERADO, bloco)

    def test_json_truncado_da_erro(self):
        texto = json.dumps(DESENHO, indent=2, ensure_ascii=False)
        with self.assertRaises(RuntimeError):
            self.ler(texto[:texto.index("SOLID")], 64)

    def test_limite_de_objetos(self):
        with mock.patch.object(sei_dwg, "MAX_OBJETOS", 2), self.assertRaisesRegex(RuntimeError, "grande demais"):
            self.ler(json.dumps(DESENHO), 4 << 20)

    def test_modelo_3d_nao_passa_por_desenho_vazio(self):
        solidos, linhas = [{"entity": "3DSOLID"}] * 1500, [{"entity": "LINE"}] * 20
        with self.assertRaisesRegex(RuntimeError, "não lê .1500 elementos"):
            self.ler(json.dumps({"OBJECTS": solidos + linhas[:4]}), 4 << 20)
        self.assertEqual(20, len(self.ler(json.dumps({"OBJECTS": solidos + linhas}), 4 << 20)[1]))

    def test_todo_campo_lido_pelo_do_json_esta_na_lista(self):
        fonte = inspect.getsource(sei_dwg.do_json)
        lidos = set(re.findall(r'\b(?:o|a|v|bh|lay|f)(?:\.get\(|\[)"([^"]+)"', fonte))
        self.assertGreater(len(lidos), 40)
        self.assertEqual(lidos - sei_dwg.CAMPOS_USADOS, set())


if __name__ == "__main__":
    unittest.main()
