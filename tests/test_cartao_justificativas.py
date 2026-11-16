"""2026-11-12.6: o cartão do processo oferece as ⚖️ Justificativas quando alguma minuta dele as tem."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


class CartaoJustificativasTests(unittest.TestCase):
    def botoes(self, minutas):
        with tempfile.TemporaryDirectory() as d:
            for nome, m in minutas.items():
                (Path(d) / f"{nome}.json").write_text(json.dumps(m), encoding="utf-8")
            with patch.object(sei_bot.RD, "pasta_minutas", return_value=Path(d)), \
                    patch.object(sei_bot.US, "nivel_de", return_value="admin"), \
                    patch.object(sei_bot.CM, "analise_nao_e_opus", return_value=False), \
                    patch.object(sei_bot.CM, "tem_conferencia", return_value=False), \
                    patch.object(sei_bot.R, "acompanhado", return_value=False), \
                    patch.object(sei_bot.CM, "botoes_mais_acoes", return_value={"inline_keyboard": [[{}, {}]]}):
                linhas = sei_bot.CM.botoes_processo("111", True)["inline_keyboard"]
        return [[x["callback_data"] for x in l] for l in linhas]

    def test_botao_ao_lado_de_produzir_documento(self):
        linhas = self.botoes({"111_1": {"justificativas": [{"exigencia": "x"}]},     # a mais nova com justificativas
                              "111_2": {"justificativas": [{"exigencia": "y"}]},
                              "111_10": {"justificativas": []},
                              "222_1": {"justificativas": [{"exigencia": "outro processo"}]}})
        self.assertEqual([["docs:111", "full:111"], ["am:111", "var:111"], ["px:111", "mf:111_2"], ["pm:111", "go:caixa"]],
                         linhas)                                       # 2026-11-14.2: 2 colunas, Caixa completa a linha

    def test_sem_justificativas_o_cartao_fica_como_era(self):
        linhas = self.botoes({"111_1": {"texto": "sem o campo"}, "222_1": {"justificativas": [{"exigencia": "x"}]}})
        self.assertFalse(any(c.startswith(("mf:", "rs:", "dc:")) for l in linhas for c in l))   # rs/desenhos saíram
        self.assertTrue(all(len(l) == 2 for l in linhas))              # 2026-11-14.2: colunas iguais
        self.assertEqual(["go:caixa", "aj:inicio"], linhas[-1])        # 2026-11-14.3: Caixa sempre no cartão

    def test_mais_acoes_em_duas_colunas_com_voltar(self):
        with patch.object(sei_bot.US, "nivel_de", return_value="admin"), \
                patch.object(sei_bot.CM, "tem_conferencia", return_value=True), \
                patch.object(sei_bot.R, "acompanhado", return_value=False):
            linhas = sei_bot.CM.botoes_mais_acoes("111", True)["inline_keyboard"]
        cbs = [x["callback_data"] for l in linhas for x in l]
        self.assertTrue(all(len(l) == 2 for l in linhas[:-1]))
        self.assertEqual("pv:111", cbs[-1])
        self.assertIn("ctr:111", cbs)
        self.assertNotIn("rs:111", cbs)                               # 2026-11-14.3: foi para Produzir documento


if __name__ == "__main__":
    unittest.main()
