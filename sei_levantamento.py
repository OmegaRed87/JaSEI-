"""Levantamento de quantidades a partir do projeto (GERCON): lê os quadros do projetista, mede no DWG/PDF e
cruza os dois. Toda quantidade sai com a origem (arquivo, aba/camada, linha/trecho)."""
import contextlib
import re
import unicodedata
from pathlib import Path

import openpyxl


def norm_rotulo(v):
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def numero(v):
    """Primeiro número de uma célula: 72.57, "72,57", "9 (Duplicada)" → 9.0; None se não houver."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v)
    if re.search(r"\d,\d", s):                         # "1.234,56": o ponto é milhar quando há vírgula decimal
        s = re.sub(r"\.(?=\d{3}\b)", "", s)
    m = re.search(r"(?:^\s*-)?\d+(?:[.,]\d+)?", s)      # sinal só no início ("PV-12" → 12)
    return float(m[0].replace(",", ".")) if m else None


def achar_colunas(ws, rotulos, max_linhas=30):
    """Linha do cabeçalho e coluna (1-based) de cada chave. rotulos = {chave: (prefixos normalizados, ...)}.
    O cabeçalho é a linha com mais chaves achadas; chaves que só aparecem nas 2 linhas seguintes também valem."""
    achados = {}
    for row in ws.iter_rows(min_row=1, max_row=max_linhas):
        for c in row:
            t = norm_rotulo(c.value)
            if not t:
                continue
            for k, pref in rotulos.items():
                if any(t.startswith(p) for p in pref):
                    achados.setdefault(c.row, {}).setdefault(k, c.column)
    if not achados:
        return None, {}
    linha = max(achados, key=lambda r: len(achados[r]))
    cols = dict(achados[linha])
    for r in (linha - 1, linha + 1, linha + 2):
        for k, c in achados.get(r, {}).items():
            cols.setdefault(k, c)
    return linha, cols


def _col_com_numero(ws, c, linhas, largura=3):
    """Cabeçalho mesclado: o dado pode estar algumas colunas à direita do rótulo (SEÇÃO em V, valor em X)."""
    for k in range(c, c + largura + 1):
        if any(numero(ws.cell(r, k).value) is not None for r in linhas):
            return k
    return c


ROT_GAP = {"trecho": ("trecho",), "logradouro": ("logradouro",), "material": ("material",),
           "comp": ("comp",), "prof": ("profundid",), "secao": ("secao",), "classe": ("classificacao",)}


def _secao(v):
    """"3x0,90" → (0.9, "tripla"); 0.6 → (0.6, "simples"); "2xØ800mm" → (0.8, "dupla")."""
    s = norm_rotulo(v)
    m = re.match(r"(\d)\s*x\s*", s)
    tipo = {"1": "simples", "2": "dupla", "3": "tripla"}.get(m[1], "multipla") if m else "simples"
    if "dupla" in s:
        tipo = "dupla"
    val = numero(s[m.end():] if m else s)
    if val is not None and val > 10:                    # em mm
        val = val / 1000
    return val, tipo


def _secao_linha(ws, r, c, largura=3):
    """Seção do trecho a partir da coluna do rótulo SEÇÃO: texto "3x0,90", ou nº de tubos numa coluna e o
    diâmetro noutra (João Leite rede 1: V = 3, X = 0,90)."""
    vals = [ws.cell(r, k).value for k in range(c, c + largura + 1)]
    for v in vals:
        if isinstance(v, str) and re.search(r"\d", v):
            return _secao(v)
    nums = [float(v) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if len(nums) >= 2 and nums[0] in (2, 3, 4):
        return _secao(f"{int(nums[0])}x{nums[1]}")
    return _secao(nums[0]) if nums else (None, "simples")


def _aba_gap(wb):
    for ws in wb.worksheets:
        _, cols = achar_colunas(ws, ROT_GAP)
        if {"trecho", "comp", "secao"} <= set(cols):
            return ws, cols
    return None, {}


def ler_notas_gap(xlsx):
    xlsx = Path(xlsx)
    wb = openpyxl.load_workbook(xlsx, data_only=True, read_only=False)
    ws, cols = _aba_gap(wb)
    if not ws:
        return []
    linha, _ = achar_colunas(ws, ROT_GAP)
    c_tr = cols["trecho"]
    dados = [r for r in range(linha + 1, ws.max_row + 1)
             if norm_rotulo(ws.cell(r, c_tr).value) in ("pv", "bl", "cx", "el", "e.l.")
             and numero(ws.cell(r, cols["comp"]).value)]
    c_comp = _col_com_numero(ws, cols["comp"], dados)
    c_prof = cols.get("prof")
    rede, out = "", []
    log = cols.get("logradouro", 6)
    for r in range(linha + 1, ws.max_row + 1):
        m = re.match(r"rede\s*(\w+)", norm_rotulo(ws.cell(r, log).value))
        if m and r not in dados:
            rede = m[1]
            continue
        if r not in dados:
            continue
        cel = lambda c: ws.cell(r, c).value if c else None
        a, b = cel(c_tr), cel(c_tr + 1)
        d, e = cel(c_tr + 3), cel(c_tr + 4)
        secao, tipo = _secao_linha(ws, r, cols["secao"])
        out.append({"rede": rede, "de": f"{a or ''} {b or ''}".strip(), "para": f"{d or ''} {e or ''}".strip(),
                    "logradouro": str(cel(log) or "").strip(), "comp": numero(cel(c_comp)), "secao": secao,
                    "tipo": tipo, "classe": str(cel(cols.get("classe")) or "").strip(),
                    "material": str(cel(cols.get("material")) or "").strip(),
                    "prof_mont": numero(cel(c_prof)), "prof_jus": numero(cel(c_prof + 1 if c_prof else None)),
                    "origem": f"{xlsx.name}, aba {ws.title}, linha {r}"})
    return out


def ler_resumo_gap(xlsx):
    """Totais de comprimento por seção no quadro-resumo do projetista (aba "Resumos"): {seção: total}, com os
    logradouros em "_logradouros". Lê a 1ª tabela "LOGRADOURO | <seções...>" achada."""
    wb = openpyxl.load_workbook(Path(xlsx), data_only=True)
    ws = next((w for w in wb.worksheets if norm_rotulo(w.title).startswith("resumo")), None)
    if not ws:
        return {}
    for row in ws.iter_rows(max_row=40):
        for c in row:
            if norm_rotulo(c.value) != "logradouro":
                continue
            secoes = {}
            k = c.column + 1
            while _secao(ws.cell(c.row, k).value)[0] is not None:     # "3x0,90" → 0,90 (não 3)
                secoes[k] = _secao(ws.cell(c.row, k).value)[0]
                k += 1
            if not secoes:
                continue
            tot, logs = {}, []
            for r in range(c.row + 1, ws.max_row + 1):
                nome = ws.cell(r, c.column).value
                if not nome or "total" in norm_rotulo(nome):
                    break
                logs.append(str(nome).strip())
                for col, s in secoes.items():
                    tot[s] = tot.get(s, 0) + (numero(ws.cell(r, col).value) or 0)
            tot["_logradouros"] = logs
            return tot
    return {}


ROT_PAV = {"local": ("localizacao",), "largura": ("largura da pista", "largura util", "largura"),
           "comp": ("comprimento", "comp"), "area": ("area",), "caimento": ("abaulamento", "caimento"),
           "inicio": ("inicio",), "fim": ("fim",), "tubo": ("tubo", "diametro")}


def ler_nota_pav(xlsx):
    xlsx = Path(xlsx)
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    out = []
    for ws in wb.worksheets:
        linha, cols = achar_colunas(ws, ROT_PAV)
        if not {"comp", "largura"} <= set(cols):
            continue
        for r in range(linha + 1, ws.max_row + 1):
            cel = lambda k: ws.cell(r, cols[k]).value if k in cols else None
            comp = numero(cel("comp"))
            if any(norm_rotulo(ws.cell(r, k).value).startswith("total") for k in range(1, min(ws.max_column, 8) + 1)):
                continue                                        # linha TOTAL não entra na soma
            if not comp or not cel("local") and not numero(cel("largura")):
                continue
            out.append({"local": str(cel("local") or "").strip(), "largura": numero(cel("largura")), "comp": comp,
                        "area": numero(cel("area")), "caimento": str(cel("caimento") or "").strip(),
                        "inicio": str(cel("inicio") or "").strip(), "fim": str(cel("fim") or "").strip(),
                        "recomposicao": "tubo" in cols,          # nota de recomposição de vala (Ø tubo, corte)
                        "origem": f"{xlsx.name}, aba {ws.title}, linha {r}"})
    return out


# ---------------------------------------------------------------- medição no DWG / PDF
import json  # noqa: E402
import math  # noqa: E402

CAMADAS_PADRAO = Path(__file__).parent / "modelos" / "gercon" / "camadas_cad.json"
RE_ROTULO = re.compile(r"(?:(\d+[.,]\d+)\s*m\s*-\s*)?(?:(\d)\s*x\s*)?[Ø∅]\s*(?:(\d)\s*x\s*)?(\d+)\s*mm", re.I)
PERFIL = ("F-VT",)                                      # camadas dos perfis longitudinais (escala vertical própria)


def camadas_cad():
    try:
        return json.loads(CAMADAS_PADRAO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"rede": ["GAP", "DRENAGEM", "REDE"], "pv": ["PV"], "boca_lobo": ["BL", "BOCA"],
                "pavimento": ["ASFALTO", "PAVIMENTO"]}


def _da_camada(e, nomes):
    c = (e.get("cam") or "").upper()
    return not c.startswith(PERFIL) and any(c == n.upper() or c.startswith(n.upper() + "-") or c.startswith(n.upper() + "_")
                                            for n in nomes)


def _pts(e):
    if e["t"] == "LINE":
        return [p for p in (e.get("p1"), e.get("p2")) if p]
    if e["t"] == "PLINE":
        return e.get("pts") or []
    return [p for p in (e.get("c") or e.get("p"),) if p]


def _caixa_perfil(ents):
    pts = [p for e in ents if (e.get("cam") or "").upper().startswith(PERFIL) for p in _pts(e)]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _dentro(pts, cx):
    return cx and pts and all(cx[0] <= x <= cx[2] and cx[1] <= y <= cx[3] for x, y in pts)


def rotulos_de_texto(txt, pos=None, origem=""):
    out = []
    for m in RE_ROTULO.finditer(txt or ""):
        n = m[2] or m[3] or "1"
        out.append({"comp": float(m[1].replace(",", ".")) if m[1] else None, "secao": int(m[4]) / 1000,
                    "tipo": {"1": "simples", "2": "dupla", "3": "tripla"}.get(n, "multipla"),
                    "texto": m[0], "pos": pos, "origem": origem})
    return out


def medir_gap(des, camadas, nome_arquivo):
    from sei_dwg import comprimento
    ents = [e for e in des.get("ents", []) if e.get("esp") == "modelo"]
    perfil = _caixa_perfil(ents)
    rotulos, redes, pvs = [], [], []
    for e in ents:
        if e["t"] == "TEXT":
            if not _dentro([e["p"]] if e.get("p") else [], perfil):
                rotulos += rotulos_de_texto(e.get("txt"), e.get("p"), f"DWG {nome_arquivo}, camada {e.get('cam')}")
        elif e["t"] in ("LINE", "PLINE", "ARC") and _da_camada(e, camadas.get("rede", [])):
            if not _dentro(_pts(e), perfil):
                redes.append({"comp": comprimento(e), "camada": e.get("cam"), "pts": _pts(e)})
        elif e["t"] in ("CIRCLE", "INSERT") and _da_camada(e, camadas.get("pv", [])):
            c = e.get("c") or e.get("p")
            if c and not _dentro([c], perfil) and all(math.dist(c, q) > 0.5 for q in pvs):
                pvs.append(c)
    bl = sum(1 for e in ents if e["t"] in ("INSERT", "CIRCLE", "PLINE") and _da_camada(e, camadas.get("boca_lobo", [])))
    return {"rotulos": rotulos, "redes_medidas": redes, "pv": len(pvs), "boca_lobo": bl,
            "origem": f"DWG {nome_arquivo}"}


def _dist_segmento(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def casar_rotulos(medida):
    out = []
    for r in medida.get("rotulos", []):
        perto = None
        if r.get("pos"):
            dist = lambda rede: min((_dist_segmento(r["pos"], a, b) for a, b in zip(rede["pts"], rede["pts"][1:])),
                                    default=math.inf)
            perto = min(medida.get("redes_medidas", []), key=dist, default=None)
        out.append({"comp_rotulo": r["comp"], "comp_medido": perto["comp"] if perto else None,
                    "secao": r["secao"], "tipo": r["tipo"], "texto": r["texto"],
                    "origem": r["origem"] + (f"; medido na camada {perto['camada']}" if perto else "")})
    return out


RE_ESTACA = re.compile(r"EST\.?\s*(\d+)\s*\+\s*(\d+(?:[.,]\d+)?)", re.I)
RE_TRAFEGO = re.compile(r"TR[AÁ]FEGO\s+(MUITO LEVE|LEVE|M[EÉ]DIO|PESADO)", re.I)


def eixos_pav(ents, nome_arquivo):
    """Eixos do projeto de pavimentação pelos perfis longitudinais: título "PERFIL <rua>" e as estacas (PIV=EST.a+b)
    logo abaixo dele; início/fim = menor/maior estaca, em metros (estaca × 20 + resto)."""
    txt = [e for e in ents if e["t"] == "TEXT" and e.get("p")]
    titulos = [e for e in txt if norm_rotulo(e["txt"]).startswith("perfil ")]
    est = {}
    for e in txt:
        if not (e.get("cam") or "").upper().startswith(PERFIL) or e in titulos:
            continue
        acima = [t for t in titulos if t["p"][1] > e["p"][1]]
        for m in RE_ESTACA.finditer(e["txt"]) if acima else ():
            t = min(acima, key=lambda t: t["p"][1] - e["p"][1])
            est.setdefault(t["txt"].strip(), []).append(int(m[1]) * 20 + float(m[2].replace(",", ".")))
    return [{"nome": re.sub(r"(?i)^perfil\s+", "", t), "inicio": min(v), "final": max(v),
             "origem": f"DWG {nome_arquivo}, perfil \"{t}\" (estacas PIV)"} for t, v in est.items()]


def medir_pav(des, camadas, nome_arquivo):
    from sei_dwg import area_poligono
    ents = [e for e in des.get("ents", []) if e.get("esp", "modelo") == "modelo"]
    areas = [{"area": area_poligono(e["pts"]), "camada": e.get("cam"), "pos": e["pts"][0]}
             for e in ents if e["t"] == "PLINE" and e.get("fechada") and _da_camada(e, camadas.get("pavimento", []))]
    traf = next((m[1].lower() for e in ents if e["t"] == "TEXT" for m in [RE_TRAFEGO.search(e.get("txt") or "")] if m),
                None)
    return {"areas": areas, "eixos": eixos_pav(ents, nome_arquivo), "trafego": traf, "origem": f"DWG {nome_arquivo}"}


def medir_pdf(pdf):
    import pymupdf
    pdf = Path(pdf)
    rot = []
    with pymupdf.open(pdf) as doc:
        for i, pg in enumerate(doc, 1):
            rot += rotulos_de_texto(pg.get_text(), None, f"PDF {pdf.name}, pág. {i} — lido em PDF, conferir")
    return {"rotulos": rot, "origem": f"PDF {pdf.name}"}


def medir_dwg(arq, camadas=None):
    arq = Path(arq)
    try:
        import sei_dwg
        des = sei_dwg.do_json(arq) if arq.suffix.lower() == ".dwg" else sei_dwg.do_dxf(arq)
    except Exception as e:                              # LibreDWG falhou: o levantamento segue com o quadro
        return {"erro": f"{arq.name}: {e}"}
    cam = camadas or camadas_cad()
    gap = medir_gap(des, cam, arq.name)
    gap["casados"] = casar_rotulos(gap)
    return {"gap": gap, "pav": medir_pav(des, cam, arq.name), "arquivo": arq.name}


# ---------------------------------------------------------------- cruzamento robô × projetista
import hashlib  # noqa: E402
import statistics  # noqa: E402

TOLERANCIA = (0.02, 1)                                  # 2 %, ou 1 unidade em contagens


def diverge(a, b, contagem=False):
    if a is None or b is None:
        return False
    if contagem:
        return abs(a - b) > TOLERANCIA[1]
    return abs(a - b) > TOLERANCIA[0] * max(abs(a), abs(b))


def _div(item, robo, proj, onde, tipo):
    dif = None if robo is None or proj is None else round(robo - proj, 2)
    pct = None if dif is None or not proj else round(abs(dif) / proj * 100, 1)
    return {"item": item, "robo": robo, "projetista": proj, "dif": dif, "dif_pct": pct, "onde": onde, "tipo": tipo}


def _nome(t):
    return f"Trecho {t['de']}–{t['para']} (Ø{t['secao']:.2f})".replace(".", ",") if t.get("secao") else \
        f"Trecho {t['de']}–{t['para']}"


def cruzar_gap(notas, dwg, resumo):
    out = []
    casados = (dwg or {}).get("casados") or []
    livres = list(range(len(notas)))
    so_diam = [c for c in casados if c.get("comp_rotulo") is None]
    casados = [c for c in casados if c.get("comp_rotulo") is not None]
    if so_diam:                                         # desenho só com "Ø600mm": confere quantos trechos por seção
        for s in sorted({c["secao"] for c in so_diam} | {t.get("secao") for t in notas if t.get("secao")}):
            n_d = sum(1 for c in so_diam if c["secao"] == s)
            n_q = sum(1 for t in notas if t.get("secao") == s)
            if diverge(n_d, n_q, contagem=True):
                out.append(_div(f"Nº de trechos Ø{s:.2f}".replace(".", ","), n_d, n_q,
                                f"{so_diam[0]['origem']}; {notas[0]['origem'] if notas else 'quadro'}", "contagem — conferir"))
    for c in casados:
        rot = c["comp_rotulo"]
        mesma = [i for i in livres if notas[i].get("secao") == c["secao"] and notas[i]["comp"]
                 and abs(notas[i]["comp"] - rot) <= 0.10 * rot]
        outra = [i for i in livres if notas[i]["comp"] and not diverge(notas[i]["comp"], rot)]
        if mesma:
            i = min(mesma, key=lambda k: abs(notas[k]["comp"] - rot))
            livres.remove(i)
            if diverge(rot, notas[i]["comp"]):
                out.append(_div(_nome(notas[i]), rot, notas[i]["comp"], f"{c['origem']}; {notas[i]['origem']}",
                                "comprimento"))
        elif outra:
            i = outra[0]
            livres.remove(i)
            out.append(_div(_nome(notas[i]) + f" — desenho Ø{c['secao']:.2f}".replace(".", ","), c["secao"],
                            notas[i]["secao"], f"{c['origem']}; {notas[i]['origem']}", "seção"))
        else:
            out.append(_div(f"Rótulo \"{c['texto']}\"", rot, None, c["origem"], "só no desenho"))
    if casados:
        for i in livres:
            out.append(_div(_nome(notas[i]), None, notas[i]["comp"], notas[i]["origem"], "só no quadro"))
    medidos = [c for c in casados if c.get("comp_medido")]
    if len(medidos) >= 3:                               # tubo desenhado de borda a borda do PV: recuo típico
        recuo = statistics.median(c["comp_rotulo"] - c["comp_medido"] for c in medidos)
        for c in medidos:
            if abs(c["comp_rotulo"] - c["comp_medido"] - recuo) > max(TOLERANCIA[0] * c["comp_rotulo"], 1):
                out.append(_div(f"Rótulo \"{c['texto']}\": linha desenhada mede {c['comp_medido']:.2f} m "
                                f"(recuo típico {recuo:.2f} m)".replace(".", ","), round(c["comp_medido"], 2),
                                c["comp_rotulo"], c["origem"], "geometria — conferir"))
    if resumo:
        somas = {}
        for t in notas:
            somas[t.get("secao")] = somas.get(t.get("secao"), 0) + (t["comp"] or 0)
        logs = ", ".join(resumo.get("_logradouros") or [])
        for s, tot in resumo.items():
            if s != "_logradouros" and diverge(round(somas.get(s, 0), 2), tot):
                out.append(_div(f"Quadro-resumo Ø{s:.2f} não bate com a planilha de cálculo".replace(".", ","),
                                round(somas.get(s, 0), 2), round(tot, 2),
                                f"aba Resumos (logradouros: {logs})", "resumo"))
    return out


def _sha(arq):
    return hashlib.sha256(Path(arq).read_bytes()).hexdigest()


def _grupo(nome):
    m = re.search(r"rede\s*0*(\d+)", norm_rotulo(nome))
    return m[1] if m else ""


@contextlib.contextmanager
def _para_xlsx(arq):
    """xlsx para ler; .xls/.xlsm são convertidos numa pasta temporária que some ao sair (o soffice deixa o
    perfil .lo_perfil de dezenas de MB em /tmp, que é RAM)."""
    if arq.suffix.lower() == ".xlsx":
        yield arq
        return
    import tempfile
    import sei_orcamento
    with tempfile.TemporaryDirectory(prefix="lev_") as tmp:
        yield Path(sei_orcamento.para_xlsx(arq, Path(tmp)))


RE_REV = re.compile(r"(?<![a-z])rev(?:isao)?\.?\s*0*(\d+)|(?<![a-z0-9])r\.?0*(\d+)(?![\d])")


def revisao_do_desenho(nome):
    m = RE_REV.search(norm_rotulo(nome).replace("_", " "))
    return f"{int(m[1] or m[2]):02d}" if m else None


def so_ultima_revisao(arquivos):
    """Mesmo arquivo em várias revisões (rev 02, rev 03): fica só a mais nova. Devolve (ficam, descartados)."""
    por_base = {}
    for a in map(Path, arquivos):
        base = (RE_REV.sub("", norm_rotulo(a.stem).replace("_", " ")).strip(" -_"), a.suffix.lower())
        rev = int(revisao_do_desenho(a.name) or -1)
        por_base.setdefault(base, []).append((rev, a))
    ficam, fora = [], []
    for lista in por_base.values():
        lista.sort(key=lambda x: x[0])
        ficam.append(lista[-1][1])
        fora += [a for _, a in lista[:-1]]
    return [a for a in map(Path, arquivos) if a in ficam], fora


def levantamento(arquivos):
    grupos, pav, pav_areas, arqs, erros, perfis = {}, [], [], [], [], []
    arquivos, descartados = so_ultima_revisao(arquivos)
    for a in arquivos:
        ext = a.suffix.lower()
        g = grupos.setdefault(_grupo(a.name), {"notas": [], "resumo": {}, "casados": [], "medido": False})
        tipo = None
        if ext in (".dwg", ".dxf"):
            m = medir_dwg(a)
            if "erro" in m:
                erros.append(m["erro"])
            else:
                g["casados"] += m["gap"].get("casados") or []
                g["medido"] = g["medido"] or bool(m["gap"].get("casados"))
                pav_areas += m["pav"].get("areas") or []
                perfis.append(("pav" not in norm_rotulo(a.name), not m["pav"].get("eixos"), m["pav"]))
            tipo = "DWG"
        elif ext == ".pdf":
            m = medir_pdf(a)
            g["casados"] += [{"comp_rotulo": r["comp"], "comp_medido": None, "secao": r["secao"], "tipo": r["tipo"],
                              "texto": r["texto"], "origem": r["origem"]} for r in m["rotulos"]]
            g["medido"] = g["medido"] or bool(m["rotulos"])
            tipo = "PDF"
        elif ext in (".xls", ".xlsx", ".xlsm"):
            with _para_xlsx(a) as x:
                notas = ler_notas_gap(x)
                if notas:
                    for t in notas:
                        t["origem"] = t["origem"].replace(x.name, a.name)
                    g["notas"] += notas
                    g["resumo"] = ler_resumo_gap(x)
                    tipo = "quadro GAP"
                else:
                    p = ler_nota_pav(x)
                    pav += p
                    tipo = "nota PAV" if p else None
        if tipo:
            arqs.append({"nome": a.name, "sha256": _sha(a), "tipo": tipo})
    perfis.sort(key=lambda x: x[:2])                    # eixos do DWG de pavimentação antes dos perfis da drenagem
    eixos = perfis[0][2].get("eixos") or [] if perfis else []
    trafego = next((x[2]["trafego"] for x in perfis if x[2].get("trafego")), None)
    trechos, div, sem = [], [], []
    for k, g in sorted(grupos.items()):
        trechos += g["notas"]
        div += cruzar_gap(g["notas"], {"casados": g["casados"]} if g["casados"] else None, g["resumo"] or None)
        if g["notas"] and not g["medido"]:
            sem.append(f"GAP{' rede ' + k if k else ''}: sem medida própria — usado o quadro do projetista")
    if pav and not pav_areas:
        sem.append("PAV: sem área medida no desenho — usada a nota do projetista")
    return {"gap": {"trechos": trechos}, "pav": {"trechos": pav, "areas": pav_areas, "eixos": eixos,
                                                                "trafego": trafego}, "divergencias": div,
            "sem_medida": sem, "erros": erros, "arquivos": arqs, "descartados": [a.name for a in descartados]}
