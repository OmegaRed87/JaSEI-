"""2026-11-14.5: anexos do SEI baixados direto pelo Python (fora do Chrome), em partes, com teto de tamanho."""
import http.server
import threading
import unittest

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
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), Servidor)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()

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
