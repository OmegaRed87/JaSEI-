"""Envio de e-mail pelo Zimbra da Prefeitura (sei_correio) e credencial do correio (sei_credencial)."""
import io
import json
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import sei_correio
import sei_credencial


class _Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _zimbra(*corpos):
    """urlopen simulado: devolve um corpo por chamada e guarda o que foi pedido."""
    pedidos, fila = [], list(corpos)

    def urlopen(pedido, timeout=None):
        pedidos.append(json.loads(pedido.data))
        corpo = fila.pop(0)
        if "Fault" in corpo:                         # o Zimbra devolve a falha com HTTP 500
            raise urllib.error.HTTPError(pedido.full_url, 500, "erro", {}, io.BytesIO(json.dumps({"Body": corpo}).encode()))
        return _Resposta(json.dumps({"Body": corpo}).encode())

    return urlopen, pedidos


CRED = {"usuario": "seinfra.gerest@goiania.go.gov.br", "senha": "segredo"}
AUTH_OK = {"AuthResponse": {"authToken": [{"_content": "TOKEN"}]}}


class EnviarTests(unittest.TestCase):
    def test_entra_e_envia_com_o_token(self):
        urlopen, pedidos = _zimbra(AUTH_OK, {"SendMsgResponse": {"m": [{"id": "257"}]}})
        with patch("sei_correio.urllib.request.urlopen", urlopen):
            self.assertEqual(sei_correio.enviar("fulano@exemplo.com", "Assunto", "Texto", CRED), "257")
        self.assertEqual(pedidos[0]["Body"]["AuthRequest"]["account"]["_content"], CRED["usuario"])
        self.assertEqual(pedidos[1]["Header"]["context"]["authToken"]["_content"], "TOKEN")
        m = pedidos[1]["Body"]["SendMsgRequest"]["m"]
        self.assertEqual((m["e"], m["su"]["_content"], m["mp"][0]["content"]["_content"]),
                         ([{"t": "t", "a": "fulano@exemplo.com"}], "Assunto", "Texto"))

    def test_com_html_vai_texto_e_versao_formatada(self):
        urlopen, pedidos = _zimbra(AUTH_OK, {"SendMsgResponse": {"m": [{"id": "258"}]}})
        with patch("sei_correio.urllib.request.urlopen", urlopen):
            sei_correio.enviar("fulano@exemplo.com", "Assunto", "Texto", CRED, html="<p>Texto <a href='x'>aqui</a></p>")
        partes = pedidos[1]["Body"]["SendMsgRequest"]["m"]["mp"]
        self.assertEqual(partes[0]["ct"], "multipart/alternative")
        self.assertEqual([(x["ct"], x["content"]["_content"]) for x in partes[0]["mp"]],
                         [("text/plain", "Texto"), ("text/html", "<p>Texto <a href='x'>aqui</a></p>")])

    def test_senha_errada_vira_mensagem_clara_e_nao_envia(self):
        urlopen, pedidos = _zimbra({"Fault": {"Reason": {"Text": "authentication failed"},
                                              "Detail": {"Error": {"Code": "account.AUTH_FAILED"}}}})
        with patch("sei_correio.urllib.request.urlopen", urlopen), self.assertRaises(sei_correio.ErroCorreio) as e:
            sei_correio.enviar("fulano@exemplo.com", "A", "T", CRED)
        self.assertIn("recusou o endereço ou a senha", str(e.exception))
        self.assertNotIn("segredo", str(e.exception))
        self.assertEqual(len(pedidos), 1)

    def test_duas_etapas_pede_senha_de_aplicativo(self):
        urlopen, pedidos = _zimbra({"AuthResponse": {"twoFactorAuthRequired": {"_content": "true"},
                                                     "authToken": [{"_content": "PARCIAL"}]}})
        with patch("sei_correio.urllib.request.urlopen", urlopen), self.assertRaises(sei_correio.ErroCorreio) as e:
            sei_correio.enviar("fulano@exemplo.com", "A", "T", CRED)
        self.assertIn("senha de aplicativo", str(e.exception))
        self.assertEqual(len(pedidos), 1)

    def test_resposta_que_nao_e_do_zimbra(self):
        with patch("sei_correio.urllib.request.urlopen", lambda p, timeout=None: _Resposta(b"<html>bloqueado</html>")), \
                self.assertRaises(sei_correio.ErroCorreio) as e:
            sei_correio.entrar("a@b", "x")
        self.assertIn("Cloudflare", str(e.exception))

    def test_sem_credencial_ou_destino_invalido_nao_chama_o_correio(self):
        urlopen, pedidos = _zimbra()
        with patch("sei_correio.urllib.request.urlopen", urlopen):
            with patch("sei_credencial.ler_correio", return_value=None), self.assertRaises(sei_correio.ErroCorreio):
                sei_correio.enviar("fulano@exemplo.com", "A", "T")
            with self.assertRaises(sei_correio.ErroCorreio):
                sei_correio.enviar("sem-arroba", "A", "T", CRED)
        self.assertEqual(pedidos, [])


class CredencialCorreioTests(unittest.TestCase):
    def test_grava_so_para_o_usuario_e_nao_mexe_na_do_sei(self):
        with tempfile.TemporaryDirectory() as d, patch.object(sei_credencial, "PASTA", Path(d) / "cfg"), \
                patch.object(sei_credencial, "ARQ", Path(d) / "cfg" / "credencial.json"):
            self.assertIsNone(sei_credencial.ler_correio())
            sei_credencial.salvar("1526723", "senha-sei")
            sei_credencial.salvar_correio(" Seinfra.Gerest@goiania.go.gov.br ", "senha-correio")
            arq = Path(d) / "cfg" / "correio.json"
            self.assertEqual(sei_credencial.ler_correio(), {"usuario": "seinfra.gerest@goiania.go.gov.br", "senha": "senha-correio"})
            self.assertEqual(stat.S_IMODE(arq.stat().st_mode), 0o600)
            self.assertEqual(sei_credencial.ler()["usuario"], "m1526723")


if __name__ == "__main__":
    unittest.main()
