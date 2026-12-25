import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_dwg


class DwgComNan(unittest.TestCase):
    def test_nan_e_inf_do_dwgread_viram_json_valido(self):
        txt = ('{"HEADER": {"a": 1}, "OBJECTS": [\n {"entity": "TEXT", "height": -nan, "width_factor": nan, '
               '"text_value": "nan: -nan", "ins_pt": [ inf, -inf ]}\n]}')
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "d.json"
            arq.write_text(txt, encoding="latin-1")
            for bloco in (7, 1 << 20):   # bloco pequeno corta o "-nan" no meio
                with patch.object(sei_dwg, "BLOCO_JSON", bloco):
                    header, objs = sei_dwg.ler_json_grande(arq)
                self.assertEqual(header, {"a": 1})
                o = objs[0]
                self.assertNotEqual(o["height"], o["height"])          # NaN
                self.assertEqual(o["text_value"], "nan: -nan")          # texto não muda
                self.assertEqual(o["ins_pt"], [float("inf"), float("-inf")])

    def test_tabulacao_solta_dentro_do_texto(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "d.json"
            arq.write_text('{"OBJECTS": [\n {"entity": "TEXT", "text_value": "a\tb"}, {"entity": "LINE"}\n]}', encoding="latin-1")
            _, objs = sei_dwg.ler_json_grande(arq)
        self.assertEqual(["a\tb", None], [o.get("text_value") for o in objs])


if __name__ == "__main__":
    unittest.main()
