"""2026-11-12.6: o cartão do processo oferece as ⚖️ Justificativas quando alguma minuta dele as tem."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades


class CartaoJustificativasTests(unittest.TestCase):
    def botoes(self, minutas):
        with tempfile.TemporaryDirectory() as d:
            for nome, m in minutas.items():
                (Path(d) / f"{nome}.json").write_text(json.dumps(m), encoding="utf-8")
            with patch.object(sei_bot.RD, "pasta_minutas", return_value=Path(d)), \
                    patch.object(sei_bot.US, "nivel_de", return_value="admin"), \
                    patch.object(sei_bot.CM, "tem_conferencia", return_value=False), \
                    patch.object(sei_bot.R, "acompanhado", return_value=False), \
                    patch.object(sei_bot.CM, "botoes_mais_acoes", return_value={"inline_keyboard": [[{}], [{}, {}]]}):
                linhas = sei_bot.CM.botoes_processo("111", True)["inline_keyboard"]
        return [[x["callback_data"] for x in l] for l in linhas]

    def test_cartao_com_justificativas(self):
        linhas = self.botoes({"111_1": {"justificativas": [{"exigencia": "x"}]},     # a mais nova com justificativas
                              "111_2": {"justificativas": [{"exigencia": "y"}]},
                              "111_10": {"justificativas": []},
                              "222_1": {"justificativas": [{"exigencia": "outro processo"}]}})
        self.assertEqual([["docs:111", "pz:111"], ["am:111", "var:111"], ["px:111", "pj:111"], ["hc:111:GEREST", "rg:111:GEREST"],
                          ["er:111:GEREST", "mf:111_2"], ["pm:111"], ["go:caixa", "aj:inicio"]], linhas)

    def test_cartao_sem_justificativas(self):
        linhas = self.botoes({"111_1": {"texto": "sem o campo"}, "222_1": {"justificativas": [{"exigencia": "x"}]}})
        self.assertFalse(any(c.startswith(("mf:", "rs:", "dc:")) for l in linhas for c in l))   # rs/desenhos saíram
        self.assertTrue(all(1 <= len(l) <= 2 for l in linhas))
        self.assertEqual(["am:111", "var:111"], linhas[1])
        self.assertEqual(["go:caixa", "aj:inicio"], linhas[-1])        # Caixa sempre no cartão

    def test_mais_acoes_em_duas_colunas_com_voltar(self):
        with sei_unidades.usar("GEREST"), patch.object(sei_bot.US, "nivel_de", return_value="admin"), \
                patch.object(sei_bot.CM, "tem_conferencia", return_value=True), \
                patch.object(sei_bot.R, "acompanhado", return_value=False):
            linhas = sei_bot.CM.botoes_mais_acoes("111", True)["inline_keyboard"]
        cbs = [x["callback_data"] for l in linhas for x in l]
        acoes = len(cbs) - len(linhas[-1])
        self.assertEqual([len(l) for l in linhas[:-1]], [2] * (acoes // 2) + [1] * (acoes % 2))
        self.assertEqual(["pv:111", "aj:inicio"], [b["callback_data"] for b in linhas[-1]])
        self.assertIn("full:111", cbs)
        self.assertNotIn("pz:111", cbs)
        self.assertIn("aq:111", cbs)
        self.assertIn("ao:111", cbs)
        self.assertNotIn("pp:111", cbs)
        self.assertIn("ctr:111", cbs)
        self.assertNotIn("rs:111", cbs)                               # 2026-11-14.3: foi para Produzir documento


if __name__ == "__main__":
    unittest.main()
