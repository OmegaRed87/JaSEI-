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
            with patch.object(sei_bot, "pasta_minutas", return_value=Path(d)), \
                    patch.object(sei_bot, "nivel_de", return_value="admin"), \
                    patch.object(sei_bot, "analise_nao_e_opus", return_value=False), \
                    patch.object(sei_bot, "tem_conferencia", return_value=False), \
                    patch.object(sei_bot, "acompanhado", return_value=False), \
                    patch.object(sei_bot, "botoes_mais_acoes", return_value={"inline_keyboard": [[]]}):
                linhas = sei_bot.botoes_processo("111", True)["inline_keyboard"]
        return [[x["callback_data"] for x in l] for l in linhas]

    def test_botao_ao_lado_de_produzir_documento(self):
        linhas = self.botoes({"111_1": {"justificativas": [{"exigencia": "x"}]},     # a mais nova com justificativas
                              "111_2": {"justificativas": [{"exigencia": "y"}]},
                              "111_10": {"justificativas": []},
                              "222_1": {"justificativas": [{"exigencia": "outro processo"}]}})
        self.assertIn(["px:111", "mf:111_2"], linhas)

    def test_sem_justificativas_o_cartao_fica_como_era(self):
        linhas = self.botoes({"111_1": {"texto": "sem o campo"}, "222_1": {"justificativas": [{"exigencia": "x"}]}})
        self.assertIn(["px:111", "rs:111"], linhas)                    # 2026-11-12.7: botões em pares por assunto
        self.assertFalse(any(c.startswith("mf:") for l in linhas for c in l))
        self.assertEqual(["go:caixa", "aj:inicio"], linhas[-1])        # a navegação fecha o cartão
        self.assertTrue(all(len(l) <= 2 for l in linhas[:-1]))


if __name__ == "__main__":
    unittest.main()
