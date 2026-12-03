"""Revisão do portal: novo.json à prova de queda, nomes de arquivo que não se sobrescrevem, teto com partes e
Content-Length negativo."""
import io
import json
import pathlib
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import sei_portal
from tests.test_portal import PDF, disco_com_espaco

REQ = {"nome": "Empresa X", "doc": "12345678000199", "endereco": "Rua A", "representante": "Fulano",
       "docRep": "12345678901", "email": "a@b.com", "empreendimento": "Res. Teste", "natureza": "juridica",
       "tipo": "loteamento", "modalidade": "aberto", "projetos": ["terraplenagem"], "declarou": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.remendos = [patch.object(sei_portal, "PASTA", Path(self.tmp.name)), patch.dict(sei_portal._novos, clear=True),
                         disco_com_espaco()]
        for r in self.remendos:
            r.start()

    def tearDown(self):
        for r in self.remendos:
            r.stop()
        self.tmp.cleanup()

    def subir(self, r, doc, n=0, conteudo=PDF, nome="m.pdf"):
        return sei_portal.receber_parte(r["id"], r["token"], doc, n, 0, len(conteudo), nome, io.BytesIO(conteudo), len(conteudo))


class AberturaTests(Base):
    def fila(self, processo=""):
        pasta = sei_portal.PASTA / "fila" / "20261114-abcdef01"
        pasta.mkdir(parents=True)
        sei_portal._gravar(pasta, {"id": pasta.name, "token": "t", "estado": "recebido", "criado_em": "2026-11-14T10:00:00",
                                   "recebido_em": "2026-11-14T10:05:00", "requerimento": sei_portal.validar_pedido(REQ),
                                   "arquivos": {}, "processo_sei": processo})
        return pasta

    def test_novo_json_truncado_nao_recomeca_do_zero(self):
        pasta = self.fila("26.18.000009999-1")
        (pasta / "novo.json").write_text('{"numero": "26.18.000009999-1", "anexados": ["Req', encoding="utf-8")
        with self.assertRaises(Exception) as e:
            sei_portal.preparar_abertura(pasta)
        self.assertIn("novo.json", str(e.exception))

    def test_numero_do_pedido_entra_no_novo_json(self):
        pasta = self.fila("26.18.000009999-1")
        novo = json.loads(sei_portal.preparar_abertura(pasta).read_text(encoding="utf-8"))
        self.assertEqual(novo["numero"], "26.18.000009999-1")

    def test_queda_no_meio_da_gravacao_preserva_o_novo_json_anterior(self):
        pasta = self.fila()
        (pasta / "novo.json").write_text('{"numero": "26.18.000000001-1"}', encoding="utf-8")
        original = pathlib.Path.write_text

        def cai_no_meio(self, dados, *a, **k):
            if self.name.endswith(".tmp.json") and self.name.startswith(".novo-"):
                original(self, dados[:20], *a, **k)
                raise OSError("queda")
            return original(self, dados, *a, **k)
        with patch.object(pathlib.Path, "write_text", cai_no_meio):
            try:
                sei_portal.preparar_abertura(pasta)
            except OSError:
                pass
        self.assertEqual(json.loads((pasta / "novo.json").read_text(encoding="utf-8"))["numero"], "26.18.000000001-1")


class RecebimentoTests(Base):
    def test_outro_projeto_com_mesmo_nome_curto_nao_apaga_o_arquivo_do_projeto(self):
        r = sei_portal.criar_pedido({**REQ, "outro_projeto": "Terraplenagem"}, "1.1.1.1")
        a = self.subir(r, "memorial-terraplenagem")["arquivo"]
        b = self.subir(r, "memorial-outro")["arquivo"]
        self.assertNotEqual(a, b)
        pasta = sei_portal.PASTA / "recebendo" / r["id"]
        self.assertTrue((pasta / a).exists() and (pasta / b).exists())

    def test_reenvio_do_mesmo_campo_mantem_o_nome(self):
        r = sei_portal.criar_pedido(REQ, "1.1.1.4")
        a = self.subir(r, "memorial-terraplenagem")["arquivo"]
        self.assertEqual(self.subir(r, "memorial-terraplenagem")["arquivo"], a)

    def test_barra_no_outro_projeto_nao_vira_caminho(self):
        r = sei_portal.criar_pedido({**REQ, "outro_projeto": "Drenagem a/b"}, "1.1.1.2")
        final = self.subir(r, "memorial-outro")["arquivo"]
        self.assertNotIn("/", final)
        self.assertTrue((sei_portal.PASTA / "recebendo" / r["id"] / final).exists())

    def test_partes_em_andamento_contam_no_teto_do_pedido(self):
        with patch.object(sei_portal, "MAX_PEDIDO", 1000), patch.object(sei_portal, "MAX_ARQUIVO", 900):
            r = sei_portal.criar_pedido(REQ, "1.1.1.3")
            corpo = b"%PDF-" + b"x" * 795
            sei_portal.receber_parte(r["id"], r["token"], "dimensionamento", 0, 0, 900, "c.pdf", io.BytesIO(corpo), 800)
            with self.assertRaises(sei_portal.Recusa) as e:
                sei_portal.receber_parte(r["id"], r["token"], "dimensionamento", 1, 0, 900, "c.pdf", io.BytesIO(corpo), 800)
            self.assertEqual(e.exception.codigo, 413)

    def test_content_length_negativo_e_recusado(self):
        class H(sei_portal.Atendente):
            def __init__(s):
                s.rfile = io.BytesIO(b"{" + b" " * 200_000 + b"}")
        h = H()
        with self.assertRaises(sei_portal.Recusa) as e:
            h._json(-1)
        self.assertEqual(e.exception.codigo, 400)
        self.assertEqual(h.rfile.tell(), 0)

    def test_atender_com_tamanho_negativo_responde_400(self):
        class H(sei_portal.Atendente):
            def __init__(s):
                s.headers = Message()
                s.headers["Content-Length"] = "-5"
                s.respostas = []

            def _responder(s, codigo, corpo, tipo=None):
                s.respostas.append(codigo)
        h = H()
        chamou = []
        h._atender(lambda t: chamou.append(t) or {})
        self.assertEqual((h.respostas, chamou), ([400], []))


if __name__ == "__main__":
    unittest.main()
