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
from sei_arquivo import gravar_atomico
import re
import statistics
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"


import sei_resumo as R  # noqa: E402
import sei_relatorio as S  # noqa: E402
pasta_saida = S.pasta_saida
import sei_unidades
from sei_visibilidade import limpar_dados, sem_referencias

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


def dados(ini, fim, tipo, *, pode_ver=None):
    d = {"ini": ini, "fim": fim, "tipo": tipo, "gerado": datetime.now(), "cobertura": S.inicio_da_cobertura(),
         "nome": nome_do_periodo(ini, tipo)}
    passagens, eventos, termos, nomes = S.ler_tudo(pode_ver=pode_ver)
    d["nomes"] = nomes
    serie = S.serie_da_caixa(pode_ver=pode_ver)
    d["m"] = S.metricas(passagens, eventos, ini, fim)
    caixa = R.linhas_visiveis(R.processos_na_caixa(), pode_ver)
    d["sem_responsavel"] = sum(1 for p in caixa if not R.atribuido(p))
    d["antigos"] = sum(1 for p in caixa if p.get("_dias", 0) > 30)
    d["situacao"], d["alertas_gerenciais"] = S.situacao_gerencial(
        parcial=ini < d["cobertura"], sem_responsavel=d["sem_responsavel"], antigos=d["antigos"]
    )
    a_ini, a_fim = periodo_anterior(ini, fim, tipo)
    d["ant"] = S.metricas(passagens, eventos, a_ini, a_fim)
    d["ant_periodo"] = (a_ini, a_fim)
    d["ant_parcial"] = a_ini < d["cobertura"]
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
        regs = A.atualizar() if pode_ver is None else [r for r in A.registros() if pode_ver(r.get("numero"))]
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
    return limpar_dados(d, pode_ver)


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


def gerar_tex(d, *, pode_ver=None):
    geral = pode_ver is not None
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
          r"Antes disso faltam processos que saíram sem terem sido vistos pelo Já SEI!, e as contagens ficam baixas.}")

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
        frases.append(R.plural(len(d['aprovacoes']), 'aprovação de projeto concluída', 'aprovações de projeto concluídas') + ".")
    if d["afastamentos"]:
        frases.append(R.plural(len(d['afastamentos']), 'período', 'períodos') + " de férias ou licença de servidores.")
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
        a(rf"\notarodape{{{rot_ant}: dados parciais, reconstruídos do histórico dos processos que o Já SEI! viu (a coleta "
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
    a(rf"Cada saída passa pela revisão processual do Já SEI!, que confere se o documento da {sei_unidades.ativa()} responde ao pedido, trata "
      r"de todos os pontos, tem fundamentação correta e foi assinado por quem tem atribuição. "
      rf"\respostaok\ {rs['correta']} corretas · \respostaat\ {rs['ressalvas']} corretas com ressalva · "
      rf"\respostanc\ {rs['incorreta']} com problema · \respostanr\ {rs['nao_revisada']} sem revisão.")
    g = grafico_respostas(d["subs"])
    if g:
        a(r"\begin{center}" + g + r"\end{center}")
    if d["problemas"]:
        a(rf"\subsection{{Respostas com problema ({len(d['problemas'])})}}")
        a(r"{\small\begin{longtable}{@{}L{58mm}L{28mm}L{84mm}@{}}\toprule Processo e assunto & Servidor & O que a revisão apontou \\ \midrule\endhead")
        for p in sorted(d["problemas"], key=lambda p: p["saida"])[:MAX_PROBLEMAS]:
            a(rf"{S.num_tex(p['numero'], pode_ver=pode_ver, dados={**p, 'especificacao': p.get('assunto')})}\newline{{\scriptsize {p['saida']:%d/%m}}} & {esc(S.nome_de(p['usuario'], d['nomes']), 30) if not geral else '—'} & "
              rf"{{\scriptsize {esc((p.get('resposta') or {}).get('ponto') or '—', 300)}}} \\")
        if len(d["problemas"]) > MAX_PROBLEMAS:
            a(rf"\multicolumn{{3}}{{@{{}}l}}{{\itshape … e mais {len(d['problemas']) - MAX_PROBLEMAS}}} \\")
        a(r"\bottomrule\end{longtable}}")

    if d["ressalvas"]:
        a(rf"\subsection{{Corretas com ressalva ({len(d['ressalvas'])})}}")
        a(r"{\small\begin{longtable}{@{}L{58mm}L{28mm}L{84mm}@{}}\toprule Processo e assunto & Servidor & Ressalva da revisão \\ \midrule\endhead")
        for p in sorted(d["ressalvas"], key=lambda p: p["saida"])[:MAX_PROBLEMAS]:
            a(rf"{S.num_tex(p['numero'], pode_ver=pode_ver, dados={**p, 'especificacao': p.get('assunto')})}\newline{{\scriptsize {p['saida']:%d/%m}}} & {esc(S.nome_de(p['usuario'], d['nomes']), 30) if not geral else '—'} & "
              rf"{{\scriptsize {esc((p.get('resposta') or {}).get('ponto') or '—', 300)}}} \\")
        if len(d["ressalvas"]) > MAX_PROBLEMAS:
            a(rf"\multicolumn{{3}}{{@{{}}l}}{{\itshape … e mais {len(d['ressalvas']) - MAX_PROBLEMAS}}} \\")
        a(r"\bottomrule\end{longtable}}")

    if not geral:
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
        a(r"{\small\begin{longtable}{@{}L{128mm}L{18mm}r@{}}\toprule Processo e assunto & Assinado & Dias \\ \midrule\endhead")
        for t in d["aprovacoes"]:
            a(rf"{S.num_tex(t['numero'], pode_ver=pode_ver, dados={**t, 'especificacao': t.get('objeto') or t.get('assunto')})} & {t['data_final']:%d/%m/%Y} & "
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
    a(r"\notarodape{Fonte: históricos do SEI coletados pelo Já SEI! Chegada e saída contam pela data do andamento no SEI. "
      r"A resposta é avaliada pela revisão processual que o Já SEI! faz de cada saída; sem revisão, vale a análise do processo.}")
    titulo = "Relatório anual" if tipo == "anual" else "Relatório mensal"
    sub = (f"{d['ini']:%d/%m/%Y} a {d['fim']:%d/%m/%Y} · {d['dias_uteis']} dias úteis · comparação com "
           + ("o ano anterior" if tipo == "anual" else "o mês anterior"))
    per = esc(d["nome"].capitalize() if tipo == "mensal" else d["nome"])
    return S.documento_latex(titulo, per, esc(sub), "\n".join(c), d["gerado"])


def gerar(tipo, ini=None, so_tex=False, *, pode_ver=None, diretorio=None):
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
    d = dados(ini, fim, tipo, **({"pode_ver": pode_ver} if pode_ver is not None else {}))
    tex = sem_referencias(gerar_tex(d, **({"pode_ver": pode_ver} if pode_ver is not None else {})), pode_ver)
    pasta = diretorio or pasta_saida()
    pasta.mkdir(parents=True, exist_ok=True)
    gravar_atomico(pasta / f"{nome}.tex", tex)
    rs = d["m"]["respostas"]
    resumo = {"nome": d["nome"], "chegadas": d["m"]["chegadas"], "saidas": d["m"]["saidas"],
              "estoque": d["estoque_fim"], "corretas": S.corretas(rs), "ressalvas": rs["ressalvas"],
              "avaliadas": rs["correta"] + rs["ressalvas"] + rs["incorreta"], "problemas": rs["incorreta"],
              "parcial": d["parcial"], "sem_dados": d["sem_dados"]}
    if so_tex:
        return pasta / f"{nome}.tex", "", resumo
    destino = pasta / f"{nome}.pdf"
    ok, erro = S.compilar(tex, destino)
    return (destino if ok else None), erro, resumo


# ------------------------------------------------------------ desempenho de um servidor no mês (2026-11-05)
RE_TIPO_DOC = re.compile(r"\(([^\d()]+?)\s*[\d/]*\)")     # "Gerado documento público 5183945 (Despacho 270)"
RE_ATRIB_PARA = re.compile(r"atribu[íi]d[oa] para\s+(\S+)", re.I)
# 2026-11-05.7 (pedido do Gustavo): a função do servidor muda o que se avalia. Quem faz a triagem (recebe, filtra e
# distribui, como o Paulo) quase não gera documento; quem processa (analisa, redige, movimenta) gera. Triagem = muitas
# atribuições e repasses a outras unidades e poucas peças, nos FUNCAO_MESES meses até o do relatório (um mês de férias
# não muda a função). Ajuste os limites aqui se a leitura não bater com a realidade.
TRIAGEM_MIN_MOVIMENTOS = 15     # atribuições + repasses
TRIAGEM_MOV_POR_DOC = 3
FUNCAO_MESES = 3
FUNCOES = {"triagem": "Triagem e distribuição",
           "processamento": "Processamento (análise, documentos e movimentação)",
           "pouca": "Pouca movimentação registrada no período"}
MESES_TENDENCIA = 6


def _producao(eventos, passagens, u, ini, fim):
    evs = [e for e in eventos if e["usuario"] == u and S.no_periodo(e["data"], ini, fim)
           and not (e["tipo"] == "atribuicoes" and re.search(rf"\b{re.escape(u)}\s*$", e.get("descricao", "")))]   # auto-atribuição não é triagem
    sa = [p for p in passagens if p.get("saida") and p.get("usuario") == u and S.no_periodo(p["saida"], ini, fim)]
    cont = {}
    for e in evs:
        cont[e["tipo"]] = cont.get(e["tipo"], 0) + 1
    return evs, sa, cont


def funcao_de(cont, saidas):
    mov = cont.get("atribuicoes", 0) + sum(1 for p in saidas if p.get("como") == "Enviado")
    docs = cont.get("gerados", 0)
    if mov >= TRIAGEM_MIN_MOVIMENTOS and mov >= TRIAGEM_MOV_POR_DOC * max(docs, 1):
        return "triagem"
    return "processamento" if docs or saidas or cont.get("assinados") else "pouca"


def funcao_janela(eventos, passagens, u, ini, fim):
    """Função do servidor pelos FUNCAO_MESES meses que terminam no do relatório."""
    i0 = ini
    for _ in range(FUNCAO_MESES - 1):
        i0 = (i0 - timedelta(days=1)).replace(day=1)
    _, s, c = _producao(eventos, passagens, u, i0, fim)
    return funcao_de(c, s)


def tempos_de_triagem(evs, passagens):
    """Dias da chegada do processo à primeira atribuição feita pelo servidor, uma vez por passagem."""
    por_num = {}
    for p in passagens:
        if p.get("chegada"):
            por_num.setdefault(p["numero"], []).append(p)
    vistos, tempos = set(), []
    for e in sorted((e for e in evs if e["tipo"] == "atribuicoes"), key=lambda e: e["data"]):
        for p in por_num.get(e["numero"], []):
            if p["chegada"] <= e["data"] and (not p.get("saida") or e["data"] <= p["saida"]):
                k = (e["numero"], p["chegada"])
                if k not in vistos:
                    vistos.add(k)
                    tempos.append((e["data"] - p["chegada"]).total_seconds() / 86400)
                break
    return tempos


def dados_servidor(usuario, ano, mes):
    """Tudo do servidor no mês, com a referência da unidade e a tendência dos últimos meses."""
    ini, fim = date(ano, mes, 1), fim_do_mes(ano, mes)
    passagens, eventos, _, nomes = S.ler_tudo()
    eu, pu = {}, {}                  # eventos e passagens por usuário, indexados uma vez (antes: varredura por servidor)
    for e in eventos:
        eu.setdefault(e["usuario"], []).append(e)
    for p in passagens:
        pu.setdefault(p.get("usuario"), []).append(p)
    nome = nomes.get(usuario) or usuario
    evs, saidas, cont = _producao(eu.get(usuario, []), pu.get(usuario, []), usuario, ini, fim)
    saidas.sort(key=lambda p: p["saida"])
    d = {"usuario": usuario, "nome": nome, "ini": ini, "fim": fim, "ano": ano, "mes": mes, "evs": evs,
         "saidas": saidas, "cont": cont, "funcao": funcao_janela(eu.get(usuario, []), pu.get(usuario, []), usuario, ini, fim), "rs": S.contar_respostas(saidas),
         "nomes": nomes, "parcial": ini < S.inicio_da_cobertura(), "em_curso": fim >= date.today()}
    d["tipos"] = {}
    for e in evs:
        if e["tipo"] == "gerados":
            m = RE_TIPO_DOC.search(e.get("descricao", ""))
            t = m[1].strip() if m else "sem tipo"
            d["tipos"][t] = d["tipos"].get(t, 0) + 1
    d["processos"] = sorted({e["numero"] for e in evs} | {p["numero"] for p in saidas})
    d["leads"] = [p["lead"] for p in saidas if p.get("lead") is not None]
    d["no_prazo"] = sum(1 for p in saidas if p.get("lead") is not None and p["lead"] <= p["prazo"])
    atrib = [e for e in evs if e["tipo"] == "atribuicoes"]
    d["distribuidos"] = len({e["numero"] for e in atrib})
    d["para_quem"] = {}
    for e in atrib:
        m = RE_ATRIB_PARA.search(e.get("descricao", ""))
        if m:
            q = S.nome_de(m[1], nomes)
            d["para_quem"][q] = d["para_quem"].get(q, 0) + 1
    d["triagem_dias"] = tempos_de_triagem(evs, passagens)
    d["repasses"] = sum(1 for p in saidas if p.get("como") == "Enviado")

    # Dias úteis do mês sem férias/licença do servidor (afastamentos lidos dos processos de pessoal)
    uteis = [ini + timedelta(days=k) for k in range((fim - ini).days + 1) if S.dia_util(ini + timedelta(days=k))]
    fora, d["afast"] = set(), []
    try:
        import sei_afastamentos as A
        for p in A.no_intervalo(ini, fim, A.atualizar()):
            if S.mesma_pessoa(p.get("servidor"), nome):
                d["afast"].append(p)
                fora |= {x for x in uteis if p["ini"] <= x <= p["fim"]}
    except Exception as e:
        print(f"(afastamentos: {e})", file=sys.stderr)
    d["uteis"], d["fora"] = len(uteis), len(fora)
    d["disponiveis"] = len(uteis) - len(fora)

    # Unidade: cada servidor com produção no mês (para a comparação e a mediana dos de mesma função)
    equipe = {e["usuario"] for e in eventos if e["usuario"] and S.no_periodo(e["data"], ini, fim)}
    equipe |= {p["usuario"] for p in passagens if p.get("saida") and p.get("usuario") and S.no_periodo(p["saida"], ini, fim)}
    d["equipe"] = []
    for u in equipe:
        if not re.fullmatch(r"m\d+", u or ""):           # só servidores (login m…); terceiros que assinam ficam fora
            continue
        e2, s2, c2 = _producao(eu.get(u, []), pu.get(u, []), u, ini, fim)
        d["equipe"].append({"usuario": u, "nome": S.nome_de(u, nomes), "gerados": c2.get("gerados", 0),
                            "assinados": c2.get("assinados", 0), "atribuicoes": c2.get("atribuicoes", 0),
                            "saidas": len(s2), "funcao": funcao_janela(eu.get(u, []), pu.get(u, []), u, ini, fim),
                            "processos": len({x["numero"] for x in e2} | {x["numero"] for x in s2})})
    d["equipe"].sort(key=lambda x: -(x["gerados"] + x["saidas"] + x["atribuicoes"]))

    # Tendência: os últimos meses do servidor e a mediana da unidade
    d["tendencia"] = []
    a_, m_ = ano, mes
    for _ in range(MESES_TENDENCIA):
        i2, f2 = date(a_, m_, 1), fim_do_mes(a_, m_)
        _, s2, c2 = _producao(eventos, passagens, usuario, i2, f2)
        outros = {e["usuario"] for e in eventos if S.no_periodo(e["data"], i2, f2) and re.fullmatch(r"m\d+", e["usuario"] or "")}
        cs = [_producao(eu.get(u, []), pu.get(u, []), u, i2, f2) for u in outros]
        med = lambda xs: statistics.median(xs) if xs else 0   # noqa: E731
        d["tendencia"].insert(0, {"rotulo": f"{MESES_CURTOS[m_ - 1]}/{str(a_)[2:]}", "gerados": c2.get("gerados", 0),
                                  "atribuicoes": c2.get("atribuicoes", 0), "saidas": len(s2),
                                  "med_gerados": med([c.get("gerados", 0) for _, _, c in cs]),
                                  "med_saidas": med([len(s) for _, s, _ in cs])})
        a_, m_ = (a_ - 1, 12) if m_ == 1 else (a_, m_ - 1)

    # Carga de agora
    d["carga"] = d["antigos"] = d["vencidos"] = d["sem_atribuicao"] = 0
    d["carga_lista"] = []
    try:
        for v in R.processos_na_caixa():
            if not R.atribuido(v):
                d["sem_atribuicao"] += 1
            if R.atribuido_a_mim(v, {"matricula": usuario, "nome": nome}):
                d["carga"] += 1
                d["antigos"] += v.get("_dias", 0) > 30
                d["vencidos"] += bool(v.get("_prazo") and v["_prazo"]["_data"] < date.today())
                d["carga_lista"].append(v)
    except Exception as e:
        print(f"(caixa: {e})", file=sys.stderr)
    return d


def _pares(d):
    """Servidores da mesma função (inclui o próprio): a referência justa."""
    return [x for x in d["equipe"] if x["funcao"] == d["funcao"]]


def _mediana(xs):
    xs = list(xs)
    return statistics.median(xs) if xs else None


def _avaliacao(d):
    """Frases de leitura, pela função do servidor."""
    c, f = d["cont"], []
    pares = _pares(d)
    if d["funcao"] == "triagem":
        f.append(f"Função identificada pelo histórico: triagem e distribuição ({c.get('atribuicoes', 0)} atribuições, "
                 f"{d['repasses']} repasses e {c.get('gerados', 0)} documentos no mês). Nesta função a produção documental não é o indicador: "
                 "o trabalho se mede pelos processos distribuídos e repassados, pela rapidez da triagem e pelo que fica sem atribuição.")
        if d["triagem_dias"]:
            f.append(f"Na mediana, distribuiu {S.mediana(d['triagem_dias']):.1f} dias depois da chegada do processo."
                     .replace(".", ",", 1))
        if d["sem_atribuicao"]:
            f.append(f"Hoje há {d['sem_atribuicao']} processos na caixa sem atribuição.")
    elif d["funcao"] == "processamento":
        f.append(f"Função identificada pelo histórico: processamento (análises, documentos e movimentação). "
                 f"Avaliado pela produção documental, pelas saídas e pela correção das respostas.")
        md = _mediana(x["gerados"] for x in pares)
        if md is not None and len(pares) > 1:
            f.append(f"Gerou {c.get('gerados', 0)} documentos; a mediana dos {len(pares)} servidores de processamento "
                     f"foi {md:.0f}.")
        tc = S.taxa_correta(d["rs"])
        if tc is not None:
            f.append(f"Das saídas avaliadas, {tc:.0%} tinham a resposta correta (com ou sem ressalva).")
    else:
        f.append("Pouca movimentação registrada no mês" + (" (férias ou licença no período)." if d["fora"] else "."))
    if d["fora"]:
        f.append(f"Esteve afastado {d['fora']} dos {d['uteis']} dias úteis.")
    return f


def servidor_mes(usuario, ano, mes, d=None):
    """Relatório do mês de um servidor da unidade (login do SEI), em texto HTML do Telegram."""
    h = R.h
    d = d or dados_servidor(usuario, ano, mes)
    c, rs, saidas = d["cont"], d["rs"], d["saidas"]
    L = [f"👤 <b>{h(d['nome'])}</b> ({h(usuario)})",
         f"📅 <b>Relatório de {MESES[mes - 1]} de {ano}</b>" + (" · <i>mês em curso</i>" if d["em_curso"] else ""),
         f"👤 Função: <b>{FUNCOES[d['funcao']]}</b>",
         f"📅 {d['uteis']} dias úteis" + (f", {d['fora']} de férias ou licença → <b>{d['disponiveis']}</b> disponíveis" if d["fora"] else ""),
         "", "<b>🔎 Avaliação</b>"] + [f"• {h(x)}" for x in _avaliacao(d)]
    if d["funcao"] == "triagem":
        L += ["", "<b>📋 Triagem e distribuição</b>",
              f"• Processos distribuídos: <b>{d['distribuidos']}</b> ({c.get('atribuicoes', 0)} atribuições)"]
        if d["triagem_dias"]:
            L.append(f"• Chegada → distribuição (mediana): <b>{S.mediana(d['triagem_dias']):.1f} d</b>".replace(".", ","))
        if d["para_quem"]:
            L.append("• Para quem: " + ", ".join(f"{h(n)} {q}" for n, q in sorted(d["para_quem"].items(), key=lambda x: -x[1])))
        L.append(f"• Repasses a outras unidades: {d['repasses']}")
    L += ["", "<b>📝 Produção no SEI</b>"]
    L.append(f"• Documentos gerados: <b>{c.get('gerados', 0)}</b>"
             + (" (" + ", ".join(f"{n} {h(t)}" for t, n in sorted(d["tipos"].items(), key=lambda x: -x[1])) + ")" if d["tipos"] else ""))
    L.append(f"• Assinaturas: <b>{c.get('assinados', 0)}</b>"
             + (f" · cancelamentos de assinatura: {c['canc_assinatura']}" if c.get("canc_assinatura") else ""))
    for k, rot in (("blocos", "Blocos de assinatura disponibilizados"), ("exclusoes", "Documentos excluídos")):
        if c.get(k):
            L.append(f"• {rot}: {c[k]}")
    if d["funcao"] != "triagem" and c.get("atribuicoes"):
        L.append(f"• Atribuições feitas: {c['atribuicoes']}")
    L.append(f"• Processos em que atuou: <b>{len(d['processos'])}</b>")
    L += ["", "<b>📤 Saídas da unidade (enviou ou concluiu)</b>",
          f"• Total: <b>{len(saidas)}</b> ({sum(1 for p in saidas if p.get('como') == 'Concluído')} concluídos na unidade)"]
    if d["leads"]:
        L.append(f"• Tempo na unidade até a saída (mediana): <b>{S.mediana(d['leads']):.0f} d</b>"
                 f" · no prazo de referência: {d['no_prazo']}/{len(d['leads'])}")
    if saidas:
        tc = S.taxa_correta(rs)
        L.append(f"• Respostas: ✅ {rs['correta']} corretas · ⚠️ {rs['ressalvas']} com ressalva · "
                 f"❌ {rs['incorreta']} com problema · ❔ {rs['nao_revisada']} não revisadas"
                 + (f" → <b>{tc:.0%}</b> corretas" if tc is not None else ""))
        problemas = []
        for p in saidas:
            r = p.get("resposta") or {}
            if r.get("nivel") not in ("incorreta", "ressalvas"):
                continue
            icone = "❌" if r["nivel"] == "incorreta" else "⚠️"
            ident = R.identificacao_processo(p["numero"], dados={**p, "especificacao": p.get("assunto")})
            ponto = f": <i>{h(R.curto(r['ponto'], 140))}</i>" if r.get("ponto") else ""
            problemas.append(f"{ident}\n{icone} {'Problema' if icone == '❌' else 'Ressalva'} na resposta{ponto}")
        if problemas:
            L.extend(("", R.limitar_itens("<b>Respostas que pedem atenção</b>", problemas, 2600, separador=R.ENTRE_ITENS)))
    L += ["", "<b>📌 Carga atual na caixa</b>",
          f"• Atribuídos agora: <b>{d['carga']}</b>" + (f" · {d['antigos']} há mais de 30 d" if d["antigos"] else "")
          + (f" · {d['vencidos']} com prazo vencido" if d["vencidos"] else "")]
    if d["afast"]:
        L += ["", "<b>📅 Afastamentos no mês</b>"]
        L += [f"• {h(p.get('tipo') or 'afastamento')}: {p['ini']:%d/%m} a {p['fim']:%d/%m}" for p in d["afast"]]
    pares = _pares(d)
    if len(pares) > 1:
        chave = "atribuicoes" if d["funcao"] == "triagem" else "gerados"
        L += ["", f"<b>👤 Referência</b> (mediana dos {len(pares)} servidores de {FUNCOES[d['funcao']].split(' (')[0].lower()})",
              f"• {'Atribuições' if chave == 'atribuicoes' else 'Documentos gerados'}: {_mediana(x[chave] for x in pares):.0f}"
              f" · saídas: {_mediana(x['saidas'] for x in pares):.0f}"]
    L += ["", "<i>Conta o que aparece no histórico dos processos lidos no SEI; a função é deduzida desse "
          "histórico. Não mede sozinho a complexidade do trabalho: leia junto com os processos.</i>"]
    if d["parcial"]:
        L.append("<i>⚠️ Mês anterior à primeira leitura completa da caixa: os números podem estar incompletos.</i>")
    return "\n".join(L)


# ---- PDF do servidor
def _grafico_semanas(d, largura="17cm", altura="4.8cm"):
    """Produção do servidor por semana do mês (documentos, assinaturas, atribuições, saídas)."""
    semanas, x = [], d["ini"] - timedelta(days=d["ini"].weekday())
    while x <= d["fim"]:
        semanas.append((max(x, d["ini"]), min(x + timedelta(days=6), d["fim"])))
        x += timedelta(days=7)
    series = [("gerados", "serie1", "Documentos gerados"), ("assinados", "serie2", "Assinaturas"),
              ("atribuicoes", "neutro!60", "Atribuições"), ("saidas", "problema!70", "Saídas")]
    val = {k: [sum(1 for e in d["evs"] if e["tipo"] == k and S.no_periodo(e["data"], a, b)) for a, b in semanas]
           for k, *_ in series if k != "saidas"}
    val["saidas"] = [sum(1 for p in d["saidas"] if S.no_periodo(p["saida"], a, b)) for a, b in semanas]
    series = [s for s in series if any(val[s[0]])]
    if not series:
        return ""
    n, ymax = len(semanas), max(max(val[k]) for k, *_ in series) * 1.25 + 1
    rot = ",".join("{" + f"{a:%d/%m}" + "}" for a, _ in semanas)
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[ybar, bar width=6pt, width={largura}, height={altura}, {S.EIXO}, ymax={ymax:.1f}, "
         rf"xmin=-0.6, xmax={n - 0.4}, xtick={{0,...,{n - 1}}}, xticklabels={{{rot}}}, "
         r"legend columns=4, legend style={at={(0,1.03)}, anchor=south west}, "
         r"legend image code/.code={\draw[#1,draw=none] (0cm,-0.1cm) rectangle (0.25cm,0.12cm);}, "
         r"nodes near coords, nodes near coords style={font=\tiny, color=black!70}]"]
    for k, cor, _ in series:
        t.append(rf"\addplot[fill={cor}, draw=none] coordinates {{" + " ".join(f"({i},{v})" for i, v in enumerate(val[k])) + "};")
    t += [r"\legend{" + ", ".join(r for *_, r in series) + "}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def _grafico_unidade(d, chave, rotulo):
    """Barras horizontais: todos os servidores da unidade no indicador; o servidor em destaque."""
    eq = sorted(d["equipe"], key=lambda x: x[chave])
    if len(eq) < 2 or not any(x[chave] for x in eq):
        return ""
    n = len(eq)
    nomes = ",".join("{" + esc(x["nome"]) + "}" for x in eq)
    xmax = max(x[chave] for x in eq) * 1.2 + 1
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[xbar, bar width=5pt, width=15cm, height={max(4, 0.45 * n + 1.5):.1f}cm, "
         r"axis lines*=left, axis line style={gray!60}, tick style={draw=none}, tick label style={font=\scriptsize}, "
         rf"xmin=0, xmax={xmax:.1f}, ymin=-0.6, ymax={n - 0.4}, ytick={{0,...,{n - 1}}}, yticklabels={{{nomes}}}, "
         r"xmajorgrids, major grid style={gray!15}, nodes near coords, nodes near coords style={font=\tiny}, "
         rf"title={{\scriptsize {rotulo}}}]"]
    t.append(r"\addplot[fill=neutro!35, draw=none] coordinates {"
             + " ".join(f"({x[chave]},{i})" for i, x in enumerate(eq) if x["usuario"] != d["usuario"]) + "};")
    eu = [(i, x) for i, x in enumerate(eq) if x["usuario"] == d["usuario"]]
    if eu:
        t.append(r"\addplot[fill=serie1, draw=none] coordinates {" + f"({eu[0][1][chave]},{eu[0][0]})" + "};")
    t += [r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def _grafico_tendencia(d, largura="17cm", altura="4.6cm"):
    tr = d["tendencia"]
    chave, rot = (("atribuicoes", "Atribuições") if d["funcao"] == "triagem" else ("gerados", "Documentos gerados"))
    n = len(tr)
    ymax = max([x[chave] for x in tr] + [x["saidas"] for x in tr] + [x["med_gerados"] for x in tr] + [1]) * 1.25
    rots = ",".join("{" + x["rotulo"] + "}" for x in tr)
    t = [r"\begin{tikzpicture}",
         rf"\begin{{axis}}[width={largura}, height={altura}, {S.EIXO}, ymax={ymax:.1f}, xmin=-0.3, xmax={n - 0.7}, "
         rf"xtick={{0,...,{n - 1}}}, xticklabels={{{rots}}}, legend columns=3, legend style={{at={{(0,1.03)}}, anchor=south west}}]",
         rf"\addplot[serie1, line width=1.2pt, mark=*, mark size=1.5pt] coordinates {{" + " ".join(f"({i},{x[chave]})" for i, x in enumerate(tr)) + "};",
         r"\addplot[problema!70, line width=1.2pt, mark=square*, mark size=1.5pt] coordinates {" + " ".join(f"({i},{x['saidas']})" for i, x in enumerate(tr)) + "};"]
    leg = [rot, "Saídas"]
    if chave == "gerados":
        t.append(r"\addplot[neutro, dashed, line width=0.8pt] coordinates {" + " ".join(f"({i},{x['med_gerados']})" for i, x in enumerate(tr)) + "};")
        leg.append("Mediana da unidade (documentos)")
    t += [r"\legend{" + ", ".join(leg) + "}", r"\end{axis}", r"\end{tikzpicture}"]
    return "\n".join(t)


def gerar_tex_servidor(d):
    c, rs = d["cont"], d["rs"]
    a = []
    corpo = a.append
    if d["parcial"]:
        corpo(r"\aviso{\textbf{Mês parcial}: anterior à coleta completa da caixa; as contagens podem estar baixas.}")
    av = rs["correta"] + rs["ressalvas"] + rs["incorreta"]
    if d["funcao"] == "triagem":
        tri = S.mediana(d["triagem_dias"]) if d["triagem_dias"] else None
        k = [(str(d["distribuidos"]), "processos distribuídos", f"{c.get('atribuicoes', 0)} atribuições"),
             (dias(tri) if tri is not None else "—", "dias até distribuir", "mediana chegada → atribuição"),
             (str(d["repasses"]), "repasses", "a outras unidades"),
             (str(d["sem_atribuicao"]), "sem atribuição", "na caixa agora"),
             (str(d["disponiveis"]), "dias disponíveis", f"de {d['uteis']} úteis")]
    else:
        k = [(str(c.get("gerados", 0)), "documentos gerados", f"{c.get('assinados', 0)} assinaturas"),
             (str(len(d["saidas"])), "saídas", f"{len(d['processos'])} processos com atuação"),
             (f"{S.corretas(rs)}/{av}" if av else "—", "respostas corretas", f"{rs['ressalvas']} c/ ressalva · {rs['incorreta']} c/ problema"),
             (dias(S.mediana(d["leads"])) if d["leads"] else "—", "dias até a saída", "mediana"),
             (str(d["carga"]), "atribuídos agora", f"{d['antigos']} há +30 d")]
    corpo(r"\begin{kpis}{5}")
    corpo(" & ".join(rf"\kpi{{{esc(v)}}}{{{esc(r)}}}{{{esc(nota)}}}" for v, r, nota in k) + r" \\")
    corpo(r"\end{kpis}")
    corpo(r"\section{Leitura}")
    corpo(" ".join(esc(x) for x in _avaliacao(d)))

    if d["funcao"] == "triagem" and d["para_quem"]:
        corpo(r"\section{Distribuição}")
        corpo(r"{\small\begin{tabular}{@{}L{80mm}r@{}}\toprule Para quem & Atribuições \\ \midrule")
        for nome, q in sorted(d["para_quem"].items(), key=lambda x: -x[1]):
            corpo(rf"{esc(nome)} & {q} \\")
        corpo(r"\bottomrule\end{tabular}}")

    g = _grafico_semanas(d)
    if g:
        corpo(r"\section{Produção ao longo do mês}")
        corpo(r"\begin{center}" + g + r"\end{center}")

    corpo(r"\section{Relação com a unidade}")
    pares = _pares(d)
    chave, rot = (("atribuicoes", "Atribuições no mês") if d["funcao"] == "triagem" else ("gerados", "Documentos gerados no mês"))
    tot = lambda k: sum(x[k] for x in d["equipe"])   # noqa: E731
    corpo(r"{\small\begin{tabular}{@{}L{60mm}R{22mm}R{30mm}R{28mm}@{}}\toprule")
    corpo(r"Indicador & Servidor & Mediana (mesma função) & Parcela da unidade \\ \midrule")
    for kk, rr in (("gerados", "Documentos gerados"), ("assinados", "Assinaturas"), ("atribuicoes", "Atribuições"),
                   ("saidas", "Saídas"), ("processos", "Processos com atuação")):
        eu = next((x[kk] for x in d["equipe"] if x["usuario"] == d["usuario"]), 0)
        md = _mediana(x[kk] for x in pares)
        corpo(rf"{rr} & \textbf{{{eu}}} & {'—' if md is None else num(md)} & {pc(taxa(eu, tot(kk)))} \\")
    corpo(r"\bottomrule\end{tabular}}")
    corpo(rf"\notarodape{{{len(d['equipe'])} servidores com movimentação no mês; {len(pares)} na mesma função "
          rf"({esc(FUNCOES[d['funcao']].split(' (')[0].lower())}). A comparação justa é com os da mesma função.}}")
    g = _grafico_unidade(d, chave, rot)
    if g:
        corpo(r"\begin{center}" + g + r"\end{center}")

    corpo(rf"\section{{Evolução nos últimos {MESES_TENDENCIA} meses}}")
    corpo(r"\begin{center}" + _grafico_tendencia(d) + r"\end{center}")

    if d["tipos"]:
        corpo(r"\section{Documentos gerados por tipo}")
        corpo(tabela_top(sorted(d["tipos"].items(), key=lambda x: -x[1]), c.get("gerados", 0), "Tipo"))

    if d["saidas"]:
        corpo(r"\section{Saídas e correção das respostas}")
        corpo(r"{\small\begin{longtable}{@{}L{58mm}L{14mm}L{26mm}R{12mm}L{54mm}@{}}\toprule")
        corpo(r"Processo e assunto & Data & Como / destino & Dias & Resposta \\ \midrule\endhead")
        for p in d["saidas"]:
            r = p.get("resposta") or {}
            cor = {"correta": r"\respostaok", "ressalvas": r"\respostaat", "incorreta": r"\respostanc"}.get(r.get("nivel"), r"\respostanr")
            destino = p.get("como", "") + (f" · {R.sigla(p['destino'])}" if p.get("destino") else "")
            corpo(rf"{S.num_tex(p['numero'], dados={**p, 'especificacao': p.get('assunto')})} & {p['saida']:%d/%m} & {esc(destino, 40)} & "
                  rf"{dias(p['lead']) if p.get('lead') is not None else '—'} & {cor}~{esc(r.get('rotulo', 'não revisada'))}"
                  + (rf": {esc(R.curto(r.get('ponto', ''), 160))}" if r.get("ponto") else "") + r" \\")
        corpo(r"\bottomrule\end{longtable}}")

    gerados = sorted((e for e in d["evs"] if e["tipo"] == "gerados"), key=lambda e: e["data"])
    if gerados:
        corpo(r"\section{Documentos gerados}")
        corpo(r"{\small\begin{longtable}{@{}L{18mm}L{60mm}L{82mm}@{}}\toprule Data & Processo e assunto & Documento \\ \midrule\endhead")
        for e in gerados[:80]:
            corpo(rf"{e['data']:%d/%m %H:%M} & {S.num_tex(e['numero'])} & {esc(e.get('descricao', ''), 120)} \\")
        if len(gerados) > 80:
            corpo(rf"\multicolumn{{3}}{{@{{}}l}}{{\textit{{… e mais {len(gerados) - 80}}}}} \\")
        corpo(r"\bottomrule\end{longtable}}")

    corpo(r"\section{Carga atual na caixa}")
    corpo(rf"{d['carga']} processos atribuídos agora, {d['antigos']} há mais de 30 dias"
          + (rf", {d['vencidos']} com prazo vencido" if d["vencidos"] else "") + ".")
    if d["carga_lista"]:
        corpo(r"{\small\begin{longtable}{@{}L{68mm}R{14mm}L{84mm}@{}}\toprule Processo e assunto & Dias & Pedido \\ \midrule\endhead")
        for v in sorted(d["carga_lista"], key=lambda v: -v.get("_dias", 0))[:40]:
            corpo(rf"{S.num_tex(v.get('Processo', ''))} & {v.get('_dias', '') if v.get('_dias', -1) >= 0 else '—'} & "
                  rf"{esc(v.get('Pedido') or v.get('Classificação') or '', 110)} \\")
        corpo(r"\bottomrule\end{longtable}}")

    if d["afast"]:
        corpo(r"\section{Afastamentos no mês}")
        corpo(r"\begin{itemize}" + "".join(rf"\item {esc(p.get('tipo') or 'afastamento')}: {p['ini']:%d/%m/%Y} a {p['fim']:%d/%m/%Y}"
                                           for p in d["afast"]) + r"\end{itemize}")
    corpo(r"\notarodape{Conta o que aparece no histórico dos processos coletados pelo Já SEI!; a função é deduzida desse "
          r"histórico dos últimos 3 meses (muitas atribuições e repasses e poucos documentos = triagem). Não mede sozinho a complexidade do trabalho.}")
    return S.documento_latex(f"Desempenho do servidor", f"{MESES[d['mes'] - 1].capitalize()} de {d['ano']}",
                             esc(f"{d['nome']} ({d['usuario']})"), "\n".join(a))


def servidor_pdf(usuario, ano, mes, so_tex=False):
    """PDF do servidor no mês. Devolve (caminho ou None, erro)."""
    d = dados_servidor(usuario, ano, mes)
    tex = gerar_tex_servidor(d)
    pasta = pasta_saida() / "servidores"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = f"desempenho_{usuario}_{ano}-{mes:02d}"
    gravar_atomico(pasta / f"{nome}.tex", tex)
    if so_tex:
        return pasta / f"{nome}.tex", ""
    ok, erro = S.compilar(tex, pasta / f"{nome}.pdf")
    return (pasta / f"{nome}.pdf" if ok else None), erro


def main():
    args = sys.argv[1:]
    if args and args[0] == "servidor":
        if len(args) < 2 or args[1].startswith("--"):
            print("Uso: sei_relatorio_periodo.py servidor MATRÍCULA [AAAA-MM]")
            return 1
        m = re.fullmatch(r"(\d{4})-(\d{2})", args[2]) if len(args) > 2 else None
        hoje = date.today()
        ano, mes = (int(m[1]), int(m[2])) if m else (hoje.year, hoje.month)
        if "--pdf" in args:
            caminho, erro = servidor_pdf(args[1], ano, mes)
            print(caminho or f"Não gerei o PDF: {erro}")
            return 0 if caminho else 1
        print(R.sem_tags(servidor_mes(args[1], ano, mes)))
        return 0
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
