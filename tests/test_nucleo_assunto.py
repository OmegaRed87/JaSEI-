"""Número de processo citado sozinho no Telegram ganha ' - assunto' para o usuário se situar."""
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega o pacote jasei como nos outros testes)
import jasei.nucleo as N

DESC = "Análise/aprovação de projeto - Residencial Frei Galvão"


class ComAssuntoTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(N, "assunto_do_processo", side_effect=lambda n: DESC if n == "24.18.000000718-3" else "")
        p.start()
        self.addCleanup(p.stop)

    def test_numero_sozinho_ganha_assunto_depois_do_code(self):
        self.assertEqual(f"Saiu: <code>24.18.000000718-3</code> - {DESC}",
                         N.com_assunto("Saiu: <code>24.18.000000718-3</code>"))

    def test_nao_repete_quando_a_linha_ja_tem_a_especificacao(self):
        t = "• <b>Residencial Frei Galvão</b> · <code>24.18.000000718-3</code>"
        self.assertEqual(t, N.com_assunto(t))

    def test_nao_mexe_em_link_nem_em_processo_desconhecido(self):
        for t in ('<a href="x/24.18.000000718-3">ver</a>', "<code>26.18.000003671-0</code>"):
            self.assertEqual(t, N.com_assunto(t))

    def test_idempotente(self):
        uma = N.com_assunto("<code>24.18.000000718-3</code>")
        self.assertEqual(uma, N.com_assunto(uma))


if __name__ == "__main__":
    unittest.main()
