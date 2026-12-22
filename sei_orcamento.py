#!/usr/bin/env python3
"""💰 Conferência de planilha orçamentária no padrão da GERCON (fase 2 do multiunidade).

Lê o .xls/.xlsx (o .xls vira .xlsx pelo LibreOffice) e confere, sem depender da internet:
  • contas: unitário × (1 + BDI) = unitário c/ BDI (BDI cheio ou reduzido), quantidade (× DT) × unitário c/ BDI
    = parcial, soma dos parciais = total do grupo, RESUMO = soma das abas;
  • células com erro (#REF!, #N/D…), item sem memória de cálculo, quantidade zerada, mesmo código com preços diferentes;
  • de onde vem cada preço: PROCV numa tabela referencial (vínculo externo), composição própria (CP) ou valor
    digitado; item "REF." com preço digitado fica marcado (preço sem vínculo com a tabela);
  • data-base: o que o cabeçalho e o quadro "TABELAS REFERENCIAIS" declaram × o mês das pastas das tabelas
    vinculadas (…/SINAPI_2026_08/…, DNIT_OBRA_2026_07…).
A comparação com os preços oficiais baixados (SINAPI/SICRO/GOINFRA/ANP) entra por `precos_referencia`.

Terminal: python sei_orcamento.py <planilha.xls[x]> [--json]
"""
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import unquote

from sei_arquivo import rodar_em_grupo

TOL = 0.011                       # R$: diferença aceita em comparações de preço entre fontes
TOL_UNIT = 0.005                  # unitário c/ BDI: as planilhas usam ROUND(…, 2), então só meio centavo de folga
TOL_PARC = 0.01                   # parcial: 1 centavo fixo (não escala com a quantidade)
ERROS_EXCEL = ("#REF!", "#N/A", "#N/D", "#VALUE!", "#VALOR!", "#DIV/0!", "#NAME?", "#NOME?", "Err:")
MESES = {m: i for i, m in enumerate(("JANEIRO", "FEVEREIRO", "MARÇO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO",
                                     "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"), 1)}
FONTES = {"SINAPI": "SINAPI", "SICRO": "SICRO", "DNIT": "SICRO", "GOINFRA": "GOINFRA", "AGETOP": "GOINFRA",
          "ANP": "ANP"}
CABECALHO = {"item": r"^ITEM$", "tabela": r"^TABELA$", "codigo": r"^C[ÓO]D\.?$", "descricao": r"^DISCRIMINA",
             "un": r"^UN[DI]?\.?$|^UD$", "dt": r"^DT\b", "quant": r"^QUANT", "memoria": r"^MEM[ÓO]RIA"}


def norm(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().upper()


def r2(x):
    """Arredonda a 2 casas como o ROUND do Excel (meio para cima), sem o erro de binário do round().
    round(x, 9) antes: 9286,46 × 0,75 dá 6964,844999… no binário; o Excel arredonda para 6964,85."""
    return float(Decimal(str(round(x, 9))).quantize(Decimal("0.01"), ROUND_HALF_UP))


def num(v):
    if isinstance(v, str) and re.fullmatch(r"\s*-?\d{1,3}(\.\d{3})+,\d+\s*", v):   # "1.234,56"
        return float(v.strip().replace(".", "").replace(",", "."))
    if isinstance(v, str) and re.fullmatch(r"\s*-?\d+([.,]\d+)?\s*", v):   # número virado texto (ex.: UPPER(PROCV))
        return float(v.replace(",", "."))
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def para_xlsx(arq, pasta):
    """.xls → .xlsx pelo LibreOffice (as fórmulas e os vínculos externos ficam)."""
    arq = Path(arq)
    if arq.suffix.lower() == ".xlsx":
        return arq
    from sei_conversao_orcamento import converter_xlsx
    return converter_xlsx(arq, pasta, executar=rodar_em_grupo)


def recalcular_se_preciso(xlsx, wf, wv, pasta):
    """(wv, aviso). Tenta recalcular fórmulas com cache ausente ou com erro, mesmo com cache misto."""
    formulas = [(ws.title, c.coordinate) for ws in wf.worksheets for row in ws.iter_rows() for c in row
                if c.data_type == "f"]

    def pendencias(valores):
        abas = set(valores.sheetnames)
        return [(aba, cel) for aba, cel in formulas
                if aba not in abas or valores[aba][cel].value is None or valores[aba][cel].data_type == "e"]

    if not pendencias(wv):
        return wv, None
    import openpyxl
    saida = Path(pasta) / "recalculada"
    saida.mkdir(exist_ok=True)
    from sei_conversao_orcamento import converter_xlsx
    try:
        novo = converter_xlsx(xlsx, saida, executar=rodar_em_grupo)
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return wv, ("há fórmulas sem resultado válido gravado e o LibreOffice não recalculou a planilha. "
                    "Itens e totais podem faltar. Abra e salve no Excel ou no LibreOffice e envie de novo.")
    valores = openpyxl.load_workbook(novo, data_only=True)
    # só as células pendentes recebem o recálculo: o resto fica com o valor gravado pelo Excel (vínculos externos
    # que o LibreOffice não acha aqui virariam erro se a planilha inteira fosse trocada)
    pend = pendencias(wv)
    for aba, cel in pend:
        if aba in valores.sheetnames and aba in wv.sheetnames:
            wv[aba][cel].value = valores[aba][cel].value
    restantes = pendencias(wv)
    aviso = f"{len(pend)} fórmula(s) sem resultado gravado foram recalculadas pelo LibreOffice antes da conferência"
    if restantes:
        aviso += f". Ainda há {len(restantes)} fórmula(s) sem resultado válido"
    return wv, aviso


def vinculos_externos(xlsx):
    """{nº do vínculo: caminho da tabela} lido do pacote .xlsx ([2] = o 2º arquivo externo nas fórmulas)."""
    saida = {}
    with zipfile.ZipFile(xlsx) as z:
        for nome in z.namelist():
            m = re.match(r"xl/externalLinks/_rels/externalLink(\d+)\.xml\.rels$", nome)
            if m:
                alvo = re.search(r'Target="([^"]+)"', z.read(nome).decode("utf-8", "replace"))
                if alvo:
                    saida[int(m[1])] = unquote(alvo[1])
    return saida


def fonte_e_mes(caminho):
    """('SINAPI', '2026-08') a partir do caminho da tabela vinculada (pastas …_AAAA_MM ou 'GO 07-2026')."""
    up = caminho.upper()
    fonte = next((f for k, f in FONTES.items() if k in up), None)
    m = re.search(r"_(20\d\d)_(\d\d)(?:_|/|\b)", up) or re.search(r"\b(\d\d)-(20\d\d)\b", up)
    if not m:
        return fonte, None
    a, b = m.groups()
    ano, mes = (a, b) if len(a) == 4 else (b, a)
    return fonte, f"{ano}-{mes}"


MES_ABREV = ("JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ")
# 2026-12-22 (auditoria): reconhece também datas-base numéricas (MM/AAAA e AAAA-MM).
MES_PAT = (r"(?:(?:" + "|".join(MES_ABREV) + r")[A-Z]*\W*(?:20\d\d|\d\d)"
           r"|\d{1,2}/20\d\d|20\d\d-\d{1,2})\b")      # nome/abreviação + ano, MM/AAAA ou AAAA-MM


def _sem_acento(txt):
    return "".join(c for c in unicodedata.normalize("NFD", norm(txt)) if unicodedata.category(c) != "Mn")


def mes_declarado(txt):
    """'JULHO/2026', 'jul 2026', 'MARCO/2026', 'ago/26', '08/2026' ou '2026-08' → 'AAAA-MM'."""
    t = _sem_acento(txt)
    m = re.search(r"\b(" + "|".join(MES_ABREV) + r")[A-Z]*\W*(20\d\d|\d\d)\b", t)
    if m:
        return f"{m[2] if len(m[2]) == 4 else '20' + m[2]}-{MES_ABREV.index(m[1]) + 1:02d}"
    m = re.search(r"\b(\d{1,2})/(20\d\d)\b", t)
    a, b = (m[2], m[1]) if m else (lambda x: (x[1], x[2]) if x else (None, None))(re.search(r"\b(20\d\d)-(\d{1,2})\b", t))
    return f"{a}-{int(b):02d}" if a and 1 <= int(b) <= 12 else None


def declarados_do_texto(txt):
    """'DNIT JULHO 2026 / SINAPI AGOSTO/2026' → {'SICRO': {'2026-07'}, 'SINAPI': {'2026-08'}}."""
    saida = {}
    for f, mes in re.findall(r"(SINAPI|SICRO|DNIT|GOINFRA|ANP)\W+(?:\w+\W+)?(" + MES_PAT + ")", _sem_acento(txt)):
        m = mes_declarado(mes)
        if m:
            saida.setdefault(FONTES[f], set()).add(m)
    return saida


def achar_cabecalho(ws):
    """(linha, {campo: coluna}) da linha ITEM/TABELA/CÓD…; as colunas de preço estão na linha de baixo."""
    for r in range(1, min(ws.max_row, 40) + 1):
        cols = {}
        for c in range(1, min(ws.max_column, 30) + 1):
            v = norm(ws.cell(r, c).value)
            for campo, pad in CABECALHO.items():
                if campo not in cols and v and re.search(pad, v):
                    cols[campo] = c
        if {"item", "descricao", "quant"} <= cols.keys():
            for c in range(1, min(ws.max_column, 30) + 1):
                v = norm(ws.cell(r + 1, c).value)
                if v.startswith("UNIT") and "BDI" in v:
                    cols["unit_bdi"] = c
                elif v.startswith("UNIT"):
                    cols["unit"] = c
                elif v == "PARCIAL":
                    cols["parcial"] = c
                elif v == "TOTAL":
                    cols["total"] = c
            if {"unit", "unit_bdi", "parcial"} <= cols.keys():
                return r, cols
    return None, None


def bdis(ws):
    """(BDI, BDI reduzido) do cabeçalho da aba ('BDI =' e 'BDI REDUZIDO =' com o valor ao lado)."""
    cheio = reduzido = None
    for linha in ws.iter_rows(min_row=1, max_row=8):
        for cel in linha:
            v = norm(cel.value)
            if v.startswith("BDI"):
                bruto = ws.cell(cel.row, cel.column + 1).value
                prox = num(bruto)
                if prox is None and isinstance(bruto, str) and bruto.strip().endswith("%"):   # "22,12%" (agy C7)
                    prox = num(bruto.strip()[:-1])
                    prox = prox / 100 if prox is not None else None
                if prox is not None:
                    if "REDUZ" in v or "DIFERENC" in v:   # BDI diferenciado = o reduzido (TCU 2.622/2013) (agy C7)
                        reduzido = prox
                    else:
                        cheio = prox
    return cheio, reduzido


def origem_preco(formula, vinc):
    """De onde vem o unitário: ('tabela', caminho) | ('composição', None) | ('digitado', None) | ('fórmula', None)."""
    if not isinstance(formula, str) or not formula.startswith("="):
        return ("digitado", None)
    m = re.search(r"\[(\d+)\]", formula)
    if m:
        return ("tabela", vinc.get(int(m[1]), f"[{m[1]}]"))
    if "COMPOSI" in formula.upper():
        return ("composição", None)
    return ("fórmula", None)


def ler_data_base(wv, wf=None):
    """(declarados {fonte: {AAAA-MM}}, texto da linha DATA BASE, fontes sem mês, linha DATA BASE do RESUMO).
    Lê a linha "DATABASE:"/"DATA BASE:" e o quadro TABELAS REFERENCIAIS (fonte | mês) nas 12 primeiras linhas."""
    declarados, texto_db, fontes_sem_mes, texto_resumo = {}, "", [], ""
    for ws in wv.worksheets:
        for linha in ws.iter_rows(min_row=1, max_row=12):
            for cel in linha:
                v = norm(cel.value)
                if re.match(r"DATA ?BASE", v):
                    texto_db = texto_db or str(cel.value)
                    for f, ms in declarados_do_texto(v).items():
                        declarados.setdefault(f, set()).update(ms)
                f = next((FONTES[k] for k in FONTES if v.startswith(k)), None)
                if f and len(v) <= 15:
                    m = mes_declarado(ws.cell(cel.row, cel.column + 1).value)
                    if m:
                        declarados.setdefault(f, set()).add(m)
                    elif ws.cell(cel.row, cel.column + 1).value not in (None, ""):
                        fontes_sem_mes.append(f)
        if ws.title.strip().upper() == "RESUMO" and not texto_resumo:
            # a linha DATA BASE do RESUMO costuma ser fórmula (=+K20): vale o valor gravado ou o texto da célula-fonte
            for linha in ws.iter_rows(min_row=1, max_row=40):
                for cel in linha:
                    v = norm(cel.value)
                    if not v and wf is not None:
                        v = norm(wf[ws.title][cel.coordinate].value)
                    if re.match(r"DATA ?BASE", v) and "ONERAD" in v:
                        texto_resumo = texto_resumo or v
    return declarados, texto_db, fontes_sem_mes, texto_resumo


def _regime_do_texto(t):
    t = _sem_acento(t)
    if re.search(r"N[AÃ]O[ _-]?DESONERAD", t):
        return "onerado"
    if re.search(r"DESONERAD|_DES\b|\bDES\b", t):
        return "desonerado"
    return "onerado" if re.search(r"ONERAD|_ONE\b", t) else None


def regime_da_planilha(arquivo, texto_resumo=""):
    """(regime, aviso). Ordem: nome do arquivo ("Onerado", "Desonerado", "_DES"), depois a linha
    "DATA BASE … ONERADA/DESONERADA" do RESUMO. Nunca a aba BDI: a da GERCON traz os quatro BDIs
    ("AGETOP DESONERADO" inclusive) também na planilha onerada."""
    pelo_nome = _regime_do_texto(Path(str(arquivo)).stem)
    pelo_resumo = _regime_do_texto(texto_resumo) if texto_resumo else None
    if pelo_nome and pelo_resumo and pelo_nome != pelo_resumo:
        return pelo_nome, (f"o nome do arquivo diz {pelo_nome} e o RESUMO diz {pelo_resumo}; conferido como "
                           f"{pelo_nome}. Corrija o nome ou a linha DATA BASE do RESUMO")
    if pelo_nome or pelo_resumo:
        return pelo_nome or pelo_resumo, None
    return "onerado", ("regime não identificado; conferido como onerado. Ponha \"Onerado\" ou \"Desonerado\" no "
                       "nome do arquivo ou na linha DATA BASE do RESUMO")


def data_base_da_planilha(arquivo):
    """{"SINAPI": "2026-08", "SICRO": "2026-07", ...} declarados na planilha (um mês por fonte) e o regime."""
    import openpyxl
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = para_xlsx(arquivo, tmp)
        wv = openpyxl.load_workbook(xlsx, data_only=True)
        wf = openpyxl.load_workbook(xlsx)
        wv = recalcular_se_preciso(xlsx, wf, wv, tmp)[0]
    dec, db, _, txt = ler_data_base(wv, wf)
    return {f: next(iter(m)) for f, m in dec.items() if len(m) == 1}, regime_da_planilha(arquivo, txt or db)[0]


def conferir(arquivo, precos_referencia=None, referencias=None, ultimas=None):
    """Devolve {"arquivo", "abas": [...], "itens": n, "achados": [{nivel, aba, celula, texto}], "resumo": {...}}.
    nivel: "erro" (conta errada, célula com erro), "atenção" (precisa de olhar), "info"."""
    import openpyxl
    achados = []

    def achar(nivel, aba, cel, texto):
        achados.append({"nivel": nivel, "aba": aba, "celula": cel, "texto": texto})

    with tempfile.TemporaryDirectory() as tmp:
        xlsx = para_xlsx(arquivo, tmp)
        vinc = vinculos_externos(xlsx)
        wf = openpyxl.load_workbook(xlsx)                    # fórmulas
        wv = openpyxl.load_workbook(xlsx, data_only=True)    # valores calculados (cache do Excel)
        wv, aviso_recalculo = recalcular_se_preciso(xlsx, wf, wv, tmp)

    if aviso_recalculo:
        achar("atenção", "fórmulas", "", aviso_recalculo)
    declarados, texto_db, fontes_sem_mes, texto_resumo = ler_data_base(wv, wf)
    abas, n_itens, totais_abas = [], 0, {}
    precos_por_codigo = {}
    itens = []                                            # para a simulação da revisão (R+1)
    if not declarados and (fontes_sem_mes or texto_db):
        achar("atenção", "data-base", "", "data-base não interpretada (esperado 'AGOSTO/2026', 'ago/26', '08/2026' ou '2026-08')")
    for fonte, meses in declarados.items():
        if len(meses) > 1:
            achar("atenção", "data-base", "", f"{fonte}: datas-base conflitantes: {', '.join(sorted(meses))}")
    regime, aviso_regime = regime_da_planilha(arquivo, texto_resumo or texto_db)
    if aviso_regime:
        achar("atenção", "regime", "", aviso_regime)
    oficiais = {}                                         # fonte → índice do mês declarado (só se houver um mês)
    if referencias:
        for f in ("SINAPI", "SICRO", "GOINFRA"):
            meses = declarados.get(f) or set()
            if len(meses) == 1:
                oficiais[f] = referencias(f, next(iter(meses)))
    comparados = 0
    meses_db = {f: next(iter(ms)) for f, ms in declarados.items() if len(ms) == 1}         # data-base de cada fonte (AAAA-MM)
    cache = {}                                                            # ANP lida uma vez por conferência
    sem_ref = {}                                          # motivo → valor (R$) dos itens sem preço de referência
    bdis_lidos, tipo_obra_txt, adm_local = set(), "", 0.0
    for ws in wv.worksheets:
        grupo = ""  # 2026-12-05.8 (dono): o grupo pertence à aba.
        if ws.title.strip().upper() == "RESUMO":
            tipo_obra_txt = " ".join(norm(c.value) for row in ws.iter_rows(min_row=1, max_row=6) for c in row
                                     if isinstance(c.value, str))
        wsf = wf[ws.title]
        lin, cols = achar_cabecalho(ws)
        if not lin:
            continue
        cheio, reduzido = bdis(ws)
        bdis_lidos.add((cheio, reduzido))
        if cheio is None and reduzido is None:
            achar("atenção", ws.title, "", "BDI não lido (esperado 'BDI =' com o valor na célula ao lado)")
        abas.append(ws.title)
        soma_grupo, soma_totais, total_aba = 0.0, 0.0, 0.0
        grupo_aberto = False                    # grupo com item somando 0,00 ainda é grupo (agy C5)
        for r in range(lin + 2, ws.max_row + 1):
            g = lambda campo: ws.cell(r, cols[campo]).value if campo in cols else None
            item, desc = g("item"), g("descricao")
            obrigatorios = ("unit", "unit_bdi", "parcial", "quant")
            servico = any(
                (valor := wsf.cell(r, cols[campo]).value) is not None and str(valor).strip() not in ("", "-", "–", "—")
                for campo in (*obrigatorios, "codigo", "un") if campo in cols   # título de grupo traz "-" em código/un
            )
            # 04/12/2026: unidade escrita na coluna própria ou indicada na descrição.
            verba_un = re.fullmatch(r"(?:VB|VERBA)\s*\.?", norm(g("un")))
            verba_desc = re.search(r"(?:\b(?:UN(?:ID(?:ADE)?)?\.?|EM)(?:\s*[:=]\s*|\s+)(?:VB|VERBA)\b"
                                   r"|\(\s*(?:VB|VERBA)\s*\.?\s*\)|\[\s*(?:VB|VERBA)\s*\.?\s*\]"
                                   r"|(?:^|[\s:–—-])(?:VB|VERBA)\s*\.?$)", norm(desc))
            if servico and (verba_un or verba_desc):
                coluna = "un" if verba_un else "descricao"
                achar("atenção", ws.title, ws.cell(r, cols[coluna]).coordinate,
                      f"item {item or '?'}: unidade verba: vedada em regra; uso excepcional só com a composição "
                      "dos custos ou o orçamento estimado (IN 004/2026-SEMAD, art. 19, §§ 1º e 2º)")
            for campo in (*obrigatorios, "total"):
                v = g(campo)
                if campo in cols and v is None and wsf.cell(r, cols[campo]).data_type == "f":
                    achar("atenção", ws.title, ws.cell(r, cols[campo]).coordinate,
                          f"fórmula sem resultado (item {item or '?'}) mesmo após a tentativa de recálculo")
                elif servico and campo in obrigatorios and (v is None or isinstance(v, str) and not v.strip()):
                    achar("atenção", ws.title, ws.cell(r, cols[campo]).coordinate,
                          f"célula obrigatória em branco (item {item or '?'}); confira a linha de serviço")
                if campo in cols and (ws.cell(r, cols[campo]).data_type == "e" or
                                      isinstance(v, str) and v.startswith(ERROS_EXCEL)):
                    achar("erro", ws.title, ws.cell(r, cols[campo]).coordinate,
                          f"célula com erro {v} (item {item or '?'}): vínculo quebrado ou fórmula inválida")
            unit, ubdi, parc, q = num(g("unit")), num(g("unit_bdi")), num(g("parcial")), num(g("quant"))
            if isinstance(g("unit"), str) and unit is not None:
                achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                      f"item {item}: unitário gravado como texto ('{g('unit')}'); confira a fórmula (UPPER no PROCV?)")
            tot = num(g("total"))
            if not servico and tot is not None and unit is None and parc is None:
                if grupo_aberto:                                # total do grupo = soma dos parciais acima
                    if abs(tot - soma_grupo) > 0.05:
                        achar("erro", ws.title, ws.cell(r, cols["total"]).coordinate,
                              f"total do grupo {brl(tot)} ≠ soma dos parciais {brl(soma_grupo)}")
                    soma_totais += tot
                    soma_grupo, grupo_aberto = 0.0, False
                elif soma_totais:                               # total da aba = soma dos totais dos grupos
                    if abs(tot - soma_totais) > 0.05:
                        achar("erro", ws.title, ws.cell(r, cols["total"]).coordinate,
                              f"total da aba {brl(tot)} ≠ soma dos grupos {brl(soma_totais)}")
                    total_aba += tot
                    soma_totais = 0.0
                continue
            if unit is None or ubdi is None:
                if not servico and desc and str(desc).strip():
                    grupo = norm(desc)                       # título do grupo (ex.: "1.3 ADMINISTRAÇÃO")
                continue
            n_itens += 1
            ref = f"item {item}" if item else f"linha {r}"
            tabela = norm(g("tabela"))
            # BDI
            ok_cheio = cheio is not None and abs(r2(unit * (1 + cheio)) - ubdi) <= TOL_UNIT
            ok_red = reduzido is not None and abs(r2(unit * (1 + reduzido)) - ubdi) <= TOL_UNIT
            # materiais betuminosos: (1 + BDI reduzido) + ICMS por fora, ex. =ROUND((H64*0.19)+((1+$K$4)*H64),2)
            icms = re.search(r"\*\s*(0?[.,]\d+)\s*\)\s*\+", str(wsf.cell(r, cols["unit_bdi"]).value or ""))
            icms = float(icms[1].replace(",", ".")) if icms else None
            ok_icms = bool(icms and reduzido is not None and abs(r2(unit * (1 + reduzido + icms)) - ubdi) <= TOL_UNIT)
            if ok_icms:
                achar("info", ws.title, ws.cell(r, cols["unit_bdi"]).coordinate,
                      f"{ref}: BDI reduzido + ICMS {icms:.0%} por fora ({desc and str(desc)[:60]})")
                ok_red = True
            if not (ok_cheio or ok_red) and (cheio is not None or reduzido is not None):
                bdi_real = ubdi / unit - 1 if unit else 0
                fb = str(wsf.cell(r, cols["unit_bdi"]).value or "")
                alvo = re.search(r"1\s*\+\s*\$?([A-Z]{1,2})\$?(\d+)", fb)       # a referência dentro de (1+…)
                vazia = alvo and ws[f"{alvo[1]}{alvo[2]}"].value in (None, "")
                achar("erro", ws.title, ws.cell(r, cols["unit_bdi"]).coordinate,
                      f"{ref}: unitário c/ BDI {brl(ubdi)} não bate com {brl(unit)} × (1 + BDI) "
                      f"(BDI aplicado ≈ {bdi_real:.2%})"
                      + (f"; a fórmula usa a célula {alvo[1]}{alvo[2]}, que está vazia nesta aba" if vazia else ""))
            elif ok_red and not ok_cheio and not ok_icms:
                achar("info", ws.title, ws.cell(r, cols["unit_bdi"]).coordinate,
                      f"{ref}: BDI reduzido ({desc and str(desc)[:60]})")
            fator = (1 + reduzido + icms) if ok_icms else (1 + cheio) if ok_cheio else (1 + reduzido) if ok_red \
                else (ubdi / unit if unit else 1)
            it = {"aba": ws.title, "item": str(item or ""), "tabela": tabela,
                          "codigo": str(g("codigo") or "").strip(), "descricao": str(desc or "")[:200],
                          "un": str(g("un") or ""), "dt": num(g("dt")), "quant": q, "unit": unit, "fator": fator,
                          "parcial": parc, "usa_dt": bool((num(g("dt")) or 0) > 0), "linha": r}
            itens.append(it)
            # parcial = (DT ×) quantidade × unitário c/ BDI
            if parc is not None and q is not None:
                dt = num(g("dt"))
                esperado = r2((dt if dt and dt > 0 else 1) * q * ubdi)
                if abs(esperado - parc) <= TOL_PARC:
                    it["usa_dt"] = bool(dt and dt > 0)
                elif abs(r2(q * ubdi) - parc) <= TOL_PARC:
                    it["usa_dt"] = False               # parcial sem DT: a simulação R+1 usa a mesma forma
                else:
                    achar("erro", ws.title, ws.cell(r, cols["parcial"]).coordinate,
                          f"{ref}: parcial {brl(parc)} ≠ quantidade × unitário c/ BDI ({brl(esperado)})")
                soma_grupo += parc
                grupo_aberto = True
            if q is not None and q <= 0:
                achar("atenção", ws.title, ws.cell(r, cols["quant"]).coordinate, f"{ref}: quantidade {q}")
            elif q is not None and abs(q * 100 - round(q * 100)) > 1e-6:
                achar("atenção", ws.title, ws.cell(r, cols["quant"]).coordinate,
                      f"{ref}: quantidade {fmt(q, 6)} com mais de 2 casas decimais; arredonde a 2 casas (ROUND na fórmula)")
            # sem rótulo MEMÓRIA (padrão GERCON), a memória fica na coluna logo depois do TOTAL
            c_mem = cols.get("memoria") or (cols["total"] + 1 if "total" in cols else None)
            mem = str(ws.cell(r, c_mem).value or "").strip() if c_mem else ""
            if "memoria" in cols and not mem:
                achar("atenção", ws.title, ws.cell(r, cols["memoria"]).coordinate,
                      f"{ref}: sem memória de cálculo")
            elif re.match(r"(?i)estimad[oa]\s+(em\s+)?\d+([.,]\d+)?\s*%", mem):
                achar("atenção", ws.title, ws.cell(r, c_mem).coordinate,
                      f"{ref}: quantidade estimada por percentual, sem memória (\"{mem[:60]}\"); peça o cálculo "
                      "ou a justificativa do percentual")
            if "ADMINISTRA" in grupo and "CENTRAL" not in grupo:
                adm_local += parc or 0
            # origem do preço
            orig, caminho = origem_preco(wsf.cell(r, cols["unit"]).value, vinc)
            if "REF" in tabela and orig == "digitado":
                achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                      f"{ref}: preço de {tabela.title()} digitado, sem vínculo com a tabela referencial")
            cod = g("codigo")
            cod_txt = str(cod or "").strip()
            motivo = "composição própria" if tabela.startswith(("COMP", "CP")) or \
                (tabela == "C" and re.fullmatch(r"C\d+", cod_txt)) else "ANP" if "ANP" in tabela \
                else "sem código" if cod_txt in ("", "-") else None
            if motivo == "sem código":
                achar("atenção", ws.title, ws.cell(r, cols["codigo"] if "codigo" in cols else cols["unit"]).coordinate,
                      f"{ref}: item sem código de referência (cotação ou composição própria?); anexe a cotação "
                      "ou a composição")
            if motivo == "ANP" and referencias and cod_txt not in ("", "-"):
                motivo = None                        # conferido com a planilha da ANP da unidade (outra_referencia)
            if motivo:
                sem_ref[motivo] = sem_ref.get(motivo, 0) + (parc or 0)
            if cod not in (None, "-", ""):
                chave = (tabela.split()[0] if tabela else "", str(cod).strip())
                anterior = precos_por_codigo.setdefault(chave, (unit, ws.title, ref))
                if abs(anterior[0] - unit) > TOL:
                    achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                          f"{ref}: código {cod} com unitário {brl(unit)}, mas {brl(anterior[0])} "
                          f"em {anterior[1]} ({anterior[2]})")
                ofic = oficial_do_item(oficiais, tabela, str(cod).strip(), regime)
                if not ofic and referencias and motivo is None:
                    extra, mot, conf = outra_referencia(tabela, cod_txt, str(desc or ""), str(g("un") or ""), unit,
                                                        oficiais, regime, declarados, cache)
                    for nivel, txt in extra:
                        achar(nivel, ws.title, ws.cell(r, cols["unit"]).coordinate, f"{ref}: {txt}")
                    if mot:
                        sem_ref[mot] = sem_ref.get(mot, 0) + (parc or 0)
                    comparados += conf
                if ofic:
                    comparados += 1
                    preco_of, desc_of, un_of = ofic[0][:3]
                    com_bdi = ofic[0][3] if len(ofic[0]) > 3 else None
                    if com_bdi and abs(round(com_bdi, 2) - unit) <= TOL:
                        achar("erro", ws.title, ws.cell(r, cols["unit"]).coordinate,
                              f"{ref}: GOINFRA {cod} {brl(unit)} é o preço da GOINFRA COM BDI ({ofic[0][4]:.2%}); "
                              f"a planilha aplica o BDI de novo (custo sem BDI ≈ {brl(round(preco_of, 2))})")
                    elif com_bdi and abs(round(preco_of, 2) - unit) <= 0.02 + 0.001 * unit:
                        pass                         # custo sem BDI recalculado do preço arredondado: diferença de centavos
                    elif abs(round(preco_of, 2) - unit) > TOL:
                        ref_of = round(preco_of, 2)
                        dif = (unit - ref_of) / ref_of if ref_of else 0
                        achar("erro", ws.title, ws.cell(r, cols["unit"]).coordinate,
                              f"{ref}: {ofic[1]} {cod} {brl(unit)} na planilha, {brl(ref_of)} na tabela "
                              f"oficial ({ofic[2]}, {regime}, GO): {pct(abs(dif))} {'acima' if dif > 0 else 'abaixo'} "
                              "da referência" + (" (IN 004/2026-SEMAD, art. 23, § 1º: preço unitário limitado "
                                                 "à mediana do item no SINAPI ou SICRO)"
                                                 if dif > 0 and ofic[1] in ("SINAPI", "SICRO") else "")
                              + ("; confira se a cópia da tabela na biblioteca da unidade é de GO "
                                                 "e do mês declarado" if "INS" in tabela else ""))
                        if ref_of and unit < 0.7 * ref_of:
                            achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                                  f"{ref}: possível inexequibilidade: {brl(unit)} é {pct(unit / ref_of)} da referência "
                                  f"{brl(ref_of)} (abaixo de 70 %); peça a demonstração do preço")
                if precos_referencia:
                    oficial = precos_referencia(chave[0], chave[1])
                    if oficial is not None and abs(oficial - unit) > TOL:
                        achar("erro", ws.title, ws.cell(r, cols["unit"]).coordinate,
                              f"{ref}: {chave[0]} {cod} {brl(unit)} na planilha, {brl(oficial)} na tabela oficial")
        totais_abas[ws.title] = round(total_aba + soma_totais + soma_grupo, 2)   # aba sem linha de total (agy C5)

    # vínculos: data-base das tabelas usadas × declarada
    usados = {}
    for caminho in vinc.values():
        f, m = fonte_e_mes(caminho)
        if f and m:
            usados.setdefault(f, set()).add(m)
    for f, meses in usados.items():
        if len(meses) > 1:
            achar("atenção", "vínculos", "", f"{f}: tabelas de meses diferentes vinculadas ({', '.join(sorted(meses))})")
        dec = declarados.get(f)
        if dec and not (meses & dec):
            achar("erro", "vínculos", "", f"{f}: declarada {', '.join(sorted(dec))}, mas a tabela vinculada é de "
                                          f"{', '.join(sorted(meses))}")
    for caminho in vinc.values():
        if caminho.startswith("file://") or not fonte_e_mes(caminho)[0]:
            achar("atenção", "vínculos", "", f"vínculo com arquivo fora da biblioteca de tabelas: {caminho[-90:]}")

    # RESUMO: cada linha que puxa o total de uma aba confere com o total lido nela; total geral = soma das linhas
    resumo = {}
    aba_resumo = next((n for n in wv.sheetnames if n.upper() == "RESUMO"), None)
    if not abas:
        achar("erro", "", "", "nenhuma aba com cabeçalho ITEM/UNITÁRIO reconhecido")
    if aba_resumo:
        ws, wsf = wv[aba_resumo], wf[aba_resumo]
        linhas_ref = []
        for linha in wsf.iter_rows():
            for cel in linha:
                m = re.match(r"^=\+?'?([^'!]+)'?!(\$?[A-Z]+\$?\d+)$", str(cel.value or ""))
                if m and m[1] in wv.sheetnames:
                    linhas_ref.append((cel.coordinate, m[1], num(ws[cel.coordinate].value),
                                       m[2].replace("$", "").upper()))
                if "TOTAL GERAL" in norm(ws[cel.coordinate].value) and "total_geral" not in resumo:
                    for c in range(cel.column + 1, min(ws.max_column, cel.column + 6) + 1):
                        v = num(ws.cell(cel.row, c).value)
                        if v and v > 1:
                            resumo["total_geral"] = v
                            resumo["coluna"] = ws.cell(cel.row, c).column_letter
                            break
        col_total = resumo.get("coluna")
        linhas_ref = [x for x in linhas_ref if col_total is None or re.match(r"[A-Z]+", x[0])[0] == col_total]
        vistas_cel, vistas_tot = {}, {}
        for coord, aba, v, ref_norm in linhas_ref:
            if v is None and ws[coord].value is None:
                achar("atenção", "RESUMO", coord, f"fórmula sem resultado para o total da aba {aba}")
            if aba in totais_abas and v is not None and totais_abas[aba] is not None and abs(totais_abas[aba] - v) > 0.05:
                achar("erro", "RESUMO", coord, f"puxa {brl(v)} da aba {aba}, mas o total lido nela é "
                                               f"{brl(totais_abas[aba])}")
            # 2026-12-22 (auditoria): detecta referência repetida e total de aba duplicado no RESUMO.
            chave_cel = (aba, ref_norm)
            if chave_cel in vistas_cel:
                achar("erro", "RESUMO", coord, f"referência repetida à célula {aba}!{ref_norm} "
                                               f"(já puxada em {vistas_cel[chave_cel]}): contagem em dobro")
            else:
                vistas_cel[chave_cel] = coord
                if (aba in totais_abas and v is not None and totais_abas[aba] is not None
                        and abs(totais_abas[aba] - v) <= 0.05):
                    if aba in vistas_tot:
                        achar("erro", "RESUMO", coord, f"total da aba {aba} puxado mais de uma vez "
                                                       f"(já puxado em {vistas_tot[aba]}): contagem em dobro")
                    else:
                        vistas_tot[aba] = coord
        if linhas_ref or resumo.get("total_geral"):
            ref_abas = {a for _, a, _, _ in linhas_ref}
            for nome, tot in totais_abas.items():
                if tot and tot > 0.05 and nome not in ref_abas:
                    achar("erro", "RESUMO", "", f"aba {nome} tem total {brl(tot)}, mas não é puxada no RESUMO")
        soma = round(sum(v for _, _, v, _ in linhas_ref if v), 2)
        resumo["soma_linhas"] = soma
        if resumo.get("total_geral") and soma and abs(resumo["total_geral"] - soma) > 0.05:
            achar("erro", "RESUMO", "", f"total geral {brl(resumo['total_geral'])} ≠ soma das linhas do "
                                        f"resumo {brl(soma)}")
    for f, ult in (ultimas or {}).items():          # tabela mais nova que a da planilha → revisão R+1
        dec = declarados.get(f)
        if dec and ult and max(dec) < ult:
            achar("atenção", "data-base", "", f"{f} {ult} já publicado; a planilha usa {', '.join(sorted(dec))} "
                                              f"(atualização de data-base gera a revisão seguinte)")
        elif dec and ult and ult < max(dec):
            achar("info", "data-base", "", f"{f} na biblioteca ({ult}) está anterior à declarada na planilha "
                                           f"({', '.join(sorted(dec))}); simulação R+1 mantém o preço atual")
    total_itens = sum(it["parcial"] or 0 for it in itens)
    valor_sem = sum(sem_ref.values())
    cobertura = {"total": round(total_itens, 2), "sem_referencia": round(valor_sem, 2),
                 "pct_sem_referencia": valor_sem / total_itens if total_itens else 0,
                 "por_motivo": {k: round(v, 2) for k, v in sorted(sem_ref.items(), key=lambda x: -x[1])}}
    if valor_sem:
        achar("info", "cobertura", "", f"{brl(valor_sem)} ({pct(cobertura['pct_sem_referencia'])} do valor dos itens) "
              "sem preço de referência para conferir: " + "; ".join(f"{k} {brl(v)}" for k, v in
                                                                   cobertura["por_motivo"].items()))
    tcu = conferir_tcu(bdis_lidos, tipo_obra_txt, adm_local, total_itens, regime)
    if referencias and meses_db:                     # BDI adotado pela unidade (sem a pasta dela, nada)
        import sei_bdi
        tipo_bdi = "civil" if tcu["tipo_obra"] == "construção de edifícios" else "infra"
        tcu["achados"] += sei_bdi.conferir_bdi(bdis_lidos, regime, tipo_bdi, max(meses_db.values()))
    for a in tcu["achados"]:
        achar(a[0], "BDI e administração local", "", a[1])
    erradas = {(a["aba"], int(re.sub(r"\D", "", a["celula"]))) for a in achados if a["nivel"] == "erro"
               and re.search(r"\d", a["celula"] or "")}
    abc, acum = [], 0.0
    if total_itens > 0:
        for it in sorted((i for i in itens if i["parcial"]), key=lambda i: -i["parcial"]):
            if acum >= 0.8 * total_itens:
                break
            acum += it["parcial"]
            abc.append({"aba": it["aba"], "item": it["item"], "codigo": it["codigo"], "descricao": it["descricao"][:80],
                        "parcial": it["parcial"], "pct": it["parcial"] / total_itens, "acumulado": acum / total_itens,
                        "erro": (it["aba"], it["linha"]) in erradas})
    elif any(i["parcial"] for i in itens):
        achar("atenção", "curva ABC", "", f"curva ABC não calculada: soma dos parciais é {brl(total_itens)} "
                                          "(não positiva)")
    if referencias:
        sem = [f for f in ("SINAPI", "SICRO", "GOINFRA") if f in declarados and not oficiais.get(f)]
        if sem:
            achar("info", "tabelas", "", "sem a tabela oficial do mês declarado para comparar preços: " + ", ".join(sem))
    ordem = {"erro": 0, "atenção": 1}                     # o robô guarda só os 40 primeiros: o que pesa vem antes
    achados.sort(key=lambda a: -1 if a["aba"] in ("cobertura", "BDI e administração local") else ordem.get(a["nivel"], 2))
    return {"arquivo": str(arquivo), "regime": regime, "comparados": comparados, "cobertura": cobertura, "tcu": tcu,
            "abc": abc, "abas": abas, "lista": itens, "itens": n_itens, "achados": achados,
            "data_base_texto": texto_db, "declarados": {k: sorted(v) for k, v in declarados.items()},
            "vinculados": {k: sorted(v) for k, v in usados.items()}, "totais_abas": totais_abas, "resumo": resumo}


# Acórdão TCU 2.622/2013 – Plenário (normas/gercon/acordao_tcu_2622_2013_bdi.txt): 1º quartil, médio, 3º quartil
TCU_BDI = {"construção de edifícios": (20.34, 22.12, 25.00),
           "construção de rodovias e ferrovias": (19.60, 20.97, 24.23),
           "redes de abastecimento de água, coleta de esgoto e correlatas": (20.76, 24.18, 26.44),
           "estações e redes de distribuição de energia elétrica": (24.00, 25.84, 27.86),
           "obras portuárias, marítimas e fluviais": (22.80, 27.48, 30.95)}            # Quadro 13
TCU_BDI_DIFERENCIADO = (11.10, 14.02, 16.80)                                          # Quadro 17 (materiais e equipamentos)
TCU_ADM_LOCAL = {"construção de edifícios": (3.49, 6.23, 8.87),
                 "construção de rodovias e ferrovias": (1.98, 6.99, 10.68),
                 "redes de abastecimento de água, coleta de esgoto e correlatas": (4.13, 7.64, 10.89),
                 "estações e redes de distribuição de energia elétrica": (1.85, 5.05, 7.45),
                 "obras portuárias, marítimas e fluviais": (6.23, 7.48, 9.09)}        # Quadro 6 (% do custo direto)


def tipo_de_obra(txt):
    """Tipo de obra do Acórdão 2.622/2013 pelo "SERVIÇO:" do RESUMO. Pavimentação, terraplenagem e drenagem urbana
    entram como rodovias (o padrão da GERCON)."""
    t = _sem_acento(txt)
    if re.search(r"EDIFIC|PREDIO|ESCOLA|CMEI|CRECHE|UNIDADE DE SAUDE|REFORMA E AMPLIA", t):
        return "construção de edifícios"
    if re.search(r"ESGOTO|ABASTECIMENTO DE AGUA|ADUTORA", t):
        return "redes de abastecimento de água, coleta de esgoto e correlatas"
    if re.search(r"ENERGIA|ILUMINACAO", t):
        return "estações e redes de distribuição de energia elétrica"
    if re.search(r"PORTU|MARITIM|FLUVIA", t):
        return "obras portuárias, marítimas e fluviais"
    return "construção de rodovias e ferrovias"


def conferir_tcu(bdis_lidos, tipo_txt, adm_local, total, regime):
    """BDI (cheio e reduzido) e administração local × faixas (1º–3º quartil) do Acórdão TCU 2.622/2013.
    Fora da faixa = atenção com a faixa citada (o TCU admite fora dela com justificativa)."""
    tipo = tipo_de_obra(tipo_txt)
    achados = []
    nota = ("; a faixa do TCU não inclui a CPRB (contribuição previdenciária sobre a receita bruta), que entra no BDI "
            "desonerado" if regime == "desonerado" else "")
    cheios = sorted({c for c, _ in bdis_lidos if c is not None})
    reduzidos = sorted({r for _, r in bdis_lidos if r is not None})
    for nome, valores, faixa, quadro in (("BDI", cheios, TCU_BDI[tipo], f"Quadro 13, {tipo}"),
                                         ("BDI reduzido (diferenciado)", reduzidos, TCU_BDI_DIFERENCIADO,
                                          "Quadro 17, materiais e equipamentos")):
        for v in valores:
            p = v * 100
            if not faixa[0] - 0.005 <= p <= faixa[2] + 0.005:
                achados.append(("atenção", f"{nome} {f2(p)} % {'acima' if p > faixa[2] else 'abaixo'} da faixa do "
                                f"Acórdão TCU 2.622/2013 ({quadro}): {f2(faixa[0])} % a {f2(faixa[2])} %, médio "
                                f"{f2(faixa[1])} %{nota}. Peça a justificativa ou ajuste a aba BDI"))
    al = TCU_ADM_LOCAL[tipo]
    p_al = adm_local / total * 100 if total else 0
    if adm_local and not al[0] <= p_al <= al[2]:
        achados.append(("atenção", f"administração local {f2(p_al)} % do custo {'acima' if p_al > al[2] else 'abaixo'} "
                        f"da faixa do Acórdão TCU 2.622/2013 (Quadro 6, {tipo}): {f2(al[0])} % a {f2(al[2])} %. "
                        "Confira o efetivo e o prazo da administração"))
    return {"tipo_obra": tipo, "bdi": cheios, "bdi_reduzido": reduzidos, "adm_local": round(adm_local, 2),
            "pct_adm_local": p_al / 100, "achados": achados}


def fonte_da_tabela(tabela):
    """Fonte oficial pela coluna TABELA ("SINAPI REF.", "DNIT", "AGETOP"…; nas planilhas de obra civil, a letra
    S = SINAPI e G = GOINFRA), ou None."""
    t = norm(tabela)
    return "SINAPI" if t.startswith("SINAPI") or t == "S" else "SICRO" if t.startswith(("SICRO", "DNIT")) else \
        "GOINFRA" if t.startswith(("GOINFRA", "AGETOP")) or t == "G" else None


def _tipos_fonte(fonte, t, regime, idx, categoria=None):
    if fonte == "SINAPI":
        tipos = ["insumo"] if "INS" in t else ["composicao", "insumo"] if t == "S" else ["composicao"]
    elif fonte == "SICRO":
        tipos = ["composicao", "material", "mao_de_obra", "equipamento"]
        if regime == "desonerado" and not idx.get("_composicao_desonerada"):
            tipos.remove("composicao")       # índice antigo copiava a composição onerada no desonerado
    else:                                    # GOINFRA MO. / INS. / EQ. / REF. (serviço)
        tipos = ["mao_de_obra"] if "MO" in t.split() or "MO." in t else ["material"] if "INS" in t or "MAT" in t \
            else ["equipamento"] if "EQ" in t else ["servico", "material", "mao_de_obra", "equipamento"]
    return [tipo for tipo in tipos if tipo == categoria] if categoria is not None else tipos


def oficial_do_item(oficiais, tabela, cod, regime, categoria=None):
    """([preço, descrição, unidade], fonte, mês) da tabela oficial para o item, ou None.
    TABELA da planilha: "SINAPI REF." (composição), "SINAPI INS." (insumo), "SICRO REF.", "SICRO MO.", "SICRO EQ."…"""
    t = norm(tabela)
    fonte = fonte_da_tabela(t)
    idx = oficiais.get(fonte) if fonte else None
    if not idx:
        return None
    por_regime = idx.get(regime) or {}
    if fonte == "SICRO" and str(cod).isdigit():
        cod = str(cod).zfill(7)              # a planilha lê 0407819 como número (407819)
    for tipo in _tipos_fonte(fonte, t, regime, idx, categoria):
        v = (por_regime.get(tipo) or {}).get(cod)
        # 2026-12-22 (auditoria): preço não positivo (ex.: item sem preço em GO no SINAPI) é indisponível.
        if v and isinstance(v[0], (int, float)) and not isinstance(v[0], bool) and v[0] > 0:
            bdis = (idx.get("_bdi_servico") or {}).get(cod, idx.get("_bdi"))    # projetos/civil: BDI do ramo
            bdi = (bdis or {}).get(regime) if tipo == "servico" else None
            if bdi:                          # serviço GOINFRA vem com BDI: compara o custo sem BDI
                return [round(v[0] / (1 + bdi), 4), v[1], v[2], v[0], bdi], fonte, idx.get("_mes", "")
            return v, fonte, idx.get("_mes", "")
    return None


def sem_referencia_desonerada(oficiais, tabela, cod):
    """Composição SICRO que só tem o preço onerado: no desonerado não há com o que comparar."""
    return bool(norm(tabela).startswith(("SICRO", "DNIT")) and not oficial_do_item(oficiais, tabela, cod, "desonerado")
                and oficial_do_item(oficiais, tabela, cod, "onerado"))


def _mm(mes):
    return f"{mes[5:]}/{mes[:4]}" if mes else "?"


def outra_referencia(tabela, cod, desc, un, unit, oficiais, regime, declarados, cache):
    """Item que a tabela oficial do mês não confere: tabela SEINFRA reprecificada na data-base, ligante pela
    planilha da ANP da unidade, SICRO desonerado calculado pelo robô; senão, o motivo de ficar sem referência.
    declarados = {fonte: {AAAA-MM}}. Devolve ([(nível, texto)], motivo para a cobertura ou None, 1 se conferido)."""
    t = norm(tabela)
    meses = {f: max(ms) for f, ms in declarados.items() if ms}
    if t in ("C", "SEINFRA") and re.fullmatch(r"\d{2}-\d{3}|ADM-\d+", cod):
        import sei_seinfra
        ms = {f: meses[f] for f in ("SINAPI", "GOINFRA") if meses.get(f)}
        if not ms:
            return [], "tabela SEINFRA sem data-base SINAPI ou GOINFRA declarada", 0
        refs = {b: sei_seinfra.reprecificar(cod, ms, regime, b) for b in ("SINAPI", "GOINFRA")}
        ed = next((r["edicao"] for r in refs.values() if r), None)
        if not ed:
            return [], "código não existe na tabela SEINFRA vigente" if sei_seinfra.indexado(max(ms.values())) \
                else "tabela SEINFRA ainda não indexada pelo robô", 0
        datas = ", ".join(f"{f} {_mm(m)}" for f, m in ms.items())
        casou = [b for b, r in refs.items() if r and r["total"] is not None and abs(r["total"] - unit) <= TOL]
        if casou:
            return [("info", f"SEINFRA {cod} {brl(unit)} confere com a composição da tabela SEINFRA de {_mm(ed)} "
                             f"recalculada com os preços da data-base ({datas}), na base {casou[0]}")], None, 1
        partes = [f"base {b}: " + (brl(r["total"]) if r and r["total"] is not None else "sem preço")
                  for b, r in refs.items()]
        alertas = sorted({a for r in refs.values() if r for a in r["alertas"]})[:3]
        return [("info", f"SEINFRA {cod} {brl(unit)} na planilha; composição da tabela SEINFRA de {_mm(ed)} "
                         f"recalculada com os preços da data-base ({datas}): " + "; ".join(partes)
                         + ". Só informação: confira a composição usada"
                         + (". Atenção: " + "; ".join(alertas) if alertas else ""))], \
            "tabela SEINFRA (não casou com a composição recalculada)", 0
    if "ANP" in t:
        mes = meses.get("ANP") or max(meses.values(), default=None)
        if not re.fullmatch(r"MB \d+", cod) or not mes:
            return [], "ANP", 0
        import sei_ligante
        if "anp" not in cache:
            cache["anp"] = sei_ligante.precos(mes) or {}
        lig = cache["anp"]
        r = lig.get(cod)
        if not r:
            return [], "ANP", 0
        if sei_ligante._chave(r["produto"]) not in sei_ligante._chave(desc):
            return [("atenção", f"ANP {cod}: na planilha da ANP de {_mm(lig.get('_edicao'))} o código {cod} é "
                                f"{r['produto']}, mas o item é \"{desc[:60]}\"; a numeração MB muda entre "
                                "edições: "
                                "confira o código e a edição")], "ANP", 0
        fator_un = sei_ligante.fator_unidade_kg(un)
        if fator_un is None:
            return [("atenção", f"ANP {cod}: unidade \"{un}\" desconhecida na planilha; conferir preço por kg")], \
                "ANP", 0
        esperado = r2(r["preco_kg"] * fator_un)
        if abs(esperado - unit) <= TOL:
            return [], None, 1
        return [("atenção", f"ANP {cod} {brl(unit)} na planilha × {brl(esperado)} na planilha da ANP da unidade "
                            f"({r['origem']})" + (f". {lig['_aviso']}" if lig.get("_aviso") else ""))], None, 1
    if regime == "desonerado" and sem_referencia_desonerada(oficiais, tabela, cod):
        import sei_composicoes
        v, alertas = sei_composicoes.sicro_desonerado(oficiais["SICRO"].get("_mes", ""), cod)
        if v is None:
            return [], "sem referência desonerada (SICRO)", 0
        alertas = [a for a in alertas if a != sei_composicoes.CALCULADO]
        if abs(v - unit) <= TOL and not alertas:
            return [], None, 0
        return [("info", f"SICRO {cod} {brl(unit)} na planilha; {brl(v)} no custo desonerado calculado pelo robô "
                         "(o DNIT não publica a composição desonerada). Só informação: a planilha desonerada da "
                         "unidade usa outro método"
                         + (". Atenção: " + "; ".join(alertas) if alertas else ""))], None, 0
    fonte = fonte_da_tabela(t)
    if not fonte:
        return [], f"tabela {(t.split() or ['sem nome'])[0]} não está na biblioteca do robô", 0
    if oficiais.get(fonte):
        cod_n = str(cod).zfill(7) if fonte == "SICRO" and str(cod).isdigit() else cod
        por_reg = oficiais[fonte].get(regime) or {}
        if any(cod_n in (por_reg.get(tp) or {}) for tp in _tipos_fonte(fonte, t, regime, oficiais[fonte])):
            return [], f"código sem preço em GO na tabela {fonte} de {_mm(oficiais[fonte].get('_mes'))}", 0
        return [], f"código não existe na tabela {fonte} de {_mm(oficiais[fonte].get('_mes'))}", 0
    if len(declarados.get(fonte) or ()) > 1:
        return [], (f"mais de um mês declarado para o {fonte} "
                    f"({', '.join(_mm(m) for m in sorted(declarados[fonte]))})"), 0
    return [], f"sem a tabela {fonte} do mês declarado", 0


def simular_revisao(res, novos, saida=None):
    """📈 Revisão R+1 (atualização de data-base): reprecifica os itens SINAPI/SICRO/GOINFRA pela tabela nova
    (novos = {"SINAPI": índice com _mes, "SICRO": …, "GOINFRA": …}), mantendo quantidade, BDI e ICMS de cada item.
    Composições próprias, ANP, cotações e o que não tem tabela nova, preço ou quantidade ficam com o preço atual ("não atualizado").
    Devolve {"total_atual", "total_novo", "atualizados", "mantidos", "itens"}; com saida, grava o comparativo .xlsx."""
    linhas, tot_a, tot_n, atual, mantido = [], 0.0, 0.0, 0, 0
    for it in res.get("lista", []):
        if it["parcial"] is None:
            continue
        ofic = oficial_do_item(novos, it["tabela"], it["codigo"], res.get("regime", "onerado")) if it["codigo"] else None
        if ofic and not (it["quant"] and ofic[0][0] and ofic[0][0] > 0):
            ofic = None                      # sem quantidade ou sem preço na tabela: mantém o parcial, não zera
        novo_unit = r2(ofic[0][0]) if ofic else it["unit"]       # GOINFRA serviço: já sem BDI
        mult = (it["dt"] if it.get("usa_dt", True) and it["dt"] and it["dt"] > 0 else 1) * (it["quant"] or 0)
        novo_parc = r2(mult * r2(novo_unit * it["fator"])) if ofic else it["parcial"]
        atual += bool(ofic)
        mantido += not ofic
        tot_a += it["parcial"]
        tot_n += novo_parc
        linhas.append({**it, "fonte_nova": f"{ofic[1]} {ofic[2]}" if ofic else "não atualizado",
                       "unit_novo": novo_unit, "parcial_novo": novo_parc, "variacao": novo_parc - it["parcial"]})
    r = {"total_atual": round(tot_a, 2), "total_novo": round(tot_n, 2), "atualizados": atual, "mantidos": mantido,
         "itens": linhas}
    if saida:
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Comparativo R+1"
        ws.append(["Aba", "Item", "Tabela", "Código", "Descrição", "Un", "Quant.", "Unitário atual", "Unitário novo",
                   "Fator BDI", "Parcial atual", "Parcial novo", "Variação", "Fonte nova"])
        for l in linhas:
            ws.append([l["aba"], l["item"], l["tabela"], l["codigo"], l["descricao"], l["un"], l["quant"], l["unit"],
                       l["unit_novo"], round(l["fator"], 4), l["parcial"], l["parcial_novo"], round(l["variacao"], 2),
                       l["fonte_nova"]])
        ws.append([])
        ws.append(["", "", "", "", "TOTAL (itens das abas de serviço, com BDI)", "", "", "", "", "", r["total_atual"],
                   r["total_novo"], round(r["total_novo"] - r["total_atual"], 2)])
        # 2026-12-22 (auditoria): descrições/textos externos não devem virar fórmula ao abrir a planilha.
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.data_type == "f":
                    c.data_type = "s"
        wb.save(saida)
    return r


def novos_para_revisao(res, referencias, ultimas):
    """Índices da última edição de cada fonte, se alguma for mais nova que a data-base declarada na planilha
    ({} se nada mudou). A fonte sem edição nova entra com a atual (preço igual), para não virar "não atualizado"."""
    novos, mudou = {}, False
    for f in ("SINAPI", "SICRO", "GOINFRA"):
        ult = (ultimas or {}).get(f)
        dec = (res.get("declarados") or {}).get(f)
        # 2026-12-22 (auditoria): nunca retroceder uma fonte cuja biblioteca esteja anterior à declarada.
        if not ult or not dec or not referencias or ult < max(dec):
            continue
        idx = referencias(f, ult)
        if idx:
            novos[f] = idx
            mudou = mudou or max(dec) < ult
    return novos if mudou else {}


def texto_revisao(r, meses):
    var = r["total_novo"] - r["total_atual"]
    pct = var / r["total_atual"] if r["total_atual"] else 0
    maiores = sorted(r["itens"], key=lambda l: -abs(l["variacao"]))[:8]
    h = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    linhas = [f"📊 <b>Simulação da revisão (data-base nova: {h(meses)})</b>", "",
              f"🔄 Itens reprecificados: {r['atualizados']}",
              f"📌 Mantidos (composição própria, ANP, cotação, sem tabela nova, sem preço ou sem quantidade): {r['mantidos']}",
              f"💰 Abas de serviço: {brl(r['total_atual'])} → <b>{brl(r['total_novo'])}</b> ({'+' if var >= 0 else ''}"
              f"{brl(var)}, {pct:+.2%})", "", "📈 <b>Maiores variações:</b>", ""]
    linhas += [f"• {h(l['aba'])} {h(l['item'])} {h(l['codigo'])}: {brl(l['unit'])} → {brl(l['unit_novo'])} "
               f"({'+' if l['variacao'] >= 0 else ''}{brl(l['variacao'])})" for l in maiores if l["variacao"]]
    linhas.append("\n<i>Os itens mantidos precisam ser atualizados à mão (composições próprias seguem os insumos; "
                  "ANP e o que ficou sem tabela nova, pela biblioteca 40_Tabelas Atuais). É simulação: a revisão oficial é a planilha "
                  "da unidade com os vínculos apontados para a pasta do mês novo.</i>")
    return "\n".join(linhas)


def referencias_padrao():
    """(referencias, ultimas) a partir da biblioteca do robô (sei_tabelas). Mês sem índice: lido da pasta de
    tabelas da unidade (sei_tabelas_unidade.garantir, pode levar minutos); o SINAPI que nem lá estiver é baixado da
    Caixa. Sem a biblioteca, (None, None)."""
    try:
        import sei_tabelas as T
        import sei_tabelas_unidade as TU
    except Exception:
        return None, None
    def da_unidade(fonte, mes):
        motivo = TU.MOTIVO.get((fonte, mes))           # já tentada neste processo do robô
        # não converteu ou não leu: não repete; "a pasta não tem a edição" pode mudar e é tentado de novo
        if motivo and not motivo.startswith("As pastas de tabelas não têm"):
            return None
        try:
            return TU.garantir(fonte, mes)
        except Exception:
            return None

    def referencias(fonte, mes):
        try:
            if fonte == "SINAPI":
                d = T.indice(fonte, mes) or da_unidade(fonte, mes) or T.garantir_sinapi(mes)
            elif fonte == "GOINFRA":
                for f in ("GOINFRA_INFRA", "GOINFRA_PROJETOS", "GOINFRA_CIVIS"):
                    T.indice(f, mes) or da_unidade(f, mes)
                d = T.indice_goinfra(mes)
            else:
                d = T.indice(fonte, mes) or da_unidade(fonte, mes)
        except Exception:
            d = None
        return {**d, "_mes": mes} if d else None
    try:
        man = json.loads((T.DL / "manifest.json").read_text(encoding="utf-8"))
        ultimas = {"SINAPI": T.edicao_atual(man, "sinapi"), "SICRO": (T.edicao_atual(man, "sicro") or {}).get("obras"),
                   "GOINFRA": (T.edicao_atual(man, "goinfra") or {}).get("infra")}
    except Exception:
        ultimas = None
    return referencias, ultimas


def brl(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt(v, casas=2):
    """1573.14372 → '1.573,14372' (sem zeros à direita)."""
    t = f"{v:,.{casas}f}".rstrip("0").rstrip(".")
    return t.replace(",", "X").replace(".", ",").replace("X", ".")


def f2(v):
    return f"{v:.2f}".replace(".", ",")


def pct(x):
    return f"{x * 100:.2f} %".replace(".", ",")


def texto(res, limite=25):
    """Relatório curto (HTML do Telegram)."""
    h = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    erros = [a for a in res["achados"] if a["nivel"] == "erro"]
    atenc = [a for a in res["achados"] if a["nivel"] == "atenção"]
    red = sum(1 for a in res["achados"] if a["nivel"] == "info" and "BDI reduzido" in a["texto"])
    linhas = ["💰 <b>Conferência da planilha</b>", "",
              f"📄 {h(Path(res['arquivo']).name)}",
              f"📋 {res['itens']} itens em {len(res['abas'])} abas ({h(', '.join(res['abas']))})"]
    if res["resumo"].get("total_geral"):
        linhas.append(f"💰 Total geral: <b>{brl(res['resumo']['total_geral'])}</b>")
    if res["data_base_texto"]:
        linhas.append(f"📅 Data-base declarada: <i>{h(res['data_base_texto'])}</i>")
    if res["vinculados"]:
        linhas += ["", "🔗 <b>Tabelas vinculadas</b>", ""]
        for f, m in res["vinculados"].items():
            linhas.append(f"• {h(f)}: {h(', '.join(m))}")
    if res.get("comparados"):
        linhas.append(f"🔎 Preços conferidos com a tabela oficial do mês declarado ({h(res.get('regime'))}): {res['comparados']}")
    cob = res.get("cobertura") or {}
    if cob.get("sem_referencia"):
        linhas += ["", f"ℹ️ Sem preço de referência para conferir: <b>{brl(cob['sem_referencia'])}</b> "
                       f"({pct(cob['pct_sem_referencia'])} do valor dos itens)"]
        for k, v in cob["por_motivo"].items():
            linhas.append(f"• {h(k)}: {brl(v)}")
    linhas += ["",
               f"{'❌' if erros else '✅'} <b>{len(erros)}</b> {'erro' if len(erros) == 1 else 'erros'}",
               f"{'⚠️' if atenc else '✅'} <b>{len(atenc)}</b> {'ponto' if len(atenc) == 1 else 'pontos'} de atenção"]
    if red:
        linhas.append(f"ℹ️ {red} {'item' if red == 1 else 'itens'} com BDI reduzido")
    if erros or atenc:
        linhas.append("")
    for a in (erros + atenc)[:limite]:
        linhas.append(f"{'❌' if a['nivel'] == 'erro' else '⚠️'} {h(a['aba'])}"
                      + (f" {h(a['celula'])}" if a["celula"] else "") + f": {h(a['texto'])}")
    if len(erros) + len(atenc) > limite:
        linhas.append(f"… e mais {len(erros) + len(atenc) - limite} (no relatório completo)")
    abc = res.get("abc") or []
    if abc:
        com_erro = sum(1 for x in abc if x["erro"])
        linhas += ["", "📊 <b>Curva ABC, faixa A</b>", "",
                   f"📋 {plural_itens(len(abc))} somam {pct(abc[-1]['acumulado'])} do valor",
                   (f"❌ {com_erro} com erro" if com_erro else "✅ Nenhum com erro"), ""]
        for x in abc[:max(limite // 2, 10)]:
            linhas.append(f"{'❌' if x['erro'] else '•'} {h(x['aba'].strip())} {h(x['item'])} {h(x['codigo'])} "
                          f"{h(x['descricao'][:50])}: {brl(x['parcial'])} ({pct(x['pct'])})")
        if len(abc) > max(limite // 2, 10):
            linhas.append(f"… e mais {len(abc) - max(limite // 2, 10)} da faixa A (no relatório completo)")
    return "\n".join(linhas)


def plural_itens(n):
    return f"{n} {'item' if n == 1 else 'itens'}"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    ref, ult = referencias_padrao()
    r = conferir(sys.argv[1], referencias=ref, ultimas=ult)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=list) if "--json" in sys.argv else texto(r, 200))


def exportar_pdf(xlsx, saida):
    """Pasta de trabalho → PDF (todas as abas com área de impressão) pelo LibreOffice, perfil próprio, nice 19."""
    from sei_conversao_orcamento import exportar_pdf as converter
    return converter(xlsx, saida, executar=rodar_em_grupo)
