"""OCR retomado pelo PDF guardado, sem acesso ao navegador."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_bot  # noqa: F401  (carrega os módulos do robô, como os outros testes)
import sei_caixa as C


class OcrLocalTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(C, "BASE", self.base))
        self.enterContext(patch.object(C, "ocr_disponivel", return_value=True))
        self.enterContext(patch.object(C, "_OCR_GASTO", [0.0]))
        self.enterContext(patch.object(C, "_OCR_PROCESSO", [0.0]))
        self.pdf_para_texto = self.enterContext(patch.object(C, "pdf_para_texto", return_value="Texto por OCR"))
        self.doc = {"id": "11", "texto": "Anexo", "riscado": False}
        self.docs = [self.doc]
        previa = self.base / "cache_anexos" / "11_previa.pdf"
        previa.parent.mkdir()
        self.dados = b"%PDF simulado"
        previa.write_bytes(self.dados)
        self.registro = {"tipo": "pdf", "texto": C.OCR_ADIADO, "previa": str(previa), "original": "",
                         "formato": "pdf", "tamanho": len(self.dados), "assinado": True, "extra": "preservado"}
        self.cache = self.base / "cache_docs" / "11.json"
        self.cache.parent.mkdir()
        C.gravar_json_atomico(self.cache, self.registro)

    def test_completa_ocr_da_previa_e_preserva_registro(self):
        self.assertEqual(set(), C.completar_ocr_local(self.docs))
        self.pdf_para_texto.assert_called_once_with(self.dados, leve=False)
        self.assertEqual({**self.registro, "texto": "Texto por OCR"}, C.ler_cache("11"))
        self.assertEqual([], C.docs_pendentes(self.docs))

    def test_sem_arquivo_local_mantem_pendente_para_o_navegador(self):
        Path(self.registro["previa"]).unlink()
        C.completar_ocr_local(self.docs)
        self.pdf_para_texto.assert_not_called()
        self.assertEqual(self.registro, C.ler_cache("11"))
        self.assertEqual(self.docs, C.docs_pendentes(self.docs))

    def test_documento_editavel_nao_faz_ocr_local(self):
        self.doc["interno"] = True
        C.completar_ocr_local(self.docs)
        self.pdf_para_texto.assert_not_called()
        self.assertEqual(self.registro, C.ler_cache("11"))
        self.assertEqual(self.docs, C.docs_pendentes(self.docs))

    def test_ocr_interrompido_reaproveita_texto_e_retoma_localmente(self):
        parcial = "[OCR parou na página 2 de 3]\nTexto parcial"
        self.pdf_para_texto.side_effect = [parcial, "Texto completo"]
        with patch.object(C, "ler_documento", new_callable=AsyncMock) as navegador:
            reg = {"numero": "1"}
            args = (None, None, reg, "", self.docs, {}, False)
            _, textos = asyncio.run(C.obter_textos(*args, ja_coletado=True, rapido=True))
            self.assertEqual(parcial, textos["11"]["texto"])
            self.assertEqual([], C.docs_pendentes(self.docs))
            _, textos = asyncio.run(C.obter_textos(*args, ja_coletado=True))
            self.assertEqual("Texto completo", textos["11"]["texto"])
            navegador.assert_not_awaited()

    def test_sem_saldo_preserva_ocr_adiado_para_outra_coleta(self):
        C._OCR_PROCESSO[0] = C.OCR_SEGUNDOS_PROCESSO
        C.completar_ocr_local(self.docs)
        self.pdf_para_texto.assert_not_called()
        self.assertEqual(self.registro, C.ler_cache("11"))
        self.assertEqual([], C.docs_pendentes(self.docs))

    def test_erro_de_pdf_preserva_registro_e_agenda_reabertura(self):
        self.pdf_para_texto.return_value = "[Erro ao ler PDF: ilegível]"
        falhas = C.completar_ocr_local(self.docs)
        self.assertEqual(self.registro, C.ler_cache("11"))
        self.assertEqual(self.docs, C.docs_pendentes(self.docs, falhas_ocr=falhas))
        baixado = {"tipo": "pdf", "texto": "Texto baixado"}
        with patch.object(C, "ler_documento", AsyncMock(return_value=baixado)) as navegador, \
                patch.object(C, "PAUSA", 0):
            textos = asyncio.run(C.ler_um_a_um(None, None, "1", self.docs, {}, falhas_ocr=falhas))
            navegador.assert_awaited_once()
        self.assertEqual(baixado, textos["11"])

    def test_manifesto_sem_mudanca_completa_ocr_local(self):
        manifesto = self.base / "cache_pdf" / "1.json"
        manifesto.parent.mkdir()
        C.gravar_json_atomico(manifesto, {"ids": ["11"], "gerado_em": "2026-12-08T10:00"})
        reg = {"numero": "1"}
        with patch.object(C, "gerar_pdf_processo", new_callable=AsyncMock) as navegador:
            _, textos = asyncio.run(C.obter_textos(None, None, reg, "", self.docs, {}, True))
            navegador.assert_not_awaited()
        self.assertEqual("Texto por OCR", textos["11"]["texto"])
        self.assertIn("sem mudanças", reg["fonte_textos"])


if __name__ == "__main__":
    unittest.main()
