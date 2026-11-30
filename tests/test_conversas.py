"""30/11: registro do que as pessoas digitam e do que o robô responde, para o administrador consultar."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


class Conversas(unittest.TestCase):
    def setUp(self):
        sei_bot.RO.SENHA_PEDIDA.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (patch.object(sei_bot.N, "ARQ_CONVERSAS", Path(self.tmp.name) / "conversas.jsonl"),
                  patch.object(sei_bot.N, "CHAT_ID", 999), patch.dict(os.environ, {"SEI_EVENTOS_REAIS": "1"})):
            p.start()
            self.addCleanup(p.stop)

    def test_registra_pessoa_e_robo_e_deixa_o_admin_de_fora(self):
        sei_bot.N.conversa(222, "pessoa", "qual o prazo do 26.18?")
        sei_bot.N.conversa(222, "robô", "<b>Prazo</b> em 05/12")
        sei_bot.N.conversa(999, "pessoa", "do administrador")
        regs = sei_bot.US.ler_conversas("222")
        self.assertEqual([(r["quem"], r["texto"]) for r in regs], [("robô", "Prazo em 05/12"), ("pessoa", "qual o prazo do 26.18?")])
        self.assertEqual(sei_bot.US.ler_conversas(), regs)

    def test_senha_de_assinatura_nao_vai_para_o_registro(self):
        with patch.dict(sei_bot.N.ESPERAS, {222: {"acao": "senha_assinatura", "ate": 9e9}}), \
                patch.object(sei_bot.US, "nivel_de", return_value=None), patch.object(sei_bot.US, "tratar_desconhecido"):
            sei_bot.RO.tratar({"message_id": 5, "chat": {"id": 222, "type": "private"}, "text": "MinhaSenha123"})
            sei_bot.RO.tratar({"chat": {"id": 222}, "text": "/planilha"})   # vindo de botão: não registra
        textos = [r["texto"] for r in sei_bot.US.ler_conversas("222")]
        self.assertEqual(len(textos), 1)
        self.assertNotIn("MinhaSenha123", str(textos))

    def test_senha_redigitada_e_recusado_nao_vao_para_o_registro(self):
        with patch.dict(sei_bot.N.ESPERAS, {222: {"acao": "senha_assinatura", "ate": 9e9}}), \
                patch.object(sei_bot.US, "nivel_de", return_value=None), patch.object(sei_bot.US, "tratar_desconhecido"):
            sei_bot.RO.tratar({"message_id": 5, "chat": {"id": 222, "type": "private"}, "text": "errada1"})
        with patch.object(sei_bot.US, "nivel_de", return_value=None), patch.object(sei_bot.US, "tratar_desconhecido"):
            sei_bot.RO.tratar({"message_id": 6, "chat": {"id": 222, "type": "private"}, "text": "Certa#2026"})
            sei_bot.RO.tratar({"message_id": 7, "chat": {"id": 222, "type": "private"}, "text": "obrigado pela ajuda"})
            with patch.object(sei_bot.US, "ler_usuarios", return_value={"usuarios": {}, "recusados": [333], "convites": {}}):
                sei_bot.RO.tratar({"message_id": 8, "chat": {"id": 333, "type": "private"}, "text": "spam"})
        textos = str(sei_bot.US.ler_conversas())
        self.assertNotIn("errada1", textos)
        self.assertNotIn("Certa#2026", textos)
        self.assertIn("obrigado pela ajuda", textos)
        self.assertNotIn("spam", textos)

    def test_tela_e_so_do_admin(self):
        sei_bot.N.conversa(222, "pessoa", "oi")
        with patch.object(sei_bot.N, "editar") as ed:
            sei_bot.US.tratar_botao_admin("uv", "222:1", 1)
            sei_bot.US.tratar_botao_admin("uv", "x;y:1", 1)         # malformado: ignora
        self.assertEqual(ed.call_count, 1)
        self.assertIn("oi", ed.call_args[0][1])
        self.assertFalse(sei_bot.US.permitido("gerente", botao="uv:222:1"))


if __name__ == "__main__":
    unittest.main()
