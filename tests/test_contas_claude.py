"""2026-11-26: contas (perfis) do Claude Code escolhidas pelo administrador e troca automática."""
import io
import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.analise as AN
import jasei.contas_claude as CC
import jasei.cota_claude as Q
import jasei.usuarios as US
from jasei import rotinas as RT, roteador as RO
from jasei.ia import catalogo, cotas

AGORA = datetime(2026, 11, 26, 10, 0)


class _Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.casa = Path(t.name)
        for p in (".claude", ".claude-conta2", ".claude-conta3"):
            (self.casa / p).mkdir()
        for alvo, patcher in ((CC.Path, patch.object(CC.Path, "home", return_value=self.casa)),
                              (CC, patch.object(CC, "arq", lambda: self.casa / "contas_claude.json")),
                              (CC, patch.object(CC, "arq_aviso_ia", lambda: self.casa / "_aviso_ia.json"))):
            patcher.start()
            self.addCleanup(patcher.stop)


class EnvEIdentidadeTests(_Base):
    def test_leitura_do_navegador_recebe_data_e_sobrevive_a_gravacao_sem_data(self):
        CC.ler(criar=True)
        (self.casa / ".claude.json").write_text(json.dumps({"oauthAccount": {
            "emailAddress": "conta@exemplo.test", "organizationUuid": "org-1", "organizationName": "Org"}}))
        dados = {"ok": True, "conta": "conta@exemplo.test", "organizacao": "org-1",
                 "sessao_pct": .25, "semana_pct": .4}
        with (patch.object(Q, "claude_email", return_value=dados["conta"]),
              patch.object(Q.subprocess, "run", return_value=Mock(stdout=json.dumps(dados))),
              patch.object(Q, "registrar_leitura_da_conta", return_value=True),
              patch.dict(Q.PLANO, clear=True)):
            self.assertTrue(Q._ler_plano_auto(""))
        uso = CC.ler()["uso"]["conta1"]
        self.assertLess(datetime.now() - datetime.fromisoformat(uso["lido_em"]), timedelta(minutes=1))
        self.assertTrue(cotas.leituras()["conta1"]["valida"])
        CC.guardar_uso("conta1", {"sessao_pct": .99})
        self.assertEqual(CC.ler()["uso"]["conta1"], uso)

    def test_atualizacao_da_noite_ignora_perfis_desligados_mesmo_quando_forcada(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["gemini_desligadas_migradas"] = True
        for pid, dados in cfg["contas"].items():
            dados["ligada"] = pid in ("conta1", "agy")
        with (patch.object(catalogo, "ler_piloto", return_value=cfg),
              patch.object(RT, "sys", new=SimpleNamespace(modules={})),
              patch.object(CC, "ler_uso") as claude,
              patch.object(CC.AG, "ler_uso") as externa,
              patch.object(CC.AG, "identidade") as identidade):
            RT.ler_uso_de_todas(frescas=True)
        claude.assert_called_once_with("conta1")
        externa.assert_called_once_with("agy")
        identidade.assert_not_called()

    def test_conta1_tira_config_dir_e_conta2_define(self):
        self.assertNotIn("CLAUDE_CONFIG_DIR", CC.env_do_perfil("conta1", {"CLAUDE_CONFIG_DIR": "x", "A": "1"}))
        env = CC.env_do_perfil("conta2", {"A": "1"})
        self.assertEqual(str(self.casa / ".claude-conta2"), env["CLAUDE_CONFIG_DIR"])
        self.assertEqual("1", env["A"])

    def test_identidade_da_conta1_e_das_outras(self):
        (self.casa / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "Lucas@X.com", "organizationName": "Org L"}}))
        (self.casa / ".claude-conta3" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "g@y.com", "organizationName": "LI2T"}}))
        self.assertEqual({"email": "lucas@x.com", "org": "Org L"}, CC.identidade("conta1"))
        self.assertEqual({"email": "g@y.com", "org": "LI2T"}, CC.identidade("conta3"))
        self.assertEqual({}, CC.identidade("conta2"))

    def test_registro_so_nasce_ao_pedir(self):
        CC.ler()
        CC.guardar_uso("conta2", {"sessao_pct": 0.1})
        self.assertFalse(CC.arq().exists())
        CC.ler(criar=True)
        self.assertTrue(CC.arq().exists())

    def test_registro_criado_com_as_pastas_existentes(self):
        d = CC.ler()
        self.assertEqual(["conta1", "conta2", "conta3"], [p["id"] for p in d["perfis"]])

    def test_registro_ilegivel_e_preservado_com_uma_copia(self):
        caminho = CC.arq()
        caminho.write_bytes(b'{"incompleto":')
        with (patch.object(CC.N, "evento") as evento,
              patch.object(CC.N, "enviar", side_effect=OSError) as enviar):
            d = CC.ler(criar=True)
            self.assertEqual(d["ativo"], "conta1")
            CC._gravar(d)
            CC.ler()
        self.assertTrue(all(c.kwargs["onde"] == "contas_claude.ler" for c in evento.call_args_list))
        evento.assert_called()
        self.assertEqual(caminho.read_bytes(), b'{"incompleto":')
        copias = list(self.casa.glob("contas_claude.json.ilegivel-*"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(copias[0].read_bytes(), caminho.read_bytes())
        enviar.assert_called_once()
        self.assertEqual(enviar.call_args.kwargs["chat"], CC.N.CHAT_ID)
        self.assertIn(copias[0].name, enviar.call_args.args[0])
        caminho.write_text(json.dumps(d))
        d["auto"] = False
        CC._gravar(d)
        self.assertFalse(CC.ler()["auto"])






class AvisoIATests(_Base):
    def editar(self, msg_id, texto, **kwargs):
        CC.N.EDICAO.ok = True
        return msg_id

    def setUp(self):
        super().setUp()
        p = patch.dict(CC.N.ULTIMA_MSG, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def enviar(self, *a, **k):
        self.proximo += 1
        CC.N.marcar_ultima_msg(CC.N.CHAT_ID, self.proximo)   # como o api() real faz
        return self.proximo





    def test_erro_127_com_programa_presente_nao_dispara_aviso(self):
        with (patch.object(CC.N, "enviar") as enviar,
              patch.object(AN, "achar_claude", return_value="/bin/claude")):
            Q.explicar_claude(127, "claude not found")
            enviar.assert_not_called()
            self.assertFalse(CC.arq_aviso_ia().exists())





class BotoesTests(_Base):
    def test_tela_contas_mostra_login_da_conta1_pelo_perfil_claude(self):
        (self.casa / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "conta1@exemplo.test"}}))
        with (patch.object(US, "nivel_de", return_value="admin"),
              patch.object(catalogo, "ler_piloto", return_value=deepcopy(catalogo.PADRAO)),
              patch.object(CC, "_identidade_slot", wraps=CC._identidade_slot) as externa,
              patch.object(RT, "avisar_rotina_em_curso"),
              patch.object(RO.PJ, "sair"),
              patch.object(CC.N, "api"),
              patch.object(CC.N, "registrar"),
              patch.object(CC.N, "ATUAL", new=SimpleNamespace()),
              patch.object(CC.N, "editar") as editar):
            RO.tratar_botao({"id": "1", "data": "go:contas_claude",
                             "message": {"message_id": 123, "chat": {"id": CC.N.CHAT_ID}}})
        self.assertTrue(all(c.args[0] in CC.AG.CONTAS for c in externa.call_args_list))
        editar.assert_called_once()
        self.assertIn("conta1@exemplo.test", editar.call_args.args[1])
        self.assertIn("inline_keyboard", editar.call_args.kwargs["botoes"])

    def test_ccl_so_do_administrador(self):
        self.assertFalse(US.permitido("servidor", botao="ccl:ler"))
        self.assertFalse(US.permitido("gerente", botao="go:contas_claude"))
        self.assertFalse(US.permitido("diretor", comando="/contas"))
        self.assertTrue(US.permitido("admin", botao="ccl:ler"))



if __name__ == "__main__":
    unittest.main()






class PedidosDoDono26_11Tests(_Base):
    """Dono, 26/11: ler o uso de todas as contas a cada troca; Aprofundar todas troca só pelo limite real."""



    def test_ler_todas_uma_por_vez(self):
        CC.LENDO.acquire()
        try:
            with patch.object(CC.N, "enviar"):
                self.assertFalse(CC.ler_todas())
        finally:
            CC.LENDO.release()
