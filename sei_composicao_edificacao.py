"""Resolve receitas e cotações de edificação com as referências da data-base civil."""
from collections import Counter
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP, localcontext
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from jasei import analise as AN, nucleo as N
from jasei.ia import piloto
import sei_composicoes
import sei_goinfra_comp
from sei_normas_edificacao import AVISO_UNIAO, FONTES_LOCAIS, divergencia_normativa, ordem, preco_tabela, verba
import sei_unidades
from sei_catalogo_edificacao import (
    CENTAVO, FONTES, REGIMES, _codigo_civil, _descricao, _numero, buscar_servico, unidade_civil,
)

_COMANDO = "adaptar-composicao-edificacao.md"
_CHAVE = ("fonte", "mes", "categoria", "codigo")
_TIPOS_TECNICOS = {"experiencia", "tcpo", "catalogo_fabricante", "outra_tabela"}
_UNIDADES_GENERICAS = {"", "-", "vb", "vg", "verba", "global", "gl", "s/u", "sem unidade", "generica"}
_DIMENSOES = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(mm|cm|m)?\s*x\s*(\d+(?:\.\d+)?)\s*(mm|cm|m)\b")
_PERDA = re.compile(r"(\d+(?:\.\d+)?)\s*%\s+(?:de\s+)?perdas?\b|\bperdas?\s*(?:de|:)?\s*(\d+(?:\.\d+)?)\s*%")


class _Invalida(ValueError):
    pass


class _SemAnalitico(_Invalida):
    pass


def _json(dados):
    return json.dumps(dados, ensure_ascii=False, sort_keys=True, default=str)


def _id(tipo, *dados):
    return tipo + "-" + hashlib.sha256(_json(dados).encode()).hexdigest()[:24]


def _un(valor):
    unidade = unidade_civil(valor)
    return "un" if unidade in ("pc", "peca", "pecas") else unidade


def _chave(ref):
    return tuple(ref.get(campo) for campo in _CHAVE)


def _texto(valor):
    return valor.strip() if isinstance(valor, str) else ""


def _numero_valido(valor, motivo):
    numero = _numero(valor)
    if numero is None:
        raise _Invalida(motivo)
    return numero


def _precos(ref):
    # Zero é usado como marcador de preço indisponível nos índices de referência.
    return {r: preco_tabela(ref, r) or None for r in REGIMES}


def _banco_confirmadas():
    return sei_unidades.estado("orcamento/composicoes_edificacao.sqlite")


class _Catalogo:
    def __init__(self, banco, origem=None):
        self.banco = banco
        self.origem = origem
        linha = banco.execute("SELECT valor FROM metadados WHERE chave='edicoes'").fetchone()
        self.edicoes = json.loads(linha[0])
        self.indices = {}
        self.referencias = {}
        self.receitas = {}

    def referencia(self, chave, *, obrigatoria=True):
        fonte, mes, categoria, codigo = chave
        if self.origem and divergencia_normativa({"fonte": fonte}, self.origem):
            raise _Invalida(AVISO_UNIAO)
        if fonte not in FONTES or not mes or self.edicoes.get(fonte) != mes:
            raise _Invalida(f"edição de {fonte} diferente da data-base do catálogo")
        if not categoria or not codigo:
            raise _Invalida("informe categoria e código da referência")
        if chave not in self.referencias:
            codigo_indice = _codigo_civil(fonte, codigo, None)
            codigo_fonte = _codigo_civil(fonte, codigo, categoria)
            linhas = self.banco.execute("""
                SELECT dados FROM referencias WHERE fonte=? AND mes=? AND categoria=? AND codigo=?
                AND json_extract(dados, '$.codigo')=?
            """, (fonte, mes, categoria, codigo_indice, codigo_fonte)).fetchall()
            if len(linhas) > 1:
                raise _Invalida(f"código {codigo} ambíguo no catálogo")
            self.referencias[chave] = json.loads(linhas[0][0]) if linhas else None
        ref = self.referencias[chave]
        if obrigatoria and ref is None:
            raise _Invalida(f"código {codigo} da categoria {categoria} inexistente em {fonte} {mes}")
        return ref

    def indice(self, fonte, mes, regime):
        chave = fonte, mes, regime if fonte == "GOINFRA_CIVIS" else None
        if chave not in self.indices:
            if fonte == "SINAPI":
                dados, _ = sei_composicoes.garantir(fonte, mes)
            elif fonte == "GOINFRA_CIVIS":
                dados = self._indice_goinfra(mes, regime)
            else:
                # O índice sintético do ORSE não contém receitas.
                dados = sei_composicoes._ler(fonte, mes)
            if dados and fonte != "GOINFRA_CIVIS":
                competencia = dados.get("_mes")
                if not competencia and fonte == "SINAPI" and dados.get("_origem"):
                    competencia = sei_composicoes.competencia_origem_sinapi(dados["_origem"])
                if competencia != mes:
                    raise _Invalida(f"analítico de {fonte} sem comprovação da edição {mes}")
            self.indices[chave] = dados
        dados = self.indices[chave]
        if not dados:
            raise _SemAnalitico(f"analítico de {fonte} {mes} indisponível ({regime})")
        return dados

    def por_insumo(self, servico, candidatos):
        """Composições que consomem o material identificado. Não presumem instalação."""
        mes = self.edicoes.get("SINAPI")
        insumos = {r["codigo"] for r in candidatos if r.get("fonte") == "SINAPI"
                   and r.get("mes") == mes and r.get("categoria") == "insumo"
                   and not r.get("descricao_truncada")
                   and _descricao(r["descricao"]) == _descricao(servico.get("descricao"))
                   and _un(r["un"]) == _un(servico.get("un"))}
        if len(insumos) != 1:
            return []
        insumo, = insumos
        if not hasattr(self, "consumos"):
            self.consumos = {}
            try:
                analitico = self.indice("SINAPI", mes, "onerado")
            except _Invalida:
                return []
            for cod, bloco in analitico.items():
                if str(cod).startswith("_") or not isinstance(bloco, dict) or bloco.get("mes", mes) != mes:
                    continue
                for parte in bloco.get("itens") or []:
                    if isinstance(parte, list) and len(parte) == 3 and parte[0] == "I" and _numero(parte[2]):
                        self.consumos.setdefault((str(parte[1]), _un(bloco.get("u"))), set()).add(str(cod))
        vinculadas = []
        for cod in sorted(self.consumos.get((insumo, _un(servico.get("un"))), ())):
            try:
                ref = self.referencia(("SINAPI", mes, "composicao", cod))
            except _Invalida:
                continue
            if (not ref.get("descricao_truncada") and _base_compativel(ref, servico)
                    and any(_precos(ref).values())):
                vinculadas.append({**ref, "insumo_identificado": insumo})
            if len(vinculadas) == 5:
                break
        return vinculadas

    def _indice_goinfra(self, mes, regime):
        arq = sei_goinfra_comp._arq("civil", mes)
        analitico = sei_composicoes._json(arq) or {}
        dados = analitico.get(regime)
        if dados is None:
            dados, _ = sei_goinfra_comp.garantir("civil", mes, regime)
            analitico = sei_composicoes._json(arq) or {}
        data_base = (analitico.get("_meta") or {}).get(regime, {}).get("data_base")
        if dados:
            competencia = re.search(r"(\d{2})/(\d{4})\s*$", data_base or "")
            if not (competencia and f"{competencia[2]}-{competencia[1]}" == mes
                    or not data_base and dados.get("_mes") == mes):
                raise _Invalida(f"analítico da GOINFRA sem comprovação da edição {mes} ({regime})")
        return dados

    def receita(self, ref, regime):
        fonte, mes, categoria, codigo = _chave(ref)
        if categoria != FONTES.get(fonte):
            raise _Invalida(f"categoria de {codigo} não é de composição oficial")
        dados = self.indice(fonte, mes, regime)
        bloco = dados.get(codigo)
        if not isinstance(bloco, dict):
            raise _Invalida(f"código {codigo} inexistente no analítico de {fonte} {mes}")
        if bloco.get("mes", mes) != mes:
            raise _Invalida(f"edição analítica incompatível no código {codigo}")
        if not _un(bloco.get("u")) or _un(bloco["u"]) != _un(ref["un"]):
            raise _Invalida(f"unidade do código {codigo} incompatível com o analítico")
        itens = bloco.get("itens")
        if not isinstance(itens, list) or not itens:
            raise _Invalida(f"receita analítica vazia para o código {codigo}")
        return [self._componente(ref, regime, dados, item) for item in itens]

    def _componente(self, base, regime, dados, item):
        fonte, mes, _, pai = _chave(base)
        if fonte == "GOINFRA_CIVIS":
            tipos = {"A": "equipamento", "B": "mao_de_obra", "C": "material",
                     "F": "material", "G": "servico"}
            if not isinstance(item, dict) or item.get("s") not in tipos:
                raise _Invalida(f"seção analítica sem cálculo validado no código {pai}")
            categoria = tipos[item["s"]]
            codigo, coef = item.get("c"), item.get("q")
            nome, un = item.get("d"), item.get("u")
        else:
            if not isinstance(item, list) or len(item) != 3 or item[0] not in ("C", "I"):
                raise _Invalida(f"componente inválido no analítico do código {pai}")
            tipo, codigo, coef = item
            categoria = "composicao" if tipo == "C" else "insumo"
            info = dados.get("_itens", {}).get(str(codigo)) or ("", "")
            nome, un = info
            if tipo == "C" and isinstance(dados.get(str(codigo)), dict):
                auxiliar = dados[str(codigo)]
                if _un(un) and _un(un) != _un(auxiliar.get("u")):
                    raise _Invalida(f"unidade incompatível para a composição auxiliar {codigo}")
                nome, un = auxiliar.get("d"), auxiliar.get("u")
        codigo = _codigo_civil(fonte, codigo, categoria)
        chave = fonte, mes, categoria, codigo
        ref = self.referencia(chave, obrigatoria=False)
        if ref and un and _un(un) != _un(ref["un"]):
            raise _Invalida(f"unidade incompatível no componente {codigo}")
        if not ref:
            if not _texto(nome) or _un(un) in _UNIDADES_GENERICAS:
                raise _Invalida(f"código {codigo} sem especificação no catálogo ou no analítico")
            ref = dict(zip(_CHAVE, chave), descricao=nome, un=un, precos=dict.fromkeys(REGIMES),
                       proveniencia={"analitico": [fonte, mes, pai]})
        if fonte == "GOINFRA_CIVIS" and item["s"] == "A":
            dados_hora = item.get("a") or ()
            valores = [_numero(v) for v in dados_hora]
            preco = None
            if len(valores) == 4 and None not in valores:
                produtivo, improdutivo, hora_produtiva, hora_improdutiva = valores
                preco = produtivo * hora_produtiva + improdutivo * hora_improdutiva
            ref = {**ref, "precos": {regime: preco},
                   "proveniencia": {"analitico": [fonte, mes, pai, codigo], "regime": regime,
                                    "fatores_e_precos_horarios": dados_hora}}
        if fonte == "GOINFRA_CIVIS" and item["s"] == "B" and len(item.get("e") or ()) == 2:
            ref = {**ref, "encargos_percentuais": item["e"][1]}
        coef = _numero_valido(coef, f"coeficiente oficial ausente ou inválido no componente {codigo}")
        return _componente(ref, coef, (fonte, mes, pai, codigo))

    def abrir(self, comp, regime, pilha):
        ref = comp["referencia"]
        chave = _chave(ref)
        if ref["categoria"] != FONTES.get(ref["fonte"]):
            return comp
        if chave in pilha:
            raise _Invalida(f"ciclo no analítico do código {ref['codigo']}")
        chave_cache = chave, regime
        if chave_cache not in self.receitas:
            self.receitas[chave_cache] = [
                self.abrir(filho, regime, pilha | {chave}) for filho in self.receita(ref, regime)
            ]
        return {**comp, "componentes": self.receitas[chave_cache]}

    def propria(self, codigo):
        linha = self.banco.execute("""
            SELECT dados FROM referencias WHERE fonte='propria' AND json_extract(dados, '$.id')=?
        """, (codigo,)).fetchone()
        if not linha:
            raise _Invalida("composição própria auxiliar não identificada no modelo")
        return json.loads(linha[0])


def _componente(ref, coef, origem):
    return {"referencia": ref, "coeficiente": coef, "fonte_coeficiente": origem}


def _chave_proposta(ref):
    if not isinstance(ref, dict) or not all(_texto(ref.get(campo)) for campo in _CHAVE):
        raise _Invalida("referência exige fonte, edição, categoria e código textual")
    fonte, mes, categoria, codigo = _chave(ref)
    return fonte, mes, categoria, _codigo_civil(fonte, codigo, categoria)


def _material(ref):
    return ref["categoria"] in ("material", "insumo") and _un(ref["un"]) not in {"h", "mes", *_UNIDADES_GENERICAS}


def _origens(servico):
    return [origem for origem in servico.get("origens", []) if isinstance(origem, dict)
            and all(origem.get(campo) not in ("", None) for campo in ("documento", "pagina", "linha"))]


def _origem_dimensoes(servico):
    origens = _origens(servico)
    escolhidas = (servico.get("origem_quantidade") or {}).get("origens", [])
    if escolhidas and escolhidas[0] in origens:
        return escolhidas[0]
    return origens[0] if len(origens) == 1 else None


def _consumo_por_dimensoes(servico, substituto):
    texto = _descricao(servico["descricao"])
    descricao_material = _descricao(substituto["descricao"])
    medida_material = _DIMENSOES.search(descricao_material)
    material = (descricao_material[:medida_material.start()] if medida_material else descricao_material).strip()
    material = re.sub(r"\s+de$", "", material).rstrip(" -:,")
    dimensoes = {m.groups() for m in _DIMENSOES.finditer(texto)
                 if material and re.search(rf"(?<!\w){re.escape(material)}s?(?:\s+de)?[ :,-]+$",
                                           texto[:m.start()])}
    perdas = {Decimal(a or b) for a, b in _PERDA.findall(texto)}
    if _un(servico["un"]) != "m2" or len(dimensoes) != 1 or len(perdas) > 1:
        raise _Invalida("dimensões ou perda sem evidência inequívoca no levantamento em m²")
    a, un_a, b, un_b = dimensoes.pop()
    fatores = {"mm": Decimal(".001"), "cm": Decimal(".01"), "m": Decimal(1)}
    area = Decimal(a) * fatores[un_a or un_b] * Decimal(b) * fatores[un_b]
    dimensoes_insumo = {m.groups() for m in _DIMENSOES.finditer(_descricao(substituto["descricao"]))}
    medida = (Decimal(a) * fatores[un_a or un_b], Decimal(b) * fatores[un_b])
    if area <= 0 or (dimensoes_insumo and any(
            sorted((Decimal(x) * fatores[u or v], Decimal(y) * fatores[v])) != sorted(medida)
            for x, u, y, v in dimensoes_insumo)):
        raise _Invalida("dimensões do material incompatíveis com o levantamento")
    perda = next(iter(perdas), Decimal(0))
    with localcontext() as contexto:
        contexto.prec = 28
        return (1 + perda / 100) / area


def _aplicar_mudanca(contexto, servico, base, comp, mudanca, regime):
    operacao = mudanca.get("operacao")
    justificativa = _texto(mudanca.get("justificativa"))
    if not justificativa:
        raise _Invalida("mudança sem justificativa técnica")
    ref = comp["referencia"]
    if operacao == "troca_material":
        origem = mudanca.get("origem")
        if not origem or origem != _origem_dimensoes(servico):
            raise _Invalida("origem das dimensões ausente no levantamento")
        entrada = mudanca.get("substituto")
        if isinstance(entrada, dict) and entrada.get("fonte") == "cotacao":
            especificacao = _texto(entrada.get("descricao"))
            if (not especificacao or _descricao(especificacao) not in _descricao(servico["descricao"])
                    or _un(entrada.get("un")) != "un" or any(entrada.get(k) for k in ("codigo", "mes"))):
                raise _Invalida("especificação do material a cotar sem evidência no levantamento")
            substituto = {"fonte": "cotacao", "categoria": "material", "descricao": especificacao,
                          "un": "un", "proveniencia": origem}
        else:
            substituto = contexto.referencia(_chave_proposta(entrada))
        if not _material(ref) or not _material(substituto) or _un(substituto["un"]) != "un":
            raise _Invalida("troca dimensional exige material de base e substituto por peça")
        if _chave(ref) == _chave(substituto):
            raise _Invalida("substituto tem o mesmo código do material original")
        coef = _consumo_por_dimensoes(servico, substituto)
        evidencia = origem
        ref = substituto
    elif operacao == "produtividade_oficial":
        if _material(ref):
            raise _Invalida("empréstimo de produtividade exige um componente produtivo")
        doadora = contexto.referencia(_chave_proposta(mudanca.get("doadora")))
        if _un(doadora["un"]) != _un(base["un"]):
            raise _Invalida("unidade produzida da doadora incompatível com a base")
        componentes = contexto.receita(doadora, regime)
        chave = _chave_proposta(mudanca["componente_doador"]) if "componente_doador" in mudanca else _chave(ref)
        doados = [c for c in componentes if _chave(c["referencia"]) == chave]
        if len(doados) != 1 or _chave(doadora) == _chave(base):
            raise _Invalida("produtividade sem componente identificável em outra composição oficial")
        doado = doados[0]
        outro = doado["referencia"]
        if (_un(outro["un"]) != _un(ref["un"]) or
                (_chave(outro) != _chave(ref) and (_descricao(outro["descricao"]) != _descricao(ref["descricao"])
                                                   or _material(outro) != _material(ref)))):
            raise _Invalida("componente doador sem equivalência de especificação e unidade")
        # Também verifica a estrutura da doadora, inclusive seus auxiliares.
        for componente in componentes:
            contexto.abrir(componente, regime, {_chave(doadora)})
        coef = doado["coeficiente"]
        evidencia = doado["fonte_coeficiente"]
    elif operacao == "referencia_tecnica":
        evidencia = mudanca.get("evidencia")
        if (not isinstance(evidencia, dict) or _texto(evidencia.get("tipo")) not in _TIPOS_TECNICOS
                or not _texto(evidencia.get("referencia"))):
            raise _Invalida("coeficiente sem fonte técnica identificada")
        coef = _numero_valido(mudanca.get("coeficiente"), "coeficiente técnico inválido")
    else:
        raise _Invalida("operação de adaptação desconhecida")
    return {**_componente(ref, coef, evidencia), "operacao": operacao,
            "justificativa": justificativa, "evidencia": evidencia}


def _custo(componentes, regime):
    total = Decimal(0)
    for comp in componentes:
        coef = comp["coeficiente"]
        if coef == 0:
            continue
        if "componentes" in comp:
            preco = _custo(comp["componentes"], regime)
        else:
            preco = _precos(comp["referencia"])[regime]
        if preco is None:
            return None
        parcela = coef * preco
        total += parcela.quantize(CENTAVO, ROUND_HALF_UP) if comp.get("arredondar_parcela") else parcela
    return total


def _validar(contexto, servico, proposta):
    try:
        if not isinstance(proposta, dict):
            raise _Invalida("proposta de adaptação inválida")
        base = contexto.referencia(_chave_proposta(proposta.get("base")))
        if _un(servico.get("un")) in _UNIDADES_GENERICAS or _un(base["un"]) != _un(servico["un"]):
            raise _Invalida("unidade produzida incompatível com a unidade do serviço")
        mudancas = proposta.get("mudancas")
        if not isinstance(mudancas, list) or not mudancas or not all(isinstance(m, dict) for m in mudancas):
            raise _Invalida("a adaptação precisa identificar as mudanças")
        por_chave = {_chave_proposta(m.get("componente")): m for m in mudancas}
        if len(por_chave) != len(mudancas):
            raise _Invalida("mais de uma mudança proposta para o mesmo componente")
        por_regime, custos, pendencias = {}, dict.fromkeys(REGIMES), {}
        for regime in REGIMES:
            try:
                receita = contexto.receita(base, regime)
                chaves = [_chave(c["referencia"]) for c in receita]
                if any(chaves.count(chave) != 1 for chave in por_chave):
                    raise _Invalida("componente a alterar ausente ou repetido na receita de base")
                antes = [contexto.abrir(c, regime, {_chave(base)}) for c in receita]
                depois = []
                for chave, comp in zip(chaves, antes):
                    if chave in por_chave:
                        comp = _aplicar_mudanca(contexto, servico, base, comp, por_chave[chave], regime)
                        comp = contexto.abrir(comp, regime, {_chave(base)})
                    depois.append(comp)
                por_regime[regime] = {"antes": antes, "depois": depois}
                custos[regime] = _custo(depois, regime)
            except _SemAnalitico as erro:
                pendencias[regime] = str(erro)
        if not por_regime:
            raise _Invalida(next(iter(pendencias.values())))
        principal = next(iter(por_regime.values()))
        return {
            "validada": True, "estado": "a decidir", "base": base, "un": servico["un"],
            "componentes_antes": principal["antes"], "componentes": principal["depois"],
            "por_regime": por_regime, "custos": custos, "pendencias_por_regime": pendencias,
            "confirmacao_expressa": any(m.get("operacao") == "referencia_tecnica" for m in mudancas),
        }
    except (_Invalida, RecursionError) as erro:
        motivo = "ciclo ou profundidade excessiva no analítico" if isinstance(erro, RecursionError) else str(erro)
        return {"validada": False, "estado": "a decidir", "motivo": motivo}


def _abrir_catalogo(catalogo):
    return sqlite3.connect(Path(catalogo).resolve().as_uri() + "?mode=ro", uri=True)


def validar_adaptacao(servico: dict, proposta: dict, catalogo: Path) -> dict:
    """Valida as diferenças propostas e calcula os custos unitários em Decimal."""
    with closing(_abrir_catalogo(catalogo)) as banco:
        return _validar(_Catalogo(banco), servico, proposta)


def _abrir_modelo(contexto, modelo, pilha=frozenset()):
    if modelo["id"] in pilha:
        raise _Invalida("ciclo na composição própria do banco")
    componentes = []
    for linha in modelo["componentes"]:
        origem = linha.get("proveniencia")
        if not origem or not origem.get("linha"):
            raise _Invalida("componente do modelo sem origem do consumo")
        coef = _numero_valido(linha["consumo"], "consumo sem valor válido no modelo")
        if linha["fonte"] == "propria":
            ref = contexto.propria(linha.get("composicao_id"))
            if _un(ref["un"]) != _un(linha["un"]):
                raise _Invalida("unidade incompatível na composição própria auxiliar")
            comp = _componente(ref, coef, origem)
            comp["componentes"] = _abrir_modelo(contexto, ref, pilha | {modelo["id"]})
        else:
            ref = linha.get("referencia")
            if not ref:
                if not linha.get("descricao") or _un(linha.get("un")) in _UNIDADES_GENERICAS:
                    raise _Invalida("componente do modelo sem especificação de cotação")
                ref = {campo: linha.get(campo) for campo in ("fonte", "categoria", "codigo", "descricao", "un")}
                ref.update(mes=contexto.edicoes.get(linha.get("fonte")), proveniencia=origem)
            comp = _componente(ref, coef, origem)
        componentes.append(comp)
    if not componentes:
        raise _Invalida("composição vazia no banco")
    return componentes


def _familia(servico):
    descricao = _descricao(servico.get("descricao"))
    if re.search(r"\b(?:instalacao|instalado|instalada)\b", descricao):
        return None
    match = re.match(r"^(poste|luminaria|lampada)\b", descricao)
    return match[1] if match else None


def _chave_local(servico):
    local = _descricao(servico.get("localizacao"))
    grupo = _descricao(servico.get("bloco")), _descricao(servico.get("grupo"))
    if local:
        return grupo, "local", local
    paginas = {(origem["documento"], origem["pagina"]) for origem in _origens(servico)}
    if len(paginas) == 1:
        return grupo, "pagina", next(iter(paginas))
    return None


def _instalacao(componente):
    return bool(_numero(componente["consumo"]) and (
        _un(componente["un"]) == "h" or componente.get("categoria") == "mao_de_obra"
        or re.match(r"(?:instalacao|montagem|assentamento)\b", _descricao(componente["descricao"]))
    ))


def _medir_conjunto(modelo, servicos):
    if _un(modelo["un"]) != "un":
        return None
    materiais = [c for c in modelo["componentes"] if not _instalacao(c) and _numero(c["consumo"]) != 0]
    if len(materiais) < 2 or not any(_instalacao(c) for c in modelo["componentes"]):
        return None
    linhas, quantidades = [], []
    for material in materiais:
        iguais = [s for s in servicos if (_descricao(s["descricao"]), _un(s["un"])) ==
                  (_descricao(material["descricao"]), _un(material["un"]))]
        coef = _numero(material["consumo"])
        quant = _numero(iguais[0]["quant"]) if len(iguais) == 1 else None
        if not coef or not quant or quant % coef != 0 or iguais[0] in linhas:
            return None
        linhas.append(iguais[0])
        quantidades.append(quant // coef)
    if len(set(quantidades)) != 1:
        return None
    familias = {_familia(s) for s in linhas} - {None}
    if familias:
        postes = [s for s in linhas if _familia(s) == "poste"]
        if (familias != {"poste", "luminaria", "lampada"} or len(postes) != 1
                or _numero(postes[0]["quant"]) != quantidades[0]):
            return None
    return linhas, quantidades[0]


def _instalados(contexto, grupo):
    """Agrupa quando o local, as linhas e o consumo comprovam a mesma receita instalada."""
    locais, familias_grupo = {}, {}
    for servico in grupo:
        local = _chave_local(servico)
        if local is not None:
            locais.setdefault(local, []).append(servico)
        familia = _familia(servico)
        if familia:
            bloco_grupo = (_descricao(servico.get("bloco")), _descricao(servico.get("grupo")))
            familias_grupo.setdefault(bloco_grupo, {}).setdefault(familia, []).append(servico)
    soltos = {s["id"] for familias in familias_grupo.values() if len(familias) > 1
              for linhas in familias.values() for s in linhas}
    locais = [servicos for servicos in locais.values() if len(servicos) > 1]
    if not locais:
        return [], soltos
    modelos = [json.loads(linha[0]) for linha in contexto.banco.execute("""
        SELECT dados FROM referencias WHERE fonte='propria'
        AND json_extract(dados, '$.alcance') IN ('instalacao', 'fornecimento_e_instalacao')
    """)]
    candidatos, bloqueadas = [], set()
    for servicos in locais:
        for modelo in modelos:
            medida = _medir_conjunto(modelo, servicos)
            if medida is None:
                continue
            linhas, quant = medida
            ids = sorted(s["id"] for s in linhas)
            componentes_nome = {(_familia(s) or _descricao(s["descricao"])) for s in linhas}
            sobrepostas = set()
            for s in servicos:
                if s["id"] in ids:
                    continue
                descricao = _descricao(s["descricao"])
                if (descricao == _descricao(modelo["descricao"])
                        or re.search(r"\b(?:instal\w*|montag\w*|assent\w*)\b", descricao)
                        and any(re.search(rf"\b{re.escape(nome)}(?:s|es)?\b", descricao)
                                for nome in componentes_nome)):
                    sobrepostas.add(s["id"])
            if sobrepostas:
                bloqueadas.update(sobrepostas | set(ids))
                continue
            try:
                componentes = _abrir_modelo(contexto, modelo)
            except (_Invalida, RecursionError):
                soltos.update(ids)
                continue
            conjunto = {campo: linhas[0].get(campo) for campo in ("bloco", "grupo", "localizacao")}
            conjunto.update(
                id=_id("conjunto", ids), descricao=modelo["descricao"], un=modelo["un"],
                quant=quant, instalacoes=quant, servicos=ids, parcelas=[],
                origens=[origem for s in linhas for origem in _origens(s)], memoria_conjunto=linhas,
            )
            candidatos.append((conjunto, modelo, componentes))
    soltos.update(bloqueadas)
    ocorrencias = Counter(id_ for conjunto, _, _ in candidatos for id_ in conjunto["servicos"])
    soltos.update(id_ for id_, n in ocorrencias.items() if n > 1)
    conjuntos = [c for c in candidatos if all(ocorrencias[id_] == 1 and id_ not in bloqueadas for id_ in c[0]["servicos"])]
    for conjunto, _, _ in conjuntos:
        soltos.difference_update(conjunto["servicos"])
    return conjuntos, soltos


def _referencia_recortada(ref):
    return {k: ref[k] for k in (*_CHAVE, "descricao", "un", "insumo_identificado") if k in ref}


def _base_compativel(ref, servico):
    return FONTES.get(ref["fonte"]) == ref["categoria"] and _un(ref["un"]) == _un(servico["un"])


def _recorte(contexto, servico, candidatos):
    referencias = [_referencia_recortada(ref) for ref in candidatos if ref["fonte"] in FONTES]
    for ref in referencias:
        if not _base_compativel(ref, servico):
            continue
        for regime in REGIMES:
            try:
                receita = contexto.receita(ref, regime)
            except _SemAnalitico:
                continue
            except _Invalida:
                break
            ref["componentes"] = [_referencia_recortada(c["referencia"]) for c in receita]
            break
    campos = ("id", "bloco", "grupo", "localizacao", "descricao", "un", "quant", "origens", "parcelas")
    recorte = {k: servico[k] for k in campos if k in servico}
    recorte["origem_dimensoes"] = _origem_dimensoes(servico)
    return {"servico": recorte, "candidatos": referencias}


def _ler_propostas(resposta, ids):
    propostas = resposta.get("propostas") if isinstance(resposta, dict) else None
    if not isinstance(propostas, list):
        raise ValueError("A resposta deve conter uma lista de propostas de adaptação.")
    por_id = {}
    for proposta in propostas:
        servico_id = proposta.get("servico_id") if isinstance(proposta, dict) else None
        if not isinstance(servico_id, str) or servico_id not in ids or servico_id in por_id:
            raise ValueError("A proposta identifica serviço fora do recorte ou repetido.")
        por_id[servico_id] = proposta
    return por_id


def _propor(numero, contexto, pendentes, dir_rev):
    if not AN.acesso_processo_avulso(numero):
        raise ValueError(AN.US.NEGADO_RESTRITO)
    comando = AN.instrucao_de(_COMANDO, "pedido.json propostas.json", recorte=True)
    pedido = {"edicoes": contexto.edicoes, "pendentes": [
        _recorte(contexto, servico, busca["candidatos"]) for servico, busca in pendentes
    ]}
    serializado = _json(pedido)
    chave = _id("grupo", numero, comando, pedido)
    pasta = Path(dir_rev) / "_adaptacoes_edificacao"
    pasta.mkdir(parents=True, exist_ok=True)
    parcial = pasta / f"{chave}.json"
    ids = {servico["id"] for servico, _ in pendentes}
    with (pasta / f"{chave}.lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        try:
            return _ler_propostas(json.loads(parcial.read_text(encoding="utf-8")), ids)
        except (OSError, ValueError):
            pass
        tamanho = {"arquivos": 1, "bytes": len(serializado.encode())}
        from jasei.orcamento_automatico import verificar_disponibilidade
        verificar_disponibilidade(ia=True)
        with piloto.chamada("orcamento", interativo=not getattr(N.ATUAL, "orcamento_automatico", False), tamanho=tamanho) as decisao:
            if not decisao["ok"]:
                raise AN.EsperaIA(decisao, item=numero, etapa=chave)
            try:
                arquivos = AN.executar_arquivos_avulsos(
                    numero, comando, "orcamento", [], ("propostas.json",),
                    insumos_json={"pedido.json": json.loads(serializado)}, **AN.opcoes_ia_avulsa(decisao))
            except (ValueError, AN.AG.SlotIndisponivel) as erro:
                if decisao.get("resultado") == "limite" or isinstance(erro, AN.AG.SlotIndisponivel):
                    raise AN.EsperaIA({"motivo": str(erro), "espera_ate": decisao.get("bloqueado_ate")},
                                      item=numero, etapa=chave) from erro
                raise
            resposta = json.loads(arquivos["propostas.json"])
            propostas = _ler_propostas(resposta, ids)
            N._gravar_json_atomico(parcial, resposta)
            AN.marcar_ia_ok(decisao)
            return propostas


def _cotacao(cotacoes, servico, tipo, referencia, regimes):
    descricao = referencia["descricao"]
    unidade = referencia["un"]
    regimes = [regime for regime in REGIMES if regime in regimes]
    cotacao_id = _id("cotacao", tipo, _chave(referencia), _descricao(descricao), _un(unidade), regimes)
    cotacao = cotacoes.setdefault(cotacao_id, {
        "id": cotacao_id, "tipo": tipo, "preco": None, "especificacao": descricao, "un": unidade,
        "referencia": _referencia_recortada(referencia), "regimes": list(regimes), "servicos": [],
    })
    if servico["id"] not in cotacao["servicos"]:
        cotacao["servicos"].append(servico["id"])
    return cotacao_id


def _insumos_sem_preco(por_regime):
    faltas = {}

    def visitar(componentes, regime):
        for componente in componentes:
            if componente["coeficiente"] == 0:
                continue
            if "componentes" in componente:
                visitar(componente["componentes"], regime)
                continue
            ref = componente["referencia"]
            if _precos(ref)[regime] is None:
                chave = _chave(ref), _descricao(ref["descricao"]), _un(ref["un"])
                _, regimes = faltas.setdefault(chave, (ref, []))
                if regime not in regimes:
                    regimes.append(regime)

    for regime, receita in por_regime.items():
        visitar(receita["depois"], regime)
    return faltas.values()


def _referencias_receita(componentes):
    for comp in componentes:
        yield comp["referencia"]
        yield from _referencias_receita(comp.get("componentes", []))


class _Resultado:
    def __init__(self, origem=None, edicoes=None):
        self.origem = origem
        self.edicoes = edicoes or {}
        self.itens, self.composicoes, self.decididos = [], [], []
        self.cotacoes = {}

    def decisao(self, servico, motivo, composicao_id=None, cotacoes=()):
        id_ = _id("decisao", servico["id"], composicao_id or motivo)
        decisao = {"id": id_, "servico_id": servico["id"], "estado": "a decidir", "motivo": motivo,
                   "servico": servico, "composicao_id": composicao_id, "cotacoes": list(cotacoes)}
        self.decididos.append(decisao)
        return id_

    def item(self, servico, estado, custos, **dados):
        self.itens.append({**servico, "estado": estado, "custos": custos, **dados})

    def cotacao(self, servico, tipo, ref, regimes, consulta=None, composicao=None):
        id_ = _cotacao(self.cotacoes, servico, tipo, ref, regimes)
        if self.origem:
            cot = self.cotacoes[id_]
            ordem_aplicavel = ordem(self.origem, ramo=servico.get("ramo", "edificacao"))
            cot.setdefault("pesquisa", dict.fromkeys(ordem_aplicavel))
            cot.setdefault("situacao", "pesquisa pendente")
            notas = cot.setdefault("consultas_locais", [])
            nota = f"{ordem_aplicavel['I']}. Edições: {self.edicoes}. {consulta or 'Sem preço válido para o regime.'}"
            if nota not in notas:
                notas.append(nota)
            if composicao:
                cot.setdefault("composicao", composicao)
        return id_

    def fonte_local(self, servico, refs):
        locais = {_chave(ref): ref for ref in refs if ref.get("fonte") in FONTES_LOCAIS}
        if not self.origem or not locais:
            return None
        if any(divergencia_normativa(ref, self.origem) for ref in locais.values()):
            self.fonte_bloqueada(servico, list(locais.values()))
            return False
        locais = {chave: ref for chave, ref in locais.items() if not ref["fonte"].startswith("GOINFRA")}
        if not locais:
            return None
        fontes = ", ".join(sorted({ref["fonte"] for ref in locais.values()}))
        self.decisao(servico, f"Justifique a adequação de {fontes} ao objeto e a prioridade das fontes "
                          "anteriores, conforme os arts. 15 e 16 da IN 004.")
        self.decididos[-1].update(tipo_normativo="adequacao_fonte", referencias=list(locais.values()))
        self.decididos[-1]["id"] = _id("adequacao", servico["id"], sorted(locais))
        return self.decididos[-1]["id"]

    def fonte_bloqueada(self, servico, refs):
        pesquisa = self.cotacao(servico, "servico", servico, REGIMES, AVISO_UNIAO)
        decisao_id = self.decisao(servico, AVISO_UNIAO, cotacoes=[pesquisa])
        self.decididos[-1].update(tipo_normativo="fonte_fora_da_ordem", referencias=refs)
        self.item(servico, "a decidir", dict.fromkeys(REGIMES), decisao_id=decisao_id, cotacoes=[pesquisa],
                  bloqueio_normativo=True, referencias_rejeitadas=refs)

    def oficial(self, servico, ref):
        norma = self.fonte_local(servico, [ref])
        if norma is False:
            return
        if ref.get("consulta_anterior"):
            anterior = ref["consulta_anterior"]
            norma = self.decisao(servico, f"SINAPI {anterior['codigo']} de {anterior['mes']} sem preço nos dois regimes. "
                                 "Confirme a adequação da GOINFRA ao objeto (art. 16 da IN 004).")
            self.decididos[-1].update(tipo_normativo="adequacao_fonte", referencias=[ref])
        custos = _precos(ref)
        faltantes = [regime for regime, preco in custos.items() if preco is None]
        ids = [self.cotacao(servico, "servico", ref, faltantes)] if faltantes else []
        decisao_id = (self.decisao(servico, "Código oficial com preço de regime indisponível", cotacoes=ids)
                      if faltantes else None)
        self.item(servico, "oficial", custos, referencia=ref, cotacoes=ids, decisao_id=decisao_id,
                  **({"decisao_fonte": norma} if norma else {}))

    def composicao(self, servico, comp, estado, motivo=None):
        refs = [comp["base"], *(ref for dados in comp["por_regime"].values()
                                 for ref in _referencias_receita(dados["depois"]))]
        norma = self.fonte_local(servico, refs)
        if norma is False:
            return
        ids = list(dict.fromkeys(self.cotacao(servico, "insumo", ref, regimes,
                                             composicao=f"Insumo unitário: {ref['descricao']} ({ref['un']}).")
                                 for ref, regimes in _insumos_sem_preco(comp["por_regime"])))
        comp = {**comp, "estado": estado, "servico_id": servico["id"], "cotacoes": ids}
        if comp.get("pendencias_por_regime"):
            motivo_regime = " / ".join(comp["pendencias_por_regime"].values())
            motivo = f"{motivo}. {motivo_regime}" if motivo else motivo_regime
            # A receita do regime faltante não pode ser inferida a partir da outra.
            ids.append(self.cotacao(servico, "servico", servico, comp["pendencias_por_regime"], motivo_regime))
        decisao_id = self.decisao(servico, motivo, comp["id"], ids) if motivo else None
        comp["decisao_id"] = decisao_id
        self.composicoes.append(comp)
        custos = comp["custos"]
        if estado == "a decidir" and comp.get("confirmacao_expressa"):
            custos = dict.fromkeys(REGIMES)
        self.item(servico, estado, custos, composicao_id=comp["id"], cotacoes=ids, decisao_id=decisao_id,
                  **({"decisao_fonte": norma} if norma else {}))

    def propria(self, servico, ref, componentes):
        def arredondar(itens):
            return [{**c, "arredondar_parcela": True,
                     **({"componentes": arredondar(c["componentes"])} if "componentes" in c else {})}
                    for c in itens]

        componentes = arredondar(componentes)
        regimes = {r: {"depois": componentes} for r in REGIMES}
        comp = {"id": _id("propria", servico["id"], ref["id"]), "base": ref, "un": servico["un"],
                "componentes": componentes, "por_regime": regimes,
                "custos": {r: _custo(componentes, r) for r in REGIMES}}
        motivo = "Composição do banco com insumo sem preço" if None in comp["custos"].values() else None
        self.composicao(servico, comp, "propria", motivo)

    def cotar_servico(self, servico, motivo, proposta=None):
        custos = dict.fromkeys(REGIMES)
        ids = [self.cotacao(servico, "servico", servico, REGIMES, motivo)]
        decisao_id = self.decisao(servico, motivo, cotacoes=ids)
        if proposta is not None:
            self.decididos[-1].update(validada=False, proposta=proposta)
        self.item(servico, "a decidir", custos, cotacoes=ids, decisao_id=decisao_id)

    def dados(self):
        return {"itens": self.itens, "composicoes": self.composicoes, "cotacoes": list(self.cotacoes.values()),
                "decididos": self.decididos}


def _composicao_validada(servico, proposta, resultado):
    return {**resultado, "id": _id("composicao", servico["id"], proposta), "proposta": proposta}


def _confirmadas(servicos):
    caminho = _banco_confirmadas()
    if not caminho.is_file():
        return {}
    with closing(sqlite3.connect(caminho.as_uri() + "?mode=ro", uri=True)) as banco:
        if not banco.execute("SELECT 1 FROM sqlite_master WHERE name='receitas'").fetchone():
            return {}
        tem_origens = banco.execute("SELECT 1 FROM sqlite_master WHERE name='origens_receitas'").fetchone()
        registros = {}
        chaves = {(_descricao(servico["descricao"]), _un(servico["un"])) for servico in servicos}
        for chave in chaves:
            registros[chave] = []
            for id_, dados, decisao in banco.execute(
                    "SELECT id, composicao, decisao FROM receitas WHERE descricao=? AND unidade=?", chave):
                origens = banco.execute(
                    "SELECT decisao FROM origens_receitas WHERE receita=? ORDER BY id", (id_,)
                ) if tem_origens else ()
                todas = [json.loads(decisao), *(json.loads(d) for d, in origens)]
                registros[chave].append((json.loads(dados), list({d["id"]: d for d in todas}.values())))
        return registros


def _assinatura_receita(composicao, *, tecnica=False):
    def componentes(receita):
        return [(_referencia_recortada(c["referencia"]), Decimal(c["coeficiente"]).normalize(),
                 None if tecnica and c.get("operacao") == "troca_material" else c["fonte_coeficiente"],
                 componentes(c.get("componentes", []))) for c in receita]

    receitas = {r: {etapa: componentes(itens) for etapa, itens in dados.items()}
                for r, dados in composicao["por_regime"].items()}
    return _json([_chave(composicao["base"]), receitas])


def _reutilizar(contexto, servico, confirmadas):
    chave = _descricao(servico["descricao"]), _un(servico["un"])
    viaveis = {}
    for comp, decisoes in confirmadas.get(chave, []):
        decisao = decisoes[0]
        fonte = decisao["servico"]
        proposta = {**comp["proposta"], "servico_id": servico["id"]}
        atual = _validar(contexto, fonte, proposta)
        if not atual["validada"] or _assinatura_receita(atual) != _assinatura_receita(comp):
            continue
        revisao = _composicao_validada(servico, proposta, atual)
        revisao = viaveis.setdefault(_assinatura_receita(atual, tecnica=True), revisao)
        revisao.setdefault("decisao_origem", decisao)
        origens = [*revisao.get("decisoes_origem", []), *decisoes]
        revisao["decisoes_origem"] = list({d["id"]: d for d in origens}.values())
    if len(viaveis) == 1:
        return next(iter(viaveis.values()))
    return None


def incorporar_confirmada(catalogo: Path, composicao: dict, decisao: dict) -> None:
    """Registra a adaptação validada e a decisão expressa no banco da unidade ativa."""
    if decisao.get("estado") != "confirmada" or not composicao.get("validada"):
        return
    servico = decisao.get("servico") or {}
    proposta = composicao.get("proposta")
    comp_id = composicao.get("id")
    if (not servico.get("id") or not proposta or comp_id != _id("composicao", servico["id"], proposta)
            or comp_id != decisao.get("composicao_id") or decisao.get("id") != _id("decisao", servico["id"], comp_id)):
        return
    atual = validar_adaptacao(servico, proposta, catalogo)
    if not atual["validada"] or _assinatura_receita(atual) != _assinatura_receita(composicao):
        return
    caminho = _banco_confirmadas()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(caminho)) as banco, banco:
        banco.execute("BEGIN IMMEDIATE")
        banco.execute("""
            CREATE TABLE IF NOT EXISTS receitas(
                id TEXT PRIMARY KEY, descricao TEXT NOT NULL, unidade TEXT NOT NULL,
                composicao TEXT NOT NULL, decisao TEXT NOT NULL
            )
        """)
        banco.execute("CREATE INDEX IF NOT EXISTS receita_equivalente ON receitas(descricao, unidade)")
        banco.execute("""
            CREATE TABLE IF NOT EXISTS origens_receitas(
                receita TEXT NOT NULL, id TEXT NOT NULL, decisao TEXT NOT NULL,
                PRIMARY KEY (receita, id)
            )
        """)
        chave = _descricao(servico["descricao"]), _un(servico["un"])
        identidade = _assinatura_receita(atual, tecnica=True)
        equivalentes = [(id_, origem) for id_, dados, origem in banco.execute(
            "SELECT id, composicao, decisao FROM receitas WHERE descricao=? AND unidade=? ORDER BY id", chave
        ) if _assinatura_receita(json.loads(dados), tecnica=True) == identidade]
        if equivalentes:
            receita_id = equivalentes[0][0]
            for id_antigo, origem in equivalentes[1:]:
                banco.execute("INSERT OR IGNORE INTO origens_receitas VALUES (?,?,?)",
                              (receita_id, json.loads(origem)["id"], origem))
                banco.execute("""INSERT OR IGNORE INTO origens_receitas
                                 SELECT ?,id,decisao FROM origens_receitas WHERE receita=?""",
                              (receita_id, id_antigo))
                banco.execute("DELETE FROM origens_receitas WHERE receita=?", (id_antigo,))
                banco.execute("DELETE FROM receitas WHERE id=?", (id_antigo,))
        else:
            receita_id = _id("receita", chave, identidade)
            banco.execute("INSERT INTO receitas VALUES (?,?,?,?,?)",
                          (receita_id, *chave, _json({**atual, "id": comp_id, "proposta": proposta}), _json(decisao)))
        banco.execute("INSERT OR IGNORE INTO origens_receitas VALUES (?,?,?)",
                      (receita_id, decisao["id"], _json(decisao)))


def _demolicao_com_nota(servico):
    return (not servico.get("referencia_informada") and _un(servico.get("un")) == "m2"
            and any(o.get("linhas_da_nota") for o in servico.get("origens") or [])
            and re.search(r"\bdemolicao\b.*\bpiso ceramico\b", _descricao(servico.get("descricao"))))


def _opcao_demolicao(ref):
    return (ref.get("fonte") == "SINAPI" and ref.get("categoria") == "composicao"
            and not ref.get("insumo_identificado") and not ref.get("descricao_truncada")
            and re.fullmatch(r"[0-9]{1,12}", _texto(ref.get("codigo")))
            and re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", _texto(ref.get("mes")))
            and _un(ref.get("un")) == "m2"
            and re.match(r"demolicao de (?:revestimento|piso) ceramico\b", _descricao(ref.get("descricao"))))


def metodos_demolicao(decisao):
    """A escolha só se aplica às opções de serviço medido, nunca à triagem por insumo."""
    servico = decisao.get("servico") or {}
    if (not decisao.get("alternativas_sinapi") or not servico.get("id")
            or servico["id"] != decisao.get("servico_id") or not _demolicao_com_nota(servico)):
        return {}
    opcoes = {}
    for ref in decisao["alternativas_sinapi"]:
        if not _opcao_demolicao(ref) or ref["codigo"] in opcoes:
            return {}
        opcoes[ref["codigo"]] = ref
    return opcoes


def base_metodo(decisao, info):
    from sei_planilha_edificacao import assinatura, base_do_projeto
    return assinatura([base_do_projeto(info), decisao["servico"], metodos_demolicao(decisao)])


def aplicar_metodos_demolicao(grupos, info, catalogo):
    """Aplica a escolha justificada na nova montagem. A cotação original no cache continua intacta."""
    gravadas = {d["id"]: d for d in info.get("decisoes") or []}
    for grupo in grupos:
        for d in grupo.get("decididos", []):
            opcoes = metodos_demolicao(d)
            if not opcoes:
                continue
            d["base_metodo"] = base_metodo(d, info)
            gravada = gravadas.get(d["id"]) or {}
            opcao = opcoes.get(gravada.get("codigo_metodo"))
            if (not opcao or gravada.get("decisao") != "manter" or not _texto(gravada.get("justificativa"))
                    or d["base_metodo"] != gravada.get("base_metodo")):
                continue
            busca = buscar_servico(catalogo, opcao, fontes={"SINAPI"})
            ref = busca["oficial"]
            if (not ref or _referencia_recortada(ref) != opcao or ref.get("descricao_truncada")
                    or any(v is None for v in _precos(ref).values())):
                d["motivo"] = "A referência escolhida mudou ou falta preço. Confira a tabela e a edição."
                continue
            sid = d["servico_id"]
            item = next((i for i in grupo["itens"] if i["id"] == sid and i.get("decisao_id") == d["id"]), None)
            if not item or item.get("bloqueio_normativo") or item.get("referencia") or item.get("composicao_id"):
                continue
            for cot in grupo["cotacoes"]:
                if cot["id"] in d["cotacoes"] and cot["tipo"] == "servico":
                    cot["servicos"] = [s for s in cot["servicos"] if s != sid]
            grupo["cotacoes"] = [c for c in grupo["cotacoes"] if c["servicos"]]
            item.update(estado="oficial", referencia=ref, custos=_precos(ref), cotacoes=[],
                        justificativa=gravada["justificativa"])
            d.update(metodo_aplicado=opcao["codigo"], cotacoes=[], estado="confirmada")


def _conferir_demolicao(resultado, servico, candidatos, mes):
    """A área da nota da planta não estabelece o método nem o reaproveitamento."""
    if not _demolicao_com_nota(servico):
        return False
    opcoes = [_referencia_recortada(ref) for ref in candidatos
              if ref.get("mes") == mes and _opcao_demolicao(ref)]
    motivo = ("A planta indica a área de demolição. Confira o método de execução, o reaproveitamento "
              "e se a composição inclui a remoção prevista no projeto.")
    if opcoes:
        motivo += f" Compare as opções SINAPI {', '.join(str(o['codigo']) for o in opcoes)} em Triagem SINAPI."
    resultado.cotar_servico(servico, motivo)
    resultado.decididos[-1].update(exige_confirmacao=True, alternativas_sinapi=opcoes)
    return True


def resolver_grupo(numero: str, grupo: list[dict], catalogo: Path, dir_rev: Path, *, origem_recurso=None) -> dict:
    """Resolve equivalências, registra decisões e abre cotações no recorte de um grupo."""
    pendentes = []
    confirmadas = _confirmadas(grupo)
    with closing(_abrir_catalogo(catalogo)) as banco:
        contexto = _Catalogo(banco, origem_recurso)
        resultado = _Resultado(origem_recurso, contexto.edicoes)

        def buscar(servico):
            informada = servico.get("referencia_informada")
            if informada:
                consulta = {k: servico[k] for k in ("descricao", "un")}
                if informada.get("fonte") == "SINAPI" and informada.get("codigo"):
                    consulta.update(informada, categoria="composicao")
                busca = buscar_servico(catalogo, consulta)
                ref = busca.get("oficial")
                if not ref or (informada.get("codigo") and informada["codigo"] != ref["codigo"]) or (
                        informada.get("fonte") and informada["fonte"] != ref["fonte"]):
                    busca.update(oficial=None, propria=None, motivo="Confira a fonte, o código, a descrição e a unidade informados.")
                elif origem_recurso and divergencia_normativa(ref, origem_recurso):
                    busca.update(oficial=None, propria=None, motivo=AVISO_UNIAO)
                    return busca, ref
                return busca, None
            if origem_recurso is None:
                return buscar_servico(catalogo, servico), None
            # A sugestão de fonte de uma linha anterior não redefine a prioridade.
            consulta = {k: servico[k] for k in ("descricao", "un") if k in servico}
            busca = buscar_servico(catalogo, consulta)
            ref = busca.get("oficial")
            restrita = origem_recurso.get("tipo") != "sem_uniao"
            if not restrita and ref and ref["fonte"] == "SINAPI" and not any(_precos(ref).values()):
                # O art. 16 admite substituição sem recursos da União. Não misture códigos entre regimes.
                alternativa = buscar_servico(catalogo, consulta, fontes={"GOINFRA_CIVIS"})
                local = alternativa.get("oficial")
                if local and all(_precos(local).values()):
                    alternativa["oficial"] = {**local, "consulta_anterior": {
                        "fonte": "SINAPI", "codigo": ref["codigo"], "mes": ref["mes"],
                        "motivo": "sem preço nos dois regimes"}}
                    return alternativa, None
            if restrita:
                permitida = buscar_servico(catalogo, consulta, fontes={"SINAPI"})
                if not permitida.get("oficial") and ref and divergencia_normativa(ref, origem_recurso):
                    return permitida, ref
                busca = permitida
            return busca, None

        conjuntos, soltos = _instalados(contexto, [s for s in grupo if not s.get("referencia_informada")])
        agrupados = {id_ for conjunto, _, _ in conjuntos for id_ in conjunto["servicos"]}
        for servico, modelo, componentes in conjuntos:
            busca, _ = buscar(servico)
            if busca["oficial"]:
                resultado.oficial(servico, busca["oficial"])
            else:
                resultado.propria(servico, modelo, componentes)
        proibidas = {}
        for servico in grupo:
            id_ = servico["id"]
            if id_ in agrupados:
                continue
            if id_ in soltos:
                resultado.decisao(servico, "Confirme o agrupamento, o fornecimento e a instalação dos componentes")
                resultado.decididos[-1]["exige_confirmacao"] = True
            if verba(servico) or _un(servico.get("un")) in _UNIDADES_GENERICAS:
                motivo = ("Verba vedada. Uso excepcional exige composição de custos ou orçamento estimado e decisão."
                          if verba(servico) else "Serviço ou unidade genérica requer decisão")
                resultado.decisao(servico, motivo)
                continue
            busca, proibida = buscar(servico)
            if proibida:
                proibidas[id_] = proibida
            if _conferir_demolicao(resultado, servico, busca["candidatos"], contexto.edicoes.get("SINAPI")):
                continue
            if busca["oficial"]:
                resultado.oficial(servico, busca["oficial"])
                continue
            if servico.get("referencia_informada"):
                if proibida:
                    resultado.fonte_bloqueada(servico, [proibida])
                else:
                    resultado.cotar_servico(servico, busca["motivo"])
                    resultado.decididos[-1]["exige_confirmacao"] = True
                continue
            if busca["propria"]:
                try:
                    componentes = _abrir_modelo(contexto, busca["propria"])
                except (_Invalida, RecursionError) as erro:
                    busca["motivo"] = str(erro)
                else:
                    resultado.propria(servico, busca["propria"], componentes)
                    continue
            anterior = _reutilizar(contexto, servico, confirmadas)
            if anterior:
                motivo = "Receita confirmada com insumo sem preço" if None in anterior["custos"].values() else None
                resultado.composicao(servico, anterior, "confirmada", motivo)
            elif vinculadas := contexto.por_insumo(servico, busca["candidatos"]):
                # O consumo de um material não comprova que a instalação foi solicitada.
                codigos = ", ".join(r["codigo"] for r in vinculadas)
                motivo = (f"Insumo SINAPI {vinculadas[0]['insumo_identificado']} identificado. "
                          f"Confira as composições {codigos} de {vinculadas[0]['mes']}. "
                          "Confirme se o projeto inclui instalação antes de adotar uma delas.")
                resultado.cotar_servico(servico, motivo)
                resultado.decididos[-1].update(exige_confirmacao=True, alternativas_sinapi=vinculadas)
            elif proibida and not any(ref.get("fonte") == "SINAPI" and ref.get("categoria") == "composicao"
                                       for ref in busca["candidatos"]):
                resultado.fonte_bloqueada(servico, [proibida])
            elif id_ in soltos and not any(_base_compativel(ref, servico) for ref in busca["candidatos"]):
                if proibida:
                    resultado.fonte_bloqueada(servico, [proibida])
                else:
                    resultado.cotar_servico(servico, busca["motivo"] or "Sem base viável na data-base")
            else:
                pendentes.append((servico, busca))

        propostas = _propor(numero, contexto, pendentes, dir_rev) if pendentes else {}
        for servico, busca in pendentes:
            proposta = propostas.get(servico["id"])
            if proposta is None:
                if proibida := proibidas.get(servico["id"]):
                    resultado.fonte_bloqueada(servico, [proibida])
                else:
                    resultado.cotar_servico(servico, busca["motivo"] or "Sem base viável na data-base")
                continue
            adaptacao = _validar(contexto, servico, proposta)
            if adaptacao["validada"]:
                comp = _composicao_validada(servico, proposta, adaptacao)
                motivo = ("Confirme expressamente a referência técnica e o coeficiente"
                          if comp["confirmacao_expressa"] else "Confira a nova composição adaptada")
                resultado.composicao(servico, comp, "a decidir", motivo)
            elif adaptacao["motivo"] == AVISO_UNIAO:
                resultado.fonte_bloqueada(servico, [proposta["base"]])
            else:
                resultado.cotar_servico(servico, adaptacao["motivo"], proposta)
    return resultado.dados()
