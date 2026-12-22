#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_desenho.py - Desenho de apoio das justificativas do analista: perfil de trechos da rede (terreno, poços de
visita, tubos e cotas), em SVG, feito em Python a partir dos números que a análise copiou da planilha. Sem IA: o
desenho sai em escala dos dados, e o que se destaca é calculado aqui: degrau, saída acima da chegada (com um
detalhe ampliado do fundo do poço) e recobrimento menor que 1,00 m.

Entrada (campo "desenho" de uma justificativa):
  {"tipo": "perfil",
   "trechos": [{"de": "PV3", "para": "PV6", "extensao": 20.0, "dn": 0.60,
                "greide_mont": 818.053, "greide_jus": 817.350, "fundo_mont": 816.153, "fundo_jus": 815.450}, ...],
   "legenda": "frase dizendo o que o desenho mostra"}
De 1 a 4 trechos seguidos, de montante para jusante; extensão e cotas em m; dn em m (acima de 5 é lido como mm).

figura(desenho) devolve o HTML (<figure> com o SVG e a legenda) ou "" se os dados não servirem.

  python sei_desenho.py --teste     grava um exemplo em /tmp/sei_desenho_teste.html
"""
import html
import re
import sys

import sei_calculos
import sei_tubos

W, H = 760, 450
ESQ, DIR, TOPO, BASE_Y = 70, 60, 86, 330        # margens do desenho; BASE_Y = linha de baixo do terreno
POCO = 8                                          # meia largura do poço, em px (esquemático)
PERTO = 105                                       # poços mais próximos que isto (px) têm os rótulos em linhas alternadas
COR = {"traco": "#1d2328", "suave": "#5a6575", "solo": "#e6e9ed", "vao": "#ffffff", "agua": "#8fbde9", "ac": "#b93a0b"}
DEGRAU_MAX = 2.0                                  # Diretrizes de Microdrenagem, item 4.5.2: altura máxima do degrau
RECOBRIMENTO = 1.0                                # Diretrizes, item 4.9, V (medido sobre o pavimento)


def num(v, casas=3):
    return f"{v:.{casas}f}".replace(".", ",")


def _esc(s):
    return html.escape(str(s), quote=True)


def _txt(x, y, s, anc="middle", cor="traco", peso="normal", mono=False, tam=11):
    fonte = "DejaVu Sans Mono, monospace" if mono else "DejaVu Sans, sans-serif"
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anc}" fill="{COR[cor]}" font-size="{tam}" '
            f'font-weight="{peso}" font-family="{fonte}">{_esc(s)}</text>')


def _trechos(d):
    """Trechos válidos, com dn em metros; [] se faltar número ou se a lista não servir."""
    saida = []
    for t in (d.get("trechos") or [])[:4]:
        r = {k: _f(t.get(k)) for k in ("extensao", "dn", "greide_mont", "greide_jus", "fundo_mont", "fundo_jus")}
        if None in r.values() or r["extensao"] <= 0 or r["dn"] <= 0:
            return []
        r["dn"] = r["dn"] / 1000 if r["dn"] > 5 else r["dn"]
        r["de"], r["para"] = str(t.get("de") or "")[:14], str(t.get("para") or "")[:14]
        saida.append(r)
    return saida


def perfil(d):
    """(SVG do perfil, ampliação vertical em vezes, saídas acima da chegada achadas) ou ("", 0, [])."""
    tr = _trechos(d)
    if not tr:
        return "", 0, []
    total = sum(t["extensao"] for t in tr)
    sx = (W - ESQ - DIR) / total
    xs, acum = [ESQ], 0.0
    for t in tr:
        acum += t["extensao"]
        xs.append(ESQ + acum * sx)
    emax = max(max(t["greide_mont"], t["greide_jus"], t["fundo_mont"] + t["dn"], t["fundo_jus"] + t["dn"]) for t in tr)
    emin = min(min(t["fundo_mont"], t["fundo_jus"]) for t in tr)
    sy = (BASE_Y - 24 - TOPO) / max(emax - emin, 1.0)
    y = lambda cota: TOPO + (emax - cota) * sy
    nomes = [tr[0]["de"]] + [t["para"] for t in tr]
    greides = [tr[0]["greide_mont"]] + [t["greide_jus"] for t in tr]
    baixo = [False]                                     # rótulos em linha alternada quando os poços ficam perto
    for k in range(1, len(xs)):
        baixo.append(xs[k] - xs[k - 1] < PERTO and not baixo[-1])
    p = []                                              # peças do desenho, na ordem de pintura
    terreno = " ".join(f"{x:.1f},{y(g):.1f}" for x, g in zip(xs, greides))
    p.append(f'<polygon fill="{COR["solo"]}" points="{ESQ - 30},{y(greides[0]):.1f} {terreno} '
             f'{W - DIR + 30},{y(greides[-1]):.1f} {W - DIR + 30},{BASE_Y} {ESQ - 30},{BASE_Y}"/>')
    p.append(f'<polyline fill="none" stroke="{COR["traco"]}" stroke-width="1.5" points="{ESQ - 30},{y(greides[0]):.1f} '
             f'{terreno} {W - DIR + 30},{y(greides[-1]):.1f}"/>')
    for k, x in enumerate(xs):                          # poços: do terreno até o fundo mais baixo que chega ou sai
        fundos = ([tr[k - 1]["fundo_jus"]] if k else []) + ([tr[k]["fundo_mont"]] if k < len(tr) else [])
        alt = max(y(min(fundos)) - y(greides[k]) + 4, 6)
        p.append(f'<rect x="{x - POCO:.1f}" y="{y(greides[k]):.1f}" width="{2 * POCO}" height="{alt:.1f}" '
                 f'fill="{COR["vao"]}" stroke="{COR["traco"]}" stroke-width="1.5"/>')
    for k, t in enumerate(tr):                          # tubos
        xa, xb = xs[k] + POCO, xs[k + 1] - POCO
        p.append(f'<polygon fill="{COR["vao"]}" stroke="{COR["traco"]}" stroke-width="1.5" points="'
                 f'{xa:.1f},{y(t["fundo_mont"]):.1f} {xb:.1f},{y(t["fundo_jus"]):.1f} '
                 f'{xb:.1f},{y(t["fundo_jus"] + t["dn"]):.1f} {xa:.1f},{y(t["fundo_mont"] + t["dn"]):.1f}"/>')
    notas, achados = {}, []                             # notas: poço → [(texto, em destaque)]
    for k in range(1, len(tr)):                         # no poço: saída acima da chegada, ou degrau
        chega, sai, x = tr[k - 1]["fundo_jus"], tr[k]["fundo_mont"], xs[k]
        dif = sai - chega
        if dif > 0.005:                                 # a água fica parada até a cota da saída
            ya, ys = y(chega), y(sai)
            xa, xb = xs[k - 1] + POCO, x - POCO
            queda = y(tr[k - 1]["fundo_jus"]) - y(tr[k - 1]["fundo_mont"])
            larg = min(xb - xa, (ya - ys) * (xb - xa) / queda) if queda > 0 else xb - xa
            p.append(f'<polygon fill="{COR["agua"]}" points="{xb - larg:.1f},{ys:.1f} {x + POCO - 0.8:.1f},{ys:.1f} '
                     f'{x + POCO - 0.8:.1f},{ya:.1f} {xb:.1f},{ya:.1f}"/>')
            p.append(f'<line x1="{x + POCO:.1f}" y1="{ys:.1f}" x2="{x + POCO:.1f}" y2="{ya:.1f}" stroke="{COR["ac"]}" stroke-width="5"/>')
            notas.setdefault(k, []).append((f"saída {num(dif, 2)} m acima da chegada", True))
            achados.append({"pv": nomes[k], "de": tr[k - 1]["de"], "para": tr[k]["para"], "chega": chega, "sai": sai,
                            "decl": (tr[k - 1]["fundo_mont"] - chega) / tr[k - 1]["extensao"]})
        elif dif < -0.005:
            notas.setdefault(k, []).append((f"degrau de {num(-dif, 2)} m", -dif > DEGRAU_MAX + 0.005))
    for k in range(len(xs)):                            # recobrimento menor que 1,00 m (o menor entre o que chega e o que sai)
        pontas = ([(tr[k - 1]["fundo_jus"], tr[k - 1]["dn"])] if k else []) + \
                 ([(tr[k]["fundo_mont"], tr[k]["dn"])] if k < len(tr) else [])
        rec = min(greides[k] - f - dn - sei_tubos.parede(dn) for f, dn in pontas)   # parede: NBR 8890, Tabela A.1
        if rec < RECOBRIMENTO - 0.005:
            notas.setdefault(k, []).append((f"recobrimento {num(rec, 2)} m" if rec > 0 else "tubo aflora", False))
    for k, x in enumerate(xs):                          # nome e greide no topo, com guia até o terreno
        dy = 28 if baixo[k] else 0
        p.append(f'<line x1="{x:.1f}" y1="{38 + dy}" x2="{x:.1f}" y2="{y(greides[k]):.1f}" stroke="{COR["suave"]}" '
                 f'stroke-width="0.6" stroke-dasharray="2 3"/>')
        p.append(_txt(x, 18 + dy, nomes[k], peso="bold", tam=12))
        p.append(_txt(x, 32 + dy, f"greide {num(greides[k])}", cor="suave", mono=True, tam=10))
        for n, (s, forte) in enumerate(notas.get(k, [])):
            p.append(_txt(x, BASE_Y + 18 + (14 if baixo[k] else 0) + 14 * n, s, cor="ac" if forte else "traco",
                          peso="bold" if forte else "normal", tam=10))
    for k, t in enumerate(tr):                          # cotas de fundo: a que sai acima do tubo, a que chega abaixo
        p.append(_txt(xs[k] + POCO + 5, y(t["fundo_mont"] + t["dn"]) - 5, num(t["fundo_mont"]), "start", mono=True))
        p.append(_txt(xs[k + 1] - POCO - 5, y(t["fundo_jus"]) + 14, num(t["fundo_jus"]), "end", mono=True))
        meio, linha = (xs[k] + xs[k + 1]) / 2, BASE_Y + 66 + (30 if k % 2 else 0)
        decl = (t["fundo_mont"] - t["fundo_jus"]) / t["extensao"] * 100
        p.append(_txt(meio, linha, f"{t['de']}→{t['para']} · {num(t['extensao'], 2)} m", peso="bold"))
        p.append(_txt(meio, linha + 14, f"DN {num(t['dn'], 2)} · {num(decl, 2)}%", cor="suave", mono=True, tam=10))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" '
           f'aria-label="{_esc(d.get("legenda") or "Perfil dos trechos da rede")}">' + "".join(p) + "</svg>")
    return svg, sy / sx, achados


def detalhe(a):
    """Detalhe esquemático (sem escala) do fundo do poço onde a saída fica acima da chegada: a soleira, a água parada
    e as duas cotas. `a` = um item de `achados` do perfil."""
    c, t = COR, _txt
    seta = (f'<defs><marker id="seta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c["traco"]}"/></marker></defs>')
    linha = lambda x1, y1, x2, y2, cor="traco", larg=2, extra="": (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c[cor]}" stroke-width="{larg}"{extra}/>')
    p = [seta, f'<rect x="40" y="40" width="680" height="170" fill="{c["solo"]}"/>',
         f'<polygon fill="{c["vao"]}" points="50,56 330,56 330,180 50,120"/>',
         f'<polygon fill="{c["vao"]}" points="330,40 450,40 450,180 330,180"/>',
         f'<polygon fill="{c["vao"]}" points="450,56 710,56 710,145 450,140"/>',
         f'<polygon fill="{c["agua"]}" points="143.3,140 450,140 450,180 330,180"/>',
         linha(50, 120, 330, 180), linha(330, 180, 450, 180), linha(450, 140, 710, 145),
         linha(50, 56, 330, 56, larg=1, extra=' stroke-dasharray="5 4"'), linha(450, 56, 710, 56, larg=1, extra=' stroke-dasharray="5 4"'),
         linha(330, 40, 330, 56), linha(450, 40, 450, 56),
         linha(450, 140, 450, 180, "ac", 6), linha(476, 140, 476, 180, "ac", 1.5), linha(470, 140, 482, 140, "ac", 1.5),
         linha(470, 180, 482, 180, "ac", 1.5),
         t(488, 165, f"{num(a['sai'] - a['chega'], 2)} m", "start", "ac", "bold", tam=12),
         t(58, 78, f"{a['de']}→{a['pv']} chega", "start", peso="bold"), linha(58, 92, 128, 107, larg=1.2, extra=' marker-end="url(#seta)"'),
         t(702, 78, f"{a['pv']}→{a['para']} sai", "end", peso="bold"), linha(630, 92, 700, 94, larg=1.2, extra=' marker-end="url(#seta)"'),
         t(390, 30, a["pv"], peso="bold", tam=12), t(262, 132, "água parada até a cota da saída"),
         f'<circle cx="330" cy="180" r="4" fill="{c["ac"]}"/>', t(322, 200, f"chegada: {num(a['chega'])}", "end", mono=True, peso="bold"),
         f'<circle cx="450" cy="140" r="4" fill="{c["ac"]}"/>', t(460, 128, f"saída: {num(a['sai'])}", "start", mono=True, peso="bold")]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 220" role="img" '
            f'aria-label="Detalhe do fundo do {_esc(a["pv"])}: saída acima da chegada">' + "".join(p) + "</svg>")


RE_PV = re.compile(r"\b(PV|POÇO|POCO|CAIXA|CX)[\s.\-]*(INT(?:ERNO)?|EXIST(?:ENTE)?\.?|\d+[A-Z]?)\b", re.I)
RE_COTAS = re.compile(r"recobriment|degrau|queda|cota|declividade|fundo|profundidade|soleira|chegada|sa[íi]da acima", re.I)


def nome_pv(tipo, resto):
    """'PV-01', 'pv 1', 'PV1' → 'PV1'; 'PV EXIST.' → 'PVEXIST'; 'Caixa 13' → 'CAIXA13'."""
    tipo = {"POÇO": "PV", "POCO": "PV", "CX": "CAIXA"}.get(tipo.upper(), tipo.upper())
    resto = resto.upper().rstrip(".").replace("ERNO", "").replace("ENTE", "")
    return tipo + (str(int(resto[:-1] if resto[-1:].isalpha() and resto[:-1].isdigit() else resto)) + (resto[-1] if resto[-1:].isalpha() and resto[:-1].isdigit() else "")
                   if resto[:1].isdigit() else resto)


def desenho_da_rede(texto, rede, maximo=4):
    """2026-11-13: desenho de apoio sem depender do modelo: se o texto da justificativa fala de cotas e cita PVs que
    estão nos trechos da rede (calculos_entrada.json), monta o perfil com 2 a 4 trechos seguidos em volta deles,
    com as cotas da planilha. Devolve o campo "desenho" ou None."""
    if not RE_COTAS.search(texto or ""):
        return None
    citados = {nome_pv(m.group(1), m.group(2)) for m in RE_PV.finditer(texto)}
    if not citados:
        return None
    trs = []
    for t in rede or []:
        if not isinstance(t, dict):
            continue
        m_ = RE_PV.search(str(t.get("pv_mont") or "")); j_ = RE_PV.search(str(t.get("pv_jus") or ""))
        if m_ and j_:
            trs.append((nome_pv(m_.group(1), m_.group(2)), nome_pv(j_.group(1), j_.group(2)), t))
    alvo = next((i for i, (a, b, _) in enumerate(trs) if a in citados and b in citados), None)
    if alvo is None:
        alvo = next((i for i, (a, b, _) in enumerate(trs) if b in citados or a in citados), None)
    if alvo is None:
        return None
    cadeia = [alvo]
    while len(cadeia) < maximo:                      # junta o trecho seguinte e o anterior, preferindo os citados
        prox = next((i for i, (a, _, _) in enumerate(trs) if a == trs[cadeia[-1]][1] and i not in cadeia), None)
        ant = next((i for i, (_, b, _) in enumerate(trs) if b == trs[cadeia[0]][0] and i not in cadeia), None)
        if prox is None and ant is None:
            break
        if prox is not None and (ant is None or trs[prox][1] in citados or trs[cadeia[-1]][1] in citados):
            cadeia.append(prox)
        else:
            cadeia.insert(0, ant)
    trechos = [{"de": trs[i][2].get("pv_mont"), "para": trs[i][2].get("pv_jus"), "extensao": trs[i][2].get("extensao"),
                "dn": trs[i][2].get("dn"), "greide_mont": trs[i][2].get("cota_terreno_mont"),
                "greide_jus": trs[i][2].get("cota_terreno_jus"), "fundo_mont": trs[i][2].get("cota_fundo_mont"),
                "fundo_jus": trs[i][2].get("cota_fundo_jus")} for i in cadeia]
    d = {"tipo": "perfil", "trechos": trechos,
         "legenda": f"Trechos {trechos[0]['de']} a {trechos[-1]['para']}, com as cotas da planilha de cálculo"
                    + (f" ({trs[cadeia[0]][2].get('fonte')})." if trs[cadeia[0]][2].get("fonte") else ".")}
    return d if _trechos(d) else None


# ------------------------------------------------------------ terraplenagem e pavimentação (2026-11-13)
RAMPA_MAX, K_MIN, CORTE_ATERRO = 9.0, 8.0, 0.50      # Diretrizes de Pavimentação (2010), item 2.4.3, I e II


def _f(v):
    """Número no formato do calculos_entrada.json ("400 mm", "1.800,20"), pelo leitor do sei_calculos; None se não for."""
    return sei_calculos.num(v)


def _svg(p, rotulo):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="{_esc(rotulo)}">'
            + "".join(p) + "</svg>")


def greide(d):
    """Perfil da via: terreno, greide e subleito (greide − espessura do pavimento) pelas estacas da nota de serviço;
    em destaque o trecho com corte ou aterro no subleito acima de 50 cm."""
    est = []
    for e in d.get("estacas") or []:
        x, t, g = _f(e.get("dist_m")), _f(e.get("cota_terreno")), _f(e.get("cota_greide"))
        if None not in (x, t, g):
            est.append((x, t, g, str(e.get("estaca") or "")))
    est.sort(key=lambda e: e[0])
    esp = (sei_calculos.espessura_cm(d.get("espessura_cm")) or 0) / 100
    if len(est) < 2 or est[-1][0] <= est[0][0]:
        return ""
    x0, x1 = est[0][0], est[-1][0]
    cmax = max(max(t, g) for _, t, g, _ in est)
    cmin = min(min(t, g - esp) for _, t, g, _ in est)
    sx = (W - ESQ - DIR) / (x1 - x0)
    sy = (BASE_Y - 30 - TOPO) / max(cmax - cmin, 0.5)
    X = lambda x: ESQ + (x - x0) * sx
    Y = lambda c: TOPO + (cmax - c) * sy
    p = [f'<polygon fill="{COR["solo"]}" points="' + " ".join(f"{X(x):.1f},{Y(t):.1f}" for x, t, _, _ in est)
         + f' {X(x1):.1f},{BASE_Y} {X(x0):.1f},{BASE_Y}"/>']
    fora = []
    for (xa, ta, ga, _), (xb, tb, gb, _) in zip(est, est[1:]) if esp else []:   # sem espessura não há subleito
        for x, t, g in ((xa, ta, ga), (xb, tb, gb)):
            if abs(g - esp - t) > CORTE_ATERRO + 1e-6 and (x, t, g) not in fora:
                fora.append((x, t, g))
    for x, t, g in fora:                              # barra vertical entre subleito e terreno onde passa de 50 cm
        p.append(f'<line x1="{X(x):.1f}" y1="{Y(t):.1f}" x2="{X(x):.1f}" y2="{Y(g - esp):.1f}" stroke="{COR["ac"]}" stroke-width="5"/>')
    p.append(f'<polyline fill="none" stroke="{COR["traco"]}" stroke-width="1.5" points="'
             + " ".join(f"{X(x):.1f},{Y(t):.1f}" for x, t, _, _ in est) + '"/>')
    p.append(f'<polyline fill="none" stroke="{COR["traco"]}" stroke-width="2.5" points="'
             + " ".join(f"{X(x):.1f},{Y(g):.1f}" for x, _, g, _ in est) + '"/>')
    if esp:
        p.append(f'<polyline fill="none" stroke="{COR["suave"]}" stroke-width="1" stroke-dasharray="5 4" points="'
                 + " ".join(f"{X(x):.1f},{Y(g - esp):.1f}" for x, _, g, _ in est) + '"/>')
    ultimo = -1e9                                     # estacas: nome a cada 60 px, sem amontoar
    for x, t, g, nome in est:
        if X(x) - ultimo >= 60:
            p.append(f'<line x1="{X(x):.1f}" y1="{BASE_Y}" x2="{X(x):.1f}" y2="{BASE_Y + 4}" stroke="{COR["suave"]}"/>')
            p.append(_txt(X(x), BASE_Y + 16, nome, tam=9, mono=True, cor="suave"))
            ultimo = X(x)
    fins = [-1e9, -1e9, -1e9]                         # rótulos de corte e aterro em 3 linhas, sem encostar
    for x, t, g in sorted(fora):
        dif = g - esp - t
        rot = f"{'aterro' if dif > 0 else 'corte'} {num(abs(dif), 2)} m"
        lin = next((i for i in range(3) if X(x) - fins[i] > 8 + 3.3 * len(rot)), None)
        if lin is None:
            continue                                  # o valor aparece na barra; o texto não cabe sem amontoar
        p.append(_txt(X(x), BASE_Y + 32 + 13 * lin, rot, cor="ac", peso="bold", tam=10))
        fins[lin] = X(x) + 3.3 * len(rot)
    p.append(_txt(ESQ, 20, f"{d.get('via') or 'Via'}: terreno (linha fina), greide (grossa) e subleito (tracejada)",
                  "start", peso="bold", tam=12))
    p.append(_txt(ESQ, 36, f"Em destaque: corte ou aterro no subleito acima de {num(CORTE_ATERRO, 2)} m "
                           f"({len(fora)} estaca(s)); pavimento de {num(esp * 100, 1)} cm" if esp else
                  ("Espessura do pavimento inválida: corte e aterro no subleito não marcados."
                   if d.get("espessura_cm") not in (None, "")
                   else "Espessura do pavimento não informada: corte e aterro no subleito não marcados."),
                  "start", cor="suave", tam=10))
    return _svg(p, f"Perfil de terraplenagem de {d.get('via') or 'via'}")


def rampas(d):
    """Rampas da via (barras, com o limite de 9%) e K das curvas verticais (com o mínimo de 8)."""
    rs = [r for r in (_f(x) for x in d.get("rampas") or []) if r is not None][:14]
    ks = [(str(c.get("pi") or ""), k) for c in d.get("curvas") or [] for k in [_f(c.get("K"))] if k is not None][:8]
    if not rs and not ks:
        return ""
    p = [_txt(ESQ, 20, f"{d.get('via') or 'Via'}: rampas e curvas verticais", "start", peso="bold", tam=12)]
    if rs:
        topo = max(RAMPA_MAX + 2, max(abs(r) for r in rs) + 1)
        so_positivas = min(rs) >= 0                   # rampas sem sinal: só a metade de cima
        y0, alt = (290, 230) if so_positivas else (175, 120)     # eixo do 0% e altura de cada metade
        Y = lambda v: y0 - v / topo * alt
        larg = (W - ESQ - DIR) / len(rs)
        for v in (RAMPA_MAX,) if so_positivas else (RAMPA_MAX, -RAMPA_MAX):
            p.append(f'<line x1="{ESQ}" y1="{Y(v):.1f}" x2="{W - DIR}" y2="{Y(v):.1f}" stroke="{COR["ac"]}" stroke-dasharray="6 4"/>')
        p.append(_txt(W - DIR, Y(RAMPA_MAX) - 4, f"limite {num(RAMPA_MAX, 0)}%", "end", cor="ac", tam=10))
        p.append(f'<line x1="{ESQ}" y1="{y0}" x2="{W - DIR}" y2="{y0}" stroke="{COR["suave"]}"/>')
        for k, r in enumerate(rs):
            x = ESQ + k * larg + larg * 0.2
            alto = abs(r) > RAMPA_MAX + 1e-6
            p.append(f'<rect x="{x:.1f}" y="{min(Y(r), y0):.1f}" width="{larg * 0.6:.1f}" height="{abs(Y(r) - y0):.1f}" '
                     f'fill="{COR["ac"] if alto else COR["agua"]}"/>')
            p.append(_txt(x + larg * 0.3, (Y(r) - 5) if r >= 0 else (Y(r) + 13), f"{num(r, 2)}%",
                          cor="ac" if alto else "traco", peso="bold" if alto else "normal", tam=10))
            p.append(_txt(x + larg * 0.3, y0 + 16 if so_positivas else y0 + alt + 22, f"rampa {k + 1}", cor="suave", tam=9))
    if ks:
        y = 352
        p.append(_txt(ESQ, y, f"Curvas verticais (K = L ÷ |i2 − i1|; mínimo {num(K_MIN, 0)}):", "start", peso="bold", tam=11))
        for k, (pi, kv) in enumerate(ks):
            baixo = kv < K_MIN - 1e-6
            p.append(_txt(ESQ + (k % 4) * 170, y + 20 + 18 * (k // 4), f"{pi or 'curva'}: K {num(kv, 3)}", "start",
                          cor="ac" if baixo else "traco", peso="bold" if baixo else "normal", mono=True, tam=10))
    return _svg(p, f"Rampas e curvas verticais de {d.get('via') or 'via'}")


def camadas(d):
    """Seções do pavimento lado a lado, em escala de espessura: camada, material, espessura e CBR."""
    secoes = [s for s in d.get("secoes") or [] if s.get("camadas")][:3]
    if not secoes:
        return ""
    tons = {"revestimento": "#3b3b3b", "base": "#a7a29a", "sub-base": "#cfc9bd", "reforço": "#e3dfd6"}
    total = max(sum(sei_calculos.espessura_cm(c.get("espessura_cm")) or 0 for c in s["camadas"]) for s in secoes) or 1
    esc = 250 / total
    larg = (W - ESQ - DIR) / len(secoes)
    p = [_txt(ESQ, 20, "Seção do pavimento (espessuras em escala)", "start", peso="bold", tam=12)]
    for k, s in enumerate(secoes):
        x, y = ESQ + k * larg, 80
        nome, linhas = str(s.get("nome") or ""), [""]
        for palavra in nome.split():                  # nome da seção em até 2 linhas da largura da coluna
            if len(linhas[-1]) + len(palavra) > larg / 6.2 and linhas[-1]:
                linhas.append("")
            linhas[-1] = (linhas[-1] + " " + palavra).strip()
        for n, lin in enumerate(linhas[:2]):
            p.append(_txt(x, 50 + 14 * n, lin + ("…" if n == 1 and len(linhas) > 2 else ""), "start", peso="bold", tam=10))
        for c in s["camadas"]:
            e = sei_calculos.espessura_cm(c.get("espessura_cm"))
            if e is None:
                estado = "ausente" if c.get("espessura_cm") in (None, "") else "inválida"
                p.append(_txt(x, y + 11, f"{c.get('camada') or 'Camada'}: espessura {estado}", "start", cor="ac", tam=10))
                y += 16
                continue
            nome = str(c.get("camada") or "").lower()
            p.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{larg * 0.38:.1f}" height="{max(e * esc, 3):.1f}" '
                     f'fill="{tons.get(nome, "#ddd")}" stroke="{COR["traco"]}"/>')
            cbr = (s.get("cbr") or {}).get(nome)
            p.append(_txt(x + larg * 0.41, y + max(e * esc, 3) / 2 + 4,
                          f"{c.get('camada')}: {num(e, 1)} cm" + (f" · CBR {num(cbr, 0)}%" if cbr is not None else ""),
                          "start", tam=10))
            y += max(e * esc, 3)
        p.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{larg * 0.38:.1f}" height="18" fill="{COR["solo"]}" stroke="{COR["suave"]}"/>')
        sl = (s.get("cbr") or {}).get("subleito")
        p.append(_txt(x + larg * 0.41, y + 13, "subleito" + (f" · CBR {num(sl, 0)}%" if sl is not None else ""), "start",
                      cor="suave", tam=10))
    return _svg(p, "Seção do pavimento")


def _norm(s):
    import unicodedata
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def _chave_via(nome):
    return _norm(re.sub(r"^\s*(rua|avenida|av\.?|alameda|travessa|estrada)\s+", "", str(nome or ""), flags=re.I))


def _cita(texto_norm, chave):
    return chave and re.search(r"(?<![A-Z0-9])" + re.escape(chave).replace(r"\ ", r"\s*") + r"(?![0-9])", texto_norm)


RE_TERRA = re.compile(r"corte|aterro|subleito|greide|nota de servi", re.I)
RE_GEOM = re.compile(r"rampa|curva[s]? vertica|\bK\b|\bPIV\b", re.I)
RE_PAV = re.compile(r"camada|revestimento|CBUQ|sub-?base|\bbase\b|se[çc][ãa]o[- ]tipo|espessura", re.I)


def desenho_automatico(texto, entrada):
    """Desenho de apoio de uma justificativa, a partir dos dados de cálculo do processo (calculos_entrada.json), sem
    depender do modelo: rede (PV) → perfil da rede; via citada com corte/aterro/greide → perfil de terraplenagem; via
    com rampa/curva vertical → rampas e K; camadas/revestimento/base → seção do pavimento. None se nada servir."""
    entrada = sei_calculos.nas_unidades(entrada or {})
    rede = entrada.get("rede") if isinstance(entrada.get("rede"), list) else (entrada.get("rede") or {}).get("trechos")
    d = desenho_da_rede(texto, rede) if rede else None
    if d:
        return d
    tn = _norm(texto)
    vias = [v for v in (entrada.get("terraplenagem") or {}).get("vias") or [] if isinstance(v, dict)]
    citadas = sorted((m.start(), -len(_chave_via(v.get("via"))), i) for i, v in enumerate(vias)
                     for m in [_cita(tn, _chave_via(v.get("via")))] if m)
    if citadas and (RE_TERRA.search(texto) or RE_GEOM.search(texto)):
        v = vias[citadas[0][2]]
        if RE_TERRA.search(texto) and len(v.get("estacas") or []) >= 2:
            return {"tipo": "greide", "via": v.get("via"), "estacas": v["estacas"], "espessura_cm": v.get("espessura_pavimento_cm"),
                    "legenda": f"{v.get('via')}: cotas da nota de serviço" + (f" ({v.get('fonte')})." if v.get("fonte") else ".")}
        curvas = []
        for c in v.get("curvas_verticais") or []:
            L, i1, i2 = _f(c.get("L_m")), _f(c.get("i1_pct")), _f(c.get("i2_pct"))
            k = _f(c.get("K_declarado")) or (L / abs(i2 - i1) if None not in (L, i1, i2) and i2 != i1 else None)
            if k is not None:
                curvas.append({"pi": c.get("pi"), "K": k})
        if RE_GEOM.search(texto) and (v.get("rampas_pct") or curvas):
            return {"tipo": "rampas", "via": v.get("via"), "rampas": v.get("rampas_pct") or [], "curvas": curvas,
                    "legenda": f"{v.get('via')}: rampas e K do projeto" + (f" ({v.get('fonte')})." if v.get("fonte") else ".")}
    pav = [s for s in entrada.get("pavimento") or [] if isinstance(s, dict) and s.get("camadas")]
    if pav and RE_PAV.search(texto):
        secoes = [{"nome": s.get("via"), "camadas": s["camadas"],
                   "cbr": {"base": _f(s.get("cbr_base")), "sub-base": _f(s.get("cbr_sub_base")), "subleito": _f(s.get("cbr_subleito"))}}
                  for s in pav]
        secoes = [{**s, "cbr": {k: v for k, v in s["cbr"].items() if v is not None}} for s in secoes]
        return {"tipo": "camadas", "secoes": secoes, "legenda": "Seções do pavimento conforme o memorial de dimensionamento."}
    return None


def figura(d):
    """<figure> com o desenho e a legenda, para o relatório de justificativas; "" se não houver o que desenhar."""
    if not isinstance(d, dict):
        return ""
    if d.get("tipo") in ("greide", "rampas", "camadas"):
        svg = {"greide": greide, "rampas": rampas, "camadas": camadas}[d["tipo"]](d)
        legenda = html.escape(str(d.get("legenda") or "").strip(), quote=False)
        extra = {"greide": " Perfil esquemático, com escala vertical ampliada.",
                 "rampas": " Rampas na ordem do perfil; em destaque o que passa do limite das Diretrizes de Pavimentação (2010), item 2.4.3.",
                 "camadas": ""}[d["tipo"]]
        return f'<figure class="desenho">{svg}<figcaption>{legenda}{extra}</figcaption></figure>' if svg else ""
    if d.get("tipo", "perfil") != "perfil":
        return ""
    svg, ampliacao, achados = perfil(d)
    if not svg:
        return ""
    legenda = html.escape(str(d.get("legenda") or "").strip(), quote=False)
    texto = (f"{legenda + ' ' if legenda else ''}Perfil esquemático a partir das cotas da planilha; escala vertical "
             f"ampliada cerca de {max(1, round(ampliacao))} vezes e poços mais largos que o real.")
    for a in achados[:1]:                               # um detalhe por figura: o primeiro poço com a saída acima
        svg += detalhe(a)
        parada = f" (cerca de {num((a['sai'] - a['chega']) / a['decl'], 1)} m de tubo)" if a["decl"] > 0 else ""
        texto += (f" Detalhe do fundo do {html.escape(a['pv'])}, sem escala: a água só sai quando passa da cota da "
                  f"saída; abaixo dela fica parada no fim do trecho que chega{parada}.")
    return f'<figure class="desenho">{svg}<figcaption>{texto}</figcaption></figure>'


if __name__ == "__main__":
    if "--teste" in sys.argv:
        exemplo = {"tipo": "perfil", "legenda": "No PV6 a saída fica 0,10 m acima da chegada do trecho 3→6.", "trechos": [
            {"de": "PV3", "para": "PV6", "extensao": 20.0, "dn": 0.60, "greide_mont": 818.053, "greide_jus": 817.350,
             "fundo_mont": 816.153, "fundo_jus": 815.450},
            {"de": "PV6", "para": "PV7", "extensao": 26.64, "dn": 0.60, "greide_mont": 817.350, "greide_jus": 818.153,
             "fundo_mont": 815.550, "fundo_jus": 815.403}]}
        f = figura(exemplo)
        assert "saída 0,10 m acima da chegada" in f and "815,450" in f and figura({"trechos": [{"de": "A"}]}) == ""
        open("/tmp/sei_desenho_teste.html", "w", encoding="utf-8").write(f)
        print("ok: /tmp/sei_desenho_teste.html")
    else:
        print(__doc__)
