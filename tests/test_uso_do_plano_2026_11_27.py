"""Testes unitários dos Pedidos 1, 3, 4, 5 e 7 (2026-11-27.6) — sem rede e sem tocar arquivos reais."""
import json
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
            patch.object(CC, "trocou_em", 0.0),
            patch.object(CC, "_ultima_tentativa", 0.0),
            patch.object(CC, "_ultima_virada_lida", 0.0),
            patch.object(CC, "arq_aviso_ia", lambda: self.casa / "_aviso_ia.json"),
            patch.object(CC, "_revisto", 0.0),
            patch.object(CC, "PULAR", {}),
            patch.object(CC, "_VIRADA_TENTADA", {}),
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


class Pedido1Virada5hTests(_BasePlano):
    def test_nao_dispara_no_mesmo_minuto_e_dispara_no_seguinte_silencioso(self):
        d = CC.ler(criar=True)
        d["uso"] = {
            "conta1": {"sessao_pct": 0.20, "sessao_reinicia": "2026-11-27T18:00", "lido_em": "2026-11-27T13:20:00"},
            "conta2": {"sessao_pct": 0.85, "sessao_reinicia": "2026-11-27T14:00", "lido_em": "2026-11-27T13:20:00"},
            "conta3": {"sessao_pct": 0.10, "sessao_reinicia": "2026-11-27T17:00", "lido_em": "2026-11-27T13:20:00"},
        }
        CC._gravar(d)

        # Às 14:00:30 ainda está no minuto da virada → não dispara
        with patch.object(Q, "ler_uso_pelo_claude_code") as lu:
            self.assertFalse(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 0, 30)))
        lu.assert_not_called()

        # Às 14:01:05 → dispara para todas as 3 contas em silêncio e emite evento
        def fake_leitura(env=None):
            return {
                "ok": True,
                "sessao_pct": 0.0,
                "sessao_reinicia": "2026-11-27T19:01",
                "semana_pct": 0.30,
                "semana_reinicia": "2026-12-01T10:00",
                "lido_em": "2026-11-27T14:01:05",
            }

        eventos = []
        with patch.object(Q, "ler_uso_pelo_claude_code", side_effect=fake_leitura) as lu, \
                patch.object(N, "evento", side_effect=lambda tipo_, **kw: eventos.append((tipo_, kw))):
            ok = CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 1, 5))
            # Aguarda a thread silenciosa concluir
            for _ in range(100):
                if not CC.LENDO.locked():
                    break
                time.sleep(0.01)

        self.assertTrue(ok)
        self.assertEqual(3, lu.call_count)
        N.enviar.assert_not_called()
        self.assertTrue(any(t == "conta_claude" and k.get("etapa") == "virada_5h_todas" and k.get("gatilho") == "conta2"
                            for t, k in eventos))

        # Às 14:02:00, mesmo zerando cooldown, não repete pois lido_em avançou
        CC._ultima_virada_lida = 0.0
        with patch.object(Q, "ler_uso_pelo_claude_code") as lu2:
            self.assertFalse(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 2, 0)))
        lu2.assert_not_called()

    def test_cooldown_em_falha_nao_repete_e_nao_envia_telegram(self):
        d = CC.ler(criar=True)
        d["uso"] = {"conta1": {"sessao_pct": 0.5, "sessao_reinicia": "2026-11-27T14:00", "lido_em": "2026-11-27T13:00:00"}}
        CC._gravar(d)
        with patch.object(Q, "ler_uso_pelo_claude_code", return_value={"ok": False, "motivo": "falha"}), \
                patch.object(N, "evento"):
            self.assertTrue(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 1, 10)))
            for _ in range(100):
                if not CC.LENDO.locked():
                    break
                time.sleep(0.01)
            # 2 minutos depois, ainda em cooldown → não chama de novo
            with patch.object(CC, "ler_todas") as lt:
                self.assertFalse(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 3, 10)))
            lt.assert_not_called()
        N.enviar.assert_not_called()


class Pedido3TrocasSilenciosasTests(_BasePlano):
    def _mock_usar_simples(self, falhas=()):
        def usar(pid, por="administrador"):
            if pid in falhas:
                return False, "sem login"
            d = CC.ler(criar=True)
            d["ativo"] = pid
            CC._gravar(d)
            return True, ""
        return usar

    def test_troca_automatica_silenciosa_registra_trocas_e_evento(self):
        d = CC.ler(criar=True)
        d["uso"] = {
            "conta1": {"sessao_pct": 1.0, "semana_pct": 0.50, "lido_em": "2026-11-27T10:00:00"},
            "conta2": {"sessao_pct": 0.20, "semana_pct": 0.30, "lido_em": "2026-11-27T10:00:00"},
        }
        CC._gravar(d)
        agora = datetime(2026, 11, 27, 10, 5)
        eventos = []
        with patch.object(CC, "esgotada", side_effect=lambda *a, **k: "limite de 5 h" if CC.ativo() == "conta1" else ""), \
                patch.object(CC, "usar", side_effect=self._mock_usar_simples()), \
                patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(CC, "ler_todas") as lt, \
                patch.object(N, "evento", side_effect=lambda tipo_, **kw: eventos.append((tipo_, kw))):
            nova = CC.trocar_se_esgotada(agora)

        self.assertEqual("conta2", nova)
        N.enviar.assert_not_called()
        lt.assert_called_once_with(notificar=False)
        trocas = CC.ler()["trocas"]
        self.assertEqual(1, len(trocas))
        self.assertEqual(("conta1", "conta2", "troca automática"), (trocas[0]["de"], trocas[0]["para"], trocas[0]["por"]))
        self.assertEqual(1.0, trocas[0]["uso_de"]["sessao_pct"])
        self.assertEqual(0.20, trocas[0]["uso_para"]["sessao_pct"])
        self.assertTrue(any(t == "conta_claude" and k.get("etapa") == "troca_auto" for t, k in eventos))

    def test_limite_de_30_trocas_guardadas(self):
        CC.ler(criar=True)
        for i in range(35):
            CC._registrar_troca("conta1", "conta2", motivo=f"m{i}", por="troca automática")
        trocas = CC.ler()["trocas"]
        self.assertEqual(30, len(trocas))
        self.assertEqual("m5", trocas[0]["motivo"])
        self.assertEqual("m34", trocas[-1]["motivo"])

    def test_plano_noite_e_rever_noite_silenciosos_com_registro(self):
        noite = datetime(2026, 11, 27, 21, 50)
        d = CC.ler(criar=True)
        d["uso"] = {
            "conta1": {"semana_pct": 0.10, "semana_reinicia": "2026-11-30T10:00", "sessao_pct": 0.1,
                       "sessao_reinicia": "2026-11-28T02:00", "lido_em": "2026-11-27T21:50:00", "email": "c1@x.com", "org": "Org1"},
            "conta2": {"semana_pct": 0.40, "semana_reinicia": "2026-11-28T17:00", "sessao_pct": 0.1,
                       "sessao_reinicia": "2026-11-28T02:00", "lido_em": "2026-11-27T21:50:00", "email": "c2@x.com", "org": "Org2"},
            "conta3": {"semana_pct": 0.99, "semana_reinicia": "2026-11-29T20:00", "sessao_pct": 0.1,
                       "sessao_reinicia": "2026-11-28T02:00", "lido_em": "2026-11-27T21:50:00", "email": "c3@x.com", "org": "Org3"},
        }
        CC._gravar(d)
        with patch.object(CC, "usar", side_effect=self._mock_usar_simples()), \
                patch.object(CC, "ler_uso"), patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(CC, "_cota_salva", return_value={}), patch.object(N, "evento"):
            ordem = CC.plano_noite(noite, ler_agora=False)
        self.assertEqual("conta2", ordem[0])
        self.assertEqual("conta2", CC.ativo())
        N.enviar.assert_not_called()
        self.assertEqual("plano da noite", CC.ler()["trocas"][-1]["por"])

        # Reavaliação noturna: volta silenciosamente para conta2 se ativo estava em conta1
        d = CC.ler()
        d["ativo"] = "conta1"
        CC._gravar(d)
        with patch.object(CC, "usar", side_effect=self._mock_usar_simples()), \
                patch.object(CC, "atualizar_leituras"), patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(CC, "_cota_salva", return_value={}), \
                patch.object(Q, "ler_plano_auto", return_value=True), \
                patch.object(CC, "esgotada", return_value=""), patch.object(N, "evento"):
            novo = CC.rever_noite(datetime(2026, 11, 28, 1, 0))
        self.assertEqual("conta2", novo)
        N.enviar.assert_not_called()
        self.assertEqual("plano da noite", CC.ler()["trocas"][-1]["por"])

    def test_usar_passa_silencioso_em_troca_auto_e_notifica_no_admin(self):
        with patch.object(Q, "conta_logada", return_value={"email": "c2@x.com", "org": "Org2", "plano": "pro"}), \
                patch.object(Q, "ler_conta", return_value={"email": "c2@x.com", "org": "Org2", "plano": "pro"}), \
                patch.object(Q, "conferir_conta") as conf, patch.object(N, "evento"):
            ok, _ = CC.usar("conta2", por="troca automática")
        self.assertTrue(ok)
        conf.assert_called_once_with(silencioso=True)

        # Botão do administrador continua usando por="administrador" (silencioso=False) e atualiza a tela
        with patch.object(CC, "usar", return_value=(True, "")) as u, patch.object(CC, "tela") as tela, \
                patch.object(CC, "ler_todas") as lt:
            CC.tratar_botao("usar:conta3", 55)
        u.assert_called_once_with("conta3")
        tela.assert_called_once_with(55)
        lt.assert_called_once_with(55)

    def test_conferir_conta_silencioso_suprime_mensagem(self):
        self.arq_conta.write_text(json.dumps({"email": "c1@x.com", "org": "Org1", "plano": "pro"}))
        with patch.object(Q, "conta_logada", return_value={"email": "c2@x.com", "org": "Org2", "plano": "pro"}), \
                patch.object(Q, "ler_plano_auto", return_value=True), patch.object(N, "evento"), \
                patch.object(Q.threading, "Thread"):
            trocou = Q.conferir_conta(silencioso=True)
        self.assertTrue(trocou)
        N.enviar.assert_not_called()

    def test_falha_critica_continua_enviando_mensagem(self):
        CC.ler(criar=True)
        with patch.object(CC, "esgotada", return_value="teto"), \
                patch.object(CC, "usar", side_effect=self._mock_usar_simples(falhas=("conta2", "conta3"))), \
                patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(N, "evento"):
            res = CC.trocar_se_esgotada(datetime(2026, 11, 27, 10, 0))
        self.assertIsNone(res)
        N.enviar.assert_called_once()
        self.assertIn("IAs em pausa", N.enviar.call_args.args[0])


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

        # pisos_pela_subida: cada leitura com a 1ª subida >= 5 pp (são pisos; vale o maior; 0,15-0,10 < 0,05 no float)
        c2 = {
            "reset_semanal": "sab 13:00",
            "leituras_semana": [
                {"em": "2026-11-27T10:00:00", "pct": 0.10, "uso_robo": 1.0},
                {"em": "2026-11-27T11:00:00", "pct": 0.15, "uso_robo": 2.5},  # Δ=0.05 → piso 30
                {"em": "2026-11-27T13:00:00", "pct": 0.25, "uso_robo": 16.0}, # Δ=0.15 vs 1º (100), Δ=0.10 vs 2º (135)
            ],
        }
        pisos = Q.pisos_pela_subida(c2, datetime(2026, 11, 27, 14, 0))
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

    def test_le_plano_auto_e_registrar_consumo_gravam_conta_no_evento(self):
        CC.ler(criar=True)
        eventos = []
        with patch.object(Q, "ler_uso_pelo_claude_code", return_value={"ok": True, "sessao_pct": 0.1, "semana_pct": 0.2}), \
                patch.object(N, "evento", side_effect=lambda tipo, **kw: eventos.append((tipo, kw))):   # mesma assinatura do real
            Q.registrar_consumo(1.23, "minuciosa")
            Q.ler_plano_auto(forcar=True, depois="minuciosa", consumo=1.23)
        self.assertTrue(any(k.get("etapa") == "consumo" and k.get("conta") == "conta1" for _, k in eventos))
        self.assertTrue(any(k.get("etapa") == "leitura_auto" and k.get("conta") == "conta1" for _, k in eventos))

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
            Q.avisar_uso_claude(time.time() - 120, "minuciosa", 0.82, False)

            msg1 = N.enviar.call_args.args[0]
            self.assertIn("📊 <b>USO DAS IAs · ROTINA NOTURNA · ", msg1)
            self.assertIn("🧠 <b>Claude 2</b> · Opus · 5 h <i>sem dado</i> · semana <b>0,82 %</b>\n"
                          "🔢 1 chamada · 2,28 mi tokens ≈ US$ 0,82 · 2 min", msg1)
            self.assertIn("<b>26.18.000000224-7</b>\n📐 Projeto\n<b>Residencial Teste</b>", msg1)
            # 2026-12-10 (dono): só a IA usada, com o gasto da chamada; as demais contas saem do cartão.
            self.assertNotIn("Claude 1 ·", msg1)
            self.assertIn("🔄 ", msg1)

            # Segunda chamada no mesmo bloco, trocando para conta1 → edita com N.ENTRE_ITENS e 2 linhas de %
            d2 = CC.ler()
            d2["ativo"] = "conta1"
            CC._gravar(d2)
            AN.USO_MODELO.instrucao = "Argumento: 26.18.000000111-1"
            AN.USO_MODELO.nome = "sonnet"
            AN.TOKENS.ultimo = {"tk_entrada": 10_000, "tk_gravado": 0, "tk_lido": 490_000, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 60, "analise", 0.50, False)
            msg2 = N.editar.call_args.args[1]
            self.assertNotIn(N.ENTRE_ITENS, msg2)          # mesmo processo: aparece uma vez
            self.assertIn("🔢 1 chamada · 2,28 mi tokens ≈ US$ 0,82 · 2 min\n"
                          "🧠 <b>Claude 1</b> · Sonnet · 5 h <i>sem dado</i> · semana <b>0,50 %</b>\n"
                          "🔢 1 chamada · 500 mil tokens ≈ US$ 0,50 · 1 min", msg2)

            # Mudança de contexto (dom) → abre nova mensagem
            AN.TOKENS.ultimo = {"tk_entrada": 1000, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 30, "dom", 0.10, False)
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
                Q.avisar_uso_claude(time.time() - 10, "minuciosa", 0.1, False)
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
                Q.avisar_uso_claude(time.time() - 10, "analise", 0.05, False)
        self.assertEqual(2, N.enviar.call_count)
        self.assertEqual(9, N.editar.call_count)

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


class Pedido7AgendaReservaEPlanoDiaTests(_BasePlano):
    def test_noite_de_rotina_e_janelas_usam_dia_util_da_noite(self):
        # Simula ROTINA_HORA="22:00", ROTINA_FIM="06:00", ROTINA_DIAS=(6, 0, 1, 2, 3), PLANO_NOITE_AS="21:50"
        with patch.object(N, "ROTINA_HORA", "22:00"), patch.object(N, "ROTINA_FIM", "06:00"), \
                patch.object(N, "RETA_FINAL_H", 15), \
                patch.object(N, "ROTINA_DIAS", (6, 0, 1, 2, 3)), \
                patch.object(N, "dia_util_da_noite", create=True, side_effect=lambda d: d + timedelta(days=1)), \
                patch.object(N, "dia_com_expediente", side_effect=lambda d: d.weekday() < 5):
            # Domingo 29/11 às 21:55 → serve segunda 30/11 (dia útil!) → permitido
            domingo = datetime(2026, 11, 29, 21, 55)
            self.assertEqual(date(2026, 11, 29), Q.noite_de_rotina(domingo, "21:50"))

            # Sexta 27/11 às 21:55 → sexta não está em ROTINA_DIAS → None
            sexta = datetime(2026, 11, 27, 21, 55)
            self.assertIsNone(Q.noite_de_rotina(sexta, "21:50"))

            # janelas_noturnas_ate_reset: entre dom 29/11 10:00 e qua 02/12 10:00 (RETA_FINAL_H=15 → qua 10h - 15h = ter 19h):
            # noites de dom 29/11 (22h-06h = 8h -> 1 janela + 3h>=0.75 = 2 janelas) e seg 30/11 (2 janelas);
            # ter 01/12 22h >= ter 19h? Não, ini=ter 22h > inicio_reta_final, mas como reset é qua 10h, 22h->06h (ou até 10h).
            c = {"reset_semanal": "qua 10:00"}
            n_j = Q.janelas_noturnas_ate_reset(datetime(2026, 11, 27, 10, 0), c)
            # Sex 27 e Sáb 28 são ignorados; só dom 29, seg 30 e ter 01 entram
            self.assertIsNotNone(n_j)
            self.assertLessEqual(n_j, 6)

    def test_cota_permite_so_limite_real_respeita_reserva_da_manha(self):
        # Janela 04:00–09:00 (passa das 08:00); cap=10, usado=35% (0.35), previsto=1.0 (+10% = 45% > 40% com reserva 60%)
        self.arq_cota.write_text(json.dumps({
            "inicio": "2026-11-27T04:00",
            "fim": "2026-11-27T09:00",
            "obs_janela": [10.0],
            "obs_semana": [100.0],
            "reset_semanal": "sab 13:00",
            "leituras_janela": [{"em": "2026-11-27T05:00:00", "pct": 0.35, "fim": "2026-11-27T09:00", "uso_robo": 3.5}],
        }))
        madrugada = datetime(2026, 11, 27, 5, 30)
        with patch.object(N, "ROTINA_HORA", "22:00"), patch.object(N, "ROTINA_FIM", "06:00"), \
                patch.object(N, "COTA_LIVRE_AS", "08:00"), patch.object(N, "COTA_LIVRE_FRACAO", 0.60), \
                patch.object(AN, "rotina_estendida", return_value=None):
            # Com so_limite_real=True e regra_manha=True: barra pela reserva da manhã!
            pode, motivo = Q.cota_permite(madrugada, previsto=1.0, regra_manha=True, so_limite_real=True)
            self.assertFalse(pode)
            self.assertIn("08:00", motivo)

            # Com regra_manha=False (pedido manual direto): libera
            pode_m, _ = Q.cota_permite(madrugada, previsto=1.0, regra_manha=False, so_limite_real=True)
            self.assertTrue(pode_m)

            # Com uso menor (20% + 10% = 30% <= 40%), mesmo com janela em 85%? Aqui só testamos folga da manhã:
            self.arq_cota.write_text(json.dumps({
                "inicio": "2026-11-27T04:00", "fim": "2026-11-27T09:00",
                "obs_janela": [10.0], "reset_semanal": "sab 13:00",
                "leituras_janela": [{"em": "2026-11-27T05:00:00", "pct": 0.20, "fim": "2026-11-27T09:00", "uso_robo": 2.0}],
            }))
            pode_ok, _ = Q.cota_permite(madrugada, previsto=1.0, regra_manha=True, so_limite_real=True)
            self.assertTrue(pode_ok)

    def test_plano_dia_escolhe_conta_com_mais_folga_5h_silencioso(self):
        d = CC.ler(criar=True)
        d["uso"] = {
            "conta1": {"sessao_pct": 0.45, "sessao_reinicia": "2026-11-27T10:00",
                       "semana_pct": 0.20, "semana_reinicia": "2026-12-01T10:00",
                       "lido_em": "2026-11-27T07:55:00", "email": "c1@x.com", "org": "Org1"},
            "conta2": {"sessao_pct": 0.10, "sessao_reinicia": "2026-11-27T12:00",
                       "semana_pct": 0.50, "semana_reinicia": "2026-11-30T10:00",
                       "lido_em": "2026-11-27T07:55:00", "email": "c2@x.com", "org": "Org2"},
            "conta3": {"sessao_pct": 0.80, "sessao_reinicia": "2026-11-27T09:00",
                       "semana_pct": 0.10, "semana_reinicia": "2026-12-02T10:00",
                       "lido_em": "2026-11-27T07:55:00", "email": "c3@x.com", "org": "Org3"},
        }
        CC._gravar(d)

        def usar(pid, por=""):
            reg = CC.ler()
            reg["ativo"] = pid
            CC._gravar(reg)
            return True, ""

        with patch.object(N, "PLANO_DIA_AS", "07:55", create=True), \
                patch.object(CC, "usar", side_effect=usar), \
                patch.object(CC, "atualizar_leituras"), \
                patch.object(CC, "_bloqueada_salva", return_value=False), \
                patch.object(N, "evento"):
            CC.plano_dia_relogio(datetime(2026, 11, 27, 7, 56))
        self.assertEqual("conta2", CC.ativo())
        self.assertEqual("2026-11-27", CC.ler()["dia"]["data"])
        self.assertEqual("plano do dia", CC.ler()["trocas"][-1]["por"])
        N.enviar.assert_not_called()


class Revisao2026112707Neon(_BasePlano):
    """2026-11-27.7: pontos do Neon (revisão do plano) aceitos pelo dono."""

    def test_virada_que_falha_nao_rele_todas_a_cada_10_min(self):
        d = CC.ler(criar=True)
        d["uso"] = {"conta1": {"sessao_pct": 0.5, "sessao_reinicia": "2026-11-27T14:00", "lido_em": "2026-11-27T13:00:00"}}
        CC._gravar(d)
        with patch.object(CC, "ler_todas", return_value=True) as lt, patch.object(N, "evento"):
            self.assertTrue(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 1, 10)))
            CC._ultima_virada_lida = 0.0                 # passou o cooldown geral; a leitura não avançou
            self.assertFalse(CC.virada_5h_relogio(datetime(2026, 11, 27, 14, 12, 0)))
        self.assertEqual(1, lt.call_count)

    def test_plano_dia_conta_que_vira_as_8_como_zerada(self):
        d = CC.ler(criar=True)
        d["uso"] = {
            "conta1": {"sessao_pct": 0.35, "sessao_reinicia": "2026-11-27T11:00", "semana_pct": 0.2,
                       "semana_reinicia": "2026-12-01T10:00", "lido_em": "2026-11-27T07:55:00",
                       "email": "c1@x.com", "org": "Org1"},
            "conta2": {"sessao_pct": 0.85, "sessao_reinicia": "2026-11-27T08:00", "semana_pct": 0.2,
                       "semana_reinicia": "2026-12-01T10:00", "lido_em": "2026-11-27T07:55:00",
                       "email": "c2@x.com", "org": "Org2"},
        }
        CC._gravar(d)

        def usar(pid, por=""):
            reg = CC.ler()
            reg["ativo"] = pid
            CC._gravar(reg)
            return True, ""
        with patch.object(CC, "usar", side_effect=usar), patch.object(CC, "atualizar_leituras"), \
                patch.object(CC, "_bloqueada_salva", return_value=False), patch.object(N, "evento"):
            CC.plano_dia(datetime(2026, 11, 27, 7, 55), ler_agora=False)
        self.assertEqual("conta2", CC.ativo())

    def test_vai_e_vem_avisa_uma_vez(self):
        CC.ler(criar=True)
        t0 = datetime(2026, 11, 27, 3, 0)
        for i, (de, para) in enumerate((("conta1", "conta2"), ("conta2", "conta3"), ("conta3", "conta1"),
                                        ("conta1", "conta2"))):
            CC._registrar_troca(de, para, motivo="x", agora=t0 + timedelta(minutes=5 * i))
        self.assertEqual(1, N.enviar.call_count)
        self.assertIn("Modo anterior do Claude", N.enviar.call_args.args[0])

    def test_tolerancia_das_8_na_regra_da_manha(self):
        self.assertEqual(15, N.COTA_LIVRE_TOLERANCIA_MIN)


class Agrupado2026112709(_BasePlano):
    def test_leitura_em_varias_chamadas_vira_uma_linha_por_conta(self):
        d = CC.ler(criar=True)
        d["ativo"] = "conta3"
        CC._gravar(d)
        self.arq_cota.write_text(json.dumps({"obs_semana": [100.0]}))
        for custo, tk in ((0.42, 50_000), (0.20, 23_000), (0.11, 12_000)):
            AN.USO_MODELO.instrucao, AN.USO_MODELO.nome = "", "opus"
            AN.TOKENS.ultimo = {"tk_entrada": tk, "tk_gravado": 0, "tk_lido": 0, "tk_saida": 0}
            Q.avisar_uso_claude(time.time() - 15, "dom", custo, False)
        txt = N.editar.call_args.args[1]
        self.assertEqual(1, N.enviar.call_count)
        self.assertEqual(1, txt.count("📰 <b>Diário Oficial</b>"))
        self.assertIn("3 chamadas", txt)
        self.assertIn("85 mil tokens", txt)
        self.assertNotIn(N.ENTRE_ITENS + "📰", txt)
        d = CC.ler()
        d["ativo"] = "conta1"                          # passou para outra conta no meio: linha separada
        CC._gravar(d)
        Q.avisar_uso_claude(time.time() - 15, "dom", 0.10, False)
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

    def test_conta_livre_vence(self):
        d = CC.ler(criar=True)
        d["restricoes"] = {"conta1": {"ate": "2026-11-29T20:00", "livre": True}}
        CC._gravar(d)
        self.assertTrue(CC.livre("conta1", datetime(2026, 11, 28, 20, 0)))
        self.assertFalse(CC.livre("conta1", datetime(2026, 11, 29, 20, 1)))
        self.assertFalse(CC.livre("conta2", datetime(2026, 11, 28, 20, 0)))

    def test_aprofundar_todas_respeita_regra_da_conta(self):
        d = CC.ler(criar=True)
        d["restricoes"] = {CC.ativo(): {"ate": "2099-01-01T00:00", "sessao_max": 0.40}}
        d["uso"] = {CC.ativo(): {"sessao_pct": 0.61, "sessao_reinicia": "2099-01-01T00:00"}}
        CC._gravar(d)
        self.assertIn("40 %", CC.esgotada(so_limite_real=True))
        with patch.object(CC, "trocar_se_esgotada", return_value=None) as trocar, \
                patch.object(CC, "ler_uso") as reler:
            self.assertFalse(RT._cota_minuciosa_de_fundo("continua"))
            trocar.assert_called_once()
            reler.assert_called_once()           # sem lido_em: relê antes de conferir a regra
        self.assertIn("40 %", RT.MINUC["situacao"])
        with patch.object(CC, "trocar_se_esgotada", return_value="conta2"), patch.object(CC, "ler_uso"):
            self.assertTrue(RT._cota_minuciosa_de_fundo("continua"))

    def test_aprofundar_todas_rele_uso_antigo(self):
        # 29/11: a leitura de 13:31 (68 %) liberou a profunda de 13:38 com a conta já em 77 %
        d = CC.ler(criar=True)
        pid = CC.ativo()
        d["restricoes"] = {pid: {"ate": "2099-01-01T00:00", "sessao_max": 0.70}}
        d["uso"] = {pid: {"sessao_pct": 0.68, "sessao_reinicia": "2099-01-01T00:00", "lido_em": "2026-11-29T13:31:15"}}
        CC._gravar(d)

        def nova(p):
            u = CC.ler()
            u["uso"][p].update(sessao_pct=0.77, lido_em=datetime.now().isoformat(timespec="seconds"))
            CC._gravar(u)
        with patch.object(CC, "ler_uso", side_effect=nova) as reler, \
                patch.object(CC, "trocar_se_esgotada", return_value=None):
            self.assertFalse(RT._cota_minuciosa_de_fundo("continua"))
            reler.assert_called_once_with(pid)
        self.assertIn("70 %", RT.MINUC["situacao"])
        self.assertFalse(RT._leitura_velha_com_teto(pid))   # leitura recente: não relê


if __name__ == "__main__":
    unittest.main()
