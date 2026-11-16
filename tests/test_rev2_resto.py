"""Revisão geral, 2ª rodada (2026-11-15): correções nos trechos que ainda não tinham sido lidos e funções comuns."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import sei_busca
import sei_caixa
import sei_montagem
import sei_relatorio as S
import sei_unidades as U


class AnexoDaUnidade(unittest.TestCase):
    """O SEI registra o anexo como "Registro de documento externo…": ficava sem unidade geradora e sumia de
    "DOCUMENTOS PRODUZIDOS PELA … NESTA PASSAGEM"."""

    def test_registro_de_documento_externo_tem_unidade_geradora(self):
        reg = {"andamentos": [{"data": "15/04/2026 10:00", "unidade": "SEINFRA/GEREST", "usuario": "m1",
                               "descricao": "Registro de documento externo público 9931150 (Anexo)"}],
               "documentos": [{"nome": "Anexo 2 PROJ_GAP (9931150)", "tipo": "pdf"}]}
        sei_caixa.anotar_motivos_documentos(reg)
        self.assertEqual(reg["documentos"][0]["unidade_geradora"], "SEINFRA/GEREST")


class BuscaComAspasDoCelular(unittest.TestCase):
    def test_aspas_curvas_valem_como_aspas(self):
        self.assertEqual(sei_busca.termos_da_consulta("“reparo profundo” bgs"), ["reparo profundo", "bgs"])
        self.assertEqual(sei_busca.termos_da_consulta('"reparo profundo" bgs'), ["reparo profundo", "bgs"])
        self.assertEqual(sei_busca.termos_da_consulta("‘drenagem’"), ["drenagem"])


class BuscaPorNumeroParcial(unittest.TestCase):
    def test_numero_sem_os_zeros_do_sequencial(self):
        n = "26.18.000003671-0"
        for termo in ("3671", "3671-0", "26.18.3671-0", "2618 3671"[5:], "261836710"):
            self.assertTrue(sei_busca.casa_numero(termo, n), termo)
        for termo in ("367", "671", "36710000", "drenagem 3671", "x3671", ""):
            self.assertFalse(sei_busca.casa_numero(termo, n), termo)
        self.assertFalse(sei_busca.casa_numero("3671", "sem número"))


class RelatorioDeOutraUnidade(unittest.TestCase):
    def test_chegada_vinda_da_gerest_abre_passagem_na_gercon(self):
        desc = "Processo remetido pela unidade SEINFRA/GEREST"
        self.assertIsNotNone(S._re_chegada("SEINFRA/GERCON").search(desc))
        self.assertIsNone(S._re_chegada("SEINFRA/GEREST").search(desc))      # a própria remessa não é chegada
        with U.usar("GERCON"):
            self.assertIsNotNone(S.RE_CHEGADA.search(desc))
        with U.usar("GEREST"):
            self.assertIsNone(S.RE_CHEGADA.search(desc))

    def test_analise_feita_depois_da_saida_nao_julga_a_saida(self):
        analise = {"documento_gerest": {"situacao": "pronto e assinado", "atende": "não",
                                        "observacao": "despacho da passagem NOVA"}, "analisado_em": "2026-11-14T09:00"}
        r = S.resposta_da_saida(None, datetime(2026, 11, 3, 10, 0), analise)
        self.assertEqual(r["nivel"], "nao_revisada")
        antes = dict(analise, analisado_em="2026-11-02T09:00")
        self.assertEqual(S.resposta_da_saida(None, datetime(2026, 11, 3, 10, 0), antes)["nivel"], "incorreta")


class CacheDeDocumentos(unittest.TestCase):
    def test_ocr_sem_saldo_ainda_grava_o_que_foi_refeito(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "cache_docs").mkdir()
            (base / "cache_pdf").mkdir()
            (base / "cache_pdf" / "26_18_000000001-0.pdf").write_bytes(b"%PDF-1.4")
            textos = {"7": {"tipo": "pdf_processo",
                            "texto": "--- página 1 do PDF ---\nDespacho 1 SEI 26.18.000000001-0 / pg. 1\n"}}
            with patch.object(sei_caixa, "BASE", base), patch.object(sei_caixa, "reler_pranchas", lambda *a: None), \
                    patch.object(sei_caixa, "so_carimbo", lambda t: True), \
                    patch.object(sei_caixa, "ocr_disponivel", lambda: True), \
                    patch.object(sei_caixa, "_OCR_GASTO", [10 ** 9]):
                sei_caixa.ler_digitalizados(textos, [{"id": "7", "texto": "Despacho 1 (7)"}], "26.18.000000001-0")
            self.assertTrue((base / "cache_docs" / "7.json").exists())
            json.loads((base / "cache_docs" / "7.json").read_text(encoding="utf-8"))

    def test_nenhuma_gravacao_direta_de_cache(self):
        fonte = Path(sei_caixa.__file__).read_text(encoding="utf-8")
        diretas = [l.strip() for l in fonte.splitlines() if ".write_text(json.dumps(" in l and "cache" in l]
        self.assertEqual(diretas, [])
        self.assertNotIn('json.loads(c.read_text(encoding="utf-8")) if c.exists()', fonte)


class FuncoesComuns(unittest.TestCase):
    def test_uma_definicao_so(self):
        import sei_bot
        import sei_docs
        import sei_resumo
        import sei_texto
        for m in (sei_bot, sei_caixa, sei_resumo):
            self.assertIs(m.so_digitos, sei_texto.so_digitos)
        for m in (sei_busca, sei_caixa, sei_docs):
            self.assertIs(m.slug, sei_texto.slug)
        self.assertEqual(sei_texto.so_digitos("26.18.000003671-0"), "2618000003671" + "0")
        self.assertEqual(sei_texto.slug("26.18.000003671-0"), "26_18_000003671-0")

    def test_rua_r7_nao_e_revisao_na_escolha_da_base_do_orcamento(self):
        self.assertEqual(sei_montagem._rev_do_nome("Orçamento Rua R7.xlsx"), -1)
        self.assertEqual(sei_montagem._rev_do_nome("Orçamento QD R1 R07.xlsx"), 7)
        self.assertEqual(sei_montagem._rev_do_nome("Orçamento Onerado REV04.xls"), 4)


if __name__ == "__main__":
    unittest.main()
