"""2026-11-14.4: tarefa fechada pela guarda de memória do Pi (caixa-preta) espera e repete, sem virar erro."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


class CorteMemoriaTests(unittest.TestCase):

    def test_corte_antigo_nao_conta(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "cortes.jsonl"
            arq.write_text(json.dumps({"t": time.time() - 3600}) + "\n")
            with patch.object(sei_bot.AN, "ARQ_CORTES", arq):
                self.assertIsNone(sei_bot.AN.corte_de_memoria(time.time() - 60))


if __name__ == "__main__":
    unittest.main()
