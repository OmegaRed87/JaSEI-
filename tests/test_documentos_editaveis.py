import asyncio
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import sei_caixa as C
import sei_unidades as U
from jasei import analise as AN


NUMERO = "26.18.000000001-0"


class DocumentosEditaveisTests(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(C, "BASE", self.raiz))
        self.enterContext(patch.object(U, "raiz", return_value=self.raiz))
        self.enterContext(patch.object(C, "PAUSA", 0))
        for nome in ("cache_docs", "cache_pdf", "estado"):
            (self.raiz / nome).mkdir()
        self.pasta = self.raiz / "processo"
        self.docs = [
            {"id": "1", "texto": "Análise (12333866)", "riscado": False,
             "icone": [{"src": "documento_interno.gif"}], "assinado_arvore": False},
            {"id": "2", "texto": "Despacho (12333867)", "riscado": False,
             "icone": [{"src": "documento_interno.gif"}], "assinado_arvore": True},
        ]
        self.textos = {
            "1": {"tipo": "pdf_processo", "texto": "Texto antigo"},
            "2": {"tipo": "html", "texto": "Documento assinado eletronicamente por Maria"},
        }
        for doc_id, texto in self.textos.items():
            C.gravar_json_atomico(self.raiz / "cache_docs" / f"{doc_id}.json", texto)
        documentos = C.gravar_documentos(self.pasta, self.docs, self.textos)
        self.andamentos = [{"descricao": "Gerado documento 12333866", "data": "07/12/2026 09:00", "unidade": "GEREST"}]
        C.gravar_json_atomico(self.pasta / "dados.json", {"documentos": documentos, "andamentos": self.andamentos})
        C.gravar_json_atomico(self.raiz / "estado" / f"{C.slug(NUMERO)}.json", {
            "pasta": str(self.pasta), "ids": ["1", "2"], "chaves": C.chaves_andamentos(self.andamentos),
            "coletado_em": datetime.now().isoformat(),
        })

    def test_leve_e_completa_releem_rascunho_sem_andamento(self):
        for nome, retorno in (("abrir_processo", None), ("listar_documentos", ("r", self.docs)),
                              ("ler_relacionados_sei", []), ("detectar_restricao", None),
                              ("ler_andamentos", self.andamentos), ("fechar_avisos", None)):
            self.enterContext(patch.object(C, nome, AsyncMock(return_value=retorno)))
        ler = self.enterContext(patch.object(C, "ler_documento", AsyncMock()))
        pdf = self.enterContext(patch.object(C, "gerar_pdf_processo", AsyncMock(side_effect=AssertionError)))
        for leve, texto, mudou in ((True, "Texto editado", True), (False, "Texto editado", False)):
            with self.subTest(leve=leve):
                self.assertIsNone(C.pular_pela_ordem(NUMERO))
                ler.reset_mock()
                ler.return_value = {"tipo": "html", "texto": texto}
                reg = {"numero": NUMERO, "unidade": "GEREST"}
                asyncio.run(C.coletar_processo(None, reg, {}, self.pasta, True, leve=leve))
                ler.assert_awaited_once()
                self.assertEqual("1", ler.call_args.args[2]["id"])
                pdf.assert_not_awaited()
                self.assertEqual(mudou, bool(reg.get("documentos_editados")))
                self.assertIn(texto, (self.pasta / "documentos" / reg["documentos"][0]["arquivo"]).read_text())

    def test_analise_rele_rascunho_mesmo_com_coleta_recente(self):
        with patch.object(AN, "pasta_do_processo", return_value=self.pasta), \
                patch.object(AN.N, "verificar_sessao", return_value=0), patch.object(AN.N, "tarefa_atual"), \
                patch.object(AN.N, "evento"), patch.object(AN.subprocess, "run") as rodar:
            rodar.return_value.returncode = 0
            AN.reler_antes_de_analisar(NUMERO, None)
            rodar.assert_called_once()
            self.assertEqual(["sei_caixa.py", NUMERO], rodar.call_args.args[0][1:])

    def test_manifesto_nao_reaproveita_texto_do_rascunho(self):
        C.gravar_json_atomico(self.raiz / "cache_pdf" / f"{C.slug(NUMERO)}.json", {
            "ids": ["1", "2"], "gerado_em": datetime.now().isoformat(),
        })
        ler = AsyncMock(return_value={"tipo": "html", "texto": "Texto editado"})
        with patch.object(C, "ler_documento", ler):
            _, textos = asyncio.run(C.obter_textos(None, None, {"numero": NUMERO}, None, self.docs, {}, False))
        self.assertEqual("Texto editado", textos["1"]["texto"])
        self.assertEqual(self.textos["2"], textos["2"])
        ler.assert_awaited_once()
