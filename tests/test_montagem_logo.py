"""Logotipo EMF/WMF da planilha-modelo: o openpyxl o descarta ao abrir; o sei_montagem o mantém ao salvar."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.drawing.image import Image
from PIL import Image as PILImage

import sei_montagem  # noqa: F401  (aplica o ajuste ao openpyxl)

EMF = bytes.fromhex(
    "0100000064000000000000000000000092000000810000000000000000000000350f0000620d000020454d460000010030160a00"
    "0600000001000000000000000000000000000000930000008200000026000000220000000000000000000000000000000a00000010000000")


class TestLogo(unittest.TestCase):
    def test_emf_sobrevive_a_abrir_e_salvar(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            buf = io.BytesIO()
            PILImage.new("RGB", (4, 4)).save(buf, "PNG")
            wb = openpyxl.Workbook()
            wb.active.add_image(Image(io.BytesIO(buf.getvalue())), "A1")
            wb.save(d / "png.xlsx")
            with zipfile.ZipFile(d / "png.xlsx") as zi, zipfile.ZipFile(d / "emf.xlsx", "w") as zo:
                for n in zi.namelist():          # troca o PNG pelo EMF, como no modelo da João Leite
                    zo.writestr(n, EMF if n.startswith("xl/media/") else zi.read(n))
            openpyxl.load_workbook(d / "emf.xlsx").save(d / "saida.xlsx")
            with zipfile.ZipFile(d / "saida.xlsx") as z:
                media = [n for n in z.namelist() if n.startswith("xl/media/")]
                self.assertEqual(len(media), 1)
                self.assertEqual(z.read(media[0]), EMF)
                self.assertIn(b"emf", z.read("[Content_Types].xml"))


if __name__ == "__main__":
    unittest.main()
