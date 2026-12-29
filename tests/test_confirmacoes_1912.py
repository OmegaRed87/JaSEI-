"""Assinatura, acompanhamento de subprocessos e distribuição. Sem SEI ou Telegram reais."""
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch
from concurrent.futures import ThreadPoolExecutor

import sei_preparar as P
import sei_unidades as U
from jasei import assinaturas as A, distribuicao as D, nucleo as N, redacao as RD, usuarios as US

NUM = "26.18.000000001-1"
DIG = "26180000000011"
DOC = "1000001"


def previa(**kwargs):
    valores = dict(chat=33, unidade="GEREST", processo=DIG, numsei=DOC, id_documento="55",
                   usuario="m12345", orgao="SEINFRA", cargo="Analista", guardada=True,
                   nome="Informação (1000001)", texto="Pagar R$ 1,00", coassinatura=False, vence=int(time.time()) + 300)
    return A.Previa(**{**valores, **kwargs})


class Assinaturas(unittest.TestCase):
    def setUp(self):
        self.enterContext(U.usar("GEREST"))
        self.enterContext(patch.object(A, "_previas", {}))
        self.enterContext(patch.object(N, "chat_atual", return_value=33))
        self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(US, "pode_assinar", return_value=True))
        self.enterContext(patch.object(US, "matricula_de", return_value="m12345"))
        self.painel = self.enterContext(patch.object(N, "Painel"))
        self.editar = self.enterContext(patch.object(N, "editar"))
        self.envio = self.enterContext(patch.object(N, "enviar"))
        self.rodar = self.enterContext(patch.object(N, "rodar_em_segundo_plano"))
        self.dados = dict(usuario="m12345", orgao="SEINFRA", cargo="Analista", guardada=True)
        self.enterContext(patch.object(RD, "_dados_assinante", return_value=self.dados))
        self.docs = [{"ordem": 2, "id": "55", "nome": "Informação (1000001)"},
                     {"ordem": 1, "id": "66", "nome": "Informação (1000002)"}]
        resumo = self.enterContext(patch.object(N, "modulo_resumo")).return_value
        resumo.carregar.return_value = (Path("p"), dict(documentos=self.docs, numero=NUM), {}, "")
        resumo.documento_cartao.side_effect = lambda d, o: dict(
            next(x for x in self.docs if x["ordem"] == o), assinavel=True, da_unidade=True)

    def test_previa_e_troca_de_ordem_antes_da_assinatura(self):
        def responder(titulo, cmd, fim, **kwargs):
            if cmd[2] == "previa-assinatura":
                Path(cmd[-1]).write_text(json.dumps(dict(ok=True, acao=cmd[2], numsei=DOC, processo=DIG,
                      documento=self.docs[0]["nome"], id_documento="55", unidade="GEREST", texto="Texto hoje.")))
                fim(0, [])
            else:
                fim(6, [])
            return True
        self.rodar.side_effect = responder
        RD.confirmar_assinatura.__wrapped__(DIG, DOC, 42)
        self.assertIn("Texto hoje.", self.editar.call_args.args[1])
        botao = self.editar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]["callback_data"]
        self.assertLessEqual(len(botao.encode()), 64)
        token = botao.split(":")[-1]
        self.docs[0]["ordem"], self.docs[1]["ordem"] = 1, 2
        RD.assinar.__wrapped__(DIG, token)
        RD.assinar.__wrapped__(DIG, token)
        self.assertEqual(self.rodar.call_count, 2)
        cmd = self.rodar.call_args.args[1]
        self.assertEqual(cmd[2:5], ["assinar", NUM, DOC])
        entrada = json.loads(self.rodar.call_args.kwargs["entrada"])
        self.assertEqual(entrada["confirmacao"]["versao"], A.versao("Texto hoje."))
        self.assertFalse(Path(cmd[-1]).exists())

    def test_antigo_sem_numero_duplicado_ou_troca_de_id(self):
        RD.confirmar_assinatura.__wrapped__(DIG, "2", 42)
        RD.assinar.__wrapped__(DIG, "2")
        token = A.guardar(previa())
        self.docs[0]["id"] = "999"
        RD.assinar.__wrapped__(DIG, token)
        self.docs[1]["nome"] = self.docs[0]["nome"]
        RD.confirmar_assinatura.__wrapped__(DIG, DOC, 42)
        self.rodar.assert_not_called()

    def test_token_so_do_autor_e_da_unidade_de_uso_unico(self):
        token = A.guardar(previa())
        for chat, unidade, processo in [(24, "GEREST", DIG), (33, "GERCON", DIG), (33, "GEREST", "3")]:
            self.assertIsNone(A.obter(token, chat, unidade, processo, acao="assinar"))
        with ThreadPoolExecutor(max_workers=5) as pool:
            respostas = list(pool.map(lambda _: A.obter(token, 33, "GEREST", DIG, acao="assinar"), range(20)))
        self.assertEqual(sum(bool(r) for r in respostas), 1)

    def test_senha_em_duas_etapas_sem_repeticao_ou_troca_de_matricula(self):
        self.dados["guardada"] = False
        with patch.object(RD, "avisar_navegador_ocupado_para_assinar", return_value=False), \
                patch.object(RD.MN, "perguntar") as perguntar:
            token = A.guardar(previa(guardada=False))
            RD.assinar.__wrapped__(DIG, token, "antecipada")
            RD.assinar.__wrapped__(DIG, token)
            RD.assinar.__wrapped__(DIG, token)
            perguntar.assert_called_once_with("senha_assinatura", DIG + ":" + token)
            self.rodar.assert_not_called()
            self.dados["usuario"] = "m99999"
            RD.assinar.__wrapped__(DIG, token, "ficticia")
            self.rodar.assert_not_called()

    def test_cancelamento_expiracao_renovacao_e_texto_integral(self):
        texto = "📝 Esta é a íntegra.\n" * 400
        self.assertEqual("".join(A.paginas(texto)), texto)
        token = A.guardar(previa(texto=texto))
        RD.pagina_assinatura(DIG, token, 2, "1")
        self.assertNotIn("✍️ Assinar", str(self.editar.call_args.kwargs["botoes"]))
        RD.pagina_assinatura(DIG, token, 2, "x")
        RD.assinar.__wrapped__(DIG, token)
        antigo = A.guardar(previa())
        A.guardar(previa())
        RD.assinar.__wrapped__(DIG, antigo)
        RD.assinar.__wrapped__(DIG, A.guardar(previa(vence=int(time.time())-1)))
        self.rodar.assert_not_called()

    def test_marcar_local_usa_numero_apesar_da_ordem(self):
        pasta = Path(self.enterContext(TemporaryDirectory()))
        arq = pasta / "dados.json"
        arq.write_text(json.dumps({"documentos": self.docs}))
        with patch.object(RD.AN, "pasta_do_processo", return_value=pasta), patch.object(U, "raiz", return_value=pasta):
            RD.registrar_assinatura_local(DIG, 1, DOC, "Operador", "hoje")
        d1, d2 = json.loads(arq.read_text())["documentos"]
        self.assertTrue(d1["assinado"])
        self.assertNotIn("assinado", d2)


class TelaAssinatura(unittest.IsolatedAsyncioTestCase):
    async def test_troca_de_texto_mesmo_numero_entre_previa_e_clique(self):
        p = previa()
        dados = dict(usuario=p.usuario, cargo=p.cargo, orgao=p.orgao, guardada=p.guardada,
                     confirmacao=p.confirmacao(), chat=p.chat)
        with (U.usar(p.unidade), patch.object(US, "pode_ver_processo", return_value=True),
              patch.object(US, "pode_assinar", return_value=True), patch.object(US, "matricula_de", return_value=p.usuario),
              patch.object(RD, "_dados_assinante", return_value={k: dados[k] for k in ("usuario", "cargo", "orgao", "guardada")}),
              patch.object(P, "texto_para_assinatura", AsyncMock(side_effect=[p.texto, "Pagar R$ 100,00"]))):
            await P.validar_confirmacao_assinatura(None, {"id": "55"}, NUM, DOC, dados)
            with self.assertRaisesRegex(P.Parou, "texto mudou"):
                await P.validar_confirmacao_assinatura(None, {"id": "55"}, NUM, DOC, dados)

    async def test_sem_id_sem_texto_ou_numero_ambiguo(self):
        with self.assertRaises(P.Parou):
            await P.abrir_para_assinatura(None, {}, NUM, "2")
        quadro = SimpleNamespace(url="https://exemplo.invalid/?id_documento=55")
        with patch.object(P.sei_caixa, "achar_frame", return_value=quadro), \
                patch.object(P.sei_caixa, "avaliar", AsyncMock(return_value="")):
            for ident in ("55", "66"):
                with self.assertRaises(P.Parou):
                    await P.texto_para_assinatura(None, {"id": ident})
        docs = [dict(texto="A (1000001)", id=str(i)) for i in range(2)]
        with (patch.object(P, "voltar_controle", AsyncMock()), patch.object(P, "abrir_processo", AsyncMock()),
              patch.object(P, "_conferir_raiz", AsyncMock()),
              patch.object(P.sei_caixa, "listar_documentos", AsyncMock(return_value=(NUM, docs))),
              patch.object(P, "abrir_documento", AsyncMock()) as abrir):
            with self.assertRaises(P.Parou):
                await P.abrir_para_assinatura(None, {}, NUM, DOC)
            abrir.assert_not_awaited()


class Acompanhamento(unittest.TestCase):
    def setUp(self):
        self.tarefa = N.Tarefa()
        self.enterContext(patch.object(N, "tarefa", self.tarefa))
        self.enterContext(patch.dict(N.KILL, ativo=False))

    def test_memoria_nao_repete_gravacao_mas_repete_leitura(self):
        for acao, tentativas in [("assinar", 1), ("criar", 1), ("iniciar", 1), ("externo", 1), ("ler-estado", 3)]:
            with (self.subTest(acao=acao), patch.object(N.subprocess, "Popen") as popen,
                  patch.object(N.AN, "corte_de_memoria", return_value={"corte": 1}),
                  patch.object(N.AN, "TENTATIVAS_MEMORIA", 2), patch.object(N.AN, "aguardar_memoria", return_value=True)):
                popen.return_value.stdout = []
                popen.return_value.wait.return_value = 1
                fim = Mock()
                N.rodar_em_segundo_plano(acao, ["python", "sei_preparar.py", acao, NUM, "X"], fim, sincrono=True)
                self.assertEqual(popen.call_count, tentativas)
                fim.assert_called_once_with(1, [])

    def test_fim_fora_de_ordem_e_cancelamento_dos_dois(self):
        self.tarefa.ocupar("navegador")
        a, b = Mock(), Mock()
        a.poll.return_value, b.poll.return_value = 0, 6
        t1, t2 = N.acompanhar_subprocesso(a), N.acompanhar_subprocesso(b)
        t1.__enter__()
        t2.__enter__()
        self.assertIs(self.tarefa.proc, a)
        self.tarefa.interromper()
        a.send_signal.assert_called_once()
        b.send_signal.assert_called_once()
        t1.__exit__(None, None, None)
        self.assertIs(self.tarefa.proc, b)
        t2.__exit__(None, None, None)
        self.assertIsNone(self.tarefa.proc)

    def test_saida_seis_preserva_processo_da_tarefa(self):
        a, b = Mock(), Mock()
        self.tarefa.proc, b.poll.return_value = a, 6
        with N.acompanhar_subprocesso(b):
            self.assertIs(self.tarefa.proc, a)
        self.assertIs(self.tarefa.proc, a)

    def test_registro_de_teste_nao_alimenta_atividade(self):
        with patch.object(N.US, "alertar_uso") as alertar, patch.object(N, "_anexar_log") as anexar, \
                patch.dict(N.os.environ, SEI_EVENTOS_REAIS=""):
            N.registrar("teste", "ação fictícia")
            alertar.assert_not_called()
            anexar.assert_not_called()


class Distribuicao(unittest.TestCase):
    def test_manual_pulado_desmarcado_e_sugestao_intacta(self):
        processos = [D.Processo(f"26.18.00000000{i}-1", Path("."), "Assunto", (), "A", "", False, True)
                     for i in range(1, 5)]
        a, b, c, d = processos
        r = D.Revisao("GERAAM", processos, ["A"], {"m1": {"nome": "Ana"}, "m2": {"nome": "Beto"}}, {})
        r.escolhas = {a.numero: {"matricula": "m2"}, c.numero: {}}
        r.pagina = 1
        with (patch.dict(D._SESSOES, {33: r}), U.usar(r.unidade), patch.object(N, "chat_atual", return_value=33),
              patch.object(US, "pode_ver_processo", return_value=True), patch.object(US, "pode_distribuir", return_value=True),
              patch.object(D, "_destinos_com_motivo", return_value=(["m1"], "motivo")), patch.object(D, "mostrar"),
              patch.object(D, "_responder") as responder):
            D.tratar_botao(f"{r.token}:0:pular", 5)
            r.plano = D.sugerir_plano(r, {})
            self.assertEqual([(x["numero"], x["matricula"]) for x in r.plano], [(a.numero, "m2"), (d.numero, "m1")])
            self.assertNotIn("marcador", r.plano[0])
            self.assertNotIn("base_sugestao", r.plano[0])
            self.assertIn("base_sugestao", r.plano[1])
            D.resumir(r, 5)
            texto = responder.call_args.args[1]
            for termo in (a.numero, "Beto", "Manual", "Sugestão", d.numero):
                self.assertIn(termo, texto)
            self.assertNotIn(b.numero, texto)
