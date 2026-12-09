"""2026-12-09 (dono): depois de reiniciar, gravar o estado da rotina não apaga a noite já recuperada/terminada."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import nucleo as N, rotinas as RT


class ReinicioTests(unittest.TestCase):
    def test_primeira_gravacao_preserva_o_arquivo(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "estado").mkdir()
        arq = base / "estado" / "_rotina.json"
        arq.write_text(json.dumps({"ultima": "noite 2026-12-08", "etapa": "fim", "recuperada": "noite 2026-12-08"}))
        with patch.object(N, "BASE", base), \
                patch.dict(RT.ROTINA, {"em_curso": False, "ultima": "", "etapa": "", "inicio": ""}, clear=True):
            RT.gravar_rotina(espera_fundo_ia=None)
        salvo = json.loads(arq.read_text())
        self.assertEqual(salvo["etapa"], "fim")
        self.assertEqual(salvo["recuperada"], "noite 2026-12-08")
        self.assertEqual(salvo["ultima"], "noite 2026-12-08")


if __name__ == "__main__":
    unittest.main()
