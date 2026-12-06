import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from jasei import antigravity as AG, contas_claude as CC
from unittest.mock import patch

import sei_bot
from jasei import comandos as CM, cota_claude as Q, nucleo as N, rotinas as RT


class CotaPrivada(TestCase):
    def test_status_servidor_oculta_contas_e_uso(self):
        with (patch.object(CM.US, "nivel_de", return_value="servidor"),
              patch.object(CM.US, "permitido", return_value=False),
              patch.object(CM.AG, "EM_USO", {"agy2", "codex"}),
              patch.object(CM, "trabalhos_ativos", return_value={"t": ("Tarefa", "70% conta@email", None)}),
              patch.object(CM, "pasta_mais_recente", return_value=None),
              patch.object(CM, "fundo_pausado_ate", return_value=0),
              patch.object(CM.SC, "chrome_na_porta", return_value=False),
              patch.object(CM.D, "linha_dom_status", return_value=[]),
              patch.object(CM.FP, "linhas", return_value=[]),
              patch.object(N, "modulo_resumo", return_value=SimpleNamespace()),
              patch.object(Q, "ler_cota", return_value={}),
              patch.object(Q, "cota_permite", return_value=(False, "teto 70% de conta@email")),
              patch.object(Q, "horario_para_tentar", return_value=None),
              patch.object(N, "enviar") as enviar):
            CM.cmd_status()
        texto = enviar.call_args.args[0]
        self.assertIn("Uma análise de IA em andamento", texto)
        self.assertIn("Atingimos o limite de uso das IAs", texto)
        for privado in ("%", "conta@email", "Gemini", "Codex", "teto"):
            self.assertNotIn(privado, str(enviar.call_args))

    def test_virada_mais_proxima_das_contas_que_podem_rodar(self):
        agora = datetime(2026, 12, 5, 10)
        contas = {"ativo": "conta1", "auto": True, "perfis": [
            {"id": f"conta{i}"} for i in range(1, 5)], "gemini_desligadas": ["conta3"],
            "uso": {
                "conta1": {"sessao_pct": 1.0, "sessao_reinicia": "2026-12-05T10:10",
                           "semana_pct": 1.0, "semana_reinicia": "2026-12-06T09:00"},
                "conta2": {"sessao_pct": 1.0, "sessao_reinicia": "2026-12-05T11:00"},
                "conta3": {"sessao_pct": 1.0, "sessao_reinicia": "2026-12-05T10:05"},
                "conta4": {"sessao_pct": 1.0, "sessao_reinicia": "2026-12-05T10:08"},
            }}
        with (patch.object(Q.CC, "ler", return_value=contas),
              patch.object(Q.CC, "identidade", return_value={"email": "teste@example.org"}),
              patch.object(Q.CC, "restricao", side_effect=lambda pid, _: "só à noite" if pid == "conta4" else ""),
              patch.object(Q.CC, "_cota_salva", return_value={})):
            self.assertEqual(Q.horario_para_tentar(agora), datetime(2026, 12, 5, 11, 5))
            self.assertIn("às <b>11:05</b>.", Q.aviso_limite_usuario(agora))
            contas["uso"].clear()
            self.assertEqual(Q.aviso_limite_usuario(agora),
                             "⏳ Atingimos o limite de uso das IAs. Tente novamente mais tarde.")

    def test_explicar_claude_por_nivel(self):
        for saida in ("COTA_RESERVADA: conta 1 no teto semanal (80%)", "You hit your usage limit"):
            with self.subTest(saida=saida), patch.object(Q, "aviso_limite_usuario", return_value="aviso padrão"):
                with patch.object(Q.US, "nivel_de", return_value="diretor"):
                    self.assertEqual(Q.explicar_claude(1, saida), "aviso padrão")
                with patch.object(Q.US, "nivel_de", return_value="admin"):
                    self.assertIn("Claude", Q.explicar_claude(1, saida))


class ResumoDaNoite(TestCase):
    def test_resume_eventos_e_divide_sem_cortar_cartoes(self):
        inicio = "2026-12-05T00:00:00"
        fim = datetime(2026, 12, 5, 7)
        eventos = [
            dict(t=inicio, tipo="rotina", etapa="inicio", resumo_por_conta=True),
            dict(t="2026-12-05T01:00:00", tipo="claude", conta="conta1"),
            dict(t="2026-12-05T02:00:00", tipo="chamada_ia", conta="agy2"),
            dict(t="2026-12-05T03:00:00", tipo="chamada_ia", conta="codex"),
            dict(t="2026-12-05T04:00:00", tipo="conta_claude", etapa="usar", de="conta1", para="conta2",
                 por="ordem da noite"),
            dict(t="2026-12-05T08:00:00", tipo="chamada_ia", conta="agy2"),
        ]
        for i in range(60):
            eventos.append(dict(t="2026-12-05T05:00:00", tipo="analise_noite", processo=f"26.18.{i:09d}-0",
                                unidade="GERCON", conta=("conta1", "agy2", "codex")[i % 3],
                                analise=("triagem", "completa", "aprofundada", "continuação")[i % 4],
                                resultado=("ok", "parcial", "erro")[i % 3]))
        with TemporaryDirectory() as pasta:
            log = Path(pasta) / "eventos.jsonl"
            log.write_text("linha incompleta\n" + "\n".join(map(json.dumps, eventos)), encoding="utf-8")
            lidos = RT.eventos_da_noite(inicio, fim.isoformat(), log)
        registro = {"perfis": [{"id": "conta1"}], "uso": {"conta1": {"sessao_pct": 0.4, "semana_pct": 0.5}}}
        with (patch.object(N, "com_assunto", side_effect=lambda numero, **_: numero + " - Projeto & drenagem"),
              patch.object(CC, "identidade", return_value={"email": "<login>"}),
              patch.object(AG, "identidade", return_value={"email": "<login>"})):
            partes = RT.montar_resumo_noite(inicio, fim, lidos, registro, {"conta1": {"sessao_pct": 0.1}},
                                           saidas=8, problemas=2, fila=3, manutencao="<b>Autodiagnóstico</b>")
        self.assertGreater(len(partes), 3)
        self.assertTrue(all(len(parte) <= 4000 and N._tags_fechadas(parte) for parte in partes))
        texto = "\n".join(partes)
        for trecho in ("Análises registradas: 60", "Concluídas: 20", "10 % → 40 %", "não lido → 50 %",
                       "Gemini 2</b>\nLogin: &lt;login&gt;", "<code>26.18.000000000-0</code>\n\nProjeto &amp; drenagem",
                       "Unidade: GERCON", "Resultado: Parcial"):
            self.assertIn(trecho, texto)
        self.assertIn("Autodiagnóstico", partes[-1])

    def test_rotina_entrega_botoes_so_na_ultima_mensagem_ao_admin(self):
        pasta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(N, "BASE", pasta))
        self.enterContext(patch.object(N, "PASTA_LOGS", pasta))
        self.enterContext(patch.object(N, "api", side_effect=AssertionError("Telegram")))
        with (patch.dict(RT.ROTINA, em_curso=True, ultima="noite 2026-12-05", inicio="2026-12-05T22:00:00"),
              patch.object(RT, "ocupar_na_rotina", return_value=True),
              patch.object(RT, "aprofundar_ate_o_fim", return_value=(1, 2)),
              patch.object(RT.PZ, "conferir_pontos_da_noite"),
              patch.object(RT, "gravar_rotina"),
              patch.object(RT, "eventos_da_noite", return_value=[]),
              patch.object(RT, "ler_uso_inicio_noite", return_value={}),
              patch.object(RT, "ler_uso_de_todas") as ler_todas,
              patch.object(RT.CC, "ler", return_value={}),
              patch.object(RT, "manutencao_da_rotina", return_value="Manutenção"),
              patch.object(RT, "montar_resumo_noite", return_value=["Contas", "Análises", "Manutenção"]) as montar,
              patch.object(Q, "ler_cota", return_value={}),
              patch.object(Q, "inicio_da_semana", return_value=None),
              patch.object(Q, "fundo_permite", return_value=(True, "")),
              patch.object(N, "ATUAL", type(N.ATUAL)()),
              patch.object(N, "tarefa", N.Tarefa()),
              patch.object(N, "Painel"),
              patch.object(N, "evento"),
              patch.dict(N.KILL, ativo=False),
              patch.object(N, "enviar", return_value=1) as enviar):
            RT.rotina_continuar(pular_saidas=True)
            enviar.assert_not_called()
            RT.ROTINA["em_curso"] = False
            RT.uso_noite_relogio(datetime(2026, 12, 6, 8))
        self.assertEqual(montar.call_args.kwargs["fila"], 1)
        ler_todas.assert_called_once()         # todas as contas lidas no fim da noite
        chamadas = enviar.call_args_list
        self.assertEqual([c.args[0] for c in chamadas], ["Contas", "Análises", "Manutenção"])
        self.assertTrue(all(c.kwargs["chat"] == N.CHAT_ID for c in chamadas))
        self.assertTrue(all(c.kwargs["botoes"] is None for c in chamadas[:-1]))
        linhas = chamadas[-1].kwargs["botoes"]["inline_keyboard"]
        self.assertEqual([b["text"] for linha in linhas for b in linha],
                         ["📋 Novidades", "🔎 Revisões", "📋 Registro", "📥 Caixa", "🏠 Início"])
        self.assertTrue(all(len(linha) <= 2 for linha in linhas))


class ModeloDaMinuciosa(TestCase):
    def test_nao_depende_de_variaveis_da_analise(self):
        # 05/12: a marcação "continuação" foi parar dentro de modelo_da_minuciosa e quebrava toda aprofundada
        from jasei import analise as AN
        with patch.object(AN.CC, "modelo_fixo", return_value="sonnet"):
            self.assertEqual(AN.modelo_da_minuciosa("26.18.000000000-0"), "sonnet")
