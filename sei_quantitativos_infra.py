"""Orçamento de infraestrutura a partir de quantitativos, sem importar as medições de outra obra."""
from collections import defaultdict
from contextlib import closing
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
import re
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

import sei_catalogo_edificacao as catalogo
from sei_levantamento import norm_rotulo, LevantamentoInfraIncompleto
from sei_normas_edificacao import (
    bases_de_servico, classificar_grupo_infra, ler_encargos_sinapi, selecionar_edicoes,
)
import sei_tabelas as T


EXTENSOES = {".xls", ".xlsx", ".xlsm", ".csv", ".tsv"}
MES = re.compile(r"20\d{2}-(?:0[1-9]|1[0-2])")


@lru_cache(maxsize=128)
def _quadro_xls(arq, tamanho, mtime_ns, ctime_ns):
    """Converte o XLS antigo uma vez para identificar o cabeçalho, sem reter a planilha."""
    from sei_levantamento import _para_xlsx
    with _para_xlsx(arq) as convertido:
        return quadro(convertido)


def quadro(arq):
    """Exige o cabeçalho de uma tabela de serviços. Uma nota de eixo ou quadro hidráulico segue no fluxo DWG."""
    from sei_levantamento_edificacao import _tabela_residual

    def reconhecer(cabecalho):
        # Uma linha vazia de valores permite usar o mesmo leitor da transcrição, inclusive nos aliases de coluna.
        pagina = {"arquivo": arq.name, "texto": f"1\t{cabecalho}\n2\tamostra"}
        return bool(_tabela_residual(pagina, saldo=False))

    try:
        ext = arq.suffix.lower()
        if ext == ".xls":
            estado = arq.stat()
            return _quadro_xls(arq, estado.st_size, estado.st_mtime_ns, estado.st_ctime_ns)
        if ext in (".csv", ".tsv"):
            with arq.open(encoding="utf-8-sig") as f:
                return reconhecer(next((l for l in f if l.strip()), "").rstrip("\r\n"))
        if ext in EXTENSOES:
            with closing(load_workbook(arq, read_only=True, data_only=True, keep_links=False)) as livro:
                for ws in livro:
                    for linha in ws.iter_rows(max_row=30, values_only=True):
                        cab = "\t".join(str(v or "") for v in linha).rstrip()
                        if cab.strip():
                            if reconhecer(cab):
                                return True
                            break
    except (OSError, ValueError, BadZipFile, InvalidFileException, KeyError, RuntimeError):
        return False
    return False


def escopo(analise, info):
    demanda = analise.get("demanda") or {}
    pedido = demanda.get("escopo")
    if pedido == "remanescente" and info.get("escopo") == "tudo":
        raise LevantamentoInfraIncompleto("O pedido exige o saldo remanescente. Confira o escopo em Dados da obra.")
    if pedido != "parcial":
        pedido = info.get("escopo") or pedido
    grupo = ""
    if pedido == "parcial":
        texto = (demanda.get("o_que_entra") or "").strip()
        m = re.fullmatch(r"(?:(?:apenas|somente|exclusivamente)\s+)?(?:(?:o\s+)?grupo\s+)?([\wÀ-ÿ /-]{2,70})[.]?", texto, re.I)
        if not m or re.search(r"\b(exceto|excluindo|sem incluir)\b", norm_rotulo(texto)):
            raise LevantamentoInfraIncompleto("O recorte exige o nome exato de um grupo do quadro de serviços.")
        grupo = m[1].strip()
    elif pedido not in ("tudo", "remanescente"):
        raise LevantamentoInfraIncompleto("Em Dados da obra, informe o escopo do quadro como tudo ou remanescente.")
    return {"infraestrutura": True, "tipo": "Infraestrutura por quantitativos", "saldo": pedido == "remanescente",
            "grupo": grupo, "pedido": str(analise.get("pedido") or "")[:500],
            "fonte": str(demanda.get("fonte") or "Dados da obra"),
            "condicoes": [str(c) for c in demanda.get("condicoes") or [] if c]}


def ler_bdi(raiz, mes, regime):
    """O quadro da unidade usa multiplicadores em D19/H19. Não infere a taxa de um rótulo ambíguo."""
    candidatos = []
    for arq in raiz.glob("BDI_TCU_*_????_??.xlsx"):
        data = arq.stem[-7:].replace("_", "-")
        if mes and MES.fullmatch(data) and data <= mes:
            candidatos.append((data, arq))
    if not candidatos:
        return None
    data, arq = max(candidatos)
    opcoes = []
    try:
        with closing(load_workbook(arq, read_only=True, data_only=True, keep_links=False)) as livro:
            for ws in livro:
                linhas = list(ws.iter_rows(min_row=1, max_row=19, max_col=9, values_only=True))
                if len(linhas) != 19:
                    continue
                rotulo, normal, rotulo_red, reduzido = (linhas[-1][n] for n in (1, 3, 5, 7))
                if (norm_rotulo(rotulo) != f"bdi {regime}" or norm_rotulo(rotulo_red) != f"bdi reduzido {regime}"
                        or any(isinstance(v, str) and v.startswith("#") for linha in linhas for v in linha)
                        or not all(isinstance(v, (float, int)) and not isinstance(v, bool) for v in (normal, reduzido))
                        or not 1 <= reduzido <= normal < 2):
                    continue
                parametros = [[l[2], l[3], f"D{n}"] for n, l in enumerate(linhas[4:14], 5)
                              if l[2] and isinstance(l[3], (int, float))]
                opcoes.append({"mes": data, "arquivo": str(arq), "aba": ws.title, "celulas": ["D19", "H19"],
                               "parametros": parametros, "normal": Decimal(str(normal)) - 1,
                               "reduzido": Decimal(str(reduzido)) - 1})
    except (OSError, BadZipFile, InvalidFileException, KeyError, ValueError):
        return None
    return opcoes[0] if len(opcoes) == 1 else None


def _bdi_informado(info, regime, mes):
    dados = info.get("bdi_" + regime)
    if dados is None:
        return None
    fonte = info.get("fonte_bdi")
    data = info.get("data_bdi") or ""
    if (not isinstance(fonte, str) or not fonte.strip() or not isinstance(data, str)
            or not MES.fullmatch(data) or not mes or data > mes):
        raise LevantamentoInfraIncompleto("Para as taxas informadas, indique fonte BDI e data BDI até a competência do orçamento.")
    try:
        if not isinstance(dados, (tuple, list)) or len(dados) != 2:
            raise ValueError
        normal, reduzido = (Decimal(str(v)) for v in dados)
    except (InvalidOperation, ValueError) as erro:
        raise LevantamentoInfraIncompleto("Informe os percentuais normal e reduzido de BDI.") from erro
    if not normal.is_finite() or not reduzido.is_finite() or not 0 <= reduzido <= normal < 100:
        raise LevantamentoInfraIncompleto("Revise os percentuais normal e reduzido de BDI.")
    return {"mes": data, "normal": normal / 100, "reduzido": reduzido / 100,
            "arquivo": fonte, "aba": "Dados da obra", "celulas": ["Normal", "Reduzido"]}


def _indices(edicoes):
    referencias = defaultdict(list)
    for fonte, mes in edicoes.items():
        dados = T.indice(fonte, mes) or {}
        if fonte == "SINAPI":
            integral = T.indice("SINAPI_CIVIL", mes) or {}
            if integral.get("_descricoes_integrais") and not integral.get("_falhas"):
                dados = integral
        if dados.get("_mes", mes) != mes or dados.get("_falhas"):
            continue
        tipo = "servico" if fonte == "GOINFRA_INFRA" else "composicao"
        codigos = {cod for reg in catalogo.REGIMES for cod in (dados.get(reg) or {}).get(tipo, {})}
        for codigo in sorted(codigos):
            ref = catalogo._referencia(fonte, mes, dados, tipo, codigo)
            if not ref or ref.get("descricao_truncada"):
                continue
            unidade = catalogo.unidade_civil(ref["un"])
            referencias[fonte, unidade, codigo].append(ref)
            referencias[fonte, unidade, catalogo._descricao(ref["descricao"]), "nome"].append(ref)
    return referencias


def _buscar(servico, referencias, origem):
    indicada = servico.get("referencia_informada") or {}
    fonte, codigo = indicada.get("fonte"), indicada.get("codigo")
    if fonte == "GOINFRA":
        fonte = "GOINFRA_INFRA"
    unidade = catalogo.unidade_civil(servico["un"])
    descricao = catalogo._descricao(servico["descricao"])
    bases = bases_de_servico(servico["ramo"], origem)
    if not bases:
        return None, "Confirme se o grupo é de transportes ou de outra infraestrutura."
    if fonte and fonte not in bases:
        return None, f"A referência indicada não pertence às bases aplicáveis ao grupo ({', '.join(bases)})."
    for base in bases:
        if base != bases[0] and fonte != base:
            continue
        # A chave informada não autoriza pular um equivalente da base prioritária.
        por_codigo = bool(codigo and (not fonte or fonte == base))
        chave = (base, unidade, codigo) if por_codigo else (base, unidade, descricao, "nome")
        candidatas = [ref for ref in referencias.get(chave, ()) if catalogo.descricao_confere(
            descricao, ref["descricao"], com_codigo_sinapi=por_codigo and fonte == "SINAPI")]
        if len(candidatas) > 1:
            return None, f"Mais de um serviço equivalente em {base}. Informe o código."
        if candidatas:
            if fonte and base != fonte:
                return None, f"Há equivalente em {base}. Confira a referência informada."
            return candidatas[0], None
    return None, "Confira a descrição, a unidade e o código nas bases do grupo."


def orcar(servicos, info):
    """Retorna grupos para o gerador dos três arquivos, com a base definida para cada disciplina."""
    from sei_composicao_edificacao import _Resultado

    origem = info["origem_recurso"]
    servicos = [dict(s, ramo=classificar_grupo_infra(s["grupo"], descricao=s["descricao"])) for s in servicos]
    fontes = set()
    for servico in servicos:
        fontes.update(bases_de_servico(servico["ramo"], origem))
    ultimas = {f: max(T.meses_no_indice(f), default=None) for f in sorted(fontes)}
    bruto = info.get("data_base") or ""
    if bruto and not MES.fullmatch(bruto):
        raise LevantamentoInfraIncompleto("No quadro de infraestrutura, indique a data-base como AAAA-MM.")
    solicitadas = {f: bruto for f in fontes} if bruto else {}
    db, decisoes = selecionar_edicoes(solicitadas, ultimas, info.get("decisoes") or [])
    refs = _indices(db)
    resultado = _Resultado(origem, db)
    for s in servicos:
        ref, motivo = _buscar(s, refs, origem)
        if not ref:
            resultado.cotar_servico(s, motivo)
            resultado.decididos[-1]["exige_confirmacao"] = True
            continue
        resultado.oficial(s, ref)
        if ref["fonte"] == "GOINFRA_INFRA":
            decisao = resultado.decisao(s, "Confirme a adequação da GOINFRA e justifique a ausência do preço prioritário.")
            resultado.decididos[-1].update(tipo_normativo="adequacao_fonte", referencias=[ref], exige_confirmacao=True)
            resultado.itens[-1]["decisao_fonte"] = decisao
    mes = max(db.values(), default=None)
    taxas, pendencias = {}, {}
    for regime in catalogo.REGIMES:
        taxa = _bdi_informado(info, regime, mes) or ler_bdi(T.PASTA_UNIDADE / "12 - BDI INFRA", mes, regime)
        if taxa:
            taxas[regime] = taxa
        else:
            pendencias[f"BDI {regime}"] = "confira o quadro de BDI normal e reduzido ou preencha Dados da obra"
    encargos = ler_encargos_sinapi(db["SINAPI"]) if "SINAPI" in db else {}
    return [resultado.dados()], db, taxas, {"mes_planilha": mes, "decisoes_edicao": decisoes,
                                           "pendencias_edicao": pendencias, "encargos": encargos}
