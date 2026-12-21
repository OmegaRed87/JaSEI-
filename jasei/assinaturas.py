"""Confirmações efêmeras de assinatura. Não guardar senha nem texto no histórico da fila."""
from dataclasses import dataclass
import hashlib
import re
import secrets
import threading
import time

VALIDADE = 600
_trava = threading.Lock()
_previas = {}


def numero_documento(nome):
    m = re.search(r"\(([0-9]{6,})\)\s*$", nome or "")
    return m.group(1) if m else ""


def versao(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Previa:
    chat: int
    unidade: str
    processo: str
    numsei: str
    id_documento: str
    usuario: str
    orgao: str
    cargo: str
    guardada: bool
    nome: str
    texto: str
    coassinatura: bool
    vence: int

    def confirmacao(self):
        return {"chat": self.chat, "unidade": self.unidade, "processo": self.processo, "numsei": self.numsei,
                "id_documento": self.id_documento, "usuario": self.usuario, "orgao": self.orgao,
                "cargo": self.cargo, "versao": versao(self.texto), "vence": self.vence}


def guardar(previa):
    """Uma prévia nova do mesmo documento substitui a anterior do mesmo operador."""
    token = secrets.token_urlsafe(18)
    with _trava:
        for chave, (p, _) in list(_previas.items()):
            if p.vence <= time.time() or (p.chat, p.unidade, p.processo, p.numsei) == (
                    previa.chat, previa.unidade, previa.processo, previa.numsei):
                del _previas[chave]
        _previas[token] = (previa, "aberta")
    return token


def obter(token, chat, unidade, processo, *, acao="ler"):
    """Só o autor passa de prévia para senha e de senha (ou credencial local) para execução."""
    with _trava:
        p, estado = _previas.get(token, (None, None))
        if not p or (p.chat, p.unidade, p.processo) != (chat, unidade, processo):
            return None
        if p.vence <= time.time():
            del _previas[token]
            return None
        if acao == "cancelar":
            del _previas[token]
        elif acao == "pedir_senha" and estado == "aberta" and not p.guardada:
            _previas[token] = (p, "senha")
        elif (acao == "assinar" and p.guardada and estado == "aberta"
              or acao == "com_senha" and not p.guardada and estado == "senha"):
            del _previas[token]
        elif acao != "ler" or estado != "aberta":
            return None
        return p


def paginas(texto, limite=2600):
    """Não descarta espaçamento, linhas nem o fim do documento."""
    inicio = 0
    while inicio < len(texto):
        fim = min(inicio + limite, len(texto))
        if fim < len(texto):
            quebra = texto.rfind("\n", inicio + limite // 2, fim)
            if quebra >= 0:
                fim = quebra + 1
        yield texto[inicio:fim]
        inicio = fim
