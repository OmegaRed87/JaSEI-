"""2026-11-30: leitura adiada na leve e retomada sem novo andamento."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_caixa as C
import sei_dwg
import sei_unidades as U
from jasei import analise as AN


NUMERO = "26.18.000000001-0"
UNIDADE = "SEINFRA/GEREST"


class ColetaLeveTests(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(C, "BASE", self.raiz))
        self.enterContext(patch.object(U, "BASE", self.raiz))
        self.enterContext(U.usar("GEREST"))
        (self.raiz / "cache_pdf").mkdir()
        (self.raiz / "cache_docs").mkdir()

    @unittest.skipIf(C.fitz is None, "sem PyMuPDF")
    def test_coleta_completa_retoma_o_pdf_da_leve_sem_novo_andamento(self):
        doc = {"id": "11", "texto": "Relatório (12345671)", "riscado": False}
        andamentos = [{"data": "30/11/2026 10:00", "unidade": UNIDADE, "usuario": "m1",
                       "descricao": "Gerado documento 12345671"}]
        reg = {"numero": NUMERO, "unidade": UNIDADE, "coluna": "Recebidos", "em_caixa": True}
        pasta = self.raiz / "caixa/2026-11-30" / C.slug(NUMERO)
        with C.fitz.open() as pdf:
            pdf.new_page()
            dados = pdf.tobytes()
        texto = f"--- página 1 do PDF ---\n{C.SEM_TEXTO}"
        for nome, retorno in (("abrir_processo", None), ("listar_documentos", ("r", [doc])),
                              ("detectar_restricao", None), ("ler_andamentos", andamentos),
                              ("fechar_avisos", None), ("gerar_pdf_processo", dados)):
            self.enterContext(patch.object(C, nome, AsyncMock(return_value=retorno)))
        self.enterContext(patch.object(C, "dividir_pdf"))
        self.enterContext(patch.object(C, "mapear_documentos",
                                      return_value={"11": {"tipo": "digitalizado", "texto": texto, "paginas": "1-1"}}))
        self.enterContext(patch.object(C, "ocr_disponivel", return_value=True))
        self.enterContext(patch.object(C, "_OCR_GASTO", [0]))
        with patch.object(C, "ocr_das_paginas", return_value=({0: "texto recuperado"}, None)) as ocr, \
                patch.object(C, "gerar_imagens") as imagens, patch.object(sei_dwg, "preparar") as cad:
            leve = dict(reg)
            asyncio.run(C.coletar_processo(None, leve, {}, pasta, True, leve=True))
            C.pos_coleta(leve, pasta, UNIDADE, leve=True)
            ocr.assert_not_called()
            imagens.assert_not_called()
            cad.assert_not_called()
            self.assertIn("Gerado documento", (pasta / "andamentos.txt").read_text())
            salvo = json.loads((pasta / "dados.json").read_text())
            self.assertTrue(salvo["leitura_pendente"])
            self.assertEqual("digitalizado", salvo["documentos"][0]["tipo"])
            self.assertEqual(dados, (self.raiz / "cache_pdf" / f"{C.slug(NUMERO)}.pdf").read_bytes())
            self.assertNotIn("OCR", C.ler_cache("11")["texto"])
            self.assertIsNone(C.pular_pela_ordem(NUMERO))

            C.gerar_pdf_processo.reset_mock()
            completa = dict(reg)
            asyncio.run(C.coletar_processo(None, completa, {}, pasta, True))
            C.pos_coleta(completa, pasta, UNIDADE)
            ocr.assert_called_once()
            imagens.assert_called_once()
            C.gerar_pdf_processo.assert_not_awaited()
            salvo = json.loads((pasta / "dados.json").read_text())
            self.assertFalse(salvo.get("leitura_pendente"))
            self.assertIn("texto recuperado", C.ler_cache("11")["texto"])

    def test_leve_guarda_anexo_e_completa_converte_no_libreoffice(self):
        doc = {"id": "11", "texto": "Relatório (12345671)", "riscado": False}

        async def ler_anexo(*args, leve=False):
            return await C.anexo_do_quadro(None, doc["id"], leve=leve)

        async def executar(funcao, *args):
            return funcao(*args)

        def converter(entrada, formato, pasta):
            (Path(pasta) / "anexo.txt").write_text("texto convertido", encoding="utf-8")

        self.enterContext(patch.object(C, "descendentes", return_value=[None]))
        self.enterContext(patch.object(C, "avaliar", AsyncMock(return_value=["anexo"])))
        self.enterContext(patch.object(C, "buscar_arquivo", AsyncMock(return_value=("application/msword", b"arquivo"))))
        self.enterContext(patch.object(C, "formato_arquivo", return_value="doc"))
        self.enterContext(patch.object(C, "ler_documento", AsyncMock(side_effect=ler_anexo)))
        self.enterContext(patch.object(C, "PAUSA", 0))
        self.enterContext(patch.object(C.asyncio, "to_thread", side_effect=executar))
        with patch.object(C, "_soffice", side_effect=converter) as office:
            leve = asyncio.run(C.ler_um_a_um(None, None, NUMERO, [doc], {}, leve=True))["11"]
            office.assert_not_called()
            self.assertTrue(leve["conversao_pendente"])
            self.assertNotIn("leitor_novo_tentado", leve)
            self.assertEqual(b"arquivo", Path(leve["original"]).read_bytes())
            self.assertEqual([doc], C.docs_pendentes([doc]))
            self.assertEqual([], C.docs_pendentes([doc], leve=True))

            completa = asyncio.run(C.ler_um_a_um(None, None, NUMERO, [doc], {}))["11"]
            office.assert_called_once()
            self.assertIn("texto convertido", completa["texto"])
            self.assertEqual([], C.docs_pendentes([doc]))

    @unittest.skipIf(C.fitz is None, "sem PyMuPDF")
    def test_pdf_anexo_misto_preserva_texto_e_fica_pendente(self):
        texto = "Texto disponível desde a coleta leve. " * 10
        with C.fitz.open() as pdf:
            pdf.new_page().insert_textbox(C.fitz.Rect(50, 50, 540, 450), texto)
            pdf.new_page()
            dados = pdf.tobytes()
        with patch.object(C, "ocr_disponivel", return_value=True), \
                patch.object(C, "_ocr_com_saldo", return_value=({1: "texto digitalizado"}, None)) as ocr:
            leve = C.pdf_para_texto(dados, leve=True)
            ocr.assert_not_called()
            self.assertIn("Texto disponível", leve)
            self.assertFalse(C.cache_valido({"tipo": "pdf", "texto": leve}))
            self.assertIn("texto digitalizado", C.pdf_para_texto(dados))
            ocr.assert_called_once()

    def test_leve_guarda_dwg_e_analise_profunda_usa_leitor_cad(self):
        self.enterContext(patch.object(C, "descendentes", return_value=[None]))
        self.enterContext(patch.object(C, "avaliar", AsyncMock(return_value=["anexo"])))
        self.enterContext(patch.object(C, "buscar_arquivo", AsyncMock(return_value=("application/acad", b"AC1027"))))
        resultado = {"total": 1, "lidos": ["11"], "sem_arquivo": [], "falhas": [], "pendentes_tempo": []}
        with patch.object(AN.N, "_recarregar", return_value=sei_dwg), patch.object(AN.N, "evento"), \
                patch.object(sei_dwg, "preparar", return_value=resultado) as cad:
            doc = asyncio.run(C.anexo_do_quadro(None, "11", leve=True))
            cad.assert_not_called()
            self.assertTrue(doc["desenho"])
            self.assertEqual(b"AC1027", Path(doc["original"]).read_bytes())

            pasta = self.raiz / "processo"
            AN.preparar_cad(pasta, NUMERO)
            cad.assert_called_once()
            self.assertEqual(pasta, cad.call_args.args[0])

    def test_releitura_manual_com_dados_recentes_pendentes(self):
        dados = self.raiz / "dados.json"
        dados.write_text('{"leitura_pendente": true}', encoding="utf-8")
        with patch.object(AN, "pasta_do_processo", return_value=self.raiz), \
                patch.object(AN.N, "verificar_sessao", return_value=0), patch.object(AN.N, "tarefa_atual"), \
                patch.object(AN.N, "evento"), patch.object(AN.subprocess, "run") as rodar:
            rodar.return_value.returncode = 0
            AN.reler_antes_de_analisar(NUMERO, None)
            self.assertEqual(["sei_caixa.py", NUMERO], rodar.call_args.args[0][1:])

            rodar.reset_mock()
            dados.write_text("{}", encoding="utf-8")
            AN.reler_antes_de_analisar(NUMERO, None)
            rodar.assert_not_called()
