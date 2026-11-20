"""Página do painel (painel/): conferida pela leitura dos arquivos, sem navegador."""
import re
import unittest
from pathlib import Path

import sei_painel as P
import sei_resumo as R

PASTA = Path(__file__).resolve().parent.parent / "painel"


def _ler(nome):
    return (PASTA / nome).read_text(encoding="utf-8")


def _sem_comentarios(texto):
    texto = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    texto = re.sub(r"<!--.*?-->", "", texto, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", linha) for linha in texto.splitlines())


class TestPainelPagina(unittest.TestCase):
    def test_nenhum_endereco_externo(self):
        for nome in ("index.html", "painel.css", "painel.js"):
            texto = _sem_comentarios(_ler(nome))
            for proibido in ("http://", "https://", "//"):
                self.assertNotIn(proibido, texto, f"{nome} tem {proibido}")

    def test_innerhtml_so_com_esc(self):
        js = _sem_comentarios(_ler("painel.js"))
        for proibido in ("insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function"):
            self.assertNotIn(proibido, js)
        for linha in js.splitlines():
            if "innerHTML" in linha:
                self.assertIn("esc(", linha, linha)
        self.assertLessEqual(len(re.findall(r"function esc\(", js)), 1)

    def test_noindex_e_idioma(self):
        h = _ler("index.html")
        self.assertIn('<meta name="robots" content="noindex">', h)
        self.assertIn('lang="pt-BR"', h)

    def test_compativel_com_a_csp(self):
        # CSP default-src 'self': sem <script> ou <style> embutido, sem style= nem on...= na marcação
        h = _ler("index.html")
        self.assertNotIn("<style", h)
        for s in re.findall(r"<script([^>]*)>(.*?)</script>", h, flags=re.S):
            self.assertIn("src=", s[0])
            self.assertEqual(s[1].strip(), "")
        self.assertIsNone(re.search(r"\sstyle=", h))
        self.assertIsNone(re.search(r"\son[a-z]+=", h))
        self.assertNotIn("setAttribute(\"style\"", _ler("painel.js"))

    def test_arquivos_sao_os_que_o_servico_entrega(self):
        self.assertEqual({a.name for a in PASTA.iterdir()}, {n for n in P.ESTATICOS if n})
        for ref in re.findall(r'(?:src|href)="([^"#][^"]*)"', _ler("index.html")):
            self.assertTrue(ref.startswith("/painel/"), ref)
            self.assertIn(ref[len("/painel/"):], P.ESTATICOS, ref)

    def test_rotulos_de_todas_as_etapas(self):
        js = _ler("painel.js")
        for chave in R.ETAPAS:
            self.assertRegex(js, rf"\b{chave}:", chave)


if __name__ == "__main__":
    unittest.main()
