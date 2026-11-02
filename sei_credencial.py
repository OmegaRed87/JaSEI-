#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_credencial.py - Sua matrícula e senha do SEI, para o robô entrar sozinho quando a sessão
cair e para assinar documentos com a sua confirmação.

  python sei_credencial.py salvar     pede matrícula, senha e órgão (a senha não aparece na tela)
  python sei_credencial.py ver        mostra a matrícula e o órgão guardados (nunca a senha)
  python sei_credencial.py apagar     apaga a credencial

Onde fica: ~/.config/sei_coleta/credencial.json, com permissão só para o seu usuário do Deck,
FORA da pasta sei_coleta (o Claude Code lê aquela pasta; o Hermes não enxerga ~/.config).
Proteção = permissões do arquivo: quem tiver o seu usuário do Deck consegue lê-la. Não é
enviada pelo Telegram em nenhum momento; só o sei_preparar.py a lê, na hora de usar.
"""
import getpass
import json
import os
import re
import sys
from pathlib import Path

PASTA = Path.home() / ".config" / "sei_coleta"

# Órgãos da lista do login do SEI de Goiânia (mesma lista do campo "Órgão do Assinante").
ORGAOS = ["AGCMG", "AMMA", "AR", "CAMARA", "CGM", "CMTC", "COMDATA", "COMOB", "COMURG", "GBP", "GOIANIAPREV",
          "GOIANIATUR", "GVP", "IMAS", "PGM", "PMG", "PROCON", "SECAP", "SECC", "SECEX", "SECOM", "SECULT",
          "SEDICAS", "SEFAZ", "SEFIC", "SEGENP", "SEGOV", "SEHAB", "SEINFRA", "SEMAD", "SEMASDH", "SEMEL",
          "SEPLAN", "SET", "SIT", "SMDHPA", "SME", "SMPM", "SMS"]


def orgao_valido(texto):
    """'seinfra', ' SEINFRA ' -> 'SEINFRA'; '' se não for um órgão da lista do SEI."""
    t = (texto or "").strip().upper()
    return t if t in ORGAOS else ""
ARQ = PASTA / "credencial.json"


def normalizar_matricula(texto):
    """'1526723', 'M1526723' ou 'm1526723' -> 'm1526723'."""
    d = re.sub(r"\D", "", texto or "")
    return f"m{d}" if d else ""


def ler():
    """{'usuario': 'm1526723', 'senha': '…', 'orgao': 'SEINFRA'} ou None."""
    try:
        return json.loads(ARQ.read_text(encoding="utf-8"))
    except Exception:
        return None


def salvar(usuario, senha, orgao="SEINFRA"):
    PASTA.mkdir(parents=True, exist_ok=True)
    os.chmod(PASTA, 0o700)
    tmp = ARQ.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"usuario": normalizar_matricula(usuario), "senha": senha, "orgao": orgao.strip().upper()}, f)
    os.replace(tmp, ARQ)
    os.chmod(ARQ, 0o600)


def apagar():
    ARQ.unlink(missing_ok=True)


if __name__ == "__main__":
    acao = sys.argv[1] if len(sys.argv) > 1 else ""
    if acao == "salvar":
        usuario = normalizar_matricula(input("Matrícula no SEI (ex.: m1526723): "))
        senha = getpass.getpass("Senha do SEI (não aparece): ")
        print("Órgãos do SEI: " + ", ".join(ORGAOS))
        orgao = ""
        while not orgao:
            resp = input("Órgão no login do SEI [SEINFRA]: ").strip() or "SEINFRA"
            orgao = orgao_valido(resp)
            if not orgao:
                print(f"  '{resp}' não está na lista do SEI. Escreva a sigla como aparece na tela de login.")
        if not usuario or not senha:
            print("Matrícula e senha são obrigatórias. Nada foi salvo.")
            sys.exit(1)
        salvar(usuario, senha, orgao)
        print(f"Guardado para {usuario} ({orgao}) em {ARQ} (só o seu usuário lê).")
    elif acao == "ver":
        c = ler()
        print(f"{c['usuario']} ({c.get('orgao', '')}) — senha guardada" if c else "Nenhuma credencial guardada.")
    elif acao == "apagar":
        apagar()
        print("Credencial apagada.")
    else:
        print(__doc__)
