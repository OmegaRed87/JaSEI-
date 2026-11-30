"""Revisão 2026-11-14: teto de memória nos PDFs capturados, LibreOffice sem órfão, OCR com dpi limitado e dentro do
saldo de tempo da varredura, navegador com prazo e código morto."""
import asyncio
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sei_caixa as c

GRANDE = str((c.MAX_MB_MEMORIA + 1) * 1_000_000)


class Corpo:
    def __init__(self, tamanho, url="https://sei/anexo?id=A"):
        self.url, self.lido = url, False
        self.headers = {"content-type": "application/pdf", "content-length": tamanho}
        self.descartado = False

    async def body(self):
        self.lido = True
        return b"%PDF"

    async def dispose(self):
        self.descartado = True


class Rota:
    def __init__(self, resp):
        self.request = SimpleNamespace(resource_type="document", url="https://sei/anexo?id=A")
        self.resp, self.entregue = resp, None

    async def fetch(self):
        return self.resp

    async def fulfill(self, **k):
        self.entregue = k

    async def continue_(self):
        self.entregue = "continuou"


def estado():
    return {"pdfs": {}, "gerando_pdf": False, "pdf_processo": None, "leitura": 1}


class TetoDeMemoriaTests(unittest.TestCase):
    def test_ao_responder_nao_le_pdf_acima_do_teto(self):
        e, r = estado(), Corpo(GRANDE)
        asyncio.run(c.ao_responder(e, r))
        self.assertFalse(r.lido)
        self.assertEqual({}, e["pdfs"])

    def test_ao_responder_abaixo_do_teto_como_antes(self):
        e, r = estado(), Corpo("1000")
        asyncio.run(c.ao_responder(e, r))
        self.assertEqual([b"%PDF"], list(e["pdfs"].values()))

    def test_ao_rotear_anexo_nao_le_nem_repassa_pdf_acima_do_teto(self):
        e, resp = estado(), Corpo(GRANDE)
        rota = Rota(resp)
        asyncio.run(c.ao_rotear_anexo(e, rota))
        self.assertFalse(resp.lido)
        self.assertEqual({}, e["pdfs"])
        self.assertEqual(c.PAGINA_NO_LUGAR_DO_PDF, rota.entregue.get("body"))   # o Chrome não recebe o PDF gigante

    def test_ao_rotear_anexo_abaixo_do_teto_como_antes(self):
        e, resp = estado(), Corpo("1000")
        rota = Rota(resp)
        asyncio.run(c.ao_rotear_anexo(e, rota))
        self.assertEqual([b"%PDF"], list(e["pdfs"].values()))


class SofficeOrfaoTests(unittest.TestCase):
    def test_timeout_mata_o_grupo_inteiro(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            bin_ = d / "bin"
            bin_.mkdir()
            pid_filho = d / "filho.pid"
            (bin_ / "soffice").write_text(f"#!/bin/sh\nsleep 60 &\necho $! > {pid_filho}\nwait\n")
            (bin_ / "soffice").chmod(0o755)
            with patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
                inicio = time.time()
                with self.assertRaises(subprocess.TimeoutExpired):
                    c._soffice(d / "anexo.rtf", "txt:Text", d, timeout=1)
            self.assertLess(time.time() - inicio, 10)
            pid = int(pid_filho.read_text())
            time.sleep(0.3)
            vivo = Path(f"/proc/{pid}").exists() and "Z" not in Path(f"/proc/{pid}/stat").read_text().split()[2]
            if vivo:
                os.kill(pid, 9)
            self.assertFalse(vivo, "o 'sleep' lançado pelo falso soffice ficou rodando")


class DpiDoOcrTests(unittest.TestCase):
    def test_pagina_comum_200_dpi(self):
        self.assertEqual(200, c.dpi_ocr(SimpleNamespace(width=595, height=842)))        # A4
        self.assertEqual(200, c.dpi_ocr(SimpleNamespace(width=842, height=1191)))       # A3

    def test_foto_grande_fica_abaixo_de_12_megapixels(self):
        r = SimpleNamespace(width=4000, height=3000)                                    # foto de celular sem DPI
        dpi = c.dpi_ocr(r)
        self.assertLessEqual((r.width * dpi / 72) * (r.height * dpi / 72), 12e6)
        self.assertGreater(dpi, 50)


class SaldoDoOcrTests(unittest.TestCase):
    def pdf_escaneado(self):
        doc = c.fitz.open()
        doc.new_page()
        return doc.tobytes()

    def test_pdf_sem_saldo_nao_faz_ocr_e_nao_marca_tentado(self):
        with patch.object(c, "ocr_disponivel", return_value=True), \
                patch.object(c, "ocr_das_paginas", side_effect=AssertionError("OCR sem saldo")) as ocr, \
                patch.object(c, "_OCR_GASTO", [c.OCR_SEGUNDOS_VARREDURA]):
            txt = c.pdf_para_texto(self.pdf_escaneado())
        ocr.assert_not_called()
        self.assertNotIn("OCR tentado", txt)

    def test_pdf_soma_o_tempo_gasto(self):
        def devagar(pdf, indices, segundos=None, chave=None):
            time.sleep(0.2)
            return {}, None
        gasto = [0.0]
        with patch.object(c, "ocr_disponivel", return_value=True), patch.object(c, "ocr_das_paginas", devagar), \
                patch.object(c, "_OCR_GASTO", gasto):
            c.pdf_para_texto(self.pdf_escaneado())
        self.assertGreaterEqual(gasto[0], 0.2)

    def test_imagem_sem_saldo_nao_faz_ocr(self):
        pix = c.fitz.Pixmap(c.fitz.csRGB, c.fitz.IRect(0, 0, 50, 50), False)
        pix.clear_with(200)
        with patch.object(c.shutil, "which", return_value="/usr/bin/tesseract"), \
                patch.object(c, "ocr_das_paginas", side_effect=AssertionError("OCR sem saldo")) as ocr, \
                patch.object(c.subprocess, "run", side_effect=AssertionError("tesseract sem saldo")) as run, \
                patch.object(c, "_OCR_GASTO", [c.OCR_SEGUNDOS_VARREDURA]):
            self.assertEqual("", c.texto_de_escritorio(pix.tobytes("png"), "png"))
        ocr.assert_not_called()
        run.assert_not_called()


class AvaliarComPrazoTests(unittest.TestCase):
    class Presa:
        url = "https://sei/controlador.php"

        async def evaluate(self, js, arg=None):
            await asyncio.sleep(30)

    def test_aba_presa_vira_timeout_tratado_como_conexao(self):
        with self.assertRaises(Exception) as ctx:
            asyncio.run(c.avaliar(self.Presa(), "1", t=0.1))
        with patch.object(c, "rede_ok", return_value=True):
            self.assertTrue(c.erro_de_conexao(ctx.exception))
            # 17/11/2026 17:13: aba morta seguia a varredura e gravava 8 processos vazios por cima dos bons
            self.assertTrue(c.erro_de_conexao(Exception("Locator.count: Target crashed")))
            self.assertTrue(c.erro_de_conexao(Exception("Target page, context or browser has been closed")))
            self.assertFalse(c.erro_de_conexao(Exception("documento sem texto")))

    def test_detectar_unidade_e_lista_nao_travam(self):
        with patch.object(c, "PRAZO_NAVEGADOR", 0.1):
            with self.assertRaises(Exception) as ctx:
                asyncio.run(asyncio.wait_for(c.detectar_unidade(self.Presa()), 5))
            self.assertNotIsInstance(ctx.exception, asyncio.TimeoutError)   # o prazo de fora (5 s) não pode ser o que parou
            with self.assertRaises(Exception) as ctx:
                asyncio.run(asyncio.wait_for(c.listar_caixa(self.Presa(), {"alerta": None}, "Recebidos"), 5))
            self.assertNotIsInstance(ctx.exception, asyncio.TimeoutError)
            r = asyncio.run(asyncio.wait_for(c.texto_do_frame(SimpleNamespace(
                child_frames=[], evaluate=self.Presa().evaluate)), 5))
        self.assertEqual("", r)

    def test_arvore_presa_nao_trava_e_nenhum_evaluate_sem_prazo(self):
        # 17/11/2026: evaluate direto na árvore segurou a varredura 2 h 32 min no 23.18.000002462-7
        with patch.object(c, "PRAZO_NAVEGADOR", 0.1):
            self.assertEqual("", asyncio.run(asyncio.wait_for(c.detectar_restricao(self.Presa()), 5)))
            self.assertIsNone(asyncio.run(asyncio.wait_for(c.detectar_restricao(self.Presa(), incerto=None), 5)))
        fonte = Path(c.__file__).read_text(encoding="utf-8")
        self.assertEqual([], [l for l in fonte.splitlines() if "await" in l and ".evaluate(" in l
                              and "asyncio.wait_for" not in l])

    def test_count_preso_nao_trava(self):
        # 17/11/2026: .count() sem prazo em fechar_avisos segurou a rápida das 15h por 1 h 26 min
        class Loc:
            last = first = property(lambda s: s)

            async def count(self):
                await asyncio.sleep(30)

        aba = SimpleNamespace(locator=lambda sel: Loc())
        with patch.object(c, "PRAZO_NAVEGADOR", 0.1):
            with self.assertRaises(c.TimeoutNavegador):
                asyncio.run(asyncio.wait_for(c.fechar_avisos(aba), 5))
        fonte = Path(c.__file__).read_text(encoding="utf-8")
        self.assertEqual([], [l for l in fonte.splitlines() if "await" in l and ".count()" in l
                              and "asyncio.wait_for" not in l])

    def test_lista_tenta_de_novo_apos_timeout(self):
        # 17/11/2026 13:05: wait_for_load_state na troca de página derrubou a rápida inteira
        chamadas = []

        async def listar(page, estado, tab):
            chamadas.append(tab)
            if len(chamadas) == 1:
                raise c.TimeoutNavegador("Timeout 30000ms exceeded.")
            return [{"numero": "1"}]

        async def recuperar(page, estado):
            chamadas.append("recuperou")

        with patch.object(c, "listar_caixa", listar), patch.object(c, "recuperar_conexao", recuperar), \
                patch.object(c, "rede_ok", return_value=True):
            r = asyncio.run(c.listar_com_nova_tentativa(None, {}, "Recebidos"))
        self.assertEqual([{"numero": "1"}], r)
        self.assertEqual(["Recebidos", "recuperou", "Recebidos"], chamadas)


class CodigoMortoTests(unittest.TestCase):
    def test_seletores_sem_uso_removidos(self):
        self.assertFalse(hasattr(c, "SELETORES_TODOS"))
        self.assertFalse(hasattr(c, "SELETORES_GERAR"))

    def test_docstring_de_obter_textos(self):
        self.assertIn("Processo novo", c.obter_textos.__doc__ or "")


if __name__ == "__main__":
    unittest.main()
