#!/usr/bin/env python3
"""Ligante asfáltico posto na obra: preço da planilha mensal da ANP da unidade (`1-ANP/ANP_AAAA_MM/ANP_AAAA_MM.xlsx`,
linhas "MB xx" em R$/kg e a memória com custo da ANP, referencial e tributos) e frete pela Portaria DNIT 1.977/2017.

Os tributos (ICMS, PIS, COFINS) vêm da própria planilha: o critério da unidade mudou cinco vezes desde 2021.
Terminal: python sei_ligante.py AAAA-MM
"""
import re
import sys
import unicodedata

import openpyxl

import sei_tabelas

ERROS = ("#REF!", "#N/A", "#N/D", "#VALUE!", "#VALOR!", "#DIV/0!", "#NAME?", "#NOME?")
# Portaria DNIT 1.977/2017 (1-ANP/ANP_2022_03/IN 1977_2017.pdf): R$/t, base jul/2014, D em km
FRETE = {"pavimentada": 0.253, "primario": 0.299, "natural": 0.412}
FRETE_FIXO, INDICE_JUL_2014 = 26.939, 270.237
# 2026-12-22 (auditoria): centraliza conversão de unidades de ligante (T e TON valem 1.000 kg).
UNIDADES_KG = {"KG": 1, "T": 1000, "TON": 1000}


def fator_unidade_kg(unidade):
    return UNIDADES_KG.get(_txt(unidade).rstrip("."))


def _txt(v):
    s = unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().upper()


def _chave(nome):
    return re.sub(r"[^A-Z0-9]", "", _txt(nome))


def _referencial(v):
    t = _txt(v)
    return "GO" if t.startswith("GOIAS") or t == "GO" else "Centro-Oeste" if "CENTRO" in t else (str(v).strip() or None)


def ler(xlsx):
    """(dados, motivo) de uma planilha mensal: dados = {"MB 01": {...}} ou None; motivo diz o que faltou."""
    rel = xlsx.relative_to(sei_tabelas.PASTA_UNIDADE).as_posix() if xlsx.is_relative_to(sei_tabelas.PASTA_UNIDADE) \
        else xlsx.name
    try:
        wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
        aba, linhas = wb.worksheets[0].title, [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
        wb.close()
        wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=False)
        formulas = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
        wb.close()
    except Exception as e:                   # arquivo corrompido ou com senha
        return None, f"{rel}: não abriu ({e.__class__.__name__})"
    cel = lambda i, j: linhas[i][j] if j is not None and i < len(linhas) and j < len(linhas[i]) else None
    col = lambda i, rot: next((j for j, v in enumerate(linhas[i]) if _txt(v).startswith(rot)), None)
    i_cab = next((i for i, r in enumerate(linhas) if any(_txt(v) == "CODIGO" for v in r)), None)
    i_ref = next((i for i, r in enumerate(linhas) if any(_txt(v) == "REFERENCIAL" for v in r)), None)
    if i_cab is None or i_ref is None:
        return None, f"{rel}: leiaute desconhecido (sem os cabeçalhos CÓDIGO e Referencial)"
    j_cod, j_desc, j_custo = col(i_cab, "CODIGO"), col(i_cab, "DESCRI"), col(i_cab, "CUSTO")
    j_prod, j_ckg, j_ref = col(i_ref, "PRODUTO"), col(i_ref, "CUSTO"), col(i_ref, "REFERENCIAL")
    if j_custo is None:
        return None, f"{rel}: leiaute desconhecido (sem a coluna Custo)"
    tributos = {}
    for nome in ("ICMS", "PIS", "COFINS"):   # alíquota na linha do "Referencial", sob o rótulo da linha de cima
        j = col(i_ref - 1, nome) if i_ref > 0 else None
        v = cel(i_ref, j) if j is not None else None
        tributos[nome.lower()] = float(v) if isinstance(v, (int, float)) else None
    memoria = []
    for i in range(i_ref + 1, len(linhas)):
        if not str(cel(i, j_prod) or "").strip():
            break
        memoria.append(i)
    j_un = col(i_cab, "UNIDADE")
    dados, erros, n = {}, [], 0
    for i, r in enumerate(linhas):
        cod = str(cel(i, j_cod) or "").strip()
        if not re.fullmatch(r"MB \d+", cod):
            continue
        letra = openpyxl.utils.get_column_letter(j_custo + 1)
        m = re.fullmatch(r"=\+?\$?([A-Z]+)\$?(\d+)", str(formulas[i][j_custo] if j_custo < len(formulas[i]) else ""))
        i_mem = int(m[2]) - 1 if m else (memoria[n] if n < len(memoria) else None)   # sem fórmula: pela ordem
        n += 1
        preco = cel(i, j_custo)
        if not isinstance(preco, (int, float)) or isinstance(preco, bool) or preco <= 0:
            erros.append(f"{letra}{i + 1} ({cod}) = {preco!r}")
            continue
        unidade = _txt(cel(i, j_un) if j_un is not None else "KG")
        fator_un = fator_unidade_kg(unidade)
        if fator_un is None:
            erros.append(f"{letra}{i + 1} ({cod}): unidade desconhecida {unidade!r}")
            continue
        ckg = cel(i_mem, j_ckg) if i_mem is not None else None
        dados[cod] = {"produto": str(cel(i_mem, j_prod) or cel(i, j_desc)).strip() if i_mem is not None
                      else str(cel(i, j_desc)).strip(),
                      "descricao": str(cel(i, j_desc) or "").strip(),
                      "preco_kg": round(preco / fator_un, 4) if fator_un != 1 else float(preco),
                      "referencial": _referencial(cel(i_mem, j_ref)) if i_mem is not None else None,
                      "custo_anp_kg": float(ckg) if isinstance(ckg, (int, float)) else None,
                      "tributos": tributos,
                      "origem": f"{rel}, aba {aba}, célula {letra}{i + 1}"
                                + (f" (memória na linha {i_mem + 1})" if i_mem is not None else "")}
    if not dados:
        return None, f"{rel}: sem preço preenchido ({'; '.join(erros[:3]) or 'nenhuma linha MB'})" \
            + (" — parece o molde do mês, ainda vazio" if erros else "")
    if erros:
        dados["_alertas"] = [f"{rel}: célula sem preço válido, item ignorado: {e}" for e in erros]
    return dados, ""


def _edicoes():
    """[(AAAA-MM, arquivo)] da pasta 1-ANP, da mais nova para a mais antiga; revisão "- R0n" vale sobre a original."""
    raiz = sei_tabelas.PASTA_UNIDADE / "1-ANP"
    if not raiz.is_dir():
        return []
    eds = []
    for d in raiz.iterdir():
        m = re.fullmatch(r"ANP_(\d{4})_(\d{2})", d.name)
        if m and d.is_dir():
            arqs = sorted(d.glob(f"{d.name}*.xlsx"), key=lambda a: (a.stem != d.name, a.stem))  # original, R01, R02…
            eds.append((f"{m[1]}-{m[2]}", arqs[-1] if arqs else None))
    return sorted(eds, reverse=True)


def _mm(mes):
    return f"{mes[5:7]}/{mes[:4]}"


def precos(mes):
    """Preços dos ligantes (R$/kg, com os tributos da planilha) da edição mais nova com mês ≤ `mes` (AAAA-MM).
    Edição vazia ou ilegível é pulada e dita em "_aviso". Chaves extras: "_edicao", "_aviso", "_alertas". None se
    não houver nenhuma edição utilizável."""
    pulados = []
    for ed, arq in _edicoes():
        if ed > mes:
            continue
        dados, motivo = ler(arq) if arq else (None, f"pasta ANP_{ed.replace('-', '_')} sem a planilha da unidade")
        if dados is None:
            pulados.append(f"{_mm(ed)} ({motivo})")
            continue
        dados["_edicao"] = ed
        if ed != mes or pulados:
            dados["_aviso"] = (f"Preço dos ligantes da planilha da ANP de {_mm(ed)}"
                               + (f"; puladas: {'; '.join(pulados)}" if pulados else "")
                               + (f". Não há planilha de {_mm(mes)}." if ed != mes and not pulados else "."))
        return dados
    return None


def codigo_do_produto(dados, nome):
    """Código "MB xx" do produto (ex.: "CAP 50/70", "RR-1C", "CM-30") na edição lida, ou None.
    A numeração MB mudou entre edições (CAP era MB 05 em 2021): procura-se pelo nome, nunca pelo número."""
    k = _chave(nome)
    # 2026-12-05.9 (dono): chave vazia não identifica produto.
    if not k:
        return None
    for cod, v in (dados or {}).items():
        if not cod.startswith("_") and (k in _chave(v["produto"]) or k in _chave(v["descricao"])):
            return cod
    return None


def frete(distancia_km, via="pavimentada", indice_atual=None):
    """Frete do ligante em R$/t pela Portaria DNIT 1.977/2017 (base jul/2014, índice de pavimentação 270,237),
    sem ICMS e sem BDI diferenciado. → {"valor", "memoria", "aviso"}."""
    if via not in FRETE:
        raise ValueError(f"via deve ser uma de {', '.join(FRETE)}")
    base = FRETE_FIXO + FRETE[via] * distancia_km
    memoria = f"({FRETE_FIXO} + {FRETE[via]} × {distancia_km} km)"
    if indice_atual is None:
        return {"valor": base, "memoria": memoria + " = R$/t de jul/2014",
                "aviso": "Frete no valor de julho de 2014: falta o índice de pavimentação do mês para reajustar."}
    return {"valor": base * indice_atual / INDICE_JUL_2014,
            "memoria": f"{memoria} × {indice_atual} / {INDICE_JUL_2014}", "aviso": None}


if __name__ == "__main__":
    p = precos(sys.argv[1] if len(sys.argv) > 1 else "9999-12")
    for k, v in (p or {}).items():
        print(k, v)
