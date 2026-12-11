"""Índice local de serviços e composições reaproveitáveis para orçamentos civis."""
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
import unicodedata

import openpyxl

from sei_busca import normalizar
import sei_tabelas as T
import sei_tabelas_unidade as U


FONTES = {"SINAPI": "composicao", "GOINFRA_CIVIS": "servico", "ORSE": "composicao"}
REGIMES = ("onerado", "desonerado")
MES = re.compile(r"\d{4}-(?:0[1-9]|1[0-2])")
CENTAVO = Decimal("0.01")


def _texto(valor):
    return str(valor if valor is not None else "").strip()


def _descricao(valor):
    texto = normalizar(unicodedata.normalize("NFKC", _texto(valor)))
    texto = texto.translate(str.maketrans({"″": '"', "”": '"', "×": "x", "⁄": "/", "–": "-"}))
    texto = re.sub(r"(?<=\d),(?=\d)", ".", texto)
    texto = re.sub(r'\s*([()/"])\s*', r"\1", texto)
    texto = re.sub(r"(?<=[\d\"])\s*x\s*(?=\d)", "x", texto)
    return texto.strip(" .")


def unidade_civil(valor):
    un = _descricao(valor).replace(".", "")
    return {"und": "un", "unid": "un", "unidade": "un", "unidades": "un",
            "m^2": "m2", "m^3": "m3"}.get(un, un)


def unidade_compativel(valor):
    un = unidade_civil(valor)
    return "un" if un in ("pc", "peca", "pecas") else un


_TERMOS_OBRA = {
    "alv": "alvenaria", "demol": "demolicao", "pint": "pintura", "rev": "revestimento",
    "elet": "eletroduto eletrico", "imperm": "impermeabilizacao", "inst": "instalacao",
    "fornec": "fornecimento", "assent": "assentamento", "tub": "tubulacao",
    "escav": "escavacao", "conc": "concreto", "arg": "argamassa", "veg": "vegetacao",
    "capina": "limpeza vegetacao", "rocada": "limpeza vegetacao",
    "demolicoes": "demolicao", "instalacoes": "instalacao", "eletrica": "eletrico",
    "impermeabilizacoes": "impermeabilizacao", "escavacoes": "escavacao",
    "tubulacoes": "tubulacao", "vegetacoes": "vegetacao",
}
_SEM_PESO = {"a", "ao", "as", "da", "das", "de", "do", "dos", "e", "em", "o",
             "os", "na", "no", "ou", "para", "por", "um", "uma"}


def _termos_busca(valor):
    tokens = re.findall(r"\d+(?:[./]\d+)*|[^\W\d_]+", _descricao(valor))
    termos = []
    for token in tokens:
        if token in _SEM_PESO:
            continue
        singular = token
        if len(token) > 3 and token.endswith(("as", "os", "es", "is", "us")):
            singular = token[:-1]
        if token in {"capina", "rocada"}:
            termos.append(token)
        termos.extend(_TERMOS_OBRA.get(token, _TERMOS_OBRA.get(singular, singular)).split())
    return termos


def _termo_fts(termo):
    return termo.replace("/", "barra").replace(".", "ponto")


def _texto_fts(valor):
    # O separador interno mantém bitolas como 1/2 e números decimais em um único termo FTS.
    return " ".join(map(_termo_fts, _termos_busca(valor)))


def _numero(valor):
    try:
        numero = Decimal(_texto(valor).replace(",", "."))
    except InvalidOperation:
        return None
    return numero if numero.is_finite() and numero >= 0 else None


def _codigo_civil(fonte, codigo, categoria):
    codigo = U._codigo(codigo)
    if fonte == "GOINFRA_CIVIS" and categoria in (None, "servico") and codigo.isdigit():
        return codigo.zfill(6)
    return codigo


def _fonte_categoria(rotulo, tipo=""):
    rot = _descricao(rotulo)
    t = _descricao(tipo).rstrip(".")
    if rot == "s" or rot.startswith("sinapi"):
        return "SINAPI", "insumo" if "ins" in rot or "ins" in t else "composicao"
    if rot == "i-s":
        return "SINAPI", "insumo"
    if rot in ("g", "i-g") or rot.startswith("goinfra"):
        fonte = "GOINFRA_CIVIS" if "infra" not in rot.removeprefix("goinfra") else "GOINFRA_INFRA"
        categoria = ("material" if rot == "i-g" or "ins" in rot + t or t in ("ma", "mat")
                     else "mao_de_obra" if "mo" in t or rot.endswith(" mo")
                     else "equipamento" if "eq" in t
                     else "servico")
        return fonte, categoria
    if rot.startswith("orse"):
        return "ORSE", "insumo" if "ins" in rot or "ins" in t else "composicao"
    if rot.startswith("sicro"):
        return "SICRO", {"mo": "mao_de_obra", "eq": "equipamento", "ma": "material",
                         "ins": "material"}.get(t, "composicao")
    if rot in ("c", "comp", "composicao"):
        return "propria", "composicao"
    if rot in ("m", "cotacao"):
        return "cotacao", None
    return None, None


def _referencia(fonte, mes, dados, categoria, codigo):
    por_regime = {r: (dados.get(r) or {}).get(categoria, {}).get(codigo) for r in REGIMES}
    publicado = dados.get("_publicado", {}).get(categoria, {}).get(codigo)
    principal = next((reg for reg in por_regime.values() if reg), publicado)
    if not principal:
        return None
    _, desc, un = principal
    origens = dados.get("_proveniencia", {}).get(categoria, {}).get(codigo, {})
    nome_indice = "SINAPI_CIVIL" if fonte == "SINAPI" and dados.get("_descricoes_integrais") else fonte
    base = {"indice": f"{nome_indice}_{mes}.json", "origem": dados.get("_origem")}
    bdi = (dados.get("_bdi_servico") or {}).get(codigo, dados.get("_bdi") or {})
    precos, proveniencia = dict.fromkeys(REGIMES), {}
    for regime, reg in por_regime.items():
        if not reg or (_descricao(reg[1]), unidade_civil(reg[2])) != (_descricao(desc), unidade_civil(un)):
            continue
        preco = _numero(reg[0])
        if preco is None:
            continue
        if fonte == "GOINFRA_CIVIS" and categoria == "servico":
            taxa = _numero(bdi.get(regime))     # sem BDI declarado o preço já é custo (Total = Material + MO)
            if taxa:
                preco = (preco / (1 + taxa)).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        arq = dados.get("_arquivos", {}).get(regime, {}).get(categoria)
        precos[regime] = float(preco)
        proveniencia[regime] = {**base, **({"arquivo": arq} if arq else {}), **origens.get(regime, {})}
    ref = {"fonte": fonte, "mes": mes, "categoria": categoria, "codigo": codigo, "descricao": desc, "un": un,
           "precos": precos, "proveniencia": {**base, "por_regime": proveniencia}}
    if fonte == "SINAPI":
        ref["mediana"] = precos.copy()
    if fonte != "ORSE" and len(desc) == 160 and not dados.get("_descricoes_integrais"):
        ref["descricao_truncada"] = True
    if publicado:
        ref["publicado"] = {"custo": publicado[0], "descricao": publicado[1], "un": publicado[2],
                            **origens.get("publicado", {})}
    return ref


def _categorias(dados, fonte, codigo):
    return {tipo for reg in (*REGIMES, "_publicado") for tipo, itens in (dados.get(reg) or {}).items()
            if _codigo_civil(fonte, codigo, tipo) in itens}


def _carregar_indice(fonte, mes):
    dados = (U.garantir_sinapi_civil(mes) if fonte == "SINAPI" else U.garantir(fonte, mes)) or {}
    if not dados:
        return {}
    conflitos = [aviso for aviso in dados.get("_alertas", [])
                 if re.search(r"o arquivo é de \d{2}/\d{4}, a edição é \d{2}/\d{4}|"
                              r"o título diz .+, a pasta diz |a pasta indica .+, mas o cabeçalho declara",
                              aviso)]
    conflitos.extend(dados.get("_falhas") or [])
    if dados.get("_mes", mes) != mes:
        conflitos.append(f"índice declara a competência {dados['_mes']} para a edição {mes}")
    if conflitos:
        U.MOTIVO[fonte, mes] = "; ".join(conflitos)
        return {}
    U.MOTIVO.pop((fonte, mes), None)
    return dados


def referencia_sugerida(item, data_base, indices):
    """Valida uma chave explícita do caminho civil. O cache vale para o lote da validação."""
    tabela = _descricao(item.get("tabela"))
    fonte, categoria_rotulo = _fonte_categoria(item.get("fonte") or tabela)
    if fonte not in FONTES:
        return None, "informe a fonte oficial do código civil"
    if item.get("fonte") and tabela:
        fonte_tabela, categoria_tabela = _fonte_categoria(tabela)
        if fonte_tabela != fonte:
            return None, "fonte e tabela do código civil divergem"
        categoria_rotulo = categoria_tabela
    mes = data_base.get(fonte) or item.get("mes")
    if not mes:
        if (fonte, None) not in indices:
            indices[fonte, None] = _ultima_edicao(fonte)
        mes = indices[fonte, None]
    if not MES.fullmatch(_texto(mes)) or (item.get("mes") and item["mes"] != mes):
        return None, f"edição de {fonte} incompatível com a data-base"
    if (fonte, mes) not in indices:
        indices[fonte, mes] = _carregar_indice(fonte, mes)
    dados = indices[fonte, mes]
    codigo = item.get("cod")
    categoria = _descricao(item.get("categoria")).replace(" ", "_")
    if tabela in ("s", "g", "i-g", "i-s") or re.search(r"\b(ins|insumo|ref|servico|composicao|mo|eq|mat)\b", tabela):
        if categoria and categoria != categoria_rotulo:
            return None, "categoria indicada diverge da tabela"
        categoria = categoria_rotulo
    categorias = _categorias(dados, fonte, codigo)
    if not categoria:
        if len(categorias) > 1:
            return None, "código ambíguo: informe a categoria"
        categoria = next(iter(categorias), None)
    if categoria not in categorias:
        return None, (U.MOTIVO.get((fonte, mes)) if not dados else None) or (
            f"código ausente em {fonte} {mes} na categoria indicada")
    ref = _referencia(fonte, mes, dados, categoria, _codigo_civil(fonte, codigo, categoria))
    un = unidade_civil(item.get("un") or item.get("unidade"))
    if not un or un != unidade_civil(ref["un"]):
        return None, "unidade do código civil incompatível"
    if ref.get("descricao_truncada"):
        return None, "descrição oficial truncada: confirme o serviço"
    if not _descricao(item.get("descricao")) or _descricao(item["descricao"]) != _descricao(ref["descricao"]):
        return None, "descrição do código civil requer confirmação"
    return ref, _motivo_preco(ref)


def _motivo_preco(ref):
    faltam = [r for r, v in ref["precos"].items() if v is None]
    return f"sem referência para o regime {' e '.join(faltam)}" if faltam else None


def _origem_modelo(arquivo):
    nome = _descricao(arquivo.stem)
    if "r05" in nome and ("pec" in nome or "lote" in nome):
        lote = re.search(r"lote[ _-]*(\d+)", nome)
        return {"arquivo": str(arquivo), "modelo": "PEC R05", "lote": lote[1].zfill(2) if lote else None}
    if "r12" in nome and "petropolis" in nome:
        return {"arquivo": str(arquivo), "modelo": "Jardim Petrópolis R12", "lote": None}
    return {"arquivo": str(arquivo), "modelo": arquivo.stem, "lote": None}


def _formula(valor):
    return valor if isinstance(valor, str) and valor.startswith("=") else None


def _consumo(valor, formula):
    from sei_montagem import _conta

    # Usa a expressão aritmética quando possível, com arredondamento só na parcela de custo.
    conta = _conta(formula)
    return _numero(format(conta, ".15g")) if conta is not None else _numero(valor)


def _alcance(descricao):
    texto = _descricao(descricao)
    if re.search(r"\b(?:sem|exclusive|exclui|exceto) (?:a )?(?:instalacao|montagem)\b", texto):
        return "fornecimento"
    if re.search(r"\b(?:instalacao|instalado|instalada|montagem|assentamento)\b", texto):
        return "fornecimento_e_instalacao" if "fornecimento" in texto else "instalacao"
    if "fornecimento" in texto:
        return "fornecimento"
    return None


def _blocos(ws, formulas, origem):
    bloco = None
    for linha, (row, expr) in enumerate(zip(ws.iter_rows(max_col=10, values_only=True),
                                          formulas.iter_rows(max_col=10, values_only=True)), 1):
        rot, tipo = _descricao(row[0]), _texto(row[1])
        eh_pec = rot in ("ref", "ref:") and _descricao(row[4]) == "consumo"
        eh_jardim = rot in ("tabela", "tipo") and _descricao(row[5]) in ("quant", "consumo")
        if eh_pec or eh_jardim:
            if bloco:
                yield bloco
            # A coluna do código e a posição de consumo variam entre os dois layouts.
            c = int(eh_jardim)
            codigo, descricao, un = _texto(row[c + 1]), _texto(row[c + 2]), _texto(row[c + 3])
            if not (codigo and descricao and un):
                bloco = None
                continue
            local = {**origem, "aba": ws.title, "linha": linha}
            chave = f'{origem["arquivo"]}\0{ws.title}\0{codigo}\0{linha}'
            bloco = {"id": hashlib.sha256(chave.encode()).hexdigest(), "fonte": "propria", "mes": None,
                     "categoria": "composicao", "codigo": codigo, "descricao": descricao, "un": un,
                     "proveniencia": local, "componentes": [], "usos": [], "alcance": _alcance(descricao),
                     "referencia_do_modelo": tipo if eh_jardim and tipo not in ("", "-") else None}
            continue
        if not bloco:
            continue
        if any(_descricao(v).startswith(("custo total", "total da composicao")) for v in row[:4]):
            yield bloco
            bloco = None
            continue
        rotulo = row[0] or (row[1] if c else None)
        codigo, descricao, unidade = row[c + 1:c + 4]
        consumo = _consumo(row[c + 4], _formula(expr[c + 4]))
        if not rotulo or (codigo in (None, "") and consumo is None):
            continue
        fonte, categoria = _fonte_categoria(rotulo, tipo if c else "")
        alias_local = tipo if c and rot == "comp" and tipo not in ("", "-") else None
        bloco["componentes"].append({
            "fonte": fonte, "categoria": categoria, "codigo": _codigo_civil(fonte, codigo, categoria),
            "codigo_local": alias_local,
            "rotulo": _texto(rotulo), "descricao": _texto(descricao), "un": _texto(unidade),
            "consumo": str(consumo) if consumo is not None else None,
            "formula_consumo": _formula(expr[c + 4]), "formula_preco": _formula(expr[c + 5]),
            "preco_historico": _texto(row[c + 5]) or None,
            "observacao": next((_texto(v) for v in row[c + 7:] if isinstance(v, str) and v.strip()), None),
            "proveniencia": {**origem, "aba": ws.title, "linha": linha},
        })
    if bloco:
        yield bloco


def _usos(ws, formulas, origem):
    e_servico = False
    col_preco = None
    for linha, (row, expr) in enumerate(zip(ws.iter_rows(max_col=9, values_only=True),
                                          formulas.iter_rows(max_col=9, values_only=True)), 1):
        item, tabela, codigo, desc, un = row[:5]
        if (_descricao(item) == "item" and _descricao(tabela) in ("tabela", "ref")
                and _descricao(codigo) in ("cod", "codigo")):
            e_servico = True
            col_preco = next((i for i, v in enumerate(row) if _descricao(v).startswith("preco")), None)
            continue
        if not e_servico:
            if linha >= 30:
                break
            continue
        fonte, categoria = _fonte_categoria(tabela)
        if fonte and _texto(codigo) not in ("", "-"):
            yield {"fonte": fonte, "categoria": categoria, "codigo": _codigo_civil(fonte, codigo, categoria),
                   "descricao": _texto(desc), "un": _texto(un), "formula_descricao": _formula(expr[3]),
                   "formula_preco": _formula(expr[col_preco]) if col_preco is not None else None,
                   "alcance": _alcance(desc),
                   "proveniencia": {**origem, "aba": ws.title, "linha": linha, "item": _texto(item)}}


def _modelos(arquivos):
    for arquivo in arquivos:
        origem = _origem_modelo(arquivo)
        with (closing(openpyxl.load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)) as valores,
              closing(openpyxl.load_workbook(arquivo, read_only=True, data_only=False, keep_links=False)) as formulas):
            blocos, usos = [], []
            for ws in valores:
                ler = _blocos if _descricao(ws.title) == "composicoes" else _usos
                (blocos if ler is _blocos else usos).extend(ler(ws, formulas[ws.title], origem))
        yield blocos, usos


def _precos_modelo(bloco, locais, banco, edicoes, pilha):
    if "precos" in bloco:
        return bloco["precos"]
    if bloco["id"] in pilha:
        return dict.fromkeys(REGIMES)
    pilha.add(bloco["id"])
    totais = dict.fromkeys(REGIMES, Decimal(0)) if bloco["componentes"] else dict.fromkeys(REGIMES)
    meses = {}
    for comp in bloco["componentes"]:
        fonte, categoria, codigo = comp["fonte"], comp["categoria"], comp["codigo"]
        ref = None
        if fonte == "propria":
            encontrados = locais.get(comp["codigo_local"] or codigo, [])
            if len(encontrados) == 1:
                local = encontrados[0]
                comp["composicao_id"] = local["id"]
                if unidade_civil(local["un"]) == unidade_civil(comp["un"]):
                    ref = local
                    precos = _precos_modelo(ref, locais, banco, edicoes, pilha)
        elif fonte in edicoes and categoria:
            registro = banco.execute("""
                SELECT dados FROM referencias WHERE codigo=? AND fonte=? AND mes=? AND categoria=?
                  AND json_extract(dados, '$.codigo')=?
            """, (_codigo_civil(fonte, codigo, None), fonte, edicoes[fonte], categoria, codigo)).fetchone()
            ref = json.loads(registro[0]) if registro else None
            if ref and (
                ref.get("descricao_truncada")
                or not comp["un"] or unidade_civil(ref["un"]) != unidade_civil(comp["un"])
                or not comp["descricao"] or _descricao(ref["descricao"]) != _descricao(comp["descricao"])
            ):
                ref = None
            if ref:
                precos = ref["precos"]
                comp["referencia"] = ref
                meses[fonte] = edicoes[fonte]
        if not ref:
            precos = dict.fromkeys(REGIMES)
        consumo = _numero(comp["consumo"])
        comp["precos"] = precos
        for regime in REGIMES:
            preco = _numero(precos[regime])
            if consumo == 0:
                continue
            if totais[regime] is None or preco is None or consumo is None:
                totais[regime] = None
            else:
                totais[regime] += (preco * consumo).quantize(CENTAVO, ROUND_HALF_UP)
    pilha.remove(bloco["id"])
    bloco["data_base_componentes"] = meses
    bloco["precos"] = {r: float(v) if v is not None else None for r, v in totais.items()}
    return bloco["precos"]


def _ultima_edicao(fonte):
    disponiveis = set(T.meses_no_indice(fonte)) | set(U.edicoes(fonte))
    return max((m for m in disponiveis if MES.fullmatch(m)), default=None)


def _selecionar_edicoes(data_base):
    for fonte, mes in data_base.items():
        if fonte in FONTES and not MES.fullmatch(_texto(mes)):
            raise ValueError(f"Competência inválida para {fonte}: {mes!r}")
    edicoes = {}
    for fonte in FONTES:
        mes = data_base.get(fonte) or _ultima_edicao(fonte)
        if mes:
            edicoes[fonte] = mes
    return edicoes


def _caminhos_indice(fonte, mes):
    yield T.INDICE / f"{fonte}_{mes}.json"
    if fonte == "SINAPI":
        yield T.INDICE / f"SINAPI_CIVIL_{mes}.json"


def _estado_arquivo(caminho):
    try:
        st = caminho.stat()
        return [st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
    except FileNotFoundError:
        return None


def _estado(arquivos, edicoes):
    indices = [p for fonte, mes in edicoes.items() for p in _caminhos_indice(fonte, mes)]
    return {"versao": 7, "versao_validacao_civil": U._VERSAO_VALIDACAO_CIVIL, "edicoes": edicoes,
            "arquivos": {str(p): _estado_arquivo(p) for p in [*arquivos, *indices]},
            "sinapi": U.entradas_sinapi_civil(edicoes["SINAPI"]) if "SINAPI" in edicoes else {},
            "goinfra_civis": U.entradas_civis(edicoes["GOINFRA_CIVIS"]) if "GOINFRA_CIVIS" in edicoes else {},
            "orse": U.entradas_orse(edicoes["ORSE"]) if "ORSE" in edicoes else {}}

def _assinatura(estado):
    return hashlib.sha256(json.dumps(estado, sort_keys=True).encode()).hexdigest()


def _atual(destino, assinatura):
    if not destino.is_file():
        return False
    try:
        with closing(sqlite3.connect(destino.as_uri() + "?mode=ro", uri=True)) as banco:
            return banco.execute("SELECT valor FROM metadados WHERE chave='assinatura'").fetchone() == (assinatura,)
    except sqlite3.DatabaseError:
        return False


def _inserir(banco, ref):
    descricao = _descricao(ref["descricao"])
    un = unidade_civil(ref["un"])
    chave = _codigo_civil(ref["fonte"], ref["codigo"], None)
    linha = banco.execute(
        "INSERT INTO referencias(fonte, mes, categoria, codigo, descricao, unidade, truncada, dados) VALUES (?,?,?,?,?,?,?,?)",
        (ref["fonte"], ref["mes"], ref["categoria"], chave, descricao, un, bool(ref.get("descricao_truncada")),
         json.dumps(ref, ensure_ascii=False)),
    ).lastrowid
    banco.execute("INSERT INTO termos(rowid, descricao) VALUES (?,?)", (linha, _texto_fts(descricao)))


def _importar_fonte(banco, fonte, mes, estado_indices):
    indice = _carregar_indice(fonte, mes)
    for caminho in _caminhos_indice(fonte, mes):
        estado_indices[str(caminho)] = _estado_arquivo(caminho)
    chaves = {(tipo, codigo) for regime in (*REGIMES, "_publicado")
              for tipo, itens in (indice.get(regime) or {}).items() for codigo in itens}
    for tipo, codigo in sorted(chaves):
        ref = _referencia(fonte, mes, indice, tipo, codigo)
        if ref:
            _inserir(banco, ref)
    return bool(indice)


def _indexar(banco, modelos, edicoes, estado):
    banco.executescript("""
        CREATE TABLE metadados(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
        CREATE TABLE referencias(id INTEGER PRIMARY KEY, fonte TEXT, mes TEXT, categoria TEXT,
                                 codigo TEXT, descricao TEXT, unidade TEXT, truncada INTEGER, dados TEXT);
        CREATE INDEX por_descricao ON referencias(descricao, unidade);
        CREATE INDEX por_codigo ON referencias(codigo, fonte, mes, categoria);
        CREATE INDEX por_descricao_truncada ON referencias(unidade, descricao) WHERE truncada=1;
        CREATE VIRTUAL TABLE termos USING fts5(descricao);
        CREATE TABLE usos_modelo(fonte TEXT, categoria TEXT, codigo TEXT, descricao TEXT, unidade TEXT, dados TEXT);
        CREATE VIRTUAL TABLE termos_usos USING fts5(descricao);
        CREATE INDEX uso_por_descricao ON usos_modelo(descricao, unidade);
    """)
    pendencias = {}
    for fonte, mes in edicoes.items():
        if not _importar_fonte(banco, fonte, mes, estado["arquivos"]):
            pendencias[fonte] = U.MOTIVO.get((fonte, mes), "edição indisponível")
    banco.executemany("INSERT INTO metadados VALUES (?,?)", (
        ("assinatura", _assinatura(estado)), ("edicoes", json.dumps(edicoes)),
        ("fontes", json.dumps(estado, ensure_ascii=False)),
        ("pendencias", json.dumps(pendencias, ensure_ascii=False)),
    ))
    for blocos, usos in _modelos(modelos):
        locais = {}
        for bloco in blocos:
            locais.setdefault(bloco["codigo"], []).append(bloco)
        for uso in usos:
            linha = banco.execute("INSERT INTO usos_modelo VALUES (?,?,?,?,?,?)",
                          (uso["fonte"], uso["categoria"], _codigo_civil(uso["fonte"], uso["codigo"], None),
                           _descricao(uso["descricao"]), unidade_civil(uso["un"]),
                           json.dumps(uso, ensure_ascii=False))).lastrowid
            banco.execute("INSERT INTO termos_usos(rowid, descricao) VALUES (?,?)",
                          (linha, _texto_fts(uso["descricao"])))
            if uso["fonte"] == "propria":
                for bloco in locais.get(uso["codigo"], []):
                    bloco["usos"].append(uso["proveniencia"])
        for bloco in blocos:
            _precos_modelo(bloco, locais, banco, edicoes, set())
            _inserir(banco, bloco)
    # As referências dos componentes são consultadas antes de acrescentar os usos dos modelos.
    usos_oficiais = banco.execute("""
        SELECT r.id, json_extract(u.dados, '$.proveniencia') FROM usos_modelo u JOIN referencias r
        ON r.codigo=u.codigo AND r.fonte=u.fonte AND r.categoria=u.categoria
          AND r.descricao=u.descricao AND r.unidade=u.unidade AND r.truncada=0
          AND json_extract(r.dados, '$.codigo')=json_extract(u.dados, '$.codigo')
        WHERE u.fonte<>'propria' ORDER BY r.id, u.rowid
    """)
    for ref_id, usos in groupby(usos_oficiais, key=lambda linha: linha[0]):
        origens = [json.loads(origem) for _, origem in usos]
        banco.execute("UPDATE referencias SET dados=json_set(dados, '$.usos', json(?)) WHERE id=?",
                      (json.dumps(origens, ensure_ascii=False), ref_id))

def preparar_catalogo(destino: Path, modelos: list[Path], data_base: dict[str, str]) -> Path:
    """Publica o SQLite no arquivo indicado ou como catalogo.sqlite em um diretório existente."""
    destino = Path(destino)
    if destino.is_dir():
        destino /= "catalogo.sqlite"
    arquivos = sorted({Path(p).resolve(strict=True) for p in modelos})
    edicoes = _selecionar_edicoes(data_base)
    estado = _estado(arquivos, edicoes)
    if _atual(destino.resolve(), _assinatura(estado)):
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destino.parent, prefix=f".{destino.name}-", delete=False) as tmp:
        caminho = Path(tmp.name)
    try:
        with closing(sqlite3.connect(caminho)) as banco, banco:
            _indexar(banco, arquivos, edicoes, estado)
        if estado != _estado(arquivos, edicoes):
            raise RuntimeError("As fontes do catálogo mudaram durante a importação")
        os.replace(caminho, destino)
    finally:
        caminho.unlink(missing_ok=True)
    return destino


_LIMITE_CANDIDATOS = 30


def _qualificadores(valor):
    termos = _termos_busca(valor)
    return {(a, b) for a, b in zip(termos, termos[1:]) if a in {"com", "sem"}}


def _candidatos_fts(banco, servico, fontes, un):
    descricao_consulta = servico.get("descricao")
    qualificadores = _qualificadores(descricao_consulta)
    termos = set(_texto_fts(descricao_consulta).split()) - {"com", "sem"}
    apoio = set(_texto_fts(servico.get("grupo")).split()) - termos
    if not termos:
        return {}
    consulta = " OR ".join(f'"{t}"' for t in sorted(termos)[:24])
    unidades = ("un", "pc", "peca", "pecas") if unidade_compativel(un) == "un" else (un,) * 4
    tem_historico = banco.execute("SELECT 1 FROM sqlite_master WHERE name='termos_usos'").fetchone()
    # Catálogos antigos continuam consultáveis até a próxima publicação por preparar_catalogo.
    if not tem_historico:
        originais = re.findall(r"[^\W_]+", _descricao(servico.get("descricao")))
        consulta = " OR ".join([consulta, *(f'"{t}"' for t in originais[:24])])
    medidas = {t for t in termos if t[0].isdigit()}
    literais = termos & {"capina", "rocada"}
    termos_escopo = set(_texto_fts("material materiais fornecimento fornecimentos").split())
    objeto = termos - medidas - termos_escopo
    objeto -= {_termo_fts(b) for _, b in qualificadores}

    def relevancia(encontrados):
        return len(objeto & encontrados), len(medidas & encontrados), len(literais & encontrados)

    def nota_objeto(descricao):
        palavras, bitolas, literais_ok = relevancia(set(_texto_fts(descricao).split()))
        return (palavras * (len(medidas) + 1) + bitolas) * (len(literais) + 1) + literais_ok

    banco.create_function("nota_objeto", 1, nota_objeto, deterministic=True)
    candidatos = {}
    ordem_escopo = ordem_escopo_historico = ""
    if qualificadores:
        opostos = {("sem" if a == "com" else "com", b) for a, b in qualificadores} - qualificadores

        def nota_escopo(descricao):
            encontrados = _qualificadores(descricao)
            return len(qualificadores & encontrados) - len(opostos & encontrados)

        banco.create_function("nota_escopo", 1, nota_escopo, deterministic=True)
        ordem_escopo = "nota_escopo(r.descricao) DESC, "
        ordem_escopo_historico = "nota_escopo(oficial) DESC, "
    for fonte, categoria in FONTES.items():
        if fontes is not None and fonte not in fontes:
            continue
        consultas = [(f"""
            SELECT r.id, r.dados, r.descricao, r.descricao FROM termos JOIN referencias r ON r.id=termos.rowid
            WHERE termos MATCH ? AND r.fonte=? AND r.categoria=?
            ORDER BY (r.unidade IN (?,?,?,?)) DESC, nota_objeto(r.descricao) DESC, {ordem_escopo}rank, r.id LIMIT 90
        """, (consulta, fonte, categoria, *unidades)), (f"""
            SELECT r.id, r.dados, r.descricao, r.descricao FROM termos JOIN referencias r ON r.id=termos.rowid
            WHERE termos MATCH ? AND r.fonte=? AND r.categoria<>?
            ORDER BY nota_objeto(r.descricao) DESC, {ordem_escopo}rank, r.id LIMIT 12
        """, (consulta, fonte, categoria))]
        if tem_historico:
            consultas.append((f"""
                SELECT id, dados, descricao, oficial FROM (
                    SELECT r.id, r.dados, u.descricao, r.descricao AS oficial, rank AS relevancia,
                           (r.unidade IN (?,?,?,?)) AS unidade_ok,
                           nota_objeto(u.descricao) AS objeto,
                           ROW_NUMBER() OVER (PARTITION BY r.id ORDER BY
                               nota_objeto(u.descricao) DESC, rank, u.rowid) AS posicao
                    FROM termos_usos
                    JOIN usos_modelo u ON u.rowid=termos_usos.rowid
                    JOIN referencias r ON r.fonte=u.fonte AND r.categoria=u.categoria AND r.codigo=u.codigo
                      AND json_extract(r.dados, '$.codigo')=json_extract(u.dados, '$.codigo')
                    WHERE termos_usos MATCH ? AND r.fonte=? AND r.categoria=? AND r.unidade=u.unidade
                ) AS r
                WHERE posicao=1
                ORDER BY unidade_ok DESC, objeto DESC, {ordem_escopo_historico}relevancia, id
                LIMIT 90
            """, (*unidades, consulta, fonte, categoria)))
        for sql, params in consultas:
            for id_, dados, descricao, oficial in banco.execute(sql, params):
                encontrados = set(_texto_fts(descricao).split()) - {"com", "sem"}
                comuns = termos & encontrados
                escopo = nota_escopo(oficial) if qualificadores else 0
                nota = (*relevancia(encontrados), escopo, len(comuns), len(apoio & encontrados),
                        len(comuns) / len(encontrados) if encontrados else 0)
                if id_ not in candidatos or nota > candidatos[id_][1]:
                    candidatos[id_] = dados, nota
    return candidatos


def _linhas_equivalencia(banco, servico):
    descricao = _descricao(servico.get("descricao"))
    un = unidade_civil(servico.get("un") or servico.get("unidade"))
    codigo = _texto(servico.get("codigo") or servico.get("cod"))
    codigo_civil = _codigo_civil("GOINFRA_CIVIS", codigo, None)
    linhas = dict(banco.execute("SELECT id,dados FROM referencias WHERE descricao=? AND unidade=?", (descricao, un)))
    # O nome histórico ajuda a encontrar o código. A equivalência usa a descrição da edição selecionada.
    linhas.update(banco.execute("""
        SELECT r.id, r.dados FROM usos_modelo u JOIN referencias r
        ON r.fonte=u.fonte AND r.categoria=u.categoria AND r.codigo=u.codigo
        WHERE u.descricao=? AND u.unidade=? AND r.unidade=u.unidade AND u.fonte<>'propria'
    """, (descricao, un)))
    linhas.update(banco.execute("""
        SELECT id, dados FROM referencias WHERE truncada=1 AND unidade=?
          AND substr(?, 1, length(descricao))=descricao
    """, (un, descricao)))
    homonimos = set(banco.execute("""
        SELECT DISTINCT r.fonte, r.codigo FROM referencias r JOIN referencias h
        ON h.codigo=r.codigo AND h.fonte=r.fonte AND h.categoria<>r.categoria
        WHERE (r.descricao=? AND r.unidade=?)
           OR (r.codigo=? OR (r.codigo=? AND r.fonte='GOINFRA_CIVIS'))
    """, (descricao, un, codigo, codigo_civil)))
    if codigo:
        linhas.update(banco.execute(
            "SELECT id,dados FROM referencias WHERE codigo=? OR (codigo=? AND fonte='GOINFRA_CIVIS')",
            (codigo, codigo_civil)))
    return linhas, homonimos


def gerar_candidatos(banco, servico, linhas, *, fontes=None):
    un = unidade_civil(servico.get("un") or servico.get("unidade"))
    aproximados = _candidatos_fts(banco, servico, fontes, un)
    notas = {id_: nota for id_, (_, nota) in aproximados.items()}
    prioridade = {f: i for i, f in enumerate(FONTES)}
    candidatos = {**{id_: dados for id_, (dados, _) in aproximados.items()}, **linhas}
    refs = [(id_, json.loads(dados)) for id_, dados in candidatos.items()]
    if fontes is not None:
        refs = [(id_, ref) for id_, ref in refs if ref["fonte"] == "propria" or ref["fonte"] in fontes]
    refs.sort(key=lambda par: (
        unidade_compativel(par[1]["un"]) != unidade_compativel(un),
        prioridade.get(par[1]["fonte"], len(prioridade)),
        par[1]["categoria"] != FONTES.get(par[1]["fonte"]),
        par[0] not in linhas,
        tuple(-v for v in notas.get(par[0], (0,) * 7)),
        par[0],
    ))
    refs = [ref for _, ref in refs]
    # Preserve alternativas oficiais de outras fontes e insumos para as adaptações.
    reservadas = []
    for f, tipo in FONTES.items():
        reservadas.extend([r for r in refs if r["fonte"] == f and r["categoria"] == tipo
                           and unidade_compativel(r["un"]) == unidade_compativel(un)][:5])
    reservadas.extend([r for r in refs if r["fonte"] in FONTES
                       and r["categoria"] != FONTES[r["fonte"]]][:4])
    ids_reservados = {id(r) for r in reservadas}
    escolhidas = [r for r in refs if id(r) not in ids_reservados][:_LIMITE_CANDIDATOS - len(reservadas)]
    ids_escolhidos = ids_reservados | {id(r) for r in escolhidas}
    return [r for r in refs if id(r) in ids_escolhidos]


def resolver_equivalencia(servico, linhas, homonimos, *, fontes=None):
    descricao = _descricao(servico.get("descricao"))
    un = unidade_civil(servico.get("un") or servico.get("unidade"))
    fonte = _texto(servico.get("fonte")).upper()
    mes = servico.get("mes")
    categoria = _descricao(servico.get("categoria")).replace(" ", "_")
    codigo = _texto(servico.get("codigo") or servico.get("cod"))
    refs = [json.loads(dados) for dados in linhas.values()]
    if fontes is not None:
        refs = [ref for ref in refs if ref["fonte"] == "propria" or ref["fonte"] in fontes]
    def chave_ok(ref):
        return (
            (not fonte or ref["fonte"].upper() == fonte)
            and (not mes or ref["mes"] == mes)
            and (not categoria or ref["categoria"] == categoria)
            and (not codigo or ref["codigo"] == _codigo_civil(ref["fonte"], codigo, ref["categoria"]))
        )

    def equivalente(ref):
        return bool(descricao and un and _descricao(ref["descricao"]) == descricao and unidade_civil(ref["un"]) == un)

    resultado = {"oficial": None, "propria": None, "motivo": None}
    if un in ("", "-", "vb", "vg", "verba", "global", "gl", "s/u", "sem unidade"):
        resultado["motivo"] = "serviço ou unidade genérica requer decisão"
        return resultado
    for f, tipo in FONTES.items():
        da_fonte = [ref for ref in refs if ref["fonte"] == f and chave_ok(ref)
                    and ref["categoria"] == (categoria or tipo)]
        truncadas = [ref for ref in da_fonte if ref.get("descricao_truncada") and unidade_civil(ref["un"]) == un
                     and (codigo or descricao.startswith(_descricao(ref["descricao"])))]
        if truncadas:
            resultado["motivo"] = f"descrição oficial truncada em {f}: confirme a referência"
            return resultado
        candidatas = [ref for ref in da_fonte if equivalente(ref)]
        if not categoria and any((f, _codigo_civil(f, ref["codigo"], None)) in homonimos for ref in candidatas):
            resultado["motivo"] = "código ambíguo: informe a categoria"
            return resultado
        if len(candidatas) > 1:
            resultado["motivo"] = f"mais de um código equivalente em {f}: confirme a referência"
            return resultado
        if candidatas:
            resultado.update(oficial=candidatas[0], motivo=_motivo_preco(candidatas[0]))
            return resultado
        if codigo and fonte == f and not categoria and (f, _codigo_civil(f, codigo, None)) in homonimos:
            resultado["motivo"] = "código ambíguo: informe a categoria"
            return resultado
    proprias = [ref for ref in refs if ref["fonte"] == "propria" and chave_ok(ref) and equivalente(ref)]
    if len(proprias) == 1 and proprias[0]["componentes"]:
        resultado.update(propria=proprias[0], motivo=_motivo_preco(proprias[0]))
    else:
        resultado["motivo"] = ("mais de uma composição própria equivalente: confirme a receita"
                               if len(proprias) > 1 else "nenhuma equivalência comprovada na data-base")
    return resultado


def buscar_servico(catalogo: Path, servico: dict, *, fontes=None) -> dict:
    """Retorna equivalências comprovadas e até 30 candidatos para conferência."""
    with closing(sqlite3.connect(Path(catalogo).resolve().as_uri() + "?mode=ro", uri=True)) as banco:
        linhas, homonimos = _linhas_equivalencia(banco, servico)
        busca = resolver_equivalencia(servico, linhas, homonimos, fontes=fontes)
        busca["candidatos"] = gerar_candidatos(banco, servico, linhas, fontes=fontes)
    return busca
