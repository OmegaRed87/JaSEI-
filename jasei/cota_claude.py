"""jasei/cota_claude.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
import hashlib
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.admissao as ADM
import jasei.antigravity as AG
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401
import jasei.redacao as RD  # noqa: E402,F401
import jasei.sei_chrome as SC  # noqa: E402,F401


ARQ_COTA = N.BASE / "estado" / "_cota_claude.json"
_ARQ_COTA_INICIAL = ARQ_COTA
COTA_TRAVA = threading.Lock()


def _arq_cota():
    return ARQ_COTA if ARQ_COTA != _ARQ_COTA_INICIAL else (N.BASE / "estado" / "_cota_claude.json")
NOMES_DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
DIAS_CURTOS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
MESES_EN = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
DIAS_EN = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def dias_da_rotina():
    dias = sorted(N.ROTINA_DIAS, key=lambda d: (d + 1) % 7)      # domingo primeiro
    if [((d + 1) % 7) for d in dias] == list(range((dias[0] + 1) % 7, (dias[0] + 1) % 7 + len(dias))) and len(dias) > 2:
        return f"noites de {NOMES_DIAS[dias[0]]} a {NOMES_DIAS[dias[-1]]}"
    return "noites de " + ", ".join(NOMES_DIAS[d] for d in dias)


def proxima(hora_txt, agora=None):
    """Próxima ocorrência do horário (hoje, se ainda não passou; senão amanhã)."""
    agora = agora or datetime.now()
    alvo = datetime.combine(agora.date(), N._hm(hora_txt))
    return alvo if alvo > agora else alvo + timedelta(days=1)


def ler_cota():
    try:
        return json.loads(_arq_cota().read_text(encoding="utf-8"))
    except Exception:
        return {}


_TROCA_COTA = "_troca_conta"


FALHA_GRAVACAO_COTA = "⚠️ Falha ao gravar as regras de uso do Claude. Tente novamente."


def gravar_cota(d):
    # 2026-11-22.6: até o término da troca, preserve o vínculo mesmo se /cota zerar for usado.
    if _TROCA_COTA not in d:
        troca = ler_cota().get(_TROCA_COTA)
        if troca:
            d = {**d, _TROCA_COTA: troca}
    try:
        N._gravar_json_atomico(_arq_cota(), d)        # nunca deixa o arquivo pela metade (ler_cota devolveria {} e apagaria o histórico)
    except OSError:                              # 2026-11-22.5: sinaliza sem relançar
        N.evento("erro", onde="gravar_cota", erro="falha_gravacao_cota")
        return False
    return True


def janela_atual(agora=None, c=None):
    """(início, fim, fonte) da janela de JANELA_CLAUDE_H do plano em curso, se o robô souber de uma."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    try:
        fim = datetime.fromisoformat(c["fim"])
        if fim <= agora:
            return None
        inicio = datetime.fromisoformat(c["inicio"]) if c.get("inicio") else fim - timedelta(hours=N.JANELA_CLAUDE_H)
    except Exception:
        return None
    return inicio, fim, c.get("fonte", "")


# --- consumo: cada chamada anota o que o Claude Code informou (total_cost_usd). O valor em si não importa
# (o plano não cobra por chamada); serve para medir a proporção: quanto cabe numa janela e numa semana.
def registrar_consumo(custo, tipo, *, detalhado=False):
    if custo is None:
        return
    agora = datetime.now()
    valor = round(float(custo), 4)
    with COTA_TRAVA:
        c = ler_cota()
        _acrescentar_consumo(c, agora, valor, tipo)
        gravar_cota(c)
    N.evento("cota", etapa="consumo", conta=CC.ativo(), chamada=tipo, consumo=valor, detalhado=detalhado)  # 2026-12-06.8 (dono)


def _acrescentar_consumo(c, agora, valor, tipo):
    corte = (agora - timedelta(days=8)).isoformat(timespec="seconds")
    uso = [u for u in c.get("uso", []) if u[0] >= corte]
    uso.append([agora.isoformat(timespec="seconds"), valor, tipo])
    c["uso"] = uso[-3000:]


def uso_desde(t0, c=None):
    c = c if c is not None else ler_cota()
    ini = t0.isoformat(timespec="seconds")
    return sum(u[1] for u in c.get("uso", []) if u[0] >= ini)


def custo_previsto(tipo, c=None):
    """Consumo típico (mediana das 10 últimas) de uma chamada desse tipo; 0 se ainda não houver medida."""
    c = c if c is not None else ler_cota()
    v = sorted([u[1] for u in c.get("uso", []) if u[2] == tipo][-10:])
    return v[len(v) // 2] if v else 0.0


def capacidade_janela(c=None):
    """Quanto cabe numa janela de 5 h: pelo que o robô tinha gastado quando o limite bateu e pelas suas leituras
    (/cota 18:50 70%: consumo do robô na janela ÷ % lido). Uso seu fora do robô faz a medida sair menor, nunca
    maior, por isso vale a maior (descartando outlier extremo > 1,5x mediana se houver >= 3 medidas)."""
    c = c if c is not None else ler_cota()
    obs = [x for x in c.get("obs_janela", []) if x > 0][-6:]
    for l in (c.get("leituras_janela") or [])[-6:]:
        try:
            pct, uso = float(l.get("pct", 0)), float(l.get("uso_robo", 0))
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
        if 0.15 <= pct <= 1 and math.isfinite(uso) and uso > 0:
            obs.append(uso / pct)
    if not obs:
        return None
    if len(obs) >= 3:                             # 2026-11-27.6: evita que um valor espúrio fique preso como máximo
        mediana = sorted(obs)[len(obs) // 2]
        filtradas = [x for x in obs if x <= 1.5 * mediana]
        if filtradas:
            obs = filtradas
    return max(obs)


def _ultima_leitura_janela(inicio, fim, agora, c):
    ultima = None
    for leitura in c.get("leituras_janela") or []:
        try:
            em = datetime.fromisoformat(leitura["em"])
            pct = float(leitura["pct"])
            if not inicio <= em <= agora or not 0 <= pct <= 1:
                continue
            if leitura.get("fim") and datetime.fromisoformat(leitura["fim"]) != fim:
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if ultima is None or em >= ultima[0]:
            ultima = em, pct
    return ultima


def fracao_janela(j, c=None, agora=None):
    """Quanto da janela j já foi usado (0 a 1), ou None se ainda não houver medida."""
    c = c if c is not None else ler_cota()
    cap = capacidade_janela(c)
    leitura = _ultima_leitura_janela(j[0], j[1], agora or datetime.now(), c)
    if leitura:
        em, pct = leitura
        depois = uso_desde(em, c)
        if depois and not cap:
            return None
        return min(1.0, pct + (depois / cap if cap else 0.0))
    return min(1.0, uso_desde(j[0], c) / cap) if cap else None


def controle_semanal(c=None):
    """O controle da semana (teto do dia, reta final, estimativa) vale? Com LIMITE_SEMANAL False, só depois que o
    administrador retomou o robô pausado pelo limite semanal que apareceu na página de uso."""
    c = c if c is not None else ler_cota()
    return limite_semanal() or c.get("semanal") == "ativo"


def pausa_semanal(c=None):
    """Motivo da pausa, se o limite semanal apareceu e o administrador ainda não retomou; senão ""."""
    c = c if c is not None else ler_cota()
    if c.get("semanal") != "pausa":
        return ""
    return "o Claude voltou a ter limite semanal; as análises estão pausadas até o administrador retomar"


def proximo_reset_semanal(agora=None, c=None):
    """Próximo reinício do limite semanal (RESET_SEMANAL, /cota semana ou aprendido no limite).
    None quando o plano não tem limite semanal (controle_semanal)."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    if not controle_semanal(c):
        return None
    txt = str(c.get("reset_semanal") or N.RESET_SEMANAL or "").strip().lower().replace("á", "a").replace("ç", "c")
    m = re.fullmatch(r"(seg|ter|qua|qui|sex|sab|dom)\w*\s+(\d{1,2})[:h](\d{2})", txt)
    if not m:
        return None
    dia, h, mi = DIAS_CURTOS.index(m.group(1)), int(m.group(2)), int(m.group(3))
    if h > 23 or mi > 59:
        return None
    alvo = datetime.combine(agora.date() + timedelta(days=(dia - agora.weekday()) % 7), datetime.min.time()).replace(
        hour=h, minute=mi)
    return alvo if alvo > agora else alvo + timedelta(days=7)


def inicio_reta_final(reinicio):
    """Início da reta final: RETA_FINAL_H horas antes do reinício semanal.

    Medida como distância da virada, ela a acompanha sozinha quando o plano muda de dia — o
    que um dia fixo não faria: bastaria a virada mudar para o dia configurado cair depois
    dela, e a reta final abriria a semana nova sem teto diário. O limite de 168 h impede que
    uma configuração exagerada cubra mais que um ciclo.
    """
    return reinicio - timedelta(hours=min(max(N.RETA_FINAL_H, 0), 168))


def na_reta_final(agora=None, c=None):
    agora = agora or datetime.now()
    r = proximo_reset_semanal(agora, c)
    return bool(r and agora >= inicio_reta_final(r))


def _limite_lido(agora, c):
    """(tipo, reinício) do limite real pela última leitura vigente de cada período."""
    janela = janela_atual(agora, c)
    if janela:
        inicio, fim, _ = janela
        ultima = _ultima_leitura_janela(inicio, fim, agora, c)
        if ultima and ultima[1] == 1:
            return "janela", fim
    fim = proximo_reset_semanal(agora, c)
    if fim:
        inicio = _inicio_real(fim - timedelta(days=7), fim, c)
        desde, ate = inicio.isoformat(), agora.isoformat()
        ultima = next((l for l in reversed(c.get("leituras_semana") or [])
                       if desde <= l.get("em", "") <= ate), None)
        if ultima and ultima.get("pct") == 1:
            return "semana", fim
    return "", None


def _mesma_identidade(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    email_a = (a.get("email") or "").strip().lower()
    email_b = (b.get("email") or "").strip().lower()
    if not email_a or email_a != email_b:
        return False
    org_a = (a.get("org") or "").strip().lower()
    org_b = (b.get("org") or "").strip().lower()
    return not (org_a and org_b and org_a != org_b)


def _arq_cota_perfil_fallback(pid):
    nome = re.sub(r"[^\w.-]+", "_", str(pid or "claude"))
    return _pasta_cotas() / f"_perfil_{nome}.json"


def _arquivos_cota_identidade(ident):
    base = arq_cota_de({**ident, "plano": ""})
    return list(base.parent.glob(base.stem + "*.json"))


def _arq_cota_da_identidade(ident):
    arqs = _arquivos_cota_identidade(ident)
    return max(arqs, key=lambda f: f.stat().st_mtime) if arqs else arq_cota_de(ident)


def _arq_cota_do_perfil(pid):
    ident = CC.identidade(pid) or {}
    if not ident.get("email"):
        return _arq_cota_perfil_fallback(pid)
    salva = _identidade_cota_global(ler_cota())
    return _arq_cota_da_identidade(_completar_identidade(ident, salva))


def _ler_cotas(arqs, agora):
    dados = []
    for arq in dict.fromkeys(arqs):
        try:
            cota = json.loads(arq.read_text(encoding="utf-8"))
            if isinstance(cota, dict):
                dados.append((arq.stat().st_mtime, cota))
        except (OSError, ValueError):
            continue
    base = dict(max(dados, key=lambda d: d[0])[1]) if dados else {}
    # 2026-12-09 (dono): a cópia mais recente pode desconhecer um bloqueio ainda válido.
    campos = ("bloqueado_ate", "bloqueio", "bloqueio_sem_horario")
    mais_tarde = agora
    for _, cota in dados:
        ate = CC._hora(cota.get("bloqueado_ate"))
        if ate and not ate.tzinfo and ate > mais_tarde:
            mais_tarde = ate
            for campo in campos:
                base.pop(campo, None)
                if campo in cota:
                    base[campo] = cota[campo]
    return base


def _identidade_cota_global(cota):
    # O legado grava a cota nova antes de concluir a troca do registro de login.
    troca = cota.get(_TROCA_COTA) if isinstance(cota, dict) else None
    nova = troca.get("nova") if isinstance(troca, dict) else None
    conta = nova or ler_conta()
    return conta if isinstance(conta, dict) else {}


def _completar_identidade(local, salva):
    return {**local, **{k: v for k, v in salva.items() if v}} if _mesma_identidade(local, salva) else local


def reconciliar_cota_ativa(*, para_piloto):
    """2026-12-09 (dono): transfere a cota ativa ao alternar a chave; com COTA_TRAVA."""
    pid = CC.ativo()
    global_ = ler_cota()
    salva = _identidade_cota_global(global_)
    local = CC.identidade(pid) or {}
    if salva.get("email") and local.get("email") and not _mesma_identidade(salva, local):
        # Um login já mudou. A cópia global ainda pertence à conta identificada no registro.
        if para_piloto:
            _arquivar_cota_piloto(salva)
        else:
            arqs = _arquivos_cota_identidade(local) + [_arq_cota_perfil_fallback(pid)]
            nova = _ler_cotas(arqs, datetime.now())
            N._gravar_json_atomico(_arq_cota(), nova)
            N._gravar_json_atomico(_arq_conta(), local)
        return
    ident = _completar_identidade(local, salva) if local.get("email") else salva
    fb = _arq_cota_perfil_fallback(pid)
    if para_piloto:
        if global_:
            if ident.get("email"):
                _arquivar_cota_piloto(ident, extras=(fb,))
                if not salva.get("email"):
                    N._gravar_json_atomico(_arq_conta(), ident)
            else:
                N._gravar_json_atomico(fb, _ler_cotas([fb, _arq_cota()], datetime.now()))
        return
    arqs = _arquivos_cota_identidade(ident) if ident.get("email") else []
    if any(arq.exists() for arq in (*arqs, fb)):
        N._gravar_json_atomico(_arq_cota(), _ler_cotas([*arqs, fb, _arq_cota()], datetime.now()))
        if ident.get("email") and not salva.get("email"):
            N._gravar_json_atomico(_arq_conta(), ident)


def _arquivar_cota_piloto(ident, *, extras=()):
    arq = _arq_cota_da_identidade(ident)
    cota = _ler_cotas([*_arquivos_cota_identidade(ident), *extras, _arq_cota()], datetime.now())
    cota.pop(_TROCA_COTA, None)
    N._gravar_json_atomico(arq, cota)


def cota_por_identidade(pid, agora=None, cfg=None, *, membros=None):
    """2026-12-09 (dono): lê cota e bloqueios do perfil por identidade/grupo, sem depender de CC.ativo()."""
    from jasei.ia import catalogo, cotas

    agora = agora or datetime.now()
    cfg = catalogo.ler() if cfg is None else cfg
    if membros is None:
        membros = list(cotas.membros_grupo(cfg, pid))
        if pid not in membros:
            membros.append(pid)
    arqs, idents = [], []
    arq_legado = _arq_cota()
    conta_global = _identidade_cota_global(ler_cota()) if arq_legado.exists() else {}
    for membro in membros:
        ident = CC.identidade(membro) or {}
        if ident.get("email"):
            idents.append(ident)
            arqs.extend(_arquivos_cota_identidade(_completar_identidade(ident, conta_global)))
        arqs.append(_arq_cota_perfil_fallback(membro))
    if arq_legado.exists():
        if conta_global.get("email"):
            if any(_mesma_identidade(conta_global, ident) for ident in idents):
                arqs.append(arq_legado)
        elif CC.ativo() in membros:
            arqs.append(arq_legado)
    return _ler_cotas(arqs, agora)


def _uso_do_perfil(pid, agora=None, cfg=None, *, membros=None):
    from jasei.ia import catalogo, cotas

    cfg = catalogo.ler() if cfg is None else cfg
    if membros is None:
        membros = list(cotas.membros_grupo(cfg, pid))
        if pid not in membros:
            membros.append(pid)
    reg = CC.ler()
    usos = reg.get("uso") or {}
    melhor = None
    melhor_lido = datetime.min
    for membro in membros:
        u = usos.get(membro)
        if not isinstance(u, dict) or not u:
            continue
        ident = CC.identidade(membro) or {}
        if ident.get("email") and u.get("email") and not _mesma_identidade(u, ident):
            continue
        lido = CC._hora(u.get("lido_em")) or datetime.min
        if melhor is None or lido >= melhor_lido:
            melhor = u
            melhor_lido = lido
    return melhor or {}


def cota_permite(agora=None, previsto=0.0, ignorar_janela=False, regra_manha=True, so_limite_real=False, *, perfil=None):
    """(True, "") se o robô pode chamar o Claude agora.
    1) Limite esgotado com horário de reinício conhecido: não chama até lá.
    2) Entre ROTINA_HORA e COTA_LIVRE_AS (regra da manhã): janela que reinicia até COTA_LIVRE_AS pode ser
       usada inteira; janela que passa desse horário só até (1 - COTA_LIVRE_FRACAO) do tamanho medido.
       Sem medida do tamanho ainda, não usa janela que passe de COTA_LIVRE_AS (regra antiga, segura).
    O robô conhece a janela pela primeira chamada que ele mesmo fez ou pelo horário de reinício que o
    Claude informa ao atingir o limite; uso pelo claude.ai ou pelo terminal ele não vê (use /cota HH:MM).
    Com ignorar_janela=True, pula o teto da janela e ainda verifica leituras vigentes de 100% do plano.
    Com so_limite_real=True (/profunda, decisão 2 de 27/11): ignora tetos de janela/semana e pausa semanal, mas
    verifica limite real e, quando regra_manha=True, respeita a reserva da manhã (COTA_LIVRE_FRACAO).
    Antes de tudo: pausado pelo limite semanal que apareceu (pausa_semanal), não chama, nem com PROTEGER_COTA False."""
    from jasei.ia import catalogo, cotas, piloto

    # 2026-12-09 (dono): uma chamada avulsa também conserva a política legada com a chave desligada.
    por_identidade = piloto.ligado()
    conta = perfil or CC.ativo()
    outra = perfil is not None and perfil != CC.ativo()
    if por_identidade:
        cfg = catalogo.ler_piloto()
        com_login = piloto.contas_com_login(cfg)
        leituras = piloto.leituras_com_login(com_login, agora)
        membros = dict.fromkeys([conta, *cotas.membros_com_leitura(cfg, conta, leituras, "claude", "")])
    if CC.arq().exists():
        if por_identidade:
            for membro in membros:
                motivo_r = CC.restricao(membro, agora)
                if motivo_r:                     # 2026-11-27.12: regra temporária da conta vale até para /profunda
                    return False, motivo_r
        else:
            motivo_r = CC.restricao(conta, agora)
            if motivo_r:                         # 2026-11-27.12: regra temporária da conta vale até para /profunda
                return False, motivo_r
    if CC.arq().exists() and CC.livre(conta, agora):   # 2026-11-28.6: conta liberada pelo dono = só o limite real
        so_limite_real = True
    if N.pedido_do_admin():                      # 2026-12-01.5 (dono): pedido do administrador pelo Telegram ignora
        so_limite_real, regra_manha = True, False  # teto, pausa semanal e manhã; limite real e regra da conta valem
    if por_identidade:
        c = cota_por_identidade(conta, agora=agora, cfg=cfg, membros=membros)
    else:
        c = CC._cota_salva(conta) if outra else ler_cota()
    if not so_limite_real:
        pausa = pausa_semanal(c)
        if pausa:
            return False, pausa
    agora = agora or datetime.now()
    if not N.PROTEGER_COTA and not ignorar_janela and not so_limite_real:
        return permite_janela(agora, c, previsto=previsto)
    tipo = c.get("bloqueio")
    try:
        bloq = datetime.fromisoformat(c["bloqueado_ate"]) if c.get("bloqueado_ate") else None
    except Exception:
        bloq = None
    if (ignorar_janela or so_limite_real) and (not bloq or bloq <= agora):
        tipo, bloq = _limite_lido(agora, c)
    if (not bloq or bloq <= agora) and so_limite_real:
        if por_identidade:
            d_pl = _uso_do_perfil(conta, agora, cfg, membros=membros)
        else:
            d_pl = ((CC.ler().get("uso") or {}).get(conta) if outra else PLANO.get("dados")) or {}
        for chave_p in ("semana", "sessao"):
            pct_p, quando_p = d_pl.get(f"{chave_p}_pct"), d_pl.get(f"{chave_p}_reinicia")
            try:
                ren_p = datetime.fromisoformat(quando_p) if quando_p else None
            except Exception:
                ren_p = None
            if pct_p is not None and pct_p >= 0.99 and (not ren_p or ren_p > agora):
                qual = "semanal" if chave_p == "semana" else "de 5 h"
                return False, f"o limite {qual} do Claude acabou" + (f" e volta às {ren_p:%H:%M}" if ren_p else "")
            # 2026-11-30: a chamada prevista não cabe no que resta da janela de 5 h (8 profundas de 27–29/11
            # começaram e bateram no limite no meio, perdendo o gasto)
            cap = capacidade_janela(c) if chave_p == "sessao" and previsto and pct_p is not None else 0
            if cap and pct_p + previsto / cap >= 1.0 and (not ren_p or ren_p > agora):
                return False, (f"a próxima chamada não cabe no limite de 5 h do Claude ({pct_p:.0%} usado)"
                               + (f"; volta às {ren_p:%H:%M}" if ren_p else ""))
    if bloq and bloq > agora:
        quando = f"em {bloq:%d/%m} às {bloq:%H:%M}" if bloq.date() != agora.date() else f"às {bloq:%H:%M}"
        qual = "semanal" if tipo == "semana" else "de 5 h"
        return False, f"o limite {qual} do Claude acabou e volta {quando}"
    if not N.PROTEGER_COTA:
        return True, ""
    if not ignorar_janela and not so_limite_real:
        pode, motivo = permite_janela(agora, c, previsto=previsto)
        if not pode:
            return pode, motivo
    if not regra_manha or not N.no_intervalo(N.ROTINA_HORA, N.COTA_LIVRE_AS, agora) or AN.rotina_estendida(agora):
        return True, ""                          # regra_manha=False: análise profunda pedida à mão
    if na_reta_final(agora, c):
        return True, ""                          # véspera do reinício semanal: usa tudo, sem reservar a manhã
    alvo = proxima(N.COTA_LIVRE_AS, agora) + timedelta(minutes=N.COTA_LIVRE_TOLERANCIA_MIN)   # 2026-11-27.7 (Neon):
    cap = capacidade_janela(c)                   # a leitura na virada empurra a janela 1–2 min por ciclo; 08:01 não é "depois das 8"
    teto = (1 - N.COTA_LIVRE_FRACAO) * cap if cap else None
    livre = f"{N.COTA_LIVRE_FRACAO * 100:.0f} %"
    j = None if ignorar_janela else janela_atual(agora, c)
    if j:
        if j[1] <= alvo:
            return True, ""
        usado = fracao_janela(j, c, agora=agora)
        if usado is None:
            return False, (f"o limite de 5 h atual só reinicia às {j[1]:%H:%M}, depois das {N.COTA_LIVRE_AS}, e ainda "
                           "não sei quanto dele já foi usado")
        if usado + (previsto / cap if cap else 0.0) <= 1 - N.COTA_LIVRE_FRACAO:
            return True, ""
        return False, (f"o limite de 5 h atual vai até {j[1]:%H:%M} e já está em cerca de {usado * 100:.0f} %; às "
                       f"{N.COTA_LIVRE_AS} precisa sobrar {livre}")
    fim_nova = agora + timedelta(hours=N.JANELA_CLAUDE_H)
    if fim_nova <= alvo:
        return True, ""
    if teto is not None and previsto <= teto:
        return True, ""
    return False, (f"um limite de 5 h novo começaria agora e só reiniciaria às {fim_nova:%H:%M}, depois das "
                   f"{N.COTA_LIVRE_AS}" + ("" if teto is not None else ", e ainda não medi o tamanho do limite de 5 h"))


def reset_da_mensagem(saida):
    """Horário de reinício que o Claude Code informa ao atingir o limite: "resets 6:20am",
    "resets Oct 9, 3pm", "resets Thu 3pm" ou o formato antigo "…limit reached|1696000000"."""
    t = saida or ""
    agora = datetime.now()
    m = re.search(r"limit reached\|(\d{10})", t)
    if m:
        return datetime.fromtimestamp(int(m.group(1)))
    m = re.search(r"resets?\s+(?:on\s+|at\s+)?(?:(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
                  r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+)?"
                  r"(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b", t, re.I) or \
        re.search(r"resets?\s+(?:at\s+)?()()()(\d{1,2}):(\d{2})()", t, re.I)
    if not m:
        return None
    dsem, mes, dia, h, mi, ap = m.groups()
    h, mi, ap = int(h), int(mi or 0), (ap or "").lower()
    if ap == "p" and h < 12:
        h += 12
    elif ap == "a" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    if mes and dia:
        try:
            alvo = datetime(agora.year, MESES_EN.index(mes.lower()[:3]) + 1, int(dia), h, mi)
        except ValueError:
            return None
        return alvo if alvo > agora - timedelta(days=1) else alvo.replace(year=agora.year + 1)
    if dsem:
        d = DIAS_EN.index(dsem.lower()[:3])
        alvo = datetime.combine(agora.date() + timedelta(days=(d - agora.weekday()) % 7), datetime.min.time()).replace(
            hour=h, minute=mi)
        return alvo if alvo > agora else alvo + timedelta(days=7)
    alvo = datetime.combine(agora.date(), datetime.min.time()).replace(hour=h, minute=mi)
    return alvo if alvo > agora else alvo + timedelta(days=1)


TIPOS_LER_DEPOIS = ("analise", "minuciosa", "caixa", "revisao")


# 2026-10-30.1: toda chamada ao Claude avisa o administrador. Chamadas próximas (até AVISO_CLAUDE_JUNTAR_MIN) entram
# na mesma mensagem, editada, para a rotina e o Diário não virarem dezenas de mensagens.
AVISAR_CLAUDE = True
AVISO_CLAUDE_JUNTAR_MIN = 20
AVISO_CLAUDE_MAX_LINHAS = 25
AVISO_CLAUDE_MAX_ITENS = 10       # 2026-11-27.6: quebra por itens, contexto, data ou tamanho HTML seguro
AVISO_CLAUDE_MAX_CHARS = 3400
AVISO_CLAUDE = {"msg": None, "contexto": "", "data": None, "inicio_iso": "", "itens": [], "ts": 0.0,
                "custo_por_conta": {}, "tk": 0}
AVISO_CLAUDE_TRAVA = threading.Lock()
ROTULO_CHAMADA = {"minuciosa": "análise aprofundada", "analise": "análise", "caixa": "análise da caixa",
                  "revisao": "revisão", "redacao": "redação", "documento": "documento",
                  "melhoria": "avaliação dos agentes", "dom": "Diário Oficial", "pergunta": "pergunta",
                  "janela": "abertura do limite de 5 h", "triagem": "triagem", "conferencia": "conferência",
                  "outro": "outra chamada"}   # 1 emoji por linha: o do título
_TITULO_SEM_PROCESSO = {
    "dom": "📰 <b>Diário Oficial</b>",
    "pergunta": "💬 <b>Pergunta ao Já SEI!</b>",
    "melhoria": "🧭 <b>Avaliação dos agentes</b>",
    "janela": "🔑 <b>Abertura do limite de 5 h</b>",
    "caixa": "📥 <b>Análise da caixa</b>",
    "analise": "🧠 <b>Análise em lote</b>",
    "minuciosa": "🔬 <b>Análise aprofundada</b>",
    "revisao": "🔎 <b>Revisão processual</b>",
    "redacao": "✍️ <b>Redação</b>",
    "documento": "📄 <b>Documento</b>",
    "outro": "🧠 <b>Chamada à IA</b>",
}


def _cota_da_conta(pid=None):
    from jasei.ia import piloto

    if pid and piloto.ligado():
        return cota_por_identidade(pid)
    if not pid or pid == CC.ativo():
        return ler_cota()
    return CC._cota_salva(pid)


def pct_semana_conta(custo, pid=None, agora=None):
    """Consumo do robô em % do limite semanal da conta pid (2026-11-27.6)."""
    try:
        tam = tamanho_semana(_cota_da_conta(pid), agora)[0]
    except Exception:
        tam = None
    if not tam:
        return f"consumo {custo:.2f}".replace(".", ",")
    p = custo / tam * 100
    return (f"{p:.2f}" if p < 1 else f"{p:.1f}").replace(".", ",") + " % da semana"


def pct_janela_conta(custo, pid=None):
    """Consumo do robô em % da janela de 5 h da conta pid (2026-11-27.6)."""
    try:
        cap = capacidade_janela(_cota_da_conta(pid))
    except Exception:
        cap = None
    if not cap:
        return ""
    p = custo / cap * 100
    return (f"{p:.2f}" if p < 1 else f"{p:.1f}").replace(".", ",") + f" % do limite de {N.JANELA_CLAUDE_H} h"


def pct_semana(custo):
    """Consumo do robô em % do limite semanal do plano (2026-11-05.11: é o número que o Gustavo entende)."""
    return pct_semana_conta(custo)


def _fmt_tokens(n):
    """2026-11-27.6 (decisão 4): 'X mil tokens' abaixo de 1 milhão; '10,98 mi tokens' a partir de 1 milhão."""
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}".replace(".", ",") + " mi tokens"
    return f"{n / 1000:.0f} mil tokens"


def _contexto_chamada(tipo, quem):
    if tipo == "dom":
        return "DIÁRIO OFICIAL"
    if tipo == "melhoria":
        return "AVALIAÇÃO DOS AGENTES"
    if (getattr(RT, "MINUC", None) or {}).get("ativa") and tipo == "minuciosa":
        return "APROFUNDAR TODAS"
    if (getattr(RT, "ROTINA", None) or {}).get("em_curso") and quem == N.CHAT_ID:
        return "ROTINA NOTURNA"
    fundo = getattr(RT, "FUNDO", None) or {}
    tarefa_nome = (getattr(N.tarefa, "nome", "") or "").lower()
    if quem == N.CHAT_ID and (tipo == "janela"
                              or (fundo.get("atual") and fundo.get("origem") in ("fundo", "virada"))
                              or "triagem" in tarefa_nome or "sem análise" in tarefa_nome):
        return "AUTOMÁTICA"
    return f"PEDIDO DE {(US.nome_de(quem) or 'USUÁRIO').upper()}"


def _pct_gasto(frac):
    p = frac * 100
    return (f"{p:.2f}" if p < 1 else f"{p:.1f}").replace(".", ",") + " %"


def _chave_preco(modelo):
    """'Gemini 4 Neon (High)' → 'gemini-4-neon'; 'gpt-6.2-sol' fica igual (nome usado pelo tokscale)."""
    return "-".join(re.sub(r"\(.*?\)", "", str(modelo or "")).lower().split())


def _usd_por_token(modelo):
    """Preço médio por token do modelo na semana, pelo tokscale (estado/ia_custos.json); None sem dados."""
    try:
        semana = json.loads((N.BASE / "estado" / "ia_custos.json").read_text(encoding="utf-8")).get("week") or {}
    except (OSError, ValueError):
        return None
    chave, usd, tk = _chave_preco(modelo), 0.0, 0
    for conta in semana.values():
        m = (conta.get("modelos") or {}).get(chave) or {}
        usd += float(m.get("custo_usd") or 0)
        tk += sum(int(m.get(k) or 0) for k in ("entrada", "saida", "cache"))
    return usd / tk if usd and tk else None


def _gasto_da_chamada(conta, modelo, custo, janela, total):
    """2026-12-10 (dono): gasto da chamada em fração da janela de 5 h e da semana, e valor estimado em US$.
    No Claude, custo é o total_cost_usd da chamada; nas contas externas, a fração semanal medida."""
    if conta in AG.CONTAS:
        preco = _usd_por_token(modelo)
        return {"jan": janela, "sem": custo, "usd": preco * total if preco and total else None}
    jan = sem = None
    if custo:
        try:
            cota = _cota_da_conta(conta)
            cap, tam = capacidade_janela(cota), tamanho_semana(cota)[0]
            jan, sem = (custo / cap if cap else None), (custo / tam if tam else None)
        except Exception:
            pass
    return {"jan": jan, "sem": sem, "usd": custo or None}


def _item_uso_claude(inicio_ts, tipo, custo, limite, instr, total, modelo, conta, agora, *, numero="", janela=None):
    """2026-11-27.9 (dono): um item por (tipo, processo, conta); chamadas seguidas do mesmo item somam numa linha só
    (o Diário Oficial lê em várias chamadas e virava várias linhas)."""
    m = re.search(r"Argumento:\s*(\S+(?: \S+)?)", instr) if tipo not in ("dom", "pergunta", "janela", "melhoria") else None
    nums = N.numeros_do_texto(numero or (m[1] if m else ""))
    if nums:
        numero = nums[0]
        try:
            cab_item = N.modulo_resumo().identificacao_processo(numero)
        except Exception:
            cab_item = f"<b>{N.h_(numero)}</b>"
    else:
        numero = (m[1] if m else "") or ""
        cab_item = _TITULO_SEM_PROCESSO.get(tipo, f"🧠 <b>{N.h_(ROTULO_CHAMADA.get(tipo, tipo).capitalize())}</b>")
        if m and m[1]:
            cab_item += f" · <i>{N.h_(m[1])}</i>"
    return {"chave": (tipo, numero, conta), "cab": cab_item, "tipo": tipo, "conta": conta, "n": 1,
            "segundos": max(0.0, time.time() - inicio_ts), "tk": total, "custo": custo or 0.0,
            "modelos": [CC.rotulo_ia(conta, modelo)], "limite": bool(limite), "ini": agora, "fim": agora,
            **_gasto_da_chamada(conta, modelo, custo, janela, total)}


def _somar_valor(x, y):
    return None if x is None and y is None else (x or 0.0) + (y or 0.0)


def _somar_item(a, b):
    a.update(jan=_somar_valor(a.get("jan"), b.get("jan")), sem=_somar_valor(a.get("sem"), b.get("sem")),
             usd=_somar_valor(a.get("usd"), b.get("usd")),
             n=a["n"] + b["n"], segundos=a["segundos"] + b["segundos"], tk=a["tk"] + b["tk"],
             custo=a["custo"] + b["custo"], limite=a["limite"] or b["limite"], fim=b["fim"],
             modelos=a["modelos"] + [x for x in b["modelos"] if x not in a["modelos"]])
    return a


def _rotulo_negrito(rotulo):
    """'Codex 1 · GPT-6.2-Sol' → nome da conta em negrito, modelo em texto normal."""
    conta, _, modelo = rotulo.partition(" · ")
    return f"<b>{N.esc(conta)}</b>" + (f" · {N.esc(modelo)}" if modelo else "")


def _bloco_ias(itens):
    """2026-12-10 (dono, modelo do cartão; visual revisto com o Gemini 4 Neon): duas linhas por IA usada,
    o gasto (5 h e semana) e depois chamadas, tokens, valor estimado e duração."""
    por_ia = {}
    for it in itens:
        for rotulo in it["modelos"] or [CC.nome_conta_ia(it["conta"])]:
            g = por_ia.setdefault((it["conta"], rotulo), {"n": 0, "seg": 0.0, "tk": 0, "jan": None, "sem": None,
                                                          "usd": None, "limite": False})
            g["n"] += it["n"]
            g["seg"] += it["segundos"]
            g["tk"] += it["tk"]
            g["limite"] = g["limite"] or it["limite"]
            for k in ("jan", "sem", "usd"):
                g[k] = _somar_valor(g[k], it.get(k))
            break                      # um item é de uma IA; o 1º rótulo basta
    linhas = []
    for (_, rotulo), g in por_ia.items():
        def pct(v):
            return f"<b>{_pct_gasto(v)}</b>" if v is not None else "<i>sem dado</i>"
        linhas.append(f"🧠 {_rotulo_negrito(rotulo)} · 5 h {pct(g['jan'])} · semana {pct(g['sem'])}")
        gasto = (f"{_fmt_tokens(g['tk'])}" + (" ≈ US$ " + f"{g['usd']:.2f}".replace(".", ",") if g["usd"] is not None else "")
                 if g["tk"] else ("≈ US$ " + f"{g['usd']:.2f}".replace(".", ",") if g["usd"] is not None
                                  else "<i>tokens e valor não informados</i>"))
        linhas.append(f"🔢 {N.plural(g['n'], 'chamada')} · {gasto} · {N.duracao(g['seg'])}")
        if g["limite"]:
            linhas.append("🛑 <b>Atingiu o limite do plano</b>")
    return linhas


def _trocas_de_conta(inicio_iso):
    d_cc = CC.ler()
    linhas = []
    for tr in [tr for tr in (d_cc.get("trocas") or [])
               if tr.get("em", "") >= inicio_iso and tr.get("por") != "administrador"]:
        motivo = f" ({N.esc(tr['motivo'])})" if tr.get("motivo") else ""
        linhas.append(f"🔄 {tr['em'][11:16]} {CC.nome(tr['de'])} → {CC.nome(tr['para'])}{motivo}")
    return linhas


def _montar_aviso_claude(contexto, dia, inicio_iso, itens, custo_por_conta, tk, agora):
    titulo = f"📊 <b>USO DAS IAs · {N.esc(contexto)} · {dia:%d/%m/%Y}</b>"
    topo = "\n".join([titulo, *_bloco_ias(itens), *_trocas_de_conta(inicio_iso)])
    cabs = []
    for it in itens:                  # o mesmo processo aparece uma vez, mesmo com IAs diferentes
        if it["cab"] not in cabs:
            cabs.append(it["cab"])
    return f"{topo}\n\n" + N.ENTRE_ITENS.join(cabs)


def avisar_uso_claude(inicio_ts, tipo, custo, limite, *, perfil=None):
    if not AVISAR_CLAUDE:
        return
    instr = getattr(AN.USO_MODELO, "instrucao", "") or ""
    AN.USO_MODELO.instrucao = ""
    tk = getattr(AN.TOKENS, "ultimo", None) or {}             # sem consumir: o evento da chamada ainda lê
    modelo = getattr(AN.USO_MODELO, "nome", "") or ""
    conta = perfil or CC.ativo()
    avisar_uso_ia(inicio_ts, tipo, conta, modelo, tk, limite, custo=custo, instr=instr)


def avisar_uso_ia(inicio_ts, tipo, conta, modelo, tokens, limite, *, custo=None, instr="", numero="", janela=None):
    """Inclui a chamada no mesmo cartão. Nas contas externas, custo é a fração semanal medida."""
    if not AVISAR_CLAUDE:
        return
    total = sum(int(tokens.get(k) or 0) for k in ("tk_entrada", "tk_gravado", "tk_lido", "tk_saida"))
    agora = datetime.now()
    contexto = _contexto_chamada(tipo, N.chat_atual())
    item = _item_uso_claude(inicio_ts, tipo, custo, limite, instr, total, modelo, conta, agora, numero=numero,
                            janela=janela)
    hoje = agora.date()
    inicio_iso = datetime.fromtimestamp(inicio_ts).isoformat(timespec="seconds")
    with AVISO_CLAUDE_TRAVA:
        a = AVISO_CLAUDE
        nova = (not a["msg"] or time.time() - a["ts"] > AVISO_CLAUDE_JUNTAR_MIN * 60
                or a.get("contexto") != contexto or a.get("data") != hoje
                or len(a.get("itens") or []) >= AVISO_CLAUDE_MAX_ITENS)
        igual = None if nova else next((x for x in a["itens"] if x["chave"] == item["chave"]), None)
        if not nova:
            custos_cand = dict(a.get("custo_por_conta") or {})
            custos_cand[conta] = custos_cand.get(conta, 0.0) + (custo or 0.0)
            itens_cand = [(_somar_item(dict(x), item) if x is igual else x) for x in a["itens"]] + ([] if igual else [item])
            texto_cand = _montar_aviso_claude(contexto, hoje, a["inicio_iso"], itens_cand, custos_cand,
                                              a["tk"] + total, agora)
            if len(texto_cand) > AVISO_CLAUDE_MAX_CHARS:
                nova, igual = True, None
        if nova:
            a.update(msg=None, contexto=contexto, data=hoje, inicio_iso=inicio_iso,
                     itens=[], ts=0.0, custo_por_conta={}, tk=0)
        if igual is not None:
            _somar_item(igual, item)
        else:
            a["itens"].append(item)
        a["custo_por_conta"][conta] = a["custo_por_conta"].get(conta, 0.0) + (custo or 0.0)
        a["tk"] += total
        a["ts"] = time.time()
        texto = (texto_cand if not nova else
                 _montar_aviso_claude(contexto, hoje, a["inicio_iso"], a["itens"], a["custo_por_conta"], a["tk"], agora))
        if nova:
            a["msg"] = N.enviar(texto, html=True, chat=N.CHAT_ID)
        else:
            a["msg"] = N.editar(a["msg"], texto, chat=N.CHAT_ID) or a["msg"]


def registrar_uso_claude(inicio_ts, saida="", limite=False, custo=None, tipo="outro", *, detalhado=False, perfil=None):
    from jasei.ia import piloto
    if perfil is None and not piloto.ligado():
        return _registrar_uso_claude(inicio_ts, saida, limite, custo, tipo, detalhado)
    with CC.TROCA:
        return _registrar_uso_claude(inicio_ts, saida, limite, custo, tipo, detalhado, perfil)


def _registrar_uso_claude(inicio_ts, saida, limite, custo, tipo, detalhado, perfil=None):
    """Anota o consumo da chamada e a janela do plano: pela mensagem de limite (exata) ou pela 1ª chamada
    do robô (estimada). No limite: bloqueia novas chamadas até o reinício e mede o tamanho da janela/semana."""
    from jasei.ia import piloto

    por_identidade = piloto.ligado()
    if not por_identidade and perfil is None and CC.ultima_troca() > inicio_ts:                 # a chamada começou na conta anterior: não suja a cota da nova
        N.evento("cota", etapa="uso_de_conta_anterior_descartado", conta=CC.ativo(), chamada=tipo, consumo=custo, limite=limite)
        return
    conta_alvo = (perfil or CC.ativo()) if por_identidade else perfil
    ativa = (not por_identidade) and (perfil is None or perfil == CC.ativo())
    if ativa:
        registrar_consumo(custo, tipo, detalhado=detalhado)
    try:
        if por_identidade:
            avisar_uso_claude(inicio_ts, tipo, custo, limite, perfil=conta_alvo)
        elif perfil is None:
            avisar_uso_claude(inicio_ts, tipo, custo, limite)
        else:
            avisar_uso_claude(inicio_ts, tipo, custo, limite, perfil=perfil)
    except Exception as e:
        print(f"(aviso de uso do Claude: {e})")
    if ativa:
        USO_CLAUDE["ts"] = time.time()
    perto = ((PLANO.get("dados") or {}).get("sessao_pct") or 0) >= 0.8
    if ativa and N.PLANO_APOS_ANALISE and N.PLANO_AUTO_MIN and tipo in TIPOS_LER_DEPOIS and (perto or plano_idade_min() >= N.PLANO_DEPOIS_MIN):
        threading.Thread(target=ler_plano_auto, kwargs={"depois": tipo, "consumo": custo}, daemon=True).start()
    agora = datetime.now()
    valor = None
    with COTA_TRAVA:
        if ativa:
            c = ler_cota()
        else:
            try:
                arq = _arq_cota_do_perfil(conta_alvo) if por_identidade else _arq_cota_da_conta(perfil)
            except OSError as erro:
                N.evento("erro", onde="registrar_uso_claude", conta=conta_alvo, etapa="ler_cota", erro=type(erro).__name__)
                return
            if arq is None:
                N.evento("erro", onde="registrar_uso_claude", conta=conta_alvo, erro="conta_sem_cota")
                return
            try:
                c = json.loads(arq.read_text(encoding="utf-8"))
                if not isinstance(c, dict):
                    raise ValueError("Cota inválida")
                uso = c.get("uso", [])
                if not isinstance(uso, list) or any(
                        not isinstance(u, list) or len(u) != 3 or not isinstance(u[0], str) for u in uso):
                    raise ValueError("Histórico de cota inválido")
            except FileNotFoundError:
                c = {}
            except (OSError, ValueError) as erro:
                N.evento("erro", onde="registrar_uso_claude", conta=conta_alvo, etapa="ler_cota", erro=type(erro).__name__)
                return
            if custo is not None:
                valor = round(float(custo), 4)
                _acrescentar_consumo(c, agora, valor, tipo)
        if limite:
            reinicio = reset_da_mensagem(saida)
            semanal = bool(re.search(r"week", saida or "", re.I))
            if reinicio and (semanal or reinicio - agora > timedelta(hours=N.JANELA_CLAUDE_H, minutes=5)):
                c.update(bloqueado_ate=reinicio.isoformat(timespec="minutes"), bloqueio="semana", semanal_bateu=True,
                         bloqueio_sem_horario=False)
                c["obs_semana"] = (c.get("obs_semana", []) + [
                    round(uso_desde(_inicio_real(reinicio - timedelta(days=7), reinicio, c), c), 4)])[-6:]
                if not (c.get("reset_semanal") or N.RESET_SEMANAL):
                    c["reset_semanal"] = f"{DIAS_CURTOS[reinicio.weekday()]} {reinicio:%H:%M}"
                    c["reset_fonte"] = "aprendido na mensagem de limite"
                if agora < inicio_reta_final(reinicio):
                    c["semanal_cedo"] = True
            else:
                fonte = "horário informado pelo Claude"
                c["bloqueio_sem_horario"] = not reinicio
                if not reinicio:
                    reinicio, fonte = agora + timedelta(minutes=N.ROTINA_ESPERA_LIMITE_MIN), "limite sem horário (espera curta)"
                else:
                    medida = uso_desde(reinicio - timedelta(hours=N.JANELA_CLAUDE_H), c)
                    if medida > 0:
                        c["obs_janela"] = (c.get("obs_janela", []) + [round(medida, 4)])[-8:]
                    c.update(inicio=(reinicio - timedelta(hours=N.JANELA_CLAUDE_H)).isoformat(timespec="minutes"),
                             fim=reinicio.isoformat(timespec="minutes"), fonte=fonte)
                c.update(bloqueado_ate=reinicio.isoformat(timespec="minutes"), bloqueio="janela")
        elif not janela_atual(datetime.fromtimestamp(inicio_ts), c):
            ini = datetime.fromtimestamp(inicio_ts)
            c.update(inicio=ini.isoformat(timespec="minutes"),
                     fim=(ini + timedelta(hours=N.JANELA_CLAUDE_H)).isoformat(timespec="minutes"),
                     fonte="estimada pela 1ª chamada do robô")
        if ativa:
            gravar_cota(c)
        else:
            try:
                arq.parent.mkdir(parents=True, exist_ok=True)
                N._gravar_json_atomico(arq, c)
            except OSError as erro:
                N.evento("erro", onde="registrar_uso_claude", conta=conta_alvo, etapa="gravar_cota", erro=type(erro).__name__)
                return
            if custo is not None:
                N.evento("cota", etapa="consumo", conta=conta_alvo, chamada=tipo, consumo=valor, detalhado=detalhado)


# --- minuciosas de fundo pelo teto diário da semana, nas viradas de janela e na reta final
SEMANA_EM_JANELAS_PRUDENTE = 4  # só enquanto não há medida da semana: estimativa baixa (o robô gasta de menos)


def dia_do_fundo(agora=None):
    """O "dia" do fundo vai de COTA_LIVRE_AS a COTA_LIVRE_AS (a madrugada conta para o dia anterior)."""
    agora = agora or datetime.now()
    h = N._hm(N.COTA_LIVRE_AS)
    return (agora - timedelta(hours=h.hour, minutes=h.minute)).date().isoformat()


def fundo_feitos_hoje(c=None, agora=None):
    c = c if c is not None else ler_cota()
    f = c.get("fundo") or {}
    return int(f.get("feitos", 0)) if f.get("dia") == dia_do_fundo(agora) else 0


def contar_fundo():
    with COTA_TRAVA:
        c = ler_cota()
        dia = dia_do_fundo()
        f = c.get("fundo") or {}
        c["fundo"] = {"dia": dia, "feitos": (int(f.get("feitos", 0)) if f.get("dia") == dia else 0) + 1}
        gravar_cota(c)


def inicio_da_semana(agora=None, c=None):
    """Início da semana do plano: reinício − 7 dias, ou o início real (M-20261107-6), quando o plano renovou fora do
    horário dentro desta semana (semana_inicio_real, confirmado em duas leituras)."""
    r = proximo_reset_semanal(agora, c)
    if not r:
        return None
    return _inicio_real(r - timedelta(days=7), r, c)


def _inicio_real(base, reinicio, c=None):
    c = c if c is not None else ler_cota()
    try:
        real = datetime.fromisoformat(c.get("semana_inicio_real") or "")
    except ValueError:
        return base
    return real if base < real < reinicio else base


QUEDA_SEMANA_PP = 0.20           # M-20261107-6: queda do % semanal que indica renovação fora do horário


def detectar_renovacao_semanal(c, pct, em, conta=None):
    """Duas leituras seguidas com o % semanal 20 pp abaixo da anterior (ou do pico) = o plano renovou antes do
    previsto: grava semana_inicio_real (uma leitura só pode ser falha da página: fica como candidata)."""
    ant = [l.get("pct", 0) for l in c.get("leituras_semana", [])[-6:]]
    cand = c.get("semana_renovou_candidata")
    if cand and pct <= cand["pct"] + 0.15:
        c["semana_inicio_real"] = cand["em"]
        c.pop("semana_renovou_candidata", None)
        N.evento("cota", etapa="semana_renovou", conta=conta or CC.ativo(), inicio_real=cand["em"], pct=pct)
        return True
    c.pop("semana_renovou_candidata", None)
    if ant and max(ant) - pct >= QUEDA_SEMANA_PP:
        c["semana_renovou_candidata"] = {"em": em, "pct": pct}
    return False


def tamanho_semana(c=None, agora=None):
    """(tamanho estimado da semana, fonte). Medidas: o limite semanal batendo e as suas leituras (/cota semana 35%),
    que dão um piso (consumo do robô ÷ % lido). Sem medida: estimativa pela janela de 5 h (cap / PP_JANELA_PADRAO)."""
    c = c if c is not None else ler_cota()
    pisos = [x for x in c.get("obs_semana", []) if x > 0][-4:] + pisos_pela_subida(c, agora)
    if pisos:
        return max(pisos), "medido"
    cap = capacidade_janela(c)
    if cap and N.PP_JANELA_PADRAO:               # 2026-11-27.6: antes multiplicava por 4, inflando o % em ~3x
        return cap / N.PP_JANELA_PADRAO, "estimado pela janela"
    return None, ""


SUBIDA_MIN_SEMANA = 0.05        # a página arredonda o % a 1 pp: subida menor que 5 pp daria medida torta


def pisos_pela_subida(c, agora=None):
    """2026-11-18.2: medida da semana pela SUBIDA do % enquanto o robô usava (uso do robô entre duas leituras ÷ o que
    o % subiu). Antes era o total (uso do robô na semana ÷ % lido): numa conta que já chega com uso de outros (em
    16/11 a conta nova estava em 35 % antes da 1ª chamada do robô) a semana saía 5× menor e o robô se via sem cota."""
    ini = inicio_da_semana(agora, c)
    lei = [l for l in c.get("leituras_semana", []) if not ini or l.get("em", "") >= ini.isoformat()]
    pisos = []
    for i, a in enumerate(lei):
        b = next((x for x in lei[i + 1:] if x.get("pct", 0) - a.get("pct", 0) >= SUBIDA_MIN_SEMANA), None)
        if b and b.get("uso_robo", 0) > a.get("uso_robo", 0):
            pisos.append((b["uso_robo"] - a["uso_robo"]) / (b["pct"] - a["pct"]))
    return pisos


def fracao_semana(agora=None, c=None):
    """Quanto do limite semanal já foi usado (0 a 1), ou None se o robô ainda não tem como saber.
    Com leitura sua desta semana, parte dela e soma o que o robô usou depois."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    ini = inicio_da_semana(agora, c)
    if not ini:
        return None
    if c.get("bloqueio") == "semana" and c.get("bloqueado_ate", "") > agora.isoformat():
        return 1.0
    tam, _ = tamanho_semana(c, agora)
    leituras = [l for l in c.get("leituras_semana", []) if l.get("em", "") >= ini.isoformat()]
    if leituras:
        l = leituras[-1]
        depois = uso_desde(datetime.fromisoformat(l["em"]), c)
        return min(1.0, l["pct"] + (depois / tam if tam else 0.0))
    if tam:
        return min(1.0, uso_desde(ini, c) / tam)
    return None


def fracao_tempo_semana(agora=None, c=None):
    agora = agora or datetime.now()
    ini = inicio_da_semana(agora, c)
    return None if not ini else max(0.0, min(1.0, (agora - ini) / timedelta(days=7)))


def noite_com_rotina(dia):
    return dia.weekday() in N.ROTINA_DIAS and N.noite_de_expediente(dia)


def passo_noite():
    """Quanto o teto sobe a cada noite de rotina: TETO_ULTIMA_NOITE dividido pelas noites de rotina da semana."""
    return N.TETO_ULTIMA_NOITE / max(1, len(N.ROTINA_DIAS))


def teto_ate_virada(agora, r):
    """2026-12-04.10 (dono): teto da semana (0 a 1) de uma conta que vira em r. Reta final (RETA_FINAL_H antes da
    virada): TETO_RETA na primeira metade, 100 % na última. Antes dela: TETO_ULTIMA_NOITE na última noite de rotina,
    um passo_noite a menos para cada noite de rotina que ainda vai começar antes da reta (de dia, o degrau da noite
    que passou). Nunca abaixo de um passo, para o dia do início da semana não ficar sem nada."""
    reta = inicio_reta_final(r)
    if agora >= reta + (r - reta) / 2:
        return 1.0
    if agora >= reta:
        return N.TETO_RETA
    faltam, dia = 0, agora.date()
    while (ini := datetime.combine(dia, N._hm(N.ROTINA_HORA))) < reta:
        faltam += ini > agora and noite_com_rotina(dia)
        dia += timedelta(days=1)
    return round(max(passo_noite(), N.TETO_ULTIMA_NOITE - faltam * passo_noite()), 4)


def teto_semana(agora=None, c=None):
    """Quanto do limite semanal pode estar usado agora (0 a 1), ou None sem reinício conhecido.

    Medido a partir da virada (teto_ate_virada), acompanha o reinício quando o plano muda de dia.
    """
    agora = agora or datetime.now()
    r = proximo_reset_semanal(agora, c)
    return teto_ate_virada(agora, r) if r else None


def abaixo_do_teto(agora, c):
    """(True/False, texto) pelo teto do dia; None no 1º item se o uso da semana ainda não é conhecido."""
    usado, teto = fracao_semana(agora, c), teto_efetivo(agora, c)
    if usado is None or teto is None:
        return None, "uso da semana ainda não conhecido"
    if usado < teto:
        return True, f"uso da semana abaixo do teto de hoje (usado cerca de {usado * 100:.0f} %, teto {teto * 100:.0f} %)"
    return False, f"teto de hoje atingido (usado cerca de {usado * 100:.0f} %, teto {teto * 100:.0f} %)"


def periodo_atual(agora=None):
    """'noturna' (ROTINA_HORA–ROTINA_FIM), 'diurna' (ROTINA_DIURNA_INICIO–ROTINA_DIURNA_FIM) ou 'geral' (fora das duas)."""
    agora = agora or datetime.now()
    if N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, agora) or AN.rotina_estendida(agora):
        return "noturna"
    if N.no_intervalo(N.ROTINA_DIURNA_INICIO, N.ROTINA_DIURNA_FIM, agora):
        return "diurna"
    return "geral"


NOME_PERIODO = {"noturna": f"rotina da noite ({N.ROTINA_HORA}–{N.ROTINA_FIM})",
                "diurna": f"rotina do dia ({N.ROTINA_DIURNA_INICIO}–{N.ROTINA_DIURNA_FIM})",
                "geral": "só a regra geral (fora das duas rotinas)"}


_janela_sem_leitura_avisada = None
_aviso_janela_trava = threading.Lock()


def teto_janela_batido(agora, c, registrar=False, previsto=0.0):
    """Aplica o teto ao uso estimado da janela em curso, com a leitura válida como piso."""
    global _janela_sem_leitura_avisada
    try:
        fim = datetime.fromisoformat(c["fim"])
        inicio = datetime.fromisoformat(c["inicio"]) if c.get("inicio") else fim - timedelta(hours=N.JANELA_CLAUDE_H)
        if not inicio <= agora < fim:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    ultima = _ultima_leitura_janela(inicio, fim, agora, c)
    if registrar and (ultima is None or agora - ultima[0] > timedelta(minutes=30)):
        with _aviso_janela_trava:
            if _janela_sem_leitura_avisada != fim:
                _janela_sem_leitura_avisada = fim
                N.evento("cota", etapa="teto_janela_sem_leitura_recente", conta=CC.ativo())
    pct = fracao_janela((inicio, fim), c, agora=agora)
    if pct is None and ultima is not None:
        pct = ultima[1]
    if pct is not None:
        teto = N.TETO_JANELA_NOITE if periodo_atual(agora) == "noturna" else N.TETO_JANELA_DIA
        if pct >= teto:
            return f"teto de 5 h do robô atingido (uso estimado {pct:.0%}, teto {teto:.0%})", fim
        cap = capacidade_janela(c) if previsto else None
        if cap and pct + previsto / cap > teto + 1e-9:
            return f"a chamada ultrapassaria o teto de 5 h do robô (uso estimado {pct:.0%}, teto {teto:.0%})", fim
    return None


def permite_janela(agora=None, c=None, previsto=0.0):
    agora = agora or datetime.now()
    limite = teto_janela_batido(agora, c if c is not None else ler_cota(), registrar=True, previsto=previsto)
    if limite:
        motivo, fim = limite
        quando = f"em {fim:%d/%m} às {fim:%H:%M}" if fim.date() != agora.date() else f"às {fim:%H:%M}"
        return False, f"{motivo}; o limite de 5 h reinicia {quando}"
    return True, ""


def cota_batida(agora=None, c=None):
    """(motivo, renova_em) do primeiro limite batido agora (janela de 5 h, semana do plano ou teto do dia do robô),
    ou None se nenhum. renova_em é datetime ou None (desconhecido)."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    try:
        bloq = datetime.fromisoformat(c["bloqueado_ate"]) if c.get("bloqueado_ate") else None
    except Exception:
        bloq = None
    if bloq and bloq > agora:
        return ("limite semanal do Claude" if c.get("bloqueio") == "semana" else "limite de 5 h do Claude"), bloq
    d = PLANO.get("dados") or {}
    for chave, nome in (("semana", "limite semanal do Claude"), ("sessao", "limite de 5 h do Claude")):
        try:
            pct, quando = d.get(f"{chave}_pct"), d.get(f"{chave}_reinicia")
            renova = datetime.fromisoformat(quando) if quando else None
        except Exception:
            pct, renova = None, None
        if pct is not None and pct >= 0.99 and (renova is None or renova > agora):
            return nome, renova
    if CC.arq().exists() and CC.livre(CC.ativo(), agora):   # 2026-11-28.6: sem os tetos do robô (janela e dia)
        return None
    janela = teto_janela_batido(agora, c)
    if janela:
        return janela
    if controle_semanal(c):
        ok, texto = abaixo_do_teto(agora, c)
        if ok is False:
            return f"teto do dia ({texto})", libera_teto(agora, c)
    return None


def libera_teto(agora, c):
    """Primeira hora em que o teto do dia passa o uso atual (ou a reta final começa), contando que o uso fique parado.
    O teto sobe aos poucos até a virada: "amanhã às COTA_LIVRE_AS" errava quando o uso já estava acima do de amanhã."""
    usado, r = fracao_semana(agora, c), proximo_reset_semanal(agora, c)
    if usado is None or not r:
        return None
    fim, t = r, agora.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while t < fim:
        teto = teto_efetivo(t, c)
        if teto is not None and teto > usado:
            return t
        t += timedelta(hours=1)
    return fim


def fundo_permite(agora=None):
    """Minuciosa de fundo (sem ninguém pedir) pode rodar agora? Reta final: sim, até o limite. Fora dela, só de
    na rotina noturna (2026-10-30.1: de dia, nunca) e só se o uso da semana estiver abaixo do teto do dia."""
    if not N.ANALISE_ATIVA:
        return False, "a análise está desligada"
    agora = agora or datetime.now()
    c = ler_cota()
    reta = reta_de_alguma_conta(agora)
    if reta:                                      # 2026-12-04.10 (dono): a reta final adianta a fila a qualquer hora
        return True, f"reta final da semana ({reta}): adiantando as análises aprofundadas até o teto dela"
    if periodo_atual(agora) != "noturna":         # 2026-10-30.1: de dia, nenhuma análise automática
        return False, f"análises automáticas só na rotina da noite ({N.ROTINA_HORA}–{N.ROTINA_FIM})"
    if na_reta_final(agora, c):
        ok, texto = abaixo_do_teto(agora, c)
        return (True, "reta final da semana: usando o que sobrou até o reinício") if ok is not False else (
            False, texto + ": a última janela antes da virada libera o resto")
    periodo = periodo_atual(agora)
    usado, piso = fracao_semana(agora, c), piso_semana(agora, c)
    if usado is not None and piso is not None and usado < piso and periodo != "noturna":
        j = janela_atual(agora)                  # recuperação (regra geral): as noites não dão conta do que sobra
        fj = fracao_janela(j, c) if j else 0.0
        if periodo == "diurna" and fj is not None and fj >= 1 - N.COTA_LIVRE_FRACAO:
            return False, (f"recuperação da semana: o limite de 5 h já está em {fj * 100:.0f} %; o resto fica para o "
                           "expediente até ele reiniciar")
        return True, (f"recuperação da semana: usado cerca de {usado * 100:.0f} %, e as noites que faltam só dão "
                      f"conta até cerca de {(1 - piso + usado) * 100:.0f} %; usando o limite agora para não perder")
    if periodo == "geral":
        return False, "fora das rotinas do dia e da noite: só a regra geral vale agora"
    if not controle_semanal(c):
        return True, "sem limite semanal: só o limite de 5 h e a reserva da manhã valem"
    ok, texto = abaixo_do_teto(agora, c)
    if ok is None:
        if fundo_feitos_hoje(c, agora) < 1:       # ainda aprendendo o tamanho do plano: uma por noite
            return True, "medindo o limite semanal (uma análise por noite)"
        return False, "medindo o limite semanal: uma análise aprofundada por noite até a primeira medida"
    return ok, texto + ("" if ok else ": o resto fica para amanhã ou para a reta final")


def reta_de_alguma_conta(agora):
    """Nome da conta (Claude, Gemini ou Codex) em reta final que ainda pode trabalhar agora, ou "". Uma conta do
    Claude nessa situação passa a ser a ativa, para o trabalho ir para ela."""
    from jasei.ia import piloto

    if not CC.arq().exists():
        return ""
    a = next((a for a in CC.ordem(agora, incluir_gemini=AN.gemini_no_rodizio(), noite=False) if a["pode"] and a["reta"]), None)
    if not a:
        return ""
    # 2026-12-09 (dono): com carrossel ligado não troca a conta global.
    if not piloto.ligado() and a["pid"] not in CC.AG.CONTAS and a["pid"] != CC.ativo():
        CC.usar(a["pid"], por="reta final")
    return CC.nome(a["pid"])


def virada_feitos(c, j):
    v = c.get("virada") or {}
    return int(v.get("feitos", 0)) if j and v.get("janela_fim") == j[1].isoformat(timespec="minutes") else 0


def virada_permite(agora=None):
    """Virada da janela de 5 h: nos últimos VIRADA_MIN minutos de uma janela com sobra, a qualquer hora, faz até
    VIRADA_MAX profundas (as que couberem). A sobra se perderia no reinício; o teto da semana continua valendo."""
    if not (N.ANALISE_ATIVA and N.VIRADA_MAX > 0):
        return False, "viradas desligadas"
    agora = agora or datetime.now()
    c = ler_cota()
    j = janela_atual(agora)
    if periodo_atual(agora) != "diurna":
        return False, f"o fim do limite de 5 h é regra da rotina do dia ({N.ROTINA_DIURNA_INICIO}–{N.ROTINA_DIURNA_FIM})"
    if not j or j[1] - agora > timedelta(minutes=N.VIRADA_MIN):
        return False, "fora do fim do limite de 5 h"
    janela = teto_janela_batido(agora, c)
    if janela:
        return False, janela[0]
    if controle_semanal(c):
        ok, texto = abaixo_do_teto(agora, c)
        if not ok:
            return False, texto if ok is False else "fim do limite de 5 h: uso da semana ainda não conhecido"
    feitos = virada_feitos(c, j)
    usado, cap, pm = fracao_janela(j, c), capacidade_janela(c), custo_previsto("minuciosa", c)
    if usado is None or not cap or not pm:
        quantas = N.VIRADA_SEM_MEDIDA
    else:
        quantas = int((1 - usado) * cap / pm) + feitos   # as que cabem na sobra, mais as já feitas nesta virada
    quantas = min(N.VIRADA_MAX, quantas)
    if feitos >= quantas:
        return False, f"fim do limite de 5 h das {j[1]:%H:%M}: {N.plural(feitos, 'análise feita', 'análises feitas')}, sem sobra para mais"
    return True, f"fim do limite de 5 h das {j[1]:%H:%M}: sobra para {N.plural(quantas - feitos, 'análise')}"


def contar_virada(fim):
    """Conta uma profunda na virada da janela que terminava em fim (lido antes de ela começar)."""
    with COTA_TRAVA:
        c = ler_cota()
        chave = fim.isoformat(timespec="minutes")
        v = c.get("virada") or {}
        c["virada"] = {"janela_fim": chave, "feitos": (int(v.get("feitos", 0)) if v.get("janela_fim") == chave else 0) + 1}
        gravar_cota(c)


def noite_de_rotina(agora, hora):
    """Data da rotina da noite se agora está entre hora e ROTINA_HORA de uma noite com rotina; senão None.
    O dia que importa é o da ROTINA, não o de agora: com a rotina à meia-noite, o disparo das 23:55 cai na véspera,
    e conferir agora.weekday() barraria todas as noites em silêncio. Com rotina às 22:00 (dom–qui), confere
    o expediente do dia útil seguinte via N.dia_util_da_noite."""
    data_rotina = (agora + timedelta(days=1)).date() if N._hm(hora) > N._hm(N.ROTINA_HORA) else agora.date()
    if data_rotina.weekday() not in N.ROTINA_DIAS or not N.noite_de_expediente(data_rotina) \
            or not N.no_intervalo(hora, N.ROTINA_HORA, agora):
        return None
    return data_rotina


def abrir_janela_se_preciso(agora):
    """COTA_ABRIR_JANELA_AS (opcional): chamada mínima ao Claude antes da rotina, para a janela vencer
    cedo e caber uma segunda janela inteira antes de COTA_LIVRE_AS."""
    if not (N.COTA_ABRIR_JANELA_AS and N.ROTINA_ATIVA and N.ANALISE_ATIVA):
        return
    from jasei.ia import piloto

    if piloto.ligado():
        return
    if not noite_de_rotina(agora, N.COTA_ABRIR_JANELA_AS):
        return
    if ler_cota().get("aberta_em") == agora.date().isoformat() or janela_atual(agora) or not AN.achar_claude():
        return
    if not cota_permite(agora)[0]:
        return
    try:
        with N.vez_do_claude(lambda: False, aguardar=False) as livre:
            if not livre:
                return
            with COTA_TRAVA:                             # ler+gravar juntos: registrar_consumo grava o mesmo arquivo em outra thread
                c = ler_cota()
                if c.get("aberta_em") == agora.date().isoformat():
                    return
                c["aberta_em"] = agora.date().isoformat()
                gravar_cota(c)
            inicio = time.time()
            D.PASTA_DOM_CLAUDE.mkdir(parents=True, exist_ok=True)   # pasta sem CLAUDE.md: só abre a janela, nada a ler
            r = subprocess.run([AN.achar_claude(), "-p", "Responda apenas: ok", "--output-format", "json", "--model", "haiku",
                                "--tools", "", "--disallowedTools", ",".join(D.DOM_SEM_FERRAMENTAS)] + N.CLAUDE_ENXUTO,
                               cwd=D.PASTA_DOM_CLAUDE, capture_output=True, text=True, timeout=180, env=AN.ambiente_claude())
        texto, custo = AN.resultado_claude(r.stdout + r.stderr)
        lim = r.returncode != 0 and limite_do_plano(texto)
        registrar_uso_claude(inicio, texto, lim, custo, "janela", detalhado=True)
        # 2026-12-06.8 (dono): registra a chamada mínima junto das demais.
        N.evento("cota", etapa="janela_aberta", finalidade="janela", chat=0,
                 conta=getattr(AN.USO_MODELO, "conta", ""), modelo="haiku", codigo=r.returncode,
                 consumo=custo, limite=lim, segundos=round(time.time() - inicio), **AN.tokens_ultimos())
    except Exception as e:
        N.evento("erro", onde="abrir janela", erro=repr(e)[:200])


def linhas_cota(agora=None):
    """📊 Uso da cota (HTML do Telegram): situação agora, regra geral, rotina diurna e rotina noturna.
    Usada no /cota, no botão da Administração e no log para estudo."""
    agora = agora or datetime.now()
    c = ler_cota()
    j = janela_atual(agora)
    cap = capacidade_janela(c)
    pm = custo_previsto("minuciosa", c)
    pode, motivo = cota_permite(agora)
    periodo = periodo_atual(agora)
    reta = na_reta_final(agora, c)
    r = proximo_reset_semanal(agora, c)
    fs, ft, teto = fracao_semana(agora, c), fracao_tempo_semana(agora, c), teto_semana(agora, c)
    piso, (ppj, ppj_fonte) = piso_semana(agora, c), pp_janela(c)
    pc = lambda x: f"{x * 100:.0f} %"
    from jasei.ia import piloto

    linhas = ["📊 <b>Controle anterior do Claude</b>", ""]
    if piloto.ligado():
        linhas += ["🎠 Gestão atual por conta em /ia.",
                   "A automação segue a rampa semanal da conta e os tetos de 5 h de cada horário.",
                   "Pedidos de servidor seguem o limite de 99 % nos dois períodos.", ""]
    linhas.append(f"Perfil do Claude: {N.esc(CC.nome(CC.ativo()))}")
    if N.CLAUDE_MODELO:
        linhas.append(f"🧠 Modelo padrão: {N.esc(N.CLAUDE_MODELO)}")
    linhas.append("✅ Uso liberado agora." if pode else f"⏳ Uso em espera: {N.esc(motivo)}.")
    linhas.append(f"🕒 Agora: {NOME_PERIODO[periodo]}")
    if reta:
        linhas.append("🏁 Reta final da semana")
    linhas += ["", "⏳ <b>Situação</b>", ""]
    if j:
        fj = fracao_janela(j, c)
        linhas.append(f"⏱️ Limite de {N.JANELA_CLAUDE_H} h: desde {j[0]:%H:%M}, reinicia às <b>{j[1]:%H:%M}</b>")
        if fj is not None:
            linhas.append(f"📊 Usado no limite de {N.JANELA_CLAUDE_H} h: <b>{pc(fj)}</b>")
    else:
        linhas.append(f"⏱️ Limite de {N.JANELA_CLAUDE_H} h: nenhum em curso (o próximo começa no primeiro uso)")
    if cap and pm:
        linhas.append(f"🔬 Capacidade medida: cerca de {cap / pm:.0f} análises aprofundadas por limite de {N.JANELA_CLAUDE_H} h")
    if r:
        fonte = c.get("reset_fonte") if c.get("reset_semanal") else "configurado no Já SEI!"
        tam, fonte_tam = tamanho_semana(c, agora)
        linhas.append(f"📅 Semana: reinicia {NOMES_DIAS[r.weekday()]}, {r:%d/%m} às {r:%H:%M} ({fonte or 'informado por você'})")
        if fs is not None and ft is not None:
            linhas.append(f"📊 Usado na semana: <b>{pc(fs)}</b>" + (f" (valor {fonte_tam})" if tam else ""))
            linhas.append(f"⏳ Decorrido da semana: {pc(ft)}")
        else:
            linhas.append("📊 Usado na semana: ainda não lido (abra 🧠 Modo anterior, na Administração)")
    elif pausa_semanal(c):
        linhas.append("⚠️ Semana: <b>o limite semanal apareceu na página de uso. O perfil está pausado no modo anterior</b> "
                      "até você retomar (<code>/cota retomar</code>)")
    elif not controle_semanal(c):
        linhas.append(f"📅 Semana: sem limite semanal (só o de {N.JANELA_CLAUDE_H} h). Se ele aparecer, pauso as análises e aviso.")
    else:
        linhas.append("📅 Semana: dia e hora do reinício ainda não conhecidos (<code>/cota semana sab 13:00</code>)")
    linhas += ["", "📋 <b>Regras do modo anterior</b>", "",
               "ℹ️ Vale sempre, em qualquer horário",
               "🛑 Perfil sem saldo: aguarda a virada do limite."]
    if controle_semanal(c):
        # Os números saem das mesmas constantes que o teto aplica, para o texto não divergir do cálculo.
        linhas.append(f"📊 Teto semanal: {pc(N.TETO_ULTIMA_NOITE)} na última noite antes da reta final, "
                      f"{pc(passo_noite())} a menos a cada noite antes dela; reta final de {N.RETA_FINAL_H} h: "
                      f"{pc(N.TETO_RETA)} na primeira metade e 100 % na última. Vale para todo uso automático.")
        if teto is not None and not reta:
            linhas.append(f"📊 Teto agora: <b>{pc(teto)}</b>")
    else:
        linhas.append("ℹ️ Sem limite semanal: o teto do dia, a reta final e a estimativa da semana estão desligados.")
    if r:
        ini_rf = inicio_reta_final(r)
        linhas.append("🏁 <b>Reta final em curso:</b> sem teto do dia nem reserva da manhã até o reinício." if reta
                      else f"🏁 Reta final: de {NOMES_DIAS[ini_rf.weekday()]} às {ini_rf:%H:%M} até o reinício, "
                           "o que sobrou do limite é usado por completo.")
    if controle_semanal(c):
        linhas.append(f"⚖️ Contra perda: um limite de {N.JANELA_CLAUDE_H} h inteiro gasta cerca de {pc(ppj)} da semana "
                      f"({ppj_fonte}). Se as noites que faltam não derem conta do que sobra, a rotina da noite usa mais "
                      "(de dia, nada automático).")
        if piso:
            linhas.append(f"📊 Piso agora: precisa estar em <b>{pc(piso)}</b>")
    linhas.append("👤 Pedidos feitos por pessoas (análises, perguntas) não seguem o teto do dia; de noite, "
                  "respeitam a reserva da manhã.")
    pv, mv = virada_permite(agora)
    linhas += ["", "☀️ <b>Rotina do dia</b>", "",
               f"🕒 Horário: {N.ROTINA_DIURNA_INICIO}–{N.ROTINA_DIURNA_FIM}"]
    if periodo == "diurna":
        linhas.append("✅ Em vigor agora")
    if N.VIRADA_MAX > 0:
        linhas.append(f"⏱️ Fim do limite de {N.JANELA_CLAUDE_H} h: nos últimos {N.VIRADA_MIN} min, até "
                      f"{N.plural(N.VIRADA_MAX, 'análise')} com o que sobrou.")
        if pv:
            linhas.append(f"▶️ Agora: {mv}")
    else:
        linhas.append(f"⏱️ Fim do limite de {N.JANELA_CLAUDE_H} h: desligado.")
    linhas.append("ℹ️ Nenhuma análise automática de dia: só os pedidos feitos por pessoas (os de usuários, com a "
                  "aprovação do administrador).")
    linhas += ["", "🌙 <b>Rotina da noite</b>", "",
               f"🕒 Horário: {N.ROTINA_HORA}–{N.ROTINA_FIM}"]
    if periodo == "noturna":
        linhas.append("✅ Em vigor agora")
    linhas += ["📋 Varredura completa, análise das novidades, conferência das saídas e análises aprofundadas.",
               f"🌅 Reserva da manhã: às {N.COTA_LIVRE_AS}, pelo menos {pc(N.COTA_LIVRE_FRACAO)} do limite de "
               f"{N.JANELA_CLAUDE_H} h fica livre para o expediente.",
               "", "📌 Em todas: processos sem análise vêm antes das análises aprofundadas."]
    if periodo == "geral":
        linhas.append(f"ℹ️ Entre {N.ROTINA_FIM} e {N.ROTINA_DIURNA_INICIO} (e fora dos horários acima), nenhuma análise "
                      "automática começa; só a regra geral vale.")
    fila = len(RT.candidatos_minuciosa())          # (a guarda "in globals()" deixou de valer com a divisão em módulos)
    pf, mf = fundo_permite(agora)
    linhas += ["", "🔬 <b>Análises aprofundadas automáticas</b>", "",
               f"✅ Hoje: {fundo_feitos_hoje(c, agora)}",
               f"📋 Na fila: {fila}",
               f"{'▶️ Podem rodar agora' if (pf or pv) else '⏳ Em espera'}: {mf if pf or not pv else mv}"]
    return linhas


def horario_para_tentar(agora=None):
    """Primeira virada conhecida de uma conta elegível, com margem de cinco minutos."""
    agora = agora or datetime.now()
    registro = CC.ler()
    ativo = registro.get("ativo")
    viradas = []
    noite = periodo_atual(agora) == "noturna"
    teto_sessao = N.TETO_JANELA_NOITE if noite else N.TETO_JANELA_DIA
    for perfil in registro.get("perfis", []):
        pid = perfil["id"]
        if ((pid != ativo and not registro.get("auto", True)) or not CC.ligado(pid, registro)
                or CC.restricao(pid, agora)):
            continue
        login = CC.identidade(pid)
        if not login.get("email"):
            continue
        uso = (registro.get("uso") or {}).get(pid) or {}
        if any(uso.get(k) and uso[k] != login.get(k) for k in ("email", "org")):
            uso = {}
        cota = CC._cota_salva(pid)
        bloqueio = CC._hora(cota.get("bloqueado_ate"))
        vigente = bool(bloqueio and bloqueio > agora)
        bloqueios = [bloqueio] if vigente and not cota.get("bloqueio_sem_horario") else []
        janela = janela_atual(agora, cota)
        futuro = []
        sem_horario = False
        for chave in ("sessao", "semana"):
            reinicia = CC._hora(uso.get(f"{chave}_reinicia"))
            if chave == "sessao" and not reinicia and janela:
                reinicia = janela[1]
            if chave == "semana" and not reinicia and cota.get("reset_semanal"):
                reinicia = proximo_reset_semanal(agora, cota)
            pct = uso.get(f"{chave}_pct")
            teto = min(teto_sessao, 0.99) if chave == "sessao" else 0.99
            if chave == "semana" and noite and reinicia and reinicia > agora:
                teto = min(teto, teto_ate_virada(agora, reinicia))
            mesma_cota = cota.get("bloqueio") == ("janela" if chave == "sessao" else "semana")
            bloqueada = ((pct is not None and pct >= teto and (not reinicia or reinicia > agora))
                         or (chave == "semana" and pausa_semanal(cota))
                         or (vigente and mesma_cota and cota.get("bloqueio_sem_horario")))
            if reinicia and reinicia > agora:
                futuro.append(reinicia)
                if bloqueada:
                    bloqueios.append(reinicia)
            elif bloqueada and not (vigente and mesma_cota and not cota.get("bloqueio_sem_horario")):
                sem_horario = True
        if not sem_horario:
            if bloqueios:
                viradas.append(max(bloqueios))
            elif futuro:
                viradas.append(min(futuro))
    return min(viradas) + timedelta(minutes=5) if viradas else None


def quando_tentar(hora):
    """Data e hora locais para a previsão de uma tarefa."""
    if isinstance(hora, str):
        try:
            hora = datetime.fromisoformat(hora)
        except ValueError:
            return ""
    if not hora:
        return ""
    if hora.tzinfo is not None:
        hora = hora.astimezone()
    return f"{hora:%d/%m}, às {hora:%H:%M}"


def aviso_pedido_ia(hora=None):
    quando = quando_tentar(hora)
    return (f"Este pedido precisa esperar.\nTente de novo em {quando}."
            if quando else "Este pedido está indisponível agora. Tente mais tarde.")


def aviso_limite_usuario(agora=None):
    from jasei.ia import piloto

    if piloto.ligado():
        return "⏳ " + aviso_pedido_ia()
    agora = agora or datetime.now()
    volta = horario_para_tentar(agora)
    if not volta:
        quando = "mais tarde"
    elif volta.date() == agora.date():
        quando = f"às <b>{volta:%H:%M}</b>"
    else:
        dia = "sáb" if volta.weekday() == 5 else DIAS_CURTOS[volta.weekday()]
        quando = f"{dia} {volta:%d/%m} às <b>{volta:%H:%M}</b>"
    return f"⏳ Este pedido precisa esperar. Tente de novo {quando}."


def linhas_plano_status(agora=None, detalhado=True):
    """Bloco do plano do Claude no /status, em linguagem direta. Sem detalhado (usuários): só a disponibilidade."""
    agora = agora or datetime.now()
    c = ler_cota()
    pode, motivo = cota_permite(agora)
    pc = lambda x: f"{x * 100:.0f} %"
    if not detalhado:
        return ["• Análises: disponíveis" if pode and not CC.limite_real(agora) else aviso_limite_usuario(agora)]
    linhas = ["• Uso no modo anterior: " + ("disponível" if pode else f"em espera ({N.esc(motivo)})")]
    if ler_conta().get("email"):
        linhas.append(f"• Conta: {N.esc(rotulo_conta(ler_conta()))}")
    linhas.append(f"• Período: {NOME_PERIODO[periodo_atual(agora)]}" + (" · reta final" if na_reta_final(agora, c) else ""))
    j = janela_atual(agora)
    if j:
        fj = fracao_janela(j, c)
        linhas.append(f"• Limite de 5 h: reinicia às {j[1]:%H:%M}" + (f" · {pc(fj)} usado" if fj is not None else ""))
    else:
        linhas.append("• Limite de 5 h: nenhum em curso (o próximo começa no primeiro uso)")
    fs, teto = fracao_semana(agora, c), teto_efetivo(agora, c)
    r = proximo_reset_semanal(agora, c)
    renova = f" · reinicia {NOMES_DIAS[r.weekday()]} às {r:%H:%M}" if r else ""
    if pausa_semanal(c):
        linhas.append("• Limite semanal: ⚠️ perfil pausado no modo anterior até o administrador retomar")
    elif not controle_semanal(c):
        linhas.append("• Limite semanal: não há (só o limite de 5 h)")
    elif fs is None:
        linhas.append("• Limite semanal: uso ainda não lido" + renova)
    elif na_reta_final(agora, c):
        linhas.append(f"• Limite semanal: {pc(fs)} usado · reta final, teto {pc(teto)}" + renova)
    else:
        linhas.append(f"• Limite semanal: {pc(fs)} usado · teto previsto até hoje: {pc(teto)}" + renova
                      if teto is not None else f"• Limite semanal: {pc(fs)} usado" + renova)
    feitas = fundo_feitos_hoje(c, agora)
    linhas.append(f"• Análises aprofundadas automáticas hoje: {feitas}"
                  + (f" · em andamento: {RT.FUNDO['atual']}" if RT.FUNDO["atual"] else "")
                  )
    if PLANO.get("ultima"):
        linhas.append(f"• Última leitura do limite: {PLANO['ultima']}" + ("" if PLANO.get("ok") else " (falhou)"))
    return linhas


PLANO_TRAVA = threading.Lock()
PLANO = {"ultima": "", "ok": None, "motivo": "", "dados": {}, "rodando": False, "avisou": "", "ts": 0.0}
USO_CLAUDE = {"ts": 0.0}         # última vez que o robô usou o Claude (para não reler o plano à toa)


def plano_idade_min():
    return (time.time() - PLANO["ts"]) / 60 if PLANO.get("ts") else 1e9


def plano_precisa_ler(max_min):
    """Vale abrir o claude.ai de novo? Só se o robô usou o Claude depois da última leitura (e ela tem mais de
    max_min min) ou se a última leitura passou de PLANO_OCIOSO_MIN (o seu uso fora do robô também conta)."""
    idade = plano_idade_min()
    usou = USO_CLAUDE["ts"] > PLANO.get("ts", 0)
    return idade >= max_min and (usou or idade >= N.PLANO_OCIOSO_MIN)


def medir_pp_janela(c, fim, sessao, semana):
    """Quanto da semana uma janela de 5 h inteira consome: dentro da mesma janela, Δsemana ÷ Δsessão desde a
    primeira leitura dela (só com Δsessão ≥ 40%, porque a semana vem em pontos inteiros)."""
    if semana is None:
        return
    base = c.get("base_janela") or {}
    if base.get("fim") != fim or sessao < base.get("sessao", 0):
        c["base_janela"] = {"fim": fim, "sessao": sessao, "semana": semana}
        return
    ds, dw = sessao - base["sessao"], semana - base["semana"]
    if ds >= 0.4 and dw >= 0:
        obs = c.get("pp_janela_obs") or {}
        obs[fim] = round(dw / ds, 4)
        c["pp_janela_obs"] = dict(sorted(obs.items())[-8:])


def pp_janela(c=None):
    """Fração da semana que uma janela de 5 h inteira consome (mediana das medidas; PP_JANELA_PADRAO sem medida)."""
    c = c if c is not None else ler_cota()
    v = sorted(x for x in (c.get("pp_janela_obs") or {}).values() if 0.01 <= x <= 0.5)
    return (v[len(v) // 2], "medido") if v else (N.PP_JANELA_PADRAO, "estimado")


def janelas_noturnas_ate_reset(agora, c=None):
    """Quantas janelas de 5 h ainda cabem nas noites com rotina que começam depois de agora, até o reinício semanal
    (a da reta final vai até o reinício). Uma janela que começa até 45 min antes do fim da noite ainda é usada."""
    r = proximo_reset_semanal(agora, c)
    if not r:
        return None
    total, dia = 0, agora.date()
    while True:
        ini = datetime.combine(dia, N._hm(N.ROTINA_HORA))
        if ini >= r:
            break
        fim = datetime.combine(dia, N._hm(N.ROTINA_FIM))
        if fim <= ini:                           # só a noite que atravessa a meia-noite termina no dia seguinte
            fim += timedelta(days=1)             # (com a rotina às 00:00, cada noite era contada com 31 h)
        if ini <= inicio_reta_final(r) < fim or fim > r:
            fim = r
        rotina = dia.weekday() in N.ROTINA_DIAS and N.noite_de_expediente(dia)
        if ini > agora and (rotina or fim == r):      # 2026-11-27.6: só noite com rotina; a da reta final vale sempre
            h = (fim - ini).total_seconds() / 3600
            total += int(h // N.JANELA_CLAUDE_H) + (1 if h % N.JANELA_CLAUDE_H >= 0.75 else 0)
        dia += timedelta(days=1)
    return total


def piso_semana(agora=None, c=None):
    """Regra geral contra perda: o uso da semana que precisa estar feito AGORA para que as noites que faltam deem
    conta do resto. Abaixo dele o robô usa a cota em qualquer horário (recuperação). None sem dados."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    if CC.em_rodizio():                          # 2026-12-03.2 (dono): com várias contas as noites são divididas e
        return None                              # vão primeiro para a que vira antes; o piso de cada uma supunha todas
    n = janelas_noturnas_ate_reset(agora, c)     # as noites só para ela (conta3, a de virada mais longe, foi a 68 %)
    if n is None:
        return None
    return max(0.0, 1 - n * pp_janela(c)[0] * N.EFICIENCIA_NOITE)


def teto_efetivo(agora=None, c=None):
    """Teto do dia: o passo da semana (20/40/60/80%) ou, se for maior, o piso contra perda."""
    t, p = teto_semana(agora, c), piso_semana(agora, c)
    if t is None:
        return p
    return max(t, p) if p is not None else t


def _aplicar_leitura_no_dict(c, d, fonte, agora, conta=None, checar_pausa=True):
    """Aplica uma leitura de uso no dicionário de cota c (da conta ativa ou secundária). Devolve avisar (bool)."""
    em = agora.isoformat(timespec="seconds")
    if d.get("semana_reinicia"):
        r = datetime.fromisoformat(d["semana_reinicia"])
        c.update(reset_semanal=f"{DIAS_CURTOS[r.weekday()]} {r:%H:%M}", reset_fonte=fonte)
    if d.get("sessao_pct") is not None:
        pct = d["sessao_pct"]
        if d.get("sessao_reinicia"):
            fim = datetime.fromisoformat(d["sessao_reinicia"])
            ini = fim - timedelta(hours=N.JANELA_CLAUDE_H)
            c.update(inicio=ini.isoformat(timespec="minutes"), fim=fim.isoformat(timespec="minutes"), fonte=fonte)
            c["leituras_janela"] = (c.get("leituras_janela", []) + [
                {"em": em, "pct": pct, "fim": c["fim"], "uso_robo": round(uso_desde(ini, c), 4)}])[-12:]
            medir_pp_janela(c, fim.isoformat(timespec="minutes"), pct, d.get("semana_pct"))
            if pct >= 0.99:
                c.update(bloqueado_ate=fim.isoformat(timespec="minutes"), bloqueio="janela")
        elif pct == 0:
            for k in ("inicio", "fim", "fonte"):      # nenhuma sessão em curso
                c.pop(k, None)
        if c.get("bloqueio") == "janela" and pct < 0.95:
            c.pop("bloqueado_ate", None)
            c.pop("bloqueio", None)
    if d.get("semana_pct") is not None:
        pct = d["semana_pct"]
        if detectar_renovacao_semanal(c, pct, em, conta=conta):  # leituras da semana anterior não servem de medida
            c["leituras_semana"] = []
        ini = inicio_da_semana(agora, c)
        c["leituras_semana"] = (c.get("leituras_semana", []) + [
            {"em": em, "pct": pct, "uso_robo": round(uso_desde(ini, c), 4) if ini else 0}])[-60:]   # a semana toda
        if pct >= 0.99 and d.get("semana_reinicia"):
            c.update(bloqueado_ate=d["semana_reinicia"], bloqueio="semana")
        elif c.get("bloqueio") == "semana" and pct < 0.95:
            c.pop("bloqueado_ate", None)
            c.pop("bloqueio", None)
    avisar = False
    if checar_pausa and d.get("semana_pct") is not None and not controle_semanal(c):
        if c.get("semanal") != "pausa":
            c.update(semanal="pausa", semanal_desde=em)
            N.evento("cota", etapa="semanal_apareceu", conta=conta or CC.ativo(),
                     semana=d.get("semana_pct"), reinicia=d.get("semana_reinicia"))
        avisar = time.time() - c.get("semanal_avisado", 0) >= N.SEMANAL_LEMBRAR_H * 3600
        if avisar:
            c["semanal_avisado"] = time.time()
    return avisar


def _arq_cota_da_conta(pid):
    """Arquivo de cota de um perfil: ARQ_COTA para o ativo; PASTA_COTAS para os demais."""
    if pid == CC.ativo():
        return _arq_cota()
    i = CC.identidade(pid)
    if not i.get("email"):
        return None
    base = arq_cota_de({"email": i["email"], "org": i.get("org", ""), "plano": ""})
    pasta = _pasta_cotas()
    arqs = sorted(pasta.glob(base.stem + "*.json"), key=lambda f: f.stat().st_mtime) if pasta.exists() else []
    return arqs[-1] if arqs else base


def registrar_leitura_da_conta(pid, d, fonte="lida no Claude Code"):
    """2026-11-27.6 (Pedido 4): grava leitura no histórico da conta pid (ativa ou secundária em _cotas/)."""
    from jasei.ia import piloto

    if not piloto.ligado() and pid == CC.ativo():
        return registrar_leitura_plano(d, fonte=fonte)
    agora = datetime.now()
    with COTA_TRAVA:
        arq = _arq_cota_do_perfil(pid) if piloto.ligado() else _arq_cota_da_conta(pid)
        if not arq:
            return False
        try:
            c = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {}
        except Exception:
            c = {}
        _aplicar_leitura_no_dict(c, d, fonte, agora, conta=pid, checar_pausa=False)
        try:
            arq.parent.mkdir(parents=True, exist_ok=True)
            N._gravar_json_atomico(arq, c)
            return True
        except OSError:
            N.evento("erro", onde="registrar_leitura_da_conta", conta=pid, erro="falha_gravacao_cota")
            return False


def registrar_leitura_plano(d, fonte="lida no claude.ai"):
    """Grava uma leitura da página de uso: janela (fim e %), semana (% e reinício) e o bloqueio, se 100%."""
    from jasei.ia import piloto

    if piloto.ligado():
        return registrar_leitura_da_conta(CC.ativo(), d, fonte=fonte)
    agora = datetime.now()
    with COTA_TRAVA:
        c = ler_cota()
        avisar = _aplicar_leitura_no_dict(c, d, fonte, agora, conta=CC.ativo(), checar_pausa=True)
        gravou = gravar_cota(c)
    if avisar and gravou:
        avisar_limite_semanal(d, c)
    return gravou


def avisar_limite_semanal(d, c):
    """Aviso enfático ao administrador: o limite semanal apareceu e o robô está pausado até ele retomar."""
    pct, quando = d.get("semana_pct"), ""
    if d.get("semana_reinicia"):
        r = datetime.fromisoformat(d["semana_reinicia"])
        quando = f" · reinicia {NOMES_DIAS[r.weekday()]}, {r:%d/%m} às {r:%H:%M}"
    desde = datetime.fromisoformat(c["semanal_desde"]).strftime("%d/%m %H:%M") if c.get("semanal_desde") else "agora"
    N.enviar("⚠️ <b>Modo anterior: o Claude voltou a ter limite semanal</b>\n\n"
           f"A página de uso do claude.ai (conta do Já SEI!) mostra o limite semanal: <b>{pct * 100:.0f} % usado</b>{quando}.\n\n"
           f"🛑 <b>Perfil {N.esc(CC.nome(CC.ativo()))} pausado desde {desde} no modo anterior.</b>\n"
           "Veja as demais contas em /ia.\n\n"
           "Confira em claude.ai → Configurações → Uso. Ao retomar, o controle da semana volta a valer (teto do dia, "
           "reta final e reserva da manhã).\n"
           "Para retomar: toque em ▶️ Retomar abaixo ou mande <code>/cota retomar</code>."
           + (f"\n\n<i>Lembro de novo a cada {N.SEMANAL_LEMBRAR_H} h enquanto estiver pausado.</i>" if N.SEMANAL_LEMBRAR_H else ""),
           html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("▶️ Retomar", "go:semanal_retomar"), N.b("⚖️ Regras de uso", "go:cota")],
                                       [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]})


def retomar_semanal():
    """O administrador mandou retomar: liga o controle da semana e libera o Claude. Devolve o texto da resposta."""
    with COTA_TRAVA:
        c = ler_cota()
        if c.get("semanal") != "pausa":
            return "ℹ️ O uso do Claude não está pausado pelo limite semanal; nada a retomar."
        c["semanal"] = "ativo"
        for k in ("semanal_desde", "semanal_avisado"):
            c.pop(k, None)
        if not gravar_cota(c):
            return FALHA_GRAVACAO_COTA
    N.evento("cota", etapa="semanal_retomado")
    r = proximo_reset_semanal(None, c)
    return ("✅ <b>Uso do Claude retomado</b>, agora com o controle do limite semanal ligado"
            + (f" (reinicia {NOMES_DIAS[r.weekday()]} às {r:%H:%M})" if r else "") + ". Veja em 📊 Regras de uso.")


def uso_do_evento(ev):
    """rate_limit_event do stream-json do Claude Code → leitura no formato do sei_plano (None se não servir)."""
    janelas = ((ev or {}).get("rate_limit_info") or {}).get("unifiedWindows") or {}
    s, w = janelas.get("five_hour") or {}, janelas.get("seven_day") or {}
    if s.get("utilization") is None and w.get("utilization") is None:
        return None
    hora = lambda t: datetime.fromtimestamp(t).isoformat(timespec="minutes") if t else None   # noqa: E731
    return {"ok": True, "sessao_pct": s.get("utilization"), "sessao_reinicia": hora(s.get("resetsAt")),
            "semana_pct": w.get("utilization"), "semana_reinicia": hora(w.get("resetsAt")),
            "lido_em": datetime.now().isoformat(timespec="seconds")}


_SONDA_USO_TRAVA = threading.Lock()


def ler_uso_pelo_claude_code(env=None, *, conta=None):
    """Uso do plano pela própria conta do Claude Code (20/11/2026): uma chamada mínima em haiku devolve no
    stream-json o rate_limit_event com a janela de 5 h e a semana. Não usa o Chrome nem o login do claude.ai."""
    cmd = [AN.achar_claude(), "-p", "ok", "--model", "haiku", "--output-format", "stream-json", "--verbose",
           "--tools", "", "--max-turns", "1"] + N.CLAUDE_ENXUTO
    with _SONDA_USO_TRAVA:
        if N.KILL["ativo"]:
            return {"ok": False, "motivo": "robô interrompido"}
        # A sonda mínima precisa funcionar mesmo com um lote ativo para validar outra conta.
        inicio = time.monotonic()
        ambiente = env if env is not None else AN.ambiente_claude()
        pid = conta or getattr(AN.USO_MODELO, "conta", "")
        try:
            r = subprocess.run(cmd, cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=90,
                               env=ambiente)
        except subprocess.TimeoutExpired:
            N.evento("chamada_ia", finalidade="plano", chat=N.chat_de_ia(), conta=pid, modelo="haiku",
                     codigo=124, segundos=round(time.monotonic() - inicio))
            raise
        # 2026-12-06.8 (dono): conserva o custo e os tokens do resultado da sonda.
        _, custo = AN.resultado_claude(r.stdout or "")
        N.evento("chamada_ia", finalidade="plano", chat=N.chat_de_ia(), conta=pid, modelo="haiku",
                 codigo=r.returncode, consumo=custo, segundos=round(time.monotonic() - inicio), **AN.tokens_ultimos())
    for linha in r.stdout.splitlines():
        if '"rate_limit_event"' in linha:
            d = uso_do_evento(json.loads(linha))
            if d:
                return d
    return {"ok": False, "motivo": f"o Claude Code não informou o uso (código {r.returncode})"}


def ler_plano_auto(forcar=False, depois="", consumo=None):
    """Lê o uso do plano pelo Claude Code (ler_uso_pelo_claude_code) e grava a leitura. Devolve True se leu.
    depois: tipo da análise que acabou de terminar (vai para o log, para estudo do consumo)."""
    if not (N.PLANO_AUTO_MIN or forcar):
        return False
    if not PLANO_TRAVA.acquire(timeout=90):
        return False
    PLANO["rodando"] = True
    try:
        return _ler_plano_auto(depois, consumo)
    finally:
        PLANO["rodando"] = False
        PLANO_TRAVA.release()


def _ler_plano_auto(depois, consumo):
    from jasei.ia import piloto

    perfil = CC.ativo()                          # a conta pode trocar durante a leitura
    try:
        d = ler_uso_pelo_claude_code()
    except Exception as e:
        d = {"ok": False, "motivo": f"falha ao ler: {e}"[:160]}
    if CC.ativo() != perfil:
        N.evento("cota", etapa="leitura_descartada_troca_de_conta")
        return False
    if d.get("ocupado"):                         # Chrome com outra execução (código 6): tenta depois, sem alerta
        return False
    PLANO.update(ultima=datetime.now().strftime("%d/%m %H:%M"), ok=bool(d.get("ok")), motivo=d.get("motivo", ""), ts=time.time(),
                 dados={**{k: v for k, v in d.items() if k not in ("ok", "motivo")}, "conta": perfil})
    PLANO["dados"]["depois"] = depois
    N.evento("cota", etapa="leitura_auto", conta=perfil, ok=PLANO["ok"], motivo=PLANO["motivo"][:120],
             depois=depois, consumo=consumo, detalhado=True, sessao=d.get("sessao_pct"), semana=d.get("semana_pct"),
             sessao_reinicia=d.get("sessao_reinicia"), semana_reinicia=d.get("semana_reinicia"))
    if d.get("ok"):
        CC.guardar_uso(perfil, d)
        fonte = "lida no Claude Code"
        gravou = registrar_leitura_da_conta(perfil, d, fonte) if piloto.ligado() else registrar_leitura_plano(d, fonte=fonte)
        if gravou:
            return True
        PLANO.update(ok=False, motivo=FALHA_GRAVACAO_COTA)
        return False
    if not piloto.ligado():
        ADM.marcar_leitura(perfil, falhou=True)
    if d.get("desativada"):
        if PLANO["avisou"] != datetime.now().date().isoformat():
            PLANO["avisou"] = datetime.now().date().isoformat()
            N.enviar("⚠️ Não estou medindo o consumo do Claude: a página de uso do <b>claude.ai</b> mostra o aviso "
                   "\"Organização desativada\" e os percentuais estão parados. Confira a conta no claude.ai.", html=True,
                   chat=N.CHAT_ID)
        return False
    if d.get("outra_conta") and sair_do_claude():   # claude.ai na conta antiga: sai e entra na do Claude Code
        PLANO["motivo"] = f"o claude.ai não está logado (saí da conta {d['outra_conta']})"
    if d.get("verificacao") and PLANO.get("avisou_verif") != datetime.now().date().isoformat():
        PLANO["avisou_verif"] = datetime.now().date().isoformat()
        falha_login_claude(d)
    if "logado" in PLANO["motivo"]:
        if N.CLAUDE_LOGIN_AUTO and claude_email() and time.time() - PLANO.get("login_em", 0) > 6 * 3600:
            PLANO["login_em"] = time.time()
            entrar_no_claude(automatico=True)
            return False
        hoje = datetime.now().date().isoformat()
        if PLANO["avisou"] != hoje:
            PLANO["avisou"] = hoje
            N.enviar(f"⚠️ Não consegui ler o uso de {N.esc(CC.nome(perfil))} pelo <b>claude.ai</b>: falta entrar no navegador do SEI. "
                   "Toque em 🔑 Login no claude.ai.",
                   html=True, chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("🔑 Login no claude.ai", "go:claude_login")]]})
    return False


ARQ_CLAUDE = N.arquivo_privado("claude.json")


def claude_email():
    try:
        return json.loads(ARQ_CLAUDE.read_text(encoding="utf-8")).get("email", "")
    except Exception:
        return ""


# Trocar a conta (/login no Claude Code deste aparelho) não atrapalha o robô (20/10/2026): relogio_conta percebe a
# troca, guarda a cota da conta anterior em estado/_cotas/<e-mail>.json e põe no lugar a da nova (o que o robô
# aprendeu dela, ou do zero), ajusta o limite semanal ao plano e passa o leitor de uso (claude.ai no Chrome do
# robô) para a conta nova: sai da antiga e entra na nova, pedindo aqui o código do e-mail.
ARQ_CONTA = N.BASE / "estado" / "_conta_claude.json"
PASTA_COTAS = N.BASE / "estado" / "_cotas"
_ARQ_CONTA_INICIAL = ARQ_CONTA
_PASTA_COTAS_INICIAL = PASTA_COTAS
CONTA_CONFERIR_MIN = 30          # confere a conta de tempos em tempos, além de quando o login do Claude Code muda


def _arq_conta():
    return ARQ_CONTA if ARQ_CONTA != _ARQ_CONTA_INICIAL else (N.BASE / "estado" / "_conta_claude.json")


def _pasta_cotas():
    return PASTA_COTAS if PASTA_COTAS != _PASTA_COTAS_INICIAL else (N.BASE / "estado" / "_cotas")


def conta_logada():
    """{"email", "org", "plano"} da conta do Claude Code neste aparelho (claude auth status); None se deslogado."""
    claude = AN.achar_claude()
    if not claude:
        return None
    try:
        r = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=60, env=AN.ambiente_claude())
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        return None
    if not d.get("loggedIn"):
        return None
    if not d.get("email"):                       # login por token (conta 1): e-mail e organização ficam no .claude.json
        i = CC.identidade(CC.ativo())
        if not i.get("email"):
            return None
        d = {**d, "email": i["email"], "orgName": d.get("orgName") or i.get("org", "")}
    return {"email": d["email"].strip().lower(), "org": d.get("orgName") or "", "plano": d.get("subscriptionType") or ""}


def ler_conta():
    try:
        return json.loads(_arq_conta().read_text(encoding="utf-8"))
    except Exception:
        return {}


def limite_semanal():
    """2026-11-18.2: todo plano conta com limite semanal (o Team também tem). Antes o Team contava como "sem limite" e,
    na troca para uma conta Team nova, a primeira leitura com a semana pausava o Claude até o administrador retomar."""
    return N.LIMITE_SEMANAL if N.LIMITE_SEMANAL is not None else True


def rotulo_conta(c):
    plano = {"pro": "Pro", "max": "Max", "team": "Team", "enterprise": "Enterprise"}.get(c.get("plano", ""), c.get("plano", ""))
    return c.get("email", "?") + (f" ({plano})" if plano else "")


def arq_cota_de(conta):
    """Arquivo que guarda a cota de uma conta: uma por e-mail + organização + plano."""
    return _pasta_cotas() / (re.sub(r"[^\w@.+-]+", "_", "_".join(conta.get(k) or "" for k in ("email", "org", "plano"))) + ".json")


def conferir_conta(silencioso=False):
    """Se a conta do Claude Code mudou (e-mail, organização ou plano), troca a cota e o leitor de uso para a nova.
    Devolve True se trocou. silencioso=True suprime o aviso em tempo real no Telegram (trocas automáticas)."""
    with CC.TROCA:
        return _conferir_conta(silencioso)


def _conferir_conta(silencioso):
    from jasei.ia import piloto

    por_identidade = piloto.ligado()
    logada = conta_logada()
    if not logada:
        return False
    with COTA_TRAVA:
        c = ler_cota()
        troca = c.get(_TROCA_COTA)
        if troca:
            antes, nova, conhecida = troca["antes"], troca["nova"], troca["conhecida"]
        else:
            nova, antes = logada, ler_conta()
            if por_identidade and not isinstance(antes, dict):
                antes = {}
            if por_identidade and not antes.get("email"):
                # Na ausência do registro, o login ativo vincula o saldo legado.
                arqs = _arquivos_cota_identidade(nova)
                if c or arqs:
                    _arquivar_cota_piloto(nova)
                    c = _ler_cotas(arqs + [_arq_cota_da_identidade(nova)], datetime.now())
                    if not gravar_cota(c):
                        return False
            # O limite é da organização e do plano. Campo vazio na resposta não conta como troca.
            if antes.get("email") == nova["email"] and all(
                    not nova[k] or (antes.get(k) or nova[k]) == nova[k] for k in ("org", "plano")):
                if antes != nova:
                    N._gravar_json_atomico(_arq_conta(), {k: v or antes.get(k, "") for k, v in nova.items()})
                return False
            if antes.get("email"):
                pasta = _pasta_cotas()
                pasta.mkdir(parents=True, exist_ok=True)
                if por_identidade:
                    _arquivar_cota_piloto(antes)
                else:
                    N._gravar_json_atomico(arq_cota_de(antes), c)
                c, conhecida = {}, False
                alvo = arq_cota_de(nova)
                if not alvo.exists():
                    base_sem_plano = arq_cota_de({**nova, "plano": ""})
                    arqs = sorted(pasta.glob(base_sem_plano.stem + "*.json"), key=lambda f: f.stat().st_mtime)
                    if arqs:
                        alvo = arqs[-1]
                if por_identidade:
                    c = _ler_cotas(_arquivos_cota_identidade(nova), datetime.now())
                    conhecida = bool(c)
                else:
                    try:        # só a da mesma conta + organização + plano (ou histórico prévio da conta)
                        c, conhecida = json.loads(alvo.read_text(encoding="utf-8")), True
                    except Exception:
                        pass
                # A cota nova e o registro de retomada entram juntos. Uma falha posterior não rearquiva a cota.
                c[_TROCA_COTA] = {"antes": antes, "nova": nova, "conhecida": conhecida}
                if not gravar_cota(c):
                    return False
        _arq_conta().parent.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(_arq_conta(), nova)
        try:
            cfg = json.loads(ARQ_CLAUDE.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
        cfg["email"] = nova["email"]
        N._gravar_json_atomico(ARQ_CLAUDE, cfg)
        if not antes.get("email"):               # primeira vez: só anota a conta atual
            return False
        del c[_TROCA_COTA]
        N._gravar_json_atomico(_arq_cota(), c)
    PLANO.update(ok=None, dados={}, motivo="", ultima="", ts=0.0, avisou="", login_em=0)
    N.evento("conta_claude", antes=antes.get("email", ""), agora=nova["email"], plano=nova["plano"],
             conhecida=conhecida, silencioso=silencioso)
    if not silencioso:
        N.enviar(f"🔄 <b>Mudança no perfil Claude {N.esc(CC.nome(CC.ativo()))}</b>: {N.esc(rotulo_conta(antes))} → <b>{N.esc(rotulo_conta(nova))}</b>.\n"
                 f"• Guardei as medidas de uso da conta anterior; " + ("voltei ao que já sei desta conta." if conhecida else
                                                                     "esta conta é nova para mim: aprendo o consumo dela a partir de agora.")
                 + "\n• Limite semanal: " + ("controlado." if limite_semanal() else "não há nesta conta (só o limite de 5 h).")
                 + "\n• O uso da conta nova é lido pelo próprio Claude Code.", html=True, chat=N.CHAT_ID)
    threading.Thread(target=ler_plano_auto, kwargs={"forcar": True}, daemon=True).start()
    return True


def sair_do_claude():
    try:
        r = subprocess.run([N.PY, "sei_plano.py", "--sair"], cwd=N.BASE, capture_output=True, text=True, timeout=180)
        d = json.loads(next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), "{}"))
    except Exception as e:
        d = {"ok": False, "motivo": f"não consegui rodar a saída ({e})"[:160]}
    N.evento("cota", etapa="sair_claude", ok=bool(d.get("ok")), motivo=d.get("motivo", "")[:160])
    return bool(d.get("ok"))


def assinatura_login():
    """O que muda num /login ou /logout: a data das credenciais e o e-mail da conta no .claude.json.
    2026-10-24.5: o .claude.json é regravado a cada execução do Claude Code (do robô, do Clotildo, do terminal);
    pela data dele, o `claude auth status` (~1 s de CPU) rodava a cada minuto de atividade."""
    conta, cred = CC.arquivos_login(CC.ativo())
    try:
        email = (json.loads(conta.read_text(encoding="utf-8")).get("oauthAccount") or {}).get("emailAddress", "")
    except Exception:
        email = ""
    return (cred.stat().st_mtime if cred.exists() else 0, email)


def relogio_conta():
    """Confere a conta do Claude Code quando os arquivos de login mudam (/login, /logout) ou a cada
    CONTA_CONFERIR_MIN; `claude auth status` leva uns segundos, por isso não roda a todo minuto.
    Também aciona a releitura na virada de 5 h (Pedido 1), a escolha do dia (Pedido 7) e a troca automática."""
    from jasei.ia import piloto

    vistos, ultima = None, 0.0
    while True:
        if N.KILL["ativo"]:
            time.sleep(60)
            continue
        try:
            agora = assinatura_login()
            if agora != vistos or time.time() - ultima > CONTA_CONFERIR_MIN * 60:
                vistos, ultima = agora, time.time()
                conferir_conta()
            CC.virada_5h_relogio()
            CC.plano_dia_relogio()
            # 2026-12-09 (dono): com carrossel ligado o relógio não troca a conta global.
            if not piloto.ligado():
                CC.trocar_se_esgotada()
        except Exception as e:
            N.evento("erro", onde="relogio_conta", erro=repr(e)[:300])
        time.sleep(60)


def entrar_no_claude(automatico=False):
    """Login no claude.ai pelo Chrome do SEI (sei_plano.py --login). Por e-mail, o claude.ai manda um código e o
    robô pede a você aqui; pela conta Google, entra sozinho se o Google não pedir senha."""
    email = claude_email()
    if not email:
        N.ESPERAS[N.CHAT_ID] = {"acao": "claude_email", "extra": "", "ate": time.time() + 1800}
        N.enviar("🔑 Para entrar no claude.ai, mande aqui o <b>e-mail da conta do Claude</b> (a mesma do Claude Code).",
               html=True, chat=N.CHAT_ID)
        return
    try:
        r = subprocess.run([N.PY, "sei_plano.py", "--login", email, N.CLAUDE_LOGIN], cwd=N.BASE, capture_output=True,
                           text=True, timeout=180)
        linha = next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), "{}")
        d = json.loads(linha)
    except Exception as e:
        d = {"ok": False, "motivo": f"não consegui rodar o login ({e})"[:160]}
    N.evento("cota", etapa="login_claude", ok=bool(d.get("ok")), codigo=bool(d.get("codigo")), automatico=automatico,
           motivo=d.get("motivo", "")[:160])
    if d.get("ok"):
        N.enviar(f"🔑 {d.get('motivo', 'Entrei no claude.ai')}.", chat=N.CHAT_ID)
        N.em_thread(cmd_plano_agora)
    elif d.get("codigo"):
        N.ESPERAS[N.CHAT_ID] = {"acao": "claude_codigo", "extra": "", "ate": time.time() + 900}
        N.enviar(("🔑 O claude.ai saiu da conta no navegador do SEI e pedi um login novo. " if automatico else "🔑 ")
               + f"Mandei o pedido de login para <b>{N.sem_tags_h(email)}</b>: responda aqui com o <b>código</b> que chegou "
               "no e-mail (vale por alguns minutos).", html=True, chat=N.CHAT_ID)
    else:
        falha_login_claude(d)


def falha_login_claude(d):
    """Explica a falha e manda o print da tela do claude.ai (o robô não enxerga o Chrome em segundo plano)."""
    N.enviar(f"⚠️ Não consegui entrar no claude.ai: {N.sem_tags_h(d.get('motivo', '') or 'sem resposta')}.\n"
           "Se continuar, use 🔑 <b>Entrar pela tela</b>: o navegador do SEI abre em janela, você entra uma vez "
           "(prefira <b>Continuar com e-mail</b>; o Google costuma recusar login em navegador automatizado) e eu "
           "volto o navegador para segundo plano. O login fica guardado.", html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("🔄 Tentar de novo", "go:claude_login"), N.b("🔑 Entrar pela tela", "go:claude_deck")]]})
    if d.get("print") and Path(d["print"]).exists():
        N.ATUAL.chat = N.CHAT_ID
        N.enviar_arquivo(d["print"], "📎 Tela do claude.ai no navegador do SEI")


def login_claude_pelo_deck():
    """Chrome do SEI em janela + aba do claude.ai/login, para você entrar pela tela do computador do Já SEI! Depois: ✅ Já entrei."""
    if N.tarefa.ocupada() and N.tarefa.chrome:
        N.enviar(f"⏳ {N.MSG_NAVEGADOR_OCUPADO} Peça de novo quando ela terminar ({N.tarefa.nome}).")
        return
    if SC.modo_chrome() != "visivel":
        if not SC.trocar_modo_chrome("visivel"):
            return
        PLANO["voltar_oculto"] = True
    try:
        r = subprocess.run([N.PY, "sei_plano.py", "--abrir-login"], cwd=N.BASE, capture_output=True, text=True, timeout=90)
        d = json.loads(next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), "{}"))
    except Exception as e:
        d = {"ok": False, "motivo": str(e)[:120]}
    if not d.get("ok"):
        if "9222" in d.get("motivo", ""):
            volta = PLANO.pop("voltar_oculto", False)
            SC.reabrir_chrome_fechado("oculto" if volta else "")
            N.enviar("⚠️ A janela do navegador do SEI fechou logo depois de abrir. "
                   "No computador do Já SEI!, a janela visível precisa de monitor ligado e da área de trabalho aberta: "
                   "confira e toque de novo. Já reabri o navegador "
                   + ("em segundo plano" if volta else "no modo de antes") + " para seguir trabalhando.",
                   html=True, chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("🔑 Entrar pela tela", "go:claude_deck")]]})
            return
        N.enviar(f"⚠️ Não consegui abrir o claude.ai no navegador do SEI: {N.sem_tags(d.get('motivo', ''))}. Tente de novo em alguns minutos.")
        return
    N.enviar("🔑 Abri o <b>claude.ai</b> na janela do navegador do SEI. Entre com a conta do Claude Code "
           "(de preferência <b>Continuar com e-mail</b> e o código que chega no e-mail). Quando terminar, toque em "
           "<b>✅ Já entrei</b>.", html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("✅ Já entrei", "go:claude_pronto")]]})


def login_claude_pronto():
    ok = ler_plano_auto(forcar=True, depois="login")
    if not ok:
        N.enviar(f"⚠️ Ainda não consegui ler o limite de uso: {N.sem_tags(PLANO['motivo'])}. Termine o login na tela do computador do Já SEI! e toque em ✅ Já entrei.",
               chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("✅ Já entrei", "go:claude_pronto")]]})
        return
    N.enviar("✅ Login no claude.ai guardado.", chat=N.CHAT_ID)
    if PLANO.pop("voltar_oculto", False):
        SC.trocar_modo_chrome("oculto")
    cmd_plano_agora(msg_id=True)


def digitar_codigo_claude(codigo):
    try:
        r = subprocess.run([N.PY, "sei_plano.py", "--codigo"], cwd=N.BASE, capture_output=True, text=True,
                           input=codigo + "\n", timeout=120)
        d = json.loads(next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), "{}"))
    except Exception:
        d = {"ok": False, "motivo": "não consegui executar a confirmação do login"}
    N.evento("cota", etapa="login_claude_codigo", ok=bool(d.get("ok")), motivo=d.get("motivo", "")[:160])
    if d.get("ok"):
        N.enviar("🔑 Entrei no claude.ai. Lendo o limite de uso do Claude…", chat=N.CHAT_ID)
        cmd_plano_agora()
    else:
        falha_login_claude(d)


def texto_plano_agora():
    from jasei.ia import cotas, piloto

    d, ok = PLANO["dados"], PLANO["ok"]
    if not ok:
        return f"⚠️ Não consegui ler o limite de uso agora: {N.sem_tags(PLANO['motivo'] or 'sem resposta')}. Toque em 🔄 Ler de novo."
    def rein(k):
        try:
            t = datetime.fromisoformat(d[k])
            return f"{NOMES_DIAS[t.weekday()]}, {t:%d/%m}, às {t:%H:%M}" if t.date() != datetime.now().date() else f"às {t:%H:%M}"
        except Exception:
            return ""
    linhas = [f"📊 <b>Limite de uso do Claude agora</b> ({PLANO['ultima']})"]
    if d.get("sessao_pct") is not None:
        linhas.append(f"⏳ Limite de {N.JANELA_CLAUDE_H} h: <b>{d['sessao_pct'] * 100:.0f} %</b> usado"
                      + (f" · reinicia {rein('sessao_reinicia')}" if d.get("sessao_reinicia") else " · nenhum em curso"))
    if d.get("semana_pct") is not None:
        if piloto.ligado():
            agora = datetime.now()
            leitura = {"conta": d.get("conta"), "semana_vira": cotas._dt_valor(d.get("semana_reinicia"))}
            limites = cotas.tetos(leitura, agora, noite=cotas.noite(agora), interativo=False)
            teto, reta = limites["semana"], limites["reta"]
            rotulo_teto = "teto automático agora"
        else:
            teto, reta = teto_semana(), na_reta_final()
            rotulo_teto = "teto de hoje"
        linhas.append(f"📅 Limite semanal: <b>{d['semana_pct'] * 100:.0f} %</b> usado"
                      + (f" ({rotulo_teto} {teto * 100:.0f} %)" if teto is not None else "")
                      + (f" · reinicia {rein('semana_reinicia')}" if d.get("semana_reinicia") else ""))
        if reta:
            linhas.append("✅ Reta final da semana.")
    return "\n".join(linhas)


def linhas_leituras_plano(ev):
    """Tabela para estudo: cada leitura do claude.ai/Claude Code separada por conta, sem misturar deltas entre
    contas (2026-11-27.6, Pedido 4)."""
    le = [e for e in ev if e.get("tipo") == "cota" and e.get("etapa") == "leitura_auto"]
    if not le:
        return ["- nenhuma leitura (claude.ai logado no navegador do robô? PLANO_AUTO_MIN ligado?)"]
    por_conta = {}
    for e in le:
        por_conta.setdefault(e.get("conta") or "", []).append(e)
    chaves = sorted((k for k in por_conta if k), key=str) + ([""] if "" in por_conta else [])
    linhas = []
    for idx, conta in enumerate(chaves):
        if idx:
            linhas.append("")
        grupo = por_conta[conta]
        falhas = [e for e in grupo if not e.get("ok")]
        ok = [e for e in grupo if e.get("ok")]
        c = _cota_da_conta(conta) if conta else {}
        uso = c.get("uso", [])
        rotulo = CC.nome(conta) if conta else "Conta não identificada (eventos antigos)"
        linhas.append(f"### {rotulo}")
        linhas.append(f"- {len(ok)} leituras ok · {len(falhas)} falharam"
                      + (f" (última falha: {falhas[-1].get('motivo', '')})" if falhas else ""))
        if c:
            cap = capacidade_janela(c)
            tam, tam_fonte = tamanho_semana(c)
            ppj, ppj_fonte = pp_janela(c)
            cap_s = f"{cap:.2f} USD (1% ≈ {cap / 100:.3f} USD)" if cap else "?"
            tam_s = f"{tam:.2f} USD ({tam_fonte}; 1% ≈ {tam / 100:.3f} USD)" if tam else "?"
            linhas.append(f"- Calibração: janela 5 h = {cap_s} · semana = {tam_s} · 1 janela ≈ {ppj * 100:.1f} pp ({ppj_fonte})")
        linhas += ["", "| quando | depois de | sessão | semana | Δ semana | consumo do robô desde a anterior |",
                   "|---|---|---|---|---|---|"]
        ant = None
        for e in ok[-80:]:
            sem, ses = e.get("semana"), e.get("sessao")
            d_sem, gasto = "", ""
            if ant:
                gasto_v = sum(u[1] for u in uso if ant["t"] <= u[0] < e["t"])
                gasto = f"{gasto_v:.2f}" if gasto_v else "0"
                if sem is not None and ant.get("semana") is not None:
                    d_sem = f"{(sem - ant['semana']) * 100:+.1f} pp"
            linhas.append(f"| {e['t'][8:10]}/{e['t'][5:7]} {e['t'][11:16]} | {e.get('depois') or 'rotina'} | "
                          f"{'' if ses is None else f'{ses:.0%}'} | {'' if sem is None else f'{sem:.0%}'} | {d_sem} | {gasto} |")
            ant = e
        pares = [(a_, b_) for a_, b_ in zip(ok, ok[1:]) if a_.get("semana") is not None and b_.get("semana") is not None
                 and b_["semana"] > a_["semana"]]
        tot_pp = sum((b_["semana"] - a_["semana"]) * 100 for a_, b_ in pares)
        tot_g = sum(sum(u[1] for u in uso if a_["t"] <= u[0] < b_["t"]) for a_, b_ in pares)
        if tot_pp and tot_g:
            linhas += ["", f"- Estimativa ({rotulo}): 1% da semana ≈ {tot_g / tot_pp:.2f} de consumo do robô "
                           f"(semana inteira ≈ {tot_g / tot_pp * 100:.0f}); o seu uso fora do robô entra no Δ, então é um piso."]
    return linhas


def cmd_plano_agora(msg_id=None):
    """🧠 Limites do plano em tempo real (administrador): lê agora em claude.ai → Configurações → Uso."""
    if not msg_id:
        N.enviar("📊 Lendo o limite de uso no claude.ai…", chat=N.CHAT_ID)
    ler_plano_auto(forcar=True, depois="consulta")
    tela = PLANO["dados"].get("print")
    if not PLANO["ok"] and tela and Path(tela).exists() and not PLANO["dados"].get("verificacao"):
        N.ATUAL.chat = N.CHAT_ID
        N.enviar_arquivo(tela, "📎 Página de uso do claude.ai como eu a vi")
    N.enviar(texto_plano_agora(), html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("🔄 Atualizar", "go:plano"), N.b("⚖️ Regras de uso", "go:cota")],
                                       [N.b("🔑 Entrar no Claude", "go:claude_login"), N.b("🔑 Entrar pela tela", "go:claude_deck")],
                                       [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]})


def plano_atualizado(max_min=10):
    """Lê o plano agora se a última leitura tiver mais de max_min minutos e o Chrome estiver livre."""
    if not N.PLANO_AUTO_MIN or (N.tarefa.ocupada() and N.tarefa.chrome):
        return
    if plano_precisa_ler(max_min):
        ler_plano_auto()


def linha_leitura_plano():
    if not N.PLANO_AUTO_MIN:
        return "Leitura automática do limite: desligada (PLANO_AUTO_MIN = 0)."
    if not PLANO["ultima"]:
        return "Leitura automática do limite: ainda não feita."
    d = PLANO["dados"]
    if PLANO["ok"]:
        partes = [f"limite de 5 h {d['sessao_pct'] * 100:.0f} %" if d.get("sessao_pct") is not None else "",
                  f"semana {d['semana_pct'] * 100:.0f} %" if d.get("semana_pct") is not None else ""]
        return f"Lido no claude.ai às {PLANO['ultima']}: " + " · ".join(x for x in partes if x)
    return f"⚠️ A leitura automática falhou às {PLANO['ultima']}: {PLANO['motivo']}"


def _mil(n):
    return f"{n / 1e6:.1f} mi".replace(".", ",") if n >= 1e6 else f"{n / 1e3:.0f} mil"


def linhas_tokens(agora=None, horas=24):
    """🧮 Tokens por tipo de chamada nas últimas `horas` (eventos com tk_*, gravados desde 20/10/2026)."""
    agora = agora or datetime.now()
    corte = (agora - timedelta(hours=horas)).isoformat(timespec="seconds")
    grupos = {}
    try:
        with open(N.BASE / "logs" / "eventos.jsonl", encoding="utf-8") as f:
            linhas_log = f.readlines()[-6000:]
    except Exception:
        return []
    for l in linhas_log:
        try:
            ev = json.loads(l)
        except Exception:
            continue
        if ev.get("t", "") < corte or "tk_lido" not in ev:
            continue
        tipo = ev.get("chamada") or ev.get("tipo", "")
        if tipo.startswith("minuciosa"):
            tipo = "minuciosa"
        elif tipo == "cota":
            tipo = "abrir janela"
        chave = f"{tipo} ({ev['modelo']})" if ev.get("modelo") else tipo
        g = grupos.setdefault(chave, {"n": 0, "lido": 0, "novo": 0, "saida": 0})
        g["n"] += 1
        g["lido"] += ev.get("tk_lido") or 0
        g["novo"] += (ev.get("tk_gravado") or 0) + (ev.get("tk_entrada") or 0)
        g["saida"] += ev.get("tk_saida") or 0
    if not grupos:
        return []
    saida = ["", f"🧮 <b>Tokens nas últimas {horas} h</b> <i>(lido = contexto relido do cache, mais barato; novo = "
                 "contexto novo; saída = o que o Claude escreveu)</i>"]
    for chave, g in sorted(grupos.items(), key=lambda kv: -(kv[1]["lido"] / 10 + kv[1]["novo"] + kv[1]["saida"] * 5)):
        saida.append(f"• {N.esc(chave)}: {g['n']}× · {_mil(g['lido'])} lidos · {_mil(g['novo'])} novos · "
                     f"{_mil(g['saida'])} de saída")
    return saida


def cmd_cota(texto=""):
    """/cota · /cota 18:50 70% (leitura da sessão no claude.ai: reinicia às 18:50, 70% usada) · /cota semana 5%
    (leitura da semana) · /cota semana sab 13:00 (reinício semanal) · /cota limpar (esquece janela e bloqueio) ·
    /cota zerar (troca de conta ou de plano: apaga também as medidas) · /cota retomar (pausa do limite semanal)"""
    arg = texto.split(maxsplit=1)[1].strip().lower() if len(texto.split()) > 1 else ""
    agora = datetime.now()
    if arg in ("ler", "atualizar"):
        if N.tarefa.ocupada() and N.tarefa.chrome:
            N.enviar("⏳ O navegador do SEI está ocupado com outra tarefa. Leio o limite do Claude quando ela terminar.")
            return
        ler_plano_auto(forcar=True)
        arg = ""
    if arg in ("retomar", "continuar"):
        N.enviar(retomar_semanal(), html=True)
        return
    if arg in ("limpar", "apagar"):
        with COTA_TRAVA:
            c = ler_cota()
            for k in ("inicio", "fim", "fonte", "bloqueado_ate", "bloqueio", "aberta_em"):
                c.pop(k, None)
            gravou = gravar_cota(c)
        if not gravou:
            N.enviar(FALHA_GRAVACAO_COTA)
            return
        N.enviar("✅ Esqueci o limite de 5 h e o bloqueio anotados. As medidas de uso ficaram (para apagar tudo, "
               "como numa troca de conta: <code>/cota zerar</code>).", html=True)
        return
    if arg in ("zerar", "zerar tudo"):
        with COTA_TRAVA:
            gravou = gravar_cota({})
        if not gravou:
            N.enviar(FALHA_GRAVACAO_COTA)
            return
        N.enviar(f"✅ Limpei as medidas de {N.esc(CC.nome(CC.ativo()))} no controle anterior.\n"
               "Ajuda muito mandar as leituras do claude.ai → Configurações → Uso, ex.: <code>/cota 18:50 70%</code> "
               "e <code>/cota semana 5%</code>.", html=True)
        return
    m = re.fullmatch(r"semana\s+(\d{1,3})\s*%", arg)
    if m:
        pct = min(100, int(m.group(1))) / 100
        ini = inicio_da_semana(agora)
        with COTA_TRAVA:
            c = ler_cota()
            c["leituras_semana"] = (c.get("leituras_semana", []) + [{
                "em": agora.isoformat(timespec="seconds"), "pct": pct,
                "uso_robo": round(uso_desde(ini, c), 4) if ini else 0}])[-12:]
            gravou = gravar_cota(c)
        if not gravou:
            N.enviar(FALHA_GRAVACAO_COTA)
            return
    m = re.fullmatch(r"semana\s+(seg|ter|qua|qui|sex|s[aá]b|dom)\w*\s+(\d{1,2})[:h](\d{2})", arg)
    if m:
        if int(m.group(2)) > 23 or int(m.group(3)) > 59:
            N.enviar("❌ Não entendi o horário. Mande no formato: /cota semana qui 15:00")
            return
        valor = f"{m.group(1).replace('á', 'a')} {int(m.group(2)):02d}:{m.group(3)}"
        with COTA_TRAVA:
            c = ler_cota()
            c.update(reset_semanal=valor, reset_fonte="informado por você")
            gravou = gravar_cota(c)
        if not gravou:
            N.enviar(FALHA_GRAVACAO_COTA)
            return
    elif arg.startswith("semana") and not re.fullmatch(r"semana\s+(\d{1,3})\s*%", arg):
        N.enviar("ℹ️ Use /cota semana <dia> <hora> (reinício semanal) ou /cota semana <N>% (quanto já foi usado), como "
               "aparece em claude.ai → Configurações → Uso. Exemplos: /cota semana sab 13:00 · /cota semana 5%")
        return
    m = re.fullmatch(r"(\d{1,2})[:h](\d{2})(?:\s+(\d{1,3})\s*%)?", arg)
    if m:
        if int(m.group(1)) > 23 or int(m.group(2)) > 59:
            N.enviar("❌ Não entendi o horário. Mande no formato: /cota 18:50 70%")
            return
        fim = proxima(f"{int(m.group(1)):02d}:{m.group(2)}", agora)
        if fim - agora > timedelta(hours=N.JANELA_CLAUDE_H):
            N.enviar(f"❌ Esse horário está a mais de {N.JANELA_CLAUDE_H} h daqui. Mande o horário em que o limite de 5 h atual reinicia.")
            return
        with COTA_TRAVA:
            c = ler_cota()
            ini_j = fim - timedelta(hours=N.JANELA_CLAUDE_H)
            c.update(inicio=ini_j.isoformat(timespec="minutes"), fim=fim.isoformat(timespec="minutes"),
                     fonte="informada por você")
            if m.group(3):
                c["leituras_janela"] = (c.get("leituras_janela", []) + [{
                    "em": agora.isoformat(timespec="seconds"), "pct": min(100, int(m.group(3))) / 100,
                    "fim": c["fim"], "uso_robo": round(uso_desde(ini_j, c), 4)}])[-12:]
            gravou = gravar_cota(c)
        if not gravou:
            N.enviar(FALHA_GRAVACAO_COTA)
            return
    linhas = linhas_cota(agora)
    linhas.insert(1, linha_leitura_plano())
    linhas += linhas_tokens(agora)
    if N.COTA_ABRIR_JANELA_AS:
        linhas.append(f"🔑 Abertura antecipada do limite de 5 h: {N.COTA_ABRIR_JANELA_AS} (noites de rotina).")
    linhas += ["", "<i>Não vejo o que você usa no claude.ai ou no terminal (conta para os mesmos limites). "
               "Mande as leituras de claude.ai → Configurações → Uso quando quiser: <code>/cota 18:50 70%</code> = limite "
               "de 5 h reinicia às 18:50, 70 % usado · <code>/cota semana 5%</code> = semana 5 % usada · "
               "<code>/cota semana sab 13:00</code> = reinício semanal · <code>/cota limpar</code> esquece o limite de 5 h · "
               "<code>/cota zerar</code> limpa as medidas deste perfil · <code>/cota ler</code> lê agora no claude.ai.</i>"]
    N.enviar("\n".join(linhas), html=True)


def limite_do_plano(saida):
    t = (saida or "").lower()
    return "limit" in t and ("session" in t or "usage" in t or "hit your" in t or "reset" in t)


def erro_de_cota(saida):
    return "COTA_RESERVADA" in (saida or "") or limite_do_plano(saida)


def explicar_claude(codigo, saida):
    """Traduz a saída do Claude Code (o 'código 1' é só 'terminou com erro')."""
    if "TRAVADO:" in (saida or ""):
        return ("🛑 O administrador interrompeu o Já SEI! "
                "Peça de novo quando ele liberar.")
    admin = US.nivel_de(N.chat_atual()) == "admin"
    if not admin and erro_de_cota(saida):
        from jasei.ia import piloto

        if piloto.ligado() and limite_do_plano(saida):
            quando = quando_tentar(reset_da_mensagem(saida))
            return ("⏳ A IA que atendia este pedido chegou ao limite."
                    + (f"\nTente de novo em {quando}." if quando else ""))
        return aviso_limite_usuario()
    if "COTA_RESERVADA" in (saida or ""):
        return (f"⏳ <b>Claude não chamado</b>: {N.sem_tags_h(saida.split(':', 1)[1].strip())}. "
                "Fica para depois; peça de novo mais tarde.")
    t = (saida or "").lower()
    m = re.search(r"resets? (?:at )?([0-9:apm ]+)(?:\s*\(([^)]+)\))?", saida or "", re.I)
    if "limit" in t and ("session" in t or "usage" in t or "hit your" in t or "reached" in t):
        volta = reset_da_mensagem(saida)
        semanal = "week" in t or bool(volta and volta - datetime.now() > timedelta(hours=N.JANELA_CLAUDE_H, minutes=5))
        if volta:
            quando = (f"{NOMES_DIAS[volta.weekday()]} {volta:%d/%m} às {volta:%H:%M}" if volta.date() != datetime.now().date()
                      else f"às {volta:%H:%M}")
        else:
            quando = f"às {m.group(1).strip()}" if m else ""
        return (f"🛑 <b>O {'limite semanal' if semanal else 'limite de 5 h'} de uso do Claude acabou</b>"
                + (f": volta {quando}" if quando else "") + ". A leitura do SEI continua normal e fica salva; a análise "
                "fica para depois (a rotina da noite retoma sozinha).")
    if "log in" in t or "login" in t or "authenticat" in t or "not logged" in t or "/login" in t:
        return ("🔑 <b>O serviço de análise precisa entrar na conta.</b> Avise o administrador."
                + ("\n<code>claude</code> no terminal" if admin else ""))
    # 2026-12-06.4 (dono): um erro de comando ou recurso ausente não basta para avisar sobre o programa.
    if (("not found" in t and "claude" in t) or codigo == 127) and not AN.achar_claude():
        return AN.aviso_claude_indisponivel()
    if "overloaded" in t or "529" in t or "rate" in t:
        return ("⏳ O Claude está sobrecarregado." if admin else "⏳ O serviço está ocupado.") + " Tente de novo em alguns minutos."
    ult = [l for l in (saida or "").strip().splitlines() if l.strip()][-2:]
    return ("⚠️ <b>Não consegui concluir o pedido</b>\n"
            "Tente de novo em alguns minutos. Se o problema continuar, avise o administrador."
            + (f"\n<code>Código {codigo} {N.h_(' '.join(ult)[:200])}</code>" if admin else ""))


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.contas_claude as CC  # noqa: E402
