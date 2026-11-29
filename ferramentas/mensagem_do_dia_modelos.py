#!/usr/bin/env python3
"""Envia os três modelos com dados locais somente ao chat do administrador."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sei_unidades as U  # noqa: E402
from jasei import mensagem_do_dia as MD, nucleo as N, usuarios as US  # noqa: E402


def escolher_chats():
    candidatos = {}
    for chave in US.ler_usuarios()["usuarios"]:
        if not chave.lstrip("-").isdigit():
            continue
        chat = int(chave)
        if chat == N.CHAT_ID:
            continue
        nivel, unidades = MD.escopo(chat)
        if unidades:
            candidatos.setdefault(nivel, []).append((chat, unidades[0]))
    for nivel in ("servidor", "gerente", "diretor"):
        if not candidatos.get(nivel):
            raise SystemExit(f"Cadastro sem {nivel} ativo com unidades configuradas.")

    resumo = N.modulo_resumo()
    servidor = candidatos["servidor"][0][0]
    for chat, unidade in candidatos["servidor"]:
        with U.usar(unidade):
            if MD.atribuidos(chat, resumo, US.filtro_processos(chat)):
                servidor = chat
                break
    return {"servidor": servidor, "gerente": candidatos["gerente"][0][0], "diretor": candidatos["diretor"][0][0]}


def main():
    if not N.CHAT_ID:
        raise SystemExit("Configure o chat_id do administrador no telegram.json.")
    chats = escolher_chats()
    N.BOT_NOME = N.api("getMe", {}, timeout=15).get("result", {}).get("username", "")
    if not N.BOT_NOME:
        raise SystemExit("Não foi possível obter o nome do robô para os links.")
    modelos = []
    for nivel, chat in chats.items():
        partes = MD.montar(chat)
        if not partes:
            raise SystemExit(f"Não foi possível montar o modelo de {nivel}.")
        titulo = f"<b>MODELO — {nivel} ({N.h_(US.nome_de(chat))})</b>"
        modelos.append([titulo + "\n\n" + parte for parte in partes])
    for partes in modelos:
        for parte in partes:
            if not N.enviar(parte, chat=N.CHAT_ID, html=True, previa=False, enriquecer=False):
                raise SystemExit("O Telegram não confirmou o envio ao administrador.")


if __name__ == "__main__":
    main()
