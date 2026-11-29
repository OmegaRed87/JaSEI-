import time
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

    def test_sem_caixa_aviso_sem_botao_caixa_e_diario_liberado(self):
        """m1: o aviso não traz 📥 Caixa (repetiria o aviso); m13: Diário Oficial do cadastro e palavras próprias."""
        self._como(111)
        with patch.object(sei_bot.N, "enviar") as env:
            sei_bot.US.avisar_bloqueio()
        rotulos = [b["callback_data"] for l in env.call_args.kwargs["botoes"]["inline_keyboard"] for b in l]
        self.assertEqual(["aj:inicio"], rotulos)
        self.assertTrue(sei_bot.US.permitido("servidor", botao="dm:cad:sim"))
        self.assertTrue(sei_bot.US.permitido("servidor", botao="dmp:add"))

    def test_sem_caixa_toca_caixa_de_ponta_a_ponta(self):
        """m2: 📥 Caixa (go:caixa) → /caixa → aviso de lotação pendente, sem montar a caixa."""
        self.addCleanup(setattr, sei_bot.N.ATUAL, "chat", getattr(sei_bot.N.ATUAL, "chat", None))   # o roteador grava o chat na thread
        cq = {"id": "1", "data": "go:caixa", "message": {"chat": {"id": 111}, "message_id": 5},
              "from": {"first_name": "X"}}
        with patch.object(sei_bot.N, "api"), patch.object(sei_bot.N, "enviar") as env, \
                patch.object(sei_bot.N, "editar"), patch.object(sei_bot.N, "registrar"), \
                patch.object(sei_bot.RT, "avisar_rotina_em_curso"), patch.object(sei_bot.MN, "garantir_teclado"), \
                patch.object(sei_bot.N, "modulo_resumo") as mr:
            sei_bot.RO.tratar_botao(cq)
        self.assertIn(sei_bot.US.MSG_SEM_CAIXA, [c.args[0] for c in env.call_args_list if c.args])
        mr.assert_not_called()

    def test_sem_caixa_so_consulta_publica(self):
        self._como(111)
        P = sei_bot.US.permitido
        self.assertTrue(sei_bot.US.sem_caixa(111))
        self.assertFalse(P("servidor", botao="anl:26180000036710"))
        self.assertFalse(P("servidor", comando="/caixa"))
        self.assertTrue(P("servidor", botao="aj:inicio"))
        self.assertTrue(P("servidor", botao="go:caixa"))
        self.assertTrue(P("servidor", comando="/processo"))
        self.assertFalse(P("servidor", comando="/buscar"))
        self.assertFalse(P("servidor", comando="/buscar", texto="/buscar pavimentação"))
        self.assertTrue(P("servidor", comando="/buscar", texto="/buscar 26.18.000003671-0"))
        self.assertFalse(P("servidor", comando="/buscar", texto="/buscar 26.18.000003671-0 drenagem"))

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
        sei_bot.N.ESPERAS[111] = {"acao": "nome", "ate": time.time() + 600}
        self.addCleanup(sei_bot.N.ESPERAS.pop, 111, None)
        self.assertTrue(P("servidor", comando="Ana", texto="Ana Maria"))
        sei_bot.N.ESPERAS[111]["ate"] = time.time() - 1          # pergunta vencida: não abre o texto livre
        self.assertFalse(P("servidor", comando="buscar", texto="buscar pavimentação"))




class LotacaoPorBotoesTests(unittest.TestCase):
    setUp = LotacaoTests.setUp
    tearDown = LotacaoTests.tearDown

    def _botao(self, acao, resto):
        with patch.object(sei_bot.N, "enviar") as env, patch.object(sei_bot.N, "editar") as ed, \
                patch.object(sei_bot.MN, "continuar_cadastro"), patch.object(sei_bot.N, "BOT_NOME", "bot"):
            sei_bot.US.tratar_botao_admin(acao, resto, 1)
        return env, ed

    def _usuario(self, chat):
        return sei_bot.US.ler_usuarios()["usuarios"].get(str(chat))

    @staticmethod
    def _datas(chamada):
        return [b["callback_data"] for linha in chamada.kwargs["botoes"]["inline_keyboard"] for b in linha]

    def test_ua_so_pergunta_a_caixa(self):
        env, ed = self._botao("ua", "555:servidor")
        self.assertIsNone(self._usuario(555))
        datas = self._datas(ed.call_args)
        for s in U.perfis():
            self.assertIn(f"ul:555:servidor:{s}", datas)
        self.assertIn("ul:555:servidor:-", datas)

    def test_ul_grava_lotacao(self):
        env, ed = self._botao("ul", "555:servidor:GERCON")
        u = self._usuario(555)
        self.assertEqual((u["nivel"], u["lotacao"]), ("servidor", "GERCON"))
        self.assertNotIn("unidades", u)
        self.assertEqual(sei_bot.US.unidades_do_chat(555), ["GERCON"])
        self.assertIn("GERCON", env.call_args_list[0][0][0])

    def test_ul_sem_caixa(self):
        env, ed = self._botao("ul", "555:servidor:-")
        self.assertNotIn("lotacao", self._usuario(555))
        self.assertEqual(sei_bot.US.unidades_do_chat(555), [])
        self.assertIn("ainda não foi confirmada", env.call_args_list[0][0][0])

    def test_ul_sigla_invalida_nao_grava(self):
        self._botao("ul", "555:servidor:XXXX")
        self.assertIsNone(self._usuario(555))

    def test_convidar_sem_lotacao_pergunta(self):
        env, _ = self._botao("uc", "servidor")
        self.assertEqual(sei_bot.US.ler_usuarios()["convites"], {})
        datas = self._datas(env.call_args)
        self.assertIn("cv:servidor:GEREST", datas)
        self.assertIn("cv:servidor:-", datas)

    def test_convite_com_lotacao_e_start(self):
        self._botao("cv", "servidor:GEREST")
        conv = sei_bot.US.ler_usuarios()["convites"]
        (codigo, c), = conv.items()
        self.assertEqual((c["nivel"], c["lotacao"]), ("servidor", "GEREST"))
        with patch.object(sei_bot.N, "enviar"), patch.object(sei_bot.MN, "continuar_cadastro"):
            sei_bot.US.tratar_desconhecido({"chat": {"id": 777}, "from": {"first_name": "Caio"}}, f"/start {codigo}")
        self.assertEqual(self._usuario(777)["lotacao"], "GEREST")

    def test_convite_sem_caixa(self):
        self._botao("cv", "servidor:-")
        (c,) = sei_bot.US.ler_usuarios()["convites"].values()
        self.assertEqual(c["lotacao"], "")

    def test_ut_troca_lotacao_e_tira_dos_extras(self):
        env, _ = self._botao("ut", "222:GERAAM")
        u = self._usuario(222)
        self.assertEqual((u["lotacao"], u["extras"]), ("GERAAM", []))
        self.assertTrue(any(c.kwargs.get("chat") == 222 for c in env.call_args_list))

    def test_ut_limpa_unidades_antigas(self):
        self._botao("ut", "111:GEREST")
        d = sei_bot.US.ler_usuarios()
        d["usuarios"]["111"]["unidades"] = ["GERAAM"]
        sei_bot.US.gravar_usuarios(d)
        self._botao("ut", "111:GERCON")
        u = self._usuario(111)
        self.assertEqual(u["lotacao"], "GERCON")
        self.assertNotIn("unidades", u)

    def test_prefixos_so_admin(self):
        for b in ("ul:1:servidor:GEREST", "cv:servidor:GEREST", "ut:1:GEREST"):
            self.assertFalse(sei_bot.US.permitido("gerente", botao=b))

    def test_uy_diretor_ignora_gerencias_da_diretoria(self):
        d = sei_bot.US.ler_usuarios()
        d["usuarios"]["333"] = {"nome": "Dir", "nivel": "diretor", "lotacao": "DIRPPO"}
        sei_bot.US.gravar_usuarios(d)
        with patch.object(sei_bot.US, "cmd_usuarios"):
            sei_bot.US.tratar_botao_admin("uy", "333:GEREST", 1)
        self.assertEqual(self._usuario(333).get("extras", []), [])

    def test_cartao_mostra_lotacao_e_gerencias_do_diretor(self):
        d = sei_bot.US.ler_usuarios()
        d["usuarios"]["333"] = {"nome": "Dir", "nivel": "diretor", "lotacao": "DIRPPO"}
        sei_bot.US.gravar_usuarios(d)
        with patch.object(sei_bot.N, "editar") as ed:
            sei_bot.US.cmd_usuarios(1, detalhe="333")
        self.assertIn("Lotação: <b>DIRPPO</b>", ed.call_args[0][1])
        rot = {b["callback_data"]: b["text"] for l in ed.call_args.kwargs["botoes"]["inline_keyboard"] for b in l}
        self.assertTrue(rot["uy:333:GEREST"].startswith("📍"))      # m4: vem da diretoria, não desmarca
        self.assertTrue(rot["ut:333:DIRPPO"].startswith("✅"))
        self.assertFalse(rot["ut:333:GEREST"].startswith("✅"))

    def test_cartao_sem_lotacao(self):
        with patch.object(sei_bot.N, "editar") as ed:
            sei_bot.US.cmd_usuarios(1, detalhe="111")
        self.assertIn("não confirmada", ed.call_args[0][1])

    def test_uy_legado_nunca_fica_sem_caixa(self):
        d = sei_bot.US.ler_usuarios()
        d["usuarios"]["444"] = {"nome": "Leo", "nivel": "gerente", "unidades": ["GEREST"]}
        sei_bot.US.gravar_usuarios(d)
        def uy(s):
            with patch.object(sei_bot.US, "cmd_usuarios"):
                sei_bot.US.tratar_botao_admin("uy", f"444:{s}", 1)
            return self._usuario(444)["unidades"]
        self.assertEqual(uy("GEREST"), ["GEREST"])          # única: não tira
        self.assertEqual(uy("GERAAM"), ["GEREST", "GERAAM"])
        self.assertEqual(uy("GEREST"), ["GERAAM"])


class RevisaoFinalLotacaoTests(unittest.TestCase):
    """Revisão final: I2 (relatórios e pessoal pela caixa), m5 (ua:/ul: malformado), m12 (aj:admin sem caixa)."""
    setUp, tearDown = LotacaoTests.setUp, LotacaoTests.tearDown
    _botao, _usuario = LotacaoPorBotoesTests._botao, LotacaoPorBotoesTests._usuario

    def test_relatorios_pela_caixa_e_nao_pelo_local(self):
        R = sei_bot.US.recebe_relatorios
        u = {"nivel": "gerente", "gerencia": "SEINFRA/GEREST", "lotacao": "GERCON", "extras": ["GEREST"]}
        self.assertFalse(R(u, caixa="GEREST"))
        self.assertTrue(R(u, caixa="GERCON"))
        self.assertFalse(R({"nivel": "gerente", "gerencia": "SEINFRA/GEREST"}))          # sem caixa
        self.assertTrue(R({"nivel": "gerente", "gerencia": "outra", "lotacao": "GEREST"}))
        self.assertTrue(R({"nivel": "diretor", "lotacao": "DIRPPO"}))
        self.assertFalse(R({"nivel": "servidor", "lotacao": "GEREST"}))

    def test_ut_recalcula_relatorios(self):
        d = sei_bot.US.ler_usuarios()
        d["usuarios"]["333"] = {"nome": "Gil", "nivel": "gerente", "lotacao": "GERCON", "relatorio": False}
        sei_bot.US.gravar_usuarios(d)
        self._botao("ut", "333:GEREST")
        self.assertTrue(self._usuario(333)["relatorio"])
        self._botao("ut", "333:GERAAM")
        self.assertTrue(self._usuario(333)["relatorio_diario"])

    def test_pessoal_pela_caixa(self):
        d = sei_bot.US.ler_usuarios()
        d["usuarios"].update({"301": {"nome": "G1", "nivel": "gerente", "gerencia": "SEINFRA/GEREST", "lotacao": "GERCON"},
                              "302": {"nome": "G2", "nivel": "gerente", "gerencia": "x", "lotacao": "GEREST"},
                              "303": {"nome": "G3", "nivel": "gerente", "gerencia": "SEINFRA/GEREST"},
                              "304": {"nome": "D1", "nivel": "diretor", "gerencia": "x", "lotacao": "DIRPPO"}})
        sei_bot.US.gravar_usuarios(d)
        chats = sei_bot.R.responsaveis_pessoal("SEINFRA/GEREST", "SEINFRA/DIRPPO")
        self.assertEqual(sorted(chats), [302, 304, 999])
        self.assertFalse(sei_bot.R.ve_pessoal(301, "gerente", {"gerencia": "SEINFRA/GEREST"}))

    def test_pessoal_de_gerencia_sem_perfil_usa_o_local(self):
        """Gerência sem caixa no robô (ex.: GERSOV) não cabe em lotação: o gerente que escreveu ela como local recebe."""
        d = sei_bot.US.ler_usuarios()
        d["usuarios"].update({"401": {"nome": "G", "nivel": "gerente", "gerencia": "SEINFRA/GERSOV", "lotacao": "GEREST"},
                              "402": {"nome": "S", "nivel": "servidor", "gerencia": "SEINFRA/GERSOV"},
                              "403": {"nome": "H", "nivel": "gerente", "gerencia": "SEINFRA/GEREST", "lotacao": "GERCON"}})
        sei_bot.US.gravar_usuarios(d)
        self.assertEqual(sorted(sei_bot.R.responsaveis_pessoal("SEINFRA/GERSOV", "")), [401, 999])
        self.assertNotIn(403, sei_bot.R.responsaveis_pessoal("SEINFRA/GEREST", ""))   # com perfil, só a caixa vale

    def test_ua_ul_malformado_nao_quebra(self):
        for acao, resto in (("ua", "555:xx"), ("ua", "abc:servidor"), ("ul", "555:xx:GEREST"), ("ul", "abc:servidor:GEREST")):
            env, ed = self._botao(acao, resto)
            ed.assert_not_called()
        self.assertIsNone(self._usuario(555))

    def test_sem_caixa_nao_abre_menu_do_admin(self):
        with patch.object(sei_bot.N, "chat_atual", return_value=111):
            self.assertFalse(sei_bot.US.permitido("servidor", botao="aj:admin"))
            self.assertTrue(sei_bot.US.permitido("servidor", botao="aj:inicio"))


if __name__ == "__main__":
    unittest.main()
