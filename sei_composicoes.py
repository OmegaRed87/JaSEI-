"""Composições abertas (coeficientes) do SINAPI e do SICRO e o SICRO desonerado recalculado.

Índices em sei_tabelas.ANALITICO: SINAPI_<mes>.json e SICRO_<mes>.json. Os preços vêm do índice de preços do mesmo
mês (sei_tabelas.indice). O DNIT não publica o custo desonerado das composições: aqui ele é recalculado com o
método do próprio relatório analítico (equipamentos e mão de obra desonerados, materiais iguais)."""
from contextlib import closing
import fcntl
import json
import re
import sys
from zipfile import BadZipFile
from contextlib import contextmanager
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import sei_tabelas as T
from sei_orcamento import r2

TRAVA = "/tmp/claude-1000/sei-pesado.lock"          # planilhas grandes: um arquivo pesado por vez no Pi
SECOES = {"A": "Equipamentos (custo por hora)", "B": "Mão de obra (custo por hora)", "C": "Material",
          "D": "Atividades auxiliares", "E": "Tempo fixo", "F": "Momento de transporte (não entra no custo)"}


def _r4(x):
    """ROUND(x; 4) do Excel (meio para cima), como o relatório do DNIT."""
    return float(Decimal(str(round(x, 9))).quantize(Decimal("0.0001"), ROUND_HALF_UP))


def _cod(v):
    """Código como texto; número do Excel vira inteiro com 7 dígitos (a cópia da unidade perde o zero à
    esquerda)."""
    if v is None:
        return ""
    s = str(int(v)) if isinstance(v, (int, float)) else str(v).strip()
    return s.zfill(7) if s.isdigit() else s


def _num(v):
    return float(v) if isinstance(v, (int, float)) else None


def _gravar(fonte, mes, dados):
    T.ANALITICO.mkdir(parents=True, exist_ok=True)
    arq = T.ANALITICO / f"{fonte}_{mes}.json"
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    tmp.replace(arq)
    return arq


_CACHE = {}                                          # arquivo → (mtime, dados): cada índice é lido uma vez
SEM_INDICE = "índice de composições do mês ainda não montado (a atualização da noite monta)"


def _json(arq):
    """JSON lido uma vez e guardado em memória; relê se o arquivo mudou. None se faltar ou estiver ilegível."""
    try:
        mt = arq.stat().st_mtime_ns
    except OSError:
        return None
    if _CACHE.get(arq, (None,))[0] == mt:
        return _CACHE[arq][1]
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if len(_CACHE) >= 6:                             # poucos meses abertos ao mesmo tempo: limita a memória
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[arq] = (mt, dados)
    return dados


def _ler(fonte, mes):
    return _json(T.ANALITICO / f"{fonte}_{mes}.json")


def _precos(fonte, mes):
    return _json(T.INDICE / f"{fonte}_{mes}.json")


# ---------------------------------------------------------------- índices
def _competencia_sinapi(aba):
    for linha in aba.iter_rows(max_row=10, max_col=4, values_only=True):
        for rotulo, valor in zip(linha, linha[1:]):
            if T._sem_acento(str(rotulo or "")).strip().rstrip(":") == "mes de referencia":
                mes = re.fullmatch(r"(0[1-9]|1[0-2])/(\d{4})", str(valor).strip())
                if mes:
                    return f"{mes[2]}-{mes[1]}"
    return None


def competencia_origem_sinapi(arquivo):
    import openpyxl
    try:
        with closing(openpyxl.load_workbook(arquivo, read_only=True, data_only=True)) as wb:
            return _competencia_sinapi(wb["Analítico"])
    except (OSError, ValueError, KeyError, BadZipFile):
        return None


def indexar_sinapi(xlsx, mes):
    """Aba Analítico da SINAPI_Referência → ANALITICO/SINAPI_<mes>.json:
    {código: {"d", "u", "itens": [[C|I, código, coeficiente]]}, "_itens": {código: [descrição, unidade]}}."""
    import openpyxl
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=True)) as wb:
        dados, nomes = {"_origem": str(xlsx)}, {}
        aba = wb["Analítico"]
        competencia = _competencia_sinapi(aba)
        if competencia:
            dados["_mes"] = competencia
        for row in aba.iter_rows(min_row=11, values_only=True):
            if len(row) < 7 or row[1] in (None, ""):
                continue
            comp = str(int(row[1])) if isinstance(row[1], (int, float)) else str(row[1]).strip()
            if not row[2]:                                       # Tipo Item vazio: cabeçalho da composição
                dados[comp] = {"d": str(row[4] or "")[:160], "u": str(row[5] or ""), "itens": []}
                continue
            item = str(int(row[3])) if isinstance(row[3], (int, float)) else str(row[3] or "").strip()
            dados.setdefault(comp, {"d": "", "u": "", "itens": []})["itens"].append(
                ["C" if str(row[2]).upper().startswith("COMP") else "I", item, _num(row[6])])
            nomes[item] = [str(row[4] or "")[:160], str(row[5] or "")]
    dados["_itens"] = nomes
    return _gravar("SINAPI", mes, dados)


def _equipamentos(pasta):
    """Custos horários (produtivo, improdutivo) dos sintéticos de equipamentos, por regime."""
    import openpyxl
    eq = {}
    for arq in sorted(Path(pasta).rglob("*Sintético de Equipamentos*.xlsx")):
        if "TESTE" in str(arq.relative_to(pasta)).upper():
            continue
        regime = "desonerado" if "desonera" in T._sem_acento(arq.name) else "onerado"
        if regime in eq:
            continue
        cp, ci, alvo = 9, 10, {}                             # J e K no leiaute atual; o cabeçalho manda
        with closing(openpyxl.load_workbook(arq, read_only=True, data_only=True)) as wb:
            for row in wb.worksheets[0].iter_rows(values_only=True):
                txt = [T._sem_acento(str(v or "")) for v in row]
                if any("custo improdutivo" in t for t in txt):
                    cp = next(j for j, t in enumerate(txt) if "custo produtivo" in t)
                    ci = next(j for j, t in enumerate(txt) if "custo improdutivo" in t)
                    continue
                if len(row) > ci and row[0] and _num(row[cp]) is not None and _num(row[ci]) is not None:
                    alvo[str(row[0]).strip()] = [float(row[cp]), float(row[ci])]
        eq[regime] = alvo
    return eq


def indexar_sicro(xlsx, mes):
    """Relatório Analítico de Composições de Custos do SICRO → ANALITICO/SICRO_<mes>.json:
    {código: {"d", "u", "p" produção, "fic", "total" (onerado do DNIT), "A": [[equip, qtd, operativa, improdutiva]],
    "B"/"D": [[código, qtd]], "C": [[código, qtd, preço do DNIT ou None]], "E": [[item, composição, qtd]],
    "F": [[item, qtd, LN, RP, P]], "pct": {seção: [descrição, %]}},
    "_equipamentos": {regime: {código: [produtivo, improdutivo]}}} (sintéticos da mesma pasta ou subpastas)."""
    import openpyxl
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=True)) as wb:
        ws = wb.worksheets[0]
        dados, nomes, cur, n, sec = {"_origem": str(xlsx)}, {}, None, 0, None
        for row in ws.iter_rows(values_only=True):
            row = tuple(row) + (None,) * (9 - len(row))
            a = row[0]
            if isinstance(a, str) and a.startswith("SISTEMA DE CUSTOS"):
                cur, n, sec = {"fic": next((_num(row[j + 1]) for j, v in enumerate(row[:-1]) if v == "FIC"), None)}, 0, None
            if cur is None:
                continue
            n += 1
            if isinstance(a, str) and a.startswith("Custo Unitário de Referência"):
                j = next((j for j, v in enumerate(row) if isinstance(v, str) and v.startswith("Produção da equipe")),
                         None)
                if j is not None:
                    cur["p"], cur["u"] = _num(row[j + 1]), str(row[j + 2] or "")
            elif n == 3:
                cur.update(d=str(row[1] or "")[:160], **{s: [] for s in "ABCDEF"})
                dados[_cod(a)] = cur
            elif isinstance(a, str) and re.match(r"[A-F] - ", a):
                sec = a[0]
            elif isinstance(a, str) and a.startswith("Obs"):
                sec = None
            elif a not in (None, "") and sec and n > 3:
                c = _cod(a)
                nomes.setdefault(c, str(row[1] or "")[:160])
                if sec == "A":
                    cur["A"].append([c, _num(row[2]), _num(row[3]), _num(row[4])])
                elif sec == "E":
                    cur["E"].append([c, _cod(row[2]), _num(row[3])])
                elif sec == "F":
                    cur["F"].append([c, _num(row[2]), _cod(row[4]), _cod(row[5]), _cod(row[6])])
                elif sec == "C":
                    cur["C"].append([c, _num(row[2]), _num(row[5])])   # preço do DNIT: "-" = sem preço (soma zero)
                else:
                    cur[sec].append([c, _num(row[2])])
            elif sec in ("A", "B", "C", "D") and isinstance(row[6], str) and re.search(r"\(([\d.,]+)\s*%\)", row[6]):
                # adicional sobre a seção, ex.: "Instalações hidráulicas… (10.00%)" no posto de combustível
                pct = float(re.search(r"\(([\d.,]+)\s*%\)", row[6])[1].replace(",", "."))
                cur.setdefault("pct", {})[sec] = [row[6][:160], pct]
            if "Custo unitário direto total" in row:
                cur["total"] = next((x for x in reversed(row) if isinstance(x, (int, float))), None)
    dados["_itens"] = nomes
    dados["_equipamentos"] = _equipamentos(Path(xlsx).parent)
    return _gravar("SICRO", mes, dados)


@contextmanager
def _trava():
    Path(TRAVA).parent.mkdir(parents=True, exist_ok=True)
    with open(TRAVA, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _origens(fonte, mes):
    """Planilhas candidatas: primeiro o download do robô, depois a pasta da unidade (só leitura)."""
    am = mes.replace("-", "_")
    if fonte == "SINAPI":
        pastas = [T.DL / "sinapi" / mes, T.PASTA_UNIDADE / "6-SINAPI" / f"SINAPI_{am}"]
        ok = lambda a: T._sem_acento(a.name).startswith("sinapi_refer")  # noqa: E731
        return [a for p in pastas if p.is_dir() for a in sorted(p.rglob("*.xlsx")) if ok(a)]
    ok = lambda a: "analitico de composicoes de custos" in T._sem_acento(a.name) and \
        "desonera" not in T._sem_acento(a.name)  # noqa: E731
    dl = T.DL / "sicro" / "obras" / mes
    un = T.PASTA_UNIDADE / "2-DNIT" / "DNIT_OBRA" / f"DNIT_OBRA_{am}"
    return [a for a in (sorted(dl.rglob("*.xlsx")) if dl.is_dir() else []) if ok(a)] + \
        [a for a in (sorted(un.glob("*.xlsx")) if un.is_dir() else []) if ok(a)]   # só a raiz: há cópias em TESTE


def garantir(fonte, mes):
    """Monta o índice analítico de SINAPI ou SICRO do mês se faltar (download do robô ou pasta da unidade), sob a
    trava comum. Só para a atualização da noite e a linha de comando: no SICRO leva ~45 s e ~240 MB.
    Devolve (índice ou None, alertas)."""
    fonte = fonte.upper()
    if _ler(fonte, mes):
        return _ler(fonte, mes), []
    alertas = []
    for arq in _origens(fonte, mes):
        try:
            with _trava():
                pronto = _ler(fonte, mes)
                if pronto:
                    return pronto, alertas
                (indexar_sinapi if fonte == "SINAPI" else indexar_sicro)(arq, mes)
            return _ler(fonte, mes), alertas
        except Exception as e:                              # arquivo corrompido ou leiaute estranho: tenta o próximo
            alertas.append(f"não consegui ler a planilha {arq.name}: {e!r}"[:300])
    return None, alertas or [f"planilha analítica do {fonte} de {mes} não encontrada no download do robô nem na "
                             "pasta da unidade"]


# ---------------------------------------------------------------- SICRO: recálculo pelo método do DNIT
CICLO = (None, False, "referência circular no analítico")


def _sicro_conta(ana, precos, regime, cod, memo):
    """_conta com a composição marcada em memo enquanto é calculada: quem voltar a ela acusa o ciclo."""
    marcou = cod not in memo
    if marcou:
        memo[cod] = CICLO
    try:
        return _conta(ana, precos, regime, cod, memo)
    finally:
        if marcou and memo.get(cod) is CICLO:
            del memo[cod]


def _conta(ana, precos, regime, cod, memo):
    """Custo unitário de uma composição do SICRO no regime, como o analítico do DNIT. Devolve (total ou None,
    itens, detalhes, alertas). Atividades auxiliares e tempo fixo são recalculados do mesmo modo (memo)."""
    comp = ana.get(cod)
    if not isinstance(comp, dict) or "A" not in comp or not comp.get("p"):
        return None, [], {}, [f"composição {cod} não está no analítico do SICRO"]
    eqp = (ana.get("_equipamentos") or {}).get(regime) or {}
    tab = precos.get(regime) or {}
    nomes = ana.get("_itens") or {}
    itens, alertas, falta = [], [], False

    def preco(tipo, c):
        v = (tab.get(tipo) or {}).get(c)
        return v[0] if v else None

    def sub(c):
        """(custo da composição auxiliar, motivo se não houver custo)."""
        if c not in memo:
            t, _, _, al = _sicro_conta(ana, precos, regime, c, memo)
            motivo = None if t is not None else "não está no analítico do SICRO" if not isinstance(
                ana.get(c), dict) else "referência circular no analítico" if any("circular" in a for a in al) \
                else f"algum item sem preço {regime}"
            memo[c] = (t, any("soma zero" in a for a in al), motivo)
        if memo[c][1]:
            alertas.append(f"{c} inclui material sem preço no SICRO (o DNIT soma zero): orçar à parte")
        return memo[c][0], memo[c][2]

    soma, improd, tf = dict.fromkeys("ABCD", 0.0), 0.0, 0.0

    def adicional(sec):                                      # "(10.00%)" sobre a seção, como no analítico
        if sec in (comp.get("pct") or {}):
            desc, pct = comp["pct"][sec]
            parcial = _r4(soma[sec] * pct / 100)
            itens.append({"tipo": sec, "codigo": "%", "descricao": desc, "unidade": "%", "coeficiente": pct / 100,
                          "preco": _r4(soma[sec]), "parcial": parcial})
            soma[sec] += parcial

    for c, q, op, im in comp["A"]:
        p = eqp.get(c)
        custo = _r4(q * (op * p[0] + im * p[1])) if p and None not in (q, op, im) else None
        itens.append({"tipo": "A", "codigo": c, "descricao": nomes.get(c, ""), "unidade": "h", "coeficiente": q,
                      "preco": _r4(op * p[0] + im * p[1]) if custo is not None else None, "parcial": custo})
        if custo is None:
            falta = True
            alertas.append(f"equipamento {c} sem custo horário {regime}")
            continue
        soma["A"] += custo
        improd += q * p[1]
    adicional("A")
    for sec, tipo in (("B", "mao_de_obra"), ("C", "material"), ("D", None)):
        for c, q, *dnit in comp[sec]:
            p, motivo = (preco(tipo, c), None) if tipo else sub(c)
            if p is None and sec == "C" and not (dnit and dnit[0]):
                p = 0.0                              # sem preço no SICRO ("-"): o DNIT soma zero; alerta abaixo
            parcial = _r4(q * p) if p is not None and q is not None else None
            info = (tab.get(tipo) or {}).get(c) if tipo else None
            itens.append({"tipo": sec, "codigo": c, "descricao": nomes.get(c, info[1] if info else ""),
                          "unidade": info[2] if info else "", "coeficiente": q, "preco": p, "parcial": parcial})
            if parcial is None:
                falta = True
                alertas.append(f"atividade auxiliar {c}: {motivo}" if sec == "D" else
                               f"{tipo.replace('_', ' ')} {c} sem preço {regime} no SICRO")
                continue
            if sec == "C" and p <= 0:
                alertas.append(f"material {c} sem preço no SICRO (o DNIT soma zero; ex.: ligante asfáltico): "
                               "orçar à parte")
            soma[sec] += parcial
        adicional(sec)
    for item, c, q in comp["E"]:
        p, motivo = sub(c)
        parcial = _r4(q * p) if p is not None and q is not None else None
        nome = ana[c]["d"] if isinstance(ana.get(c), dict) else ""
        itens.append({"tipo": "E", "codigo": c, "descricao": f"{nome} (para {item})", "unidade": "t",
                      "coeficiente": q, "preco": p, "parcial": parcial})
        if parcial is None:
            falta = True
            alertas.append(f"tempo fixo {c}: {motivo or 'sem custo'}")
        else:
            tf += parcial
    for item, q, ln, rp, pv in comp["F"]:
        itens.append({"tipo": "F", "codigo": item, "descricao": f"{nomes.get(item, '')} (LN {ln}, RP {rp}, P {pv})",
                      "unidade": "tkm", "coeficiente": q, "preco": None, "parcial": None})
    execucao = _r4(_r4(soma["A"] + soma["B"]) / comp["p"])
    custo_fic = _r4((comp.get("fic") or 0) * (improd + soma["B"]) / comp["p"])
    det = {"producao": comp["p"], "fic": comp.get("fic"), "execucao_unitaria": execucao, "custo_fic": custo_fic}
    if falta:
        return None, itens, det, alertas
    return r2(_r4(execucao + custo_fic + _r4(soma["C"]) + _r4(soma["D"])) + _r4(tf)), itens, det, alertas


CALCULADO = "custo desonerado calculado pelo robô (o DNIT não publica a composição desonerada)"


def sicro_desonerado(mes, codigo):
    """Custo unitário desonerado de uma composição do SICRO, recalculado pelo robô (o DNIT não publica):
    (valor ou None, alertas). Só lê os índices; None se faltar o analítico, o sintético desonerado ou algum
    preço."""
    ana, precos = _ler("SICRO", mes), _precos("SICRO", mes)
    if not ana or not precos:
        return None, [SEM_INDICE if not ana else f"tabela de preços do SICRO de {mes} não encontrada"]
    total, _, _, alertas = _sicro_conta(ana, precos, "desonerado", _cod(codigo), {})
    return total, alertas + [CALCULADO]


def _sem_preco(fonte, mes, regime, c):
    return (f"{c} sem preço em GO ({regime}) no SINAPI de {mes}: a Caixa usa o preço de São Paulo nesses casos; "
            "conferir na planilha da Caixa")


def abrir(fonte, mes, codigo, regime, base=None):
    """Composição aberta com os preços do mês e regime. Só lê os índices.
    {"codigo", "descricao", "unidade", "itens": [{"tipo", "codigo", "descricao", "unidade", "coeficiente", "preco",
    "parcial"}], "total", "oficial", "alertas"}. fonte: SINAPI, SICRO, GOINFRA (ramo pelo código, sei_goinfra_comp)
    ou SEINFRA (sei_seinfra; base SINAPI se não pedida, dita nos alertas).
    None se a composição não existir no índice; sem índice, sem tabela de preços ou fonte desconhecida, total None
    e um alerta."""
    fonte = fonte.upper()
    if fonte == "GOINFRA":
        import sei_goinfra_comp
        cod = str(codigo).strip()
        ramos = ("civil", "infra") if len(cod) == 6 and cod.startswith("0") else ("infra", "civil")
        return next((r for r in (sei_goinfra_comp.abrir(ramo, mes, cod, regime) for ramo in ramos) if r), None)
    vazio = {"codigo": str(codigo).strip(), "descricao": "", "unidade": "", "itens": [], "total": None,
             "oficial": None}
    if fonte == "SEINFRA":
        import sei_seinfra
        ind = sei_seinfra.indexado(mes)
        if not ind:
            return {**vazio, "alertas": [f"tabela SEINFRA até {mes} ainda não indexada (a atualização da noite "
                                         "monta)"]}
        r = sei_seinfra.abrir(str(codigo).strip(), mes, regime, base or "SINAPI", ind=ind)
        return r and {**r, "alertas": r["alertas"] + [
            f"preços da base {base or 'SINAPI'} da tabela SEINFRA" + ("" if base else " (a preferência 1 da tabela; "
                                                                       "a outra base é a GOINFRA)")]}
    if fonte not in ("SINAPI", "SICRO"):
        return {**vazio, "alertas": [f"a biblioteca do robô não tem composições da tabela {fonte}"]}
    codigo = str(codigo).strip() if fonte == "SINAPI" else _cod(codigo)
    ana, precos = _ler(fonte, mes), _precos(fonte, mes)
    vazio["codigo"] = codigo
    if not ana:
        return {**vazio, "alertas": [SEM_INDICE]}
    comp = ana.get(codigo)
    if not isinstance(comp, dict) or codigo.startswith("_"):
        return None
    vazio.update(descricao=comp["d"], unidade=comp["u"])
    if not precos:
        return {**vazio, "alertas": [f"tabela de preços do {fonte} de {mes} não encontrada"]}
    tab = precos.get(regime) or {}
    if fonte == "SINAPI":
        itens, alertas, nomes = [], [], ana.get("_itens") or {}
        for tipo, c, coef in comp["itens"]:
            info = (tab.get("composicao" if tipo == "C" else "insumo") or {}).get(c)
            p = info[0] if info and info[0] > 0 else None        # preço 0 no índice = a Caixa não precificou em GO
            itens.append({"tipo": tipo, "codigo": c, "descricao": nomes.get(c, ["", ""])[0],
                          "unidade": nomes.get(c, ["", ""])[1], "coeficiente": coef, "preco": p,
                          "parcial": _r4(coef * p) if p is not None and coef is not None else None})
            if p is None or coef is None:
                alertas.append(_sem_preco(fonte, mes, regime, c) if p is None else f"{c} sem coeficiente")
        oficial = (tab.get("composicao") or {}).get(codigo)
        oficial = oficial[0] if oficial and oficial[0] > 0 else None
        if oficial is None:
            alertas.append(_sem_preco(fonte, mes, regime, codigo))
        total = None if any(i["parcial"] is None for i in itens) else r2(sum(i["parcial"] for i in itens))
        return {**vazio, "itens": itens, "total": total, "oficial": oficial, "alertas": alertas}
    total, itens, det, alertas = _sicro_conta(ana, precos, regime, codigo, {})
    oficial = (tab.get("composicao") or {}).get(codigo)
    if regime == "desonerado" and not oficial:
        alertas.append(CALCULADO)
    return {**vazio, "itens": itens, "total": total, "oficial": oficial[0] if oficial else None, "alertas": alertas,
            **det}


def comparar(itens_apresentados, fonte, mes, codigo):
    """Composição apresentada por terceiros [(código, coeficiente)] × a oficial: {"a_mais", "a_menos",
    "diferentes": [(código, apresentado, oficial)], "alertas"}, ou None se a composição não existir.
    Só lê o índice."""
    fonte = fonte.upper()
    ana = _ler(fonte, mes)
    if not ana:
        return {"a_mais": [], "a_menos": [], "diferentes": [], "alertas": [SEM_INDICE]}
    if fonte == "SINAPI":
        norm = lambda c: str(int(c)) if isinstance(c, (int, float)) else str(c).strip()  # noqa: E731
        comp = ana.get(norm(codigo))
        oficial = {c: q for _, c, q in comp["itens"]} if isinstance(comp, dict) else None
    else:
        norm = _cod
        comp = ana.get(_cod(codigo))
        # shortcut: só A–D (tempo fixo e transporte dependem da DMT do orçamento); incluir se a GERCON pedir
        oficial = {r[0]: r[1] for s in "ABCD" for r in comp[s]} if isinstance(comp, dict) else None
    if oficial is None:
        return None
    apres = {norm(c): q for c, q in itens_apresentados}
    igual = lambda x, y: x is not None and y is not None and abs(x - y) <= 1e-7 * max(1, abs(y))  # noqa: E731
    return {"a_mais": [(c, q) for c, q in apres.items() if c not in oficial],
            "a_menos": [(c, q) for c, q in oficial.items() if c not in apres],
            "diferentes": [(c, q, oficial[c]) for c, q in apres.items() if c in oficial and not igual(q, oficial[c])],
            "alertas": []}


def _br(v, casas=2):
    return "—" if v is None else f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def meses(fonte):
    """Meses ("AAAA-MM", em ordem) com índice de composições da fonte: SINAPI, SICRO, GOINFRA (os dois ramos) ou
    SEINFRA (edições indexadas)."""
    padrao = "GOINFRA_*_*.json" if fonte.upper() == "GOINFRA" else f"{fonte.upper()}_*.json"
    return sorted({m for a in T.ANALITICO.glob(padrao) for m in [a.stem.rsplit("_", 1)[-1]]
                   if re.fullmatch(r"\d{4}-\d\d", m)})


def texto(composicao):
    """Composição aberta (resultado de abrir) em texto simples; a da GOINFRA no formato próprio."""
    c = composicao
    if "origem" in c:                                          # só a GOINFRA traz a origem (arquivo e linha)
        import sei_goinfra_comp
        return sei_goinfra_comp.texto(c)
    sicro = "custo_fic" in c                                   # só o SICRO devolve o FIC
    cabecalho = [f"🧩 {c['codigo']} {c['descricao']} ({c['unidade']})", ""]
    if c.get("producao"):
        cabecalho.append(f"⚙️ Produção da equipe: {_br(c['producao'], 4)} {c['unidade']}/h")
        if sicro:
            cabecalho.append(f"🌧️ FIC (fator de influência de chuvas): {_br(c.get('fic'), 5)}")
        cabecalho.append("")

    def montar_itens(lista):
        out, sec = [], None
        for i in lista:
            if sicro and i["tipo"] != sec:
                sec = i["tipo"]
                if out:
                    out.append("")
                out.append(f"📂 {sec} - {SECOES.get(sec, sec)}")
                out.append("")
            out.append(f"• {'' if sicro else i['tipo'] + ' '}{i['codigo']} {str(i['descricao'])[:70]} {i['unidade']} "
                       f"{_br(i['coeficiente'], 6)} × {_br(i['preco'], 4)} = {_br(i['parcial'], 4)}")
        return out

    rodape = [""]
    if sicro:
        rodape.append(f"💵 Custo unitário de execução: {_br(c.get('execucao_unitaria'), 4)}")
        rodape.append(f"🌧️ Custo do FIC: {_br(c['custo_fic'], 4)}")
    rodape.append(f"💰 Total: {_br(c['total'])}")
    rodape.append(f"🏛️ Oficial: {_br(c['oficial'])}")
    if c["alertas"]:
        rodape.append("")
        rodape += [f"⚠️ Atenção: {a}" for a in c["alertas"]]
    return "\n".join(cabecalho + montar_itens(c["itens"]) + rodape)   # completa: a composição não pode perder item


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("uso: python sei_composicoes.py SINAPI|SICRO AAAA-MM código onerado|desonerado")
    _, avisos = garantir(sys.argv[1], sys.argv[2])                 # aqui pode montar o índice (demora)
    r = abrir(*sys.argv[1:])
    print(texto(r) if r else "Composição não encontrada no índice do mês.")
    print("\n".join(f"Atenção: {a}" for a in avisos))
