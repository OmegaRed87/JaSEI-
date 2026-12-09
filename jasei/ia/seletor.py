"""Escolhe uma oferta da camada da tarefa pelo uso previsto e pelas viradas."""
from datetime import datetime

from jasei import contas_claude as CC
from jasei.ia import catalogo, cotas


_PERIODOS = ("janela", "semana")


def _folgas(leitura, tetos, adicional):
    return {
        periodo: round(min(tetos[periodo], cotas.LIMITE_REAL)
                       - ((leitura[periodo] or 0.0) + adicional[periodo]), 12)
        for periodo in _PERIODOS
    }


def _proxima_virada(leitura, agora, adicional, interativo, lote_dia, *, dados_conta=None):
    viradas = sorted({leitura[f"{periodo}_vira"] for periodo in _PERIODOS
                      if leitura[f"{periodo}_vira"] is not None and leitura[f"{periodo}_vira"] > agora})
    futura = leitura.copy()
    for virada in viradas:
        for periodo in _PERIODOS:
            if futura[f"{periodo}_vira"] == virada:
                futura[periodo] = 0.0
                futura[f"{periodo}_vira"] = None
        limites = cotas.tetos(futura, virada, noite=cotas.noite(virada),
                             interativo=interativo, lote_dia=lote_dia)
        if catalogo.em_teste(dados_conta, virada):
            limites = {**limites, "janela": min(limites["janela"], 0.70)}
        if min(_folgas(futura, limites, adicional).values()) >= 0:
            return virada
    return None


def _chave(leitura, agora, tetos, folgas, uso_proporcional):
    virada = leitura["semana_vira"]
    if virada is not None and virada <= agora:
        virada = None
    prazo = CC.prazo_de_perda({
        "janela": leitura["janela"], "janela_fim": leitura["janela_vira"],
        "teto_janela": min(tetos["janela"], cotas.LIMITE_REAL),
        "usado": leitura["semana"], "virada": virada,
    }, agora)
    return (not tetos["reta"], prazo, virada or datetime.max, -min(folgas.values()), uso_proporcional)


def escolher(tarefa, *, interativo, agora, cfg, leituras, inventario, custo, reservas=None, uso_recente=None):
    """Avalia a camada própria antes de tentar a econômica, quando liberada."""
    reservas = reservas or {}
    uso_recente = uso_recente or {}
    lote_dia = cfg["tetos"]["lote_dia"]
    noite = cotas.noite(agora)
    descartes, bloqueadas = {}, []
    for camada in catalogo.camadas_da_tarefa(cfg, tarefa):
        aprovadas = []
        for conta, modelo in catalogo._ofertas_da_camada(cfg, camada, inventario, agora=agora):
            oferta = f"{conta}/{modelo}"
            leitura = leituras.get(conta)
            if not leitura or not leitura["valida"]:
                descartes[oferta] = (leitura or {}).get("motivo") or "sem leitura válida"
                continue
            if leitura["janela_vira"] is not None and leitura["janela_vira"] <= agora:
                leitura = {**leitura, "janela": 0.0}

            limite = cotas.tetos(leitura, agora, noite=noite, interativo=interativo, lote_dia=lote_dia)
            dados_conta = cfg["contas"][conta]
            # 2026-12-08 (dono): conta em período de teste limita a janela a 70 % em qualquer horário.
            if catalogo.em_teste(dados_conta, agora):
                limite = {**limite, "janela": min(limite["janela"], 0.70)}
            previsto = custo(modelo, tarefa, conta)
            reserva = reservas.get(conta, {})
            adicional = {periodo: previsto[periodo] + reserva.get(periodo, 0.0) for periodo in _PERIODOS}
            folgas = _folgas(leitura, limite, adicional)
            excedidos = [periodo for periodo in _PERIODOS if folgas[periodo] < 0]
            if excedidos:
                descartes[oferta] = "uso projetado acima do teto: " + ", ".join(excedidos)
                bloqueadas.append((leitura, adicional, dados_conta))
                continue

            uso_proporcional = uso_recente.get(conta, 0) / dados_conta["capacidade"]
            chave = _chave(leitura, agora, limite, folgas, uso_proporcional)
            aprovadas.append((chave, conta, modelo))

        if aprovadas:
            _, conta, modelo = min(aprovadas, key=lambda oferta: oferta[0])
            return {
                "ok": True, "conta": conta, "modelo": modelo,
                "id_cli": cfg["modelos"][modelo]["id_cli"], "camada": camada,
                "motivo": f"{modelo} na {conta} cabe nos tetos e tem prioridade na camada {camada}.",
                "descartes": descartes,
            }

    viradas = (_proxima_virada(leitura, agora, adicional, interativo, lote_dia, dados_conta=dados_conta)
               for leitura, adicional, dados_conta in bloqueadas)
    espera = min((virada for virada in viradas if virada is not None), default=None)
    return {
        "ok": False, "espera_ate": espera,
        "motivo": "Nenhuma oferta cabe agora." if descartes else "Nenhuma oferta disponível para a tarefa.",
        "descartes": descartes,
    }
