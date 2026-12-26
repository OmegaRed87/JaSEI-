"""Leituras normalizadas e tetos das janelas de uso."""
from datetime import datetime, timedelta
from math import isfinite

from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei.ia import catalogo


LIMITE_REAL = 0.99


def _hora_local(texto):
    hora = CC._hora(texto)
    if hora is not None and hora.tzinfo is not None:
        return hora.astimezone().replace(tzinfo=None)
    return hora


def _fracao(valor):
    if type(valor) in (int, float) and 0 <= valor and isfinite(valor):
        return valor
    return None


def _identidade_conta(conta, registro):
    try:
        if conta in AG.CONTAS:
            return CC._identidade_slot(conta, registro) or {}
        return CC.identidade(conta) or {}
    except Exception:
        return {}


def _normalizar_uso(uso, agora, ident=None):
    janela_vira = _hora_local(uso.get("sessao_reinicia"))
    semana_vira = _hora_local(uso.get("semana_reinicia"))
    lido_em = _hora_local(uso.get("lido_em"))
    janela = _fracao(uso.get("sessao_pct"))
    semana = _fracao(uso.get("semana_pct"))
    if janela is not None and janela_vira is not None and janela_vira <= agora:
        janela = 0.0

    motivo = ""
    # 2026-12-09 (dono): troca de identidade na conta invalida a leitura anterior.
    email_uso = (uso.get("email") or "").strip().lower()
    email_ident = ((ident or {}).get("email") or "").strip().lower()
    org_uso = (uso.get("org") or "").strip().lower()
    org_ident = ((ident or {}).get("org") or "").strip().lower()
    if email_uso and email_ident and (email_uso != email_ident or (org_uso and org_ident and org_uso != org_ident)):
        motivo = "identidade da conta mudou"
    elif lido_em is None:
        motivo = "sem data da leitura"
    elif agora - lido_em > timedelta(hours=CC.LEITURA_VELHA_H):
        motivo = f"leitura velha (mais de {CC.LEITURA_VELHA_H} h)"
    semana_atual = semana is not None and (semana_vira is None or semana_vira > agora or semana == 0)
    # 2026-12-09 (dono): uma leitura parcial só cobre o período que foi observado.
    observados = () if motivo else tuple(
        periodo for periodo, observado in (("janela", janela is not None), ("semana", semana_atual)) if observado
    )
    if not motivo:
        if semana is None:
            motivo = "sem percentual da semana"
        elif not semana_atual:
            motivo = "semana já virou e o percentual ainda não zerou"
        elif janela is None:
            motivo = "sem percentual da janela"
    return {
        "observados": observados,
        "janela": janela, "janela_vira": janela_vira,
        "semana": semana, "semana_vira": semana_vira,
        "lido_em": lido_em, "valida": not motivo, "motivo": motivo,
        "grupo": uso.get("grupo"),
    }


def leituras(agora=None):
    """Normaliza as leituras guardadas no registro de contas."""
    agora = agora or datetime.now()
    reg = CC.ler()
    uso_grupos = reg.get("uso_grupos") or {}
    resultado = {}
    for conta, uso in (reg.get("uso") or {}).items():
        if not isinstance(uso, dict):
            continue
        ident = _identidade_conta(conta, reg)
        if AG.eh_codex(conta) and not ident:
            continue
        norm = _normalizar_uso(uso, agora, ident=ident)
        grupos_conta = uso_grupos.get(conta)
        if isinstance(grupos_conta, dict) and grupos_conta:
            norm["grupos"] = {
                grupo: {**_normalizar_uso(u_g, agora, ident=ident), "conta": conta}
                for grupo, u_g in grupos_conta.items()
                if isinstance(u_g, dict)
            }
        norm["conta"] = conta
        resultado[conta] = norm
    for conta, grupos_conta in uso_grupos.items():
        if conta in resultado or not isinstance(grupos_conta, dict) or not grupos_conta:
            continue
        ident = _identidade_conta(conta, reg)
        if AG.eh_codex(conta) and not ident:
            continue
        grupos_norm = {
            grupo: {**_normalizar_uso(u_g, agora, ident=ident), "conta": conta}
            for grupo, u_g in grupos_conta.items()
            if isinstance(u_g, dict)
        }
        if grupos_norm:
            primeiro = next(iter(grupos_norm.values())).copy()
            primeiro["grupos"] = grupos_norm
            resultado[conta] = primeiro
    return resultado


def chave_grupo(cfg, conta, modelo):
    """2026-12-09 (dono): chave de contabilização = (fabricante, grupo_cota, grupo_uso)."""
    dados_conta = ((cfg or {}).get("contas") or {}).get(conta) or {}
    fab = dados_conta.get("fabricante", "")
    gc = catalogo.grupo_cota(cfg, conta)
    gu = ""
    if fab == "gemini":
        dados_modelo = ((cfg or {}).get("modelos") or {}).get(modelo) or {}
        gu = dados_modelo.get("grupo") or AG.grupo_uso_modelo(dados_modelo.get("id_cli", ""))
    return (fab, gc, gu)


def membros_grupo(cfg, conta):
    """2026-12-09 (dono): contas do catálogo que compartilham fabricante e grupo_cota."""
    contas = (cfg or {}).get("contas") or {}
    if conta not in contas or not isinstance(contas[conta], dict):
        return [conta]
    fab = contas[conta].get("fabricante", "")
    gc = catalogo.grupo_cota(cfg, conta)
    return [c for c, d in contas.items()
            if isinstance(d, dict) and d.get("fabricante", "") == fab and catalogo.grupo_cota(cfg, c) == gc]


def _dt_valor(valor):
    if isinstance(valor, datetime):
        return valor.replace(tzinfo=None)
    if isinstance(valor, str):
        return _hora_local(valor)
    return None


def _leitura_da_conta(leituras_mapa, conta, fabricante, grupo):
    leitura = (leituras_mapa or {}).get(conta)
    if not isinstance(leitura, dict) or not leitura:
        return None
    if fabricante != "gemini" or not grupo:
        return leitura
    grupos = leitura.get("grupos")
    if isinstance(grupos, dict) and isinstance(grupos.get(grupo), dict):
        return grupos[grupo]
    if grupo == (leitura.get("grupo") or "Gemini Models"):
        return leitura
    return None


def _leitura_valida(leitura):
    return (bool(leitura) and leitura.get("valida")
            and all(_fracao(leitura.get(p)) is not None for p in ("janela", "semana")))


def membros_com_leitura(cfg, conta, leituras, fabricante, grupo):
    return [m for m in membros_grupo(cfg, conta)
            if _leitura_valida(_leitura_da_conta(leituras, m, fabricante, grupo))]


def leitura_do_grupo(cfg, leituras_mapa, conta, modelo, agora=None):
    """2026-12-09 (dono): escolhe a leitura mais recente entre os membros do grupo e propaga bloqueio."""
    agora = agora or datetime.now()
    fab, _, gu = chave_grupo(cfg, conta, modelo)
    candidatos = []
    bloqueios = []
    for idx, membro in enumerate(membros_grupo(cfg, conta)):
        cand = _leitura_da_conta(leituras_mapa, membro, fab, gu)
        if not cand:
            continue
        if _leitura_valida(cand):
            for fonte in (leituras_mapa[membro], cand):
                for chave_bloq in ("bloqueado_ate", "bloqueada_ate"):
                    b = _dt_valor(fonte.get(chave_bloq))
                    if b is not None and b > agora:
                        bloqueios.append(b)
        lido_em = _dt_valor(cand.get("lido_em"))
        candidatos.append((bool(_leitura_valida(cand)), lido_em is not None, lido_em or datetime.min, -idx, cand))

    max_bloqueio = max(bloqueios, default=None)
    if not candidatos:
        return None
    escolhida = {**max(candidatos, key=lambda item: item[:4])[-1], "conta": conta}
    janela_vira = _dt_valor(escolhida.get("janela_vira"))
    # 2026-12-09 (dono): só a leitura bruta zera na virada, antes de receber débitos.
    if escolhida.get("janela") not in (None, 0.0) and janela_vira is not None and janela_vira <= agora:
        escolhida["janela"] = 0.0
    if max_bloqueio is not None:
        escolhida["bloqueado_ate"] = max_bloqueio
    return escolhida


def cobre_periodo(leitura, periodo, fim):
    # 2026-12-09 (dono): só quita com observação do período feita ao fim da tentativa ou depois.
    lido = _dt_valor(leitura.get("lido_em"))
    virada = _dt_valor(leitura.get(f"{periodo}_vira"))
    observado = periodo in leitura.get("observados", ()) if "observados" in leitura else leitura.get("valida", True)
    return (observado and leitura.get(periodo) is not None and lido is not None and lido >= fim
            and (virada is None or virada > fim))


def medidas_da_chamada(antes, depois, inicio, fim):
    # 2026-12-08 (dono): o cache repetido não mede consumo; uma virada invalida o delta.
    periodos = ("janela", "semana")
    inicial = {p: antes[p] for p in periodos if antes.get(p) is not None}
    final = {p: depois[p] for p in periodos if depois.get(p) is not None}
    virada = any((p in inicial and p in final and final[p] < inicial[p])
                 or (antes.get(f"{p}_vira") is not None and inicio < antes[f"{p}_vira"] <= fim)
                 for p in periodos)
    if "lido_em" in depois and (depois["lido_em"] is None
                               or (antes.get("lido_em") and depois["lido_em"] <= antes["lido_em"])):
        final = {}
    final = {p: valor for p, valor in final.items() if cobre_periodo(depois, p, fim)}
    return {"antes": inicial, "depois": final, "virada": virada}


def noite(agora):
    """Reconhece o horário da rotina, incluindo a madrugada do dia seguinte."""
    inicio, fim = N.ROTINA_HORA, N.ROTINA_FIM
    if not N.no_intervalo(inicio, fim, agora):
        return False
    dia = agora.date()
    hora_fim = N._hm(fim)
    if N._hm(inicio) > hora_fim and agora.time() < hora_fim:
        dia -= timedelta(days=1)
    return dia.weekday() in N.ROTINA_DIAS


def virada_da_queima_diurna(leitura, agora):
    # 13/12/2026 (dono): só vale na reta final de uma virada semanal fora do horário noturno.
    vira = leitura.get("semana_vira")
    # 23/12/2026: virada logo na abertura da rotina (menos de 2 h de noite antes dela) também se aproveita de dia.
    vira_de_noite = vira is not None and noite(vira) and noite(vira - timedelta(hours=2))
    if vira is not None and Q.inicio_reta_final(vira) <= agora < vira and not (noite(agora) or vira_de_noite):
        return vira
    return None


def proxima_virada_semanal(vira, agora):
    if vira is not None and vira <= agora:
        semana = timedelta(days=7)
        vira += ((agora - vira) // semana + 1) * semana
    return vira


def uso_maximo_claude(agora):
    """Período temporário em que o dono mandou gastar as contas Claude até o limite real."""
    if not N.USO_MAXIMO_CLAUDE:
        return False
    inicio, fim = map(datetime.fromisoformat, N.USO_MAXIMO_CLAUDE)
    return inicio <= agora < fim


def tetos(leitura, agora, *, noite, interativo, lote_dia=None, margem=0.0, queima_diurna=False):
    """Calcula os tetos do piloto. A chave opcional conta identifica o slot da oferta.

    lote_dia, margem e queima_diurna são aceitos por compatibilidade.
    """
    vira = proxima_virada_semanal(leitura.get("semana_vira"), agora)
    inicio_reta = Q.inicio_reta_final(vira) if vira is not None else None
    reta = vira is not None and inicio_reta <= agora < vira
    semana = LIMITE_REAL
    if interativo:
        janela = N.TETO_JANELA_HUMANO
    elif str(leitura.get("conta") or "").startswith("conta") and uso_maximo_claude(agora):
        janela, reta = LIMITE_REAL, True        # reta dá a preferência na escolha da conta
    elif reta:
        if vira - agora <= timedelta(hours=N.JANELA_CLAUDE_H):
            janela = LIMITE_REAL
        else:
            janela = N.TETO_JANELA_AUTO_NOITE if noite else N.TETO_JANELA_AUTO_RETA_DIA
    else:
        manha = agora.replace(hour=8, minute=0, second=0, microsecond=0)
        janela_vira = leitura.get("janela_vira") or agora
        if janela_vira <= agora:
            janela_vira = agora + timedelta(hours=N.JANELA_CLAUDE_H)
        cruza_manha = agora < manha < janela_vira
        janela = N.TETO_JANELA_AUTO_NOITE if noite and not cruza_manha else N.TETO_JANELA_AUTO_DIA
        rampa = 0.50
        if vira is not None:
            inicio = vira - timedelta(days=7)
            progresso = (agora - inicio) / (inicio_reta - inicio) if agora > inicio else 0.0
            rampa = N.RAMPA_INICIO + (N.RAMPA_FIM - N.RAMPA_INICIO) * progresso
        semana = min(rampa, N.TETO_SEMANA_AUTO_CONTA.get(leitura.get("conta"), LIMITE_REAL))
    if folga := N.TETO_JANELA_CONTA.get(leitura.get("conta")):
        teto, inicio, fim = folga
        if datetime.fromisoformat(inicio) <= agora < datetime.fromisoformat(fim):   # também no pedido de pessoa
            janela = min(janela, teto)
    regra = CC.tetos_temporarios(leitura["conta"], agora, leitura.get("janela_vira")) if leitura.get("conta") else {}
    janela, semana = min(janela, regra.get("janela", janela)), min(semana, regra.get("semana", semana))
    return {"janela": min(janela, LIMITE_REAL), "semana": semana, "reta": reta}
