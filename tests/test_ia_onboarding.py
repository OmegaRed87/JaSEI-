"""Testes do cadastro guiado de conta nova (onboarding), perfis dinâmicos e pós-teste."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import antigravity as AG, contas_claude as CC, nucleo as N
from jasei.ia import catalogo, cotas, descoberta, historico, onboarding, perfis, seletor


AGORA = datetime(2026, 12, 8, 14, 0)


def _jwt_codex(email: str, plano: str = "pro") -> str:
    cab = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    carga = json.dumps({"email": email, "https://api.openai.com/auth": {"chatgpt_plan_type": plano}}).encode()
    corpo = base64.urlsafe_b64encode(carga).decode().rstrip("=")
    return f"{cab}.{corpo}.sig"


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name) / "base"
        self.casa = Path(t.name) / "home"
        (self.base / "estado").mkdir(parents=True)
        for p in (".claude", ".claude-conta2", ".claude-conta3", ".agy-conta2/.gemini/antigravity-cli/log", ".codex", ".codex-conta2"):
            (self.casa / p).mkdir(parents=True)
        (self.casa / ".claude-conta2" / ".credentials.json").write_text("{}", encoding="utf-8")
        (self.casa / ".codex-conta2" / "auth.json").write_text(
            json.dumps({"tokens": {"id_token": _jwt_codex("c2@prefeitura.gov.br")}}),
            encoding="utf-8",
        )

        ag_base = {
            "agy": dict(tipo="agy", nome="Gemini 1", bin=self.casa / ".local/bin/agy", home=self.casa,
                        estado_cli=self.casa / ".gemini", modelo="Gemini 4 Hydrogen (High)", ligada=True),
            "agy2": dict(tipo="agy", nome="Gemini 2", bin=self.casa / ".local/bin/agy", home=self.casa / ".agy-conta2",
                         estado_cli=self.casa / ".agy-conta2/.gemini", modelo="Gemini 4 Neon (High)", ligada=True),
            "codex": dict(tipo="codex", nome="Codex", bin=self.casa / ".local/bin/codex", home=self.casa,
                          estado_cli=self.casa / ".codex", modelo="gpt-6.2-sol", ligada=True),
            "codex2": dict(tipo="codex", nome="Codex 2", bin=self.casa / ".local/bin/codex", home=self.casa,
                           estado_cli=self.casa / ".codex-conta2", modelo="gpt-6.2-astra", ligada=True),
        }

        self.tempo = [AGORA]
        onboarding._SESSOES.clear()
        onboarding._DESFAZER.clear()

        for p in (
            patch.object(N, "BASE", self.base),
            patch.object(N, "PRIVADO", self.base / "privado"),
            patch.object(N, "CHAT_ID", 1001),
            patch.object(N, "ATUAL", SimpleNamespace(chat=1001, msg_id=None)),
            patch.object(N, "ESPERAS", {}),
            patch.object(N, "enviar", return_value=77),
            patch.object(N, "editar", return_value=77),
            patch.object(N, "api", return_value={"ok": True}),
            patch.object(CC.Path, "home", return_value=self.casa),
            patch.object(CC, "arq", lambda: self.base / "contas_claude.json"),
            patch.dict(AG.CONTAS, ag_base, clear=True),
            patch.object(perfis, "_APLICADAS_AG", set()),
            patch.object(perfis.Path, "home", return_value=self.casa),
            patch.object(onboarding, "_agora_dt", side_effect=lambda: self.tempo[0]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _criar_candidato_claude4(self, email="nova@prefeitura.gov.br", org="SEINFRA"):
        pasta = self.casa / ".claude-conta4"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / ".credentials.json").write_text("{}", encoding="utf-8")
        (pasta / ".claude.json").write_text(
            json.dumps({"oauthAccount": {"emailAddress": email, "organizationName": org}}),
            encoding="utf-8",
        )
        return pasta

    def _criar_candidato_agy3(self, email="gem3@prefeitura.gov.br"):
        pasta = self.casa / ".agy-conta3"
        log_dir = pasta / ".gemini" / "antigravity-cli" / "log"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "cli.log").write_text(f"authenticated successfully as <{email}>\n", encoding="utf-8")
        return pasta

    def test_candidatos_excluem_os_ja_cadastrados(self):
        self._criar_candidato_claude4()
        self._criar_candidato_agy3()
        codex3 = self.casa / ".codex-conta3"
        codex3.mkdir()
        (codex3 / "auth.json").write_text(
            json.dumps({"tokens": {"id_token": _jwt_codex("cd3@prefeitura.gov.br")}}),
            encoding="utf-8",
        )

        cands = perfis.candidatos(catalogo.ler(), home=self.casa)
        ids = [c["id"] for c in cands]
        self.assertEqual({"conta4", "agy3", "codex3"}, set(ids))
        for ja in ("conta1", "conta2", "conta3", "agy", "agy2", "codex", "codex2"):
            self.assertNotIn(ja, ids)
        por_id = {c["id"]: c for c in cands}
        self.assertEqual("no***@prefeitura.gov.br", por_id["conta4"]["email_mascarado"])
        self.assertEqual("ge***@prefeitura.gov.br", por_id["agy3"]["email_mascarado"])
        self.assertEqual("cd***@prefeitura.gov.br", por_id["codex3"]["email_mascarado"])

    def test_duplicidade_por_email(self):
        (self.casa / ".claude-conta2" / ".claude.json").write_text(
            json.dumps({"oauthAccount": {"emailAddress": "duplicado@prefeitura.gov.br", "organizationName": "SEINFRA"}}),
            encoding="utf-8",
        )
        self._criar_candidato_claude4(email="duplicado@prefeitura.gov.br", org="SEINFRA")

        with patch.object(N, "editar", return_value=77) as editar:
            onboarding.iniciar(77)
            onboarding.tratar_botao("esc:0", 77)
        texto = editar.call_args.args[1]
        self.assertIn("Conta já cadastrada", texto)
        self.assertIn("conta2", texto)
        self.assertIsNone(onboarding._SESSOES[1001]["candidato"])

    def test_sessao_expira_em_10_min(self):
        self._criar_candidato_claude4()
        onboarding.iniciar(77)
        self.tempo[0] = AGORA + timedelta(minutes=10, seconds=1)
        with patch.object(N, "editar", return_value=77) as editar:
            onboarding.tratar_botao("esc:0", 77)
        texto = editar.call_args.args[1]
        self.assertIn("encerrado por tempo", texto)
        self.assertNotIn(1001, onboarding._SESSOES)

    def test_cancelar_nao_grava_nada(self):
        self._criar_candidato_claude4()
        onboarding.iniciar(77)
        onboarding.tratar_botao("esc:0", 77)
        with patch.object(N, "editar", return_value=77) as editar:
            onboarding.tratar_botao("canc", 77)
        self.assertIn("Cadastro cancelado", editar.call_args.args[1])
        self.assertFalse((self.base / "estado" / "gestao_ia.json").exists())
        self.assertFalse((self.base / "estado" / "ia_perfis.json").exists())

    def test_salvar_grava_conta_ofertas_perfil_e_desfazer_volta_ao_anterior(self):
        self._criar_candidato_agy3("nova-gem@prefeitura.gov.br")
        cfg_inicial = catalogo.ler()
        cota_fake = {
            "sessao_pct": 0.12,
            "sessao_reinicia": (AGORA + timedelta(hours=3)).isoformat(),
            "semana_pct": 0.34,
            "semana_reinicia": (AGORA + timedelta(days=3)).isoformat(),
            "lido_em": AGORA.isoformat(),
        }
        with (
            patch.object(onboarding, "_sondar_cota", return_value=cota_fake),
            patch.object(descoberta, "descobrir_perfil", return_value=["Gemini 4 Hydrogen (High)"]),
        ):
            onboarding.iniciar(77)
            onboarding.tratar_botao("esc:0", 77)  # seleciona agy3
            onboarding.tratar_botao("ok1", 77)    # passo 2 (cota)
            onboarding.tratar_botao("p3", 77)     # passo 3 (modelos)
            onboarding.tratar_botao("p4a", 77)    # passo 4A (capacidade)
            onboarding.tratar_botao("cap:0.5", 77)  # metade -> passo 4B modelo 1
            onboarding.tratar_botao("mp:0", 77)   # confirma modelo 1 -> 2
            onboarding.tratar_botao("mp:1", 77)   # confirma modelo 2 -> 3
            onboarding.tratar_botao("mp:2", 77)   # confirma modelo 3 -> passo 5
            onboarding.tratar_botao("tst:3", 77)  # teste 3 dias -> passo 6
            onboarding.tratar_botao("salvar", 77)

        cfg_salvo = catalogo.ler()
        self.assertIn("agy3", cfg_salvo["contas"])
        self.assertEqual("gemini", cfg_salvo["contas"]["agy3"]["fabricante"])
        self.assertEqual(0.5, cfg_salvo["contas"]["agy3"]["capacidade"])
        self.assertEqual(["hydrogen", "neon", "carbon"], cfg_salvo["contas"]["agy3"]["modelos"])
        self.assertIn("teste_ate", cfg_salvo["contas"]["agy3"])
        self.assertIn("agy3", perfis.ler()["contas"])
        self.assertIn("agy3", AG.CONTAS)

        onboarding.tratar_botao("desf", 77)
        self.assertEqual(cfg_inicial, catalogo.ler())
        self.assertEqual({}, perfis.ler()["contas"])
        self.assertNotIn("agy3", AG.CONTAS)

    def test_cadastro_gemini_inclui_medium_do_inventario_ao_copiar_conta_antiga(self):
        home = self._criar_candidato_agy3()
        cfg = catalogo.ler()
        cfg["contas"]["agy2"]["modelos"] = ["neon"]
        catalogo.gravar(cfg)
        high, medium = "Gemini 4 Neon (High)", "Gemini 4 Neon (Medium)"
        sessao = {"candidato": {"fabricante": "gemini", "home": home, "estado_cli": home / ".gemini",
                                "bin": AG.CONTAS["agy"]["bin"]},
                  "conta": "agy3", "cota": {"lido_em": AGORA.isoformat()},
                  "modelos_draft": onboarding._preparar_modelos_draft([high, medium], "gemini", cfg)}
        self.assertTrue(onboarding._aplicar_copia(sessao, "agy2", cfg))
        self.assertTrue(sessao["modelos_draft"][1]["ligado"])
        # Um rascunho aberto antes da descoberta ainda pode conter só o High.
        sessao["modelos_draft"].pop()
        inventario = {"contas": {"agy3": {"modelos": [high, medium]}}}
        with patch.object(catalogo, "ler_inventario", return_value=inventario):
            onboarding._salvar_rascunho(1001, sessao)
        cfg = catalogo.ler()
        self.assertEqual(cfg["contas"]["agy3"]["modelos"], ["neon", "neon_medium"])
        self.assertIn(("agy3", "neon_medium"), catalogo.ofertas(cfg, "analise", inventario))

    def test_conta_em_teste_so_aparece_na_camada_padrao_e_respeita_70_pct(self):
        cfg = deepcopy(catalogo.PADRAO)
        for c, d in cfg["contas"].items():
            d["ligada"] = c == "conta4"
        cfg["contas"]["conta4"] = {
            "fabricante": "claude",
            "capacidade": 1.0,
            "ligada": True,
            "teste_ate": (AGORA + timedelta(days=3)).isoformat(),
        }
        self.assertEqual([], list(catalogo._ofertas_da_camada(cfg, "ponta", {}, agora=AGORA)))
        self.assertEqual([("conta4", "sonnet")], list(catalogo._ofertas_da_camada(cfg, "padrao", {}, agora=AGORA)))

        # Mesmo à noite (23h, quando o teto normal é 90%), conta em teste respeita teto de 70%.
        noite = datetime(2026, 12, 8, 23, 0)
        leituras = {
            "conta4": {
                "janela": 0.65,
                "janela_vira": noite + timedelta(hours=3),
                "semana": 0.10,
                "semana_vira": noite + timedelta(days=4),
                "lido_em": noite,
                "valida": True,
                "motivo": "",
            }
        }
        custo = lambda m, t, c: {"janela": 0.06, "semana": 0.01}
        recusada = seletor.escolher("analise", interativo=True, agora=noite, cfg=cfg,
                                    leituras=leituras, inventario={}, custo=custo)
        self.assertFalse(recusada["ok"])
        self.assertIn("janela", recusada["descartes"]["conta4/sonnet"])

        leituras["conta4"]["janela"] = 0.60
        aceita = seletor.escolher("analise", interativo=True, agora=noite, cfg=cfg,
                                  leituras=leituras, inventario={}, custo=custo)
        self.assertTrue(aceita["ok"])
        self.assertEqual("conta4", aceita["conta"])

    def test_relatorio_teste_com_historico_simulado(self):
        cfg = deepcopy(catalogo.PADRAO)
        cfg["contas"]["conta4"] = {
            "fabricante": "claude",
            "capacidade": 1.0,
            "ligada": True,
            "teste_ate": (AGORA + timedelta(days=3)).isoformat(),
        }
        catalogo.gravar(cfg)

        eventos = [
            {"t": AGORA.isoformat(), "conta": "conta4", "modelo": "haiku", "tarefa": "triagem",
             "resultado": "ok", "antes": {"janela": 0.10, "semana": 0.05}, "depois": {"janela": 0.14, "semana": 0.06}},
            {"t": (AGORA + timedelta(hours=1)).isoformat(), "conta": "conta4", "modelo": "sonnet", "tarefa": "analise",
             "resultado": "ok", "antes": {"janela": 0.14, "semana": 0.06}, "depois": {"janela": 0.28, "semana": 0.12}},
            {"t": (AGORA + timedelta(hours=2)).isoformat(), "conta": "conta4", "modelo": "haiku", "tarefa": "contexto",
             "resultado": "erro", "antes": {"janela": 0.28, "semana": 0.12}, "depois": {"janela": 0.28, "semana": 0.12}},
        ]
        for ev in eventos:
            historico.registrar(ev)

        texto = onboarding.relatorio_teste("conta4", agora=AGORA + timedelta(days=3))
        self.assertIn("conta4", texto)
        self.assertIn("3 tarefas leves", texto)
        self.assertIn("9.0%", texto)
        self.assertIn("28%", texto)
        self.assertIn("12%", texto)
        self.assertIn("Falhas ou bloqueios: 1", texto)

        # verificar_testes avisa uma única vez quando teste_ate passa
        with patch.object(N, "enviar", return_value=88) as enviar:
            self.assertEqual(["conta4"], onboarding.verificar_testes(AGORA + timedelta(days=3, minutes=1)))
            self.assertEqual([], onboarding.verificar_testes(AGORA + timedelta(days=3, minutes=2)))
            enviar.assert_called_once()

    def test_perfis_aplicar_acrescenta_conta_nova_em_ag_contas_sem_mexer_nas_atuais(self):
        originais = deepcopy(AG.CONTAS)
        perfis.registrar(
            "agy3",
            {
                "fabricante": "gemini",
                "home": str(self.casa / ".agy-conta3"),
                "estado_cli": str(self.casa / ".agy-conta3/.gemini"),
                "bin": str(self.casa / ".local/bin/agy"),
                "nome": "Gemini 3",
                "modelo": "Gemini 4 Neon (High)",
                "ligada": True,
            },
        )
        perfis.aplicar()
        self.assertIn("agy3", AG.CONTAS)
        self.assertEqual("agy", AG.CONTAS["agy3"]["tipo"])
        self.assertEqual(self.casa / ".agy-conta3/.gemini", AG.CONTAS["agy3"]["estado_cli"])
        for chave, dados in originais.items():
            self.assertEqual(dados, AG.CONTAS[chave])


if __name__ == "__main__":
    unittest.main()
