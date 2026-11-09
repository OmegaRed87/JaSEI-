"""2026-11-09.5: OCR por página, marca de OCR tentado, releitura única e imagem girada."""
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa as C

TEXTO = ("O presente ofício encaminha o projeto para análise da unidade e solicita que seja feita a conferência "
         "do orçamento com os preços da tabela de referência para a obra de pavimentação do município. ") * 3


def png_de_texto(girar=0, texto=TEXTO):
    import fitz
    d = fitz.open()
    d.new_page(width=595, height=842).insert_textbox(fitz.Rect(50, 50, 545, 400), texto, fontsize=14)
    pix = d[0].get_pixmap(dpi=200)
    png = pix.tobytes("png")
    if girar:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(png)).rotate(girar, expand=True)
        b = io.BytesIO()
        im.save(b, "png")
        png = b.getvalue()
    return png


def pdf_misto():
    import fitz
    d = fitz.open()
    d.new_page().insert_textbox(fitz.Rect(40, 40, 550, 800), TEXTO * 3, fontsize=11)
    pg = d.new_page()
    pg.insert_image(fitz.Rect(0, 0, 595, 842), stream=png_de_texto())
    return d.tobytes()


def _branco():
    from PIL import Image
    import io
    b = io.BytesIO()
    Image.new("RGB", (400, 400), "white").save(b, "png")
    return b.getvalue()


@unittest.skipUnless(shutil.which("tesseract") and C.fitz is not None, "sem tesseract/PyMuPDF")
class OcrTests(unittest.TestCase):
    def test_ocr_na_pagina_de_imagem_com_media_alta(self):
        t = C.pdf_para_texto(pdf_misto())
        self.assertNotIn("pouco ou nenhum texto", t)       # a média do documento passa
        self.assertIn("página 2 (OCR)", t)
        self.assertIn("conferência", t.split("página 2 (OCR)")[1])
        self.assertLess(t.index("página 1 ---"), t.index("página 2 (OCR)"))

    def test_marca_de_ocr_tentado_sem_texto(self):
        import fitz
        d = fitz.open()
        d.new_page().insert_image(fitz.Rect(0, 0, 595, 842), stream=_branco())
        t = C.pdf_para_texto(d.tobytes())
        self.assertIn("OCR tentado", t)
        self.assertTrue(C.cache_valido({"tipo": "pdf", "texto": t, "original": "x"}))

    def test_cache_valido_relê_uma_vez(self):
        antigo = "[PDF de 3 página(s) com pouco ou nenhum texto: digitalizado ou desenho; veja as imagens]"
        self.assertFalse(C.cache_valido({"tipo": "pdf", "texto": antigo, "original": "x"}))
        self.assertTrue(C.cache_valido({"tipo": "pdf", "original": "x",
                                        "texto": antigo + "\n[OCR tentado: nenhum texto reconhecido]"}))
        self.assertTrue(C.cache_valido({"tipo": "pdf", "original": "x", "texto": "[Desenho/prancha: 1 de 1] " + antigo}))

    def test_imagem_girada_90(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "a.png"
            arq.write_bytes(png_de_texto(girar=90))
            self.assertIn("conferência", C.texto_de_escritorio(arq.read_bytes(), "png"))

    def test_html_para_de_reler_apos_3_tentativas(self):
        r = {"tipo": "nao_lido", "motivo": "formato não legível (bin, text/html): abrir no SEI"}
        self.assertFalse(C.cache_valido({**r, "tentativas": 2}))
        self.assertTrue(C.cache_valido({**r, "tentativas": 3}))


if __name__ == "__main__":
    unittest.main()
