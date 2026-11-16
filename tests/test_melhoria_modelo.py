"""Avaliação semanal dos agentes: não força modelo nem esforço quando a configuração é vazia.

Ela nasceu com Opus em esforço máximo, o que só cabia logo depois do reinício do plano.
Sem a sobreposição, segue as diretrizes básicas do agente (CLAUDE_MODELO) e passa a caber
na sobra da semana.
"""
import unittest
from unittest.mock import patch

import sei_bot


def _cmd(instrucao="🧭 avalie a semana"):
    with patch.object(sei_bot.AN, "tipo_da_instrucao", return_value="melhoria"), \
         patch.object(sei_bot.AN, "achar_claude", return_value="/usr/bin/claude"):
        return sei_bot.AN.comando_claude(instrucao)


class MelhoriaModeloTests(unittest.TestCase):
    def test_sem_configuracao_nao_sobrepoe_modelo_nem_esforco(self):
        with patch.object(sei_bot.N, "MELHORIA_MODELO", ""), \
             patch.object(sei_bot.N, "MELHORIA_ESFORCO", ""):
            cmd = _cmd()
        self.assertNotIn("--effort", cmd, "esforço não deve ser forçado")
        self.assertNotIn("opus", " ".join(cmd), "modelo não deve ser forçado para Opus")

    def test_configuracao_explicita_continua_valendo(self):
        """Quem quiser voltar a forçar o modelo continua podendo."""
        with patch.object(sei_bot.N, "MELHORIA_MODELO", "opus"), \
             patch.object(sei_bot.N, "MELHORIA_ESFORCO", "max"):
            cmd = _cmd()
        self.assertIn("--model", cmd)
        self.assertIn("opus", cmd)
        self.assertIn("--effort", cmd)
        self.assertIn("max", cmd)

    def test_as_ferramentas_da_avaliacao_nao_mudam(self):
        """A avaliação só lê e grava na pasta dela: isso não pode afrouxar junto."""
        with patch.object(sei_bot.N, "MELHORIA_MODELO", ""), \
             patch.object(sei_bot.N, "MELHORIA_ESFORCO", ""):
            cmd = _cmd()
        self.assertIn("--permission-mode", cmd)
        self.assertIn("dontAsk", cmd)
        self.assertIn("Edit(./relatorios/melhorias/**)", cmd)   # 2026-11-05.8: só a pasta de melhorias


if __name__ == "__main__":
    unittest.main()
