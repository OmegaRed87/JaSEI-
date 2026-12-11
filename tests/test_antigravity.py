import base64
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import sei_resumo
from jasei import analise as AN, antigravity as AG, contas_claude as CC, nucleo as N, usuarios as US

NUMERO = "26.18.000000001-1"
NOME = "26_18_000000001-1"
OUTRO = "26_18_000000002-2"
ROTEIRO = "analisar-processo.md"
COTA = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","error_code":429,"short_error":"Resets in 2h28m29s."}'
ANALISE = dict(pedido="novo", classificacao="A", prioridade="média", provavel_resposta="", pendencias=[])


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
        self.assertEqual(perfil["modelo"], "gpt-6.2-astra")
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
                         patch.object(CC, "_cota_salva", return_value={}),
                         patch.object(CC, "_bloqueada_salva", return_value=False),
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
        self.assertIsNone(AG.interpretar_uso(saida.splitlines()[0], self.agora))
        with patch.object(AG.subprocess, "run", return_value=Mock(returncode=0, stdout=saida)) as run:
            self.assertEqual(AG.ler_uso("agy2")["semana_pct"], 0.58)
        self.assertEqual(run.call_args.args[0], [str(AG.CONTAS["agy2"]["bin"]), "usage"])
        self.assertEqual(run.call_args.kwargs["env"]["HOME"], str(AG.CONTAS["agy2"]["home"]))
        self.assertEqual(run.call_args.kwargs["timeout"], 60)
        self.assertEqual(CC.ler()["uso"]["agy2"]["sessao_pct"], 0.08)
        self.assertEqual(CC.ler()["uso"]["conta1"]["email"], "teste@claude")

    def test_leitura_codex_local_entra_no_rodizio(self):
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
                self.assertEqual(AN.escolher_motor(False, False, "rodizio", "agy"), "codex")
                self.registro = CC.ler()
                self.registro["gemini_desligadas"].append("codex")
                self.salvar()
                self.assertEqual(AN.escolher_motor(False, False, "rodizio", "agy"), "agy")
            run.assert_not_called()

    def test_leitura_codex_velha_faz_chamada_minima(self):
        with tempfile.TemporaryDirectory() as d:
            raiz = Path(d)
            with patch.dict(AG.CONTAS, codex=dict(AG.CONTAS["codex"], estado_cli=raiz)), \
                    patch.object(AG, "_chamada_minima_codex") as minima:
                self.assertIsNone(AG.ler_uso("codex"))       # sem sessão nenhuma: tenta uma chamada e segue sem uso
            minima.assert_called_once_with("codex")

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
        self.registro["modelos"] = {"agy2": "Claude Opus 5.5"}
        self.salvar()
        saida = ("Gemini Models\tWeekly Limit Remaining\t42%\t2099-12-08T16:55:02Z\n"
                 "Claude and GPT models\tWeekly Limit Remaining\t75%\t2099-12-08T16:55:02Z\n"
                 "Claude and GPT models\tFive Hour Limit Remaining\t96%\t2099-12-04T14:12:06Z")
        with patch.object(AG.subprocess, "run", return_value=Mock(returncode=0, stdout=saida)):
            self.assertEqual(AG.ler_uso("agy2")["semana_pct"], 0.25)
        self.assertTrue(CC.leitura_vale("agy2"))
        self.registro = CC.ler()
        self.registro["modelos"]["agy2"] = "Gemini 4 Hydrogen (XHigh)"
        self.salvar()
        self.assertFalse(CC.leitura_vale("agy2"))

    def test_tela_exibe_identidades_e_lista_inteira(self):
        opcoes = [f"Gemini modelo longo número {k}" for k in range(25)]
        with patch.object(N, "editar") as editar, \
                patch.object(AG, "modelos_disponiveis", return_value=opcoes), \
                patch.object(AG, "identidade", side_effect=lambda pid: {
                    "agy": dict(email="gug123@example.test", org="Google"),
                    "codex": dict(email="gus123@example.test", org="ChatGPT plus")}.get(pid, {})):
            CC.tratar_botao("mods:agy2", 42)
            texto = editar.call_args.args[1]
            self.assertIn("Gemini 1 · gug… (Google)", texto)
            self.assertIn("Codex · gus… (ChatGPT plus)", texto)
            self.assertIn("IA: GPT-6.2-Sol", texto)
            teclado = editar.call_args.kwargs["botoes"]["inline_keyboard"]
            self.assertEqual(len(teclado), 26)
            self.assertTrue(all(len(linha) == 1 and len(linha[0]["text"]) <= 20 for linha in teclado))
            CC.tratar_botao("mod:agy2:24", 42)
            self.assertEqual(AG.modelo("agy2"), opcoes[-1])
        with patch.object(N, "editar") as editar:
            CC.tela(42)
            self.assertIn("Gemini 1 · gug… (Google)", editar.call_args.args[1])

    def test_avaliacao_respeita_teto_do_periodo_e_da_semana(self):
        with patch.multiple(N, TETO_JANELA_DIA=0.5, TETO_JANELA_NOITE=0.9):
            self.registro["uso"]["agy"]["sessao_pct"] = 0.5
            self.salvar()
            self.assertFalse(CC.avaliar("agy", self.agora, noite=False)["pode"])
            self.assertTrue(CC.avaliar("agy", self.agora)["pode"])
        self.registro["uso"]["agy2"].update(semana_pct=0.59,
            semana_reinicia=(self.agora + timedelta(hours=48)).isoformat())
        self.salvar()
        with patch("jasei.cota_claude.teto_ate_virada", return_value=0.6):
            a = CC.avaliar("agy2", self.agora)
        self.assertEqual(a["folga"], 0.01)
        self.assertFalse(a["pode"])

    def test_escolhe_gemini_pela_virada_e_exclui_teto_cota_e_desligada(self):
        def escolher():
            return AN.escolher_motor(False, False, "rodizio", "agy")

        with patch.object(AG, "ler_uso") as ler:
            self.assertEqual(escolher(), "agy")
            self.registro["uso"]["agy"]["sessao_pct"] = 1.0
            self.salvar()
            self.assertEqual(escolher(), "agy2")
            self.registro["gemini_desligadas"] = ["agy"]
            self.salvar()
            with patch.object(AG, "_cotas", return_value={"agy2": "2099-01-01T14:30:00"}):
                self.assertEqual(escolher(), "claude")
            self.registro["uso"]["agy2"]["lido_em"] = (self.agora - timedelta(minutes=16)).isoformat()
            self.salvar()
            self.assertEqual(escolher(), "claude")
            self.assertEqual([c.args[0] for c in ler.call_args_list if not AG.eh_codex(c.args[0])], ["agy2"])

    def test_rodizio_aciona_o_perfil_claude_escolhido(self):
        uso = self.registro["uso"]
        uso["conta2"] = dict(uso["conta1"], email="outra@claude",
                           semana_reinicia=(self.agora + timedelta(hours=2)).isoformat())
        uso["conta1"]["sessao_pct"] = 1.0
        self.salvar()

        def rodar(*args, **kwargs):
            self.assertEqual(CC.ativo(), "conta2")
            return 1, "fim do teste"

        with (N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", "rodizio"),
              patch.object(CC, "atualizar_gemini"), patch.object(CC, "trocou_em", 0),
              patch.object(CC, "identidade", side_effect=lambda pid: {"email": uso.get(pid, {}).get("email")}),
              patch.object(AN.Q, "conferir_conta"), patch.object(AN.Q, "conta_logada", return_value="outra@claude"),
              patch.object(AN.Q, "ler_conta", return_value={"email": "outra@claude"}),
              patch.object(AN, "achar_claude", return_value="claude"),
              patch.object(AN, "pasta_do_processo", return_value=self.arq.parent),
              patch.object(AN.RT, "trava_processo", return_value=nullcontext()),
              patch.object(AN, "instrucao_de", return_value="instrução"),
              patch.object(AG, "rodar") as externo, patch.object(AN, "rodar_claude", side_effect=rodar) as claude,
              patch.object(N, "evento") as evento):
            AN.analisar_processo_agora(NUMERO)
        externo.assert_not_called()
        claude.assert_called_once()
        troca, = CC.ler()["trocas"]
        self.assertEqual((troca["de"], troca["para"], troca["motivo"], troca["por"]),
                         ("conta1", "conta2", "rodízio", "troca automática"))
        evento.assert_any_call("conta_claude", etapa="troca_auto", de="conta1", para="conta2", motivo="rodízio")

    def test_trocar_ia_do_slot(self):
        self.assertEqual(AG.modelo("agy2"), "Gemini 4 Hydrogen (High)")
        with patch.object(N, "editar") as editar, patch.object(N, "enviar"), \
                patch.object(AG, "modelos_disponiveis", return_value=["Gemini 4 Hydrogen (XHigh)", "Gemini 4 Hydrogen (High)"]):
            CC.tratar_botao("mods:agy2", 42)
            botoes = editar.call_args.kwargs["botoes"]["inline_keyboard"]
            atual = next(linha[0] for linha in botoes if linha[0]["callback_data"] == "ccl:mod:agy2:1")
            self.assertTrue(atual["text"].startswith("✅"))
            CC.tratar_botao("mod:agy2:0", 42)
            CC.tratar_botao("mod:agy2:9", 42)            # índice fora da lista: nada muda
        self.assertEqual(AG.modelo("agy2"), "Gemini 4 Hydrogen (XHigh)")
        self.assertEqual(AG.modelo("agy"), "Gemini 4 Hydrogen (XHigh)")
        argv = AG.comando("agy2", Path("/tmp/area"), "p", 60)
        self.assertEqual(argv[argv.index("--model") + 1], "Gemini 4 Hydrogen (XHigh)")
        self.assertIn("IA: Gemini 4 Hydrogen (XHigh)", editar.call_args.args[1])

    def test_slot_do_claude_liga_desliga_e_fixa_ia(self):
        with patch.object(N, "editar"), patch.object(N, "enviar") as enviar, \
                patch.object(CC, "usar", return_value=(True, "")) as usar:
            CC.tratar_botao("gem:conta2", 42)
            self.assertFalse(CC.ligado("conta2"))
            self.assertEqual(CC.avaliar("conta2")["motivo"], "desligada")
            CC.tratar_botao("gem:conta3", 42)
            CC.tratar_botao("gem:conta1", 42)              # o último do Claude não desliga
            self.assertTrue(CC.ligado("conta1"))
            self.assertIn("Pelo menos um slot do Claude", enviar.call_args.args[0])
            usar.assert_not_called()
            CC.tratar_botao("gem:conta2", 42)              # religa o 2 e desliga o 1 (em uso): troca para o 2
            CC.tratar_botao("gem:conta1", 42)
            usar.assert_called_once_with("conta2", por="slot desligado")
            CC.tratar_botao("mod:conta1:1", 42)            # Claude Opus fixado no slot 1
        self.assertEqual(CC.modelo_fixo("conta1"), "opus")
        with patch.object(CC, "ativo", return_value="conta1"):
            self.assertEqual(AN.modelo_para("qualquer instrução"), "opus")
        with patch.object(N, "editar"):
            CC.tratar_botao("mod:conta1:0", 42)            # volta a "conforme a tarefa"
        self.assertIsNone(CC.modelo_fixo("conta1"))

    def test_check_so_em_quem_esta_em_uso(self):
        with patch.object(N, "editar") as editar:
            CC.tela(42)
            texto = editar.call_args.args[1]
            self.assertIn("✅ <b>Slot 1</b> · ligado · em uso agora", texto)     # conta do Claude em uso
            self.assertIn("⚪ <b>Slot 2</b> · ligado\n", texto)
            self.assertIn("⚪ <b>Slot 5</b> · ligado\n", texto)
            with patch.object(AG, "EM_USO", {"agy2"}):                        # análise rodando no Gemini 2
                CC.tela(42)
            self.assertIn("✅ <b>Slot 5</b> · ligado · em uso agora", editar.call_args.args[1])

    def test_tela_e_botao_gemini(self):
        with patch.object(N, "editar") as editar:
            CC.tela(42)
            texto = editar.call_args.args[1]
            for nome in ("Contas de IA", "Slot 1", "Slot 5", "Slot 6", "Conta 1", "Conta 3", "Conta: Gemini 1", "Conta: Gemini 2",
                         "IA: Gemini 4 Hydrogen (XHigh)", "IA: Claude", "Conta: Codex"):
                self.assertIn(nome, texto)
            teclado = editar.call_args.kwargs["botoes"]["inline_keyboard"]
            self.assertIn([N.b("⏸️ Desligar slot 5", "ccl:gem:agy2"), N.b("🔄 IA do slot 5", "ccl:mods:agy2")],
                          teclado)
            CC.tratar_botao("gem:agy2", 42)
            self.assertEqual(CC.ler()["gemini_desligadas"], ["agy2"])
            self.assertIn("<b>Slot 5</b> · desligado", editar.call_args.args[1])
            CC.tratar_botao("gem:agy2", 42)
            self.assertTrue(AG.ligada("agy2"))


    def test_planos_incluem_gemini_sem_ativa_la_no_claude(self):
        with patch.object(N, "AGY_MODO", "rodizio"), patch.object(CC, "usar") as usar, \
                patch.object(N, "evento"):
            self.assertEqual(CC.plano_noite(self.agora, ler_agora=False)[:2], ["agy", "agy2"])
            self.assertEqual(CC.plano_dia(self.agora, ler_agora=False), "conta1")
        usar.assert_not_called()
        for nome in ("noite", "dia"):
            plano = CC.ler()[nome]
            self.assertEqual(plano["ordem"][:2], ["agy", "agy2"])
            self.assertCountEqual(plano["contas"], ["conta1", "conta2", "conta3", "agy", "agy2", "codex", "codex2"])

    def test_ler_todas_consulta_seis_contas(self):
        with patch.object(CC.threading, "Thread", side_effect=lambda target, **_kw: Mock(start=target)), \
                patch.object(N, "ATUAL"), patch.object(N, "enviar"), patch.object(CC, "tela"), \
                patch.object(CC, "ler_uso") as claude, patch.object(AG, "ler_uso") as gemini, \
                patch.object(AG, "identidade", return_value={"email": "x@example.test"}):
            self.assertTrue(CC.ler_todas())
        self.assertEqual([c.args[0] for c in claude.call_args_list], ["conta1", "conta2", "conta3"])
        self.assertEqual([c.args[0] for c in gemini.call_args_list], ["agy", "agy2", "codex", "codex2"])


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
                                             "modelo": "Gemini 4 Hydrogen (XHigh)"},
                                    "agy2": {"home": self.raiz / ".agy-conta2",
                                             "bin": self.raiz / "agy",
                                             "modelo": "Gemini 4 Hydrogen (XHigh)",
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
            self.assertEqual(argv[argv.index("--model") + 1], "Gemini 4 Hydrogen (XHigh)")
            # 2026-12-04.4: nenhuma conta alcança o D-Bus da sessão (por ele se chega ao systemd, fora do isolamento)
            self.assertFalse(any(x.endswith("/bus") for x in argv))
            self.assertEqual(argv[argv.index("DBUS_SESSION_BUS_ADDRESS") + 1], "disabled:")
        allow = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["allow"]
        self.assertEqual(allow, ["read_file(*)", "command(grep)", "command(cat)"])
        self.assertNotIn("command(*)", allow)
        self.assertEqual(json.loads(sem_terminal[sem_terminal.index("--settings") + 1]),
                         {"model": "Gemini 4 Hydrogen (XHigh)", "permissions": {"allow": ["read_file(*)"]}})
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
                         ("novo", "agy", "Gemini 4 Hydrogen (XHigh)"))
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
        self.gravar(arq, json.dumps(dict(ANALISE, profundidade="minuciosa", cobertura={})))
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
                patch.object(AG.subprocess, "Popen", return_value=proc) as popen:
            codigo, mensagem, destino = AG.rodar(NUMERO, self.pasta, ROTEIRO)
            self.assertEqual(codigo, 3)
            self.assertIn("Cota", mensagem)
            self.assertEqual(destino, area)
            self.assertFalse(AG.disponivel("agy"))
            self.assertTrue(AG.disponivel("agy2"))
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
                codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO, ao_iniciar=iniciar)
                self.assertEqual(codigo, 0 if livre else -3)
                self.assertEqual(iniciar.call_count, int(livre))
                self.assertEqual(popen.call_count, int(livre))

    def test_gemini_e_codex_recebem_a_continuacao_da_minuciosa(self):
        roteiro = "analisar-minucioso.md"
        documento = "Memorial (1234567)"
        parcial = {"cobertura": {"nao_lidos": [{"documento": documento, "motivo": "falta leitura"}]}}
        self.gravar(self.pasta / "analise.json", json.dumps(parcial))
        self.gravar(self.pasta / "pranchas_conferidas.md", "Registro das folhas já conferidas")
        arquivo_estado = self.raiz / "parcial.json"
        self.gravar(arquivo_estado, '{"ids": []}')
        proc = Mock(returncode=1)
        proc.communicate.return_value = ("fim do teste", None)
        proc.poll.return_value = 1

        for conta in ("agy", "codex"):
            area = self.areas / conta
            self.gravar(area / ".claude/commands" / roteiro, "Analise $ARGUMENTS")
            pedido_ia = dict(conta=conta, modelo="modelo-teste", esforco=None)
            with (self.subTest(conta=conta), N.usar_tarefa(N.Tarefa()), patch.dict(N.KILL, ativo=False),
                  patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
                  patch.object(AN, "pasta_do_processo", return_value=self.pasta),
                  patch.object(AN.RT, "arq_parcial", return_value=arquivo_estado),
                  patch.object(AN.RT, "trava_processo", return_value=nullcontext()),
                  patch.object(AN, "instrucao_de", return_value="instrução do Claude"),
                  patch.object(AG, "preparar_area", return_value=area),
                  patch.object(AG, "disponivel", return_value=True),
                  patch.object(AG, "CODEX_SESSOES", self.raiz / "sessoes"),
                  patch.dict(AG.CONTAS["codex"], estado_cli=self.raiz / "estado-codex"),
                  patch.object(AG.subprocess, "Popen", return_value=proc) as popen):
                AN.analisar_processo_agora(NUMERO, comando=roteiro, pedido_ia=pedido_ia)
                prompt = popen.call_args.args[0][-1]
                self.assertIn("instrução do Claude", prompt)
                self.assertIn("Continuação da minuciosa parcial", prompt)
                self.assertIn(AN.o_que_falta_na_parcial(self.pasta), prompt)
                self.assertIn(f"{documento}: falta leitura", prompt)
                self.assertEqual((area / NOME / "pranchas_conferidas.md").read_text(encoding="utf-8"),
                                 "Registro das folhas já conferidas")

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
                patch.object(AG.subprocess, "Popen", return_value=proc), patch.object(AG.os, "killpg") as matar:
            codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO)
        self.assertEqual(codigo, -3)
        matar.assert_called_once_with(123, AG.signal.SIGKILL)
        self.assertIsNone(tarefa.proc)
        self.assertEqual((area / "agy.saida").read_text(), "saída parcial")


    def test_repete_comando_negado_uma_vez_na_mesma_conta(self):
        negado = ('jetski: no output produced — a tool required the "command" permission '
                  'that headless mode cannot prompt for, so it was auto-denied.')
        for segunda_saida, esperado in ((negado, "comando negado"), ("análise gravada", "")):
            with self.subTest(motivo=esperado):
                areas = [self.areas / nome for nome in ("primeira", "segunda")]
                for area in areas:
                    area.mkdir(parents=True, exist_ok=True)
                procs = [Mock(returncode=1), Mock(returncode=int(bool(esperado)))]
                for proc, saida in zip(procs, (negado, segunda_saida)):
                    proc.communicate.return_value = (saida, None)
                    proc.poll.return_value = proc.returncode
                with (N.usar_tarefa(N.Tarefa()), patch.object(N, "BASE", self.base),
                      patch.object(N, "api", side_effect=AssertionError("Telegram")),
                      patch.object(N, "evento") as evento,
                      patch.object(AG, "disponivel", return_value=True),
                      patch.object(AG, "preparar_area", side_effect=areas),
                      patch.object(AG, "pedido", return_value="pedido inicial"),
                      patch.object(AG, "comando", return_value=["agy"]) as comando,
                      patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
                      patch.object(AG, "ler_uso", side_effect=lambda *a, **kw: {
                          "sessao_pct": 0.1, "semana_pct": 0.2, "lido_em": datetime.now().isoformat(),
                      }),
                      patch.object(AG.subprocess, "Popen", side_effect=procs) as popen):
                    codigo, _, destino = AG.rodar(NUMERO, self.pasta, ROTEIRO, conta="agy2")
                self.assertEqual(codigo, int(bool(esperado)))
                self.assertEqual(destino, areas[1])
                self.assertEqual(popen.call_count, 2)
                primeira, segunda = [c.args for c in comando.call_args_list]
                self.assertEqual(primeira[0], segunda[0])
                self.assertEqual(primeira[2], "pedido inicial")
                self.assertIn("pedido inicial\nO comando anterior foi negado", segunda[2])
                self.assertIn(", ".join(N.AGY_COMANDOS), segunda[2])
                self.assertIn("grep -n, head ou tail", segunda[2])
                self.assertEqual(evento.call_args.kwargs["motivo"], esperado)
                self.assertEqual((areas[0] / "agy.saida").read_text(), negado)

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
                    AG.rodar(NUMERO, self.pasta, ROTEIRO, conta=conta, fundo=fundo)
                    self.assertIn(comando.call_args.args[3], (prazo - 1, prazo))
            # 2026-12-06.8: texto pequeno, mas muitos documentos (22.6.000000879-3: 23 KB, 202 docs)
            self.gravar(self.pasta / "para_analise.txt", "x" * 100)
            for i in range(61):
                self.gravar(self.pasta / "documentos" / f"{i:03d}.txt", "x")
            with (N.usar_tarefa(N.Tarefa()), patch.dict(AN.RT.ROTINA, em_curso=False),
                  patch.object(AN, "dentro_da_rotina", return_value=True)):
                AG.rodar(NUMERO, self.pasta, ROTEIRO, conta="agy", fundo=True)
                self.assertIn(comando.call_args.args[3], (4499, 4500))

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
            codigo, _, _ = AG.rodar(NUMERO, self.pasta, ROTEIRO)
        self.assertEqual(codigo, 124)
        self.assertEqual(evento.call_args.kwargs["motivo"], "passou do prazo")


class IntegracaoTests(unittest.TestCase):
    def test_escolher_motor(self):
        for modo, disponivel, esgotada, troca, esperado in (
            ("desligado", True, "cota", None, "claude"),
            ("sempre", True, "", None, "agy"),
            ("sempre", False, "", None, "claude"),
            ("reserva", True, "", None, "claude"),
            ("reserva", True, "cota", "conta2", "claude"),
            ("reserva", True, "cota", None, "agy"),
        ):
            with self.subTest(modo=modo, esgotada=esgotada, troca=troca), \
                    patch.object(AG, "disponivel", return_value=disponivel), \
                    patch.object(AN.CC, "esgotada", return_value=esgotada), \
                    patch.object(AN.CC, "trocar_se_esgotada", return_value=troca):
                self.assertEqual(AN.escolher_motor(False, False, modo, "agy2"), esperado)

    def test_fallback_unico_quando_agy_falha(self):
        for modo, codigo, chamadas in (("sempre", 3, 1), ("reserva", 3, 1), ("rodizio", 3, 1), ("sempre", -3, 0)):
            def rodar(*args, **kwargs):
                return codigo, "erro de cota", None

            with self.subTest(modo=modo, codigo=codigo), tempfile.TemporaryDirectory() as d, \
                    N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", modo), \
                    patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(AN, "achar_claude", return_value="claude"), \
                    patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(N, "enviar"), \
                    patch.object(AN.CC, "permite_com_troca", return_value=(True, "")), \
                    patch.object(AG, "rodar", side_effect=rodar) as agy, \
                    patch.object(AN, "rodar_claude", return_value=(1, "erro de execução")) as claude:
                self.assertFalse(AN.analisar_processo_agora(NUMERO)[0])
                agy.assert_called_once()
                self.assertEqual(claude.call_count, chamadas)

    def test_minuciosa_automatica_invalida_retorna_uma_vez_ao_claude(self):
        with tempfile.TemporaryDirectory() as d, N.usar_tarefa(N.Tarefa()), \
                patch.object(N, "AGY_MODO", "rodizio"), patch.object(AN.PROFUNDA_AUTO, "ativa", True, create=True), \
                patch.object(AN, "escolher_motor", return_value="agy2"), \
                patch.object(AN, "achar_claude", return_value="claude"), \
                patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(AN.RT, "estado_parcial", return_value=""), \
                patch.object(AN, "instrucao_de", return_value="instrução"), \
                patch.object(N, "enviar"), \
                patch.object(AN.CC, "permite_com_troca", return_value=(True, "")), \
                patch.object(AG, "rodar", return_value=(0, "", Path(d))) as agy, \
                patch.object(AG, "ler_analise", side_effect=ValueError), \
                patch.object(AG, "importar") as importar, \
                patch.object(AN, "rodar_claude", return_value=(1, "erro")) as claude:
            self.assertFalse(AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md")[0])
        self.assertEqual(agy.call_args.kwargs["conta"], "agy2")
        importar.assert_not_called()
        claude.assert_called_once()

    def test_aprofundada_de_fundo_usa_codex2_quando_claude_sem_cota(self):
        avaliacoes = [dict(pid="codex2", pode=True, reta=True, virada=None, folga=1),
                      dict(pid="agy", pode=False, reta=True, virada=None, folga=1),
                      dict(pid="agy2", pode=True, reta=False, virada=None, folga=0.5)]
        with (tempfile.TemporaryDirectory() as d, N.usar_tarefa(N.Tarefa()),
              patch.dict(N.KILL, ativo=False), patch.object(N, "AGY_MODO", "rodizio"),
              patch.dict(AN.RT.ROTINA, em_curso=False), patch.dict(AN.RT.FUNDO), patch.object(N, "evento") as evento,
              patch.object(AN.RT, "_cota_minuciosa_de_fundo", return_value=False),
              patch.object(N, "enviar"), patch.object(AN, "pasta_do_processo", return_value=Path(d)),
              patch.object(AN.RT, "estado_parcial", return_value=""),
              patch.object(AN, "_avaliar_gemini_rodizio", return_value=(None, True, avaliacoes)),
              patch.object(AN, "instrucao_de", return_value="instrução"),
              patch.object(AN.RT, "cobertura_suficiente", return_value=True), patch.object(AN.RT, "limpar_parcial"),
              patch.object(AN, "carimbar_modelo"), patch.object(AN, "aplicar_calculos"),
              patch.object(AG, "rodar", return_value=(0, "", Path(d) / "area")) as agy,
              patch.object(AN, "rodar_claude") as claude):
            copia = Path(d) / "area" / NOME
            copia.mkdir(parents=True)
            (copia / "analise.json").write_text(json.dumps(dict(ANALISE, profundidade="minuciosa", cobertura={})))
            self.assertEqual(AN.RT._minuciosa_de_fundo(None, NUMERO, "fundo", Path(d)), "ok")
            resultado, = [c.kwargs for c in evento.call_args_list if c.args == ("analise_processo",)]
            self.assertEqual((resultado["conta"], resultado["resultado"]), ("codex2", "ok"))
            agy.assert_called_once_with(NUMERO, Path(d), "analisar-minucioso.md", conta="codex2",
                                        painel=None, modelo_configurado="gpt-6.2-astra", fundo=True, instrucao="instrução")
            claude.assert_not_called()

    def test_rodizio_nao_volta_ao_claude_sem_limite(self):
        for permite, chamadas in ((False, 0), (True, 1)):
            with self.subTest(permite=permite), tempfile.TemporaryDirectory() as d, \
                    N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", "rodizio"), \
                    patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(AN, "achar_claude", return_value="claude"), \
                    patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AN.CC, "permite_com_troca", return_value=(permite, "teto")), \
                    patch.object(AG, "rodar", return_value=(3, "erro de cota", None)), \
                    patch.object(AN, "rodar_claude", return_value=(1, "erro de execução")) as claude:
                self.assertFalse(AN.analisar_processo_agora(NUMERO)[0])
                self.assertEqual(claude.call_count, chamadas)

    def test_agy_sem_analise_aponta_log_sem_claude(self):
        for roteiro in (ROTEIRO, "analisar-minucioso.md"):
            with self.subTest(roteiro=roteiro), tempfile.TemporaryDirectory() as d, \
                    N.usar_tarefa(N.Tarefa()), patch.object(N, "AGY_MODO", "reserva"), \
                    patch.object(AN, "achar_claude", return_value=None), patch.object(N, "enviar"), \
                    patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AG, "rodar", return_value=(0, "", Path(d))), \
                    patch.object(AN.RT, "cobertura_suficiente") as cobertura:
                ok, erro = AN.analisar_processo_agora(NUMERO, comando=roteiro, manual=True)
                self.assertFalse(ok)   # 2026-12-06.1: texto comum + detalhe técnico do admin
                self.assertIn(f"o Gemini terminou sem gravar analise.json; veja {d}/agy.saida", erro)
                cobertura.assert_not_called()

    def test_analise_publicada_preserva_carimbo_e_aplica_calculos(self):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d) / "coleta"
            pasta.mkdir()
            area = Path(d) / "area"
            origem = area / NOME
            origem.mkdir(parents=True)
            (origem / "analise.json").write_text(json.dumps(dict(ANALISE, profundidade="completa")))
            def rodar(*args, **kwargs):
                N.AGY_CONTA = "agy2"
                return 0, "", area

            with N.usar_tarefa(N.Tarefa()), patch.object(AN, "escolher_motor", return_value="agy"), \
                    patch.object(N, "AGY_CONTA", "agy"), \
                    patch.object(AN, "pasta_do_processo", return_value=pasta), \
                    patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                    patch.object(AN, "instrucao_de", return_value="instrução"), \
                    patch.object(AG, "rodar", side_effect=rodar) as agy, \
                    patch.object(AN, "rodar_claude") as claude, patch.object(AN, "aplicar_calculos") as calcular, \
                    patch.object(AN, "USO_MODELO", Mock(nome="opus")), \
                    patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias"):
                self.assertEqual(AN.analisar_processo_agora(NUMERO), (True, ""))
            resultado = json.loads((pasta / "analise.json").read_text())
        claude.assert_not_called()
        self.assertEqual(agy.call_args.kwargs["conta"], "agy")
        calcular.assert_called_once_with(NUMERO, processo_travado=True)
        self.assertEqual(resultado["modelo"], "Gemini 4 Hydrogen (XHigh)")
        self.assertEqual(resultado["motor"], "agy")
        self.assertIn("analisado_em", resultado)

    def test_triagem_individual_da_noite_importa_e_registra_a_conta(self):
        with (tempfile.TemporaryDirectory() as d, N.usar_tarefa(N.Tarefa()),
              patch.dict(N.KILL, ativo=False), patch.dict(AN.RT.ROTINA, em_curso=True),
              patch.object(N, "AGY_MODO", "rodizio"), patch.object(AN, "escolher_motor", return_value="codex2"),
              patch.object(AN, "pasta_do_processo", return_value=Path(d)),
              patch.object(AN, "instrucao_de", return_value="instrução"),
              patch.object(AN, "carimbar_modelo"), patch.object(AN, "aplicar_calculos"),
              patch.object(AG, "rodar", return_value=(0, "", Path(d) / "area")) as rodar,
              patch.object(AN, "rodar_claude") as claude, patch.object(N, "evento") as evento):
            copia = Path(d) / "area" / NOME
            copia.mkdir(parents=True)
            (copia / "analise.json").write_text(json.dumps(dict(ANALISE, profundidade="triagem")))
            self.assertEqual(AN.analisar_processo_agora(NUMERO, comando="triar-processo.md"), (True, ""))
            self.assertEqual(json.loads((Path(d) / "analise.json").read_text())["profundidade"], "triagem")
            rodar.assert_called_once_with(NUMERO, Path(d), "triar-processo.md", conta="codex2",
                                          painel=None, modelo_configurado="gpt-6.2-astra", instrucao="instrução")
            claude.assert_not_called()
            resultado, = [c.kwargs for c in evento.call_args_list if c.args == ("analise_noite",)]
            self.assertEqual((resultado["finalidade"], resultado["conta"], resultado["resultado"]),
                             ("triagem", "codex2", "ok"))

    def test_opus_explicito_passa_direto_para_claude(self):
        with tempfile.TemporaryDirectory() as d, N.usar_tarefa(N.Tarefa()), \
                patch.object(N, "AGY_MODO", "rodizio"), \
                patch.object(AN, "OPUS_PEDIDO", {(AN.sei_unidades.ativa(), NUMERO)}), \
                patch.object(AN, "escolher_motor", return_value="agy") as escolher, \
                patch.object(AN, "achar_claude", return_value="claude"), \
                patch.object(AN, "pasta_do_processo", return_value=Path(d)), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(AN, "instrucao_de", return_value="instrução"), \
                patch.object(AG, "rodar") as agy, \
                patch.object(AN, "rodar_claude", return_value=(1, "erro")) as claude:
            AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True)
        escolher.assert_not_called()
        agy.assert_not_called()
        claude.assert_called_once()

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

    def test_espelho_sem_cota_nao_ocupa_tarefa(self):
        tarefa = Mock()
        with patch.object(N, "tarefa_atual", return_value=tarefa), \
                patch.object(AN, "pasta_do_processo", return_value=Path("/tmp")), \
                patch.object(N, "AGY_CONTA", "agy"), patch.object(AG, "disponivel", return_value=False), \
                patch.object(AG, "_cotas", return_value={"agy": "2099-01-01T14:30:00"}), \
                patch.object(N, "enviar") as enviar:
            AN.cmd_agy.__wrapped__(f"/agy {NUMERO}")
        tarefa.ocupar.assert_not_called()
        enviar.assert_called_once_with("Cota do Antigravity esgotada. Tente após 14:30.")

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
                                      ("agy2", "Gemini 4 Hydrogen (XHigh)", "Gemini 2 · Hydrogen"),
                                      ("agy2", "Gemini 4 Neon (High)", "Gemini 2 · Neon"),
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
