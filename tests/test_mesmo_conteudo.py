import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_preparar as SP


class MesmoConteudo(unittest.TestCase):
    def test_reformatacao_do_editor_passa(self):
        enviado = '<table style="width:100%"><tr><th>Valor</th><td style="text-align:center">R$ 1,00</td></tr></table><p>Ação</p>'
        editor = '<table style="width: 100%;">\n<tbody>\n<tr>\n<th>Valor</th>\n<td style="text-align: center;">R$&nbsp;1,00</td>\n</tr>\n</tbody>\n</table>\n<p>A&ccedil;&atilde;o</p>'
        self.assertTrue(SP.mesmo_conteudo(editor, enviado))

    def test_texto_ou_estrutura_diferente_barra(self):
        base = "<table><tr><td>R$ 1,00</td></tr></table>"
        self.assertFalse(SP.mesmo_conteudo("<table><tr><td>R$ 2,00</td></tr></table>", base))
        self.assertFalse(SP.mesmo_conteudo("<p>R$ 1,00</p>", base))
        self.assertFalse(SP.mesmo_conteudo(None, base))


if __name__ == "__main__":
    unittest.main()
