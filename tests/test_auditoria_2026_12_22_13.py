import io
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import sei_bot as B
import sei_credencial
import sei_painel
import sei_painel_dados as D
import sei_portal as P
from tests import test_portal
from tests.http_em_memoria import requisitar

N, US = B.N, B.US
NUM = "26.18.000000001-1"


class Auditoria13(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(N, "BASE", self.base))
        self.enterContext(patch.object(N, "CHAT_ID", 999))
        self.enterContext(patch.dict(vars(N.ATUAL), chat=222))
        self.enterContext(patch.dict(N.ESPERAS, clear=True))
        self.enterContext(patch.object(US, "ARQ_USUARIOS", self.base / "usuarios.json"))
        self.enterContext(patch.object(US, "ARQ_PEDIDOS", self.base / "pedidos.json"))
        self.enterContext(patch.object(US, "PEDIDOS", US.Pedidos()))
        self.api = self.enterContext(patch.object(N, "api", return_value={"ok": True, "result": {"message_id": 1}}))
        self.conversa = self.enterContext(patch.object(N, "conversa"))
        self.envio = self.enterContext(patch.object(N, "enviar"))
        self.editar = self.enterContext(patch.object(N, "editar"))

    def test_01_senha_redigitada(self):
        with patch.dict(B.RO.SENHA_PEDIDA, {222: time.time()}), patch.object(US, "nivel_de", return_value="admin"), \
                patch.object(N, "registrar") as registro, patch.object(B.PG, "responder_ja_sei") as ia, \
                patch.object(B.MN, "garantir_teclado"), patch.object(B.RT, "avisar_rotina_em_curso"):
            B.RO.tratar({"chat": {"id": 222}, "message_id": 4, "text": "Teste#Nova2"})
        registro.assert_not_called()
        ia.assert_not_called()
        self.assertNotIn("Teste#Nova2", str(self.conversa.call_args_list))
        self.assertIn("Assinar", self.envio.call_args.args[0])
        self.assertEqual(self.api.call_args.args[0], "deleteMessage")
        with patch.dict(B.RO.SENHA_PEDIDA, {222: time.time() - 170}), patch.dict(
                N.ESPERAS, {222: {"acao": "senha_assinatura", "extra": "x", "ate": time.time() + 60}}), \
                patch.object(US, "nivel_de", return_value="suspenso"):
            B.RO.tratar({"chat": {"id": 222}, "message_id": 5, "text": "Outra#1"})
            self.assertLess(time.time() - B.RO.SENHA_PEDIDA[222], 5)   # a proteção conta da digitação

    def test_02_pessoal_suspenso(self):
        self.envio.side_effect = self.enviar_real
        self.api.side_effect = lambda m, d, timeout: N._guardar_adiada(m, d, None, timeout, "document")
        with patch.object(B.R, "ARQ_PESSOAL_AVISADOS", return_value=self.base / "avisos"), \
                patch.object(B.R, "responsaveis_pessoal", return_value=[222]), patch.object(US, "pode_ver_processo", return_value=True):
            B.R.avisar_pessoal_da_analise(self.base / NUM / "analise.json", {"pessoal": {"tipo": "Férias", "gerencia": "GEREST"}})
        aviso = json.loads(N._arq_adiadas().read_text())[0]["pessoal"]
        self.assertEqual((aviso["numero"], aviso["gerencia"]), (NUM, "GEREST"))
        self.api.reset_mock(side_effect=True)
        with patch.object(US, "nivel_de", return_value="suspenso"):
            N.enviar_adiadas()
        self.api.assert_not_called()

    enviar_real = staticmethod(N.enviar)

    def cartao(self, caixa):
        US.PEDIDOS[222] = dict(etapa="enviado", nome="Ana", lotacao=caixa, quando=time.time())
        US.cmd_pedidos_pendentes()
        linhas = self.envio.call_args.kwargs["botoes"]["inline_keyboard"]
        return [b["callback_data"] for linha in linhas for b in linha]

    def test_03_cartao_substituido(self):
        antigo = self.cartao("GEREST")
        novo = self.cartao("GERCON")
        for dado in [antigo[2], antigo[-1], "ua:222:servidor", "ur:222"]:
            US.tratar_botao_admin(*dado.split(":", 1), 1)
            self.assertIn(222, US.PEDIDOS)
            self.assertIn("abra de novo", self.editar.call_args.args[1].lower())
        self.assertTrue(all(len(d.encode()) <= 64 for d in novo))
        US.tratar_botao_admin(*novo[2].split(":", 1), 1)
        self.assertEqual(US.unidades_do_chat(222), ["GERCON"])

    @unittest.skipUnless(shutil.which("node"), "sem node")
    def test_04_saida_sem_confirmacao(self):
        js = """
const nos={}, window={addEventListener(){}}, location={hash:''};
function no(){return {querySelector:no,append(){},replaceChildren(){},addEventListener(){}}}
const document={getElementById:id=>nos[id]??=no(),addEventListener(){},createElement:no};
let status;
const fetch=async()=>{if(!status)throw Error();return {status,json:async()=>({ok:status===200})}};
""" + Path("painel/painel.js").read_text() + """
(async()=>{for(status of [0,503,200]){await sair();console.log($('entrada-msg').textContent)}})()
"""
        linhas = subprocess.check_output(["node", "-"], input=js, text=True, timeout=5).splitlines()
        for aviso in linhas[:2]:
            self.assertIn("tente", aviso.lower())
        self.assertIn("Você saiu", linhas[2])

    def test_05_sincronizar_antes_de_despachar(self):
        from jasei import orcamento_automatico
        from jasei.ia import perfis
        for obj, nome in [(B, "uma_instancia"), (B.CM, "carregar_kill"), (B.FP, "avisar_reinicio"),
                          (B.RT, "gravar_execucao"), (B.AN, "proteger_claude"), (B.CC, "ler"), (perfis, "aplicar"),
                          (orcamento_automatico, "iniciar"), (B.RT, "retomar_depois_de_reiniciar"),
                          (threading.Thread, "start"), (B.MN, "garantir_teclado"), (time, "sleep")]:
            self.enterContext(patch.object(obj, nome))
        respostas = iter([OSError(), {"result": [{"update_id": 41}]}, SystemExit()])
        def api(m, dados, **k):
            r = next(respostas) if m == "getUpdates" else {}
            if isinstance(r, BaseException):
                raise r
            return r
        self.api.side_effect = api
        with patch.object(B.RO, "despachar") as despacho, self.assertRaises(SystemExit):
            B.main()
        despacho.assert_not_called()
        self.assertEqual(self.api.call_args.args[1]["offset"], 42)

    def test_06_prazo_apos_rebaixamento(self):
        N.ESPERAS[222] = dict(acao="prazo", extra="26180000000011", ate=time.time() + 60)
        with patch.object(US, "unidades_do_chat", return_value=list(D.U.perfis())), \
                patch.object(US, "nivel_de", return_value="observador"), patch.object(US, "sem_caixa", return_value=False), \
                patch.object(US, "pode_ver_processo", return_value=True), patch.object(B.GS, "gravar_prazo") as gravar:
            B.MN.responder_pergunta("apagar")
        gravar.assert_not_called()
        self.assertNotIn(222, N.ESPERAS)

    def test_07_reinicio_adiado(self):
        self.envio.return_value = 0
        with patch.object(B.FP, "avisos_reinicio", [{"chat": 222, "rotulo": "análise"}]), patch.object(B.FP, "_gravar"):
            B.FP._enviar_avisos_reinicio()
            B.FP._enviar_avisos_reinicio()
            self.envio.assert_called_once()

    def test_08_cadastro_ilegivel(self):
        dado = self.cartao("GEREST")[2]
        US.ARQ_USUARIOS.write_text("{")
        US.tratar_botao_admin(*dado.split(":", 1), 1)
        self.assertIn("222", json.loads(US.ARQ_PEDIDOS.read_text()))
        self.assertNotIn("Acesso liberado", str(self.envio.call_args_list))
        self.assertIn("Não consegui", self.editar.call_args.args[1])

    def test_09_data_recebimento(self):
        self.pasta = self.base
        pasta = test_portal.DaFilaAoProcessoTests.pedido(self)
        novo = json.loads(P.preparar_abertura(pasta).read_text())
        self.assertEqual(novo["classificacao"][0]["data"], "10/11/2026")

    def test_10_serie_so_no_detalhe(self):
        dia = self.base / "2026-12-01"
        dia.mkdir()
        (dia / "_indice.tsv").write_text("Processo\tLidos\n")
        with patch.object(D.R, "caixa_dir", return_value=self.base), patch.object(D, "_serie") as serie:
            D.geral(pode_ver=bool)
            D.comparativo(["GEREST"], pode_ver=bool)
            serie.assert_not_called()
            D.unidade("GEREST", False, pode_ver=bool)
            serie.assert_called_once()

    def test_11_matricula_sem_vinculo(self):
        for mat in ("1234567-01", "m1234567/2", "M1234567"):
            for normalizar in (sei_credencial.normalizar_matricula, US.matricula_valida, sei_painel.A._norm):
                self.assertEqual(normalizar(mat), "m1234567")
        self.assertEqual(sei_credencial.normalizar_matricula("abc123"), "")

    def test_p1_abertos_por_endereco(self):
        with patch.object(P, "PASTA", self.base), patch.dict(P._novos, clear=True):
            for _ in range(3):
                P.criar_pedido(test_portal.REQ, "127.0.0.1")
            with self.assertRaises(P.Recusa):
                P.criar_pedido(test_portal.REQ, "127.0.0.1")
            P.criar_pedido(test_portal.REQ, "127.0.0.2")
            with patch.object(time, "time", return_value=time.time() + 3601):
                P.criar_pedido(test_portal.REQ, "127.0.0.1")
            self.assertEqual(len(list((self.base / "recebendo").iterdir())), 1)

    def test_p5_prazo_e_quinta_conexao(self):
        for classe in (P.Atendente, sei_painel.Atendente):
            codigos, limite = [], (P if classe is P.Atendente else sei_painel).MAX_POR_IP
            def pedir(ip):
                with requisitar(classe, "GET", "/", cabecalhos={"X-Forwarded-For": "10.0.0.1, " + ip}) as r:
                    codigos.append(r.status)
            def atender(handler):
                if handler._ip() == "127.0.0.2" and atender.n < limite:
                    atender.n += 1
                    pedir("127.0.0.2")
                    if atender.n == limite:
                        atender.n += 1
                        pedir("127.0.0.3")
                handler._responder(200, {})
            atender.n = 0
            with patch.object(classe, "do_GET", atender), patch.object(threading, "Timer") as timer:
                pedir("127.0.0.2")
                self.assertEqual(codigos, [429] + [200] * (limite + 1))
                self.assertTrue(timer.return_value.start.called)
                self.assertTrue(timer.return_value.cancel.called)
                self.assertEqual(classe._por_ip, {})
        rota = "/pedidos/id/arquivos/doc/0?pos=0&total=51200&nome=x.pdf"
        with patch.object(threading, "Timer") as timer, patch.object(time, "monotonic", return_value=5), \
                patch.object(P, "receber_parte", return_value={}):
            with requisitar(P.Atendente, "PUT", rota, b"x" * 51200) as r:
                self.assertEqual(r.status, 200)
            self.assertEqual(timer.call_args.args[0], 121)

    def test_p5_prazo_so_para_receber(self):
        prazo = Mock()
        corpo = P._Corpo(io.BytesIO(b"abcd"), 4, prazo)
        corpo.read(3)
        prazo.cancel.assert_not_called()
        corpo.read(3)
        prazo.cancel.assert_called_once()        # conferir o arquivo depois disso não corre contra o prazo
        with patch.object(sei_painel.Atendente, "timeout", 0.3), patch.object(
                sei_painel.Atendente, "do_GET", lambda h: (time.sleep(0.8), h._responder(200, {}))):
            with requisitar(sei_painel.Atendente, "GET", "/painel/") as r:
                self.assertEqual(r.status, 200)

    def test_p6_falhas_adiadas(self):
        for chat in (1, 2, 3):
            N._guardar_adiada("sendMessage", {"chat_id": chat}, None, 30, "document")
        self.api.side_effect = [TimeoutError(), HTTPError("", 403, "", {}, None), {"ok": True}] + [TimeoutError()] * 4
        with patch.object(N, "_gravar_json_atomico", wraps=N._gravar_json_atomico) as gravar:
            N.enviar_adiadas()
            self.assertEqual(gravar.call_count, 3)
        fila = json.loads(N._arq_adiadas().read_text())
        self.assertEqual([i["dados"]["chat_id"] for i in fila], [1])
        for _ in range(4):
            N.enviar_adiadas()
        self.assertEqual(self.api.call_count, 7)
        self.assertFalse(N._arq_adiadas().exists())

    def test_p14_reenvio_so_em_400(self):
        for erro, vezes in [(TimeoutError(), 1), (HTTPError("", 400, "", {}, None), 2)]:
            self.api.reset_mock()
            self.api.side_effect = [erro, {"result": {"message_id": 4}}]
            self.enviar_real("<b>Texto</b>", html=True)
            self.assertEqual(self.api.call_count, vezes)
