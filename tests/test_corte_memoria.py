"""2026-11-14.4: tarefa fechada pela guarda de memória do Pi (caixa-preta) espera e repete, sem virar erro."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


class CorteMemoriaTests(unittest.TestCase):
    def test_claude_fechado_por_memoria_repete(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "cortes.jsonl"
            chamadas = []

            def falso(instrucao, painel):
                chamadas.append(1)
                if len(chamadas) == 1:
                    arq.write_text(json.dumps({"t": time.time(), "retomar_em": 0, "mb": 4000, "cmd": "chromium"}) + "\n")
                    return -9, "", 0
                return 0, "ok", 0

            with patch.object(sei_bot.AN, "ARQ_CORTES", arq), patch.object(sei_bot.AN, "_rodar_claude", falso), \
                    patch.object(sei_bot.Q, "cota_permite", return_value=(True, "")), \
                    patch.object(sei_bot.Q, "registrar_uso_claude"), patch.object(sei_bot.N, "evento"), \
                    patch.object(sei_bot.AN, "aguardar_memoria", return_value=True), \
                    patch.object(sei_bot.RT, "tem_internet", return_value=True):
                self.assertEqual((0, "ok"), sei_bot.AN.rodar_claude("analisar-minucioso.md x"))
        self.assertEqual(2, len(chamadas))

    def test_corte_antigo_nao_conta(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "cortes.jsonl"
            arq.write_text(json.dumps({"t": time.time() - 3600}) + "\n")
            with patch.object(sei_bot.AN, "ARQ_CORTES", arq):
                self.assertIsNone(sei_bot.AN.corte_de_memoria(time.time() - 60))


if __name__ == "__main__":
    unittest.main()
