"""Leituras normalizadas e tetos das janelas de uso."""
from datetime import datetime, timedelta
from math import isfinite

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


def leituras(agora=None):
    """Normaliza as leituras guardadas no registro de contas."""
    agora = agora or datetime.now()
    resultado = {}
    for conta, uso in (CC.ler().get("uso") or {}).items():
        janela_vira = _hora_local(uso.get("sessao_reinicia"))
        semana_vira = _hora_local(uso.get("semana_reinicia"))
        lido_em = _hora_local(uso.get("lido_em"))
        janela = _fracao(uso.get("sessao_pct"))
        semana = _fracao(uso.get("semana_pct"))
        if janela_vira is not None and janela_vira <= agora:
            janela = 0.0

        motivo = ""
        if semana is None:
            motivo = "sem percentual da semana"
        elif lido_em is None:
            motivo = "sem data da leitura"
        elif agora - lido_em > timedelta(hours=CC.LEITURA_VELHA_H):
            motivo = f"leitura velha (mais de {CC.LEITURA_VELHA_H} h)"
        elif semana_vira is not None and semana_vira <= agora and semana != 0:
            motivo = "semana já virou e o percentual ainda não zerou"
        resultado[conta] = {
            "janela": janela, "janela_vira": janela_vira,
            "semana": semana, "semana_vira": semana_vira,
            "lido_em": lido_em, "valida": not motivo, "motivo": motivo,
            "grupo": uso.get("grupo"),
        }
    return resultado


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


def tetos(leitura, agora, *, noite, interativo, lote_dia=None):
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
    if interativo and not noite:
        semana = LIMITE_REAL
    else:
        semana = Q.teto_ate_virada(agora, vira) if vira is not None else 1.0
    return {"janela": janela, "semana": semana, "reta": reta}
