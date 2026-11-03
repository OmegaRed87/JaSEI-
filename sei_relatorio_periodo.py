#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Relatórios mensal e anual da unidade (PDF no modelo modelos/relatorio_gerest.tex).

Mensal: o mês anterior, entregue no primeiro dia útil do mês junto com o relatório diário. Anual: o ano anterior,
entregue a partir de 2 de janeiro (primeiro dia útil), com todos os indicadores da unidade, mês a mês.

Conteúdo: painel com o período anterior, fluxo (chegadas × saídas), estoque, tempos, se as respostas estavam
corretas (revisão processual de cada saída), produção e qualidade (documentos, assinaturas, erro, retorno), equipe,
férias e licenças (servidor e período), aprovações de projeto concluídas e de onde vem e para onde vai a demanda.

Só lê os arquivos da coleta (caixa/, estado/, logs/): não abre o SEI e não usa o Claude. Meses anteriores ao início
da coleta completa aparecem como sem dados ou parciais.

Uso:  python sei_relatorio_periodo.py mes [AAAA-MM]     → mês indicado (padrão: o anterior)
      python sei_relatorio_periodo.py ano [AAAA]        → ano indicado (padrão: o anterior)
      … --tex                                          → só o .tex
"""
import re
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import sei_resumo as R  # noqa: E402
import sei_relatorio as S  # noqa: E402

PASTA_SAIDA = BASE / "relatorios"
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro"]
MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
MAX_PROBLEMAS = 15              # respostas com problema listadas por extenso
TOP = 8                         # linhas das tabelas de origem, destino e classificação

esc, num, pc, dias, taxa = S.esc, S.num, S.pc, S.dias, S.taxa


# ------------------------------------------------------------ períodos
def fim_do_mes(ano, mes):
    return (date(ano + (mes == 12), mes % 12 + 1, 1)) - timedelta(days=1)


def mes_anterior(hoje=None):
    hoje = hoje or date.today()
    fim = hoje.replace(day=1) - timedelta(days=1)
    return fim.replace(day=1), fim


def ano_anterior(hoje=None):
    a = (hoje or date.today()).year - 1
    return date(a, 1, 1), date(a, 12, 31)


def periodo_anterior(ini, fim, tipo):
    if tipo == "anual":
        return date(ini.year - 1, 1, 1), date(ini.year - 1, 12, 31)
    f = ini - timedelta(days=1)
    return f.replace(day=1), f


def nome_do_periodo(ini, tipo):
    return str(ini.year) if tipo == "anual" else f"{MESES[ini.month - 1]} de {ini.year}"


def subperiodos(ini, fim, tipo):
    """Mensal: as semanas (segunda a domingo) cortadas no mês. Anual: os meses."""
    saida = []
    if tipo == "anual":
        for m in range(1, 13):
            saida.append((date(ini.year, m, 1), fim_do_mes(ini.year, m), MESES_CURTOS[m - 1]))
        return saida
    d = ini
    while d <= fim:
        f = min(d + timedelta(days=6 - d.weekday()), fim)
        saida.append((d, f, f"{d:%d}–{f:%d/%m}"))
        d = f + timedelta(days=1)
    return saida


# ------------------------------------------------------------ dados
def contagem(itens, chave, vazio="não informado"):
    cont = {}
    for x in itens:
        k = (x.get(chave) or "").strip() or vazio
        cont[k] = cont.get(k, 0) + 1
    return sorted(cont.items(), key=lambda kv: (-kv[1], kv[0]))


def dados(ini, fim, tipo):
    d = {"ini": ini, "fim": fim, "tipo": tipo, "gerado": datetime.now(), "cobertura": S.inicio_da_cobertura(),
         "nome": nome_do_periodo(ini, tipo)}
    passagens, eventos, termos, nomes = S.ler_tudo()
    d["nomes"] = nomes
    serie = S.serie_da_caixa()
    d["m"] = S.metricas(passagens, eventos, ini, fim)
    caixa = R.processos_na_caixa()
    d["sem_responsavel"] = sum(1 for p in caixa if not R.atribuido(p))
    d["antigos"] = sum(1 for p in caixa if p.get("_dias", 0) > 30)
    d["situacao"], d["alertas_gerenciais"] = S.situacao_gerencial(
        parcial=ini < d["cobertura"], sem_responsavel=d["sem_responsavel"], antigos=d["antigos"]
    )
    a_ini, a_fim = periodo_anterior(ini, fim, tipo)
    d["ant"] = S.metricas(passagens, eventos, a_ini, a_fim)
    d["ant_periodo"] = (a_ini, a_fim)
    d["ant_parcial"] = a_fim < d["cobertura"]
    d["parcial"] = ini < d["cobertura"]
    d["sem_dados"] = not serie or fim < serie[0][0]
    d["inicio_coleta"] = serie[0][0] if serie else None
    d["estoque_ini"] = S.estoque_em(serie, ini - timedelta(days=1))
    d["estoque_fim"] = S.estoque_em(serie, fim)
    d["serie"] = [(dia, n) for dia, n in serie if ini <= dia <= fim]
    if d["serie"]:                                   # dia de coleta parcial (varredura interrompida) não é estoque
        med = statistics.median(n for _, n in d["serie"])
        d["serie"] = [(dia, n) for dia, n in d["serie"] if n >= 0.8 * med]
    d["dias_uteis"] = S.dias_uteis_no_periodo(ini, fim)

    # Subperíodos (gráfico e tabela)
    subs = []
    for si, sf, rot in subperiodos(ini, fim, tipo):
        m = S.metricas(passagens, eventos, si, sf)
        m.update(ini=si, fim=sf, rotulo=rot, parcial=si < d["cobertura"],
                 sem_dados=si > date.today(),          # futuro; antes da coleta: parcial, pelo histórico
                 estoque=S.estoque_em(serie, sf) if serie and sf >= serie[0][0] else None)
        subs.append(m)
    d["subs"] = subs

    # Respostas com problema ou ressalva (para a gestão olhar)
    sa = d["m"]["lista_saidas"]
    d["problemas"] = [p for p in sa if (p.get("resposta") or {}).get("nivel") == "incorreta"]
    d["ressalvas"] = [p for p in sa if (p.get("resposta") or {}).get("nivel") == "ressalvas"]

    # Equipe
    por = {}
    for e in eventos:
        if S.no_periodo(e["data"], ini, fim):
            por.setdefault(S.nome_de(e["usuario"], nomes), []).append(e)
    equipe = []
    for nome in set(por) | {S.nome_de(p["usuario"], nomes) for p in sa}:
        minhas = [p for p in sa if S.nome_de(p["usuario"], nomes) == nome]
        evs = por.get(nome, [])
        cont = lambda t: sum(1 for e in evs if e["tipo"] == t)   # noqa: E731
        rs = S.contar_respostas(minhas)
        equipe.append({"nome": nome, "saidas": len(minhas), "gerados": cont("gerados"), "assinados": cont("assinados"),
                       "canc": cont("canc_assinatura"), "blocos": cont("blocos"), "respostas": rs,
                       "correta": S.taxa_correta(rs)})
    d["equipe"] = sorted((x for x in equipe if x["nome"]), key=lambda x: (-x["saidas"], -x["gerados"], x["nome"]))

    # Férias, licenças e afastamentos no período
    d["afastamentos"], d["afast_mod"] = [], None
    try:
        import sei_afastamentos as A
        regs = A.atualizar()
        d["afastamentos"] = A.no_intervalo(ini, fim, regs)
        d["afast_mod"] = A
    except Exception as e:
        print(f"(afastamentos: {e})", file=sys.stderr)

    # Aprovações de projeto concluídas
    d["aprovacoes"] = sorted((t for t in termos if t["finalizado"] and t["data_final"]
                              and S.no_periodo(t["data_final"], ini, fim)), key=lambda t: t["data_final"])

    # Demanda: de onde vem, o que é, para onde vai
    ch = d["m"]["lista_chegadas"]
    d["origens"] = contagem([{**p, "de": p.get("de") or ("reaberto/criado na unidade" if p.get("entrada") != "remessa" else "")}
                             for p in ch], "de")
    d["classes"] = contagem(ch, "classe", "sem análise")
    d["destinos"] = contagem([{**p, "destino": "concluído na unidade" if p.get("como") == "Concluído" else p.get("destino")}
                              for p in sa], "destino")
    return d


# ------------------------------------------------------------ gráficos
def grafico_fluxo(subs, largura="17cm", altura="5cm"):
    n = len(subs)
    ymax = max([s["chegadas"] for s in subs] + [s["saidas"] for s in subs] + [1]) * 1.2
    rot = ",".join("{" + s["rotulo"] + "}" for s in subs)
    sem = [i for i, s in enumerate(subs) if s["parcial"] and not s["sem_dados"]]
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[ybar, bar width={'7' if n <= 6 else '5'}pt, width={largura}, height={altura}, {S.EIXO}, "
         rf"ymax={ymax:.1f}, xmin=-0.6, xmax={n - 0.4}, xtick={{0,...,{n - 1}}}, xticklabels={{{rot}}}, "
         r"legend columns=2, legend style={at={(0,1.03)}, anchor=south west}, "
         r"legend image code/.code={\draw[#1,draw=none] (0cm,-0.1cm) rectangle (0.25cm,0.12cm);}, "
         r"nodes near coords, nodes near coords style={font=\tiny, color=black!70}]"]
    if sem:
        t.append(rf"\fill[gray!12] (axis cs:-0.6,0) rectangle (axis cs:{max(sem) + 0.5},{ymax:.1f});")
    t.append(r"\addplot[fill=serie1, draw=none] coordinates {" + " ".join(f"({i},{s['chegadas']})" for i, s in enumerate(subs)) + "};")
    t.append(r"\addplot[fill=serie2, draw=none] coordinates {" + " ".join(f"({i},{s['saidas']})" for i, s in enumerate(subs)) + "};")
    t += [r"\legend{Chegadas, Saídas}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def grafico_respostas(subs, largura="17cm", altura="4.6cm"):
    """Barras empilhadas: respostas corretas, com ressalvas, com problema e sem revisão por subperíodo."""
    if not any(s["saidas"] for s in subs):
        return ""
    n = len(subs)
    rot = ",".join("{" + s["rotulo"] + "}" for s in subs)
    ymax = max(s["saidas"] for s in subs) * 1.2 + 1
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[ybar stacked, bar width={'9' if n <= 6 else '7'}pt, width={largura}, height={altura}, {S.EIXO}, "
         rf"ymax={ymax:.1f}, xmin=-0.6, xmax={n - 0.4}, xtick={{0,...,{n - 1}}}, xticklabels={{{rot}}}, "
         r"legend columns=4, legend style={at={(0,1.03)}, anchor=south west}, "
         r"legend image code/.code={\draw[#1,draw=none] (0cm,-0.1cm) rectangle (0.25cm,0.12cm);}]"]
    for chave, cor in (("correta", "ok"), ("ressalvas", "atencao"), ("incorreta", "problema"), ("nao_revisada", "neutro!40")):
        t.append(rf"\addplot[fill={cor}, draw=none] coordinates {{" +
                 " ".join(f"({i},{s['respostas'][chave]})" for i, s in enumerate(subs)) + "};")
    t += [r"\legend{Correta, Correta com ressalva, Com problema, Sem revisão}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def grafico_estoque(serie, largura="8cm", altura="4.2cm"):
    if len(serie) < 2:
        return ""
    lo = min(n for _, n in serie)
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[width={largura}, height={altura}, {S.EIXO.replace('ymin=0, ', '')}, ymin={max(0, lo - 20)}, "
         rf"xtick={{0,{len(serie) - 1}}}, xticklabels={{{serie[0][0]:%d/%m},{serie[-1][0]:%d/%m}}}]",
         r"\addplot[serie1, line width=1pt] coordinates {" + " ".join(f"({i},{n})" for i, (_, n) in enumerate(serie)) + "};",
         rf"\node[font=\tiny, anchor=south east] at (axis cs:{len(serie) - 1},{serie[-1][1]}) {{{serie[-1][1]}}};",
         r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


# ------------------------------------------------------------ LaTeX
def linha(rotulo, at, an, fmt="n"):
    f = {"n": num, "n1": lambda x: num(x, 1), "d": dias, "%": pc,
         "s": lambda x: "—" if x is None else ("+" if x > 0 else "") + num(x)}[fmt]
    ref = "%" if fmt == "%" else ("d" if fmt == "d" else "n")
    return rf"{rotulo} & \textbf{{{f(at)}}} & {f(an)} & {S.delta(at, an, ref)} \\"


def tabela_top(itens, total, titulo):
    linhas = [r"\begin{tabular}[t]{@{}L{33mm}rr@{}}", r"\toprule", rf"\textbf{{{esc(titulo)}}} & n & \% \\", r"\midrule"]
    for k, n in itens[:TOP]:
        linhas.append(rf"{esc(k, 50)} & {n} & {pc(taxa(n, total))} \\")
    if len(itens) > TOP:
        linhas.append(rf"\textit{{outros}} & {sum(n for _, n in itens[TOP:])} & \\")
    linhas += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(linhas)


def _cor_respostas(rs):
    """Cor do indicador de respostas: só pinta quando o estado é que manda, nunca por enfeite."""
    if rs.get("incorreta"):
        return "problema"
    if rs.get("ressalvas"):
        return "atencao"
    return "ok" if rs.get("correta") else "tinta"


def gerar_tex(d):
    m, an, tipo = d["m"], d["ant"], d["tipo"]
    rs = m["respostas"]
    av = rs["correta"] + rs["ressalvas"] + rs["incorreta"]
    ev, ev_an = m["eventos"], an["eventos"]
    rot_ant = "Ano anterior" if tipo == "anual" else "Mês anterior"
    c = []
    a = c.append
    if d["sem_dados"]:
        a(rf"\aviso{{O Já SEI! só começou a coletar a caixa em {d['inicio_coleta']:%d/%m/%Y}: não há dados deste período.}}"
          if d["inicio_coleta"] else r"\aviso{Ainda não há coleta da caixa.}")
    elif d["parcial"]:
        a(rf"\aviso{{\textbf{{Período parcial}}: a coleta completa da caixa começou em {d['cobertura']:%d/%m/%Y}. "
          r"Antes disso faltam processos que saíram sem terem sido vistos pelo robô, e as contagens ficam baixas.}")

    a(r"\begin{kpis}{5}")
    a(rf"\kpi{{{m['chegadas']}}}{{chegadas}}{{{rot_ant.lower()}: {an['chegadas']}}} & "
      rf"\kpi{{{m['saidas']}}}{{saídas}}{{{rot_ant.lower()}: {an['saidas']}}} & "
      rf"\kpi{{{'+' if m['saldo'] > 0 else ''}{m['saldo']}}}{{saldo}}{{chegadas $-$ saídas}} & "
      rf"\kpi{{{num(d['estoque_fim'])}}}{{na caixa no fim}}{{início: {num(d['estoque_ini'])}}} & "
      rf"\kpi[{_cor_respostas(rs)}]{{{S.corretas(rs) - rs['ressalvas']}/{av}}}{{respostas plenamente corretas}}"
      rf"{{{rs['ressalvas']} c/ ressalva · {rs['incorreta']} c/ problema}} \\")
    a(r"\end{kpis}")

    # ---------- Resumo
    _cor_sit = {"crítica": "problema", "atenção": "atencao", "estável": "ok"}.get(d.get("situacao"), "tinta")
    frases = [rf"Situação gerencial: \textbf{{\color{{{_cor_sit}}}{d.get('situacao', 'não classificada')}}}. "
              + (rf"Alertas: {esc('; '.join(d.get('alertas_gerenciais', [])))}. " if d.get('alertas_gerenciais') else "")
              + rf"Em {esc(d['nome'])} ({d['dias_uteis']} dias úteis), a unidade recebeu \textbf{{{m['chegadas']}}} processos e "
              rf"deu saída em \textbf{{{m['saidas']}}}"]
    if d["estoque_ini"] is not None and d["estoque_fim"] is not None:
        frases[-1] += rf"; o estoque foi de {num(d['estoque_ini'])} para \textbf{{{num(d['estoque_fim'])}}}"
    frases[-1] += "."
    if av or rs["nao_revisada"]:
        frases.append(rf"Resumo das {m['saidas']} saídas: {esc(S.contexto_respostas(rs, m['saidas']))}.")
    if m["lead"] is not None:
        frases.append(rf"Na mediana, o processo ficou {dias(m['lead'])} dias na unidade, {dias(m['cycle'])} deles em trabalho.")
    if d["aprovacoes"]:
        frases.append(rf"{len(d['aprovacoes'])} aprovação(ões) de projeto concluída(s).")
    if d["afastamentos"]:
        frases.append(rf"{len(d['afastamentos'])} período(s) de férias ou licença de servidores.")
    a(" ".join(frases))

    # ---------- Indicadores
    a(r"\section{Indicadores}")
    a(r"{\small\begin{longtable}{@{}L{92mm}R{22mm}R{22mm}R{24mm}@{}}\toprule")
    a(rf"Indicador & {esc(d['nome'].split(' de ')[0].capitalize() if tipo == 'mensal' else d['nome'])} & {rot_ant} & $\Delta$ \\ \midrule\endhead")
    a(r"\multicolumn{4}{@{}l}{\textit{Fluxo}} \\")
    a(linha("Chegadas (demanda)", m["chegadas"], an["chegadas"]))
    a(linha("Saídas (vazão)", m["saidas"], an["saidas"]))
    a(linha("Saldo (chegadas $-$ saídas)", m["saldo"], an["saldo"], "s"))
    a(linha("Saídas por dia útil", taxa(m["saidas"], d["dias_uteis"]),
            taxa(an["saidas"], S.dias_uteis_no_periodo(*d["ant_periodo"])), "n1"))
    a(r"\multicolumn{4}{@{}l}{\textit{Respostas (revisão processual de cada saída)}} \\")
    a(linha("Respostas corretas ÷ saídas avaliadas (com ou sem ressalva)", m["correta"], an["correta"], "%"))
    a(linha("Respostas corretas", S.corretas(rs), S.corretas(an["respostas"])))
    a(linha("\\quad das quais com ressalva", rs["ressalvas"], an["respostas"]["ressalvas"]))
    a(linha("Respostas com problema", rs["incorreta"], an["respostas"]["incorreta"]))
    a(linha("Saídas sem revisão", rs["nao_revisada"], an["respostas"]["nao_revisada"]))
    a(linha("Conformidade geral da revisão (todos os eixos)", m["conformidade"], an["conformidade"], "%"))
    a(r"\multicolumn{4}{@{}l}{\textit{Tempo (mediana das saídas, dias)}} \\")
    a(linha("Lead time: chegada → saída", m["lead"], an["lead"], "d"))
    a(linha("Cycle time: início do trabalho → saída", m["cycle"], an["cycle"], "d"))
    a(linha("Espera na fila: chegada → início", m["espera"], an["espera"], "d"))
    a(linha(f"Saídas no prazo ({S.PRAZO_PROJETO} d projeto; {S.PRAZO_PADRAO} d demais)", m["no_prazo"], an["no_prazo"], "%"))
    a(r"\multicolumn{4}{@{}l}{\textit{Produção e qualidade}} \\")
    a(linha("Documentos gerados", ev.get("gerados", 0), ev_an.get("gerados", 0)))
    a(linha("Assinaturas", ev.get("assinados", 0), ev_an.get("assinados", 0)))
    a(linha("Blocos de assinatura disponibilizados", ev.get("blocos", 0), ev_an.get("blocos", 0)))
    a(linha("Taxa de erro: assinaturas canceladas ÷ assinaturas", m["erro"], an["erro"], "%"))
    a(linha(f"Taxa de retorno: voltaram em até {S.RETORNO_DIAS} dias", m["retorno"], an["retorno"], "%"))
    a(linha("Aprovações de projeto concluídas", len(d["aprovacoes"]), None))
    a(r"\bottomrule\end{longtable}}")
    if d["ant_parcial"]:
        a(rf"\notarodape{{{rot_ant}: dados parciais, reconstruídos do histórico dos processos que o robô viu (a coleta "
          rf"completa da caixa começou em {d['cobertura']:%d/%m/%Y}).}}")

    # ---------- Fluxo
    a(r"\section{Fluxo " + ("mês a mês" if tipo == "anual" else "semana a semana") + "}")
    a(r"\begin{center}" + grafico_fluxo(d["subs"]) + r"\end{center}")
    cab = "Mês" if tipo == "anual" else "Semana"
    a(r"{\small\begin{longtable}{@{}L{24mm}rrrrrrr@{}}\toprule "
      rf"{cab} & Chegadas & Saídas & Saldo & Estoque & Lead & Plenamente corretas & Docs \\ \midrule\endhead")
    for s in d["subs"]:
        if s["sem_dados"]:
            a(rf"{esc(s['rotulo'])} & \multicolumn{{7}}{{l}}{{\textit{{—}}}} \\")
            continue
        r_ = s["respostas"]
        a(rf"{esc(s['rotulo'])}{'$^{*}$' if s['parcial'] else ''} & {s['chegadas']} & {s['saidas']} & "
          rf"{'+' if s['saldo'] > 0 else ''}{s['saldo']} & {num(s['estoque'])} & {dias(s['lead'])} & "
          rf"{r_['correta']}/{r_['correta'] + r_['ressalvas'] + r_['incorreta']} & {s['eventos'].get('gerados', 0)} \\")
    a(r"\bottomrule\end{longtable}}")
    a(r"\notarodape{Estoque: processos na caixa no fim do " + ("mês" if tipo == "anual" else "período")
      + r". Lead: mediana dos dias na unidade de quem saiu. Plenamente corretas: respostas sem ressalva sobre as avaliadas; respostas com ressalva aparecem separadamente. "
      + (r"$^{*}$ antes da coleta completa: contagens baixas." if any(s["parcial"] and not s["sem_dados"] for s in d["subs"]) else "") + "}")
    g = grafico_estoque(d["serie"])
    if g:
        a(r"\subsection{Estoque na caixa}")
        a(r"\begin{center}" + g + r"\end{center}")

    # ---------- Respostas
    a(r"\section{A unidade respondeu de forma correta?}")
    a(r"Cada saída passa pela revisão processual do robô, que confere se o documento da GEREST responde ao pedido, trata "
      r"de todos os pontos, tem fundamentação correta e foi assinado por quem tem atribuição. "
      rf"\respostaok\ {rs['correta']} corretas · \respostaat\ {rs['ressalvas']} corretas com ressalva · "
      rf"\respostanc\ {rs['incorreta']} com problema · \respostanr\ {rs['nao_revisada']} sem revisão.")
    g = grafico_respostas(d["subs"])
    if g:
        a(r"\begin{center}" + g + r"\end{center}")
    if d["problemas"]:
        a(rf"\subsection{{Respostas com problema ({len(d['problemas'])})}}")
        a(r"{\small\begin{longtable}{@{}L{30mm}L{30mm}L{110mm}@{}}\toprule Processo & Servidor & O que a revisão apontou \\ \midrule\endhead")
        for p in sorted(d["problemas"], key=lambda p: p["saida"])[:MAX_PROBLEMAS]:
            a(rf"{esc(p['numero'])}\newline{{\scriptsize {p['saida']:%d/%m}}} & {esc(S.nome_de(p['usuario'], d['nomes']), 30)} & "
              rf"{{\scriptsize {esc((p.get('resposta') or {}).get('ponto') or '—', 300)}}} \\")
        if len(d["problemas"]) > MAX_PROBLEMAS:
            a(rf"\multicolumn{{3}}{{@{{}}l}}{{\itshape … e mais {len(d['problemas']) - MAX_PROBLEMAS}}} \\")
        a(r"\bottomrule\end{longtable}}")

    if d["ressalvas"]:
        a(rf"\subsection{{Corretas com ressalva ({len(d['ressalvas'])})}}")
        a(r"{\small\begin{longtable}{@{}L{30mm}L{30mm}L{110mm}@{}}\toprule Processo & Servidor & Ressalva da revisão \\ \midrule\endhead")
        for p in sorted(d["ressalvas"], key=lambda p: p["saida"])[:MAX_PROBLEMAS]:
            a(rf"{esc(p['numero'])}\newline{{\scriptsize {p['saida']:%d/%m}}} & {esc(S.nome_de(p['usuario'], d['nomes']), 30)} & "
              rf"{{\scriptsize {esc((p.get('resposta') or {}).get('ponto') or '—', 300)}}} \\")
        if len(d["ressalvas"]) > MAX_PROBLEMAS:
            a(rf"\multicolumn{{3}}{{@{{}}l}}{{\itshape … e mais {len(d['ressalvas']) - MAX_PROBLEMAS}}} \\")
        a(r"\bottomrule\end{longtable}}")

    # ---------- Equipe
    a(r"\section{Equipe}")
    if d["equipe"]:
        a(r"{\small\begin{longtable}{@{}L{52mm}rrrrrrr@{}}\toprule "
          r"Servidor & Saídas & Corretas & c/ ressalva & Problema & Docs & Assin. & Canc. \\ \midrule\endhead")
        for x in d["equipe"]:
            r_ = x["respostas"]
            avx = r_["correta"] + r_["ressalvas"] + r_["incorreta"]
            corretas = f"{S.corretas(r_)}/{avx}" if avx else "—"
            a(rf"{esc(x['nome'], 40)} & {x['saidas']} & {corretas} & {r_['ressalvas'] or ''} & {r_['incorreta'] or ''} & "
              rf"{x['gerados']} & {x['assinados']} & {x['canc'] or ''} \\")
        a(r"\bottomrule\end{longtable}}")
        a(r"\notarodape{Conta o que aparece no histórico do SEI: mostra movimentação, não mede complexidade. "
          r"Corretas: respostas corretas (com ou sem ressalva) sobre as avaliadas. Canc.: assinaturas canceladas.}")
    else:
        a("Nenhuma movimentação registrada no período.")

    # ---------- Afastamentos
    a(r"\section{Férias, licenças e afastamentos}")
    A = d["afast_mod"]
    if d["afastamentos"] and A:
        a(r"{\small\begin{longtable}{@{}L{42mm}L{32mm}L{40mm}R{16mm}L{28mm}@{}}\toprule "
          r"Servidor & Tipo & Período & Dias úteis & Situação \\ \midrule\endhead")
        for p in d["afastamentos"]:
            uteis = S.dias_uteis_no_periodo(max(p["ini"], d["ini"]), min(p["fim"], d["fim"]))
            a(rf"{esc(A.nome_de(p), 40)} & {esc(p['tipo'])} & {p['ini']:%d/%m/%Y} a {p['fim']:%d/%m/%Y} & {uteis} & "
              rf"{esc(p.get('status', ''))} \\")
        a(r"\bottomrule\end{longtable}}")
    else:
        a("Nenhum período de férias ou licença de servidor encontrado nos processos de pessoal.")

    # ---------- Aprovações
    a(rf"\section{{Aprovações de projeto concluídas ({len(d['aprovacoes'])})}}")
    if d["aprovacoes"]:
        a(r"{\small\begin{longtable}{@{}L{30mm}L{98mm}L{18mm}r@{}}\toprule Processo & Empreendimento & Assinado & Dias \\ \midrule\endhead")
        for t in d["aprovacoes"]:
            a(rf"{esc(t['numero'])} & {esc(t.get('objeto') or t.get('assunto'), 160)} & {t['data_final']:%d/%m/%Y} & "
              rf"{num(t.get('dias_assinatura'))} \\")
        a(r"\bottomrule\end{longtable}}")
        a(r"\notarodape{Termo de Aprovação de Projeto assinado pela DIRPPO, sem assinatura cancelada depois nem bloco em aberto. "
          r"Dias: da criação do termo à última assinatura.}")
    else:
        a("Nenhum Termo de Aprovação de Projeto concluído no período.")

    # ---------- Demanda
    a(r"\section{Demanda: de onde vem, o que é e para onde vai}")
    a(r"{\footnotesize\noindent " + tabela_top(d["origens"], m["chegadas"], "Origem das chegadas") + r"\hfill "
      + tabela_top(d["classes"], m["chegadas"], "Classificação") + r"\hfill "
      + tabela_top(d["destinos"], m["saidas"], "Destino das saídas") + r"\par}")
    a(r"\notarodape{Fonte: históricos do SEI coletados pelo Já SEI!. Chegada e saída contam pela data do andamento no SEI. "
      r"A resposta é avaliada pela revisão processual que o robô faz de cada saída; sem revisão, vale a análise do processo.}")
    titulo = "Relatório anual" if tipo == "anual" else "Relatório mensal"
    sub = (f"{d['ini']:%d/%m/%Y} a {d['fim']:%d/%m/%Y} · {d['dias_uteis']} dias úteis · comparação com "
           + ("o ano anterior" if tipo == "anual" else "o mês anterior"))
    per = esc(d["nome"].capitalize() if tipo == "mensal" else d["nome"])
    return S.documento_latex(titulo, per, esc(sub), "\n".join(c), d["gerado"])


def gerar(tipo, ini=None, so_tex=False):
    """Gera o relatório mensal ('mensal', ini = 1º dia do mês) ou anual ('anual', ini = 1º de janeiro).
    Devolve (caminho, erro, resumo) — resumo é um dict para a legenda do Telegram."""
    if tipo == "anual":
        ini = date(ini.year, 1, 1) if ini else ano_anterior()[0]
        fim = date(ini.year, 12, 31)
        nome = f"relatorio_anual_{ini.year}"
    else:
        ini = ini.replace(day=1) if ini else mes_anterior()[0]
        fim = fim_do_mes(ini.year, ini.month)
        nome = f"relatorio_mensal_{ini:%Y-%m}"
    d = dados(ini, fim, tipo)
    tex = gerar_tex(d)
    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)
    (PASTA_SAIDA / f"{nome}.tex").write_text(tex, encoding="utf-8")
    rs = d["m"]["respostas"]
    resumo = {"nome": d["nome"], "chegadas": d["m"]["chegadas"], "saidas": d["m"]["saidas"],
              "estoque": d["estoque_fim"], "corretas": S.corretas(rs), "ressalvas": rs["ressalvas"],
              "avaliadas": rs["correta"] + rs["ressalvas"] + rs["incorreta"], "problemas": rs["incorreta"],
              "parcial": d["parcial"], "sem_dados": d["sem_dados"]}
    if so_tex:
        return PASTA_SAIDA / f"{nome}.tex", "", resumo
    destino = PASTA_SAIDA / f"{nome}.pdf"
    ok, erro = S.compilar(tex, destino)
    return (destino if ok else None), erro, resumo


def main():
    args = sys.argv[1:]
    tipo = "anual" if args and args[0] in ("ano", "anual") else "mensal"
    ini = None
    for x in args[1:]:
        if re.fullmatch(r"\d{4}-\d{2}", x):
            ini = date(int(x[:4]), int(x[5:]), 1)
        elif re.fullmatch(r"\d{4}", x):
            ini = date(int(x), 1, 1)
    caminho, erro, resumo = gerar(tipo, ini, so_tex="--tex" in args)
    print(caminho or f"Não gerei o PDF: {erro}")
    print(resumo)
    return 0 if caminho else 1


if __name__ == "__main__":
    sys.exit(main())
