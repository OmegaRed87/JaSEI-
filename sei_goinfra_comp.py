"""Composições abertas da GOINFRA (obras civis e infraestrutura): indexa o relatório "Composição do Serviço"
(.xls da unidade, convertido) e abre uma composição no mesmo formato de `sei_composicoes.abrir`.

Índice: sei_tabelas.ANALITICO/GOINFRA_<RAMO>_<AAAA-MM>.json = {regime: {código: bloco}, "_meta": {regime: {...}}}.
Bloco: d, u, bdi (fração), cd (custo direto), pr (preço unitário total), prod (infra), l (linha no relatório),
al (alertas), itens [{s seção, c código, d nome, u unidade, q consumo, p preço, v custo, a/e extras}].
Uso: python sei_goinfra_comp.py civil 2026-04 020100 [onerado|desonerado]
"""
from contextlib import closing
import fcntl
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import sei_tabelas
from sei_orcamento import r2

LOCK = Path("/tmp/claude-1000/sei-pesado.lock")      # trava comum do Pi: um arquivo pesado por vez
PASTAS = {"civil": ("3-GOINFRA_CIVIL", "GO_CIV"), "infra": ("4-GOINFRA_INFRA", "GO_INF")}
ARQ_COMPOSICOES = re.compile(r"(_CP|_COM)\.xls$|^COMPOSI[ÇC][ÕO]ES.*\.xls$", re.I)
SECAO = re.compile(r"^\(([ABCFGH])\)\s*(?!Total)\S", re.I)
TOTAL = re.compile(r"^\(([A-H])\)\s*Total", re.I)


def _arq(ramo, mes):
    return Path(sei_tabelas.ANALITICO) / f"GOINFRA_{ramo.upper()}_{mes}.json"


def _carregar(ramo, mes):
    try:
        return json.loads(_arq(ramo, mes).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _num(v, onde, alertas):
    """Número da célula; texto ou erro do Excel (#REF!, #DIV/0!) vira alerta com o local, nunca valor."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if v is not None:
        alertas.append(f"{onde}: valor inválido '{v}'")
    return None


def _codigo(v, ramo, secao, meta):
    """Código como veio; o .xls convertido perde o zero à esquerda do insumo civil (0004 vira 4): restaura e conta."""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    if isinstance(v, int):
        if ramo == "civil" and secao in "BC" and v < 1000:
            meta["zeros_restaurados"] = meta.get("zeros_restaurados", 0) + 1
            return str(v).zfill(4)
        return str(v)
    return str(v).strip() if v is not None else ""


def _item(sec, row, cab, ramo, onde, meta, alertas):
    """Uma linha de insumo/serviço auxiliar → dict compacto, ou None (seção que não vira item)."""
    cols = [c for c, _ in cab]
    nome_c = next(c for c, t in cab if SECAO.match(t))
    cod_c = next((c for c, t in cab if t.lower().startswith("código")), None)
    resto = [row[c] if c < len(row) else None for c in cols if c not in (nome_c, cod_c)]
    nome, cod = row[nome_c], row[cod_c] if cod_c is not None else None
    it = {"s": sec, "c": _codigo(cod, ramo, sec, meta), "d": str(nome).strip()}
    n = lambda i: _num(resto[i] if i < len(resto) else None, onde, alertas)       # noqa: E731
    if sec == "A":                                       # Ut.Pr, Ut.Impr, Vl.Hr.Prod, Vl.Hr.Imp, consumo, custo
        it.update(u="h", a=[n(0), n(1), n(2), n(3)], q=n(4), v=n(5))
    elif sec == "B":                                     # eq. salarial, sal/hora, encargos %, consumo, custo
        it.update(u="h", p=n(1), e=[n(0), n(2)], q=n(3), v=n(4))
    elif sec in "CFG" and not (ramo == "infra" and sec == "C"):   # unidade, valor unitário, consumo, total
        it.update(u=str(resto[0] or "").strip(), p=n(1), q=n(2), v=n(3))
    else:                                                # (C) incidência e (H) transporte: leiaute não validado
        alertas.append(f"{onde}: seção ({sec}) não interpretada: {[v for v in row if v is not None]}")
        if sec != "H":
            return None
        it.update(u="", q=None, v=next((v for v in reversed(row) if isinstance(v, (int, float))), None))
    if it.get("p") is not None and it["p"] <= 0 or (it["q"] is not None and it["q"] < 0):
        alertas.append(f"{onde}: preço ou consumo não positivo no item {it['c']}")
    return it


def _ultimo_num(row):
    return next((float(v) for v in reversed(row) if isinstance(v, (int, float)) and not isinstance(v, bool)), None)


def _mmaaaa(m):
    return "/".join(m.split("-")[::-1])


def indexar(xlsx_convertido, ramo, mes, regime):
    """Lê o relatório de composições convertido (aba "Relatório") e grava/atualiza o índice do ramo e mês para o
    regime. Devolve o caminho do índice. ramo: 'civil' | 'infra'; regime: 'onerado' | 'desonerado'.
    ValueError (nada é gravado) se nenhum serviço for lido ou se a data-base do relatório não for o mês pedido."""
    import openpyxl
    with closing(openpyxl.load_workbook(xlsx_convertido, read_only=True, data_only=True)) as wb:
        ws = wb["Relatório"] if "Relatório" in wb.sheetnames else wb.worksheets[0]
        blocos, cur, sec, cab, base, meses = {}, None, None, None, "", set()
        meta = {"origem": Path(xlsx_convertido).name, "duplicados": []}

        def fechar():
            if cur:
                if cur["c"] in blocos:
                    meta["duplicados"].append(cur["c"])
                blocos[cur.pop("c")] = cur

        for i, row in enumerate(ws.iter_rows(values_only=True), 1):
            cel = [(j, str(v).strip()) for j, v in enumerate(row) if v is not None and str(v).strip()]
            if not cel:
                continue
            t0 = cel[0][1]
            if t0.startswith("Tabela de preços"):
                base = next((t for _, t in cel if t.startswith("Data base")), base)
            elif t0.startswith("Serviço:"):
                fechar()
                m = re.match(r"Serviço:\s*(\S+)\s*-?\s*(.*)", t0)
                cur = None
                if not m:
                    continue
                cod = m.group(1).zfill(6) if ramo == "civil" else m.group(1)
                un = next((t.split(":", 1)[1].strip() for _, t in cel if t.startswith("Unidade:")), "")
                cur = {"c": cod, "d": m.group(2).strip(), "u": un, "l": i, "al": [], "itens": []}
                sec = cab = None
                dm = re.search(r"(\d\d)/(\d{4})\s*$", base)
                meses.add(f"{dm.group(2)}-{dm.group(1)}" if dm else "?")
            elif cur is None:
                continue
            elif any(SECAO.match(t) for _, t in cel):
                sec, cab = next(SECAO.match(t).group(1).upper() for _, t in cel if SECAO.match(t)), cel
            elif TOTAL.match(t0):
                sec = None
            elif t0.lower().startswith("custo direto total"):
                cur["cd"] = _num(_ultimo_num(row), f"linha {i}", cur["al"])
            elif t0.upper().startswith("BDI"):
                m = re.search(r"([\d.,]+)\s*%", t0)
                cur["bdi"] = float(m.group(1).replace(".", "").replace(",", ".")) / 100 if m else None
            elif t0.lower().startswith("preço unitário total"):
                cur["pr"] = _num(_ultimo_num(row), f"linha {i}", cur["al"])
            elif t0.startswith("(D)"):
                cur["prod"] = _ultimo_num(row)
            elif sec and cab and not t0.lower().startswith("código") and not t0.startswith("("):
                it = _item(sec, row, cab, ramo, f"linha {i}", meta, cur["al"])
                if it:
                    cur["itens"].append(it)
        fechar()
    if not blocos:
        raise ValueError("o relatório não está no formato conhecido (nenhum serviço lido)")
    if meses != {mes}:
        raise ValueError(f"o arquivo traz a data-base {', '.join(sorted(_mmaaaa(m) for m in meses))}, não {mes}")
    meta["data_base"] = base.replace("Data base:", "").strip()
    meta["servicos"] = len(blocos)
    arq = _arq(ramo, mes)
    dados = _carregar(ramo, mes)
    dados[regime] = blocos
    dados.setdefault("_meta", {})[regime] = meta
    arq.parent.mkdir(parents=True, exist_ok=True)
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    tmp.replace(arq)
    return arq


def _localizar(ramo, mes, regime):
    """(.xls de composições na pasta da unidade, motivo se não achou)."""
    pasta, pref = PASTAS[ramo]
    ed = Path(sei_tabelas.PASTA_UNIDADE) / pasta / f"{pref}_{mes.replace('-', '_')}"
    if not ed.is_dir():
        return None, f"a edição {mes} não está na pasta da unidade ({ed.name})"
    cands = []
    for f in ed.rglob("*"):
        partes = [p.upper() for p in f.relative_to(ed).parts[:-1]]
        eh_des = any("DESONERADA" in p or p.endswith("_DES") for p in partes)
        eh_one = any(("ONERADA" in p and "DESONERADA" not in p) or p.endswith("_ONE") for p in partes)
        certo = eh_des if regime == "desonerado" else eh_one
        if f.suffix.lower() == ".xls" and ARQ_COMPOSICOES.search(f.name) and certo:
            cands.append((any(p in ("ORIGINAIS",) for p in partes), f))
    if cands:
        return sorted(cands, key=lambda c: (c[0], str(c[1])))[0][1], ""
    tem_pdf = any("COMPOSI" in f.name.upper() or f.name.upper().endswith(("_COM.PDF", "_CP.PDF"))
                  for f in ed.rglob("*.pdf"))
    return None, ("a edição só tem as composições em PDF (sem .xls)" if tem_pdf
                  else "não achei arquivo de composições (.xls) desta edição e regime")


def garantir(ramo, mes, regime="onerado"):
    """(índice {código: bloco}, "") do ramo/mês/regime; indexa a partir do .xls da unidade se faltar (converte sob a
    trava do Pi, 2 a 5 min). Sem índice: (None, motivo em português): edição ou .xls ausente (só PDF), conversão
    que falhou, formato desconhecido ou data-base do arquivo diferente do mês. Nesses casos nada é gravado."""
    idx = _carregar(ramo, mes).get(regime)
    if idx is not None:
        return idx, ""
    xls, motivo = _localizar(ramo, mes, regime)
    if not xls:
        return None, motivo
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as trava, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(trava, fcntl.LOCK_EX)                # a pasta da unidade é só leitura: converte uma cópia
        idx = _carregar(ramo, mes).get(regime)
        if idx is not None:
            return idx, ""
        cp = Path(tmp) / "composicoes.xls"
        shutil.copy2(xls, cp)
        xlsx = sei_tabelas.converter_xlsx(cp)
        if not xlsx:
            return None, f"a conversão de {xls.name} falhou"
        try:
            indexar(xlsx, ramo, mes, regime)
        except ValueError as e:
            return None, f"{xls.name}: {e}"
    return _carregar(ramo, mes).get(regime), ""


def abrir(ramo, mes, codigo, regime="onerado"):
    """Composição aberta no formato de sei_composicoes.abrir ({"codigo","descricao","unidade","itens":[{"tipo",
    "codigo","descricao","unidade","coeficiente","preco","parcial"}],"total","oficial","alertas"}) mais "secao" em
    cada item, "bdi", "preco" (com BDI), "origem" e, na infra, "producao". total e oficial são o custo direto (sem
    BDI). Na infra, equipamento e mão de obra entram por unidade do serviço (consumo e custo ÷ produção da equipe).
    None se o índice ou o serviço não existir (não indexa: use garantir)."""
    dados = _carregar(ramo, mes)
    b = (dados.get(regime) or {}).get(str(codigo).strip().zfill(6) if ramo == "civil" else str(codigo).strip())
    if not b:
        return None
    prod, soma, itens, alertas = b.get("prod"), 0.0, [], list(b.get("al", []))
    sem_producao = ramo == "infra" and (prod is None or prod <= 0) and any(it["s"] in "AB" for it in b["itens"])
    if sem_producao:
        alertas.append("produção da equipe ausente: equipamento e mão de obra não puderam ser divididos")
    for it in b["itens"]:
        h = it["s"] in "AB"
        div = prod if ramo == "infra" and h else 1
        if sem_producao and h:
            div = None
        a = it.get("a")
        preco = it.get("p") if a is None else None if None in a[:4] else a[0] * a[2] + a[1] * a[3]
        parcial = None if it.get("v") is None or not div else it["v"] / div
        if parcial is not None:
            soma += parcial
        itens.append({"tipo": "C" if it["s"] == "G" else "I", "secao": it["s"], "codigo": it["c"], "descricao": it["d"],
                      "unidade": it["u"], "coeficiente": it["q"] / div if it["q"] is not None and div else None,
                      "preco": preco, "parcial": None if parcial is None else r2(parcial)})
    total, oficial = (None if sem_producao else r2(soma)), b.get("cd")
    if itens and (b.get("pr") is None or b.get("bdi") is None):
        alertas.append("o relatório não traz o BDI nem o preço total deste serviço")
    if oficial is None:
        alertas.append("a composição está vazia no relatório (como a administração local, em demonstrativo "
                       "à parte)" if not itens else "o relatório não traz o custo direto")
    elif total is not None and abs(total - oficial) > 0.02 + 0.005 * len(itens):
        alertas.append(f"a soma dos itens ({total:.2f}) difere do custo direto do relatório ({oficial:.2f})")
    r = {"codigo": str(codigo).strip().zfill(6) if ramo == "civil" else str(codigo).strip(), "descricao": b["d"],
         "unidade": b["u"], "itens": itens, "total": total, "oficial": oficial, "alertas": alertas, "bdi": b.get("bdi"),
         "preco": b.get("pr"),
         "origem": f"{(dados.get('_meta') or {}).get(regime, {}).get('origem', '?')}, aba Relatório, linha {b['l']}"}
    if ramo == "infra":
        r["producao"] = prod
    return r


def texto(c):
    """Composição devolvida por `abrir`, em texto simples (civil e infra)."""
    def br(v, n=2):
        return "-" if v is None else f"{v:,.{n}f}".replace(",", "X").replace(".", ",").replace("X", ".")

    L = [f"{c['codigo']} - {c['descricao']} ({c['unidade']})"]
    if c.get("producao") is not None:
        L.append(f"produção da equipe: {br(c['producao'], 4)}")
    for it in c["itens"]:
        L.append(f"  ({it['secao']}) {it['codigo']} {it['descricao']} [{it['unidade']}]: coeficiente "
                 f"{br(it['coeficiente'], 4)} × {br(it['preco'])} = {br(it['parcial'])}")
    L.append(f"custo direto: {br(c['total'])} (relatório: {br(c['oficial'])}); BDI: "
             f"{'-' if c['bdi'] is None else br(c['bdi'] * 100) + '%'}; preço unitário total: {br(c['preco'])}")
    L += [f"ALERTA: {a}" for a in c["alertas"]] + [f"Origem: {c['origem']}"]
    return "\n".join(L)


def main(args):
    """python sei_goinfra_comp.py <civil|infra> AAAA-MM código [regime]: imprime a composição."""
    if len(args) < 3:
        print(main.__doc__)
        return 1
    ramo, mes, cod = args[:3]
    regime = args[3] if len(args) > 3 else "onerado"
    idx, motivo = garantir(ramo, mes, regime)
    if idx is None:
        return print("Sem índice:", motivo)
    c = abrir(ramo, mes, cod, regime)
    print(texto(c) if c else "Serviço não encontrado.")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
