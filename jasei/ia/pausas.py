"""2026-12-09 (dono): margem de 10 pontos acima do teto para chamadas de dia e o Diário; conta que chega a
teto + margem é pausada (só ela) até a virada ou até o admin liberar, e o admin é avisado."""
from datetime import datetime
import json
import threading

from jasei import nucleo as N
from jasei.ia import catalogo, cotas

ARQ = "ia_pausas.json"
_TRAVA = threading.Lock()


def _arq():
    return N.BASE / "estado" / ARQ


def ler(agora=None):
    agora = agora or datetime.now()
    try:
        dados = json.loads(_arq().read_text(encoding="utf-8")) or {}
    except Exception:
        dados = {}
    vivas = {}
    for conta, p in dados.items():
        try:
            ate = datetime.fromisoformat(p["ate"])
        except (KeyError, TypeError, ValueError):
            continue
        if ate > agora:
            vivas[conta] = {**p, "ate": ate}
    return vivas


def _acima(leitura, agora):
    """Períodos em que a leitura está em teto + margem ou acima (regra do momento: noite ou dia)."""
    noite = cotas.noite(agora)
    base = cotas.tetos(leitura, agora, noite=noite, interativo=not noite)
    saida = []
    for periodo in ("janela", "semana"):
        limite = base[periodo] + cotas.MARGEM_EXTRA
        vira = leitura.get(f"{periodo}_vira")
        if limite < cotas.LIMITE_REAL and leitura[periodo] >= limite - 1e-9 and vira and vira > agora:
            saida.append((periodo, leitura[periodo], limite, vira))
    return saida


def pausada(conta, agora=None, leitura=None):
    """A pausa vale até a virada, ao admin liberar ou, com leitura válida, até a conta voltar a caber no teto +
    margem do momento (o degrau da noite sobe)."""
    agora = agora or datetime.now()
    p = ler(agora).get(conta)
    if (p and isinstance(leitura, dict) and leitura.get("valida")
            and leitura.get("janela") is not None and leitura.get("semana") is not None
            and not _acima(leitura, agora)):
        liberar(conta)
        N.evento("ia_pausa", conta=conta, etapa="fim", motivo="voltou a caber no teto")
        return None
    return p


def liberar(conta):
    with _TRAVA:
        dados = {c: {**p, "ate": p["ate"].isoformat()} for c, p in ler().items() if c != conta}
        N._gravar_json_atomico(_arq(), dados)


def verificar(agora=None, leituras=None):
    """Confere todas as contas; pausa e avisa as que chegaram a teto + margem. Devolve as novas pausas."""
    agora = agora or datetime.now()
    try:
        cfg = catalogo.ler()
        leituras = leituras if leituras is not None else cotas.leituras(agora)
    except Exception:
        return {}
    novas = {}
    with _TRAVA:
        atuais = ler(agora)
        for conta, leitura in leituras.items():
            if conta in atuais or conta not in cfg["contas"] or not isinstance(leitura, dict):
                continue
            if not leitura.get("valida") or leitura.get("janela") is None or leitura.get("semana") is None:
                continue
            estouros = _acima(leitura, agora)
            if estouros:
                ate = max(e[3] for e in estouros)
                novas[conta] = {"ate": ate.isoformat(), "motivo": ", ".join(
                    f"{p} {u:.0%} ≥ {l:.0%}" for p, u, l, _ in estouros), "em": agora.isoformat(timespec="seconds")}
        if novas:
            dados = {c: {**p, "ate": p["ate"].isoformat()} for c, p in atuais.items()}
            dados.update(novas)
            N._gravar_json_atomico(_arq(), dados)
    for conta, p in novas.items():
        N.evento("ia_pausa", conta=conta, motivo=p["motivo"], ate=p["ate"])
        try:
            ate = datetime.fromisoformat(p["ate"])
            N.enviar(f"⏸️ <b>Conta de IA pausada: {N.esc(conta)}</b>\n"
                     f"O uso medido atingiu o patamar de pausa: teto + {cotas.MARGEM_EXTRA * 100:.0f} pontos percentuais.\n"
                     f"{N.esc(p['motivo'].replace('janela', 'janela de 5 h'))}\n"
                     f"A conta pode voltar quando o teto com margem comportar o uso medido, "
                     f"até a virada ({ate:%d/%m %H:%M}) ou até você liberar.",
                     chat=N.CHAT_ID, html=True,
                     botoes={"inline_keyboard": [[N.b("▶️ Liberar conta", f"gia:lib:{conta}"),
                                                  N.b("🎠 IAs", "gia:ver")]]})
        except Exception:
            pass
    return novas
