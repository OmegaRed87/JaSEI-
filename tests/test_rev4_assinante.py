"""Assinatura (2026-11-16): a sugestão do assinante é procurada só na janela de assinatura. Na barra do topo do SEI
há um link com a matrícula de quem está logado, que só mostra um aviso com o nome; clicar nele deixava o assinante
vazio e o SEI recusava com "Informe um Assinante." (visto no teste real do processo 26.18.000003671-0)."""
import asyncio
import unittest

import sei_preparar as P


class Loc:
    def __init__(self, nome=None):
        self.nome = nome

    @property
    def first(self):
        return self

    async def count(self):
        return 1 if self.nome else 0

    async def is_visible(self):
        return bool(self.nome)


class Quadro:
    def __init__(self, nome, elementos):
        self.name, self.elementos = nome, elementos

    def locator(self, seletor):
        for chave, nome in self.elementos.items():
            if seletor.startswith(chave):
                return Loc(nome)
        return Loc()


class Pagina:
    def __init__(self, quadros):
        self.frames = quadros


TOPO = Quadro("", {"a:has-text": "link do usuário na barra do topo"})
MODAL = Quadro("modal-frame", {"#txtUsuario": "campo", "li a:has-text": "sugestão", "li:has-text": "sugestão",
                               "a:has-text": "sugestão"})


class SugestaoDoAssinante(unittest.TestCase):
    def test_busca_antiga_pegava_o_link_da_barra_do_topo(self):
        achado = asyncio.run(P.procurar(Pagina([TOPO, MODAL]), ["li:has-text('m1')", "a:has-text('m1')"], 1))
        self.assertEqual(achado.nome, "link do usuário na barra do topo")

    def test_sugestao_vem_da_janela_de_assinatura(self):
        achado = asyncio.run(P.sugestao_do_assinante(Pagina([TOPO, MODAL]), "m1", 1))
        self.assertEqual(achado.nome, "sugestão")

    def test_sem_sugestao_na_janela_nao_clica_em_outro_lugar(self):
        so_campo = Quadro("modal-frame", {"#txtUsuario": "campo"})
        self.assertIsNone(asyncio.run(P.sugestao_do_assinante(Pagina([TOPO, so_campo]), "m1", 0)))

    def test_assinante_vazio_para_antes_da_senha(self):
        class Campo:
            async def input_value(self):
                return ""
        with self.assertRaises(P.Parou) as c:
            asyncio.run(P.conferir_assinante(Campo(), "m1"))
        self.assertIn("assinante", str(c.exception))

    def test_campo_escondido_e_achado_mesmo_sem_aparecer(self):
        class Escondido(Loc):
            async def is_visible(self):
                return False
        modal = Quadro("modal-frame", {})
        modal.locator = lambda seletor: Escondido("id do assinante") if seletor == "#hdnIdUsuario" else Loc()
        achado = asyncio.run(P.campo_escondido(Pagina([TOPO, modal]), "#hdnIdUsuario"))
        self.assertEqual(achado.nome, "id do assinante")
        self.assertIsNone(asyncio.run(P.procurar(Pagina([TOPO, modal]), ["#hdnIdUsuario"], 0)))   # o motivo do ajudante

    def test_assinante_escolhido_segue(self):
        class Campo:
            async def input_value(self):
                return "100008913"
        asyncio.run(P.conferir_assinante(Campo(), "m1"))


if __name__ == "__main__":
    unittest.main()
