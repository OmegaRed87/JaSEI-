"""Corpo da minuta de conferência de medição da GERAAM."""
import re
from html import escape, unescape


_VAZIO = '<p class="Texto_Justificado" style="margin:0; text-indent:0">&nbsp;</p>'
_PARAGRAFO = '<p class="Texto_Justificado" style="margin:0 0 8pt 0; text-indent:0">'
_SITUACOES = ("CONFORME", "CONFORME COM RESSALVAS", "PENDENTE DE SANEAMENTO", "NÃO CONFORME")


def apta_para_minuta(m):
    campos = ("valores", "cronologia", "signatarios", "certidoes", "art19", "pecas_contrato", "achados")
    if not all(isinstance(m.get(c), list) and all(isinstance(l, dict) for l in m[c]) for c in campos):
        return False
    if m.get("situacao") in ("CONFORME", "CONFORME COM RESSALVAS"):
        itens = m.get("itens", [])
        if not isinstance(itens, list) or any(not isinstance(i, dict) for i in itens):
            return False
        divergente = bool(m.get("pendencias")) or any(i.get("situacao") == "diverge" for i in itens)
        # 2026-12-22 (auditoria): com ressalvas, a divergência pode existir, desde que o despacho a mostre no item 5.
        if m["situacao"] == "CONFORME":
            divergente = divergente or any(a.get("tipo") == "Pendência" for a in m["achados"])
        elif m["achados"]:
            divergente = False
        if divergente:
            return False
    return m.get("situacao") in _SITUACOES and bool(m.get("encaminhamento"))


def _campo(valor, vazio="–"):
    if valor is None or valor == "":
        return vazio
    return escape(re.sub(r"\bSEI\s+(?:n[º°]\s*)?(?=\d{7,9}\b)", "", str(valor), flags=re.I))


def _titulo(texto, complemento=""):
    return (_VAZIO + '<p class="Texto_Justificado" style="text-align:center; margin:0; text-indent:0">'
            + f"<b>{texto}</b>{complemento}</p>" + _VAZIO)


def _tabela(linhas, *, titulos=(), centro=()):
    abertura = ('<table border="1" cellpadding="3" cellspacing="0" '
                'style="width:100%; border-collapse:collapse; margin-bottom:10pt;">')

    def linha(celulas, tag):
        partes = []
        for i, celula in enumerate(celulas):
            estilo = ' style="text-align:center"' if i in centro else ""
            partes.append(f'<{tag}><p class="Tabela_Texto_Alinhado_Esquerda"{estilo}>{celula}</p></{tag}>')
        return "<tr>" + "".join(partes) + "</tr>"

    cab = linha(titulos, "th") if titulos else ""
    return abertura + cab + "".join(linha(celulas, "td") for celulas in linhas) + "</table>"


def _quadro(m, bloco, colunas, centro=()):
    campos, titulos = zip(*colunas)
    linhas = []
    for item in m[bloco]:
        linha = []
        for campo in campos:
            valor = _campo(item.get(campo))
            if campo == "valor":
                valor = valor.removeprefix("R$").lstrip()
            if (campo, valor.partition(" – ")[0]) in (("na_nf", "Sem cobertura"), ("situacao", "Pendente")):
                destaque, separador, resto = valor.partition(" – ")
                valor = f"<b>{destaque}</b>{separador}{resto}"
            linha.append(valor)
        linhas.append(linha)
    if not linhas:
        linhas = [("Não se aplica ou não verificável",) + ("–",) * (len(campos) - 1)]
    return _tabela(linhas, titulos=titulos, centro=centro)


def _referencia(doc):
    return f" ({_campo(doc)})" if doc else ""


def corpo_html(numero, m):
    """Renderiza o modelo aprovado com valores tratados como texto."""
    def c(chave, vazio="–"):
        return _campo(m.get(chave), vazio)

    contrato = c("numero_contrato", c("contrato"))
    interessado = c("contratada")
    if m.get("cnpj"):
        interessado += f" – CNPJ {c('cnpj')}"
    contrato = f"nº {contrato}{_referencia(m.get('sei_contrato'))}"
    if m.get("modalidade_licitacao"):
        palavra = c("modalidade_licitacao").split()[0].lower()
        artigo = "da" if palavra.endswith(("a", "dade")) else "do"   # Concorrência, Dispensa × Pregão
        contrato += f", decorrente {artigo} {c('modalidade_licitacao')}"
    # 2026-12-06.10 (dono): rótulo em negrito, uma informação por linha, no lugar da tabela de 2 colunas
    identificacao = "".join(
        f'<p class="Texto_Justificado" style="margin:0 0 3pt 0; text-indent:0"><b>{rotulo}</b> {valor}</p>'
        for rotulo, valor in (
            ("Processo nº:", _campo(numero)),
            ("Interessado:", interessado),
            ("Contrato:", contrato),
            ("Processo-base:", c("processo_base", "")),
            ("Objeto:", c("objeto")),
            ("Referência:", c("medicao")),
            ("Da:", "Gerência de Aprovação, Avaliação e Monitoramento de Obras – GERAAM"),
            ("Para:", c("unidade_destino")),
        ) if valor)
    achados = m["achados"]
    pendencias = sum(a.get("tipo") == "Pendência" for a in achados)
    ressalvas = sum(a.get("tipo") == "Ressalva" for a in achados)
    situacao = c("situacao")
    if pendencias and situacao == "PENDENTE DE SANEAMENTO":
        situacao += f" ({'item 5.1' if pendencias == 1 else f'itens 5.1 a 5.{pendencias}'})"
    bruto = c("valor_bruto")
    if m.get("valor_por_extenso"):
        bruto += f" ({c('valor_por_extenso')})"
    if m.get("observacao_valor_bruto"):
        bruto += f" – {c('observacao_valor_bruto')}"
    liquida = m.get("situacao") in {"CONFORME", "CONFORME COM RESSALVAS"} and not pendencias
    sintese = _tabela([
        ("Situação da medição", f"<b>{situacao}</b>"),
        ("Valor medido a preços iniciais", c("valor_pi")),
        ("Reajustamento / glosa", f"{c('reajuste')} / {c('glosa')}"),
        ("Valor bruto apto à liquidação" if liquida else "Valor bruto conferido", f"<b>{bruto}</b>"),
        ("Pendências e ressalvas", f"{pendencias} {'pendência' if pendencias == 1 else 'pendências'} e "
                                   f"{ressalvas} {'ressalva' if ressalvas == 1 else 'ressalvas'} – ver item 5"),
        ("Encaminhamento proposto", c("encaminhamento_sintese", c("encaminhamento"))),
    ])
    totais = m.get("totais") if isinstance(m.get("totais"), dict) else {}
    campos_totais = ("contratado", "acumulado_anterior", "periodo", "executado", "a_executar", "executado_pct")
    evolucao = _tabela([tuple(_campo(totais.get(k)).removeprefix("R$").lstrip() for k in campos_totais)],
                      titulos=("Contratado (R$)", "Anteriores (R$)", "Esta medição (R$)",
                               "Acumulado (R$)", "Saldo (R$)", "Executado"), centro=range(6))
    cruzamento = f" ({c('calculo_medicao')})" if m.get("calculo_medicao") else ""
    designacao = f" – {c('ato_designacao')}{_referencia(m.get('sei_designacao'))}" if m.get("ato_designacao") else ""
    data_nf = f" ({c('data_nf')})" if m.get("data_nf") else ""
    data_conferencia = f" ({c('data_conferencia')})" if m.get("data_conferencia") else ""
    paragrafos = []
    # 2026-12-06.9 (dono): a numeração põe as pendências antes das ressalvas.
    for i, item in enumerate(sorted(achados, key=lambda a: a.get("tipo") != "Pendência"), 1):
        paragrafos.append(
            f"{_PARAGRAFO}<b>5.{i}. [{_campo(item.get('tipo'))}] {_campo(item.get('titulo'))}</b>"
            f"{_referencia(item.get('sei'))}. {_campo(item.get('descricao'))} "
            f"<b>Providência:</b> {_campo(item.get('providencia'))} "
            f"<b>Responsável:</b> {_campo(item.get('responsavel'))}</p>")
    if not paragrafos:
        paragrafos.append(f"{_PARAGRAFO}Não foram identificadas divergências de valores, datas ou documentos nesta conferência.</p>")
    return "\n".join([
        identificacao, _titulo("1. Síntese da conferência"), sintese,
        _titulo("2. Conferência dos valores"), _titulo("2.1. Cruzamento entre as peças dos autos", cruzamento),
        _quadro(m, "valores", (("documento", "Documento"), ("sei", "SEI nº"), ("valor", "Valor (R$)"),
                              ("conferencia", "Conferência")), (1, 2)),
        _titulo("2.2. Evolução do contrato"), evolucao,
        _titulo("3. Prazos, signatários e regularidade"), _titulo("3.1. Ordem cronológica dos atos"),
        f"{_PARAGRAFO}Vigência: {c('vigencia')}.</p>",
        _quadro(m, "cronologia", (("etapa", "Etapa"), ("data", "Data"), ("sei", "SEI nº"),
                                 ("verificacao", "Verificação")), (1, 2)),
        _titulo("3.2. Signatários", designacao),
        _quadro(m, "signatarios", (("funcao", "Função"), ("responsavel", "Responsável"),
                                   ("pecas", "Peças assinadas"), ("situacao", "Situação"))),
        _titulo("3.3. Regularidade fiscal e trabalhista"),
        _quadro(m, "certidoes", (("certidao", "Certidão"), ("sei", "SEI nº"), ("validade", "Validade"),
                                ("na_nf", f"Na NF{data_nf}"),
                                ("na_conferencia", f"Nesta conferência{data_conferencia}")), (1, 2)),
        _titulo("4. Documentos exigidos"),
        _titulo("4.1. Art. 19 da Instrução Normativa nº 002/2016 da Controladoria-Geral do Município"),
        _quadro(m, "art19", (("alinea", "Item"), ("documento", "Documento"), ("sei", "SEI nº"),
                            ("situacao", "Situação")), (0, 2)),
        _titulo("4.2. Demais peças exigidas pelo contrato e pelo Termo de Referência"),
        _quadro(m, "pecas_contrato", (("documento", "Documento"), ("sei", "SEI nº"), ("situacao", "Situação")), (1,)),
        _titulo("5. Achados, ressalvas e pendências"), *paragrafos,
        _titulo("6. Conclusão e encaminhamento"),
        f"{_PARAGRAFO}{c('conclusao', c('resumo'))}</p>",
        f"{_PARAGRAFO}{c('encaminhamento')}</p>",
    ])


def texto_do_corpo(html):
    html = re.sub(r"</p></t[dh]><t[dh]>", " | ", html)
    html = re.sub(r"</(?:tr|p)>", "\n", html)
    linhas = unescape(re.sub(r"<[^>]+>", "", html)).splitlines()
    return "\n".join(linha.strip() for linha in linhas if linha.strip())
