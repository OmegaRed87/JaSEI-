import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import sei_resumo
from dados_analise import cartao
from jasei import analise as AN, antigravity as AG, contas_claude as CC, nucleo as N, usuarios as US
from jasei.ia import catalogo, saude

NUMERO = "26.18.000000001-1"
NOME = "26_18_000000001-1"
OUTRO = "26_18_000000002-2"
ROTEIRO = "analisar-processo.md"
COTA = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","error_code":429,"short_error":"Resets in 2h28m29s."}'
ANALISE = cartao(pedido="novo", classificacao="A")


class DiagnosticoTests(unittest.TestCase):
    def test_classificar(self):
        for rc, saida, esperado in (
            (0, "Análise gravada.", "ok"),
            (3, COTA, "cota"),
            (0, 'no output produced — a tool required the "read_file" permission (auto-denied)', "negado"),
            (3, 'AGY_ERROR: {"status":"UNAUTHENTICATED","error_code":401}', "auth"),
            (1, "Authentication failed", "auth"),
            (2, "bwrap: operação não permitida", "erro"),
        ):
            with self.subTest(esperado=esperado):
                self.assertEqual(AG.classificar(rc, saida)[0], esperado)
        self.assertEqual(AG.classificar(3, COTA), ("cota", 8909))


class CodexTests(unittest.TestCase):
    def test_codex2_no_rodizio_com_sessoes_proprias(self):
        perfil = AG.CONTAS["codex2"]
        self.assertTrue(AG.eh_codex("codex2"))
        self.assertTrue(perfil["ligada"])
        self.assertEqual(perfil["estado_cli"], Path.home() / ".codex-conta2")
        self.assertEqual(perfil["modelo"], "gpt-6.3-astra")
        self.assertEqual(AG.sessoes_codex("codex"), AG.CODEX_SESSOES)
        self.assertEqual(AG.sessoes_codex("codex2"), AG.AREAS.parent / "codex_sessoes_codex2")
        self.assertNotEqual(AG.sessoes_codex("codex"), AG.sessoes_codex("codex2"))

    def test_sandbox_e_cota_isolados_por_conta(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            perfis = {pid: dict(AG.CONTAS[pid], home=raiz, estado_cli=raiz / AG.CONTAS[pid]["estado_cli"].name)
                      for pid in ("codex", "codex2")}
            with (patch.dict(AG.CONTAS, perfis, clear=True), patch.object(AG, "HOME", raiz),
                  patch.object(AG, "AREAS", raiz / "areas"), patch.object(AG, "CODEX_SESSOES", raiz / "codex_sessoes")):
                for perfil in perfis.values():
                    perfil["estado_cli"].mkdir()
                for pid, outra in (("codex2", "codex"), ("codex", "codex2")):
                    with self.subTest(conta=pid):
                        estado = perfis[pid]["estado_cli"]
                        cmd = AG.comando(pid, AG.AREAS / "teste", "pedido", 60, modelo_pedido=perfis[pid]["modelo"])
                        self.assertIn(("--setenv", "CODEX_HOME", str(estado)), zip(cmd, cmd[1:], cmd[2:]))
                        self.assertTrue(AG.sessoes_codex(pid).is_dir())
                        self.assertIn(("--bind", str(AG.sessoes_codex(pid)), str(estado / "sessions")),
                                      zip(cmd, cmd[1:], cmd[2:]))
                        self.assertIn(("--tmpfs", str(perfis[outra]["estado_cli"])), zip(cmd, cmd[1:]))
                dia = AG.sessoes_codex("codex2") / "2026/12/04"
                dia.mkdir(parents=True)
                limites = dict(primary=dict(used_percent=29, window_minutes=300, resets_at=1796400000),
                               secondary=dict(used_percent=8, window_minutes=10080, resets_at=1796500000))
                evento = dict(type="event_msg", timestamp="2026-12-04T14:00:00Z",
                              payload=dict(type="token_count", rate_limits=limites))
                (dia / "sessao.jsonl").write_text(json.dumps(evento), encoding="utf-8")
                agora = datetime(2026, 12, 4, 12)
                self.assertEqual(AG._uso_codex("codex2", agora)["semana_pct"], 0.08)
                self.assertIsNone(AG._uso_codex("codex", agora))

    def test_rate_limits_e_virada_passada(self):
        agora = datetime(2026, 12, 4, 12)
        limites = dict(primary=dict(used_percent=29, window_minutes=300, resets_at=1796400000),
                       secondary=dict(used_percent=8, window_minutes=10080, resets_at=1796500000))
        leitura = AG.interpretar_uso_codex(limites, "2026-12-04T14:00:00Z", agora)
        self.assertEqual(leitura, dict(lido_em="2026-12-04T11:00:00", sessao_pct=0.29, semana_pct=0.08,
                                      sessao_reinicia="2026-12-04T13:00:00", semana_reinicia="2026-12-05T16:46:40"))
        depois = AG.interpretar_uso_codex(limites, "2026-12-04T14:00:00Z", agora + timedelta(days=2))
        self.assertEqual((depois["sessao_pct"], depois["semana_pct"]), (0.0, 0.0))

    def test_tokens_codex_usa_o_total_da_sessao_da_propria_area(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            dia = raiz / "2026" / "12" / "06"
            dia.mkdir(parents=True)
            area = raiz / "area"
            for nome, cwd, entrada in (("propria", area, 1000), ("outra", raiz / "outra", 2000)):
                eventos = [
                    dict(type="session_meta", payload={"cwd": str(cwd)}),
                    dict(type="event_msg", payload={"type": "token_count", "info": {
                        "total_token_usage": {"input_tokens": 500, "cached_input_tokens": 400, "output_tokens": 10}}}),
                    dict(type="event_msg", payload={"type": "token_count", "info": {
                        "total_token_usage": {"input_tokens": entrada, "cached_input_tokens": 900, "output_tokens": 20}}}),
                ]
                (dia / f"{nome}.jsonl").write_text("\n".join(map(json.dumps, eventos)), encoding="utf-8")
            with patch.object(AG, "CODEX_SESSOES", raiz):
                self.assertEqual(AG._tokens_codex("codex", area, 0), dict(tk_entrada=100, tk_lido=900, tk_saida=20))

    def test_cota_codex_na_saida(self):
        agora = datetime(2026, 12, 4, 22)
        self.assertEqual(AG.classificar(1, "You've hit your usage limit. Try again at 1:30 AM.", "codex", agora),
                         ("cota", 12600))
        self.assertEqual(AG.classificar(1, "Usage limit. Try again at Dec 6th, 2026 1:30 AM.", "codex", agora),
                         ("cota", 99000))
        self.assertEqual(AG.classificar(1, "Rate limit reached", "codex", agora), ("cota", 0))
        self.assertEqual(AG.classificar(0, "Read about usage limit", "codex", agora), ("ok", ""))

    def test_cache_e_identidades(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            codex = dict(AG.CONTAS["codex"], estado_cli=raiz)
            agy = dict(AG.CONTAS["agy"], estado_cli=raiz)
            (raiz / "models_cache.json").write_text(json.dumps({"models": [
                {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list"},
                {"slug": "oculto", "display_name": "Oculto", "visibility": "hide"}]}))
            dados = {"email": "GUSTAVO@example.test",
                     "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"}}
            payload = base64.urlsafe_b64encode(json.dumps(dados).encode()).decode().rstrip("=")
            (raiz / "auth.json").write_text(json.dumps({"tokens": {"id_token": f"x.{payload}.x"}}))
            logs = raiz / "antigravity-cli/log"
            logs.mkdir(parents=True)
            (logs / "novo.log").write_text("notice authenticated successfully as gug@example.test\n")
            with patch.dict(AG.CONTAS, codex=codex, agy=agy), patch.object(AG.subprocess, "run") as run:
                self.assertEqual(AG.modelos_disponiveis("codex"), ["gpt-6.2-sol"])
                self.assertEqual(AG.nome_modelo("codex", "gpt-6.2-sol"), "GPT-6.2-Sol")
                self.assertEqual(AG.identidade("codex"), dict(email="gustavo@example.test", org="ChatGPT plus"))
                self.assertEqual(AG.identidade("agy"), dict(email="gug@example.test", org="Google"))
            run.assert_not_called()


class RodizioTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.arq = Path(temp.name) / "contas_claude.json"
        self.agora = datetime.now().replace(microsecond=0)
        self.registro = {"perfis": [{"id": f"conta{i}"} for i in range(1, 4)], "ativo": "conta1",
                         "auto": True, "uso": {}}
        for pid, horas in (("conta1", 30), ("agy", 5), ("agy2", 15)):
            self.registro["uso"][pid] = dict(
                sessao_pct=0.1, semana_pct=0.1, lido_em=self.agora.isoformat(),
                sessao_reinicia=(self.agora + timedelta(hours=2)).isoformat(),
                semana_reinicia=(self.agora + timedelta(hours=horas)).isoformat())
        self.registro["uso"]["conta1"].update(email="teste@claude", org="")
        self.salvar()
        for contexto in (patch.object(CC, "arq", return_value=self.arq),
                         patch.object(CC, "identidade", side_effect=lambda pid:
                                      {"email": "teste@claude"} if pid == "conta1" else {}),
                         patch.object(AG, "identidade", return_value={}),
                         patch.object(AG, "_cotas", return_value={}),
                         patch.object(AG, "CODEX_SESSOES", Path(temp.name) / "codex_sessoes")):
            contexto.start()
            self.addCleanup(contexto.stop)

    def salvar(self):
        self.arq.write_text(json.dumps(self.registro), encoding="utf-8")

    def test_usage_interpreta_e_grava_na_conta_certa(self):
        saida = ("Gemini Models\tWeekly Limit Remaining\t42%\t2026-12-08T16:55:02Z\n"
                 "Gemini Models\tFive Hour Limit Remaining\t92%\t2026-12-04T14:12:06Z\n"
                 "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z")
        uso = AG.interpretar_uso(saida, self.agora)
        self.assertEqual(uso, dict(semana_pct=0.58, sessao_pct=0.08, semana_reinicia="2026-12-08T13:55:02",
                                   sessao_reinicia="2026-12-04T11:12:06", lido_em=self.agora.isoformat()))
        self.assertIsNone(AG.interpretar_uso(saida.replace("92%", "102%"), self.agora))
        so_semana = AG.interpretar_uso(saida.splitlines()[0], self.agora)   # sem janela de 5 h aberta
        self.assertEqual((so_semana["semana_pct"], so_semana["sessao_pct"]), (0.58, 0.0))
        self.assertIsNone(AG.interpretar_uso(saida.splitlines()[1], self.agora))
        with patch.object(AG.subprocess, "run", return_value=Mock(returncode=0, stdout=saida)) as run:
            self.assertEqual(AG.ler_uso("agy2")["semana_pct"], 0.58)
        self.assertEqual(run.call_args.args[0], [str(AG.CONTAS["agy2"]["bin"]), "usage"])
        self.assertEqual(run.call_args.kwargs["env"]["HOME"], str(AG.CONTAS["agy2"]["home"]))
        self.assertEqual(run.call_args.kwargs["timeout"], 60)
        self.assertEqual(CC.ler()["uso"]["agy2"]["sessao_pct"], 0.08)
        self.assertEqual(CC.ler()["uso"]["conta1"]["email"], "teste@claude")

    def test_leitura_codex_local_reaproveita_evento(self):
        self.registro["gemini_desligadas"] = ["codex2"]
        self.salvar()
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            sessoes = raiz / "sessions/2026/12/04"
            sessoes.mkdir(parents=True)
            agora = datetime.now(timezone.utc)
            limites = {chave: dict(used_percent=8, window_minutes=minutos,
                                   resets_at=(agora + timedelta(hours=horas)).timestamp())
                       for chave, minutos, horas in (("primary", 300, 2), ("secondary", 10080, 1))}
            evento = dict(type="event_msg", timestamp=agora.isoformat(),
                          payload=dict(type="token_count", rate_limits=limites))
            antigo = sessoes / "antiga.jsonl"
            antigo.write_text(json.dumps(dict(evento, timestamp="2020-01-01T00:00:00Z")))
            os.utime(antigo, (1, 1))
            atual = sessoes / "atual.jsonl"
            atual.write_text(json.dumps(evento) + '\n{"type":')
            with patch.dict(AG.CONTAS, codex=dict(AG.CONTAS["codex"], estado_cli=raiz)), \
                    patch.object(AG.subprocess, "run") as run:
                self.assertEqual(AG.ler_uso("codex")["semana_pct"], 0.08)
            run.assert_not_called()

    def test_leitura_codex_velha_faz_chamada_minima(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            with patch.dict(AG.CONTAS, codex=dict(AG.CONTAS["codex"], estado_cli=raiz)), \
                    patch.object(AG, "_cota_direta_codex", return_value=None), \
                    patch.object(AG, "_chamada_minima_codex") as minima:
                self.assertIsNone(AG.ler_uso("codex"))       # sem sessão nenhuma: tenta uma chamada e segue sem uso
            minima.assert_called_once_with("codex")

    def test_cota_direta_do_codex(self):
        vira = int((datetime.now() + timedelta(hours=2)).timestamp())
        ok = {"id": 2, "result": {"rateLimits": {
            "primary": {"usedPercent": 8, "windowDurationMins": 300, "resetsAt": vira},
            "secondary": {"usedPercent": 42, "windowDurationMins": 10080, "resetsAt": vira}}}}
        casos = {"certo": (ok, 0.42), "sem janela": ({"id": 2, "result": {"rateLimits": {"primary": None}}}, None),
                 "erro": ({"id": 2, "error": {"message": "timeout"}}, None), "mudo": (None, None)}
        with tempfile.TemporaryDirectory() as d:
            falso = Path(d) / "codex"
            with patch.dict(AG.CONTAS, codex=dict(AG.CONTAS["codex"], bin=falso, home=Path(d), estado_cli=Path(d))):
                def responder(resposta):
                    linhas = json.dumps({"id": 1, "result": {}}) + "\n" + (json.dumps(resposta) + "\n" if resposta else "")
                    (Path(d) / "saida").write_text(linhas)
                    falso.write_text(f"#!/bin/sh\nhead -n 3 >/dev/null\ncat {d}/saida\n")
                    falso.chmod(0o755)
                for nome, (resposta, semana) in casos.items():
                    with self.subTest(nome):
                        responder(resposta)
                        uso = AG._cota_direta_codex("codex")
                        self.assertEqual(uso and uso["semana_pct"], semana)
                responder({"id": 2, "error": {"message": "401 Unauthorized"}})
                with self.assertRaises(AG.AcessoRevogado):
                    AG._cota_direta_codex("codex")
                with patch.object(AG, "_chamada_minima_codex") as minima:
                    responder(ok)
                    self.assertEqual(AG.ler_uso("codex")["sessao_pct"], 0.08)
                minima.assert_not_called()

    def test_codex_esgotado_vale_ate_a_virada_sem_reler(self):
        agora = datetime(2026, 12, 8, 5, 0)
        uso = {"lido_em": "2026-12-07T20:56:39", "sessao_pct": 0.21, "sessao_reinicia": "2026-12-08T01:19:11",
               "semana_pct": 1.0, "semana_reinicia": "2026-12-10T07:33:11", "email": "x@y", "org": "plus"}
        with patch.object(CC, "ler", return_value={"uso": {"codex": uso}, "perfis": []}), \
                patch.object(AG, "identidade", return_value={"email": "x@y"}):
            self.assertTrue(CC.leitura_vale("codex", agora))
            self.assertFalse(CC.leitura_vale("codex", datetime(2026, 12, 10, 8, 0)))   # virou: relê
            uso["semana_pct"] = 0.5
            self.assertFalse(CC.leitura_vale("codex", agora))                          # não esgotada: 6 h valem

    def test_uso_usa_grupo_do_modelo_agy(self):
        saida = ("Gemini Models\tWeekly Limit Remaining\t42%\t2099-12-08T16:55:02Z\n"
                 "Claude and GPT models\tWeekly Limit Remaining\t75%\t2099-12-08T16:55:02Z\n"
                 "Claude and GPT models\tFive Hour Limit Remaining\t96%\t2099-12-04T14:12:06Z")
        with patch.object(AG.subprocess, "run", return_value=Mock(returncode=0, stdout=saida)):
            self.assertEqual(AG.ler_uso("agy2", grupo="Claude and GPT models")["semana_pct"], 0.25)
        usos = CC.ler()["uso_grupos"]["agy2"]
        self.assertEqual(usos["Claude and GPT models"]["semana_pct"], 0.25)


class AreaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.raiz = Path(temp.name)
        self.base = self.raiz / "repo"
        self.caixa = self.base / "caixa"
        self.pasta = self.caixa / "2026-12-03" / NOME
        self.outra = self.pasta.with_name(OUTRO)
        self.areas = self.raiz / "sei_coleta_arquivo" / "agy_areas"

    def gravar(self, caminho, texto="teste"):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto, encoding="utf-8")

    def test_comando_isola_dados_e_remonta_area(self):
        privados = (".config/sei_coleta", ".ssh", ".claude", ".claude-conta2", ".claude-conta3",
                    "perfis", ".config/gmail-conta", "sei_coleta", "sei_coleta_arquivo", ".agy-conta2",
                    ".config/sei_chrome_agente", ".var", ".config/google-chrome", ".config/chromium",
                    ".config/perfil-chromium-beta", ".config/google-chrome-dev", ".google_workspace_mcp",
                    "gmail", ".gnupg", ".config/gh", ".local/share/keyrings")
        for rel in privados:
            (self.raiz / rel).mkdir(parents=True, exist_ok=True)
        arquivos_privados = (".config/chrome.conf", ".bash_history", ".python_history", ".netrc", ".git-credentials")
        for rel in arquivos_privados:
            self.gravar(self.raiz / rel)
        area = self.areas / NOME
        estado = self.raiz / ".gemini"
        with patch.multiple(AG, HOME=self.raiz, AREAS=self.areas,
                            CONTAS={"agy": {"home": self.raiz, "bin": self.raiz / "agy", "estado_cli": estado,
                                             "modelo": "Gemini Hydrogen (XHigh)"},
                                    "agy2": {"home": self.raiz / ".agy-conta2",
                                             "bin": self.raiz / "agy",
                                             "modelo": "Gemini Hydrogen (XHigh)",
                                             "estado_cli": self.raiz / ".agy-conta2/.gemini"}}), \
                patch.multiple(N, BASE=self.raiz / "sei_coleta", PRIVADO=self.raiz / ".config/sei_coleta",
                               AGY_COMANDOS=("grep", "cat")):
            cmd = AG.comando("agy", area, "pedido", 123)
            cmd2 = AG.comando("agy2", area, "pedido", 123)
            with patch.object(N, "AGY_COMANDOS", ()):
                sem_terminal = AG.comando("agy", area, "pedido", 123)
        self.assertEqual(cmd[:9], ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=2G",
                                  "-p", "TasksMax=256", "--"])
        self.assertIn("123s", cmd)
        self.assertIn("-p=pedido", cmd)
        for argv in (cmd, cmd2):
            self.assertEqual(argv[argv.index("--model") + 1], "Gemini Hydrogen (XHigh)")
            # 2026-12-04.4: nenhuma conta alcança o D-Bus da sessão (por ele se chega ao systemd, fora do isolamento)
            self.assertFalse(any(x.endswith("/bus") for x in argv))
            self.assertEqual(argv[argv.index("DBUS_SESSION_BUS_ADDRESS") + 1], "disabled:")
        allow = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["allow"]
        self.assertEqual(allow, ["read_file(*)", "command(grep)", "command(cat)"])
        self.assertNotIn("command(*)", allow)
        self.assertEqual(json.loads(sem_terminal[sem_terminal.index("--settings") + 1]),
                         {"model": "Gemini Hydrogen (XHigh)", "permissions": {"allow": ["read_file(*)"]}})
        for rel in privados:
            pos = cmd.index(str(self.raiz / rel))
            self.assertEqual(cmd[pos - 1], "--tmpfs")
        for rel in arquivos_privados:
            pos = cmd.index(str(self.raiz / rel))
            self.assertEqual(cmd[pos - 2:pos], ["--ro-bind", "/dev/null"])
        self.assertEqual(cmd[cmd.index("--bind"):cmd.index("--bind") + 9],
                         ["--bind", str(area), str(area), "--bind", str(estado), str(estado),
                          "--ro-bind", str(self.raiz / "sei_coleta/normas"), str(area / "normas")])
        self.assertLess(cmd.index(str(self.areas.parent)), cmd.index(str(area)))
        self.assertEqual(cmd.count(str(self.raiz / ".config/sei_coleta")), 1)

    def test_comando_codex_preserva_auth_e_isola_conversas(self):
        estado = self.raiz / ".codex"
        (estado / "sessions").mkdir(parents=True)
        for nome in ("history.jsonl", "auth.json", "state_5.sqlite-wal", "memories_1.sqlite"):
            self.gravar(estado / nome)
        area = self.areas / NOME
        perfil = dict(AG.CONTAS["codex"], home=self.raiz, estado_cli=estado, bin=self.raiz / "codex")
        robo = self.raiz / "codex_sessoes"
        with patch.dict(AG.CONTAS, codex=perfil), patch.object(AG, "HOME", self.raiz), \
                patch.object(AG, "CODEX_SESSOES", robo), patch.object(AG, "modelo", return_value="slug-teste"):
            cmd = AG.comando("codex", area, "pedido", 123)
        self.assertEqual(cmd[cmd.index(str(estado)) - 1:cmd.index(str(estado)) + 2],
                         ["--bind", str(estado), str(estado)])
        self.assertNotIn(str(estado / "auth.json"), cmd)
        # as sessões do robô (com a cota) ficam em pasta própria; as minhas não entram
        self.assertEqual(cmd[cmd.index(str(estado / "sessions")) - 2:cmd.index(str(estado / "sessions"))],
                         ["--bind", str(robo)])
        self.assertNotIn("--ephemeral", cmd)
        for nome in ("history.jsonl", "state_5.sqlite-wal", "memories_1.sqlite"):
            pos = cmd.index(str(estado / nome))
            self.assertEqual(cmd[pos - 2:pos], ["--ro-bind", "/dev/null"])
        self.assertEqual(cmd[cmd.index("DBUS_SESSION_BUS_ADDRESS") + 1], "disabled:")
        self.assertFalse(any(arg.endswith("/bus") for arg in cmd))
        self.assertEqual(cmd[cmd.index("-m") + 1], "slug-teste")
        self.assertEqual(cmd[cmd.index("-s") + 1], "workspace-write")
        self.assertEqual(cmd[cmd.index("-C") + 1], str(area))
        self.assertEqual(cmd[-2:], ["--", "pedido"])

    def test_preparar_snapshot_e_limpar_areas_antigas(self):
        self.gravar(self.pasta / "analise.json", '{"pedido":"vigente"}')
        self.gravar(self.pasta / "calculos_entrada.json", "{}")
        self.gravar(self.pasta / "calculos_entrada.anterior.json", "{}")
        self.gravar(self.pasta / "resumo.txt")
        self.gravar(self.outra / "resumo.txt")
        self.gravar(self.outra / "documentos/secreto.pdf")
        self.gravar(self.caixa / "_mapa.tsv")
        self.gravar(self.base / "normas/norma")
        self.gravar(self.base / ".claude/settings.local.json")
        self.gravar(self.base / ".claude/worktrees/arquivo")
        self.gravar(self.base / ".claude/commands" / ROTEIRO, "Analise $ARGUMENTS")
        self.gravar(self.base / ".claude/regras/analise_comum.md", "Regra comum")
        for arquivo in ("CLAUDE.md", "siglas.md", "aprendizados.md", "unidades/GEREST/perfil.md"):
            self.gravar(self.base / arquivo)
        antiga = self.areas / f"20000101-000000_{NOME}"
        antiga.mkdir(parents=True)
        os.utime(antiga, (1, 1))
        atalho = self.areas / f"20000102-000000_{NOME}"
        atalho.symlink_to(self.pasta, target_is_directory=True)
        resumo = Mock()
        resumo.caixa_dir.return_value = self.caixa
        resumo.gerar_mapa.return_value = self.caixa / "_mapa.tsv"
        resumo.pastas_da_caixa.return_value = [self.pasta, self.outra]
        with patch.object(AG, "AREAS", self.areas), patch.object(N, "BASE", self.base), \
                patch.object(N, "modulo_resumo", return_value=resumo), \
                patch.object(AG.sei_unidades, "PERFIS_DIR", self.base / "unidades"):
            area = AG.preparar_area(NUMERO, self.pasta, ROTEIRO, "GEREST")
        self.assertFalse(antiga.exists())
        self.assertTrue(atalho.is_symlink())
        self.assertTrue((self.pasta / "analise.json").exists())
        self.assertFalse((area / NOME / "analise.json").exists())
        self.assertFalse((area / NOME / "calculos_entrada.json").exists())
        self.assertFalse((area / NOME / "calculos_entrada.anterior.json").exists())
        self.assertEqual((area / NOME / "analise_anterior.json").read_text(), '{"pedido":"vigente"}')
        self.assertFalse(list((area / "caixa").rglob(NOME)))
        self.assertEqual([p.name for p in (area / "caixa").rglob("resumo.txt")], ["resumo.txt"])
        self.assertFalse(list((area / "caixa").rglob("*.pdf")))
        self.assertTrue((area / "caixa/_mapa.tsv").is_file())
        self.assertFalse(list((area / "normas").iterdir()))
        self.assertFalse((area / ".claude/settings.local.json").exists())
        self.assertFalse((area / ".claude/worktrees").exists())
        self.assertEqual((area / ".claude/regras/analise_comum.md").read_text(), "Regra comum")
        self.assertIn(f"Analise {NUMERO}", AG.pedido(NUMERO, ROTEIRO, area))

    def test_triagem_usa_apenas_o_processo_atual_sem_varrer_ou_copiar_outros(self):
        comando = "triar-processo.md"
        self.gravar(self.pasta / "dados.json", json.dumps({"numero": NUMERO}))
        self.gravar(self.pasta / "documentos/oficio.txt", "Pedido")
        self.gravar(self.outra / "resumo.txt", "Outro processo")
        self.gravar(self.base / ".claude/commands" / comando, "Triagem $ARGUMENTS")
        for arquivo in ("CLAUDE.md", "siglas.md", "aprendizados.md", "unidades/GERCON/perfil.md"):
            self.gravar(self.base / arquivo)
        with (patch.object(AG, "AREAS", self.areas), patch.object(N, "BASE", self.base),
              patch.object(N, "modulo_resumo") as resumo,
              patch.object(AG.sei_unidades, "PERFIS_DIR", self.base / "unidades")):
            with patch.object(N, "evento") as evento:
                area = AG.preparar_area(NUMERO, self.pasta, comando, "GERCON")
            medida = evento.call_args
            self.assertEqual(medida.args, ("contexto_ia",))
            self.assertEqual(medida.kwargs["outros_arquivos"], 0)
            self.assertEqual(medida.kwargs["outros_bytes"], 0)
            self.assertEqual(medida.kwargs["bytes"], sum(a.stat().st_size for a in area.rglob("*") if a.is_file()))
            self.assertNotIn(NUMERO, str(medida))
            pedido = AG.pedido(NUMERO, comando, area, instrucao="Triagem", pasta=self.pasta)
        resumo.assert_not_called()
        self.assertEqual(list((area / "caixa").iterdir()), [])
        self.assertNotIn("caixa/_mapa.tsv", pedido)
        self.assertEqual((area / NOME / "documentos/oficio.txt").read_text(), "Pedido")

    def test_importar_valida_e_carimba(self):
        area = self.areas / NOME
        arq = area / NOME / "analise.json"
        anterior = self.pasta / "analise.json"
        self.gravar(anterior, '{"pedido":"vigente"}')
        for texto in ("[", "[]", '{"pedido":"  "}', '{"pedido":42}'):
            self.gravar(arq, texto)
            self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        arq.unlink()
        arq.symlink_to(anterior)
        self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        arq.unlink()
        self.gravar(arq, json.dumps(dict(ANALISE, motor="claude", modelo="incorreto")))
        calc = arq.with_name("calculos_entrada.json")
        calc.symlink_to(anterior)
        self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        self.assertEqual(anterior.read_text(), '{"pedido":"vigente"}')
        calc.unlink()
        for dados in ({}, [], None):
            self.gravar(calc, json.dumps(dados))
            self.assertFalse(AG.importar(area, NUMERO, self.pasta))
            self.assertEqual(anterior.read_text(), '{"pedido":"vigente"}')
        self.gravar(calc, '{"secoes":[]}')
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        analise = json.loads(anterior.read_text())
        self.assertEqual((analise["pedido"], analise["motor"], analise["modelo"]),
                         ("novo", "agy", "Gemini Hydrogen (XHigh)"))
        self.assertEqual(json.loads((self.pasta / calc.name).read_text()), {"secoes": []})

    def test_prancha_sem_imagem_nao_conta(self):
        area = self.areas / NOME
        docs = area / NOME / "documentos"
        docs.mkdir(parents=True, exist_ok=True)
        pr = [{"folha": f"0{i}/02", "conferido": "texto vetorial"} for i in (1, 2)]
        a = dict(ANALISE, pranchas=pr, cobertura={"pranchas_total": 2, "pranchas_conferidas": 2})
        AG.pranchas_sem_imagem(a, area, NUMERO)
        self.assertEqual(a["cobertura"]["pranchas_conferidas"], 2)       # sem imagem na coleta: vale o texto
        a["pranchas"][1]["conferido"] = "carimbo e cotas"
        AG.pranchas_sem_imagem(a, area, NUMERO)
        self.assertTrue(a["pranchas"][1]["conferido"].startswith("pelo texto do PDF"))
        (docs / "004_img_p1.png").write_bytes(b"x")
        (docs / "004_img_p1_q1.png").write_bytes(b"x")  # recorte não é prancha
        a = dict(ANALISE, pranchas=[{"conferido": "ok"}, {"conferido": "ok"}],
                 cobertura={"pranchas_total": 2, "pranchas_conferidas": 2})
        AG.pranchas_sem_imagem(a, area, NUMERO)
        self.assertEqual(a["cobertura"]["pranchas_conferidas"], 1)
        self.assertEqual(a["pranchas"][0]["conferido"], "ok")
        self.assertTrue(a["pranchas"][1]["conferido"].startswith("não verificada"))

    def test_valida_campos_da_analise(self):
        area = self.areas / NOME
        arq = area / NOME / "analise.json"
        for campo, valor in (("pedido", " "), ("classificacao", 1), ("prioridade", "normal"),
                             ("prioridade", []), ("provavel_resposta", None), ("pendencias", {})):
            for dados in (dict(ANALISE, **{campo: valor}), {k: v for k, v in ANALISE.items() if k != campo}):
                with self.subTest(campo=campo, dados=dados):
                    self.gravar(arq, json.dumps(dados))
                    with self.assertRaises(ValueError):
                        AG.ler_analise(area, NUMERO)
                    self.assertFalse(AG.importar(area, NUMERO, self.pasta))
        for extras in ({}, {"profundidade": "minuciosa", "cobertura": []},
                       {"profundidade": "minuciosa parcial", "cobertura": {}}):
            self.gravar(arq, json.dumps(dict(ANALISE, **extras)))
            with self.assertRaises(ValueError):
                AG.ler_analise(area, NUMERO, minuciosa=True)
            self.assertFalse(AG.importar(area, NUMERO, self.pasta, minuciosa=True))
        cobertura = dict(documentos_total=1, documentos_lidos=1, nao_lidos=[], pranchas_total=0, pranchas_conferidas=0)
        self.gravar(arq, json.dumps(dict(ANALISE, profundidade="minuciosa", cobertura=cobertura)))
        self.pasta.mkdir(parents=True)
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, minuciosa=True, conta="agy"))

    def test_importar_sem_calculos_arquiva_entrada_antiga(self):
        area = self.areas / NOME
        self.gravar(area / NOME / "analise.json", json.dumps(ANALISE))
        entrada = self.pasta / "calculos_entrada.json"
        anterior = entrada.with_name("calculos_entrada.anterior.json")
        self.gravar(entrada, '{"versao":2}')
        self.gravar(anterior, '{"versao":1}')
        with patch.object(N, "_gravar_json_atomico", side_effect=OSError):
            self.assertFalse(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        self.assertEqual(entrada.read_text(), '{"versao":2}')
        self.assertEqual(anterior.read_text(), '{"versao":1}')
        self.assertTrue(AG.importar(area, NUMERO, self.pasta, conta="agy"))
        self.assertFalse(entrada.exists())
        self.assertEqual(anterior.read_text(), '{"versao":2}')

    def test_rodar_registra_cota_sem_executar_cli(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        proc = Mock(returncode=3)
        proc.communicate.return_value = (COTA, None)
        proc.poll.return_value = 3
        with patch.object(N, "BASE", self.base), N.usar_tarefa(N.Tarefa()), \
                patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"), \
                patch.object(N, "enviar"), patch.object(N, "vez_do_claude", return_value=nullcontext(True)), \
                patch.object(AG, "disponivel", return_value=True), \
                patch.object(AG.subprocess, "Popen", return_value=proc) as popen:
            codigo, mensagem, destino = AG.rodar(NUMERO, self.pasta, ROTEIRO,
                                    decisao_piloto=dict(conta="agy", id_cli=AG.CONTAS["agy"]["modelo"], _simulada=True))
            self.assertEqual(codigo, 3)
            self.assertIn("Cota", mensagem)
            self.assertEqual(destino, area)
            self.assertIsNotNone(AG.volta_cota("agy"))
            self.assertIsNone(AG.volta_cota("agy2"))
        self.assertEqual((area / "agy.saida").read_text(), COTA)
        self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(popen.call_args.kwargs["cwd"], area)

    def test_rodar_notifica_inicio_somente_apos_popen(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        proc = Mock(returncode=0)
        proc.communicate.return_value = ("concluído", None)
        proc.poll.return_value = 0
        for livre in (False, True):
            with (self.subTest(livre=livre), patch.object(N, "BASE", self.base), N.usar_tarefa(N.Tarefa()),
                  patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"),
                  patch.object(AG, "disponivel", return_value=True), patch.object(N, "evento"),
                  patch.object(N, "vez_do_claude", return_value=nullcontext(livre)),
                  patch.object(AG.subprocess, "Popen", return_value=proc) as popen):
                iniciar = Mock(side_effect=popen.assert_called_once)
                codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO, ao_iniciar=iniciar,
                                    decisao_piloto=dict(conta="agy", id_cli=AG.CONTAS["agy"]["modelo"], _simulada=True))
                self.assertEqual(codigo, 0 if livre else -3)
                self.assertEqual(iniciar.call_count, int(livre))
                self.assertEqual(popen.call_count, int(livre))

    def test_403_de_modelo_suspende_so_a_oferta_por_doze_horas(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        momento = datetime(2026, 12, 13, 10)
        proc = Mock(returncode=3)
        proc.poll.return_value = 3
        proc.communicate.return_value = (
            'AGY_ERROR: {"status":"PERMISSION_DENIED","error_code":403,"short_error":"Access to the Neon model denied"}',
            None,
        )
        cfg = catalogo.PADRAO
        modelo = cfg["modelos"]["neon_medium"]["id_cli"]
        with (patch.object(N, "BASE", self.base), N.usar_tarefa(N.Tarefa()),
              patch.object(AG, "datetime", wraps=datetime) as relogio,
              patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"),
              patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
              patch.object(N, "enviar"),
              patch.object(AG, "disponivel", return_value=True), patch.object(AG.subprocess, "Popen", return_value=proc)):
            relogio.now.return_value = momento
            for _ in range(3):
                codigo, mensagem, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO,
                                             decisao_piloto={"conta": "agy", "id_cli": modelo})
                self.assertEqual(codigo, 3)
                self.assertIn("negou acesso ao modelo", mensagem)
            self.assertEqual(saude.problemas(), {})
            ofertas = catalogo.ofertas(cfg, "analise", {}, agora=momento)
            self.assertNotIn(("agy", "neon_medium"), ofertas)
            self.assertIn(("agy", "hydrogen"), ofertas)
            self.assertIn(("agy2", "neon_medium"), ofertas)
            self.assertIn(("agy", "neon_medium"), catalogo.ofertas(
                cfg, "analise", {}, agora=momento + timedelta(hours=12)))
        self.assertEqual(AG.classificar(3, 'AGY_ERROR: {"status":"PERMISSION_DENIED","error_code":403}')[0], "erro")


    def test_rodar_encerra_grupo_quando_tarefa_para(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        tarefa = N.Tarefa()
        proc = Mock(pid=123, returncode=-9)

        def comunicar(timeout):
            if not tarefa.parar:
                tarefa.parar = True
                raise subprocess.TimeoutExpired("mock", timeout)
            return "saída parcial", None

        proc.communicate.side_effect = comunicar
        with N.usar_tarefa(tarefa), patch.object(N, "BASE", self.base), \
                patch.object(AG, "preparar_area", return_value=area), patch.object(AG, "pedido", return_value="pedido"), \
                patch.object(N, "vez_do_claude", return_value=nullcontext(True)), \
                patch.object(AG, "disponivel", return_value=True), \
                patch.object(AG.subprocess, "Popen", return_value=proc), patch.object(AG.os, "killpg") as matar:
            codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO,
                                    decisao_piloto=dict(conta="agy", id_cli=AG.CONTAS["agy"]["modelo"], _simulada=True))
        self.assertEqual(codigo, -3)
        matar.assert_called_once_with(123, AG.signal.SIGKILL)
        self.assertIsNone(tarefa.proc)
        self.assertEqual((area / "agy.saida").read_text(), "saída parcial")



    def test_prazo_maior_so_para_gemini_grande_de_fundo_fora_da_rotina_principal(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        self.gravar(self.pasta / "para_analise.txt", "x" * 300_001)
        proc = Mock(returncode=0)
        proc.communicate.return_value = ("ok", None)
        with (patch.object(N, "BASE", self.base),
              patch.object(N, "api", side_effect=AssertionError("Telegram")),
              patch.object(AG, "preparar_area", return_value=area),
              patch.object(AG, "pedido", return_value="pedido"),
              patch.object(AG, "disponivel", return_value=True),
              patch.object(AG, "comando", return_value=["agy"]) as comando,
              patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
              patch.object(AG.subprocess, "Popen", return_value=proc)):
            for conta, fundo, noite, rotina, prazo in (
                ("agy", True, True, False, 4500), ("agy", True, False, False, 2700),
                ("agy", True, True, True, 2700), ("agy", False, True, False, 2700),
                ("codex", True, True, False, 2700),
            ):
                with (self.subTest(conta=conta, fundo=fundo, noite=noite, rotina=rotina),
                      N.usar_tarefa(N.Tarefa()), patch.dict(AN.RT.ROTINA, em_curso=rotina),
                      patch.object(AN, "dentro_da_rotina", return_value=noite)):
                    AG.rodar(NUMERO, self.pasta, ROTEIRO, conta=conta, fundo=fundo,
                                    decisao_piloto=dict(conta=conta, id_cli=AG.CONTAS[conta]["modelo"], _simulada=True))
                    self.assertIn(comando.call_args.args[3], (prazo - 1, prazo))
            # 2026-12-06.8: texto pequeno, mas muitos documentos (22.6.000000879-3: 23 KB, 202 docs)
            self.gravar(self.pasta / "para_analise.txt", "x" * 100)
            for i in range(61):
                self.gravar(self.pasta / "documentos" / f"{i:03d}.txt", "x")
            with (N.usar_tarefa(N.Tarefa()), patch.dict(AN.RT.ROTINA, em_curso=False),
                  patch.object(AN, "dentro_da_rotina", return_value=True)):
                AG.rodar(NUMERO, self.pasta, ROTEIRO, conta="agy", fundo=True,
                                    decisao_piloto=dict(conta='agy', id_cli=AG.CONTAS['agy']["modelo"], _simulada=True))
                self.assertIn(comando.call_args.args[3], (4499, 4500))

    def _codex_avulso(self, programa, pct=None):
        """Roda um processo de verdade no lugar do Codex; a sessão dele, se pedida, termina com `pct` da janela."""
        self.base.mkdir(parents=True, exist_ok=True)
        rodada = Path(tempfile.mkdtemp(dir=self.base))
        area = rodada / "area"
        area.mkdir()
        volta = datetime.now() + timedelta(hours=2)
        if pct is not None:
            dia = rodada / "sessions/2026/12/28"
            dia.mkdir(parents=True)
            uso = lambda p, m, v: dict(used_percent=p, window_minutes=m, resets_at=int(v.timestamp()))
            (dia / "s.jsonl").write_text("\n".join(map(json.dumps, (
                dict(type="session_meta", payload={"cwd": str(area)}),
                dict(type="event_msg", timestamp=(datetime.now().astimezone() + timedelta(seconds=2)).isoformat(), payload=dict(
                    type="token_count", rate_limits=dict(primary=uso(pct, 300, volta),
                                                         secondary=uso(16, 10080, volta + timedelta(days=5)))))))))
        decisao = dict(conta="codex", id_cli="gpt", _simulada=True)
        with (N.usar_tarefa(N.Tarefa()), patch.object(N, "BASE", self.base), patch.object(N, "enviar"),
              patch.object(saude, "registrar_chamada"),
              patch.object(N, "evento") as evento, patch.object(AG, "disponivel", return_value=True),
              patch.object(AG, "_preparar_estado_avulso"),
              patch.object(AG, "_comando_avulso", return_value=[sys.executable, "-c", programa]),
              patch.object(N, "vez_do_claude", return_value=nullcontext(True))):
            codigo, _, _ = AG.rodar(NUMERO, area, "minuciosa", conta="codex", avulsa=("p", [], False),
                                    troca_so_antes=True, decisao_piloto=decisao)
        self.assertEqual(codigo, 1)
        return decisao, next(c.kwargs for c in evento.call_args_list if c.args[0] == "chamada_ia")

    def test_limite_do_codex_no_fim_de_um_registro_longo(self):
        decisao, evento = self._codex_avulso("import sys; sys.stderr.write('passo\\n' * 500000 + "
                                             "\"You've hit your usage limit.\"); sys.exit(1)")
        self.assertEqual((decisao["resultado"], evento["limite"]), ("limite", True))

    def test_cota_no_fim_da_sessao_vale_como_limite_mesmo_sem_aviso(self):
        falha = "import sys; print('stream error', file=sys.stderr); sys.exit(1)"
        decisao, evento = self._codex_avulso(falha, pct=99)
        self.assertEqual((decisao["resultado"], evento["limite"]), ("limite", True))
        self.assertAlmostEqual((decisao["bloqueado_ate"] - datetime.now()).total_seconds(), 7200, delta=30)
        for pct in (60, None):
            decisao, evento = self._codex_avulso(falha, pct=pct)
            self.assertEqual(decisao["resultado"], "erro")
            self.assertEqual((evento["limite"], evento["fim_saida"]), (False, "stream error"))

    def test_prazo_esgotado_aparece_no_evento(self):
        area = self.areas / NOME
        area.mkdir(parents=True)
        proc = Mock(returncode=124)
        proc.communicate.return_value = ("", None)
        with (N.usar_tarefa(N.Tarefa()), patch.object(N, "BASE", self.base),
              patch.object(N, "api", side_effect=AssertionError("Telegram")),
              patch.object(N, "evento") as evento, patch.object(AG, "disponivel", return_value=True),
              patch.object(AG, "preparar_area", return_value=area),
              patch.object(AG, "pedido", return_value="pedido"),
              patch.object(AG, "comando", return_value=["agy"]),
              patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
              patch.object(AG.subprocess, "Popen", return_value=proc)):
            codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO,
                                    decisao_piloto=dict(conta="agy", id_cli=AG.CONTAS["agy"]["modelo"], _simulada=True))
        self.assertEqual(codigo, 124)
        self.assertTrue(any(c.kwargs.get("motivo") == "passou do prazo" for c in evento.call_args_list))


class IntegracaoTests(unittest.TestCase):









    def test_espelho_compara_sem_importar(self):
        atual = {"classificacao": "A", "prioridade": "alta", "pendencias": ["x"],
                 "relacionados": [{"processo": OUTRO}]}
        candidata = {"classificacao": "B", "prioridade": "normal", "pendencias": [],
                     "relacionados": [{"processo": "26.18.000000002-2"}],
                     "cobertura": {"documentos_total": 1, "documentos_lidos": 1}}
        with tempfile.TemporaryDirectory() as d, patch.object(N, "tarefa_atual", return_value=Mock()), \
                patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(N, "em_thread", side_effect=lambda alvo, **kwargs: alvo()), \
                patch.object(N, "Painel"), patch.object(N, "enviar") as enviar, \
                patch.object(N, "modulo_resumo", return_value=sei_resumo), \
                patch.object(sei_resumo, "analise_de", return_value=(atual, "")), \
                patch.object(AN, "preparar_contexto_relacionados") as contexto, \
                patch.object(AN, "instrucao_de", side_effect=lambda *args, **kwargs: contexto.call_count and "instrução"), \
                AN.piloto.decisao_simulada(conta="agy2", modelo="hydrogen"), \
                patch.object(N, "AGY_CONTA", "agy2"), patch.object(AG, "disponivel", return_value=True), \
                patch.object(AG, "rodar", return_value=(0, "", Path(d))) as rodar, \
                patch.object(AG, "ler_analise", return_value=candidata), patch.object(AG, "importar") as importar:
            AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
        importar.assert_not_called()
        self.assertEqual(rodar.call_args.kwargs["conta"], "agy2")
        self.assertEqual(rodar.call_args.kwargs["instrucao"], "instrução")
        texto = enviar.call_args.args[0]
        for trecho in ("A → B", "alta → normal", "1 → 0", "1/1 documentos", "26.18.000000002-2", "Tempo do espelho"):
            self.assertIn(trecho, texto)


    def test_espelho_conclui_painel_em_caso_de_falha(self):
        for codigo, candidata, mensagem in (
            (-3, ANALISE, "Análise interrompida."),
            (0, [], "A IA terminou sem gravar uma análise válida."),
            (0, ANALISE, "Falha no espelho do Antigravity (RuntimeError)."),
        ):
            with self.subTest(codigo=codigo, candidata=candidata), \
                    patch.object(N, "tarefa_atual", return_value=Mock()), \
                    patch.object(AN, "pasta_do_processo", return_value=Path("/tmp")), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(N, "em_thread", side_effect=lambda alvo, **kwargs: alvo()), \
                    patch.object(N, "Painel") as painel, patch.object(N, "enviar") as enviar, \
                    patch.object(N, "modulo_resumo", return_value=Mock(analise_de=Mock(return_value=({}, "")))), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AN, "preparar_contexto_relacionados"), \
                    AN.piloto.decisao_simulada(conta="agy", modelo="hydrogen"), \
                    patch.object(AG, "disponivel", return_value=True), \
                    patch.object(AG, "rodar", return_value=(codigo, "", Path("/tmp"))), \
                    patch.object(AG, "ler_analise", return_value=candidata), \
                    patch.object(AN, "_comparar_espelho", side_effect=RuntimeError):
                AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
                painel.return_value.concluir.assert_called_once_with(mensagem, "⚠️")
                enviar.assert_not_called()

    def test_cartao_mostra_o_motor(self):
        reg = {"numero": NUMERO, "em_caixa": True, "documentos": []}
        for motor, modelo, rotulo in (("agy", None, "Gemini 1 · Hydrogen"), ("agy2", None, "Gemini 2 · Orchestrator"),
                                      ("agy2", "Gemini Hydrogen (XHigh)", "Gemini 2 · Hydrogen"),
                                      ("agy2", "Gemini Neon (High)", "Gemini 2 · Neon"),
                                      ("codex", "gpt-6.2-sol", "Codex 1 · GPT-6.2-Sol"),
                                      (None, "opus", "Claude · Opus"), (None, "sonnet", "Claude · Sonnet")):
            a = {"pedido": "x", "profundidade": "minuciosa", "motor": motor, "modelo": modelo,
                 "analisado_em": "2026-12-03 14:00"}
            with patch.object(sei_resumo, "carregar", return_value=(Path("/tmp/x"), reg, a, "")):
                texto = sei_resumo.cartao_processo(NUMERO)["texto"]
            self.assertIn(f"({rotulo}) · 03/12", texto)

    def test_espelho_so_admin(self):
        self.assertTrue(US.permitido("admin", "/agy", f"/agy {NUMERO}"))
        for nivel in ("servidor", "diretor", "observador"):
            self.assertFalse(US.permitido(nivel, "/agy", f"/agy {NUMERO}"))
