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
DIAS_CURTOS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
PESO_MODELO = {"opus": 5.0, "sonnet": 3.0, "haiku": 1.0}
PESO_TIPO = {"in": 1.0, "cw": 1.25, "cr": 0.1, "out": 5.0}
RESET_SEMANAL = "sab 13:00"


def conta_da_pasta(pasta):
    """Identifica a conta pela raiz da transcrição."""
    s = str(pasta)
    if ".claude-conta2" in s:
        return "Conta 2"
    if ".claude-conta3" in s:
        return "Conta 3"
    if "perfis/nadyelle" in s:
        return "Clotildo (Nady)"
    return "Conta 1"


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


def inicio_semana(reset=RESET_SEMANAL, agora=None):
    dias = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "sáb": 5, "dom": 6}
    agora = agora or datetime.now().astimezone()
    dia, _, hm = reset.partition(" ")
    h, m = (int(x) for x in (hm or "09:00").split(":"))
    alvo = agora.replace(hour=h, minute=m, second=0, microsecond=0)
    alvo -= timedelta(days=(agora.weekday() - dias.get(dia.lower(), 4)) % 7)
    return alvo if alvo <= agora else alvo - timedelta(days=7)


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


def _nome_conta(pid):
    return "Conta " + str(pid).removeprefix("conta")


def _fmt_virada_semana(iso):
    try:
        t = datetime.fromisoformat(iso)
        return f"{DIAS_CURTOS[t.weekday()]} {t:%H:%M}"
    except Exception:
        return ""


def _quadro_contas(contas_dados, dia_por_conta, horas):
    perfis = contas_dados.get("perfis") or []
    uso = contas_dados.get("uso") or {}
    ativo = contas_dados.get("ativo") or ""
    if not perfis and not dia_por_conta:
        return []
    out = ["<b>Perfis do Claude neste aparelho</b>"]
    if perfis:
        for p in perfis:
            pid = p["id"]
            nc = _nome_conta(pid)
            marca = "✅ " if pid == ativo else ""
            out.append("")
            out.append(f"{marca}<b>{_html.escape(nc)}</b>")
            u = uso.get(pid) or {}
            s_pct, s_fim = u.get("sessao_pct"), u.get("sessao_reinicia")
            w_pct, w_fim = u.get("semana_pct"), u.get("semana_reinicia")
            if s_pct is not None:
                vira_s = f" (vira {s_fim[11:16]})" if s_fim else ""
                out.append(f"⏱️ 5 h: {s_pct * 100:.0f} %{vira_s}")
            if w_pct is not None:
                vira_w = _fmt_virada_semana(w_fim)
                out.append(f"📅 Semana: {w_pct * 100:.0f} %" + (f" (vira {vira_w})" if vira_w else ""))
            if s_pct is None and w_pct is None:
                out.append("⏳ Uso ainda não lido")
            # tokens por conta não: as transcrições das 3 contas ficam na mesma pasta (atalho); vale o % lido do plano
    else:
        for nc, tc in sorted(dia_por_conta.items()):
            tot_tk = sum(m["in"] + m["cw"] + m["cr"] + m["out"] for m in tc["modelos"].values())
            out.append("")
            out.append(f"<b>{_html.escape(nc)}</b>")
            out.append(f"🔢 Últimas {horas} h: {mil(tot_tk)} tokens")
            out.append(f"💬 {tc['sessoes']} {'sessão' if tc['sessoes'] == 1 else 'sessões'}")
    return out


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
        out.append(f"🔄 {quando} · {_nome_conta(tr.get('de', '?'))} → {_nome_conta(tr.get('para', '?'))}")
        if tr.get("motivo"):
            out.append(f"📝 Motivo: {_html.escape(str(tr['motivo']))}")
        if tr.get("por"):
            out.append(f"👤 Por: {_html.escape(str(tr['por']))}")
    return out


def relatorio(horas=24, reset=RESET_SEMANAL, plano_linhas=None, contas_dados=None, *, leituras=None):
    """Texto HTML (Telegram) da gestão de tokens: quadro das contas, trocas, últimas `horas` e a semana do plano."""
    agora = datetime.now().astimezone()
    desde_dia = agora - timedelta(hours=horas)
    semana = inicio_semana(reset, agora)
    dia, dia_por_conta = _coletar(desde_dia)
    contas_locais = dict.fromkeys(conta_da_pasta(pasta) for pasta in PASTAS)
    cortes = {}
    for conta in contas_locais:
        pid = "conta" + conta.removeprefix("Conta ")
        virada = (leituras or {}).get(pid, {}).get("semana_vira")
        corte = semana
        if virada is not None:
            virada = virada.astimezone(agora.tzinfo)
            periodo = timedelta(days=7)
            corte = virada + ((agora - virada) // periodo) * periodo
        cortes[conta] = corte
    sem, sem_por_conta = _coletar(semana, desde_por_conta=cortes)
    contas_dados = contas_dados if contas_dados is not None else _ler_contas_claude()
    secoes = [[f"📊 <b>Tokens do Claude neste aparelho · últimas {horas} h</b>",
               "Para ver o uso e os limites das demais contas, abra /ia.", "", f"🕒 {agora:%d/%m %H:%M}"]]
    quadro = _quadro_contas(contas_dados, dia_por_conta, horas)
    if quadro:
        secoes.append(quadro)
    if contas_dados:
        secoes.append(_linhas_trocas_recentes(contas_dados, desde_dia, horas))
    secoes.append(linhas_periodo(f"Últimas {horas} h", dia))
    if len(set(cortes.values())) <= 1:
        corte = next(iter(cortes.values()), semana)
        secoes.append(linhas_periodo(f"Limite semanal (desde {corte:%d/%m %H:%M})", sem))
    else:
        for conta, corte in cortes.items():
            dados = {conta: sem_por_conta[conta]} if conta in sem_por_conta else {}
            secoes.append(linhas_periodo(f"Limite semanal · {conta} (desde {corte:%d/%m %H:%M})", dados))
    if plano_linhas:
        secoes.append(["<b>Limite de uso (lido no claude.ai)</b>", ""] + list(plano_linhas))
    secoes.append(["<i>Peso: estimativa proporcional ao preço da API (Opus 5 · Sonnet 3 · Haiku 1; saída vale 5× a "
                   "entrada, cache lido 0,1×). O que foi usado no claude.ai, no celular ou em outro computador não "
                   "aparece aqui: é a diferença para o uso medido no limite.</i>"])
    sep = f"\n\n{DIVISOR}\n\n"
    return sep.join("\n".join(s) for s in secoes)


if __name__ == "__main__":
    print(relatorio(int(sys.argv[1]) if len(sys.argv) > 1 else 24))
