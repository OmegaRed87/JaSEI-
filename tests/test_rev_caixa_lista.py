"""Revisão 2026-11-14: lista da caixa lida pela metade não pode virar "saíram da unidade"."""
import asyncio
import os
import unittest
from unittest.mock import patch

import sei_caixa as c


def processos(n, ini=0):
    return [{"numero": f"23.18.00000{ini + i:04d}-1", "linha": ""} for i in range(n)]


class PaginaFalsa:
    """Paginador do SEI de mentira: `paginas` lista os itens de cada página; `falha` decide o que dá errado."""
    url = "https://sei/controlador.php"

    def __init__(self, paginas, some_na=None, nao_troca=False):
        self.paginas, self.atual, self.some_na, self.nao_troca = paginas, 0, some_na, nao_troca
        self.consultas = 0

    async def evaluate(self, js, arg=None):
        if js is c.JS_LISTA:
            return [dict(x) for x in self.paginas[self.atual]]
        self.consultas += 1
        if self.some_na is not None and self.consultas >= self.some_na:
            return None
        return {"seletor": "#pag", "total": len(self.paginas), "atual": self.atual}

    def locator(self, seletor):
        pg = self

        class Sel:
            async def select_option(self, index):
                if not pg.nao_troca:
                    pg.atual = index
        return Sel()

    def expect_navigation(self, timeout=None):
        class Nav:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False
        return Nav()

    async def wait_for_load_state(self, *a, **k):
        pass


def listar(pg):
    with patch.object(c, "PAUSA", 0):
        return asyncio.run(c.listar_caixa(pg, {"alerta": None}, "Recebidos"))


class DuasPaginas(PaginaFalsa):
    """22/12/2026: com duas páginas o SEI não traz o seletor, só a seta da outra página (DIRPPO 163, GERAAM 132)."""

    async def evaluate(self, js, arg=None):
        r = await super().evaluate(js, arg)
        if js is c.JS_PAGINACAO:
            r["seletor"] = "#lnkRecebidosPaginaAnteriorSuperior" if self.atual else "#lnkRecebidosProximaPaginaSuperior"
        return r

    def locator(self, seletor):
        pg = self

        class Seta:
            async def click(self, timeout=None):
                pg.atual += 1 if "Proxima" in seletor else -1

        class Loc:
            first = Seta()
        return Loc()


class ListarCaixaTests(unittest.TestCase):
    def test_duas_paginas_pela_seta(self):
        for inicio in (0, 1):
            with self.subTest(inicio=inicio):
                pg = DuasPaginas([processos(100), processos(63, 100)])
                pg.atual = inicio
                self.assertEqual([x["numero"] for x in processos(163)], [x["numero"] for x in listar(pg)])
                self.assertEqual(pg.atual, 0)

    def test_todas_as_paginas(self):
        pg = PaginaFalsa([processos(100), processos(100, 100), processos(30, 200)])
        self.assertEqual(230, len(listar(pg)))

    def test_aba_em_outra_pagina_mantem_a_ordem(self):
        # 2026-12-02.5: a aba recuperada estava na 3ª página; a 1ª não pode ir para depois dela
        pags = [processos(100), processos(100, 100), processos(100, 200), processos(5, 300)]
        pg = PaginaFalsa(pags)
        pg.atual = 2
        esperado = [x["numero"] for p in pags for x in p]
        self.assertEqual(esperado, [x["numero"] for x in listar(pg)])

    def test_paginador_some_no_meio_levanta_erro(self):
        pg = PaginaFalsa([processos(100), processos(100, 100), processos(30, 200)], some_na=3)
        with self.assertRaises(c.ListaIncompleta):
            listar(pg)

    def test_pagina_nao_trocou_levanta_erro(self):
        pg = PaginaFalsa([processos(100), processos(100, 100)], nao_troca=True)
        with self.assertRaises(c.ListaIncompleta):
            listar(pg)


class ListaConfiavelTests(unittest.TestCase):
    def conferida(self, n):
        return {"ordem": [{"numero": str(i)} for i in range(n)]}

    def test_regras(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEI_ACEITAR_LISTA_MENOR", None)
            self.assertTrue(c.lista_confiavel(400, {}))                    # sem ordem anterior
            self.assertTrue(c.lista_confiavel(0, self.conferida(9)))       # anterior pequena demais para comparar
            self.assertTrue(c.lista_confiavel(360, self.conferida(400)))   # 90 %: aceita
            self.assertFalse(c.lista_confiavel(359, self.conferida(400)))  # menos de 90 %
            self.assertFalse(c.lista_confiavel(100, self.conferida(400)))  # só a 1ª página
            self.assertFalse(c.lista_confiavel(0, self.conferida(400)))    # lista vazia
            self.assertTrue(c.lista_confiavel(500, self.conferida(400)))

    def test_lista_menor_repetida_vale(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEI_ACEITAR_LISTA_MENOR", None)
            self.assertTrue(c.lista_confiavel(503, self.conferida(621), recusada=503))   # DIRPPO 17/12
            self.assertTrue(c.lista_confiavel(500, self.conferida(621), recusada=503))   # ±2 %
            self.assertFalse(c.lista_confiavel(480, self.conferida(621), recusada=503))  # mudou demais
            self.assertFalse(c.lista_confiavel(503, self.conferida(621)))                # 1ª vez recusa
            self.assertFalse(c.lista_confiavel(100, self.conferida(400), recusada=100))  # só a 1ª página, repetida

    def test_total_do_sei_sem_filtro_confirma_queda_grande(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEI_ACEITAR_LISTA_MENOR", None)
            self.assertTrue(c.lista_confiavel(170, self.conferida(353), confirmada=True))   # DIRPPO 22/12
            self.assertFalse(c.lista_confiavel(170, self.conferida(353)))
            self.assertFalse(c.lista_confiavel(0, self.conferida(353), confirmada=True))

    def test_confirma_so_com_total_igual_e_sem_filtro(self):
        for total, lidos, tabela, sem_filtro, esperado in (
                (165, 165, "Recebidos", True, True), (165, 165, "Recebidos", False, False),
                (None, 90, "Recebidos", True, False), (None, 0, "Gerados", True, True), (None, 5, "Gerados", True, False)):
            async def avaliar(page, js, *a, **k):
                return total if js is c.JS_TOTAL_LISTA else sem_filtro
            with self.subTest(total=total, tabela=tabela, sem_filtro=sem_filtro), patch.object(c, "avaliar", avaliar):
                self.assertIs(asyncio.run(c.conferir_total_da_lista(None, tabela, "t", lidos, False)), esperado)

    def test_administrador_forca(self):
        with patch.dict(os.environ, {"SEI_ACEITAR_LISTA_MENOR": "1"}):
            self.assertTrue(c.lista_confiavel(100, self.conferida(400)))


if __name__ == "__main__":
    unittest.main()
