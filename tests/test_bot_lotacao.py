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



class SemCaixaTests(unittest.TestCase):
    setUp = LotacaoTests.setUp
    tearDown = LotacaoTests.tearDown

    def _como(self, chat):
        p = patch.object(sei_bot.N, "chat_atual", return_value=chat)
        p.start()
        self.addCleanup(p.stop)

    def test_sem_caixa_so_consulta_publica(self):
        self._como(111)
        P = sei_bot.US.permitido
        self.assertTrue(sei_bot.US.sem_caixa(111))
        self.assertFalse(P("servidor", botao="anl:26180000036710"))
        self.assertFalse(P("servidor", comando="/caixa"))
        self.assertTrue(P("servidor", botao="aj:inicio"))
        self.assertTrue(P("servidor", botao="go:caixa"))
        self.assertTrue(P("servidor", comando="/processo"))
        self.assertTrue(P("servidor", comando="/buscar"))

    def test_com_caixa_e_admin_nao_sao_sem_caixa(self):
        self.assertFalse(sei_bot.US.sem_caixa(222))
        self.assertFalse(sei_bot.US.sem_caixa(999))
        self._como(222)
        self.assertTrue(sei_bot.US.permitido("servidor", botao="anl:26180000036710"))

    def test_aviso_sem_caixa(self):
        self._como(111)
        with patch.object(sei_bot.N, "enviar") as env:
            sei_bot.US.avisar_bloqueio()
        self.assertIn("Sua lotação ainda não foi confirmada pelo administrador. Até lá, você só consulta "
                      "processos públicos pelo número.", env.call_args[0][0])

    def test_sem_caixa_texto_livre(self):
        self._como(111)
        P = sei_bot.US.permitido
        self.assertTrue(P("servidor", botao="ask:processo"))
        self.assertTrue(P("servidor", comando="26.18.000003671-0", texto="26.18.000003671-0"))
        self.assertTrue(P("servidor", comando="26180000036710", texto="26180000036710"))
        self.assertFalse(P("servidor", comando="oi", texto="oi tudo bem"))
        self.assertFalse(P("servidor", comando="26.18.000003671-0", texto="26.18.000003671-0 analise isso"))
        sei_bot.N.ESPERAS[111] = {"acao": "nome"}
        self.addCleanup(sei_bot.N.ESPERAS.pop, 111, None)
        self.assertTrue(P("servidor", comando="Ana", texto="Ana Maria"))


if __name__ == "__main__":
    unittest.main()
