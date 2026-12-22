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
           "comp": ("comp",), "prof": ("profundid",), "secao": ("secao",), "classe": ("classificacao",),
           "bl": ("b.l",), "vol_esc": ("volume de escavacao",), "vol_reat": ("volume de reaterro",)}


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
        if (isinstance(v, str) and re.search(r"\d", v)      # "PA1" é a classe do tubo, não o diâmetro
                and not re.fullmatch(r"(?:ca\W*)?p[abse]\W*\d", norm_rotulo(v).strip())):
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
    c_sec = cols["secao"]
    fim_sec = min((c for c in cols.values() if c > c_sec), default=c_sec + 4)
    dados = [r for r in range(linha + 1, ws.max_row + 1)
             if norm_rotulo(ws.cell(r, c_tr).value) in ("pv", "bl", "cx", "el", "e.l.")]
    c_comp = _col_com_numero(ws, cols["comp"], dados)
    dados = [r for r in dados if numero(ws.cell(r, c_comp).value)]
    c_prof = cols.get("prof")
    c_escor = next((c.column for row in ws.iter_rows(max_row=30) for c in row
                    if norm_rotulo(c.value) == "escoramento"), None)   # m² de escoramento (só acima de 2 m)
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
        secao, tipo = _secao_linha(ws, r, c_sec, min(3, fim_sec - c_sec - 1))
        out.append({"rede": rede, "de": f"{a or ''} {b or ''}".strip(), "para": f"{d or ''} {e or ''}".strip(),
                    "logradouro": str(cel(log) or "").strip(), "comp": numero(cel(c_comp)), "secao": secao,
                    "tipo": tipo, "classe": str(cel(cols.get("classe")) or "").strip(),
                    "material": str(cel(cols.get("material")) or "").strip(),
                    "prof_mont": numero(cel(c_prof)), "prof_jus": numero(cel(c_prof + 1 if c_prof else None)),
                    "bl": numero(cel(cols.get("bl"))), "vol_esc": numero(cel(cols.get("vol_esc"))),
                    "vol_reat": numero(cel(cols.get("vol_reat"))),
                    "escoramento": (numero(cel(c_escor)) or 0) if c_escor else None,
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
           "inicio": ("inicio",), "fim": ("fim",), "tubo": ("tubo", "diametro"), "corte": ("largura do corte",)}


def ler_nota_pav(xlsx):
    xlsx = Path(xlsx)
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    out = []
    for ws in wb.worksheets:
        linha, cols = achar_colunas(ws, ROT_PAV)
        if not {"comp", "largura"} <= set(cols):
            continue
        cab = lambda k: " ".join(norm_rotulo(ws.cell(r, cols[k]).value) for r in range(max(1, linha - 1), linha + 3))
        if "corte" in cols and cols["largura"] == cols["corte"]:   # "largura do corte" à esquerda da largura da pista
            cols["largura"] = next((c.column for r in range(max(1, linha - 1), linha + 3) for c in ws[r]
                                    if norm_rotulo(c.value).startswith("largura") and c.column != cols["corte"]),
                                   cols["largura"])
        em_mm = {k for k in ("tubo", "corte") if k in cols and re.search(r"\bmm\b", cab(k))}
        ant = {}
        for r in range(linha + 1, ws.max_row + 1):
            cel = lambda k: ws.cell(r, cols[k]).value if k in cols else None
            comp = numero(cel("comp"))
            if any(norm_rotulo(ws.cell(r, k).value).startswith("total") for k in range(1, min(ws.max_column, 8) + 1)):
                continue                                        # linha TOTAL não entra na soma
            if not comp or not cel("local") and not numero(cel("largura")) and not numero(cel("tubo")):
                continue
            # 2026-11-09.10: linha sem logradouro nem largura (célula mesclada com a de cima) herda as da linha de cima
            local, largura = str(cel("local") or "").strip() or ant.get("local", ""), numero(cel("largura")) or ant.get("largura")
            ant = {"local": local, "largura": largura}
            # Ø e largura do corte em cm na nota; em mm pelo cabeçalho, ou Ø > 250 (não há tubo de 2,5 m)
            cm = lambda v, k: v / 1000 if v and (k in em_mm or k == "tubo" and v > 250) else v / 100 if v and v > 5 else v
            out.append({"local": local, "largura": largura, "comp": comp,
                        "tubo": cm(numero(cel("tubo")), "tubo"), "largura_corte": cm(numero(cel("corte")), "corte"),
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
                "pavimento": ["ASFALTO", "PAVIMENTO"], "bloco_pv": ["COTAS_PV"], "chamada_pv": ["Cotas GAP"],
                "cores_projeto": [1, 6], "pav_rec": ["Pav-Rec"]}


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


def _caixa_perfil(ents, folga=5):
    """Uma caixa por perfil: as entidades F-VT a até 2 × folga umas das outras formam um grupo. Uma caixa só em volta
    de todos os perfis cobria a planta quando eles ficavam em lados opostos dela."""
    cxs = []
    for e in ents:
        pts = _pts(e) if (e.get("cam") or "").upper().startswith(PERFIL) else []
        if not pts:
            continue
        b = [min(p[0] for p in pts) - folga, min(p[1] for p in pts) - folga,
             max(p[0] for p in pts) + folga, max(p[1] for p in pts) + folga]
        while toca := [c for c in cxs if c[0] <= b[2] and b[0] <= c[2] and c[1] <= b[3] and b[1] <= c[3]]:
            for c in toca:
                cxs.remove(c)
            b = [min(c[0] for c in toca + [b]), min(c[1] for c in toca + [b]),
                 max(c[2] for c in toca + [b]), max(c[3] for c in toca + [b])]
        cxs.append(b)
    return [(c[0] + folga, c[1] + folga, c[2] - folga, c[3] - folga) for c in cxs]


def _dentro(pts, cxs):
    return pts and any(all(cx[0] <= x <= cx[2] and cx[1] <= y <= cx[3] for x, y in pts) for cx in cxs or [])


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
    est, duvida = {}, set()
    for e in txt:
        if not (e.get("cam") or "").upper().startswith(PERFIL) or e in titulos:
            continue
        acima = [t for t in titulos if t["p"][1] > e["p"][1]]
        if not acima:
            continue
        # a linha de títulos mais perto acima (perfis empilhados, LD/LE); na mesma linha (lado a lado), o mais perto em X
        dy = min(t["p"][1] - e["p"][1] for t in acima)
        linha = sorted((t for t in acima if t["p"][1] - e["p"][1] <= dy + 5), key=lambda t: abs(t["p"][0] - e["p"][0]))
        t = linha[0]
        ambiguo = len(linha) > 1 and abs(linha[1]["p"][0] - e["p"][0]) - abs(t["p"][0] - e["p"][0]) < \
            0.2 * abs(linha[1]["p"][0] - e["p"][0])
        for m in RE_ESTACA.finditer(e["txt"]):
            est.setdefault(t["txt"].strip(), []).append(int(m[1]) * 20 + float(m[2].replace(",", ".")))
            duvida |= {t["txt"].strip()} if ambiguo else set()
    return [{"nome": re.sub(r"(?i)^perfil\s+", "", t), "inicio": min(v), "final": max(v),
             "origem": f"DWG {nome_arquivo}, perfil \"{t}\" (estacas PIV)"}
            | ({"aviso": f"L. PAV: estacas do perfil \"{t}\" ({nome_arquivo}) ficam a distância parecida de dois títulos "
                         f"de perfil — conferir início e fim do eixo"} if t in duvida else {})
            for t, v in est.items()]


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


RE_TRECHO_PDF = re.compile(r"^\s*PV\s*([\w.]+)\s*-?\s*(PV\s*[\w.]+|EXIS\.|E\.L\.)\s+(.+?)\s+(\d+,\d{3})\s+(\d+,\d{3})\s+"
                           r"([A-Z]{2,}(?:\s+[A-Z]{2,})?)\s+(\d.*)$")


def _linha_quadro_pdf(linha):
    """Linha do quadro de trechos impresso no PDF (planilha de cálculo da GAP): PV a - PV b, logradouro, cotas,
    material, comp., cotas corrigidas, profundidades, tp, tc, i, área, contrib., vazão, seção, decliv., h/D, veloc.,
    B.L, classe, volumes de escavação e reaterro, degrau. Devolve o trecho ou None."""
    m = RE_TRECHO_PDF.match(linha)
    if not m:
        return None
    t = re.sub(r"\b(\d)\s*x\s+", r"\1x", m[7]).split()
    if len(t) < 16 or numero(t[0]) is None:
        return None
    secao, tipo = _secao(t[11])
    resto = t[15:]
    classe = next((x for x in resto if re.match(r"P[AS]\d", x)), "")
    bl = numero(resto[0]) if resto and re.fullmatch(r"\d+", resto[0]) else None
    vols = [numero(x) for x in resto[1 if bl is not None else 0:] if re.fullmatch(r"\d+,\d+", x)]
    return {"de": f"PV {m[1]}", "para": re.sub(r"\s+", " ", m[2]), "logradouro": m[3].strip(), "comp": numero(t[0]),
            "secao": secao, "tipo": tipo, "classe": classe, "material": m[6].split()[0],
            "prof_mont": numero(t[3]), "prof_jus": numero(t[4]), "bl": bl,
            "vol_esc": vols[0] if len(vols) == 3 else None, "vol_reat": vols[1] if len(vols) == 3 else None,
            "escoramento": None}


def ler_quadros_pdf(pdf):
    """Quadros de trechos da GAP impressos num PDF (memorial/projeto básico): [[trecho, ...] por página]."""
    import subprocess
    pdf = Path(pdf)
    try:
        txt = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True,
                             timeout=300).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    quadros = []
    for i, pg in enumerate(txt.split("\f"), 1):
        q = []
        for linha in pg.splitlines():
            t = _linha_quadro_pdf(linha)
            if t:
                t["origem"] = f"PDF {pdf.name} (pág. {i}), quadro de trechos {t['de']}–{t['para']}"
                q.append(t)
        if len(q) >= 2:
            quadros.append(q)
    return quadros


def _modelo_em_metros(des):
    """Converte o desenho feito em mm ou cm. 2026-12-22 (auditoria): a unidade declarada erra muito (38 de 158 desenhos
    do acervo estão em metros UTM com pé, mm ou polegada, o padrão do modelo do CAD). Por isso UTM vale metro, pé e
    polegada são ignorados e mm/cm só valem se o desenho convertido tiver tamanho de obra."""
    from sei_dwg import faixa
    fator = {4: 0.001, 5: 0.01}.get(des.get("unid", 0))
    if fator is None:
        return
    modelo = [e for e in des["ents"] if e.get("esp") == "modelo"]
    pts = [p for e in modelo for p in (e.get("pts") or _pts(e)) if p]
    fx, fy = faixa([p[0] for p in pts]), faixa([p[1] for p in pts])
    if not fx or not fy or (100_000 < fx[0] < 900_000 and 7_000_000 < fy[0] < 10_000_000):
        return
    if max(fx[1] - fx[0], fy[1] - fy[0]) * fator < 9.9:
        return

    def ponto(p):
        return (p[0] * fator, p[1] * fator) if p else p

    for e in modelo:
        for k in ("p1", "p2", "c", "p"):
            if e.get(k):
                e[k] = ponto(e[k])
        if e.get("pts"):
            e["pts"] = [ponto(p) for p in e["pts"]]
        if e.get("aneis"):
            e["aneis"] = [[ponto(p) for p in anel] for anel in e["aneis"]]
        for k in ("r", "h"):
            if e.get(k):
                e[k] *= fator
        if e.get("area"):
            e["area"] *= fator ** 2
    des["unid"] = 6


def medir_dwg(arq, camadas=None):
    arq = Path(arq)
    try:
        import sei_dwg
        des = sei_dwg.do_json(arq) if arq.suffix.lower() == ".dwg" else sei_dwg.do_dxf(arq)
        _modelo_em_metros(des)
    except Exception as e:                              # LibreDWG falhou: o levantamento segue com o quadro
        return {"erro": f"{arq.name}: {e}"}
    cam = camadas or camadas_cad()
    gap = medir_gap(des, cam, arq.name)
    gap["casados"] = casar_rotulos(gap)
    return {"gap": gap, "pav": medir_pav(des, cam, arq.name), "arquivo": arq.name,
            "rede": medir_rede(des, cam, arq.name) if _drenagem(arq.name, gap) else None,
            "pav_rec": medir_pav_rec(des, cam, arq.name), "restauracao": medir_restauracao(des, arq.name)}


# ---------------------------------------------------------------- rede, ramais e recuperação medidos no DWG
# 2026-11-09.10 (orçamento completo, desenho seção 7): tronco de centro a centro do PV, PV do projeto pelo COTAS_PV,
# ramais em três grupos, com × sem corte, restauração por cor de placa e Pav-Rec por união.
TOL_PV, TOL_BL = 0.6, 2.5                               # m: ponta do ramal no círculo do PV / na caixa da BL
PLACA_M2 = (100, 400)                                   # placa de restauração ≈ 20 m × 9 m (mediana por cor)
PLACA_M = 20                                            # comprimento de uma placa (uma por estaca)


def _nome_pv(x):
    """"PV 4A" → "4A"; "EXIS." → "EXIS"; "E.L." → "EL"."""
    return re.sub(r"[\s.]", "", re.sub(r"(?i)^pv[\s-]*", "", str(x or ""))).upper()


def _do_projeto(nome):
    return bool(nome) and not nome.upper().startswith("E")       # EX, E.L. = existente ou lançamento


def _comp(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _proj(pts, p):
    """(distância ao longo da polilinha até o ponto mais perto de p, distância de p à polilinha)."""
    best, acc = (0.0, math.inf), 0.0
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        t = 0 if L == 0 else max(0, min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L ** 2))
        d = math.dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if d < best[1]:
            best = (acc + t * L, d)
        acc += L
    return best


def _ponto_em(pts, s):
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        if s <= L and L:
            return (a[0] + (b[0] - a[0]) * s / L, a[1] + (b[1] - a[1]) * s / L)
        s -= L
    return pts[-1]


def _cruza(p1, p2, q1, q2):
    cr = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    return cr(p1, p2, q1) * cr(p1, p2, q2) < 0 and cr(q1, q2, p1) * cr(q1, q2, p2) < 0


def _na_hachura(p, hachuras):
    from sei_dwg import dentro_poligono
    return any(sum(dentro_poligono(p, a) for a in h["aneis"]) % 2 for h in hachuras)


def _caixa_bl(e):
    pts = e.get("pts") or []
    if len(pts) == 5 and math.dist(pts[0], pts[-1]) < 1e-6:
        pts = pts[:4]
    return pts if e["t"] == "PLINE" and e.get("fechada") and len(pts) == 4 and 4 < _comp(pts + pts[:1]) < 25 else None


def _dist_caixa(p, b):
    from sei_dwg import dentro_poligono
    return 0.0 if dentro_poligono(p, b) else min(_dist_segmento(p, x, y) for x, y in zip(b, b[1:] + b[:1]))


# 2026-11-11 (Task 11): legenda do projeto "a ser executada" × "existente" × "executada em outro contrato".
LEG_TIPO = (("bl", r"^(boca|bocas) de lobo\b|^bl\b"), ("rede", r"^(rede|galeria|tubulacao)\b"))
LEG_CLASSE = (("a_executar", r"a ser executad|a executar|projetad|a implantar"), ("executada", r"executad"),
              ("existente", r"existente"))
FORA_DO_ORCAMENTO = ("existente", "executada")
NOME_CLASSE = {"a_executar": "a executar", "existente": "existente", "executada": "executada em outro contrato"}


LEG_TITULO = r"^legendas?\s*:?$"
LEG_OUTRA = r"esgoto|agua(?!s?\s+pluvia(?:l|is)\b)|eletric|gas\b|telefon|fibra|iluminac"


def titulos_legenda(des):
    """Textos "LEGENDA"/"LEGENDAS" do desenho (modelo ou folhas)."""
    return [e for e in des.get("ents", []) if e["t"] == "TEXT" and e.get("p")
            and re.match(LEG_TITULO, norm_rotulo(e.get("txt")))]


def _meio_do_texto(e):
    """Altura do meio do texto: TEXT tem o ponto no pé; MTEXT, pela âncora (1–3 topo, 4–6 meio, 7–9 pé)."""
    h, y, a = e.get("h") or 1, e["p"][1], e.get("ancora")
    return y - h / 2 if a in (1, 2, 3) else y if a in (4, 5, 6) else y + h / 2


def ler_legenda(des, nome_arquivo):
    """Linhas da legenda de rede e de boca de lobo do desenho (modelo ou folhas). Vale o texto curto que está no
    bloco de um título "LEGENDA(S)" (mesma coluna, logo abaixo dele), começa por "Rede", "Galeria", "Tubulação",
    "Boca de lobo" ou "BL", não é de outra disciplina (esgoto, água, elétrica, gás, telefonia, fibra, iluminação)
    e diz a classe ("a ser executada"/"projetada" → a_executar, "executada" → executada, "existente" →
    existente; material não muda a classe). A amostra é a linha, polilinha ou hachura logo à esquerda do texto;
    a cor dela (já resolvida: "pela camada" = cor da camada) é a da classe. Cópias iguais contam uma vez.
    [{"tipo": "rede"|"bl", "texto", "cor", "classe", "origem"}]."""
    ents = des.get("ents", [])
    titulos = titulos_legenda(des)
    amostras = {}
    for e in ents:                                      # shortcut: amostra em bloco (INSERT) não é lida
        pts = (e.get("pts") if e["t"] in ("PLINE", "HATCH") else [e.get("p1"), e.get("p2")] if e["t"] == "LINE"
               else None)
        if pts and all(pts):
            amostras.setdefault(e.get("esp"), []).append((e, min(p[0] for p in pts), max(p[0] for p in pts),
                                                          min(p[1] for p in pts), max(p[1] for p in pts)))
    out = {}
    for e in ents:
        n = norm_rotulo(e.get("txt")) if e["t"] == "TEXT" and e.get("p") else ""
        tipo = next((t for t, r in LEG_TIPO if re.search(r, n)), None) if len(n) <= 60 else None
        classe = next((c for c, r in LEG_CLASSE if re.search(r, n)), None) if tipo else None
        if not classe or re.search(LEG_OUTRA, n):
            continue
        h, (x, y) = e.get("h") or 1, e["p"]
        if not any(t.get("esp") == e.get("esp") and abs(x - t["p"][0]) <= 40 * h
                   and -30 * h <= y - t["p"][1] <= (t.get("h") or h) for t in titulos):
            continue                                    # fora do bloco de um título LEGENDA: anotação solta
        ym = _meio_do_texto(e)
        dy = lambda y0, y1: abs((y0 + y1) / 2 - ym)    # centro da amostra × meio da altura do texto
        perto = [(dy(y0, y1), x - x1, a) for a, x0, x1, y0, y1 in amostras.get(e.get("esp"), [])
                 if 0 <= x - x1 <= 5 * h and x1 - x0 <= 20 * h and dy(y0, y1) <= 1.5 * h]
        if not perto:
            continue
        a = min(perto, key=lambda p: p[:2])[2]
        chave = (tipo, a.get("cor"), classe, n)
        out.setdefault(chave, {"tipo": tipo, "texto": e["txt"].strip(), "cor": a.get("cor"), "classe": classe,
                               "origem": f"DWG {nome_arquivo}, legenda \"{e['txt'].strip()}\" (amostra na camada "
                                         f"{a.get('cam')}, cor {a.get('cor')})"})
    return list(out.values())


def cores_contraditorias(legenda, tipo):
    """Cores que a legenda (do tipo "rede" ou "bl") põe em mais de uma classe."""
    por = {}
    for x in legenda or []:
        if x["tipo"] == tipo:
            por.setdefault(x["cor"], set()).add(x["classe"])
    return {c for c, cl in por.items() if len(cl) > 1}


def mapa_legenda(legenda, tipo):
    """{cor: linha da legenda} do tipo ("rede" ou "bl"); cor que a legenda põe em duas classes fica de fora."""
    por = {}
    for x in legenda or []:
        if x["tipo"] == tipo:
            por.setdefault(x["cor"], []).append(x)
    return {c: xs[0] for c, xs in por.items() if c not in cores_contraditorias(legenda, tipo)}


def medir_rede(des, camadas, nome_arquivo):
    """Rede desenhada no DWG de drenagem: PVs com rótulo COTAS_PV (NOME_PV), linhas candidatas a tronco, ramais
    (linha aberta da camada da rede com uma ponta no círculo do PV e a outra na caixa da BL) e ligações BL↔BL,
    cada um com a classe: "projeto" (PV do projeto), "bl_avulsa" (a executar em PV existente: pela legenda ou, sem
    ela, a cor do projeto), "existente"/"executada" (pela legenda do desenho, fora do orçamento) ou "fora".
    Geometria só para uso interno do levantamento (não vai ao levantamento.json). None sem rótulo de PV."""
    ents = [e for e in des.get("ents", []) if e.get("esp") == "modelo"]
    rede = [e for e in ents if _da_camada(e, camadas.get("rede", []))]
    rot = [e for e in ents if e["t"] == "INSERT" and e.get("bloco") in camadas.get("bloco_pv", []) and e.get("p")]
    circ = [e for e in rede if e["t"] == "CIRCLE" and e.get("c") and e.get("r")]
    if not rot or not circ:
        return None
    cores = set(camadas.get("cores_projeto", []))
    cxs = [(b, e.get("cor")) for e in rede for b in [_caixa_bl(e)] if b]
    caixas = [b for b, _ in cxs]
    linhas = [(e, _pts(e)) for e in rede if e["t"] in ("LINE", "PLINE") and not e.get("fechada") and len(_pts(e)) >= 2]
    grade = {}                                          # caixas por célula de 20 m (busca rápida)
    for k, b in enumerate(caixas):
        cx = sum(p[0] for p in b) / 4 // 20, sum(p[1] for p in b) / 4 // 20
        grade.setdefault(cx, []).append(k)

    def caixa_perto(p):
        cand = [k for i in (-1, 0, 1) for j in (-1, 0, 1) for k in grade.get((p[0] // 20 + i, p[1] // 20 + j), [])]
        k = min(cand, key=lambda k: _dist_caixa(p, caixas[k]), default=None)
        return k if k is not None and _dist_caixa(p, caixas[k]) <= TOL_BL else None

    def circulo(p, folga=TOL_PV):
        c = min(range(len(circ)), key=lambda k: math.dist(p, circ[k]["c"]))
        return c if math.dist(p, circ[c]["c"]) <= circ[c]["r"] + folga else None

    chamadas = [_pts(e) for e in ents if e["t"] in ("LINE", "PLINE") and _da_camada(e, camadas.get("chamada_pv", []))]
    nome_de, pvs = {}, []
    for e in rot:
        nome = _nome_pv(next((a[1] for a in e["atr"] if a[0] == "NOME_PV"), ""))
        c = None
        perto = [l for l in chamadas if min(math.dist(e["p"], l[0]), math.dist(e["p"], l[-1])) < 15]
        if perto:                                       # linha de chamada: a ponta longe do rótulo aponta o PV
            l = min(perto, key=lambda l: min(math.dist(e["p"], l[0]), math.dist(e["p"], l[-1])))
            c = circulo(max((l[0], l[-1]), key=lambda q: math.dist(e["p"], q)), 1.0)
        if c is None:                                   # sem chamada: o círculo mais perto do bloco, a até 50 m
            k = min(range(len(circ)), key=lambda k: math.dist(e["p"], circ[k]["c"]))
            c = k if math.dist(e["p"], circ[k]["c"]) <= 50 else None
        if c is not None and nome:
            nome_de.setdefault(c, nome)
            pvs.append({"nome": nome, "c": circ[c]["c"], "r": circ[c]["r"], "k": c, "projeto": _do_projeto(nome),
                        "p": e["p"], "cor": circ[c].get("cor")})
    proj = {p["k"] for p in pvs if p["projeto"]}
    ramais, outros, tronco = [], [], []
    for e, pts in linhas:
        ca, cb = circulo(pts[0]), circulo(pts[-1])
        if ca is not None and cb is not None and ca != cb:
            tronco.append((pts, e.get("cor")))
            continue
        c = ca if ca is not None else cb
        if c is not None:
            longe = pts[-1] if ca is not None else pts[0]
            bx = caixa_perto(longe)
            bx = bx if bx is not None else next((caixa_perto(p) for p in pts[1:-1] if caixa_perto(p) is not None), None)
            if bx is not None:
                classe = "projeto" if c in proj else ("bl_avulsa" if e.get("cor") in cores else "fora")
                ramais.append({"pv": nome_de.get(c, ""), "k": c, "classe": classe, "cor": e.get("cor"), "comp": _comp(pts),
                               "pts": pts, "caixa": bx, "tipo": "PV-BL"})
                continue
        outros.append((e, pts))
    if not ramais and not tronco:
        return None
    # caixas encostadas (BL dupla/tripla) formam um grupo; ligação BL↔BL = linha com as pontas em grupos diferentes
    grupo = list(range(len(caixas)))

    def raiz(i):
        while grupo[i] != i:
            i = grupo[i]
        return i
    for i, a in enumerate(caixas):
        ci, cj = sum(p[0] for p in a) / 4 // 20, sum(p[1] for p in a) / 4 // 20
        for j in [j for di in (-1, 0, 1) for dj in (-1, 0, 1) for j in grade.get((ci + di, cj + dj), [])]:
            if j > i and min(_dist_caixa(p, caixas[j]) for p in a) < 0.3:
                grupo[raiz(j)] = raiz(i)
    ordem = {"projeto": 0, "bl_avulsa": 1, "fora": 2}
    classe_g = {}
    for r in ramais:                                    # caixa da ponta e as que o ramal atravessa ou encosta
        x0, y0 = min(p[0] for p in r["pts"]) - 1, min(p[1] for p in r["pts"]) - 1
        x1, y1 = max(p[0] for p in r["pts"]) + 1, max(p[1] for p in r["pts"]) + 1
        toca = {r["caixa"]} | {k for k, b in enumerate(caixas) if all(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in b[:1])
                               and any(_dist_segmento(p, a, c) < 0.3 for p in b for a, c in zip(r["pts"], r["pts"][1:]))}
        for g in {raiz(k) for k in toca}:
            classe_g[g] = min(classe_g.get(g, "fora"), r["classe"], key=ordem.get)
    lig = []
    for e, pts in outros:
        ba, bb = caixa_perto(pts[0]), caixa_perto(pts[-1])
        if ba is not None and bb is not None and raiz(ba) != raiz(bb):
            lig.append({"g": (raiz(ba), raiz(bb)), "cor": e.get("cor"), "comp": _comp(pts), "pts": pts, "tipo": "BL-BL"})
    mudou = True
    while mudou:                                        # BL↔BL encadeada herda a classe do ramal que chega à cadeia
        mudou = False
        for l in lig:
            melhor = min((classe_g.get(g, "nenhuma") for g in l["g"]), key=lambda c: ordem.get(c, 9))
            for g in l["g"]:
                if melhor in ordem and ordem.get(classe_g.get(g), 9) > ordem[melhor]:
                    classe_g[g], mudou = melhor, True
    diretos = list(ramais)
    for l in lig:                                       # fora da rede do projeto, vale a cor da ligação (como no ramal)
        c = min((classe_g.get(g, "nenhuma") for g in l["g"]), key=lambda c: ordem.get(c, 9))
        c = c if c == "projeto" else ("bl_avulsa" if l["cor"] in cores else "fora")
        pv = next((r["pv"] for r in diretos if raiz(r["caixa"]) in l["g"] and r["classe"] == c), "")
        ramais.append(dict(l, classe=c, pv=pv))
    legenda, titulo = ler_legenda(des, nome_arquivo), bool(titulos_legenda(des))
    leg_rede, leg_bl = mapa_legenda(legenda, "rede"), mapa_legenda(legenda, "bl")
    for r in ramais:                                    # a legenda manda; cor que ela não explica: regra antiga
        r["legenda"] = leg_rede.get(r["cor"])
        c = r["legenda"]["classe"] if r["legenda"] else None
        if c in FORA_DO_ORCAMENTO:
            r["classe"] = c
        elif c == "a_executar" and r["classe"] == "fora":
            r["classe"] = "bl_avulsa"
    tocadas = {raiz(r["caixa"]) for r in diretos} | {g for l in lig for g in l["g"]}
    bls = [{"cor": cxs[g][1], "legenda": leg_bl.get(cxs[g][1])} for g in sorted(tocadas)]
    asfalto = [(a, b) for e in ents if _da_camada(e, camadas.get("pavimento", [])) and e["t"] in ("LINE", "PLINE", "HATCH")
               for pts in ([_pts(e)] if e["t"] != "HATCH" else e.get("aneis") or [])
               for a, b in zip(pts, pts[1:] + (pts[:1] if e["t"] == "HATCH" or e.get("fechada") else []))]
    candidatos = [(pts, e.get("cor")) for e, pts in outros if _comp(pts) > 15] + tronco
    return {"arquivo": nome_arquivo, "pvs": pvs, "ramais": ramais, "candidatos": candidatos, "asfalto": asfalto,
            "projeto_k": proj, "circ": [(c["c"], c["r"]) for c in circ], "legenda": legenda, "bls": bls,
            "titulo_legenda": titulo}


def medir_tronco(rede, notas):
    """Cada trecho do quadro medido no eixo desenhado, de centro a centro do PV (projeção do centro na polilinha
    mais próxima dos dois PVs). Trecho até EXIS./E.L.: até a ponta da polilinha (no círculo do PV existente, até o
    centro dele). Devolve [{de, para, quadro, dwg, meio, cor, ...}] — dwg None quando o PV de montante não está no
    DWG; cor = a da polilinha medida (a legenda do desenho diz se o trecho é a executar)."""
    pv = {}
    for p in rede["pvs"]:
        pv.setdefault(p["nome"], p)
    proj_c = [p for p in rede["pvs"] if p["projeto"]]
    out = []
    todos = {}
    for p in rede["pvs"]:
        todos.setdefault(p["nome"], []).append(p)
    for t in notas:
        de, pa = pv.get(_nome_pv(t["de"])), _nome_pv(t["para"])
        if de and pa in todos and t.get("comp") and len(todos[_nome_pv(t["de"])]) + len(todos[pa]) > 2:
            # nome de PV repetido em duas redes do mesmo DWG: o par (montante, jusante) cuja distância mais se
            # aproxima do comprimento do quadro (sem isso, a 2ª rede media o trecho da 1ª)
            de, pv[pa] = min(((a, b) for a in todos[_nome_pv(t["de"])] for b in todos[pa]),
                             key=lambda ab: abs(math.dist(ab[0]["c"], ab[1]["c"]) - t["comp"]))
        best, cor = None, None
        for pts, c in rede["candidatos"] if de else []:
            antes = best
            sd, gd = _proj(pts, de["c"])
            if gd > de["r"] + TOL_PV:
                continue
            if pa.startswith("E"):                      # EXIS. / E.L.: até a ponta oposta da polilinha (centro do PV)
                if gd > 0.5 and min(sd, _comp(pts) - sd) > 1:
                    continue                            # nem começa no PV nem passa pelo centro: linha paralela
                for fim in (0.0, _comp(pts)):
                    pf = pts[0] if fim == 0 else pts[-1]
                    if abs(fim - sd) < 5:
                        continue
                    cf = next((c for c in rede["circ"] if math.dist(pf, c[0]) <= c[1] + TOL_PV), None)
                    if cf and any(math.dist(cf[0], p["c"]) < 0.01 for p in proj_c):
                        continue
                    lo, hi = sorted((sd, fim))
                    if any(p is not de and _proj(pts, p["c"])[1] < p["r"] + TOL_PV and lo + 1 < _proj(pts, p["c"])[0] < hi - 1
                           for p in proj_c):
                        continue                        # passa por outro PV do projeto: não é este trecho
                    gf = math.dist(pf, cf[0]) if cf else 0.0
                    if best is None or gd + gf < best[1]:
                        best = (abs(fim - sd) + gd + gf, gd + gf, pts, (sd + fim) / 2)
            elif pa in pv:
                sp, gp = _proj(pts, pv[pa]["c"])
                if gp <= pv[pa]["r"] + TOL_PV and (best is None or gd + gp < best[1]):
                    best = (abs(sp - sd) + gd + gp, gd + gp, pts, (sd + sp) / 2)
            cor = c if best is not antes else cor
        out.append({"de": t["de"], "para": t["para"], "quadro": t.get("comp"), "bl": t.get("bl") or 0,
                    "dwg": round(best[0], 2) if best else None, "meio": _ponto_em(best[2], best[3]) if best else None,
                    "pv_no_dwg": bool(de), "origem": t.get("origem", ""), "cor": cor, "secao": t.get("secao"),
                    "tipo": t.get("tipo"), "de_cor": de.get("cor") if de else None})
    return out


def _subredes(notas):
    """Redes do quadro = trechos encadeados até o deságue (PV de jusante = PV de montante do trecho seguinte)."""
    pai = {}

    def raiz(x):
        while pai.setdefault(x, x) != x:
            x = pai[x]
        return x
    for t in notas:
        a, b = _nome_pv(t["de"]), _nome_pv(t["para"])
        raiz(a)
        if not b.startswith("E"):
            pai[raiz(b)] = raiz(a)
    grupos = {}
    for t in notas:
        grupos.setdefault(raiz(_nome_pv(t["de"])), []).append(t)
    return list(grupos.values())


def _nota_cobre(sub, nota):
    """Linha da nota de recomposição de PV a PV cujo comprimento bate (2 %) com o caminho no quadro a partir do PV
    de início: o trecho está sob pavimento existente. Devolve a origem da linha ou ""."""
    por_de = {_nome_pv(t["de"]): t for t in sub}
    pv = re.compile(r"(?i)\s*pv\s*-?\s*(\d+\w?)\b")
    for n in nota:
        inicio = pv.match(str(n.get("inicio") or ""))
        fim = pv.match(str(n.get("fim") or ""))
        if not inicio or not fim or not n.get("comp"):
            continue
        k, soma, vistos = inicio[1].upper(), 0.0, set()
        while k in por_de and k not in vistos:          # quadro com ciclo (PV 3→4 e 4→3): para em vez de travar
            vistos.add(k)
            soma += por_de[k]["comp"] or 0
            k = _nome_pv(por_de[k]["para"])
            if k == fim[1].upper() and not diverge(soma, n["comp"]):
                return n["origem"]
    return ""


def medir_pav_rec(des, camadas, nome_arquivo):
    """Hachuras de recomposição (camada com "Pav-Rec", Tipo n no nome) e os rótulos COTAS_PV do mesmo DWG (para achar
    a cópia que cai sobre a rede). None se não houver."""
    ents = [e for e in des.get("ents", []) if e.get("esp") == "modelo"]
    pr = [n.lower() for n in camadas.get("pav_rec", [])]
    hs = [{"aneis": e["aneis"], "area": e["area"], "camada": e["cam"],
           "tipo": (re.search(r"tipo\s*(\d+)", e["cam"], re.I) or [None, "?"])[1]}
          for e in ents if e["t"] == "HATCH" and e.get("aneis") and any(p in e["cam"].lower() for p in pr)]
    if not hs:
        return None
    rot = [{"nome": _nome_pv(next((a[1] for a in e["atr"] if a[0] == "NOME_PV"), "")), "p": e["p"]}
           for e in ents if e["t"] == "INSERT" and e.get("bloco") in camadas.get("bloco_pv", []) and e.get("p")]
    return {"arquivo": nome_arquivo, "hachuras": hs, "rotulos": rot}


RE_SOLUCAO = re.compile(r"SOLU[ÇC](?:[ÃA]O|[ÕO]ES)\s*0*(\d+)(?:\s*E\s*0*(\d+))?", re.I)
RE_CM = re.compile(r"(\d+(?:[.,]\d+)?)\s*\)?\s*CM\b", re.I)
SERVICOS = (("sub-base", r"SUB-?\s*BASE"), ("fresagem", r"FRESAGEM"), ("remoção", r"REMO[ÇC][ÃA]O"),
            ("cbuq", r"CBUQ|CAPA|RECAPE"), ("base", r"BASE"))


def notas_solucao(textos):
    """Espessuras das notas "SOLUÇÃO n" do DWG: {"1": {"sub-base": 0.20, ...}}. Cada espessura vai para a primeira
    solução citada depois dela no texto; texto sem solução citada usa o título "SOLUÇÃO n" mais perto acima dele."""
    out, titulos = {}, [t for t in textos if len(RE_SOLUCAO.findall(t["txt"])) == 1 and not RE_CM.search(t["txt"])]
    for t in textos:
        s = t["txt"].upper()
        sols = [(m.start(), m[1]) for m in RE_SOLUCAO.finditer(s)]
        for m in RE_CM.finditer(s):
            depois = [n for p, n in sols if p > m.start()]
            if depois:
                sol = depois[0]
            else:
                acima = [x for x in titulos if t.get("p") and x.get("p") and x["p"][1] > t["p"][1]]
                if not acima:
                    continue
                sol = RE_SOLUCAO.search(min(acima, key=lambda x: math.dist(x["p"], t["p"]))["txt"])[1]
            antes = s[:m.start()]
            serv = max(((antes.rfind(k), n) for n, r in SERVICOS for k in
                        [x.group(0) for x in re.finditer(r, antes)][-1:]), default=None)
            if serv and serv[0] >= 0:
                nome = serv[1] if not (serv[1] == "base" and re.search(r"SUB-?\s*$", antes[:serv[0]])) else "sub-base"
                out.setdefault(sol, {}).setdefault(nome, float(m[1].replace(",", ".")) / 100)
    return out


def medir_restauracao(des, nome_arquivo):
    """Restauração da pista: placas de hachura sólida por cor (mediana PLACA_M2, uma por estaca) e as espessuras
    das notas "SOLUÇÃO n" do mesmo DWG. None se o DWG não tiver as duas coisas."""
    from sei_dwg import area_uniao
    ents = [e for e in des.get("ents", []) if e.get("esp") == "modelo"]
    sol = notas_solucao([e for e in ents if e["t"] == "TEXT" and (RE_SOLUCAO.search(e["txt"]) or RE_CM.search(e["txt"]))])
    por = {}
    for e in ents:
        if e["t"] == "HATCH" and "SOLID" in (e.get("padrao") or "").upper() and e.get("aneis"):
            por.setdefault((e["cam"], e.get("cor")), []).append(e)
    cores = []
    for (cam, cor), hs in sorted(por.items(), key=lambda kv: -sum(h["area"] for h in kv[1])):
        if len(hs) >= 5 and PLACA_M2[0] <= statistics.median(h["area"] for h in hs) <= PLACA_M2[1]:
            area = area_uniao(hs)
            cores.append({"cor": cor, "camada": cam, "area": round(area, 2), "placas": len(hs),
                          "comprimento": len(hs) * PLACA_M, "largura_media": round(area / (len(hs) * PLACA_M), 2),
                          "origem": f"DWG {nome_arquivo}, camada {cam}, hachuras sólidas cor {cor}"})
    if not sol or not cores:
        return None
    return {"arquivo": nome_arquivo, "cores": cores, "solucoes": sol}


def sugerir_solucoes(cores, solucoes):
    """Sugestão cor → solução (não há legenda): a solução só de fresagem e CBUQ (sem base) fica com a cor de maior
    área — é a intervenção mais comum numa restauração; as outras cores, da maior para a menor área, seguem a ordem
    numérica das demais soluções. É sugestão: o orçamentista confirma."""
    leve = [n for n, s in solucoes.items() if "fresagem" in s and not ({"base", "sub-base"} & set(s))]
    resto = sorted((n for n in solucoes if n not in leve[:1]), key=lambda n: int(n) if n.isdigit() else 99)
    ordem = leve[:1] + resto
    return {c["cor"]: (ordem[i] if i < len(ordem) else None) for i, c in enumerate(cores)}


def _copia_sobre_a_rede(pav_rec, redes):
    """Hachuras Pav-Rec da cópia que cai sobre a rede: cada hachura pertence à cópia do rótulo COTAS_PV mais perto
    dela; vale a cópia cujos rótulos coincidem (mesmo NOME_PV a ≤ 1 m) com os do DWG de drenagem — a outra é a
    mesma planta girada nas pranchas. Sem rótulo no DWG de pavimentação: hachuras a ≤ 300 m de um PV da rede."""
    pvs = [p for r in redes for p in r["pvs"]]
    centro = lambda h: ((min(p[0] for a in h["aneis"] for p in a) + max(p[0] for a in h["aneis"] for p in a)) / 2,
                        (min(p[1] for a in h["aneis"] for p in a) + max(p[1] for a in h["aneis"] for p in a)) / 2)
    if not pvs:
        return pav_rec["hachuras"], "sem DWG de drenagem com PV rotulado: somadas todas as hachuras Pav-Rec (conferir cópias)"
    sobre = [any(p["nome"] == r["nome"] and math.dist(p["p"], r["p"]) <= 1 for p in pvs) for r in pav_rec["rotulos"]]
    if pav_rec["rotulos"] and any(sobre):
        fica = [h for h in pav_rec["hachuras"]
                if sobre[min(range(len(pav_rec["rotulos"])), key=lambda k: math.dist(centro(h), pav_rec["rotulos"][k]["p"]))]]
        return fica, (f"cópia sobre a rede: rótulos COTAS_PV do DWG {pav_rec['arquivo']} na mesma posição dos do DWG de "
                      f"drenagem; {len(pav_rec['hachuras']) - len(fica)} hachura(s) da outra cópia (pranchas) descartadas")
    fica = [h for h in pav_rec["hachuras"] if min(math.dist(centro(h), p["c"]) for p in pvs) <= 300]
    return fica, f"hachuras a até 300 m de um PV da rede ({len(fica)} de {len(pav_rec['hachuras'])})"


def _tot(itens):
    return {"n": len(itens), "m": round(sum(r["comp"] for r in itens), 2)}


def levantar_ramais(redes, notas_por_grupo, pav_recs, nota_pav, restauracoes, escopo=None, o_que_entra=None):
    """Junta as medidas dos DWG: tronco × quadro, ramais por grupo com e sem corte, largura da recomposição da
    vala, restauração e Pav-Rec. Devolve (rede, ramais, recuperacao, premissas, avisos, divergencias) — formato em
    docs/superpowers/specs/2026-11-09-levantamento-contrato.md. escopo (demanda.escopo da análise do processo:
    None/"tudo", "remanescente", "parcial", "a confirmar") muda só os avisos: o que a legenda marca como existente
    ou executado fica fora em qualquer escopo."""
    from sei_dwg import area_uniao
    premissas, avisos, divs, itens, trechos_out, subs_out = [], [], [], [], [], []
    legendas, fora, bls, av_leg = [], [], {}, []
    hachuras, copia = [], ""
    for pr in pav_recs:
        h, copia = _copia_sobre_a_rede(pr, [r for _, r in redes])
        hachuras += h
    medias = {}
    for g, rede in redes:
        proj = [r for r in rede["ramais"] if r["classe"] == "projeto" and r["tipo"] == "PV-BL"]
        medias[g] = sum(r["comp"] for r in proj) / len(proj) if proj else None
    todos = [r["comp"] for _, rede in redes for r in rede["ramais"] if r["classe"] == "projeto" and r["tipo"] == "PV-BL"]
    for g, rede in redes:
        notas = notas_por_grupo.get(g) or []
        rotulo = f"rede {g}" if g else "rede"
        orig = f"DWG {rede['arquivo']}, camada da rede"
        tr = medir_tronco(rede, notas)
        legendas += [dict(x, grupo=g) for x in rede.get("legenda") or []]
        av_leg += _classificar_tronco(tr, rede, rotulo, escopo)
        for indice, t in enumerate(tr):
            trechos_out.append({"grupo": g, "indice_quadro": indice, "de": t["de"], "para": t["para"],
                                "quadro": t["quadro"], "dwg": t["dwg"],
                                "dif_pct": round(100 * (t["dwg"] - t["quadro"]) / t["quadro"], 2) if t["dwg"] and t["quadro"] else None,
                                "origem": f"{orig}, eixo de centro a centro do PV; quadro: {t['origem']}",
                                "cor": t["cor"], "classe": t["classe"], "legenda": t["legenda"],
                                "pv_ligacao": bool(t.get("pv_ligacao")), "pv_existente": bool(t.get("pv_existente"))})
            if t["classe"] in FORA_DO_ORCAMENTO:
                fora.append({"grupo": g, "de": t["de"], "para": t["para"], "comp": t["quadro"], "secao": t["secao"],
                             "tipo": t["tipo"], "bl": t["bl"], "classe": t["classe"],
                             "pv_ligacao": bool(t.get("pv_ligacao")),
                             "origem": f"legenda do projeto: {t['legenda']} (cor {t['cor']}, {orig}); quadro: "
                                       f"{t['origem']}"})
            if t["dwg"] and t["quadro"] and diverge(t["dwg"], t["quadro"]):
                divs.append(_div(f"Tronco {t['de']}–{t['para']} ({rotulo}): eixo do DWG × quadro", t["dwg"], t["quadro"],
                                 f"{orig}; {t['origem']}", "comprimento (eixo do DWG) — conferir"))
        for b in rede.get("bls") or []:
            k = b["legenda"]["classe"] if b["legenda"] else "sem legenda"
            bls[k] = bls.get(k, 0) + 1
        ausentes = {}
        for t in tr:
            if not t["pv_no_dwg"]:
                ausentes.setdefault(t["de"], []).append(t)
        if ausentes:
            n_bl = sum(t["bl"] for ts in ausentes.values() for t in ts)
            comp = sum(t["quadro"] or 0 for ts in ausentes.values() for t in ts)
            nomes = ", ".join(ausentes)
            avisos.append(f"{rotulo}: {nomes} do quadro não estão desenhados no DWG {rede['arquivo']} "
                          f"({fmt(comp)} m de tronco e {int(n_bl)} BL sem medição no desenho)")
            media = medias.get(g) or (sum(todos) / len(todos) if todos else None)
            if n_bl:
                v = round(n_bl * media, 2) if media else None
                premissas.append({"id": f"ramais_pv_ausente:{g}", "item": f"Ramais das BL de {nomes} ({rotulo})",
                                  "valor": v, "unidade": "m", "n": int(n_bl),
                                  "texto": f"premissa declarada — {int(n_bl)} BL do quadro × comprimento médio dos ramais "
                                           f"da rede ({fmt(media)} m): os PVs não estão no DWG" if media else
                                           f"premissa declarada — {int(n_bl)} BL do quadro sem ramal medido em nenhuma rede: "
                                           f"comprimento a informar",
                                  "origem": "; ".join(t["origem"] for ts in ausentes.values() for t in ts)})
                itens.append({"grupo": g, "subrede": "", "pv": nomes, "tipo": "premissa", "classe": "projeto",
                              "comp": v or 0.0, "cor": None, "corte": None, "premissa": True,
                              "motivo_corte": "sem desenho: com ou sem corte fica para o orçamentista",
                              "origem": premissas[-1]["texto"]})
        # rede (sub-rede do quadro) sob pavimento existente → todos os ramais com corte
        sob, sub_de, subs_g = {}, {}, []
        for k, sub in enumerate(_subredes(notas)):
            nomes_sub = {_nome_pv(t["de"]) for t in sub}
            for n in nomes_sub:
                sub_de[n] = k
            motivo = ""
            for t in tr:
                if _nome_pv(t["de"]) in nomes_sub and t["meio"] and _na_hachura(t["meio"], hachuras):
                    motivo = f"trecho {t['de']}–{t['para']} dentro da hachura Pav-Rec"
                    break
            motivo = motivo or next((f"ramal do PV {r['pv']} dentro da hachura Pav-Rec" for r in rede["ramais"]
                                     if r["pv"] in nomes_sub and r["classe"] == "projeto"
                                     and _na_hachura(_ponto_em(r["pts"], r["comp"] / 2), hachuras)), "")
            n = _nota_cobre(sub, nota_pav) if not motivo else ""
            motivo = motivo or (f"trecho na nota de recomposição ({n})" if n else "")
            sob[k] = motivo
            subs_g.append({"grupo": g, "pvs": [t["de"] for t in sub], "sob_pavimento": bool(motivo),
                             "motivo": motivo or "nenhum trecho ou ramal sob hachura Pav-Rec nem na nota de recomposição"})
        for r in rede["ramais"]:
            k = sub_de.get(r["pv"]) if r["classe"] == "projeto" else None
            pts = r["pts"]
            cruza = any(_cruza(a, b, p, q) for a, b in zip(pts, pts[1:]) for p, q in rede["asfalto"])
            dentro = _na_hachura(_ponto_em(pts, r["comp"] / 2), hachuras)
            if k is not None and sob.get(k):
                corte, motivo = True, f"rede sob pavimento existente ({sob[k]})"
            elif dentro:
                corte, motivo = True, "ramal dentro da hachura Pav-Rec"
            elif cruza:
                corte, motivo = True, "cruza a camada de pavimento existente (ASFALTO)"
            else:
                corte, motivo = False, "não cruza pavimento existente"
            meio = _ponto_em(pts, r["comp"] / 2)
            itens.append({"grupo": g, "subrede": "" if k is None else f"{rotulo} — {subs_g[k]['pvs'][0]}",
                          "pv": r["pv"], "tipo": r["tipo"], "classe": r["classe"], "comp": round(r["comp"], 2),
                          "cor": r["cor"], "corte": corte, "motivo_corte": motivo, "premissa": False,
                          "legenda": r["legenda"]["texto"] if r.get("legenda") else None,
                          "origem": f"{orig}, {r['tipo']} cor {r['cor']} em X {meio[0]:.1f} / Y {meio[1]:.1f}"})
        subs_out += subs_g
    ramais = {}
    for c in ("projeto", "bl_avulsa", "fora") + FORA_DO_ORCAMENTO:
        lst = [x for x in itens if x["classe"] == c]
        ramais[c] = dict(_tot(lst), com_corte=_tot([x for x in lst if x["corte"] is True]),
                         sem_corte=_tot([x for x in lst if x["corte"] is False]))
    ramais["itens"] = itens
    # largura da recomposição da vala do ramal: a do projetista (nota, linhas BL → PV), senão premissa
    lin = [n for n in nota_pav if n.get("largura_corte") and str(n.get("inicio") or "").strip().upper().startswith("BL")]
    if lin:
        larg = statistics.mode(n["largura_corte"] for n in lin)
        n0 = next(n for n in lin if n["largura_corte"] == larg)
        ramais["largura_recomposicao"] = {"valor": larg, "tubo": n0.get("tubo"), "premissa": False,
                                          "origem": f"largura do corte do projetista, {n0['origem']}"}
    else:
        ramais["largura_recomposicao"] = {"valor": None, "tubo": None, "premissa": True,
                                          "origem": "sem nota do projetista: largura de vala da planilha (L. GAP)"}
        premissas.append({"id": "largura_recomposicao_ramal", "item": "Largura da recomposição da vala do ramal",
                          "valor": None, "unidade": "m",
                          "texto": "premissa declarada — sem nota de recomposição do projetista: usar a largura de vala "
                                   "do ramal da planilha (L. GAP)", "origem": "planilha-modelo"})
    for c in ("projeto", "bl_avulsa"):
        v = ramais["largura_recomposicao"]["valor"]
        ramais[c]["area_recomposicao"] = round(ramais[c]["com_corte"]["m"] * v, 2) if v else None
    if itens:
        premissas.append({"id": "comprimento_ramal_desenhado", "item": "Comprimento dos ramais", "valor": None,
                          "unidade": "m", "texto": "premissa declarada — comprimento desenhado, da borda do símbolo do PV "
                                                   "à borda da caixa da BL (o real é um pouco maior)",
                          "origem": "DWG de drenagem"})
        premissas.append({"id": "profundidade_ramal", "item": "Profundidade do ramal", "valor": None, "unidade": "m",
                          "texto": "premissa declarada — o projeto não informa (COTA_DE_RAMAL = NC): usar a do modelo",
                          "origem": "blocos COTAS_PV"})
    n_bl = sum(t.get("bl") or 0 for ns in notas_por_grupo.values() for t in ns) - sum(t["bl"] for t in fora)
    if n_bl:
        premissas.append({"id": "calcada_bl", "item": "Calçada das bocas de lobo", "valor": None, "unidade": "m²",
                          "n": int(n_bl), "texto": f"premissa declarada — o DWG não tem hachura de calçada de boca de lobo; "
                                                   f"{int(n_bl)} BL no quadro × área por BL do modelo",
                          "origem": "quadro GAP, coluna B.L"})
    recuperacao = {"restauracao": None, "pav_rec": None}
    if restauracoes:
        r = max(restauracoes, key=lambda x: sum(c["area"] for c in x["cores"]))
        sug = sugerir_solucoes(r["cores"], r["solucoes"])
        for c in r["cores"]:
            c["solucao_sugerida"] = sug.get(c["cor"])
        recuperacao["restauracao"] = dict(r, sugestao=True)
        premissas.append({"id": "cor_solucao", "item": "Cor da placa → solução da restauração", "valor": {str(k): v for k, v in sug.items()},
                          "unidade": "", "texto": "sugestão do robô — não há legenda no DWG: a solução só de fresagem e CBUQ "
                                                  "fica com a cor de maior área; as outras seguem a ordem numérica",
                          "origem": f"DWG {r['arquivo']}"})
        premissas.append({"id": "comprimento_placas", "item": "Comprimento da restauração por solução", "valor": PLACA_M,
                          "unidade": "m/placa", "texto": f"premissa declarada — nº de placas × {PLACA_M} m (uma placa por "
                                                         "estaca); largura média = área ÷ comprimento",
                          "origem": f"DWG {r['arquivo']}"})
    if hachuras:
        tipos = {}
        for h in hachuras:
            tipos.setdefault(h["tipo"], []).append(h)
        recuperacao["pav_rec"] = {"tipos": {t: {"area": round(area_uniao(hs), 2), "hachuras": len(hs),
                                                "camada": hs[0]["camada"]} for t, hs in sorted(tipos.items())},
                                  "uniao": round(area_uniao(hachuras), 2), "copia": copia,
                                  "origem": f"DWG {', '.join(p['arquivo'] for p in pav_recs)}, hachuras Pav-Rec sem contorno "
                                            "de texto, área por união (sem contar duas vezes a sobreposição)"}
    avisos += av_leg + _relato_fora(fora, ramais, bls)
    primeiro = _aviso_do_escopo(escopo, o_que_entra, fora, ramais, bls, legendas)
    avisos[:0] = [primeiro] if primeiro else []
    rede_out = {"trechos": trechos_out, "subredes": subs_out, "legenda": legendas, "bocas_de_lobo": bls,
                "fora_do_orcamento": {"trechos": fora, "m": round(sum(t["comp"] or 0 for t in fora), 2),
                                      "bl_quadro": int(sum(t["bl"] for t in fora))}}
    return rede_out, ramais, recuperacao, premissas, avisos, divs


def incluir_devolve(ramais_executados):
    """O que o item de decisão "incluir de volta" entrega (e o que não entrega), dito com todas as letras."""
    r = ramais_executados or {}
    frase = ("Para incluir, decida \"alterar\" no item da rede executada em outro contrato (aba DECISÕES): devolve o "
             "tubo, os poços de visita e as bocas de lobo desses trechos")
    parcial = (" O tubo volta na proporção do comprimento digitado; as bocas de lobo desses trechos voltam todas, "
               "qualquer que seja o valor: para incluir só parte, ajuste as bocas de lobo à mão.")
    return frase + (f"; os {r['n']} ramal(is) ({fmt(r['m'])} m) não voltam: lance-os nos itens de ramal." if r.get("n")
                    else ".") + parcial


class LevantamentoInfraIncompleto(ValueError):
    """A montagem depende de novas medições ou de esclarecimento do escopo."""


_SEM_SALDO = ("O processo pede só o remanescente. Faltam as medições que separam o que já foi "
              "executado do que resta executar. Envie o levantamento ou o desenho com essa identificação.")


def validar_escopo_infra(lev, escopo):
    """Uma legenda sem quantidades excluídas não comprova o saldo do contrato."""
    if not any((lev.get(secao) or {}).get(campo) for secao, campo in (
            ("gap", "trechos"), ("pav", "trechos"), ("pav", "eixos"), ("ramais", "itens"),
            ("recuperacao", "restauracao"), ("recuperacao", "pav_rec"))):
        raise LevantamentoInfraIncompleto("Não encontrei quantitativos para preencher o modelo de infraestrutura. "
                                          "Envie os quadros de drenagem ou as notas de pavimentação em planilha.")
    if escopo == "remanescente":
        rede = lev.get("rede") or {}
        fora = (rede.get("fora_do_orcamento") or {}).get("trechos") or []
        ramais = (lev.get("ramais") or {}).get("executada") or {}
        bls = (rede.get("bocas_de_lobo") or {}).get("executada") or 0
        if not (any(t.get("classe") == "executada" and (t.get("comp") or 0) > 0 for t in fora)
                or (ramais.get("m") or 0) > 0 or bls > 0):
            raise LevantamentoInfraIncompleto(_SEM_SALDO)


def _aviso_do_escopo(escopo, o_que_entra, fora, ramais, bls, legendas):
    """Primeiro aviso ao servidor quando o que o projeto mostra não combina com o escopo pedido (task 12)."""
    ex = [t for t in fora if t["classe"] == "executada"]
    m, r_ex = sum(t["comp"] or 0 for t in ex), ramais.get("executada") or {"n": 0, "m": 0}
    n_bl = int(sum(t["bl"] for t in ex)) or bls.get("executada", 0)
    partes = ([f"{fmt(m)} m de rede"] if ex else []) + ([f"{r_ex['n']} ramal(is)"] if r_ex["n"] else []) \
        + ([f"{n_bl} bocas de lobo"] if n_bl else [])
    lista = (", ".join(partes[:-1]) + " e " if len(partes) > 1 else "") + (partes[-1] if partes else "")
    marca = (f"o projeto marca {lista} como executados em outro contrato; deixei fora. Confirme se é remanescente. "
             + (incluir_devolve(r_ex) if ex else "Não há trecho de rede executado, então não há item de decisão "
                "para incluir: se for obra nova, lance esses ramais e bocas de lobo à mão."))
    tem = bool(m or r_ex["n"] or bls.get("executada"))
    if escopo in (None, "tudo") and tem:
        return ("O processo pede obra nova, mas " if escopo else
                "O processo não diz se é obra nova ou remanescente (considerei obra nova), mas ") + marca
    if escopo == "a confirmar":
        return ("A análise do processo não fechou o escopo (obra nova ou remanescente), e " + marca if tem else
                "A análise do processo não fechou o escopo (obra nova ou remanescente) e o projeto não separa o que "
                "já foi executado: orcei tudo. Confirme o escopo.")
    if escopo == "remanescente" and not tem:
        return _SEM_SALDO
    if escopo == "parcial":
        return (f"O pedido é só de {o_que_entra or 'parte do projeto'}: o robô mediu o projeto inteiro; retire nas "
                "decisões o que não entra.")
    return None


def _classificar_tronco(tr, rede, rotulo, escopo=None):
    """Classe de cada trecho medido pela legenda do desenho (cor da polilinha): a_executar, existente, executada, ou
    None (sem legenda, cor fora dela ou trecho não desenhado: entra no orçamento, como antes). Marca o PV de montante
    (a planilha conta 1 PV na linha do trecho que sai dele): `pv_ligacao` = trecho fora do orçamento com PV a executar
    (círculo na cor a executar ou recebe trecho a executar) — o PV fica; `pv_existente` = trecho a executar com PV
    desenhado como existente/executado que não recebe trecho a executar — o PV não conta. Devolve os avisos."""
    leg = rede.get("legenda") or []
    mapa, contra = mapa_legenda(leg, "rede"), cores_contraditorias(leg, "rede")
    for t in tr:
        x = mapa.get(t["cor"]) if t["cor"] is not None else None
        t["classe"], t["legenda"] = (x["classe"], x["texto"]) if x else (None, None)
    arq = rede["arquivo"]
    if not mapa and not contra:
        if escopo in (None, "tudo", "remanescente") and not rede.get("titulo_legenda"):
            return []                                   # obra nova sem legenda é o normal; remanescente: 1º aviso
        if rede.get("titulo_legenda"):
            return [f"{rotulo}: não foi possível ler a legenda do desenho {arq} (há o título LEGENDA, mas o robô "
                    "não achou a amostra de cor ao lado de cada texto); todo o tronco do quadro e os ramais seguiram "
                    "a regra de antes (PV do projeto pelo nome, cor do projeto). Conferir na legenda do projeto se "
                    "parte da rede já está executada."]
        return [f"{rotulo}: o desenho {arq} não traz legenda de rede a executar × existente × executada; todo o "
                "tronco do quadro e os ramais seguiram a regra de antes (PV do projeto pelo nome, cor do projeto). "
                "Conferir no projeto se parte da rede já está executada."]
    avisos = [f"{rotulo}: a legenda do desenho {arq} dá duas classes para a cor {c} ("
              + "; ".join(sorted({x['texto'] for x in leg if x['tipo'] == 'rede' and x['cor'] == c}))
              + "); trechos e ramais nessa cor seguiram a regra de antes — conferir" for c in sorted(contra)]
    sem_cor = {}
    for t in tr:
        if t["cor"] is not None and t["classe"] is None and t["cor"] not in contra:
            sem_cor.setdefault(t["cor"], []).append(f"{t['de']}–{t['para']}")
    for c, ts in sem_cor.items():
        avisos.append(f"{rotulo}: a cor {c} do trecho {', '.join(ts)} não está na legenda do desenho {arq}; o trecho "
                      "entrou no orçamento (regra de antes) — conferir")
    ram = {}
    for r in rede["ramais"]:
        if r.get("legenda") is None and r["cor"] not in contra:
            ram.setdefault(r["cor"], []).append(r)
    for c, rs in sorted(ram.items(), key=lambda kv: str(kv[0])):
        avisos.append(f"{rotulo}: a cor {c} de {len(rs)} ramal(is) ({fmt(sum(r['comp'] for r in rs))} m) não está na "
                      f"legenda do desenho {arq}; ficaram pela regra de antes (cor do projeto e PV do projeto)")
    nd = [f"{t['de']}–{t['para']}" for t in tr if t["dwg"] is None]
    if nd:
        avisos.append(f"{rotulo}: {', '.join(nd)} não estão desenhados; a legenda não diz se são a executar e eles "
                      "entraram no orçamento — conferir")
    for t in tr:
        cpv = (mapa.get(t["de_cor"]) or {}).get("classe")
        recebe = any(u["classe"] not in FORA_DO_ORCAMENTO and _nome_pv(u["para"]) == _nome_pv(t["de"]) for u in tr)
        if t["classe"] in FORA_DO_ORCAMENTO and (cpv == "a_executar" or recebe):
            t["pv_ligacao"] = True
            porque = "está desenhado como a executar" if cpv == "a_executar" else "recebe rede a executar"
            avisos.append(f"{rotulo}: o {t['de']} ficou no orçamento como poço de ligação à rede executada (linha "
                          f"só com o PV, sem tubo nem bocas de lobo): o trecho {t['de']}–{t['para']} está na cor "
                          f"da rede {NOME_CLASSE[t['classe']]}, mas o PV {porque}")
        elif t["classe"] == "a_executar" and cpv in FORA_DO_ORCAMENTO and not recebe:
            t["pv_existente"] = True
            avisos.append(f"{rotulo}: o {t['de']} está desenhado como {NOME_CLASSE[cpv]}: a linha do trecho "
                          f"{t['de']}–{t['para']} (a executar) entra só com o tubo, sem contar o PV")
    return avisos


def _relato_fora(fora, ramais, bls):
    """Avisos em linguagem simples: o que a legenda do projeto tirou do orçamento (tronco por diâmetro, BL do quadro,
    ramais) e quantas bocas de lobo ligadas aos ramais o desenho mostra em cada classe."""
    out = []
    for c in FORA_DO_ORCAMENTO:
        ts = [t for t in fora if t["classe"] == c]
        r = ramais.get(c) or {"n": 0, "m": 0}
        if not ts and not r["n"]:
            continue
        diam = {}
        for t in ts:
            diam[t["secao"]] = diam.get(t["secao"], 0) + (t["comp"] or 0)
        nomes = ", ".join(f"{t['de']}–{t['para']}" + (f" rede {t['grupo']}" if t["grupo"] else "") for t in ts)
        partes = [f"{fmt(sum(diam.values()))} m de rede em {len(ts)} trecho(s) ("
                  + "; ".join(f"Ø {fmt(d)} m: {fmt(m)} m" for d, m in sorted(diam.items(), key=lambda kv: kv[0] or 0))
                  + f": {nomes})"] if ts else []
        if ts and sum(t["bl"] for t in ts):
            partes.append(f"{int(sum(t['bl'] for t in ts))} boca(s) de lobo do quadro nesses trechos")
        if r["n"]:
            partes.append(f"{r['n']} ramal(is) com {fmt(r['m'])} m")
        out.append(f"Legenda do projeto: ficou fora do orçamento o que o desenho marca como rede {NOME_CLASSE[c]} — "
                   + "; ".join(partes) + ". Só entra no orçamento o que a legenda chama de \"a ser executada\".")
    av = [i for i in ramais.get("itens") or [] if i["classe"] == "bl_avulsa" and i.get("legenda")]
    if av:
        out.append(f"Legenda do projeto: {len(av)} ramal(is) ({fmt(sum(i['comp'] for i in av))} m) de bocas de lobo "
                   "a ser executadas ligadas a PV existente (BL avulsas) estão na cor da rede a ser executada e "
                   "entram no orçamento, em linha própria.")
    if bls and set(bls) - {"sem legenda"}:
        out.append("Bocas de lobo ligadas aos ramais no desenho, pela cor da legenda: "
                   + ", ".join(f"{n} {NOME_CLASSE.get(k, k)}" for k, n in sorted(bls.items())) + ".")
    return out


def fmt(v):
    return "?" if v is None else f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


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
    return f"Trecho {t['de']}–{t['para']}" + (f" (Ø{t['secao']:.2f})".replace(".", ",") if t.get("secao") else "")


def cruzar_gap(notas, dwg, resumo):
    out = []
    casados = (dwg or {}).get("casados") or []
    livres = list(range(len(notas)))
    so_diam = [c for c in casados if c.get("comp_rotulo") is None]
    casados = [c for c in casados if c.get("comp_rotulo") is not None]
    for dren in (True, False):                          # desenho só com "Ø600mm": confere quantos trechos por seção
        rot = [c for c in so_diam if c.get("drenagem", True) == dren]
        for s in sorted({c["secao"] for c in rot} | ({t.get("secao") for t in notas if t.get("secao")} if rot else set())):
            n_d = sum(1 for c in rot if c["secao"] == s)
            n_q = sum(1 for t in notas if t.get("secao") == s)
            if diverge(n_d, n_q, contagem=True) and abs(n_d - n_q) > TOLERANCIA[0] * max(n_d, n_q):
                x = _div(f"Nº de trechos Ø{s:.2f}".replace(".", ","), n_d, n_q,
                         f"{rot[0]['origem']}; {notas[0]['origem'] if notas else 'quadro'}", "contagem — conferir")
                x["informativo"] = not dren               # rótulos de DWG de pavimentação/estrutural: só informa
                out.append(x)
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
    if not notas:                                       # nada a cruzar: rótulos de desenhos sem quadro só informam
        for x in out:
            x["informativo"] = True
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


# "R07" só no fim do nome (antes da extensão): "Rua R7", "QD R1", "R. R05" são logradouro/quadra, não revisão
RE_REV = re.compile(r"(?<![a-z])rev(?:isao)?\.?\s*\(?0*(\d+)|(?<![a-z0-9])r\.?0*(\d+)(?=\)?\s*(?:\.[a-z0-9]{1,5})?$)")
RE_NAO_REV = re.compile(r"(?:^|[^a-z])(?:rua|r|qd|quadra|lt|lote|av|avenida|trecho)\.?[\s-]*$")


def _busca_rev(s):
    m = RE_REV.search(s)
    return None if m and m[2] and RE_NAO_REV.search(s[:m.start()]) else m


def revisao_do_desenho(nome):
    m = _busca_rev(norm_rotulo(nome).replace("_", " "))
    return f"{int(m[1] or m[2]):02d}" if m else None


def so_ultima_revisao(arquivos):
    """Mesmo arquivo em várias revisões (rev 02, rev 03): fica só a mais nova. Devolve (ficam, descartados)."""
    por_base = {}
    for a in map(Path, arquivos):
        s = norm_rotulo(a.stem).replace("_", " ")
        m = _busca_rev(s)
        base = ((s[:m.start()] + s[m.end():] if m else s).strip(" -_"), a.suffix.lower())
        rev = int(revisao_do_desenho(a.name) or -1)
        por_base.setdefault(base, []).append((rev, a))
    ficam, fora = [], []
    for lista in por_base.values():
        lista.sort(key=lambda x: x[0])
        ficam.append(lista[-1][1])
        fora += [a for _, a in lista[:-1]]
    return [a for a in map(Path, arquivos) if a in ficam], fora


def _drenagem(nome, gap=None):
    """Arquivo do projeto de drenagem (GAP)? Pelo nome; sem pista no nome, pelas camadas de rede do desenho
    (modelos/gercon/camadas_cad.json)."""
    n = norm_rotulo(nome)
    if re.search(r"gap|drenag|pluvi", n):
        return True
    if re.search(r"pav|estrut|geometr|terrap|sinaliz|ilumin", n):
        return False
    return bool((gap or {}).get("redes_medidas"))


def _pv(x):
    return re.sub(r"\.0\b", "", norm_rotulo(x).replace(" ", ""))


def _rev(nome):
    r = revisao_do_desenho(nome)
    return int(r) if r else None


def _div_revisao(velho, novo, rotulo, onde):
    """Diferença por trecho entre o quadro usado antes (revisão anterior) e o da revisão maior."""
    pre = f"revisão: {rotulo}"
    ant = {(_pv(t["de"]), _pv(t["para"])): t for t in velho}
    nov = {(_pv(t["de"]), _pv(t["para"])): t for t in novo}
    tot = lambda ts: round(sum(t.get("comp") or 0 for t in ts), 2)
    out = [_div(f"{pre} — total da rede ({len(velho)} → {len(novo)} trechos; vale o da revisão maior)", tot(novo),
                tot(velho), onde, "revisão")]
    for s in sorted({t.get("secao") for t in velho + novo if t.get("secao")}):
        a, b = tot(t for t in velho if t.get("secao") == s), tot(t for t in novo if t.get("secao") == s)
        if a != b:
            out.append(_div(f"{pre} — total Ø{s:.2f}".replace(".", ","), b, a, onde, "revisão"))
    for k, t in ant.items():
        if k not in nov:
            out.append(_div(f"{pre} — {_nome(t)}: só na revisão anterior (saiu)", None, t["comp"], t["origem"], "revisão"))
    for k, t in nov.items():
        if k not in ant:
            out.append(_div(f"{pre} — {_nome(t)}: só na revisão maior (entrou)", t["comp"], None, t["origem"], "revisão"))
        elif (t["comp"], t.get("secao")) != (ant[k]["comp"], ant[k].get("secao")):
            out.append(_div(f"{pre} — {_nome(t)}: mudou", t["comp"], ant[k]["comp"], t["origem"], "revisão"))
    bl_a, bl_n = sum(t.get("bl") or 0 for t in velho), sum(t.get("bl") or 0 for t in novo)
    if bl_a != bl_n:
        out.append(_div(f"{pre} — bocas de lobo (coluna B.L)", bl_n, bl_a, onde, "revisão"))
    return out


def _revisao_dos_quadros(grupos, quadros_pdf, revs):
    """Quadro de revisão anterior à maior revisão do projeto de GAP no processo: troca pelo quadro da revisão maior
    impresso no PDF (quando legível) e lança a diferença por trecho; sem quadro legível, avisa."""
    rev_max = max((r for _, r in revs if r is not None), default=None)
    div = []
    for g in grupos.values():
        if not g.get("quadro") or rev_max is None:
            continue
        nome, rq = g["quadro"]
        if rq is None or rq >= rev_max:
            continue
        pares = {(_pv(t["de"]), _pv(t["para"])) for t in g["notas"]}
        cand = {}
        for arq, rv, pagina in quadros_pdf:
            if rv is None or rv <= rq or (_grupo(nome) and _grupo(arq) not in ("", _grupo(nome))):
                continue
            comuns = pares & {(_pv(t["de"]), _pv(t["para"])) for t in pagina}
            if comuns and len(comuns) * 2 >= min(len(pagina), len(pares)):
                cand.setdefault((arq, rv), []).append(pagina)
        maiores = ", ".join(n for n, r in revs if r == rev_max)
        if not cand:
            div.append(_div(f"revisão: quadro rev {rq:02d} × projeto REV{rev_max:02d} — o quadro da revisão maior não "
                            f"foi lido; usado o quadro rev {rq:02d} (conferir trecho a trecho)", None, None,
                            f"{nome}; {maiores}", "revisão"))
            continue
        def prioridade(chave):
            trechos = {(_pv(t["de"]), _pv(t["para"])) for p in cand[chave] for t in p}
            return chave[1], len(pares & trechos)

        arq, rv = max(cand, key=prioridade)
        paginas = cand[arq, rv]
        q = [t for pagina in paginas for t in pagina]
        if len(paginas) > 1:
            continuidade = all(_pv(a[-1]["para"]) == _pv(b[0]["de"]) for a, b in zip(paginas, paginas[1:]))
            if (not continuidade or len({(_pv(t["de"]), _pv(t["para"])) for t in q}) != len(q)
                    or len({t.get("rede") for t in g["notas"]}) > 1):
                div.append(_div(f"revisão: mantive o quadro rev {rq:02d}. Não confirmei a continuidade das páginas "
                                f"da revisão {rv:02d}. Confira os trechos.", None, None, f"{nome}; {arq}", "revisão"))
                continue
        rede = g["notas"][0].get("rede", "") if g["notas"] else ""
        ant = {(_pv(t["de"]), _pv(t["para"])): t for t in g["notas"]}
        novos = []
        for t in q:                                     # o PDF não imprime o escoramento: vem do quadro anterior
            a = ant.get((_pv(t["de"]), _pv(t["para"])))   # quando o trecho não mudou
            mesmo = a and (a.get("comp"), a.get("prof_mont"), a.get("prof_jus")) == \
                (t.get("comp"), t.get("prof_mont"), t.get("prof_jus"))
            novos.append(dict(t, rede=rede, escoramento=a.get("escoramento") if mesmo else t.get("escoramento")))
        div += _div_revisao(g["notas"], novos, f"quadro rev {rq:02d} × projeto REV{rv:02d}", f"{nome}; {arq}")
        g["notas"] = novos
    return div


def trechos_a_executar(notas, grupo, rede, decidir_executado=False):
    """Trechos do quadro da rede `grupo` sem os que a legenda do desenho marca como existentes ou executados
    (rede["trechos"][*]["classe"]; ficam em rede["fora_do_orcamento"]). decidir_executado (obra nova ou escopo a
    confirmar): o executado em outro contrato fica como linha zerada (`fora_legenda`, `comp_projeto`, `pv_fora`) para
    o orçamentista decidir incluir. Poço de ligação (`pv_ligacao`): a linha fica
    só com o PV (comprimento, BL, volumes e escoramento zerados); PV existente (`pv_existente`): a linha leva a marca
    e a 2b não conta o PV."""
    info = {(t.get("indice_quadro"), t["de"], t["para"]): t
            for t in rede.get("trechos") or [] if t.get("grupo") == grupo}
    out = []
    for indice, t in enumerate(notas):
        r = info.get((indice, t["de"], t["para"])) or info.get((None, t["de"], t["para"])) or {}
        if r.get("classe") == "executada" and decidir_executado:   # obra nova: a 2b põe a linha zerada num item
            out.append(dict(t, comp=0, bl=0, vol_esc=0, vol_reat=0, escoramento=0, fora_legenda=True,
                            comp_projeto=t.get("comp"), bl_projeto=t.get("bl") or 0,
                            pv_ligacao=bool(r.get("pv_ligacao")),
                            pv_fora=not r.get("pv_ligacao"),
                            origem=f"{t.get('origem', '')} — rede que o projeto marca como executada em outro "
                                   f"contrato ({r.get('legenda')}): fora do orçamento, decidir"))
            continue
        if r.get("classe") in FORA_DO_ORCAMENTO:
            if r.get("pv_ligacao"):
                out.append(dict(t, comp=0, bl=0, vol_esc=0, vol_reat=0, escoramento=0, pv_ligacao=True,
                                origem=f"{t.get('origem', '')} — poço de ligação à rede executada: o trecho "
                                       f"saiu (legenda do projeto: {r.get('legenda')}); fica o PV"))
            continue
        out.append(dict(t, pv_existente=True) if r.get("pv_existente") else t)
    return out


def levantamento(arquivos, escopo=None, o_que_entra=None):
    grupos, pav, pav_areas, arqs, erros, perfis = {}, [], [], [], [], []
    quadros_pdf, revs, redes, pav_recs, restauracoes = [], [], [], [], []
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
                dren = _drenagem(a.name, m["gap"])
                g["casados"] += [dict(c, drenagem=dren) for c in m["gap"].get("casados") or []]
                g["medido"] = g["medido"] or bool(m["gap"].get("casados"))
                pav_areas += m["pav"].get("areas") or []
                if m.get("rede"):
                    redes.append((_grupo(a.name), m["rede"]))
                pav_recs += [m["pav_rec"]] if m.get("pav_rec") and not dren else []
                restauracoes += [m["restauracao"]] if m.get("restauracao") else []
                perfis.append(("pav" not in norm_rotulo(a.name), not m["pav"].get("eixos"), m["pav"], a.name))
            tipo = "DWG"
        elif ext == ".pdf":
            m = medir_pdf(a)
            g["casados"] += [{"comp_rotulo": r["comp"], "comp_medido": None, "secao": r["secao"], "tipo": r["tipo"],
                              "texto": r["texto"], "origem": r["origem"], "drenagem": _drenagem(a.name)}
                             for r in m["rotulos"]]
            quadros_pdf += [(a.name, _rev(a.name), q) for q in ler_quadros_pdf(a)]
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
                    g["quadro"] = (a.name, _rev(a.name))
                    tipo = "quadro GAP"
                else:
                    p = ler_nota_pav(x)
                    pav += p
                    tipo = "nota PAV" if p else None
        if tipo:
            arqs.append({"nome": a.name, "sha256": _sha(a), "tipo": tipo})
            if tipo != "nota PAV" and _drenagem(a.name):
                revs.append((a.name, _rev(a.name)))
    perfis.sort(key=lambda x: x[:2])                    # eixos do DWG de pavimentação antes dos perfis da drenagem
    eixos, av_eixos = {}, []                            # todos os DWG da melhor categoria; via repetida: revisão maior
    for x in sorted((x for x in perfis if x[:2] == perfis[0][:2]), key=lambda x: -int(revisao_do_desenho(x[3]) or -1)):
        for e in x[2].get("eixos") or []:
            e0 = eixos.setdefault(e["nome"], e)
            if e0 is not e and round(e0["final"] - e0["inicio"], 2) != round(e["final"] - e["inicio"], 2):
                av_eixos.append(f"L. PAV: o eixo \"{e['nome']}\" aparece em dois DWG com extensão diferente "
                                f"({e0['final'] - e0['inicio']:.2f} m em {e0['origem']}; {e['final'] - e['inicio']:.2f} m "
                                f"em {e['origem']}) — usado o da revisão mais nova; conferir")
    eixos = list(eixos.values())
    av_eixos += [e["aviso"] for e in eixos if e.get("aviso")]
    trafego = next((x[2]["trafego"] for x in perfis if x[2].get("trafego")), None)
    div = _revisao_dos_quadros(grupos, quadros_pdf, revs)     # antes da legenda: ela classifica o quadro novo
    rede, ramais, recup, premissas, avisos, div_rede = levantar_ramais(
        redes, {k: g["notas"] for k, g in grupos.items()}, pav_recs, [p for p in pav if p.get("recomposicao")],
        restauracoes, escopo=escopo, o_que_entra=o_que_entra)
    trechos, sem = [], []
    for k, g in sorted(grupos.items()):
        trechos += trechos_a_executar(g["notas"], k, rede,    # o já executado (legenda) fica fora do orçamento
                                      decidir_executado=escopo in (None, "tudo", "a confirmar"))
        div += cruzar_gap(g["notas"], {"casados": g["casados"]} if g["casados"] else None, g["resumo"] or None)
        if g["notas"] and not g["medido"]:
            sem.append(f"GAP{' rede ' + k if k else ''}: sem medida própria — usado o quadro do projetista")
    if pav and not pav_areas:
        sem.append("PAV: sem área medida no desenho — usada a nota do projetista")
    return {"gap": {"trechos": trechos}, "pav": {"trechos": pav, "areas": pav_areas, "eixos": eixos,
                                                                "trafego": trafego}, "divergencias": div + div_rede,
            "sem_medida": sem, "erros": erros, "arquivos": arqs, "descartados": [a.name for a in descartados],
            "rede": rede, "ramais": ramais, "recuperacao": recup, "premissas": premissas, "avisos": avisos + av_eixos}
