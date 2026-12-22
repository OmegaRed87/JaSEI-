"""Transcrição local e conciliação do levantamento de remanescentes da edificação."""

from collections import Counter, defaultdict
from contextlib import nullcontext
from decimal import Decimal, DecimalException, ROUND_HALF_UP
import csv
import fcntl
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from shutil import copyfile
from tempfile import TemporaryDirectory

import sei_unidades
from jasei import analise as AN, nucleo as N
from jasei.ia import etapas, piloto
from sei_busca import normalizar
from sei_normas_edificacao import verba
from sei_texto import so_digitos


_TAREFA = "levantamento_edificacao"
_COMANDO = "transcrever-remanescentes.md"
_FALTA_LEVANTAMENTO = "falta o levantamento do que resta executar"
_MARCA_PAGINA = re.compile(r"^--- página (\d+)\b.*---\s*$")
_IMAGEM_PAGINA = re.compile(r"(.+)_img_p([1-9]\d*)(?:_.*)?$")
_ORDINAL = re.compile(r"^(\d{3})_")
_NUMERO_BR = re.compile(r"[+-]?(?:\d+,\d+|\d{1,3}(?:\.\d{3})+(?:,\d+)?)")
_NUMERO = re.compile(r"[+-]?\d+(?:\.\d+)?")
_COLUNAS_RESIDUAIS = {"a concluir", "residual", "a executar", "remanescente", "saldo", "saldo a executar",
                      "quantidade remanescente", "quantidade a concluir"}
_COLUNAS_PROJETO = {"quantidade", "quantidade de projeto", "quantidade prevista", "quantitativo",
                    "qtd", "qtd.", "qtde", "qtde.", "quant", "quant.", "projeto", "quantidade a executar", "a executar"}
_TRACOS = {"-", "–", "—"}
_UNIDADES = {"und": "un", "unid": "un", "unidade": "un", "pç": "un", "pc": "un",
             "m²": "m2", "m³": "m3"}
_CAMPOS_LINHA = {
    "tipo", "descricao", "bloco", "grupo", "un", "localizacao", "ambiente", "memoria",
    "operacao", "operandos", "desconto", "multiplicador", "valor", "coluna", "projeto",
    "executado", "remanescente", "motivo",
}


def _texto(valor):
    return valor.strip() if isinstance(valor, str) else ""


def _normal(valor):
    return normalizar(_texto(valor))


def _decimal(valor):
    if isinstance(valor, (int, float, Decimal)) and not isinstance(valor, bool):
        numero = Decimal(str(valor))
        if numero.is_finite():
            return numero
        raise ValueError("valor ilegível ou ausente")
    valor = _texto(valor).replace("−", "-")
    if _NUMERO_BR.fullmatch(valor):
        return Decimal(valor.replace(".", "").replace(",", "."))
    if _NUMERO.fullmatch(valor):
        return Decimal(valor)
    raise ValueError("valor ilegível ou ausente")


def _origem(linha):
    return {campo: linha[campo] for campo in ("documento", "pagina", "linha", "arquivo", "aba", "linhas_da_nota")
            if campo in linha}


def _registro(linha, motivo):
    return {"id": linha["id"], "origem": _origem(linha), "motivo": motivo,
            "linha_transcrita": linha}


def _identidade(linha):
    un = _normal(linha.get("un")).rstrip(".")
    return (_normal(linha.get("descricao")), _normal(linha.get("bloco")), _UNIDADES.get(un, un))


def _parcela(linha):
    operacao = linha.get("operacao", "valor")
    operandos = linha.get("operandos", [linha.get("valor")])
    if not isinstance(operandos, list) or not operandos:
        raise ValueError("faltam operandos")
    numeros = [_decimal(v) for v in operandos]
    if operacao == "valor" and len(numeros) == 1:
        quant = numeros[0]
    elif operacao == "produto":
        quant = Decimal(1)
        for numero in numeros:
            quant *= numero
    elif operacao == "soma":
        quant = sum(numeros, Decimal(0))
    elif operacao == "subtracao" and len(numeros) >= 2:
        quant = numeros[0] - sum(numeros[1:])
    else:
        raise ValueError("operação ou operandos inválidos")
    if linha.get("desconto") is not None:
        quant -= _decimal(linha["desconto"])
    if linha.get("multiplicador") is not None:
        quant *= _decimal(linha["multiplicador"])
    if quant < 0:
        raise ValueError("parcela calculada negativa")
    return {"id": linha["id"], "origem": _origem(linha), "ambiente": _texto(linha.get("ambiente")),
            "un": linha["un"], "operacao": operacao, "operandos": operandos,
            "desconto": linha.get("desconto"), "multiplicador": linha.get("multiplicador"),
            "valor_transcrito": linha.get("valor"), "quant": quant}


def _valor(tipo, quant, linhas):
    return {"tipo": tipo, "quant": quant, "origens": [_origem(linha) for linha in linhas]}


def _arredondado(quant, publicado):
    return quant.quantize(Decimal(1).scaleb(publicado.as_tuple().exponent), rounding=ROUND_HALF_UP)


def _confere_total(soma, total):
    publicado = total["quant"]
    return (publicado == _arredondado(soma["quant"], publicado)
            or any(p["tipo"] == "soma_parcelas_publicadas"
                   and p["expoente_publicado"] <= publicado.as_tuple().exponent
                   and _arredondado(p["quant"], publicado) == publicado
                   for p in soma.get("publicados", ())))


def _publicacao_direta(valor):
    return valor["tipo"] == "total_declarado" or valor.get("publicacao_direta", False)


def _ordem_medida(valor):
    if valor["tipo"] == "residual":
        return 0, 0
    if not _publicacao_direta(valor):
        return 1, 0
    return 2, valor["quant"].as_tuple().exponent


def _quantidades_conferem(valores):
    if not valores:
        return True
    if all(_publicacao_direta(v) for v in valores):
        precisa = min(valores, key=_ordem_medida)["quant"]
        return all(_arredondado(precisa, v["quant"]) == v["quant"] for v in valores)
    calculadas = [v for v in valores if v["tipo"] == "soma_ambientes" and not _publicacao_direta(v)]
    quantidades = {v["quant"] for v in valores
                   if not (_publicacao_direta(v) and any(_confere_total(soma, v) for soma in calculadas))}
    return len(quantidades) <= 1


def _medida(linhas, resultado):
    """Calcula uma quantidade por residual ou memória, com as alternativas declaradas."""
    valores, parcelas = [], []
    incompleta = False
    elegiveis, linhas_parcelas, parcelas_publicadas = [], [], []
    for linha in linhas:
        try:
            tipo = linha["tipo"]
            if tipo == "parcela":
                parcela = _parcela(linha)
                parcelas.append(parcela)
                linhas_parcelas.append(linha)
                try:
                    declarado = _decimal(linha.get("valor"))
                except ValueError:
                    continue
                if declarado != _arredondado(parcela["quant"], declarado):
                    incompleta |= (linha.get("remanescente") is True or linha.get("_do_projeto"))
                    resultado["divergencias"].append({
                        "linhas": [linha["id"]],
                        "valores": [_valor("parcela_calculada", parcela["quant"], [linha]),
                                    _valor("parcela_transcrita", declarado, [linha])],
                        "motivo": "parcela calculada diverge do valor transcrito",
                    })
                else:
                    parcelas_publicadas.append(declarado)
            elif tipo == "total":
                quant = _decimal(linha.get("valor"))
                if quant < 0:
                    raise ValueError("total negativo")
                total = _valor("total_declarado", quant, [linha])
                valores.append(total)
                if (linha.get("remanescente") is True or linha.get("_do_projeto")):
                    elegiveis.append(total)
            elif tipo == "residual":
                quant = _decimal(linha.get("valor"))
                residual = _valor("residual", quant, [linha])
                valores.append(residual)
                elegiveis.append(residual)
                parcelas.append(dict(id=linha["id"], origem=_origem(linha),
                                     ambiente=_texto(linha.get("ambiente")), un=linha["un"],
                                     operacao="valor", operandos=[linha["valor"]],
                                     valor_transcrito=linha["valor"], quant=max(quant, Decimal(0))))
                if quant < 0:
                    resultado["avisos"].append({
                        "id": linha["id"], "origem": _origem(linha),
                        "mensagem": f'Residual {linha["valor"]} convertido em zero.',
                    })
            else:
                raise ValueError(linha.get("motivo") or "parcela da memória sem transcrição legível")
        except (ValueError, DecimalException) as erro:
            incompleta = True
            resultado["pendencias"].append(_registro(linha, str(erro)))

    if linhas_parcelas:
        ids_parcelas = {linha["id"] for linha in linhas_parcelas}
        soma = _valor("soma_ambientes", sum(p["quant"] for p in parcelas if p["id"] in ids_parcelas), linhas_parcelas)
        soma["publicacao_direta"] = len(linhas_parcelas) == 1 and all(
            p["operacao"] == "valor" and p.get("desconto") is None and p.get("multiplicador") is None
            for p in parcelas if p["id"] in ids_parcelas)
        soma["publicados"] = []
        if len(parcelas_publicadas) == len(linhas_parcelas):
            publicada = _valor("soma_parcelas_publicadas", sum(parcelas_publicadas), linhas_parcelas)
            publicada["expoente_publicado"] = max(p.as_tuple().exponent for p in parcelas_publicadas)
            soma["publicados"].append(publicada)
        totais_compativeis = [v for v in valores if v["tipo"] == "total_declarado"
                              and not soma["publicacao_direta"] and _confere_total(soma, v)]
        soma["publicados"].extend(totais_compativeis)
        valores = [v for v in valores if v not in totais_compativeis]
        valores.insert(0, soma)
        if all((linha.get("remanescente") is True or linha.get("_do_projeto")) for linha in linhas_parcelas):
            elegiveis = [v for v in elegiveis if v not in totais_compativeis]
            elegiveis.insert(0, soma)
    residuais = [v for v in elegiveis if v["tipo"] == "residual"]
    if residuais:
        elegiveis = residuais
    concordam = _quantidades_conferem(elegiveis)
    apta = elegiveis and (not incompleta or bool(residuais)) and concordam
    return {"linhas": linhas, "valores": valores, "parcelas": parcelas,
            "conflito": not concordam or (incompleta and bool(elegiveis)),
            "escolha": min(elegiveis, key=_ordem_medida) if apta else None}


def _conciliar_local(identidade, local, medidas, resultado, bloqueada):
    linhas = [linha for medida in medidas for linha in medida["linhas"]]
    valores = [valor for medida in medidas for valor in medida["valores"]]
    ids = [linha["id"] for linha in linhas]
    escolhas = [m["escolha"] for m in medidas if m["escolha"]] if not bloqueada else []
    escolha = min(escolhas, key=_ordem_medida, default=None)
    conflito_medidas = any(m["conflito"] for m in medidas)
    if escolha:
        residual = escolha["tipo"] == "residual"
        comparaveis = [v for v in escolhas if (v["tipo"] == "residual") == residual]
        concordam = (len({max(v["quant"], Decimal(0)) for v in comparaveis}) == 1 if residual
                     else _quantidades_conferem(comparaveis))
        if not concordam or (not residual and conflito_medidas):
            escolha = None
    conflito = not _quantidades_conferem(valores)
    if conflito:
        resultado["divergencias"].append({
            "linhas": ids, "localizacao": local, "valores": valores,
            "escolhido": escolha,
            "motivo": "quantidades diferentes para o mesmo serviço e localização",
        })
    if escolha is None:
        pendentes = {p.get("id") for p in resultado["pendencias"] if isinstance(p, dict)}
        for linha in linhas:
            if linha["id"] not in pendentes:
                motivo = ("divergência entre quantidades publicadas ou calculadas"
                          if conflito or conflito_medidas else "quantidade a concluir sem confirmação")
                resultado["pendencias"].append(_registro(linha, motivo))
        return

    # Usa a descrição e unidade transcritas da fonte escolhida.
    principal = next(linha for linha in linhas if _origem(linha) == escolha["origens"][0])
    if len({_normal(linha.get("grupo")) for linha in linhas if linha.get("grupo")}) > 1:
        for linha in linhas:
            resultado["pendencias"].append(_registro(linha, "grupos divergentes para a mesma medição"))
        return
    if len(medidas) > 1:
        resultado["avisos"].append({
            "mensagem": "Medições da mesma localização conciliadas em um único serviço.",
            "origens": [_origem(linha) for linha in linhas],
        })
    indicadas = {(ref["fonte"], ref["codigo"]) for linha in linhas if (ref := linha.get("referencia_informada"))}
    if len(indicadas) > 1:
        for linha in linhas:
            resultado["pendencias"].append(_registro(linha, "referências divergentes para a mesma medição"))
        return
    chave = [*identidade, local]
    referencia = {}
    if indicadas:
        fonte, codigo = indicadas.pop()
        referencia = {"referencia_informada": {"fonte": fonte, "codigo": codigo}}
        chave.extend([fonte, codigo])
    if not local:
        chave.append(ids[0])
    resultado["servicos"].append({
        "id": _hash(chave)[:20], "linhas": ids, "localizacao": _texto(principal.get("localizacao")), **referencia,
        **{campo: _texto(principal.get(campo)) for campo in ("bloco", "grupo", "descricao", "un")},
        "quant": max(escolha["quant"], Decimal(0)), "origem_quantidade": escolha,
        "origens": [_origem(linha) for linha in linhas],
        "parcelas": [parcela for medida in medidas for parcela in medida["parcelas"]],
    })


def conciliar_linhas(linhas: list[dict]) -> dict:
    """Concilia linhas transcritas. As quantidades retornadas são Decimal."""
    resultado = {chave: [] for chave in ("servicos", "excluidas", "pendencias", "divergencias", "avisos")}
    agrupadas = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    bloqueadas = set()
    for original in linhas:
        linha = dict(original)
        linha.setdefault("id", f'{linha["documento"]}:{linha["pagina"]}:{linha["linha"]}')
        tipo = linha.get("tipo")
        identidade = _identidade(linha)
        local = _normal(linha.get("localizacao"))
        if tipo in ("excluir", "subtotal", "projeto"):
            resultado["excluidas"].append(_registro(linha, linha.get("motivo") or tipo))
            continue
        if tipo == "residual" and _normal(linha.get("coluna")) in _COLUNAS_RESIDUAIS:
            try:
                _decimal(linha.get("valor"))
            except ValueError:
                bloqueadas.add((identidade, local))
                if _texto(linha.get("valor")) in _TRACOS:
                    resultado["excluidas"].append(_registro(linha, "traço na coluna a concluir"))
                else:
                    resultado["pendencias"].append(_registro(linha, "residual ilegível ou ausente"))
                continue
        elif tipo == "residual":
            resultado["pendencias"].append(_registro(linha, "coluna a concluir sem identificação"))
            continue

        memoria = _texto(linha.get("memoria"))
        na_memoria = tipo == "pendente" and memoria
        if ((tipo not in ("residual", "parcela", "total") and not na_memoria)
                or not all(identidade)
                or not _texto(linha.get("grupo")) or identidade[2] in {"genérica", "generica"} or verba(linha)):
            resultado["pendencias"].append(_registro(linha, linha.get("motivo") or
                                                     "linha sem serviço ou unidade identificável"))
            continue
        chave = (linha["documento"], memoria) if memoria and tipo != "residual" else (linha["id"],)
        agrupadas[identidade][local][chave].append(linha)

    for identidade, locais in agrupadas.items():
        for local, memorias in locais.items():
            if not local and (len(locais) > 1 or len(memorias) > 1):
                for medida in memorias.values():
                    for linha in medida:
                        resultado["pendencias"].append(_registro(linha, "possível duplicidade sem localização comum comprovada"))
                continue
            medidas = [_medida(medida, resultado) for medida in memorias.values()]
            bloqueada = bool({(identidade, local), (identidade, "")} & bloqueadas) and not any(
                medida["escolha"] and medida["escolha"]["tipo"] == "residual" for medida in medidas)
            _conciliar_local(identidade, local, medidas, resultado, bloqueada)

    if not resultado["servicos"]:
        resultado["pendencias"].insert(0, _FALTA_LEVANTAMENTO)
    return resultado


def _hash(dados):
    texto = json.dumps(dados, ensure_ascii=False, sort_keys=True, default=str)
    return sha256(texto.encode()).hexdigest()


def _numerar(linhas, inicio=1):
    return "\n".join(f"{n}\t{linha}" for n, linha in enumerate(linhas, inicio))


def _paginas_texto(texto):
    linhas = texto.splitlines()
    marcas = [(n, int(marca[1])) for n, linha in enumerate(linhas)
              if (marca := _MARCA_PAGINA.fullmatch(linha))]
    if not marcas:
        yield 1, _numerar(linhas)
    for (inicio, pagina), (fim, _) in zip(marcas, [*marcas[1:], (len(linhas), None)]):
        yield pagina, _numerar(linhas[inicio + 1:fim], inicio + 2)


def _paginas_pdf(arq, pasta):
    import pymupdf

    with pymupdf.open(arq) as pdf:
        for n, pagina in enumerate(pdf, 1):
            texto = _numerar(pagina.get_text().splitlines())
            imagem = pasta / f"{arq.stem}_pdf_p{n}.png"
            pagina.get_pixmap(dpi=145).save(imagem)
            yield n, texto, imagem


def _paginas_planilha(arq):
    from openpyxl import load_workbook
    from sei_levantamento import _para_xlsx

    def transcrever(valor):
        if valor is None:
            return ""
        if isinstance(valor, float):
            # O ponto de 1.234 numa célula numérica é decimal. Em texto brasileiro é separador de milhar.
            return format(Decimal(str(valor)), "f").replace(".", ",")
        return " ".join(str(valor).replace("\t", " ").splitlines())

    with (_para_xlsx(arq) if arq.suffix.lower() == ".xls" else nullcontext(arq)) as xlsx:
        livro = load_workbook(xlsx, read_only=True, data_only=True)
        try:
            for n, aba in enumerate(livro.worksheets, 1):
                linhas = ("\t".join(map(transcrever, row)).rstrip("\t") for row in aba.values)
                yield n, aba.title, _numerar(linhas)
        finally:
            livro.close()


def _ler_fontes(fontes, pasta):
    paginas = {}
    tabelas = set()
    for i, arq in enumerate(sorted(set(map(Path, fontes)))):
        AN._validar_origem_recorte(arq)
        if not arq.is_file():
            raise ValueError(f"Fonte deve ser um arquivo: {arq.name}")
        ordinal = _ORDINAL.match(arq.name)
        imagem = _IMAGEM_PAGINA.fullmatch(arq.stem)
        documento = ordinal[1] if ordinal else (imagem[1] if imagem else arq.stem)
        extensao = arq.suffix.lower()
        if extensao in {".csv", ".tsv", ".xls", ".xlsx", ".xlsm"}:
            # Dois lotes com o mesmo prefixo numérico não representam a mesma página.
            if documento in tabelas or (documento, 1) in paginas:
                documento = f"{documento}-{_hash(str(arq))[:12]}"
            tabelas.add(documento)
        elif documento in tabelas:
            documento += "-projeto"

        def incluir(n, **dados):
            pagina = paginas.setdefault((documento, n), {"documento": documento, "pagina": n,
                                                         "texto": "", "imagens": []})
            pagina.update(dados)
            return pagina

        if extensao in {".txt", ".csv", ".tsv"}:
            for n, texto in _paginas_texto(arq.read_text(encoding="utf-8-sig", errors="replace")):
                incluir(n, texto=texto, arquivo=arq.name)
        elif extensao in {".png", ".jpg", ".jpeg", ".webp"}:
            copia = pasta / f"fonte{i}" / arq.name
            copia.parent.mkdir()
            copyfile(arq, copia)
            incluir(int(imagem[2]) if imagem else 1)["imagens"].append(copia)
        elif extensao == ".pdf":
            pasta_pdf = pasta / f"fonte{i}"
            pasta_pdf.mkdir()
            for n, texto, png in _paginas_pdf(arq, pasta_pdf):
                pagina = incluir(n)
                if not pagina.get("texto"):
                    incluir(n, texto=texto, arquivo=arq.name)
                pagina["imagens"].append(png)
        elif extensao in {".xlsx", ".xlsm", ".xls"}:
            for n, aba, texto in _paginas_planilha(arq):
                incluir(n, texto=texto, aba=aba, arquivo=arq.name)
        else:
            incluir(1, erro=f"formato de fonte sem leitor local: {arq.name}")
    return [paginas[chave] for chave in sorted(paginas)]


def _tabela_residual(pagina, *, saldo=True):
    """Reconhece tabelas com medidas separadas de projeto, execução e saldo."""
    ext = Path(pagina.get("arquivo", "")).suffix.lower()
    if pagina.get("imagens") or ext not in {".csv", ".tsv", ".xls", ".xlsx", ".xlsm"}:
        return None
    separador = ";" if ext == ".csv" else "\t"
    campos = {"bloco": "bloco", "lote": "bloco", "grupo": "grupo", "disciplina": "grupo",
              "descricao": "descricao", "servico": "descricao", "descricao do servico": "descricao",
              "descricao dos servicos": "descricao", "localizacao": "localizacao", "local": "localizacao",
              "trecho": "localizacao", "unidade": "un", "un": "un", "und": "un", "unid": "un",
              "item": "item", "cod": "codigo", "codigo": "codigo", "codigo do servico": "codigo",
              "fonte": "fonte", "tabela": "fonte", "sistema": "fonte",
              "executado": "executado", "quantidade executada": "executado",
              **{c.rstrip("."): "projeto" for c in _COLUNAS_PROJETO},
              **{c: "saldo" for c in _COLUNAS_RESIDUAIS}}
    medida = "saldo" if saldo else "projeto"
    chaves = []
    linhas = []
    for registro in pagina["texto"].splitlines():
        numero, _, texto = registro.partition("\t")
        if not texto.strip():
            continue
        if not chaves and ext == ".csv" and ";" not in texto and "," in texto:
            separador = ","
        try:
            valores = (next(csv.reader([texto], delimiter=separador, strict=True))
                       if ext == ".csv" else texto.split(separador))
        except csv.Error:
            return None
        if not chaves:
            chaves = [campos.get(_normal(v.lstrip("\ufeff")).rstrip(".")) for v in valores]
            if not saldo and "projeto" not in chaves and "saldo" in chaves and "executado" not in chaves:
                if _normal(valores[chaves.index("saldo")]) == "a executar":
                    chaves[chaves.index("saldo")] = "projeto"
            if (None in chaves or len(chaves) != len(set(chaves))
                    or not {"bloco", "grupo", "descricao", "localizacao", "un"} <= set(chaves)
                    or not {"saldo", "projeto"}.intersection(chaves)):
                return None
            coluna = valores[chaves.index(medida)] if medida in chaves else ""
            continue
        if len(valores) > len(chaves):
            return None
        dados = dict(zip(chaves, (v.strip() for v in valores)))
        if _normal(dados.get("descricao")) in {"total", "subtotal", "total geral", "descricao", "servico"}:
            return None
        origem = {k: pagina[k] for k in ("arquivo", "aba", "documento", "pagina") if k in pagina}
        tipo = "residual" if saldo else "parcela"
        dados["valor"] = dados.get(medida, "")
        dados.pop("saldo", None)
        dados.pop("item", None)
        fonte = dados.pop("fonte", "").strip().upper()
        codigo = dados.pop("codigo", "").strip()
        if fonte or codigo:
            dados["referencia_informada"] = {"fonte": fonte, "codigo": codigo}
        if saldo and coluna and dados.get("projeto") and dados.get("executado") and dados["valor"] not in _TRACOS:
            try:
                projeto, executado, restante = map(_decimal, (dados["projeto"], dados["executado"], dados["valor"]))
                if min(projeto, executado, restante) < 0 or abs(projeto - executado - restante) > Decimal("0.01"):
                    tipo = "pendente"
                    dados["motivo"] = "saldo incompatível com a quantidade de projeto e a executada"
            except ValueError:
                tipo = "pendente"
                dados["motivo"] = "não foi possível conferir projeto, executado e saldo"
        if not coluna:
            tipo = "pendente"
            dados["motivo"] = "falta a coluna de saldo" if saldo else "falta a coluna de projeto"
        linhas.append(dict(origem, **dados, linha=numero, tipo=tipo, coluna=coluna))
    return linhas or None


def _nota_demolicao_piso(linha, transcritas, texto, imagens):
    """Confere a área escrita na própria nota de demolição, inclusive em texto fragmentado de CAD."""
    pos = linha["linha"]
    if (linha.get("tipo") != "parcela" or not pos.isdecimal() or int(pos) not in texto
            or not re.fullmatch(r"(?:a|area)\s*=", _normal(linha.get("coluna")))
            or _normal(linha.get("un")) not in ("m2", "m²") or not _texto(linha.get("ambiente"))
            or linha.get("operacao", "valor") != "valor" or linha.get("remanescente")
            or any(linha.get(k) is not None for k in ("desconto", "multiplicador", "executado"))):
        return None
    descricao, memoria = (_normal(linha.get(k)) for k in ("descricao", "memoria"))
    if (not re.search(r"\bdemolicao\b.*\bpiso ceramico\b", descricao)
            or not re.search(r"\bdemoli(?:r|cao)\b.*\bpiso", memoria)):
        return None
    n = int(pos)
    # O texto de uma planta pode intercalar fragmentos de várias vistas. Só
    # aproveite os trechos que a leitura da imagem vinculou à linha da área.
    notas = {n: _normal(texto[n])}
    citacoes = []
    if imagens:
        for k in range(max(1, n - 8), n + 9):
            outra = transcritas.get(str(k)) or {}
            motivo = _normal(outra.get("motivo"))
            if k in texto and outra.get("tipo") == "excluir" and re.search(rf"\blinha\s+{n}\b", motivo):
                notas[k] = _normal(texto[k])
                citacoes.append(motivo)
    conteudo = " ".join(notas[k] for k in sorted(notas))
    nota = r"\bdemolir\s+(?:o\s+)?piso\s+ceramico\b"
    if (not re.search(nota, notas[n]) and not any(re.search(nota, c) for c in citacoes)
            or not all(re.search(padrao, conteudo) for padrao in (r"\bdemolir\b", r"\bpiso\b", r"\bceramico\b"))
            or len(re.findall(r"\b(?:a|area)\s*=", conteudo)) != 1
            or re.search(r"\b(nao|exceto|manter|parcial|preservar|saldo|executado)\b",
                         " ".join([descricao, memoria, conteudo, *citacoes]))):
        return None
    area = r"(?<![\d,.\-])(\d+(?:[,.]\d+)?)\s*m[²2]\b"
    valores = re.findall(area, notas[n])
    if len(valores) != 1 or re.findall(area, conteudo) != valores:
        return None
    # Um rótulo que já indica outra medida não identifica uma área solta na mesma vista.
    rotulo = r"\b(?:a|area)\s*=\s*"
    na_linha = re.search(rotulo + area, notas[n])
    separado = imagens and any(k != n and re.search(rotulo + r"$", v) for k, v in notas.items())
    if (not na_linha and not separado
            or re.search(r"(?:[-−+×*]|\d\s*x)\s*" + area, notas[n])):
        return None
    try:
        declarada = _decimal(valores[0])
        if declarada <= 0 or declarada != _decimal(linha.get("valor")) or _parcela(dict(linha, id=pos))["quant"] != declarada:
            return None
    except (DecimalException, ValueError, KeyError, TypeError):
        return None
    return sorted(notas)


def _linhas_da_pagina(resposta, pedido):
    if not isinstance(resposta, dict) or resposta.get("estado") not in ("legivel", "ilegivel", "sem_levantamento"):
        raise ValueError("Estado da página ausente ou inválido.")
    inventario, linhas = resposta.get("linhas_fonte"), resposta.get("linhas")
    rotulos = resposta.get("rotulos_coluna", [])
    if (not isinstance(inventario, list) or not isinstance(linhas, list)
            or any(not isinstance(linha, dict) for linha in linhas)
            or not isinstance(rotulos, list) or any(not _texto(rotulo) for rotulo in rotulos)):
        raise ValueError("Inventário ou transcrição da página inválido.")
    coordenadas = [*inventario, *(linha.get("linha") for linha in linhas)]
    if any(not _texto(pos) or pos != pos.strip() or pos == "página" or pos.startswith("texto:") or len(pos) > 100
           or any(c in pos for c in "\n\r")
           for pos in coordenadas):
        raise ValueError("Referência de linha inválida.")
    transcritas = {linha["linha"]: linha for linha in linhas}
    if len(transcritas) != len(linhas):
        raise ValueError("Referência de linha repetida.")
    referencia = {campo: pedido[campo] for campo in ("documento", "pagina", "arquivo", "aba")
                  if campo in pedido}
    numeros_texto = {int(n): conteudo for linha in pedido["texto"].splitlines()
                     for n, _, conteudo in [linha.partition("\t")] if conteudo.strip()}
    descobertas = set(numeros_texto)
    resultado = []
    for pos in dict.fromkeys(coordenadas):
        linha = transcritas.get(pos)
        dados = {k: v for k, v in (linha or {}).items() if k in _CAMPOS_LINHA}
        if not linha:
            dados = {"tipo": "pendente", "motivo": "linha inventariada sem destino"}
        elif dados.get("tipo") in ("excluir", "projeto", "subtotal") and not _texto(dados.get("motivo")):
            dados = {"tipo": "pendente", "motivo": "destino da linha sem justificativa"}
        ancora = pos.partition(":")[0]
        if ancora.isdecimal() and int(ancora) in numeros_texto:
            descobertas.discard(int(ancora))
        elif numeros_texto and not pedido["imagens"]:
            dados = {"tipo": "pendente", "motivo": "referência ausente no texto da página"}
        for campo, valor in dados.items():
            if campo not in ("operandos", "remanescente") and valor is not None and not isinstance(valor, str):
                raise ValueError(f"Campo {campo} deve ser transcrito como texto.")
        registrada = dict(dados, **referencia, linha=pos)
        if pedido.get("intervencao") and resposta["estado"] == "legivel":
            nota = _nota_demolicao_piso(registrada, transcritas, numeros_texto, pedido["imagens"])
            if nota:
                registrada["linhas_da_nota"] = nota
        resultado.append(registrada)
    if resposta["estado"] == "sem_levantamento" and linhas:
        if any(linha.get("tipo") != "excluir" for linha in linhas):
            raise ValueError("Página sem levantamento só admite exclusões justificadas.")
    for n in sorted(descobertas):
        resultado.append(dict(referencia, linha=f"texto:{n}", tipo="pendente",
                              descricao=numeros_texto[n], motivo="trecho do texto sem destino ou justificativa"))
    if pedido["imagens"] and not numeros_texto and resposta["estado"] != "ilegivel":
        resultado.append(dict(referencia, linha="página", tipo="pendente",
                              motivo="página sem texto numerado para conferir a cobertura da imagem"))
    elif resposta["estado"] == "ilegivel" or (resposta["estado"] == "legivel" and not resultado):
        resultado.append(dict(referencia, linha="página", tipo="pendente",
                              motivo="página ilegível ou sem inventário de linhas"))
    return resultado


def _ler_parcial(parcial, chave, pedido):
    try:
        dados = json.loads(parcial.read_text(encoding="utf-8"))
        if dados["chave"] == chave and dados["hash"] == _hash(dados["resposta"]):
            return dados, _linhas_da_pagina(dados["resposta"], pedido)
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return None, None


def _pedido(pagina):
    return dict(pagina, imagens=[imagem.name for imagem in pagina["imagens"]])


def _transcrever_pagina(numero, chave, pagina, instrucao, parcial):
    pedido = _pedido(pagina)
    dados, linhas = _ler_parcial(parcial, chave, pedido)
    if linhas is not None:
        return dados, linhas
    if pagina.get("erro"):
        resposta = {"estado": "ilegivel", "linhas_fonte": ["arquivo"],
                    "linhas": [{"linha": "arquivo", "tipo": "pendente", "motivo": pagina["erro"]}]}
        linhas = _linhas_da_pagina(resposta, pedido)
        dados = {"chave": chave, "hash": _hash(resposta), "resposta": resposta}
        N._gravar_json_atomico(parcial, dados)
        return dados, linhas

    entradas = [(imagem, imagem.name) for imagem in pagina["imagens"]]
    tamanho = {"paginas": 1, "arquivos": 1 + len(entradas),
               "bytes": len(pedido["texto"].encode()) + sum(arq.stat().st_size for arq, _ in entradas)}
    from jasei.orcamento_automatico import verificar_disponibilidade
    verificar_disponibilidade(ia=True)
    with piloto.chamada("orcamento", interativo=not getattr(N.ATUAL, "orcamento_automatico", False), tamanho=tamanho) as decisao:
        if not decisao["ok"]:
            raise AN.EsperaIA(decisao, item=numero, etapa=chave)
        try:
            arquivos = AN.executar_arquivos_avulsos(
                numero, instrucao, "orcamento", entradas, ("transcricao.json",),
                insumos_json={"pedido.json": pedido}, **AN.opcoes_ia_avulsa(decisao))
        except AN.EsperaIA:
            raise
        except (ValueError, AN.AG.SlotIndisponivel) as erro:
            if decisao.get("resultado") == "limite" or isinstance(erro, AN.AG.SlotIndisponivel):
                raise AN.EsperaIA({"motivo": str(erro), "espera_ate": decisao.get("bloqueado_ate")},
                                  item=numero, etapa=chave) from erro
            raise
        resposta = json.loads(arquivos["transcricao.json"])
        linhas = _linhas_da_pagina(resposta, pedido)
        dados = {"chave": chave, "hash": _hash(resposta), "resposta": resposta,
                 "conta": decisao.get("conta"), "modelo": decisao.get("id_cli")}
        N._gravar_json_atomico(parcial, dados)
        AN.marcar_ia_ok(decisao)
    return dados, linhas


def _aplicar_escopo(linhas, escopo):
    """Marca medidas do projeto só com coluna identificada e recorta o grupo solicitado."""
    grupo = _normal(escopo.get("grupo"))

    def local_nota(linha):
        return _identidade(linha), _normal(linha.get("localizacao")), _normal(linha.get("ambiente"))

    locais = Counter(local_nota(l) for l in linhas if l.get("linhas_da_nota"))
    for linha in linhas:
        if linha.get("tipo") in ("excluir", "subtotal"):
            continue
        if grupo and _normal(linha.get("grupo")) != grupo:
            if linha.get("grupo"):
                linha.update(tipo="excluir", motivo="grupo fora do pedido")
            else:
                linha.update(tipo="pendente", motivo="grupo não identificado no pedido parcial")
            continue
        if escopo["saldo"]:
            continue
        if linha.get("tipo") in ("parcela", "total", "residual", "projeto"):
            nota = (linha.get("linhas_da_nota") and not escopo.get("infraestrutura")
                    and locais[local_nota(linha)] == 1)
            if (linha["tipo"] in ("parcela", "total") and not linha.get("remanescente")
                    and (_normal(linha.get("coluna")) in _COLUNAS_PROJETO or nota)):
                linha["_do_projeto"] = True
            else:
                linha.update(tipo="pendente", motivo="quantidade da intervenção não identificada")
                linha.pop("memoria", None)


def _preparar_leitura(fontes, dir_rev, escopo, tmp):
    paginas = _ler_fontes(fontes, Path(tmp))
    instrucao = AN.instrucao_de(_COMANDO, "pedido.json transcricao.json", recorte=True)
    saldo = not escopo or escopo["saldo"]
    if not saldo:
        instrucao += """
Para esta intervenção use as regras de projeto a seguir em lugar das regras de remanescente.
O campo intervencao de pedido.json informa o tipo. Registre como parcela apenas a quantidade
expressamente prevista para executar o serviço da intervenção. Copie em coluna o rótulo literal
da quantidade. Use total só para o total desse serviço e associe a mesma memoria às parcelas.
Não marque remanescente. Não use estoque existente, executado, saldo, orçamento anterior,
dimensões isoladas ou totalizações gerais. Marque como pendente toda medida de escopo incerto.
"""
    recortes = {}
    linhas = []
    for pagina in paginas:
        if not saldo:
            pagina["intervencao"] = escopo["tipo"]
        if tabela := _tabela_residual(pagina, saldo=saldo):
            linhas.extend(tabela)
            continue
        if escopo and (escopo.get("infraestrutura") or escopo.get("quadro_consolidado")):
            if pagina["texto"].strip():
                from sei_levantamento import LevantamentoInfraIncompleto
                raise LevantamentoInfraIncompleto("Uma aba do quadro não foi reconhecida. Confira os cabeçalhos e as quantidades.")
            continue
        hashes = []
        for imagem in pagina["imagens"]:
            with imagem.open("rb") as arquivo:
                hashes.append(file_digest(arquivo, "sha256").hexdigest())
        chave = _hash([1, str(dir_rev), instrucao, _pedido(pagina), hashes])
        recortes[chave] = pagina
    return linhas, recortes, instrucao


def _conciliar_escopo(linhas, escopo):
    if escopo:
        _aplicar_escopo(linhas, escopo)
    resultado = conciliar_linhas(linhas)
    if escopo:
        resultado["escopo_civil"] = escopo
        if not escopo["saldo"] and not resultado["servicos"]:
            resultado["pendencias"] = [x for x in resultado["pendencias"] if x != _FALTA_LEVANTAMENTO]
    return resultado


def reler_transcricoes_salvas(numero, fontes, dir_rev, *, escopo=None):
    """Reconfere o projeto completo sem atualizar o manifesto, chamar IA ou publicar sobre a leitura anterior."""
    from jasei.orcamento_automatico import Reagendar
    if not so_digitos(numero) or not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    dir_rev = Path(dir_rev).resolve()
    with TemporaryDirectory(prefix=".releitura-") as tmp:
        linhas, recortes, _ = _preparar_leitura(fontes, dir_rev, escopo, tmp)
        for chave, pagina in recortes.items():
            parcial = dir_rev / "_transcricoes_remanescentes" / f"{chave}.json"
            if parcial.resolve() != parcial.absolute():
                raise ValueError("Transcrição fora da pasta do projeto.")
            _, salvas = _ler_parcial(parcial, chave, _pedido(pagina))
            if salvas is None:
                raise Reagendar("Há páginas de projeto para transcrever pelo Já SEI!.")
            linhas.extend(salvas)
    if not AN.acesso_processo_avulso(numero) or N.tarefa_interrompida():
        raise ValueError("A leitura foi interrompida.")
    return _conciliar_escopo(linhas, escopo)


def transcrever_remanescentes(numero: str, fontes: list[Path], dir_rev: Path, *, escopo=None) -> dict:
    """Lê exclusivamente os arquivos selecionados pelo chamador e publica levantamento.json."""
    if not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    digitos = so_digitos(numero)
    if not digitos:
        raise ValueError("Número de processo inválido.")
    dir_rev = Path(dir_rev).resolve()
    dir_rev.mkdir(parents=True, exist_ok=True)
    trava = sei_unidades.estado(f"ia_etapas/{digitos}/{_TAREFA}.lock")
    trava.parent.mkdir(parents=True, exist_ok=True)
    with trava.open("a") as arquivo_trava, TemporaryDirectory(prefix=".levantamento-", dir=dir_rev) as tmp:
        fcntl.flock(arquivo_trava, fcntl.LOCK_EX)
        if not AN.acesso_processo_avulso(numero):
            raise ValueError(AN.US.NEGADO_RESTRITO)
        linhas, recortes, instrucao = _preparar_leitura(fontes, dir_rev, escopo, tmp)
        if recortes:
            manifesto = etapas.abrir(numero, _TAREFA, assinatura={"rev": str(dir_rev), "paginas": list(recortes)},
                                     pendentes=recortes)
        try:
            for chave, pagina in recortes.items():
                parcial = dir_rev / "_transcricoes_remanescentes" / f"{chave}.json"
                dados, transcritas = _transcrever_pagina(numero, chave, pagina, instrucao, parcial)
                ref = str(parcial.relative_to(dir_rev))
                anterior = manifesto["concluidos"].get(chave, {})
                meta = {"ref": ref, "conta": dados.get("conta"), "modelo": dados.get("modelo")}
                if chave in manifesto["pendentes"] or any(anterior.get(k) != v for k, v in meta.items()):
                    etapas.confirmar(numero, _TAREFA, chave, **meta)
                    etapas.registrar_tentativa(numero, _TAREFA, avancou=True)
                linhas.extend(transcritas)
        except AN.EsperaIA as espera:
            etapas.registrar_tentativa(numero, _TAREFA, avancou=None, espera_ate=espera.espera_ate, motivo=espera.motivo)
            raise
        except (ValueError, OSError) as erro:
            etapas.registrar_tentativa(numero, _TAREFA, avancou=False, motivo=str(erro))
            raise
        if not AN.acesso_processo_avulso(numero) or N.tarefa_interrompida():
            raise ValueError("A tarefa terminou sem publicar o levantamento.")
        resultado = _conciliar_escopo(linhas, escopo)
        N._gravar_texto_atomico(dir_rev / "levantamento.json",
                               json.dumps(resultado, ensure_ascii=False, default=str, indent=2))
        return resultado
