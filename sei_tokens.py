#!/usr/bin/env python3
"""Gestão dos tokens das contas do Claude neste Pi (2026-10-30.1, atualizado em 2026-11-27.6).

Lê as transcrições do Claude Code (~/.claude/projects, ~/.claude-conta2/projects, ~/.claude-conta3/projects e o
perfil da Nady) e soma, por origem, por conta e por modelo, os tokens de cada resposta. Tudo o que usa as contas
neste aparelho grava transcrição: o Já SEI! (análises, perguntas, Diário), o Clotildo, o claude-mem e o terminal.
O que é feito no claude.ai, no celular ou em outro computador não aparece aqui: é a diferença entre o uso medido
no plano e o desta soma.

O "peso" é uma estimativa do quanto cada chamada pesa no plano, nas proporções do preço da API: leitura de cache
0,1, entrada 1, gravação de cache 1,25 e saída 5, vezes 5 (Opus), 3 (Sonnet) ou 1 (Haiku). Serve para comparar as
origens entre si, não para converter em dinheiro.

Uso: python sei_tokens.py [horas]   (padrão: 24 h e a semana desde o último reinício)
"""
import html as _html
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

CASA = Path.home()
PASTAS = [
    CASA / ".claude" / "projects",
    CASA / ".claude-conta2" / "projects",
    CASA / ".claude-conta3" / "projects",
    CASA / "perfis" / "nadyelle" / ".claude" / "projects",
]
DIVISOR = "┈┈┈┈┈┈┈┈┈┈┈┈"
PESO_MODELO = {"opus": 5.0, "sonnet": 3.0, "haiku": 1.0}
PESO_TIPO = {"in": 1.0, "cw": 1.25, "cr": 0.1, "out": 5.0}


def conta_da_pasta(pasta):
    """Identifica a conta pela raiz da transcrição."""
    s = str(pasta)
    if m := re.search(r"\.claude-conta(\d+)", s):
        return f"Claude {m[1]}"
    if "perfis/nadyelle" in s:
        return "Clotildo (Nady)"
    return "Claude 1"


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


def _coletar(desde, ate=None, pastas=None, *, desde_por_conta=None):
    """Lê as transcrições uma única vez e devolve (por_origem, por_conta) entre desde e ate."""
    desde = desde.astimezone()
    ate = (ate or datetime.now()).astimezone()
    tot, por_conta = {}, {}
    lidas = set()
    for raiz in (pastas if pastas is not None else PASTAS):
        if not raiz.exists() or raiz.resolve() in lidas:
            continue                     # 2026-11-27.6: projects das contas 2 e 3 é atalho para o da conta 1 (contaria 3×)
        lidas.add(raiz.resolve())
        conta = conta_da_pasta(raiz)
        corte = (desde_por_conta or {}).get(conta, desde)
        for arq in raiz.glob("*/**/*.jsonl"):
            try:
                if datetime.fromtimestamp(arq.stat().st_mtime).astimezone() < corte:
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
                    if not (corte <= t <= ate):
                        continue
                    fam = familia(msg.get("model"))
                    if not fam:
                        continue                     # <synthetic>: aviso de limite, sem uso
                    vistos.add(msg.get("id"))
                    usou = True
                    for destino, chave in ((tot, org), (por_conta, conta)):
                        o = destino.setdefault(chave, {"modelos": {}, "sessoes": 0})
                        m = o["modelos"].setdefault(fam, {"in": 0, "cw": 0, "cr": 0, "out": 0, "msgs": 0})
                        m["in"] += u.get("input_tokens") or 0
                        m["cw"] += u.get("cache_creation_input_tokens") or 0
                        m["cr"] += u.get("cache_read_input_tokens") or 0
                        m["out"] += u.get("output_tokens") or 0
                        m["msgs"] += 1
            if usou:
                tot[org]["sessoes"] += 1
                por_conta[conta]["sessoes"] += 1
    return tot, por_conta


def somar(desde, ate=None):
    """{origem: {"modelos": {familia: {in, cw, cr, out, msgs}}, "sessoes": n}} entre desde e ate."""
    return _coletar(desde, ate)[0]


def somar_por_conta(desde, ate=None):
    """{conta: {"modelos": {familia: {in, cw, cr, out, msgs}}, "sessoes": n}} entre desde e ate."""
    return _coletar(desde, ate)[1]


def peso(m, fam):
    return PESO_MODELO.get(fam, 3.0) * sum(PESO_TIPO[k] * m[k] for k in PESO_TIPO) / 1e6


def mil(n):
    return (f"{n / 1e6:.2f} mi" if n >= 1e6 else f"{n / 1e3:.0f} mil").replace(".", ",")


def _ler_contas_claude():
    """Lê o estado das contas (sem vazar arquivo real quando rodando sob unittest sem mock)."""
    try:
        import jasei.contas_claude as CC
        return CC.ler()
    except Exception:
        pass
    if "unittest" in sys.modules:
        return {}
    try:
        return json.loads((CASA / ".config" / "sei_coleta" / "contas_claude.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _linhas_trocas_recentes(contas_dados, desde, horas):
    trocas = contas_dados.get("trocas") or []
    corte = desde.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    recentes = [tr for tr in trocas if (tr.get("em") or "") >= corte]
    out = [f"<b>Trocas recentes (últimas {horas} h)</b>", ""]
    if not recentes:
        out.append("• nenhuma troca registrada no período")
        return out
    for idx, tr in enumerate(recentes[-10:]):
        if idx:
            out.append("")
        em = tr.get("em") or ""
        quando = f"{em[8:10]}/{em[5:7]} {em[11:16]}" if len(em) >= 16 else em
        out.append(f"🔄 {quando} · {nome_conta(tr.get('de', '?'))} → {nome_conta(tr.get('para', '?'))}")
        if tr.get("motivo"):
            out.append(f"📝 Motivo: {_html.escape(str(tr['motivo']))}")
        if tr.get("por"):
            out.append(f"👤 Por: {_html.escape(str(tr['por']))}")
    return out


_FAMILIAS = (("conta", "Claude"), ("codex", "Codex"), ("agy", "Gemini"))


def nome_conta(pid):
    """conta1 → Claude 1, codex → Codex 1, codex3 → Codex 3, agy2 → Gemini 2 (17/12/2026, dono)."""
    for prefixo, familia in _FAMILIAS:
        if pid.startswith(prefixo) and (pid == prefixo or pid[len(prefixo):].isdigit()):
            return f"{familia} {pid[len(prefixo):] or 1}"
    return pid


def ordem_conta(pid):
    """Agrupa por família: Claude, Codex e Gemini, cada uma pelo número (24/12/2026, dono: em todas as telas)."""
    for k, (prefixo, _) in enumerate(_FAMILIAS):
        if pid.startswith(prefixo) and (pid == prefixo or pid[len(prefixo):].isdigit()):
            return (k, int(pid[len(prefixo):] or 1))
    return (len(_FAMILIAS), 0)


def _pct(v):
    return "—" if not isinstance(v, (int, float)) else f"{v:.0%}"


def _mesma_semana(v1, v2):
    """A virada do Codex anda alguns segundos a cada leitura: até 1 h de diferença é a mesma semana."""
    try:
        return abs((datetime.fromisoformat(v1) - datetime.fromisoformat(v2)).total_seconds()) < 3600
    except (TypeError, ValueError):
        return v1 == v2


def _virada(vira, agora):
    try:
        v = datetime.fromisoformat(vira)
    except (TypeError, ValueError):
        return None
    dias = (v.date() - agora.date()).days
    quando = "hoje" if dias <= 0 else "amanhã" if dias == 1 else f"em {dias} dias"
    return f"{quando} ({v:%d/%m %H:%M})"


def linhas_variacao(atuais, anterior, agora=None):
    """Um bloco por conta, Claude 1, 2…, Codex 1, 2…, Gemini 1, 2…: nome, e em linhas próprias o gasto da semana
    desde a foto anterior, a janela de 5 h e a semana no momento e a virada; separador entre as contas.
    atuais: {pid: {"semana", "vira", "janela"}} ({"semana": None} = sem leitura).
    17/12/2026 (dono): nomes Claude N/Codex N, 5 h e semana do momento da mensagem, dias até a virada."""
    agora = agora or datetime.now()
    blocos = []
    for pid in sorted(atuais, key=ordem_conta):
        a = atuais[pid]
        bloco = [f"<b>{_html.escape(nome_conta(pid))}</b>"]
        if not isinstance(a.get("semana"), (int, float)):
            blocos.append(bloco + ["Sem leitura recente"])
            continue
        antes = (anterior or {}).get(pid)
        if not antes:
            dia = "sem leitura anterior"
        elif not _mesma_semana(antes.get("vira"), a.get("vira")):
            dia = "semana renovou"
        else:
            pontos = round(max(a["semana"] - antes["semana"], 0.0) * 100)
            dia = f"<b>+{pontos} p.p.</b>"
        bloco += [f"Gasto desde ontem: {dia}", f"Janela de 5h: {_pct(a.get('janela'))}", f"Semana: {_pct(a['semana'])}"]
        virada = _virada(a.get("vira"), agora)
        if virada:
            bloco.append(f"Renova {virada}")
        blocos.append(bloco)
    linhas = []
    for k, bloco in enumerate(blocos):
        linhas += (["┈┈┈┈┈┈┈┈"] if k else []) + bloco
    return linhas


def relatorio(horas=24, contas_dados=None, *, variacao=None, desde_foto=None):
    """Mensagem diária (Telegram) do uso das IAs: gasto de cada conta desde ontem, tokens das últimas `horas` e trocas.
    17/12/2026 (dono): simplificada; o peso, as seções semanais e os limites por conta ficam no /ia."""
    agora = datetime.now().astimezone()
    desde_dia = agora - timedelta(hours=horas)
    dia, _ = _coletar(desde_dia)
    secoes = [[f"📊 <b>Uso das IAs · {agora:%d/%m %H:%M}</b>", "Limites e detalhes de cada conta: /ia"]]
    if variacao:
        titulo = "Cota das contas" + (f" (vs. {desde_foto:%d/%m %H:%M})" if desde_foto else "")
        secoes.append([f"<b>{titulo}</b>", ""] + list(variacao))
    tokens = [f"<b>Tokens do Claude nas últimas {horas} h</b>", ""]
    if not dia:
        tokens.append("• nenhum uso registrado neste Pi")
    else:
        modelos, sessoes = {}, 0
        for v in dia.values():
            sessoes += v["sessoes"]
            for fam, m in v["modelos"].items():
                soma = modelos.setdefault(fam, dict.fromkeys(m, 0))
                for k in m:
                    soma[k] = soma.get(k, 0) + m[k]
        tokens.append("🧠 " + " · ".join(f"{fam.capitalize()} {mil(m['in'] + m['cw'] + m['out'])}"
                                         for fam, m in sorted(modelos.items(), key=lambda x: -peso(x[1], x[0]))))
        tokens.append(f"📤 Saída {mil(sum(m['out'] for m in modelos.values()))} · "
                      f"📥 Cache lido {mil(sum(m['cr'] for m in modelos.values()))}")
        tokens.append(f"💬 {sessoes} {'sessão' if sessoes == 1 else 'sessões'}")
    secoes.append(tokens)
    contas_dados = contas_dados if contas_dados is not None else _ler_contas_claude()
    trocas = _linhas_trocas_recentes(contas_dados, desde_dia, horas) if contas_dados else []
    if any(l.startswith("🔄") for l in trocas):
        secoes.append(trocas)
    sep = f"\n\n{DIVISOR}\n\n"
    return sep.join("\n".join(s) for s in secoes)


if __name__ == "__main__":
    print(relatorio(int(sys.argv[1]) if len(sys.argv) > 1 else 24))
