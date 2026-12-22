import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import sei_caixa as C
import sei_docs as D
import sei_unidades as U

NUM = "26.18.000000001-0"
UN = "SEINFRA/GEREST"
EVENTO = dict(descricao="Processo gerado", unidade=UN, usuario="Ana", data="01/12/2026 09:00")
DOC = dict(id="1", texto="Anexo (1234567)", riscado=False)


class Auditoria(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod in (C, D, U):
            self.enterContext(patch.object(mod, "BASE", self.base))
        self.enterContext(patch.dict(os.environ, SEI_UNIDADE="GEREST"))
        self.enterContext(patch.multiple(C, PAUSA=0, _UNIDADE_ATUAL=UN))
        self.pasta = C.pasta_do_dia() / C.slug(NUM)
        self.dados = self.pasta / "dados.json"
        self.cache = self.base / "cache_docs"
        self.cache.mkdir()
        self.pdf = self.base / "cache_pdf"
        self.pdf.mkdir()
        self.doc = DOC.copy()

    def rodar(self, *args, erro=False):
        async def local(f, *a):
            return f(*a)
        self.enterContext(patch.object(asyncio, "to_thread", local))
        pw, page = MagicMock(), MagicMock(route=AsyncMock(), bring_to_front=AsyncMock())
        pw.__aenter__.return_value.chromium.connect_over_cdp = AsyncMock()
        lista = [dict(numero=NUM, coluna="Recebidos", linha=NUM)]
        with patch.object(sys, "argv", ["sei_caixa.py", "--sem-pdf", *args]), patch.multiple(
                C, async_playwright=lambda: pw, travar=lambda: True, janela_principal=AsyncMock(return_value=page),
                preparar_downloads=AsyncMock(), voltar_controle=AsyncMock(), entrar_na_unidade=AsyncMock(return_value=0),
                detectar_unidade=AsyncMock(return_value=UN), voltar_para_padrao=AsyncMock(), mb_da_aba=lambda: 0,
                listar_com_nova_tentativa=AsyncMock(return_value=lista), erro_de_conexao=lambda e: False,
                abrir_processo=AsyncMock(side_effect=RuntimeError("árvore") if erro else None),
                listar_documentos=AsyncMock(return_value=("9", [self.doc])), ler_relacionados_sei=AsyncMock(return_value=[]),
                detectar_restricao=AsyncMock(return_value="restrito"), ler_andamentos=AsyncMock(return_value=[EVENTO]),
                ler_documento=AsyncMock(return_value=dict(tipo="doc", texto="conteúdo")), fechar_avisos=AsyncMock()):
            return asyncio.run(C.main())

    def test_01_sem_trocar(self):
        self.assertEqual(self.rodar("--unidade", "GERCON", "--sem-trocar", NUM), 0)
        self.assertFalse(json.loads((C.pasta_do_dia() / C.slug(NUM) / "dados.json").read_text())["em_caixa"])
        self.assertFalse(U.estado("_ordem_caixa.json").exists())

    def test_02_erro_no_mesmo_dia(self):
        self.assertEqual(self.rodar(NUM), 0)
        antes = self.dados.read_bytes()
        self.rodar(NUM, erro=True)
        self.assertEqual(self.dados.read_bytes(), antes)
        self.dados.write_text(json.dumps(dict(json.loads(antes), documentos=[])))
        self.assertEqual(self.rodar(NUM), 0)
        self.assertEqual([d["id"] for d in json.loads(self.dados.read_text())["documentos"]], ["1"])

    def test_03_raiz_anterior(self):
        arvore = MagicMock(wait_for_load_state=AsyncMock(), evaluate=AsyncMock(return_value="outro"))
        page = MagicMock(wait_for_load_state=AsyncMock())
        page.locator.return_value = AsyncMock(count=AsyncMock(return_value=1))
        with patch.multiple(C, checar_sessao=MagicMock(), esperar_frame=AsyncMock(return_value=arvore),
                            expandir_pastas=AsyncMock(return_value=[])), self.assertRaisesRegex(RuntimeError, "processo"):
            asyncio.run(C.abrir_processo(page, NUM, {}))

    def test_04_coleta_durante_imagens(self):
        self.rodar(NUM)
        novo = dict(json.loads(self.dados.read_text()), observacao="mais recente")
        with patch.object(C, "gerar_imagens", side_effect=lambda *a, **kw: C.gravar_json_atomico(self.dados, novo)):
            C.mais_imagens(NUM)
        self.assertEqual(json.loads(self.dados.read_text()), novo)

    def test_05_alerta_anterior(self):
        arvore = MagicMock()
        arvore.locator.return_value.first.count = AsyncMock(return_value=1)
        async def troca(page, antes, estado):
            return not estado["alerta_doc"]
        with patch.multiple(C, clicar=AsyncMock(), esperar_troca=troca, procurar=AsyncMock(return_value=None),
                            historico_nos_quadros=AsyncMock(return_value=[EVENTO]), total_do_historico=AsyncMock(return_value=1)):
            self.assertEqual(asyncio.run(C.ler_andamentos(MagicMock(), arvore, {"alerta_doc": "negado"})), [EVENTO])

    def test_06_nota_negativa(self):
        d = dict(nome="Despacho (1234567)", tipo="html", assinado_arvore=False)
        hist = [dict(EVENTO, descricao=t) for t in ("Documento 1234567 não assinado", "Assinado Documento 9999999 sobre 1234567")]
        C.anotar_motivos_documentos(dict(documentos=[d], andamentos=hist))
        self.assertFalse(d["assinado"])

    def test_07_downloads_homonimos(self):
        estado = {"pdfs": {}}
        async def troca(*args):
            estado["pdfs"]["url"] = b"%PDF" + bytes([estado["leitura"]])
            return True
        with patch.multiple(C, clicar=AsyncMock(), esperar_troca=troca, texto_do_frame=AsyncMock(return_value="")), \
                patch.object(asyncio, "sleep", AsyncMock()):
            arquivos = [asyncio.run(C.baixar_um_documento(MagicMock(), MagicMock(),
                        dict(DOC, id=i, texto="A"*80+i), self.base, estado))["arquivo"] for i in ("1", "2")]
        self.assertEqual([Path(a).read_bytes() for a in arquivos], [b"%PDF\x01", b"%PDF\x02"])

    def manifesto(self, t):
        C.gravar_json_atomico(self.pdf / (C.slug(NUM) + ".json"), dict(ids=["1"], gerado_em="2026-12-01", fora={"1": t}))

    def test_08_pdf_ilegivel(self):
        t = dict(tipo="pdf", texto="[Erro ao ler PDF: ilegível]")
        self.manifesto(t)
        with patch.object(C, "ler_documento", AsyncMock(return_value=t)):
            _, textos = asyncio.run(C.obter_textos(None, None, dict(numero=NUM), "", [DOC], {}, False))
        self.assertEqual(textos["1"]["tipo"], "nao_abriu")
        self.assertFalse(C.cache_valido(t))
        self.assertEqual(C.docs_pendentes([DOC]), [DOC])

    def test_09_ocr_interrompido(self):
        with C.fitz.open() as pdf, patch.object(C, "_ocr_pagina", side_effect=["", RuntimeError(), RuntimeError(),
                "de que para com os as em no na ao por se " * 2]):
            pdf.new_page()
            pdf.new_page()
            self.assertEqual(C.ocr_das_paginas(pdf, [0, 1], chave="x")[1], 0)
            self.assertEqual(pdf[0].rotation, 0)
            self.assertIn(1, C.ocr_das_paginas(pdf, [0, 1], chave="x")[0])

    def test_10_pasta_41(self):
        pastas = [f"joinPASTA{i}" for i in range(41)]
        arvore = MagicMock(evaluate=AsyncMock(side_effect=lambda js: pastas[:] if "joinPASTA" in js else ""))
        with patch.object(C, "clicar", AsyncMock(side_effect=lambda loc: pastas.pop(0))):
            self.assertEqual(asyncio.run(C.expandir_pastas(arvore)), ["joinPASTA40"])

    def test_11_remessa_alheia(self):
        outra = dict(EVENTO, unidade="SEINFRA/GERCON", data="20/12/2026 09:00",
                     descricao="Processo remetido pela unidade SEINFRA/DIRPPO")
        r = C.calcular_datas([outra, EVENTO], UN)
        self.assertEqual((r["data_chegada"], r["remetente_unidade"]), (EVENTO["data"], ""))

    def test_12_html_longo(self):
        arq = self.base / "doc.html"
        arq.write_text("<p>início</p>" + '<p style="page-break-before:always">folha</p>' * 300)
        self.assertIsNone(D.html_para_pdf(arq))
        self.assertFalse(arq.with_suffix(".pdf").exists())

    def test_p2_codigo(self):
        self.assertEqual(self.rodar(erro=True), 0)
        self.assertEqual(self.rodar(NUM, "26.18.000000002-0", erro=True), 1)

    def test_p3_sigilo_antes_do_cache(self):
        t = dict(tipo="doc", texto="sigiloso")
        self.manifesto(t)
        C.gravar_json_atomico(self.cache / "1.json", t)
        self.doc["pular"] = "sem acesso"
        for incremental in (True, False):
            _, textos = asyncio.run(C.obter_textos(None, None, dict(numero=NUM), "", [self.doc], {}, False, incremental))
            self.assertEqual(textos["1"]["tipo"], "sem_acesso")

    def test_p11_troca_do_pdf(self):
        with C.fitz.open() as pdf:
            pdf.new_page()
            dados = pdf.tobytes()
        with patch.multiple(C, gerar_pdf_processo=AsyncMock(return_value=dados), dividir_pdf=lambda b: [],
                            mapear_documentos=lambda *a: {"1": dict(tipo="pdf_processo", paginas="1-1", texto="A")}):
            _, textos = asyncio.run(C.obter_textos(None, None, dict(numero=NUM), "", [DOC], {}, True, leve=True))
        docs = C.gravar_documentos(self.pasta, [dict(DOC, interno=True)], textos)
        with patch.object(D, "carregar", return_value=(self.pasta, dict(numero=NUM, documentos=docs))):
            self.assertEqual(D.listar(NUM)["documentos"][0]["via"], "pdf_baixado")
            (self.pdf / (C.slug(NUM) + ".pdf")).write_bytes(dados + b"\n")
            self.assertEqual(D.listar(NUM)["documentos"][0]["via"], "sei")
            self.assertEqual(D.extrair(NUM, 1).get("via"), "sei")

    def test_p12_sem_cdp(self):
        with patch.object(C, "procurar", AsyncMock(return_value=None)), self.assertRaisesRegex(RuntimeError, "pasta"):
            asyncio.run(C.gerar_pdf_processo(None, None, "", {"cdp": None}))

    def test_p15_descarta_depois_de_entregar(self):
        resp = AsyncMock(headers={"content-type": "text/html"})
        route = AsyncMock()
        route.fetch.return_value = resp
        route.fulfill.side_effect = lambda **kw: resp.dispose.assert_not_awaited()
        asyncio.run(C._entregar_anexo({}, route, 0, False))
        route.fulfill.assert_awaited_once_with(response=resp)
        resp.dispose.assert_awaited_once()

    def test_dados_ilegiveis_sao_refeitos(self):
        self.assertEqual(self.rodar(NUM), 0)
        self.dados.write_text("{")
        self.assertEqual(self.rodar(NUM), 0)
        self.assertEqual([d["id"] for d in json.loads(self.dados.read_text())["documentos"]], ["1"])

    def test_cache_de_ocr_ilegivel_recomeca(self):
        arq = C._ocr_arquivo("x")
        arq.parent.mkdir(parents=True, exist_ok=True)
        for ruim in ("{", "[]"):
            arq.write_text(ruim)
            self.assertEqual(C._ocr_feitas("x"), {})
