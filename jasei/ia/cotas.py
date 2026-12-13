"""Leituras normalizadas e tetos das janelas de uso."""
from datetime import datetime, timedelta
from math import isfinite

from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei.ia import catalogo


LIMITE_REAL = 0.99
# 2026-12-09 (dono): chamadas de dia e o Diário podem ir até 10 pontos acima do teto; ao chegar lá a conta pausa
# (jasei/ia/pausas.py) e o admin é avisado.
MARGEM_EXTRA = 0.10


def margem(tarefa, interativo, noite):
    return MARGEM_EXTRA if tarefa == "dom" or (interativo and not noite) else 0.0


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
                grupo: _normalizar_uso(u_g, agora, ident=ident)
                for grupo, u_g in grupos_conta.items()
                if isinstance(u_g, dict)
            }
        resultado[conta] = norm
    for conta, grupos_conta in uso_grupos.items():
        if conta in resultado or not isinstance(grupos_conta, dict) or not grupos_conta:
            continue
        ident = _identidade_conta(conta, reg)
        if AG.eh_codex(conta) and not ident:
            continue
        grupos_norm = {
            grupo: _normalizar_uso(u_g, agora, ident=ident)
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
            and all(leitura.get(p) is not None for p in ("janela", "semana")))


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
        candidatos.append((bool(cand.get("valida")), lido_em is not None, lido_em or datetime.min, -idx, cand))

    max_bloqueio = max(bloqueios, default=None)
    if not candidatos:
        return None
    escolhida = max(candidatos, key=lambda item: item[:4])[-1].copy()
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
    if vira is not None and Q.inicio_reta_final(vira) <= agora < vira and not (noite(agora) or noite(vira)):
        return vira
    return None


def tetos(leitura, agora, *, noite, interativo, lote_dia=None, margem=0.0, queima_diurna=False):
    """Aplica os tetos da janela e da semana para o horário da chamada."""
    if noite:
        janela = N.TETO_JANELA_NOITE
    elif interativo:
        janela = N.TETO_JANELA_DIA
    else:
        janela = catalogo.PADRAO["tetos"]["lote_dia"] if lote_dia is None else lote_dia

    vira = leitura["semana_vira"]
    if vira is not None and vira <= agora:
        vira = None
    reta = vira is not None and agora >= Q.inicio_reta_final(vira)
    # 13/12/2026 (dono): só a queima sobe o teto do lote diurno, a 100 % nas últimas 5 h da semana.
    if queima_diurna and not (noite or interativo) and virada_da_queima_diurna(leitura, agora):
        janela = 1.0 if vira - agora <= timedelta(hours=N.JANELA_CLAUDE_H) else N.TETO_JANELA_DIA
    # 2026-12-09 (dono): pedido de dia também respeita o teto diário da semana (antes podia ir até LIMITE_REAL).
    semana = Q.teto_ate_virada(agora, vira) if vira is not None else 1.0
    if vira is not None and not interativo and not noite and not reta:
        semana = _teto_sem_rotina(agora, vira, semana)
    return {"janela": janela + margem, "semana": semana + margem, "reta": reta}


def _teto_sem_rotina(agora, vira, base):
    """2026-12-09 (dono): trabalho automático no fim de semana. Conta que já passou da última noite de rotina antes
    da reta final (degrau = TETO_ULTIMA_NOITE) e está em dias sem rotina (sexta/sábado) sobe aos poucos até TETO_RETA
    em 48 h, para não chegar à reta com sobra demais. Pedidos de servidor (interativo) seguem o degrau."""
    if base < N.TETO_ULTIMA_NOITE:
        return base
    fim = None
    for d in range(8):                     # fim da última noite de rotina já terminada
        dia = agora.date() - timedelta(days=d)
        termino = datetime.combine(dia + timedelta(days=1), N._hm(N.ROTINA_FIM))
        if termino <= agora and Q.noite_com_rotina(dia):
            fim = termino
            break
    if fim is None:
        return base
    alvo = min(Q.inicio_reta_final(vira), fim + timedelta(hours=48))
    if alvo <= fim:
        return base
    fracao = min(1.0, (agora - fim) / (alvo - fim))
    return round(max(base, base + (N.TETO_RETA - base) * fracao), 4)
