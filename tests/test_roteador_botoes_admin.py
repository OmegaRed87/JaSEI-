"""Toda ação de `tratar_botao_admin` precisa estar na lista do roteador (cv:/ul:/ut: ficaram de fora e o convite morria calado)."""
import re
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


class BotoesAdmin(unittest.TestCase):
    def test_acoes_admin_roteadas(self):
        us = (BASE / "jasei/usuarios.py").read_text(encoding="utf-8")
        corpo = us.split("def tratar_botao_admin", 1)[1].split("\ndef ", 1)[0]
        tratadas = set(re.findall(r'acao == "(\w+)"', corpo))
        rot = (BASE / "jasei/roteador.py").read_text(encoding="utf-8")
        lista = re.search(r'if acao in \(([^)]*)\):\s*\n\s*US\.tratar_botao_admin', rot).group(1)
        self.assertEqual(tratadas - set(re.findall(r'"(\w+)"', lista)), set())


if __name__ == "__main__":
    unittest.main()
