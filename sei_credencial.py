#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_credencial.py - Sua matrícula e senha do SEI, para o robô entrar sozinho quando a sessão
cair e para assinar documentos com a sua confirmação.

  python sei_credencial.py salvar     pede matrícula, senha e órgão (a senha não aparece na tela)
  python sei_credencial.py ver        mostra a matrícula e o órgão guardados (nunca a senha)
  python sei_credencial.py apagar     apaga a credencial

  python sei_credencial.py salvar-correio   pede o endereço e a senha da caixa de e-mail (Zimbra) que o robô
                                            usa para escrever ao empreendedor (sei_correio.py); com verificação
                                            em duas etapas, a senha é a de aplicativo
  python sei_credencial.py ver-correio      mostra o endereço guardado (nunca a senha)
  python sei_credencial.py apagar-correio   apaga a credencial do correio (fica em correio.json, na mesma pasta)

Onde fica: ~/.config/sei_coleta/credencial.json, com permissão só para o seu usuário no computador do Já SEI!,
FORA da pasta sei_coleta (o Claude Code lê aquela pasta e não enxerga ~/.config/sei_coleta).
Proteção = permissões do arquivo: quem tiver o seu usuário no computador do Já SEI! consegue lê-la. Não é
enviada pelo Telegram em nenhum momento; só o sei_preparar.py a lê, na hora de usar.
"""
import getpass
import json
from sei_arquivo import gravar_atomico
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
    t = (texto or "").strip().lower()
    m = re.fullmatch(r"m?\s*(\d{3,10})(?:\s*[-/.]\s*\d{1,2})?", t)
    return f"m{m.group(1)}" if m else ""


def ler():
    """{'usuario': 'm1526723', 'senha': '…', 'orgao': 'SEINFRA'} ou None."""
    try:
        return json.loads(ARQ.read_text(encoding="utf-8"))
    except Exception:
        return None


def _gravar(arq, dados):
    PASTA.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PASTA, 0o700)
    gravar_atomico(arq, json.dumps(dados), modo=0o600)


def salvar(usuario, senha, orgao="SEINFRA"):
    usuario = normalizar_matricula(usuario)
    if not usuario:
        raise ValueError("Matrícula inválida.")
    _gravar(ARQ, {"usuario": usuario, "senha": senha, "orgao": orgao.strip().upper()})


def apagar():
    ARQ.unlink(missing_ok=True)


def ler_correio():
    """{'usuario': 'caixa@goiania.go.gov.br', 'senha': '…'} ou None."""
    try:
        return json.loads((PASTA / "correio.json").read_text(encoding="utf-8"))
    except Exception:
        return None


def salvar_correio(usuario, senha):
    _gravar(PASTA / "correio.json", {"usuario": usuario.strip().lower(), "senha": senha})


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
    elif acao == "salvar-correio":
        usuario = input("Endereço da caixa (ex.: seinfra.gerest@goiania.go.gov.br): ").strip()
        senha = getpass.getpass("Senha da caixa (não aparece; com duas etapas, a senha de aplicativo): ")
        if "@" not in usuario or not senha:
            print("Endereço completo e senha são obrigatórios. Nada foi salvo.")
            sys.exit(1)
        salvar_correio(usuario, senha)
        print(f"Guardado para {usuario.lower()} em {PASTA / 'correio.json'} (só o seu usuário lê).")
    elif acao == "ver-correio":
        c = ler_correio()
        print(f"{c['usuario']} — senha guardada" if c else "Nenhuma credencial do correio guardada.")
    elif acao == "apagar-correio":
        (PASTA / "correio.json").unlink(missing_ok=True)
        print("Credencial do correio apagada.")
    else:
        print(__doc__)
