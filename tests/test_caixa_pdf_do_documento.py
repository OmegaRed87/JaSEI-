"""O PDF capturado do SEI tem de ser do documento em leitura (antes, o documento seguinte ficava com o arquivo do
anterior quando este era grande e terminava de chegar atrasado) e a leitura do plano não deixa aba para trás."""
import asyncio
import unittest

import sei_caixa
import sei_plano


class Resposta:
    def __init__(self, url, corpo, tipo="application/pdf"):
        self.url, self.headers, self._corpo, self.solta = url, {"content-type": tipo}, corpo, asyncio.Event()

    async def body(self):
        await self.solta.wait()
        return self._corpo


def estado():
    return {"pdfs": {}, "gerando_pdf": False, "pdf_processo": None}


class PdfDoDocumentoTests(unittest.IsolatedAsyncioTestCase):
    async def test_pdf_atrasado_do_documento_anterior_nao_vale_para_o_seguinte(self):
        e = estado()
        sei_caixa.nova_leitura(e)                                  # documento A
        a = Resposta("https://sei/anexo?id=A", b"%PDF-A")
        chegando = asyncio.ensure_future(sei_caixa.ao_responder(e, a))
        await asyncio.sleep(0)
        sei_caixa.nova_leitura(e)                                  # o robô já passou ao documento B
        a.solta.set()
        await chegando
        self.assertEqual(e["pdfs"], {})
        b = Resposta("https://sei/anexo?id=B", b"%PDF-B")
        b.solta.set()
        await sei_caixa.ao_responder(e, b)
        self.assertEqual(list(e["pdfs"].values()), [b"%PDF-B"])

    async def test_pdf_ja_usado_pedido_de_novo_pelo_visualizador_e_ignorado(self):
        e = estado()
        sei_caixa.nova_leitura(e)
        a = Resposta("https://sei/anexo?id=A", b"%PDF-A")
        a.solta.set()
        await sei_caixa.ao_responder(e, a)
        self.assertEqual(len(e["pdfs"]), 1)
        sei_caixa.nova_leitura(e)                                  # documento B; o A é pedido outra vez
        await sei_caixa.ao_responder(e, a)
        self.assertEqual(e["pdfs"], {})

    async def test_pdf_do_processo_so_vale_se_a_geracao_ja_estava_em_curso(self):
        e = estado()
        sei_caixa.nova_leitura(e)
        doc = Resposta("https://sei/anexo?id=A", b"%PDF-A")
        chegando = asyncio.ensure_future(sei_caixa.ao_responder(e, doc))
        await asyncio.sleep(0)
        e["gerando_pdf"] = True                                    # começou a gerar o PDF do processo
        doc.solta.set()
        await chegando
        self.assertIsNone(e["pdf_processo"])
        gerado = Resposta("https://sei/pdf", b"%PDF-processo")
        gerado.solta.set()
        await sei_caixa.ao_responder(e, gerado)
        self.assertEqual(e["pdf_processo"], b"%PDF-processo")
        html = Resposta("https://sei/pagina", b"<html>", "text/html")
        html.solta.set()
        await sei_caixa.ao_responder(e, html)
        self.assertEqual(e["pdfs"], {})


class AbasDoPlanoTests(unittest.TestCase):
    def test_fecha_sobra_de_leitura_e_poupa_o_login_e_o_sei(self):
        class Aba:
            def __init__(self, url):
                self.url = url
        abas = [Aba("https://claude.ai/settings/usage"), Aba("https://claude.ai/new#settings/usage"),
                Aba("https://claude.ai/login"), Aba("https://sei.goiania.go.gov.br/sei/controlador.php")]
        self.assertEqual([a.url for a in sei_plano.abas_sobrando(abas)],
                         ["https://claude.ai/settings/usage", "https://claude.ai/new#settings/usage"])


if __name__ == "__main__":
    unittest.main()
