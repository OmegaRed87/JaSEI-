"""Minutas, pendências e comprovação da criação. Simula interrupções sem usar o navegador."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock, patch

import sei_preparar as P
import sei_unidades as U
from jasei import minutas as MI, nucleo as N, redacao as RD
from tests.dados_analise import cartao

NUM = "26.18.000000001-1"
DIG = "26180000000011"
MID = DIG + "_1_aabb"
CHAT = 333
PARECER = {"situacao": "conforme", "itens": [{"criterio": "Dados", "situacao": "conforme"}]}


def minuta(**valores):
    m = {"id": MID, "numero": NUM, "tipo": "Despacho", "tipo_sei": "Despacho", "modo": "revisar",
         "status": "rascunho", "texto": "Revisado", "html": "<p>Revisado</p>", "versoes": [],
         "texto_usuario": "Original", "nivel_acesso": "Restrito", "conformidade_seinfra": PARECER, **valores}
    MI.avaliar(m)
    return m


class Minutas(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory()))
        self.pasta = self.raiz / "caixa" / "2026-12-18" / DIG
        self.pasta.mkdir(parents=True)
        self.enterContext(U.usar("GEREST"))
        self.enterContext(patch.object(U, "BASE", self.raiz))
        self.enterContext(patch.object(N, "CHAT_ID", CHAT))
        self.enterContext(patch.object(N, "chat_atual", return_value=CHAT))
        self.enterContext(patch.object(RD.US, "nome_de", return_value="Operador"))
        self.enterContext(patch.object(RD.AN, "pasta_do_processo", side_effect=lambda _: self.pasta))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.editar = self.enterContext(patch.object(N, "editar"))
        self.thread = self.enterContext(patch.object(N, "em_thread"))
        self.mostrar = self.enterContext(patch.object(RD, "mostrar_minuta"))
        self.rodar = self.enterContext(patch.object(N, "rodar_em_segundo_plano"))
        self.oferta = self.enterContext(patch.object(RD, "oferecer_peca"))
        self.enterContext(patch.object(RD.PN, "ler_modelos", return_value=[
            {"id": "at_correcoes"}, {"id": "at_aprovacao"}]))
        self.arq = RD.caminho_minuta(MID)
        self.analise = self.pasta / "analise.json"
        self.analise.write_text(json.dumps(cartao()))
        self.reg = self.pasta / "dados.json"
        self.reg.write_text(json.dumps({"numero": NUM, "documentos": [{"id": "10", "versao_texto": "a"}]}))

    def aprovar(self, **campos):
        m = minuta(**campos)
        MI.aprovar(m)
        token = MI.preparar_confirmacao(m, CHAT)
        RD.gravar_minuta(m)
        return m, token

    def test_manter_original_desvincula_html_parecer_e_aprovacao(self):
        m = minuta()
        RD.gravar_minuta(m)
        RD.tratar_botao_minuta("mu", MID + ":" + MI.referencia(m), 1)
        salvo = RD.ler_minuta(MID)
        self.assertEqual((salvo["texto"], salvo["status"]), ("Original", "rascunho"))
        self.assertNotIn("html", salvo)
        self.assertFalse(MI.parecer(salvo))
        self.assertIn("Original", P.html_da_minuta(salvo, salvo["texto"], {}))
        self.assertNotIn("Revisado", P.html_da_minuta(salvo, salvo["texto"], {}))

    def test_numeracao_altera_titulo_e_torna_botoes_antigos_inertes(self):
        anterior = "Análise Técnica nº 123/2026"
        m, token = self.aprovar(texto=anterior, html=f"<p>{anterior}</p>", numero_peca="123/2026")
        RD.gravar_numero_peca(MID, "124/2026", "mostrar")
        RD.tratar_botao_minuta("ma", MID + ":" + MI.referencia(m), 1)
        RD.tratar_botao_minuta("mk", MID + ":" + token, 1)
        novo = RD.ler_minuta(MID)
        self.assertIn("124/2026", novo["texto"])
        self.assertEqual(novo["status"], "rascunho")
        for chave in ("html", "conformidade_seinfra", "confirmacao_criar", "versao_aprovada"):
            self.assertNotIn(chave, novo)
        self.rodar.assert_not_called()

    def test_numero_remoto_sobrevive_a_uma_revisao_e_bloqueia_novo_ato(self):
        m = minuta(numero_sei="1099887", status="aprovada")
        RD.gravar_minuta(m)
        RD.gravar_minuta(minuta(texto="Ajuste", status="rascunho", html=""))
        atual = RD.ler_minuta(MID)
        self.assertEqual(atual["numero_sei"], "1099887")
        RD.tratar_botao_minuta("ma", MID + ":" + MI.referencia(atual), 4)
        RD.preparar_no_sei.__wrapped__("criar", DIG, MID, "expirada")
        self.rodar.assert_not_called()
        self.assertIn("já foi criado", self.enviar.call_args.args[0])

    def test_nivel_cria_uma_vez_e_invalida_a_confirmacao_antiga(self):
        m, token = self.aprovar()
        RD.tratar_botao_conferir("mv", MID + ":" + MI.referencia(m) + ":S", 1)
        nova = RD.ler_minuta(MID)
        self.assertEqual(nova["nivel_acesso"], "Sigiloso")
        self.rodar.assert_called_once()                       # 23/12/2026 (dono): escolher o nível já cria
        self.rodar.reset_mock()
        RD.tratar_botao_minuta("mk", MID + ":" + token, 1)
        outro = nova["confirmacao_criar"]["token"]
        RD.tratar_botao_minuta("mm", MID + ":" + outro, 1)
        RD.tratar_botao_minuta("mk", MID + ":" + outro, 1)
        self.rodar.assert_not_called()

    def test_acesso_confirmado_por_versao_ate_o_subprocesso(self):
        m, token = self.aprovar()
        c = MI.Criacao(self.arq, NUM, token, CHAT)
        for mudanca in [{"texto": "Outra"}, {"html": "<p>Diferente</p>"}, {"nivel_acesso": "Público"}]:
            with self.subTest(mudanca=mudanca):
                self.arq.write_text(json.dumps({**m, **mudanca}))
                with self.assertRaises(ValueError):
                    c.antes_do_clique()
        self.arq.write_text(json.dumps(m))
        with U.usar("GERCON"), self.assertRaises(ValueError):
            c.antes_do_clique()
        self.assertFalse(c.iniciada)
        with self.assertRaises(ValueError):
            MI.Criacao(self.arq, NUM, token, CHAT + 1)
        with self.assertRaises(ValueError):
            MI.Criacao(self.arq, "01", token, CHAT)

    def test_interrupcao_antes_do_clique_e_duas_confirmacoes_concorrentes(self):
        m, token = self.aprovar()
        c = MI.Criacao(self.arq, NUM, token, CHAT)
        with patch.object(MI, "gravar_duravel", side_effect=OSError("sem espaço")), self.assertRaises(OSError):
            c.antes_do_clique()
        self.assertFalse(c.iniciada)
        self.assertNotIn("criacao_incerta", RD.ler_minuta(MID))

        def simular(_):
            with U.usar("GEREST"):
                tentativa = MI.Criacao(self.arq, NUM, token, CHAT)
                try:
                    tentativa.antes_do_clique()
                except ValueError:
                    return False
                return tentativa.iniciada

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(simular, range(8))), 1)
        self.assertTrue(RD.ler_minuta(MID)["criacao_incerta"])
        with self.assertRaises(ValueError):
            RD.gravar_minuta(m)

    def test_queda_ao_salvar_recibo_nao_repete_ao_reiniciar(self):
        _, token = self.aprovar()
        tentativa = MI.Criacao(self.arq, NUM, token, CHAT)
        tentativa.antes_do_clique()
        resposta = dict(ok=True, documento="A", numero_sei="1099887")
        with patch.object(MI, "gravar_duravel", side_effect=OSError("erro")), self.assertRaises(OSError):
            tentativa.concluir(resposta)
        with self.assertRaisesRegex(ValueError, "incerto"):
            MI.Criacao(self.arq, NUM, token, CHAT).antes_do_clique()
        self.assertTrue(RD.ler_minuta(MID)["criacao_incerta"])

    def test_recibo_recuperado_sem_retorno_do_bot(self):
        _, token = self.aprovar()
        tentativa = MI.Criacao(self.arq, NUM, token, CHAT)
        tentativa.antes_do_clique()
        with self.assertRaises(ValueError):
            tentativa.concluir({"ok": True, "numero_sei": ""})
        tentativa.concluir(dict(ok=True, numero_sei="1099887", documento="Despacho 1099887"))
        m = RD.ler_minuta(MID)
        self.assertEqual((m["status"], m["numero_sei"]), ("no_sei", "1099887"))
        with self.assertRaises(ValueError):
            MI.Criacao(self.arq, NUM, token, CHAT).antes_do_clique()
        self.assertNotIn("confirmacao_criar", m)

    def test_incompleta_invalida_ou_desatualizada_nao_recomenda_aprovacao(self):
        for a in (None, {}, cartao(profundidade="triagem"), cartao(pendencias=None),
                  cartao(_anterior=True), cartao(versoes_texto={"10": "b"}), cartao(unidade="GERCON"),
                  {k: v for k, v in cartao().items() if k != "pendencias"}):
            self.analise.write_text(json.dumps(a) if a is not None else "{")
            RD.produzir_analise(DIG)
            self.oferta.assert_not_called()
            self.assertIn("completa e atual", self.enviar.call_args.args[0])
        self.analise.write_text(json.dumps(cartao(versoes_texto={"10": "a"})))
        RD.produzir_analise(DIG)
        self.assertEqual(self.oferta.call_args.args[2], 1)

    def test_revisao_e_historico_seguem_evidencia_e_unidade(self):
        self.analise.write_text(json.dumps(cartao(pendencias=["Exigir A"])))
        RD.produzir_analise(DIG)
        RD.marcar_pendencia(DIG, 0, "descartada")
        self.assertEqual(self.oferta.call_args.args[2], 1)
        versao = RD.ler_revisao(DIG)["pendencias_hash"]
        outra = self.pasta.parent.parent / "2026-12-19" / DIG
        outra.mkdir(parents=True)
        for arq in (self.analise, self.reg):
            (outra / arq.name).write_bytes(arq.read_bytes())
        self.pasta = outra
        self.assertEqual(RD.ler_revisao(DIG)["pendencias_hash"], versao)
        with U.usar("GERCON"):
            self.assertIsNone(RD.ler_revisao(DIG))
        (outra / "dados.json").write_text(json.dumps({"numero": NUM, "documentos": [{"id": "10", "versao_texto": "b"}]}))
        self.assertIsNone(RD.ler_revisao(DIG))

    def test_avulsa_tira_revisao_antiga_le_correcao_e_nao_herda_parecer(self):
        r = self.pasta / "revisao_pendencias.json"
        r.write_text(json.dumps({"concluida_em": "ontem", "pendencias_hash": "antiga"}))
        cor = self.pasta / "correcao.json"
        cor.write_text(json.dumps([{"texto": "Ajustar número"}, {"texto": RD.CABECALHO_REVISAO + "Exclusão antiga"}]))
        anterior = minuta(revisao_pendencias=str(r))
        executar = Mock(return_value={"resultado.json": '{"texto": "Resposta nova"}'})
        with (patch.object(RD.AN, "entradas_processo_avulso", return_value=[(r, Path("processo")/r.name)]),
              patch.object(RD.PN, "PASTA_MODELOS", self.raiz / "modelos"),
              patch.object(RD.AN, "admitir_ia", return_value=nullcontext({})),
              patch.object(RD.AN, "instrucao_de", return_value="Redigir"), patch.object(RD.AN, "opcoes_ia_avulsa", return_value={}),
              patch.object(RD.AN, "executar_arquivos_avulsos", executar),
              patch.object(RD.AN, "metadados_ia_avulsa", return_value={}), patch.object(RD.AN, "marcar_ia_ok")):
            nova = RD._redigir_avulsa(anterior, None)
        insumos = executar.call_args.kwargs["insumos_json"]
        self.assertEqual(insumos["processo/correcao.json"], [{"texto": "Ajustar número"}])
        self.assertNotIn("revisao_pendencias", str(insumos))
        self.assertNotIn("revisao_pendencias", str(executar.call_args.args[3]))
        for chave in ("html", "conformidade_seinfra", "revisao_pendencias"):
            self.assertNotIn(chave, nova)
        RD._conferir_evidencias(nova)
        cor.write_text("[]")
        with self.assertRaises(ValueError):
            RD._conferir_evidencias(nova)

    def test_nivel_automatico_depende_da_coleta_e_tipo_confirmado(self):
        tipos = self.raiz / "tipos.json"
        self.enterContext(patch.object(RD, "ARQ_TIPOS_DOCUMENTO", tipos))
        tipos.write_text('{"tipos":["Despacho"]}')
        for reg in (None, "[]", "{}", "{", '{"numero":"1","restrito":false}', json.dumps({"numero":NUM}),
                    json.dumps({"numero":NUM, "restrito":False, "sigiloso":True}),
                    json.dumps({"numero":NUM, "restrito":True})):
            with self.subTest(reg=reg):
                if reg is None:
                    self.reg.unlink()
                else:
                    self.reg.write_text(reg)
                RD.gravar_minuta(minuta(automatica=True, nivel_acesso="Público"))
                RD.responder_depois_de_redigir(MID)
                self.thread.assert_not_called()
                self.assertIn("nível de acesso", self.enviar.call_args.args[0])
        self.assertEqual(RD._nivel_automatico(minuta()), "Restrito")
        tipos.write_text("{}")
        RD.gravar_minuta(minuta(automatica=True, tipo_ok=True))
        RD.responder_depois_de_redigir(MID)
        self.thread.assert_not_called()
        self.assertFalse(RD.ler_minuta(MID)["tipo_ok"])

    def test_parecer_sem_criterios_nao_exibe_selo_de_conformidade(self):
        for itens in (None, False, [], 13, [None], [{"situacao": "ok"}], [{"criterio":"Dados"}]):
            m = minuta(conformidade_seinfra={"situacao": "conforme", "itens": itens})
            texto = " ".join(RD.linhas_conformidade(m))
            self.assertIn("incompleta", texto)
            self.assertNotIn("✅", texto)

    def test_conferencia_cobre_acesso_e_texto_original(self):
        m = minuta(versao_evidencias=RD._versao_evidencias(self.pasta))
        RD.gravar_minuta(m)
        self.reg.write_text(json.dumps({**json.loads(self.reg.read_text()), "restrito": True}))
        with self.assertRaises(ValueError):
            RD._conferir_evidencias(m)
        referencia = MI.referencia(m)
        RD.gravar_minuta({**m, "texto_usuario": "Texto alterado"})
        RD.tratar_botao_minuta("mu", MID + ":" + referencia, 1)
        self.assertEqual(RD.ler_minuta(MID)["texto"], "Revisado")

    def test_aprovacao_automatica_exige_leitura_atual_sem_pendencia_mantida(self):
        m = minuta(modelo_id="at_aprovacao")
        self.assertFalse(RD._requer_revisao_tecnica(m))
        for a in ({}, cartao(profundidade="triagem"), cartao(pendencias=["Conferir área"])):
            self.analise.write_text(json.dumps(a))
            self.assertTrue(RD._requer_revisao_tecnica(m))

    def test_sem_avaliacao_da_versao_mostra_alerta_e_exige_revisao(self):
        for c in ({}, {"situacao": "conforme"}, {"situacao": "não conforme", "itens": []}):
            RD.gravar_minuta(minuta(automatica=True, conformidade_seinfra=c))
            RD.responder_depois_de_redigir(MID)
            self.thread.assert_not_called()
            self.assertEqual(RD.ler_minuta(MID)["status"], "rascunho")


class ConfirmacaoEditor(unittest.IsolatedAsyncioTestCase):
    async def test_desconexao_ou_rejeicao_do_clique_nao_sao_sucesso(self):
        editor = Mock()
        frame = editor.frames = [Mock()]
        botao = frame[0].locator.return_value.first
        botao.count = AsyncMock(return_value=1)
        botao.is_visible = AsyncMock(return_value=True)
        editor.evaluate = AsyncMock(side_effect=ConnectionError("desconectado"))
        for falha in (None, ConnectionError("interrompido")):
            with patch.object(P.asyncio, "sleep", AsyncMock()), patch.object(P, "clicar_para_gravar", AsyncMock(side_effect=falha)) as clique:
                ok, _ = await P.salvar_editor(editor)
                self.assertFalse(ok)
                clique.assert_awaited_once()

    async def test_editor_compara_corpo_tabela_e_numeracao(self):
        html = "<table><tr><td>1. A</td><td>B</td></tr></table><p>Assinante</p>"
        editor = Mock(evaluate=AsyncMock(return_value=[{"html": html}]))
        await P.conferir_corpo(editor, html)
        for outro in (html.replace("1. A", "2. A"), html.replace("<td>B</td>", ""),
                      html.replace("Assinante", "Outro")):
            with self.assertRaises(P.Parou):
                await P.conferir_corpo(editor, outro)

    def test_arvore_e_editor_precisam_comprovar_mesmo_numero(self):
        antes = "10", {"11": {"texto": "A (1000001)"}}
        depois = "10", {**antes[1], "12": {"texto": "B (1000002)"}}
        self.assertEqual(P.numero_criado(antes, depois, "Editor 1000002"), "1000002")
        for ar, titulo in ((antes, "1000001"), (depois, "1000001"), (depois, ""),
                           (("99", depois[1]), "1000002")):
            with self.assertRaises(P.Parou):
                P.numero_criado(antes, ar, titulo)
