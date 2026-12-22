#!/usr/bin/env python3
"""💰 Tabelas oficiais de preços da GERCON (GO): download, biblioteca no layout da unidade e índice de preços.

Fase 2 do multiunidade (2026-11-07). Biblioteca em ~/sei_coleta/tabelas/:
  downloads/            bruto + extraído + manifest.json (uma pasta por fonte e mês)
  40_Tabelas Atuais/    mesmo layout de GER_CCV/40_Tabelas Atuais da unidade (organizar_como_gercon)
  indice/<FONTE>_<AAAA-MM>.json   {regime: {tipo: {código: [preço, descrição, unidade]}}} para a conferência
Robô: atualizar() baixa só o que é novo e devolve as novidades; indice(fonte, mes) lê o índice;
garantir_sinapi(mes) baixa um mês antigo do SINAPI quando a planilha declara outro mês.

Baixador (escrito e testado em 07/11/2026):

Fontes: SINAPI (Caixa), GOINFRA (rodoviárias=infra, projetos, obras civis),
SICRO (DNIT obras GO + consultoria), ANP (asfaltos + combustíveis).

Uso:
  python baixar_tabelas.py DEST [--so sinapi,goinfra,sicro,anp]   # baixa
  python baixar_tabelas.py DEST --teste       # só descobre as edições (sem baixar)
  python baixar_tabelas.py DEST --gercon RAIZ # baixa e organiza no layout "40_Tabelas Atuais"

Só stdlib (openpyxl opcional, usado apenas para achar o mês do arquivo da ANP).
Arquivos baixados são dados não confiáveis: nada aqui os executa.
"""
import fcntl
import http.cookiejar
import html
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from contextlib import closing
from datetime import date

from sei_arquivo import caminho_atomico, gravar_atomico, rodar_em_grupo

MAX_BYTES = 200 * 1024 * 1024
MAX_DESCOMPACTADO = 2 * 1024 ** 3     # zip/7z que descompacta acima disto é recusado (bomba de descompressão)
TIMEOUT = 90
UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]

# Um opener com cookies: a Caixa só responde corpo quando os cookies passam pelos redirects.
_opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def _sem_acento(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def _url(u):
    """Codifica espaços/acentos do caminho (links da GOINFRA vêm crus)."""
    p = urllib.parse.urlsplit(html.unescape(u))
    path = urllib.parse.quote(urllib.parse.unquote(p.path), safe="/%")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, p.query, ""))


def _req(url, data=None, headers=None):
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(headers or {})
    return _opener.open(urllib.request.Request(_url(url), data=data, headers=h), timeout=TIMEOUT)


def get_text(url, data=None, headers=None):
    with _req(url, data, headers) as r:
        return r.read(20 * 1024 * 1024).decode(r.headers.get_content_charset() or "utf-8", "replace")


def get_json(url, headers=None):
    return json.loads(get_text(url, headers=dict({"Accept": "application/json"}, **(headers or {}))))


def baixar(url, destino):
    """GET em streaming com teto de tamanho e checagem de truncamento; valida o formato."""
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    n = 0
    with caminho_atomico(destino) as parte:
        with _req(url) as r, open(parte, "wb") as f:
            esperado = r.headers.get("Content-Length")
            esperado = int(esperado) if esperado and esperado.isdigit() else None
            if esperado and esperado > MAX_BYTES:
                raise IOError(f"{url}: {esperado} bytes > teto {MAX_BYTES}")
            while True:
                bloco = r.read(1 << 20)
                if not bloco:
                    break
                n += len(bloco)
                if n > MAX_BYTES:
                    raise IOError(f"{url}: passou do teto de {MAX_BYTES} bytes")
                f.write(bloco)
        if esperado is not None and n != esperado:
            raise IOError(f"{url}: truncado ({n} de {esperado} bytes)")
        verificar(str(parte))
    return {"arquivo": destino, "url": url, "bytes": n}


def _rodar_7z(args, arquivo, timeout):
    # 2026-12-05.8 (dono): tempo esgotado vira falha de teste ou extração.
    try:
        return subprocess.run(["7z", *args, arquivo], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise IOError(f"{arquivo}: 7z {args[0]} falhou: tempo esgotado") from e


def verificar(caminho):
    with open(caminho, "rb") as f:
        cab = f.read(8)
    ext = caminho.lower().rsplit(".", 1)[-1]
    if ext in ("zip", "xlsx"):
        with zipfile.ZipFile(caminho) as z:
            ruim = z.testzip()
            if ruim:
                raise IOError(f"{caminho}: membro corrompido {ruim}")
    elif ext == "xls":
        if cab[:4] != b"\xd0\xcf\x11\xe0":
            raise IOError(f"{caminho}: não é XLS (OLE2), começa com {cab!r}")
    elif ext == "7z":
        if cab[:6] != b"7z\xbc\xaf\x27\x1c":
            raise IOError(f"{caminho}: não é 7z")
        r = _rodar_7z(["t"], caminho, 120)
        if r.returncode != 0:
            raise IOError(f"{caminho}: 7z t falhou: {r.stdout[-300:]}")
    elif ext == "pdf" and cab[:4] != b"%PDF":
        raise IOError(f"{caminho}: não é PDF")


def _checar_descompactado(arquivo, total):
    if total > MAX_DESCOMPACTADO:
        raise IOError(f"{arquivo}: descompactaria {total} bytes > teto {MAX_DESCOMPACTADO}")


def extrair(arquivo, pasta):
    """Extrai zip/7z numa pasta nova, recusando caminhos que escapem dela."""
    os.makedirs(pasta, exist_ok=True)
    raiz = os.path.realpath(pasta)
    if arquivo.lower().endswith(".zip"):
        with zipfile.ZipFile(arquivo) as z:
            _checar_descompactado(arquivo, sum(i.file_size for i in z.infolist()))
            for m in z.namelist():
                if not os.path.realpath(os.path.join(raiz, m)).startswith(raiz + os.sep):
                    raise IOError(f"{arquivo}: caminho suspeito {m}")
            z.extractall(raiz)
    else:
        # 2026-12-05.9 (dono): só valida e extrai depois de listar com sucesso.
        r = _rodar_7z(["l", "-slt", "-ba"], arquivo, 120)
        if r.returncode != 0:
            raise IOError(f"{arquivo}: 7z l falhou: {r.stdout[-300:]}")
        lst = r.stdout
        _checar_descompactado(arquivo, sum(int(t) for t in re.findall(r"^Size = (\d+)$", lst, re.M)))
        for m in re.findall(r"^Path = (.+)$", lst, re.M):
            if not os.path.realpath(os.path.join(raiz, m)).startswith(raiz + os.sep):
                raise IOError(f"{arquivo}: caminho suspeito {m}")
        r = _rodar_7z(["x", "-y", "-snl-", f"-o{raiz}"], arquivo, 1800)
        if r.returncode != 0:
            raise IOError(f"7z x falhou: {r.stdout[-300:]}")
    return sorted(os.path.join(d, f) for d, _, fs in os.walk(raiz) for f in fs)


# ---------------------------------------------------------------- SINAPI
SINAPI_API = ("https://www.caixa.gov.br/_api/web/lists/getbytitle('Downloads')/Items"
              "?$select=Title,Modified,FileLeafRef,EncodedAbsUrl,FileSizeDisplay,Categoria/ID"
              "&$expand=Categoria&$filter=Categoria/ID%20eq%20888&$top=5000")


def descobrir_sinapi(mes=None):
    # Categoria 888 = "Relatórios a partir de 2025" (pacote nacional, todas as UF).
    # Lista SharePoint usada pelo downloads.js do site da Caixa.
    _req("https://www.caixa.gov.br/site/Paginas/downloads.aspx").close()  # pega cookies
    itens = get_json(SINAPI_API, {"Accept": "application/json;odata=nometadata"})["value"]
    ed = {}
    for it in itens:
        m = re.match(r"SINAPI-(\d{4})-(\d{2})-formato-(xlsx|pdf)\.zip$", it["FileLeafRef"])
        if m:
            ed.setdefault(f"{m[1]}-{m[2]}", {})[m[3]] = it["EncodedAbsUrl"].replace("http://", "https://")
    mes = mes if mes in ed else max(ed)
    return {"mes": mes, "urls": ed[mes], "meses": sorted(ed)}


def baixar_sinapi(dest, uf="GO", pdf=False, mes=None):
    """Pacote nacional (todas as UF, onerado e desonerado no mesmo xlsx). uf só filtra na leitura."""
    d = descobrir_sinapi(mes)
    if mes and d["mes"] != mes:
        raise IOError(f"SINAPI {mes} não está na lista da Caixa (há de {d['meses'][0]} a {d['meses'][-1]})")
    pasta = os.path.join(dest, "sinapi", d["mes"])
    arqs = []
    for fmt in (["xlsx", "pdf"] if pdf else ["xlsx"]):
        u = d["urls"][fmt]
        info = baixar(u, os.path.join(pasta, u.rsplit("/", 1)[1]))
        info["extraidos"] = extrair(info["arquivo"], os.path.join(pasta, f"extraido-{fmt}"))
        arqs.append(info)
    return {"fonte": "SINAPI", "mes": d["mes"], "uf": uf, "arquivos": arqs}


# ---------------------------------------------------------------- GOINFRA
GOINFRA = "https://goias.gov.br/goinfra"
# Obras rodoviárias (infra): posts WordPress; Projetos e consultoria: páginas. Lista vem da mais nova para a mais velha.
GOINFRA_INFRA = {"posts": ["custo-referencial-de-servicos-2", "custo-referencial-de-materiais-2",
                           "custo-referencial-de-mao-de-obra-2", "relatorio-de-composicao-do-servico-2",
                           "referencial-de-equipamentos-analitico"]}
GOINFRA_PROJ = {"pages": ["obras-rodoviarias-custo-referencial-de-servicos",
                          "obras-rodoviarias-custo-referencial-de-materiais",
                          "obras-rodoviarias-custo-referencial-de-mao-de-obra",
                          "obras-rodoviarias-relatorio-de-composicao-do-servico"]}


def _mes_txt(txt):
    m = re.search(r"(" + "|".join(MESES) + r")\s*[/-]\s*(\d{4})", _sem_acento(txt))
    return f"{m[2]}-{MESES.index(m[1]) + 1:02d}" if m else None


def _goinfra_tabelas(tipo, slugs):
    """[(tabela, regime, mes, url_xls)] lidos do conteúdo renderizado (um <p> por tabela)."""
    out = []
    for slug in slugs:
        js = get_json(f"{GOINFRA}/wp-json/wp/v2/{tipo}?slug={slug}&_fields=content")
        if not js:
            raise IOError(f"GOINFRA: {tipo}/{slug} sumiu")
        for par in re.split(r"</p>|<br\s*/?>\s*<br", js[0]["content"]["rendered"]):
            for u in re.findall(r'href="([^"]+\.xls)"', par, re.I):
                t = re.search(r"/T(\d{3})(_[SC])?/", u)
                if not t:
                    continue
                txt = _sem_acento(re.sub("<[^>]+>", " ", html.unescape(par)))
                reg = {"_S": "ONERADA", "_C": "DESONERADA"}.get(t[2] or "",
                      "DESONERADA" if "com desonera" in txt else "ONERADA" if "sem desonera" in txt else "")
                out.append((int(t[1]), reg, _mes_txt(txt), u.replace("http://", "https://")))
    return out


def _goinfra_obras_civis():
    """Obras civis: árvore de arquivos via admin-ajax (pasta 118 = Relatório Sintético)."""
    form = {"action": "la_load_folder", "rel": "arquivos", "level": "2", "page": "1", "per": "500",
            "ord": "desc", "base": "/wp-content/uploads/sites/77/tabela-de-composicao/118"}
    h = get_text(f"{GOINFRA}/wp-admin/admin-ajax.php", urllib.parse.urlencode(form).encode(),
                 {"Content-Type": "application/x-www-form-urlencoded"})
    out = []
    for nome in set(re.findall(r"TABELA (\d+) - ([A-ZÇ]+-\d{4}) - (COM|SEM) DESONERA", urllib.parse.unquote(h))):
        n = int(nome[0])
        reg = "DESONERADA" if nome[2] == "COM" else "ONERADA"
        for f in ("Custo_Referencial_de_Servicos", "Material", "Mao_de_obra", "Relatorio_de_Composicao_do_Servi"):
            out.append((n, reg, _mes_txt(nome[1].replace("-", "/")),
                        f"{GOINFRA}/wp-content/uploads/sites/77/tabela-de-composicao/{n}/{f}.xls"))
    return out


def _ultimas(tabs, por_regime=True):
    """Fica com a tabela de número mais alto (de cada regime); mês faltante vem da mesma tabela."""
    chave = (lambda t: t[1]) if por_regime else (lambda t: "")
    top = {}
    for t in tabs:
        top[chave(t)] = max(top.get(chave(t), 0), t[0])
    mes = {t[0]: t[2] for t in tabs if t[2]}
    return [(t[0], t[1], t[2] or mes.get(t[0]), t[3]) for t in tabs if t[0] == top[chave(t)]]


def descobrir_goinfra():
    r = {"infra": _ultimas(_goinfra_tabelas("posts", GOINFRA_INFRA["posts"])),
         # projetos não tem regime nas tabelas novas (T345); as antigas tinham _S/_C
         "projetos": _ultimas(_goinfra_tabelas("pages", GOINFRA_PROJ["pages"]), por_regime=False)}
    try:
        r["obras_civis"] = _ultimas(_goinfra_obras_civis())
    except Exception as e:  # obras civis não entra no layout GERCON; não derruba o resto
        r["obras_civis_erro"] = str(e)
    return r


def baixar_goinfra(dest):
    d = descobrir_goinfra()
    arqs, meses = [], {}
    for grupo in ("infra", "projetos", "obras_civis"):
        vistos = set()
        for n, reg, mes, u in d.get(grupo, []):
            if u in vistos:
                continue
            vistos.add(u)
            nome = os.path.basename(urllib.parse.unquote(u.rsplit("/", 1)[1]))
            if grupo == "obras_civis":
                nome = f"T{n}_{nome}"
            info = baixar(u, os.path.join(dest, "goinfra", grupo, f"T{n}" + (f"_{reg}" if reg else ""), nome))
            info.update(grupo=grupo, tabela=n, regime=reg or None, mes=mes)
            arqs.append(info)
            meses[grupo] = mes
    return {"fonte": "GOINFRA", "mes": meses, "arquivos": arqs}


# ---------------------------------------------------------------- SICRO
SICRO_OBRAS = ("https://www.gov.br/dnit/pt-br/assuntos/planejamento-e-pesquisa/custos-referenciais/"
               "sistemas-de-custos/sicro/relatorios/relatorios-sicro/{regiao}/{regiao}")
SICRO_CONSULT = ("https://www.gov.br/dnit/pt-br/assuntos/planejamento-e-pesquisa/custos-referenciais/"
                 "engenharia-consultiva-2/tabela-de-precos-de-consultoria-1/relatorios")
UF_SICRO = {"GO": ("centro-oeste", "goias"), "DF": ("centro-oeste", "distrito-federal"),
            "MT": ("centro-oeste", "mato-grosso"), "MS": ("centro-oeste", "mato-grosso-do-sul")}


def _sicro_ultima(indice_url, prefixo):
    """Acha no índice o link mais recente .../AAAA/<mes>/<mes>-AAAA[-revisado] (revisado ganha)."""
    h = get_text(indice_url)
    eds = []
    for u in set(re.findall(r'href="(' + re.escape(prefixo) + r'/(\d{4})/[^"]+)"', h)):
        m = re.search(r"/(" + "|".join(MESES) + r")-(\d{4})(-revisado)?$", u[0])
        if m:
            eds.append(((int(m[2]), MESES.index(m[1]) + 1, bool(m[3])), u[0]))
    (ano, mes, rev), pagina = max(eds)
    arqs = re.findall(r'href="([^"]+\.(?:7z|zip))"', get_text(pagina))
    if not arqs:
        raise IOError(f"SICRO: sem .7z/.zip em {pagina}")
    return {"mes": f"{ano}-{mes:02d}", "revisado": rev, "pagina": pagina, "urls": sorted(set(arqs))}


def descobrir_sicro(uf="GO"):
    regiao, estado = UF_SICRO[uf]
    base = SICRO_OBRAS.format(regiao=regiao).rsplit("/", 1)[0]
    return {"obras": _sicro_ultima(SICRO_OBRAS.format(regiao=regiao), f"{base}/{estado}"),
            "consultoria": _sicro_ultima(SICRO_CONSULT, SICRO_CONSULT)}


def baixar_sicro(dest, uf="GO"):
    d = descobrir_sicro(uf)
    arqs = []
    for tipo, ed in d.items():
        for u in ed["urls"]:
            info = baixar(u, os.path.join(dest, "sicro", tipo, ed["mes"], u.rsplit("/", 1)[1]))
            info["extraidos"] = extrair(info["arquivo"], os.path.join(dest, "sicro", tipo, ed["mes"], "extraido"))
            info.update(tipo=tipo, mes=ed["mes"], revisado=ed["revisado"])
            arqs.append(info)
    return {"fonte": "SICRO", "uf": uf, "mes": {k: v["mes"] for k, v in d.items()}, "arquivos": arqs}


# ---------------------------------------------------------------- ANP
ANP = "https://www.gov.br/anp/pt-br/assuntos/precos-e-defesa-da-concorrencia/precos/"


def descobrir_anp():
    asf = get_text(ANP + "precos-de-distribuicao-de-produtos-asfalticos")
    pdc = get_text(ANP + "precos-de-distribuicao-de-combustiveis")
    lpc = get_text(ANP + "levantamento-de-precos-de-combustiveis-ultimas-semanas-pesquisadas")
    urls = sorted(set(re.findall(r'href="([^"]+/preco-asfalto-(?:uf|regiao)[^"]*\.xlsx)"', asf)))
    urls += sorted(set(re.findall(r'href="([^"]+/pdc/mensal/combustiveis-liquidos-(?:estados|municipios)\.xlsx)"', pdc)))
    sem = re.findall(r'href="([^"]+/arquivos-lpc/\d{4}/revendas_lpc_[^"]+\.xlsx)"', lpc)
    # nomes misturam _ e -: ordena pelas datas do nome
    sem.sort(key=lambda u: re.sub(r"\D", "", u.rsplit("/", 1)[1]))
    if sem:
        urls.append(sem[-1])
    if len(urls) < 4:
        raise IOError(f"ANP: links esperados não encontrados ({urls})")
    return {"urls": urls}


def _mes_anp_asfalto(xlsx):
    """Último mês com dado na planilha por UF (precisa de openpyxl; sem ele devolve None)."""
    try:
        import openpyxl
    except ImportError:
        return None
    ultimo = None
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=True)) as wb:
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if isinstance(v, date) and v.year > 2000:
                        mes = (v.year, v.month)
                        ultimo = max(ultimo or mes, mes)
    return f"{ultimo[0]}-{ultimo[1]:02d}" if ultimo else None


def baixar_anp(dest):
    d = descobrir_anp()
    arqs = [baixar(u, os.path.join(dest, "anp", u.rsplit("/", 1)[1])) for u in d["urls"]]
    uf = next((a["arquivo"] for a in arqs if "preco-asfalto-uf" in a["arquivo"]), None)
    return {"fonte": "ANP", "mes": _mes_anp_asfalto(uf) if uf else None, "arquivos": arqs}


# ---------------------------------------------------------------- layout GERCON
def _mm(mes):  # "2026-08" -> ("2026_08", "08-2026")
    a, m = mes.split("-")
    return f"{a}_{m}", f"{m}-{a}"


def organizar_como_gercon(origem, destino_raiz):
    """Copia os arquivos do manifest.json de `origem` para o layout de 'GER_CCV/40_Tabelas Atuais/'.

    Só copia (não converte): onde a GERCON usa um arquivo derivado (SINAPI _SINTÉTICO/_INSUMOS
    e ANP_AAAA_MM.xlsx) o oficial vai ao lado com o nome original; ver FORMATOS.md.
    """
    man = json.load(open(os.path.join(origem, "manifest.json"), encoding="utf-8"))
    feitos = []

    def cp(src, *partes):
        dst = os.path.join(destino_raiz, *partes)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        feitos.append(dst)

    s = man.get("sinapi")
    if s:
        a_m, _ = _mm(s["mes"])
        base = f"SINAPI_{a_m}"
        for a in s["arquivos"]:
            for x in a.get("extraidos", []):
                cp(x, "6-SINAPI", base, os.path.basename(x))

    g = man.get("goinfra")
    if g:
        for a in g["arquivos"]:
            if not a.get("mes"):
                continue
            a_m, _ = _mm(a["mes"])
            nome = os.path.basename(a["arquivo"])
            if a["grupo"] == "infra":
                cp(a["arquivo"], "4-GOINFRA_INFRA", f"GO_INF_{a_m}", a["regime"] or "", nome)
            elif a["grupo"] == "projetos":
                cp(a["arquivo"], "5-GOINFRA_PROJETOS", f"GOINFRA_PRJ_{a_m}", nome)

    c = man.get("sicro")
    if c:
        for a in c["arquivos"]:
            a_m, _ = _mm(a["mes"])
            xs = [x for x in a.get("extraidos", []) if x.lower().endswith((".xlsx", ".xls"))]
            nomes = {os.path.basename(x) for x in xs}
            for x in xs:
                nome = os.path.basename(x)
                if a["tipo"] == "consultoria":
                    cp(x, "2-DNIT", "DNIT_CONSULTIVA", f"DNIT_CON_{a_m}", nome)
                    continue
                # O 7z do SICRO é plano: relatórios que dependem do regime vêm em par
                # "X.xlsx" (onerado) + "X - com desoneração.xlsx". Onerado -> _ONE (como a GERCON);
                # desonerado -> _DES; relatório sem par (composições, materiais) fica na raiz do mês.
                base, ext = os.path.splitext(nome)
                if base.endswith(" - com desoneração"):
                    sub = [f"DNIT_OBRA_{a_m}_DES"]
                elif f"{base} - com desoneração{ext}" in nomes:
                    sub = [f"DNIT_OBRA_{a_m}_ONE"]
                else:
                    sub = []
                cp(x, "2-DNIT", "DNIT_OBRA", f"DNIT_OBRA_{a_m}", *sub, nome)

    n = man.get("anp")
    if n and n.get("mes"):
        a_m, _ = _mm(n["mes"])
        for a in n["arquivos"]:
            cp(a["arquivo"], "1-ANP", f"ANP_{a_m}", os.path.basename(a["arquivo"]))
    return feitos


# ---------------------------------------------------------------- CLI
FONTES = {"sinapi": (descobrir_sinapi, baixar_sinapi), "goinfra": (descobrir_goinfra, baixar_goinfra),
          "sicro": (descobrir_sicro, baixar_sicro), "anp": (descobrir_anp, baixar_anp)}


def _autoteste():
    assert _mes_txt("SEM DESONERAÇÃO – JUNHO/2026 – Publicada") == "2026-06"
    assert _mes_txt("FEVEREIRO-2026".replace("-", "/")) == "2026-02"
    assert _url("http://x/a b/MÃO_DE_OBRA_T341.xls") == "http://x/a%20b/M%C3%83O_DE_OBRA_T341.xls"
    assert _ultimas([(339, "", "2026-06", "a"), (345, "", "2026-08", "b")]) == [(345, "", "2026-08", "b")]
    assert _ultimas([(274, "ONERADA", "2024-10", "x"), (345, "", None, "y"), (345, "", "2026-08", "z")],
                    por_regime=False) == [(345, "", "2026-08", "y"), (345, "", "2026-08", "z")]
    assert _mm("2026-07") == ("2026_07", "07-2026")


def main(argv):
    _autoteste()
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    dest = os.path.abspath(argv[0])
    so = argv[argv.index("--so") + 1].split(",") if "--so" in argv else list(FONTES)
    if "--teste" in argv:
        for f in so:
            try:
                print(f, json.dumps(FONTES[f][0](), ensure_ascii=False, indent=1))
            except Exception as e:
                print(f, "ERRO", repr(e))
        return 0
    os.makedirs(dest, exist_ok=True)
    mpath = os.path.join(dest, "manifest.json")
    man = _ler_manifest(mpath)
    falhas = 0
    for f in so:
        try:
            man[f] = FONTES[f][1](dest)
            print(f"OK {f}: mes={man[f]['mes']} arquivos={len(man[f]['arquivos'])}")
        except Exception as e:
            falhas += 1
            man[f + "_erro"] = repr(e)
            print(f"FALHOU {f}: {e!r}")
        _gravar_json(mpath, man, indent=1)
    if "--gercon" in argv:
        feitos = organizar_como_gercon(dest, argv[argv.index("--gercon") + 1])
        print(f"layout GERCON: {len(feitos)} arquivos")
    return 1 if falhas else 0


# ---------------------------------------------------------------- robô: biblioteca e índice
from pathlib import Path

RAIZ = Path.home() / "sei_coleta" / "tabelas"
DL = RAIZ / "downloads"
BIBLIOTECA = RAIZ / "40_Tabelas Atuais"
INDICE = RAIZ / "indice"
ANALITICO = RAIZ / "analitico"                       # composições abertas (coeficientes) e demais índices que não
#                                                      são "<FONTE>_<AAAA-MM>.json": fora de indice/ (meses_no_indice)
PASTA_UNIDADE = Path.home() / "40_Tabelas Atuais"    # cópia da pasta de trabalho da unidade (K:\GER_CCV): só leitura,
#                                                      atualizada à mão pelo dono; pode faltar ou estar defasada
UF_COL = {"insumo": 13, "composicao": 20}     # GO no SINAPI nacional: insumos col. N, composições col. U (0-based)
ABAS_SINAPI = {"ISD": ("onerado", "insumo"), "ICD": ("desonerado", "insumo"),
               "CSD": ("onerado", "composicao"), "CCD": ("desonerado", "composicao")}


def _gravar_json(arq, dados, **kw):
    """Grava por inteiro ou nada: temporário na mesma pasta + troca (reinício no meio não deixa JSON cortado)."""
    arq = Path(arq)
    gravar_atomico(arq, json.dumps(dados, ensure_ascii=False, **kw))
    return arq


def _ler_manifest(mpath):
    """manifest.json ou {} se faltar ou estiver ilegível: ele se reconstrói (só faz baixar e indexar de novo)."""
    try:
        return json.loads(Path(mpath).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f"aviso: {mpath} ilegível ({e}); sigo como se estivesse vazio e as tabelas serão baixadas de novo")
        return {}


def _gravar_indice(fonte, mes, dados):
    INDICE.mkdir(parents=True, exist_ok=True)
    return _gravar_json(INDICE / f"{fonte}_{mes}.json", dados)


def indexar_sinapi(xlsx, mes):
    """SINAPI_Referência: ISD/ICD (insumos) e CSD/CCD (composições), preço de GO. Nas composições o código
    está só na fórmula HYPERLINK (o valor gravado é 0): lê-se com data_only=False e tira-se do MATCH(…)."""
    return _gravar_indice("SINAPI", mes, _ler_referencia_sinapi(xlsx))


def _ler_referencia_sinapi(xlsx, *, mes_civil=None):
    import openpyxl
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=False)) as wb:
        dados = {}
        for aba, (regime, tipo) in ABAS_SINAPI.items():
            if aba not in wb.sheetnames:
                continue
            if mes_civil:
                topo = " ".join(_sem_acento(str(v)) for row in wb[aba].iter_rows(max_row=10, values_only=True)
                                for v in row if v is not None)
                meses = {f"{ano}-{mes}" for mes, ano in re.findall(
                    r"mes de referencia\s*:\s*(\d{2})/(\d{4})", topo)}
                if not meses:
                    raise ValueError(f"{aba}: competência SINAPI não confirmada pelo cabeçalho")
                if meses - {mes_civil}:
                    raise ValueError(f"{aba}: competência SINAPI {', '.join(sorted(meses))} diverge de {mes_civil}")
                regimes = {"onerado" if prefixo == "sem" else "desonerado"
                           for prefixo in re.findall(r"\b(sem|com) desoneracao\b", topo)}
                if not regimes:
                    raise ValueError(f"{aba}: regime SINAPI não confirmada pelo cabeçalho")
                if regimes - {regime}:
                    raise ValueError(f"{aba}: regime SINAPI {', '.join(sorted(regimes))} diverge de {regime}")
            alvo = dados.setdefault(regime, {}).setdefault(tipo, {})
            col = UF_COL[tipo]
            for i, row in enumerate(wb[aba].iter_rows(min_row=11, values_only=True)):
                if len(row) <= col:
                    continue
                cod = row[1]
                if isinstance(cod, str) and cod.startswith("="):
                    m = re.search(r"MATCH\((\d+),", cod)
                    cod = m[1] if m else None
                preco = row[col]
                if cod in (None, "", 0) or not isinstance(preco, (int, float)):
                    continue
                descricao = str(row[2] or "")
                alvo[str(cod).strip()] = [round(float(preco), 4), descricao if mes_civil else descricao[:160],
                                          str(row[3] or "")]
    return dados


def indexar_sicro(pasta, mes):
    """Sintéticos do SICRO GO (código com letra: composições numéricas, M materiais, P mão de obra, E
    equipamentos). Arquivo "- com desoneração" = desonerado; sem sufixo = onerado. Materiais só vêm no arquivo
    sem sufixo e valem para os dois regimes (não levam mão de obra). Composição sem arquivo "com desoneração" fica
    só no onerado: o custo dela muda com a desoneração (4805751: 62,32 onerado × 59,27 desonerado) e o desonerado
    a acusa como "sem referência desonerada". "_composicao_desonerada" diz se havia o arquivo desonerado."""
    import openpyxl
    dados = {"onerado": {}, "desonerado": {}, "_composicao_desonerada": False}
    for arq in sorted(Path(pasta).glob("*Relatório Sintético de *.xlsx")):
        nome = arq.name
        tipo = next((t for k, t in (("Composições", "composicao"), ("Materiais", "material"),
                                    ("Mão de Obra", "mao_de_obra"), ("Equipamentos", "equipamento")) if k in nome), None)
        if not tipo:
            continue
        regimes = ["desonerado"] if "com desoneração" in nome else (
            ["onerado", "desonerado"] if tipo == "material" else ["onerado"])
        if tipo == "composicao" and "com desoneração" in nome:
            dados["_composicao_desonerada"] = True
        col = 9 if tipo == "equipamento" else 3            # equipamento: custo produtivo (J)
        with closing(openpyxl.load_workbook(arq, read_only=True, data_only=True)) as wb:
            itens = {}
            for row in wb.worksheets[0].iter_rows(min_row=2, values_only=True):
                if len(row) > col and row[0] and isinstance(row[col], (int, float)):
                    un = "h" if tipo == "equipamento" else str(row[2] or "")    # equipamento: col. C é a aquisição
                    itens[str(row[0]).strip()] = [round(float(row[col]), 4), str(row[1] or "")[:160], un]
        for r in regimes:
            dados[r].setdefault(tipo, {}).update(itens)
    return _gravar_indice("SICRO", mes, dados)


def converter_xlsx(xls, timeout=3600):
    """.xls → .xlsx ao lado (LibreOffice com prioridade baixa e perfil próprio, para não brigar com outro soffice).
    Pula se o .xlsx já existe e é mais novo. Devolve o caminho do .xlsx ou None."""
    from sei_conversao_orcamento import _validar, converter_xlsx as converter
    xls = Path(xls)
    alvo = xls.with_suffix(".xlsx")
    with alvo.with_suffix(".xlsx.lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        if alvo.exists() and alvo.stat().st_mtime >= xls.stat().st_mtime and _validar(alvo):
            return alvo
        try:
            return converter(xls, alvo.parent, executar=rodar_em_grupo, timeout=timeout)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            return None


ROTULOS_GOINFRA = {"preco": ("PREÇO UNIT", "CUSTO UNIT", "VALOR COM ENCARGOS", "VL.PROD", "VL. PROD", "PRODUT", "TOTAL"),
                   "descricao": ("DESCRI", "SERVIÇO"), "unidade": ("UNID",)}


MESES_GOINFRA = ["JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO",
                 "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]


def ler_goinfra(xlsx, *, civil=False):
    """Relatório 'Crystal' da GOINFRA convertido: (meta, {código: [preço, descrição, unidade]}).
    O cabeçalho ("Código Auxiliar") se repete no meio do relatório; linhas de grupo (sem preço) ficam de fora.
    meta: regime (onerado/desonerado/None), mes (AAAA-MM), bdi (fração, só nos SERVIÇOS)."""
    import openpyxl
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=True)) as wb:
        ws = wb.worksheets[0]
        meta, itens, cols = {"regime": None, "mes": None, "bdi": None}, {}, None
        regimes, competencias = set(), set()
        for i, row in enumerate(ws.iter_rows(values_only=True), 1):
            txt = [str(v).upper() if v is not None else "" for v in row]
            junto = " ".join(txt)
            if i <= 7:
                if "COM DESONERA" in junto:
                    meta["regime"] = "desonerado"
                elif "SEM DESONERA" in junto:
                    meta["regime"] = "onerado"
                m = re.search(r"DATA BASE:\s*\d\d/(\d\d)/(\d{4})", junto)
                if m:
                    meta["mes"] = f"{m[2]}-{m[1]}"
                titulo = re.findall(rf"\b({'|'.join(MESES_GOINFRA)})/(\d{{4}})\b", junto)
                if titulo and not meta["mes"]:
                    meta["mes"] = f"{titulo[0][1]}-{MESES_GOINFRA.index(titulo[0][0]) + 1:02d}"
                if civil:
                    for termo in re.findall(r"\b(?:COM DESONERAÇÃO|SEM DESONERAÇÃO|DESONERAD[AO]|ONERAD[AO])\b",
                                            junto):
                        regimes.add("desonerado" if termo.startswith(("COM ", "DESONERAD")) else "onerado")
                    competencias.update(f"{ano}-{mes}" for mes, ano in
                                        re.findall(r"DATA BASE:\s*\d\d/(\d\d)/(\d{4})", junto))
                    competencias.update(f"{ano}-{MESES_GOINFRA.index(mes) + 1:02d}" for mes, ano in titulo)
                m = re.search(r"BDI:\s*([\d,]+)%", junto)
                if m:
                    meta["bdi"] = float(m[1].replace(",", ".")) / 100
            if any(t.startswith("CÓDIGO") for t in txt):
                cols = {"codigo": next(j for j, t in enumerate(txt) if t.startswith("CÓDIGO"))}
                for campo, chaves in ROTULOS_GOINFRA.items():
                    for chave in chaves:                         # a ordem das chaves é a preferência
                        j = next((j for j, t in enumerate(txt) if chave in t), None)
                        if j is not None:
                            cols[campo] = j
                            break
                continue
            if not cols or "preco" not in cols or len(row) <= cols["preco"]:
                continue
            cod, preco = row[cols["codigo"]], row[cols["preco"]]
            if cod in (None, "") or not isinstance(preco, (int, float)):
                continue
            g = lambda c: str(row[cols[c]] or "").strip() if c in cols and len(row) > cols[c] else ""
            descricao = g("descricao")
            itens[str(cod).strip()] = [round(float(preco), 4), descricao if civil else descricao[:160],
                                        g("unidade")]
    if civil:
        if len(regimes) > 1 or len(competencias) > 1:
            raise ValueError("regimes ou competências divergentes no cabeçalho civil")
        meta["regime"] = next(iter(regimes), meta["regime"])
    return meta, itens


TIPO_GOINFRA = (("SERVI", "servico"), ("CUSTO_REFERENCIAL", "servico"), ("MATERIAL", "material"),
                ("MÃO", "mao_de_obra"), ("MAO", "mao_de_obra"), ("EQUIPAMENTO", "equipamento"))


def indexar_goinfra(man, timeout=3600):
    """Converte (devagar no Pi; roda de madrugada) e indexa os relatórios da GOINFRA do manifest:
    GOINFRA_INFRA_<mes>.json, GOINFRA_PROJETOS_<mes>.json, GOINFRA_CIVIS_<mes>.json. As composições
    analíticas (COMPOSIÇÕES, Relatorio_de_Composicao) não entram: são enormes e o preço está nos SERVIÇOS.
    Preço de serviço da GOINFRA já tem BDI: o índice guarda "_bdi" por regime para a conferência."""
    g = man.get("goinfra") or {}
    grupos = {"infra": "GOINFRA_INFRA", "projetos": "GOINFRA_PROJETOS", "obras_civis": "GOINFRA_CIVIS"}
    feitos, erros = [], []
    por_indice = {}
    incompletos = set()
    for a in g.get("arquivos", []):
        nome = os.path.basename(a["arquivo"]).upper()
        tipo = next((t for k, t in TIPO_GOINFRA if k in nome), None)
        if not tipo or "COMPOSI" in nome or a.get("grupo") not in grupos:
            continue
        fonte = grupos[a["grupo"]]
        try:
            xlsx = converter_xlsx(a["arquivo"], timeout)
            if not xlsx:
                raise ValueError("o LibreOffice não converteu")
            meta, itens = ler_goinfra(xlsx)
        except Exception as e:
            incompletos.add((fonte, a.get("mes") or g.get("mes", {}).get(a["grupo"])))
            erros.append(f"{nome}: {e!r}"[:200])
            continue
        mes = meta["mes"] or a.get("mes")
        d = por_indice.setdefault((fonte, mes), {})
        reg = meta["regime"] or {"ONERADA": "onerado", "DESONERADA": "desonerado"}.get(a.get("regime") or "")
        for r in ([reg] if reg else ["onerado", "desonerado"]):   # regime da URL antes de gravar nos dois (agy C11)
            d.setdefault(r, {}).setdefault(tipo, {}).update(itens)
            if tipo == "servico" and meta["bdi"]:
                d.setdefault("_bdi", {})[r] = meta["bdi"]
    for (fonte, mes), d in por_indice.items():
        if mes:
            # 2026-12-22 (auditoria): o que leu já serve; a marca faz a madrugada tentar de novo o que faltou.
            if {(fonte, mes), (fonte, None)} & incompletos:
                d["_incompleto"] = True
            feitos.append(_gravar_indice(fonte, mes, d))
    return feitos, erros


def _sem_oficial(fonte, mes):
    """Falta o índice do download oficial: não há índice, ou o que há veio da pasta da unidade ("_origem")."""
    d = indice(fonte, mes)
    return not d or "_origem" in d or "_incompleto" in d


def processar_pendentes(timeout=3600):
    """Madrugada: indexa o que ainda não tem índice oficial (SINAPI, SICRO e a conversão lenta da GOINFRA), depois
    as composições abertas, a tabela SEINFRA e os preços de projetos (_indexar_extras)."""
    mpath = DL / "manifest.json"
    if not mpath.exists():
        return {"feitos": [], "erros": []}
    man = _ler_manifest(mpath)
    feitos, erros = [], []
    s, c = man.get("sinapi") or {}, man.get("sicro") or {}
    if (s.get("mes") and _sem_oficial("SINAPI", s["mes"])) or \
            ((c.get("mes") or {}).get("obras") and _sem_oficial("SICRO", c["mes"]["obras"])):
        feitos += _indexar_manifest(man)
    g = man.get("goinfra") or {}
    faltam = [k for k, f in (("infra", "GOINFRA_INFRA"), ("projetos", "GOINFRA_PROJETOS"),
                             ("obras_civis", "GOINFRA_CIVIS")) if (g.get("mes") or {}).get(k)
              and _sem_oficial(f, g["mes"][k])]
    if faltam:
        f2, e2 = indexar_goinfra(man, timeout)
        feitos += f2
        erros += e2
    erros += _indexar_extras(man)
    return {"feitos": [str(f) for f in feitos], "erros": erros}


def _indexar_extras(man):
    """Composições abertas (SINAPI e SICRO) das edições do manifest, tabela SEINFRA vigente e preços de projetos
    (refeitos quando há índice GOINFRA de projetos mais novo). Devolve os avisos; falha não derruba a noite.
    Cada garantir pega a trava comum sozinho: não chamar com a trava na mão."""
    import datetime
    import sei_composicoes
    import sei_projetos_preco
    import sei_seinfra
    avisos = []
    for fonte, mes in (("SINAPI", (man.get("sinapi") or {}).get("mes")),
                       ("SICRO", ((man.get("sicro") or {}).get("mes") or {}).get("obras"))):
        if not mes or (ANALITICO / f"{fonte}_{mes}.json").exists():
            continue
        try:
            idx, alertas = sei_composicoes.garantir(fonte, mes)
            if idx is None:
                avisos.append(f"composições do {fonte} de {mes}: " + "; ".join(alertas))
        except Exception as e:
            avisos.append(f"composições do {fonte} de {mes}: {e!r}"[:200])
    try:
        ind = sei_seinfra.garantir(datetime.date.today().strftime("%Y-%m"))
        if ind and ind.get("_incompleto"):
            avisos.append(f"tabela SEINFRA de {ind['_edicao']}: alguma planilha não pôde ser lida")
    except Exception as e:
        avisos.append(f"tabela SEINFRA: {e!r}"[:200])
    proj = ANALITICO / "PROJETOS.json"
    novos = (a.stat().st_mtime for a in INDICE.glob("GOINFRA_PROJETOS_*.json"))
    if not proj.exists() or any(m > proj.stat().st_mtime for m in novos):
        try:
            sei_projetos_preco.indexar()
        except Exception as e:
            avisos.append(f"preços de projetos: {e!r}"[:200])
    return avisos


def indice_goinfra(mes):
    """Os três índices da GOINFRA do mês juntos (infra primeiro, depois projetos e obras civis). "_bdi" é o da
    infra; o serviço de projetos ou da civil leva o BDI do próprio ramo em "_bdi_servico" ({código: {regime: BDI}};
    {} = sem BDI embutido), para a conferência não descontar o BDI da infra de um preço de outro ramo."""
    junto = {}
    for f in ("GOINFRA_INFRA", "GOINFRA_PROJETOS", "GOINFRA_CIVIS"):
        d = indice(f, mes) or {}
        for regime, tipos in d.items():
            if regime == "_bdi" and f == "GOINFRA_INFRA":
                junto["_bdi"] = tipos
            if regime.startswith("_"):
                continue
            for tipo, itens in tipos.items():
                alvo = junto.setdefault(regime, {}).setdefault(tipo, {})
                for k, v in itens.items():
                    if k not in alvo and tipo == "servico" and f != "GOINFRA_INFRA":
                        taxas = junto.setdefault("_bdi_servico", {}).setdefault(k, dict(junto.get("_bdi", {})))
                        taxas[regime] = (d.get("_bdi") or {}).get(regime)
                    alvo.setdefault(k, v)
    return junto or None


def indice(fonte, mes):
    try:
        return json.loads((INDICE / f"{fonte}_{mes}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def meses_no_indice(fonte):
    """Meses ("AAAA-MM") com índice da fonte (ex.: "GOINFRA_INFRA"). "GOINFRA" junta os três ramos."""
    return sorted({a.stem.rsplit("_", 1)[1] for a in INDICE.glob(f"{fonte}_*.json")})


def _indexar_manifest(man):
    feitos = []
    s = man.get("sinapi")
    if s:
        for a in s["arquivos"]:
            for x in a.get("extraidos", []):
                if os.path.basename(x).startswith("SINAPI_Refer"):
                    feitos.append(indexar_sinapi(x, s["mes"]))
    c = man.get("sicro")
    if c:
        for a in c["arquivos"]:
            if a.get("tipo") == "obras" and a.get("extraidos"):
                feitos.append(indexar_sicro(os.path.dirname(a["extraidos"][0]), a["mes"]))
    return feitos


def garantir_sinapi(mes):
    """Índice do SINAPI de um mês (baixa e indexa se faltar). Devolve o índice ou None."""
    dados = indice("SINAPI", mes)
    if dados or os.getenv("JASEI_ORCAMENTO_LOCAL") == "1":
        return dados
    DL.mkdir(parents=True, exist_ok=True)
    with (DL / f"SINAPI_{mes}.lock").open("ab") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        if dados := indice("SINAPI", mes):
            return dados
        info = baixar_sinapi(str(DL), mes=mes)
        _indexar_manifest({"sinapi": info})
        return indice("SINAPI", mes)


def edicao_atual(man, fonte):
    v = man.get(fonte) or {}
    return v.get("mes") if isinstance(v, dict) else None


def atualizar(so=None):
    """Descobre as edições; baixa só as novas, organiza no layout da GERCON e indexa.
    Devolve {"novidades": [(fonte, mes)], "erros": [(fonte, erro)], "atuais": {fonte: mes}}."""
    DL.mkdir(parents=True, exist_ok=True)
    mpath = DL / "manifest.json"
    man = _ler_manifest(mpath)
    novidades, erros = [], []
    for f in so or list(FONTES):
        try:
            antes = json.dumps(edicao_atual(man, f), sort_keys=True)
            d = FONTES[f][0]()
            mes_novo = d.get("mes") if f in ("sinapi",) else None
            if f == "sinapi" and mes_novo == edicao_atual(man, f):
                continue
            if f == "sicro":
                atuais = {(a.get("tipo"), a.get("mes"), a.get("revisado"), a.get("url"))
                          for a in (man.get(f) or {}).get("arquivos", [])}
                publicados = {(tipo, ed["mes"], ed["revisado"], url)
                              for tipo, ed in d.items() for url in ed["urls"]}
                if publicados == atuais:
                    continue
            if f == "goinfra" and edicao_atual(man, f) == {k: (v[0][2] if v else None)
                                                           for k, v in d.items() if isinstance(v, list)}:
                continue
            man[f] = FONTES[f][1](str(DL))
            man.pop(f + "_erro", None)
            if f == "sicro" or json.dumps(edicao_atual(man, f), sort_keys=True) != antes:
                novidades.append((f, edicao_atual(man, f)))
        except Exception as e:
            erros.append((f, repr(e)[:200]))
            man[f + "_erro"] = repr(e)[:300]
        _gravar_json(mpath, man, indent=1)
    if novidades:
        organizar_como_gercon(str(DL), str(BIBLIOTECA))
        _indexar_manifest(man)
    return {"novidades": novidades, "erros": erros, "atuais": {f: edicao_atual(man, f) for f in FONTES}}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--atualizar"]:
        print(json.dumps(atualizar(), ensure_ascii=False, indent=1))
        sys.exit(0)
    if sys.argv[1:2] == ["--pendentes"]:
        print(json.dumps(processar_pendentes(), ensure_ascii=False, indent=1))
        sys.exit(0)
    if sys.argv[1:2] == ["--indexar"]:
        print([str(a) for a in _indexar_manifest(json.loads((DL / "manifest.json").read_text(encoding="utf-8")))])
        sys.exit(0)
    sys.exit(main(sys.argv[1:]))
