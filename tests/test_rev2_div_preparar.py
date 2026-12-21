"""Revisão 2 (sei_preparar): nível de acesso desconhecido para; espera o documento abrir antes de ler;
confere o editor e o nome na árvore no próprio documento. Tudo com objetos falsos (nada de SEI nem Chrome)."""
import asyncio
import unittest
from unittest.mock import patch

import sei_caixa
import sei_preparar as P


_DORMIR = asyncio.sleep


def rodar(c):
    return asyncio.run(c)


class Pare(Exception):
    pass


class NivelTests(unittest.TestCase):
    def test_nivel_desconhecido_para_sem_tocar_na_pagina(self):
        with self.assertRaises(P.Parou) as c:
            rodar(P.marcar_nivel(None, "Reservado"))
        self.assertIn("Reservado", str(c.exception))

    def test_variacao_de_maiusculas_e_acentos(self):
        vistos = []

        class Loc:
            first = property(lambda s: s)

            async def count(self):
                return 1

            async def click(self, timeout=0):
                pass

            async def is_checked(self):
                return True

        class Frame:
            def locator(self, sel):
                vistos.append(sel)
                return Loc()

        class Page:
            frames = [Frame()]
        rodar(P.marcar_nivel(Page(), "restrito"))
        rodar(P.marcar_nivel(Page(), "PUBLICO"))
        self.assertIn("#optRestrito", vistos[0])
        self.assertTrue(any("#optPublico" in v for v in vistos[1:]))


class OrdemTests(unittest.TestCase):
    """O documento só é lido depois que o quadro troca (esperar_troca)."""

    def setUp(self):
        self.log = []
        log = self.log

        async def clicar(_):
            log.append("clicar")

        async def esperar(page, antes, estado, timeout=0):
            log.append("esperar_troca")
            return self.troca

        async def vazio(*a, **k):
            return None

        async def docs(arvore, numero):
            return "123", [{"id": "55", "texto": "Despacho 1/2026 (12345678)"}]

        class Arvore:
            def locator(self, sel):
                return sel
        self.troca = object()
        self.arvore = Arvore()

        async def abrir(*a, **k):
            return self.arvore
        self.patches = [patch.object(P, "_conferir_raiz", vazio), patch.object(P, "clicar", clicar),
                        patch.object(sei_caixa, "esperar_troca", esperar),
                        patch.object(sei_caixa, "urls_vis", lambda p: ["a", "b"]),
                        patch.object(P, "voltar_controle", vazio), patch.object(P, "abrir_processo", abrir),
                        patch.object(sei_caixa, "listar_documentos", docs), patch.object(P, "etapa", lambda t: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_assinar_conta_assinaturas_so_depois_da_troca(self):
        async def contar(page, f):
            self.log.append("contar")
            raise Pare()
        with patch.object(P, "contar_assinaturas", contar), patch.object(P.asyncio, "sleep", lambda s: _DORMIR(0)):
            with self.assertRaises(Pare):
                rodar(P.assinar_documento(object(), {}, "26.18.000000001-0", "12345678", {}))
        self.assertEqual(self.log, ["clicar", "esperar_troca", "contar"])

    def test_editar_le_assinaturas_so_depois_da_troca(self):
        async def assinantes(page, f):
            self.log.append("assinantes")
            return ["Fulano"]
        with patch.object(P, "assinantes_no_documento", assinantes), \
                patch.object(P.asyncio, "sleep", lambda s: _DORMIR(0)):
            with self.assertRaises(P.Parou) as c:
                rodar(P.editar_documento(object(), {}, "26.18.000000001-0", "12345678", []))
        self.assertEqual(self.log, ["clicar", "esperar_troca", "assinantes"])
        self.assertIn("já está assinado", str(c.exception))

    def test_documento_que_nao_abre_para(self):
        self.troca = None
        with patch.object(P.asyncio, "sleep", lambda s: _DORMIR(0)):
            with self.assertRaises(P.Parou) as c:
                rodar(P.editar_documento(object(), {}, "26.18.000000001-0", "12345678", []))
        self.assertIn("não abriu", str(c.exception))


class EditorDoDocumentoTests(unittest.TestCase):
    class Editor:
        def __init__(self, titulo, corpo):
            self.titulo, self.corpo = titulo, corpo

        async def title(self):
            return self.titulo

        async def evaluate(self, js, *a):
            return self.corpo

    def test_editor_de_outro_documento_para(self):
        with self.assertRaises(P.Parou):
            rodar(P.conferir_editor(self.Editor("SEI - 111111 - Despacho", "texto 111111"), "12345678"))

    def test_editor_do_documento_pedido_passa(self):
        rodar(P.conferir_editor(self.Editor("SEI - 12345678 - Despacho", ""), "12345678"))
        rodar(P.conferir_editor(self.Editor("SEI - Despacho", "Despacho 1/2026 (12345678)"), "12345678"))

    def test_sem_numero_para_comparar_segue_como_antes(self):
        rodar(P.conferir_editor(self.Editor("SEI - Editor", "texto sem número"), "12345678"))   # nada a comparar
        rodar(P.conferir_editor(self.Editor("SEI - 12345678", "12345678"), ""))                 # pedido sem número SEI


class DialogoDoEditorAntigoTests(unittest.TestCase):
    """Caminho do editor antigo: aceitava qualquer aviso sozinho (inclusive "documento já assinado")."""

    class Dialogo:
        def __init__(self, tipo, texto=""):
            self.type, self.message, self.feito = tipo, texto, None

        async def accept(self):
            self.feito = "aceito"

        async def dismiss(self):
            self.feito = "recusado"

    def _tratar(self, d):
        estado = {"alerta_doc": None}

        async def corre():
            P.dialogo_do_editor_antigo(d, estado)
            await asyncio.sleep(0)
        rodar(corre())
        return estado

    def test_aviso_de_sair_da_pagina_e_aceito(self):
        d = self.Dialogo("beforeunload")
        self.assertIsNone(self._tratar(d)["alerta_doc"])
        self.assertEqual(d.feito, "aceito")

    def test_aviso_de_documento_assinado_e_recusado_e_guardado(self):
        d = self.Dialogo("confirm", "Este documento já foi assinado. Se for editado perderá a assinatura.")
        estado = self._tratar(d)
        self.assertEqual(d.feito, "recusado")
        self.assertIn("já foi assinado", estado["alerta_doc"])


class NomeNaArvoreTests(unittest.TestCase):
    def pagina(self, textos):
        class Loc:
            def __init__(self, t):
                self.t = t

            async def inner_text(self, timeout=0):
                return self.t

        class Frame:
            name = "ifrArvore"

            def locator(self, sel):
                return Loc(textos.get(sel, textos["body"]))

        class Page:
            frames = [Frame()]
        return Page()

    def test_nome_em_outro_documento_nao_conta(self):
        page = self.pagina({"body": "Análise Técnica 87/2026 (111)\nDespacho (12345678)", "#anchor55": "Despacho (12345678)"})
        self.assertFalse(rodar(P.nome_no_documento(page, "55", "87/2026")))

    def test_nome_no_documento_alterado(self):
        page = self.pagina({"body": "x", "#anchor55": "Análise Técnica 87/2026 (12345678)"})
        self.assertTrue(rodar(P.nome_no_documento(page, "55", "87/2026")))


if __name__ == "__main__":
    unittest.main()
