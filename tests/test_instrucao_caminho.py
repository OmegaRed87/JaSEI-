"""2026-12-07: fora da GEREST o pedido ao Claude leva o caminho completo da pasta e da caixa da unidade
(relativo, o modelo o lia a partir da raiz, levava "permissão negada" e desistia sem gravar)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sei_unidades
from jasei import analise as AN
from jasei import nucleo as N


class TestInstrucaoCaminho(unittest.TestCase):
    def test_outra_unidade_recebe_caminhos_completos(self):
        with tempfile.TemporaryDirectory() as tmp:
            unidade = Path(tmp) / "unidades" / "GERCON"
            pasta = unidade / "caixa" / "2026-12-06" / "25_18_000003924-2"
            pasta.mkdir(parents=True)
            with mock.patch.object(N, "cwd_claude", return_value=unidade), \
                    mock.patch.object(AN, "aviso_roteiro", return_value=""), \
                    mock.patch.object(AN, "aviso_injecao", return_value=""):
                t = AN.instrucao_de("analisar-processo.md", "25.18.000003924-2", pasta)
        self.assertIn(f"`{pasta.resolve()}/`", t)
        self.assertIn(f"Toda menção a `caixa/` é `{(unidade / 'caixa').resolve()}/`", t)

    def test_gerest_sem_aviso_de_caixa(self):
        with mock.patch.object(N, "cwd_claude", return_value=N.BASE), \
                mock.patch.object(AN, "aviso_roteiro", return_value=""), \
                mock.patch.object(AN, "aviso_injecao", return_value=""):
            t = AN.instrucao_de("analisar-caixa.md", "")
        self.assertNotIn("Toda menção a `caixa/`", t)


if __name__ == "__main__":
    unittest.main()
