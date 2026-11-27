"""M-20261107-4/5: teto de consumo só na profunda automática; interrompida sai da fila automática."""
import unittest
from unittest.mock import patch

import sei_bot


class TetoTests(unittest.TestCase):
    def test_2026_11_27_sem_teto_por_padrao(self):
        self.assertFalse(sei_bot.AN.TETO_CONSUMO_PROFUNDA_AUTO)          # dono: não parar por tamanho
        self.assertFalse(sei_bot.AN.interrompida_pelo_teto("", "", 50.0))

    @patch.object(sei_bot.AN, "TETO_CONSUMO_PROFUNDA_AUTO", 7.0)        # o mecanismo continua, se um dia religar
    def test_teto_so_na_profunda_automatica(self):
        instr = "Análise minuciosa (profunda) do processo X"
        with patch.object(sei_bot.AN, "tipo_da_instrucao", return_value="minuciosa"), \
                patch.object(sei_bot.AN, "modelo_para", return_value=""), \
                patch.object(sei_bot.AN, "achar_claude", return_value="/usr/bin/claude"):
            self.assertNotIn("--max-budget-usd", sei_bot.AN.comando_claude(instr))
            sei_bot.AN.PROFUNDA_AUTO.ativa = True
            try:
                cmd = sei_bot.AN.comando_claude(instr)
            finally:
                sei_bot.AN.PROFUNDA_AUTO.ativa = False
            self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], str(sei_bot.AN.TETO_CONSUMO_PROFUNDA_AUTO))

    @patch.object(sei_bot.AN, "TETO_CONSUMO_PROFUNDA_AUTO", 7.0)
    def test_reconhece_interrupcao_pelo_teto(self):
        self.assertTrue(sei_bot.AN.interrompida_pelo_teto("Error: exceeded max budget", "", 1.0))
        self.assertTrue(sei_bot.AN.interrompida_pelo_teto("", "", sei_bot.AN.TETO_CONSUMO_PROFUNDA_AUTO))
        self.assertFalse(sei_bot.AN.interrompida_pelo_teto("erro de rede", "", 0.4))
        # Claude Code 2.1.332: toda saída JSON traz "refused":{...,"budget":0}
        saida = '{"type":"result","refused":{"depth_limit":0,"concurrency_limit":0,"budget":0},"total_cost_usd":4.9}'
        self.assertFalse(sei_bot.AN.interrompida_pelo_teto("análise gravada", saida, None))


if __name__ == "__main__":
    unittest.main()
