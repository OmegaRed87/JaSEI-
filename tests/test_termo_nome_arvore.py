"""17/11/2026: o tipo no SEI é só "Termo"; "de Aprovação de Projeto(s)" vai no Nome na árvore (Termos 118–120 da GEREST)."""
import json
import unittest
from pathlib import Path

import sei_preparar as P

BASE = Path(__file__).resolve().parent.parent


class TermoNomeArvoreTests(unittest.TestCase):
    def setUp(self):
        import jasei.redacao as RD
        self.funcs = [P.nome_arvore_da_minuta, RD.nome_arvore_da_minuta]

    def termo(self, texto):
        mod = next(x for x in json.loads((BASE / "modelos/modelos.json").read_text(encoding="utf-8"))["modelos"]
                   if x["id"] == "termo")
        return {"tipo_sei": mod["tipo_sei"], "nome_arvore": mod["nome_arvore"], "texto": texto}

    def test_modelo_usa_o_tipo_termo(self):
        self.assertEqual("Termo", self.termo("")["tipo_sei"])

    def test_catalogo_coletado_do_sei_inclui_termo(self):
        from jasei.redacao import ARQ_TIPOS_DOCUMENTO

        catalogo = BASE / "estado/_tipos_documento.json"
        if not catalogo.is_file():
            catalogo = ARQ_TIPOS_DOCUMENTO
        if not catalogo.is_file():
            self.skipTest("catálogo de tipos do SEI indisponível")
        tipos = json.loads(catalogo.read_text(encoding="utf-8"))["tipos"]
        self.assertIn("Termo", tipos)

    def test_singular_e_plural(self):
        for f in self.funcs:
            self.assertEqual("de Aprovação de Projeto", f(self.termo("TERMO DE APROVAÇÃO DE PROJETO de Drenagem Pluvial")))
            self.assertEqual("de Aprovação de Projetos",
                             f(self.termo("TERMO DE APROVAÇÃO DE PROJETOS de Drenagem e Pavimentação")))

    def test_analise_tecnica_nao_muda(self):
        for f in self.funcs:
            self.assertEqual("Técnica 87/2026", f({"nome_arvore": "Técnica {numero}", "numero_peca": "87/2026"}))


if __name__ == "__main__":
    unittest.main()


class TipoExatoTests(unittest.TestCase):
    """17/11/2026: "Termo" fora da lista curta fez o robô escolher "Extrato do Termo Aditivo ao Contrato"."""

    def pagina(self, textos):
        import asyncio  # noqa: F401

        class Loc:
            def __init__(self, t, visivel=True):
                self.t = t
                self.first = self
                self.visivel = visivel

            def nth(self, k):
                return self

            async def count(self):
                return 1 if self.t is not None else 0

            async def is_visible(self):
                return self.visivel

            async def inner_text(self):
                return self.t

        class Quadro:
            name, url = "ifrVisualizacao", "https://sei/controlador.php?acao=documento_escolher_tipo"

            def locator(self, sel):
                _, _, texto = sel.partition("(")
                alvo = json.loads(texto[:-1])
                if "text-is" in sel:
                    return Loc(alvo if alvo in textos else None)
                return Loc(next((t for t in textos if alvo in t), None))

        return type("Pagina", (), {"frames": [Quadro()]})()

    def test_nao_aceita_tipo_que_so_contem_o_nome(self):
        import asyncio
        self.assertIsNone(asyncio.run(P.link_do_tipo(self.pagina(["Extrato do Termo Aditivo ao Contrato"]), "Termo", 0)))

    def test_aceita_o_tipo_exato(self):
        import asyncio
        self.assertIsNotNone(asyncio.run(P.link_do_tipo(self.pagina(["Termo Aditivo", "Termo"]), "Termo", 0)))

    def test_aceita_tipo_com_apostrofo(self):
        import asyncio
        tipo = "Declaração d'Obra"
        self.assertIsNotNone(asyncio.run(P.link_do_tipo(self.pagina([tipo]), tipo, 0)))

    def test_plural_so_pelo_titulo(self):
        texto = ("TERMO DE APROVAÇÃO DE PROJETO de Drenagem Pluvial...\nA presente aprovação tem validade de 24 meses "
                 "a contar da data de emissão do Termo de Aprovação de Projetos")
        self.assertEqual("de Aprovação de Projeto",
                         P.nome_arvore_da_minuta({"nome_arvore": "de Aprovação de {projetos}", "texto": texto}))



class PrimeiraEscondidaTests(unittest.TestCase):
    def test_pula_a_ocorrencia_escondida(self):
        import asyncio

        class Item:
            def __init__(self, visivel):
                self.visivel = visivel

            async def is_visible(self):
                return self.visivel

            async def inner_text(self):
                return "Termo"

        class Lista:
            itens = [Item(False), Item(True)]

            async def count(self):
                return 2

            def nth(self, k):
                return self.itens[k]

        class Quadro:
            name, url = "ifrVisualizacao", "https://sei/controlador.php?acao=documento_escolher_tipo"

            def locator(self, sel):
                return Lista()

        achado = asyncio.run(P.link_do_tipo(type("Pagina", (), {"frames": [Quadro()]})(), "Termo", 0))
        self.assertIs(Lista.itens[1], achado)
