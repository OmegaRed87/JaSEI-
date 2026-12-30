"""Contrato dos cartões recebidos das IAs e reaproveitados pela fila e pelas minutas."""
from sei_texto import so_digitos


def _texto(valor):
    return isinstance(valor, str) and bool(valor.strip())


def ajustar_lacunas(analise):
    """30/12/2026: a lacuna já identificada, mas fora do formato, não vale outra análise inteira. Não inventa nem esconde item."""
    cobertura = analise.get("cobertura") if isinstance(analise, dict) else None
    if isinstance(cobertura, dict) and isinstance(cobertura.get("nao_lidos"), list):
        lacunas = [{"documento": x} if isinstance(x, str) else x for x in cobertura["nao_lidos"]]
        cobertura["nao_lidos"] = [{**x, "motivo": "motivo não informado"} if isinstance(x, dict) and _texto(x.get("documento"))
                                  and not _texto(x.get("motivo")) else x for x in lacunas]
    return analise


def _validar_cobertura(cobertura):
    if not isinstance(cobertura, dict) or not isinstance(cobertura.get("nao_lidos"), list):
        raise ValueError("Cobertura sem lista de itens não lidos.")
    faltantes = 0
    for total, lidos in (("documentos_total", "documentos_lidos"), ("pranchas_total", "pranchas_conferidas")):
        n, m = cobertura.get(total), cobertura.get(lidos)
        if type(n) is not int or type(m) is not int or not 0 <= m <= n:
            raise ValueError("Contagem de cobertura inválida.")
        faltantes += n - m
    lacunas = cobertura["nao_lidos"]
    if len(lacunas) < faltantes or any(not isinstance(item, dict) or not _texto(item.get("documento"))
                                       or not _texto(item.get("motivo")) for item in lacunas):
        raise ValueError(f"A cobertura não identifica as lacunas ({faltantes} por ler, {len(lacunas)} na lista).")


def validar_analise(analise, *, tarefa="analise", numero=None, unidade=None, legado=False, dados=None):
    """Valida sem alterar a candidata. O robô completa identidade e modelo na publicação.

    Cartões antigos podem não ter o objeto resposta. Uma atualização sobre minuciosa
    pode conservar a profundidade e retirar a cobertura anterior (regra incremental).
    A tarefa minuciosa em si sempre exige cobertura consolidada pelo robô.
    """
    if not isinstance(analise, dict) or not _texto(analise.get("pedido")):
        raise ValueError("Análise sem pedido válido.")
    profundidades = {"triagem": ("triagem",), "analise": ("completa", "minuciosa"),
                     "minuciosa": ("minuciosa",)}
    if (analise.get("profundidade") not in profundidades[tarefa] or analise.get("economica")
            or analise.get("_anterior")):
        raise ValueError("Profundidade incompatível com a tarefa.")
    if numero and "numero" in analise:
        n = analise["numero"]
        if not _texto(n) or so_digitos(n) != so_digitos(numero):
            raise ValueError("Análise de outro processo.")
    if unidade and "unidade" in analise and analise["unidade"] != unidade:
        raise ValueError("Análise de outra unidade.")
    if dados is not None and "versoes_texto" in analise:
        from sei_resumo import versoes_texto
        if analise["versoes_texto"] != versoes_texto(dados):
            raise ValueError("A coleta mudou desde a análise.")
    if not _texto(analise.get("classificacao")) or analise.get("prioridade") not in ("alta", "média", "baixa"):
        raise ValueError("Classificação ou prioridade inválida.")
    if not _texto(analise.get("provavel_resposta")):
        raise ValueError("Sugestão de resposta ausente.")
    pendencias = analise.get("pendencias")
    if not isinstance(pendencias, list) or not all(_texto(p) for p in pendencias):
        raise ValueError("Lista de pendências ausente ou inválida.")
    if not legado or "resposta" in analise:
        resposta = analise.get("resposta")
        if (not isinstance(resposta, dict) or not _texto(resposta.get("motivo"))
                or any(not isinstance(resposta.get(k), str) for k in ("tipo_sei", "destinatario", "modelo_id"))):
            raise ValueError("Documento de resposta ausente ou inválido.")
    if tarefa == "minuciosa" or "cobertura" in analise:
        _validar_cobertura(analise.get("cobertura"))
    return analise
