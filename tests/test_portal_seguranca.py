import fcntl
import io
import json
import os
import stat
import struct
import threading
import unittest
import zipfile
from datetime import datetime, timedelta
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import fitz

import sei_bot as B
import sei_portal as P
from tests.http_em_memoria import Conexao, requisitar
from tests.test_portal import PDF, REQ, disco_com_espaco, gerar_pdf


def gerar_zip(arquivos, compactacao=zipfile.ZIP_STORED):
    saida = io.BytesIO()
    with zipfile.ZipFile(saida, "w", compactacao) as pacote:
        for nome, conteudo in arquivos.items():
            pacote.writestr(nome, conteudo)
    return saida.getvalue()


class PortalSegurancaTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.pasta = self.base / "portal"
        self.enterContext(patch.multiple(P, BASE=self.base, PASTA=self.pasta))
        self.enterContext(patch.dict(P._novos, clear=True))
        self.enterContext(disco_com_espaco())

    def test_trava_exclusiva_em_outro_descritor(self):
        with P._trava, (self.pasta / "fila" / ".trava").open("a") as outro:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(outro, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (self.pasta / "fila" / ".trava").open("a") as outro:
            fcntl.flock(outro, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def requisitar(self, metodo, rota, corpo=b"", **cab):
        with requisitar(P.Atendente, metodo, rota, corpo, cab) as resposta:
            return resposta.status, json.loads(resposta.read() or b"{}"), resposta.headers

    def criar(self):
        return P.criar_pedido(REQ, "192.0.2.1")

    def pasta_pedido(self, pedido):
        return self.pasta / "recebendo" / pedido["id"]

    def subir(self, pedido, corpo, ext, pos=0, total=None):
        rota = f"/pedidos/{pedido['id']}/arquivos/outros/0?pos={pos}&total={total or len(corpo)}&nome=teste.{ext}"
        return self.requisitar("PUT", rota, corpo, **{"X-Pedido-Token": pedido["token"]})

    def test_pdf_normal_e_pdf_com_acao_na_ultima_parte(self):
        pedido = self.criar()
        self.assertEqual(self.subir(pedido, PDF, "pdf")[0], 200)
        for acao in ("<< /S /JavaScript /JS (app.alert) >>", "<< /S /Launch /F (teste) >>"):
            with self.subTest(acao=acao):
                pdf = gerar_pdf(acao)
                self.assertEqual(self.subir(pedido, pdf[:32], "pdf", total=len(pdf))[0], 200)
                self.assertEqual(self.subir(pedido, pdf[32:], "pdf", pos=32, total=len(pdf))[0], 415)
                self.assertFalse(list(self.pasta_pedido(pedido).glob(".*.parte")))
        self.assertEqual(self.subir(pedido, b"%PDF-invalido", "pdf")[0], 415)
        self.assertEqual(len(list(self.pasta_pedido(pedido).glob("*.pdf"))), 1)

    def test_pdf_com_destino_de_abertura_e_texto_literal_e_aceito(self):
        pedido = self.criar()
        with fitz.open() as doc:
            pagina = doc.new_page()
            doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"[{pagina.xref} 0 R /Fit]")
            doc.set_metadata({"title": "Texto literal %/JavaScript (/Launch)"})
            pdf = doc.tobytes()
        self.assertEqual(self.subir(pedido, pdf, "pdf")[0], 200)

    def test_office_estrutura_macros_activex_e_razao_zip(self):
        pedido = self.criar()
        xml = {"[Content_Types].xml": "<Types/>"}
        casos = [
            ("docx", xml, zipfile.ZIP_STORED, 415),
            ("docx", {**xml, "word/document.xml": "<document/>"}, zipfile.ZIP_STORED, 200),
            ("xlsx", {**xml, "xl/workbook.xml": "", "xl/vbaProject.bin": ""}, zipfile.ZIP_STORED, 415),
            ("xlsx", {**xml, "xl/workbook.xml": "", "xl/activeX/activeX1.bin": ""}, zipfile.ZIP_STORED, 415),
            ("xlsx", {**xml, "xl/workbook.xml": "x" * 100_000}, zipfile.ZIP_DEFLATED, 415),
        ]
        for ext, arquivos, compactacao, esperado in casos:
            with self.subTest(ext=ext, arquivos=list(arquivos)):
                self.assertEqual(self.subir(pedido, gerar_zip(arquivos, compactacao), ext)[0], esperado)

    def test_office_recusa_total_declarado_acima_de_1_gib(self):
        pedido = self.criar()
        corpo = bytearray(gerar_zip({"[Content_Types].xml": "", "xl/workbook.xml": ""}))
        diretorio = corpo.index(b"PK\x01\x02")
        # Declara a razão 1:1 para exercitar exclusivamente o limite de tamanho total.
        struct.pack_into("<II", corpo, diretorio + 20, 2**30 + 1, 2**30 + 1)
        codigo, resposta, _ = self.subir(pedido, bytes(corpo), "xlsx")
        self.assertEqual(codigo, 415)
        self.assertIn("limite de descompressão", resposta["erro"])

    def test_xls_detecta_marca_dividida_entre_blocos(self):
        pedido = self.criar()
        ole = b"\xd0\xcf\x11\xe0"
        self.assertEqual(self.subir(pedido, ole + b"exemplo", "xls")[0], 200)
        for macro in ("_VBA_PROJECT", "Macros"):
            corpo = ole.ljust(256 * 1024 - 3, b"x") + macro.encode("utf-16le")
            self.assertEqual(self.subir(pedido, corpo, "xls")[0], 415)

    def test_extensao_fica_fixa_entre_partes(self):
        pedido = self.criar()
        self.assertEqual(self.subir(pedido, PDF[:32], "pdf", total=len(PDF))[0], 200)
        self.assertEqual(self.subir(pedido, PDF[32:], "dwg", pos=32, total=len(PDF))[0], 415)
        self.assertEqual(self.subir(pedido, PDF[32:], "pdf", pos=32, total=len(PDF))[0], 200)

    def test_disco_cheio_recusa_antes_de_ler_e_fecha_conexao(self):
        pedido = self.criar()
        conexao = Conexao((
            f"PUT /pedidos/{pedido['id']}/arquivos/outros/0?pos=0&total=1000&nome=teste.pdf HTTP/1.1\r\n"
            f"Host: localhost\r\nX-Pedido-Token: {pedido['token']}\r\nContent-Length: 1000\r\n\r\n"
        ).encode())
        entrada = io.BytesIO(conexao.entrada)
        conexao.makefile = Mock(return_value=entrada)
        with patch.object(entrada, "read", side_effect=AssertionError("corpo lido")), \
                patch.object(P.shutil, "disk_usage", return_value=Mock(free=P.MIN_DISCO_LIVRE)):
            P.Atendente(conexao, ("127.0.0.1", 0), None)
        self.assertIn(b" 507 ", conexao.saida)
        self.assertIn(b"Connection: close", conexao.saida)
        self.assertEqual(list(self.pasta_pedido(pedido).glob(".*.parte")), [])

    def test_envio_interrompido_restaura_posicao_e_rejeita_parte_simultanea(self):
        pedido = self.criar()
        self.assertEqual(self.subir(pedido, PDF[:32], "pdf", total=len(PDF))[0], 200)
        blocos = iter([PDF[32:36], b""])

        def ler(tamanho):
            self.assertFalse(P._trava.locked())
            self.assertEqual(self.subir(pedido, PDF[32:], "pdf", pos=32, total=len(PDF))[0], 409)
            return next(blocos)

        entrada = Mock()
        entrada.read.side_effect = ler
        with self.assertRaises(P.Recusa) as recusa:
            P.receber_parte(pedido["id"], pedido["token"], "outros", 0, 32, len(PDF), "teste.pdf",
                            entrada, len(PDF) - 32)
        self.assertEqual(recusa.exception.codigo, 400)
        self.assertEqual(self.subir(pedido, PDF[32:], "pdf", pos=32, total=len(PDF))[0], 200)

    def test_quarto_envio_do_mesmo_prefixo_mesmo_apos_recusa_admin(self):
        for n in range(1, 5):
            pedido = self.criar()
            pasta = self.pasta_pedido(pedido)
            arquivos = {d["id"]: {"documento": d["id"]} for d in pedido["documentos"]}
            P.anotar(pasta, arquivos=arquivos)
            codigo, _, _ = self.requisitar("POST", f"/pedidos/{pedido['id']}/enviar", **{
                "X-Pedido-Token": pedido["token"], "X-Forwarded-For": f"2001:db8::{n}"})
            self.assertEqual(codigo, 429 if n == 4 else 200)
            if n == 1:
                P.recusar(pedido["id"], 1)

    def test_expira_pelo_json_e_limpa_ao_criar(self):
        pedido = self.criar()
        pasta = self.pasta_pedido(pedido)
        P.anotar(pasta, criado_em=(datetime.now() - timedelta(hours=25)).isoformat())
        os.utime(pasta)
        self.assertEqual(self.subir(pedido, PDF, "pdf")[:2], (404, {"erro": "Pedido não encontrado."}))
        self.criar()
        self.assertFalse(pasta.exists())

    def test_token_e_id_indistinguiveis_e_registro_sem_parametros(self):
        pedido = self.criar()
        errado = self.subir({**pedido, "token": "secreto"}, PDF, "pdf")
        ausente = self.subir({**pedido, "id": "20000101-aabbccdd"}, PDF, "pdf")
        self.assertEqual(errado[:2], ausente[:2])
        self.assertEqual(errado[:2], (404, {"erro": "Pedido não encontrado."}))
        arquivo = self.base / "logs" / "portal_seguranca.jsonl"
        eventos = [json.loads(linha) for linha in arquivo.read_text().splitlines()]
        self.assertEqual(len(eventos), 2)
        for evento in eventos:
            self.assertEqual(set(evento), {"hora", "ip", "rota", "codigo"})
            self.assertEqual(evento["rota"], "/pedidos/ID/arquivos/DOC/N")
            self.assertEqual(evento["codigo"], 404)
        self.assertEqual(stat.S_IMODE(arquivo.stat().st_mode), 0o600)

    def test_origem_e_cabecalhos(self):
        for origem, esperado in (("https://estranho.test", 403), ("https://omegared87.github.io", 200),
                                 (P.ORIGEM_FUNNEL, 200)):
            codigo, _, cab = self.requisitar("POST", "/pedidos", json.dumps(REQ).encode(), Origin=origem)
            self.assertEqual(codigo, esperado)
            self.assertEqual(cab["Cache-Control"], "no-store")
            for nome, valor in P.CABECALHOS_SEGURANCA.items():
                self.assertEqual(cab[nome], valor)
            if esperado == 200:
                self.assertEqual(cab["Access-Control-Allow-Origin"], origem)
        pedido = self.criar()
        self.assertEqual(self.requisitar("PUT", f"/pedidos/{pedido['id']}/arquivos/outros/0",
                                        Origin="https://estranho.test")[0], 403)
        self.assertEqual(self.requisitar("OPTIONS", "/pedidos")[0], 204)

    def test_ip_ultimo_header_e_ultimo_item_e_fallback(self):
        atendente = object.__new__(P.Atendente)
        atendente.client_address = ("127.0.0.1", 0)
        atendente.headers = Message()
        atendente.headers["X-Forwarded-For"] = "192.0.2.15"
        atendente.headers["X-Forwarded-For"] = "192.0.2.25, 2001:db8:1:2:abcd::123"
        self.assertEqual(atendente._ip(), "2001:db8:1:2::/64")
        atendente.headers["X-Forwarded-For"] = "2001:db8::/64"
        self.assertEqual(atendente._ip(), "127.0.0.1")
        atendente.headers["X-Forwarded-For"] = "192.0.2.55"
        atendente.client_address = ("192.0.2.54", 0)
        self.assertEqual(atendente._ip(), "192.0.2.54")

    def test_modos_e_correcao_das_permissoes_existentes(self):
        pasta = self.pasta_pedido(self.criar())
        arquivo = pasta / "pedido.json"
        self.assertEqual(stat.S_IMODE(arquivo.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(pasta.stat().st_mode), 0o700)
        pasta.chmod(0o775)
        arquivo.chmod(0o664)
        with patch.object(P, "ServidorPortal") as servidor, patch.object(P.os, "umask") as umask:
            P.servir()
        umask.assert_called_once_with(0o077)
        servidor.assert_called_once()
        self.assertEqual(stat.S_IMODE(pasta.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(arquivo.stat().st_mode), 0o600)

    def test_saturacao_imediata_sem_criar_thread(self):
        servidor = object.__new__(P.ServidorPortal)
        servidor.vagas = threading.BoundedSemaphore(1)
        self.assertTrue(servidor.vagas.acquire(blocking=False))
        conexao = Conexao()
        servidor.shutdown_request = Mock()
        servidor.process_request(conexao, ("127.0.0.1", 0))
        self.assertIn(b" 503 ", conexao.saida)
        self.assertIn(b"Connection: close", conexao.saida)
        self.assertIn(b"Cache-Control: no-store", conexao.saida)
        servidor.shutdown_request.assert_called_once_with(conexao)
        registro = self.base / "logs" / "portal_seguranca.jsonl"
        self.assertEqual(json.loads(registro.read_text())["codigo"], 503)

    def test_indice_invalido_vai_para_conferencia_sem_derrubar_o_relogio(self):
        pedido = self.criar()
        arquivos = {d["id"]: {"documento": d["id"], "tamanho": 1} for d in pedido["documentos"]}
        P.anotar(self.pasta_pedido(pedido), arquivos=arquivos)
        P.enviar_pedido(pedido["id"], pedido["token"])
        with patch.object(B.N, "enviar") as enviar, patch.object(B.N.tarefa, "ocupada", return_value=True):
            B.E.portal_relogio(datetime.now())
        self.assertIn("Confira", enviar.call_args.args[0])
        self.assertEqual(P.ler_pedido(self.pasta / "fila" / pedido["id"])["estado"], "conferir")

    def test_lembrete_apos_24_horas_com_mesmo_cartao(self):
        pedido = self.criar()
        pasta = self.pasta_pedido(pedido)
        arquivos = {}
        for doc in pedido["documentos"]:
            nome = doc["id"] + ".pdf"
            (pasta / nome).write_bytes(PDF)
            arquivos[doc["id"] + "/0"] = {"documento": doc["id"], "tamanho": len(PDF),
                                           "arquivo": nome, "restrito": doc["restrito"]}
        P.anotar(pasta, arquivos=arquivos)
        P.enviar_pedido(pedido["id"], pedido["token"])
        pasta = self.pasta / "fila" / pedido["id"]
        inicio = datetime.now().replace(microsecond=0)
        lembrete = inicio + timedelta(hours=24, seconds=1)
        with patch.object(B.N, "enviar") as enviar, patch.object(B.N.tarefa, "ocupada", return_value=True):
            B.E.portal_relogio(inicio)
            B.E.portal_relogio(inicio + timedelta(hours=24))
            enviar.assert_called_once()
            B.E.portal_relogio(lembrete)
            B.E.portal_relogio(lembrete)
        self.assertEqual(enviar.call_count, 2)
        primeiro, segundo = enviar.call_args_list
        self.assertEqual(segundo.args[0].replace("⏰ Lembrete — ", "", 1), primeiro.args[0])
        self.assertEqual(segundo.kwargs, primeiro.kwargs)
        self.assertEqual(P.ler_pedido(pasta)["avisado_admin_em"], lembrete.isoformat())
