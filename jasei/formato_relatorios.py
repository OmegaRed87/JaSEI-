"""2026-12-06.8 (dono): apresentação e paginação dos relatórios do administrador."""

from math import ceil


LIMITE = 3500


def indicador(proporcao):
    if proporcao is None:
        return "❔"
    cor = "🟢" if proporcao < .7 else "🟡" if proporcao < .9 else "🔴"
    blocos = min(5, max(0, ceil(proporcao * 5)))
    return f"{cor} {'▰' * blocos}{'▱' * (5 - blocos)}"


def secao(cabecalho, linhas):
    """Mantém a seção inteira quando couber, repetindo o título em continuações."""
    atual = cabecalho
    for linha in linhas:
        if len(atual) + 1 + len(linha) > LIMITE and atual != cabecalho:
            yield atual
            atual = cabecalho
        atual += "\n" + linha
    yield atual
