"""Revisão 2: pedido do portal "iniciando" (robô caiu entre o Salvar e a anotação do número) não volta sozinho
para a fila, como o "conferir"; só o "recebido" é aberto pelo robô."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_portal


class FilaIniciandoTests(unittest.TestCase):
    def test_iniciando_e_conferir_ficam_de_fora(self):
        with tempfile.TemporaryDirectory() as t, patch.object(sei_portal, "PASTA", Path(t)):
            for nome, estado in (("a", "iniciando"), ("b", "conferir"), ("c", "recebido")):
                pasta = Path(t) / "fila" / nome
                pasta.mkdir(parents=True)
                (pasta / "pedido.json").write_text(json.dumps({"estado": estado, "recebido_em": nome}))
            self.assertEqual(sei_portal.proximo_da_fila().name, "c")
            sei_portal.anotar(Path(t) / "fila" / "c", estado="iniciando")
            self.assertIsNone(sei_portal.proximo_da_fila())


if __name__ == "__main__":
    unittest.main()
