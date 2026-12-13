import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import cota_claude as Q, dom as D


class TestRegraRecortes(unittest.TestCase):
    def test_a1_excecao_no_paragrafo_dos_recortes(self):
        regra = Path(__file__).resolve().parents[1] / ".claude/regras/desenhos_e_imagens.md"
        paragrafo = next(linha for linha in regra.read_text(encoding="utf-8").splitlines()
                         if "Os recortes contam" in linha)
        self.assertRegex(paragrafo.split("Os recortes contam", 1)[1],
                         r"exceto os necessários para preencher `calculos_entrada\.json` "
                         r"na completa \(e na rápida que vira completa\)")
