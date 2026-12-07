"""Renderização oficial do leitor com um DXF sintético e duas folhas."""
import tempfile
import unittest
from pathlib import Path

import ezdxf
import pymupdf

import sei_dwg


def criar_dxf_ensaio(caminho: Path) -> Path:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # metros

    # Bloco filho aninhado
    sub = doc.blocks.new(name="SUB_PECA")
    sub.add_lwpolyline([(0, 0), (4, 0), (4, 4), (0, 4)], close=True)
    sub.add_line((0, 0), (4, 4))
    sub.add_circle((2, 2), radius=1.2)
    sub.add_text("SUB", height=0.8, dxfattribs={"insert": (0.5, 0.5)})

    # Bloco pai repetido contendo o bloco filho aninhado
    pai = doc.blocks.new(name="BLOCO_PAI")
    pai.add_lwpolyline([(0, 0), (12, 0), (12, 10), (0, 10)], close=True)
    pai.add_arc((6, 5), radius=4.0, start_angle=0, end_angle=180)
    pai.add_blockref("SUB_PECA", (1, 1))
    pai.add_blockref("SUB_PECA", (10, 5), dxfattribs={"rotation": 90, "xscale": 0.8, "yscale": 0.8})
    pai.add_text("PAI", height=1.2, dxfattribs={"insert": (1, 8)})

    # Modelspace: blocos repetidos, texto, MTEXT, hachura, cota
    msp = doc.modelspace()
    for i in range(3):
        for j in range(2):
            msp.add_blockref("BLOCO_PAI", (i * 25.0, j * 20.0), dxfattribs={"rotation": 15 * i})
    # Inserção distante (para exercitar o descarte por janela quando aplicável)
    msp.add_blockref("BLOCO_PAI", (500.0, 500.0))

    msp.add_text("EIXO PRINCIPAL", height=2.5, dxfattribs={"insert": (5, 48)})
    mt = msp.add_mtext("NOTA DE PROJETO\\PSEGUNDA LINHA", dxfattribs={"char_height": 2.0})
    mt.set_location((5, 55))

    hatch = msp.add_hatch(color=3)
    hatch.paths.add_polyline_path([(0, -15), (40, -15), (40, -5), (0, -5)], is_closed=True)

    dim = msp.add_linear_dim(base=(10, -22), p1=(0, -15), p2=(40, -15))
    dim.render()

    # 21 mil traços expandidos, com três definições pequenas.
    risco = doc.blocks.new("RISCO")
    for i in range(100):
        risco.add_line((0, i / 100), (1, 1))
    grade = doc.blocks.new("GRADE")
    for i in range(21):
        grade.add_blockref("RISCO", (i, 0))
    monstro = doc.blocks.new("MONSTRO")
    for i in range(10):
        monstro.add_blockref("GRADE", (0, i))
    msp.add_blockref("MONSTRO", (35, 35), dxfattribs={"xscale": 0.01, "yscale": 0.01})

    # Layout 1: Prancha_01 (A3) com 1 viewport e carimbo
    l1 = doc.layouts.new("Prancha_01")
    l1.page_setup(size=(420, 297), margins=(0, 0, 0, 0), units="mm")
    l1.add_lwpolyline([(5, 5), (415, 5), (415, 292), (5, 292)], close=True)
    l1.add_text("PRANCHA 01", height=8, dxfattribs={"insert": (320, 20)})
    l1_mt = l1.add_mtext("CARIMBO 01\\PESCALA 1:100", dxfattribs={"char_height": 5})
    l1_mt.set_location((320, 40))
    l1.add_viewport(center=(180, 150), size=(300, 240), view_center_point=(35, 20), view_height=65)

    # Layout 2: Prancha_02 (A2) com 2 viewports
    l2 = doc.layouts.new("Prancha_02")
    l2.page_setup(size=(594, 420), margins=(0, 0, 0, 0), units="mm")
    l2.add_lwpolyline([(5, 5), (589, 5), (589, 415), (5, 415)], close=True)
    l2.add_text("PRANCHA 02", height=10, dxfattribs={"insert": (450, 25)})
    l2_mt = l2.add_mtext("CARIMBO 02\\PDETALHES", dxfattribs={"char_height": 6})
    l2_mt.set_location((450, 50))
    l2.add_viewport(center=(155, 210), size=(260, 340), view_center_point=(20, 20), view_height=55)
    l2.add_viewport(center=(430, 210), size=(260, 340), view_center_point=(60, 20), view_height=55)

    if "Layout1" in doc.layouts:
        doc.layouts.delete("Layout1")
    doc.layouts.set_active_layout("Prancha_01")
    doc.saveas(str(caminho))
    return caminho


class FormXObjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.pasta = Path(tmp.name)
        cls.dxf = criar_dxf_ensaio(cls.pasta / "ensaio.dxf")

    def test_leitor_publica_imagens_e_contornos_no_inventario(self):
        base = self.pasta / "001_dwg"
        sei_dwg.ler_um(self.dxf, base, self.dxf.name)
        texto = base.with_suffix(".txt").read_text()
        self.assertIn("- Prancha_01: imagem p1 (1 bloco minúsculo desenhado só como contorno)", texto)
        self.assertIn("- Prancha_02: imagem p2", texto)
        self.assertIn("p3 modelo, visão geral", texto)
        imagens = sorted(self.pasta.glob("001_dwg_p*.png"))
        self.assertEqual(len(imagens), 3)
        for imagem in imagens:
            pix = pymupdf.Pixmap(imagem)
            self.assertEqual(max(pix.width, pix.height), sei_dwg.LADO_IMAGEM)
            self.assertGreater(len(set(pix.samples[::30])), 1)

    def test_formas_reutilizadas_insercao_distante_descartada_e_monstro_em_contorno(self):
        des = sei_dwg.do_dxf(self.dxf)
        with pymupdf.open() as doc:
            renderer = sei_dwg._Renderizador(des, doc)
            renderer.miudos = renderer.simplificados = 0
            textos, contornos = [], []
            insercoes = [e for e in des["ents"] if e["esp"] == "modelo" and e["t"] == "INSERT"]
            ops, refs, _ = renderer._tracos(insercoes, sei_dwg.PROFUNDIDADE_BLOCOS, (0, 0),
                                            (10, 0, 0, 10, 0, 0), (0, 0, 800, 500), textos, contornos)
            self.assertEqual(len(ops), 6)
            self.assertEqual(len(refs), 1)
            xref = next(iter(refs.values()))
            self.assertTrue(all(f"/B{xref} Do" in op for op in ops))
            self.assertEqual(doc.xref_get_key(xref, "Subtype"), ("name", "/Form"))
            self.assertEqual({nome for nome, _ in renderer.formas}, {"BLOCO_PAI", "SUB_PECA"})
            self.assertEqual(len(contornos), 1)
            self.assertTrue(contornos[0].endswith(" re S"))
            self.assertEqual(renderer.simplificados, 1)
            self.assertEqual(renderer._medir(("MONSTRO", sei_dwg.PROFUNDIDADE_BLOCOS - 1))[2], 21_000)

    def test_desenhar_um_preserva_limiar_de_texto_e_recortes(self):
        des = sei_dwg.do_dxf(self.dxf)
        des["ents"] = [e for e in des["ents"] if e["esp"] != "folha" or e["t"] != "VPORT"]
        for i in range(30):
            des["ents"].append({"t": "TEXT", "esp": "folha", "p": (30 + i, 30),
                                "txt": "miúdo", "h": 0.6, "rot": 0})
        janela = (0, 0, 420, 297)
        with pymupdf.open() as doc:
            renderer = sei_dwg._Renderizador(des, doc)
            renderer.miudos = 0
            m = (sei_dwg.LADO_IMAGEM / 420, 0, 0, sei_dwg.LADO_IMAGEM / 420, 0, 0)
            ops = []
            for i, h in enumerate((0.4, 0.6, 1)):
                renderer._textos({"t": "TEXT", "p": (10, 10), "h": h, "rot": 0, "txt": str(i)},
                                 4, m, (0, 0, 2400, 1700), ops)
            self.assertEqual(renderer.miudos, 2)
            self.assertEqual(len(ops), 2)
        self.assertEqual(sei_dwg.desenhar_um(des, "folha", janela, self.pasta / "texto.png"), 30)
        rotulos = [r for _, r in sei_dwg.desenhar(des, self.pasta / "recortes")]
        self.assertEqual([r.split("quadrante ")[1] for r in rotulos if "quadrante " in r],
                         ["NO", "SO", "NE", "SE"])
        self.assertTrue(rotulos[-1].startswith("modelo"))
