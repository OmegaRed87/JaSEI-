#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_painel.py - Painel do gestor do Já SEI!: serviço HTTP (só biblioteca padrão) em 127.0.0.1:8789, sob /painel.
Serve a página, a entrada (código ou link pelo Telegram, convite) e a API de dados, sempre filtrada pelo que a
sessão pode ver. Não importa jasei nem sei_bot.

    python sei_painel.py servir [porta]
"""
import base64
import html
import ipaddress
import json
import re
import socket
import sys
import threading
import time
from datetime import datetime
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import sei_painel_acesso as A
import sei_painel_dados as D
import sei_unidades
import sei_visibilidade

PORTA = 8789
PAGINA = Path(__file__).resolve().parent / "painel"
COOKIE = "painel_sessao"
MAX_CORPO = 4096
MAX_CONEXOES = 8
MAX_POR_IP = 6                                 # a rede da Prefeitura sai toda por um endereço só
ESPERA_CONEXAO = 1.0                           # segundos esperando vaga antes de responder 503
TEMPO_MINIMO_PEDIR = 2.5                       # atraso mínimo comum às respostas de /api/pedir
_CONEXOES = threading.BoundedSemaphore(MAX_CONEXOES)
PAPEIS = {"prefeito": "Prefeito", "secretario": "Secretário"}   # papel do convidado como aparece na tela
ESTATICOS = {"": "text/html; charset=utf-8", "index.html": "text/html; charset=utf-8",
             "painel.css": "text/css; charset=utf-8", "painel.js": "text/javascript; charset=utf-8",
             "marca_prefeitura.png": "image/png"}
CABECALHOS = {"X-Robots-Tag": "noindex", "X-Frame-Options": "DENY", "Cache-Control": "no-store",
              "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
              "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}


def enviar_telegram(chat, texto, link):
    """Manda `texto` (com {link} trocado pelo link) ao chat; True se o Telegram aceitou. Nunca levanta erro.
    O timeout de rede fica abaixo de TEMPO_MINIMO_PEDIR."""
    try:
        token = json.loads(A.ARQ_TELEGRAM.read_text(encoding="utf-8"))["token"]
        dados = json.dumps({"chat_id": chat, "text": texto.replace("{link}", link or ""),
                            "disable_web_page_preview": True}).encode("utf-8")
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=dados,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _avisar_dono(texto):
    """Aviso ao dono do robô (chat_id do telegram.json) — usado pelos convites."""
    chat = json.loads(A.ARQ_TELEGRAM.read_text(encoding="utf-8"))["chat_id"]
    if not enviar_telegram(chat, texto, ""):
        raise OSError("telegram")


def _pagina(titulo, *paragrafos, formulario=None, acao="/painel/autorizar", botao="Autorizar este acesso"):
    """Página pequena montada aqui, com todo dado escapado."""
    e = html.escape
    corpo = "".join(f"<p>{e(p)}</p>" for p in paragrafos)
    if formulario:
        corpo += (f'<form method="post" action="{e(acao)}"><input type="hidden" name="t" value="{e(formulario)}">'
                  f'<button type="submit">{e(botao)}</button></form>')
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{e(titulo)}</title>'
            f'<link rel="stylesheet" href="/painel/painel.css"></head><body><main><h1>{e(titulo)}</h1>{corpo}</main>'
            '</body></html>').encode("utf-8")


def _n(v, casas=0):
    """Número no formato brasileiro (milhar com ponto, decimal com vírgula)."""
    if v is None:
        return "sem dado"
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _dh(iso):
    """'2026-11-19T14:05:00' -> '19/11/2026, às 14:05' (o arquivo é aberto depois: o ano sempre aparece)."""
    d = datetime.fromisoformat(iso)
    return f"{d:%d/%m/%Y, às %H:%M}"


def apresentacao(g, agora=None):
    """Arquivo único (HTML + CSS + marca embutidos, sem script) com a camada 1: sem nome de pessoa nem número de processo."""
    e, agora = html.escape, agora or datetime.now()
    css = (PAGINA / "painel.css").read_text(encoding="utf-8")
    marca = base64.b64encode((PAGINA / "marca_prefeitura.png").read_bytes()).decode()
    texto = (PAGINA / "index.html").read_text(encoding="utf-8")
    cartoes = re.search(r'<div class="apresentacao">.*?(?=\s*<h3 class="titulo-bloco">)', texto, re.S).group(0)
    lido = f"Última leitura no SEI: {_dh(g['lido_em'])}." if g.get("lido_em") else ""
    itens = [("processos_acompanhados", "processos na caixa das unidades"), ("unidades", "unidades acompanhadas"),
             ("documentos_lidos", "documentos lidos"), ("analises_feitas", "análises feitas"),
             ("minutas_preparadas", "minutas preparadas"), ("prioridade_alta", "processos de prioridade alta"),
             ("entradas_mes", "entradas no mês"), ("saidas_mes", "saídas no mês")]
    numeros = "".join(f'<div class="numero"><div class="valor">{e(_n(g.get(k)))}</div><div class="rotulo">{e(r)}</div></div>'
                      for k, r in itens)
    mediano = g.get("dias_medianos_na_unidade")
    numeros += (f'<div class="numero"><div class="valor">{e(_n(mediano, 1))}</div>'
                '<div class="rotulo">tempo mediano na unidade (dias)</div></div>')
    desde = "".join(f"<li><strong>{e(sigla)}</strong><span>desde {e(_dh(dia + 'T00:00:00')[:10])}</span></li>"
                    for sigla, dia in sorted((g.get("desde") or {}).items()))
    corpo = (f'<p class="nota">Gerado em {e(_dh(agora.isoformat()))}. {e(lido)}</p>{cartoes}'
             f'<h3 class="titulo-bloco">Números gerais</h3><div class="numeros">{numeros}</div>'
             f'<h3 class="titulo-bloco">Desde quando há dados</h3><ul class="desde">{desde}</ul>')
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            f'<title>Painel do Já SEI!</title><style>{css}</style></head><body>'
            f'<header class="topo"><div class="largura topo-linha"><img class="marca" alt="Prefeitura de Goiânia" '
            f'width="152" height="80" src="data:image/png;base64,{marca}"><div class="topo-texto">'
            '<div class="topo-orgao">Secretaria Municipal de Infraestrutura Urbana</div>'
            '<div>Painel do gestor do Já SEI!</div></div></div></header><div class="faixa-laranja"></div>'
            f'<main class="largura">{corpo}</main></body></html>').encode("utf-8")


class Atendente(BaseHTTPRequestHandler):
    timeout = 10                                               # corpo lento não segura uma das 8 vagas

    _por_ip = {}
    _trava_ip = threading.Lock()
    _ip_reservado = None

    def parse_request(self):
        if not super().parse_request():
            return False
        ip = self._ip()
        with self._trava_ip:
            total = self._por_ip.get(ip, 0)
            if total < MAX_POR_IP:
                self._por_ip[ip] = total + 1
                self._ip_reservado = ip
                if self.command != "POST":       # o prazo é só para receber o pedido; montar os números pode demorar
                    self._prazo.cancel()
                return True
        self._responder(429, {"erro": "Há muitas conexões deste endereço. Tente de novo em instantes."})
        return False

    def _encerrar(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def log_message(self, *a):
        pass

    def handle(self):
        inicio = time.monotonic()
        vaga = _CONEXOES                                        # a mesma vaga que se pegou é a que se devolve
        if not vaga.acquire(timeout=ESPERA_CONEXAO):
            try:
                cab = "".join(f"{k}: {v}\r\n" for k, v in CABECALHOS.items()).encode()
                self.connection.sendall(b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n"
                                        b"Retry-After: 5\r\nConnection: close\r\n" + cab + b"\r\n")
            except OSError:
                pass
            return
        self._prazo = threading.Timer(inicio + self.timeout - time.monotonic(), self._encerrar)
        try:
            self._prazo.start()
            super().handle()
        finally:
            self._prazo.cancel()
            if self._ip_reservado is not None:
                with self._trava_ip:
                    ip = self._ip_reservado
                    self._por_ip[ip] -= 1
                    if not self._por_ip[ip]:
                        del self._por_ip[ip]
            vaga.release()

    def send_response(self, codigo, mensagem=None):
        self._vistos = set()
        super().send_response(codigo, mensagem)

    def send_header(self, k, v):
        self._vistos.add(k.lower())
        super().send_header(k, v)

    def end_headers(self):
        for k, v in CABECALHOS.items():                        # vale também para os erros do próprio http.server
            if k.lower() not in self._vistos:
                super().send_header(k, v)
        super().end_headers()

    def _ip(self):
        # Só o último item do X-Forwarded-For (o que o proxy local acrescenta) vale; CF-Connecting-IP é forjável.
        if self.client_address[0] in ("127.0.0.1", "::1"):
            valores = self.headers.get_all("X-Forwarded-For", [])
            if valores:
                real = valores[-1].rsplit(",", 1)[-1].strip()
                try:
                    ip = ipaddress.ip_address(real)
                    ip = getattr(ip, "ipv4_mapped", None) or ip
                    # Quem tem IPv6 troca de endereço à vontade dentro do /64: o limite vale para o prefixo.
                    return str(ipaddress.ip_network((int(ip), 64), strict=False) if ip.version == 6 else ip)
                except ValueError:
                    pass
        return self.client_address[0]

    def _navegador(self):
        return (self.headers.get("User-Agent") or "")[:200]

    def _token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get(COOKIE)
        except Exception:
            return None
        return c.value if c else None

    def _responder(self, codigo, corpo=None, tipo="application/json; charset=utf-8", extra=()):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo or {}, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        for k, v in {"Content-Type": tipo, "Content-Length": str(len(dados))}.items():
            self.send_header(k, v)
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(dados)

    def _cookie(self, token):
        """Cabeçalho que grava (ou, sem token, apaga) a sessão."""
        return ("Set-Cookie", f"{COOKIE}={token or ''}; Max-Age={int(A.VALIDADE_SESSAO.total_seconds()) if token else 0}; "
                              "Path=/painel; HttpOnly; Secure; SameSite=Strict")

    def _corpo(self):
        """Bytes do corpo (Content-Length conferido antes de ler); None se já respondeu o erro."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self._responder(400, {"erro": "Pedido mal formado."})
        elif n > MAX_CORPO:
            self._responder(413, {"erro": "Pedido grande demais."})
        else:
            corpo = self.rfile.read(n)
            self._prazo.cancel()
            return corpo
        return None

    def _json(self):
        bruto = self._corpo()
        if bruto is None:
            return None
        try:
            d = json.loads(bruto or b"{}")
        except ValueError:
            d = None
        if not isinstance(d, dict):
            self._responder(400, {"erro": "O pedido não veio no formato esperado."})
            return None
        return d

    def _exigir(self, camada=None):
        """Sessão da requisição ou None (já respondeu 401/403)."""
        token = self._token()
        s = A.sessao(token) if token else None
        if not s:
            self._responder(401, {"erro": "Sessão vencida. Entre de novo."}, extra=[self._cookie(None)] if token else ())
            return None
        if camada and camada not in s["permissoes"]["camadas"]:
            self._responder(403, {"erro": "Você não tem acesso a esta parte."})
            return None
        return s

    def _dados(self, s, camada, unidade, chave, funcao, siglas):
        A.registrar_acesso(s["quem"], "consulta", camada=camada, unidade=unidade, ip=self._ip())
        try:
            dados = D.em_cache(chave, funcao, siglas=siglas) if s["permissoes"].get("admin") else funcao()
        except sei_visibilidade.InspecaoIndisponivel:
            return self._responder(503, {"erro": "As coletas estão indisponíveis agora. Tente novamente em instantes."})
        except Exception as e:
            print(f"[painel] erro em {chave}: {type(e).__name__}: {e}", flush=True)
            return self._responder(500, {"erro": "Não consegui montar os números agora."})
        self._responder(200, dados)

    @staticmethod
    def _recorte(s):
        perm = s["permissoes"]
        return {} if perm.get("admin") else {"pode_ver": sei_visibilidade.filtro_caixas(perm.get("restritos", ()))}

    def do_GET(self):
        url = urlsplit(self.path)
        caminho = url.path if url.path == "/painel" or url.path.startswith("/painel/") else "/painel" + url.path   # o Funnel pode tirar o prefixo
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if caminho == "/painel":
            caminho = "/painel/"
        if not caminho.startswith("/painel/"):
            return self._responder(404, {"erro": "Não encontrado."})
        nome = caminho[len("/painel/"):]
        if nome in ESTATICOS:
            if not (PAGINA / (nome or "index.html")).is_file():
                return self._responder(404, {"erro": "Não encontrado."})
            return self._responder(200, (PAGINA / (nome or "index.html")).read_bytes(), ESTATICOS[nome])
        if nome == "autorizar":
            p = A.pedido_do_link(q.get("t", ""))
            if not p:
                return self._responder(404, _pagina("Link vencido", "Este pedido de acesso venceu ou já foi usado. "
                                                    "Peça um novo na tela do Painel."), "text/html; charset=utf-8")
            return self._responder(200, _pagina(
                "Autorizar acesso ao Painel", f"Pedido feito em {datetime.fromisoformat(p['quando']):%d/%m/%Y, às %H:%M}, pelo endereço {p['ip']}.",
                f"Navegador: {p['navegador']}", "Só autorize se foi você quem pediu.", formulario=q["t"]),
                "text/html; charset=utf-8")
        if nome == "convite":
            # o GET só mostra o botão: robô de pré-visualização de link não pode gastar o convite
            return self._responder(200, _pagina("Entrar no Painel do Já SEI!", "Toque no botão para entrar.",
                                                formulario=q.get("t", ""), acao="/painel/convite", botao="Entrar"),
                                   "text/html; charset=utf-8")
        if nome == "entrar":
            # o GET só mostra o botão: a pré-visualização do Telegram não pode gastar o link
            return self._responder(200, _pagina("Entrar no Painel do Já SEI!", "Toque no botão para entrar.",
                                                formulario=q.get("t", ""), acao="/painel/entrar", botao="Entrar"),
                                   "text/html; charset=utf-8")
        if nome == "api/espera":
            r = A.situacao_do_pedido(q.get("pedido", ""))
            return self._responder(200, {"situacao": r["situacao"]}, extra=[self._cookie(r["sessao"])] if r["sessao"] else ())
        if nome == "api/eu":
            s = self._exigir()
            if not s:
                return
            eu = {"nome": s["nome"], "permissoes": s["permissoes"],
                  "nomes": {u: sei_unidades.perfis()[u].get("nome", u) for u in s["permissoes"]["unidades"]
                            if u in sei_unidades.perfis()}}
            if s.get("papel"):
                eu["papel"] = PAPEIS.get(s["papel"], s["papel"])
            return self._responder(200, eu)
        if nome == "api/geral":
            s = self._exigir(1)
            return s and self._dados(s, 1, None, "geral", lambda: D.geral(**self._recorte(s)), list(sei_unidades.perfis()))
        if nome == "api/apresentacao":
            s = self._exigir(1)
            if not s:
                return
            if not s["permissoes"].get("admin"):
                return self._responder(403, {"erro": "Só o administrador baixa a apresentação."})
            A.registrar_acesso(s["quem"], "apresentacao", ip=self._ip())
            try:
                g = D.em_cache("geral", D.geral, siglas=list(sei_unidades.perfis()))
                arquivo = apresentacao(g)
            except Exception as e:
                print(f"[painel] erro na apresentação: {type(e).__name__}: {e}", flush=True)
                return self._responder(500, {"erro": "Não consegui montar a apresentação agora."})
            return self._responder(200, arquivo, "text/html; charset=utf-8", extra=[
                ("Content-Disposition", f'attachment; filename="painel-ja-sei-{datetime.now():%Y-%m-%d}.html"')])
        if nome == "api/comparativo":
            s = self._exigir(2)
            if s:
                linhas = s["permissoes"]["linhas"]
                self._dados(s, 2, None, "comparativo|" + ",".join(sorted(linhas)), lambda: D.comparativo(linhas, **self._recorte(s)), linhas)
            return
        if nome == "api/unidade":
            s = self._exigir()
            if not s:
                return
            sigla, perm = q.get("sigla", ""), s["permissoes"]
            if sigla not in sei_unidades.perfis():
                return self._responder(404, {"erro": "Unidade não encontrada."})
            if 3 not in perm["camadas"] or sigla not in perm["unidades"]:
                return self._responder(403, {"erro": "Você não tem acesso a esta unidade."})
            pessoas = bool(perm.get("admin"))
            return self._dados(s, 3, sigla, f"unidade|{sigla}|{pessoas}", lambda: D.unidade(sigla, pessoas, **self._recorte(s)), [sigla])
        self._responder(404, {"erro": "Não encontrado."})

    def do_POST(self):
        if any(origem != A.ENDERECO_PUBLICO for origem in self.headers.get_all("Origin", [])):
            return self._responder(403, {"erro": "Origem não permitida."})
        nome = urlsplit(self.path).path
        if nome != "/painel" and not nome.startswith("/painel/"):                 # o Funnel pode tirar o prefixo
            nome = "/painel" + nome
        if nome == "/painel/autorizar":
            bruto = self._corpo()
            if bruto is None:
                return
            t = parse_qs(bruto.decode("utf-8", "replace")).get("t", [""])[0]
            if A.autorizar_link(t):
                return self._responder(200, _pagina("Acesso autorizado", "Pode voltar ao outro aparelho: ele entra sozinho."),
                                       "text/html; charset=utf-8")
            return self._responder(404, _pagina("Link vencido", "Este pedido de acesso venceu ou já foi usado."),
                                   "text/html; charset=utf-8")
        if nome == "/painel/convite":
            bruto = self._corpo()
            if bruto is None:
                return
            token = A.entrar_por_convite(parse_qs(bruto.decode("utf-8", "replace")).get("t", [""])[0], self._ip(),
                                         self._navegador(), _avisar_dono, sessao_atual=self._token())
            if not token:
                return self._responder(403, _pagina("Convite sem validade", "Este convite venceu, foi cancelado ou já "
                                                    "foi aberto em outro navegador. Peça um novo ao administrador."),
                                       "text/html; charset=utf-8")
            return self._responder(302, b"", "text/plain", extra=[("Location", "/painel/"), self._cookie(token)])
        if nome == "/painel/entrar":
            bruto = self._corpo()
            if bruto is None:
                return
            token = A.entrar_por_link_direto(parse_qs(bruto.decode("utf-8", "replace")).get("t", [""])[0],
                                             self._ip(), self._navegador())
            if not token:
                return self._responder(403, _pagina("Link sem validade", "Este link já foi usado ou venceu. "
                                                    "Peça outro no robô, no botão 📊 Painel."), "text/html; charset=utf-8")
            return self._responder(302, b"", "text/plain", extra=[("Location", "/painel/"), self._cookie(token)])
        if nome == "/painel/api/pedir":
            d = self._json()
            if d is None:
                return
            inicio = time.monotonic()
            base = (A.ENDERECO_PUBLICO or f"http://127.0.0.1:{PORTA}").rstrip("/")
            r = A.pedir_codigo(str(d.get("matricula", ""))[:64], self._ip(), self._navegador(),
                               lambda chat, texto, link: enviar_telegram(chat, texto, f"{base}/painel/autorizar?t={link}"))
            time.sleep(max(0.0, TEMPO_MINIMO_PEDIR - (time.monotonic() - inicio)))
            return self._responder(200, r)
        if nome == "/painel/api/codigo":
            d = self._json()
            if d is None:
                return
            token = A.conferir_codigo(str(d.get("pedido", "")), str(d.get("codigo", "")))
            if not token:
                return self._responder(401, {"erro": "Código errado ou vencido."})
            return self._responder(200, {"ok": True}, extra=[self._cookie(token)])
        if nome == "/painel/api/sair":
            if self._corpo() is None:
                return
            if self._token():
                A.encerrar(self._token())
            return self._responder(200, {"ok": True}, extra=[self._cookie(None)])
        self._responder(404, {"erro": "Não encontrado."})


def servir(porta=PORTA, endereco="127.0.0.1"):
    servidor = ThreadingHTTPServer((endereco, porta), Atendente)
    servidor.daemon_threads = True
    return servidor


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] != "servir":
        print(__doc__)
        sys.exit(1)
    s = servir(int(sys.argv[2]) if len(sys.argv) > 2 else PORTA)
    print(f"[painel] atendendo em http://127.0.0.1:{s.server_address[1]}/painel/", flush=True)
    s.serve_forever()
