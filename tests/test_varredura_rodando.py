"""24/12/2026: a rotina da noite não espera a geração local de imagens das pranchas."""
import io
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega o pacote jasei na ordem certa)
from jasei import comandos as CM


class VarreduraRodando(unittest.TestCase):
    def rodando(self, *args):
        linha = "\0".join(("python", "sei_caixa.py", *args)).encode()
        with patch("os.listdir", return_value=["1", "self"]), \
             patch("builtins.open", side_effect=lambda *a, **k: io.BytesIO(linha)):
            return CM.varredura_rodando()

    def test_coleta_no_sei_conta(self):
        for args in (("--unidade", "GEREST", "--completa"), ("--guardar-desenhos", "1", "2"), ("26.18.000000001-1",)):
            self.assertTrue(self.rodando(*args), args)

    def test_ping_e_imagens_locais_nao_contam(self):
        for args in (("--ping",), ("--mais-imagens", "26.18.000000001-1", "--integral"),
                     ("--ocr-local", "26.18.000000001-1"), ("--ocr-local-lista",)):
            self.assertFalse(self.rodando(*args), args)


if __name__ == "__main__":
    unittest.main()
