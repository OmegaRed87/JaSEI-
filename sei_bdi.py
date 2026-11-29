"""BDI adotado pela unidade (pasta 40_Tabelas Atuais) e conferência com o BDI de uma planilha orçamentária."""
from contextlib import closing
import re
import unicodedata

import openpyxl
from openpyxl.utils import get_column_letter

import sei_tabelas

MESES = ("JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ")
PASTAS = {"infra": "12 - BDI INFRA", "civil": "11-BDI CIVIL"}
TOLERANCIA = 0.0001


def _edicoes(tipo):
    """{AAAA-MM: (pasta da edição ou None, [arquivos])} da pasta da unidade. Civil: edição pelo nome da pasta
    (<n>. MÊS-AA), não pelo arquivo; infra: pelo nome do arquivo
    (BDI_TCU_MÉDIO_AAAA_MM.xlsx). Ignora `~$` (temporário)."""
    raiz = sei_tabelas.PASTA_UNIDADE / PASTAS[tipo]
    eds = {}
    if tipo == "infra":
        for f in raiz.glob("*.xlsx"):
            m = re.search(r"(\d{4})_(\d{2})\.xlsx$", f.name)
            if m and not f.name.startswith("~$"):
                eds.setdefault(f"{m[1]}-{m[2]}", (None, []))[1].append(f)
        return eds
    for d in raiz.glob("*/"):
        m = re.match(r"\d+\.\s*([^-]+)-(\d\d)$", d.name)
        mes = unicodedata.normalize("NFD", m[1]).upper()[:3] if m else ""
        if mes in MESES:
            eds[f"20{m[2]}-{MESES.index(mes) + 1:02d}"] = (
                d, sorted(f for f in d.rglob("*.xlsx") if not f.name.startswith("~$")))
    return eds


def _ler(arq):
    """([(aba, (obra, reduzido))], [alertas]): linha com os blocos "BDI ..." lado a lado (rótulo, valor 2 colunas à
    direita, fator 1 + BDI). Com 4 blocos valem o 2º e o 4º (1º e 3º são resíduo); com 2 blocos, os dois. Aba do
    acórdão GAP (legada) é ignorada. Arquivo que não abre, célula com erro e arquivo sem o quadro viram alerta."""
    nome = str(arq.relative_to(sei_tabelas.PASTA_UNIDADE))
    achados, alertas = [], []
    try:
        with closing(openpyxl.load_workbook(arq, read_only=True, data_only=True)) as wb:
            for ws in wb:
                if re.search(r"(?<![A-Z])GAP(?![A-Z])", ws.title.upper()):     # a palavra GAP, não "MEGAPAV"
                    continue
                for numero, linha in enumerate(ws.iter_rows(min_row=1, max_row=45), 1):
                    rotulos = [c for c in linha if isinstance(c.value, str) and c.value.strip().upper().startswith("BDI ")]
                    vals = [ws.cell(c.row, c.column + 2).value for c in rotulos]   # só .value: EmptyCell (read_only) quebra no ==
                    pos = lambda k: f"{get_column_letter(rotulos[k].column + 2)}{rotulos[k].row}"
                    erros = [k for k, v in enumerate(vals) if isinstance(v, str) and v.startswith("#")]
                    nums = [v for v in vals if type(v) in (int, float) and v >= 1]
                    for k in erros:
                        alertas.append(f'{nome}, aba "{ws.title}", célula {pos(k)}: erro no arquivo da unidade '
                                       f'({vals[k]}); esse BDI não foi lido')
                    if not nums:
                        continue                             # título ou rótulo sem valores: não é quadro
                    # 2026-11-22.6: quadro com parte dos valores faltando não vale (antes, 4 rótulos com 2 valores
                    # viravam um quadro de 2 com os números errados)
                    if len(rotulos) not in (2, 4) or len(nums) != len(rotulos):
                        if not erros:
                            sem = [pos(k) for k, v in enumerate(vals) if not (type(v) in (int, float) and v >= 1)]
                            alertas.append(f'{nome}, aba "{ws.title}", linha {numero}: quadro de BDI incompleto '
                                           f'(sem valor em {", ".join(sem) or "?"}; {len(rotulos)} rótulos); '
                                           'esse quadro não foi lido')
                        continue
                    blocos = [round(v - 1, 4) for v in nums]
                    achados.append((ws.title, (blocos[1], blocos[3]) if len(blocos) == 4 else tuple(blocos)))
    except Exception as e:   # arquivo corrompido ou travado não pode derrubar a conferência
        return [], [f"{nome}: não consegui abrir o arquivo da unidade ({type(e).__name__})"]
    if not achados and not alertas:
        alertas.append(f"{nome}: não achei o quadro de BDI no arquivo da unidade")
    return achados, alertas


def bdi_da_unidade(tipo, mes):
    """BDI adotado pela unidade ("infra" ou "civil") na edição mais nova com mês <= `mes` (AAAA-MM); a mais antiga,
    com "_aviso", se todas forem posteriores. {"edicao", "arquivo", "onerado"|"desonerado": {"obra": [...],
    "reduzido": [...]}, "_alertas": [...]} em fração; None sem pasta/edição. `_alertas` = defeitos nos arquivos."""
    eds = _edicoes(tipo)
    if not eds:
        return None
    ate = [e for e in eds if e <= mes]
    ed = max(ate) if ate else min(eds)
    pasta, arqs = eds[ed]
    raiz = sei_tabelas.PASTA_UNIDADE
    res = {"edicao": ed, "arquivo": str((pasta or arqs[0]).relative_to(raiz)),
           "onerado": {"obra": [], "reduzido": []}, "desonerado": {"obra": [], "reduzido": []}, "_alertas": []}
    if not ate:
        res["_aviso"] = f"todas as edições de BDI da unidade são posteriores a {mes}; usada a mais antiga ({ed})"
    for arq in arqs:
        achados, alertas = _ler(arq)
        res["_alertas"] += alertas
        if tipo == "infra":   # as duas abas (ONERADA / DESON) estão no mesmo arquivo
            partes = [("desonerado" if "DESON" in aba.upper() else "onerado", v) for aba, v in achados]
        else:
            pais = [p.name.upper() for p in arq.relative_to(pasta).parents]
            regime = "desonerado" if any("DESONERADO" in p for p in pais) else \
                "onerado" if any("ONERADO" in p for p in pais) else None
            if regime is None:
                res["_alertas"].append(f"{arq.relative_to(raiz)}: arquivo fora das pastas ONERADO/DESONERADO; "
                                       "não foi usado")
                continue
            partes = [(regime, v) for _, v in achados]
        for regime, (obra, red) in partes:
            for chave, v in (("obra", obra), ("reduzido", red)):
                if v not in res[regime][chave]:
                    res[regime][chave].append(v)
    for regime in ("onerado", "desonerado"):
        for lista in res[regime].values():
            lista.sort()
    return res


def conferir_bdi(bdis_lidos, regime, tipo, mes):
    """Compara os BDIs lidos na planilha {(cheio, reduzido)} com os adotados pela unidade na edição da data-base
    (tolerância 0,0001). Devolve [("atenção", mensagem)]; vazia = confere ou sem pasta da unidade para comparar."""
    adotado = bdi_da_unidade(tipo, mes)
    if not adotado:
        return []
    ref = adotado[regime]
    achados = [("atenção", a) for a in adotado["_alertas"]]
    for nome, lidos, aceitos in (("BDI", {c for c, _ in bdis_lidos if c is not None}, ref["obra"]),
                                 ("BDI reduzido", {r for _, r in bdis_lidos if r is not None}, ref["reduzido"])):
        for v in sorted(lidos):
            if aceitos and any(abs(v - a) <= TOLERANCIA for a in aceitos):
                continue
            esperado = " ou ".join(f"{a * 100:.2f}".replace(".", ",") + " %" for a in aceitos) or "nenhum na edição"
            lido = f"{v * 100:.2f}".replace(".", ",")
            achados.append(("atenção", f"{nome} {lido} % da planilha é diferente do BDI "
                            f"{regime} adotado pela unidade na edição {adotado['edicao']} ({esperado}; arquivo "
                            f"{adotado['arquivo']}). Confira a data-base e o regime, ou peça a justificativa"
                            + (f". Aviso: {adotado['_aviso']}" if "_aviso" in adotado else "")))
    return achados
