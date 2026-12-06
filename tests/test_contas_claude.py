"""2026-11-26: contas (perfis) do Claude Code escolhidas pelo administrador e troca automática."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401  (carrega os módulos do robô)
import jasei.analise as AN
import jasei.contas_claude as CC
import jasei.cota_claude as Q
import jasei.usuarios as US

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
                              (CC, patch.object(CC, "trocou_em", 0.0)),
                              (CC, patch.object(CC, "_ultima_tentativa", 0.0)),
                              (CC, patch.object(CC, "_avisou_todas", ""))):
            patcher.start()
            self.addCleanup(patcher.stop)


class EnvEIdentidadeTests(_Base):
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
        self.assertTrue(d["auto"] and d["ativo"] == "conta1")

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


class TrocaAutomaticaTests(_Base):
    """Cada conta tem uma "situação" simulada: o que a conta ativa vê em esgotada()."""
    def montar(self, estados, motivo="limite de 5 h do Claude"):
        CC.ler(criar=True)                       # na produção nasce na partida do robô
        self.estados, self.motivo = estados, motivo
        self.usadas = []

        def usar(pid, por=""):
            self.usadas.append(pid)
            d = CC.ler(criar=True)
            d["ativo"] = pid
            CC._gravar(d)
            return self.estados.get(pid) != "deslogada", ""
        return [patch.object(CC, "esgotada", side_effect=lambda *a, **k: self.motivo if self.estados[CC.ativo()] == "cheia" else ""),
                patch.object(CC, "usar", side_effect=usar),
                patch.object(Q, "ler_plano_auto", return_value=True),
                patch.object(CC.N, "enviar"), patch.object(CC, "_bloqueada_salva", return_value=False),
                patch.object(CC, "ler_todas"), patch.object(CC, "ler_uso", return_value=None)]

    def rodar(self, estados):
        ps = self.montar(estados)
        mocks = [p.start() for p in ps]
        for p in ps:
            self.addCleanup(p.stop)
        r = CC.trocar_se_esgotada(AGORA)
        return r, mocks[1], mocks[3]

    def test_troca_para_a_que_serve_sem_mensagem(self):
        r, usar, env = self.rodar({"conta1": "cheia", "conta2": "cheia", "conta3": "livre"})
        self.assertEqual("conta3", r)
        self.assertEqual(["conta2", "conta3"], self.usadas)
        env.assert_not_called()                            # 2026-11-27.6 (dono): vai para o relatório de uso
        t = CC.ler()["trocas"][-1]
        self.assertEqual(("conta1", "conta3"), (t["de"], t["para"]))

    def test_conta_deslogada_e_pulada(self):
        r, *_ = self.rodar({"conta1": "cheia", "conta2": "deslogada", "conta3": "livre"})
        self.assertEqual("conta3", r)

    def test_auto_desligado_nao_troca(self):
        d = CC.ler(criar=True)
        d["auto"] = False
        CC._gravar(d)
        r, usar, _ = self.rodar({"conta1": "cheia", "conta2": "livre", "conta3": "livre"})
        self.assertIsNone(r)
        usar.assert_not_called()

    def test_nenhuma_serve_volta_a_original_espera_20_min_e_avisa_uma_vez(self):
        r, usar, env = self.rodar({"conta1": "cheia", "conta2": "cheia", "conta3": "cheia"})
        self.assertIsNone(r)
        self.assertEqual("conta1", CC.ativo())
        self.assertEqual("conta1", self.usadas[-1])
        env.assert_called_once()
        n = len(self.usadas)
        self.assertIsNone(CC.trocar_se_esgotada(AGORA))          # dentro dos 20 min: nem tenta
        self.assertEqual(n, len(self.usadas))
        CC._ultima_tentativa = 0.0
        CC.trocar_se_esgotada(AGORA)
        env.assert_called_once()                                # aviso só uma vez por dia

    def test_aviso_de_espera_formata_reinicio_e_informa_folga_do_gemini(self):
        casos = [("2026-11-26T12:50", "hoje às 12:50", False),
                 ("2026-11-27 02:50", "amanhã às 02:50", True),
                 ("2026-12-06T02:50", "06/12 às 02:50", False)]
        estados = dict.fromkeys(("conta1", "conta2", "conta3"), "cheia")
        for reinicio, esperado, gemini in casos:
            with (self.subTest(reinicio=reinicio), patch.object(CC, "_ultima_tentativa", 0),
                  patch.object(CC, "_avisou_todas", ""), patch.object(Q, "cota_batida", return_value=(0, reinicio)),
                  patch.object(AN, "gemini_no_rodizio", return_value=gemini)):
                _, _, enviar = self.rodar(estados)
                enviar.assert_called_once()
                aviso = enviar.call_args.args[0]
                self.assertIn(f"(o mais cedo volta {esperado}).", aviso)
                self.assertNotIn(reinicio, aviso)
                self.assertEqual(aviso.endswith(" As análises seguem no Gemini."), gemini)

    def test_troca_com_sucesso_nao_aciona_a_espera(self):
        self.rodar({"conta1": "cheia", "conta2": "livre", "conta3": "livre"})
        self.assertEqual(0.0, CC._ultima_tentativa)

    def test_conta_em_uso_boa_nao_faz_nada(self):
        r, usar, _ = self.rodar({"conta1": "livre", "conta2": "livre", "conta3": "livre"})
        self.assertIsNone(r)
        usar.assert_not_called()

    def test_troca_ignora_contas_desligadas_e_restritas(self):
        d = CC.ler(criar=True)
        d["gemini_desligadas"] = ["conta2"]
        d["restricoes"] = {"conta3": {"ate": "2026-11-27T10:00:00", "so_noite": True}}
        CC._gravar(d)
        r, usar, _ = self.rodar({"conta1": "cheia", "conta2": "livre", "conta3": "livre"})
        self.assertIsNone(r)
        usar.assert_not_called()

    def test_plano_do_dia_exclui_contas_desligadas_e_restritas(self):
        d = CC.ler(criar=True)
        d["gemini_desligadas"] = ["conta2"]
        d["restricoes"] = {"conta3": {"ate": "2026-11-27T10:00:00", "so_noite": True}}
        d["uso"] = {"conta1": {"sessao_pct": 0.5}, "conta2": {"sessao_pct": 0.0}, "conta3": {"sessao_pct": 0.0}}
        CC._gravar(d)
        with patch.object(CC, "identidade", return_value={"email": "a@x.com"}), \
                patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(CC, "leitura_vale", return_value=True), \
                patch.object(CC, "usar") as usar, patch.object(CC.N, "evento") as evento, \
                patch.object(CC.N, "AGY_MODO", "desligado"):
            self.assertEqual(CC.plano_dia(AGORA, ler_agora=False), "conta1")
        usar.assert_not_called()
        self.assertEqual(evento.call_args.kwargs["folgas_5h"], {"conta1": 0.5})

    def test_candidata_com_bloqueio_salvo_nem_e_sondada(self):
        ps = self.montar({"conta1": "cheia", "conta2": "livre", "conta3": "livre"})
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        with patch.object(CC, "_bloqueada_salva", side_effect=lambda pid, a: pid == "conta2"):
            self.assertEqual("conta3", CC.trocar_se_esgotada(AGORA))
        self.assertEqual(["conta3"], self.usadas)

    def test_bloqueada_salva_le_o_arquivo_de_cota_da_conta(self):
        pasta = self.casa / "cotas"
        pasta.mkdir()
        (self.casa / ".claude-conta2" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "g@y.com", "organizationName": "LDT"}}))
        with patch.object(Q, "PASTA_COTAS", pasta):
            arq = Q.arq_cota_de({"email": "g@y.com", "org": "LDT", "plano": "team"})
            arq.write_text(json.dumps({"bloqueado_ate": "2026-11-26T12:00"}))
            self.assertTrue(CC._bloqueada_salva("conta2", AGORA))
            self.assertFalse(CC._bloqueada_salva("conta2", datetime(2026, 11, 26, 13, 0)))


class UsarETemposTests(_Base):
    def test_sem_login_volta_ao_perfil_anterior(self):
        with patch.object(Q, "conta_logada", return_value=None), patch.object(Q, "conferir_conta") as conf:
            ok, motivo = CC.usar("conta2")
        self.assertFalse(ok)
        self.assertIn("claude2", motivo)
        self.assertEqual("conta1", CC.ativo())
        self.assertEqual(2, conf.call_count)          # vai e volta: a cota acompanha a conta de volta

    def test_com_login_grava_confere_e_marca_a_troca(self):
        with patch.object(Q, "conta_logada", return_value={"email": "a@b", "org": "LDT", "plano": "team"}), \
                patch.object(Q, "ler_conta", return_value={"email": "a@b", "org": "LDT", "plano": "team"}), \
                patch.object(CC, "identidade", return_value={"email": "a@b", "org": "LDT"}), \
                patch.object(Q, "conferir_conta") as conf, patch.object(Q, "ler_plano_auto") as lp:
            ok, _ = CC.usar("conta2")
        self.assertTrue(ok)
        self.assertEqual("conta2", CC.ativo())
        conf.assert_called_once()
        lp.assert_not_called()
        self.assertGreater(CC.trocou_em, 0)

    def test_uso_de_chamada_anterior_a_troca_nao_toca_a_cota(self):
        CC.trocou_em = 100.0
        with patch.object(Q, "registrar_consumo") as cons, patch.object(Q.N, "evento") as ev:
            Q.registrar_uso_claude(50.0, "limit", True, 0.1, "analise")
        cons.assert_not_called()
        ev.assert_called_once()

    def test_leitura_do_plano_descartada_se_a_conta_mudou(self):
        def le():
            d = CC.ler(criar=True)
            d["ativo"] = "conta2"
            CC._gravar(d)
            return {"ok": True, "sessao_pct": 0.5}
        with patch.object(Q, "ler_uso_pelo_claude_code", side_effect=le), patch.object(Q, "registrar_leitura_plano") as reg:
            self.assertFalse(Q.ler_plano_auto(forcar=True))
        reg.assert_not_called()


class RodarClaudeTrocaTests(_Base):
    def test_cota_negada_troca_e_reavalia(self):
        import jasei.analise as AN
        permite = iter([(False, "limite"), (True, "")])
        with patch.object(AN.Q, "cota_permite", side_effect=lambda *a, **k: next(permite)), \
                patch.object(AN.Q, "custo_previsto", return_value=0), \
                patch.object(CC, "trocar_se_esgotada", return_value="conta2") as tr, \
                patch.object(AN, "_rodar_claude", return_value=(0, "ok", None)) as rc, \
                patch.object(AN.Q, "registrar_uso_claude"), patch.object(AN.N, "evento"):
            codigo, saida = AN.rodar_claude("instrucao teste", tipo="analise")
        self.assertEqual(0, codigo)
        tr.assert_called_once()
        rc.assert_called_once()

    def test_limite_na_chamada_troca_e_tenta_de_novo(self):
        import jasei.analise as AN
        respostas = iter([(1, "limit", None), (0, "ok", None)])
        with patch.object(AN.Q, "cota_permite", return_value=(True, "")), patch.object(AN.Q, "custo_previsto", return_value=0), \
                patch.object(AN.Q, "limite_do_plano", side_effect=lambda t: t == "limit"), \
                patch.object(CC, "trocar_se_esgotada", return_value="conta2") as tr, \
                patch.object(AN, "_rodar_claude", side_effect=lambda *a: next(respostas)) as rc, \
                patch.object(AN.Q, "registrar_uso_claude"), patch.object(AN.N, "evento"):
            codigo, _ = AN.rodar_claude("instrucao teste", tipo="analise")
        self.assertEqual(0, codigo)
        self.assertEqual(2, rc.call_count)


class BotoesTests(_Base):
    def test_ccl_so_do_administrador(self):
        self.assertFalse(US.permitido("servidor", botao="ccl:usar:conta2"))
        self.assertFalse(US.permitido("gerente", botao="go:contas_claude"))
        self.assertFalse(US.permitido("diretor", comando="/contas"))
        self.assertTrue(US.permitido("admin", botao="ccl:ler"))

    def test_tela_marca_a_conta_em_uso_e_alterna_auto(self):
        with patch.object(CC.N, "enviar") as env, patch.object(CC.AG, "identidade", return_value={}):
            CC.tela()
        texto, botoes = env.call_args.args[0], env.call_args.kwargs["botoes"]
        self.assertIn("✅ <b>Slot 1</b> · ligado · em uso agora", texto)
        cbs = [b["callback_data"] for l in botoes["inline_keyboard"] for b in l]
        for pid in ("conta1", "conta2", "agy", "codex"):      # 2026-12-04.6: os mesmos botões em todo slot
            self.assertIn(f"ccl:gem:{pid}", cbs)
            self.assertIn(f"ccl:mods:{pid}", cbs)
        self.assertTrue(all(len(b["text"].lstrip("▶️🔒 ").strip()) <= 20 for l in botoes["inline_keyboard"] for b in l))
        with patch.object(CC.N, "editar"), patch.object(CC.AG, "identidade", return_value={}):
            CC.tratar_botao("auto", 5)
        self.assertFalse(CC.ler()["auto"])


if __name__ == "__main__":
    unittest.main()


class UsarConfereACotaTests(_Base):
    def test_cota_que_nao_acompanhou_desfaz_a_troca(self):
        """agy (revisão do código, 1.2): conferir_conta falhou e a cota ficou na conta anterior."""
        with patch.object(Q, "conta_logada", return_value={"email": "a@b", "org": "LDT", "plano": "team"}), \
                patch.object(Q, "ler_conta", return_value={"email": "outro@x", "org": "Velha", "plano": "pro"}), \
                patch.object(CC, "identidade", return_value={"email": "a@b", "org": "LDT"}), \
                patch.object(Q, "conferir_conta"):
            ok, _ = CC.usar("conta2")
        self.assertFalse(ok)
        self.assertEqual("conta1", CC.ativo())

    def test_erro_na_troca_nao_derruba_quem_chamou(self):
        with patch.object(CC, "_trocar_se_esgotada", side_effect=OSError("disco cheio")):
            self.assertIsNone(CC.trocar_se_esgotada())


class SemRegistroNaoTrocaTests(_Base):
    def test_sem_registro_a_troca_automatica_nao_roda(self):
        """Teste ou instalação sem partida do robô: nunca troca a conta de verdade."""
        with patch.object(CC, "_trocar_se_esgotada") as t:
            self.assertIsNone(CC.trocar_se_esgotada())
        t.assert_not_called()


class PedidosDoDono26_11Tests(_Base):
    """Dono, 26/11: ler o uso de todas as contas a cada troca; Aprofundar todas troca só pelo limite real."""
    def test_troca_automatica_le_todas(self):
        CC.ler(criar=True)
        estados = {"conta1": "cheia", "conta2": "ok", "conta3": "ok"}

        def usar(pid, por=""):
            d = CC.ler(criar=True)
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        with patch.object(CC, "esgotada", side_effect=lambda *a, **k: "cheia" if estados[CC.ativo()] == "cheia" else ""), \
                patch.object(CC, "usar", side_effect=usar), patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC.N, "enviar"), patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(CC, "ler_todas") as todas:
            self.assertEqual("conta2", CC.trocar_se_esgotada())
        todas.assert_called_once()

    def test_troca_pelo_botao_le_todas(self):
        with patch.object(CC, "usar", return_value=(True, "")), patch.object(CC, "tela"), \
                patch.object(CC, "ler_todas") as todas:
            CC.tratar_botao("usar:conta2", 7)
        todas.assert_called_once_with(7)

    def test_limite_real_ignora_teto_e_ve_o_bloqueio(self):
        with patch.object(Q, "ler_cota", return_value={}), patch.dict(Q.PLANO, dados={"semana_pct": 0.97}), \
                patch.object(Q, "cota_batida", return_value=("teto do dia", None)):
            self.assertEqual("", CC.esgotada(so_limite_real=True))         # teto não conta no Aprofundar todas
            self.assertTrue(CC.esgotada())                                   # para o resto, conta
        with patch.object(Q, "ler_cota", return_value={"bloqueado_ate": "2999-01-01T10:00"}), patch.dict(Q.PLANO, dados={}):
            self.assertIn("acabou", CC.esgotada(so_limite_real=True))

    def test_ler_todas_uma_por_vez(self):
        CC.LENDO.acquire()
        try:
            with patch.object(CC.N, "enviar"):
                self.assertFalse(CC.ler_todas())
        finally:
            CC.LENDO.release()


class ViradaNaTelaTests(unittest.TestCase):
    def test_linhas_mostram_quando_vira(self):
        import jasei.contas_claude as CC2
        out = CC2._linhas_uso({"sessao_pct": 0.4, "sessao_reinicia": "2026-11-29T10:50",
                               "semana_pct": 0.8, "semana_reinicia": "2026-11-29T20:00", "lido_em": "2026-11-29T07:00:00"})
        self.assertIn("vira às 10:50", out[0])
        self.assertIn("vira dom 29/11 às 20:00", out[1])
        self.assertNotIn("vira", CC2._linhas_uso({"sessao_pct": 0.1})[0])
