"""Parâmetros do preço referencial da retomada de edificação."""
from calendar import monthrange
from datetime import date, datetime
from pathlib import Path
import re
from decimal import Decimal
from statistics import mean, median, stdev

from sei_catalogo_edificacao import _descricao, _numero


FONTES_LOCAIS = {"GOINFRA_CIVIS", "GOINFRA", "ORSE"}
AVISO_UNIAO = "recurso da União: fonte fora da ordem do art. 23, § 2º; justificar ou trocar"
PARAMETROS = {
    "I": "SINAPI até a mediana",
    "II": "mídia especializada, tabela federal aprovada ou sítio especializado, com data e hora de acesso",
    "III": "contratação pública similar em execução ou concluída até um ano antes da pesquisa, atualizada pelo INCC",
    "IV": "base nacional de notas fiscais, até um ano antes do edital ou da autorização",
}
EXCECAO_COTACAO = "IN 004, art. 22, § 2º: menos de três preços válidos exige justificativa e aprovação da autoridade."
_INSTRUMENTO = re.compile(r"termo de compromisso|\bt[.]?c[.]?\s+pac|\bpac\s*2\b|convenio|fnde|fonte|solicitacao financeira|"
                          r"dotacao|transferencia|recursos? (?:proprios?|municipa\w+|federa\w+|estadua\w+|da uniao)")
_FEDERAL = re.compile(r"\bfnde\b|\bpac\s*2\b|\brepasses? federa\w+|"
                      r"\b(?:da|pela|com a) uniao\b|\brecursos? federa\w+|\bfonte(?: orcamentaria)?"
                      r"\s*[:nº. -]*220\b")
_LOCAL = re.compile(r"\b(?:tesouro municipal|recursos? (?:proprios?|municipa\w+|estadua\w+)|contrapartida municipal)\b"
                    r"|\bfonte(?: orcamentaria)?\s*[:nº. -]*101\b")
_SEM_UNIAO = re.compile(r"\b(?:sem|nao (?:ha|envolve|utiliza))\s+(?:a utilizacao de )?"
                        r"recursos? (?:federa\w+|da uniao)\b")
_VERBA = re.compile(r"\bverbas?\b")


def ordem(origem):
    return {**PARAMETROS, "I": PARAMETROS["I"] + (" → GOINFRA → outro sistema oficial com justificativa"
                                                  if origem.get("tipo") == "sem_uniao" else "")}


def divergencia_normativa(referencia, origem):
    """Identifica fonte local do gabarito incompatível como parâmetro I da obra."""
    fonte = str(referencia.get("fonte") or "").strip().upper()
    parametro = str(referencia.get("parametro") or "I").upper()
    return (origem.get("tipo") != "sem_uniao" and fonte in FONTES_LOCAIS and parametro == "I")


def verba(item):
    from sei_catalogo_edificacao import unidade_civil
    return (unidade_civil(item.get("un")) in {"vb", "vg", "verba", "global", "gl"}
            or bool(_VERBA.search(_descricao(item.get("descricao")))))


def identificar_recurso(documentos):
    """Classifica evidências atribuídas aos documentos coletados, conservando o trecho."""
    evidencias, instrumentos, matriz = [], [], []
    for documento, texto in documentos:
        linhas = [re.sub(r"\s+", " ", l).strip() for l in texto.splitlines() if l.strip()]
        for i, literal in enumerate(linhas):
            linha = _descricao(literal)
            if re.search(r"\bmatriz de riscos?\b", linha):
                matriz.append(documento)
            if not _INSTRUMENTO.search(linha):
                continue
            if re.search(r"termo de compromisso|\bt[.]?c[.]?\s+pac|\bpac\s*2\b|convenio", linha):
                instrumentos.append({"documento": documento, "trecho": literal[:300]})
            # Alguns espelhos colocam a fonte em uma linha e o número na linha seguinte.
            if re.search(r"\bfonte(?: orcamentaria)?\s*:?$", linha) and i + 1 < len(linhas):
                literal += " " + linhas[i + 1]
                linha = _descricao(literal)
            local_explicito = bool(_SEM_UNIAO.search(linha))
            regra = _SEM_UNIAO.sub("", linha)
            if re.search(r"\b(?:eventual|possibilidade de|pleito de|solicitacao de)\b", linha):
                continue
            for tipo, confirmado in (("uniao", _FEDERAL.search(regra)),
                                     ("sem_uniao", local_explicito or _LOCAL.search(regra))):
                if confirmado:
                    evidencias.append({"tipo": tipo, "documento": documento, "trecho": literal[:300]})
    evidencias = list({(e["tipo"], e["documento"], e["trecho"]): e for e in evidencias}.values())
    instrumentos = list({(e["documento"], e["trecho"]): e for e in instrumentos}.values())
    tipos = {e["tipo"] for e in evidencias}
    tipo = "misto" if len(tipos) == 2 else next(iter(tipos), "nao_identificado")
    return {"tipo": tipo, "evidencias": evidencias, "instrumentos": instrumentos,
            "matriz_riscos": list(dict.fromkeys(matriz))}


def selecionar_edicoes(solicitadas, ultimas, gravadas):
    """A edição anterior só substitui a mais recente com aceite técnico da decisão."""
    edicoes = {f: m for f, m in ultimas.items() if m}
    gravadas = {d["id"]: d for d in gravadas}
    decisoes = []
    for fonte, mes in solicitadas.items():
        recente = edicoes.get(fonte)
        if recente == mes:
            continue
        id_ = f"edicao-{fonte}-{mes}-{recente or 'indisponivel'}"
        decisao = {"id": id_, "descricao": f"Competência de {fonte}",
                   "motivo": f"{fonte} {mes} solicitada. Edição mais recente disponível: {recente or 'não identificada'}. "
                             "Registre em Decisões a justificativa técnica para usar a edição solicitada."}
        aceita = gravadas.get(id_, {})
        if recente and mes < recente and aceita.get("decisao") == "manter" and aceita.get("justificativa", "").strip():
            edicoes[fonte] = mes
            decisao.update(aceita)
        decisoes.append(decisao)
    return edicoes, decisoes


def data_iso(valor):
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str):
        for formato in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(valor.strip(), formato).date()
            except ValueError:
                continue
    return None


def _meses_antes(data, meses):
    ano, mes = divmod(data.year * 12 + data.month - 1 - meses, 12)
    return date(ano, mes + 1, min(data.day, monthrange(ano, mes + 1)[1]))


def _texto(valor):
    return valor.strip() if isinstance(valor, str) else ""


def avaliar_cotacao(cotacao, data_edital):
    """Libera preço com pesquisa demonstrada e fornecedores documentados."""
    alertas = []
    edital = data_iso(data_edital)
    if not edital:
        alertas.append("Informe a data do edital ou da autorização para verificar o prazo de 6 meses.")
    elif any(not _texto(cotacao.get(k)) for k in ("composicao", "justificativa_tecnica")):
        alertas.append("Informe a composição analítica e a justificativa técnica.")
    pesquisa = cotacao.get("pesquisa") or {}
    complementar = cotacao.get("complementar") or {}
    parametro = _texto(complementar.get("parametro")).upper()
    if parametro:
        referencia, faltas = _referencia_complementar(complementar, parametro, pesquisa, edital)
        return {"preco": referencia, "situacao": "referência complementar" if referencia else "pesquisa pendente",
                "alertas": faltas, "metodo": f"Art. 23, § 2º, {parametro}" if referencia else None}
    if not all(_texto(pesquisa.get(k)) for k in PARAMETROS):
        alertas.append("Demonstre a inexistência ou inadequação de referência nos parâmetros I a IV.")
    validos, identificados, excluidos = {}, set(), []
    com_preco = 0
    pendencia_analise = False
    for f in cotacao.get("fornecedores") or []:
        fornecedor = _descricao(f.get("fornecedor"))
        if not fornecedor:
            continue
        if fornecedor in identificados:
            alertas.append(f"{f['fornecedor']}: fornecedor repetido.")
            continue
        if _texto(f.get("justificativa")) and _texto(f.get("documento")):
            identificados.add(fornecedor)
        preco, data = _numero(f.get("preco")), data_iso(f.get("data"))
        if preco is not None:
            com_preco += 1
        if edital and data and data < _meses_antes(edital, 6):
            alertas.append(f"{f['fornecedor']}: cotação com mais de 6 meses antes do edital/autorização.")
        if fornecedor in identificados and preco and edital and data and _meses_antes(edital, 6) <= data <= edital:
            validos[fornecedor] = (preco, f)
    for fornecedor, (preco, f) in list(validos.items()):
        if _descricao(f.get("decisao_preco")) == "excluir":
            if _texto(f.get("analise_preco")):
                excluidos.append({"fornecedor": f["fornecedor"], "preco": float(preco),
                                  "motivo": f["analise_preco"]})
                del validos[fornecedor]
            else:
                pendencia_analise = True
                alertas.append(f"{f['fornecedor']}: motive a exclusão do preço.")
    soma = sum(preco for preco, _ in validos.values())
    for preco, f in validos.values():
        if len(validos) < 2:
            break
        media_demais = (soma - preco) / (len(validos) - 1)
        if not Decimal(".75") * media_demais <= preco <= Decimal("1.30") * media_demais:
            if _descricao(f.get("decisao_preco")) != "manter" or not _texto(f.get("analise_preco")):
                pendencia_analise = True
                alertas.append(f"{f['fornecedor']}: analise o preço em relação à média dos demais (art. 21).")
    excecao = bool(_texto(cotacao.get("justificativa_excecao")) and _texto(cotacao.get("aprovacao_excecao")))
    apta = (edital and all(_texto(pesquisa.get(k)) for k in PARAMETROS)
            and _texto(cotacao.get("composicao")) and _texto(cotacao.get("justificativa_tecnica")))
    if len(identificados) < 3:
        alertas.append("Documente a solicitação formal a pelo menos três fornecedores e a escolha de cada um.")
    if len(validos) < 3:
        alertas.append(EXCECAO_COTACAO)
    if com_preco > len(validos) + len(excluidos):
        alertas.append("Há preços excluídos do cálculo por prazo, identificação ou documentação.")
    preco, metodo, cv = None, None, None
    if apta and not pendencia_analise and len(identificados) >= 3 and validos:
        precos = [p for p, _ in validos.values()]
        if len(precos) >= 3:
            media = mean(precos)
            cv = stdev(precos) / media
            if cv <= Decimal(".25"):
                preco, metodo = media, "Média dos preços válidos"
            else:
                preco, metodo = median(precos), "Mediana dos preços válidos"
        elif excecao:
            preco, metodo = min(precos), "Menor preço válido (art. 22, § 2º)"
    return {"preco": None if preco is None else float(preco),
            "situacao": "precificada" if preco is not None else ("cotação aberta" if apta else "pesquisa pendente"),
            "alertas": alertas, "metodo": metodo, "coeficiente_variacao": None if cv is None else float(cv),
            "excluidos": excluidos}


def _referencia_complementar(ref, parametro, pesquisa, edital):
    anterior = list(PARAMETROS)[:list(PARAMETROS).index(parametro)] if parametro in PARAMETROS else []
    preco, data = _numero(ref.get("preco")), data_iso(ref.get("data"))
    if (parametro not in ("II", "III", "IV") or not preco or not data or not _texto(ref.get("documento"))
            or not all(_texto(pesquisa.get(k)) for k in anterior)):
        return None, ["Documente o parâmetro II, III ou IV e a pesquisa nos parâmetros anteriores."]
    acesso = _texto(ref.get("acesso"))
    if parametro == "II":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?", acesso) or not data_iso(acesso[:10]):
            return None, ["Parâmetro II: informe a data e a hora de acesso."]
        if data > data_iso(acesso[:10]):
            return None, ["Parâmetro II: a referência é posterior ao acesso."]
        aviso = ["Parâmetro II: justifique a referência com mais de um ano no edital."] if (
            edital and data < _meses_antes(edital, 12)) else []
        return float(preco), aviso
    if parametro == "III":
        pesquisa_em = data_iso(acesso[:10])
        indice = _descricao(ref.get("indice"))
        if not pesquisa_em or not _meses_antes(pesquisa_em, 12) <= data <= pesquisa_em:
            return None, ["Parâmetro III: informe referência de até um ano antes da data da pesquisa."]
        if indice != "incc" or not _texto(ref.get("periodo")) or not _texto(ref.get("memoria")):
            return None, ["Parâmetro III: registre INCC, período e memória da atualização do preço informado."]
    elif not edital or not _meses_antes(edital, 12) <= data <= edital:
        return None, ["Parâmetro IV: comprove emissão na base nacional no ano anterior ao edital/autorização."]
    if any(_texto(ref.get(k)) for k in ("indice", "periodo", "memoria")) and not (
            _descricao(ref.get("indice")) == "incc" and _texto(ref.get("periodo")) and _texto(ref.get("memoria"))):
        return None, ["Atualização em edificação: registre INCC, período e memória de cálculo."]
    return float(preco), []


def aviso_bdi(bdi):
    valores = {}
    for regime, dados in bdi.items():
        parametros = {}
        for descricao, valor, celula in dados.get("parametros", []):
            nome = re.sub(r"\b(?:onerad[oa]|desonerad[oa])\b", "", _descricao(descricao)).strip()
            if re.search(r"\bbdi\b|\btotal\b", nome):
                continue
            faixa = "reduzido" if celula.startswith("P") else "normal"
            parametros[(faixa, nome)] = _numero(valor)
        valores[regime] = parametros
    onerado, desonerado = (valores.get(r, {}) for r in ("onerado", "desonerado"))
    for faixa in ("normal", "reduzido"):
        tax = [_numero((bdi.get(r) or {}).get(faixa)) for r in ("onerado", "desonerado")]
        if None in tax or len(set(tax)) != 2:
            continue
        chaves = {k for k in onerado.keys() | desonerado.keys() if k[0] == faixa}
        diferentes = {k[1] for k in chaves if onerado.get(k) != desonerado.get(k)}
        if (diferentes and all(re.search(r"\biss(?:qn)?\b", k) for k in diferentes)
                and chaves - {(faixa, k) for k in diferentes}):
            yield f"BDI {faixa}: os regimes diferem só pelo ISS. Confira o art. 19, § 4º, da IN 004."


def preco_tabela(ref, regime):
    preco = _numero((ref.get("precos") or {}).get(regime))
    teto = (ref.get("mediana") or {}).get(regime)
    limite = _numero(teto)
    if ref.get("fonte") == "SINAPI" and preco is not None and limite is not None:
        return min(preco, limite)
    return preco


def encargos_relatorio_sinapi(texto, mes):
    """Lê os percentuais divulgados no cabeçalho do relatório sintético de Goiás."""
    texto = _descricao(texto)
    ano, mes_num = mes.split("-")
    if (not re.search(r"localidade\s*:[^|]*-\s*go\b", texto)
            or not re.search(rf"mes de referencia\s*:\s*{mes_num}/{ano}\b", texto)):
        return {}
    return {regime: {"horista": float(h), "mensalista": float(m)} for rotulo, h, m in re.findall(
        r"encargos sociais\s+(sem|com) desoneracao\s*:\s*horista\s*:\s*([0-9.]+)%\s*"
        r"mensalista\s*:\s*([0-9.]+)%", texto)
        for regime in (("onerado" if rotulo == "sem" else "desonerado"),)}


def ler_encargos_sinapi(mes):
    import pymupdf
    import sei_tabelas as T

    pasta = f"SINAPI_{mes.replace('-', '_')}"
    for base in (T.DL / "sinapi" / mes, *(raiz / "6-SINAPI" / pasta for raiz in (T.PASTA_UNIDADE, T.BIBLIOTECA))):
        for arquivo in sorted(base.rglob("SINAPI_Custo_Ref_Composicoes_GO*.pdf")):
            try:
                with pymupdf.open(arquivo) as pdf:
                    taxas = encargos_relatorio_sinapi(pdf[0].get_text(), mes)
            except (OSError, ValueError, RuntimeError, IndexError):
                continue
            if taxas:
                return {"SINAPI": {"mes": mes, "arquivo": str(arquivo), "percentuais": taxas}}
    return {}
