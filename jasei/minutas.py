"""Versão visível, aprovação e recibo de criação de uma minuta no SEI."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import secrets
import time

import sei_unidades
from sei_texto import so_digitos
from jasei.anexos import gravar_duravel
from jasei.despacho_medicao import texto_do_corpo

NIVEIS = {"P": "Público", "R": "Restrito", "S": "Sigiloso"}
EXPIRADA = "A versão ou a confirmação mudou. Abra a minuta atual em /minutas e confira o texto."
INCERTA = ("Criação com resultado incerto. Confira a árvore e o texto no SEI antes de qualquer outra ação. "
           "Esta minuta está bloqueada para nova criação.")
CAMPOS = ("id", "numero", "modo", "tipo", "tipo_sei", "assunto", "destinatario", "modelo_id", "nome_arvore",
          "numero_peca", "numerada", "texto", "texto_usuario", "html", "processos_link", "versao_evidencias")
VALIDADE = 900


def resumo(dados):
    return hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def versao(m, *, nivel=False):
    dados = {k: m.get(k) for k in CAMPOS}
    dados["numerada"] = bool(dados["numerada"])
    dados["unidade"] = sei_unidades.ativa()
    if nivel:
        dados["nivel_acesso"] = m.get("nivel_acesso")
        dados["hipotese_legal"] = m.get("hipotese_legal")
    return resumo(dados)


def referencia(m):
    """Até 16 caracteres para a versão no limite de 64 bytes de callback_data."""
    return versao(m, nivel=True)[:16]


def vinculada(m):
    return bool(m.get("numero_sei") or m.get("documento_sei") or m.get("status") == "no_sei")


class _Visibilidade(HTMLParser):
    oculto = False

    def handle_starttag(self, tag, attrs):
        if any(nome == "hidden" for nome, _ in attrs):
            self.oculto = True


def html_compativel(texto, html):
    if not html:
        return True
    if not isinstance(html, str) or re.search(
            r"(?i)<(?:script|style|object|iframe|embed|form|img|svg|link|meta)\b|<[^>]+\s(?:on\w+|hidden)\s*=|"
            r"(?:javascript\s*:|display\s*:\s*none|visibility\s*:\s*hidden)", html):
        return False

    parser = _Visibilidade()
    parser.feed(html)
    if parser.oculto:
        return False

    def normalizar(t):
        return " ".join(re.sub(r"\*\*(.+?)\*\*", r"\1", t).split())

    # Atributos entre aspas podem conter ">" e não fazem parte do corpo.
    marcas = re.sub(r"""<([a-zA-Z][\w:-]*)(?:[^>"']|"[^"]*"|'[^']*')*>""", r"<\1>", html)
    return normalizar(texto or "") == normalizar(texto_do_corpo(marcas))


def invalidar(m, *, html=True):
    if html:
        m.pop("html", None)
    for campo in ("conformidade_seinfra", "versao_conformidade", "versao_aprovada", "confirmacao_criar"):
        m.pop(campo, None)
    if not vinculada(m):
        m["status"] = "rascunho"


def avaliar(m):
    """Chamar só para uma nova saída, sem herdar o parecer anterior."""
    c = m.get("conformidade_seinfra")
    if isinstance(c, dict) and c.get("situacao"):
        m["versao_conformidade"] = versao(m)
    else:
        m.pop("versao_conformidade", None)


def parecer(m):
    c = m.get("conformidade_seinfra")
    return c if isinstance(c, dict) and m.get("versao_conformidade") == versao(m) else {}


def conforme(m):
    c = parecer(m)
    itens = c.get("itens")
    return (str(c.get("situacao", "")).strip().lower() == "conforme"
            and isinstance(itens, list) and bool(itens)
            and all(isinstance(i, dict) and str(i.get("situacao", "")).strip().lower() in ("conforme", "ok")
                    and bool(str(i.get("criterio") or "").strip()) for i in itens))


def so_ressalvas(m):
    """Avaliação completa, sem nenhum "não conforme", com ao menos uma ressalva."""
    c = parecer(m)
    itens = c.get("itens")
    if not isinstance(itens, list) or not itens or not all(isinstance(i, dict) and i.get("criterio") for i in itens):
        return False
    situacoes = [str(x.get("situacao", "")).strip().lower() for x in [c, *itens]]
    return "com ressalvas" in situacoes and set(situacoes) <= {"conforme", "ok", "com ressalvas"}


def coerencia(m):
    """Não reaproveita aprovação ou parecer antigos após edições ou migração."""
    if m.get("html") and not html_compativel(m.get("texto"), m["html"]):
        invalidar(m)
    if m.get("versao_conformidade") != versao(m):
        m.pop("conformidade_seinfra", None)
        m.pop("versao_conformidade", None)
    if m.get("versao_aprovada") != versao(m):
        m.pop("versao_aprovada", None)
        if m.get("status") == "aprovada" and not vinculada(m):
            m["status"] = "rascunho"
    if (m.get("confirmacao_criar") or {}).get("versao") != versao(m, nivel=True):
        m.pop("confirmacao_criar", None)


def aprovar(m):
    if vinculada(m) or m.get("criacao_incerta"):
        raise ValueError("Esta minuta já está vinculada a uma criação no SEI.")
    if not str(m.get("texto") or "").strip():
        raise ValueError("Confira o texto da minuta antes de aprovar.")
    if not html_compativel(m["texto"], m.get("html")):
        raise ValueError("O texto e o HTML da minuta são diferentes.")
    m.update(status="aprovada", versao_aprovada=versao(m))
    m.pop("confirmacao_criar", None)


def preparar_confirmacao(m, chat):
    if (m.get("status") != "aprovada" or m.get("versao_aprovada") != versao(m)
            or m.get("nivel_acesso") not in NIVEIS.values() or vinculada(m) or m.get("criacao_incerta")):
        raise ValueError(EXPIRADA)
    token = secrets.token_hex(8)
    m["confirmacao_criar"] = {"token": token, "versao": versao(m, nivel=True), "chat": chat,
                               "vence": int(time.time()) + VALIDADE}
    return token


def conferir(m, numero, token, chat):
    c = m.get("confirmacao_criar") or {}
    if (not token or not chat or c.get("token") != token or c.get("chat") != chat
            or not isinstance(c.get("vence"), int) or c["vence"] <= time.time()
            or c.get("versao") != versao(m, nivel=True) or m.get("versao_aprovada") != versao(m)
            or m.get("nivel_acesso") not in NIVEIS.values() or m.get("status") != "aprovada"
            or vinculada(m) or m.get("criacao_incerta") or not so_digitos(numero)
            or so_digitos(m.get("numero", "")) != so_digitos(numero)
            or not html_compativel(m.get("texto"), m.get("html"))):
        raise ValueError(EXPIRADA)


def _recibo(arq):
    return arq.parent / ".criacao" / arq.name


@contextmanager
def trava(arq):
    recibo = _recibo(arq)
    recibo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with recibo.with_suffix(".lock").open("ab") as arquivo:
        fcntl.flock(arquivo, fcntl.LOCK_EX)
        yield recibo


def recuperar(arq, m):
    """O recibo independe do retorno do navegador e do salvamento pelo bot."""
    if not _recibo(arq).exists():
        return m
    try:
        r = json.loads(_recibo(arq).read_text(encoding="utf-8"))
        valido = (isinstance(r, dict) and r.get("id") == m["id"] and r.get("numero") == m.get("numero")
                  and r.get("unidade") == sei_unidades.ativa() and r.get("estado") == "confirmada"
                  and re.fullmatch(r"[0-9]{6,}", str(r.get("numero_sei") or "")))
    except (OSError, ValueError, KeyError):
        valido = False
    if valido:
        m.update(numero_sei=r["numero_sei"], documento_sei=r.get("documento", ""), status="no_sei",
                 nome_gravado=bool(m.get("nome_gravado") or r.get("nome_gravado")))
    else:
        m["criacao_incerta"] = True
    m.pop("confirmacao_criar", None)
    return m


class Criacao:
    """Uma única intenção gravada antes do primeiro ato externo, inclusive a juntada de DWG."""

    def __init__(self, arquivo, numero, token, chat, *, verificar=None):
        self.verificar = verificar
        self.arq, self.numero, self.token, self.chat = Path(arquivo), numero, token, chat
        self.iniciada = False
        self.minuta = self.ler()
        self.tentativa = {"id": self.minuta["id"], "numero": self.minuta["numero"],
                           "unidade": sei_unidades.ativa(), "versao": versao(self.minuta, nivel=True),
                           "iniciada_em": datetime.now().isoformat(timespec="seconds"), "estado": "incerta"}

    def ler(self):
        if self.arq.is_symlink() or not self.arq.is_file():
            raise ValueError(EXPIRADA)
        m = json.loads(self.arq.read_text(encoding="utf-8"))
        if not isinstance(m, dict) or m.get("id") != self.arq.stem:
            raise ValueError(EXPIRADA)
        conferir(m, self.numero, self.token, self.chat)
        return m

    def antes_do_clique(self):
        with trava(self.arq) as recibo:
            m = self.ler()
            if versao(m, nivel=True) != self.tentativa["versao"]:
                raise ValueError(EXPIRADA)
            if self.verificar:
                self.verificar(m)
            if self.iniciada:
                if json.loads(recibo.read_text(encoding="utf-8")) != self.tentativa:
                    raise ValueError(INCERTA)
                return
            if recibo.exists():
                raise ValueError(INCERTA)
            gravar_duravel(recibo, self.tentativa)
            self.iniciada = True

    def concluir(self, resultado):
        if (not self.iniciada or not resultado.get("ok")
                or not re.fullmatch(r"[0-9]{6,}", str(resultado.get("numero_sei") or ""))):
            raise ValueError(INCERTA)
        with trava(self.arq) as recibo:
            if json.loads(recibo.read_text(encoding="utf-8")) != self.tentativa:
                raise ValueError(INCERTA)
            gravar_duravel(recibo, {**self.tentativa, "estado": "confirmada",
                                    "confirmada_em": datetime.now().isoformat(timespec="seconds"),
                                    "numero_sei": resultado["numero_sei"], "documento": resultado["documento"],
                                    "nome_gravado": resultado.get("nome_gravado", False)})
