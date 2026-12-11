"""11/12/2026 (dono): /planilha diz de quando é a última leitura da caixa e pergunta se manda já ou atualiza antes."""
import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_bot


class PlanilhaPerguntaTests(unittest.TestCase):
    def test_pergunta_com_a_hora_e_dois_botoes(self):
        CM, N = sei_bot.CM, sei_bot.N
        with TemporaryDirectory() as d:
            (Path(d) / "estado").mkdir()
            (Path(d) / "estado" / "_ordem_caixa.json").write_text(json.dumps({"em": "2026-12-11T09:02"}))
            (Path(d) / "estado" / "_ordem_conferida.json").write_text(json.dumps({"em": "2026-12-11T09:28"}))
            with patch.object(CM.sei_unidades, "raiz", return_value=Path(d)), patch.object(N, "enviar") as enviar, \
                    patch.object(CM, "gerar_e_enviar_planilha") as gerar:
                self.assertEqual(CM.ultima_leitura_caixa(), datetime(2026, 12, 11, 9, 28))
                sei_bot.RO.tratar({"chat": {"id": N.CHAT_ID}, "text": "/planilha"})
        gerar.assert_not_called()
        texto, botoes = enviar.call_args.args[0], enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertIn("09:28", texto)
        self.assertIn("meia hora", texto)
        self.assertEqual([l[0]["callback_data"] for l in botoes], ["go:planilha_ja", "go:planilha_atualizar"])

    def test_quando_texto(self):
        agora = datetime(2026, 12, 11, 10, 0)
        self.assertEqual(sei_bot.CM.quando_texto(datetime(2026, 12, 11, 9, 28), agora), "hoje às 09:28")
        self.assertEqual(sei_bot.CM.quando_texto(datetime(2026, 12, 10, 4, 13), agora), "ontem às 04:13")
        self.assertEqual(sei_bot.CM.quando_texto(datetime(2026, 12, 1, 4, 13), agora), "01/12 às 04:13")

    def test_servidor_pode_atualizar(self):
        self.assertTrue(sei_bot.US.permitido("servidor", botao="go:planilha_atualizar"))
