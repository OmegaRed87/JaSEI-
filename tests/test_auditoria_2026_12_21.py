"""Auditoria de 21/12/2026: lista cortada, clique único, interessado homônimo, DWG repetido e releitura das cotas."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import sei_caixa as c
import sei_preparar as p
from test_rev_caixa_lista import PaginaFalsa, listar, processos


class UmaPagina(PaginaFalsa):
    """Sem paginador: o SEI mostra só a primeira página. `total` é o que a legenda informa."""

    def __init__(self, itens, total):
        super().__init__([itens])
        self.total = total

    async def evaluate(self, js, arg=None):
        if js is c.JS_TOTAL_LISTA:
            return self.total
        if js is c.JS_MOLDURA_LISTA:
            return "<caption>moldura</caption>"
        return None if js is c.JS_PAGINACAO else await super().evaluate(js, arg)


class ListaCortada(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(c, "BASE", self.base))

    def test_total_do_sei_maior_que_o_lido_interrompe(self):
        with self.assertRaisesRegex(c.ListaIncompleta, "li 100 de 346"):
            listar(UmaPagina(processos(100), 346))

    def test_lista_cortada_tambem_guarda_a_tela(self):
        with self.assertRaises(c.ListaIncompleta):
            listar(UmaPagina(processos(100), 163))
        self.assertTrue(list((self.base / "diagnostico").glob("lista_*_Recebidos.html")))

    def test_diferenca_pequena_durante_a_leitura_passa(self):
        self.assertEqual(len(listar(UmaPagina(processos(98), 100))), 98)

    def test_pagina_cheia_sem_paginador_guarda_a_tela_e_segue(self):
        for total in (100, None):
            with self.subTest(total=total):
                self.assertEqual(len(listar(UmaPagina(processos(100), total))), 100)
                self.assertIn("moldura", next((self.base / "diagnostico").glob("lista_*_Recebidos.html")).read_text())

    def test_lista_comum_nao_gera_diagnostico(self):
        listar(UmaPagina(processos(37), None))
        self.assertFalse((self.base / "diagnostico").exists())


class Botao:
    def __init__(self, *, ensaio=None, clique=None, js=None):
        self.erros = {"ensaio": ensaio, "clique": clique, "js": js}
        self.feitos = []

    async def _fazer(self, qual):
        self.feitos.append(qual)
        if self.erros[qual]:
            raise self.erros[qual]

    async def click(self, timeout=0, trial=False):
        await self._fazer("ensaio" if trial else "clique")

    async def evaluate(self, js, arg=None):
        await self._fazer("js")


class CliqueUnico(unittest.TestCase):
    def test_nunca_saem_dois_cliques(self):
        lento = TimeoutError("Timeout")
        for botao, feitos, falha in (
                (Botao(), ["ensaio", "clique"], False),
                (Botao(clique=lento), ["ensaio", "clique"], True),
                (Botao(ensaio=lento), ["ensaio", "js"], False),
                (Botao(ensaio=lento, js=lento), ["ensaio", "js"], True)):
            with self.subTest(feitos=feitos, falha=falha):
                if falha:
                    with self.assertRaisesRegex(p.Parou, "confira no SEI antes de repetir"):
                        asyncio.run(p.clicar_para_gravar(botao))
                else:
                    asyncio.run(p.clicar_para_gravar(botao))
                self.assertEqual(botao.feitos, feitos)


class Interessado(unittest.TestCase):
    def escolher(self, nome, sugestoes):
        lista = Mock(all_inner_texts=AsyncMock(return_value=sugestoes), nth=lambda k: sugestoes[k])
        page = Mock(frames=[Mock(locator=lambda sel: lista)])
        with patch.object(p, "procurar", AsyncMock(return_value=lista if sugestoes else None)):
            return asyncio.run(p.sugestao_do_interessado(page, nome))

    def test_so_aceita_nome_exato_e_unico(self):
        certo = "JOÃO DA SILVA (joao@exemplo)"
        self.assertEqual(self.escolher("João da Silva", ["João da Silva Neto", certo]), (certo, ""))
        for sugestoes, motivo in (([certo, "João da Silva (outro@exemplo)"], "há 2 interessados"),
                                  (["João da Silva Neto"], "nome exato"), ([], "não está cadastrado")):
            with self.subTest(sugestoes=sugestoes):
                opcao, aviso = self.escolher("João da Silva", sugestoes)
                self.assertIsNone(opcao)
                self.assertIn(motivo, aviso)


class PadraoNaArvore(unittest.TestCase):
    def test_arvore_ilegivel_nao_inclui_outro_dwg(self):
        chave = next(iter(p.PADROES_SEINFRA))
        for leitura in ({"side_effect": TimeoutError("x")}, {"return_value": []}):
            with self.subTest(**leitura), patch.object(p, "incluir_externo", AsyncMock()) as incluir:
                with self.assertRaisesRegex(p.Parou, "árvore"):
                    asyncio.run(p.juntar_padroes(None, {}, "1", f"Veja {{PADRAO:{chave}}}",
                                                 Mock(evaluate=AsyncMock(**leitura))))
                incluir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
