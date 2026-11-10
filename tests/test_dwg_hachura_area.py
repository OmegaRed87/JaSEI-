"""2026-11-09.10: área de hachura sem contorno de texto (bit 8), ilha descontada, união sem dupla contagem e cor."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_dwg


def quad(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def hach(*aneis):
    return {"aneis": list(aneis), "area": sei_dwg.area_hachura(list(aneis))}


class AreaHachura(unittest.TestCase):
    def test_ilha_desconta_e_pecas_encostadas_somam(self):
        self.assertAlmostEqual(sei_dwg.area_hachura([quad(0, 0, 10, 10), quad(2, 2, 2, 2)]), 96, places=1)
        self.assertAlmostEqual(sei_dwg.area_hachura([quad(0, 0, 10, 10), quad(10, 0, 5, 10)]), 150, places=1)
        # ilha que encosta na borda externa continua ilha
        self.assertAlmostEqual(sei_dwg.area_hachura([quad(0, 0, 10, 10), quad(0, 0, 4, 4)]), 84, places=1)

    def test_uniao_nao_conta_duas_vezes(self):
        self.assertAlmostEqual(sei_dwg.area_uniao([hach(quad(0, 0, 10, 10)), hach(quad(5, 0, 10, 10)),
                                                   hach(quad(100, 100, 1, 1))]), 151, delta=0.5)
        self.assertAlmostEqual(sei_dwg.area_uniao([hach(quad(0, 0, 10, 10))] * 3), 100, delta=0.5)   # empilhadas
        self.assertAlmostEqual(sei_dwg.area_uniao([hach(quad(0, 0, 10, 10)), hach(quad(10, 0, 10, 10))]), 200, delta=0.5)


class LeitoresDescartamTexto(unittest.TestCase):
    def test_dwgread_sem_contorno_de_texto_e_com_cor(self):
        h = lambda n: [0, 1, n]
        r = lambda n: [5, 1, n, n]
        pl = lambda q: [{"point": list(p)} for p in q]
        objs = [{"object": "LAYER", "handle": h(1), "name": "SEINFRA_Hach Pav-Rec. Tipo 1", "color": {"index": 3}},
                {"entity": "HATCH", "entmode": 2, "handle": h(2), "layer": r(1), "name": "SOLID", "color": {"index": 256},
                 "paths": [{"flag": 1, "polyline_paths": pl(quad(0, 0, 10, 10))},
                           {"flag": 9, "polyline_paths": pl(quad(20, 0, 30, 10))},        # contorno de texto externo
                           {"flag": 24, "polyline_paths": pl(quad(2, 2, 3, 3))}]},        # contorno de texto dentro
                {"entity": "LINE", "entmode": 2, "handle": h(3), "layer": r(1), "start": [0, 0], "end": [1, 0],
                 "color": {"index": 1}}]
        with tempfile.TemporaryDirectory() as tmp:
            dwg = Path(tmp) / "a.dwg"
            dwg.write_bytes(b"AC1032")

            def falso(cmd, **kw):
                Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps({"OBJECTS": objs}) + " " * 1000)
            with mock.patch.object(sei_dwg, "dwgread", return_value="dwgread"), \
                    mock.patch.object(sei_dwg.subprocess, "run", side_effect=falso):
                des = sei_dwg.do_json(dwg)
        ha = next(e for e in des["ents"] if e["t"] == "HATCH")
        self.assertEqual((round(ha["area"], 2), len(ha["aneis"]), ha["cor"]), (100.0, 1, 3))
        self.assertEqual(next(e["cor"] for e in des["ents"] if e["t"] == "LINE"), 1)

    def test_ezdxf_sem_contorno_de_texto(self):
        import ezdxf
        doc = ezdxf.new()
        doc.layers.add("PAVREC", color=5)
        h = doc.modelspace().add_hatch(color=256, dxfattribs={"layer": "PAVREC"})   # ezdxf põe 7 por padrão
        h.paths.add_polyline_path(quad(0, 0, 10, 10), flags=1)
        h.paths.add_polyline_path(quad(20, 0, 30, 10), flags=9)
        with tempfile.TemporaryDirectory() as tmp:
            doc.saveas(Path(tmp) / "a.dxf")
            des = sei_dwg.do_dxf(Path(tmp) / "a.dxf")
        ha = next(e for e in des["ents"] if e["t"] == "HATCH")
        self.assertEqual((round(ha["area"], 2), ha["cor"]), (100.0, 5))

    def test_resumo_soma_por_uniao(self):
        ents = [dict(hach(quad(0, 0, 10, 10)), t="HATCH", cam="PAV", esp="modelo", padrao="SOLID", pts=quad(0, 0, 10, 10))
                for _ in range(2)]
        t = sei_dwg.resumir({"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}, "a.dwg")
        self.assertIn("- PAV (hachura SOLID): 2 polígono(s), soma 100,00 (sem contar duas vezes a sobreposição; "
                      "soma simples 200,00)", t)


if __name__ == "__main__":
    unittest.main()
