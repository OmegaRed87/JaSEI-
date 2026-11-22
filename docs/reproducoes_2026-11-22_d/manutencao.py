"""Confirma a regressão da asserção de log com a fixture sintética da suíte."""
import io
import unittest
from tests.test_revisao_codex_2026_11_22_b import Programacao

teste = Programacao("test_pdf_compartilhado_com_estado_ilegivel")
saida = io.StringIO()
resultado = unittest.TextTestRunner(stream=saida).run(teste)
assert len(resultado.failures) == 1 and not resultado.errors, saida.getvalue()
assert "Called 2 times" in saida.getvalue()
assert "Limpeza de PDF adiada" in saida.getvalue() and "Limpeza de anexos adiada" in saida.getvalue()
print("B4 | PDF preservado, teste esperava uma chamada e recebeu dois avisos.")
