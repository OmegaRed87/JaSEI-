"""Registro de chamadas e estimativa de custo (P80 com fallback em semente)."""

from datetime import datetime, timedelta
import json
import math
from pathlib import Path

from jasei import nucleo as N

_ECONOMICOS = frozenset({"haiku", "terra", "luna", "hydrogen"})
_INTERMEDIARIOS = frozenset({"sonnet", "neon", "sol"})
_PONTA = frozenset({"opus", "carbon", "astra", "astra63"})   # 2026-12-11 (dono): astra63 = gpt-6.3-astra

_TAREFAS_ECONOMICAS_MIN = frozenset({"triagem", "contexto"})
_TAREFAS_PESADAS = frozenset({
    "minuciosa",
    "orcamento",
    "conferencia",
    "medicao",
    "revisao",
})

_CAPACIDADES_PADRAO = {
    "conta1": 1.0,
    "conta2": 1.0,
    "conta3": 0.5,
    "agy": 1.0,
    "agy2": 1.0,
    "codex": 0.5,
    "codex2": 1.0,
}

_MIN_AMOSTRAS_P80 = 5
_AMOSTRAS_SEM_TRAVA = 20
_MARGEM_TRAVA = 0.25
JANELA_AMOSTRAS_DIAS = 30
# 2026-12-09 (dono): multiplicadores de semente por porte (teto de 0,9 na janela) e faixas por arquivos/bytes.
_MULT_FAIXA = {"P": 1, "M": 2, "G": 4, "GG": 6}
_TETO_SEMENTE_JANELA = 0.9
_BYTES_P = 5 * 1024 * 1024
_BYTES_M = 25 * 1024 * 1024
_BYTES_G = 100 * 1024 * 1024


def _caminho_historico() -> Path:
    return N.BASE / "estado" / "gestao_ia_historico.jsonl"


def _parse_dt(valor) -> datetime | None:
    if isinstance(valor, datetime):
        return valor.replace(tzinfo=None)
    if isinstance(valor, str) and valor.strip():
        try:
            return datetime.fromisoformat(valor.strip()).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _eh_numero(valor) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool) and not math.isnan(valor)


def faixa_de_tamanho(tamanho) -> str | None:
    """2026-12-09 (dono): classifica o porte em P/M/G/GG por arquivos (ou bytes, se faltar); None sem porte."""
    if not isinstance(tamanho, dict):
        return None
    arquivos = tamanho.get("arquivos")
    total_bytes = tamanho.get("bytes")
    if _eh_numero(arquivos) and arquivos >= 0 and (arquivos > 0 or not (_eh_numero(total_bytes) and total_bytes > 0)):
        if arquivos <= 20:
            return "P"
        if arquivos <= 80:
            return "M"
        if arquivos <= 200:
            return "G"
        return "GG"
    if _eh_numero(total_bytes) and total_bytes >= 0:
        if total_bytes <= _BYTES_P:
            return "P"
        if total_bytes <= _BYTES_M:
            return "M"
        if total_bytes <= _BYTES_G:
            return "G"
        return "GG"
    return None


def registrar(evento: dict) -> None:
    """Anexa uma linha JSON ao histórico; falhas de disco viram apenas print."""
    from jasei.ia.catalogo import normalizar_tarefa

    try:
        registro = dict(evento)
        if "tarefa" in registro:
            registro["tarefa"] = normalizar_tarefa(registro["tarefa"])
        if not registro.get("t"):
            registro["t"] = datetime.now().replace(microsecond=0).isoformat()
        if "tamanho" in registro and "faixa" not in registro:
            registro["faixa"] = faixa_de_tamanho(registro.get("tamanho"))
        caminho = _caminho_historico()
        caminho.parent.mkdir(parents=True, exist_ok=True)
        linha = json.dumps(registro, ensure_ascii=False)
        with caminho.open("a", encoding="utf-8") as arq:
            arq.write(linha + "\n")
    except Exception as exc:
        print(f"[ia.historico] falha ao registrar evento: {exc}")


def ler(desde=None) -> list[dict]:
    """Lê os eventos do JSONL; opcionalmente filtra eventos a partir de ``desde``."""
    from jasei.ia.catalogo import normalizar_tarefa

    caminho = _caminho_historico()
    if not caminho.exists():
        return []
    limite = _parse_dt(desde) if desde is not None else None
    eventos = []
    try:
        with caminho.open("r", encoding="utf-8") as arq:
            for linha in arq:
                texto = linha.strip()
                if not texto:
                    continue
                try:
                    ev = json.loads(texto)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if limite is not None:
                    t_ev = _parse_dt(ev.get("t"))
                    if t_ev is None or t_ev < limite:
                        continue
                if "tarefa" in ev:
                    ev["tarefa"] = normalizar_tarefa(ev["tarefa"])
                eventos.append(ev)
    except OSError as exc:
        print(f"[ia.historico] falha ao ler histórico: {exc}")
        return []
    return eventos


def _capacidades_contas() -> dict[str, float]:
    caps = dict(_CAPACIDADES_PADRAO)
    cfg = {}
    try:
        from jasei.ia import catalogo  # import tardio para evitar acoplamento com Parte A

        cfg = catalogo.ler()
    except ImportError:
        arq = N.BASE / "estado" / "gestao_ia.json"
        if arq.exists():
            try:
                lido = json.loads(arq.read_text(encoding="utf-8"))
                if isinstance(lido, dict):
                    cfg = lido
            except (OSError, ValueError):
                cfg = {}
    for conta, info in cfg.get("contas", {}).items():
        if isinstance(info, dict):
            cap = info.get("capacidade")
            if _eh_numero(cap) and cap > 0:
                caps[conta] = float(cap)
    return caps


def _semente_base(modelo: str, tarefa: str, faixa: str | None = None) -> tuple[float, float]:
    """Retorna a semente (janela, semana) para capacidade 1.0, ajustada pelo porte."""
    if modelo in _ECONOMICOS:
        janela = 0.01 if tarefa in _TAREFAS_ECONOMICAS_MIN else 0.03
    elif modelo in _PONTA:
        janela = 0.19 if tarefa in _TAREFAS_PESADAS else 0.08
    else:
        janela = 0.10 if tarefa in _TAREFAS_PESADAS else 0.04
    semana = janela / 5.0
    mult = _MULT_FAIXA.get(faixa, 1)
    return min(_TETO_SEMENTE_JANELA, janela * mult), semana * mult


def _amostra_valida(ev: dict, modelo: str, tarefa: str, faixa: str | None = None) -> bool:
    if ev.get("modelo") != modelo or ev.get("tarefa") != tarefa:
        return False
    # 2026-12-09 (dono): virada e execução concorrente no mesmo grupo ficam fora do P80 individual.
    if ev.get("resultado") != "ok" or ev.get("virada") or ev.get("concorrente"):
        return False
    if faixa is not None:
        faixa_ev = ev.get("faixa") or faixa_de_tamanho(ev.get("tamanho"))
        if faixa_ev != faixa:
            return False
    antes = ev.get("antes")
    depois = ev.get("depois")
    if not isinstance(antes, dict) or not isinstance(depois, dict):
        return False
    aj, as_ = antes.get("janela"), antes.get("semana")
    dj, ds = depois.get("janela"), depois.get("semana")
    if not (_eh_numero(aj) and _eh_numero(as_) and _eh_numero(dj) and _eh_numero(ds)):
        return False
    # Se o uso diminuiu entre antes e depois, houve virada de janela nesse intervalo.
    return dj >= aj and ds >= as_


def _percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    pos = p * (len(ordenados) - 1)
    inf = math.floor(pos)
    sup = math.ceil(pos)
    if inf == sup:
        return ordenados[inf]
    frac = pos - inf
    return ordenados[inf] + frac * (ordenados[sup] - ordenados[inf])


def _estimar(amostras, semente):
    n = len(amostras)
    if n < _MIN_AMOSTRAS_P80:
        return semente
    previsto = _percentil(amostras, 0.80)
    if n < _AMOSTRAS_SEM_TRAVA:
        previsto = min(max(previsto, semente * (1.0 - _MARGEM_TRAVA)), semente * (1.0 + _MARGEM_TRAVA))
    return previsto


def custo_previsto(modelo: str, tarefa: str, conta: str, capacidade: float, *, agora=None, tamanho=None) -> dict[str, float]:
    """Estima o custo em fração da janela e da semana para a conta, capacidade e porte informados."""
    from jasei.ia.catalogo import normalizar_tarefa

    if not _eh_numero(capacidade) or capacidade <= 0:
        raise ValueError(f"capacidade inválida: {capacidade!r}")

    tarefa = normalizar_tarefa(tarefa)
    faixa = faixa_de_tamanho(tamanho)
    semente_j, semente_s = _semente_base(modelo, tarefa, faixa=faixa)
    caps = _capacidades_contas()

    deltas_j = []
    deltas_s = []
    # shortcut: relê o JSONL a cada previsão (só os últimos 30 dias); se pesar, guardar em memória por mtime.
    desde = (agora or datetime.now()) - timedelta(days=JANELA_AMOSTRAS_DIAS)
    for ev in ler(desde=desde):
        if not _amostra_valida(ev, modelo, tarefa, faixa=faixa):
            continue
        cap_ev = ev.get("capacidade")
        if not (_eh_numero(cap_ev) and cap_ev > 0):
            cap_ev = caps.get(ev.get("conta"), 1.0)
        # 2026-12-08 (dono): o painel pode arredondar o delta de um período a zero.
        # Aproveita o período medido e mantém a semente onde não há amostras positivas suficientes.
        janela = ev["depois"]["janela"] - ev["antes"]["janela"]
        semana = ev["depois"]["semana"] - ev["antes"]["semana"]
        if janela > 0:
            deltas_j.append(janela * cap_ev)
        if semana > 0:
            deltas_s.append(semana * cap_ev)

    return {
        "janela": round(_estimar(deltas_j, semente_j) / capacidade, 6),
        "semana": round(_estimar(deltas_s, semente_s) / capacidade, 6),
    }
