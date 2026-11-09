"""2026-11-09.7: para_analise.txt com corpo cortado e curtos primeiro; prancha > A3 com texto por linha e 4 recortes."""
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

import fitz
import sei_caixa as C


def doc(ordem, nome, arquivo):
    return {"ordem": ordem, "id": str(ordem), "nome": nome, "tipo": "html", "arquivo": arquivo, "data": "01/01/2026"}


class ParaAnalise(unittest.TestCase):
    def test_corte_marca_e_despacho_cedo(self):
        longo = "\n".join(f"--- página {i} ---\nlinha de relatório número {i} " + "x" * 80 for i in range(1, 601))
        self.assertGreater(len(longo), 60000)
        curto = "Encaminha-se para análise o projeto."
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "documentos").mkdir()
            (pasta / "documentos" / "001_relatorio.txt").write_text(longo, encoding="utf-8")
            (pasta / "documentos" / "002_despacho.txt").write_text(curto, encoding="utf-8")
            reg = {"numero": "1", "unidade": "X", "documentos": [doc(1, "Relatório 1 (111)", "001_relatorio.txt"),
                                                                   doc(2, "Despacho 2 (222)", "002_despacho.txt")], "andamentos": []}
            with patch.object(C, "selecionar_para_analise", return_value=(reg["documentos"], "teste")), \
                    patch.object(C, "gerar_imagens"), patch.object(C, "texto_resumo", return_value="r"):
                C.gravar_processo(pasta, reg)
            linhas = (pasta / "para_analise.txt").read_text(encoding="utf-8").split("\n")
            texto = "\n".join(linhas)
            self.assertLess(len(texto), 30000)
            self.assertIn("[… continua em documentos/001_relatorio.txt, págs.", texto)
            self.assertLess(linhas.index("##### DOCUMENTO 002: Despacho 2 (222), de 01/01/2026"),
                            linhas.index("##### DOCUMENTO 001: Relatório 1 (111), de 01/01/2026"))
            # o índice aponta a linha real (1-based) de cada documento
            for ordem, nome in ((1, "Relatório 1 (111)"), (2, "Despacho 2 (222)")):
                ini = next(l for l in linhas if l.startswith(f"{ordem:03d} {nome} — linha ")).split()[-1]
                self.assertTrue(linhas[int(ini) - 1].startswith(f"##### DOCUMENTO {ordem:03d}"))
            self.assertEqual((pasta / "documentos" / "001_relatorio.txt").read_text(encoding="utf-8"), longo)

    def test_corpo_curto_fica_inteiro(self):
        self.assertEqual(C.cortar_corpo("a\nb", "x.txt"), "a\nb")


def prancha_pdf():
    d = fitz.open()
    pg = d.new_page(width=2300 / 25.4 * 72, height=841 / 25.4 * 72)
    pg.insert_text((100, 200), "ÍNDICE CONTROLE CAPTAÇÃO:", fontsize=30)
    pg.insert_text((900, 200), "0,85", fontsize=30)
    pg.insert_text((100, 400), "Outra linha", fontsize=30)
    return d


class Prancha(unittest.TestCase):
    def test_texto_por_linha(self):
        pg = prancha_pdf()[0]
        self.assertTrue(C.eh_prancha(pg))
        linhas = C.texto_pagina(pg).split("\n")
        self.assertEqual(linhas, ["ÍNDICE CONTROLE CAPTAÇÃO: 0,85", "Outra linha"])

    def test_quatro_recortes(self):
        with tempfile.TemporaryDirectory() as tmp:
            nomes = C.recortes_quadrantes(prancha_pdf()[0], Path(tmp) / "009_img")
            self.assertEqual(nomes, [f"009_img_q{n}.png" for n in range(1, 5)])
            for n in nomes:
                pix = fitz.Pixmap(str(Path(tmp) / n))
                self.assertLessEqual(max(pix.width, pix.height), 1568)

    def test_releitura_do_anexo_sem_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "7.pdf"
            prancha_pdf().save(str(pdf))
            t = {"tipo": "pdf", "texto": "[Desenho/prancha: 1 de 1 folha(s) maiores que A3]\n--- página 1 ---\nM\n2,40",
                 "original": str(pdf)}
            textos = {"7": t}
            with patch.object(C, "BASE", Path(tmp)):
                (Path(tmp) / "cache_docs").mkdir()
                C.reler_pranchas(textos, [{"id": "7", "texto": "Projeto"}], "1")
                self.assertIn("ÍNDICE CONTROLE CAPTAÇÃO: 0,85", textos["7"]["texto"])
                antes = textos["7"]
                C.reler_pranchas(textos, [{"id": "7", "texto": "Projeto"}], "1")   # marca "reagrupado": não repete
                self.assertIs(textos["7"], antes)


if __name__ == "__main__":
    unittest.main()
