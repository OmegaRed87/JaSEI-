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
        self.enterContext(patch.object(CC, "limite_real", return_value=""))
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

    def test_lista_por_slot_e_atalho_agy(self):
        enviar = self.preparar_roteador("admin")
        volta = datetime(2026, 12, 4, 20, 30)
        with patch.object(AG, "volta_cota", side_effect=lambda slot: volta if slot == "agy2" else None), \
                patch.object(AG, "modelos_disponiveis", side_effect=lambda slot: [] if slot == "agy" else ["gpt-6.2-sol"]) as modelos:
            AN.escolher_ia_aprofundar(DIGITOS)
        self.assertEqual([c.args for c in modelos.call_args_list], [("agy",), ("codex",), ("codex2",)])
        texto = enviar.call_args.args[0]
        for linha in ("Slot 2 · Conta 2</b> · desligado", "Slot 3 · Conta 3</b> · fora de uso",
                      "Slot 5 · Gemini 2</b> · cota até", GEMINI, "GPT-6.2-Sol"):
            self.assertIn(linha, texto)
        botoes = self.botoes_enviados(enviar)
        self.assertEqual(len(botoes), 6)
        pedidos = [AN.pedido_aprofundar("aqm", b["callback_data"].split(":", 1)[1]) for b in botoes]
        self.assertEqual([p["modelo"] for p in pedidos], ["opus", "sonnet", "haiku", GEMINI, "gpt-6.2-sol", "gpt-6.2-sol"])
        enviar.reset_mock()
        with patch.object(AN, "analise_minuciosa") as analisar:
            self.clicar(botoes[3]["callback_data"])
        analisar.assert_called_once_with(DIGITOS, pedido_ia=dict(conta="agy", slot="agy", modelo=GEMINI, esforco=None))
        enviar.assert_not_called()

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

    def test_codex_passa_pelo_esforco_e_agy_prefere_lista_ao_vivo(self):
        enviar = self.preparar_roteador("admin")
        modelos = {"agy": ["Claude Sonnet (Thinking)"], "agy2": [], "codex": ["gpt-6.2-sol"], "codex2": []}
        with patch.object(AG, "modelos_disponiveis", side_effect=modelos.__getitem__):
            AN.escolher_ia_aprofundar(DIGITOS)
        texto = enviar.call_args.args[0]
        self.assertIn("Claude Sonnet (Thinking)", texto)
        self.assertNotIn(GEMINI, texto)
        self.clicar(self.botoes_enviados(enviar)[-1]["callback_data"])
        alto = next(b for b in self.botoes_enviados(enviar) if b["text"] == "Alto")
        with patch.object(AN, "analise_minuciosa") as analisar:
            self.clicar(alto["callback_data"])
        analisar.assert_called_once_with(DIGITOS, pedido_ia=dict(conta="codex", slot="codex",
                                                                 modelo="gpt-6.2-sol", esforco="high"))

    def test_comando_claude_e_esforco_padrao(self):
        pedido = dict(conta="claude", slot="conta1", modelo="sonnet", esforco="xhigh")
        with patch.object(AN, "achar_claude", return_value="/falso/claude"), \
                patch.object(AN, "argumentos_perfil_claude", return_value=[]):
            for esforco in ("xhigh", None):
                with self.subTest(esforco=esforco), AN.usar_claude_pedido(dict(pedido, esforco=esforco)):
                    cmd = AN.comando_claude("Faça a análise minuciosa")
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

    def test_execucao_usa_modelo_avulso_e_carimba_sem_alterar_slot(self):
        for conta, modelo, esforco in (("agy", GEMINI, None), ("codex", "gpt-6.2-sol", "high")):
            with self.subTest(conta=conta):
                pasta = self.raiz / conta
                pasta.mkdir()
                area = pasta / "area"
                saida = area / AG._nome(NUMERO)
                saida.mkdir(parents=True)
                analise = dict(pedido="novo", classificacao="A", prioridade="média", provavel_resposta="",
                               pendencias=[], profundidade="minuciosa", cobertura={}, esforco="inventado")
                (saida / "analise.json").write_text(json.dumps(analise), encoding="utf-8")
                pedido = dict(conta=conta, slot=conta, modelo=modelo, esforco=esforco)
                with patch.object(AG, "rodar", return_value=(0, "", area)) as rodar, \
                        patch.object(AN, "pasta_do_processo", return_value=pasta), \
                        patch.object(AN, "instrucao_de", return_value="minuciosa"), \
                        patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                        patch.object(AN.RT, "cobertura_suficiente", return_value=True), \
                        patch.object(AN.RT, "limpar_parcial"), patch.object(AN.RT, "registrar_profunda"), \
                        patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aplicar_calculos"):
                    self.assertEqual(AN.analisar_processo_agora(NUMERO, comando=ROTEIRO, manual=True, pedido_ia=pedido),
                                     (True, ""))
                rodar.assert_called_once_with(NUMERO, pasta, ROTEIRO, conta=conta, painel=None,
                                             modelo_pedido=modelo, esforco=esforco, instrucao="minuciosa")
                gravada = json.loads((pasta / "analise.json").read_text())
                self.assertEqual((gravada["motor"], gravada["modelo"], gravada.get("esforco")), (conta, modelo, esforco))
        cmd = AG.comando("agy", self.raiz, "pedido", 60, modelo_pedido=GEMINI)
        self.assertEqual(cmd[cmd.index("--model") + 1], GEMINI)
        self.assertEqual(CC.ler(), self.registro)

    def test_falha_explicita_sem_fallback(self):
        pedido = dict(conta="agy2", slot="agy2", modelo=GEMINI, esforco=None)
        with patch.object(N, "AGY_MODO", "rodizio"), patch.object(AN, "escolher_motor") as rodizio, \
                patch.object(AN, "pasta_do_processo", return_value=self.raiz), \
                patch.object(AN, "instrucao_de", return_value="minuciosa"), \
                patch.object(AN.RT, "trava_processo", return_value=nullcontext()), \
                patch.object(AG, "rodar", return_value=(1, "Cota esgotada.", None)), \
                patch.object(AN, "rodar_claude") as claude:
            ok, erro = AN.analisar_processo_agora(NUMERO, comando=ROTEIRO, manual=True, pedido_ia=pedido)
            self.assertFalse(ok)
            self.assertIn("<code>Código 1 Cota esgotada.</code>", erro)
        rodizio.assert_not_called()
        claude.assert_not_called()

    def test_ao_antigo_e_botao_novo(self):
        self.preparar_roteador("admin")
        with patch.object(AN, "analise_minuciosa") as analisar:
            self.clicar(f"ao:{DIGITOS}")
            analisar.assert_called_once_with(DIGITOS, opus=True)
        with patch.object(AN, "tarefa_claude") as tarefa:
            AN.analise_minuciosa.__wrapped__(DIGITOS, opus=True)
            self.assertEqual(tarefa.call_args.kwargs["pedido_ia"],
                             dict(conta="claude", slot="conta1", modelo="opus", esforco=None))
        with patch.object(CM, "minuta_com_justificativas", return_value=None), \
                patch.object(CM.R, "acompanhado", return_value=False), patch.object(CM, "tem_conferencia", return_value=False):
            cartao = CM.botoes_processo(DIGITOS, True, profundidade="minuciosa")["inline_keyboard"]
            mais = CM.botoes_mais_acoes(DIGITOS, True, profundidade="minuciosa")["inline_keyboard"]
        botao = N.b("🔬 Escolher IA", f"aq:{DIGITOS}")
        self.assertNotIn(botao, [b for linha in cartao for b in linha])
        self.assertIn(botao, [b for linha in mais for b in linha])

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
