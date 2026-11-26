#!/usr/bin/env python3
"""Gestão dos tokens da conta do Claude neste Pi (2026-10-30.1, pedido do Gustavo).

Lê as transcrições do Claude Code (~/.claude/projects e o perfil da Nady) e soma, por origem e por modelo, os tokens
de cada resposta. Tudo o que usa a conta neste aparelho grava transcrição: o Já SEI! (análises, perguntas, Diário),
o Clotildo dos dois perfis, o claude-mem e o terminal. O que é feito no claude.ai, no celular ou em outro computador
não aparece aqui: é a diferença entre o uso medido no plano e o desta soma.

O "peso" é uma estimativa do quanto cada chamada pesa no plano, nas proporções do preço da API: leitura de cache
0,1, entrada 1, gravação de cache 1,25 e saída 5, vezes 5 (Opus), 3 (Sonnet) ou 1 (Haiku). Serve para comparar as
origens entre si, não para converter em dinheiro.

Uso: python sei_tokens.py [horas]   (padrão: 24 h e a semana desde o último reinício)
"""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

CASA = Path.home()
PASTAS = [CASA / ".claude" / "projects", CASA / "perfis" / "nadyelle" / ".claude" / "projects"]
PESO_MODELO = {"opus": 5.0, "sonnet": 3.0, "haiku": 1.0}
PESO_TIPO = {"in": 1.0, "cw": 1.25, "cr": 0.1, "out": 5.0}


def origem(pasta):
    """Nome legível de quem usou, pela pasta da transcrição."""
    nome = pasta.name
    if "perfis/nadyelle" in str(pasta) or "nadyelle" in nome:
        return "👤 Clotildo (Nady)"
    if "sei-dom-claude" in nome:
        return "📰 Já SEI! · Diário Oficial"
    if "sei-coleta-consulta" in nome:
        return "💬 Já SEI! · perguntas"
    if "sei-coleta" in nome:
        return "🧠 Já SEI! · análises"
    if nome.endswith("--cache"):
        return "⏳ Já SEI! · abertura do limite de 5 h"
    if "assistente" in nome:
        return "👤 Clotildo (Gustavo)"
    if "claude-mem" in nome:
        return "📋 claude-mem (memória)"
    return "🔒 Terminal (Claude Code)"


def familia(modelo):
    m = (modelo or "").lower()
    return next((f for f in PESO_MODELO if f in m), "")


def somar(desde, ate=None):
    """{origem: {"modelos": {familia: {in, cw, cr, out, msgs}}, "sessoes": n}} entre desde e ate."""
    ate = ate or datetime.now().astimezone()
    tot = {}
    for raiz in PASTAS:
        if not raiz.exists():
            continue
        for arq in raiz.glob("*/**/*.jsonl"):
            try:
                if datetime.fromtimestamp(arq.stat().st_mtime).astimezone() < desde:
                    continue
            except OSError:
                continue
            org = origem(raiz / arq.relative_to(raiz).parts[0])
            vistos, usou = set(), False
            try:
                linhas = arq.open(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            with linhas:
                for linha in linhas:
                    if '"usage"' not in linha:
                        continue
                    try:
                        d = json.loads(linha)
                    except ValueError:
                        continue
                    msg = d.get("message") or {}
                    u, ts = msg.get("usage"), d.get("timestamp")
                    if d.get("type") != "assistant" or not u or not ts or msg.get("id") in vistos:
                        continue
                    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    if not (desde <= t <= ate):
                        continue
                    fam = familia(msg.get("model"))
                    if not fam:
                        continue                     # <synthetic>: aviso de limite, sem uso
                    vistos.add(msg.get("id"))
                    usou = True
                    o = tot.setdefault(org, {"modelos": {}, "sessoes": 0})
                    m = o["modelos"].setdefault(fam, {"in": 0, "cw": 0, "cr": 0, "out": 0, "msgs": 0})
                    m["in"] += u.get("input_tokens") or 0
                    m["cw"] += u.get("cache_creation_input_tokens") or 0
                    m["cr"] += u.get("cache_read_input_tokens") or 0
                    m["out"] += u.get("output_tokens") or 0
                    m["msgs"] += 1
            if usou:
                tot[org]["sessoes"] += 1
    return tot


def peso(m, fam):
    return PESO_MODELO.get(fam, 3.0) * sum(PESO_TIPO[k] * m[k] for k in PESO_TIPO) / 1e6


def mil(n):
    return (f"{n / 1e6:.1f} mi" if n >= 1e6 else f"{n / 1e3:.0f} mil").replace(".", ",")


def linhas_periodo(titulo, tot):
    if not tot:
        return [f"<b>{titulo}</b>", "", "• nenhum uso registrado neste Pi"]
    pesos = {o: sum(peso(m, f) for f, m in v["modelos"].items()) for o, v in tot.items()}
    total = sum(pesos.values()) or 1.0
    out = [f"<b>{titulo}</b>", ""]
    for idx, o in enumerate(sorted(tot, key=lambda x: -pesos[x])):
        v = tot[o]
        mods = ", ".join(f"{f.capitalize()} {mil(m['in'] + m['cw'] + m['out'])}"
                         for f, m in sorted(v["modelos"].items(), key=lambda x: -peso(x[1], x[0])))
        cache = sum(m["cr"] for m in v["modelos"].values())
        saida = sum(m["out"] for m in v["modelos"].values())
        if idx:
            out.append("")
        out.append(f"<b>{o}</b>")
        out.append(f"⚖️ Peso: <b>{pesos[o] / total:.0%}</b>")
        out.append(f"💬 {v['sessoes']} {'sessão' if v['sessoes'] == 1 else 'sessões'}")
        out.append(f"🧠 Modelos: {mods}")
        out.append(f"📤 Saída: {mil(saida)}")
        out.append(f"📥 Cache lido: {mil(cache)}")
    return out


def inicio_semana(reset="sab 13:00", agora=None):
    dias = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "sáb": 5, "dom": 6}
    agora = agora or datetime.now().astimezone()
    dia, _, hm = reset.partition(" ")
    h, m = (int(x) for x in (hm or "09:00").split(":"))
    alvo = agora.replace(hour=h, minute=m, second=0, microsecond=0)
    alvo -= timedelta(days=(agora.weekday() - dias.get(dia.lower(), 4)) % 7)
    return alvo if alvo <= agora else alvo - timedelta(days=7)


def relatorio(horas=24, reset="sab 13:00", plano_linhas=None):
    """Texto HTML (Telegram) da gestão de tokens: últimas `horas` e a semana do plano."""
    agora = datetime.now().astimezone()
    semana = inicio_semana(reset, agora)
    dia = somar(agora - timedelta(hours=horas))
    sem = somar(semana)
    txt = ["📊 <b>Uso do Claude na conta</b>", "", f"🕒 {agora.strftime('%d/%m %H:%M')}", ""]
    txt += linhas_periodo(f"Últimas {horas} h", dia) + [""]
    txt += linhas_periodo(f"Limite semanal (desde {semana:%d/%m %H:%M})", sem)
    if plano_linhas:
        txt += ["", "<b>Limite de uso (lido no claude.ai)</b>", ""] + list(plano_linhas)
    txt += ["", "<i>Peso: estimativa proporcional ao preço da API (Opus 5 · Sonnet 3 · Haiku 1; saída vale 5× a "
                "entrada, cache lido 0,1×). O que foi usado no claude.ai, no celular ou em outro computador não "
                "aparece aqui: é a diferença para o uso medido no limite.</i>"]
    return "\n".join(txt)


if __name__ == "__main__":
    print(relatorio(int(sys.argv[1]) if len(sys.argv) > 1 else 24))
