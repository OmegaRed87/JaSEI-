"""2026-11-07: anexos Word/Excel/imagem lidos pelo coletor (LibreOffice Writer + Tesseract)."""
import io
import sys
import types
import unittest
import zipfile

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa as C


def zip_com(nome):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(nome, "x")
    return b.getvalue()


class FormatoTests(unittest.TestCase):
    def test_office_pelo_conteudo_sem_tipo(self):
        self.assertEqual(C.formato_arquivo(zip_com("word/document.xml")), "docx")
        self.assertEqual(C.formato_arquivo(zip_com("xl/workbook.xml")), "xlsx")
        self.assertEqual(C.formato_arquivo(zip_com("outro.txt")), "zip")
        self.assertEqual(C.formato_arquivo(b"\xd0\xcf\x11\xe0" + "WordDocument".encode("utf-16-le")), "doc")
        self.assertEqual(C.formato_arquivo(b"\xd0\xcf\x11\xe0" + b"\x00" * 50), "xls")

    def test_anexo_antigo_nao_lido_e_relido_uma_vez(self):
        antigo = {"tipo": "nao_lido", "formato": "docx", "motivo": "formato não legível (docx, x): abrir no SEI"}
        self.assertFalse(C.cache_valido(antigo))
        self.assertTrue(C.cache_valido({**antigo, "leitor_novo_tentado": True}))
        self.assertTrue(C.cache_valido({"tipo": "xlsx", "texto": "[Planilha]"}))


if __name__ == "__main__":
    unittest.main()
