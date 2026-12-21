"""A confirmação de arquivos e a recuperação de uma escrita usam apenas pedidos fictícios."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

import sei_preparar as SP
import sei_unidades
from jasei import anexos as AX, processo_novo as PN


NUMERO = "26.18.000000001-1"


class Base(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(PN, "PASTA_NOVOS", base / "novos"))
        self.enterContext(patch.object(PN.N, "BASE", base))
        self.enterContext(patch.object(PN.N, "chat_atual", return_value=1))
        self.enterContext(patch.object(PN.N, "identificacao_processo", side_effect=str))
        self.enviar = self.enterContext(patch.object(PN.N, "enviar", return_value=1))
        self.enterContext(patch.object(PN.N, "editar"))
        self.enterContext(patch.object(PN.CM, "trocar_botoes"))
        roteiro = base / ".claude" / "commands" / "classificar-anexos.md"
        roteiro.parent.mkdir(parents=True)
        roteiro.write_text("Classifique")
        self.nid = "20261219_123456"
        self.arq = PN.caminho_novo(self.nid)
        self.arquivo = self.arq.parent / "arquivos" / "documento.pdf"
        self.arquivo.parent.mkdir(parents=True)
        self.arquivo.write_bytes(b"conteudo A")
        arquivo = {"arquivo": self.arquivo.name, "caminho": str(self.arquivo)}
        self.doc = dict(arquivo, tipo_sei="Projeto", nome_arvore="Teste", nivel="Público",
                        sha256=AX.resumo_arquivo(self.arquivo))
        self.novo = dict(id=self.nid, origem="anexar", etapa="conferencia", numero=NUMERO,
                         unidade=sei_unidades.ativa(), arquivos=[arquivo], classificacao=[self.doc])
        self.gravar()

    def gravar(self):
        self.novo["versao_confirmada"] = AX.versao_envio(self.novo)
        PN.gravar_novo(self.novo)

    def ler(self):
        return json.loads(self.arq.read_text())

    def previa(self):
        PN.tratar_botao_novo("np", f"ia:{self.nid}", 1)
        return self.ler()["confirmacao"]["token"]

    def classificar(self, tipo, nivel):
        resposta = dict(id=self.nid, numero=NUMERO, classificacao=[dict(tipo_sei=tipo, nivel=nivel)],
                        resumo="Material apresentado", faltando=["ART"], etapa="concluido")
        with patch.object(PN.AN, "opcoes_ia_avulsa", return_value={}), \
                patch.object(PN.AN, "executar_arquivos_avulsos", return_value={"novo.json": json.dumps(resposta)}):
            PN._classificar_anexos(self.nid, self.ler(), None, decisao={})
        return self.ler()


class Telegram(Base):
    def test_identificacao_e_sintese_chegam_a_previa(self):
        n = self.classificar("Documento de Identificação", "Restrito")
        self.assertEqual(n["classificacao"][0]["nivel"], "Restrito")
        self.assertEqual((n["resumo"], n["faltando"], n["etapa"]), ("Material apresentado", ["ART"], "conferencia"))
        token = self.previa()
        texto = self.enviar.call_args.args[0]
        for item in ("Restrito", "dados pessoais", "ART", "documento.pdf", "Documento de Identificação"):
            self.assertIn(item, texto)
        self.assertIn(token, str(self.enviar.call_args.kwargs["botoes"]))

    def test_ia_nao_autoriza_publicacao_e_reclassificacao_preserva_escolha(self):
        for tipo, nivel in (("Projeto", None), ("Projeto", "Público"), ("Procuração", "Público")):
            with self.subTest(tipo=tipo, nivel=nivel):
                n = self.classificar(tipo, nivel)
                self.assertFalse(n["classificacao"][0]["nivel"])
                PN.confirmar_novo(self.nid)
                self.assertNotIn("confirmacao", self.ler())
        PN.mostrar_novo(self.nid)
        botao = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][-1]["callback_data"]
        PN.tratar_botao_novo("np", botao.removeprefix("np:"), 2)
        self.assertEqual(self.ler()["classificacao"][0]["nivel"], "Sigiloso")
        n = self.classificar("Projeto", "Público")
        self.assertEqual(n["classificacao"][0]["nivel"], "Sigiloso")

    def test_removido_nao_volta_ao_adicionar_arquivo_e_reenvio_explicito_entra(self):
        token = self.previa()
        PN.corrigir_novo(self.nid, "1 remover")
        self.assertNotIn("confirmacao", self.ler())
        nova = self.arquivo.with_name("planta.pdf")
        nova.write_bytes(b"planta")
        n = PN.sincronizar_pasta(self.ler())
        self.assertEqual([d["arquivo"] for d in n["arquivos"]], [nova.name])
        self.arquivo.write_bytes(b"nova versao")
        n = PN.sincronizar_pasta(n)
        self.assertEqual([d["arquivo"] for d in n["arquivos"]], [nova.name, self.arquivo.name])
        with self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)

    def test_nivel_trocado_e_mesmo_nome_com_outro_conteudo_invalidam_previa(self):
        token = self.previa()
        PN.corrigir_novo(self.nid, "1 nível restrito")
        with self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)
        token = self.previa()
        self.arquivo.write_bytes(b"conteudo B")
        with self.assertRaisesRegex(ValueError, "conteúdo"):
            PN._consumir_confirmacao(self.nid, token)

    def test_mais_arquivos_sem_ia_preserva_classificacao_so_do_conteudo_igual(self):
        PN.corrigir_novo(self.nid, "1 nível sigiloso")
        novo = self.arquivo.with_name("identidade.pdf")
        novo.write_bytes(b"outro")
        n = PN.sincronizar_pasta(self.ler())
        PN.gravar_novo(n)
        self.assertTrue(PN._classificar_pelo_nome(self.nid, n, "teste"))
        atual = self.ler()
        self.assertEqual([d["nivel"] for d in atual["classificacao"]], ["Sigiloso", "Restrito"])
        self.arquivo.write_bytes(b"arquivo mudado")
        self.assertTrue(PN._classificar_pelo_nome(self.nid, atual, "teste"))
        self.assertFalse(self.ler()["classificacao"][0]["nivel"])

    def test_cancelamento_concorrente_nao_apaga_gravacao_reservada(self):
        antes = self.ler()
        executando = {**antes, "etapa": "anexando"}
        with patch.object(PN, "ler_novo", side_effect=[antes, executando]), patch.object(PN.N, "apagar") as apagar:
            PN.tratar_botao_novo("np", f"x:{self.nid}", 1)
            apagar.assert_not_called()

    def test_na_fila_outro_chat_ou_unidade_nao_herdam_a_confirmacao(self):
        token = self.previa()
        with patch.object(PN.N, "chat_atual", return_value=9), self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)
        with patch.object(sei_unidades, "ativa", return_value="OUTRA"), self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)
        with patch.object(PN.time, "time", return_value=10**12), self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)

    def test_confirmacao_so_e_consumida_uma_vez(self):
        token = self.previa()

        def consumir(_):
            try:
                return PN._consumir_confirmacao(self.nid, token)["etapa"]
            except ValueError:
                return "vencida"

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(consumir, range(2)), ["anexando", "vencida"])
        self.assertNotIn("confirmacao", self.ler())

    def test_botao_antigo_e_voltar_nao_enviam(self):
        token = self.previa()
        with patch.object(PN, "criar_novo_no_sei") as criar:
            PN.tratar_botao_novo("np", f"re:{self.nid}", 1)
            PN.tratar_botao_novo("np", f"vw:{self.nid}", 1)
            criar.assert_not_called()
        with self.assertRaises(ValueError):
            PN._consumir_confirmacao(self.nid, token)

    def test_quebra_de_pagina_sem_ultima_confirmacao_se_a_previa_falhou(self):
        self.enviar.side_effect = [1, None]
        self.assertFalse(PN.enviar_previa(["x" * 2500] * 3, {"botoes": True}))
        self.assertEqual(len(self.enviar.call_args_list), 2)
        self.assertTrue(all(c.kwargs["botoes"] is None for c in self.enviar.call_args_list))

    def test_numero_manual_exige_nova_previa(self):
        self.novo.pop("numero")
        self.novo.update(origem="novo", etapa="conferir", pendente_sei={"acao": "iniciar"})
        self.gravar()
        with patch.object(PN, "criar_novo_no_sei") as criar, patch.object(PN.N.tarefa, "ocupada", return_value=False):
            PN.responder_novo("novo_numero", self.nid, NUMERO)
            criar.assert_not_called()
        n = self.ler()
        self.assertEqual((n["numero"], n["etapa"]), (NUMERO, "conferencia"))
        self.assertNotIn("pendente_sei", n)
        self.assertTrue(n["recibo_abertura"]["manual"])


class Recebimento(Base):
    def incluir(self):
        return asyncio.run(SP.incluir_externos(None, {}, NUMERO, self.ler(), self.arq))

    def simular(self, arvores):
        campo = Mock()
        campo.evaluate = AsyncMock(return_value=["Projeto"])
        campo.fill = AsyncMock()
        campo.click = AsyncMock()
        campo.select_option = AsyncMock()
        campo.set_input_files = AsyncMock()
        campo.locator.return_value.get_by_text.return_value.count = AsyncMock(return_value=1)
        self.enterContext(patch.multiple(SP, clicar=AsyncMock(), procurar=AsyncMock(return_value=campo),
                                         achar_em_quadros=AsyncMock(return_value=campo), gravar_lista=Mock(),
                                         campo_arquivo=AsyncMock(return_value=(campo, campo)),
                                         marcar_nivel=AsyncMock(), _arvore_externos=AsyncMock(side_effect=arvores)))
        self.enterContext(patch("sei_preparar.asyncio.sleep", AsyncMock()))
        return campo

    def test_sem_arvore_nao_confirma_e_reinicio_nao_repete(self):
        campo = self.simular([("raiz", {}), ConnectionError("árvore indisponível")])
        r = self.incluir()
        self.assertTrue(r["incerto"])
        self.assertFalse(r["ok"])
        self.assertFalse(self.ler().get("anexados"))
        self.assertEqual(self.ler()["pendente_sei"]["arquivo"], self.arquivo.name)
        self.assertTrue(self.incluir()["incerto"])
        campo.click.assert_awaited_once()

    def test_recibo_exige_diferenca_unica_e_titulo_exato(self):
        antigo = {"a": {"texto": "Projeto Teste (1234567)"}}
        novo = {"b": {"texto": "Projeto Teste (1234568)"}}
        for depois in [("raiz", antigo), ("outra", {**antigo, **novo}), ("raiz", novo),
                       ("raiz", {**antigo, "b": {"texto": "Projeto Outro (1234568)"}}),
                       ("raiz", {**antigo, **novo, "c": {"texto": "Projeto Teste (1234569)"}})]:
            with self.subTest(depois=depois), self.assertRaises(SP.Parou):
                SP._confirmar_externo(("raiz", antigo), depois, "Projeto", "Teste")

    def test_sucesso_com_numero_e_arquivo_confirmados_nao_repete(self):
        campo = self.simular([("raiz", {}), ("raiz", {"b": {"texto": "Projeto Teste (1234568)"}})])
        r = self.incluir()
        self.assertTrue(r["ok"], r)
        n = self.ler()
        self.assertNotIn("pendente_sei", n)
        self.assertEqual(n["anexos_sei"][self.arquivo.name]["numero_sei"], "1234568")
        self.assertEqual(AX.comprovados(n), {self.arquivo.name})
        self.assertEqual(self.incluir()["incluidos"], 0)
        campo.click.assert_awaited_once()

    def test_tipo_diferente_nao_substitui_por_generico(self):
        campo = self.simular([("raiz", {})])
        campo.evaluate.return_value = ["Projeto complementar", "Anexo"]
        r = self.incluir()
        self.assertFalse(r["ok"])
        self.assertTrue(r["seguro_retomar"])
        campo.click.assert_not_awaited()

    def test_executor_recusa_mudanca_posterior_a_confirmacao(self):
        self.doc["nivel"] = "Sigiloso"
        PN.gravar_novo(self.novo)
        with patch.object(SP, "incluir_externo", AsyncMock()) as incluir:
            self.assertFalse(self.incluir()["ok"])
            incluir.assert_not_awaited()

    def test_falha_antes_do_clique_e_seguranca_da_retomada(self):
        campo = self.simular([("raiz", {})])
        with patch.object(AX, "gravar_duravel", side_effect=OSError("disco")):
            r = self.incluir()
        self.assertFalse(r["ok"])
        self.assertTrue(r["seguro_retomar"])
        campo.click.assert_not_awaited()
        self.assertNotIn("pendente_sei", self.ler())

    def test_gravacao_parcial_retoma_somente_o_que_falta(self):
        outro = self.arquivo.with_name("planta.pdf")
        outro.write_bytes(b"outra planta")
        identidade = dict(arquivo=outro.name, caminho=str(outro))
        self.novo["arquivos"].append(identidade)
        self.novo["classificacao"].append({**self.doc, **identidade, "sha256": AX.resumo_arquivo(outro)})
        self.gravar()
        depois = {"b": {"texto": "Projeto Teste (1234568)"}}
        campo = self.simular([("raiz", {}), ("raiz", depois), ConnectionError("antes do envio"),
                             ("raiz", depois), ("raiz", {**depois, "c": {"texto": "Projeto Teste (1234569)"}})])
        r = self.incluir()
        self.assertEqual((r["ok"], r["incluidos"], r["faltam"], r["seguro_retomar"]), (False, 1, 1, True))
        self.assertEqual(self.incluir()["incluidos"], 1)
        self.assertEqual(campo.click.await_count, 2)
        self.assertEqual(AX.comprovados(self.ler()), {self.arquivo.name, outro.name})
