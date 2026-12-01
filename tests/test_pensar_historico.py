import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from jasei import pensar as PJ


D = "26180000000010"
OCULTO = "26.18.000000002-0"
OCULTOS = {"26180000000020"}


class PensarHistorico(unittest.TestCase):
    def setUp(self):
        pasta = self.enterContext(tempfile.TemporaryDirectory())
        self.raiz = self.enterContext(patch.object(PJ.sei_unidades, "raiz", return_value=Path(pasta)))

    def test_texto_com_oculto_nao_e_gravado(self):
        PJ.acrescentar(123, D, "claude", f"veja o {OCULTO}", OCULTOS)

        self.assertFalse(PJ.arquivo(123, D).exists())
        self.assertEqual(PJ.carregar(123, D)["turnos"], [])

    def test_historico_corta_em_12_mil_e_resume_o_antigo(self):
        for i in range(40):
            PJ.acrescentar(123, D, "pessoa", f"pergunta {i} " + "x" * 600, set())

        hist = PJ.carregar(123, D)
        texto = PJ.para_prompt(hist)
        self.assertLessEqual(len(texto), 12000)
        self.assertIn("pergunta 39", texto)
        self.assertTrue(hist["resumo_antigo"].startswith("Antes:"))
        self.assertIn(hist["resumo_antigo"], texto)
        self.assertEqual(len(hist["turnos"]), 40)

    def test_historico_de_8_dias_volta_vazio(self):
        PJ.acrescentar(123, D, "pessoa", "pergunta antiga", set())
        hist = PJ.carregar(123, D)
        hist["turnos"][0]["em"] = (datetime.now() - timedelta(days=8)).isoformat()
        PJ.N._gravar_json_atomico(PJ.arquivo(123, D), hist)

        self.assertEqual(PJ.carregar(123, D)["turnos"], [])

    def test_prompt_filtra_processo_que_virou_oculto(self):
        PJ.acrescentar(123, D, "claude", f"veja o {OCULTO}", set())
        PJ.acrescentar(123, D, "pessoa", "qual é o prazo?", set())
        hist = PJ.carregar(123, D)
        hist["resumo_antigo"] = f"Antes: veja o {OCULTO}"

        texto = PJ.para_prompt(hist, ocultos=OCULTOS)
        self.assertNotIn("veja", texto)
        self.assertIn("qual é o prazo?", texto)

    def test_apagar_respeita_pessoa_processo_e_unidade(self):
        PJ.acrescentar(123, D, "pessoa", "primeira caixa", set())
        primeira = PJ.arquivo(123, D)
        self.raiz.return_value = self.raiz.return_value / "outra_caixa"
        self.assertEqual(PJ.carregar(123, D)["turnos"], [])
        for chat, digitos in ((123, D), (123, "2"), (1234, D)):
            PJ.acrescentar(chat, digitos, "pessoa", "segunda caixa", set())

        PJ.apagar(123, D)
        self.assertEqual(PJ.carregar(123, D)["turnos"], [])
        self.assertEqual(PJ.apagar_do_chat(123), 1)
        self.assertEqual(PJ.apagar_do_chat(123), 0)
        self.assertTrue(PJ.arquivo(1234, D).exists())
        self.assertTrue(primeira.exists())
