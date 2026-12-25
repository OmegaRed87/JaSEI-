#!/usr/bin/env python3
"""Leitura de arquivos de CAD (DWG/DXF) para a análise profunda (2026-10-25.1).

O DWG é lido pelo LibreDWG (dwgread -O JSON, compilado em ~/.local/bin; o dwg2dxf perde as entidades dos DWG
2010+ que chegam ao SEI); o DXF, pelo ezdxf. Os dois viram o mesmo modelo simples (linhas, polilinhas, arcos,
círculos, textos, blocos inseridos com atributos, cotas, hachuras), de onde saem o resumo em texto (camadas, blocos
contados, áreas de polígonos fechados e de hachuras, comprimentos por camada, cotas medidas × escritas, textos por
camada — projeto primeiro, base cadastral por último —, com número vizinho juntado ao rótulo e números soltos
resumidos; cada folha em [folha:<nome>]) e as imagens (folha ativa, modelo, uma por folha com viewport e, em desenho
grande, 4 quadrantes; até MAX_IMAGENS), gravados em documentos/NNN_dwg.txt e NNN_dwg_pN.png.
O índice documentos/_cad.txt lista todos os DWG/DXF do processo e diz se o processo não tem nenhum.
Resultado guardado em cache_dwg/<id>/ (chave: tamanho e data do arquivo), então a segunda profunda é imediata.

Uso:
  python sei_dwg.py PASTA_DO_PROCESSO        prepara os DWG/DXF da pasta (o robô chama antes da profunda)
  python sei_dwg.py --arquivo ARQ.dwg SAIDA   lê um arquivo só (teste): SAIDA.txt e SAIDA_pN.png
"""
import fcntl
import json
import hashlib
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path

BASE = Path(__file__).resolve().parent
CACHE = BASE / "cache_dwg"
VERSAO_LEITOR = 12                  # inventário de layouts e imagens com Form XObjects
MAX_MORTES = 2                      # novas tentativas quando o leitor morre por sinal (falta de memória); na 3ª, erro definitivo
TIMEOUT_DWGREAD = 240               # s por arquivo no dwgread
TIMEOUT_LER = 600                   # s por arquivo no resumo + imagens (subprocesso: o robô não trava); 2026-11-13: 420 → 600, imagem de todas as folhas (25 folhas = 210 s)
REPETIR_FALHA = 24 * 3600            # s: desenho que falhou sozinho só é relido depois disso (ou se o arquivo ou o leitor mudar)
TEMPO_TOTAL = 25 * 60               # s no máximo por profunda; o que sobrar fica para a próxima (cache); 2026-11-13: 15 → 25 min
MAX_JSON_MB = 1500                  # 2026-11-12: o JSON é lido aos poucos (ler_json_grande); o que pesa é MAX_OBJETOS
MAX_OBJETOS = 1_500_000             # objetos úteis na memória; topografia com 1,27 milhão deu pico de 2,2 GB e 180 s
BLOCO_JSON = 4 << 20                # caracteres lidos do JSON por vez
OBJETOS_USADOS = {"LAYER", "BLOCK_HEADER", "LAYOUT"}
ENTIDADES_USADAS = {"LINE", "LWPOLYLINE", "POLYLINE_2D", "POLYLINE_3D", "ARC", "CIRCLE", "TEXT", "MTEXT", "INSERT",
                    "MINSERT", "POINT", "VIEWPORT", "HATCH", "MULTILEADER", "ATTRIB", "VERTEX_2D", "VERTEX_3D"}
# campos que o do_json lê de cada objeto; campo novo no do_json entra aqui também (test_dwg_json_grande confere)
CAMPOS_USADOS = {"act_measurement", "attachment", "attribs", "base_pt", "block_header", "center", "color",
                 "ctx.content.txt.default_text", "ctx.content.txt.direction", "ctx.content.txt.location",
                 "ctx.text_height", "end", "end_angle", "entities", "entity", "entmode", "flag", "handle", "height",
                 "ins_pt", "invisible", "layer", "layout", "layout_name", "name", "object", "paths", "point", "points",
                 "radius", "rotation", "scale", "start", "start_angle", "tab_order", "tag", "text", "text_height",
                 "text_midpt", "text_value", "twist_angle", "user_text", "vertex", "VIEWCTR", "VIEWSIZE",
                 "view_target", "width", "x", "x_axis_dir", "y"}
MAX_TEXTOS = 350                    # linhas de texto (TEXT/MTEXT/atributos) por arquivo
MAX_COTAS = 150
MAX_AREAS = 60
MAX_LINHAS_TABELA = 200             # 2026-11-09.6: inserções por tabela de atributos de bloco…
MAX_LINHAS_TABELAS_ARQ = 400        # …e linhas de tabelas por arquivo (topografia tem blocos com milhares de pontos)
MAX_CHARS = 30000                   # tamanho máximo do NNN_dwg.txt
COTA_CAMADA = 40                    # 2026-11-09.7: textos garantidos por camada antes de repartir o resto de MAX_TEXTOS
MAX_IMAGENS = 10                    # 2026-11-13: só limita os quadrantes; toda folha com viewport tem imagem
LADO_IMAGEM = 2400                  # px do lado maior da imagem
ENTIDADES_QUADRANTES = 400          # acima disto, além da visão geral, 4 quadrantes ampliados
PROFUNDIDADE_BLOCOS = 4             # blocos dentro de blocos
UNIDADES = {0: "sem unidade", 1: "polegada", 2: "pé", 4: "mm", 5: "cm", 6: "m", 7: "km"}


def dwgread():
    return shutil.which("dwgread") or next((str(p) for p in (Path.home() / ".local/bin/dwgread",
                                                               Path("/usr/local/bin/dwgread")) if p.exists()), "")


def disponivel():
    try:
        import pymupdf  # noqa: F401
    except Exception:
        return False
    return bool(dwgread())


def formato_de(arq):
    try:
        with open(arq, "rb") as f:
            cab = f.read(32)
    except Exception:
        return ""
    if cab[:3] == b"AC1":
        return "dwg"
    if re.match(rb"\s*0\s*\r?\nSECTION", cab):
        return "dxf"
    return ""


def versao_dwg(arq):
    nomes = {"AC1009": "R12", "AC1012": "R13", "AC1014": "R14", "AC1015": "2000", "AC1018": "2004",
             "AC1021": "2007", "AC1024": "2010", "AC1027": "2013", "AC1032": "2018"}
    try:
        with open(arq, "rb") as f:
            c = f.read(6).decode("ascii", "ignore")
    except Exception:
        return ""
    return f"AutoCAD {nomes.get(c, c)}"


# ------------------------------------------------------------ modelo comum
# Entidade: {"t": LINE|PLINE|ARC|CIRCLE|TEXT|INSERT|DIM|POINT|HATCH|VPORT, "cam": camada,
#            "esp": "modelo"|"folha" (a ativa)|"folha:<nome>" (as outras), ...}
#   LINE p1 p2 · PLINE pts fechada · ARC c r a1 a2 (rad) · CIRCLE c r · TEXT p h rot txt [ancora: MTEXT 1–9]
#   INSERT bloco p sx sy rot atr=[(tag, valor, p, h, rot)] · DIM med txt p · POINT p · HATCH area pts padrao aneis
#   Todas: "cor" = índice de cor AutoCAD (ACI) já resolvido (DUCAMADA → cor da camada). HATCH "aneis" = anéis da
#   fronteira sem os contornos de texto; "area" = par-ímpar (ilha desconta). Soma sem sobreposição: area_uniao().
# Desenho: {"ents": [...], "blocos": {nome: {"base": (x, y), "ents": [...]}}, "unid": int,
#           "folhas": [nomes], "folha_ativa": nome, "aviso": ""}

def limpar(t):
    t = re.sub(r"\\[A-Za-z][^;\\]*;|\\[PLlOoKk]|[{}]", " ", t or "")          # códigos de formatação do MTEXT
    t = re.sub(r"%%[cC]", "Ø", t)
    t = re.sub(r"%%[dD]", "°", t)
    t = re.sub(r"%%[pP]", "±", t)
    t = t.replace("%%%", "%")                                         # %%% = % literal
    return re.sub(r"\s+", " ", t).strip()


def conserta(s):
    """O JSON do LibreDWG mistura UTF-8 com bytes soltos do codepage do desenho: lido em latin-1, cada
    texto volta a UTF-8 quando for UTF-8 válido."""
    if not isinstance(s, str):
        return ""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return s


def xy(p):
    return (float(p[0]), float(p[1])) if p is not None and len(p) >= 2 else None


_NAN = re.compile(r'(":\s*|[\[,]\s*)(-?)(nan|inf)\b')


def _sem_nan(t):
    """O dwgread grava "-nan"/"inf" (texto com altura indefinida), que não é JSON: vira NaN/Infinity, que o json lê."""
    return _NAN.sub(lambda m: m[1] + ("NaN" if m[3] == "nan" else m[2] + "Infinity"), t)


def ler_json_grande(caminho):
    """HEADER e objetos úteis do JSON do dwgread, lido aos poucos: desenho grande passa de 500 MB em JSON e não
    cabe inteiro na memória do Pi. Guarda só os tipos e os campos que o do_json usa."""
    dec = json.JSONDecoder(strict=False)     # 25/12/2026: o dwgread grava tabulação solta dentro de textos (sólidos 3D)
    with open(caminho, encoding="latin-1") as f:
        buf, pos = _sem_nan(f.read(BLOCO_JSON)), 0

        def encher():
            nonlocal buf, pos
            novo = f.read(BLOCO_JSON)
            buf, pos = _sem_nan(buf[pos:] + novo), 0   # de novo no buffer todo: um "-nan" cortado no bloco anterior
            if len(buf) > 30 * BLOCO_JSON:
                raise RuntimeError("JSON do DWG com objeto grande demais ou malformado")
            return bool(novo)

        def sinal():                                 # próximo caractere que não é espaço nem separador
            nonlocal pos
            while True:
                while pos < len(buf) and buf[pos] in " \t\r\n,:":
                    pos += 1
                if pos < len(buf) or not encher():
                    return buf[pos:pos + 1]

        def valor():
            nonlocal pos
            while True:
                sinal()
                try:
                    v, fim = dec.raw_decode(buf, pos)
                except json.JSONDecodeError:
                    fim = None
                if fim is not None and fim < len(buf):   # só vale com algo depois: número cortado no bloco engana
                    pos = fim
                    return v
                if not encher():
                    if fim is None:
                        raise RuntimeError("JSON do DWG truncado")
                    pos = fim
                    return v

        header, objs, ignorados = {}, [], 0
        if sinal() != "{":
            raise RuntimeError("JSON do DWG fora do formato esperado")
        pos += 1
        while sinal() == '"':
            chave = valor()
            if chave != "OBJECTS":
                v = valor()
                if chave == "HEADER":
                    header = v
                continue
            if sinal() != "[":
                raise RuntimeError("JSON do DWG fora do formato esperado")
            pos += 1
            while sinal() not in ("]", ""):
                o = valor()
                t = o.get("entity", "")
                if o.get("object") in OBJETOS_USADOS or t in ENTIDADES_USADAS or t.startswith("DIMENSION"):
                    if len(objs) >= MAX_OBJETOS:
                        raise RuntimeError(f"desenho grande demais para o robô (mais de {MAX_OBJETOS} objetos)")
                    objs.append({k: o[k] for k in o.keys() & CAMPOS_USADOS})
                else:
                    ignorados += "entity" in o
            if sinal() != "]":
                raise RuntimeError("JSON do DWG truncado")
            pos += 1
        if sinal() != "}":
            raise RuntimeError("JSON do DWG truncado")
        pos += 1
        if sinal():
            raise RuntimeError("JSON do DWG com dados depois do objeto raiz")
    # 25/12/2026: modelo 3D saía como "0 entidades", e a análise podia tomar a prancha por vazia
    if ignorados >= 1000 and sum(bool(o.get("entity")) for o in objs) < 20:
        raise RuntimeError(f"desenho em 3D ou com elementos especiais, que o robô não lê ({ignorados} elementos)")
    return header, objs


def do_json(arq):
    """Desenho a partir do DWG (dwgread -O JSON)."""
    exe = dwgread()
    if not exe:
        raise RuntimeError("dwgread (LibreDWG) não instalado")
    with tempfile.TemporaryDirectory(dir=str(CACHE) if CACHE.exists() else None) as tmp:
        saida = Path(tmp) / "d.json"
        try:
            # timeout: o leitor se limita sozinho mesmo se quem o chamou morrer (--foreground: fica no mesmo grupo)
            r = subprocess.run(["timeout", "--foreground", "-k", "10", str(TIMEOUT_DWGREAD), "nice", "-n", "15", exe, "-O", "JSON", "-o", str(saida), str(arq)],
                               capture_output=True, text=True, timeout=TIMEOUT_DWGREAD + 20)   # folga: o "timeout -k 10" mata o dwgread antes (agy r7 A6)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"leitura do DWG passou de {TIMEOUT_DWGREAD} s")
        if not saida.exists() or saida.stat().st_size < 1000:
            erro = [l for l in (r.stderr or r.stdout or "").splitlines() if "ERROR" in l]
            raise RuntimeError("o LibreDWG não conseguiu ler o arquivo"
                               + (f" ({erro[-1].strip()[:120]})" if erro else f" (código {r.returncode})"))
        if saida.stat().st_size > MAX_JSON_MB * 1_000_000:
            raise RuntimeError(f"desenho grande demais para o robô ({saida.stat().st_size / 1e6:.0f} MB em JSON)")
        header, objs = ler_json_grande(saida)
    hnd = lambda o: (o.get("handle") or [0, 0, 0])[-1]
    ref = lambda r: r[-1] if isinstance(r, list) and r else None
    por_h = {hnd(o): o for o in objs}
    camadas = {hnd(o): conserta(o.get("name", "")) for o in objs if o.get("object") == "LAYER"}
    cor_idx = lambda c: c.get("index", 256) if isinstance(c, dict) else (c if isinstance(c, int) else 256)
    cor_cam = {hnd(o): abs(cor_idx(o.get("color"))) % 256 or 7 for o in objs if o.get("object") == "LAYER"}

    def converte(o, esp):
        t = o.get("entity", "")
        if o.get("invisible"):
            return None
        ci = cor_idx(o.get("color"))
        e = {"cam": camadas.get(ref(o.get("layer")), "?"), "esp": esp,
             "cor": cor_cam.get(ref(o.get("layer")), 7) if ci in (0, 256) else abs(ci)}
        if t == "LINE":
            e.update(t="LINE", p1=xy(o.get("start")), p2=xy(o.get("end")))
        elif t == "LWPOLYLINE":
            pts = [xy(p) for p in o.get("points") or []]
            e.update(t="PLINE", pts=[p for p in pts if p], fechada=bool((o.get("flag") or 0) & 512))
        elif t in ("POLYLINE_2D", "POLYLINE_3D"):
            vs = [por_h.get(ref(v)) for v in o.get("vertex") or []]
            pts = [xy(v.get("point")) for v in vs if v and v.get("point")]
            e.update(t="PLINE", pts=[p for p in pts if p], fechada=bool((o.get("flag") or 0) & 1))
        elif t == "ARC":
            e.update(t="ARC", c=xy(o.get("center")), r=float(o.get("radius") or 0),
                     a1=float(o.get("start_angle") or 0), a2=float(o.get("end_angle") or 0))
        elif t == "CIRCLE":
            e.update(t="CIRCLE", c=xy(o.get("center")), r=float(o.get("radius") or 0))
        elif t in ("TEXT", "MTEXT"):
            txt = limpar(conserta(o.get("text_value") if t == "TEXT" else o.get("text")))
            if not txt:
                return None
            if t == "MTEXT":
                ax = o.get("x_axis_dir") or [1, 0]
                rot = math.atan2(ax[1], ax[0])
                h = float(o.get("text_height") or 1)
            else:
                rot, h = float(o.get("rotation") or 0), float(o.get("height") or 1)
            e.update(t="TEXT", p=xy(o.get("ins_pt")), h=h, rot=rot, txt=txt)
            if t == "MTEXT":                         # 2026-11-11: 1–3 = ponto no topo, 4–6 no meio, 7–9 no pé
                e["ancora"] = int(o.get("attachment") or 1)
        elif t == "INSERT" or t == "MINSERT":
            bh = por_h.get(ref(o.get("block_header"))) or {}
            atr = []
            for a in o.get("attribs") or []:
                a = por_h.get(ref(a))
                if a and not a.get("invisible") and limpar(conserta(a.get("text_value"))):
                    atr.append((conserta(a.get("tag", "")), limpar(conserta(a.get("text_value"))), xy(a.get("ins_pt")),
                                float(a.get("height") or 1), float(a.get("rotation") or 0)))
            sc = o.get("scale") or [1, 1, 1]
            e.update(t="INSERT", bloco=conserta(bh.get("name", "?")), p=xy(o.get("ins_pt")), sx=float(sc[0] or 1),
                     sy=float(sc[1] or 1), rot=float(o.get("rotation") or 0), atr=atr)
        elif t.startswith("DIMENSION"):
            med = o.get("act_measurement")
            e.update(t="DIM", med=float(med) if isinstance(med, (int, float)) else None,
                     txt=limpar(conserta(o.get("user_text"))), p=xy(o.get("text_midpt")))
        elif t == "POINT":
            e.update(t="POINT", p=(float(o.get("x") or 0), float(o.get("y") or 0)))
        elif t == "VIEWPORT":
            if not o.get("VIEWSIZE") or not o.get("VIEWCTR"):
                return None
            e.update(t="VPORT", c=xy(o.get("center")), w=float(o.get("width") or 0), h=float(o.get("height") or 0),
                     vctr=xy(o.get("VIEWCTR")), vsize=float(o["VIEWSIZE"]), alvo=xy(o.get("view_target")) or (0, 0),
                     giro=float(o.get("twist_angle") or 0))
        elif t == "HATCH":                           # 2026-11-09.7: área pela fronteira; 2026-11-09.10: sem texto
            paths = [p for p in o.get("paths") or [] if not (p.get("flag") or 0) & 8]   # bit 8: contorno de texto
            aneis = [anel_hachura(p) for p in paths]
            externos = [a for p, a in zip(paths, aneis) if (p.get("flag") or 0) & 17]  # 1 externo, 16 mais externo
            externos = externos or sorted(aneis, key=area_poligono)[-1:]
            area = area_hachura(aneis)
            if area <= 0:
                return None
            e.update(t="HATCH", area=area, pts=max(externos, key=len), padrao=conserta(o.get("name", "")),
                     aneis=[a for a in aneis if len(a) >= 3])
        elif t == "MULTILEADER":                     # 2026-11-09.7: o texto do chamada entra como TEXT
            txt = limpar(conserta(o.get("ctx.content.txt.default_text")))
            if not txt:
                return None
            ax = o.get("ctx.content.txt.direction") or [1, 0]
            e.update(t="TEXT", p=xy(o.get("ctx.content.txt.location")), h=float(o.get("ctx.text_height") or 1),
                     rot=math.atan2(ax[1], ax[0]), txt=txt)
        else:
            return None                              # LEADER é só linha
        return e

    ents = []
    for o in objs:
        modo = o.get("entmode")
        if o.get("entity") and modo in (1, 2) and o.get("entity") not in ("ATTRIB", "SEQEND", "VERTEX_2D", "VERTEX_3D"):
            e = converte(o, "modelo" if modo == 2 else "folha")
            if e:
                ents.append(e)
    blocos, outras, ativa = {}, [], ""
    for o in objs:
        if o.get("object") == "BLOCK_HEADER":
            nome = conserta(o.get("name", ""))
            filhos = [por_h[ref(r)] for r in o.get("entities") or [] if ref(r) in por_h]
            if nome.lower().startswith("*paper_space"):
                # 2026-11-09.7: as outras folhas (*Paper_SpaceN, entmode 0) são lidas como "folha:<nome>"
                lay = por_h.get(ref(o.get("layout"))) or {}
                fl = conserta(lay.get("layout_name", "")) or nome
                if any(f.get("entmode") == 1 for f in filhos[:5]):  # só a folha ativa tem entmode 1 (todas podem se chamar *Paper_Space)
                    ativa = fl
                else:
                    outras.append((lay.get("tab_order") or 0, fl, filhos))
                continue
            if nome.lower().startswith("*model_space"):
                continue
            blocos[nome] = {"base": xy(o.get("base_pt")) or (0.0, 0.0),
                            "ents": [f for f in (converte(x, "bloco") for x in filhos) if f]}
    for _, fl, filhos in sorted(outras, key=lambda x: x[0]):         # textos e imagem de todas
        ents += [e for e in (converte(x, f"folha:{fl}") for x in filhos) if e]
    layouts = sorted((o for o in objs if o.get("object") == "LAYOUT"), key=lambda o: o.get("tab_order") or 0)
    folhas = [conserta(o.get("layout_name", "")) for o in layouts]
    return {"ents": ents, "blocos": blocos, "unid": header.get("INSUNITS", 0),
            "folhas": [f for f in folhas if f and f.lower() != "model"], "folha_ativa": ativa, "aviso": ""}


def anel_hachura(p):
    """Pontos de um caminho de fronteira de HATCH (JSON do LibreDWG): polilinha ou segmentos.
    shortcut: arco/elipse por 8 cordas, bulge e spline pelos vértices/pontos de controle; basta para área, não para
    medir perímetro curvo."""
    if p.get("polyline_paths"):
        return [q for q in (xy(v.get("point")) for v in p["polyline_paths"]) if q]
    pts = []
    for s in p.get("segs") or []:
        tipo = s.get("curve_type")
        if tipo == 1:
            pts.append(xy(s.get("first_endpoint")))
        elif tipo in (2, 3) and s.get("center"):
            c = xy(s["center"])
            mx, my = (float(s.get("radius") or 0), 0.0) if tipo == 2 else xy(s.get("endpoint")) or (0.0, 0.0)
            k = 1.0 if tipo == 2 else float(s.get("minor_major_ratio") or 1)
            a1, a2 = float(s.get("start_angle") or 0), float(s.get("end_angle") or 0)
            sinal = 1 if s.get("is_ccw", 1) else -1          # horário: ângulos espelhados (convenção do DXF)
            varre = (a2 - a1) % (2 * math.pi)
            varre = varre if varre > 1e-6 else 2 * math.pi       # 0 a 6,28318530717959 é volta inteira
            for i in range(9):
                a = sinal * (a1 + varre * i / 8)
                pts.append((c[0] + mx * math.cos(a) - k * my * math.sin(a), c[1] + my * math.cos(a) + k * mx * math.sin(a)))
        elif tipo == 4:
            pts += [xy(v.get("point")) for v in s.get("control_points") or []]
    return [q for q in pts if q]


def do_dxf(arq):
    """Desenho a partir do DXF (ezdxf)."""
    import ezdxf
    from ezdxf import recover
    aviso = ""
    try:
        doc = ezdxf.readfile(str(arq))
    except Exception:
        doc, auditor = recover.readfile(str(arq))
        aviso = f"arquivo recuperado ({len(auditor.errors)} erros corrigidos na leitura)"

    def converte(x, esp):
        t = x.dxftype()
        e = {"cam": x.dxf.get("layer", "0"), "esp": esp, "cor": x.dxf.get("color", 256)}
        if e["cor"] in (0, 256):
            e["cor"] = abs(cor_cam.get(e["cam"], 7)) or 7
        try:
            if t == "LINE":
                e.update(t="LINE", p1=xy(x.dxf.start), p2=xy(x.dxf.end))
            elif t == "LWPOLYLINE":
                vertices = x.get_points("xyb")
                e.update(t="PLINE", pts=[(px, py) for px, py, _ in vertices],
                         bulges=[b for _, _, b in vertices], fechada=bool(x.closed))
            elif t == "POLYLINE":
                e.update(t="PLINE", pts=[xy(v.dxf.location) for v in x.vertices], fechada=bool(x.is_closed))
                if x.is_2d_polyline:
                    e["bulges"] = [v.dxf.get("bulge", 0) for v in x.vertices]
            elif t == "ARC":
                e.update(t="ARC", c=xy(x.dxf.center), r=x.dxf.radius, a1=math.radians(x.dxf.start_angle),
                         a2=math.radians(x.dxf.end_angle))
            elif t == "CIRCLE":
                e.update(t="CIRCLE", c=xy(x.dxf.center), r=x.dxf.radius)
            elif t in ("TEXT", "MTEXT"):
                txt = limpar(x.plain_text() if t == "MTEXT" else x.dxf.text)
                if not txt:
                    return None
                h = x.dxf.get("char_height" if t == "MTEXT" else "height", 1)
                e.update(t="TEXT", p=xy(x.dxf.insert), h=h, rot=math.radians(x.dxf.get("rotation", 0)), txt=txt)
                if t == "MTEXT":
                    e["ancora"] = int(x.dxf.get("attachment_point", 1))
            elif t == "INSERT":
                atr = [(a.dxf.tag, limpar(a.dxf.text), xy(a.dxf.insert), a.dxf.get("height", 1),
                        math.radians(a.dxf.get("rotation", 0))) for a in x.attribs if limpar(a.dxf.text)]
                e.update(t="INSERT", bloco=x.dxf.name, p=xy(x.dxf.insert), sx=x.dxf.get("xscale", 1),
                         sy=x.dxf.get("yscale", 1), rot=math.radians(x.dxf.get("rotation", 0)), atr=atr)
            elif t == "DIMENSION":
                try:
                    med = float(x.get_measurement())
                except Exception:
                    med = None
                e.update(t="DIM", med=med, txt=limpar(x.dxf.get("text", "")).replace("<>", ""),
                         p=xy(x.dxf.get("text_midpoint", (0, 0))))
            elif t == "POINT":
                e.update(t="POINT", p=xy(x.dxf.location))
            elif t == "VIEWPORT":
                e.update(t="VPORT", c=xy(x.dxf.center), w=x.dxf.width, h=x.dxf.height,
                         vctr=xy(x.dxf.view_center_point), vsize=x.dxf.view_height,
                         alvo=xy(x.dxf.get("view_target_point", (0, 0))), giro=math.radians(x.dxf.get("view_twist_angle", 0)))
            elif t == "HATCH":
                from ezdxf import path
                bps = [bp for bp in x.paths if not bp.path_type_flags & 8]          # bit 8: contorno de texto
                pares = [(bp, [(v.x, v.y) for v in path.from_hatch_boundary_path(bp).flattening(0.1)]) for bp in bps]
                aneis = [a for _, a in pares if len(a) >= 3]
                area = area_hachura(aneis)
                if area <= 0:
                    return None
                ext = [a for bp, a in pares if bp.path_type_flags & 17 and len(a) >= 3] or aneis
                e.update(t="HATCH", area=area, pts=max(ext, key=len), padrao=x.dxf.get("pattern_name", ""), aneis=aneis)
            elif t == "MULTILEADER":
                m = x.context.mtext
                txt = limpar(m.default_content if m else "")
                if not txt:
                    return None
                e.update(t="TEXT", p=xy(m.insert), h=x.context.char_height or 1,
                         rot=math.atan2(m.text_direction[1], m.text_direction[0]), txt=txt)
            else:
                return None
        except Exception:
            return None
        return e

    cor_cam = {l.dxf.name: l.dxf.get("color", 7) for l in doc.layers}
    ents = [e for e in (converte(x, "modelo") for x in doc.modelspace()) if e]
    folhas = [doc.layouts.get(n) for n in doc.layouts.names_in_taborder() if n.lower() != "model"]
    ativa = doc.layouts.active_layout().name
    for l in folhas:
        ents += [e for e in (converte(x, "folha" if l.name == ativa else f"folha:{l.name}") for x in l) if e]
    blocos = {}
    for b in doc.blocks:
        if b.name.lower().startswith(("*model_space", "*paper_space")):
            continue
        bp = b.block.dxf.get("base_point", (0, 0))
        blocos[b.name] = {"base": (bp[0], bp[1]), "ents": [e for e in (converte(x, "bloco") for x in b) if e]}
    return {"ents": ents, "blocos": blocos, "unid": doc.header.get("$INSUNITS", 0),
            "folhas": [l.name for l in folhas], "folha_ativa": ativa, "aviso": aviso}


# ------------------------------------------------------------ resumo em texto
def area_poligono(pts, bulges=None):
    lados = list(zip(pts, pts[1:] + pts[:1]))
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in lados) / 2
    for (a, b), bulge in zip(lados, bulges or ()):
        if abs(bulge) > 1e-12:
            angulo = 4 * math.atan(bulge)
            raio = math.dist(a, b) * (abs(bulge) + 1 / abs(bulge)) / 4
            # Segmento circular com sinal. A série evita o cancelamento para arcos rasos.
            delta = (angulo ** 3 / 6 * (1 - angulo ** 2 / 20) if abs(angulo) < .01
                     else angulo - math.sin(angulo))
            area += raio ** 2 * delta / 2
    return abs(area)


def dentro_poligono(p, poli):
    x, y, ok = p[0], p[1], False
    for (x1, y1), (x2, y2) in zip(poli, poli[1:] + poli[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ok = not ok
    return ok


def _caixa(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _mascara(aneis, x0, y1, px):
    """Pixels pintados pela regra par-ímpar (cada anel inverte o que cobre), pelo centro do pixel (sem viés de borda;
    peças encostadas não se sobrepõem), na grade de canto superior esquerdo (x0, y1) e passo px.
    Devolve (i0, j0, máscara da caixa dos anéis)."""
    import numpy as np
    c = _caixa([p for a in aneis for p in a])
    i0, j0 = int((c[0] - x0) / px), int((y1 - c[3]) / px)
    H, W = int((y1 - c[1]) / px) + 2 - j0, int((c[2] - x0) / px) + 2 - i0
    d = np.zeros((H, W + 1), dtype=np.uint8)
    for a in aneis:
        P = np.asarray(a, dtype=float)
        Q = np.roll(P, -1, axis=0)
        ra, rb = (y1 - P[:, 1]) / px - 0.5 - j0, (y1 - Q[:, 1]) / px - 0.5 - j0    # linha (fracionária) das pontas
        lo, hi = np.ceil(np.minimum(ra, rb)), np.ceil(np.maximum(ra, rb))         # linhas j com lo <= j < hi
        n = (hi - lo).astype(int)
        if not n.sum():
            continue
        k = np.repeat(np.arange(len(P)), n)
        j = lo[k] + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        x = P[k, 0] + (j - ra[k]) / (rb[k] - ra[k]) * (Q[k, 0] - P[k, 0])
        col = np.clip(np.ceil((x - x0) / px - 0.5 - i0), 0, W).astype(int)
        ok = (j >= 0) & (j < H)
        np.add.at(d, (j[ok].astype(int), col[ok]), 1)
    return i0, j0, (np.cumsum(d, axis=1, dtype=np.uint8) & 1)[:, :W].astype(bool)


def area_hachura(aneis, lado_px=2000):
    """Área pintada pela regra par-ímpar (estilo Normal do AutoCAD: ilha desconta, anéis que se cruzam pintam só o
    que não é comum). Um anel: área exata. Vários: soma exata dos anéis × (pixels pintados ÷ soma dos pixels de cada
    anel). shortcut: par-ímpar medido em raster (lado_px pixels na caixa da hachura, erro < 0,5 % nas ilhas); trocar
    por recorte exato de polígonos se houver biblioteca de geometria."""
    aneis = [a for a in aneis if len(a) >= 3]
    exata = sum(area_poligono(a) for a in aneis)
    if len(aneis) <= 1 or not exata:
        return exata
    c = _caixa([p for a in aneis for p in a])
    px = max(c[2] - c[0], c[3] - c[1]) / lado_px or 1.0
    conta = sum(int(_mascara([a], c[0], c[3], px)[2].sum()) for a in aneis)
    return exata * int(_mascara(aneis, c[0], c[3], px)[2].sum()) / conta if conta else 0.0


def area_uniao(hachuras, lado_px=3000):
    """Soma das áreas de várias hachuras sem contar duas vezes o que se sobrepõe (empilhadas, Tipo 1 × Tipo 2).
    Hachura cuja caixa não toca a de nenhuma outra entra pela área própria; cada grupo de caixas que se tocam é
    rasterizado e a soma das áreas do grupo é multiplicada por (pixels da união ÷ soma dos pixels de cada hachura).
    shortcut: sobreposição medida em raster (até lado_px pixels de lado por grupo, pelo centro do pixel; erro ~0,5 %);
    trocar por união exata se houver biblioteca de geometria."""
    import numpy as np
    hs = [(h, _caixa([p for a in h["aneis"] for p in a])) for h in hachuras if h.get("aneis")]
    hs.sort(key=lambda x: x[1][0])
    grupo = list(range(len(hs)))

    def raiz(i):
        while grupo[i] != i:
            grupo[i] = grupo[grupo[i]]
            i = grupo[i]
        return i
    for i, (_, a) in enumerate(hs):                       # varredura em x: só compara caixas que ainda se alcançam
        for j in range(i + 1, len(hs)):
            b = hs[j][1]
            if b[0] > a[2]:
                break
            if b[1] <= a[3] and a[1] <= b[3]:
                grupo[raiz(j)] = raiz(i)
    grupos = defaultdict(list)
    for i in range(len(hs)):
        grupos[raiz(i)].append(hs[i])
    total = 0.0
    for g in grupos.values():
        soma_area = sum(h["area"] for h, _ in g)
        if len(g) == 1:
            total += soma_area
            continue
        x0, y0 = min(c[0] for _, c in g), min(c[1] for _, c in g)
        x1, y1 = max(c[2] for _, c in g), max(c[3] for _, c in g)
        px = max(x1 - x0, y1 - y0) / lado_px or 1.0
        uni = np.zeros((int((y1 - y0) / px) + 3, int((x1 - x0) / px) + 3), dtype=bool)
        soma = 0
        for h, _ in g:
            i0, j0, m = _mascara(h["aneis"], x0, y1, px)
            m = m[:uni.shape[0] - j0, :uni.shape[1] - i0]
            soma += int(m.sum())
            uni[j0:j0 + m.shape[0], i0:i0 + m.shape[1]] |= m
        total += soma_area * (int(uni.sum()) / soma if soma else 1.0)
    return total


def comprimento(e):
    if e["t"] == "LINE" and e["p1"] and e["p2"]:
        return math.dist(e["p1"], e["p2"])
    if e["t"] == "PLINE":
        p = e["pts"]
        total = 0.0
        bulges = e.get("bulges") or [0] * len(p)
        for a, b, bulge in zip(p, p[1:] + (p[:1] if e["fechada"] else []), bulges):
            if a is None or b is None or not all(math.isfinite(v) for v in (*a, *b)):
                continue
            corda = math.dist(a, b)
            arco = abs(bulge)
            total += corda * (arco + 1 / arco) * math.atan(arco) if arco > 1e-12 else corda
        return total
    if e["t"] == "ARC":
        return ((e["a2"] - e["a1"]) % (2 * math.pi)) * e["r"]
    return 0.0


def fmt_num(v, casas=2):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pontos_de(e):
    t = e["t"]
    if t == "LINE":
        return [p for p in (e["p1"], e["p2"]) if p]
    if t == "PLINE":
        return e["pts"]
    if t in ("ARC", "CIRCLE"):
        return [e["c"]] if e["c"] else []
    return [e["p"]] if e.get("p") else []


def faixa(vals, lo=0.01, hi=0.99):
    v = sorted(vals)
    if not v:
        return None
    return v[int(lo * (len(v) - 1))], v[int(hi * (len(v) - 1))]


RE_NUM = re.compile(r"^[-+±]?\d+(?:[.,]\d+)*$")
RE_RELEVANTE = re.compile(r"gap|pv|bl|boca|galeria|tubo|rede|cota|perfil|eixo|estaca|greide|pav|terrap|sarjeta|quadro|"
                          r"nota|legenda|carimbo", re.I)
RE_CADASTRAL = re.compile(r"lote|quadra|rua|curva|_tg|topo|ponto|cadastr", re.I)


def valor_num(s):
    s = s.lstrip("+±")
    s = s.replace(".", "").replace(",", ".") if "," in s else (s.replace(".", "") if s.count(".") > 1 else s)
    try:
        return float(s)
    except ValueError:
        return None


def juntar(textos):
    """2026-11-09.7: número solto ao lado de um rótulo (mesmo espaço, mesma rotação ±5°, altura parecida, a menos de 3
    alturas do rótulo) vira "rótulo valor"; rótulo terminado em ":" leva também o texto mais próximo ("COTA CHEGADA DO
    TUBO: COTA: 821.290"). Devolve a lista sem os textos juntados, com os rótulos já completos."""
    alvos = [t for t in textos if t.get("p") and not t.get("pref")]
    rotulos = [t for t in alvos if not RE_NUM.match(t["txt"])]
    if not rotulos:
        return textos
    hs = defaultdict(list)
    for t in alvos:
        hs[t["esp"]].append(t["h"])
    cel = {esp: max(sorted(v)[len(v) // 2] * 20, 1e-6) for esp, v in hs.items()}   # célula: 20 alturas típicas
    grade = defaultdict(list)
    for k, r in enumerate(rotulos):
        # shortcut: largura do rótulo estimada em 0,6·h por caractere (até 40); fonte larga/estreita erra um pouco
        w = 0.6 * r["h"] * min(len(r["txt"]), 40)
        r["_seg"] = (r["p"], (r["p"][0] + w * math.cos(r["rot"]), r["p"][1] + w * math.sin(r["rot"])))
        xs, ys = [q[0] for q in r["_seg"]], [q[1] for q in r["_seg"]]
        f, c = 3 * r["h"], cel[r["esp"]]
        ci = range(int((min(xs) - f) // c), int((max(xs) + f) // c) + 1)
        cj = range(int((min(ys) - f) // c), int((max(ys) + f) // c) + 1)
        if len(ci) * len(cj) > 400:
            continue                                         # título enorme perto de texto miúdo: não é rótulo dele
        for i in ci:
            for j in cj:
                grade[(r["esp"], i, j)].append(k)

    def dist(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        u = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1)))
        return math.dist(p, (a[0] + u * dx, a[1] + u * dy))

    valores, usados, depois = defaultdict(list), set(), {}
    for n in alvos:
        num = bool(RE_NUM.match(n["txt"]))
        if not num and n["txt"].endswith(":"):
            continue
        perto = []
        c = cel[n["esp"]]
        for k in grade.get((n["esp"], int(n["p"][0] // c), int(n["p"][1] // c)), ()):
            r = rotulos[k]
            if (num or (r is not n and r["txt"].endswith(":"))) and (0.5 <= n["h"] / (r["h"] or 1e-9) <= 2
                    and abs((r["rot"] - n["rot"] + math.pi) % (2 * math.pi) - math.pi) <= 0.0873):
                d = dist(n["p"], *r["_seg"])
                if d < 3 * max(r["h"], n["h"]):
                    perto.append((d, k))
        if perto and num:
            valores[min(perto)[1]].append(n)
            usados.add(id(n))
        elif perto and min(perto)[0] < depois.get(min(perto)[1], (math.inf,))[0]:
            depois[min(perto)[1]] = (min(perto)[0], n)        # rótulo com ":" leva só o texto mais próximo
    for k, ns in valores.items():
        r = rotulos[k]
        r["txt"] = r["txt"] + " " + " ".join(n["txt"] for n in sorted(ns, key=lambda n: (-n["p"][1], n["p"][0])))
    for k, (_, n) in depois.items():
        rotulos[k]["txt"] += " " + n["txt"]
        usados.add(id(n))
    return [t for t in textos if id(t) not in usados]


def secao_textos(textos, ativa=""):
    """2026-11-09.7: linhas da seção TEXTOS: (c) rótulo+valor, (b) números soltos resumidos, (a) cota por camada."""
    textos = juntar([dict(t) for t in textos])
    grupos, nums, pos = {}, defaultdict(lambda: defaultdict(list)), {}
    for t in textos:
        k = (t["esp"], "" if t["esp"].startswith("folha") else t["cam"])    # na folha, a folha é a "camada"
        grupos.setdefault(k, Counter())
        if RE_NUM.match(t["txt"]):
            nums[k][t.get("pref", "")].append(t["txt"])
            continue
        tx = t.get("pref", "") + t["txt"]
        grupos[k][tx] += 1
        if (k, tx) not in pos and t.get("p"):
            pos[(k, tx)] = t["p"]
    linhas_de, vistos = {}, set()
    for k, cont in grupos.items():
        ls = []
        if k[0].startswith("folha"):                         # carimbo-padrão repetido em todas as folhas: só na primeira
            iguais = [tx for tx in cont if tx in vistos]
            vistos.update(cont)
            cont = Counter({tx: n for tx, n in cont.items() if tx not in iguais})
            if iguais:
                ls.append(f"- ({len(iguais)} textos iguais aos de folha anterior omitidos)")
        for pref, vs in nums[k].items():                     # (b) números soltos: uma linha por camada (e atributo)
            if len(vs) <= 5:
                ls.append(f"- {pref}valores soltos: " + "; ".join(vs))
            else:
                nv = sorted((v, s) for s in vs for v in [valor_num(s)] if v is not None)
                ls.append(f"- {pref}{len(vs)} valores soltos" + (f", de {nv[0][1]} a {nv[-1][1]}" if nv else ""))
        p = lambda tx: pos.get((k, tx))
        ordem = sorted(cont, key=lambda tx: (p(tx) is None, -(p(tx) or (0, 0))[1], (p(tx) or (0, 0))[0]))
        ls += [f"- {tx[:300]}" + (f" (×{cont[tx]})" if cont[tx] > 1 else "") for tx in ordem]
        linhas_de[k] = ls
    rel = lambda k: k[0].startswith("folha") or bool(RE_RELEVANTE.search(k[1]))
    chaves = sorted(linhas_de, key=lambda k: (not k[0].startswith("folha"), 0 if rel(k) else
                                              2 if RE_CADASTRAL.search(k[1]) else 1))
    n_rel = sum(1 for k in chaves if rel(k))
    minimo = min(COTA_CAMADA, max(3, MAX_TEXTOS // max(1, n_rel)))
    cota, resta = {}, MAX_TEXTOS
    for k in chaves:                                         # (a) cota mínima; camada relevante nunca fica com zero
        if rel(k):
            cota[k] = min(len(linhas_de[k]), minimo)
            resta -= cota[k]
    outras = [k for k in chaves if not rel(k)]
    minimo = min(COTA_CAMADA, max(3, resta // max(1, len(outras))))
    for k in outras:                                         # as demais repartem o resto (cadastral por último)
        cota[k] = min(len(linhas_de[k]), minimo, max(0, resta))
        resta -= cota[k]
    for k in chaves:                                         # o que sobrar, na ordem (relevantes primeiro)
        extra = min(len(linhas_de[k]) - cota[k], max(0, resta))
        cota[k] += extra
        resta -= extra
    out = []
    for k in chaves:
        esp = f"folha:{ativa}" if k[0] == "folha" and ativa else k[0]
        n, c = len(linhas_de[k]), cota[k]
        out.append(f"[{esp}" + (f" · {k[1]}" if k[1] else "") + f"] {n} linha(s)" + (f", {c} mostradas" if c < n else ""))
        out += linhas_de[k][:c]
    return out


RAMPA_MAX, K_MIN = 9.0, 8.0         # Diretrizes de Pavimentação (2010), item 2.4.3, I e II: só para destacar na lista
RE_RAMPA = re.compile(r"^\s*i\s*=\s*(-?\d+(?:[.,]\d+)?)\s*%")
RE_K = re.compile(r"^\s*k\s*=\s*(\d+(?:[.,]\d+)?)\s*$", re.I)
RE_TITULO_PERFIL = re.compile(r"^(RUA|AVENIDA|AV\.|ROTAT[OÓ]RIA|ALAMEDA|TRAVESSA|VIA|VIELA|ESTRADA)\b", re.I)


def perfis(des):
    """2026-11-13: rampas ("i=9,64%") e parâmetros K ("k=5.878") escritos nos perfis do modelo, cada um com a via do
    título de perfil mais próximo. Lê todos: na imagem da folha o número pequeno some. Devolve (rampas, ks), listas
    de (valor, via)."""
    textos = [e for e in des["ents"] if e["t"] == "TEXT" and e["esp"] == "modelo" and e.get("p")]
    titulos = [e for e in textos if RE_TITULO_PERFIL.match(e["txt"].strip()) and " X " not in e["txt"].upper()
               and len(e["txt"]) < 60]

    def via(e):
        return min(titulos, key=lambda t: math.dist(t["p"], e["p"]))["txt"].strip() if titulos else "via não identificada"

    rampas, ks = [], []
    for e in textos:
        for padrao, lista in ((RE_RAMPA, rampas), (RE_K, ks)):
            m = padrao.match(e["txt"])
            if m:
                lista.append((abs(float(m.group(1).replace(",", "."))), via(e)))
    return rampas, ks


def linhas_perfis(des):
    rampas, ks = perfis(des)
    if not ks or all(r == "via não identificada" for _, r in rampas + ks):
        return []                                    # "i=" sem K nem título de via é declividade de galeria, não rampa de via
    br = lambda v, casas=2: f"{v:.{casas}f}".replace(".", ",")
    linhas = ["RAMPAS E CURVAS VERTICAIS DOS PERFIS (todos os textos \"i=\" e \"k=\" do modelo, lidos do desenho e não da "
              "imagem; a via é a do título de perfil mais próximo: confira na folha antes de apontar)"]
    if rampas:
        fora = sorted(((v, r) for v, r in rampas if v > RAMPA_MAX), reverse=True)
        linhas.append(f"- Rampas: {len(rampas)} lidas, de {br(min(v for v, _ in rampas))}% a {br(max(v for v, _ in rampas))}%. "
                      f"Acima de {br(RAMPA_MAX, 0)}%: " + ("; ".join(f"{r}: {br(v)}%" for v, r in fora) or "nenhuma") + ".")
    if ks:
        fora = sorted((v, r) for v, r in ks if v < K_MIN)
        linhas.append(f"- K: {len(ks)} lidos, de {br(min(v for v, _ in ks), 3)} a {br(max(v for v, _ in ks), 3)}. "
                      f"Abaixo de {br(K_MIN, 0)}: " + ("; ".join(f"{r}: {br(v, 3)}" for v, r in fora) or "nenhum") + ".")
    por_via = defaultdict(lambda: [None, None])
    for v, r in rampas:
        por_via[r][0] = max(v, por_via[r][0] or 0)
    for v, r in ks:
        por_via[r][1] = min(v, por_via[r][1] or 1e9)
    linhas.append("- Por via (rampa máxima; K mínimo): " + " | ".join(
        f"{r}: " + "; ".join(x for x in (f"{br(i)}%" if i is not None else "", f"K {br(k, 3)}" if k is not None else "") if x)
        for r, (i, k) in sorted(por_via.items())))
    return linhas


def resumir(des, nome, extra=""):
    ents = des["ents"]
    unid = UNIDADES.get(des["unid"], str(des["unid"]))
    linhas = [f"ARQUIVO DE CAD: {nome}", extra, f"Unidade declarada no arquivo ($INSUNITS): {unid}"]
    if des["aviso"]:
        linhas.append(f"Atenção: {des['aviso']}")
    pts = [p for e in ents if e["esp"] == "modelo" for p in pontos_de(e)]
    fx, fy = faixa([p[0] for p in pts]), faixa([p[1] for p in pts])
    if fx and fy:
        linhas.append(f"Extensão do modelo (1% a 99% dos pontos): X {fmt_num(fx[0])} a {fmt_num(fx[1])}; "
                      f"Y {fmt_num(fy[0])} a {fmt_num(fy[1])} (largura {fmt_num(fx[1] - fx[0])} × "
                      f"altura {fmt_num(fy[1] - fy[0])})")
        if 100_000 < fx[0] < 900_000 and 7_000_000 < fy[0] < 10_000_000:
            linhas.append("Coordenadas UTM (SIRGAS 2000 / 22S em Goiânia): desenho georreferenciado, em metros"
                          + (" — a unidade declarada no arquivo não confere; vale metro" if des["unid"] not in (0, 6) else "")
                          + ".")
    ativa = des.get("folha_ativa") or ""
    linhas.append("Folhas (layouts): " + (", ".join(des["folhas"]) or "nenhuma") + (f" (ativa: {ativa})" if ativa else ""))
    if len(des["folhas"]) > 1:
        linhas.append("Os textos de cada folha (carimbo, título, quadros, notas) estão em [folha:<nome>].")
    n_modelo = sum(1 for e in ents if e["esp"] == "modelo")
    linhas.append(f"Entidades: {n_modelo} no modelo, {len(ents) - n_modelo} nas folhas, {len(des['blocos'])} blocos definidos")
    linhas += linhas_perfis(des)

    por_camada, tipos_camada, comp_camada = Counter(), defaultdict(Counter), defaultdict(float)
    textos, cotas, areas, blocos, atributos = [], [], [], Counter(), defaultdict(Counter)
    ins = defaultdict(list)                                   # 2026-11-09.6: inserções por bloco (tabela de atributos)
    hach = defaultdict(list)                                  # 2026-11-09.10: hachuras por camada/padrão (união)
    for e in ents:
        cam, t = e["cam"], e["t"]
        if t == "VPORT":
            continue
        por_camada[cam] += 1
        tipos_camada[cam][t] += 1
        comp_camada[cam] += comprimento(e)
        if t == "TEXT":
            textos.append(e)
        elif t == "DIM":
            cotas.append((cam, e["med"], e["txt"]))
        elif t == "INSERT":
            if not e["bloco"].startswith("*"):
                blocos[(e["bloco"], cam)] += 1
            ins[e["bloco"]].append(e)
            for tag, val, *_ in e["atr"]:
                atributos[e["bloco"]][f"{tag}={val}"] += 1
        elif e["esp"] != "modelo":                           # 2026-11-15: área do papel (mm², legenda) não soma com o modelo
            continue
        elif t == "HATCH":                                   # 2026-11-09.7: área de hachura, por camada e padrão
            areas.append((f"{cam} (hachura {e['padrao'] or '?'})", e["area"], comprimento({**e, "t": "PLINE", "fechada": True})))
            hach[areas[-1][0]].append(e)
        elif t == "PLINE" and (e["fechada"] or (len(e["pts"]) > 3 and math.dist(e["pts"][0], e["pts"][-1]) < 1e-6)):
            a = area_poligono(e["pts"], e.get("bulges"))
            if a > 0:
                areas.append((cam, a, comprimento(e)))

    # 2026-11-09.6: bloco com >=2 tags de valores variáveis vira tabela (uma linha por inserção), não "8 mais frequentes"
    tabs, cand = {}, {}
    for b, lst in ins.items():
        tags = list(dict.fromkeys(a[0] for e in lst for a in e["atr"]))
        if sum(1 for t in tags if len({a[1] for e in lst for a in e["atr"] if a[0] == t}) > 1) >= 2:
            cand[b] = tags
    # tabelas de blocos técnicos primeiro (PV, BL, cota…); topografia com milhares de pontos só se sobrar orçamento
    tecnico = lambda b: bool(re.search(r"PV|BL|BOCA|COTA|GAP|PROF|TUBO|REDE|GALERIA|EST", b + " " + " ".join(cand[b]), re.I))
    orcamento = MAX_LINHAS_TABELAS_ARQ
    for b in sorted(cand, key=lambda b: (not tecnico(b), len(ins[b]))):
        n = min(len(ins[b]), MAX_LINHAS_TABELA) + 2
        if n <= orcamento:
            tabs[b], orcamento = cand[b], orcamento - n
    for b, lst in ins.items():
        if b not in tabs:
            textos += [{"esp": e["esp"], "cam": e["cam"], "txt": val, "pref": f"[{b}.{tag}] ", "p": None}
                       for e in lst for tag, val, *_ in e["atr"]]

    linhas += ["", f"CAMADAS (layers) com entidades: {len(por_camada)} — nome: quantidade (tipos); comprimento total "
               "de linhas, polilinhas e arcos na unidade do desenho"]
    for cam, n in por_camada.most_common(70):
        tipos = ", ".join(f"{k} {v}" for k, v in tipos_camada[cam].most_common(4))
        c = f"; comprimento {fmt_num(comp_camada[cam])}" if comp_camada.get(cam) else ""
        linhas.append(f"- {cam}: {n} ({tipos}){c}")
    if len(por_camada) > 70:
        linhas.append(f"- … mais {len(por_camada) - 70} camadas")

    if blocos:
        linhas += ["", "BLOCOS INSERIDOS (contagem — útil para PV, boca de lobo, poste, árvore, vaga…; atributos "
                   "mais frequentes):"]
        for (b, cam), n in blocos.most_common(40):
            at = "ver a TABELA DE ATRIBUTOS abaixo" if b in tabs else "; ".join(
                k + (f" ×{v}" if v > 1 else "") for k, v in atributos[b].most_common(8))
            linhas.append(f"- {b} (camada {cam}): {n}" + (f" — {at}" if at else ""))

    if areas:
        linhas += ["", f"POLÍGONOS FECHADOS: {len(areas)}, só do modelo (os das folhas, em papel, ficam de fora). Por camada: quantidade, soma das áreas e maiores áreas "
                   "(unidade do desenho ao quadrado; em metro, m²); \"(hachura PADRÃO)\" = área pintada da hachura (ilha "
                   "desconta, contorno de texto não; ex.: revestimento); área muito maior que as demais costuma ser fundo ou moldura, não quantidade"]
        por = defaultdict(list)
        for cam, a, _ in areas:
            por[cam].append(a)
        for cam, lst in sorted(por.items(), key=lambda kv: -sum(kv[1]))[:25]:
            lst.sort(reverse=True)
            u = area_uniao(hach[cam]) if cam in hach else sum(lst)
            sob = f" (sem contar duas vezes a sobreposição; soma simples {fmt_num(sum(lst))})" if sum(lst) - u > 0.005 * u else ""
            linhas.append(f"- {cam}: {len(lst)} polígono(s), soma {fmt_num(u)}{sob}; maiores: "
                          + ", ".join(fmt_num(x) for x in lst[:6]))
        maiores = sorted(areas, key=lambda x: -x[1])[:MAX_AREAS]
        linhas.append("Maiores polígonos (camada: área / perímetro): "
                      + "; ".join(f"{c}: {fmt_num(a)} / {fmt_num(p)}" for c, a, p in maiores[:20]))

    if cotas:
        linhas += ["", f"COTAS (dimension): {len(cotas)} — valor medido pela geometria e o texto escrito, quando "
                   "diferente (escrito ≠ medido é indício de cota forçada)"]
        vistos = Counter((cam, None if med is None else round(med, 3), txt) for cam, med, txt in cotas)
        for (cam, med, txt), n in vistos.most_common(MAX_COTAS):
            linhas.append(f"- [{cam}] medido {'?' if med is None else fmt_num(med, 3)}"
                          + (f" | escrito \"{txt}\"" if txt else "") + (f" (×{n})" if n > 1 else ""))

    for b, tags in tabs.items():
        lst = ins[b]
        chave = next((t for t in tags if re.search(r"NOME|PV|NUM|ID|BL|PONTO|EST", t, re.I)), tags[0])
        valor = lambda e, t: next((a[1] for a in e["atr"] if a[0] == t), "")
        lst = sorted(lst, key=lambda e: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", valor(e, chave))])
        cams = sorted({e["cam"] for e in lst})
        linhas += ["", f"TABELA DE ATRIBUTOS {b} ({'camada ' if len(cams) == 1 else 'camadas '}{', '.join(cams[:5])}): "
                   f"{len(lst)} inserções, ordenadas por {chave}; última coluna = X / Y da inserção", " | ".join(tags + ["X / Y"])]
        for e in lst[:MAX_LINHAS_TABELA]:
            linhas.append(" | ".join([valor(e, t) for t in tags]
                                     + [f"{fmt_num(e['p'][0])} / {fmt_num(e['p'][1])}" if e.get("p") else ""]))
        if len(lst) > MAX_LINHAS_TABELA:
            linhas.append(f"... e mais {len(lst) - MAX_LINHAS_TABELA}")

    linhas = [l for l in linhas if l]
    n_antes = len(linhas)
    if textos:
        linhas += ["", f"TEXTOS DO DESENHO: {len(textos)} por camada — camadas de projeto primeiro, base cadastral por "
                   "último; [folha:<nome>] = textos da folha (prancha); em cada camada, de cima para baixo; \"rótulo valor\" "
                   "= número juntado ao texto ao lado; números soltos resumidos por camada; repetidos (×n); "
                   "[BLOCO.TAG] = atributo"]
        linhas += secao_textos(textos, ativa)
    texto = "\n".join(linhas[:n_antes])
    if len(texto) < MAX_CHARS and len(linhas) > n_antes:      # só os textos soltos são cortados, nunca as tabelas
        resto = "\n".join(linhas[n_antes:])
        texto += "\n" + resto[:MAX_CHARS - len(texto) - 1] + ("\n[… resumo cortado: arquivo grande]" if len(texto) + len(resto) + 1 > MAX_CHARS else "")
        return texto
    if len(texto) > MAX_CHARS:
        texto = texto[:MAX_CHARS] + "\n[… resumo cortado: arquivo grande]"
    return texto


# ------------------------------------------------------------ imagens
def compor(m, n):
    """Matrizes afins (a, b, c, d, e, f): x' = a·x + c·y + e; y' = b·x + d·y + f. Aplica n e depois m."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def aplica(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def matriz_insert(e, base):
    c, s = math.cos(e["rot"]), math.sin(e["rot"])
    m = (e["sx"] * c, e["sx"] * s, -e["sy"] * s, e["sy"] * c, e["p"][0], e["p"][1])
    return compor(m, (1, 0, 0, 1, -base[0], -base[1]))


def viewports(des, esp="folha"):
    """Janelas da folha que mostram o modelo (a primeira, do tamanho do papel, é a própria folha)."""
    vs = [e for e in des["ents"] if e["t"] == "VPORT" and e["esp"] == esp and e["c"] and e["vctr"] and e["vsize"] > 0 and e["w"] > 0]
    return [v for v in vs if not (math.dist(v["c"][:2], v["vctr"]) < 1e-6 and abs(v["h"] - v["vsize"]) < 1e-6)]


def matriz_viewport(v):
    """Modelo → papel: gira pelo giro da vista em torno do alvo, centra no VIEWCTR e escala para a janela."""
    k = v["h"] / v["vsize"]
    c, s = math.cos(v["giro"]), math.sin(v["giro"])
    m = (1, 0, 0, 1, -v["alvo"][0], -v["alvo"][1])
    m = compor((c, s, -s, c, 0, 0), m)
    m = compor((1, 0, 0, 1, -v["vctr"][0], -v["vctr"][1]), m)
    m = compor((k, 0, 0, k, 0, 0), m)
    return compor((1, 0, 0, 1, v["c"][0], v["c"][1]), m)


def inverter(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if not det:
        return None
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


LIMITE_BLOCO_PX = 40
LIMITE_BLOCO_PRIMITIVAS = 20_000


def _caixa_transformada(m, caixa):
    x0, y0, x1, y1 = caixa
    return _caixa([aplica(m, (x, y)) for x in (x0, x1) for y in (y0, y1)])


def _unir_caixas(a, b):
    if a is None or b is None:
        return a if b is None else b
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _intersecao(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    if x0 <= x1 and y0 <= y1:
        return x0, y0, x1, y1
    return None


def _matriz_pdf(m):
    return " ".join(f"{v:.12f}".rstrip("0").rstrip(".") for v in m)


def _pontos_traco(e):
    t = e["t"]
    if t == "LINE":
        pts = (e["p1"], e["p2"])
    elif t == "PLINE":
        pts = e["pts"]
    elif t in ("ARC", "CIRCLE") and e["c"] and math.isfinite(e["r"]) and e["r"] > 0:
        x, y = e["c"]
        r = e["r"]
        a1, a2 = (e["a1"], e["a2"]) if t == "ARC" else (0, 2 * math.pi)
        if not all(map(math.isfinite, (x, y, a1, a2))):
            return []
        varre = (a2 - a1) % (2 * math.pi) or 2 * math.pi
        n = max(8, min(48, int(varre * 8)))
        pts = [(x + r * math.cos(a1 + varre * i / n), y + r * math.sin(a1 + varre * i / n))
               for i in range(n + 1)]
    else:
        return []
    return [p for p in pts if p and all(map(math.isfinite, p))]


def _textos_entidade(e, nivel):
    if e["t"] == "TEXT":
        return [(e["txt"], e["p"], e["h"], e["rot"])]
    if e["t"] == "INSERT" and e["p"] and nivel:
        return [(val, p, h, rot) for _, val, p, h, rot in e["atr"]]
    return ()


class _Renderizador:
    """Compila a geometria em Forms e mede os textos na escala de cada imagem."""

    def __init__(self, des, doc):
        self.des = des
        self.doc = doc
        self.medidas = {}
        self.formas = {}
        self.prims = {}
        self.xrefs_temporarios = []
        self.espacos = defaultdict(list)
        for e in des["ents"]:
            self.espacos[e["esp"]].append(e)
        pts = [p for e in self.espacos["modelo"] for p in pontos_de(e) if p and all(map(math.isfinite, p))]
        enquadramento = janela_de(pts, 0.05, 0.95, 0) if pts else (0, 0, 0, 0)
        x0, y0, x1, y1 = enquadramento
        self.origem_modelo = ((x0 + x1) / 2, (y0 + y1) / 2)

    def _insert(self, e, nivel):
        if e["t"] != "INSERT" or not e["p"] or not nivel:
            return None
        b = self.des["blocos"].get(e["bloco"])
        if b and all(map(math.isfinite, (*e["p"], e["sx"], e["sy"], e["rot"]))):
            m = matriz_insert(e, b["base"])
            if all(map(math.isfinite, m)):
                return (e["bloco"], nivel - 1), m
        return None

    def _medir(self, chave):
        if chave in self.medidas:
            return self.medidas[chave]
        nome, nivel = chave
        caixa = textos = None
        total = 0
        filho_grande = False
        for e in self.des["blocos"][nome]["ents"]:
            pts = _pontos_traco(e)
            if len(pts) >= 2:
                caixa = _unir_caixas(caixa, _caixa(pts))
                total += 1
            for _, p, h, rot in _textos_entidade(e, nivel):
                if p and all(map(math.isfinite, (*p, h, rot))):
                    textos = _unir_caixas(textos, (*p, *p))
                    total += 1
            ins = self._insert(e, nivel)
            if ins:
                filho, m = ins
                cb, tb, n, _ = self._medir(filho)
                if cb is not None:
                    caixa = _unir_caixas(caixa, _caixa_transformada(m, cb))
                if tb is not None:
                    textos = _unir_caixas(textos, _caixa_transformada(m, tb))
                total += n
                filho_grande |= n > LIMITE_BLOCO_PRIMITIVAS
        medidas = caixa, textos, total, filho_grande
        self.medidas[chave] = medidas
        return medidas

    def _textos(self, e, nivel, m, janela, ops):
        for txt, p, h, rot in _textos_entidade(e, nivel):
            if not p or not all(map(math.isfinite, (*p, h, rot))):
                continue
            x, y = aplica(m, p)
            if not (janela[0] <= x <= janela[2] and janela[1] <= y <= janela[3]):
                continue
            vx, vy = aplica((*m[:4], 0, 0), (h * math.cos(rot), h * math.sin(rot)))
            altura = math.hypot(vx, vy)
            self.miudos += altura < TEXTO_MIUDO
            if altura < 3 or ops is None:
                continue
            c, s = vx / altura, vy / altura
            literal = txt[:120].encode("cp1252", "replace").hex()
            ops.append(f"BT /helv {min(altura, 60):.1f} Tf {_matriz_pdf((c, s, -s, c, x, y))} Tm <{literal}> Tj ET")

    def _textos_bloco(self, chave, m, janela, ops):
        _, tb, _, _ = self._medir(chave)
        if tb is None or _intersecao(_caixa_transformada(m, tb), janela) is None:
            return
        nome, nivel = chave
        for e in self.des["blocos"][nome]["ents"]:
            self._textos(e, nivel, m, janela, ops)
            ins = self._insert(e, nivel)
            if ins:
                filho, mi = ins
                self._textos_bloco(filho, compor(m, mi), janela, ops)

    def _xref_temporario(self):
        if self.usados == len(self.xrefs_temporarios):
            self.xrefs_temporarios.append(self.doc.get_new_xref())
        xref = self.xrefs_temporarios[self.usados]
        self.usados += 1
        return xref

    def _forma(self, ops, recursos, caixa, origem, permanente=False):
        stream = "\n".join(ops).encode()
        if not permanente:
            chave = origem, caixa, hashlib.sha256(stream).digest()
            if chave in self.variantes:
                return self.variantes[chave]
        x, y = origem
        x0, y0, x1, y1 = caixa
        bbox = _matriz_pdf((x0 - x - 1, y0 - y - 1, x1 - x + 1, y1 - y + 1))
        refs = " ".join(f"/{nome} {xref} 0 R" for nome, xref in recursos.items())
        xref = self.doc.get_new_xref() if permanente else self._xref_temporario()
        self.doc.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[{bbox}]/Resources<</XObject<<{refs}>>>>>>")
        self.doc.update_stream(xref, stream, compress=0)  # só vira imagem: comprimir custava 2/3 do tempo
        forma = xref, origem
        if not permanente:
            self.variantes[chave] = forma
        return forma

    def _tracos(self, ents, nivel, origem, m=None, janela=None, textos=None, contornos=None):
        ops, recursos = [], {}
        caixa = None
        ox, oy = origem
        for e in ents:
            if m is not None:
                self._textos(e, nivel, m, janela, textos)
            ins = self._insert(e, nivel)
            if ins:
                chave, mi = ins
                cb, tb, total, filho_grande = self._medir(chave)
                mp = compor(m, mi) if m is not None else None
                limites = _unir_caixas(cb, tb)
                box = _caixa_transformada(mp, limites) if mp is not None and limites is not None else None
                if box is not None and _intersecao(box, janela) is not None:
                    x0, y0, x1, y1 = box
                    if total > LIMITE_BLOCO_PRIMITIVAS and max(x1 - x0, y1 - y0) < LIMITE_BLOCO_PX:
                        contornos.append(f"{_matriz_pdf((x0, y0, x1 - x0, y1 - y0))} re S")
                        self.simplificados += 1
                        self._textos_bloco(chave, mp, janela, None)
                        continue
                geometria_visivel = cb is not None and (
                    mp is None or _intersecao(_caixa_transformada(mp, cb), janela) is not None
                )
                if mp is not None and filho_grande and box is not None and _intersecao(box, janela) is not None:
                    forma = self._forma_bloco(chave, mp, janela, textos, contornos)
                else:
                    if mp is not None:
                        self._textos_bloco(chave, mp, janela, textos)
                    forma = self._forma_bloco(chave) if geometria_visivel else None
                if forma:
                    xref, (bx, by) = forma
                    nome = f"B{xref}"
                    recursos[nome] = xref
                    a, b, c, d = mi[:4]
                    tx, ty = aplica(mi, (bx, by))
                    ops.append(f"q {_matriz_pdf((a, b, c, d, tx - ox, ty - oy))} cm /{nome} Do Q")
                    caixa = _unir_caixas(caixa, _caixa_transformada(mi, cb))
                continue
        prims, cp = self._primitivas(ents, origem)
        return ops + prims, recursos, _unir_caixas(caixa, cp)

    def _primitivas(self, ents, origem):
        """Traços simples (sem blocos) de uma lista de entidades: não dependem da escala, montados uma vez só."""
        chave = id(ents), origem
        if chave not in self.prims:
            ox, oy = origem
            ops, caixa = [], None
            for e in ents:
                pts = _pontos_traco(e)
                if len(pts) >= 2:
                    coords = [f"{x - ox:.8f} {y - oy:.8f}" for x, y in pts]
                    fechar = e["t"] == "PLINE" and e["fechada"]
                    ops.append(coords[0] + " m " + " ".join(p + " l" for p in coords[1:]) + (" h S" if fechar else " S"))
                    caixa = _unir_caixas(caixa, _caixa(pts))
            self.prims[chave] = ops, caixa
        return self.prims[chave]

    def _forma_bloco(self, chave, m=None, janela=None, textos=None, contornos=None):
        if m is None and chave in self.formas:
            return self.formas[chave]
        nome, nivel = chave
        cb, tb, _, _ = self._medir(chave)
        x0, y0, x1, y1 = cb or tb
        origem = ((x0 + x1) / 2, (y0 + y1) / 2)
        ents = self.des["blocos"][nome]["ents"]
        ops, refs, caixa = self._tracos(ents, nivel, origem, m, janela, textos, contornos)
        forma = self._forma(ops, refs, caixa, origem, permanente=m is None) if caixa is not None else None
        if m is None:
            self.formas[chave] = forma
        return forma

    def desenhar(self, esp, janela, arq):
        self.miudos = self.simplificados = self.usados = 0
        self.variantes = {}
        try:
            self._desenhar_pagina(esp, janela, arq)
        finally:
            if len(self.doc):
                self.doc.delete_page(0)
            # Nenhuma forma permanente aponta para objetos temporários de uma imagem.
            for xref in self.xrefs_temporarios[:self.usados]:
                self.doc.update_object(xref, "<<>>")
            self.variantes.clear()

    def _desenhar_pagina(self, esp, janela, arq):
        x0, y0, x1, y1 = janela
        larg, alt = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        esc = LADO_IMAGEM / max(larg, alt)
        w, h = max(200, larg * esc), max(200, alt * esc)
        base = (esc, 0, 0, esc, -x0 * esc, h - y1 * esc)
        area = (0, h - alt * esc, larg * esc, h)
        camadas = [(esp, base, area, self.origem_modelo if esp == "modelo" else (x0, y0))]
        for v in (viewports(self.des, esp) if esp.startswith("folha") else ()):
            x, y = v["c"]
            dx, dy = v["w"] / 2, v["h"] / 2
            clip = _intersecao(area, _caixa_transformada(base, (x - dx, y - dy, x + dx, y + dy)))
            if dy > 0 and clip and clip[0] < clip[2] and clip[1] < clip[3]:
                mv = matriz_viewport(v)
                if inverter(mv):
                    camadas.append(("modelo", compor(base, mv), clip, self.origem_modelo))

        pg = self.doc.new_page(width=w, height=h)
        pg.insert_font(fontname="helv")
        res = int(self.doc.xref_get_key(pg.xref, "Resources")[1].split()[0])
        partes = ["0 0 0 RG 0.1 0.1 0.6 rg 0 w 1 J 1 j"]
        textos = []
        for i, (espaco, m, clip, origem) in enumerate(camadas):
            if not all(map(math.isfinite, (*m, *clip, *origem))):
                continue
            contornos = []
            ops, refs, caixa = self._tracos(self.espacos[espaco], PROFUNDIDADE_BLOCOS, origem, m, clip,
                                           textos, contornos)
            a, b, c, d = clip
            recorte = f"q {_matriz_pdf((a, b, c - a, d - b))} re W n"
            if caixa is not None:
                xref, _ = self._forma(ops, refs, caixa, origem)
                nome = ("Modelo" if espaco == "modelo" else "Folha") + str(i)
                self.doc.xref_set_key(res, f"XObject/{nome}", f"{xref} 0 R")
                mp = (*m[:4], *aplica(m, origem))
                partes.append(f"{recorte} {_matriz_pdf(mp)} cm /{nome} Do Q")
            if contornos:
                partes.extend([recorte, *contornos, "Q"])
        conteudo = self._xref_temporario()
        self.doc.update_object(conteudo, "<<>>")
        self.doc.update_stream(conteudo, "\n".join(partes + textos).encode(), compress=0)
        pg.set_contents(conteudo)
        pg.get_pixmap(alpha=False).save(str(arq))


def desenhar_um(des, esp, janela, arq):
    """Grava a imagem da janela e devolve o número de textos abaixo de TEXTO_MIUDO."""
    import pymupdf

    des.pop("_blocos_simplificados", None)
    with ExitStack() as local:
        sessao = des.get("_sessao_render", local)
        renderer = des.get("_renderizador")
        if renderer is None:
            renderer = _Renderizador(des, sessao.enter_context(pymupdf.open()))
            if sessao is not local:
                des["_renderizador"] = renderer
        renderer.desenhar(esp, janela, arq)
        if renderer.simplificados:
            des["_blocos_simplificados"] = renderer.simplificados
        return renderer.miudos


def janela_de(pts, lo, hi, folga):
    fx, fy = faixa([p[0] for p in pts], lo, hi), faixa([p[1] for p in pts], lo, hi)
    mx, my = (fx[1] - fx[0]) * folga or 1, (fy[1] - fy[0]) * folga or 1
    return (fx[0] - mx, fy[0] - my, fx[1] + mx, fy[1] + my)


def quadrantes(jan):
    cx, cy = (jan[0] + jan[2]) / 2, (jan[1] + jan[3]) / 2
    ox, oy = (jan[2] - jan[0]) * 0.04, (jan[3] - jan[1]) * 0.04
    return [(jan[0], cy - oy, cx + ox, jan[3]), (jan[0], jan[1], cx + ox, cy + oy),
            (cx - ox, cy - oy, jan[2], jan[3]), (cx - ox, jan[1], jan[2], cy + oy)]


def pontos_da_folha(des, esp):
    """Pontos que dão o enquadramento da folha: as peças dela e os cantos das janelas que mostram o modelo.
    2026-11-13: folha só com carimbo (um bloco) e janela ficava sem imagem por ter menos de 5 pontos."""
    pf = [p for e in des["ents"] if e["esp"] == esp and e["t"] != "VPORT" for p in pontos_de(e)]
    for v in viewports(des, esp):
        pf += [(v["c"][0] + sx * v["w"] / 2, v["c"][1] + sy * v["h"] / 2) for sx in (-1, 1) for sy in (-1, 1)]
    return pf


TEXTO_MIUDO = 4.5                   # px na imagem da folha inteira: abaixo disso não se lê (abaixo de 3 nem é desenhado)
MIN_TEXTO_MIUDO = 30                # a partir de tantos textos miúdos, a folha ganha 4 recortes ampliados (2026-11-13)


def desenhar(des, saida_base, atualizar=None):
    """Desenha as folhas, seus recortes e por fim o modelo. Devolve [(arq, rótulo)]."""
    with ExitStack() as sessao:
        des = dict(des, _sessao_render=sessao)
        try:
            return _desenhar_imagens(des, saida_base, atualizar)
        finally:
            des.pop("_renderizador", None)


def _desenhar_imagens(des, saida_base, atualizar):
    feitos, recortes = [], []
    k = 0

    def renderizar(esp, jan, rotulo, folha=None):
        nonlocal k
        k += 1
        arq = Path(f"{saida_base}_p{k}.png")
        tmp = arq.with_name(f".{arq.name}")
        try:
            miudos = desenhar_um(des, esp, jan, tmp)
            tmp.replace(arq)
            feitos.append((arq, rotulo))
            estado = f"imagem p{k}"
            simplificados = des.pop("_blocos_simplificados", 0)
            if simplificados:
                detalhe = ("1 bloco minúsculo desenhado só como contorno" if simplificados == 1 else
                           f"{simplificados} blocos minúsculos desenhados só como contorno")
                estado += f" ({detalhe})"
                if folha is None:
                    feitos[-1] = (arq, f"{rotulo} ({detalhe})")
            if folha is not None and miudos >= MIN_TEXTO_MIUDO:
                nome = rotulo.split(" inteira")[0].split(" (prancha")[0]
                recortes.extend((esp, q, f"{nome}, quadrante {n}")
                                for q, n in zip(quadrantes(jan), ("NO", "SO", "NE", "SE")))
        except Exception as e:
            motivo = " ".join(str(e).split())[:200] or type(e).__name__
            estado = f"falhou ({motivo})"
            print(f"(imagem {k}: {motivo})", file=sys.stderr)
        finally:
            tmp.unlink(missing_ok=True)
        if atualizar:
            atualizar(feitos, folha, estado)

    ativa = des.get("folha_ativa") or ""
    folhas = {"folha": ativa}
    folhas.update((f"folha:{nome}", nome) for nome in des["folhas"] if nome != ativa)
    for e in des["ents"]:  # espaço de papel sem registro LAYOUT ainda pode ter desenho
        if e["esp"].startswith("folha:"):
            folhas.setdefault(e["esp"], e["esp"].split(":", 1)[1])
    com_vp = bool(viewports(des))
    for esp, folha in folhas.items():
        pf = pontos_da_folha(des, esp)
        if len(pf) <= 4 and not viewports(des, esp):
            if atualizar:
                atualizar(feitos, folha, "só texto (sem desenho para imagem; os textos estão em [folha:…])")
            continue
        rotulo = f"folha {ativa} (prancha ativa)" if esp == "folha" else esp
        rotulo += " inteira" + (", com o modelo nas viewports" if viewports(des, esp) else "")
        renderizar(esp, janela_de(pf, 0, 1, 0.01), rotulo, folha)

    n_folhas = k
    for esp, jan, rotulo in recortes:
        renderizar(esp, jan, rotulo)

    pts = [p for e in des["ents"] if e["esp"] == "modelo" for p in pontos_de(e)]
    if pts:
        jan = janela_de(pts, 0.05, 0.95, 0.15)  # sem peças soltas e distantes da área do projeto
        renderizar("modelo", jan, "modelo, visão geral da área principal")
        if not com_vp and sum(1 for e in des["ents"] if e["esp"] == "modelo") > ENTIDADES_QUADRANTES:
            quads = list(zip(quadrantes(jan), ("NO", "SO", "NE", "SE")))
            for q, n in quads[:max(0, MAX_IMAGENS - n_folhas - 1)]:
                renderizar("modelo", q, f"modelo, quadrante {n}")
    return feitos


def legenda_imagens(imgs):
    """"p3 folha:02 inteira…" por imagem; os 4 recortes de uma folha numa entrada só ("p27 a p30 folha:02, quadrantes
    NO, SO, NE, SE"), para a lista de 100 imagens não tomar o resumo."""
    pn = lambda a: a.name.split("_")[-1][:-4]
    saida, i = [], 0
    while i < len(imgs):
        grupo = [imgs[i]]
        base = imgs[i][1].split(", quadrante ")[0] if ", quadrante " in imgs[i][1] else None
        while base and i + len(grupo) < len(imgs) and imgs[i + len(grupo)][1].startswith(base + ", quadrante "):
            grupo.append(imgs[i + len(grupo)])
        if len(grupo) > 1:
            saida.append(f"{pn(grupo[0][0])} a {pn(grupo[-1][0])} {base}, quadrantes "
                         + ", ".join(r.split(", quadrante ")[1] for _, r in grupo))
        else:
            saida.append(f"{pn(imgs[i][0])} {imgs[i][1]}")
        i += len(grupo)
    return saida


INVENTARIO = "FOLHAS NO ARQUIVO (layouts): "
AVISO_FOLHAS = "Todas existem no arquivo; folha sem imagem NÃO quer dizer folha ausente."


def gravar_texto(arq, texto):
    """Publica um resumo inteiro, mesmo quando o leitor pode morrer durante a escrita."""
    tmp = arq.with_name(f".{arq.name}")
    tmp.write_text(texto, encoding="utf-8")
    tmp.replace(arq)


def ler_um(orig, saida_base, nome):
    """Lê, resume e desenha um arquivo. Grava saida_base.txt e saida_base_pN.png."""
    orig, saida_base = Path(orig), Path(saida_base)
    fmt = formato_de(orig)
    versao = f" ({versao_dwg(orig)})" if fmt == "dwg" else ""
    extra = f"Formato: {fmt.upper()}{versao} · {orig.stat().st_size / 1e6:.1f} MB"
    t0 = time.time()
    if fmt == "dwg":
        des = do_json(orig)
    elif fmt == "dxf":
        des = do_dxf(orig)
    else:
        raise RuntimeError("não é DWG nem DXF")
    texto = resumir(des, nome, extra)
    estados = dict.fromkeys(des["folhas"], "pendente")
    lista = ", ".join(estados) or "nenhuma"
    cab = f"{INVENTARIO}{len(estados)} — {lista}. {AVISO_FOLHAS}"
    txt = saida_base.with_suffix(".txt")

    def atualizar(imgs, folha=None, estado=""):
        if folha in estados:
            estados[folha] = estado
        linhas = [cab] + [f"- {f}: {e}" for f, e in estados.items()]
        if imgs:
            linhas += ["Imagens: " + "; ".join(legenda_imagens(imgs)) +
                       ". Textos menores que ~3 px na escala da imagem não são desenhados; nos recortes (quadrantes) "
                       "o texto sai com o dobro do tamanho."]
        gravar_texto(txt, "\n".join(linhas) + "\n\n" + texto + "\n")

    atualizar([])
    imgs = desenhar(des, saida_base, atualizar)
    print(f"ok {nome}: {len(texto)} caracteres, {len(imgs)} imagem(ns), {time.time() - t0:.0f} s")
    return 0


# ------------------------------------------------------------ preparação da pasta do processo (no robô)
def original_de(d):
    """Arquivo guardado do anexo (dados.json ou cache_docs), se existir."""
    for t in (d, ler_cache(d.get("id", ""))):
        o = (t or {}).get("original", "")
        if o and Path(o).exists() and formato_de(o) in ("dwg", "dxf"):
            return o
    return ""


def ler_cache(doc_id):
    try:
        return json.loads((BASE / "cache_docs" / f"{doc_id}.json").read_text(encoding="utf-8"))
    except Exception:
        return None


NAO_LIDOS = ("nao_lido", "nao_abriu", "fora_do_pdf")
MAX_DUVIDOSOS = 40                  # anexos sem leitura baixados por profunda para ver se são DWG


def eh_cad(d):
    if d.get("tipo") == "cancelado":
        return False
    if d.get("formato") in ("dwg", "dxf"):
        return True
    if re.search(r"application/acad|\b(dwg|dxf)\b", d.get("motivo") or d.get("motivo_leitura") or "", re.I):
        return True
    c = ler_cache(d.get("id", "")) or {}
    return c.get("formato") in ("dwg", "dxf") or bool(re.search(r"application/acad", c.get("motivo", "")))


def lido_agora(d):
    """O anexo já tem leitura válida no cache_docs (ex.: baixado de novo antes da profunda)."""
    c = ler_cache(d.get("id", "")) or {}
    return c.get("tipo") in ("pdf", "pdf_processo", "digitalizado", "html")


def duvidoso(d):
    """Anexo que ficou sem leitura (não abriu, tela do SEI no lugar do arquivo, fora do PDF): pode ser um DWG."""
    if d.get("tipo") not in NAO_LIDOS or eh_cad(d) or lido_agora(d) or "cancelad" in (d.get("motivo") or ""):
        return False
    try:                                        # ato do SEI (despacho, ofício…) sem assinatura não é anexo de CAD
        from sei_classes import categoria
        return categoria(d.get("nome", ""), d.get("formato", ""), False, d.get("interno")) != "ato"
    except Exception:
        return True


def nome_de_cad(d):
    return bool(re.search(r"\b(dwg|dxf)\b", d.get("nome", ""), re.I))


def chave_de(orig):
    st = Path(orig).stat()
    return f"v{VERSAO_LEITOR}-{st.st_size}-{int(st.st_mtime)}"


def processar(d, orig, pasta_docs, limite_s):
    """Lê um DWG/DXF (cache_dwg/<id>/ ou subprocesso) e copia o resultado para documentos/."""
    travas = CACHE / ".travas"
    travas.mkdir(parents=True, exist_ok=True)
    with (travas / d["id"]).open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        return _processar(d, orig, pasta_docs, limite_s)


def _processar(d, orig, pasta_docs, limite_s):
    cache = CACHE / d["id"]
    chave = chave_de(orig)
    marca = cache / "chave.txt"
    erro_arq = cache / "erro.txt"
    erro_definitivo = cache / "erro_definitivo"
    resumo = cache / "dwg.txt"
    falha = cache / "falha.txt"
    parcial = ""
    # 25/12/2026: o mesmo DWG com defeito era relido por minutos a cada tentativa, segurando as outras análises
    falhou = (falha.exists() and falha.read_text().strip() == chave and erro_arq.exists()
              and time.time() - falha.stat().st_mtime < REPETIR_FALHA)
    if not falhou and not (marca.exists() and marca.read_text().strip() == chave
            and (resumo.exists() and not erro_arq.exists() or erro_definitivo.exists())):
        definitivo = False
        try:                                     # 2026-11-15: mortes por sinal seguidas (falta de memória); sobrevive ao rmtree
            mortes = int((cache / "mortes.txt").read_text())
        except (OSError, ValueError):
            mortes = 0
        # 2026-12-06.8 (dono): mede a limpeza do cache de desenho.
        from sei_arquivo import apagar

        apagar(cache, "Cache de desenhos substituído", logs=BASE / "logs", diretorio=True, ignore_errors=True)
        if cache.exists():
            return {"erro": "não consegui limpar o cache da leitura anterior"}
        cache.mkdir(parents=True)
        try:
            # grupo próprio: no tempo estourado, morre junto o dwgread (senão fica órfão, sem limite)
            with subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--arquivo", orig,
                                   str(cache / "dwg"), d.get("nome", "")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, cwd=str(CACHE), start_new_session=True) as p:
                try:
                    saida, erros = p.communicate(timeout=max(60, min(TIMEOUT_LER, limite_s)))
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.communicate()
                    raise
            erro = "" if p.returncode == 0 else ((erros or saida).strip().splitlines() or ["?"])[-1][:200]
            definitivo = p.returncode < 0 and mortes >= MAX_MORTES
            if p.returncode < 0 and not definitivo:     # morto pelo sistema: sem marca, até 2 novas tentativas
                apagar(cache, "Cache de desenhos com falha", logs=BASE / "logs", diretorio=True, ignore_errors=True)
                cache.mkdir(parents=True, exist_ok=True)
                (cache / "mortes.txt").write_text(str(mortes + 1))
                return {"erro": "a leitura foi interrompida pelo sistema (provável falta de memória); será tentada de "
                                "novo na próxima análise aprofundada"}
        except subprocess.TimeoutExpired:
            if resumo.exists():
                inventario, separador, texto = resumo.read_text(encoding="utf-8").partition("\n\n")
                linhas = inventario.splitlines()
                total, _, folhas = linhas[0].removeprefix(INVENTARIO).partition(" — ")
                folhas = folhas.split(f". {AVISO_FOLHAS}", 1)[0]
                imagens = sum(bool(re.fullmatch(r"- .*: imagem p\d+", l)) for l in linhas[1:])
                linhas = [l + " (tempo)" if l.startswith("- ") and l.endswith(": pendente") else l for l in linhas]
                gravar_texto(resumo, "\n".join(linhas) + separador + texto)
                parcial = f"lido em parte: {total} folhas no arquivo, imagens de {imagens} — {folhas}"
                erro = ""
            elif limite_s < TIMEOUT_LER:             # sem resumo e sem tempo da análise: tenta na próxima profunda
                apagar(cache, "Cache de desenhos com falha", logs=BASE / "logs", diretorio=True, ignore_errors=True)
                if mortes:
                    cache.mkdir(parents=True, exist_ok=True)
                    (cache / "mortes.txt").write_text(str(mortes))
                return {"erro": f"sem tempo nesta análise ({limite_s} s); será lido na próxima profunda"}
            else:
                erro = f"leitura passou de {TIMEOUT_LER} s"
        if erro or not resumo.exists():
            erro_arq.write_text(erro or "sem resumo", encoding="utf-8")
            if re.search(r"malformado|grande demais|passou de|não lê|\(ERROR ", erro):     # do desenho; disco cheio e afins tentam de novo
                falha.write_text(chave)
            if definitivo:
                erro_definitivo.touch()
        if (not parcial and not erro_arq.exists()) or definitivo:
            marca.write_text(chave)
    erro = (cache / "erro.txt").read_text(encoding="utf-8") if (cache / "erro.txt").exists() else ""
    base = f"{d['ordem']:03d}_dwg"
    for velho in pasta_docs.glob(f"{base}*"):
        velho.unlink()
    if erro:
        return {"erro": erro}
    arqs = []
    for src in sorted(cache.glob("dwg*")):
        if src.suffix in (".txt", ".png"):
            dst = pasta_docs / (base + src.name[3:])
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
            arqs.append(dst.name)
    return {"arquivos": arqs, "parcial": parcial} if parcial else {"arquivos": arqs}


def preparar(pasta, baixar=None, limite_total=TEMPO_TOTAL):
    """Lê os DWG/DXF do processo para a análise profunda. baixar(ids) é chamado com os ids sem arquivo
    guardado (o robô baixa pelo SEI, se o navegador estiver livre). Grava documentos/_cad.txt e devolve
    {"total", "lidos", "sem_arquivo", "falhas", "pendentes_tempo", "indice"}."""
    pasta = Path(pasta)
    reg = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
    todos = reg.get("documentos", [])
    if baixar:                                  # DWG sem arquivo e anexos sem leitura (podem ser DWG)
        faltam = [d["id"] for d in todos if eh_cad(d) and not original_de(d)]
        faltam += [d["id"] for d in todos if duvidoso(d)][:MAX_DUVIDOSOS]
        if faltam:
            try:
                baixar(faltam)
            except Exception as e:
                print(f"(baixar DWG: {e})")
    docs = [d for d in todos if eh_cad(d)]
    incertos = [d for d in todos if duvidoso(d)]
    pasta_docs = pasta / "documentos"
    pasta_docs.mkdir(exist_ok=True)
    # 2026-12-06.8 (dono): discrimina DWG e DXF sem mudar a lista usada nas análises.
    res = {"total": len(docs), "lidos": [], "dwg_lidos": 0, "dxf_lidos": 0,
           "sem_arquivo": [], "falhas": [], "pendentes_tempo": [],
           "incertos": [f"{d['ordem']:03d} {d.get('nome', '')}" for d in incertos], "indice": "documentos/_cad.txt"}
    inicio = time.time()
    linhas = []
    pronto = disponivel()
    for d in docs:
        rotulo = f"{d['ordem']:03d} {d.get('nome', '')}"
        orig = original_de(d)
        if not orig:
            res["sem_arquivo"].append(rotulo)
            linhas.append(f"- {rotulo}: arquivo não baixado do SEI (o robô tenta de novo na próxima profunda)")
            continue
        if not pronto:
            res["falhas"].append(rotulo)
            linhas.append(f"- {rotulo}: leitor de DWG não instalado no robô")
            continue
        resta = limite_total - (time.time() - inicio)
        ja_feito = any((m := CACHE / d["id"] / nome).exists() and m.read_text().strip() == chave_de(orig)
                       for nome in ("chave.txt", "falha.txt"))
        if resta < 60 and not ja_feito:
            res["pendentes_tempo"].append(rotulo)
            linhas.append(f"- {rotulo}: não lido nesta profunda (tempo); fica para a próxima")
            continue
        r = processar(d, orig, pasta_docs, resta)
        if r.get("erro"):
            res["falhas"].append(rotulo)
            linhas.append(f"- {rotulo}: não consegui ler ({r['erro']}); abrir num programa de CAD")
        else:
            res["lidos"].append(rotulo)
            formato = formato_de(orig)
            if formato:
                res[f"{formato}_lidos"] += 1
            txt = next((a for a in r["arquivos"] if a.endswith(".txt")), "")
            if r.get("parcial"):
                linhas.append(f"- {rotulo}: {r['parcial']}. documentos/{txt}")
                continue
            imgs = sorted((a for a in r["arquivos"] if a.endswith(".png")), key=lambda a: int(re.search(r"_p(\d+)\.png$", a)[1]) if re.search(r"_p(\d+)\.png$", a) else 0)  # p2 antes de p10
            folhas = ""
            try:
                m = re.search(r"^Folhas \(layouts\): (.+)$", (pasta_docs / txt).read_text(encoding="utf-8"), re.M)
                folhas = f" — folha(s): {m.group(1)[:150]}" if m else ""
            except Exception:
                pass
            linhas.append(f"- {rotulo}{folhas}: documentos/{txt}"
                          + (f" + {len(imgs)} imagem(ns) {imgs[0]} a {imgs[-1]}" if imgs else ""))
    if docs:
        cab = (f"ARQUIVOS DE CAD (DWG/DXF) DO PROCESSO: {len(docs)} — {len(res['lidos'])} lido(s). Cada "
               "NNN_dwg.txt traz camadas, blocos contados, áreas de polígonos fechados, cotas medidas e textos; "
               "NNN_dwg_pN.png é a imagem do desenho (modelo e folhas).")
    elif incertos:
        cab = (f"ARQUIVOS DE CAD (DWG/DXF) DO PROCESSO: nenhum identificado, MAS {len(incertos)} anexo(s) não puderam "
               "ser abertos pelo robô e podem ser DWG"
               + (" (o nome de algum cita DWG/DXF)" if any(nome_de_cad(d) for d in incertos) else "")
               + ". NÃO afirme que falta DWG: diga que estes anexos precisam ser conferidos no SEI.")
    else:
        cab = ("ARQUIVOS DE CAD (DWG/DXF) DO PROCESSO: NENHUM. Projetos para análise/aprovação devem vir também "
               "em .dwg (IN-01/2024 GEREST, item 5.1.2, regra interna; GOINFRA IP-13/2018: plantas em .dxf e .dwg).")
    linhas += [f"- {r}: anexo sem leitura (não abriu ou veio a tela do SEI): conferir no SEI se é DWG"
               for r in res["incertos"]]
    (pasta_docs / "_cad.txt").write_text(cab + "\n" + "\n".join(linhas) + "\n", encoding="utf-8")
    return res


def main():
    args = sys.argv[1:]
    if args[:1] == ["--arquivo"] and len(args) >= 3:
        try:
            return ler_um(args[1], args[2], args[3] if len(args) > 3 else Path(args[1]).name)
        except Exception as e:
            print(f"erro: {e}", file=sys.stderr)
            return 1
    if len(args) == 1 and Path(args[0]).is_dir():
        r = preparar(args[0])
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
