"""Política de admissão e telemetria de sombra. Frações de cota vão de 0 a 1.

Com contas fornecidas, decidir só usa o instantâneo recebido. Cada conta tem
os campos da leitura guardada (sessao/semana_pct e _reinicia, lido_em), mais
previsao por janela, limites opcionais, bloqueada_ate e reservado por janela.
Sem instantâneo, o adaptador lê somente o estado local já existente.
"""
import json
import math
import os
import sys
import threading
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from jasei import nucleo as N

LEITURA_MAX_MIN = 15
MARGEM_VELHA = 0.15
PISO_SEM_HISTORICO = {"sessao": 0.10, "semana": 0.05}
RECUSAS_REPETIDAS = 3
MAX_SEQUENCIAS = 4096
FUSO = ZoneInfo("America/Sao_Paulo")
JANELAS = ("sessao", "semana")
TRAVA = threading.Lock()
_RESERVAS = {}
_RECUSAS = OrderedDict()
_FALHAS = {}


def _hora(valor):
    if isinstance(valor, str):
        try:
            valor = datetime.fromisoformat(valor)
        except ValueError:
            return None
    if isinstance(valor, datetime) and valor.tzinfo is not None:
        return valor.astimezone(FUSO).replace(tzinfo=None)
    return valor


def _fracao(valor):
    return isinstance(valor, (int, float)) and math.isfinite(valor) and valor >= 0


def _estado(conta, previsto, agora):
    lido = _hora(conta.get("lido_em"))
    idade = round((agora - lido).total_seconds() / 60, 2) if lido else None
    velha = idade is None or not 0 <= (agora - lido).total_seconds() <= LEITURA_MAX_MIN * 60
    falhou = conta.get("falhou", False)
    margem = MARGEM_VELHA if velha or falhou else 0
    leitura = {j: conta.get(f"{j}_pct") for j in JANELAS}
    viradas = {j: _hora(conta.get(f"{j}_reinicia")) for j in JANELAS}
    previsao = conta.get("previsao", dict.fromkeys(JANELAS, previsto))
    limites = conta.get("limites", {})
    reservado = conta.get("reservado", {})
    problema = ("leitura_ausente" if not lido or any(not _fracao(v) or v > 1 for v in leitura.values())
                else "previsao_ausente" if any(not _fracao(previsao.get(j)) for j in JANELAS) else "")
    return {**conta, "idade": idade, "margem": margem, "problema": problema,
            "leitura": leitura, "viradas": viradas, "previsao": previsao,
            "limites": limites, "reservado": reservado, "bloqueada_ate": _hora(conta.get("bloqueada_ate")),
            "restricao_ate": _hora(conta.get("restricao_ate"))}


def _uso(conta, janela, quando, agora):
    vira = conta["viradas"][janela]
    # Uma virada futura serve para projetar a próxima tentativa. Depois de
    # uma virada já passada, uma leitura antiga não garante saldo inicial.
    zerou = vira and vira <= quando and (vira > agora or not conta["margem"])
    return (0 if zerou else conta["leitura"][janela]) + conta["margem"]


def _manha(quando):
    alvo = datetime.combine(quando.date(), N._hm(N.COTA_LIVRE_AS))
    if alvo <= quando:
        alvo += timedelta(days=1)
    tolerancia = timedelta(minutes=N.COTA_LIVRE_TOLERANCIA_MIN)
    return alvo + tolerancia if quando + timedelta(hours=N.JANELA_CLAUDE_H) > alvo + tolerancia else None


def _reservas_manha(estados, quando, agora):
    alvo = _manha(quando)
    if alvo is None:
        return [], None
    teto = 1 - N.COTA_LIVRE_FRACAO
    candidatas, acima_do_teto = [], []
    for pid, conta in estados.items():
        if not conta.get("reserva_manha") or conta["problema"] == "leitura_ausente":
            continue
        if conta["bloqueada_ate"] and conta["bloqueada_ate"] > alvo:
            continue
        restrita = conta["restricao_ate"] and conta["restricao_ate"] > alvo
        if restrita and conta.get("so_noite") and not N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, alvo):
            continue
        uso = _uso(conta, "sessao", alvo, agora) + conta["reservado"].get("sessao", 0)
        semana = _uso(conta, "semana", alvo, agora) + conta["reservado"].get("semana", 0)
        limite_semana = conta["limites"].get("semana", 1)
        if restrita:
            limite_semana = min(limite_semana, conta.get("limites_temporarios", {}).get("semana", 1))
        if semana < limite_semana:
            (candidatas if uso <= teto + 1e-9 else acima_do_teto).append((uso, pid))
    # Se a meta já foi comprometida, preserva o melhor saldo restante.
    return [pid for _, pid in sorted(candidatas or sorted(acima_do_teto)[:1])], alvo


def _protegida(reservas, candidata):
    # Se outra conta garante a manhã, a candidata pode usar a sua janela inteira.
    return next((pid for pid in reservas if pid != candidata), reservas[0] if reservas else None)


def _impedimento(pid, conta, quando, agora, protegida, alvo):
    if conta["problema"]:
        return conta["problema"]
    if conta["bloqueada_ate"] and conta["bloqueada_ate"] > quando:
        return "conta_bloqueada"
    restrita = conta["restricao_ate"] and conta["restricao_ate"] > quando
    if restrita and conta.get("so_noite") and not N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, quando):
        return "restricao_da_conta"
    for janela in JANELAS:
        gasto = conta["previsao"][janela] + conta["reservado"].get(janela, 0)
        teto = conta["limites"].get(janela, 1)
        if restrita:
            teto = min(teto, conta.get("limites_temporarios", {}).get(janela, 1))
        if _uso(conta, janela, quando, agora) + gasto > teto + 1e-9:
            return f"teto_{janela}"
        if janela == "sessao" and pid == protegida:
            vira = conta["viradas"][janela]
            if not vira or vira <= quando or vira > alvo:
                if _uso(conta, janela, quando, agora) + gasto > 1 - N.COTA_LIVRE_FRACAO + 1e-9:
                    return "reserva_manha"
    return ""


def decidir(tipo, previsto, agora=None, contas=None):
    """Calcula a primeira conta elegível ou a primeira virada em que a tarefa cabe.

    Em um instantâneo explícito, previsto representa uma fração para ambas as
    janelas, usada quando a conta não tem previsao própria. Fundo usa a conta
    marcada como ativa. A escolha desempata pela virada curta mais próxima.
    """
    agora = _hora(agora) or datetime.now()
    if contas is None:
        with TRAVA:
            contas = _contas(tipo, previsto, agora)
    estados = {pid: _estado(c, previsto, agora) for pid, c in contas.items() if c.get("ligada", True)}
    elegiveis = {pid: c for pid, c in estados.items()
                 if c.get("elegivel", True) and (tipo != "fundo" or c.get("ativa"))}
    reservas, alvo = _reservas_manha(estados, agora, agora)
    motivos = {pid: _impedimento(pid, c, agora, agora, _protegida(reservas, pid), alvo)
               for pid, c in elegiveis.items()}
    disponiveis = [pid for pid, motivo in motivos.items() if not motivo]
    conta = min(disponiveis, key=lambda pid: (
        elegiveis[pid]["viradas"]["sessao"] if (elegiveis[pid]["viradas"]["sessao"] or agora) > agora
        else datetime.max, pid), default=None)
    tentar = None
    if conta is None:
        eventos = sorted({vira for c in estados.values()
                          for vira in (*c["viradas"].values(), c["bloqueada_ate"], c["restricao_ate"])
                          if vira and vira > agora})
        for quando in eventos:
            reservas_futuras, alvo = _reservas_manha(estados, quando, agora)
            if any(not _impedimento(pid, c, quando, agora, _protegida(reservas_futuras, pid), alvo)
                   for pid, c in elegiveis.items()):
                tentar = quando.isoformat()
                break
    if conta:
        motivo = "cabe_com_margem" if elegiveis[conta]["margem"] else "cabe"
    else:
        impedimentos = set(motivos.values())
        motivo = next(iter(impedimentos)) if len(impedimentos) == 1 else (
            "sem_vaga" if impedimentos else "sem_conta_elegivel")
    return {"admite": conta is not None, "conta": conta, "motivo": motivo, "tentar_as": tentar,
            "idade_leitura_min": {pid: c["idade"] for pid, c in estados.items()},
            "margem": {pid: c["margem"] for pid, c in estados.items()},
            "falhas_leitura": [pid for pid, c in estados.items() if c.get("falhou")],
            "motivos_contas": motivos, "conta_reserva_manha": _protegida(reservas, conta)}


def _previsao_claude(cota, previsto, agora):
    from jasei import cota_claude as Q

    curta = Q.capacidade_janela(cota)
    semana, _ = Q.tamanho_semana(cota, agora)
    return {j: previsto / cap if cap and previsto and previsto > 0 else None
            for j, cap in zip(JANELAS, (curta, semana))}


def _contas(tipo, previsto, agora, elegiveis=None, fundo_ativo=None):
    from jasei import antigravity as AG, contas_claude as CC, cota_claude as Q

    registro = CC.ler()
    ativa = fundo_ativo or registro["ativo"]
    claude = {p["id"] for p in registro["perfis"]}
    usos = registro.get("uso") or {}
    if previsto is None:
        previsto = Q.custo_previsto("minuciosa" if tipo == "fundo" else tipo)
    cotas_agy = AG._cotas()
    contas = {}
    referencia = _previsao_claude(Q.ler_cota(), previsto, agora)
    for pid in sorted(claude | AG.CONTAS.keys()):
        if not CC.ligado(pid, registro):
            continue
        uso = usos.get(pid) or {}
        if pid in claude:
            identidade = CC.identidade(pid)
            if not identidade.get("email") and pid != ativa:
                continue
            if any((uso.get(k) or "") != (identidade.get(k) or "") for k in ("email", "org")):
                uso = {}
            cota = CC._cota_salva(pid)
            previsao = _previsao_claude(cota, previsto, agora)
            bloqueio = cota.get("bloqueado_ate")
            fonte = "historico_claude"
        else:
            if AG.eh_codex(pid):
                if (uso.get("email") or "") != AG.identidade(pid).get("email", ""):
                    uso = {}
            elif (uso.get("grupo") or "Gemini Models") != AG.grupo_uso(pid, registro):
                uso = {}
            # Os CLIs fora do Claude guardam percentuais, sem custo por tipo.
            previsao = {j: max(piso, referencia[j] or 0) for j, piso in PISO_SEM_HISTORICO.items()}
            bloqueio = cotas_agy.get(pid)
            fonte = "estimativa_sem_historico_proprio"
        r = (registro.get("restricoes") or {}).get(pid) or {}
        contas[pid] = {**uso, "ativa": pid == ativa, "reserva_manha": pid in claude,
                      "elegivel": elegiveis is None or pid in elegiveis, "previsao": previsao,
                      "fonte_previsao": fonte, "bloqueada_ate": bloqueio,
                      "restricao_ate": r.get("ate"), "so_noite": r.get("so_noite"),
                      "limites_temporarios": {j: r[f"{j}_max"] for j in JANELAS if r.get(f"{j}_max") is not None},
                      "falhou": bool(_FALHAS.get(pid) and (not uso.get("lido_em")
                                     or _FALHAS[pid] >= _hora(uso["lido_em"])))}
    for pid, previsao in _RESERVAS.values():
        if pid in contas:
            reservado = contas[pid].setdefault("reservado", {})
            for j in JANELAS:
                reservado[j] = reservado.get(j, 0) + previsao[j]
    return contas


def _piloto_ligado():
    # 2026-12-09 (dono): com o carrossel ligado, a sombra antiga não grava avaliações.
    try:
        from jasei.ia import piloto
        return bool(piloto.ligado())
    except Exception:
        return False


def marcar_leitura(conta, *, falhou):
    """Registra o resultado das leituras já feitas pelo robô."""
    if _piloto_ligado():
        return
    try:
        with TRAVA:
            if falhou:
                _FALHAS[conta] = datetime.now()
            else:
                _FALHAS.pop(conta, None)
    except Exception as erro:
        _erro("leitura", erro)


def _diario_ativo():
    # Os testes legados importam N.BASE da instalação, sem redirecioná-lo.
    return "unittest" not in sys.modules or N.BASE != Path.home() / "sei_coleta"


def _anexar(dados):
    pasta = N.BASE / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    linha = (json.dumps(dados, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    fd = os.open(pasta / "_admissao_sombra.jsonl", os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        if os.write(fd, linha) != len(linha):
            raise OSError("escrita incompleta da linha")
    finally:
        os.close(fd)


def _erro(origem, erro, dados=None):
    resumo = {"origem": origem, "erro": type(erro).__name__}
    try:
        if _diario_ativo():
            with TRAVA:
                _anexar({**(dados or {}), **resumo, "t": datetime.now().isoformat(timespec="seconds")})
    except Exception:
        try:
            N.evento("erro", onde="admissao_sombra", **resumo)
        except Exception:
            pass


def _registrar(origem, tipo, atual, conta, motivo, *, previsto=None, agora=None, processo=None,
               escopo=None, reservar=False, contar=True, fundo_ativo=None):
    if _piloto_ligado():
        return None
    dados = {"origem": origem, "tipo": tipo, "previsto": previsto, "processo": processo,
             "robo": {"admite": atual, "conta": conta, "motivo": motivo}}
    try:
        if not _diario_ativo():
            return None
        from jasei import contas_claude as CC, cota_claude as Q

        with TRAVA:
            agora = agora or datetime.now()
            dados["t"] = agora.isoformat(timespec="seconds")
            if previsto is None:
                previsto = Q.custo_previsto("minuciosa" if tipo == "fundo" else tipo)
            dados["previsto"] = previsto
            conta = CC.ativo() if conta == "claude" else conta
            dados["robo"]["conta"] = conta
            if escopo == "fixa":
                escopo = {conta}
            elif escopo in (None, "todas"):
                escopo = None
            else:
                escopo = {escopo, *(p["id"] for p in CC.ler()["perfis"])}
            contas = _contas(tipo, previsto, agora, escopo, fundo_ativo)
            regra = decidir(tipo, previsto, agora, contas)
            dados["regra"] = regra
            dados["previsoes"] = {pid: {"fracao": c["previsao"], "fonte": c["fonte_previsao"]}
                                  for pid, c in contas.items() if c["elegivel"]}
            chave = (tipo, processo)
            seguidas = 0 if regra["admite"] else _RECUSAS.get(chave, 0) + 1
            if contar:
                dados["recusas_seguidas"] = seguidas
                dados["sem_vaga_repetida"] = seguidas >= RECUSAS_REPETIDAS
            _anexar(dados)
            if contar:
                _RECUSAS.pop(chave, None)
                if seguidas:
                    _RECUSAS[chave] = seguidas
                if len(_RECUSAS) > MAX_SEQUENCIAS:
                    _RECUSAS.popitem(last=False)
            if reservar and atual and regra["admite"]:
                reserva = object()
                pid = regra["conta"]
                _RESERVAS[reserva] = (pid, contas[pid]["previsao"])
                return reserva
    except Exception as erro:
        _erro(origem, erro, dados)
    return None


def observar(*args, **kwargs):
    if _piloto_ligado():
        return
    _registrar(*args, **kwargs)


@contextmanager
def chamada(origem, tipo, conta, **kwargs):
    if _piloto_ligado():
        yield
        return
    reserva = _registrar(origem, tipo, True, conta, "", reservar=True, **kwargs)
    try:
        yield
    finally:
        if reserva is not None:
            try:
                with TRAVA:
                    _RESERVAS.pop(reserva, None)
            except Exception as erro:
                _erro(origem, erro)


def conta_ativa():
    """Captura a conta do fundo antes de o robô tentar uma troca."""
    try:
        from jasei import contas_claude as CC

        return CC.ativo()
    except Exception as erro:
        _erro("fundo_permite", erro)
        return None
