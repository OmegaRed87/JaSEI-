"""Escolhe uma oferta da camada da tarefa pelo uso previsto e pelas viradas."""
from datetime import datetime, timedelta

from jasei import contas_claude as CC
from jasei import nucleo as N
from jasei.ia import catalogo, cotas, pausas


_PERIODOS = ("janela", "semana")


def _folgas(leitura, tetos, adicional):
    return {
        periodo: round(min(tetos[periodo], cotas.LIMITE_REAL)
                       - ((leitura[periodo] or 0.0) + adicional[periodo]), 12)
        for periodo in _PERIODOS
    }


def _proxima_virada(leitura, agora, adicional, interativo, lote_dia, *, dados_conta=None, bloqueado_ate=None,
                    pausa_ate=None, tarefa=None, queima_diurna=False):
    viradas = {leitura[f"{periodo}_vira"] for periodo in _PERIODOS
               if leitura.get(f"{periodo}_vira") is not None and leitura[f"{periodo}_vira"] > agora}
    viradas.update(ate for ate in (bloqueado_ate, pausa_ate) if ate is not None and ate > agora)
    if queima_diurna:
        janela_final = leitura["semana_vira"] - timedelta(hours=N.JANELA_CLAUDE_H)
        if janela_final > agora:
            viradas.add(janela_final)
    futura = leitura.copy()
    for virada in sorted(viradas):
        if queima_diurna and virada >= leitura["semana_vira"]:
            break
        for periodo in _PERIODOS:
            if futura.get(f"{periodo}_vira") == virada:
                futura[periodo] = 0.0
                futura[f"{periodo}_vira"] = virada + timedelta(days=7) if periodo == "semana" else None
        if queima_diurna and not cotas.virada_da_queima_diurna(futura, virada):
            continue
        if bloqueado_ate is not None and virada < bloqueado_ate:
            continue
        if pausa_ate is not None and virada < pausa_ate and pausas._acima(futura, virada):
            continue
        noite_v = cotas.noite(virada)
        limites = cotas.tetos(futura, virada, noite=noite_v, interativo=interativo, lote_dia=lote_dia,
                              margem=cotas.margem(tarefa, interativo, noite_v), queima_diurna=queima_diurna)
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


def _esforco(dados_modelo, tarefa):
    """2026-12-09 (dono): Gemini não usa esforço separado (vai no id_cli); Claude e Codex recebem quando houver."""
    if dados_modelo.get("fabricante") == "gemini":
        return None
    if dados_modelo.get("esforco"):
        return dados_modelo["esforco"]
    if tarefa == "melhoria" and getattr(N, "MELHORIA_ESFORCO", None):
        return N.MELHORIA_ESFORCO
    return None


def _reserva_grupo(cfg, conta, chave_g, reservas, reservas_grupo):
    if reservas_grupo is not None:
        return reservas_grupo.get(chave_g, {})
    total = dict.fromkeys(_PERIODOS, 0.0)
    for membro in cotas.membros_grupo(cfg, conta):
        res_m = reservas.get(membro, {})
        for periodo in _PERIODOS:
            total[periodo] += res_m.get(periodo, 0.0)
    return total


def escolher(tarefa, *, interativo, agora, cfg, leituras, inventario, custo,
             reservas=None, uso_recente=None, restricoes=None, reservas_grupo=None, ofertas=None, admin=None):
    """Avalia a camada própria antes de tentar a econômica, quando liberada."""
    # 2026-12-11 (dono): pedido do admin pula as pausas e o ritmo (degraus); só o limite real da conta vale.
    queima_diurna = bool((restricoes or {}).get("queima_diurna"))
    admin = not queima_diurna and (N.pedido_do_admin() if admin is None else admin)
    reservas = reservas or {}
    uso_recente = uso_recente or {}
    contas_ok = set(restricoes["contas"]) if restricoes and restricoes.get("contas") is not None else None
    modelos_ok = set(restricoes["modelos"]) if restricoes and restricoes.get("modelos") is not None else None
    lote_dia = cfg["tetos"]["lote_dia"]
    noite = cotas.noite(agora)
    descartes, bloqueadas = {}, []
    melhor = None
    for camada in catalogo.camadas_da_tarefa(cfg, tarefa):
        aprovadas = []
        for conta, modelo in catalogo._ofertas_da_camada(cfg, camada, inventario, agora=agora):
            dados_modelo = cfg["modelos"][modelo]
            if contas_ok is not None and conta not in contas_ok:
                continue
            if modelos_ok is not None and modelo not in modelos_ok and dados_modelo["id_cli"] not in modelos_ok:
                continue
            # 2026-12-09 (dono): a admissão fornece os slots físicos aptos e a leitura reconciliada do grupo.
            if ofertas is not None and (conta, modelo) not in ofertas:
                continue
            oferta = f"{conta}/{modelo}"
            chave_g = cotas.chave_grupo(cfg, conta, modelo)
            # 2026-12-09 (dono): leitura, reserva e bloqueio valem no grupo de cota x grupo de uso.
            leitura = (leituras.get(chave_g) if ofertas is not None
                       else cotas.leitura_do_grupo(cfg, leituras, conta, modelo, agora=agora))
            if not leitura or not leitura.get("valida") or any(leitura.get(p) is None for p in _PERIODOS):
                descartes[oferta] = (leitura or {}).get("motivo") or "sem leitura válida"
                continue
            # 13/12/2026 (dono): revalida a oferta a cada chamada, inclusive se a semana virou durante o processo.
            if queima_diurna and not cotas.virada_da_queima_diurna(leitura, agora):
                descartes[oferta] = "fora da reta final diurna"
                continue
            dados_conta = cfg["contas"][conta]
            previsto = custo(modelo, tarefa, conta)
            reserva = _reserva_grupo(cfg, conta, chave_g, reservas, reservas_grupo)
            adicional = {periodo: previsto[periodo] + reserva.get(periodo, 0.0) for periodo in _PERIODOS}
            bloqueado_ate = leitura.get("bloqueado_ate") if leitura else None
            # 13/12/2026 (dono): a pausa do teto diurno comum não reduz o teto próprio da queima.
            pausa = None if admin or queima_diurna else pausas.pausada(conta, agora, leitura)
            pausa_ate = pausa["ate"] if pausa else None
            if pausa:
                descartes[oferta] = f"pausada (atingiu o teto + 10 pontos percentuais) até {pausa['ate']:%d/%m %H:%M}"
            elif bloqueado_ate is not None and bloqueado_ate > agora:
                descartes[oferta] = f"conta bloqueada até {bloqueado_ate:%H:%M}"
            limite = cotas.tetos(leitura, agora, noite=noite, interativo=interativo, lote_dia=lote_dia,
                                 margem=cotas.margem(tarefa, interativo, noite), queima_diurna=queima_diurna)
            if admin:
                limite = {**limite, "janela": cotas.LIMITE_REAL, "semana": cotas.LIMITE_REAL}
            # 2026-12-08 (dono): conta em período de teste limita a janela a 70 % em qualquer horário.
            if catalogo.em_teste(dados_conta, agora):
                limite = {**limite, "janela": min(limite["janela"], 0.70)}
            folgas = _folgas(leitura, limite, adicional)
            # 13/12/2026 (dono): no aviso, mostra a oferta mais perto de caber e a folga antes da chamada.
            bloqueada = oferta in descartes
            margem = (not bloqueada, min(folgas.values()))
            if melhor is None or margem > melhor[0]:
                melhor = (margem, {"conta": conta, "modelo": modelo, "previsto": previsto,
                                   "folga": {p: round(folgas[p] + previsto[p], 12) for p in _PERIODOS}})
            if bloqueada:
                bloqueadas.append((leitura, adicional, dados_conta, bloqueado_ate, pausa_ate))
                continue
            excedidos = [periodo for periodo in _PERIODOS if folgas[periodo] < 0]
            if excedidos:
                descartes[oferta] = "uso projetado acima do teto: " + ", ".join(excedidos)
                bloqueadas.append((leitura, adicional, dados_conta, None, None))
                continue

            uso_proporcional = uso_recente.get(conta, 0) / dados_conta["capacidade"]
            chave = _chave(leitura, agora, limite, folgas, uso_proporcional)
            if queima_diurna:
                chave = (leitura["semana_vira"], *chave)
            aprovadas.append((chave, conta, modelo, chave_g))

        if aprovadas:
            _, conta, modelo, chave_g = min(aprovadas, key=lambda oferta: oferta[0])
            dados_modelo = cfg["modelos"][modelo]
            return {
                "ok": True, "conta": conta, "fabricante": cfg["contas"][conta]["fabricante"],
                "modelo": modelo, "id_cli": dados_modelo["id_cli"],
                "esforco": _esforco(dados_modelo, tarefa),
                "camada": camada, "grupo_cota": chave_g[1],
                "motivo": f"{modelo} na {conta} cabe nos tetos e tem prioridade na camada {camada}.",
                "descartes": descartes,
            }

    viradas = (_proxima_virada(leitura, agora, adicional, interativo, lote_dia,
                               dados_conta=dados_conta, bloqueado_ate=bloqueado_ate, pausa_ate=pausa_ate, tarefa=tarefa,
                               queima_diurna=queima_diurna)
               for leitura, adicional, dados_conta, bloqueado_ate, pausa_ate in bloqueadas)
    espera = min((virada for virada in viradas if virada is not None), default=None)
    return {
        "ok": False, "espera_ate": espera,
        "motivo": "Nenhuma combinação de conta e modelo cabe agora." if descartes else "Nenhuma conta com modelo disponível para a tarefa.",
        "descartes": descartes,
        "melhor_oferta": melhor[1] if melhor else None,
    }
