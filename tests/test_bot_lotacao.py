import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class LotacaoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        usuarios = {"usuarios": {
            "111": {"nome": "Ana", "nivel": "servidor"},
            "222": {"nome": "Bia", "nivel": "servidor", "lotacao": "GERCON", "extras": ["GERAAM"]},
        }, "recusados": [], "convites": {}}
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps(usuarios), encoding="utf-8")
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.US, "ARQ_USUARIOS", arq),
                        patch.object(sei_bot.N, "CHAT_ID", 999)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_lotacao_define_caixa(self):
        self.assertEqual(U.unidades_de({"nivel": "servidor", "lotacao": "GERCON"}), ["GERCON"])

    def test_diretor_recebe_gerencias(self):
        self.assertEqual(U.unidades_de({"nivel": "diretor", "lotacao": "DIRPPO"}), ["DIRPPO", "GEREST", "GERCON", "GERAAM"])
        self.assertEqual(U.gerencias_da_diretoria("DIRPPO"), ["GEREST", "GERCON", "GERAAM"])

    def test_extra_soma(self):
        self.assertEqual(U.unidades_de({"nivel": "servidor", "lotacao": "GEREST", "extras": ["GERAAM"]}), ["GEREST", "GERAAM"])

    def test_antigo_sem_lotacao_mantem_unidades(self):
        self.assertEqual(U.unidades_de({"nivel": "gerente", "unidades": ["GEREST", "GERAAM"]}), ["GEREST", "GERAAM"])

    def test_sem_lotacao_sem_caixa(self):
        self.assertEqual(U.unidades_de({"nivel": "servidor"}), [])
        self.assertEqual(U.unidades_de(None), [])

    def test_sem_caixa_ativa_padrao_sem_erro(self):
        self.assertEqual(sei_bot.US.unidades_do_chat(111), [])
        self.assertEqual(sei_bot.US.unidade_ativa_de(111), U.PADRAO)

    def test_botao_uy_mexe_nos_extras_e_nunca_na_lotacao(self):
        def uy(sigla):
            with patch.object(sei_bot.US, "cmd_usuarios"):
                sei_bot.US.tratar_botao_admin("uy", f"222:{sigla}", 1)
            return sei_bot.US.ler_usuarios()["usuarios"]["222"]
        self.assertEqual(uy("GERAAM")["extras"], [])
        self.assertEqual(uy("GEREST")["extras"], ["GEREST"])
        u = uy("GERCON")                                   # lotação: ignorada
        self.assertEqual((u["lotacao"], u["extras"]), ("GERCON", ["GEREST"]))
        self.assertNotIn("unidades", u)


if __name__ == "__main__":
    unittest.main()
