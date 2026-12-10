import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from jasei import analise as AN, antigravity as AG, contas_claude as CC, cota_claude as Q, nucleo as N

NUMERO = "26.18.000000001-1"


class TodasIAsRotulos(unittest.TestCase):
    def test_rotulo_identifica_conta_e_modelo(self):
        with patch.object(AG, "_modelos_codex", return_value=[]):
            self.assertEqual(CC.rotulo_ia("agy", "Gemini 4 Hydrogen (XHigh)"), "Gemini 1 · Hydrogen")
            self.assertEqual(CC.rotulo_ia("codex2", "gpt-6.2-astra"), "Codex 2 · gpt-6.2-astra")
            self.assertEqual(CC.rotulo_ia("conta3", "opus"), "Claude 3 · Opus")

    def test_minuciosa_mostra_gemini_no_painel_e_no_cartao(self):
        registro = {
            "perfis": [{"id": pid} for pid, _ in CC.PADRAO],
            "ativo": "conta2",
            "gemini_desligadas": ["codex2"],
            "uso": {
                "agy": {"sessao_pct": 0.31, "semana_pct": 0.48},
                "codex": {"sessao_pct": 0.05, "semana_pct": 0.21},
            },
        }
        proc = Mock(returncode=0)
        proc.communicate.return_value = ("Análise gravada.", None)
        proc.poll.return_value = 0
        painel = Mock()
        cabecalho = '<a href="https://exemplo.test/sei">26.18.000000001-1</a>\n<b>Empreendimento</b>'
        with (
            tempfile.TemporaryDirectory() as tmp,
            N.usar_tarefa(N.Tarefa()),
            patch.object(CC, "ler", return_value=registro),
            patch.object(CC, "ativo", return_value="conta2"),
            patch.object(AG, "disponivel", return_value=True),
            patch.object(AG, "preparar_area", return_value=Path(tmp)),
            patch.object(AG, "pedido", return_value="pedido"),
            patch.object(AG, "comando", return_value=["simulado"]),
            patch.object(AG.ADM, "chamada", return_value=nullcontext()),
            patch.object(AG.subprocess, "Popen", return_value=proc),
            patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
            patch.object(N, "evento"),
            patch.object(N, "modulo_resumo", return_value=Mock(identificacao_processo=Mock(return_value=cabecalho))),
            patch.object(N, "enviar", return_value=42) as enviar,
            patch.object(Q, "AVISO_CLAUDE", {"msg": None}),
        ):
            codigo, _, _ = AG.rodar(NUMERO, Path(tmp), "analisar-minucioso.md", painel=painel,
                                    conta="agy", modelo_pedido="Gemini 4 Hydrogen (XHigh)")
        self.assertEqual(codigo, 0)
        painel.atualizar.assert_called_once_with(
            etapa="🧠 Gemini 1 · Hydrogen está lendo os documentos e as normas", forcar=True,
        )
        cartao = enviar.call_args.args[0]
        self.assertIn("📊 <b>USO DAS IAs ·", cartao)
        self.assertIn(cabecalho, cartao)
        self.assertIn("análise aprofundada · Gemini 1 · Hydrogen", cartao)
        # 2026-12-10 (dono): o rodapé mostra só a IA usada e o gasto dela; o Gemini não informa tokens nem uso.
        rodape = cartao.split("🔑 <b>IA USADA</b>\n", 1)[1]
        self.assertEqual(rodape, "Gemini 1 · Hydrogen · 5 h ? · semana ? · tokens ? · valor ?")
        self.assertNotIn("✅", cartao)

    def test_cartao_codex_exibe_tokens_e_consumo_medido(self):
        antes = {"semana_reinicia": "2099-01-02T08:00", "semana_pct": 0.20, "lido_em": "2099-01-01T08:00"}
        depois = dict(antes, semana_pct=0.211, lido_em="2099-01-01T08:06")
        consumo = AG._consumo_semanal(antes, depois)
        self.assertIsNone(AG._consumo_semanal(antes, dict(depois, semana_reinicia="2099-01-09T08:00")))
        with (
            patch.object(AG, "_modelos_codex", return_value=[]),
            patch.object(Q, "AVISO_CLAUDE", {"msg": None}),
            patch.object(Q, "_usd_por_token", return_value=1e-6),
            patch.object(N, "enviar", return_value=42) as enviar,
        ):
            Q.avisar_uso_ia(time.time() - 360, "minuciosa", "codex2", "gpt-6.2-astra",
                            {"tk_entrada": 900_000, "tk_lido": 1_000_000, "tk_saida": 10_000},
                            False, custo=consumo, janela=0.02)
        cartao = enviar.call_args.args[0]
        self.assertIn("análise aprofundada · Codex 2 · gpt-6.2-astra · 6 min", cartao)
        self.assertIn("🔢 1 chamada · 1,91 mi tokens", cartao)
        self.assertIn("🔑 <b>IA USADA</b>\nCodex 2 · gpt-6.2-astra · 5 h 2,0 % · semana 1,1 % · 1,91 mi tokens"
                      " · ≈ US$ 1,91", cartao)
        self.assertEqual("gemini-4-neon", Q._chave_preco("Gemini 4 Neon (High)"))

    def test_painel_claude_usa_perfil_ativo_e_modelo_da_chamada(self):
        proc = Mock(returncode=0)
        proc.communicate.return_value = ('{"result":"ok"}', None)
        painel = Mock(etapa="🧠 A IA está redigindo o texto…")
        AN.USO_MODELO.conta = ""   # ambiente_claude (simulado aqui) é quem grava a conta da chamada
        with (
            N.usar_tarefa(N.Tarefa()),
            patch.object(CC, "ativo", return_value="conta3"),
            patch.object(AN, "ambiente_claude", return_value={}),
            patch.object(AN, "achar_claude", return_value="simulado"),
            patch.object(AN, "_negacoes_analise", return_value=[]),
            patch.object(AN, "argumentos_perfil_claude", return_value=[]),
            patch.object(AN.subprocess, "Popen", return_value=proc),
        ):
            codigo, _, _ = AN._executar_claude("Redija o texto", painel, N.tarefa_atual(), modelo="sonnet")
        self.assertEqual(codigo, 0)
        painel.atualizar.assert_called_once_with(
            etapa="🧠 Claude 3 · Sonnet está redigindo o texto…", forcar=True,
        )
