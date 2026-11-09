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
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import unquote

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
    """Arredonda a 2 casas como o ROUND do Excel (meio para cima), sem o erro de binário do round()."""
    return float(Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP))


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
    perfil = Path(pasta) / ".lo_perfil"              # perfil próprio: outro soffice (rotina) não trava este
    subprocess.run(["soffice", f"-env:UserInstallation=file://{perfil}", "--headless", "--convert-to", "xlsx",
                    "--outdir", str(pasta), str(arq)], capture_output=True, timeout=600)
    novo = Path(pasta) / (arq.stem + ".xlsx")
    if not novo.exists():
        raise RuntimeError(f"o LibreOffice não converteu {arq.name}")
    return novo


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
MES_PAT = r"(?:" + "|".join(MES_ABREV) + r")[A-Z]*\W*(?:20\d\d|\d\d)\b"      # nome/abreviação + ano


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
                prox = num(ws.cell(cel.row, cel.column + 1).value)
                if prox is not None:
                    if "REDUZ" in v:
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

    declarados = {}
    texto_db, texto_regime, fontes_sem_mes = "", "", []
    abas, n_itens, totais_abas = [], 0, {}
    precos_por_codigo = {}
    itens = []                                            # para a simulação da revisão (R+1)
    for ws in wv.worksheets:
        # data-base declarada: linha "DATABASE:"/"DATA BASE:" e o quadro TABELAS REFERENCIAIS (fonte | mês)
        for linha in ws.iter_rows(min_row=1, max_row=12):
            for cel in linha:
                v = norm(cel.value)
                if re.match(r"DATA ?BASE", v) and not texto_db:
                    texto_db = str(cel.value)
                f = next((FONTES[k] for k in FONTES if v.startswith(k)), None)
                if f and len(v) <= 15:
                    m = mes_declarado(ws.cell(cel.row, cel.column + 1).value)
                    if m:
                        declarados.setdefault(f, set()).add(m)
                    elif ws.cell(cel.row, cel.column + 1).value not in (None, ""):
                        fontes_sem_mes.append(f)
                if "RESUMO" in ws.title.upper() or "BDI" in ws.title.upper():
                    texto_regime += " " + v
    # data-base pelo texto "DATABASE: SICRO - JULHO/2026 / SINAPI - AGOSTO/2026" quando não há quadro
    for f, ms in declarados_do_texto(texto_db).items():
        declarados.setdefault(f, set()).update(ms)
    if not declarados and (fontes_sem_mes or texto_db):
        achar("atenção", "data-base", "", "data-base não interpretada (esperado 'AGOSTO/2026', 'ago/26', '08/2026' ou '2026-08')")
    tx_regime = norm(Path(arquivo).stem + " " + texto_db + " " + texto_regime)
    regime = "desonerado" if re.search(r"DESONERAD|_DES\b|\bDES\b", tx_regime) \
        and not re.search(r"N[ÃA]O[ _-]?DESONERAD", tx_regime) else "onerado"
    if "ONERAD" not in tx_regime:
        achar("info", "regime", "", "regime assumido onerado (não encontrado na planilha)")
    oficiais = {}                                         # fonte → índice do mês declarado (só se houver um mês)
    if referencias:
        for f in ("SINAPI", "SICRO", "GOINFRA"):
            meses = declarados.get(f) or set()
            if len(meses) == 1:
                oficiais[f] = referencias(f, next(iter(meses)))
    comparados = 0
    for ws in wv.worksheets:
        wsf = wf[ws.title]
        lin, cols = achar_cabecalho(ws)
        if not lin:
            continue
        cheio, reduzido = bdis(ws)
        if cheio is None and reduzido is None:
            achar("atenção", ws.title, "", "BDI não lido (esperado 'BDI =' com o valor na célula ao lado)")
        abas.append(ws.title)
        soma_grupo, soma_totais, total_aba = 0.0, 0.0, 0.0
        for r in range(lin + 2, ws.max_row + 1):
            g = lambda campo: ws.cell(r, cols[campo]).value if campo in cols else None
            item, desc = g("item"), g("descricao")
            for campo in ("unit", "unit_bdi", "parcial", "total", "quant"):
                v = g(campo)
                if isinstance(v, str) and v.startswith(ERROS_EXCEL):
                    achar("erro", ws.title, ws.cell(r, cols[campo]).coordinate,
                          f"célula com erro {v} (item {item or '?'}): vínculo quebrado ou fórmula inválida")
            unit, ubdi, parc, q = num(g("unit")), num(g("unit_bdi")), num(g("parcial")), num(g("quant"))
            if isinstance(g("unit"), str) and unit is not None:
                achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                      f"item {item}: unitário gravado como texto ('{g('unit')}'); confira a fórmula (UPPER no PROCV?)")
            tot = num(g("total"))
            if tot is not None and unit is None and parc is None:
                if soma_grupo:                                  # total do grupo = soma dos parciais acima
                    if abs(tot - soma_grupo) > 0.05:
                        achar("erro", ws.title, ws.cell(r, cols["total"]).coordinate,
                              f"total do grupo {brl(tot)} ≠ soma dos parciais {brl(soma_grupo)}")
                    soma_totais += tot
                    soma_grupo = 0.0
                elif soma_totais:                               # total da aba = soma dos totais dos grupos
                    if abs(tot - soma_totais) > 0.05:
                        achar("erro", ws.title, ws.cell(r, cols["total"]).coordinate,
                              f"total da aba {brl(tot)} ≠ soma dos grupos {brl(soma_totais)}")
                    total_aba += tot
                    soma_totais = 0.0
                continue
            if unit is None or ubdi is None:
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
                          "parcial": parc, "usa_dt": bool((num(g("dt")) or 0) > 0)}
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
            if q is not None and q <= 0:
                achar("atenção", ws.title, ws.cell(r, cols["quant"]).coordinate, f"{ref}: quantidade {q}")
            if "memoria" in cols and not str(g("memoria") or "").strip():
                achar("atenção", ws.title, ws.cell(r, cols["memoria"]).coordinate,
                      f"{ref}: sem memória de cálculo")
            # origem do preço
            orig, caminho = origem_preco(wsf.cell(r, cols["unit"]).value, vinc)
            if "REF" in tabela and orig == "digitado":
                achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                      f"{ref}: preço de {tabela.title()} digitado, sem vínculo com a tabela referencial")
            cod = g("codigo")
            if cod not in (None, "-", ""):
                chave = (tabela.split()[0] if tabela else "", str(cod).strip())
                anterior = precos_por_codigo.setdefault(chave, (unit, ws.title, ref))
                if abs(anterior[0] - unit) > TOL:
                    achar("atenção", ws.title, ws.cell(r, cols["unit"]).coordinate,
                          f"{ref}: código {cod} com unitário {brl(unit)}, mas {brl(anterior[0])} "
                          f"em {anterior[1]} ({anterior[2]})")
                ofic = oficial_do_item(oficiais, tabela, str(cod).strip(), regime)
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
                        achar("erro", ws.title, ws.cell(r, cols["unit"]).coordinate,
                              f"{ref}: {ofic[1]} {cod} {brl(unit)} na planilha, {brl(round(preco_of, 2))} na tabela "
                              f"oficial ({ofic[2]}, {regime}, GO)" + ("; confira se a cópia da tabela na biblioteca da unidade é de GO "
                                                 "e do mês declarado" if "INS" in tabela else ""))
                if precos_referencia:
                    oficial = precos_referencia(chave[0], chave[1])
                    if oficial is not None and abs(oficial - unit) > TOL:
                        achar("erro", ws.title, ws.cell(r, cols["unit"]).coordinate,
                              f"{ref}: {chave[0]} {cod} {brl(unit)} na planilha, {brl(oficial)} na tabela oficial")
        totais_abas[ws.title] = round(total_aba + soma_totais, 2)    # aba sem linha de total geral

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
                m = re.match(r"^=\+?'?([^'!]+)'?!\$?[A-Z]+\$?\d+$", str(cel.value or ""))
                if m and m[1] in wv.sheetnames:
                    linhas_ref.append((cel.coordinate, m[1], num(ws[cel.coordinate].value)))
                if "TOTAL GERAL" in norm(ws[cel.coordinate].value) and "total_geral" not in resumo:
                    for c in range(cel.column + 1, min(ws.max_column, cel.column + 6) + 1):
                        v = num(ws.cell(cel.row, c).value)
                        if v and v > 1:
                            resumo["total_geral"] = v
                            resumo["coluna"] = ws.cell(cel.row, c).column_letter
                            break
        col_total = resumo.get("coluna")
        linhas_ref = [x for x in linhas_ref if col_total is None or re.match(r"[A-Z]+", x[0])[0] == col_total]
        for coord, aba, v in linhas_ref:
            if aba in totais_abas and v is not None and totais_abas[aba] and abs(totais_abas[aba] - v) > 0.05:
                achar("erro", "RESUMO", coord, f"puxa {brl(v)} da aba {aba}, mas o total lido nela é "
                                               f"{brl(totais_abas[aba])}")
        soma = round(sum(v for _, _, v in linhas_ref if v), 2)
        resumo["soma_linhas"] = soma
        if resumo.get("total_geral") and soma and abs(resumo["total_geral"] - soma) > 0.05:
            achar("erro", "RESUMO", "", f"total geral {brl(resumo['total_geral'])} ≠ soma das linhas do "
                                        f"resumo {brl(soma)}")
    for f, ult in (ultimas or {}).items():          # tabela mais nova que a da planilha → revisão R+1
        dec = declarados.get(f)
        if dec and ult and max(dec) < ult:
            achar("atenção", "data-base", "", f"{f} {ult} já publicado; a planilha usa {', '.join(sorted(dec))} "
                                              f"(atualização de data-base gera a revisão seguinte)")
    if referencias:
        sem = [f for f in ("SINAPI", "SICRO", "GOINFRA") if f in declarados and not oficiais.get(f)]
        if sem:
            achar("info", "tabelas", "", "sem a tabela oficial do mês declarado para comparar preços: " + ", ".join(sem))
    return {"arquivo": str(arquivo), "regime": regime, "comparados": comparados, "abas": abas, "lista": itens, "itens": n_itens, "achados": achados,
            "data_base_texto": texto_db, "declarados": {k: sorted(v) for k, v in declarados.items()},
            "vinculados": {k: sorted(v) for k, v in usados.items()}, "totais_abas": totais_abas, "resumo": resumo}


def oficial_do_item(oficiais, tabela, cod, regime):
    """([preço, descrição, unidade], fonte, mês) da tabela oficial para o item, ou None.
    TABELA da planilha: "SINAPI REF." (composição), "SINAPI INS." (insumo), "SICRO REF.", "SICRO MO.", "SICRO EQ."…"""
    t = norm(tabela)
    fonte = "SINAPI" if t.startswith("SINAPI") else "SICRO" if t.startswith(("SICRO", "DNIT")) else \
        "GOINFRA" if t.startswith(("GOINFRA", "AGETOP")) else None
    idx = oficiais.get(fonte) if fonte else None
    if not idx:
        return None
    por_regime = idx.get(regime) or {}
    if fonte == "SINAPI":
        tipos = ["insumo"] if "INS" in t else ["composicao"]
    elif fonte == "SICRO":
        tipos = ["composicao", "material", "mao_de_obra", "equipamento"]
    else:                                    # GOINFRA MO. / INS. / EQ. / REF. (serviço)
        tipos = ["mao_de_obra"] if "MO" in t.split() or "MO." in t else ["material"] if "INS" in t or "MAT" in t \
            else ["equipamento"] if "EQ" in t else ["servico", "material", "mao_de_obra", "equipamento"]
    for tipo in tipos:
        v = (por_regime.get(tipo) or {}).get(cod)
        if v:
            bdi = (idx.get("_bdi") or {}).get(regime) if tipo == "servico" else None
            if bdi:                          # serviço GOINFRA vem com BDI: compara o custo sem BDI
                return [round(v[0] / (1 + bdi), 4), v[1], v[2], v[0], bdi], fonte, idx.get("_mes", "")
            return v, fonte, idx.get("_mes", "")
    return None


def simular_revisao(res, novos, saida=None):
    """📈 Revisão R+1 (atualização de data-base): reprecifica os itens SINAPI/SICRO pela tabela nova
    (novos = {"SINAPI": índice com _mes, "SICRO": …}), mantendo quantidade, BDI e ICMS de cada item.
    Composições próprias, GOINFRA, ANP e cotações ficam com o preço atual (marcadas "não atualizado").
    Devolve {"total_atual", "total_novo", "atualizados", "mantidos", "itens"}; com saida, grava o comparativo .xlsx."""
    linhas, tot_a, tot_n, atual, mantido = [], 0.0, 0.0, 0, 0
    for it in res.get("lista", []):
        if it["parcial"] is None:
            continue
        ofic = oficial_do_item(novos, it["tabela"], it["codigo"], res.get("regime", "onerado")) if it["codigo"] else None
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
        wb.save(saida)
    return r


def novos_para_revisao(res, referencias, ultimas):
    """Índices da última edição de cada fonte, se alguma for mais nova que a data-base declarada na planilha
    ({} se nada mudou). A fonte sem edição nova entra com a atual (preço igual), para não virar "não atualizado"."""
    novos, mudou = {}, False
    for f in ("SINAPI", "SICRO", "GOINFRA"):
        ult = (ultimas or {}).get(f)
        dec = (res.get("declarados") or {}).get(f)
        if not ult or not dec or not referencias:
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
    linhas = [f"📊 <b>Simulação da revisão (data-base nova: {h(meses)})</b>",
              f"Itens reprecificados: {r['atualizados']} · mantidos (composição própria, GOINFRA, ANP, cotação): "
              f"{r['mantidos']}",
              f"Abas de serviço: {brl(r['total_atual'])} → <b>{brl(r['total_novo'])}</b> ({'+' if var >= 0 else ''}"
              f"{brl(var)}, {pct:+.2%})", "", "Maiores variações:"]
    linhas += [f"• {h(l['aba'])} {h(l['item'])} {h(l['codigo'])}: {brl(l['unit'])} → {brl(l['unit_novo'])} "
               f"({'+' if l['variacao'] >= 0 else ''}{brl(l['variacao'])})" for l in maiores if l["variacao"]]
    linhas.append("\n<i>Os itens mantidos precisam ser atualizados à mão (composições próprias seguem os insumos; "
                  "GOINFRA e ANP pela biblioteca 40_Tabelas Atuais). É simulação: a revisão oficial é a planilha "
                  "da unidade com os vínculos apontados para a pasta do mês novo.</i>")
    return "\n".join(linhas)


def referencias_padrao():
    """(referencias, ultimas) a partir da biblioteca do robô (sei_tabelas): SINAPI de qualquer mês é baixado
    se faltar; SICRO só do mês já baixado. Sem a biblioteca, (None, None)."""
    try:
        import sei_tabelas as T
    except Exception:
        return None, None

    def referencias(fonte, mes):
        try:
            d = T.garantir_sinapi(mes) if fonte == "SINAPI" else T.indice_goinfra(mes) if fonte == "GOINFRA" \
                else T.indice(fonte, mes)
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


def texto(res, limite=25):
    """Relatório curto (HTML do Telegram)."""
    h = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    erros = [a for a in res["achados"] if a["nivel"] == "erro"]
    atenc = [a for a in res["achados"] if a["nivel"] == "atenção"]
    red = sum(1 for a in res["achados"] if a["nivel"] == "info")
    linhas = [f"💰 <b>Conferência da planilha</b> · {h(Path(res['arquivo']).name)}",
              f"{res['itens']} itens em {len(res['abas'])} abas ({h(', '.join(res['abas']))})"]
    if res["resumo"].get("total_geral"):
        linhas.append(f"Total geral: <b>{brl(res['resumo']['total_geral'])}</b>")
    if res["data_base_texto"]:
        linhas.append(f"Data-base declarada: <i>{h(res['data_base_texto'])}</i>")
    if res["vinculados"]:
        linhas.append("Tabelas vinculadas: " + "; ".join(f"{f} {', '.join(m)}" for f, m in res["vinculados"].items()))
    if res.get("comparados"):
        linhas.append(f"Preços conferidos com a tabela oficial do mês declarado ({res.get('regime')}): {res['comparados']}")
    linhas.append(f"\n{'❌' if erros else '✅'} <b>{len(erros)}</b> {'erro' if len(erros) == 1 else 'erros'} · "
                  f"<b>{len(atenc)}</b> {'ponto' if len(atenc) == 1 else 'pontos'} de atenção"
                  + (f" · {red} {'item' if red == 1 else 'itens'} com BDI reduzido" if red else ""))
    for a in (erros + atenc)[:limite]:
        linhas.append(f"{'❌' if a['nivel'] == 'erro' else '⚠️'} {h(a['aba'])}"
                      + (f" {a['celula']}" if a["celula"] else "") + f": {h(a['texto'])}")
    if len(erros) + len(atenc) > limite:
        linhas.append(f"… e mais {len(erros) + len(atenc) - limite} (no relatório completo)")
    return "\n".join(linhas)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    ref, ult = referencias_padrao()
    r = conferir(sys.argv[1], referencias=ref, ultimas=ult)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=list) if "--json" in sys.argv else texto(r, 200))


def exportar_pdf(xlsx, saida):
    """Pasta de trabalho → PDF (todas as abas com área de impressão) pelo LibreOffice, perfil próprio, nice 19."""
    xlsx, saida = Path(xlsx), Path(saida)
    with tempfile.TemporaryDirectory() as tmp:
        perfil = Path(tmp) / ".lo_perfil"
        subprocess.run(["nice", "-n", "19", "soffice", f"-env:UserInstallation=file://{perfil}", "--headless",
                        "--convert-to", "pdf", "--outdir", tmp, str(xlsx)], capture_output=True, timeout=1800)
        gerado = Path(tmp) / (xlsx.stem + ".pdf")
        if not gerado.exists():
            raise RuntimeError(f"o LibreOffice não gerou o PDF de {xlsx.name}")
        saida.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(gerado), saida)
    return saida
