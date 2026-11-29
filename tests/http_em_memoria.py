"""Executa o handler HTTP real sobre fluxos locais de bytes, sem sockets."""

from http.client import HTTPConnection, HTTPResponse
from io import BytesIO


class Conexao:
    def __init__(self, entrada=b""):
        self.entrada = entrada
        self.saida = bytearray()

    def makefile(self, modo, *args):
        return BytesIO(self.entrada)

    def sendall(self, dados):
        self.saida.extend(dados)

    def settimeout(self, _):
        pass


def requisitar(atendente, metodo, caminho, corpo=None, cabecalhos=None, *, servidor=None, host="127.0.0.1"):
    cliente = HTTPConnection(host)
    envio = Conexao()
    cliente.sock = envio
    cliente.request(metodo, caminho, body=corpo, headers=cabecalhos or {})
    conexao = Conexao(bytes(envio.saida))
    atendente(conexao, ("127.0.0.1", 0), servidor)
    resposta = HTTPResponse(Conexao(bytes(conexao.saida)), method=metodo)
    resposta.begin()
    return resposta
