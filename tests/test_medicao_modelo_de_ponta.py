"""2026-12-08.6 (dono): medição com o modelo de ponta de cada fabricante (Opus, Neon, Sol)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

AN, AG, N = sei_bot.AN, sei_bot.AN.AG, sei_bot.N


def pasta_com(classe):
    d = Path(tempfile.mkdtemp())
    (d / "analise.json").write_text(json.dumps({"classificacao": classe}), encoding="utf-8")
    return d


class ModeloDePontaTests(unittest.TestCase):
    def test_medicao_vai_para_neon_e_sol(self):
        with patch.object(AN, "pasta_do_processo", return_value=pasta_com("Medição: análise e aferição")):
            self.assertEqual(AG.modelo_de_ponta("agy", "x"), "Gemini 4 Neon (High)")
            self.assertEqual(AG.modelo_de_ponta("agy2", "x"), "Gemini 4 Neon (High)")
            self.assertEqual(AG.modelo_de_ponta("codex", "x"), "gpt-6.3-astra")
            self.assertEqual(AG.modelo_de_ponta("codex2", "x"), "gpt-6.3-astra")

    def test_outras_classes_seguem_o_slot(self):
        with patch.object(AN, "pasta_do_processo", return_value=pasta_com("Outros")):
            self.assertIsNone(AG.modelo_de_ponta("agy", "x"))
        with patch.object(AN, "pasta_do_processo", return_value=None):
            self.assertIsNone(AG.modelo_de_ponta("codex", "x"))

    def test_profunda_de_medicao_e_opus_mesmo_com_ia_fixada(self):
        with patch.object(AN, "pasta_do_processo", return_value=pasta_com("Medição: análise e aferição")), \
                patch.object(AN.CC, "modelo_fixo", return_value="sonnet"):
            self.assertEqual(AN.modelo_da_minuciosa("26.18.000003840-3"), N.CLAUDE_MODELO_PROFUNDA)

    def test_profunda_de_outra_classe_segue_o_hibrido(self):
        with patch.object(AN, "pasta_do_processo", return_value=pasta_com("Outros")), \
                patch.object(AN.CC, "modelo_fixo", return_value=None):
            self.assertEqual(AN.modelo_da_minuciosa("26.18.000003840-3"), N.CLAUDE_MODELO)


    def test_primeira_analise_pela_especificacao_na_geraam(self):
        d = Path(tempfile.mkdtemp())
        (d / "dados.json").write_text(json.dumps({"especificacao": "14ª Medição de Serviços - Contrato 014/2025"}))
        with patch.object(AN.sei_unidades, "ativa", return_value="GERAAM"):
            self.assertTrue(AN.e_modelo_de_ponta(d))
        with patch.object(AN.sei_unidades, "ativa", return_value="GERCON"):   # boletim de convênio não é medição da GERAAM
            self.assertFalse(AN.e_modelo_de_ponta(d))


if __name__ == "__main__":
    unittest.main()
