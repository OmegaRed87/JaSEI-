"""2026-11-12.8: o marcador de página dos documentos lidos do PDF do processo diz a página do próprio documento."""
import unittest

import sei_caixa as C


class PaginaDoDocumentoTests(unittest.TestCase):
    TEXTO = ("[Prancha: texto reagrupado por linha]\n--- página 158 do PDF ---\ncapa\n\n"
             "--- página 159 do PDF (OCR) ---\nlido por OCR\n\n--- página 160 do PDF ---\n" + C.SEM_TEXTO)

    def test_marcador_passa_a_ser_o_do_documento(self):
        novo = C.paginas_do_documento(self.TEXTO, "158-202")
        self.assertIn("--- página 1 do documento (158 do PDF do processo) ---\ncapa", novo)
        self.assertIn("--- página 2 do documento (159 do PDF do processo) (OCR) ---", novo)
        self.assertNotIn("do PDF ---", novo)

    def test_documento_que_ja_conta_do_um_fica_como_esta(self):
        for paginas in ("1-3", "", None):
            self.assertEqual(self.TEXTO, C.paginas_do_documento(self.TEXTO, paginas))

    def test_numeracao_que_nao_e_a_do_processo_fica_como_esta(self):
        proprio = "--- página 1 do PDF ---\na\n\n--- página 160 do PDF ---\nb"      # lido do PDF do próprio documento
        self.assertEqual(proprio, C.paginas_do_documento(proprio, "158-202"))

    def test_arquivo_antigo_reaproveitado_e_atualizado(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "documentos").mkdir()
            arq = Path(d) / "documentos" / "020_x.txt"
            arq.write_text("Anexo X (123)\n" + "=" * 70 + "\n" + self.TEXTO + "\n", encoding="utf-8")
            docs = [{"arquivo": "020_x.txt", "paginas_pdf": "158-202"}, {"arquivo": "021_y.txt", "paginas_pdf": ""}]
            C.atualizar_marcadores(Path(d), docs)
            novo = arq.read_text(encoding="utf-8")
            self.assertIn("--- página 1 do documento (158 do PDF do processo) ---", novo)
            self.assertTrue(novo.startswith("Anexo X (123)\n"))
            C.atualizar_marcadores(Path(d), docs)                                      # de novo: não muda nada
            self.assertEqual(novo, arq.read_text(encoding="utf-8"))

    def test_paginas_escaneadas_continuam_sendo_as_do_pdf(self):
        self.assertEqual({158, 159}, C.paginas_escaneadas(self.TEXTO))                       # formato antigo
        self.assertEqual({158, 159}, C.paginas_escaneadas(C.paginas_do_documento(self.TEXTO, "158-202")))

    def test_corte_do_para_analise_cita_a_pagina_do_documento(self):
        corpo = C.paginas_do_documento("\n\n".join(f"--- página {n} do PDF ---\n" + "x" * 9000 for n in range(158, 163)),
                                       "158-162")
        self.assertTrue(C.cortar_corpo(corpo, "020.txt").endswith("[… continua em documentos/020.txt, págs. 3–5]"))


if __name__ == "__main__":
    unittest.main()
