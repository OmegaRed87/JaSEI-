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
            patch.object(AG.subprocess, "Popen", return_value=proc),
            patch.object(N, "vez_do_claude", return_value=nullcontext(True)),
            patch.object(N, "evento"),
            patch.object(N, "modulo_resumo", return_value=Mock(identificacao_processo=Mock(return_value=cabecalho))),
            patch.object(N, "enviar", return_value=42) as enviar,
            patch.object(Q, "AVISO_CLAUDE", {"msg": None}),
        ):
            codigo, _, _ = AG.rodar(NUMERO, Path(tmp), "analisar-minucioso.md", painel=painel,
                                    conta="agy", modelo_pedido="Gemini 4 Hydrogen (XHigh)",
                                    decisao_piloto=dict(conta='agy', id_cli='Gemini 4 Hydrogen (XHigh)', _simulada=True))
        self.assertEqual(codigo, 0)
        painel.atualizar.assert_called_once_with(
            etapa="🧠 Gemini 1 · Hydrogen está lendo os documentos e as normas", forcar=True,
        )
        cartao = enviar.call_args.args[0]
        self.assertIn("📊 <b>USO DAS IAs ·", cartao)
        self.assertIn(cabecalho, cartao)
        # 2026-12-10 (dono): o rodapé mostra só a IA usada e o gasto dela; o Gemini não informa tokens nem uso.
        self.assertIn("🧠 <b>Gemini 1</b> · Hydrogen · 5 h <i>sem dado</i> · semana <i>sem dado</i>\n"
                      "🔢 1 chamada · <i>tokens e valor não informados</i> · ", cartao)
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
        self.assertIn("🧠 <b>Codex 2</b> · gpt-6.2-astra · 5 h <b>2,0 %</b> · semana <b>1,1 %</b>\n"
                      "🔢 1 chamada · 1,91 mi tokens ≈ US$ 1,91 · 6 min", cartao)
        self.assertEqual("gemini-4-neon", Q._chave_preco("Gemini 4 Neon (High)"))

    def test_painel_claude_usa_perfil_e_modelo_da_oferta(self):
        proc = Mock(returncode=0)
        proc.communicate.return_value = ('{"result":"ok"}', None)
        painel = Mock(etapa="🧠 A IA está redigindo o texto…")
        AN.USO_MODELO.conta = "conta3"
        with (
            N.usar_tarefa(N.Tarefa()),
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


class DoQueSeTrata(unittest.TestCase):
    """13/12/2026 (dono): o cartão de uso diz em uma linha do que se trata."""

    def test_linha_por_contexto(self):
        prof = [{"tipo": "minuciosa"}]
        self.assertEqual(Q._do_que_se_trata("AUTOMÁTICA", prof),
                         "🔬 Aprofundadas automáticas, dentro dos limites de cota")
        self.assertIn("triagem", Q._do_que_se_trata("AUTOMÁTICA", [{"tipo": "triagem"}, {"tipo": "minuciosa"}]))
        self.assertTrue(Q._do_que_se_trata("ROTINA NOTURNA", [{"tipo": "analise"}]).startswith("🌙 Rotina da noite"))
        self.assertTrue(Q._do_que_se_trata("PEDIDO DE MARIA", [{"tipo": "pergunta"}]).startswith("🙋"))
        self.assertEqual(Q._do_que_se_trata("DIÁRIO OFICIAL", [{"tipo": "dom"}]), "")


if __name__ == "__main__":
    unittest.main()
