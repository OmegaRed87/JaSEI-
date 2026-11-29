"""2026-11-14.5: anexos do SEI baixados direto pelo Python (fora do Chrome), em partes, com teto de tamanho."""
import http.server
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.http_em_memoria import requisitar

import sei_caixa

CORPO = b"%PDF-1.4 " + b"x" * 300_000


class Servidor(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.cookie = self.headers.get("Cookie")
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        if "sem-tamanho" not in self.path:
            self.send_header("Content-Length", str(len(CORPO)))
        self.end_headers()
        self.wfile.write(CORPO)

    def log_message(self, *a):
        pass


class BaixarDiretoTests(unittest.TestCase):
    def setUp(self):
        self.srv = SimpleNamespace()
        self.url = "http://sei.test"
        self.enterContext(patch("urllib.request.HTTPHandler.http_open", side_effect=self._abrir))

    def _abrir(self, pedido):
        resposta = requisitar(Servidor, pedido.get_method(), urlsplit(pedido.full_url).path,
                               cabecalhos=dict(pedido.header_items()), servidor=self.srv, host="sei.test")
        resposta.url = pedido.full_url
        resposta.msg = resposta.reason
        return resposta

    def test_baixa_com_cookie(self):
        tipo, dados = sei_caixa.baixar_direto(self.url + "/a", {"Cookie": "PHPSESSID=x"}, 1_000_000)
        self.assertEqual(("application/pdf", CORPO), (tipo, dados))
        self.assertEqual("PHPSESSID=x", self.srv.cookie)

    def test_teto_pelo_cabecalho_e_sem_ele(self):
        for caminho in ("/a", "/sem-tamanho"):
            motivo, dados = sei_caixa.baixar_direto(self.url + caminho, {}, 100_000)
            self.assertIsNone(dados)
            self.assertIn("arquivo grande", motivo)


if __name__ == "__main__":
    unittest.main()
