#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Localização dos empreendimentos e mapa (TikZ + tiles do OpenStreetMap) para o relatório semanal.

Onde fica o empreendimento, nesta ordem:
  1. correção à mão em estado/_localizacoes.json  {"26.24.000002569-4": {"lat": -16.6, "lon": -49.3, "rotulo": "…"}};
  2. coordenadas geográficas escritas nos documentos ("Coordenadas Geográficas: -16.65, -49.39", "Latitude: … Longitude: …");
  3. coordenadas UTM dos levantamentos (E=671600 / N=8157200, fuso 22 Sul, SIRGAS 2000);
  4. o endereço ou o nome do loteamento no Termo de Aprovação, geocodificado no Nominatim (OpenStreetMap),
     limitado a Goiânia. Resultado guardado em estado/_geocode.json (uma consulta por endereço, no máximo 1/s).
Os tiles ficam em cache_mapa/ (política de uso do OSM: identificação no User-Agent, cache e pouco volume).

Uso:  python sei_mapa.py 26.24.000002569-4     → mostra a localização achada e a fonte
"""
from sei_arquivo import gravar_atomico
from sei_visibilidade import DADOS_PESSOAIS, NUMERO_SEI
import json
import math
import os
import re
import sys
import fcntl
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path.home() / "sei_coleta"
import sei_resumo as R  # noqa: E402

ARQ_MANUAL = BASE / "estado" / "_localizacoes.json"
ARQ_GEOCODE = BASE / "estado" / "_geocode.json"
PASTA_TILES = BASE / "cache_mapa"
USER_AGENT = "JaSEI-relatorio/1.0 (SEINFRA/GEREST, Prefeitura de Goiania)"
TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Goiânia e arredores: fora disto a coordenada é erro de leitura (ou 0,0 de formulário em branco)
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = -16.95, -16.40, -49.50, -49.05
SEDE_SEINFRA = re.compile(r"rua\s+21\b|santa\s+helena|park\s+lozandes|paço\s+municipal|74555-330|74884-900", re.I)
_ULTIMA_CONSULTA = [0.0]
_REDE_FORA = [False]       # 2026-11-09.5: 1ª falha de rede desliga a geocodificação até o fim do processo (eram ~20 × 20 s por processo)


def dentro(lat, lon):
    return LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX


# ------------------------------------------------------------ coordenadas nos documentos
NUM = r"(-?\d{1,2}[.,]\d{3,})"
GEO_PAR = re.compile(rf"coordenadas?\s+geogr[áa]ficas?\s*:?\s*{NUM}\s*[,;/ ]\s*{NUM}", re.I)
GEO_LAT = re.compile(rf"latitude\s*:?\s*{NUM}", re.I)
GEO_LON = re.compile(rf"longitude\s*:?\s*{NUM}", re.I)
UTM_E = re.compile(r"\bE\s*[=:]\s*(6\d{2}[.\s]?\d{3}(?:[.,]\d+)?)")
UTM_N = re.compile(r"\bN\s*[=:]\s*(8[.\s]?1\d{2}[.\s]?\d{3}(?:[.,]\d+)?)")


def _f(txt):
    """Grau decimal: aqui o separador é sempre decimal (-16,6869 ou -16.6869)."""
    return float(txt.replace(" ", "").replace(",", "."))


def _f_utm(txt):
    r"""Metros UTM como o levantamento escreve: "686.300,000", "686.300" ou "686300,00".

    O ponto pode ser milhar, ao contrário do grau decimal, então não dá para reaproveitar
    _f: trocar a vírgula por ponto em "686.300,000" produz "686.300.000", que o float()
    recusa — e era isso que apagava o processo do mapa.
    """
    t = txt.replace(" ", "")
    if "," in t:                                  # vírgula decimal: os pontos são milhar
        return float(t.replace(".", "").replace(",", "."))
    partes = t.split(".")
    if len(partes) > 2:
        # 2026-12-22 (auditoria): "8.163.625" (Norte agrupado sem vírgula) é milhar, não decimal.
        if len(partes) == 3 and len(partes[0]) == 1 and len(partes[1]) == 3 and len(partes[2]) == 3:
            return float("".join(partes))
        return float("".join(partes[:-1]) + "." + partes[-1])
    if len(partes) == 2 and len(partes[0]) <= 3 and len(partes[1]) == 3:  # 686.300 é milhar, não 686 vírgula 3
        return float("".join(partes))
    return float(t)


def utm_para_geo(e, n, fuso=22, sul=True):
    """UTM (SIRGAS 2000 ≈ WGS 84) para latitude/longitude em graus."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, e2 = 0.9996, f * (2 - f)
    ep2 = e2 / (1 - e2)
    x, y = e - 500000.0, n - (10000000.0 if sul else 0.0)
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    c1, t1 = ep2 * math.cos(p1) ** 2, math.tan(p1) ** 2
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lat), (fuso - 1) * 6 - 180 + 3 + math.degrees(lon)


def coordenadas_do_texto(texto):
    """(lat, lon, fonte) a partir de coordenadas geográficas ou UTM escritas no texto; None se não houver."""
    for m in GEO_PAR.finditer(texto):
        lat, lon = _f(m[1]), _f(m[2])
        if dentro(lat, lon):
            return lat, lon, "coordenadas geográficas no documento"
    lats = [_f(x) for x in GEO_LAT.findall(texto)]
    lons = [_f(x) for x in GEO_LON.findall(texto)]
    for lat, lon in zip(lats, lons):
        if dentro(lat, lon):
            return lat, lon, "latitude/longitude no documento"
    es = sorted(_f_utm(x) for x in UTM_E.findall(texto))
    ns = sorted(_f_utm(x) for x in UTM_N.findall(texto))
    if es and ns:
        lat, lon = utm_para_geo(es[len(es) // 2], ns[len(ns) // 2])
        if dentro(lat, lon):
            return lat, lon, "coordenadas UTM do levantamento (fuso 22S)"
    return None


# ------------------------------------------------------------ geocodificação
def _ler(arq):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        return {}


def geocodificar(consulta):
    """(lat, lon) no Nominatim, só dentro de Goiânia; guarda o resultado (inclusive o "não achou")."""
    ARQ_GEOCODE.parent.mkdir(parents=True, exist_ok=True)
    with ARQ_GEOCODE.with_suffix(".lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        return _geocodificar(consulta)


def _geocodificar(consulta):
    if not _consulta_valida(consulta):
        return None
    cache = _ler(ARQ_GEOCODE)
    chave = re.sub(r"\s+", " ", consulta.strip().lower())
    if chave in cache:
        r = cache[chave]
        return (r[0], r[1]) if r else None
    if _REDE_FORA[0]:
        return None
    espera = 1.1 - (time.time() - _ULTIMA_CONSULTA[0])
    if espera > 0:
        time.sleep(espera)
    _ULTIMA_CONSULTA[0] = time.time()
    params = {"q": f"{consulta}, Goiânia, Goiás, Brasil", "format": "json", "limit": 1, "countrycodes": "br",
              "viewbox": f"{LON_MIN},{LAT_MAX},{LON_MAX},{LAT_MIN}", "bounded": 1}
    try:
        req = urllib.request.Request(f"{NOMINATIM}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        r = [float(res[0]["lat"]), float(res[0]["lon"])] if res else None   # {"error": …} do Nominatim cai no except
    except (OSError, TimeoutError):
        _REDE_FORA[0] = True
        return None                                   # sem rede: não grava, tenta na próxima
    except Exception:
        return None
    if r and not dentro(*r):
        r = None
    cache[chave] = r
    gravar_atomico(ARQ_GEOCODE, json.dumps(cache, ensure_ascii=False, indent=0))
    return tuple(r) if r else None


LOCAL = [re.compile(r"localizad[oa]s?\s+n[ao]s?\s+(.+?)(?:,\s*(?:nesta|em)\s+|\s*[-–,]\s*goi[âa]nia|\.\s)", re.I),
         re.compile(r"situad[oa]s?\s+n[ao]s?\s+(.+?)(?:,\s*(?:nesta|em)\s+|\s*[-–,]\s*goi[âa]nia|\.\s)", re.I),
         re.compile(r"empreendimentos?\s+(.+?),\s*nesta\s+capital", re.I),
         re.compile(r"(?:loteamento|residencial|condom[íi]nio)\s+([^,.;]{3,60})", re.I)]
BAIRRO = re.compile(r"\b((?:Setor|Jardim|Jd\.|Jds\.|Residencial|Res\.|Vila|Parque|Conjunto|Loteamento|Bairro)\s+"
                    r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ú]+(?:\s+(?:d[aeo]s?\s+|D[AEO]S?\s+)?[A-ZÁÉÍÓÚÂÊÔÃÕÇ0-9][\wÀ-ú]*){0,3})")
ABREV = ((r"\bJds?\.\s*", "Jardim "), (r"\bRes\.\s*", "Residencial "), (r"\bAv\.\s*", "Avenida "), (r"\bSt\.\s*", "Setor "))


def variantes(c):
    """"Jd. Colorado I" → "Jardim Colorado I", "Jardim Colorado"; "Setor Jardim X" → "Jardim X"; caixa alta → título."""
    for pad, novo in ABREV:
        c = re.sub(pad, novo, c, flags=re.I)
    if c.isupper():
        c = " ".join(w if re.fullmatch(r"[IVX]+|[A-Z]{1,3}-?\d+", w) else w.capitalize() for w in c.split())
    saida = [c]
    sem_num = re.sub(r"\s+(?:[IVX]+|\d+)$", "", c)
    sem_setor = re.sub(r"^(?:Setor|Bairro|Loteamento)\s+(?=(?:Jardim|Vila|Parque|Residencial|Conjunto)\b)", "", sem_num, flags=re.I)
    for v in (sem_num, sem_setor):
        if v not in saida:
            saida.append(v)
    return saida


_DOC_PROIBIDO = re.compile(
    r"\b(?:CNPJ|CNH|CREA|CAU|OAB|SEI|processo|contrato|of[ií]cio|despacho|protocolo|documento|requerimento|"
    r"decreto|portaria|lei|cpf|rg|matr[ií]cula|siape|telefone|celular|e-?mail|cid|laudo)\b"
    r"|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{3}\s+\d{3}\s+\d{3}[\s-]*\d{2}|\d{6,}|[\[\]()]",
    re.I,
)
_PAL = r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wÀ-ú-]*"
_CON = r"(?:d[aeo]s?\s+|D[AEO]S?\s+|e\s+)"
_SUF = r"(?:\s+(?:[IVX]+|\d{1,3}))?"
_LOGRADOURO_EXATO = re.compile(
    r"^(?i:Rua|R\.|Avenida|Av\.|Alameda|Al\.|Travessa|Tv\.|Rodovia|Rod\.|Estrada|Pra[çc]a|Viela|Marginal)"
    rf"\s+(?:[A-Za-z]{{1,3}}-?\d{{1,4}}|\d{{1,4}}º?(?:\s+{_CON}{_PAL})?|{_PAL}(?:\s+{_CON}?{_PAL}){{0,4}}){_SUF}$"
)
_BAIRRO_EXATO = re.compile(
    r"^(?i:Setor|St\.|Jardim|Jd\.|Jds\.|Residencial|Res\.|Vila|Parque|Pq\.|Conjunto|Loteamento|Bairro|Ch[áa]cara|Condom[íi]nio)"
    rf"\s+{_PAL}(?:\s+{_CON}?{_PAL}){{0,4}}{_SUF}$"
)


def _texto_proibido(t):
    return bool(DADOS_PESSOAIS.search(t) or NUMERO_SEI.search(t) or _DOC_PROIBIDO.search(t))


def _limpar_componente(c):
    c = re.sub(r"\s*\bCEP\b.*$", "", c, flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"\bAPM\s*\d+\b|\bQd\.?\s*\w+|\bLt\.?\s*\w+|\s[–-](?=\s*[–-])|[–-]\s*$", " ", c)).strip(" ,-–")


def _componente_reconhecido(p):
    p = _limpar_componente(p)
    if not p or _texto_proibido(p):
        return None
    if _LOGRADOURO_EXATO.fullmatch(p) or _BAIRRO_EXATO.fullmatch(p):
        return p
    if p.isupper():
        pt = " ".join(w.lower() if w in ("DE", "DA", "DO", "DOS", "DAS", "E") else (
            w if re.fullmatch(r"[IVX]+|[A-Z]{1,3}-?\d+", w) else w.capitalize()) for w in p.split())
        if _LOGRADOURO_EXATO.fullmatch(pt) or _BAIRRO_EXATO.fullmatch(pt):
            return p
    return None


def _consulta_valida(c):
    if not isinstance(c, str):
        return False
    c = c.strip()
    if not 3 <= len(c) <= 120 or SEDE_SEINFRA.search(c) or _texto_proibido(c):
        return False
    partes = [x.strip() for x in c.split(",")]
    return 1 <= len(partes) <= 2 and all(_componente_reconhecido(x) for x in partes)


def _processo_restrito(numero):
    try:
        pasta = R.achar_pasta(numero)
        reg = R.ler_json(pasta / "dados.json") if pasta else {}
        estado = R.estado_do_processo(numero)
        return bool(reg.get("acesso_restrito") or reg.get("restrito")
                    or estado.get("acesso_coletado") == "restrito")
    except Exception:
        return True


def consultas_do_texto(texto):
    """Endereços para geocodificar, do mais preciso ao mais geral, sem o endereço da sede da SEINFRA."""
    vistos, saida = set(), []

    def por(c):
        # 2026-12-22 (auditoria): só componentes reconhecidos de endereço vão ao geocodificador.
        if not _consulta_valida(c):
            return
        for v in variantes(c):
            if _consulta_valida(v) and v.lower() not in vistos:
                vistos.add(v.lower())
                saida.append(v)
    for pad in LOCAL:
        for m in pad.finditer(texto):
            trecho = m[1]
            partes = [p.strip() for p in re.split(r"\s+[-–]\s+|\s*,\s*", trecho) if p.strip()]
            bairros, ruas = [], []
            for p in partes:
                if re.match(r"(?:rua|r\.|av|avenida|alameda|al\.|travessa|tv\.|rodovia|rod\.|estrada|pra[çc]a|viela|marginal)\b", p, re.I):
                    cand = _componente_reconhecido(re.split(r"\s+c/\s*|\s+com\s+", p, flags=re.I)[0])
                    if cand and (_LOGRADOURO_EXATO.fullmatch(cand) or cand.isupper()):
                        ruas.append(cand)
                else:
                    cand = _componente_reconhecido(p)
                    if cand:
                        bairros.append(cand)
            for r_ in ruas:
                for b_ in bairros:
                    por(f"{r_}, {b_}")
            for b_ in bairros:
                por(b_)
            for r_ in ruas:
                por(r_)
    for m in BAIRRO.finditer(texto):
        cand = _componente_reconhecido(m[1])
        if cand:
            por(cand)
    return saida[:10]


# ------------------------------------------------------------ localização de um processo
def localizar(numero, textos, rotulo="", extras=(), *, restrito=None):
    """{"lat", "lon", "fonte", "rotulo"} do empreendimento ou None. textos: [(nome, texto)], o Termo primeiro."""
    manual = _ler(ARQ_MANUAL).get(R.formatar_numero(numero)) or _ler(ARQ_MANUAL).get(numero)
    if manual and "lat" in manual and "lon" in manual:
        return {"lat": float(manual["lat"]), "lon": float(manual["lon"]), "fonte": "informada à mão",
                "rotulo": manual.get("rotulo") or rotulo}
    for nome, txt in textos:
        c = coordenadas_do_texto(txt)
        if c:
            return {"lat": c[0], "lon": c[1], "fonte": f"{c[2]} ({nome})", "rotulo": rotulo}
    if restrito is None:
        restrito = _processo_restrito(numero)
    if restrito:
        return None
    for nome, txt in textos[:2]:                       # endereço: só o Termo e o pedido (o resto traz muito endereço solto)
        for q in consultas_do_texto(txt):
            g = geocodificar(q)
            if g:
                return {"lat": g[0], "lon": g[1], "fonte": f"endereço geocodificado no OpenStreetMap: “{q}”", "rotulo": rotulo or q}
    for q in extras:                                   # bairros e endereços do mapa de processos (sem a sede da SEINFRA)
        for v in ([] if not _consulta_valida(q) else variantes(q)):
            if not _consulta_valida(v):
                continue
            g = geocodificar(v)
            if g:
                return {"lat": g[0], "lon": g[1], "fonte": f"bairro geocodificado no OpenStreetMap: “{v}” (aproximado)",
                        "rotulo": rotulo or v}
    return None


# ------------------------------------------------------------ mapa
def _px(lat, lon, z):
    n = 256 * 2 ** z
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def baixar_tile(z, x, y):
    arq = PASTA_TILES / str(z) / str(x) / f"{y}.png"
    if arq.exists() and arq.stat().st_size > 100:
        return arq
    arq.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(TILES.format(z=z, x=x, y=y), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            dados = resp.read()
        if not dados.startswith(b"\x89PNG"):
            return None
        gravar_atomico(arq, dados)
        return arq
    except Exception:
        return None


def mapa_tikz(pontos, largura_cm=10.5, altura_cm=7.5, px_por_cm=95, zoom_max=16, contexto=()):
    """TikZ de um mapa com os pontos numerados. pontos: [{"lat","lon","n"}]; contexto: [{"lat","lon"}] em cinza
    (aprovações anteriores), sem mudar o enquadramento. Devolve "" se faltar tile (sem rede e sem cache)."""
    if not pontos:
        return ""
    W, H = largura_cm * px_por_cm, altura_cm * px_por_cm
    margem = 60
    z = zoom_max
    while z > 9:
        xs, ys = zip(*(_px(p["lat"], p["lon"], z) for p in pontos))
        if max(xs) - min(xs) <= W - 2 * margem and max(ys) - min(ys) <= H - 2 * margem:
            break
        z -= 1
    xs, ys = zip(*(_px(p["lat"], p["lon"], z) for p in pontos))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    x0, y0 = cx - W / 2, cy - H / 2
    escala = 1 / px_por_cm                             # px → cm
    t = [rf"\begin{{tikzpicture}}[x=1cm,y=1cm]",
         rf"\clip (0,0) rectangle ({largura_cm:.2f},{altura_cm:.2f});"]
    for tx in range(int(x0 // 256), int((x0 + W) // 256) + 1):
        for ty in range(int(y0 // 256), int((y0 + H) // 256) + 1):
            if not (0 <= ty < 2 ** z):
                continue
            arq = baixar_tile(z, tx % 2 ** z, ty)
            if not arq:
                return ""
            px, py = tx * 256 - x0, ty * 256 - y0
            t.append(rf"\node[anchor=north west,inner sep=0pt] at ({px * escala:.3f},{altura_cm - py * escala:.3f})"
                     rf"{{\includegraphics[width={256 * escala:.3f}cm]{{{arq}}}}};")
    t.append(rf"\fill[white,opacity=0.25] (0,0) rectangle ({largura_cm:.2f},{altura_cm:.2f});")   # tiles mais claros: o ponto se destaca

    def pos(p):
        px, py = _px(p["lat"], p["lon"], z)
        return (px - x0) * escala, altura_cm - (py - y0) * escala
    for p in contexto:
        x, y = pos(p)
        if 0 <= x <= largura_cm and 0 <= y <= altura_cm:
            t.append(rf"\fill[gray!70,draw=white,line width=0.6pt] ({x:.3f},{y:.3f}) circle (0.09);")
    for p in pontos:
        x, y = pos(p)
        t.append(rf"\node[circle,fill=mapaazul,draw=white,line width=1pt,text=white,inner sep=1.2pt,minimum size=0.42cm,"
                 rf"font=\scriptsize\bfseries] at ({x:.3f},{y:.3f}) {{{p['n']}}};")
    t.append(rf"\node[anchor=south east,fill=white,fill opacity=0.8,text opacity=1,inner sep=1.5pt,font=\tiny] "
             rf"at ({largura_cm:.2f},0) {{\textcopyright{{}} colaboradores do OpenStreetMap}};")
    t.append(rf"\draw[gray!60,line width=0.4pt] (0,0) rectangle ({largura_cm:.2f},{altura_cm:.2f});")
    t.append(r"\end{tikzpicture}")
    return "\n".join(t)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    pasta = R.achar_pasta(sys.argv[1])
    if not pasta:
        print("processo não encontrado")
        return 1
    docs = sorted((pasta / "documentos").glob("*.txt"), key=lambda a: (not re.search(r"termo.{0,25}aprova", a.name, re.I), a.name))
    textos = [(a.name, a.read_text(encoding="utf-8", errors="replace")) for a in docs]
    print(localizar(sys.argv[1], textos))
    return 0


if __name__ == "__main__":
    sys.exit(main())
