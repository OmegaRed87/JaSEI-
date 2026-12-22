"""Preços de referência para contratar projetos e consultoria (topografia, sondagem, projeto por m² ou por km).

Junta as fontes num índice (tabelas/analitico/PROJETOS.json), busca por palavras e monta a pesquisa de preços
(critério da Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD], arts. 20 a 22).
Compara sempre CUSTO SEM BDI: quem informa o fator tem o preço convertido; quem não informa fica fora da média
e é avisado.
Uso: python sei_projetos_preco.py buscar "projeto geométrico" [unidade]"""
import fcntl
import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from fractions import Fraction
from pathlib import Path

import sei_tabelas as T
from sei_orcamento import r2

NORMA = "Instrução Normativa SEMAD nº 4, de 3 de dezembro de 2026 [IN 004/2026-SEMAD]"
TRAVA = "/tmp/claude-1000/sei-pesado.lock"          # LibreOffice e planilhas grandes: um arquivo pesado por vez
ARQ = {"SUDECAP_CONSULTORIA": "7-DIVERSAS/SUDECAP/2026-07/2026.07_tabela_consultoria_onerada.xls",
       "DERMG": "7-DIVERSAS/DERMG/202607_CENTRAL_SEM_DESONERACAO_XLS_SERVICOS.xlsx",
       "UNIDADE_R0": "8-TABELA DE PROJETOS/PESQUISA DE PREÇOS DE REFERENCIA - SEINFRA GOIÂNIA_R0.xlsx",
       "UNIDADE_R1": "8-TABELA DE PROJETOS/TABELA_PROJETOS_INFRA_R1 (reunião com infra).xlsx"}
FONTES = {  # ordem = ordem de busca e das colunas da planilha
    "GOINFRA_PROJETOS": {"rotulo": "GOINFRA Projetos", "regional": None, "rascunho": False},
    "SUDECAP_CONSULTORIA": {"rotulo": "SUDECAP Consultoria", "regional": "Belo Horizonte", "rascunho": False},
    "DERMG": {"rotulo": "DER-MG/SEINFRA-MG", "regional": "Minas Gerais", "rascunho": False},
    "UNIDADE_R0_CIVIL": {"rotulo": "Unidade R0 (média)", "regional": None, "rascunho": True},
    "UNIDADE_R0_COMPOSICAO": {"rotulo": "Unidade R0 (composição)", "regional": None, "rascunho": True},
    "UNIDADE_R1_INFRA": {"rotulo": "Unidade R1 infra", "regional": None, "rascunho": True}}


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _sa(s):
    return T._sem_acento(str(s or ""))


def _erro(v):
    return isinstance(v, str) and v.strip().startswith("#")


def _item(fonte, data_base, codigo, descricao, unidade, preco, com_bdi, sem_bdi, obs, origem):
    return {"fonte": fonte, "data_base": data_base, "codigo": str(codigo),
            "descricao": " ".join(str(descricao or "").split()), "unidade": unidade or "", "preco": r2(preco),
            "com_bdi": com_bdi,
            "sem_bdi": None if sem_bdi is None else r2(sem_bdi), "observacao": obs, "origem": origem,
            "rascunho": FONTES[fonte]["rascunho"]}


def _linhas(xlsx, aba):
    import openpyxl
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    try:
        return list(wb[aba].iter_rows(values_only=True)) if aba in wb.sheetnames else None
    finally:
        wb.close()


def ler_sudecap(xlsx):
    """SUDECAP consultoria (aba TABELA PV, cabeçalho na linha 5): (itens, alertas). O preço de venda já tem o fator
    K, então com_bdi é verdadeiro e sem_bdi é o VALOR (custo); item sem preço de venda fica só com o custo."""
    aba, arq = "2026.07 - TABELA PV", Path(xlsx).name
    linhas, itens, alertas = _linhas(xlsx, aba), [], []
    if linhas is None:
        return [], [f"{arq}: aba '{aba}' não encontrada"]
    for n, r in enumerate(linhas, 1):
        if n < 6 or not r or not re.match(r"^\d\d\.\d\d\.\d\d", str(r[0] or "")):
            continue
        cod, desc, und, custo, venda = str(r[0]), r[2], r[3], r[4], r[5] if len(r) > 5 else None
        local = f"{arq}, aba {aba}, linha {n}"
        if custo is None and venda is None:
            continue  # linha de grupo, sem preço
        if _erro(venda) or _num(custo) is None or custo <= 0:
            ruim = custo if _num(custo) is None or custo <= 0 else venda
            alertas.append(f"SUDECAP {cod}: custo/preço inválido ({ruim}) em {local}; ignorado")
            continue
        custo, venda = _num(custo), _num(venda)
        obs = "preço de Belo Horizonte; o preço de venda já inclui o fator K, não somar BDI de novo"
        if venda and venda > 0:
            itens.append(_item("SUDECAP_CONSULTORIA", "2026-07", cod, desc, und, venda, True, custo, obs, local))
        else:
            itens.append(_item("SUDECAP_CONSULTORIA", "2026-07", cod, desc, und, custo, False, custo,
                               "preço de Belo Horizonte; só o custo, sem preço de venda na tabela", local))
    return itens, alertas


def ler_dermg(xlsx):
    """DER-MG/SEINFRA-MG (aba Relatório, cabeçalho na linha 39): só os itens CO- (consultoria e projetos), sem BDI."""
    aba, arq = "Relatório", Path(xlsx).name
    linhas, itens, alertas = _linhas(xlsx, aba), [], []
    if linhas is None:
        return [], [f"{arq}: aba '{aba}' não encontrada"]
    for n, r in enumerate(linhas, 1):
        if n < 40 or not r or not str(r[0] or "").startswith("CO-"):
            continue
        local = f"{arq}, aba {aba}, linha {n}"
        bruto = r[7] if len(r) > 7 else None
        if bruto is None:
            continue  # linha de grupo, sem preço
        custo = _num(bruto)
        if custo is None or custo <= 0:
            alertas.append(f"DER-MG {r[0]}: custo inválido ({bruto}) em {local}; ignorado")
        else:
            itens.append(_item("DERMG", "2026-07", r[0], r[2], r[6], custo, False, custo,
                               "preço de Minas Gerais; custo sem BDI", local))
    return itens, alertas


def ler_unidade_r0(xlsx):
    """Rascunho da unidade R0: aba CIVIL (média de fontes por m², cabeçalho 'MÉDIA') e aba COMPOSIÇÃO (composições
    próprias com BDI). Célula de erro ou sem número vira alerta com o local."""
    arq, itens, alertas = Path(xlsx).name, [], []
    civil = _linhas(xlsx, "CIVIL")
    cab = next((i for i, r in enumerate(civil or []) if len(r) > 6 and r[6] == "MÉDIA"), None)
    if cab is None:
        alertas.append(f"{arq}: aba CIVIL sem cabeçalho MÉDIA")
    else:
        nomes = {}
        for j in range(7, len(civil[cab])):
            if str(civil[cab][j] or "").upper().startswith("TOTAL"):
                break
            nomes[j] = str(civil[cab][j] or f"fonte {j}")
        for i in range(cab + 1, len(civil)):
            r, n = civil[i], i + 1
            if len(r) < 7 or not r[3] or r[6] is None:
                continue
            local = f"{arq}, aba CIVIL, linha {n}"
            media = _num(r[6])
            if media is None or media <= 0:
                alertas.append(f"Unidade R0 '{str(r[3]).strip()[:60]}': média sem número ({r[6]}) em {local}; "
                               "ignorada")
                continue
            partes = [f"{nm} {v:.2f}".replace(".", ",") for j, nm in nomes.items()
                      if j < len(r) and (v := _num(r[j])) and v > 0]
            itens.append(_item("UNIDADE_R0_CIVIL", "sem data-base (fontes de 2024)", f"CIVIL-L{n}", r[3], r[4], media,
                               None, None, "RASCUNHO da unidade; média simples de " + "; ".join(partes), local))
    comp = _linhas(xlsx, "COMPOSIÇÃO") or []
    for i, r in enumerate(comp):
        if not r or r[0] != "REF":
            continue
        n, local = i + 1, f"{arq}, aba COMPOSIÇÃO, linha {i + 1}"
        total = r[10] if len(r) > 10 else None
        if _erro(total) or not _num(total) or total <= 0:
            alertas.append(f"Unidade R0 composição '{str(r[2]).strip()[:60]}': total inválido ({total}) em {local}")
            continue
        bdi = next((_num(f[5]) for f in comp[i + 1:i + 4] if f and f[0] == "G" and _num(f[5]) is not None), None)
        itens.append(_item("UNIDADE_R0_COMPOSICAO", "sem data-base", f"COMP-L{n}", r[2], r[3], total, True,
                           total / (1 + bdi) if bdi is not None else None,
                           "RASCUNHO da unidade; composição própria em horas GOINFRA com BDI de consultoria", local))
    return itens, alertas


def ler_unidade_r1(xlsx):
    """Rascunho da unidade R1 (projetos de infraestrutura, preço 2024 copiado de ata: ORSE/SETOP/SIURB/DER-SP).
    A descrição vem quebrada em duas linhas: a linha sem preço antes vale para a seguinte."""
    arq, itens, alertas, zeros, pend = Path(xlsx).name, [], [], [], None
    linhas = _linhas(xlsx, "Planilha")
    if linhas is None:
        return [], [f"{arq}: aba 'Planilha' não encontrada"]
    for n, r in enumerate(linhas, 1):
        if n < 4 or len(r) < 7:
            continue
        preco, desc = r[6], r[3]
        if _erro(preco):
            alertas.append(f"Unidade R1 linha {n}: preço com erro ({preco}) em {arq}; ignorado")
        elif _num(preco) is None:
            pend = desc or pend if desc else pend
            continue
        elif preco <= 0:
            zeros.append(n)
        elif r[2] not in (None, "") or r[0] not in (None, ""):
            tab, cod = str(r[1] or "").strip(), r[2] or f"item {r[0]}"
            itens.append(_item("UNIDADE_R1_INFRA", "2024", cod, desc or pend or "", r[4], preco, None, None,
                               f"RASCUNHO da unidade; preço 2024 copiado de {tab or 'tabela não informada'} "
                               f"código {cod}; BDI não informado", f"{arq}, linha {n}"))
        pend = None
    if zeros:
        alertas.append(f"Unidade R1: {len(zeros)} linhas sem preço (zero) em {arq}, ignoradas (linhas {zeros[:8]}…)")
    return itens, alertas


def _arq(chave):
    """Arquivo da fonte na pasta da unidade, ou None se faltar."""
    p = T.PASTA_UNIDADE / ARQ[chave]
    return p if p.exists() else None


@contextmanager
def _trava():
    Path(TRAVA).parent.mkdir(parents=True, exist_ok=True)
    with open(TRAVA, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _xlsx_de(xls, pasta):
    """.xls → .xlsx numa pasta temporária (a pasta da unidade é só leitura), sob a trava comum."""
    copia = pasta / Path(xls).name
    shutil.copy2(xls, copia)
    with _trava():
        return T.converter_xlsx(copia)


def _goinfra(mes=None):
    meses = T.meses_no_indice("GOINFRA_PROJETOS")
    mes = mes or (meses[-1] if meses else None)
    d = T.indice("GOINFRA_PROJETOS", mes) if mes else None
    if not d:
        return [], ["GOINFRA Projetos: índice não encontrado; fonte fora do índice de projetos"]
    bdi = (d.get("_bdi") or {}).get("onerado")
    obs = "preço de serviço da GOINFRA já inclui BDI" + (f" de {bdi * 100:.2f}%".replace(".", ",") if bdi else "")
    return [_item("GOINFRA_PROJETOS", mes, cod, desc, und, preco, True, preco / (1 + bdi) if bdi else None, obs,
                  f"índice GOINFRA_PROJETOS_{mes}.json, onerado")
            for cod, (preco, desc, und) in (d.get("onerado") or {}).get("servico", {}).items()], []


def indexar(mes_goinfra=None):
    """Lê todas as fontes disponíveis e grava ANALITICO/PROJETOS.json (atômico). Fonte ausente ou com erro entra em
    'avisos', nunca derruba. Devolve o dicionário gravado: {gerado_em, avisos, itens}."""
    itens, avisos = [], []

    def somar(r):
        itens.extend(r[0])
        avisos.extend(r[1])

    somar(_goinfra(mes_goinfra))
    for chave, leitor in (("SUDECAP_CONSULTORIA", ler_sudecap), ("DERMG", ler_dermg), ("UNIDADE_R0", ler_unidade_r0),
                          ("UNIDADE_R1", ler_unidade_r1)):
        arq = _arq(chave)
        if not arq:
            avisos.append(f"{chave}: arquivo não encontrado em {ARQ[chave]}; fonte fora do índice")
            continue
        try:
            if arq.suffix == ".xls":
                with tempfile.TemporaryDirectory(prefix="projetos_preco_") as tmp:
                    xlsx = _xlsx_de(arq, Path(tmp))
                    if xlsx:
                        somar(leitor(xlsx))
                    else:
                        avisos.append(f"{chave}: conversão do .xls falhou; fonte fora do índice")
            else:
                somar(leitor(arq))
        except Exception as e:  # arquivo da unidade é dado de fora: erro de leitura não derruba as outras fontes
            avisos.append(f"{chave}: não consegui ler ({type(e).__name__}: {e}); fonte fora do índice")
    dados = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "avisos": avisos, "itens": itens}
    T.ANALITICO.mkdir(parents=True, exist_ok=True)
    alvo = T.ANALITICO / "PROJETOS.json"
    tmp = alvo.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    tmp.replace(alvo)
    return dados


def carregar():
    """O índice gravado (dict) ou None se ainda não existe."""
    try:
        return json.loads((T.ANALITICO / "PROJETOS.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def buscar(termo, unidade=None):
    """Itens de todas as fontes cuja descrição tem todas as palavras do termo (sem acento); unidade opcional
    (m² = m2). Ordenados pela ordem das fontes e pelo código."""
    d = carregar()
    palavras = _sa(termo).split()
    if not d or not palavras:
        return []
    ordem = list(FONTES)
    achados = [i for i in d["itens"] if all(p in _sa(i["descricao"]) for p in palavras)
               and (not unidade or _sa(i["unidade"]) == _sa(unidade))]
    return sorted(achados, key=lambda i: (ordem.index(i["fonte"]) if i["fonte"] in ordem else 99, i["codigo"]))


def _fmt(v):
    return "-" if v is None else f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _positivo(v):
    """True se v é número finito maior que zero (bool e NaN não valem)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _sem_bdi(fonte, p, unidade, indexados):
    """(sem_bdi, alerta). A 3ª posição da tupla, se vier, é o custo sem BDI. Senão o valor tem de casar com o preço ou
    com o custo guardados no índice para o código (±0,01): casou com o preço, vale o custo do índice; casou com o
    custo, vale ele. Unidade diferente da linha, valor que não casa ou fonte sem BDI informado: fora da média."""
    rot, cod, valor = FONTES.get(fonte, {}).get("rotulo", fonte), p[0], p[1]
    if len(p) > 2 and p[2] is not None:
        if _positivo(p[2]):
            return float(p[2]), None
        return None, f"{rot} {cod}: sem_bdi informado inválido ({p[2]}); preço fora da média"
    it = indexados.get((fonte, str(cod)))
    if it and unidade and _sa(it["unidade"]) != _sa(unidade):
        return None, (f"{rot} {cod}: unidade do preço ({it['unidade']}) diferente da do serviço ({unidade}); "
                      "preço fora da média")
    if it and it.get("sem_bdi"):
        if abs(valor - it["sem_bdi"]) <= 0.011:
            return float(valor), None
        if abs(valor - it["preco"]) <= 0.011:
            return it["sem_bdi"], None
        return None, (f"{rot} {cod}: o valor R$ {_fmt(valor)} não confere com o preço (R$ {_fmt(it['preco'])}) nem com "
                      f"o custo sem BDI (R$ {_fmt(it['sem_bdi'])}) do índice; preço fora da média")
    return None, f"{rot} {cod}: sem informação de BDI; preço fora da média (R$ {_fmt(valor)})"


def pesquisa(itens):
    """Monta a pesquisa. itens = [{servico, unidade, quantidade, precos: {fonte: (código, valor[, sem_bdi])}}].
    Compara custos sem BDI e sinaliza indícios para análise nos autos (IN 004/2026-SEMAD, arts. 20 a 22).
    Devolve {linhas, total, alertas, base}; o total é sem BDI (somar o BDI do orçamento)."""
    d = carregar() or {}
    indexados = {(i["fonte"], i["codigo"]): i for i in d.get("itens", [])}
    linhas, alertas, total = [], [], 0.0
    for it in itens:
        nome, ps, sinais = it["servico"], [], []
        for fonte, p in it.get("precos", {}).items():
            f = FONTES.get(fonte, {})
            rot, cod, valor = f.get("rotulo", fonte), p[0], p[1]
            if not _positivo(valor):
                alertas.append(f"{nome}: preço de {rot} {cod} inválido ({valor}); ignorado")
                continue
            sem, aviso = _sem_bdi(fonte, p, it.get("unidade"), indexados)
            if aviso:
                alertas.append(f"{nome}: {aviso}")
                sinais.append(f"{rot} {cod}: fora da média")
            ps.append({"fonte": fonte, "codigo": cod, "valor": float(valor),
                       "sem_bdi": None if sem is None else (r2(sem) or sem), "na_media": sem is not None,
                       "media_demais": None, "afastamento": None, "indicio": None})
            if f.get("regional"):
                sinais.append(f"preço regional: {f['regional']} ({rot})")
            if f.get("rascunho"):
                sinais.append(f"rascunho da unidade ({rot})")
        validos = [p for p in ps if p["na_media"]]
        v = [Fraction(str(p["sem_bdi"])) for p in validos]
        soma = sum(v)
        media = soma / len(v) if v else None
        # 04/12/2026: o afastamento é a diferença percentual em relação à média dos demais.
        if len(v) >= 2:
            for i, p in enumerate(validos):
                media_demais = (soma - v[i]) / (len(v) - 1)
                afastamento = (v[i] / media_demais - 1) * 100
                p["media_demais"], p["afastamento"] = float(media_demais), float(afastamento)
                if afastamento > 30:
                    p["indicio"] = "indício de preço excessivamente elevado"
                elif afastamento < -25:
                    p["indicio"] = "indício de preço inexequível"
                if p["indicio"]:
                    rot = FONTES.get(p["fonte"], {}).get("rotulo", p["fonte"])
                    sinal = f"{rot} {p['codigo']}: {p['indicio']} (art. 21, II)"
                    sinais.append(sinal)
                    alertas.append(f"{nome}: {sinal}: decidir a exclusão com justificativa nos autos "
                                   "(art. 21, III; vedada a exclusão só pelo percentual)")
        variancia = statistics.variance(v, media) if len(v) >= 2 else None
        desvio = math.sqrt(variancia) if variancia is not None else None
        cv = desvio / float(media) * 100 if desvio is not None else None
        linha = {"servico": nome, "unidade": it.get("unidade"), "quantidade": it.get("quantidade"), "precos": ps,
                 "n": len(v), "sinais": sinais, "media": r2(float(media)) if v else None,
                 "mediana": r2(float(statistics.median(v))) if v else None, "menor": float(min(v)) if v else None}
        linha.update(desvio_padrao=desvio, cv=cv)
        if len(v) >= 3:
            # CV <= 25% equivale a variância <= (média / 4)², sem arredondar o limite.
            if variancia <= (media / 4) ** 2:
                linha["adotado"], linha["criterio"] = linha["media"], "média"
            else:
                linha["adotado"], linha["criterio"] = linha["mediana"], "mediana"
                alertas.append(f"{nome}: preços heterogêneos (coeficiente de variação {_fmt(cv)} %); "
                               f"adotada a mediana ({NORMA}, art. 22, II)")
        elif v:
            linha["adotado"], linha["criterio"] = linha["menor"], "menor preço"
            alertas.append(f"{nome}: menos de três referências ({len(v)}). Ampliar a pesquisa (art. 21, § 1º). "
                           f"Se impossível, menor preço excepcionalmente ({NORMA}, art. 22, § 2º): justificar as "
                           "tentativas e dificuldades nos autos, obter aprovação da autoridade do art. 6º, § 2º "
                           "e apresentar justificativa técnica específica se o valor adotado diferir do menor.")
            if len(v) == 1:
                alertas.append(f"{nome}: demonstrar nos autos a compatibilidade do preço único com o mercado "
                               "(art. 22, § 4º)")
        else:
            linha["adotado"], linha["criterio"] = None, None
            alertas.append(f"{nome}: sem preço de referência")
        q = it.get("quantidade")
        linha["total"] = r2(linha["adotado"] * q) if linha["adotado"] is not None and _positivo(q) else None
        total += linha["total"] or 0.0
        linhas.append(linha)
    return {"linhas": linhas, "total": r2(total), "alertas": alertas, "base": "custo sem BDI"}


def planilha(resultado, destino):
    """Grava as planilhas editáveis (IN 004/2026-SEMAD, arts. 7º e 20 a 22): um serviço por linha, uma coluna por fonte (preço sem BDI),
    média, mediana, menor, adotado, critério, total e observações; alertas na aba ALERTAS. Devolve o caminho."""
    import openpyxl
    from openpyxl.styles import Alignment, Font
    fontes = [f for f in FONTES if any(p["fonte"] == f for l in resultado["linhas"] for p in l["precos"])]
    fontes += sorted({p["fonte"] for l in resultado["linhas"] for p in l["precos"]} - set(FONTES))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FORMACAO"
    ws["A1"] = "PLANILHA DE FORMAÇÃO DE PREÇO REFERENCIAL"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = f"Valores em R$, custo sem BDI. {NORMA}, art. 7º, § 2º, e arts. 20 a 22."
    cab = (["ITEM", "SERVIÇO", "UNID", "QUANT."] + [FONTES.get(f, {}).get("rotulo", f) for f in fontes]
           + ["MÉDIA", "MEDIANA", "MENOR", "DESVIO PADRÃO", "CV (%)", "ADOTADO", "CRITÉRIO",
              "TOTAL R$", "OBSERVAÇÕES"])
    ws.append([])
    ws.append(cab)
    for c in ws[4]:
        c.font, c.alignment = Font(bold=True), Alignment(wrap_text=True, vertical="center")
    for n, l in enumerate(resultado["linhas"], 1):
        por = {p["fonte"]: p for p in l["precos"]}
        ws.append([n, l["servico"], l["unidade"], l["quantidade"]]
                  + [por[f]["sem_bdi"] if f in por and por[f]["na_media"] else None for f in fontes]
                  + [l["media"], l["mediana"], l["menor"], l.get("desvio_padrao"), l.get("cv"), l["adotado"], l["criterio"], l["total"],
                     "; ".join(l["sinais"])])
    ws.append([None, "TOTAL (sem BDI)"] + [None] * (len(cab) - 4) + [resultado["total"]])
    ws.cell(ws.max_row, 2).font = Font(bold=True)
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for linha in ws.iter_rows(min_row=5, min_col=5, max_col=len(cab) - 1):
        for c in linha:
            if isinstance(c.value, (int, float)):
                c.number_format = "#,##0.00"
    ws.column_dimensions["B"].width = 60
    ws.column_dimensions[openpyxl.utils.get_column_letter(len(cab))].width = 60
    if any(p.get("indicio") for l in resultado["linhas"] for p in l["precos"]):
        ex = wb.create_sheet("EXCLUSAO")
        ex.append(["PLANILHA DE EXCLUSÃO DE PREÇOS"])
        ex["A1"].font = Font(bold=True, size=13)
        ex.append(["IN 004/2026-SEMAD, art. 7º, § 3º, e art. 21, II e III. "
                   "Limites de afastamento: abaixo de -25% e acima de +30%. Decisão a registrar nos autos."])
        ex.append(["ITEM", "SERVIÇO", "UNID", "QUANT.", "FONTE", "CÓDIGO", "PREÇO SEM BDI",
                   "MÉDIA DOS DEMAIS", "AFASTAMENTO (%)", "OBSERVAÇÃO"])
        for c in ex[3]:
            c.font = Font(bold=True)
        for n, l in enumerate(resultado["linhas"], 1):
            for p in l["precos"]:
                fonte = FONTES.get(p["fonte"], {}).get("rotulo", p["fonte"])
                obs = p.get("indicio") or ("sem indício" if p["na_media"] else "fora do cálculo (sem custo comparável)")
                ex.append([n, l["servico"], l["unidade"], l["quantidade"], fonte, p["codigo"],
                           p["sem_bdi"], p.get("media_demais"), p.get("afastamento"), obs])
                for c in ex[ex.max_row][6:9]:
                    c.number_format = "#,##0.00"
        for col, largura in zip("ABCDEFGHIJ", (8, 45, 12, 12, 26, 18, 18, 22, 22, 48)):
            ex.column_dimensions[col].width = largura
    al = wb.create_sheet("ALERTAS")
    al.column_dimensions["A"].width = 120
    for a in resultado["alertas"] or ["Sem alertas."]:
        al.append([a])
    # 2026-12-22 (auditoria): textos recebidos não devem virar fórmula ao abrir a planilha.
    for folha in wb.worksheets:
        for row in folha.iter_rows():
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino


def texto(resultado):
    """A pesquisa em texto simples (uma linha por serviço, alertas no fim)."""
    cab = [f"📋 PESQUISA DE PREÇOS (custo sem BDI) - {NORMA}, arts. 20 a 22", ""]
    blocos = []
    for l in resultado["linhas"]:
        adot = ("sem preço" if l["adotado"] is None
                else f"R$ {_fmt(l['adotado'])} ({l['criterio']}, {l['n']} preço(s))")
        bloco = [f"• {l['servico']} [{l['unidade'] or '-'}]",
                 f"  💵 Adotado: {adot}",
                 f"  💰 Total: R$ {_fmt(l['total'])}"]
        bloco += [f"  ℹ️ {s}" for s in l["sinais"]]
        blocos.append("\n".join(bloco))
    rodape = ["", f"💰 TOTAL sem BDI: R$ {_fmt(resultado['total'])}"]
    if resultado["alertas"]:
        rodape += [""] + [f"⚠️ ATENÇÃO: {a}" for a in resultado["alertas"]]
    cab_txt, rod_txt = "\n".join(cab), "\n".join(rodape)
    corpo = "\n\n".join(blocos)
    return f"{cab_txt}\n{corpo}\n{rod_txt}" if corpo else f"{cab_txt}{rod_txt}"   # completa (o envio parte)


def main(argv):
    """python sei_projetos_preco.py buscar "termo" [unidade] | indexar"""
    if argv[:1] == ["indexar"]:
        d = indexar()
        print(f"{len(d['itens'])} itens; avisos: {d['avisos']}")
    elif argv[:1] == ["buscar"] and len(argv) > 1:
        if not carregar():
            print("Índice de projetos ainda não gerado (rode: python sei_projetos_preco.py indexar).")
        for i in buscar(argv[1], argv[2] if len(argv) > 2 else None):
            bdi = "c/BDI" if i["com_bdi"] else "s/BDI" if i["com_bdi"] is False else "BDI?"
            print(f"{FONTES[i['fonte']]['rotulo']:24} {i['codigo']:12} {i['unidade']:5} {_fmt(i['preco']):>12} "
                  f"{bdi:5} {i['descricao'][:70]}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
