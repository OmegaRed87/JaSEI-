"""Chave privada do robô para assinar a aprovação da juntada (17/12/2026, revisão Astra): o executor
(sei_preparar.py relacionar) só grava no SEI com um arquivo que o próprio robô assinou depois do ✅."""
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path

ARQ = Path.home() / ".config" / "sei_coleta" / "juntada.chave"
CAMPOS = ("origem", "destino", "unidade", "chat", "expira", "token")


def _chave():
    try:
        return ARQ.read_bytes()
    except FileNotFoundError:
        ARQ.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(ARQ, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
        return ARQ.read_bytes()


def assinar(dados):
    corpo = json.dumps({k: dados.get(k) for k in CAMPOS}, sort_keys=True, ensure_ascii=False).encode()
    return hmac.new(_chave(), corpo, hashlib.sha256).hexdigest()
