"""2026-12-08.13: Gemini/Codex não recebem "sem terminal, não rode comandos" (o Codex desistia da minuta)."""
import unittest

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.analise as AN


class PromptParaIA(unittest.TestCase):
    PROMPT = "Redija.\n\n" + AN.SEM_TERMINAL + " Não rode comandos nem a planilha (o robô cuida disso)."

    def test_codex_e_gemini_recebem_so_leitura(self):
        for pid in ("codex2", "agy"):
            p = AN.prompt_para_ia(self.PROMPT, pid)
            self.assertNotIn("sem terminal", p)
            self.assertIn("comandos de leitura", p)
            self.assertIn("não rode comandos nem a planilha", p.replace("fora isso, não rode", "não rode"))

    def test_claude_fica_igual(self):
        self.assertEqual(self.PROMPT, AN.prompt_para_ia(self.PROMPT, "conta1"))

    def test_instrucao_real_tem_a_frase_trocavel(self):
        import inspect
        self.assertIn('SEM_TERMINAL + " Não rode comandos nem "', inspect.getsource(AN.instrucao_de))
