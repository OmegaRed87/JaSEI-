"""2026-11-28.2: prancha > A3 e página de conteúdo gigante não passam pela pypdf (travava 30+ min e passava de 1,2 GB)."""
import unittest
from unittest.mock import patch

import pymupdf
import sei_caixa as C


def pdf_misto():
    doc = pymupdf.open()
    a4 = doc.new_page(width=595, height=842)
    a4.insert_text((72, 72), "Despacho 10/2026 texto do documento com mais de vinte caracteres")
    a1 = doc.new_page(width=2384, height=1684)
    a1.insert_text((72, 72), "PRANCHA 01/01 planta geral com texto suficiente")
    doc.set_toc([[1, "Despacho 10 (11111111)", 1], [1, "Projeto (22222222)", 2]])
    return doc.tobytes()


class PaginasPesadasTests(unittest.TestCase):
    def test_prancha_grande_nao_passa_pela_pypdf(self):
        original = C.PdfReader
        chamadas = []

        class Leitor(original):
            @property
            def pages(self):
                ps = super().pages
                for p in ps:
                    fn = p.extract_text
                    def contar(*a, _fn=fn, _p=p, **k):
                        chamadas.append(float(_p.mediabox.width))
                        return _fn(*a, **k)
                    p.extract_text = contar
                return ps
        with patch.object(C, "PdfReader", Leitor):
            partes = C.dividir_pdf(pdf_misto())
        self.assertIn(595.0, chamadas)                               # a A4 foi para a pypdf
        self.assertNotIn(2384.0, chamadas)                           # a prancha A1 não
        texto = " ".join(str(p) for p in partes)
        self.assertIn("PRANCHA 01/01", texto)

    def test_conteudo_gigante(self):
        doc = pymupdf.open(stream=pdf_misto(), filetype="pdf")
        self.assertFalse(C.conteudo_gigante(doc, 0))
        with patch.object(C, "CONTEUDO_GIGANTE_BYTES", 10):
            self.assertTrue(C.conteudo_gigante(doc, 0))


if __name__ == "__main__":
    unittest.main()
