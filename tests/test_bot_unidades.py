import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class BotUnidadesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        self.usuarios = {"usuarios": {
            "111": {"nome": "Ana", "nivel": "analista", "gerencia": "SEINFRA/GERSOV"},
            "222": {"nome": "Chefe", "nivel": "gerente", "unidades": ["GERCON", "GEREST"]},
        }, "recusados": [], "convites": {}}
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps(self.usuarios), encoding="utf-8")
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.US, "ARQ_USUARIOS", arq),
                        patch.object(sei_bot.N, "CHAT_ID", 999)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_usuario_antigo_vira_gerest(self):
        self.assertEqual(sei_bot.US.ler_usuarios()["usuarios"]["111"]["unidades"], ["GEREST"])
        self.assertEqual(sei_bot.US.unidades_do_chat(111), ["GEREST"])

    def test_admin_tem_todas_as_unidades(self):
        self.assertEqual(sei_bot.US.unidades_do_chat(999), list(U.perfis()))

    def test_unidade_ativa_persiste(self):
        self.assertEqual(sei_bot.US.unidade_ativa_de(222), "GEREST")      # primeira na ordem dos perfis
        sei_bot.US.definir_unidade_ativa(222, "GERCON")
        dados = json.loads((self.base / "estado" / "_unidade_ativa.json").read_text(encoding="utf-8"))
        self.assertEqual(dados["222"], "GERCON")
        self.assertEqual(sei_bot.US.unidade_ativa_de(222), "GERCON")

    def test_nao_aceita_unidade_fora_da_lotacao(self):
        with self.assertRaises(ValueError):
            sei_bot.US.definir_unidade_ativa(111, "GERCON")
        self.assertEqual(sei_bot.US.unidade_ativa_de(111), "GEREST")

    def test_usuario_so_gerest_nao_ve_seletor(self):
        self.assertFalse(sei_bot.US.multiunidade(111))
        self.assertTrue(sei_bot.US.multiunidade(222))
        self.assertTrue(sei_bot.US.multiunidade(999))

    def test_aprovacao_grava_unidades_marcadas(self):
        with patch.object(sei_bot.US, "cmd_usuarios"):
            sei_bot.US.tratar_botao_admin("uy", "111:GERCON", 1)
        self.assertEqual(sei_bot.US.ler_usuarios()["usuarios"]["111"]["unidades"], ["GEREST", "GERCON"])
        with patch.object(sei_bot.US, "cmd_usuarios"):
            sei_bot.US.tratar_botao_admin("uy", "111:GEREST", 1)
        self.assertEqual(sei_bot.US.ler_usuarios()["usuarios"]["111"]["unidades"], ["GERCON"])
        with patch.object(sei_bot.US, "cmd_usuarios"):
            sei_bot.US.tratar_botao_admin("uy", "111:GERCON", 1)          # não deixa sem nenhuma
        self.assertEqual(sei_bot.US.ler_usuarios()["usuarios"]["111"]["unidades"], ["GERCON"])

    def test_atendimento_roda_na_unidade_ativa(self):
        sei_bot.US.definir_unidade_ativa(222, "GERCON")
        visto = {}
        with patch.object(sei_bot.RO, "tratar", side_effect=lambda m: visto.setdefault("u", U.ativa())):
            sei_bot.RO.atender_update({"message": {"chat": {"id": 222}, "text": "oi"}})
        self.assertEqual(visto["u"], "GERCON")


if __name__ == "__main__":
    unittest.main()
