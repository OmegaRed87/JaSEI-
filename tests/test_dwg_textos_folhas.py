"""2026-11-09.7: textos por camada (cota, rótulo+valor, números resumidos), HATCH, MULTILEADER e folhas *Paper_Space."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_dwg


def txt(cam, t, p=(0.0, 0.0), h=1.0, esp="modelo"):
    return {"t": "TEXT", "cam": cam, "esp": esp, "txt": t, "p": p, "h": h, "rot": 0.0}


def desenho(ents, **kw):
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "aviso": "", **kw}


class Textos(unittest.TestCase):
    def test_camada_relevante_tem_cota(self):
        # antes: 400 nomes de rua na frente tomavam os 350 textos e "Cotas de Gap" sumia
        ents = [txt("Segmento Ruas", f"RUA {i}", (i * 100, 0)) for i in range(400)]
        ents += [txt("Cotas de Gap", f"CT PV{i}", (i * 100, 5000)) for i in range(3)]
        t = sei_dwg.resumir(desenho(ents), "x.dwg")
        self.assertIn("[modelo · Cotas de Gap] 3 linha(s)", t)
        self.assertIn("- CT PV2", t)
        self.assertLess(t.index("Cotas de Gap]"), t.index("Segmento Ruas]"))      # cadastral por último

    def test_rotulo_e_valor_juntados(self):
        ents = [txt("TXT", "COTA CHEGADA DO TUBO:", (100.0, 50.0), 0.15),
                txt("TXT", "812,45", (102.3, 50.0), 0.15),               # à direita do rótulo
                txt("TXT", "999,99", (500.0, 50.0), 0.15),               # longe: fica solto
                txt("TXT", "COTA SAÍDA:", (100.0, 60.0), 0.15),
                txt("TXT", "COTA: 821.290", (100.6, 59.7), 0.15)]        # rótulo com ":" leva o texto de baixo
        t = sei_dwg.resumir(desenho(ents), "x.dwg")
        self.assertIn("- COTA CHEGADA DO TUBO: 812,45", t)
        self.assertIn("- COTA SAÍDA: COTA: 821.290", t)
        self.assertIn("- valores soltos: 999,99", t)

    def test_numeros_soltos_agrupados(self):
        ents = [txt("_TG", str(i), (i * 50.0, 0)) for i in range(1, 6001)]
        t = sei_dwg.resumir(desenho(ents), "x.dwg")
        self.assertIn("- 6000 valores soltos, de 1 a 6000", t)
        self.assertNotIn("- 17\n", t)


class HachuraMultileaderFolhas(unittest.TestCase):
    def objs(self):
        h = lambda n: [0, 1, n]
        r = lambda n: [5, 1, n, n]
        return [
            {"object": "LAYER", "handle": h(1), "name": "PAV"},
            # HATCH 10 × 5 com ilha 2 × 2 (a ilha não desconta: só a fronteira externa)
            {"entity": "HATCH", "entmode": 2, "handle": h(2), "layer": r(1), "name": "AR-CONC", "paths": [
                {"flag": 7, "polyline_paths": [{"point": [0, 0]}, {"point": [10, 0]}, {"point": [10, 5]}, {"point": [0, 5]}]},
                {"flag": 0, "segs": [{"curve_type": 1, "first_endpoint": [1, 1], "second_endpoint": [3, 1]}]}]},
            {"entity": "MULTILEADER", "entmode": 2, "handle": h(3), "layer": r(1),
             "ctx.content.txt.default_text": "PV 12 \\PCT 812,45", "ctx.content.txt.location": [5, 6, 0],
             "ctx.text_height": 0.5, "ctx.content.txt.direction": [1, 0, 0]},
            # folha ativa (entmode 1) e uma segunda folha (*Paper_Space1, entmode 0)
            {"object": "LAYOUT", "handle": h(10), "layout_name": "PRANCHA 1", "tab_order": 1},
            {"object": "LAYOUT", "handle": h(11), "layout_name": "BACIA", "tab_order": 2},
            {"object": "BLOCK_HEADER", "handle": h(20), "name": "*Paper_Space", "layout": r(10), "entities": [r(30)]},
            {"object": "BLOCK_HEADER", "handle": h(21), "name": "*Paper_Space1", "layout": r(11), "entities": [r(31)]},
            {"entity": "TEXT", "entmode": 1, "handle": h(30), "layer": r(1), "text_value": "CARIMBO 1",
             "ins_pt": [0, 0], "height": 2},
            {"entity": "TEXT", "entmode": 0, "handle": h(31), "layer": r(1), "text_value": "PLANTA AMPLIADA DA BACIA",
             "ins_pt": [0, 0], "height": 2},
        ]

    def ler(self):
        with tempfile.TemporaryDirectory() as tmp:
            dwg = Path(tmp) / "a.dwg"
            dwg.write_bytes(b"AC1032")

            def falso(cmd, **kw):
                Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps({"OBJECTS": self.objs()}) + " " * 1000)
            with mock.patch.object(sei_dwg, "dwgread", return_value="dwgread"), \
                    mock.patch.object(sei_dwg.subprocess, "run", side_effect=falso):
                return sei_dwg.do_json(dwg)

    def test_hachura_com_area(self):
        des = self.ler()
        h = [e for e in des["ents"] if e["t"] == "HATCH"]
        self.assertEqual((len(h), h[0]["area"], h[0]["padrao"]), (1, 50.0, "AR-CONC"))
        self.assertIn("- PAV (hachura AR-CONC): 1 polígono(s), soma 50,00", sei_dwg.resumir(des, "a.dwg"))

    def test_multileader_vira_texto(self):
        t = [e for e in self.ler()["ents"] if e["t"] == "TEXT" and e["esp"] == "modelo"]
        self.assertEqual((t[0]["txt"], t[0]["p"]), ("PV 12 CT 812,45", (5.0, 6.0)))

    def test_paper_space_com_nome_da_folha(self):
        des = self.ler()
        self.assertEqual(des["folha_ativa"], "PRANCHA 1")
        self.assertEqual([e["esp"] for e in des["ents"] if e["t"] == "TEXT" and e["esp"] != "modelo"],
                         ["folha", "folha:BACIA"])
        t = sei_dwg.resumir(des, "a.dwg")
        self.assertIn("[folha:BACIA] 1 linha(s)\n- PLANTA AMPLIADA DA BACIA", t)
        self.assertIn("[folha:PRANCHA 1] 1 linha(s)\n- CARIMBO 1", t)

    def test_arco_horario_da_hachura(self):
        # círculo de raio 1 por segmento de arco (sentido horário): área ≈ π pelas cordas
        a = sei_dwg.area_poligono(sei_dwg.anel_hachura({"segs": [{"curve_type": 2, "center": [0, 0], "radius": 1,
                                                                  "start_angle": 0, "end_angle": 6.28318530717959, "is_ccw": 0}]}))
        self.assertAlmostEqual(a, 2.83, places=2)                # 8 cordas: 2·√2

    def test_dxf_hachura_multileader_e_folha(self):
        import ezdxf
        doc = ezdxf.new()
        msp = doc.modelspace()
        h = msp.add_hatch(dxfattribs={"layer": "PAV"})
        h.paths.add_polyline_path([(0, 0), (10, 0), (10, 5), (0, 5)], flags=1)
        h.set_pattern_fill("AR-CONC")
        ml = msp.add_multileader_mtext("Standard")
        ml.set_content("CT 812,45")
        ml.build(insert=ezdxf.math.Vec2(5, 6))
        doc.layouts.new("BACIA").add_text("PLANTA AMPLIADA DA BACIA")
        with tempfile.TemporaryDirectory() as tmp:
            doc.saveas(Path(tmp) / "a.dxf")
            des = sei_dwg.do_dxf(Path(tmp) / "a.dxf")
        self.assertEqual([round(e["area"]) for e in des["ents"] if e["t"] == "HATCH"], [50])
        self.assertIn(("modelo", "CT 812,45"), [(e["esp"], e["txt"]) for e in des["ents"] if e["t"] == "TEXT"])
        self.assertIn(("folha:BACIA", "PLANTA AMPLIADA DA BACIA"), [(e["esp"], e["txt"]) for e in des["ents"] if e["t"] == "TEXT"])


class FolhaSoComCarimboEJanela(unittest.TestCase):
    """2026-11-13: folha com um bloco de carimbo e a janela do modelo também ganha imagem."""

    def test_folha_com_janela_e_um_bloco_tem_imagem(self):
        import tempfile
        vp = {"t": "VPORT", "cam": "0", "cor": 7, "c": (500.0, 0.0), "w": 800.0, "h": 500.0, "vctr": (50.0, 50.0),
              "vsize": 100.0, "alvo": (0.0, 0.0), "giro": 0.0}
        carimbo = {"t": "INSERT", "cam": "0", "cor": 7, "bloco": "A1", "p": (100.0, -300.0), "sx": 1.0, "sy": 1.0,
                   "rot": 0.0, "atr": []}
        ents = [{"t": "LINE", "cam": "0", "cor": 7, "esp": "modelo", "p1": (0.0, 0.0), "p2": (100.0, 100.0)}]
        for esp in ("folha", "folha:02"):
            ents += [dict(vp, esp=esp), dict(carimbo, esp=esp)]
        des = {"ents": ents, "blocos": {}, "unid": 6, "folhas": ["01", "02"], "folha_ativa": "01", "aviso": ""}
        self.assertEqual(len(sei_dwg.pontos_da_folha(des, "folha:02")), 5)
        with tempfile.TemporaryDirectory() as tmp:
            rotulos = [r for _, r in sei_dwg.desenhar(des, Path(tmp) / "d")]
        self.assertTrue(any(r.startswith("folha 01 (prancha ativa)") for r in rotulos), rotulos)
        self.assertTrue(any(r.startswith("folha:02 inteira") for r in rotulos), rotulos)

    def test_toda_folha_com_janela_tem_imagem(self):
        """2026-11-13: sem limite de folhas — a análise confere todas as pranchas."""
        import tempfile
        vp = {"t": "VPORT", "cam": "0", "cor": 7, "c": (500.0, 0.0), "w": 800.0, "h": 500.0, "vctr": (50.0, 50.0),
              "vsize": 100.0, "alvo": (0.0, 0.0), "giro": 0.0}
        carimbo = {"t": "INSERT", "cam": "0", "cor": 7, "bloco": "A1", "p": (100.0, -300.0), "sx": 1.0, "sy": 1.0,
                   "rot": 0.0, "atr": []}
        ents = [{"t": "LINE", "cam": "0", "cor": 7, "esp": "modelo", "p1": (0.0, 0.0), "p2": (100.0, 100.0)}]
        folhas = ["folha"] + [f"folha:{n:02d}" for n in range(2, 16)]
        for esp in folhas:
            ents += [dict(vp, esp=esp), dict(carimbo, esp=esp)]
        des = {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "folha_ativa": "01", "aviso": ""}
        with tempfile.TemporaryDirectory() as tmp:
            rotulos = [r for _, r in sei_dwg.desenhar(des, Path(tmp) / "d")]
        for n in range(2, 16):
            self.assertTrue(any(r.startswith(f"folha:{n:02d} inteira") for r in rotulos), n)
        self.assertFalse(any("quadrante" in r for r in rotulos), rotulos)     # quadrante só quando sobra lugar


if __name__ == "__main__":
    unittest.main()
