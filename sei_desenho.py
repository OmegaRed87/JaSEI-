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
import sys

W, H = 760, 450
ESQ, DIR, TOPO, BASE_Y = 70, 60, 86, 330        # margens do desenho; BASE_Y = linha de baixo do terreno
POCO = 8                                          # meia largura do poço, em px (esquemático)
PERTO = 105                                       # poços mais próximos que isto (px) têm os rótulos em linhas alternadas
COR = {"traco": "#1d2328", "suave": "#5a6575", "solo": "#e6e9ed", "vao": "#ffffff", "agua": "#8fbde9", "ac": "#b93a0b"}
DEGRAU_MAX = 2.0                                  # Diretrizes de Microdrenagem, item 4.5.2: altura máxima do degrau
RECOBRIMENTO = 1.0                                # Diretrizes, item 4.9, V (medido sobre o pavimento)
PAREDE = 0.10                                     # parede do tubo estimada em 10% do diâmetro, como no sei_calculos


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
        try:
            r = {k: float(str(t[k]).replace(",", ".")) for k in ("extensao", "dn", "greide_mont", "greide_jus",
                                                                  "fundo_mont", "fundo_jus")}
        except (KeyError, TypeError, ValueError):
            return []
        if r["extensao"] <= 0 or r["dn"] <= 0:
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
        rec = min(greides[k] - f - dn * (1 + PAREDE) for f, dn in pontas)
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


def figura(d):
    """<figure> com o desenho e a legenda, para o relatório de justificativas; "" se não houver o que desenhar."""
    if not isinstance(d, dict) or d.get("tipo", "perfil") != "perfil":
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
