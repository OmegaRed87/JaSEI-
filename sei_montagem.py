"""Montagem do orçamento na planilha-modelo da GERCON a partir do levantamento (sei_levantamento).

A planilha-modelo é uma "máquina": as abas de itens puxam a quantidade das abas de levantamento por fórmula.
O robô só preenche as células de entrada (sem fórmula) da 'L. GAP ', insere/apaga linhas sem quebrar as
fórmulas, e acrescenta as abas ORIGEM e DIVERGÊNCIAS. Onde há fórmula no modelo, não escreve."""
import re
from pathlib import Path

import openpyxl
import openpyxl.drawing.image
import openpyxl.reader.drawings
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.cell.cell import MergedCell
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator

from sei_levantamento import achar_colunas, diverge, norm_rotulo
from sei_levantamento import revisao_do_desenho as L_revisao_do_desenho

ENTRADAS_GAP = {"trecho": ("trecho",), "comp": ("comp.",), "secao": ("secao",), "tipo": ("tipo (simples",),
                "classe": ("classificacao tubo",), "prof_mont": ("prof. pv mont",), "prof_jus": ("prof. pv jus",),
                "largura": ("largura fundo vala",), "dext": ("diam. externo",)}
N_TUBOS = {"simples": 1, "dupla": 2, "tripla": 3}
TITULOS_EXTRAS = ("ORIGEM", "DIVERGÊNCIAS", "AVISOS")       # abas do robô: não vão para o PDF


class _ImagemBruta(openpyxl.drawing.image.Image):
    """Logotipo EMF/WMF do modelo: o openpyxl o descartaria ao abrir; aqui ele volta ao arquivo byte a byte."""

    def __init__(self, img):
        super().__init__(img)
        self._bruto = img.getvalue() if hasattr(img, "getvalue") else None
        if self.format == "wmf" and self._bruto:
            if self._bruto[40:44] == b" EMF":   # o Pillow chama EMF de "WMF"; WMF de verdade continua descartado
                self.format = "emf"

    def _data(self):
        return self._bruto if self.format == "emf" else super()._data()


openpyxl.reader.drawings.Image = _ImagemBruta


def aba(wb, nome):
    alvo = norm_rotulo(nome)
    return next((ws for ws in wb.worksheets if norm_rotulo(ws.title) == alvo), None)


def formula(v):
    return isinstance(v, str) and v.startswith("=")


# ---------------------------------------------------------------- deslocar referências ao inserir/apagar linhas
RE_CEL = re.compile(r"^(\$?[A-Z]{0,3})(\$?)(\d+)$")       # célula ou linha inteira; nome definido não casa


def _nova_linha(r, fim, delta, papel):
    """papel: "ini", "fim" ou "cel". Inserir delta>0 linhas depois de fim; apagar -delta linhas que terminam em fim.
    Célula apagada devolve None (vira #REF!, como no Excel)."""
    if delta > 0:
        return r + delta if r > fim or (papel == "fim" and r == fim) else r
    k = -delta
    z0 = fim - k + 1
    if r > fim:
        return r - k
    if r >= z0:
        return {"fim": z0 - 1, "ini": z0}.get(papel)
    return r


def _desloca_ref(ref, fim, delta):
    partes = ref.split(":")
    papeis = ("ini", "fim") if len(partes) == 2 else ("cel",)
    novas = []
    for p, papel in zip(partes, papeis):
        m = RE_CEL.match(p)
        if not m:
            if papel == "cel":
                return ref                                # nome definido, coluna inteira etc.
            novas.append((p, None))
            continue
        novas.append((m, _nova_linha(int(m[3]), fim, delta, papel)))
    if any(isinstance(m, re.Match) and r is None for m, r in novas):
        return "#REF!"
    if len(novas) == 2 and all(isinstance(m, re.Match) for m, _ in novas) and novas[0][1] > novas[1][1]:
        return "#REF!"                                    # intervalo todo dentro das linhas apagadas
    return ":".join(m if isinstance(m, str) else f"{m[1]}{m[2]}{r}" for m, r in novas)


def _desloca_formula(f, aba_alvo, aba_da_celula, fim, delta):
    tok = Tokenizer(f)
    mudou = False
    for t in tok.items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        v = t.value
        if "!" in v:
            pref, ref = v.rsplit("!", 1)
            if pref.startswith("[") or re.match(r"^'?\[", pref):
                continue                                  # vínculo externo (outra pasta de trabalho)
            folha = pref.strip("'").replace("''", "'")
        else:
            pref, ref, folha = None, v, aba_da_celula
        if folha != aba_alvo:
            continue
        novo = _desloca_ref(ref, fim, delta)
        if novo != ref:
            t.value = novo if novo == "#REF!" else f"{pref}!{novo}" if pref is not None else novo
            mudou = True
    return ("=" + "".join(t.value for t in tok.items)) if mudou else f


def ajustar_linhas(wb, ws, fim, delta, modelo=None, escritas=None):
    """Insere (delta>0) linhas depois de fim, copiando fórmulas e estilo da linha modelo (padrão: fim), ou apaga as
    -delta últimas linhas até fim. Corrige as referências de todas as abas à aba ws e as células já anotadas em
    escritas (aba ORIGEM). Devolve a nova última linha."""
    modelo = modelo or fim
    if not delta:
        return fim
    for e in list(escritas or ()):                      # o que já foi escrito abaixo de fim desce/sobe junto
        m = RE_CEL.match(e["celula"]) if e["aba"] == ws.title else None
        if m:
            r = _nova_linha(int(m[3]), fim, delta, "cel")
            if r is None:
                escritas.remove(e)
            else:
                e["celula"] = f"{m[1]}{r}"
    if delta > 0:
        ws.insert_rows(fim + 1, delta)
    else:
        ws.delete_rows(fim + delta + 1, -delta)
    for mr in list(ws.merged_cells.ranges):
        if mr.min_row > fim:
            mr.shift(0, delta)
    if ws.print_area:                                   # Anexo VIII em PDF: a área de impressão acompanha as linhas
        areas = [_desloca_ref(a.rsplit("!", 1)[-1], fim, delta) for a in str(ws.print_area).split(",")]
        ws.print_area = ",".join(a for a in areas if a != "#REF!")
    for nome in list(wb.defined_names.values()) + [d for w in wb.worksheets for d in w.defined_names.values()]:
        if nome.attr_text and "!" in nome.attr_text:    # nomes definidos que apontam para a aba
            nome.attr_text = _desloca_formula("=" + nome.attr_text, ws.title, None, fim, delta)[1:]
    dims = {k: (d.height, d.hidden) for k, d in ws.row_dimensions.items()}      # altura/oculta das linhas
    for k in [k for k in dims if k > fim + min(delta, 0)]:
        ws.row_dimensions[k].height, ws.row_dimensions[k].hidden = None, False
    for k, (h, ocul) in dims.items():
        if k > fim:
            ws.row_dimensions[k + delta].height, ws.row_dimensions[k + delta].hidden = h, ocul
    if delta > 0 and modelo in dims:
        for k in range(fim + 1, fim + delta + 1):
            ws.row_dimensions[k].height, ws.row_dimensions[k].hidden = dims[modelo]
    # 2026-11-09.5: o modelo R07 usa formatação condicional e quebras de página; validações de dados ele não tem (0 em
    # todas as abas), por isso data_validations não são deslocadas
    cfs = [(cf.sqref, cf.rules) for cf in ws.conditional_formatting]
    ws.conditional_formatting = ConditionalFormattingList()
    for sqref, regras in cfs:                           # intervalo que atravessa fim cresce/encolhe; apagado some
        novos = [n for n in (_desloca_ref(str(r), fim, delta) for r in sqref.ranges) if n != "#REF!"]
        for regra in regras if novos else ():
            regra.formula = [_desloca_formula("=" + f, ws.title, ws.title, fim, delta)[1:] for f in regra.formula]
            ws.conditional_formatting.add(" ".join(novos), regra)
    for b in list(ws.row_breaks.brk):
        b.id = _nova_linha(b.id, fim, delta, "cel")
        if b.id is None:
            ws.row_breaks.brk.remove(b)
    for w in wb.worksheets:
        for row in w.iter_rows():
            for c in row:
                if formula(c.value) and not (w is ws and delta > 0 and fim < c.row <= fim + delta):
                    c.value = _desloca_formula(c.value, ws.title, w.title, fim, delta)
    if delta > 0:
        for k in range(fim + 1, fim + delta + 1):
            for c in ws[modelo]:
                n = ws.cell(k, c.column)
                n.value = Translator(c.value, origin=c.coordinate).translate_formula(n.coordinate) \
                    if formula(c.value) else c.value
                if c.has_style:
                    n._style = c._style
    return fim + delta


# ---------------------------------------------------------------- blocos de rede na 'L. GAP '
def blocos_gap(ws, linha_cab):
    """[{"titulo", "linhas": [r...]}]: linhas de trecho (coluna A = PV/BL/CX) por título "REDE nn", até TOTAIS."""
    blocos, atual = [], None
    for r in range(linha_cab + 1, ws.max_row + 1):
        a = norm_rotulo(ws.cell(r, 1).value)
        if a.startswith("totais"):
            break
        if a.startswith("rede"):
            atual = {"titulo": str(ws.cell(r, 1).value).strip(), "linhas": [], "outras": []}
            blocos.append(atual)
        elif a in ("pv", "bl", "cx"):
            if atual is None:
                atual = {"titulo": "(sem título)", "linhas": [], "outras": []}
                blocos.append(atual)
            atual["linhas"].append(r)
        elif a and atual is not None and ws.cell(r, 6).value not in (None, ""):
            atual["outras"].append(r)                   # ex.: RAMAL C/ CORTE — não vem do quadro de trechos
    return [b for b in blocos if b["linhas"]]


def _par(a, b, d, e):
    return f"{norm_rotulo(f'{a or ''} {b or ''}')}|{norm_rotulo(f'{d or ''} {e or ''}')}"


def _grupos(trechos):
    g = {}
    for t in trechos:
        arq = t.get("origem", "").split(",")[0]
        g.setdefault((t.get("rede", ""), arq), []).append(t)
    return list(g.values())


def _casar_blocos(grupos, blocos, ws, c_comp):
    """Rede do projeto → bloco do modelo pelo conteúdo (comprimentos iguais); sem semelhança, pela ordem."""
    comps = [{ws.cell(r, c_comp).value for r in b["linhas"] if isinstance(ws.cell(r, c_comp).value, (int, float))
              and ws.cell(r, c_comp).value} for b in blocos]
    pvs = [{_par(*(ws.cell(r, c).value for c in (1, 2, 4, 5))) for r in b["linhas"]} for b in blocos]

    def nota(g, j):                                     # mesmo comprimento ou mesmo par de PV (de–para)
        return sum(any(not diverge(t["comp"], c) for c in comps[j]) or
                   _par(*_divide(t["de"]), *_divide(t["para"])) in pvs[j] for t in g)
    pares = sorted(((nota(g, j), i, j) for i, g in enumerate(grupos) for j in range(len(blocos))), reverse=True)
    usado_g, usado_b, casa = set(), set(), {}
    for score, i, j in pares:
        if score and i not in usado_g and j not in usado_b:
            casa[i] = j
            usado_g.add(i)
            usado_b.add(j)
    livres = [j for j in range(len(blocos)) if j not in usado_b]
    for i in range(len(grupos)):
        if i not in casa and livres:
            casa[i] = livres.pop(0)
    return casa


def _divide(pv):
    s = str(pv or "").strip()
    return (s.rsplit(" ", 1) + [""])[:2] if " " in s else [s, ""]


def _classe(t):
    m = norm_rotulo(t.get("material"))
    return "POLIETILENO" if "pead" in m or "poliet" in m else (t.get("classe") or None)


def _escrever(ws, r, col, valor, origem, res, nome_col):
    c = ws.cell(r, col)
    if isinstance(c, MergedCell):
        res["alertas"].append(f"{ws.title.strip()}!{c.coordinate}: célula mesclada em \"{nome_col}\"; "
                              f"valor do projeto ({valor}) não escrito")
        return
    if formula(c.value) and not _ARITMETICA.match(c.value):   # soma digitada (=18.57+3.51+…) é valor, não fórmula
        res["alertas"].append(f"{ws.title.strip()}!{c.coordinate}: o modelo tem fórmula em \"{nome_col}\"; "
                              f"valor do projeto ({valor}) não escrito")
        return
    c.value = valor
    res["escritas"].append({"aba": ws.title, "celula": c.coordinate, "valor": valor, "origem": origem})


CAMPOS_TRECHO = ("comp", "secao", "tipo", "prof_mont", "prof_jus")


def _mantido(ws, r, col, motivo, res):
    c = ws.cell(r, col)
    if c.value not in (None, ""):                       # inclui a soma digitada "=18.57+3.51+…" dos ramais
        res["escritas"].append({"aba": ws.title, "celula": c.coordinate, "valor": c.value, "origem": motivo})


ESCOLHA = "escolha do orçamentista (planilha-modelo da mesma obra; o projeto não traz este dado)"


def _largura_info(info):
    """Largura de vala dada no bot: "largura vala: 1,20" (m) → 1.2; "vala: 1,5 x Dext" → ("dext", 1.5)."""
    info = info or {}
    if isinstance(info.get("largura_vala"), (int, float)):
        return info["largura_vala"]
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*[x*×]\s*d\s*ext", norm_rotulo(info.get("vala")))
    return ("dext", float(m[1].replace(",", "."))) if m else None


def _preencher_gap(wb, lev, res, anterior=None, mesma=False, info=None):
    ws = aba(wb, "L. GAP")
    trechos = (lev.get("gap") or {}).get("trechos") or []
    if not ws or not trechos:
        if trechos:
            res["nao_coube"].append("Quadro da GAP sem aba 'L. GAP' na planilha-modelo")
        return
    linha, cols = achar_colunas(ws, ENTRADAS_GAP)
    blocos = blocos_gap(ws, linha)
    grupos = _grupos(trechos)
    casa = _casar_blocos(grupos, blocos, ws, cols["comp"])
    for i, g in enumerate(grupos):
        if i not in casa:
            res["nao_coube"].append(f"Rede {g[0].get('rede')} ({g[0]['origem'].split(',')[0]}, {len(g)} trechos): "
                                    "sem bloco livre na 'L. GAP' do modelo — lançar à mão")
    sem_rede = [j for j in range(len(blocos)) if j not in casa.values()]
    tarefas = [(blocos[j]["linhas"][0], "rede", grupos[i], blocos[j]) for i, j in casa.items()]
    tarefas += [(blocos[j]["linhas"][0], "zerar", None, blocos[j]) for j in sem_rede]
    premissa, medidas = set(), []
    larg_info = _largura_info(info)
    for inicio, acao, g, b in sorted(tarefas, key=lambda x: -x[0]):     # de baixo para cima: linhas não se movem
        if acao == "zerar":
            for r in b["linhas"] + b.get("outras", []):
                _escrever(ws, r, cols["comp"], 0, "bloco do modelo sem rede no projeto", res, "comp")
            res["alertas"].append(f"Bloco \"{b['titulo']}\" da planilha-modelo sem rede correspondente no projeto: "
                                  "comprimentos zerados")
            continue
        fim0, delta = b["linhas"][-1], len(g) - len(b["linhas"])
        ant_tot = sum(v for r in b["linhas"] for v in [ws.cell(r, cols["comp"]).value] if isinstance(v, (int, float)))
        proj_tot = round(sum(t.get("comp") or 0 for t in g), 2)
        if mesma and ant_tot and diverge(ant_tot, proj_tot):
            res["escolhas"].append({"item": f"{b['titulo']}: comprimento total ({len(b['linhas'])} trechos no modelo, "
                                            f"{len(g)} no projeto)", "modelo": round(ant_tot, 2), "projeto": proj_tot,
                                    "onde": g[0]["origem"].split(",")[0]})
        ajustar_linhas(wb, ws, fim0, delta, modelo=inicio, escritas=res["escritas"])
        for r0 in b.get("outras", []):
            r = r0 + delta if r0 > fim0 else r0
            if mesma:                                   # ramais medidos pelo orçamentista: o projeto não tem quadro
                _mantido(ws, r, cols["comp"], ESCOLHA, res)
                continue
            _escrever(ws, r, cols["comp"], 0, "linha da planilha-modelo sem origem no projeto", res, "comp")
            res["alertas"].append(f"Linha \"{str(ws.cell(r, 1).value).strip()}\" do bloco \"{b['titulo']}\" da "
                                  "planilha-modelo não vem do quadro do projetista: comprimento zerado (lançar à mão)")
        for k, t in enumerate(g):
            r = inicio + k
            o = t["origem"]
            de, para = _divide(t["de"]), _divide(t["para"])
            ant = (anterior or {}).get((t.get("rede", ""), t.get("de"), t.get("para")))
            mesmo_pv = _par(*(ws.cell(r, c).value for c in (1, 2, 4, 5))) == _par(*de, *para)
            mesmo = ant and all(ant.get(c) == t.get(c) for c in CAMPOS_TRECHO) and mesmo_pv
            c0 = cols["trecho"]
            for dc, v in ((0, de[0]), (1, de[1]), (2, "-"), (3, para[0]), (4, para[1] or None)):
                _escrever(ws, r, c0 + dc, v, o, res, "trecho")
            larg = t.get("largura")
            if larg is None and isinstance(larg_info, (int, float)):
                larg = larg_info
            elif larg is None and larg_info and "dext" in cols:     # 1,5 × Dext (× nº de tubos), como as notas da L. GAP
                larg = f"=ROUND({larg_info[1]}*{ws.cell(r, cols['dext']).column_letter}{r}" \
                       f"*{N_TUBOS.get(t.get('tipo'), 1)},2)"
            for chave, v in (("comp", t.get("comp")), ("secao", t.get("secao")), ("tipo", t.get("tipo")),
                             ("classe", _classe(t)), ("prof_mont", t.get("prof_mont")),
                             ("prof_jus", t.get("prof_jus")),
                             ("largura", larg if larg is None or t.get("largura") is not None else (larg, ORIGEM_BOT))):
                if isinstance(v, tuple):
                    v, o = v[0], f"{v[1]} (largura de vala)"
                else:
                    o = t["origem"]
                if chave not in cols:
                    continue
                if v is None:
                    if not formula(ws.cell(r, cols[chave]).value):
                        premissa.add(chave)
                    continue
                atual = ws.cell(r, cols[chave]).value
                if mesmo and atual not in (None, "") and not formula(atual) and atual != v:
                    res["alertas"].append(f"{ws.title.strip()}!{ws.cell(r, cols[chave]).coordinate}: mantida a edição "
                                          f"do orçamentista ({atual}; o projeto diz {v}, sem mudança nesta revisão)")
                    continue
                if mesma and mesmo_pv and chave == "comp" and isinstance(atual, (int, float)) and atual and diverge(atual, v):
                    res["escolhas"].append({"item": f"{b['titulo']} {t.get('de')}–{t.get('para')}: comprimento",
                                            "modelo": atual, "projeto": v, "onde": o})
                _escrever(ws, r, cols[chave], v, o, res, chave)
            if "largura" in cols:
                medidas.append((t, _largura_numero(ws.cell(r, cols["largura"]).value, t)))
    _premissa_x_projetista(ws, cols, medidas, lev, res)
    for chave in sorted(premissa):
        res["alertas"].append(f"L. GAP, coluna \"{chave}\": o projeto não informa; ficou o valor da planilha-modelo "
                              "(premissa do modelo — conferir)")


def _br(v, casas=2):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _largura_numero(v, t):
    """Largura de fundo de vala em metros: número, ou fórmula "k × Dext" (=1.5*J35, =ROUND(1.5*J7*3,2), ou o IF
    simples/tripla do modelo) avaliada com Dext = 1,2 × Ø, como a coluna J da L. GAP. Outra fórmula: None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r"(\d+(?:\.\d+)?)\*\$?J\$?\d+", str(v or "")) if formula(v) else None
    if not m or not t.get("secao"):
        return None
    return float(m[1]) * 1.2 * t["secao"] * N_TUBOS.get(t.get("tipo"), 1)


def _div_res(item, planilha, projetista, onde, tipo):
    dif = None if planilha is None or projetista is None else round(planilha - projetista, 2)
    pct = None if dif is None or not projetista else round(dif / projetista * 100, 1)
    return {"item": item, "robo": planilha, "projetista": projetista, "dif": dif, "dif_pct": pct, "onde": onde,
            "tipo": tipo}


def _premissa_x_projetista(ws, cols, medidas, lev, res):
    """Volumes de vala da planilha-modelo (largura de fundo da L. GAP, premissa do modelo) × os do projetista (colunas
    VOLUME DE ESCAVAÇÃO, VOLUME DE REATERRO e ESCORAMENTO do quadro; nota de recomposição de valas). Não troca a
    premissa: lança na DIVERGÊNCIAS e avisa o impacto (a decisão é do orçamentista)."""
    import math
    c_esc = next((c.column for row in ws.iter_rows(max_row=10) for c in row
                  if norm_rotulo(c.value).startswith("escoramento")), None)
    lim = next((float(m[1]) for r in range(1, ws.max_row + 1) for f in [ws.cell(r, c_esc).value if c_esc else None]
                if formula(f) for m in [re.search(r">=?\s*(\d+(?:\.\d+)?)", f)] if m), None)
    ok = [(t, L, ((t.get("prof_mont") or 0) + (t.get("prof_jus") or 0)) / 2, t.get("comp") or 0)
          for t, L in medidas if L is not None]
    res["_vala"] = {"larg": sorted({round(L, 2) for _, L, _, _ in ok}), "lim": lim}
    tubo = lambda t: math.pi * (1.2 * (t.get("secao") or 0) / 2) ** 2 * N_TUBOS.get(t.get("tipo"), 1)
    contas = [("Volume de escavação de vala (m³)", "vol_esc", lambda t, L, H, F: H * L * F),
              ("Volume de reaterro de vala (m³; escavação − tubo)", "vol_reat",
               lambda t, L, H, F: (H * L - tubo(t)) * F),
              ("Escoramento de vala (m²)", "escoramento",
               lambda t, L, H, F: 2 * F * H if lim is not None and H >= lim else 0)]
    linhas = []
    for nome, k, conta in contas:
        sel = [x for x in ok if x[0].get(k) is not None]
        if not sel:
            continue
        a, b = round(sum(conta(*x) for x in sel), 2), round(sum(x[0][k] for x in sel), 2)
        linhas.append((nome, a, b, f"L. GAP (largura de fundo de vala) × quadro do projetista, coluna "
                                   f"{ {'vol_esc': 'VOLUME DE ESCAVAÇÃO', 'vol_reat': 'VOLUME DE REATERRO'}.get(k, 'ESCORAMENTO')} "
                                   f"({len(sel)} trechos)"))
    notas = list({t["origem"].split(", ", 1)[-1]: t for t in (lev.get("pav") or {}).get("trechos") or []
                  if t.get("recomposicao")}.values())
    if notas and ok:
        linhas.append(("Área de recomposição de vala (m²; largura × comprimento)",
                       round(sum(L * F for _, L, _, F in ok), 2), round(sum(t.get("area") or 0 for t in notas), 2),
                       f"L. GAP (largura × comprimento) × nota de recomposição do projetista ({len(notas)} linhas, "
                       f"{notas[0]['origem'].split(',')[0]})"))
    difs = []
    for nome, a, b, onde in linhas:
        if diverge(a, b):
            res["divergencias"].append(_div_res(f"premissa × projetista: {nome}", a, b, onde, "premissa × projetista"))
            difs.append(f"{nome.split(' (')[0].lower()} {_br(a)} × {_br(b)} ({(a - b) / b * 100:+.0f} %)" if b else
                        f"{nome.split(' (')[0].lower()} {_br(a)} × {_br(b)}")
    if difs:
        larg = ", ".join(_br(x) for x in res["_vala"]["larg"]) or "?"
        res["alertas"].append(f"Premissa × projetista na L. GAP: com a largura de fundo de vala da planilha ({larg} m) "
                              f"a planilha dá {'; '.join(difs)} em relação ao projetista, que usa 1,5 × diâmetro "
                              "externo (as notas da própria L. GAP dizem o mesmo). Isso muda escavação, reaterro, "
                              "bota-fora, escoramento e recomposição. A premissa não foi trocada: para usar a do "
                              "projetista, informe \"vala: 1,5 x Dext\" (ou \"largura vala: <m>\") no formulário "
                              "✏️ e gere de novo.")


def _conta(v):
    """Valor de número digitado ou de soma digitada (=37+6); outra coisa: None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if formula(v) and _ARITMETICA.match(v) and "," not in v:
        try:
            return eval(v[1:], {"__builtins__": {}})   # noqa: S307 — só dígitos e + - * / ( ) . (regex acima)
        except (SyntaxError, ZeroDivisionError):
            return None
    return None


def _bocas_de_lobo(wb, lev, res):
    """Bocas de lobo do RESUMO (premissa do modelo) × soma da coluna B.L do quadro do projetista."""
    bl = [t.get("bl") for t in (lev.get("gap") or {}).get("trechos") or [] if t.get("bl") is not None]
    cel = _quadro_resumo(aba(wb, "RESUMO"), "boca de lobo", {t: t for t in ("simples", "dupla", "tripla")})
    vals = [_conta(c.value) for c in cel.values() if _conta(c.value) is not None]
    if not bl or not vals:
        return
    a, b = sum(vals), sum(bl)
    if diverge(a, b, contagem=True):
        onde = "RESUMO " + "/".join(c.coordinate for c in cel.values()) + " × quadro do projetista, coluna B.L " \
               f"({len(bl)} trechos)"
        res["divergencias"].append(_div_res("premissa × projetista: bocas de lobo (un)", a, b, onde,
                                            "premissa × projetista"))
        res["alertas"].append(f"Bocas de lobo: o RESUMO da planilha-modelo tem {_br(a, 0)} (simples, dupla e tripla); "
                              f"a coluna B.L do quadro do projetista soma {_br(b, 0)}. O valor não foi trocado: informe "
                              "\"bl simples/bl dupla/bl tripla\" no formulário ✏️ se for o caso.")


# ---------------------------------------------------------------- 'L. PAV ' e 'L. REC.'
def _linhas_dados(ws, linha, col):
    out = []
    for r in range(linha + 1, ws.max_row + 1):
        a = norm_rotulo(ws.cell(r, 1).value)
        if a.startswith("totais"):
            break
        if a or isinstance(ws.cell(r, col).value, (int, float)):
            out.append(r)
    return out


def _lado(nome):
    m = re.search(r"\b(ld|le)\b", re.sub(r"[^\w]", " ", norm_rotulo(nome)))
    return m[1] if m else None


def _preencher_pav(wb, lev, res, mesma):
    ws = aba(wb, "L. PAV")
    pav = lev.get("pav") or {}
    eixos = pav.get("eixos") or []
    if not ws:
        if eixos:
            res["nao_coube"].append("Eixos de pavimentação no projeto sem aba 'L. PAV' na planilha-modelo")
        return
    linha, cols = achar_colunas(ws, {"local": ("rua",), "est": ("estaqueamento",), "trafego": ("trafego",)})
    if not linha or "est" not in cols:
        res["alertas"].append("L. PAV: cabeçalho (RUA/ESTAQUEAMENTO) não achado na planilha-modelo — não preenchida")
        return
    linhas = _linhas_dados(ws, linha, cols["est"] + 2)
    nomes = {r: ws.cell(r, cols.get("local", 1)).value for r in linhas}
    casa = {}
    for x in eixos:                                     # pelo lado (LD/LE); sem lado, pela ordem
        r = next((r for r in linhas if r not in casa.values() and _lado(nomes[r]) and _lado(nomes[r]) == _lado(x["nome"])),
                 None)
        if r:
            casa[x["nome"]] = r
    if not casa and len(eixos) == len(linhas):
        casa = {x["nome"]: r for x, r in zip(eixos, linhas)}
    for x in eixos:
        r = casa.get(x["nome"])
        if not r:
            res["nao_coube"].append(f"Eixo \"{x['nome']}\" ({x['final'] - x['inicio']:.2f} m, {x['origem']}): "
                                    "sem linha correspondente na 'L. PAV' — lançar à mão")
            continue
        c, fim = cols["est"], round(x["final"], 2)
        for dc, v in ((0, int(x["inicio"] // 20)), (2, int(fim // 20)), (4, round(fim - 20 * int(fim // 20), 2))):
            _escrever(ws, r, c + dc, v, x["origem"], res, "estaca")
        if x["inicio"] % 20:
            res["alertas"].append(f"L. PAV linha {r}: o eixo começa fora de estaca inteira ({x['inicio']:.2f} m) — "
                                  "conferir a fórmula do comprimento")
        if pav.get("trafego") and "trafego" in cols:
            _escrever(ws, r, cols["trafego"], pav["trafego"], f"{x['origem'].split(',')[0]}, nota TRÁFEGO", res,
                      "tráfego")
    for r in linhas:
        if r in casa.values():
            continue
        for dc in (0, 2, 4):
            if mesma:
                _mantido(ws, r, cols["est"] + dc, ESCOLHA, res)
            else:
                _escrever(ws, r, cols["est"] + dc, 0, "linha da planilha-modelo sem eixo no projeto", res, "estaca")
        if not mesma:
            res["alertas"].append(f"L. PAV linha {r} (\"{nomes[r]}\"): sem eixo no projeto — estacas zeradas "
                                  "(lançar à mão)")
    for row in ws.iter_rows(min_row=linha + 1):           # quantitativo do projetista digitado pelo orçamentista
        if not any(norm_rotulo(c.value).startswith("quant. conforme projeto") for c in row):
            continue
        for c in row:
            if isinstance(c.value, (int, float)):
                if mesma:
                    _mantido(ws, c.row, c.column, ESCOLHA, res)
                else:
                    c.value = None
                    res["escritas"].append({"aba": ws.title, "celula": c.coordinate, "valor": None,
                                            "origem": "quantitativo de outra obra apagado"})
        if not mesma:
            res["alertas"].append(f"L. PAV linha {row[0].row}: \"QUANT. CONFORME PROJETO\" era de outra obra — "
                                  "apagado (lançar o quantitativo do projetista)")


def _preencher_rec(wb, res, mesma):
    """'L. REC.': segmentos e soluções de restauração. O projeto não traz quadro (na João Leite as soluções só
    aparecem como notas nas pranchas): mesma obra → fica o do orçamentista; outra obra → comprimentos zerados."""
    ws = aba(wb, "L. REC.")
    if not ws:
        return
    linha, cols = achar_colunas(ws, {"sol": ("solucao",), "km": ("km inicial",), "comp": ("comp",)})
    if not linha or "comp" not in cols:
        return
    linhas = [r for r in _linhas_dados(ws, linha, cols["comp"]) if isinstance(ws.cell(r, cols["comp"]).value, (int, float))]
    for r in linhas:
        if mesma:
            for c in range(1, cols["comp"] + 2):
                _mantido(ws, r, c, ESCOLHA, res)
        else:
            _escrever(ws, r, cols["comp"], 0, "segmento da planilha-modelo (outra obra)", res, "comp")
    if linhas and not mesma:
        res["alertas"].append(f"L. REC.: {len(linhas)} segmentos da planilha-modelo eram de outra obra — comprimentos "
                              "zerados (lançar segmentos e soluções do projeto)")


# ---------------------------------------------------------------- RESUMO, texto herdado e abas novas
TIPOS_LOGRADOURO = ("av ", "avenida ", "rua ", "r ", "alameda ", "al ", "rodovia ", "praca ", "travessa ")


def _nucleo(txt):
    n = re.sub(r"[^\w ]", " ", norm_rotulo(txt))
    n = re.sub(r"\s+", " ", n).strip()
    for p in TIPOS_LOGRADOURO:
        if n.startswith(p):
            return n[len(p):]
    return n


def _local(wb):
    rs = aba(wb, "RESUMO")
    return next((c for row in (rs.iter_rows() if rs else []) for c in row
                 if isinstance(c.value, str) and norm_rotulo(c.value).startswith("local:")), None)


def mesma_obra(wb, obra):
    c = _local(wb)
    n = _nucleo(c.value.split(":", 1)[1]) if c else ""          # LOCAL inteiro: "Trecho A" ≠ "Trecho B"
    return bool(n) and n == _nucleo(obra)


def _obra_e_herdado(wb, obra, res):
    alvo = _local(wb)
    if not alvo:
        res["alertas"].append("RESUMO sem a linha \"LOCAL:\": nome da obra não trocado")
        return
    antigo = alvo.value.split(":", 1)[1].split(" - ")[0].strip()
    alvo.value = f"LOCAL: {obra}"
    res["escritas"].append({"aba": alvo.parent.title, "celula": alvo.coordinate, "valor": alvo.value,
                            "origem": "obra informada"})
    nucleo = _nucleo(antigo)
    if not nucleo or nucleo in _nucleo(obra):
        return
    achados = [f"aba '{ws.title}' (nome)" for ws in wb.worksheets if nucleo in _nucleo(ws.title)]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and not formula(c.value) and c is not alvo and nucleo in _nucleo(c.value):
                    achados.append(f"{ws.title.strip()}!{c.coordinate}")
    if achados:
        res["alertas"].append(f"Texto herdado da obra da planilha-modelo ({antigo}) em: " + ", ".join(achados[:15])
                              + (f" e mais {len(achados) - 15}" if len(achados) > 15 else ""))


GRUPOS_AVISO = ("Revisão do projeto", "Premissa × projetista", "Composição × premissa",
                "Quantidades herdadas da planilha-modelo", "Memória de cálculo", "Premissas e informações da obra",
                "Planilha-modelo e preenchimento", "Não lançado (lançar à mão)")


def _grupo_aviso(t):
    n = norm_rotulo(t)
    for chave, g in (("revisao do projeto", 0), ("premissa projetista", 1), ("bocas de lobo", 1), ("composicao de escoramento", 2),
                     ("herdadas", 3), ("memoria de calculo", 4), ("premissas da planilha", 5), ("informad", 5),
                     ("data-base", 5), ("bdi", 5)):
        if chave in n:
            return GRUPOS_AVISO[g]
    return GRUPOS_AVISO[6]


def _abas_novas(wb, lev, res):
    for t in TITULOS_EXTRAS:
        if t in wb.sheetnames:
            del wb[t]
    o = wb.create_sheet("ORIGEM")
    o.append(["Aba", "Célula", "Valor", "Origem"])
    for e in res["escritas"]:
        o.append([e["aba"].strip(), e["celula"], e["valor"], e["origem"]])
    for s in lev.get("sem_medida") or []:
        o.append(["—", "—", "—", s])
    d = wb.create_sheet("DIVERGÊNCIAS")
    d.append(["Item", "Robô", "Projetista", "Diferença", "Dif. %", "Onde olhar", "Tipo"])
    divs = (lev.get("divergencias") or []) + (res.get("divergencias") or [])
    linha = lambda x: [x["item"], x.get("robo"), x.get("projetista"), x.get("dif"), x.get("dif_pct"), x.get("onde"),
                       x.get("tipo")]
    for x in sorted((x for x in divs if not x.get("informativo")), key=lambda x: x.get("tipo") != "revisão"):
        d.append(linha(x))
    for x in res.get("escolhas") or []:                 # modelo da mesma obra ≠ projeto: o orçamentista decide
        d.append([x["item"], x["projeto"], x["modelo"], round(x["projeto"] - x["modelo"], 2), None,
                  f"{x['onde']} × planilha-modelo (valor do orçamentista)", "escolha do orçamentista"])
    info = [x for x in divs if x.get("informativo")]
    if info:                                            # rótulos de desenhos de outras disciplinas: não pesam
        d.append([])
        d.append(["Informativo (rótulos de desenhos sem quadro correspondente; não alteram o orçamento)"])
        for x in info:
            d.append(linha(x))
    a = wb.create_sheet("AVISOS")
    a.append(["Grupo", "Aviso", "Valor (R$)"])
    avisos = [(_grupo_aviso(t), t, res.get("valores", {}).get(t)) for t in res["alertas"]]
    avisos += [("Não lançado (lançar à mão)", t, None) for t in res["nao_coube"]]
    for g in dict.fromkeys(x[0] for x in sorted(avisos, key=lambda x: GRUPOS_AVISO.index(x[0]))):
        for x in avisos:
            if x[0] == g:
                a.append(list(x))
    for row in o.iter_rows():                           # valor "=…" é texto, não fórmula
        for c in row:
            if c.data_type == "f":
                c.data_type = "s"
    for ws, larg in ((o, (14, 10, 16, 90)), (d, (60, 12, 12, 12, 10, 80, 22)), (a, (34, 140, 16))):
        for i, w in enumerate(larg):
            ws.column_dimensions[chr(65 + i)].width = w


# ---------------------------------------------------------------- informações da obra dadas no bot
INFO_CHAVES = {"obra": "obra", "prazo": "prazo", "local": "dt_local", "aterro": "dt_aterro",
               "aterro sanitario": "dt_aterro", "brita": "dt_brita", "cascalho": "dt_cascalho", "cbuq": "dt_cbuq",
               "bl simples": "bl_simples", "bl dupla": "bl_dupla", "bl tripla": "bl_tripla", "laudos": "laudos",
               "trafego": "trafego", "estudo de trafego": "trafego", "eiv": "eiv", "data-base": "data_base",
               "data base": "data_base", "bdi": "bdi", "largura vala": "largura_vala", "largura de vala": "largura_vala",
               "largura_vala": "largura_vala", "vala": "vala"}
INFO_TEXTO = ("obra", "data_base", "vala")                # vala: "1,5 x Dext" (largura de fundo = 1,5 × diâmetro externo)
INFO_SIM_NAO = {"laudos": ("laudo",), "trafego": ("trafego",), "eiv": ("vizinhanca",)}   # seção das PRELIMINARES
ORIGEM_BOT = "informado no bot"
_ARITMETICA = re.compile(r"^=[\d.,+\-*/() ]+$")         # soma digitada (=37+6): pode ser trocada


def ler_info(texto):
    """Linhas "chave: valor" da resposta do formulário → ({chave: valor}, [erros]). Valor vazio = usar o modelo."""
    from sei_levantamento import numero
    info, erros = {}, []
    for linha in str(texto or "").splitlines():
        if ":" not in linha:
            continue
        k, v = (x.strip() for x in linha.split(":", 1))
        chave = INFO_CHAVES.get(norm_rotulo(k))
        if not chave:
            erros.append(f"campo desconhecido: {k}")
        elif not v or v in ("-", "—"):
            info[chave] = None
        elif chave in INFO_TEXTO:
            info[chave] = v
        elif chave in INFO_SIM_NAO:
            info[chave] = not norm_rotulo(v).startswith(("n", "0"))
        elif numero(v) is None:
            erros.append(f"{k}: \"{v}\" não é número")
        else:
            info[chave] = numero(v)
    return info, erros


def _rotulo(ws, pref):
    return next((c for row in (ws.iter_rows() if ws else []) for c in row if norm_rotulo(c.value).startswith(pref)),
                None)


def _por(c, valor, origem, res):
    if formula(c.value) and not _ARITMETICA.match(c.value):
        res["alertas"].append(f"{c.parent.title.strip()}!{c.coordinate}: fórmula no modelo; valor informado "
                              f"({valor}) não escrito")
        return
    if isinstance(c, MergedCell) or (c.value not in (None, "") and not formula(c.value)
                                     and (isinstance(c.value, bool) or not isinstance(c.value, (int, float)))):
        res["alertas"].append(f"{c.parent.title.strip()}!{c.coordinate}: a célula tem \"{c.value}\" (não é número); "
                              f"valor informado ({valor}) não escrito — layout do modelo mudou?")
        return
    c.value = valor
    res["escritas"].append({"aba": c.parent.title, "celula": c.coordinate, "valor": valor, "origem": origem})


def _quadro_resumo(rs, titulo, chaves):
    """Células de valor de um quadro do RESUMO (rótulo e valor ao lado, abaixo do título) → {chave: célula}."""
    t = _rotulo(rs, titulo)
    out = {}
    for r in range(t.row + 1, t.row + 8) if t else ():
        rot = norm_rotulo(rs.cell(r, t.column).value)
        if not rot:
            break
        k = next((k for k, pref in chaves.items() if rot.startswith(pref)), None)
        if k:
            out[k] = rs.cell(r, t.column + 1)
    return out


def _data_base_confere(db, texto_modelo):
    """Compara por fonte (SINAPI agosto ≠ SICRO agosto) com o parser de mês do sei_orcamento; sem fonte, o mês
    tem de aparecer em alguma fonte do modelo; texto que não vira mês: compara o texto."""
    import sei_orcamento as so
    dm, tm = so.declarados_do_texto(db), so.declarados_do_texto(texto_modelo)
    if dm:
        return all(tm.get(f) == ms for f, ms in dm.items())
    m = so.mes_declarado(db)
    if m:
        return any(m in ms for ms in tm.values()) or m == so.mes_declarado(texto_modelo)
    return norm_rotulo(db) in norm_rotulo(texto_modelo)


def _aplicar_info(wb, info, res, bdi_modelo=None):
    info = {k: v for k, v in (info or {}).items() if v is not None}
    rs = aba(wb, "RESUMO")
    alvos = {}
    d = _rotulo(rs, "duracao (mes)")
    if d:
        alvos["prazo"] = ("prazo (meses)", rs.cell(d.row + 1, d.column + 1))
    for k, c in _quadro_resumo(rs, "distancias de transporte", {"dt_local": "local", "dt_aterro": "aterro",
                               "dt_brita": "brita", "dt_cascalho": "cascalho", "dt_cbuq": "cbuq"}).items():
        alvos[k] = (f"DT {k[3:]} (km)", c)
    for k, c in _quadro_resumo(rs, "boca de lobo", {f"bl_{t}": t for t in ("simples", "dupla", "tripla")}).items():
        alvos[k] = (f"boca de lobo {k[3:]} (un)", c)
    premissas = []
    for k, (nome, c) in alvos.items():
        if k in info:
            _por(c, info[k], ORIGEM_BOT, res)
        else:
            premissas.append(f"{nome} = {c.value}")
    for k in set(info) & {"prazo", "dt_local", "dt_aterro", "dt_brita", "dt_cascalho", "dt_cbuq", "bl_simples",
                          "bl_dupla", "bl_tripla"} - set(alvos):
        res["alertas"].append(f"Informado no Já SEI! \"{k}\" = {info[k]}, mas o RESUMO do modelo não tem esse quadro")
    pre = aba(wb, "PRELIMINARES")
    if pre:
        linha, cols = achar_colunas(pre, {"item": ("item",), "desc": ("discriminacao",), "quant": ("quant",)})
    for k, termos in INFO_SIM_NAO.items():
        if k not in info:
            if pre:
                premissas.append(f"{k}: como no modelo")
            continue
        sec = next((r for r in range(linha + 1, pre.max_row + 1)
                    if str(pre.cell(r, cols["item"]).value or "").strip().count(".") == 1
                    and any(t in norm_rotulo(pre.cell(r, cols["desc"]).value) for t in termos)),
                   None) if pre and len(cols) == 3 else None
        if not sec:
            res["alertas"].append(f"Informado no Já SEI! \"{k}\", mas a seção não foi achada nas PRELIMINARES")
            continue
        if info[k]:
            continue
        num = str(pre.cell(sec, cols["item"]).value).strip() + "."
        for r in range(sec + 1, pre.max_row + 1):
            item = str(pre.cell(r, cols["item"]).value or "").strip()
            if item and not item.startswith(num):
                break
            if item:
                _por(pre.cell(r, cols["quant"]), 0, f"não se aplica ({ORIGEM_BOT})", res)
    db = info.get("data_base")
    texto_db = _rotulo(rs, "data base")
    if db and not _data_base_confere(db, texto_db.value if texto_db else ""):
        # shortcut: só avisa; trocar as tabelas de preço exige o modelo na data-base nova (sei_tabelas)
        res["alertas"].append(f"Data-base informada ({db}) ≠ planilha-modelo ({texto_db.value if texto_db else '?'}): "
                              "os preços continuam os do modelo — atualizar as tabelas antes de enviar")
    if "bdi" in info:
        modelo = f"{bdi_modelo * 100:.2f}%" if isinstance(bdi_modelo, (int, float)) else "não lido"
        if not (isinstance(bdi_modelo, (int, float)) and abs(bdi_modelo * 100 - info["bdi"]) < 0.01):
            res["alertas"].append(f"BDI informado {info['bdi']:.2f}% ≠ modelo ({modelo}): ajustar a aba BDI")
    if premissas:
        res["alertas"].append("Premissas da planilha-modelo (não informadas no Já SEI!): " + "; ".join(premissas))


def _bdi_resumo(xlsx):
    rs = aba(openpyxl.load_workbook(xlsx, data_only=True), "RESUMO")
    c = _rotulo(rs, "bdi =")
    v = rs.cell(c.row, c.column + 1).value if c else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _do_resultado(xlsx, chave):
    """Valor guardado no resultado.json da pasta da revisão (a planilha do robô, salva pelo openpyxl, não tem
    valores calculados; o resultado.json guarda BDI e premissas lidos da cópia recalculada)."""
    try:
        return json.loads((Path(xlsx).parent / "resultado.json").read_text(encoding="utf-8")).get(chave)
    except (OSError, ValueError):
        return None


def preencher(modelo, lev, saida, obra, regime, anterior=None, info=None):
    """Preenche a planilha-modelo (xlsx) com o levantamento e grava em saida. regime: "onerado" | "desonerado" |
    "memoria" (só informativo: o modelo de cada regime já traz suas tabelas)."""
    wb = openpyxl.load_workbook(modelo, keep_links=True)
    res = {"saida": Path(saida), "escritas": [], "alertas": [], "nao_coube": [], "regime": regime, "escolhas": [],
           "divergencias": [], "valores": {}}
    mesma = mesma_obra(wb, obra)
    _preencher_gap(wb, lev, res, anterior, mesma, info)
    _preencher_pav(wb, lev, res, mesma)
    _preencher_rec(wb, res, mesma)
    notas = (lev.get("pav") or {}).get("trechos") or []
    for rec, nome, onde in ((True, "recomposição de valas", "conferir com o item de recomposição do orçamento"),
                            (False, "pavimentação (pista)", "lançar na L. PAV (formato que o Já SEI! ainda não lê)")):
        ns = list({t["origem"].split(", ", 1)[-1]: t for t in notas    # mesma aba/linha em 2 arquivos: 1 vez
                   if bool(t.get("recomposicao")) == rec}.values())
        if ns:   # shortcut: notas só listadas; lançar quando houver um 2º modelo de nota para generalizar
            area = sum(t.get("area") or 0 for t in ns)
            res["nao_coube"].append(f"Nota de {nome} do projetista ({len(ns)} linhas, área {area:,.2f} m²): {onde}")
    _obra_e_herdado(wb, obra, res)
    bdi = None
    if (info or {}).get("bdi") is not None:
        bdi = _bdi_resumo(modelo)
        if bdi is None:                                   # salvo pelo openpyxl (revisão): sem valores em cache
            bdi = _do_resultado(modelo, "bdi")
    _aplicar_info(wb, info, res, bdi)
    _bocas_de_lobo(wb, lev, res)
    for x in lev.get("divergencias") or []:             # quadro de revisão anterior: a mensagem do bot também avisa
        if x.get("tipo") == "revisão" and ("não foi lido" in x["item"] or
                                          "total da rede" in x["item"] and x.get("robo") != x.get("projetista")):
            res["alertas"].append(f"Revisão do projeto — {x['item'][9:]}"
                                  + (f": {_br(x['projetista'])} m → {_br(x['robo'])} m" if x.get("robo") else "")
                                  + " (detalhe por trecho na aba DIVERGÊNCIAS).")
    serv = _abas_de_servico(wb)
    cache = _valores_modelo(modelo, serv)
    _herdados(wb, serv, cache, res)
    _composicao_escoramento(wb, serv, cache, res)
    _memoria_incoerente(wb, serv, cache, res)
    _abas_novas(wb, lev, res)
    Path(saida).parent.mkdir(parents=True, exist_ok=True)
    wb.save(saida)
    return res


# ---------------------------------------------------------------- o que o projeto não mede: herdado, composição, memória
HERDADO = "herdado da planilha-modelo (não medido)"


def _abas_de_servico(wb):
    """{título: (linha do cabeçalho, colunas)} das abas de itens (ITEM/DISCRIMINAÇÃO/QUANT./preços)."""
    import sei_orcamento
    out = {}
    for ws in wb.worksheets:
        if ws.title in TITULOS_EXTRAS or norm_rotulo(ws.title).startswith(("l.", "resumo", "composic", "bdi")):
            continue
        lin, cols = sei_orcamento.achar_cabecalho(ws)
        if lin:
            cols = dict(cols)
            cols.setdefault("memoria", cols.get("total", cols["parcial"] + 1) + 1)   # MEMÓRIA: coluna L na GERCON
            out[ws.title] = (lin, cols)
    return out


def _valores_modelo(modelo, serv):
    """Valores calculados guardados na planilha-modelo (descrição e preço parcial de cada linha das abas de itens).
    O modelo convertido pelo LibreOffice os tem; a planilha salva pelo openpyxl (revisão) não: fica vazio."""
    out = {t: {} for t in serv}
    try:
        wb = openpyxl.load_workbook(modelo, read_only=True, data_only=True)
    except Exception:                                   # noqa: BLE001 — sem cache, os avisos saem sem R$
        return out
    try:
        for t, (lin, cols) in serv.items():
            if t not in wb.sheetnames:
                continue
            for r, row in enumerate(wb[t].iter_rows(min_row=lin + 1, values_only=True), lin + 1):
                pega = lambda k: row[cols[k] - 1] if k in cols and cols[k] - 1 < len(row) else None
                if pega("descricao") is not None or pega("parcial") is not None:
                    out[t][r] = (pega("descricao"), pega("parcial"))
    finally:
        wb.close()
    return out


def _refs(f, aba_da_celula):
    """(aba, linha, coluna) das referências de uma fórmula; vínculo externo fica de fora."""
    from openpyxl.utils.cell import range_boundaries
    out = []
    for t in Tokenizer(f).items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        pref, ref = t.value.rsplit("!", 1) if "!" in t.value else (None, t.value)
        if pref and (pref.startswith("[") or re.match(r"^'?\[", pref)):
            continue
        try:
            c1, r1, c2, r2 = range_boundaries(ref.replace("$", ""))
        except (ValueError, TypeError):
            continue
        if None in (c1, r1, c2, r2) or (r2 - r1 + 1) * (c2 - c1 + 1) > 400:
            continue
        folha = pref.strip("'").replace("''", "'") if pref else aba_da_celula
        out += [(folha, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    return out


def _digitado(v):
    """Número digitado ou conta sem referência a célula (=18.57+3.51, =ROUND((504+979.2)/1.1,2))."""
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    return formula(v) and not any(t.type == "OPERAND" and t.subtype == "RANGE" for t in Tokenizer(v).items)


def _herdados(wb, serv, cache, res):
    """Quantidades das abas de itens que não vêm das abas L. (digitadas na planilha-modelo, ou de abas de apoio como
    a RECUPERAÇÃO): cada célula digitada vai à ORIGEM como herdada, e um aviso soma o R$ desses itens."""
    itens, parte, apoio, total, sem_preco = [], [], set(), 0.0, False
    for t, (lin, cols) in serv.items():
        if norm_rotulo(t).startswith("prelim"):         # administração local e prazo: premissas do formulário
            continue
        ws, herd = wb[t], {}
        for _ in range(2):                              # 2 passes: item que usa outro item herdado (=G77)
            for r in range(lin + 1, ws.max_row + 1):
                q = ws.cell(r, cols["quant"])
                if r in herd or not ws.cell(r, cols["item"]).value or q.value in (None, ""):
                    continue
                if _digitado(q.value):
                    herd[r] = q
                elif formula(q.value):
                    refs = _refs(q.value, t)
                    fora = {f for f, _, _ in refs if f != t and f in wb.sheetnames
                            and not norm_rotulo(f).startswith(("l.", "resumo", "composic", "bdi", "dt "))}
                    if fora or any(f == t and rr in herd for f, rr, _ in refs):
                        medido = any(norm_rotulo(f).startswith("l.") for f, _, _ in refs)
                        herd[r] = "parte" if medido else None    # parte medida (L.) e parte herdada: não soma R$
                        apoio |= fora
        for r, q in sorted(herd.items()):
            if q == "parte":
                parte.append(f"{t.strip()} {str(ws.cell(r, cols['item']).value).strip()}")
                continue
            if q is not None:
                res["escritas"].append({"aba": t, "celula": q.coordinate, "valor": q.value, "origem": HERDADO})
            p = (cache.get(t, {}).get(r) or (None, None))[1]
            sem_preco = sem_preco or not isinstance(p, (int, float))
            total += p if isinstance(p, (int, float)) else 0
            itens.append(f"{t.strip()} {str(ws.cell(r, cols['item']).value).strip()}")
    for f in sorted(apoio):
        for row in wb[f].iter_rows():
            for c in row:
                if _digitado(c.value):
                    res["escritas"].append({"aba": f, "celula": c.coordinate, "valor": c.value,
                                            "origem": f"{HERDADO}; alimenta itens das abas de serviço"})
    if itens:
        rs = None if sem_preco and not total else round(total, 2)
        txt = (f"Quantidades herdadas da planilha-modelo, não medidas no projeto ({len(itens)} itens: "
               + ", ".join(itens) + (f"; abas de apoio: {', '.join(f.strip() for f in sorted(apoio))}" if apoio else "")
               + ") — " + (f"R$ {_br(rs)} no {res['regime']}" if rs is not None else "valor em R$ não lido do modelo")
               + (f"; em parte (somam medida e herdado, fora do R$): {', '.join(parte)}" if parte else "")
               + ". Conferir cada uma com o projeto (aba ORIGEM).")
        res["alertas"].append(txt)
        res["valores"][txt] = rs


def _composicao_escoramento(wb, serv, cache, res):
    """Composição de escoramento cuja descrição limita largura/profundidade (SINAPI 101578: "profundidade 1,5 a 3,0 m,
    largura menor que 1,5 m") × a vala da L. GAP (largura de fundo e profundidade a partir da qual escora)."""
    v = res.get("_vala") or {}
    if not v.get("larg"):
        return
    num = lambda x: float(x.replace(",", "."))
    for t, (lin, cols) in serv.items():
        for r, (desc, parcial) in (cache.get(t) or {}).items():
            d = norm_rotulo(desc)
            if "escoramento" not in d:
                continue
            lm = re.search(r"largura (?:menor|inferior) (?:que|a) (\d+(?:[.,]\d+)?)", d)
            pr = re.search(r"profundidade (?:de )?(\d+(?:[.,]\d+)?) ?m? (?:a|ate) (\d+(?:[.,]\d+)?)", d)
            prob = []
            if lm and max(v["larg"]) >= num(lm[1]):
                prob.append(f"vala de {_br(max(v['larg']))} m de largura, e a composição é para largura menor que "
                            f"{lm[1]} m")
            if pr and v.get("lim") is not None and v["lim"] < num(pr[1]):
                prob.append(f"a L. GAP escora a partir de {_br(v['lim'])} m de profundidade, e a composição vale de "
                            f"{pr[1]} a {pr[2]} m")
            if not prob:
                continue
            item = str(wb[t].cell(r, cols["item"]).value or "").strip()
            cod = str(wb[t].cell(r, cols["codigo"]).value or "").strip() if "codigo" in cols else ""
            res["divergencias"].append(_div_res(f"composição × premissa: item {item} ({cod}) — " + "; ".join(prob),
                                                None, None, f"{t.strip()} linha {r}; L. GAP (largura e escoramento)",
                                                "composição × premissa"))
            txt = (f"Composição de escoramento incompatível com a largura/profundidade da premissa: {t.strip()} item "
                   f"{item} ({cod}) — " + "; ".join(prob) + ". Trocar a composição ou a premissa de vala.")
            res["alertas"].append(txt)
            res["valores"][txt] = parcial if isinstance(parcial, (int, float)) else None


def _precedentes(wb, aba_, f, prof=4, limite=400):
    """Constantes numéricas de que uma fórmula depende (até prof níveis): [(aba, célula, valor)]."""
    out, vistos, fila = [], set(), [(aba_, f, prof)]
    while fila and len(vistos) < limite:
        a, f, p = fila.pop()
        for folha, r, c in _refs(f, a):
            if (folha, r, c) in vistos or folha not in wb.sheetnames:
                continue
            vistos.add((folha, r, c))
            v = wb[folha].cell(r, c).value
            if formula(v) and p > 1:
                fila.append((folha, v, p - 1))
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append((folha, wb[folha].cell(r, c).coordinate, v))
    return out


def _titulo_coluna(ws, coord):
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    col, r = coordinate_from_string(coord)
    for k in range(r - 1, max(r - 7, 0), -1):
        v = ws.cell(k, column_index_from_string(col)).value
        if isinstance(v, str) and not formula(v):
            return norm_rotulo(v)
    return ""


def _memoria_incoerente(wb, serv, cache, res):
    """Texto fixo da MEMÓRIA DE CÁLCULO × a planilha: espessura citada ≠ espessura usada na conta, aço CA-xx da
    memória ≠ o da descrição, divisor na fórmula que a memória não explica. Só avisa; o texto não é reescrito."""
    num = lambda x: float(x.replace(",", "."))
    for t, (lin, cols) in serv.items():
        ws = wb[t]
        for r in range(lin + 1, ws.max_row + 1):
            mem, q = ws.cell(r, cols["memoria"]).value, ws.cell(r, cols["quant"]).value
            item = str(ws.cell(r, cols["item"]).value or "").strip()
            if not item or not isinstance(mem, str) or formula(mem) or q in (None, ""):
                continue
            m, onde, achados = norm_rotulo(mem), f"{t.strip()} item {item}", []
            citadas = {num(x) for x in re.findall(r"espessura[^0-9]{0,30}?(\d+[.,]\d+)\s*m\b", m)}
            if citadas and formula(q):
                usadas = [(a, c, v) for a, c, v in _precedentes(wb, t, q) if "espessura" in _titulo_coluna(wb[a], c)]
                vals = sorted({v for _, _, v in usadas})
                if vals and not citadas & set(vals):
                    achados.append(f"memória cita {', '.join(_br(x) + ' m' for x in sorted(citadas))}, planilha usa "
                                   f"{', '.join(_br(x) + ' m' for x in vals)} ("
                                   + ", ".join(f"{a.strip()}!{c}" for a, c, _ in usadas[:4]) + ")")
            desc = norm_rotulo((cache.get(t, {}).get(r) or (None,))[0])
            aco_m, aco_d = set(re.findall(r"ca-?\s?(\d{2})", m)), set(re.findall(r"ca-?\s?(\d{2})", desc))
            if aco_m and aco_d and not aco_m & aco_d:
                achados.append(f"memória cita aço CA-{'/'.join(sorted(aco_m))}, o item é CA-{'/'.join(sorted(aco_d))}")
            for k in re.findall(r"/\s*(\d+(?:\.\d+)?)", str(q)) if formula(q) else ():
                if k not in ("1", "100", "1000") and k not in m and k.replace(".", ",") not in m:
                    achados.append(f"a fórmula divide por {k.replace('.', ',')} e a memória não explica")
            for a in achados:
                res["alertas"].append(f"Memória de cálculo {onde}: {a} — conferir o texto (não foi reescrito).")


# ---------------------------------------------------------------- os três arquivos, recálculo, conferência e PDF
import hashlib  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import zipfile  # noqa: E402
from datetime import date  # noqa: E402
from urllib.parse import quote, unquote  # noqa: E402

from sei_tabelas import BIBLIOTECA  # noqa: E402

PAPEIS = ("onerado", "desonerado", "memoria")
NOMES_PDF = {"onerado": "Anexo V Orçamento Onerado.pdf", "desonerado": "Anexo V Orçamento Desonerado.pdf",
             "memoria": "Anexo VIII Memória de Cálculo.pdf"}


def pasta_obra(dig):
    import sei_unidades
    return sei_unidades.raiz() / "minutas" / "orcamento" / dig


def _rev_do_nome(nome):
    m = re.search(r"(?<![A-Za-z])R\.?\s*0*(\d{1,2})\b", nome, re.I)      # "R 2026" não é revisão
    return int(m[1]) if m else -1


def papel_do_nome(nome):
    if Path(nome).suffix.lower() not in (".xls", ".xlsx", ".xlsm"):   # DWG/PDF "des"/"memorial" é projeto
        return None
    n = norm_rotulo(nome)
    return ("memoria" if "anexo viii" in n or "memorial" in n or "memoria de calculo" in n else
            "desonerado" if "desonerad" in n or re.search(r"\bdes\b", n) else
            "onerado" if "orcamento" in n or "onerad" in n else None)


def modelos_da_obra(pasta):
    """Onerado, desonerado e memória da revisão mais alta numa pasta (recursivo), pelos nomes usados na GERCON."""
    achados = {}
    for a in Path(pasta).rglob("*"):
        if a.suffix.lower() not in (".xls", ".xlsx") or a.name.startswith("~$") or "obsolet" in str(a).lower():
            continue
        papel = papel_do_nome(a.name)
        if papel and (papel not in achados or _rev_do_nome(a.name) > _rev_do_nome(achados[papel].name)):
            achados[papel] = a
    return achados


def copia_com_tabelas_locais(xlsx, destino):
    """Cópia do xlsx com os vínculos '.../40_Tabelas Atuais/<resto>' apontando para BIBLIOTECA/<resto>, para o
    recálculo de conferência no Pi. Vínculo sem tabela local: fica o valor guardado no arquivo (alerta)."""
    alertas = []
    destino = Path(destino)
    with zipfile.ZipFile(xlsx) as zi, zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            dado = zi.read(i.filename)
            if re.match(r"xl/externalLinks/_rels/externalLink\d+\.xml\.rels$", i.filename):
                txt = dado.decode("utf-8")
                m = re.search(r'Target="([^"]+)"', txt)
                alvo = unquote(m[1]) if m else ""
                if "40_Tabelas Atuais/" in alvo:
                    resto = alvo.split("40_Tabelas Atuais/", 1)[1]
                    local = Path(BIBLIOTECA) / resto
                    if local.exists():
                        txt = txt.replace(m[0], f'Target="{quote("file://" + str(local), safe=":/")}"')
                        dado = txt.encode("utf-8")
                    else:
                        alertas.append(f"Sem tabela local para {resto}: na conferência vale o valor guardado no arquivo")
            zo.writestr(i, dado)
    return destino, alertas


def recalcular(xlsx):
    """Recalcula pelo LibreOffice (as fórmulas gravadas pelo openpyxl ficam sem valor) e devolve o xlsx com os
    valores calculados, numa pasta temporária ao lado."""
    xlsx = Path(xlsx)
    saida = Path(tempfile.mkdtemp(prefix="recalc_", dir=xlsx.parent))
    perfil = saida / ".lo_perfil"
    subprocess.run(["nice", "-n", "19", "soffice", f"-env:UserInstallation=file://{perfil}", "--headless",
                    "--convert-to", "xlsx", "--outdir", str(saida), str(xlsx)], capture_output=True, timeout=1800)
    novo = saida / xlsx.name
    if not novo.exists():
        raise RuntimeError(f"o LibreOffice não recalculou {xlsx.name}")
    return novo


def total_geral(xlsx):
    """Valor da linha "TOTAL GERAL" do RESUMO (valor calculado)."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    rs = aba(wb, "RESUMO")
    for row in (rs.iter_rows() if rs else []):
        for c in row:
            if isinstance(c.value, str) and norm_rotulo(c.value).startswith("total geral"):
                for k in range(c.column + 1, c.column + 12):
                    v = rs.cell(c.row, k).value
                    if isinstance(v, (int, float)):
                        return float(v)
    return None


def _coerentes(res, saidas):
    """Cada célula de entrada escrita no onerado tem o mesmo valor no desonerado e na memória (arquivos gravados)."""
    alvo = [(e["aba"], e["celula"], e["valor"]) for e in res["onerado"]["escritas"]
            if not str(e.get("origem")).startswith(HERDADO)]      # herdado: cada modelo tem o seu
    for papel in ("desonerado", "memoria"):
        wb = openpyxl.load_workbook(saidas[papel])
        for nome, cel, v in alvo:
            if nome not in wb.sheetnames or wb[nome][cel].value != v:
                return False
    return True


def _sha(arq):
    return hashlib.sha256(Path(arq).read_bytes()).hexdigest()


def _resultado(dig, rev, obra, lev, res, saidas, base_dir, extra=None):
    import sei_orcamento
    out = {"rev": rev, "obra": obra, "feito_em": date.today().isoformat(), "arquivos": lev.get("arquivos", []),
           "divergencias": sum(1 for x in (lev.get("divergencias") or []) + (res["onerado"].get("divergencias") or [])
                               if not x.get("informativo")),
           "sem_medida": len(lev.get("sem_medida") or []),
           "alertas": [], "nao_coube": [], "conferencia": {}, "coerentes": _coerentes(res, saidas),
           "planilhas": {p: str(s) for p, s in saidas.items()}}
    for papel in PAPEIS:
        out["alertas"] += [f"[{papel}] {a}" for a in res[papel]["alertas"]] if papel == "onerado" else []
        out["nao_coube"] += res[papel]["nao_coube"] if papel == "onerado" else []
    out["escolhas"] = res["onerado"].get("escolhas") or []
    out["mantidas"] = sum(1 for e in res["onerado"]["escritas"] if ESCOLHA in str(e.get("origem")))
    for papel in ("onerado", "desonerado"):
        with tempfile.TemporaryDirectory(dir=base_dir) as tmp:
            copia, al = copia_com_tabelas_locais(saidas[papel], Path(tmp) / f"{papel}.xlsx")
            out["alertas"] += [f"[{papel}] {a}" for a in al]
            calc = recalcular(copia)
            out[f"total_{papel}"] = total_geral(calc)
            if papel == "onerado":
                out["bdi"], out["premissas"] = _bdi_resumo(calc), premissas_do_modelo(calc)
            conf = sei_orcamento.conferir(calc)
            out["conferencia"][papel] = {"erros": sum(1 for a in conf.get("achados", []) if a.get("nivel") == "erro"),
                                         "achados": conf.get("achados", [])[:40]}
    out.update(extra or {})
    (base_dir / "resultado.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                                             encoding="utf-8")
    return out


def _para_xlsx_modelo(arq, pasta):
    import sei_orcamento
    return Path(sei_orcamento.para_xlsx(arq, pasta)) if Path(arq).suffix.lower() != ".xlsx" else Path(arq)


def montar_orcamento(numero, arquivos, modelos, obra, rev, lev=None):
    import sei_levantamento
    dig = re.sub(r"\D", "", numero)
    base_dir = pasta_obra(dig) / f"R{rev}"
    base_dir.mkdir(parents=True, exist_ok=True)
    lev = lev or sei_levantamento.levantamento(arquivos)
    info = estado_obra(dig).get("info")                   # formulário "Informações da obra" do bot
    (base_dir / "levantamento.json").write_text(json.dumps(lev, ensure_ascii=False, indent=1, default=str),
                                                encoding="utf-8")
    res, saidas = {}, {}
    with tempfile.TemporaryDirectory(dir=base_dir) as tmp:
        for papel in PAPEIS:
            modelo = _para_xlsx_modelo(modelos[papel], tmp)
            saidas[papel] = base_dir / f"{papel}.xlsx"
            res[papel] = preencher(modelo, lev, saidas[papel], obra, papel, info=info)
    out = _resultado(dig, rev, obra, lev, res, saidas, base_dir,
                     {"modelos": {p: str(m) for p, m in modelos.items()}})
    est = estado_obra(dig)
    est.update(rev=rev, obra=obra, numero=numero, ultima={p: str(s) for p, s in saidas.items()})
    est.pop("aprovada", None)                             # a base aprovada já foi consumida por esta rodada
    gravar_estado_obra(dig, est)
    return out


def _fill_de(d):
    if not d.get("t"):
        return PatternFill()
    cor = Color(rgb=d["rgb"]) if d.get("rgb") else Color(theme=d["theme"], tint=d.get("tint") or 0) \
        if d.get("theme") is not None else None
    return PatternFill(d["t"], fgColor=cor) if cor else PatternFill()


def pdfs(dir_rev, planilhas=None):
    """PDFs dos Anexos V (onerado, desonerado) e VIII (memória) das planilhas indicadas (padrão: as da revisão)."""
    import sei_orcamento
    dir_rev = Path(dir_rev)
    planilhas = planilhas or {p: dir_rev / f"{p}.xlsx" for p in PAPEIS}
    try:
        pintadas = json.loads((dir_rev / "resultado.json").read_text(encoding="utf-8")).get("pintadas") or {}
    except (OSError, ValueError):
        pintadas = {}
    saida = []
    with tempfile.TemporaryDirectory(dir=dir_rev) as tmp:
        for p in PAPEIS:            # o anexo oficial sai sem as abas do robô e sem o amarelo da revisão
            wb = openpyxl.load_workbook(_para_xlsx_modelo(planilhas[p], tmp), keep_links=True)
            for nome in TITULOS_EXTRAS + ("COMPARATIVO",):
                if nome in wb.sheetnames:
                    del wb[nome]
            for aba_, cel, *f0 in pintadas.get(p, []):
                if aba_ in wb.sheetnames:
                    wb[aba_][cel].fill = _fill_de(f0[0]) if f0 and f0[0] else PatternFill()
            limpa = Path(tmp) / f"{Path(NOMES_PDF[p]).stem}.xlsx"
            wb.save(limpa)
            saida.append(sei_orcamento.exportar_pdf(limpa, dir_rev / "pdf" / NOMES_PDF[p]))
    return saida


# ---------------------------------------------------------------- revisões do projeto e versão aprovada
from openpyxl.styles import Color, PatternFill  # noqa: E402

AMARELO = PatternFill("solid", fgColor="FFFF00")


def estado_obra(dig):
    try:
        return json.loads((pasta_obra(dig) / "estado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gravar_estado_obra(dig, est):
    pasta_obra(dig).mkdir(parents=True, exist_ok=True)
    (pasta_obra(dig) / "estado.json").write_text(json.dumps(est, ensure_ascii=False, indent=1), encoding="utf-8")


def marcar_aprovada(dig, arquivo, papel, origem):
    """Guarda uma cópia da planilha aprovada pelo orçamentista (papel: onerado | desonerado | memoria)."""
    if papel not in PAPEIS:
        raise ValueError(papel)
    destino = pasta_obra(dig) / "aprovada" / f"{papel}{Path(arquivo).suffix.lower()}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(arquivo, destino)
    est = estado_obra(dig)
    est.setdefault("aprovada", {})[papel] = {"arquivo": str(destino), "em": date.today().isoformat(), "origem": origem}
    gravar_estado_obra(dig, est)


def _chave(t):
    return (t.get("rede", ""), t.get("de"), t.get("para"))


def comparar(lev_ant, lev_novo):
    ant = {_chave(t): t for t in (lev_ant.get("gap") or {}).get("trechos") or []}
    novo = {_chave(t): t for t in (lev_novo.get("gap") or {}).get("trechos") or []}
    nome = lambda t: f"Trecho {t['de']}–{t['para']}"
    out = {"entram": [{"item": nome(t), "depois": t["comp"]} for k, t in novo.items() if k not in ant],
           "saem": [{"item": nome(t), "antes": t["comp"]} for k, t in ant.items() if k not in novo],
           "mudam": []}
    for k, t in novo.items():
        if k in ant and (ant[k]["comp"] != t["comp"] or ant[k].get("secao") != t.get("secao")):
            a, d = ant[k]["comp"], t["comp"]
            out["mudam"].append({"item": nome(t), "antes": a, "depois": d,
                                 "dif_pct": round((d - a) / a * 100, 1) if a else None,
                                 "secao": [ant[k].get("secao"), t.get("secao")]})
    pa = sum(x.get("area") or 0 for x in (lev_ant.get("pav") or {}).get("trechos") or [])
    pn = sum(x.get("area") or 0 for x in (lev_novo.get("pav") or {}).get("trechos") or [])
    if round(pa, 2) != round(pn, 2):
        out["mudam"].append({"item": "Área da nota de pavimentação", "antes": round(pa, 2), "depois": round(pn, 2),
                             "dif_pct": round((pn - pa) / pa * 100, 1) if pa else None})
    return out


revisao_do_desenho = L_revisao_do_desenho


def _comparativo(arq, comp, base_valores, escritas):
    wb = openpyxl.load_workbook(arq, keep_links=True)
    pintadas = []
    for e in escritas:
        if base_valores.get((e["aba"], e["celula"])) != e["valor"] and e["aba"] in wb.sheetnames:
            f0 = wb[e["aba"]][e["celula"]].fill
            wb[e["aba"]][e["celula"]].fill = AMARELO
            cor = f0.fgColor
            pintadas.append([e["aba"], e["celula"], {"t": f0.patternType, "rgb": cor.rgb if cor.type == "rgb" else None,
                                                     "theme": cor.theme if cor.type == "theme" else None,
                                                     "tint": cor.tint}])    # fill original, restaurado no PDF
    if "COMPARATIVO" in wb.sheetnames:
        del wb["COMPARATIVO"]
    ws = wb.create_sheet("COMPARATIVO")
    ws.append(["Situação", "Item", "Antes", "Depois", "Dif. %"])
    for x in comp["entram"]:
        ws.append(["entra", x["item"], None, x["depois"], None])
    for x in comp["saem"]:
        ws.append(["sai", x["item"], x["antes"], None, None])
    for x in comp["mudam"]:
        ws.append(["muda", x["item"], x["antes"], x["depois"], x["dif_pct"]])
    ws.column_dimensions["B"].width = 50
    wb.save(arq)
    return pintadas


def revisar(numero, arquivos, obra=None, lev=None):
    """Revisão nova do projeto: novo levantamento sobre a versão aprovada (ou a última do robô)."""
    import sei_levantamento
    dig = re.sub(r"\D", "", numero)
    est = estado_obra(dig)
    rev = int(est.get("rev") or 0) + 1
    obra = obra or est.get("obra") or ""
    base = {p: (est.get("aprovada", {}).get(p) or {}).get("arquivo") or (est.get("ultima") or {}).get(p)
            for p in PAPEIS}
    if not all(base.values()):
        raise RuntimeError("revisão sem planilha anterior: rode o orçamento inicial")
    lev = lev or sei_levantamento.levantamento(arquivos)
    try:
        lev_ant = json.loads((pasta_obra(dig) / f"R{rev - 1}" / "levantamento.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lev_ant = {}
    comp = comparar(lev_ant, lev)
    base_dir = pasta_obra(dig) / f"R{rev}"
    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "levantamento.json").write_text(json.dumps(lev, ensure_ascii=False, indent=1, default=str),
                                                encoding="utf-8")
    res, saidas, pintadas = {}, {}, {}
    with tempfile.TemporaryDirectory(dir=base_dir) as tmp:
        for papel in PAPEIS:
            modelo = _para_xlsx_modelo(base[papel], tmp)
            wb0 = openpyxl.load_workbook(modelo)
            saidas[papel] = base_dir / f"{papel}.xlsx"
            ant = {_chave(t): t for t in (lev_ant.get("gap") or {}).get("trechos") or []}
            res[papel] = preencher(modelo, lev, saidas[papel], obra, papel, anterior=ant,
                                    info=est.get("info"))
            valores = {(e["aba"], e["celula"]): wb0[e["aba"]][e["celula"]].value
                       for e in res[papel]["escritas"] if e["aba"] in wb0.sheetnames}
            pintadas[papel] = _comparativo(saidas[papel], comp, valores, res[papel]["escritas"])
    out = _resultado(dig, rev, obra, lev, res, saidas, base_dir,
                     {"comparativo": comp, "base": base, "pintadas": pintadas})
    est.update(rev=rev, obra=obra, numero=numero, ultima={p: str(s) for p, s in saidas.items()})
    est.pop("aprovada", None)                             # a base aprovada já foi consumida: _versao_final usa a última
    gravar_estado_obra(dig, est)
    return out


# ---------------------------------------------------------------- sugestões do Claude (itens e códigos fora do modelo)
ROT_ITENS = {"item": ("item",), "tabela": ("tabela",), "cod": ("cod",), "desc": ("discriminacao",),
             "memoria": ("memoria",)}
FONTES_INDICE = {"SINAPI": ("SINAPI",), "SICRO": ("SICRO",), "DNIT": ("SICRO",),
                 "GOINFRA": ("GOINFRA_INFRA", "GOINFRA_CIVIS", "GOINFRA_PROJETOS"), "AGETOP": ("GOINFRA_INFRA",)}


def _itens_do_modelo(xlsx):
    wb = openpyxl.load_workbook(xlsx)
    out = []
    for ws in wb.worksheets:
        if ws.title in TITULOS_EXTRAS or norm_rotulo(ws.title).startswith(("l.", "resumo", "composic", "bdi")):
            continue
        linha, cols = achar_colunas(ws, ROT_ITENS, max_linhas=15)
        if not {"item", "tabela", "cod"} <= set(cols):
            continue
        c_mem = cols.get("memoria") or 12                 # MEMÓRIA DE CÁLCULO: coluna L nas planilhas da GERCON
        for r in range(linha + 1, ws.max_row + 1):
            cod, tab = ws.cell(r, cols["cod"]).value, ws.cell(r, cols["tabela"]).value
            if cod in (None, "", "-") or tab in (None, "", "-"):
                continue
            mem = ws.cell(r, c_mem).value
            out.append({"aba": ws.title.strip(), "item": str(ws.cell(r, cols["item"]).value or "").strip(),
                        "tabela": str(tab).strip(), "cod": str(cod).strip(),
                        "memoria": mem if isinstance(mem, str) and not formula(mem) else None})
    return out


def pedir_sugestoes(dir_rev, data_base):
    """Grava sugestoes_pedido.json para o comando orcar-projeto.md e devolve o caminho do sugestoes.json que o
    Claude deve gravar. data_base = {"SINAPI": "2026-09", "SICRO": "2026-07", ...}."""
    import sei_tabelas
    dir_rev = Path(dir_rev)
    ler = lambda n: json.loads((dir_rev / n).read_text(encoding="utf-8")) if (dir_rev / n).exists() else {}
    indices = [str(sei_tabelas.INDICE / f"{nome}_{mes}.json") for f, mes in data_base.items()
               for nome in FONTES_INDICE.get(f.upper(), (f.upper(),))
               if (sei_tabelas.INDICE / f"{nome}_{mes}.json").exists() or nome == f.upper()]
    pedido = {"levantamento": str(dir_rev / "levantamento.json"), "levantamento_dados": ler("levantamento.json"),
              "itens_do_modelo": _itens_do_modelo(dir_rev / "onerado.xlsx"),
              "nao_coube": ler("resultado.json").get("nao_coube", []),
              "escolhas_do_orcamentista": ler("resultado.json").get("escolhas", []), "data_base": data_base, "indices": indices}
    (dir_rev / "sugestoes_pedido.json").write_text(json.dumps(pedido, ensure_ascii=False, indent=1, default=str),
                                                   encoding="utf-8")
    return dir_rev / "sugestoes.json"


def validar_sugestoes(sug, data_base):
    """Código sugerido só fica se existir no índice da data-base; senão vira "sem código — cotação ou composição
    própria". Acrescenta o preço e a descrição da tabela para conferência."""
    import sei_tabelas
    meses = {nome: mes for f, mes in data_base.items() for nome in FONTES_INDICE.get(f.upper(), (f.upper(),))}
    for it in sug.get("itens_sugeridos") or []:
        tab = norm_rotulo(it.get("tabela")).upper().split(" ")[0]
        cod = str(it.get("cod") or "").strip()
        nomes = [n for n in FONTES_INDICE.get(tab, tuple(meses)) if n in meses]
        achado = next(((n, meses[n], cat[cod]) for n in nomes
                       for reg in ((sei_tabelas.indice(n, meses[n]) or {}).get(r) or {} for r in ("onerado", "desonerado"))
                       for cat in reg.values() if isinstance(cat, dict) and cod in cat), None) if cod else None
        if cod and achado:
            it.update(preco_tabela=achado[2][0], descricao_tabela=achado[2][1], un_tabela=achado[2][2],
                      situacao=f"código conferido em {achado[0]} {achado[1]}")
        else:
            it.update(cod=None, situacao="sem código na tabela da data-base — cotação ou composição própria"
                      + (f" (sugerido {cod}, não existe)" if cod else ""))
    return sug


# ---------------------------------------------------------------- apoio ao robô (cartão de início, 📎 SEI)
def premissas_do_modelo(xlsx):
    """O que não vem do desenho, lido do RESUMO da planilha-modelo: distâncias de transporte e bocas de lobo
    (quadros "DISTÂNCIAS DE TRANSPORTE" e "BOCA DE LOBO" das planilhas da GERCON)."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    rs = aba(wb, "RESUMO")
    out = []
    for row in (rs.iter_rows() if rs else []):
        for c in row:
            t = norm_rotulo(c.value)
            if not (t.startswith("distancias de transporte") or t.startswith("boca de lobo")):
                continue
            dt = t.startswith("dist")
            for r in range(c.row + 1, c.row + 8):
                rot, v = rs.cell(r, c.column).value, rs.cell(r, c.column + 1).value
                if not isinstance(rot, str) or not rot.strip():
                    break
                if isinstance(v, (int, float)) and norm_rotulo(rot) != "local":
                    nome = rot.strip().lower()
                    out.append((f"DT {nome} (km)" if dt else f"Boca de lobo {nome} (un)", v))
    return out or [tuple(x) for x in _do_resultado(xlsx, "premissas") or []]   # revisão: valores do R anterior


def _entradas(xlsx):
    wb = openpyxl.load_workbook(xlsx)
    return {(ws.title, c.coordinate): c.value for ws in wb.worksheets if norm_rotulo(ws.title).startswith("l.")
            for row in ws.iter_rows() for c in row if c.value is not None and not formula(c.value)}


ERROS_EXCEL = ("#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NULL!", "#NUM!")


def _area_impressao(ws):
    """Células da área de impressão da aba (vazia = a aba não sai no PDF)."""
    from openpyxl.utils.cell import range_boundaries
    for faixa in str(ws.print_area or "").split(","):
        faixa = faixa.rsplit("!", 1)[-1].replace("$", "").strip()
        if not faixa:
            continue
        c1, r1, c2, r2 = range_boundaries(faixa)
        yield from ((r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))


def _vinculos(xlsx):
    """Destinos dos vínculos externos (tabelas de preço e outras planilhas) gravados no xlsx."""
    with zipfile.ZipFile(xlsx) as z:
        return [unquote(m) for n in z.namelist() if re.match(r"xl/externalLinks/_rels/externalLink\d+\.xml\.rels$", n)
                for m in re.findall(r'Target="([^"]+)"', z.read(n).decode("utf-8", "replace"))]


def _meses_tabela(alvos):
    """{fonte: {AAAA_MM}} dos vínculos com '40_Tabelas Atuais/<fonte>/...'."""
    out = {}
    for a in alvos:
        if "40_Tabelas Atuais/" in a:
            fonte, resto = (a.split("40_Tabelas Atuais/", 1)[1].split("/", 1) + [""])[:2]
            for m in re.findall(r"(20\d\d)_(\d\d)", resto)[:1]:
                out.setdefault(fonte, set()).add("_".join(m))
    return out


def _texto_data_base(xlsx):
    c = _rotulo(aba(openpyxl.load_workbook(xlsx, data_only=True), "RESUMO"), "data base")
    return str(c.value) if c else ""


def _conferir_memoria(x_mem, calc_mem, x_one, calc_one):
    """Anexo VIII: nenhum erro (#REF!, #NAME?, #VALUE!…) na área de impressão, nem na fórmula nem no valor
    recalculado; data-base e vínculos de tabela iguais aos do Anexo V onerado; sem vínculo com planilha de outro
    processo. Devolve as mensagens de erro."""
    import sei_orcamento
    msgs = []
    wf, wv = openpyxl.load_workbook(x_mem), openpyxl.load_workbook(calc_mem, data_only=True)
    for ws in wf.worksheets:
        if ws.title in TITULOS_EXTRAS or ws.sheet_state != "visible":
            continue
        ruins = [ws.cell(r, c).coordinate for r, c in _area_impressao(ws)
                 if any(e in str(ws.cell(r, c).value or "") for e in ERROS_EXCEL)
                 or ws.title in wv.sheetnames and str(wv[ws.title].cell(r, c).value or "") in ERROS_EXCEL]
        if ruins:
            msgs.append(f"Anexo VIII, aba {ws.title.strip()}: {len(ruins)} células com erro (#REF! ou parecido) na "
                        f"área de impressão ({', '.join(ruins[:6])}{'…' if len(ruins) > 6 else ''})")
    db_m, db_o = _texto_data_base(calc_mem), _texto_data_base(calc_one)
    if sei_orcamento.declarados_do_texto(db_m) != sei_orcamento.declarados_do_texto(db_o):
        msgs.append(f"Anexo VIII com data-base diferente do Anexo V: memória \"{db_m.strip()}\", orçamento "
                    f"\"{db_o.strip()}\"")
    v_m, v_o = _vinculos(x_mem), _vinculos(x_one)
    mm, mo = _meses_tabela(v_m), _meses_tabela(v_o)
    for fonte in sorted(set(mm) & set(mo)):
        if mm[fonte] != mo[fonte]:
            msgs.append(f"Anexo VIII vinculado a {fonte} {', '.join(sorted(mm[fonte]))}; o Anexo V usa "
                        f"{', '.join(sorted(mo[fonte]))}")
    for a in v_m:
        if "40_Tabelas Atuais/" not in a and a not in v_o:
            msgs.append(f"Anexo VIII vinculado a planilha de fora das tabelas (outro processo?): {Path(a).name}")
    return msgs


def conferir_final(planilhas):
    """Conferência da versão que vai ao SEI (as planilhas aprovadas): erros da conferência no onerado e no
    desonerado recalculados, a memória (Anexo VIII) sem #REF! e na data-base do Anexo V, e as entradas das abas de
    levantamento iguais nos três arquivos. "mensagens" explica cada erro da memória."""
    import sei_orcamento
    erros, msgs = 0, []
    with tempfile.TemporaryDirectory(dir=Path(planilhas["onerado"]).parent) as tmp:
        x, calc = {}, {}
        for papel in PAPEIS:
            x[papel] = _para_xlsx_modelo(planilhas[papel], tmp)
            copia, _ = copia_com_tabelas_locais(x[papel], Path(tmp) / f"c_{papel}.xlsx")
            calc[papel] = recalcular(copia)
            if papel != "memoria":
                conf = sei_orcamento.conferir(calc[papel])
                erros += sum(1 for a in conf.get("achados", []) if a.get("nivel") == "erro")
        msgs = _conferir_memoria(x["memoria"], calc["memoria"], x["onerado"], calc["onerado"])
        ent = [_entradas(x[p]) for p in PAPEIS]
    return {"erros": erros + len(msgs), "coerentes": ent[0] == ent[1] == ent[2], "mensagens": msgs}
