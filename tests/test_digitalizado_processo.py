"""2026-11-09.6: carimbo do SEI na linha do título, digitalizado no PDF do processo, OCR com orçamento e imagens."""
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa as C

TEXTO = ("O presente ofício encaminha o projeto para análise da unidade e solicita que seja feita a conferência "
         "do orçamento com os preços da tabela de referência para a obra de pavimentação do município. ") * 2
NUMERO = "26.18.000001921-2"


def png_de_texto():
    import fitz
    d = fitz.open()
    d.new_page(width=595, height=842).insert_textbox(fitz.Rect(50, 50, 545, 400), TEXTO, fontsize=14)
    return d[0].get_pixmap(dpi=200).tobytes("png")


def pdf_processo(imagem=False):
    """Ofício (1 página de texto), Anexo X (2 páginas só com carimbo + CamScanner) e Misto (texto + só carimbo)."""
    import fitz
    d, toc, pg_n = fitz.open(), [], 0
    for titulo, paginas in (("Ofício 1 (111)", ["texto"]), ("Anexo X (123)", ["vazia", "vazia"]),
                            ("Misto (456)", ["texto", "vazia"])):
        toc.append([1, titulo, pg_n + 1])
        for tipo in paginas:
            pg_n += 1
            pg = d.new_page(width=595, height=842)
            if tipo == "texto":
                pg.insert_textbox(fitz.Rect(40, 40, 550, 700), TEXTO, fontsize=11)
            else:
                if imagem:
                    pg.insert_image(fitz.Rect(0, 0, 595, 842), stream=png_de_texto())
                pg.insert_text((40, 20), "CamScanner", fontsize=8)
            pg.insert_text((40, 830), f"{titulo}         SEI {NUMERO} / pg. {pg_n}", fontsize=8)
    d.set_toc(toc)
    return d.tobytes()


@unittest.skipUnless(C.PdfReader is not None and C.fitz is not None, "sem pypdf/PyMuPDF")
class DividirTests(unittest.TestCase):
    def setUp(self):
        self.partes = {p["titulo"]: p for p in C.dividir_pdf(pdf_processo())}

    def test_pagina_so_com_carimbo_vira_sem_texto(self):
        p = self.partes["Anexo X (123)"]
        self.assertTrue(p["digitalizado"])
        self.assertEqual(p["texto"].count(C.SEM_TEXTO), 2)
        self.assertNotIn("CamScanner", p["texto"])

    def test_documento_com_texto_nao_muda(self):
        p = self.partes["Ofício 1 (111)"]
        self.assertFalse(p["digitalizado"])
        self.assertNotIn(C.SEM_TEXTO, p["texto"])
        self.assertIn("conferência", p["texto"])
        self.assertNotIn("SEI 26.18", p["texto"])                 # carimbo/título fora do corpo
        self.assertNotIn("Ofício 1 (111)", p["texto"])
        m = self.partes["Misto (456)"]
        self.assertFalse(m["digitalizado"])
        self.assertEqual(m["texto"].count(C.SEM_TEXTO), 1)

    def test_processo_anexado_dois_carimbos(self):
        linha = ("Proposta - Licitatório (2522998)         SEI 23.18.000003006-6 / pg. 134"
                 "Processo 23.18.000003006-6 (2891980)         SEI 22.18.000001250-0 / pg. 1971")
        self.assertEqual(C.limpar_pagina(linha + "\nCamScanner", "Processo 23.18.000003006-6 (2891980)"), C.SEM_TEXTO)
        self.assertEqual(C.limpar_pagina("conforme SEI 26.18.000001921-2 / pg. 3 do processo, ok", ""),
                         "conforme SEI 26.18.000001921-2 / pg. 3 do processo, ok")    # citação no meio da frase fica

    def test_registro_antigo_so_carimbo(self):
        antigo = {"tipo": "pdf_processo", "texto": "--- página 2 do PDF ---\nCamScanner\n"
                  f"Anexo X (123)         SEI {NUMERO} / pg. 2"}
        self.assertTrue(C.so_carimbo(antigo))
        self.assertFalse(C.so_carimbo({"tipo": "pdf_processo", "texto": "--- página 1 do PDF ---\n" + TEXTO}))
        self.assertFalse(C.so_carimbo({"tipo": "pdf_processo", "texto": "--- página 2 do PDF ---\n" + C.SEM_TEXTO}))


class _ComBase(unittest.TestCase):
    imagem = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "cache_pdf").mkdir()
        (self.base / "cache_docs").mkdir()
        dados = pdf_processo(self.imagem)
        (self.base / "cache_pdf" / f"{C.slug(NUMERO)}.pdf").write_bytes(dados)
        self.docs = [{"id": i, "texto": t, "riscado": False}
                     for i, t in (("1", "Ofício 1 (111)"), ("2", "Anexo X (123)"), ("3", "Misto (456)"))]
        self.textos = C.mapear_documentos(self.docs, C.dividir_pdf(dados))
        self.p = patch.object(C, "BASE", self.base)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()


@unittest.skipUnless(C.PdfReader is not None and C.fitz is not None, "sem pypdf/PyMuPDF")
class OrcamentoTests(_ComBase):
    def test_orcamento_zero_nao_faz_ocr_e_deixa_sem_marca(self):
        antes = {i: t["texto"] for i, t in self.textos.items()}
        with patch.object(C, "OCR_SEGUNDOS_PROCESSO", 0), patch.object(C, "ocr_disponivel", lambda: True), \
                patch.object(C, "ocr_das_paginas", side_effect=AssertionError("não devia fazer OCR")):
            C.ler_digitalizados(self.textos, self.docs, NUMERO)
        self.assertEqual({i: t["texto"] for i, t in self.textos.items()}, antes)
        self.assertEqual(self.textos["2"]["tipo"], "digitalizado")
        self.assertNotIn("OCR", self.textos["2"]["texto"])          # fica para a próxima coleta
        self.assertEqual(list((self.base / "cache_docs").iterdir()), [])

    def test_registro_antigo_e_refeito_sem_baixar(self):
        novo = self.textos["2"]["texto"]
        self.textos["2"] = {"tipo": "pdf_processo", "paginas": "2-3", "texto": "\n\n".join(
            f"--- página {n} do PDF ---\nCamScanner\nAnexo X (123)         SEI {NUMERO} / pg. {n}" for n in (2, 3))}
        with patch.object(C, "ocr_disponivel", lambda: False):
            C.ler_digitalizados(self.textos, self.docs, NUMERO)
        self.assertEqual(self.textos["2"]["tipo"], "digitalizado")
        self.assertEqual(self.textos["2"]["texto"], novo)               # igual à divisão nova do PDF
        self.assertTrue((self.base / "cache_docs" / "2.json").exists())
        self.assertFalse(C.so_carimbo(self.textos["2"]))               # não relê de novo na próxima


@unittest.skipUnless(shutil.which("tesseract") and C.PdfReader is not None and C.fitz is not None, "sem tesseract")
class OcrProcessoTests(_ComBase):
    imagem = True

    def test_ocr_das_paginas_vazias_e_sem_loop(self):
        C.ler_digitalizados(self.textos, self.docs, NUMERO)
        t = self.textos["3"]["texto"]
        self.assertIn("[Texto das páginas marcadas (OCR)", t)
        self.assertIn("--- página 5 do PDF (OCR) ---", t)
        self.assertIn("conferência", t.split("página 5 do PDF (OCR)")[1])
        self.assertTrue((self.base / "cache_docs" / "3.json").exists())
        with patch.object(C, "ocr_das_paginas", side_effect=AssertionError("relendo")):
            C.ler_digitalizados(self.textos, self.docs, NUMERO)       # marca persiste: não lê de novo


class ImagensTests(unittest.TestCase):
    def test_misto_paginas_vazias_primeiro(self):
        corpo = "\n\n".join(f"--- página {n} do PDF ---\n" + (C.SEM_TEXTO if n in (12, 14) else TEXTO)
                            for n in range(1, 15))
        corpo = corpo.replace(f"--- página 13 do PDF ---\n{TEXTO}", "--- página 13 do PDF (OCR) ---\nlido")
        self.assertEqual(C.paginas_para_imagem(list(range(14)), corpo), [11, 12, 13, 0, 1, 2, 3, 4])

    def test_sem_marcas_mantem_ordem(self):
        self.assertEqual(C.paginas_para_imagem(list(range(20, 30)), TEXTO), list(range(20, 28)))


if __name__ == "__main__":
    unittest.main()
