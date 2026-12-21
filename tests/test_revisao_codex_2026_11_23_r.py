import json
from tests.dados_analise import cartao
import shutil
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from zipfile import ZipFile

import sei_unidades
from jasei import analise as an, redacao as rd, rotinas as rt

PROCESSO = "00180000000001"


class Revisao23(TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(an.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False, proc=None)))
        self.enterContext(patch.object(an.N, "Painel"))
        self.enterContext(patch.object(an.N, "evento"))
        self.enviar = self.enterContext(patch.object(an.N, "enviar"))
        self.enterContext(patch.object(an.N, "editar"))
        self.enterContext(patch.object(rd.US, "nome_de", return_value="Servidor fictício"))
        self.enterContext(patch.object(an, "pasta_do_processo", return_value=self.pasta))
        self.oferecer = self.enterContext(patch.object(rd, "oferecer_peca"))
        self.enterContext(patch.object(rd.PN, "ler_modelos", return_value=[
            {"id": "at_correcoes"}, {"id": "at_aprovacao"},
        ]))
        self.esperas = self.enterContext(patch.object(an.N, "ESPERAS", {}))
        self.enterContext(patch.object(an.N, "ATUAL", Mock(chat=1)))

    def publicar(self, pendencia):
        (self.pasta / "analise.json").write_text(json.dumps(cartao(pendencias=[pendencia])))
        rd.produzir_analise(PROCESSO)

    def botoes(self):
        return [b["callback_data"][3:] for linha in self.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
                for b in linha if b["callback_data"].startswith("pa:")]

    def test_b1_cartao_e_justificativa_vencidos(self):
        self.publicar("Anexar planta A")
        _, justificar, descartar, manter_restantes = self.botoes()
        rd.tratar_botao_pend(justificar, 42)
        espera = self.esperas[an.N.chat_atual()]["extra"]
        self.publicar("Corrigir cálculo B")
        for acao in (lambda: rd.tratar_botao_pend(descartar, 42),
                     lambda: rd.tratar_botao_pend(manter_restantes, 42),
                     lambda: rd.PN.responder_novo("novo_justif", espera, "Justificativa fictícia")):
            with self.subTest(acao=acao):
                self.enviar.reset_mock()
                acao()
                item, = rd.ler_revisao(PROCESSO)["itens"]
                self.assertEqual((item["texto"], item["status"]), ("Corrigir cálculo B", "pendente"))
                self.assertIn("venceu", self.enviar.call_args_list[0].args[0])
                self.assertIn("Corrigir cálculo B", self.enviar.call_args.args[0])
        self.oferecer.assert_not_called()
        self.assertTrue(all(len(("pa:" + b).encode()) <= 64 for b in self.botoes()))
        rd.tratar_botao_pend(self.botoes()[1], 43)
        espera = self.esperas[an.N.chat_atual()]["extra"]
        rd.PN.responder_novo("novo_justif", espera, "Justificativa da revisão vigente")
        self.assertEqual(rd.ler_revisao(PROCESSO)["itens"][0]["status"], "justificada")

    def test_b2_redacao_descartada_so_limpa_a_propria_minuta(self):
        with (
            patch.object(an.N, "CHAT_ID", an.N.chat_atual()),
            patch.object(rd, "pasta_minutas", return_value=self.pasta),
            patch.object(an.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
        ):
            antiga = rd.nova_minuta(PROCESSO, "Nota Técnica", "redigir")

            def terminar_antiga(*args, **_):
                rd.tratar_botao_minuta("mxs", antiga["id"], 42)
                self.nova = rd.nova_minuta(PROCESSO, "Nota Técnica", "redigir")
                return {**antiga, "texto": "Texto que terminou depois do descarte"}

            with patch.object(rd, "_redigir_avulsa", side_effect=terminar_antiga):
                rd.processar_minuta(antiga["id"], "Redação")
            self.assertNotEqual(antiga["id"], self.nova["id"])
            self.assertIsNone(rd.ler_minuta(antiga["id"]))
            self.assertEqual(rd.ler_minuta(self.nova["id"]), self.nova)

    def test_b3_fechar_revisao_remove_exclusao_revogada(self):
        arq = self.pasta / "correcao.json"
        manual = {"texto": "Correção fictícia do servidor"}
        arq.write_text(json.dumps([manual]))
        self.publicar("Anexar planta A")
        _, _, descartar, _ = self.botoes()
        rd.tratar_botao_pend(descartar, 42)
        self.assertIn("NÃO PROCEDE", arq.read_text())
        self.enviar.reset_mock()
        rd.produzir_analise(PROCESSO)
        revisar, = [b["callback_data"][3:] for c in self.enviar.call_args_list
                    for linha in c.kwargs.get("botoes", {}).get("inline_keyboard", [])
                    for b in linha if b["callback_data"].startswith("pa:rs:")]
        rd.tratar_botao_pend(revisar, 43)
        rd.tratar_botao_pend(self.botoes()[0], 44)
        self.assertEqual(rd.ler_revisao(PROCESSO)["itens"][0]["status"], "mantida")
        self.assertEqual(json.loads(arq.read_text()), [manual])

    def preparar_avaliacao(self, pilha):
        zip_path = self.pasta / "entrada.zip"
        with ZipFile(zip_path, "w") as arquivo:
            arquivo.writestr("resumo.md", "Dossiê fictício")
        melhorias = self.pasta / "relatorios" / "melhorias"
        for obj, nome, valor in (
            (rt.N, "BASE", self.pasta), (sei_unidades, "BASE", self.pasta),
            (rt, "PASTA_MELHORIAS", melhorias), (an.N, "KILL", {"ativo": False}),
        ):
            pilha.enter_context(patch.object(obj, nome, valor))
        repo = Path(an.__file__).resolve().parents[1]
        comando = Path(".claude/commands/avaliar-agentes.md")
        (self.pasta / comando.parent).mkdir(parents=True)
        shutil.copyfile(repo / comando, self.pasta / comando)
        pilha.enter_context(patch.object(rt, "gerar_log_estudo", return_value=zip_path))
        pilha.enter_context(patch.object(rt, "dossie_qualidade", return_value="Qualidade fictícia"))
        pilha.enter_context(patch.object(rt, "ler_melhoria", return_value={}))
        gravar = pilha.enter_context(patch.object(rt, "gravar_melhoria"))
        entregar = pilha.enter_context(patch.object(rt, "enviar_melhorias", return_value=True))
        pilha.enter_context(patch.object(an.N, "tarefa", an.N.Tarefa()))
        pilha.enter_context(an.piloto.decisao_simulada(conta="conta1", modelo="sonnet"))
        return melhorias / rt.datetime.now().strftime("%Y-%m-%d"), gravar, entregar

    def test_a1_avaliacao_usa_o_dossie_no_recorte_do_piloto(self):
        with ExitStack() as pilha:
            pasta, _, _ = self.preparar_avaliacao(pilha)
            pilha.enter_context(patch.object(an, "achar_claude", return_value="simulado"))
            pilha.enter_context(patch.object(an, "ambiente_claude", return_value={}))
            pilha.enter_context(patch.object(an.piloto, "validar_claude", return_value=""))
            pilha.enter_context(patch.object(an.Q, "registrar_uso_claude"))
            dossie_no_recorte = []

            def executar(comando, *, cwd, **kw):
                dossie_no_recorte.append((cwd / "dossie" / "resumo.md").read_text())
                return Mock(communicate=Mock(return_value=("{}", None)), returncode=1)

            popen = pilha.enter_context(patch.object(an.subprocess, "Popen", side_effect=executar))
            with sei_unidades.usar("GERCON"):
                rt.avaliar_agentes(manual=True, semana="controle")
            popen.assert_called_once()
            self.assertFalse(popen.call_args.kwargs["cwd"].is_relative_to(self.pasta))
            self.assertEqual(dossie_no_recorte, ["Dossiê fictício"])
            comando = popen.call_args.args[0]
            self.assertIn("Argumento: . ", comando[2])
            self.assertEqual(comando[comando.index("--allowedTools") + 1],
                             "Write(./sugestoes.json),Edit(./sugestoes.json)")
            self.assertTrue((pasta / "dossie" / "resumo.md").is_file())

    def test_b4_so_publica_e_marca_semana_com_saida_valida(self):
        with ExitStack() as pilha:
            pasta, gravar, entregar = self.preparar_avaliacao(pilha)
            pasta.mkdir(parents=True)
            arq = pasta / "sugestoes.json"
            anterior = b'{"semana":"anterior"}'
            valido = {"semana": "controle", "resumo": "Semana fictícia.", "saude": [], "sugestoes": []}
            executor = pilha.enter_context(patch.object(an, "executar_arquivos_avulsos"))
            for falha, parar, resultado in ((True, False, valido), (False, True, valido),
                                             (False, False, {"semana": "controle"}),
                                             (False, False, None)):
                with self.subTest(falha=falha, parar=parar, resultado=resultado):
                    arq.write_bytes(anterior)

                    def simular(*args, **kwargs):
                        self.assertEqual(arq.read_bytes(), anterior)
                        an.N.tarefa.parar = parar
                        if falha:
                            raise ValueError("Falha simulada")
                        return {} if resultado is None else {arq.name: json.dumps(resultado)}

                    executor.side_effect = simular
                    rt.avaliar_agentes(manual=True, semana="controle")
                    self.assertTrue(arq.is_file())
                    self.assertEqual(arq.read_bytes(), anterior)
                    gravar.assert_not_called()
                    entregar.assert_not_called()
            executor.side_effect = None
            executor.return_value = {arq.name: json.dumps(valido)}
            rt.avaliar_agentes(manual=True, semana="controle")
            self.assertEqual(json.loads(arq.read_text()), valido)
            gravar.assert_called_once_with({"feitas": ["controle"]})
            entregar.assert_called_once_with(pasta, valido)
