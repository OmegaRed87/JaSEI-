#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_correio.py - Envia e-mail pela caixa da unidade no correio da Prefeitura (Zimbra), pela mesma
porta do webmail (HTTPS). É o único caminho que funciona de fora da rede da Prefeitura: as portas de
e-mail (SMTP/IMAP) são fechadas para fora e o domínio recusa mensagem que não saia dos seus servidores.

  python sei_correio.py teste DESTINO     entra na caixa guardada e manda uma mensagem de teste a DESTINO

A credencial vem de  python sei_credencial.py salvar-correio  (nunca é impressa nem gravada aqui).
Só envia; não lê, não apaga e não move mensagens da caixa.
"""
import json
import sys
import urllib.error
import urllib.request

URL = "https://correio.goiania.go.gov.br/service/soap"
AGENTE = "Mozilla/5.0 (X11; Linux aarch64) JaSEI"     # o Cloudflare da Prefeitura barra agente vazio


class ErroCorreio(Exception):
    """Mensagem pronta para mostrar ao servidor."""


def _chamar(corpo, token=None, espera=40):
    contexto = {"_jsns": "urn:zimbra", "userAgent": {"name": "JaSEI"}}
    if token:
        contexto["authToken"] = {"_content": token}
    pedido = urllib.request.Request(URL, data=json.dumps({"Header": {"context": contexto}, "Body": corpo}).encode("utf-8"),
                                    headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": AGENTE})
    try:
        with urllib.request.urlopen(pedido, timeout=espera) as r:
            bruto = r.read()
    except urllib.error.HTTPError as e:              # o Zimbra devolve o erro em JSON com HTTP 500
        bruto = e.read()
    except OSError as e:
        raise ErroCorreio(f"O correio da Prefeitura não respondeu ({type(e).__name__}).") from None
    try:
        resposta = json.loads(bruto)["Body"]
    except Exception:
        raise ErroCorreio("O correio da Prefeitura devolveu uma resposta que não é do Zimbra "
                          "(pode ser bloqueio do Cloudflare).") from None
    if "Fault" in resposta:
        falha = resposta["Fault"]
        codigo = falha.get("Detail", {}).get("Error", {}).get("Code", "")
        if codigo == "account.AUTH_FAILED":
            raise ErroCorreio("O correio recusou o endereço ou a senha. Guarde de novo com "
                              "sei_credencial.py salvar-correio.")
        raise ErroCorreio(f"O correio recusou o pedido: {falha.get('Reason', {}).get('Text', codigo)[:160]}")
    return resposta


def entrar(usuario, senha):
    """Devolve o token da sessão no Zimbra."""
    r = _chamar({"AuthRequest": {"_jsns": "urn:zimbraAccount", "account": {"by": "name", "_content": usuario},
                                 "password": {"_content": senha}}})["AuthResponse"]
    if r.get("twoFactorAuthRequired"):
        raise ErroCorreio("A caixa tem verificação em duas etapas. Crie uma senha de aplicativo nas configurações "
                          "do correio e guarde-a com sei_credencial.py salvar-correio.")
    return r["authToken"][0]["_content"]


def enviar(para, assunto, texto, credencial=None, html=None):
    """Manda uma mensagem pela caixa guardada: texto simples e, se vier html, também a versão com formatação (o
    programa de e-mail de quem recebe mostra a que souber). Devolve o identificador da mensagem enviada."""
    if credencial is None:
        from sei_credencial import ler_correio
        credencial = ler_correio()
    if not credencial:
        raise ErroCorreio("Não há credencial do correio guardada: rode sei_credencial.py salvar-correio.")
    if "@" not in (para or ""):
        raise ErroCorreio("O endereço de destino não é um e-mail.")
    token = entrar(credencial["usuario"], credencial["senha"])
    r = _chamar({"SendMsgRequest": {"_jsns": "urn:zimbraMail", "m": {
        "e": [{"t": "t", "a": para.strip()}], "su": {"_content": assunto},
        "mp": [{"ct": "text/plain", "content": {"_content": texto}}] if not html else
              [{"ct": "multipart/alternative", "mp": [{"ct": "text/plain", "content": {"_content": texto}},
                                                      {"ct": "text/html", "content": {"_content": html}}]}]}}}, token)
    return r["SendMsgResponse"]["m"][0]["id"]


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "teste":
        print(__doc__)
        sys.exit(1)
    try:
        enviar(sys.argv[2], "Teste do Já SEI!",
               "Mensagem de teste do Já SEI!: o envio de e-mail pela caixa da unidade está funcionando.")
    except ErroCorreio as e:
        print(f"Não enviei: {e}")
        sys.exit(1)
    print(f"Mensagem de teste enviada a {sys.argv[2]}. Confira a caixa de entrada e os Enviados da caixa da unidade.")
