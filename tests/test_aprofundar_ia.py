import json
import tempfile
import unittest
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import sei_resumo
from jasei import analise as AN, antigravity as AG, contas_claude as CC
from jasei import comandos as CM, nucleo as N, roteador as RO, usuarios as US

NUMERO = "26.18.000000001-1"
DIGITOS = "26180000000011"
ROTEIRO = "analisar-minucioso.md"
GEMINI = "Gemini 4 Neon (High)"


class AprofundarIATests(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        arq = self.raiz / "contas_claude.json"
        self.registro = {
            "perfis": [{"id": f"conta{i}"} for i in range(1, 4)], "ativo": "conta1",
            "gemini_desligadas": ["conta2"], "modelos": {"agy": "Gemini 4 Hydrogen (XHigh)"},
            "modelos_disp": {"agy": [GEMINI]}, "uso": {},
        }
        arq.write_text(json.dumps(self.registro), encoding="utf-8")
        self.enterContext(patch.object(CC, "arq", return_value=arq))
        self.enterContext(patch.object(AG, "_cotas", return_value={}))
        self.enterContext(patch.object(AG, "CODEX_SESSOES", self.raiz / "sessoes"))
        self.enterContext(patch.object(AN, "MODELOS_APROFUNDAR", []))
        self.enterContext(patch.object(N, "ATUAL", type(N.ATUAL)()))
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.enterContext(N.usar_tarefa(N.Tarefa()))

    def clicar(self, dado):
        RO.tratar_botao({"id": "1", "data": dado, "message": {"chat": {"id": 42}, "message_id": 1}})

    def preparar_roteador(self, nivel):
        self.enterContext(patch.object(N, "api"))
        self.enterContext(patch.object(N, "registrar"))
        self.enterContext(patch.object(AN.RT, "avisar_rotina_em_curso"))
        self.enterContext(patch.object(US, "nivel_de", return_value=nivel))
        self.enterContext(patch.object(US, "sem_caixa", return_value=False))
        self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        return self.enterContext(patch.object(N, "enviar"))

    def botoes_enviados(self, enviar):
        botoes = [b for linha in enviar.call_args.kwargs["botoes"]["inline_keyboard"] for b in linha]
        for b in botoes:
            self.assertLessEqual(len(b["text"]), 20)
            self.assertLessEqual(len(b["callback_data"].encode()), 64)
        return botoes


    def test_esforcos_e_aprovacao_do_pedido_definido(self):
        enviar = self.preparar_roteador("servidor")
        with patch.object(AG, "modelos_disponiveis", return_value=[]), \
                patch.object(N, "em_thread", side_effect=lambda alvo, *args: alvo(*args)), \
                patch.object(US, "pedir_aprovacao") as aprovar, patch.object(AN, "analise_minuciosa") as analisar:
            self.clicar(f"aq:{DIGITOS}")
            self.clicar(self.botoes_enviados(enviar)[0]["callback_data"])
            botoes = self.botoes_enviados(enviar)
            self.assertEqual([b["text"] for b in botoes], ["Padrão", "Baixo", "Médio", "Alto", "Muito alto", "Máximo"])
            aprovar.assert_not_called()
            maximo = botoes[-1]["callback_data"]
            self.clicar(maximo)
            aprovar.assert_called_once_with(42, botao=maximo)
            analisar.assert_not_called()
            self.assertIn("Claude Opus (Conta 1 · esforço máximo)", US.descrever_acao(maximo))
            N.ATUAL.aprovado = True
            self.clicar(maximo)
            analisar.assert_called_once_with(DIGITOS, pedido_ia=dict(conta="claude", slot="conta1", modelo="opus",
                                                                     esforco="max"))
        for acao in ("aq", "aqm", "aqe"):
            self.assertEqual(US.permitido("observador", botao=f"{acao}:{DIGITOS}"),
                             US.permitido("observador", botao=f"ao:{DIGITOS}"))


    def test_comando_claude_e_esforco_padrao(self):
        pedido = dict(conta="claude", slot="conta1", modelo="sonnet", esforco="xhigh")
        with patch.object(AN, "achar_claude", return_value="/falso/claude"), \
                patch.object(AN, "argumentos_perfil_claude", return_value=[]), \
                patch.object(CC, "ler", return_value={"perfis": []}):
            for esforco in ("xhigh", None):
                with self.subTest(esforco=esforco), AN.usar_claude_pedido(dict(pedido, esforco=esforco, piloto={"id_cli": "sonnet"})):
                    cmd = AN.comando_claude("Faça a análise minuciosa", modelo="sonnet")
                    self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")
                    if esforco:
                        self.assertEqual(cmd[cmd.index("--effort") + 1], esforco)
                    else:
                        self.assertNotIn("--effort", cmd)

    def test_comando_codex(self):
        with patch.dict(AG.CONTAS["codex"], estado_cli=self.raiz / "estado-codex"), \
                patch.object(AG, "CODEX_SESSOES", self.raiz / "sessoes"):
            cmd = AG.comando("codex", self.raiz, "pedido", 60, modelo_pedido="outro-modelo", esforco="high")
            self.assertEqual(cmd[cmd.index("-m") + 1], "outro-modelo")
            self.assertIn('model_reasoning_effort="high"', cmd)
            self.assertNotIn('model_reasoning_effort="high"', AG.comando("codex", self.raiz, "pedido", 60))




    def test_carimbo_claude_e_cartao(self):
        arq = self.raiz / "analise.json"
        arq.write_text('{"pedido":"x","profundidade":"minuciosa","motor":"agy","modelo":"antigo"}')
        pedido = dict(conta="claude", slot="conta1", modelo="opus", esforco="max")
        with patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN.USO_MODELO, "nome", "", create=True):
            AN.carimbar_arquivo(arq, profunda=False, pedido_ia=pedido)
        gravada = json.loads(arq.read_text())
        self.assertEqual(gravada["motor"], "conta1")
        self.assertEqual((gravada["modelo"], gravada["esforco"]), ("opus", "max"))
        gravada["analisado_em"] = "2026-12-04 14:00"
        reg = {"numero": NUMERO, "em_caixa": True, "documentos": []}
        for campos, rotulo in (({}, "Claude 1 · Opus · esforço máximo"),
                               (dict(motor="codex", modelo="gpt-6.2-sol", esforco="high"), "Codex 1 · GPT-6.2-Sol · esforço alto"),
                               (dict(motor="agy", modelo=GEMINI, esforco=None), "Gemini 1 · Neon"),
                               (dict(motor="agy", modelo="Claude Sonnet (Thinking)", esforco=None), "Gemini 1 · Claude Sonnet (Thinking)")):
            with patch.object(sei_resumo, "carregar", return_value=(self.raiz, reg, dict(gravada, **campos), "")):
                texto = sei_resumo.cartao_processo(NUMERO)["texto"]
            tipo = "aprofundada"
            self.assertIn(f"Tipo de análise:</b> {tipo} ({rotulo}) · 04/12", texto)
