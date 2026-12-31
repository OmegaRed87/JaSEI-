"""jasei/cota_claude.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
import hashlib
import sei_tokens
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
    """Lê o saldo histórico usado na recuperação de bloqueios por identidade."""
    try:
        return json.loads(_arq_cota().read_text(encoding="utf-8"))
    except Exception:
        return {}


_TROCA_COTA = "_troca_conta"


FALHA_GRAVACAO_COTA = "⚠️ Falha ao gravar as regras de uso do Claude. Tente novamente."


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
def _acrescentar_consumo(c, agora, valor, tipo):
    corte = (agora - timedelta(days=8)).isoformat(timespec="seconds")
    uso = [u for u in c.get("uso", []) if u[0] >= corte]
    uso.append([agora.isoformat(timespec="seconds"), valor, tipo])
    c["uso"] = uso[-3000:]


def uso_desde(t0, c=None):
    c = c if c is not None else ler_cota()
    ini = t0.isoformat(timespec="seconds")
    return sum(u[1] for u in c.get("uso", []) if u[0] >= ini)


def capacidade_janela(c=None):
    """Quanto cabe numa janela de 5 h: pelo que o robô tinha gastado quando o limite bateu e pelas suas leituras
    (consumo do robô na janela ÷ percentual lido). Uso seu fora do robô faz a medida sair menor, nunca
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


def proximo_reset_semanal(agora=None, c=None):
    """Próximo reinício semanal informado pelo provedor para esta conta."""
    agora = agora or datetime.now()
    c = c if c is not None else ler_cota()
    txt = str(c.get("reset_semanal") or "").strip().lower().replace("á", "a").replace("ç", "c")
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


def limite_real_do_perfil(conta, agora=None):
    """Revalida os bloqueios do provedor e as restrições da conta antes do CLI."""
    from jasei.ia import catalogo, cotas, piloto

    agora = agora or datetime.now()
    cfg = catalogo.ler_piloto()
    com_login = piloto.contas_com_login(cfg)
    leituras = piloto.leituras_com_login(com_login, agora)
    membros = dict.fromkeys([conta, *cotas.membros_com_leitura(cfg, conta, leituras, "claude", "")])
    if CC.arq().exists():
        for membro in membros:
            motivo_r = CC.restricao(membro, agora)
            if motivo_r:                     # 2026-11-27.12: regra temporária da conta vale até para /profunda
                return False, motivo_r
    c = cota_por_identidade(conta, agora=agora, cfg=cfg, membros=membros)
    tipo = c.get("bloqueio")
    try:
        bloq = datetime.fromisoformat(c["bloqueado_ate"]) if c.get("bloqueado_ate") else None
    except Exception:
        bloq = None
    if not bloq or bloq <= agora:
        tipo, bloq = _limite_lido(agora, c)
    if not bloq or bloq <= agora:
        d_pl = _uso_do_perfil(conta, agora, cfg, membros=membros)
        for chave_p in ("semana", "sessao"):
            pct_p, quando_p = d_pl.get(f"{chave_p}_pct"), d_pl.get(f"{chave_p}_reinicia")
            try:
                ren_p = datetime.fromisoformat(quando_p) if quando_p else None
            except Exception:
                ren_p = None
            if pct_p is not None and pct_p >= 0.99 and (not ren_p or ren_p > agora):
                qual = "semanal" if chave_p == "semana" else "de 5 h"
                return False, f"o limite {qual} do Claude acabou" + (f" e volta às {ren_p:%H:%M}" if ren_p else "")
    if bloq and bloq > agora:
        quando = f"em {bloq:%d/%m} às {bloq:%H:%M}" if bloq.date() != agora.date() else f"às {bloq:%H:%M}"
        qual = "semanal" if tipo == "semana" else "de 5 h"
        return False, f"o limite {qual} do Claude acabou e volta {quando}"
    return True, ""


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
ROTULO_CHAMADA = {"minuciosa": "análise detalhada", "analise": "análise geral", "caixa": "análise da caixa",
                  "revisao": "revisão", "redacao": "redação", "documento": "documento",
                  "melhoria": "avaliação dos agentes", "dom": "Diário Oficial", "pergunta": "pergunta",
                  "janela": "abertura do limite de 5 h", "triagem": "análise geral", "conferencia": "conferência",
                  "outro": "outra chamada"}   # 1 emoji por linha: o do título
_TITULO_SEM_PROCESSO = {
    "dom": "📰 <b>Diário Oficial</b>",
    "pergunta": "💬 <b>Pergunta ao Já SEI!</b>",
    "melhoria": "🧭 <b>Avaliação dos agentes</b>",
    "janela": "🔑 <b>Abertura do limite de 5 h</b>",
    "caixa": "📥 <b>Análise da caixa</b>",
    "analise": "🧠 <b>Análise de processos</b>",
    "minuciosa": "🔬 <b>Análise detalhada</b>",
    "revisao": "🔎 <b>Revisão processual</b>",
    "redacao": "✍️ <b>Redação</b>",
    "documento": "📄 <b>Documento</b>",
    "outro": "🧠 <b>Chamada à IA</b>",
}


def _cota_da_conta(pid):
    return cota_por_identidade(pid) if pid else {}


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


def _fmt_tokens(n):
    """2026-11-27.6 (decisão 4): 'X mil tokens' abaixo de 1 milhão; '10,98 mi tokens' a partir de 1 milhão."""
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}".replace(".", ",") + " mi tokens"
    return f"{n / 1000:.0f} mil tokens"


def _contexto_chamada(tipo, quem):
    vaga = N.tarefa_atual()
    if vaga in N.pedidos_extras:
        return f"PEDIDO DE {(US.nome_de(quem) or 'USUÁRIO').upper()}"
    if vaga in N.minutas_extras or vaga is N.analise_de_fundo and vaga.grupo == "fundo":
        return "AUTOMÁTICA"
    if tipo == "dom":
        return "DIÁRIO OFICIAL"
    if tipo == "melhoria":
        return "AVALIAÇÃO DOS AGENTES"
    if (getattr(RT, "MINUC", None) or {}).get("ativa") and tipo == "minuciosa":
        return "APROFUNDAR TODAS"
    if (getattr(RT, "ROTINA", None) or {}).get("em_curso") and quem == N.CHAT_ID:
        return "ROTINA NOTURNA"
    if vaga in N.vagas_automaticas():
        return "AUTOMÁTICA"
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
    """'Gemini Neon (High)' → 'gemini-4-neon'; 'gpt-6.2-sol' fica igual (nome usado pelo tokscale)."""
    chave = "-".join(re.sub(r"\(.*?\)", "", str(modelo or "")).lower().split())
    return re.sub(r"^gemini-(?!\d)", "gemini-4-", chave)  # 18/12: o agy tirou o "4"; o tokscale segue com ele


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
    """2026-12-10 (dono, modelo do cartão; visual revisto com o Gemini Neon): duas linhas por IA usada,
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


def _do_que_se_trata(contexto, itens):
    """13/12/2026 (dono): uma linha dizendo do que se trata o cartão, para não ficar sem saber o motivo do uso."""
    tipos = list(dict.fromkeys(it.get("tipo") for it in itens))
    if contexto == "AUTOMÁTICA":
        if tipos == ["minuciosa"]:
            return "🔬 Análise detalhada automática (não é pedido de ninguém)"
        nomes = ", ".join(ROTULO_CHAMADA.get(t, t or "outra chamada") for t in tipos)
        return f"⚙️ Trabalho automático: {nomes} (não é pedido de ninguém)"
    if contexto == "ROTINA NOTURNA":
        nomes = ", ".join(ROTULO_CHAMADA.get(t, t or "outra chamada") for t in tipos)
        return f"🌙 Rotina da noite: {nomes}"
    if contexto == "APROFUNDAR TODAS":
        return "🔬 Análises detalhadas em sequência, a pedido do administrador"
    if contexto.startswith("PEDIDO DE"):
        nomes = ", ".join(ROTULO_CHAMADA.get(t, t or "outra chamada") for t in tipos)
        return f"🙋 Pedido no Telegram: {nomes}"
    return ""


def _montar_aviso_claude(contexto, dia, inicio_iso, itens, custo_por_conta, tk, agora):
    nome = {"DIÁRIO OFICIAL": "Diário Oficial"}.get(contexto) or (
        "Pedido de " + contexto[10:].title() if contexto.startswith("PEDIDO DE") else contexto.capitalize())
    titulo = f"📊 <b>Uso de IA · {N.esc(nome)} · {dia:%d/%m/%Y}</b>"
    linha = _do_que_se_trata(contexto, itens)
    topo = "\n".join([titulo, *([N.esc(linha)] if linha else []), *_bloco_ias(itens)])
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
    conta = perfil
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


def registrar_uso_claude(inicio_ts, saida="", limite=False, custo=None, tipo="outro", *, detalhado=False, perfil):
    """Registra consumo e bloqueios do Claude no histórico da identidade ofertada."""
    conta_alvo = perfil
    try:
        avisar_uso_claude(inicio_ts, tipo, custo, limite, perfil=conta_alvo)
    except Exception as e:
        print(f"(aviso de uso do Claude: {e})")
    agora = datetime.now()
    valor = None
    with COTA_TRAVA:
        try:
            arq = (_arq_cota_do_perfil(conta_alvo))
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
                if not c.get("reset_semanal"):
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
        try:
            arq.parent.mkdir(parents=True, exist_ok=True)
            N._gravar_json_atomico(arq, c)
        except OSError as erro:
            N.evento("erro", onde="registrar_uso_claude", conta=conta_alvo, etapa="gravar_cota", erro=type(erro).__name__)
            return
        if custo is not None:
            N.evento("cota", etapa="consumo", conta=conta_alvo, chamada=tipo, consumo=valor, detalhado=detalhado)


# --- minuciosas de fundo pelo teto diário da semana, nas viradas de janela e na reta final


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
        N.evento("cota", etapa="semana_renovou", conta=conta, inicio_real=cand["em"], pct=pct)
        return True
    c.pop("semana_renovou_candidata", None)
    if ant and max(ant) - pct >= QUEDA_SEMANA_PP:
        c["semana_renovou_candidata"] = {"em": em, "pct": pct}
    return False


def _medidas_semanais(c, agora=None):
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


def tamanho_semana(c=None, agora=None):
    """(tamanho estimado da semana, fonte). Medidas: o limite semanal batendo e as leituras do provedor,
    que dão um piso (consumo do robô ÷ % lido). Sem medida: estimativa pela janela de 5 h (cap / PP_JANELA_PADRAO)."""
    c = c if c is not None else ler_cota()
    pisos = [x for x in c.get("obs_semana", []) if x > 0][-4:] + _medidas_semanais(c, agora)
    if pisos:
        return max(pisos), "medido"
    cap = capacidade_janela(c)
    if cap and N.PP_JANELA_PADRAO:               # 2026-11-27.6: antes multiplicava por 4, inflando o % em ~3x
        return cap / N.PP_JANELA_PADRAO, "estimado pela janela"
    return None, ""


SUBIDA_MIN_SEMANA = 0.05        # a página arredonda o % a 1 pp: subida menor que 5 pp daria medida torta


def periodo_atual(agora=None):
    """'noturna' (ROTINA_HORA–ROTINA_FIM), 'diurna' (ROTINA_DIURNA_INICIO–ROTINA_DIURNA_FIM) ou 'geral' (fora das duas)."""
    agora = agora or datetime.now()
    if N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, agora) or AN.rotina_estendida(agora):
        return "noturna"
    if N.no_intervalo(N.ROTINA_DIURNA_INICIO, N.ROTINA_DIURNA_FIM, agora):
        return "diurna"
    return "geral"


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
            if quando else "Este pedido precisa esperar.\nTente de novo mais tarde.")


def aviso_limite_usuario(agora=None):
    return "⏳ " + aviso_pedido_ia()


PLANO_TRAVA = threading.Lock()
PLANO = {"ultima": "", "ok": None, "motivo": "", "dados": {}, "rodando": False, "avisou": "", "ts": 0.0}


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


def _aplicar_leitura_no_dict(c, d, fonte, agora, conta):
    """Atualiza os registros de uso e de bloqueio da conta lida."""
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

def registrar_leitura_da_conta(pid, d, fonte="lida no Claude Code"):
    """2026-11-27.6 (Pedido 4): grava leitura no histórico da conta pid (ativa ou secundária em _cotas/)."""
    agora = datetime.now()
    with COTA_TRAVA:
        arq = (_arq_cota_do_perfil(pid))
        if not arq:
            return False
        try:
            c = N.modulo_resumo().ler_json_objeto(arq, opcional=True)
        except (OSError, ValueError) as erro:
            N.evento("erro", onde="registrar_leitura_da_conta", conta=pid, etapa="ler_cota", erro=type(erro).__name__)
            return False
        _aplicar_leitura_no_dict(c, d, fonte, agora, conta=pid)
        try:
            arq.parent.mkdir(parents=True, exist_ok=True)
            N._gravar_json_atomico(arq, c)
            return True
        except OSError:
            N.evento("erro", onde="registrar_leitura_da_conta", conta=pid, erro="falha_gravacao_cota")
            return False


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
    from jasei.ia import saude

    cmd = [AN.achar_claude(), "-p", "ok", "--model", "haiku", "--output-format", "stream-json", "--verbose",
           "--tools", "", "--max-turns", "1"] + N.CLAUDE_ENXUTO
    with _SONDA_USO_TRAVA:
        if N.KILL["ativo"]:
            return {"ok": False, "motivo": "robô interrompido"}
        # A sonda mínima precisa funcionar mesmo com um lote ativo para validar outra conta.
        inicio = time.monotonic()
        if env is None and conta is None:
            return {"ok": False, "motivo": "informe o perfil da sonda"}
        ambiente = env if env is not None else AN.ambiente_claude(conta)
        pid = conta or ""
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
    if r.returncode and (motivo := saude.motivo_autenticacao(f"{r.stdout or ''}\n{r.stderr or ''}")):
        from jasei.antigravity import AcessoRevogado

        raise AcessoRevogado(motivo)
    for linha in r.stdout.splitlines():
        if '"rate_limit_event"' in linha:
            d = uso_do_evento(json.loads(linha))
            if d:
                return d
    return {"ok": False, "motivo": f"o Claude Code não informou o uso (código {r.returncode})"}


def ler_plano_auto(depois=""):
    """Lê a sessão do claude.ai e registra apenas se o login corresponde a um perfil."""
    if not PLANO_TRAVA.acquire(timeout=90):
        return False
    PLANO["rodando"] = True
    try:
        return _ler_plano_auto(depois)
    finally:
        PLANO["rodando"] = False
        PLANO_TRAVA.release()


def _ler_plano_auto(depois):
    email = claude_email().strip().lower()
    perfis = {}
    for p in CC.ler()["perfis"]:
        pid = p["id"]
        try:
            login = json.loads(CC.arquivos_login(pid)[0].read_text(encoding="utf-8"))
            conta = login.get("oauthAccount") or {}
            usuario = (conta.get("emailAddress") or "").strip().lower()
            org = conta.get("organizationUuid")
            if usuario and org and (not email or usuario == email):
                perfis.setdefault((usuario, org), pid)
        except (OSError, ValueError, AttributeError):
            continue
    perfil_sondado = next(iter(perfis.values())) if email and len(perfis) == 1 else None
    ambiente = CC.env_do_perfil(perfil_sondado, os.environ)
    if not perfil_sondado:
        ambiente["JASEI_ORG_DO_NAVEGADOR"] = "1"
    try:
        r = subprocess.run([N.PY, "sei_plano.py"], cwd=N.BASE, env=ambiente, capture_output=True,
                           text=True, timeout=180)
        d = json.loads(next((l for l in reversed(r.stdout.splitlines()) if l.startswith("{")), "{}"))
    except (OSError, ValueError, subprocess.TimeoutExpired) as erro:
        d = {"ok": False, "motivo": f"falha ao ler: {type(erro).__name__}"}
    perfil = perfis.get((d.get("conta"), d.get("organizacao")))
    if d.get("ok") and (not perfil or CC.identidade(perfil).get("email", "").strip().lower() != d.get("conta")):
        d = {"ok": False, "motivo": "o login do claude.ai precisa corresponder a um perfil cadastrado"}
    if d.get("ok"):
        if not d.get("lido_em"):
            d["lido_em"] = datetime.now().isoformat()
        if registrar_leitura_da_conta(perfil, d, "lida no claude.ai"):
            CC.guardar_uso(perfil, d)
        else:
            d = {**d, "ok": False, "motivo": FALHA_GRAVACAO_COTA}
    PLANO.update(ultima=datetime.now().strftime("%d/%m %H:%M"), ok=bool(d.get("ok")), motivo=d.get("motivo", ""),
                 dados={**d, "conta": perfil}, ts=time.time())
    N.evento("cota", etapa="leitura_auto", conta=perfil, ok=PLANO["ok"], motivo=PLANO["motivo"][:120],
             depois=depois, sessao=d.get("sessao_pct"), semana=d.get("semana_pct"),
             sessao_reinicia=d.get("sessao_reinicia"), semana_reinicia=d.get("semana_reinicia"))
    return PLANO["ok"]


ARQ_CLAUDE = N.arquivo_privado("claude.json")


def claude_email():
    try:
        return json.loads(ARQ_CLAUDE.read_text(encoding="utf-8")).get("email", "")
    except Exception:
        return ""


ARQ_CONTA = N.BASE / "estado" / "_conta_claude.json"
PASTA_COTAS = N.BASE / "estado" / "_cotas"
_ARQ_CONTA_INICIAL = ARQ_CONTA
_PASTA_COTAS_INICIAL = PASTA_COTAS


def _arq_conta():
    return ARQ_CONTA if ARQ_CONTA != _ARQ_CONTA_INICIAL else (N.BASE / "estado" / "_conta_claude.json")


def _pasta_cotas():
    return PASTA_COTAS if PASTA_COTAS != _PASTA_COTAS_INICIAL else (N.BASE / "estado" / "_cotas")


def ler_conta():
    try:
        return json.loads(_arq_conta().read_text(encoding="utf-8"))
    except Exception:
        return {}


def arq_cota_de(conta):
    """Arquivo que guarda a cota de uma conta: uma por e-mail + organização + plano."""
    return _pasta_cotas() / (re.sub(r"[^\w@.+-]+", "_", "_".join(conta.get(k) or "" for k in ("email", "org", "plano"))) + ".json")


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
    ok = ler_plano_auto(depois="login")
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
    from jasei.ia import cotas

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
    agora = datetime.now()
    leitura = {"conta": d.get("conta"), "semana_vira": cotas._dt_valor(d.get("semana_reinicia"))}
    limites = cotas.tetos(leitura, agora, noite=cotas.noite(agora), interativo=False)
    linhas.append(f"Tetos automáticos de {N.esc(CC.nome(d.get('conta')))} · 5 h {limites['janela']:.0%} · semana {limites['semana']:.1%}")
    if d.get("semana_pct") is not None:
        teto, reta = limites["semana"], limites["reta"]
        rotulo_teto = "teto automático agora"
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
        return ["- nenhuma leitura registrada para as contas"]
    por_conta = {}
    for e in le:
        por_conta.setdefault(e.get("conta") or "", []).append(e)
    chaves = sorted((k for k in por_conta if k), key=sei_tokens.ordem_conta) + ([""] if "" in por_conta else [])
    linhas = []
    for idx, conta in enumerate(chaves):
        if idx:
            linhas.append("")
        grupo = por_conta[conta]
        ok, falhas = [], []
        for e in grupo:
            externa = conta in AG.CONTAS and any(type(e.get(k)) in (int, float) for k in ("sessao", "semana"))
            (ok if e.get("ok", externa) else falhas).append(e)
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
    ler_plano_auto(depois="consulta")
    tela = PLANO["dados"].get("print")
    if not PLANO["ok"] and tela and Path(tela).exists() and not PLANO["dados"].get("verificacao"):
        N.ATUAL.chat = N.CHAT_ID
        N.enviar_arquivo(tela, "📎 Página de uso do claude.ai como eu a vi")
    N.enviar(texto_plano_agora(), html=True, chat=N.CHAT_ID,
           botoes={"inline_keyboard": [[N.b("🔄 Atualizar", "go:plano"), N.b("⚖️ Regras de uso", "go:cota")],
                                       [N.b("🔑 Entrar no Claude", "go:claude_login"), N.b("🔑 Entrar pela tela", "go:claude_deck")],
                                       [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]})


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
    from jasei import usuarios as US

    if US.nivel_de(N.chat_atual()) != "admin":
        US.avisar_bloqueio()
        return
    linhas = ["📊 <b>Tetos automáticos por conta</b>", *linhas_tetos_por_conta()]
    N.enviar("\n".join(linhas), html=True,
             botoes={"inline_keyboard": [[N.b("🎠 Gestão das IAs", "gia:ver")]]})


def linhas_tetos_por_conta(agora=None):
    from jasei.ia import admin, catalogo, cotas

    agora = agora or datetime.now()
    cfg = catalogo.ler_piloto()
    leituras = cotas.leituras(agora)
    return [linha for pid, dados in sorted(cfg["contas"].items(), key=lambda par: sei_tokens.ordem_conta(par[0]))
            for linha in admin._linha_conta(pid, dados, leituras.get(pid), agora)]


def linhas_uso_por_conta(agora=None, avisos=None):
    """24/12/2026 (dono): na Situação, o uso de cada conta ligada e quando cada limite vira. Com avisos(conta, dados, uso),
    a Gestão das IAs mostra também as desligadas e o que cada conta tem de diferente."""
    from jasei.ia import catalogo, cotas

    agora = agora or datetime.now()
    cfg, leituras, linhas = catalogo.ler_piloto(), cotas.leituras(agora), []
    for pid, dados in sorted(cfg["contas"].items(), key=lambda par: sei_tokens.ordem_conta(par[0])):
        if not dados.get("ligada") and not avisos:
            continue
        if linhas:
            linhas.append("")
        uso, nome = leituras.get(pid) or {}, N.esc(CC.nome(pid))
        extras = avisos(pid, dados, uso) if avisos else []
        janela, semana = uso.get("janela"), uso.get("semana")
        if janela is None or semana is None:
            linhas += [f"<b>{nome}</b>", "⚪ sem leitura do uso", *extras]
            continue
        em_5h, na_semana = (f"{'🔴' if p >= 90 else '🟡' if p >= 50 else '🟢'} {p}%"
                            for p in (round(janela * 100), round(semana * 100)))
        vira_5h, vira_semana = uso.get("janela_vira"), uso.get("semana_vira")
        linhas += [f"<b>{nome}</b>", f"{em_5h} 5 horas / {na_semana} semana",
                   f"🕒 {f'{vira_5h:%H:%M}' if vira_5h and vira_5h > agora else '--:--'} / "
                   f"{f'{vira_semana:%d/%m %H:%M}' if vira_semana else '--'}", *extras]
    return linhas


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
        if limite_do_plano(saida):
            quando = quando_tentar(reset_da_mensagem(saida))
            return ("⏳ A IA que atendia este pedido chegou ao limite."
                    + (f"\nTente de novo em {quando}." if quando else "\nTente de novo mais tarde."))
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
