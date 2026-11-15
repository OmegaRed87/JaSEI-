"""Revisão do Diário Oficial: a posição do achado vale no texto original (ligaduras "ﬁ" viram 2 letras no texto
normalizado), palavra hifenizada na quebra de linha é achada e o estado é gravado com nome temporário único."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_dom as D


def edicao():
    pag = ("Decreto 1: " + " ".join(["certiﬁcado e ﬂuxo …"] * 60) + " nomeia FULANO DE TAL.\n"
           "PORTARIA Nº 99/2026 exonera outro servidor. " + "texto " * 100)
    return {"dia": "2026-11-13", "num": 1, "suf": "", "letra": "A", "paginas": [pag],
            "atos": [{"pag": 1, "pos": 0, "titulo": "Decreto 1", "secao": "A"},
                     {"pag": 1, "pos": pag.index("PORTARIA"), "titulo": "Portaria 99/2026", "secao": "B"}]}


class PosicaoTests(unittest.TestCase):
    def test_pesquisa_liga_ao_ato_certo_e_o_trecho_traz_a_palavra(self):
        ach, _ = D.pesquisar("fulano", edicoes=[edicao()])
        self.assertEqual(ach[0]["ato"], "Decreto 1")
        self.assertIn("FULANO", ach[0]["trecho"])

    def test_palavra_chave_liga_ao_ato_certo(self):
        achados = D.atos_das_palavras([edicao()], ["Fulano de Tal"])
        self.assertEqual(list(achados), ["A01"])
        self.assertIn("FULANO DE TAL", achados["A01"]["trecho"])

    def test_palavra_hifenizada_na_quebra_de_linha(self):
        ed = {"dia": "2026-11-13", "num": 1, "letra": "A", "paginas": ["Obras de drena-\ngem urbana no setor."]}
        self.assertEqual(list(D.atos_das_palavras([ed], ["drenagem"])), ["Ap1"])
        self.assertNotEqual(D._achar(D.normalizar("obras de drena-\ngem urbana"), "drenagem")[0], -1)

    def test_hifen_de_verdade_continua(self):
        self.assertNotEqual(D._achar(D.normalizar("Corredor T-7 em obras"), "corredor t-7")[0], -1)


class EstadoTests(unittest.TestCase):
    def test_temporario_com_nome_unico(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "estado.json"
            nomes = []
            original = Path.write_text

            def anota(self, *a, **k):
                nomes.append(self.name)
                return original(self, *a, **k)
            with patch.object(D, "ARQ_ESTADO", arq), patch.object(Path, "write_text", anota):
                D.gravar_estado({"x": 1})
            self.assertEqual(json.loads(arq.read_text(encoding="utf-8")), {"x": 1})
            self.assertIn(str(threading.get_ident()), nomes[0])
            self.assertEqual(list(Path(d).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
