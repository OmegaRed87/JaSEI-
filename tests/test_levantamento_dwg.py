"""Medição no DWG/PDF (sei_levantamento): rótulos de trecho, redes na planta (sem os perfis), PV, áreas de
pavimento e rótulos lidos em PDF. Desenho sintético no formato de sei_dwg.do_json (sem dwgread)."""
import tempfile
import unittest
from pathlib import Path

import sei_levantamento as L

CAM = {"rede": ["GAP"], "pv": ["PV"], "boca_lobo": ["BL"], "pavimento": ["ASFALTO"]}


def pline(cam, pts, fechada=False):
    return {"cam": cam, "esp": "modelo", "t": "PLINE", "pts": pts, "fechada": fechada}


def texto(txt, p, cam="GAP"):
    return {"cam": cam, "esp": "modelo", "t": "TEXT", "p": p, "h": 0.5, "rot": 0, "txt": txt}


def desenho():
    ents = [pline("GAP", [(0, 0), (72.6, 0)]), pline("GAP", [(0, 50), (101.1, 50)]),
            texto("72,57m - Ø600mm", (30, 1)), texto("101,13m - Ø3x800mm", (40, 51)),
            {"cam": "F-VT-MALHA", "esp": "modelo", "t": "LINE", "p1": (0, -1000), "p2": (5000, -900)},
            pline("F-VT-GAP", [(0, -1000), (900, -1000)]),
            pline("GAP", [(100, -980), (400, -950)])]          # tubo desenhado no perfil: fora da planta
    ents += [{"cam": "PV", "esp": "modelo", "t": "CIRCLE", "c": (x, 0), "r": 0.9} for x in (0, 72.6, 140)]
    ents += [{"cam": "PV", "esp": "folha", "t": "CIRCLE", "c": (1, 1), "r": 0.9}]
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}


class TestDwg(unittest.TestCase):
    def test_rotulos(self):
        m = L.medir_gap(desenho(), CAM, "GAP.dwg")
        self.assertEqual(len(m["rotulos"]), 2)
        self.assertEqual((m["rotulos"][0]["comp"], m["rotulos"][0]["secao"]), (72.57, 0.6))
        self.assertEqual((m["rotulos"][1]["secao"], m["rotulos"][1]["tipo"]), (0.8, "tripla"))

    def test_ignora_perfil(self):
        m = L.medir_gap(desenho(), CAM, "GAP.dwg")
        self.assertEqual(sorted(round(r["comp"], 1) for r in m["redes_medidas"]), [72.6, 101.1])

    def test_casar(self):
        c = L.casar_rotulos(L.medir_gap(desenho(), CAM, "GAP.dwg"))
        self.assertAlmostEqual(c[0]["comp_medido"], 72.6, delta=0.05)
        self.assertEqual(c[0]["comp_rotulo"], 72.57)
        self.assertAlmostEqual(c[1]["comp_medido"], 101.1, delta=0.05)
        self.assertIn("GAP.dwg", c[0]["origem"])

    def test_pv(self):
        self.assertEqual(L.medir_gap(desenho(), CAM, "GAP.dwg")["pv"], 3)

    def test_pav_so_poligono_fechado(self):
        des = {"ents": [pline("ASFALTO", [(0, 0), (10, 0), (10, 20), (0, 20)], fechada=True),
                        pline("ASFALTO", [(0, 0), (10, 0), (10, 20)])]}
        m = L.medir_pav(des, CAM, "PAV.dwg")
        self.assertEqual([round(a["area"], 2) for a in m["areas"]], [200.0])

    def test_pdf_rotulos(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "prancha.pdf"
            doc = pymupdf.open()
            doc.new_page().insert_text((72, 72), "TRECHO 55,77m - Ø900mm")
            doc.save(arq)
            m = L.medir_pdf(arq)
        self.assertEqual([(r["comp"], r["secao"]) for r in m["rotulos"]], [(55.77, 0.9)])
        self.assertIn("lido em PDF", m["rotulos"][0]["origem"])

    def test_medir_dwg_erro_nao_levanta(self):
        r = L.medir_dwg(Path("/nao/existe.dwg"))
        self.assertIn("erro", r)


if __name__ == "__main__":
    unittest.main()
