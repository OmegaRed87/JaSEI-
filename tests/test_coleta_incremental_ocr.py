"""Integra a coleta, o roteiro de análise, o comparativo e a leitura de cartões usando autos fictícios."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_caixa as C
import sei_resumo as R
import sei_unidades as U


NUMERO = "26.18.000000001-0"
UNIDADE = "SEINFRA/GEREST"
HISTORICO = [{"descricao": "Gerado documento 1111111", "usuario": "m111",
              "unidade": UNIDADE, "data": "17/12/2026 09:30"}]
DOC = {"id": "1", "texto": "Anexo (1111111)", "riscado": False}
LEITURA = "O prazo de entrega termina em 22 de dezembro."
ANTIGA = {"pedido": "Análise anterior", "analisado_em": "2026-12-17T10:30", "profundidade": "completa"}


class ColetaIncremental(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for modulo in (U, C, R):
            self.enterContext(patch.object(modulo, "BASE", self.base))
        self.enterContext(U.usar("GEREST"))
        for nome in ("cache_pdf", "cache_docs", "estado"):
            (self.base / nome).mkdir()
        self.antiga, self.hoje, self.seguinte = [self.base / "caixa" / f"2026-12-{dia}" / C.slug(NUMERO)
                                                for dia in (17, 18, 19)]
        self.estado = self.base / "estado" / (C.slug(NUMERO) + ".json")
        self.enterContext(patch.object(C, "gerar_imagens"))
        self.enterContext(patch("sei_servidor.arquivo_busca", return_value=None))
        self.enterContext(patch.object(C, "_OCR_GASTO", [0.0]))
        self.enterContext(patch.object(C, "_OCR_PROCESSO", [0.0]))
        self.enterContext(patch.object(C, "ocr_disponivel", return_value=True))

    def preparar(self, tipo, texto, *, pendente=False, pasta=None):
        pasta = pasta or self.antiga
        docs = C.gravar_documentos(pasta, [DOC], {"1": {"tipo": tipo, "texto": texto}})
        dados = {"numero": NUMERO, "em_caixa": True, "coletado_em": "2026-12-17T10:00",
                 "unidade": UNIDADE, "documentos": docs, "andamentos": HISTORICO, "leitura_pendente": pendente}
        C.gravar_json_atomico(pasta / "dados.json", dados)
        C.gravar_json_atomico(pasta / "analise.json", {**ANTIGA, "versoes_texto": R.versoes_texto(dados)})
        C.gravar_json_atomico(self.estado, {"numero": NUMERO, "pasta": str(pasta), "em_caixa": True,
                                           "ids": ["1"], "chaves": C.chaves_andamentos(HISTORICO),
                                           "coletado_em": dados["coletado_em"]})
        return dados

    def coletar(self, tipo, texto, *, novo=False):
        docs, textos = [dict(DOC)], {"1": {"tipo": tipo, "texto": texto}}
        if novo:
            docs.append({**DOC, "id": "2", "texto": "Outro anexo (2222222)"})
            textos["2"] = {"tipo": "html", "texto": "Por favor, analisar."}
        reg = {"numero": NUMERO, "unidade": UNIDADE, "em_caixa": True, "coletado_em": "2026-12-18T11:00"}
        for nome, retorno in (("abrir_processo", None), ("listar_documentos", ("raiz", docs)),
                              ("ler_relacionados_sei", []), ("detectar_restricao", None),
                              ("ler_andamentos", HISTORICO), ("fechar_avisos", None),
                              ("obter_textos", (None, textos))):
            self.enterContext(patch.object(C, nome, AsyncMock(return_value=retorno)))
        asyncio.run(C.coletar_processo(None, reg, {}, self.hoje, True))
        C.pos_coleta(reg, self.hoje, UNIDADE)
        self.assertNotIn("Erro na coleta", reg.get("observacao", ""))
        return reg

    def reaproveitar(self, reg):
        copia = {"numero": NUMERO, "unidade": UNIDADE, "em_caixa": True, "listado_em": "2026-12-19T12:00"}
        C.reaproveitar_sem_abrir(copia, self.seguinte, (self.hoje, reg, 3, reg["coletado_em"]))
        C.pos_coleta(copia, self.seguinte, UNIDADE)
        self.assertNotIn("Erro na coleta", copia.get("observacao", ""))
        return copia

    def test_documento_recuperado_reabre_leitura_e_nao_some_na_rodada_seguinte(self):
        self.preparar("nao_abriu", "[não abriu]")
        reg = self.coletar("html", LEITURA)
        self.assertFalse(reg["houve_andamento"])
        self.assertEqual(reg["documentos_recuperados"], ["1"])
        self.assertFalse(R.tem_analise(self.hoje))
        self.assertTrue(R.carregar(NUMERO)[2]["_anterior"])
        self.assertEqual(len(R.versoes_texto(reg)["1"]), 64)
        C.comparar_com_anterior(self.hoje.parent, [reg])
        item, = R.ler_json(self.hoje.parent / "_novidades.json")["com_andamento"]
        self.assertIn("texto recuperado", item["novidade"])
        seguinte = self.reaproveitar(reg)
        self.assertNotIn("documentos_recuperados", seguinte)
        for pasta in (self.hoje, self.seguinte):
            aviso = (pasta / "para_analise.txt").read_text()
            self.assertIn("atualize a cobertura", aviso)
            self.assertIn(LEITURA, aviso)
            self.assertFalse(R.tem_analise(pasta))
        C.gravar_json_atomico(self.seguinte / "analise.json",
                              {**ANTIGA, "pedido": "Prazo atualizado", "versoes_texto": R.versoes_texto(seguinte)})
        self.assertTrue(R.tem_analise(self.seguinte))
        self.assertNotIn("_anterior", R.carregar(NUMERO)[2])

    def test_ocr_com_novo_texto_no_mesmo_dia_preserva_a_versao_original(self):
        self.preparar("pdf", "[OCR parou na página 2 de 3]\nPrimeira página.", pendente=True, pasta=self.hoje)
        reg = self.coletar("pdf", "Primeira página.\n" + LEITURA)
        self.assertEqual(reg["documentos_recuperados"], ["1"])
        self.assertEqual((self.hoje / "analise.json").read_bytes(), (self.hoje / "analise_anterior.json").read_bytes())
        self.assertFalse(R.tem_analise(self.hoje))
        self.assertEqual(R.leitura_de(R.carregar(NUMERO)[2]), "parcial")

    def test_mudar_so_o_aviso_de_ocr_nao_dispara_nova_analise(self):
        self.preparar("pdf", "[OCR parou na página 2 de 4]\n" + LEITURA, pendente=True)
        reg = self.coletar("pdf", "[OCR parou na página 3 de 4]\n" + LEITURA)
        self.assertNotIn("documentos_recuperados", reg)
        self.assertFalse((self.hoje / "analise_anterior.json").exists())
        self.assertTrue(R.tem_analise(self.hoje))

    def test_novo_id_nao_se_perde_quando_tambem_ha_releitura(self):
        self.preparar("nao_abriu", "[não abriu]")
        reg = self.coletar("html", LEITURA, novo=True)
        self.assertTrue(reg["houve_andamento"])
        self.assertEqual(reg["novidades_analise"]["ids_novos"], ["2"])
        roteiro = (self.hoje / "para_analise.txt").read_text()
        self.assertIn("Documentos novos", roteiro)
        self.assertIn("atualize a cobertura", roteiro)

    def test_complemento_entre_unidades_usa_a_coleta_da_analise(self):
        self.preparar("html", "Texto antigo")
        andamentos = [{"descricao": "Novo encaminhamento", "unidade": UNIDADE,
                       "data": "18/12/2026 13:30", "usuario": "m222"}] + HISTORICO
        chaves = C.chaves_andamentos(andamentos)
        C.gravar_json_atomico(self.estado, {"numero": NUMERO, "pasta": str(self.hoje), "em_caixa": True,
                                            "ids": ["1", "2"], "chaves": chaves})
        with U.usar("GERCON"):
            destino = U.raiz() / "caixa" / "2026-12-19" / C.slug(NUMERO)
            nov = C.analise_de_outra_unidade(NUMERO, chaves, ["1", "2"], [DOC, {"id": "2"}], destino)
        self.assertEqual(nov["ids_novos"], ["2"])
        self.assertEqual(nov["andamentos"], ["Novo encaminhamento"])

    @unittest.skipIf(C.fitz is None, "sem PyMuPDF")
    def test_pdf_do_processo_retoma_apos_pagina_em_branco_sem_repetir_ocr(self):
        with C.fitz.open() as pdf:
            pdf.new_page()
            pdf.new_page()
            pdf.save(self.base / "cache_pdf" / f"{C.slug(NUMERO)}.pdf")
        texto = "\n\n".join(f"--- página {i} do PDF ---\n{C.SEM_TEXTO}" for i in (1, 2))
        textos = {"1": {"tipo": "digitalizado", "texto": texto, "paginas": "1-2"}}
        self.enterContext(patch.object(C, "OCR_PAGINAS", 1))
        paginas = []

        def ocr(pagina):
            paginas.append(pagina.number)
            return LEITURA if pagina.number == 1 else ""

        self.enterContext(patch.object(C, "_ocr_pagina", ocr))
        C.ler_digitalizados(textos, [DOC], NUMERO)
        docs = C.gravar_documentos(self.hoje, [DOC], textos)
        self.assertTrue(C.tem_ocr_local_pendente(docs, NUMERO))
        self.assertFalse(R.versoes_texto({"documentos": docs}))
        paginas.clear()
        C.ler_digitalizados(textos, [DOC], NUMERO)
        self.assertEqual(set(paginas), {1})
        docs = C.gravar_documentos(self.hoje, [DOC], textos)
        self.assertFalse(C.tem_ocr_local_pendente(docs, NUMERO))
        self.assertIn(LEITURA, textos["1"]["texto"])
        self.assertTrue(R.versoes_texto({"documentos": docs}))

    def escaneado(self, pendente):
        """Coleta com um PDF do processo de duas páginas, a segunda escaneada."""
        import fitz
        with fitz.open() as pdf:
            pdf.new_page(), pdf.new_page()
            pdf.save(self.base / "cache_pdf" / (C.slug(NUMERO) + ".pdf"))
        texto = f"--- página 1 do PDF ---\n{LEITURA * 6}\n\n--- página 2 do PDF ---\n{C.SEM_TEXTO}"
        C.gravar_json_atomico(self.base / "cache_docs" / "1.json", {"tipo": "pdf_processo", "texto": texto, "paginas": "1-2"})
        dados = self.preparar("pdf_processo", texto, pendente=pendente)
        dados["documentos"][0]["assinado_arvore"] = True      # sem assinatura seria rascunho, que muda no SEI
        C.gravar_json_atomico(self.antiga / "dados.json", dados)
        C.marcar_estado(NUMERO, leitura_pendente=pendente)

    def test_so_escaneado_pendente_nao_abre_no_sei(self):
        self.escaneado("ocr")
        self.assertIsNotNone(C.pular_pela_ordem(NUMERO))
        self.escaneado(True)
        self.assertIsNone(C.pular_pela_ordem(NUMERO))

    def test_leitura_local_completa_o_texto_e_preserva_a_analise(self):
        for pendente in ("ocr", True):                  # True: coleta de antes de a marca dizer o motivo
            with self.subTest(pendente=pendente):
                self.escaneado(pendente)
                analise = (self.antiga / "analise.json").read_bytes()
                self.assertEqual([(NUMERO, 1, "completa")],
                                 [tuple(x.values()) for x in C.ocr_local_pendentes()])
                with patch.object(C, "ocr_das_paginas", return_value=({1: LEITURA}, None)):
                    self.assertEqual(0, C.ocr_local(NUMERO))
                dados = C._json_de_coleta(self.antiga / "dados.json")
                self.assertIn("(OCR) ---\n" + LEITURA, (self.antiga / "documentos" / dados["documentos"][0]["arquivo"]).read_text())
                self.assertFalse(dados.get("leitura_pendente"))
                self.assertFalse(C._json_de_coleta(self.estado)["leitura_pendente"])
                self.assertEqual(analise, (self.antiga / "analise.json").read_bytes())
                self.assertEqual([], C.ocr_local_pendentes())

    def test_leitura_local_parcial_continua_pendente_sem_pedir_o_sei(self):
        self.escaneado(True)
        with patch.object(C, "ocr_das_paginas", return_value=({}, 1)):
            self.assertEqual(1, C.ocr_local(NUMERO))
        self.assertEqual("ocr", C._json_de_coleta(self.estado)["leitura_pendente"])

    def test_coleta_que_mudou_no_meio_nao_e_regravada(self):
        self.escaneado("ocr")
        dados = self.antiga / "dados.json"

        def outra_coleta(*_, **__):
            dados.write_text(dados.read_text() + " ")
            return {1: LEITURA}, None

        with patch.object(C, "ocr_das_paginas", side_effect=outra_coleta):
            self.assertIsNone(C.ocr_local(NUMERO))
        self.assertNotIn("(OCR)", "".join(p.read_text() for p in (self.antiga / "documentos").glob("*.txt")))

