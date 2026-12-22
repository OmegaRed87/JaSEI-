"""Tabela própria da SEINFRA para obras civis (preços, composições com coeficientes, insumos cotados, mapa de cotação).

Fonte: <PASTA_UNIDADE>/9- SEINFRA/SEINFRA_CIVIL/SEINFRA_AAAA_MM/SEINFRA_<BASE>_AAAA_MM_<ONE|DES>/
Tabela_Seinfra_CIVIL_AAAA_MM_<BASE>_<ONE|DES>.xlsx
(42-47 MB por causa das imagens: lemos os XML das abas direto do zip, sem openpyxl, sob a trava de trabalho pesado).
Índice por edição em sei_tabelas.ANALITICO/SEINFRA_<AAAA-MM>.json.
Uso: python sei_seinfra.py 20-005 2025-12 onerado SINAPI
"""
from sei_arquivo import gravar_atomico, rodar_em_grupo
import datetime
import fcntl
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import sei_tabelas

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
TRAVA = "/tmp/claude-1000/sei-pesado.lock"
REGIMES = {"ONE": "onerado", "DES": "desonerado"}
# sem cópias e recortes; o nome real varia (2024-07 usa "Goinfra")
ARQ = re.compile(r"^Tabela_Seinfra_CIVIL_(\d{4})_(\d{2})_(SINAPI|GOINFRA)_(ONE|DES)\.xlsx$", re.I)
COD_SERVICO = re.compile(r"^(\d{2}-\d{3}|ADM-\d+)$")
COD_INSUMO = re.compile(r"^[A-Z]\d{3}$")
VALIDADE_COTACAO = 180  # dias, a própria tabela recomenda


def _raiz():
    return sei_tabelas.PASTA_UNIDADE / "9- SEINFRA" / "SEINFRA_CIVIL"


def _arquivos(edicao):
    """{"SINAPI/onerado": caminho} das variantes da edição "AAAA-MM" que existem na pasta da unidade."""
    pasta = _raiz() / ("SEINFRA_" + edicao.replace("-", "_"))
    achados = {}
    for f in sorted(pasta.glob("*/*.xlsx")) if pasta.is_dir() else []:
        m = ARQ.match(f.name)
        if m and f"{m[1]}-{m[2]}" == edicao:
            achados[f"{m[3].upper()}/{REGIMES[m[4].upper()]}"] = f
    return achados


def edicoes(hoje=None):
    """Edições utilizáveis ("AAAA-MM", em ordem). Mês depois do mês corrente é rascunho e não entra."""
    corrente = (hoje or datetime.date.today()).strftime("%Y-%m")
    raiz = _raiz()
    nomes = [p.name[8:].replace("_", "-") for p in raiz.glob("SEINFRA_????_??")] if raiz.is_dir() else []
    return [e for e in sorted(nomes) if e <= corrente and _arquivos(e)]


# ---------------------------------------------------------------- leitura das abas direto do zip
def _textos(z):
    out = []
    if "xl/sharedStrings.xml" not in z.namelist():
        return out
    for _, e in ET.iterparse(z.open("xl/sharedStrings.xml")):
        if e.tag == NS + "si":
            out.append("".join(t.text or "" for t in e.iter(NS + "t")))
            e.clear()
    return out


def _linhas(z, arq, ss):
    """(nº da linha, {coluna: valor}); número vira int/float, erro de fórmula (#DIV/0!) fica como texto."""
    for _, e in ET.iterparse(z.open(arq)):
        if e.tag != NS + "row":
            continue
        r = {}
        for c in e.findall(NS + "c"):
            v, t = c.find(NS + "v"), c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(NS + "t"))
            elif v is None or v.text is None or t == "b":
                continue
            elif t == "s":
                val = ss[int(v.text)]
            elif t in ("str", "e"):
                val = v.text
            else:
                val = float(v.text)
                val = int(val) if val == int(val) else val
            r[re.match(r"[A-Z]+", c.get("r"))[0]] = val
        yield int(e.get("r")), r
        e.clear()


def _abas(z):
    """{nome da aba: caminho do XML dentro do zip}."""
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    return {s.get("name"): "xl/" + rels[s.get(NS_R + "id")].lstrip("/").removeprefix("xl/")
            for s in ET.fromstring(z.read("xl/workbook.xml")).iter(NS + "sheet")}


def _database(z):
    """Data-base real dos preços oficiais, lida dos vínculos externos (a edição é só um rótulo)."""
    alvos = " ".join(z.read(n).decode("utf-8", "ignore")
                     for n in z.namelist() if n.startswith("xl/externalLinks/_rels/"))
    achou = {}
    for nome, rx in (("SINAPI", r"SINAPI_(\d{4})_(\d{2})"), ("GOINFRA", r"(?:GOINFRA_CIVIL|GO_CIV)_(\d{4})_(\d{2})")):
        meses = [f"{a}-{m}" for a, m in re.findall(rx, alvos)]
        if meses:
            achou[nome] = max(meses)
    return achou


def _aba(abas, prefixo):
    """Nome da aba que começa por prefixo; KeyError com mensagem clara se uma edição renomear a aba."""
    for n in abas:
        if n.startswith(prefixo):
            return n
    raise KeyError(f"aba '{prefixo}...' não encontrada")


def _num(v):
    return isinstance(v, (int, float))


def _cod(v):
    return str(int(v)) if _num(v) else str(v or "").strip()


def _serial(v):
    return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))).isoformat() if _num(v) else None


def _ler(xlsx, variante, ano, mes):
    """Lê uma variante: (dados, alertas, database). dados = servico, insumo, composicao, cotacao."""
    with zipfile.ZipFile(xlsx) as z:
        ss, abas = _textos(z), _abas(z)
        nome_arq = Path(xlsx).name
        alertas = []

        def alerta(cod, aba, lin, msg):
            alertas.append(f"{variante} | {cod} | {aba}, linha {lin}: {msg} ({nome_arq})")

        def tabela(prefixo, rx):
            aba = _aba(abas, prefixo)
            out = {}
            for i, r in _linhas(z, abas[aba], ss):
                cod = _cod(r.get("B"))
                if i < 9 or not rx.match(cod) or cod.endswith("-000"):
                    continue
                p = r.get("E")
                if _num(p) and p > 0:
                    out[cod] = [round(p, 2), str(r.get("C", "")).strip()[:160], str(r.get("D", "")).strip()]
                else:
                    alerta(cod, aba, i, f"preço inválido ({p}); item não entra no índice")
            return out

        dados = {"servico": tabela("Tabela de Custos", COD_SERVICO), "insumo": tabela("Tabela de Insumos", COD_INSUMO)}

        comp = {}
        for aba in (n for n in abas if n.startswith(("Composi", "Estrutura"))):
            cur = cod_cur = None
            for i, r in _linhas(z, abas[aba], ss):
                a = str(r.get("A", "")).strip()
                if r.get("E") == "CONS." and a:
                    tot = r.get("H")
                    if not (_num(tot) and tot > 0):
                        alerta(a, aba, i, f"total da composição inválido ({tot})")
                        tot = None
                    tot = tot and round(tot, 2)
                    mem = re.sub(r"\s+", " ", str(r.get("I", ""))).removeprefix("Memorial:").strip()
                    cod_cur = a
                    cur = comp[a] = {"descricao": str(r.get("C", "")).strip()[:160],
                                     "unidade": str(r.get("D", "")).strip(), "itens": [], "total": tot,
                                     "memorial": mem, "_lin": i, "_aba": aba}
                elif cur and (a.startswith("CUSTO TOTAL") or str(r.get("C", "")).startswith("CUSTO TOTAL")):
                    cur = None
                elif cur and a and len(a) <= 2 and "B" in r and "E" in r:   # linha de componente
                    if not _num(r["E"]):
                        alerta(cod_cur, aba, i, f"item {_cod(r['B'])} com coeficiente inválido ({r['E']}); item descartado")
                        # 2026-12-22 (auditoria): composição sem componente obrigatório não pode fechar como conferida.
                        cur["incompleta"] = True
                        continue
                    if a.upper() not in ("S", "G", "P", "C"):
                        alerta(cod_cur, aba, i, f"item {_cod(r['B'])} com origem '{a}' não reconhecida (incluído)")
                    for col in "FG":
                        if not _num(r.get(col)):
                            alerta(cod_cur, aba, i, f"item {_cod(r['B'])} sem valor na coluna {col} ({r.get(col)})")
                    cur["itens"].append([
                        a.upper(), _cod(r["B"]), r["E"], round(r["F"], 4) if _num(r.get("F")) else None,
                        round(r["G"], 2) if _num(r.get("G")) else None,
                        str(r.get("C", "")).strip()[:160], str(r.get("D", "")).strip()])
        for cod, c in comp.items():
            soma = round(sum(it[4] or 0 for it in c["itens"]), 2)
            if c["total"] is not None and abs(soma - c["total"]) > 0.02:
                alerta(cod, c["_aba"], c["_lin"], f"soma dos parciais ({soma}) difere do total ({c['total']}); "
                       "composição calculada por módulo, conferir à mão")
            del c["_lin"], c["_aba"]
        dados["composicao"] = comp
        dados["cotacao"] = _mapa(z, abas, ss, alerta, datetime.date(ano, mes, 1))
        return dados, alertas, _database(z)


def _mapa(z, abas, ss, alerta, edicao):
    """Aba 'Mapa de Cotação': blocos de fornecedores seguidos de linhas código | descrição | un. | preços | adotado."""
    aba = _aba(abas, "Mapa de Cota")
    out, forn, adot, razao, datas = {}, [], None, {}, {}
    for i, r in _linhas(z, abas[aba], ss):
        a, c = str(r.get("A", "")).strip(), str(r.get("C", "")).strip()
        if a.startswith("IDENTIFICA"):
            forn = [k for k, v in r.items() if str(v).startswith("Fornecedor ") and k > "C"]
            adot = next((k for k, v in r.items() if str(v).startswith("Preço Adotado")), None)
            razao, datas = {}, {}
        elif c.startswith("Raz"):
            razao = {k: v for k, v in r.items() if k in forn and str(v).strip()}
        elif c.startswith("Data"):
            datas = {k: _serial(v) for k, v in r.items() if k in forn}
        elif COD_INSUMO.match(a) and adot:
            ps = [(k, r[k]) for k in forn if _num(r.get(k)) and r[k] > 0]
            vals = [round(p, 2) for _, p in ps]
            j = r.get(adot)
            j = round(j, 2) if _num(j) else j
            if not (_num(j) and j > 0):
                alerta(a, aba, i, f"preço adotado inválido ({j})")
                j = None
            crit = None
            if j and vals:
                crit = ("média" if abs(statistics.mean(vals) - j) <= 0.011 else
                        "menor preço" if abs(min(vals) - j) <= 0.011 else
                        "mediana" if abs(statistics.median(vals) - j) <= 0.011 else "outro")
            ds = [datas.get(k) for k, _ in ps if datas.get(k)]
            out[a] = {"precos": vals, "adotado": j, "criterio": crit, "datas": ds, "fornecedores": len(razao)}
            if len(vals) < 3:
                alerta(a, aba, i, f"só {len(vals)} preço(s) cotado(s), o mínimo é 3")
            velha = [d for d in ds if (edicao - datetime.date.fromisoformat(d)).days > VALIDADE_COTACAO]
            if velha:
                alerta(a, aba, i, f"cotação de {min(velha)} com mais de {VALIDADE_COTACAO} dias da edição")
    return out


def _ler_pesado(xlsx, variante, ano, mes):
    """Roda _ler num processo à parte, com prioridade baixa e sob a trava comum de trabalho pesado.
    Falha vira RuntimeError com a causa em uma linha."""
    Path(TRAVA).parent.mkdir(parents=True, exist_ok=True)
    saida = Path(tempfile.gettempdir()) / f"seinfra_{os.getpid()}_{variante.replace('/', '_')}.json"  # fora da unidade
    with open(TRAVA, "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            r = rodar_em_grupo(["nice", "-n", "15", sys.executable, str(Path(__file__).resolve()), "--ler",
                                str(xlsx), variante, str(ano), str(mes), str(saida)],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode:
                raise RuntimeError((r.stderr.strip().splitlines() or ["erro desconhecido"])[-1])
            return json.loads(saida.read_text(encoding="utf-8"))
        except subprocess.TimeoutExpired as e:
            # 2026-12-05.8 (dono): converte o tempo esgotado em falha de leitura.
            raise RuntimeError("tempo esgotado na leitura") from e
        finally:
            saida.unlink(missing_ok=True)


# ---------------------------------------------------------------- índice por edição
def _indexar(edicao, arquivos):
    """Índice da edição. Variante que não abre vira alerta e as outras seguem; "_incompleto" marca a falha."""
    ano, mes = int(edicao[:4]), int(edicao[5:])
    ind = {"_edicao": edicao, "_alertas": [], "_database": {}, "_arquivos": {}}
    for var, f in arquivos.items():
        try:
            dados, alertas, base = _ler_pesado(f, var, ano, mes)
        except Exception as e:  # arquivo truncado, aba renomeada, cópia em andamento...
            ind["_alertas"].append(f"{var} | - | arquivo {f.name} não pôde ser lido: {e}")
            ind["_incompleto"] = True
            continue
        ind[var] = dados
        ind["_alertas"] += alertas
        ind["_database"][var] = base
        ind["_arquivos"][var] = str(f.relative_to(sei_tabelas.PASTA_UNIDADE))
    return ind


def garantir(mes, hoje=None):
    """Índice da edição mais nova com mês <= mes ("AAAA-MM"), gravado em ANALITICO; None se não houver edição.
    Se alguma variante não puder ser lida, devolve o índice parcial (com alerta) sem gravá-lo."""
    ed = max((e for e in edicoes(hoje) if e <= mes), default=None)
    if not ed:
        return None
    arq = sei_tabelas.ANALITICO / f"SEINFRA_{ed}.json"
    arquivos = _arquivos(ed)
    if arq.exists() and arq.stat().st_mtime >= max(f.stat().st_mtime for f in arquivos.values()):
        return json.loads(arq.read_text(encoding="utf-8"))
    ind = _indexar(ed, arquivos)
    if not ind.get("_incompleto"):
        sei_tabelas.ANALITICO.mkdir(parents=True, exist_ok=True)
        gravar_atomico(arq, json.dumps(ind, ensure_ascii=False))
    return ind


def _variantes(ind, regime, base):
    bases = [base.upper()] if base else ["SINAPI", "GOINFRA"]
    return [v for v in (f"{b}/{regime}" for b in bases) if v in ind]


def preco(codigo, mes, regime, base=None, hoje=None):
    """Preço do serviço ou insumo cotado. Com base: (preço, variante, edição) ou None. Sem base (o orçamento não diz
    qual usou): lista de tuplas, uma por base que tem o código (0, 1 ou 2); quem decide é a conferência."""
    ind = garantir(mes, hoje)
    achados = []
    for v in _variantes(ind or {}, regime, base):
        item = ind[v]["servico"].get(codigo) or ind[v]["insumo"].get(codigo)
        if item:
            achados.append((item[0], v, ind["_edicao"]))
    return (achados[0] if achados else None) if base else achados


def indexado(mes):
    """Índice já gravado da edição mais nova com mês <= mes, ou None. Só lê (não abre as planilhas pesadas)."""
    eds = sorted(a.stem[8:] for a in sei_tabelas.ANALITICO.glob("SEINFRA_????-??.json") if a.stem[8:] <= mes)
    if not eds:
        return None
    arq = sei_tabelas.ANALITICO / f"SEINFRA_{eds[-1]}.json"
    chave = (str(arq), arq.stat().st_mtime_ns)
    if _LIDO.get("chave") != chave:                  # uma leitura por arquivo (reprecificar chama por auxiliar)
        _LIDO.update(chave=chave, ind=json.loads(arq.read_text(encoding="utf-8")))
    return _LIDO["ind"]


_LIDO = {}


def abrir(codigo, mes, regime, base, hoje=None, ind=None):
    """Composição aberta no formato de sei_composicoes.abrir (+ "memorial", "edicao", "origem" por item) ou None.
    A base (SINAPI ou GOINFRA) é obrigatória: não se escolhe uma em silêncio. Com `ind` (de `indexado`), só lê."""
    if not base:
        raise ValueError("abrir: informe a base (SINAPI ou GOINFRA)")
    ind = ind or garantir(mes, hoje)
    for v in _variantes(ind or {}, regime, base):
        c = ind[v]["composicao"].get(codigo)
        if not c:
            continue
        pref = f"{v} | {codigo} |"
        itens = [{"tipo": "C" if it[0] == "C" else "I", "origem": it[0], "codigo": it[1], "descricao": it[5],
                  "unidade": it[6], "coeficiente": it[2], "preco": it[3], "parcial": it[4]} for it in c["itens"]]
        alertas = [a.split(" (Tabela_")[0] for a in ind["_alertas"] if a.startswith(pref)]
        alertas += [f"item {i['codigo']} sem preço na tabela" for i in itens if i["preco"] is None]
        oficial = ind[v]["servico"].get(codigo)
        incompleta = bool(c.get("incompleta")) or any(
            "coeficiente inválido" in a and "descartado" in a for a in alertas)
        return {"codigo": codigo, "descricao": c["descricao"], "unidade": c["unidade"], "itens": itens,
                "total": c["total"], "oficial": oficial[0] if oficial else None, "alertas": alertas,
                "memorial": c["memorial"], "edicao": ind["_edicao"], "variante": v,
                **({"incompleta": True} if incompleta else {})}
    return None


def _indice(fonte, mes):
    """Índice de preços (sei_tabelas.indice) lido uma vez por arquivo: reprecificar o consulta a cada auxiliar."""
    arq = sei_tabelas.INDICE / f"{fonte}_{mes}.json"
    try:
        chave = (str(arq), arq.stat().st_mtime_ns)
    except OSError:
        return None
    if _PRECOS.get(fonte, (None,))[0] != chave:
        _PRECOS[fonte] = (chave, sei_tabelas.indice(fonte, mes))
    return _PRECOS[fonte][1]


_PRECOS = {}                                         # fonte → (arquivo e data, índice): um mês por fonte


def reprecificar(codigo, meses, regime, base, hoje=None, _pilha=()):
    """Composição da edição SEINFRA vigente na data-base, com os preços da data-base da planilha, no formato de
    `abrir`. meses = {"SINAPI": "AAAA-MM", "GOINFRA": "AAAA-MM"} declarados na planilha: item S pelo índice SINAPI,
    G pela GOINFRA civil (código com zero à esquerda), P pelo insumo cotado da edição, C reprecificado do mesmo
    jeito. Item sem preço → total None com alerta (nada inventado). None se a composição não existir ou se a
    edição ainda não foi indexada (só lê o índice: a conferência não abre as planilhas pesadas)."""
    from sei_orcamento import r2
    mes = max((m for m in meses.values() if m), default=None)
    if mes is None:
        return None
    ind = indexado(mes)
    c = ind and abrir(codigo, mes, regime, base, hoje, ind)
    if not c:
        return None
    sinapi = (_indice("SINAPI", meses.get("SINAPI")) or {}).get(regime) or {}
    goinfra = (_indice("GOINFRA_CIVIS", meses.get("GOINFRA")) or {}).get(regime) or {}
    alertas, itens = [a for a in c["alertas"] if "sem preço na tabela" not in a], []
    for it in c["itens"]:
        o, cod, p = it["origem"], it["codigo"], None
        if o == "S":
            p = next((v[0] for t in ("composicao", "insumo") for v in [(sinapi.get(t) or {}).get(cod)]
                      if v and v[0] > 0), None)
            onde = f"no SINAPI de {meses.get('SINAPI')}"
        elif o == "G":
            # serviço civil tem 6 dígitos com zero à esquerda; insumo e mão de obra vêm sem ("2824", "H683")
            p = next((v[0] for t in ("servico", "material", "mao_de_obra", "equipamento") for c in (cod.zfill(6), cod)
                      for v in [(goinfra.get(t) or {}).get(c)] if v and v[0] > 0), None)   # 0 = título de grupo
            onde = f"na GOINFRA civil de {meses.get('GOINFRA')}"
        elif o == "P":
            p, onde = it["preco"], "na tabela de insumos cotados da edição"
        elif o == "C" and cod not in _pilha:
            sub = reprecificar(cod, meses, regime, base, hoje, _pilha + (codigo,))
            p, onde = sub and sub["total"], "(composição auxiliar)"
            alertas += [f"{cod}: {a}" for a in (sub or {}).get("alertas", [])]
        else:
            onde = "(origem não reconhecida ou referência circular)"
        if p is None:
            alertas.append(f"item {o} {cod} sem preço {onde}")
        itens.append({**it, "preco": p, "parcial": r2(it["coeficiente"] * p) if p is not None else None})
    total = None if (c.get("incompleta") or any(i["parcial"] is None for i in itens)) else r2(
        sum(i["parcial"] for i in itens))
    return {**c, "itens": itens, "total": total, "alertas": alertas, "meses": meses}


if __name__ == "__main__":
    if len(sys.argv) < 2 or (sys.argv[1] == "--ler" and len(sys.argv) != 7) or (sys.argv[1] != "--ler" and len(sys.argv) < 4):
        sys.exit("Uso: sei_seinfra.py CÓDIGO AAAA-MM REGIME [BASE]")
    if sys.argv[1] == "--ler":
        _, _, x, var, a, m, saida = sys.argv
        # 2026-12-05.9 (dono): publica inteiro o resultado do subprocesso.
        gravar_atomico(Path(saida), json.dumps(_ler(x, var, int(a), int(m)), ensure_ascii=False))
    else:
        cod, mes_, reg, bs = (sys.argv[1:5] + [None])[:4]
        r = abrir(cod, mes_, reg, bs) or preco(cod, mes_, reg, bs)
        print(json.dumps(r, ensure_ascii=False, indent=1))
