"""Testes unitários dos Pedidos 1, 3, 4, 5 e 7 (2026-11-27.6) — sem rede e sem tocar arquivos reais."""
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import sei_bot  # noqa: F401
import sei_tokens as T
import jasei.analise as AN
import jasei.contas_claude as CC
import jasei.cota_claude as Q
import jasei.nucleo as N
import jasei.rotinas as RT
from jasei import relatorios as REL
from jasei.ia import cotas


class _BasePlano(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.casa = Path(t.name)
        for p in (".claude", ".claude-conta2", ".claude-conta3"):
            (self.casa / p).mkdir()
        (self.casa / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c1@x.com", "organizationName": "Org1"}}))
        (self.casa / ".claude-conta2" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c2@x.com", "organizationName": "Org2"}}))
        (self.casa / ".claude-conta3" / ".claude.json").write_text(json.dumps(
            {"oauthAccount": {"emailAddress": "c3@x.com", "organizationName": "Org3"}}))
        self.pasta_cotas = self.casa / "cotas"
        self.pasta_cotas.mkdir()
        self.arq_cota = self.casa / "_cota_claude.json"
        self.arq_conta = self.casa / "_conta_claude.json"
        self.arq_claude = self.casa / "claude.json"

        patches = [
            patch.object(CC.Path, "home", return_value=self.casa),
            patch.object(CC, "arq", lambda: self.casa / "contas_claude.json"),
            patch.object(CC, "arq_aviso_ia", lambda: self.casa / "_aviso_ia.json"),
            patch.object(Q, "ARQ_COTA", self.arq_cota),
            patch.object(Q, "PASTA_COTAS", self.pasta_cotas),
            patch.object(Q, "ARQ_CONTA", self.arq_conta),
            patch.object(Q, "ARQ_CLAUDE", self.arq_claude),
            patch.object(Q, "PLANO", {"ultima": "", "ok": None, "motivo": "", "dados": {}, "rodando": False, "avisou": "", "ts": 0.0}),
            patch.object(Q, "AVISO_CLAUDE", {"msg": None, "contexto": "", "data": None, "inicio_iso": "", "itens": [],
                                              "ts": 0.0, "custo_por_conta": {}, "tk": 0}),
            patch.object(N.ATUAL, "chat", None, create=True),   # outro teste pode deixar um chat atual (vira "PEDIDO DE")
            patch.dict(RT.MINUC, {"ativa": False}),
            patch.dict(RT.ROTINA, {"em_curso": False}),
            patch.object(N, "enviar", return_value=101),
            patch.object(N, "editar", side_effect=lambda mid, *a, **k: mid),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)






class Pedido4EstudoPorContaTests(_BasePlano):
    def test_ler_uso_alimenta_historico_da_conta_em_cotas(self):
        CC.ler(criar=True)
        leitura = {
            "ok": True,
            "sessao_pct": 0.42,
            "sessao_reinicia": "2026-11-27T17:00",
            "semana_pct": 0.55,
            "semana_reinicia": "2026-12-01T10:00",
            "lido_em": "2026-11-27T14:00:00",
        }
        eventos = []
        with patch.object(Q, "ler_uso_pelo_claude_code", return_value=leitura), \
                patch.object(N, "evento", side_effect=lambda tipo_, **kw: eventos.append((tipo_, kw))):
            r = CC.ler_uso("conta2")
        self.assertEqual(leitura, r)
        # Conta ativa (conta1) não foi suja; conta2 ganhou arquivo em PASTA_COTAS
        self.assertEqual({}, Q.ler_cota())
        arqs = list(self.pasta_cotas.glob("c2@x.com*.json"))
        self.assertEqual(1, len(arqs))
        c2 = json.loads(arqs[0].read_text(encoding="utf-8"))
        self.assertEqual(0.42, c2["leituras_janela"][-1]["pct"])
        self.assertEqual(0.55, c2["leituras_semana"][-1]["pct"])
        self.assertTrue(any(t == "cota" and k.get("etapa") == "leitura_auto" and k.get("conta") == "conta2"
                            for t, k in eventos))

    def test_tamanho_semana_usa_pp_janela_padrao_e_pisos_prefere_010(self):
        c = {"obs_janela": [10.0, 10.5, 40.0]}  # 40.0 é outlier > 1.5 * mediana (10.5)
        cap = Q.capacidade_janela(c)
        self.assertEqual(10.5, cap)
        tam, fonte = Q.tamanho_semana(c)
        self.assertAlmostEqual(10.5 / N.PP_JANELA_PADRAO, tam)
        self.assertEqual("estimado pela janela", fonte)

        # _medidas_semanais: cada leitura com a 1ª subida >= 5 pp (são pisos; vale o maior; 0,15-0,10 < 0,05 no float)
        c2 = {
            "reset_semanal": "sab 13:00",
            "leituras_semana": [
                {"em": "2026-11-27T10:00:00", "pct": 0.10, "uso_robo": 1.0},
                {"em": "2026-11-27T11:00:00", "pct": 0.15, "uso_robo": 2.5},  # Δ=0.05 → piso 30
                {"em": "2026-11-27T13:00:00", "pct": 0.25, "uso_robo": 16.0}, # Δ=0.15 vs 1º (100), Δ=0.10 vs 2º (135)
            ],
        }
        pisos = Q._medidas_semanais(c2, datetime(2026, 11, 27, 14, 0))
        self.assertEqual([100.0, 135.0], [round(x, 2) for x in pisos])

    def test_linhas_leituras_plano_separa_por_conta_e_pct_semana_conta(self):
        CC.ler(criar=True)
        # Conta 1 (ativa): semana = 100
        self.arq_cota.write_text(json.dumps({"obs_semana": [100.0], "uso": [["2026-11-27T10:30:00", 8.0, "analise"]]}))
        # Conta 2: semana = 200
        arq2 = Q.arq_cota_de({"email": "c2@x.com", "org": "Org2", "plano": "pro"})
        arq2.write_text(json.dumps({"obs_semana": [200.0], "uso": [["2026-11-27T10:40:00", 4.0, "minuciosa"]]}))

        self.assertEqual("5,0 % da semana", Q.pct_semana_conta(5.0, "conta1"))
        self.assertEqual("2,5 % da semana", Q.pct_semana_conta(5.0, "conta2"))

        ev = [
            {"t": "2026-11-27T10:00:00", "tipo": "cota", "etapa": "leitura_auto", "conta": "conta1", "ok": True,
             "sessao": 0.20, "semana": 0.20},
            {"t": "2026-11-27T10:15:00", "tipo": "cota", "etapa": "leitura_auto", "conta": "conta2", "ok": True,
             "sessao": 0.60, "semana": 0.65},
            {"t": "2026-11-27T11:00:00", "tipo": "cota", "etapa": "leitura_auto", "conta": "conta1", "ok": True,
             "sessao": 0.50, "semana": 0.28},
            {"t": "2026-11-27T11:15:00", "tipo": "cota", "etapa": "leitura_auto", "conta": "conta2", "ok": True,
             "sessao": 0.70, "semana": 0.67},
        ]
        txt = "\n".join(Q.linhas_leituras_plano(ev))
        self.assertIn("### Conta 1", txt)
        self.assertIn("### Conta 2", txt)
        self.assertIn("+8.0 pp", txt)
        self.assertIn("+2.0 pp", txt)
        self.assertNotIn("+37.0 pp", txt)
        self.assertNotIn("-37.0 pp", txt)


    def test_sei_tokens_le_tres_contas(self):
        agora = datetime.now().astimezone()
        ts = agora.isoformat()
        pastas = [
            self.casa / ".claude" / "projects",
            self.casa / ".claude-conta2" / "projects",
            self.casa / ".claude-conta3" / "projects",
        ]
        for idx, raiz in enumerate(pastas, 1):
            p = raiz / "sei-coleta" / "sessao.jsonl"
            p.parent.mkdir(parents=True, exist_ok=True)
            linha = json.dumps({
                "type": "assistant",
                "timestamp": ts,
                "message": {
                    "id": f"m{idx}",
                    "model": "claude-opus-4-5",
                    "usage": {"input_tokens": 1000 * idx, "cache_creation_input_tokens": 0,
                              "cache_read_input_tokens": 500_000 * idx, "output_tokens": 200},
                },
            })
            p.write_text(linha + "\n", encoding="utf-8")
        with patch.object(T, "PASTAS", pastas):
            por_conta = T.somar_por_conta(agora - timedelta(hours=1), agora + timedelta(minutes=1))
        self.assertEqual({"Conta 1", "Conta 2", "Conta 3"}, set(por_conta))
        self.assertEqual(1000, por_conta["Conta 1"]["modelos"]["opus"]["in"])
        self.assertEqual(2000, por_conta["Conta 2"]["modelos"]["opus"]["in"])
        self.assertEqual(3000, por_conta["Conta 3"]["modelos"]["opus"]["in"])


class Pedido5AvisosERelatorioTokensTests(_BasePlano):
    def test_avisar_uso_claude_novo_formato_e_quebras(self):
        d = CC.ler(criar=True)
        d["ativo"] = "conta2"
        d["uso"] = {
            "conta1": {"sessao_pct": 0.38, "sessao_reinicia": "2099-01-01T13:50",
                       "semana_pct": 0.54, "semana_reinicia": "2099-01-04T20:00"},
            "conta2": {"sessao_pct": 0.12, "sessao_reinicia": "2099-01-01T15:00",
                       "semana_pct": 0.25, "semana_reinicia": "2099-01-05T10:00"},
        }
        d["trocas"] = [{
            "em": (datetime.now() + timedelta(seconds=1)).isoformat(timespec="seconds"),
            "de": "conta1", "para": "conta2", "motivo": "limite de 5 h", "por": "troca automática",
        }]
        CC._gravar(d)
        arq2 = Q.arq_cota_de({"email": "c2@x.com", "org": "Org2", "plano": "pro"})
        arq2.write_text(json.dumps({"obs_semana": [100.0]}))
        self.arq_cota.write_text(json.dumps({"obs_semana": [100.0]}))

        bloco_mock = MagicMock()
        bloco_mock.identificacao_processo.return_value = "<b>26.18.000000224-7</b>\n📐 Projeto\n<b>Residencial Teste</b>"

        with patch.object(N, "modulo_resumo", return_value=bloco_mock), \
                patch.dict(RT.ROTINA, {"em_curso": True}):
            AN.USO_MODELO.instrucao = "Argumento: 26.18.000000224-7"
            AN.USO_MODELO.nome = "opus"
            AN.TOKENS.ultimo = {"tk_entrada": 80_000, "tk_gravado": 200_000, "tk_lido": 2_000_000, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 120, "minuciosa", 0.82, False, perfil=CC.ativo())

            msg1 = N.enviar.call_args.args[0]
            self.assertIn("📊 <b>USO DAS IAs · ROTINA NOTURNA · ", msg1)
            self.assertIn("🧠 <b>Claude 2</b> · Opus · 5 h <i>sem dado</i> · semana <b>0,82 %</b>\n"
                          "🔢 1 chamada · 2,28 mi tokens ≈ US$ 0,82 · 2 min", msg1)
            self.assertIn("<b>26.18.000000224-7</b>\n📐 Projeto\n<b>Residencial Teste</b>", msg1)
            # 2026-12-10 (dono): só a IA usada, com o gasto da chamada; as demais contas saem do cartão.
            self.assertNotIn("Claude 1 ·", msg1)
            self.assertNotIn("🔄 ", msg1)

            # Segunda chamada no mesmo bloco, trocando para conta1 → edita com N.ENTRE_ITENS e 2 linhas de %
            d2 = CC.ler()
            d2["ativo"] = "conta1"
            CC._gravar(d2)
            AN.USO_MODELO.instrucao = "Argumento: 26.18.000000111-1"
            AN.USO_MODELO.nome = "sonnet"
            AN.TOKENS.ultimo = {"tk_entrada": 10_000, "tk_gravado": 0, "tk_lido": 490_000, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 60, "analise", 0.50, False, perfil=CC.ativo())
            msg2 = N.editar.call_args.args[1]
            self.assertNotIn(N.ENTRE_ITENS, msg2)          # mesmo processo: aparece uma vez
            self.assertIn("🔢 1 chamada · 2,28 mi tokens ≈ US$ 0,82 · 2 min\n"
                          "🧠 <b>Claude 1</b> · Sonnet · 5 h <i>sem dado</i> · semana <b>0,50 %</b>\n"
                          "🔢 1 chamada · 500 mil tokens ≈ US$ 0,50 · 1 min", msg2)

            # Mudança de contexto (dom) → abre nova mensagem
            AN.TOKENS.ultimo = {"tk_entrada": 1000, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 30, "dom", 0.10, False, perfil=CC.ativo())
            self.assertEqual(2, N.enviar.call_count)
            self.assertIn("DIÁRIO OFICIAL", N.enviar.call_args.args[0])
            self.assertIn("📰 <b>Diário Oficial</b>", N.enviar.call_args.args[0])

    def test_avisar_uso_claude_quebra_em_10_itens_e_3400_chars(self):
        CC.ler(criar=True)
        bloco_mock = MagicMock()
        bloco_mock.identificacao_processo.return_value = "<b>26.18.000000001-0</b>\n📐 " + ("X" * 350) + "\n<b>Empreendimento</b>"
        with patch.object(N, "modulo_resumo", return_value=bloco_mock):
            for i in range(11):
                AN.USO_MODELO.instrucao = f"Argumento: 26.18.0000000{i + 10:02d}-0"   # processos diferentes
                AN.USO_MODELO.nome = "opus"
                AN.TOKENS.ultimo = {"tk_entrada": 1000, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
                Q.avisar_uso_claude(time.time() - 10, "minuciosa", 0.1, False, perfil=CC.ativo())
            # Pelo tamanho > 3400 chars, abriu mais de 1 mensagem e nenhuma passou de 3400
            self.assertGreater(N.enviar.call_count, 1)
            for c in N.enviar.call_args_list:
                self.assertLessEqual(len(c.args[0]), Q.AVISO_CLAUDE_MAX_CHARS)
            for c in N.editar.call_args_list:
                self.assertLessEqual(len(c.args[1]), Q.AVISO_CLAUDE_MAX_CHARS)

    def test_avisar_uso_claude_quebra_em_10_itens_mesmo_curtos(self):
        CC.ler(criar=True)
        bloco_mock = MagicMock()
        bloco_mock.identificacao_processo.return_value = "<b>26.18.000000001-0</b>\n🗂️ P\n<b>X</b>"
        with patch.object(N, "modulo_resumo", return_value=bloco_mock):
            for i in range(11):
                AN.USO_MODELO.instrucao = f"Argumento: 26.18.0000000{i + 10:02d}-0"   # o mesmo processo somaria numa linha
                AN.USO_MODELO.nome = "sonnet"
                AN.TOKENS.ultimo = {"tk_entrada": 1000, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
                Q.avisar_uso_claude(time.time() - 10, "analise", 0.05, False, perfil=CC.ativo())
        self.assertEqual(2, N.enviar.call_count)
        self.assertEqual(9, N.editar.call_count)

    def test_tokens_aplica_a_virada_de_cada_conta_e_recua_ao_reset_fixo(self):
        agora = datetime(2026, 12, 14, 14)
        raizes = [self.casa / p / "projects" for p in (".claude", ".claude-conta2", ".claude-conta3")]
        for raiz in raizes:
            arquivo = raiz / "terminal" / "sessao.jsonl"
            arquivo.parent.mkdir(parents=True)
            mensagens = []
            for i, (t, tokens) in enumerate([
                (datetime(2026, 12, 12, 14), 400_000),
                (datetime(2026, 12, 13, 13), 200_000),
                (datetime(2026, 12, 14, 11), 100_000),
            ]):
                mensagens.append(json.dumps({
                    "type": "assistant", "timestamp": t.astimezone().isoformat(),
                    "message": {"id": str(i), "model": "sonnet", "usage": {"input_tokens": tokens}},
                }))
            arquivo.write_text("\n".join(mensagens))
            os.utime(arquivo, (agora.timestamp(), agora.timestamp()))
        leituras = {
            "conta1": {"semana_vira": datetime(2026, 12, 21, 10)},
            "conta2": {"semana_vira": datetime(2026, 12, 13, 12)},
        }
        with (patch.object(T, "PASTAS", raizes),
              patch.object(T, "datetime", wraps=datetime) as relogio,
              patch.object(N, "_recarregar", return_value=T),
              patch.object(Q, "linhas_tetos_por_conta", return_value=[]),
              patch.object(cotas, "leituras", return_value=leituras),
              patch.object(N, "enviar") as enviar):
            relogio.now.return_value = agora
            REL.enviar_gestao_tokens()
        texto = enviar.call_args.args[0]
        semanas = {s.strip().splitlines()[0]: s for s in texto.split(T.DIVISOR)
                   if s.strip().startswith("<b>Limite semanal")}
        for conta, corte, total in [("Conta 1", "14/12 10:00", 100),
                                    ("Conta 2", "13/12 12:00", 300),
                                    ("Conta 3", "12/12 13:00", 700)]:
            secao = semanas[f"<b>Limite semanal · {conta} (desde {corte})</b>"]
            self.assertIn(f"Sonnet {total} mil\n", secao)

    def test_sei_tokens_relatorio_layout_contas_e_trocas(self):
        agora = datetime.now().astimezone()
        raiz = self.casa / ".claude" / "projects"
        p = raiz / "sei-coleta" / "s1.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "type": "assistant", "timestamp": agora.isoformat(),
            "message": {"id": "x1", "model": "claude-opus-4-5",
                        "usage": {"input_tokens": 1_500_000, "cache_creation_input_tokens": 0,
                                  "cache_read_input_tokens": 0, "output_tokens": 2000}},
        }) + "\n", encoding="utf-8")
        contas_dados = {
            "ativo": "conta2",
            "perfis": [{"id": "conta1"}, {"id": "conta2"}],
            "uso": {
                "conta1": {"sessao_pct": 0.40, "sessao_reinicia": "2026-11-27T15:00",
                           "semana_pct": 0.60, "semana_reinicia": "2026-11-29T20:00"},
                "conta2": {"sessao_pct": 0.10, "sessao_reinicia": "2026-11-27T16:00",
                           "semana_pct": 0.20, "semana_reinicia": "2026-12-01T10:00"},
            },
            "trocas": [{"em": agora.replace(tzinfo=None).isoformat(timespec="seconds"),
                        "de": "conta1", "para": "conta2", "motivo": "teto", "por": "troca automática"}],
        }
        with patch.object(T, "PASTAS", [raiz]):
            txt = T.relatorio(horas=24, contas_dados=contas_dados)
        self.assertIn("📊 <b>Tokens do Claude neste aparelho · últimas 24 h</b>", txt)
        self.assertIn(T.DIVISOR, txt)
        self.assertIn("1,50 mi", txt)
        self.assertIn("✅ <b>Conta 2</b>", txt)
        self.assertIn("⏱️ 5 h: 40 % (vira 15:00)", txt)
        self.assertIn("🔄 ", txt)
        self.assertIn("Conta 1 → Conta 2", txt)






class Agrupado2026112709(_BasePlano):
    def test_leitura_em_varias_chamadas_vira_uma_linha_por_conta(self):
        d = CC.ler(criar=True)
        d["ativo"] = "conta3"
        CC._gravar(d)
        self.arq_cota.write_text(json.dumps({"obs_semana": [100.0]}))
        for custo, tk in ((0.42, 50_000), (0.20, 23_000), (0.11, 12_000)):
            AN.USO_MODELO.instrucao, AN.USO_MODELO.nome = "", "opus"
            AN.TOKENS.ultimo = {"tk_entrada": tk, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 15, "dom", custo, False, perfil=CC.ativo())
        txt = N.editar.call_args.args[1]
        self.assertEqual(1, N.enviar.call_count)
        self.assertEqual(1, txt.count("📰 <b>Diário Oficial</b>"))
        self.assertIn("3 chamadas", txt)
        self.assertIn("85 mil tokens", txt)
        self.assertNotIn(N.ENTRE_ITENS + "📰", txt)
        d = CC.ler()
        d["ativo"] = "conta1"                          # passou para outra conta no meio: linha separada
        CC._gravar(d)
        Q.avisar_uso_claude(time.time() - 15, "dom", 0.10, False, perfil=CC.ativo())
        # 2026-12-10 (dono): cada conta tem a sua linha 🧠; o Diário aparece uma vez só.
        txt = N.editar.call_args.args[1]
        self.assertEqual(2, txt.count("🧠 "))
        self.assertEqual(1, txt.count("📰 <b>Diário Oficial</b>"))


class RestricaoTemporaria2026112712(_BasePlano):
    def test_conta3_so_de_noite_e_ate_60_pct_e_vence(self):
        d = CC.ler(criar=True)
        d["restricoes"] = {"conta3": {"ate": "2026-11-28T08:00", "so_noite": True, "semana_max": 0.60}}
        d["uso"] = {"conta3": {"semana_pct": 0.40}}
        CC._gravar(d)
        self.assertIn("de dia", CC.restricao("conta3", datetime(2026, 11, 27, 20, 30)))
        self.assertEqual("", CC.restricao("conta3", datetime(2026, 11, 27, 23, 0)))
        d = CC.ler(); d["uso"]["conta3"]["semana_pct"] = 0.61; CC._gravar(d)
        self.assertIn("60 %", CC.restricao("conta3", datetime(2026, 11, 27, 23, 0)))
        self.assertEqual("", CC.restricao("conta3", datetime(2026, 11, 28, 9, 0)))      # venceu
        self.assertEqual("", CC.restricao("conta1", datetime(2026, 11, 27, 20, 30)))

    def test_teto_da_janela_de_5h_por_conta(self):
        d = CC.ler(criar=True)
        d["restricoes"] = {"conta3": {"ate": "2026-11-29T08:00", "sessao_max": 0.70, "semana_max": 0.60}}
        d["uso"] = {"conta3": {"semana_pct": 0.40, "sessao_pct": 0.71, "sessao_reinicia": "2026-11-28T22:00"}}
        CC._gravar(d)
        self.assertIn("70 % do limite de 5 h", CC.restricao("conta3", datetime(2026, 11, 28, 21, 0)))
        self.assertEqual("", CC.restricao("conta3", datetime(2026, 11, 28, 22, 5)))     # janela virou
        d = CC.ler(); d["uso"]["conta3"]["sessao_pct"] = 0.5; CC._gravar(d)
        self.assertEqual("", CC.restricao("conta3", datetime(2026, 11, 28, 21, 0)))





if __name__ == "__main__":
    unittest.main()
