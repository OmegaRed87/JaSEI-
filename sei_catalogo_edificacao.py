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


def descricao_confere(descricao, oficial, *, com_codigo_sinapi=False):
    """Com código SINAPI expresso, permite omitir só a marca de aferição ao fim do nome."""
    a, b = _descricao(descricao), _descricao(oficial)
    if not a or not b:
        return False
    if a == b:
        return True
    if not com_codigo_sinapi:
        return False
    sem_data = re.sub(r"\s+af_(?:0[1-9]|1[0-2])/20[0-9]{2}$", "", b).rstrip(" .")
    return sem_data == a


def unidade_civil(valor):
    un = _descricao(valor).replace(".", "")
    return {"und": "un", "unid": "un", "unidade": "un", "unidades": "un",
            "m^2": "m2", "m^3": "m3"}.get(un, un)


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
    _, desc, un = principal[:3]
    medianas = {}
    origens = dados.get("_proveniencia", {}).get(categoria, {}).get(codigo, {})
    nome_indice = "SINAPI_CIVIL" if fonte == "SINAPI" and dados.get("_descricoes_integrais") else fonte
    base = {"indice": f"{nome_indice}_{mes}.json", "origem": dados.get("_origem")}
    bdi = (dados.get("_bdi_servico") or {}).get(codigo, dados.get("_bdi") or {})
    precos, proveniencia = dict.fromkeys(REGIMES), {}
    for regime, reg in por_regime.items():
        if (fonte == "SICRO" and categoria == "composicao" and regime == "desonerado"
                and not dados.get("_composicao_desonerada")):
            continue
        if not reg or (_descricao(reg[1]), unidade_civil(reg[2])) != (_descricao(desc), unidade_civil(un)):
            continue
        preco = _numero(reg[0])
        if preco is None:
            continue
        if fonte in ("SINAPI", "SICRO"):
            mediana = _numero(reg[3]) if len(reg) > 3 and reg[3] is not None else preco
            if mediana is None:
                continue
            medianas[regime] = float(mediana)
            preco = min(preco, mediana)
        if fonte in ("GOINFRA_CIVIS", "GOINFRA_INFRA") and categoria == "servico":
            taxa = _numero(bdi.get(regime))     # sem BDI declarado o preço já é custo (Total = Material + MO)
            if taxa:
                preco = (preco / (1 + taxa)).quantize(Decimal("0.0001"), ROUND_HALF_UP)
        arq = dados.get("_arquivos", {}).get(regime, {}).get(categoria)
        precos[regime] = float(preco)
        proveniencia[regime] = {**base, **({"arquivo": arq} if arq else {}), **origens.get(regime, {})}
    ref = {"fonte": fonte, "mes": mes, "categoria": categoria, "codigo": codigo, "descricao": desc, "un": un,
           "precos": precos, "proveniencia": {**base, "por_regime": proveniencia}}
    if fonte in ("SINAPI", "SICRO"):
        ref["mediana"] = {r: medianas.get(r) for r in REGIMES}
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


def localizar_servico(item, fontes, meses, cache, *, civil=False):
    """Vincula somente um serviço com descrição integral e unidade iguais, sem adivinhar códigos."""
    import sei_tabelas

    chave = _descricao(item.get("descricao")), unidade_civil(item.get("un") or item.get("unidade"))
    consultas = []
    if not all(chave) or chave[1] in {"-", "vb", "vg", "global", "gl", "verba"}:
        return None, consultas
    for fonte in fontes:
        mes = meses.get(fonte)
        if not MES.fullmatch(_texto(mes)):
            consultas.append(f"{fonte}: sem competência definida")
            continue
        categoria = "servico" if fonte.startswith("GOINFRA") else "composicao"
        if (fonte, mes) not in cache:
            cache[fonte, mes] = (_carregar_indice(fonte, mes) if civil else sei_tabelas.indice(fonte, mes)) or {}
        dados = cache[fonte, mes]
        rotulo = f"{fonte} {mes}"
        if not dados or dados.get("_falhas") or dados.get("_mes", mes) != mes:
            consultas.append(f"{rotulo}: índice indisponível ou inconsistente")
            continue
        indice = (fonte, mes, "descricao")
        if indice not in cache:
            reverso = {}
            for regime in REGIMES:
                for cod, reg in (dados.get(regime) or {}).get(categoria, {}).items():
                    if not isinstance(reg, (list, tuple)) or len(reg) < 3:
                        continue
                    par = _descricao(reg[1]), unidade_civil(reg[2])
                    reverso.setdefault(par, set()).add(cod)
            cache[indice] = reverso
        codigos = cache[indice].get(chave, set())
        if not codigos:
            consultas.append(f"{rotulo}: sem correspondência exata")
            continue
        if len(codigos) > 1:
            consultas.append(f"{rotulo}: códigos ambíguos, confira a composição")
            return None, consultas
        codigo, = codigos
        for regime in REGIMES:
            reg = (dados.get(regime) or {}).get(categoria, {}).get(codigo)
            if reg and (len(reg) < 3 or (_descricao(reg[1]), unidade_civil(reg[2])) != chave
                        or (len(reg[1]) >= 160 and not dados.get("_descricoes_integrais"))):
                consultas.append(f"{rotulo}: descrição truncada ou divergente entre regimes")
                return None, consultas
        ref = _referencia(fonte, mes, dados, categoria, codigo)
        if not any(ref["precos"].values()):
            consultas.append(f"{rotulo}: sem preço utilizável")
            continue
        consultas.append(f"{rotulo}: código {codigo} por descrição integral e unidade")
        return ref, consultas
    return None, consultas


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
    return {"versao": 6, "versao_validacao_civil": U._VERSAO_VALIDACAO_CIVIL, "edicoes": edicoes,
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
    banco.execute("INSERT INTO termos(rowid, descricao) VALUES (?,?)", (linha, descricao))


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
            banco.execute("INSERT INTO usos_modelo VALUES (?,?,?,?,?,?)",
                          (uso["fonte"], uso["categoria"], _codigo_civil(uso["fonte"], uso["codigo"], None),
                           _descricao(uso["descricao"]), unidade_civil(uso["un"]),
                           json.dumps(uso, ensure_ascii=False)))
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


def buscar_servico(catalogo: Path, servico: dict, *, fontes=None) -> dict:
    """Retorna equivalências comprovadas e até 12 candidatos para conferência."""
    descricao = _descricao(servico.get("descricao"))
    un = unidade_civil(servico.get("un") or servico.get("unidade"))
    fonte = _texto(servico.get("fonte")).upper()
    mes = servico.get("mes")
    categoria = _descricao(servico.get("categoria")).replace(" ", "_")
    codigo = _texto(servico.get("codigo") or servico.get("cod"))
    codigo_civil = _codigo_civil("GOINFRA_CIVIS", codigo, None)
    termos = list(dict.fromkeys(re.findall(r"[^\W_]+", descricao)))[:24]
    with closing(sqlite3.connect(Path(catalogo).resolve().as_uri() + "?mode=ro", uri=True)) as banco:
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
        if termos and (fontes is None or fontes):
            consulta = " OR ".join(f'"{t}"' for t in termos)
            permitidas = sorted(fontes) if fontes is not None else []
            filtro = f"AND r.fonte IN ({','.join('?' for _ in permitidas)})" if permitidas else ""
            linhas.update(banco.execute(f"""
                SELECT r.id, r.dados FROM termos JOIN referencias r ON r.id=termos.rowid
                WHERE termos MATCH ? {filtro} ORDER BY (r.unidade = ?) DESC, rank, r.id LIMIT 12
            """, (consulta, *permitidas, un)))
    refs = [json.loads(ref) for ref in linhas.values()]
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
        return (bool(un) and unidade_civil(ref["un"]) == un
                and descricao_confere(descricao, ref["descricao"],
                                     com_codigo_sinapi=bool(codigo and fonte == "SINAPI")))

    resultado = {"oficial": None, "propria": None, "candidatos": refs[:12], "motivo": None}
    if un in ("", "-", "vb", "vg", "verba", "global", "gl", "s/u", "sem unidade"):
        resultado["motivo"] = "serviço ou unidade genérica requer decisão"
        return resultado
    for f, tipo in FONTES.items():
        da_fonte = [ref for ref in refs if ref["fonte"] == f and chave_ok(ref)
                    and ref["categoria"] == (categoria or tipo)]
        truncadas = [ref for ref in da_fonte if ref.get("descricao_truncada") and unidade_civil(ref["un"]) == un
                     and (codigo or descricao.startswith(_descricao(ref["descricao"])))]
        if truncadas:
            resultado["candidatos"] = (truncadas + [ref for ref in refs if ref not in truncadas])[:12]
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
