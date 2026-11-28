"""2026-11-18.1: completa que cai no meio retoma sem reabrir o que já leu; aba inchada ou travada vira aba nova."""
import asyncio
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import sei_caixa as C


class RetomadaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dia = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lidos_ida_e_volta_e_formato_anterior(self):
        self.assertEqual(C.ler_lidos_na_completa(self.dia), set())
        numero = "26.18.000002046-6"
        C.gravar_lidos_na_completa(self.dia, {numero})
        self.assertEqual(C.ler_lidos_na_completa(self.dia), {numero})
        self.assertEqual(C.ler_lidos_na_completa(self.dia, com_ordem=True), ({numero}, None))
        ordem = [{"numero": numero, "coluna": "Recebidos"}]
        C.gravar_lidos_na_completa(self.dia, {numero}, ordem)
        self.assertEqual(C.ler_lidos_na_completa(self.dia, com_ordem=True), ({numero}, ordem))

    def test_retomada_reabre_apenas_quem_mudou_desde_a_tentativa_anterior(self):
        a, b = "26.18.000002046-6", "23.24.000029586-5"
        antes = [{"numero": n, "coluna": "Recebidos"} for n in (a, b)]
        depois = [antes[0], {"numero": b, "coluna": "Gerados"}]
        C.gravar_lidos_na_completa(self.dia, {a, b}, antes)
        mudaram = {C.so_digitos(a)}  # mudou antes da primeira tentativa, quando já foi lido
        self.assertEqual(C.retomar_lidos_na_completa(self.dia, depois, mudaram), {a})
        self.assertIn(C.so_digitos(b), mudaram)
        self.assertEqual(C.ler_lidos_na_completa(self.dia, com_ordem=True), ({a}, depois))

    def test_pasta_da_noite_permanece_a_mesma_depois_da_meia_noite(self):
        noite = date(2026, 11, 29)
        with patch.object(C.sei_unidades, "raiz", return_value=self.dia), \
                patch.object(C, "date", wraps=date) as relogio:
            relogio.today.return_value = date(2026, 11, 30)
            self.assertEqual(C.pasta_do_dia(noite), self.dia / "caixa" / "2026-11-29")
            self.assertEqual(C.pasta_do_dia(), self.dia / "caixa" / "2026-11-30")

    def test_retomar_mantem_a_leitura_de_hoje(self):
        pasta = self.dia / "proc"
        pasta.mkdir()
        (pasta / "dados.json").write_text(json.dumps({
            "numero": "26.18.000002046-6", "houve_andamento": True, "andamento_status": "6 novo(s) andamento(s)",
            "andamentos": [{"descricao": "x"}], "atribuido_a": "m1", "documentos": [{"tipo": "texto"}]}))
        reg = {"numero": "26.18.000002046-6", "unidade": "SEINFRA/GEREST", "coluna": "Recebidos",
               "atribuido_a": "m2", "marcadores": [], "restrito": False}
        C.retomar_sem_abrir(reg, pasta)
        self.assertTrue(reg["houve_andamento"])
        self.assertEqual(reg["andamento_status"], "6 novo(s) andamento(s)")
        self.assertEqual(reg["atribuido_a"], "m2")          # a lista da caixa manda no que pode ter mudado
        self.assertEqual(len(reg["andamentos"]), 1)


class AbaTests(unittest.TestCase):
    def test_aba_presa(self):
        self.assertTrue(C.aba_presa(C.TimeoutNavegador("Timeout 30000ms exceeded: o navegador não respondeu")))
        self.assertTrue(C.aba_presa(Exception("Page.goto: Timeout 60000ms exceeded.")))
        self.assertFalse(C.aba_presa(Exception("net::ERR_CONNECTION_RESET")))

    def test_mb_da_aba_nao_quebra(self):
        self.assertIsInstance(C.mb_da_aba(), int)

    def _paginas(self, falha_goto=False):
        log = []

        class Pg:
            def __init__(self, nome, ctx):
                self.nome, self.context = nome, ctx

            async def goto(self, url, **k):
                if falha_goto:
                    raise C.TimeoutNavegador("Timeout 60000ms exceeded.")
                log.append(("goto", self.nome, url))

            async def close(self):
                log.append(("close", self.nome))

            async def bring_to_front(self):
                pass

        class Ctx:
            async def new_page(self):
                return Pg("nova", self)

        return Pg("velha", Ctx()), log

    def test_trocar_aba(self):
        velha, log = self._paginas()
        preparadas = []

        async def preparar(p):
            preparadas.append(p.nome)

        nova = asyncio.run(C.trocar_aba(velha, preparar))
        self.assertEqual(nova.nome, "nova")
        self.assertEqual(preparadas, ["nova"])
        self.assertIn(("goto", "nova", C.URL_INICIAL), log)
        self.assertIn(("close", "velha"), log)

    def test_trocar_aba_sem_conseguir_fica_com_a_velha(self):
        velha, log = self._paginas(falha_goto=True)

        async def preparar(p):
            pass

        self.assertIs(asyncio.run(C.trocar_aba(velha, preparar)), velha)
        self.assertNotIn(("close", "velha"), log)


if __name__ == "__main__":
    unittest.main()
