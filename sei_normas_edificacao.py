"""Parâmetros do preço referencial da retomada de edificação."""
from calendar import monthrange
from datetime import date, datetime
from pathlib import Path
import json
import re
from decimal import Decimal
from statistics import mean, median, stdev

from sei_catalogo_edificacao import _descricao, _numero


MODALIDADE_CIVIL = "retomada_edificacao"
MODALIDADE_QUADRO_INFRA = "infraestrutura_quantitativos"
MODALIDADES_TABULARES = (MODALIDADE_CIVIL, MODALIDADE_QUADRO_INFRA)
FONTES_LOCAIS = {"GOINFRA_CIVIS", "GOINFRA_INFRA", "GOINFRA_PROJETOS", "GOINFRA", "AGETOP", "ORSE", "SEINFRA"}
AVISO_UNIAO = "recurso da União: fonte fora da ordem do art. 23, § 2º; justificar ou trocar"
PARAMETROS = {
    "I": "SINAPI até a mediana",
    "II": "mídia especializada, tabela federal aprovada ou sítio especializado, com data e hora de acesso",
    "III": "contratação pública similar em execução ou concluída até um ano antes da pesquisa, atualizada pelo INCC",
    "IV": "base nacional de notas fiscais, até um ano antes do edital ou da autorização",
}
_PARAMETROS_I = {
    "edificacao": PARAMETROS["I"],
    "transportes": "SICRO até a mediana",
    "demais": "SINAPI até a mediana",
    "infraestrutura": "SICRO (infraestrutura de transportes) ou SINAPI (demais obras e serviços, como drenagem urbana) até a mediana",
}
_PARAMETROS_III = {
    "edificacao": PARAMETROS["III"],
    "transportes": "contratação pública similar em execução ou concluída até um ano antes da pesquisa, atualizada preferencialmente pelos índices do DNIT",
    "demais": "contratação pública similar em execução ou concluída até um ano antes da pesquisa, atualizada pelo índice aplicável",
    "infraestrutura": "contratação pública similar em execução ou concluída até um ano antes da pesquisa, atualizada (preferencialmente pelos índices do DNIT em transportes)",
}
_TRANSPORTES = re.compile(r"\b(?:pav\w*|recape\w*|restaur\w*|recuper\w*|sinaliz\w*|terrapl[ae]n\w*|cbuq|fresag\w*|imprim\w*|asfal\w*|rodov\w*|viari\w*|meio[ -]fio|rec)\b")
_DEMAIS_INFRA = re.compile(r"\b(?:gap|bacia|prel|dren\w*|pluvi\w*|ramal|ramais|vala|valas|bocas? de lobo|pocos? de visita|galeria\w*|escoramento|preliminar\w*|administrac\w*|canteiro|mobiliz\w*|desmobiliz\w*|servicos iniciais|eletric\w*|iluminac\w*|hidrossanit\w*|agua|esgoto)\b")
_COD_SEINFRA = re.compile(r"^\d{2}-\d{3}$|^ADM-\d+$")
_COD_COMP = re.compile(r"^C\d+$")
EXCECAO_COTACAO = "IN 004, art. 22, § 2º: menos de três preços válidos exige justificativa e aprovação da autoridade."
_TRANSFERENCIA = re.compile(
    r"termo de compromisso|\bt[.]?c[.]?\s+pac|\b(?:novo pac|pac\s*2|convenio|contrato de repasse|"
    r"siconv|transferegov|fnde|caixa economica federal)\b"
)
_COD_FONTE = r"\bfonte(?: orcamentaria)?\s*(?:n(?:[úu]mero|[oº°.]*)\s*)?[:. -]*"
_VERBOS_CUSTEIO = r"pag[oa]|custead[oa]|financiad[oa]"
_EXCLUSIVIDADE = r"(?:exclusivamente|somente|apenas|unicamente|integralmente)"
_FEDERAL = re.compile(
    r"\b(?:fnde|novo pac|tc pac|pac\s*2|contrato de repasse|siconv|transferegov|"
    r"caixa economica federal|ministerio das cidades|ministerio do desenvolvimento regional|"
    r"repasses? federa\w+|recursos? (?:federa\w+|da uniao|do ministerio)|"
    rf"(?:{_VERBOS_CUSTEIO}) (?:{_EXCLUSIVIDADE} )?pel[ao] (?:uniao|governo federal)|"
    r"(?:repasse|convenio|transferencia) (?:da caixa|do ministerio|do governo federal))\b|"
    + _COD_FONTE + r"(?:220|[12]\.?(?:700|706)(?:\.\d+)?)\b"
)
_FONTE_LOCAL = re.compile(_COD_FONTE + r"(?:100|101|[12]\.?500(?:\.\d+)?)\b")
_LOCAL = re.compile(
    r"\b(?:tesouro municipal|recursos? (?:proprios?|municipa\w+|estadua\w+|do municipio)|"
    rf"(?:{_VERBOS_CUSTEIO}) (?:{_EXCLUSIVIDADE} )?pel[oa] (?:municipio|prefeitura)|"
    r"(?:custeio|financiamento) municipal)\b"
)
_AUXILIAR_CUSTEIO = r"(?:e|foi|sera|seria|pode ser|podera ser)"
_VERBO_NEGADO = rf"\bnao\s+(?:{_AUXILIAR_CUSTEIO}\s+(?:nem\s+{_AUXILIAR_CUSTEIO}\s+)?)?(?:{_VERBOS_CUSTEIO})\s+"
_SEM_UNIAO = re.compile(
    rf"(?:\b(?:sem|nao (?:ha|envolv\w*|utiliz\w*)|{_VERBO_NEGADO}(?:com|por))\s+(?:a utilizacao de )?"
    r"recursos? (?:federa\w+|da uniao)|"
    rf"{_VERBO_NEGADO}pel[oa] (?:uniao|governo federal))\b"
)
_CUSTEIO_LOCAL_NEGADO = re.compile(
    rf"{_VERBO_NEGADO}(?:pel[oa] (?:municipio|prefeitura)|"
    r"(?:com|por) recursos? (?:proprios?|municipa\w+|estadua\w+|do municipio))\b"
)
_EXCLUSIVIDADE_CUSTEIO = re.compile(
    rf"\b{_EXCLUSIVIDADE}\s+(?:(?:{_VERBOS_CUSTEIO})\s+)?"
    r"(?:(?:(?:com|por)\s+)?recursos?|pel[oa]\s+(?:uniao|governo federal|municipio|prefeitura))\b"
)
_NEGACAO_CUSTEIO_INCERTA = re.compile(rf"\bnao\b.*\b(?:{_VERBOS_CUSTEIO})\b")
_REPASSE_NEGADO = re.compile(r"\bnao (?:havera|ha|houve|receb\w+|conta\w+ com)\b.*"
                            r"\b(?:repasse|recursos?)\b")
_CITACAO = re.compile(
    r"\b(?:lei(?: federal)? (?:n[o.]?\s*)?14[.]?133|in(?:strucao normativa)? (?:semad )?004|"
    r"art(?:igo)?[.]?\s*\d+|(?:nas|em) contratacoes que nao)\b"
)
_REGRA_GENERICA = re.compile(r"\b(?:nas|em|para|quando se tratar de) contratacoes\b")
_CONSULTA_PRECOS = re.compile(r"\b(?:precos?|custos?|tabelas?|referencias?)\b.*"
                              r"\b(?:consult\w*|pesquis\w*|cotad\w*|obtidos?|extraidos?|fornecid\w*|levantad\w*)\b|"
                              r"\b(?:(?:consulta|pesquisa|cotacao) (?:de precos|na|no|a)|fonte (?:de |dos )?precos)\b|"
                              r"\b(?:consult\w*|pesquis\w*|cot(?:acao|acoes|amos|ad\w*|ar)|fornec\w*|informou|apresentou|disponibiliz\w*)\b.*"
                              r"\b(?:precos?|custos?|tabelas?|referencias?)\b")
_ROTULOS_CUSTEIO = r"pagamento|custeio|financiamento|dota[cç][aã]o|empenho|origem dos? recursos?"
_CUSTEIO = re.compile(rf"\b(?:pagamento|custeio|financiamento|dotacao|empenho|origem dos? recursos?|"
                      rf"{_VERBOS_CUSTEIO})\b")
_DECLARACAO_CUSTEIO = re.compile(
    rf"\b(?:(?:{_VERBOS_CUSTEIO}) (?:{_EXCLUSIVIDADE} )?"
    r"(?:(?:com|por) recursos?|pel[ao] (?:uniao|governo federal|municipio|prefeitura))|"
    r"(?:custeio|financiamento) (?:d[ao] (?:uniao|governo federal|municipio|prefeitura)|com recursos?))\b"
)
_INCERTEZA_CUSTEIO = re.compile(r"\b(?:pode(?:ra|m|rao)?|eventua\w+|possibilidade|pleito|"
                                r"prev(?:isao|ist[oa])|a (?:confirmar|definir)|nao confirmad[oa]|"
                                r"em analise|em negociacao|sujeit[oa] a|quando houver|caso (?:haja|seja)|se (?:houver|for)|"
                                r"ou (?:d[oa]s? |pel[oa] |recursos? ))\b")
_INICIO_CUSTEIO = (rf"(?:[oa]s?\s+)?(?:{_ROTULOS_CUSTEIO}|"
                   rf"(?:obra\s+)?(?:ser[aá]|pode(?:r[aá])?\s+ser)\s+(?:{_VERBOS_CUSTEIO})|"
                   r"fonte (?:or[cç]ament[aá]ria|n[ºo.°]|[0-9]))")
_INICIO_CONSULTA = (r"(?:[oa]s?\s+)?(?:pre[cç]os? (?:foram|s[aã]o|ser[aã]o|consultad\w+|fornecid\w+)|"
                    r"(?:consulta|pesquisa|cota[cç][aã]o) (?:de pre[cç]os|na|no|a))")
_ORACOES_RECURSO = re.compile(r"[;!?]\s*|(?<!\bart)(?<!\bn)\.\s+(?=[A-ZÁÉÍÓÚÃÕÇ])|"
                             r",\s*(?=(?i:mas)\b)|"
                             rf"(?i:(?:,\s*|,?\s+e\s+|\s+que\s+)(?={_INICIO_CUSTEIO}\b)|"
                             rf"(?:,\s*|,?\s+e\s+)(?={_INICIO_CONSULTA}\b))")
_BLOCOS_RECURSO = re.compile(rf"\n\s*\n|\n(?=\s*(?i:{_INICIO_CUSTEIO}|{_INICIO_CONSULTA})\b)")
_CUSTEIO_NA_CONSULTA = re.compile(
    rf"\s+(?:para|na|da|e)\s+(?:a\s+)?(?=obra\s+(?:que\s+)?(?:n[aã]o\s+)?"
    rf"(?:(?:[eé]|foi|ser[aá]|seria|pode ser|poder[aá] ser)\s+)?(?:{_VERBOS_CUSTEIO})\b)",
    re.IGNORECASE,
)
_CONSULTA_APOS_CUSTEIO = re.compile(
    r"\s+(?:tem|teve|usa|utiliza|adota|com|e)\s+(?=(?:os\s+)?pre[cç]os?\b)", re.IGNORECASE
)
_TRECHO_CUSTEIO = re.compile(rf"\b(?:{_ROTULOS_CUSTEIO}|{_VERBOS_CUSTEIO}|"
                             r"fonte|recursos?|contrato de repasse|conv[eê]nio|contrapartida|"
                             r"siconv|transferegov|novo pac|fnde)\b", re.IGNORECASE)
_FONTE_FEDERAL = re.compile(_COD_FONTE + r"(?:220|[12]\.?(?:700|706)(?:\.\d+)?)\b")
ORIGENS_INFORMADAS = {"municipal": "sem_uniao", "uniao": "uniao", "misto": "misto"}
VERSAO_REGRAS_MONTAGEM = 10  # Recorte da medição, referências por grupo e validação das saídas.
AVISO_ORIGEM_NAO_CONFIRMADA = (
    "Origem do recurso não confirmada: apliquei as regras federais por precaução. "
    "Informe a origem em ✏️ Dados da obra para mudar."
)


def confirmar_recurso(origem, info):
    origem = dict(origem or {})
    for campo in ("aviso", "confirmado_no_formulario", "confirmado_no_bot"):
        origem.pop(campo, None)
    informado = ORIGENS_INFORMADAS.get((info or {}).get("recurso_informado"))
    if informado == "sem_uniao" and not (info or {}).get("municipal_pelo_formulario"):
        informado = None  # municipal gravado fora do formulário (botão antigo) não vale
    if informado:
        return {**origem, "tipo": informado, "confirmado_no_formulario": True}
    if origem.get("tipo") not in {"uniao", "misto"}:
        origem["tipo"] = "nao_confirmado"
    return {**origem, "aviso": AVISO_ORIGEM_NAO_CONFIRMADA}


def documentos_matriz(origem):
    return sorted({str(doc) for doc in origem.get("matriz_riscos") or []})


def ordem(origem, *, ramo="edificacao"):
    p1 = _PARAMETROS_I.get(ramo, PARAMETROS["I"])
    p3 = _PARAMETROS_III.get(ramo, PARAMETROS["III"])
    sufixo = (" ou, em substituição ou complemento, GOINFRA ou outro sistema oficial "
              "formalmente aprovado, com justificativa de adequação ao objeto (art. 16)"
              if origem.get("tipo") == "sem_uniao" else "")
    return {**PARAMETROS, "I": p1 + sufixo, "III": p3}


def bases_de_servico(ramo, origem):
    """Ordem de busca do robô no parâmetro I. O art. 16 permite alternativas locais."""
    principal = {"edificacao": "SINAPI", "demais": "SINAPI", "transportes": "SICRO"}.get(ramo)
    if not principal:
        return ()
    if (origem or {}).get("tipo") != "sem_uniao":
        return (principal,)
    return (principal, "GOINFRA_CIVIS" if ramo == "edificacao" else "GOINFRA_INFRA")


def normalizar_fonte_infra(tabela, codigo=""):
    t = _descricao(tabela).upper()
    cod = str(codigo or "").strip().upper()
    if t in ("", "-", "–", "—"):
        return ""
    if t.startswith(("SICRO", "DNIT")):
        return "SICRO"
    if t.startswith("SINAPI") or t in {"S", "I-S"}:
        return "SINAPI"
    if t.startswith(("GOINFRA", "AGETOP")) or t in {"G", "I-G"}:
        return "GOINFRA"
    if t.startswith("SEINFRA") or (t == "C" and _COD_SEINFRA.fullmatch(cod)):
        return "SEINFRA"
    if t.startswith(("COMP", "CP")) or (t == "C" and _COD_COMP.fullmatch(cod)):
        return "COMPOSICAO_PROPRIA"
    if "ANP" in t:
        return "ANP"
    if t.startswith("ORSE"):
        return "ORSE"
    return t.split()[0]


def classificar_grupo_infra(nome, *, descricao=""):
    """Enquadra grupo de infraestrutura como transportes (SICRO), demais (SINAPI) ou duvida."""
    for texto in (_descricao(nome), _descricao(f"{nome} {descricao}")):
        if not texto:
            continue
        transp = bool(_TRANSPORTES.search(texto))
        demais = bool(_DEMAIS_INFRA.search(texto))
        if transp != demais:
            return "transportes" if transp else "demais"
    return "duvida"


def divergencia_normativa(referencia, origem):
    """Identifica fonte incompatível como parâmetro I da obra."""
    fonte = normalizar_fonte_infra(referencia.get("fonte") or referencia.get("tabela"), referencia.get("codigo"))
    parametro = str(referencia.get("parametro") or "I").upper()
    return (origem.get("tipo") != "sem_uniao" and parametro == "I"
            and fonte not in {"", "SINAPI", "SICRO", "ANP", "COMPOSICAO_PROPRIA"})


def verba(item):
    from sei_catalogo_edificacao import unidade_civil
    unidade = unidade_civil(item.get("un") or item.get("unidade"))
    if unidade not in ("", "-", "–", "—"):
        return unidade in {"vb", "vg", "verba", "global", "gl"}
    return bool(re.search(r"(?:\(\s*(?:vb|verba)\.?\s*\)|\[\s*(?:vb|verba)\.?\s*\])\s*$",
                          _descricao(item.get("descricao"))))


def _oracoes_recurso(texto):
    # Uma quebra pode ser apenas a largura do PDF. Parágrafos e rótulos de custeio separam registros.
    for bloco in _BLOCOS_RECURSO.split(texto):
        for oracao in _ORACOES_RECURSO.split(" ".join(bloco.split())):
            depois = _CUSTEIO_NA_CONSULTA.search(oracao)
            if depois and _CONSULTA_PRECOS.search(_descricao(oracao[:depois.start()])):
                yield oracao[:depois.start()]
                yield oracao[depois.end():]
                continue
            antes = _CONSULTA_APOS_CUSTEIO.search(oracao)
            if (antes and _CUSTEIO.search(_descricao(oracao[:antes.start()]))
                    and _CONSULTA_PRECOS.search(_descricao(oracao[antes.end():]))):
                yield oracao[:antes.start()]
                yield oracao[antes.end():]
                continue
            antes, virgula, depois = oracao.partition(",")
            if (virgula and _DECLARACAO_CUSTEIO.search(_descricao(antes))
                    and _CONSULTA_PRECOS.search(_descricao(depois))):
                yield antes
                yield depois.strip()
                continue
            yield oracao


def recorte_evidencia_recurso(trecho):
    if len(trecho) <= 300:
        return trecho
    sinal = _TRECHO_CUSTEIO.search(trecho)
    inicio = max(0, sinal.start() - 70) if sinal else 0
    return ("…" if inicio else "") + trecho[inicio:inicio + 300] + ("…" if len(trecho) > inicio + 300 else "")


def identificar_documentos_recurso(documentos):
    """Extrai registros documentais dos títulos ou trechos já coletados."""
    instrumentos, matriz = [], []
    for documento, texto in documentos:
        for literal in _oracoes_recurso(texto):
            linha = _descricao(literal)
            if re.search(r"\bmatriz de riscos?\b", linha):
                matriz.append(documento)
            if (_TRANSFERENCIA.search(linha) and not _REGRA_GENERICA.search(linha)
                    and not _INCERTEZA_CUSTEIO.search(linha) and not _CONSULTA_PRECOS.search(linha)):
                instrumentos.append({"documento": documento, "trecho": literal.strip()[:300]})
    return {"instrumentos": list({(e["documento"], e["trecho"]): e for e in instrumentos}.values()),
            "matriz_riscos": list(dict.fromkeys(matriz))}


def identificar_recurso(documentos):
    """Classifica evidências atribuídas aos documentos coletados, conservando o trecho."""
    documentos = list(documentos)
    evidencias, consultas = [], []
    fonte_local = fonte_federal = local_exclusivo = federal_exclusivo = False
    for documento, texto in documentos:
        for oracao in _oracoes_recurso(texto):
            linha = _descricao(oracao)
            registro = {"documento": documento, "trecho": oracao.strip()}
            if _CONSULTA_PRECOS.search(linha):
                consultas.append(registro)
                if not _REGRA_GENERICA.search(linha) and (
                        _DECLARACAO_CUSTEIO.search(linha) or _FONTE_FEDERAL.search(linha)):
                    evidencias.append({"tipo": "a_confirmar", **registro})
                continue
            custeio = _CUSTEIO.search(linha)
            if _REGRA_GENERICA.search(linha):
                continue
            if _CITACAO.search(linha) and not custeio:
                if _FONTE_FEDERAL.search(linha):
                    evidencias.append({"tipo": "a_confirmar", **registro})
                continue
            sem_uniao = bool(_SEM_UNIAO.search(linha))
            local_negado = bool(_CUSTEIO_LOCAL_NEGADO.search(linha))
            regra = _CUSTEIO_LOCAL_NEGADO.sub("", _SEM_UNIAO.sub("", linha))
            incerto = _INCERTEZA_CUSTEIO.search(linha) or _NEGACAO_CUSTEIO_INCERTA.search(regra)
            codigo_local = bool(_FONTE_LOCAL.search(regra))
            codigo_federal = bool(_FONTE_FEDERAL.search(regra))
            federal = bool(_FEDERAL.search(regra)) and bool(
                codigo_federal or custeio or re.search(
                    r"\b(?:recursos?|repasses?|contrato de repasse|transferegov|siconv|novo pac|pac\s*2|"
                    r"tc pac|convenio|transferencia)\b", regra))
            local = sem_uniao or codigo_local or bool(_LOCAL.search(regra))
            contrapartida = bool(re.search(r"\bcontrapartida municipal\b", regra))
            # "Recursos municipais e da União" também declara as duas parcelas.
            federal |= bool(re.search(r"\brecursos? (?:municipa\w+|proprios?) e (?:da uniao|federa\w+)\b", regra))
            local |= bool(re.search(r"\brecursos? (?:da uniao|federa\w+) e (?:municipa\w+|do municipio)\b", regra))
            tipo = None
            if incerto and (custeio or federal or local or contrapartida):
                tipo = "a_confirmar"
            elif federal and (sem_uniao or _REPASSE_NEGADO.search(linha)):
                tipo = "a_confirmar"
            elif local_negado and (local or not federal):
                tipo = "a_confirmar"
            elif federal and (local or contrapartida):
                tipo = "misto"
            elif federal:
                tipo = "uniao"
            elif local:
                tipo = "indicio_local"
            elif contrapartida:
                tipo = "contrapartida"
            elif ((custeio and custeio.group() != linha.rstrip(" .:") and not _CITACAO.search(linha))
                  or re.search(_COD_FONTE + r"\d", linha)):
                tipo = "a_confirmar"
            if tipo:
                evidencias.append({"tipo": tipo, **registro})
                if tipo != "a_confirmar":
                    fonte_local |= codigo_local
                    fonte_federal |= codigo_federal
                    exclusivo = bool(_EXCLUSIVIDADE_CUSTEIO.search(regra))
                    local_exclusivo |= sem_uniao or exclusivo and tipo == "indicio_local"
                    federal_exclusivo |= exclusivo and tipo == "uniao"

    evidencias = list({(e["tipo"], e["documento"], e["trecho"]): e for e in evidencias}.values())
    tipos = {e["tipo"] for e in evidencias}
    federal = bool(tipos & {"uniao", "misto"})
    local = bool(tipos & {"indicio_local", "misto"})
    misto = "misto" in tipos or (federal and ("contrapartida" in tipos or fonte_local and fonte_federal))
    incerto = ("a_confirmar" in tipos or local_exclusivo and federal or federal_exclusivo and local
               or (local_exclusivo or federal_exclusivo) and "contrapartida" in tipos
               or federal and local and not misto)
    tipo = "nao_confirmado" if incerto or not federal else "misto" if misto else "uniao"
    return confirmar_recurso({
        "tipo": tipo, "evidencias": evidencias,
        "consultas_preco": list({(e["documento"], e["trecho"]): e for e in consultas}.values()),
        **identificar_documentos_recurso(documentos),
    }, {})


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


def avaliar_cotacao(cotacao, data_edital, *, ramo="edificacao"):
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
        referencia, faltas = _referencia_complementar(complementar, parametro, pesquisa, edital, ramo=ramo)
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


def _referencia_complementar(ref, parametro, pesquisa, edital, *, ramo="edificacao"):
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
    indice = _descricao(ref.get("indice"))
    periodo, memoria = (_texto(ref.get(k)) for k in ("periodo", "memoria"))
    decisao = _descricao(ref.get("decisao_atualizacao"))
    atualizacao = bool(indice or periodo or memoria or decisao)
    avisos = []
    if parametro == "III":
        pesquisa_em = data_iso(acesso[:10])
        if not pesquisa_em or not _meses_antes(pesquisa_em, 12) <= data <= pesquisa_em:
            return None, ["Parâmetro III: informe referência de até um ano antes da data da pesquisa."]
        if ramo == "edificacao":
            if indice != "incc" or not _texto(ref.get("periodo")) or not _texto(ref.get("memoria")):
                return None, ["Parâmetro III: registre INCC, período e memória da atualização do preço informado."]
        elif decisao == "manter":
            if not indice and re.search(r"[a-z]{3,}", _descricao(memoria)):
                return float(preco), []
            return None, ["Parâmetro III: para manter o preço, deixe o índice em branco e justifique na memória."]
        elif decisao not in ("", "atualizar"):
            return None, ["Parâmetro III: informe “manter” ou “atualizar” na decisão da referência."]
        elif (data.year, data.month) < (pesquisa_em.year, pesquisa_em.month) and not indice:
            return None, ["Parâmetro III: no Mapa, selecione “manter” e justifique na memória, "
                          "ou selecione “atualizar” e informe o índice, o período e a memória de cálculo."]
    elif not edital or not _meses_antes(edital, 12) <= data <= edital:
        return None, ["Parâmetro IV: comprove emissão na base nacional no ano anterior ao edital/autorização."]
    if atualizacao:
        if ramo == "edificacao" and not (indice == "incc" and _texto(ref.get("periodo")) and _texto(ref.get("memoria"))):
            return None, ["Atualização em edificação: registre INCC, período e memória de cálculo."]
        if ramo != "edificacao" and not (indice and _texto(ref.get("periodo")) and _texto(ref.get("memoria"))):
            return None, ["Atualização: registre índice, período e memória de cálculo."]
        if ramo == "transportes" and not re.search(r"\bdnit\b", indice):
            avisos.append("Infraestrutura de transportes: preferir os índices do DNIT na atualização (IN 004, art. 15, § 2º, e art. 18, § 1º).")
    return float(preco), avisos


def aviso_bdi(bdi):
    valores = {}
    for regime, dados in bdi.items():
        parametros = {}
        for descricao, valor, celula in dados.get("parametros", []):
            nome = re.sub(r"\b(?:onerad[oa]|desonerad[oa])\b", "", _descricao(descricao)).strip()
            if re.search(r"\bbdi\b|\btotal\b", nome):
                continue
            faixa = "reduzido" if str(celula).startswith("P") or "reduz" in _descricao(celula) else "normal"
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
    if normalizar_fonte_infra(ref.get("fonte")) in ("SINAPI", "SICRO") and preco is not None and limite is not None:
        return min(preco, limite)
    return preco


CAMPOS_MAPA = {
    "composicao": "Composição analítica", "justificativa_tecnica": "Justificativa técnica",
    "justificativa_excecao": "Justificativa art. 22, § 2º", "aprovacao_excecao": "Documento de aprovação da exceção",
}
CAMPOS_FORNECEDOR = {"fornecedor": "Fornecedor", "justificativa": "Justificativa da escolha", "data": "Data",
                     "preco": "Preço", "documento": "Documento de origem / solicitação",
                     "decisao_preco": "Decisão do preço (manter/excluir)", "analise_preco": "Análise do preço"}
CAMPOS_COMPLEMENTARES = {"parametro": "Parâmetro complementar (II, III ou IV)", "preco": "Preço da referência",
                         "documento": "Documento / identificação da referência", "data": "Data da referência",
                         "acesso": "Acesso (AAAA-MM-DD HH:MM)", "indice": "Índice", "periodo": "Período",
                         "memoria": "Memória da atualização"}
N_FORNECEDORES = 3


def titulos_fornecedores(inicio, fim):
    return tuple(f"{titulo} {i}" for i in range(inicio, fim + 1) for titulo in CAMPOS_FORNECEDOR.values())


def titulos_mapa():
    return ("ID", "Tipo", "Especificação", "Un.", "Regimes", "Preço apurado", "Origem", "Serviços",
            "Situação", "Consultas locais", "Alertas", "Método",
            *(f"Pesquisa {k}: documento e motivo da ausência/inadequação" for k in PARAMETROS),
            *CAMPOS_MAPA.values(), *CAMPOS_COMPLEMENTARES.values(),
            *titulos_fornecedores(1, N_FORNECEDORES))


def _valor_celula_mapa(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str) if isinstance(v, (dict, list, tuple)) else v


def _criar_aba_mapa_padrao(wb, titulo, titulos, larguras):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(titulo)
    ws.append(list(titulos))
    for c in ws[1]:
        c.fill = PatternFill("solid", fgColor="24496A")
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[1].height = 28
    for i, largura in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(i)].width = largura
    return ws


REFERENCIA_MAPA_INFRA = "Referência do item"
DECISAO_REFERENCIA_MAPA = "Decisão da referência (manter/atualizar)"


def escrever_mapa(wb, cotacoes, *, titulo="Mapa", criar_aba=None, escrever_linha=None, infra=False):
    titulos = titulos_mapa()
    fim_base = len(titulos)
    infra = infra or any("referencia_item" in c for c in cotacoes.values())
    if infra:
        titulos = (*titulos, REFERENCIA_MAPA_INFRA, DECISAO_REFERENCIA_MAPA)
    n_fornecedores = max((len(c.get("fornecedores") or []) for c in cotacoes.values()), default=0)
    titulos += titulos_fornecedores(N_FORNECEDORES + 1, n_fornecedores)
    larguras = (26, 12, 56, 9, 26, 12, 26, 32, 22, 44, 44, 22, *([30] * (len(titulos) - 12)))
    ws = criar_aba(wb, titulo, titulos, larguras) if criar_aba else _criar_aba_mapa_padrao(wb, titulo, titulos, larguras)
    ws.freeze_panes = "D2"
    linhas = {}
    for id_, c in sorted(cotacoes.items()):
        fornecedores = c.get("fornecedores") or []
        valores = (id_, c["tipo"], c["especificacao"], c["un"], ", ".join(c.get("regimes") or ()),
                   _numero(c.get("preco")), c.get("origem"), ", ".join(c.get("servicos") or ()),
                   c.get("situacao"), "\n".join(c.get("consultas_locais", [])),
                   "\n".join(c.get("alertas", [])), c.get("metodo"),
                   *((c.get("pesquisa") or {}).get(k) for k in PARAMETROS), *(c.get(k) for k in CAMPOS_MAPA),
                   *((c.get("complementar") or {}).get(k) for k in CAMPOS_COMPLEMENTARES),
                   *(f.get(k) for f in fornecedores for k in CAMPOS_FORNECEDOR))
        if infra:
            valores = (*valores[:fim_base], *([None] * (fim_base - len(valores))),
                       c.get("referencia_item"), (c.get("complementar") or {}).get("decisao_atualizacao"),
                       *valores[fim_base:])
        if escrever_linha:
            linhas[id_] = escrever_linha(ws, valores)
        else:
            ws.append([_valor_celula_mapa(v) for v in valores])
            linhas[id_] = ws.max_row
            for celula in ws[linhas[id_]]:
                if celula.data_type == "f":
                    celula.data_type = "s"
    ws.print_area = f"A1:L{ws.max_row}"
    return linhas


def reais_br(valor, *, parcial=False):
    if valor is None:
        return "pendente"
    moeda = "R$ " + f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{moeda} (parcial)" if parcial else moeda


def rotulos_jpr():
    import sei_unidades

    relativo = Path("modelos/gercon/pecas/justificativa_preco_referencial.txt")
    candidatos = (sei_unidades.raiz() / relativo, Path(__file__).resolve().parent / relativo)
    modelo = next((p for p in candidatos if p.is_file()), None)
    rotulos = ("Objeto e valor estimado", "Responsável pela pesquisa", "Fontes e parâmetros",
               "Critério e forma de julgamento", "Método de cálculo", "Método excepcional",
               "Escolha dos fornecedores", "Preço referencial obtido", "Declaração de compatibilidade com o mercado")
    if modelo:
        titulos = re.findall(r"^(?:I|II|III|IV|V|VI|VII|VIII|IX) [–-] (.+)$",
                             modelo.read_text(encoding="utf-8"), flags=re.M)
        if len(titulos) == len(rotulos):
            rotulos = titulos
    return rotulos


def rascunho_jpr(r, *, obra_padrao, titulo_grupos, linhas_grupos, fontes_usadas, bdi_linhas, encargos_linhas,
                 metodo_texto, decisoes, cotacoes, info, extra_iii=()):
    rotulos = rotulos_jpr()
    origem = r["origem_recurso"]
    linhas = ["# Justificativa do Preço Referencial — rascunho",
              "", f"Processo {r.get('numero') or ''} · Revisão R{r['rev']}",
              "", f"## I — {rotulos[0]}", "", r.get("obra") or obra_padrao,
              "Consulte os valores por item nos editáveis anexos.",
              "", f"**{titulo_grupos}**"]
    linhas += list(linhas_grupos)
    linhas += ["", f"## II — {rotulos[1]}", "", "Agente/equipe e ato de designação: ____________________",
               "", f"## III — {rotulos[2]}", "",
               f"Origem do recurso: **{origem['tipo'].replace('_', ' ')}**. Regra aplicada:"]
    linhas += [f"- {k}. {v}" for k, v in r["ordem_parametros"].items()]
    if origem.get("confirmado_no_formulario"):
        linhas.append("- Origem confirmada pelo orçamentista em Dados da obra.")
    if origem.get("aviso"):
        linhas.append(f"- {origem['aviso']}")
    linhas += [f"- Documento {e['documento']}: {e['trecho']}" for e in origem.get("evidencias", [])]
    linhas += [f"- Instrumento, doc. {e['documento']}: {e['trecho']}. Conferir regras da transferência."
               for e in origem.get("instrumentos", [])]
    linhas += list(extra_iii)
    for fonte, dados in (r.get("edicoes") or {}).items():
        linhas.append(f"- {fonte}: competência {dados['competencia']}, data-base {dados['data_base']}, "
                      f"acesso local {dados['acesso']}, {dados['situacao']}.")
    linhas += ["", "**Fontes utilizadas**"]
    linhas += [f"- {fonte} {mes} {arquivo}".strip() for fonte, mes, arquivo in sorted(fontes_usadas)]
    for d in decisoes:
        if d["id"].startswith("edicao-") or d.get("tipo_normativo") or d["id"] in ("origem-recurso", "recurso-misto", "matriz-riscos") or d["id"].startswith("norma:"):
            linhas.append(f"- {d.get('descricao') or d['id']}: {d.get('motivo') or d.get('origem') or d.get('descricao')} "
                          f"{d.get('justificativa') or '[pendente de justificativa/decisão]'}")
    linhas += ["", "**BDI e encargos sociais**", *bdi_linhas, *encargos_linhas]
    linhas += ["", f"## IV — {rotulos[3]}", "", "Critério e forma de julgamento: ____________________",
               "", f"## V — {rotulos[4]}", "", metodo_texto,
               "", f"## VI — {rotulos[5]}", "", "Método diverso ou ajuste excepcional aprovado, se houver: ____________________",
               "", f"## VII — {rotulos[6]}", "", "**Quadro da pesquisa e das cotações subsidiárias**",
               f"Data do edital/autorização: {info.get('data_edital') or 'a informar'}. {EXCECAO_COTACAO}"]
    if not cotacoes:
        linhas.append("Nenhuma pesquisa subsidiária registrada nesta revisão.")
    for c in cotacoes:
        linhas += ["", f"### {c['especificacao']} ({c['un']})",
                   f"- Regimes: {', '.join(c.get('regimes') or ())}. Situação: {c.get('situacao') or 'pesquisa pendente'}. Método: {c.get('metodo') or 'pendente'}. "
                   f"Preço apurado: {reais_br(c.get('preco'))}.",
                   f"- Origem: {c.get('origem') or 'a documentar'}.",
                   f"- Composição: {c.get('composicao') or 'pendente'}. Justificativa técnica: "
                   f"{c.get('justificativa_tecnica') or 'pendente'}.",
                   *(f"- {k}: {v or 'pesquisa a documentar'}" for k, v in (c.get("pesquisa") or {}).items()),
                   *(f"- {aviso}" for aviso in c.get("alertas", []))]
        for f in c.get("fornecedores", []):
            linhas.append(f"- {f.get('fornecedor')}: {f.get('data') or 'sem data'}, {f.get('preco') or 'sem preço'}, "
                          f"documento {f.get('documento') or 'pendente'}. {f.get('justificativa') or ''} "
                          f"{f.get('decisao_preco') or ''} {f.get('analise_preco') or ''}".strip())
        if c.get("complementar"):
            linhas.append("- Referência complementar: " + ", ".join(f"{k} {v}" for k, v in c["complementar"].items()))
        if c.get("justificativa_excecao"):
            linhas.append(f"- Exceção: {c['justificativa_excecao']}. Aprovação: {c.get('aprovacao_excecao') or 'pendente'}.")
    for extra in r.get("ajustes_jpr") or ():
        linhas.append(extra)
    parcial = r.get("comparaveis") is False
    linhas += ["", f"## VIII — {rotulos[7]}", "",
               f"- Onerado: {reais_br(r.get('total_onerado'), parcial=parcial)}. "
               f"Desonerado: {reais_br(r.get('total_desonerado'), parcial=parcial)}.",
               "- Preço máximo igual ao preço referencial do orçamento aprovado.",
               "- Conferir itens, fontes e decisões pendentes antes de assinar.",
               "", f"## IX — {rotulos[8]}", "", "**Declaração de compatibilidade com o mercado**", "",
               "________________________________________________________________________________",
               "", "## Documentos e memória de cálculo", "",
               "Anexar comprovantes, planilhas editáveis da revisão e ART. A memória consta das abas do orçamento, "
               "ORIGEM e Mapa. Registrar no Mapa as exclusões e a análise das discrepâncias.",
               "", "Elaboração e assinatura do responsável técnico: ____________________",
               "", "Aprovação por agente público distinto de quem elaborou: ____________________", ""]
    return "\n".join(linhas)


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
