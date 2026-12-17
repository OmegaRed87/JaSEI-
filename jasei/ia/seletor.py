"""Escolhe uma oferta da camada da tarefa pelo uso previsto e pelas viradas."""
from datetime import datetime, timedelta

from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei.ia import catalogo, cotas, saude


_PERIODOS = ("janela", "semana")


def _folgas(leitura, tetos, adicional):
    return {
        periodo: round(min(tetos[periodo], cotas.LIMITE_REAL)
                       - ((leitura[periodo] or 0.0) + adicional[periodo]), 12)
        for periodo in _PERIODOS
    }


def _tetos_da_oferta(leitura, agora, interativo, dados_conta):
    limites = cotas.tetos(leitura, agora, noite=cotas.noite(agora), interativo=interativo)
    if catalogo.em_teste(dados_conta, agora):
        limites["janela"] = min(limites["janela"], 0.70)
    return limites


def _proxima_virada(leitura, agora, adicional, interativo, *, dados_conta, bloqueado_ate,
                    elegivel=None, disponivel_ate=None):
    viradas = {leitura[f"{periodo}_vira"] for periodo in _PERIODOS
               if leitura.get(f"{periodo}_vira") is not None and leitura[f"{periodo}_vira"] > agora}
    if bloqueado_ate is not None and bloqueado_ate > agora:
        viradas.add(bloqueado_ate)
    futura = leitura.copy()
    semana = cotas.proxima_virada_semanal(leitura["semana_vira"], agora)
    futura["semana_vira"] = semana
    if semana is not None:
        viradas.add(semana)
    if not interativo:
        viradas.update(Q.proxima(hora, agora) for hora in (N.ROTINA_HORA, N.ROTINA_FIM, "08:00"))
    if semana is not None and not interativo:
        viradas.update(v for v in (Q.inicio_reta_final(semana), semana - timedelta(hours=N.JANELA_CLAUDE_H))
                       if agora < v < semana)
        viradas.update(agora + timedelta(minutes=30 * passo) for passo in range(1, 49))
    for virada in sorted(viradas):
        if disponivel_ate is not None and virada >= disponivel_ate:
            break
        for periodo in _PERIODOS:
            if futura.get(f"{periodo}_vira") == virada:
                futura[periodo] = 0.0
                futura[f"{periodo}_vira"] = virada + timedelta(days=7) if periodo == "semana" else None
        if elegivel is not None and not elegivel(futura, virada):
            continue
        if bloqueado_ate is not None and virada < bloqueado_ate:
            continue
        limites = _tetos_da_oferta(futura, virada, interativo, dados_conta)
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
             reservas=None, uso_recente=None, restricoes=None, reservas_grupo=None, ofertas=None, admin=None,
             contas_problema=None):
    """Avalia a camada própria antes da econômica. Interativo define os tetos de qualquer servidor."""
    queima_diurna = bool((restricoes or {}).get("queima_diurna"))
    reservas = reservas or {}
    uso_recente = uso_recente or {}
    contas_ok = set(restricoes["contas"]) if restricoes and restricoes.get("contas") is not None else None
    modelos_ok = set(restricoes["modelos"]) if restricoes and restricoes.get("modelos") is not None else None
    descartes, bloqueadas = {}, []
    problemas = saude.problemas() if contas_problema is None else contas_problema
    if ofertas is None and problemas:
        leituras = {c: leitura for c, leitura in leituras.items() if c not in problemas}
    melhor = None
    for camada in catalogo.camadas_da_tarefa(cfg, tarefa):
        aprovadas = []
        for conta, modelo in catalogo._ofertas_da_camada(cfg, camada, inventario, agora=agora, tarefa=tarefa):
            dados_modelo = cfg["modelos"][modelo]
            if contas_ok is not None and conta not in contas_ok:
                continue
            if modelos_ok is not None and modelo not in modelos_ok and dados_modelo["id_cli"] not in modelos_ok:
                continue
            oferta = f"{conta}/{modelo}"
            if conta in problemas:
                descartes[oferta] = saude.motivo_descarte(problemas[conta])
                continue
            # 2026-12-09 (dono): a admissão fornece os slots físicos aptos e a leitura reconciliada do grupo.
            if ofertas is not None and (conta, modelo) not in ofertas:
                continue
            chave_g = cotas.chave_grupo(cfg, conta, modelo)
            # 2026-12-09 (dono): leitura, reserva e bloqueio valem no grupo de cota x grupo de uso.
            leitura = (leituras.get(chave_g) if ofertas is not None
                       else cotas.leitura_do_grupo(cfg, leituras, conta, modelo, agora=agora))
            if not cotas._leitura_valida(leitura):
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
            bloqueado_ate = leitura.get("bloqueado_ate")
            if bloqueado_ate is not None and bloqueado_ate > agora:
                descartes[oferta] = f"conta bloqueada até {bloqueado_ate:%H:%M}"
            leitura = {**leitura, "conta": conta}
            limite = _tetos_da_oferta(leitura, agora, interativo, dados_conta)
            folgas = _folgas(leitura, limite, adicional)
            # 13/12/2026 (dono): no aviso, mostra a oferta mais perto de caber e a folga antes da chamada.
            bloqueada = oferta in descartes
            prioridade = (not bloqueada, min(folgas.values()))
            if melhor is None or prioridade > melhor[0]:
                melhor = (prioridade, {"conta": conta, "modelo": modelo, "previsto": previsto,
                                   "folga": {p: round(folgas[p] + previsto[p], 12) for p in _PERIODOS}})
            if bloqueada:
                bloqueadas.append((leitura, adicional, dados_conta, bloqueado_ate))
                continue
            excedidos = [periodo for periodo in _PERIODOS if folgas[periodo] < 0]
            if excedidos:
                descartes[oferta] = "uso projetado acima do teto: " + ", ".join(excedidos)
                bloqueadas.append((leitura, adicional, dados_conta, None))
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

    elegivel = cotas.virada_da_queima_diurna if queima_diurna else None
    viradas = (_proxima_virada(leitura, agora, adicional, interativo,
                               dados_conta=dados_conta, bloqueado_ate=bloqueado_ate, elegivel=elegivel,
                               disponivel_ate=leitura["semana_vira"] if queima_diurna else None)
               for leitura, adicional, dados_conta, bloqueado_ate in bloqueadas)
    espera = min((virada for virada in viradas if virada is not None), default=None)
    return {
        "ok": False, "espera_ate": espera,
        "motivo": "Nenhuma combinação de conta e modelo cabe agora." if descartes else "Nenhuma conta com modelo disponível para a tarefa.",
        "descartes": descartes,
        "melhor_oferta": melhor[1] if melhor else None,
    }
