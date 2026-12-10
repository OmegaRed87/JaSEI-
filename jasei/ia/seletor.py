"""Escolhe uma oferta da camada da tarefa pelo uso previsto e pelas viradas."""
from datetime import datetime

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
                    tarefa=None):
    # 2026-12-09 (dono): sem os dois percentuais, só sabemos quando termina o bloqueio.
    if bloqueado_ate and any(leitura.get(periodo) is None for periodo in _PERIODOS):
        return bloqueado_ate
    viradas = {leitura[f"{periodo}_vira"] for periodo in _PERIODOS
               if leitura.get(f"{periodo}_vira") is not None and leitura[f"{periodo}_vira"] > agora}
    if bloqueado_ate is not None and bloqueado_ate > agora:
        viradas.add(bloqueado_ate)
    futura = leitura.copy()
    for virada in sorted(viradas):
        for periodo in _PERIODOS:
            if futura.get(f"{periodo}_vira") == virada:
                futura[periodo] = 0.0
                futura[f"{periodo}_vira"] = None
        if bloqueado_ate is not None and virada < bloqueado_ate:
            continue
        noite_v = cotas.noite(virada)
        limites = cotas.tetos(futura, virada, noite=noite_v, interativo=interativo, lote_dia=lote_dia,
                              margem=cotas.margem(tarefa, interativo, noite_v))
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
             reservas=None, uso_recente=None, restricoes=None, reservas_grupo=None, ofertas=None):
    """Avalia a camada própria antes de tentar a econômica, quando liberada."""
    reservas = reservas or {}
    uso_recente = uso_recente or {}
    contas_ok = set(restricoes["contas"]) if restricoes and restricoes.get("contas") is not None else None
    modelos_ok = set(restricoes["modelos"]) if restricoes and restricoes.get("modelos") is not None else None
    lote_dia = cfg["tetos"]["lote_dia"]
    noite = cotas.noite(agora)
    descartes, bloqueadas = {}, []
    fim_pausas = []
    sem_leitura = None          # índice da primeira camada com oferta sem leitura válida
    for n_camada, camada in enumerate(catalogo.camadas_da_tarefa(cfg, tarefa)):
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
            dados_conta = cfg["contas"][conta]
            previsto = custo(modelo, tarefa, conta)
            reserva = _reserva_grupo(cfg, conta, chave_g, reservas, reservas_grupo)
            adicional = {periodo: previsto[periodo] + reserva.get(periodo, 0.0) for periodo in _PERIODOS}
            bloqueado_ate = leitura.get("bloqueado_ate") if leitura else None
            pausa = pausas.pausada(conta, agora, leitura)
            if pausa:
                descartes[oferta] = f"pausada (atingiu o teto + 10 pontos percentuais) até {pausa['ate']:%d/%m %H:%M}"
                fim_pausas.append(pausa["ate"])
                continue
            if bloqueado_ate is not None and bloqueado_ate > agora:
                descartes[oferta] = f"conta bloqueada até {bloqueado_ate:%H:%M}"
                bloqueadas.append((leitura, adicional, dados_conta, bloqueado_ate, n_camada))
                continue
            if not leitura or not leitura.get("valida") or any(leitura.get(p) is None for p in _PERIODOS):
                descartes[oferta] = (leitura or {}).get("motivo") or "sem leitura válida"
                sem_leitura = n_camada if sem_leitura is None else sem_leitura
                continue

            limite = cotas.tetos(leitura, agora, noite=noite, interativo=interativo, lote_dia=lote_dia,
                                 margem=cotas.margem(tarefa, interativo, noite))
            # 2026-12-08 (dono): conta em período de teste limita a janela a 70 % em qualquer horário.
            if catalogo.em_teste(dados_conta, agora):
                limite = {**limite, "janela": min(limite["janela"], 0.70)}
            folgas = _folgas(leitura, limite, adicional)
            excedidos = [periodo for periodo in _PERIODOS if folgas[periodo] < 0]
            if excedidos:
                descartes[oferta] = "uso projetado acima do teto: " + ", ".join(excedidos)
                bloqueadas.append((leitura, adicional, dados_conta, None, n_camada))
                continue

            uso_proporcional = uso_recente.get(conta, 0) / dados_conta["capacidade"]
            chave = _chave(leitura, agora, limite, folgas, uso_proporcional)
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
                               dados_conta=dados_conta, bloqueado_ate=bloqueado_ate, tarefa=tarefa)
               for leitura, adicional, dados_conta, bloqueado_ate, _ in bloqueadas)
    # 2026-12-10 (Astra): o fim de uma pausa também é uma oportunidade de reavaliar.
    espera = min((v for v in (*viradas, *(f for f in fim_pausas if f > agora)) if v is not None), default=None)
    if sem_leitura is not None and not any(n <= sem_leitura for *_, n in bloqueadas):
        # 2026-12-10 (Astra): a camada preferida só está sem leitura e pode caber logo; a virada distante de uma
        # camada posterior (ex.: Sol com a semana cheia) não vale para ela: reavalia na cadência das leituras.
        espera = None
    return {
        "ok": False, "espera_ate": espera,
        "motivo": "Nenhuma combinação de conta e modelo cabe agora." if descartes else "Nenhuma conta com modelo disponível para a tarefa.",
        "descartes": descartes,
    }
