"""Registro de chamadas e estimativa de custo pelo uso observado."""

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from functools import lru_cache
import json
import datetime as _datetime_mod
import math
from pathlib import Path

from jasei import nucleo as N

_ECONOMICOS = frozenset({"haiku", "terra", "luna", "hydrogen"})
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

_MIN_AMOSTRAS = 3
_MAX_AMOSTRAS = 50
_MAX_BYTES_CAUDA = 2 * 1024 * 1024
_FOLGA = 1.25
_PISO = 0.01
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
    if isinstance(valor, _datetime_mod.datetime):   # 13/12/2026: o nome datetime pode estar trocado (relógio dos testes)
        return valor.replace(tzinfo=None)
    if isinstance(valor, str) and valor.strip():
        try:
            return datetime.fromisoformat(valor.strip()).replace(tzinfo=None)
        except ValueError:
            return None
    return None


def _eh_numero(valor) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool) and math.isfinite(valor)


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


_METADADOS_ATUAIS = ContextVar("ia_historico_metadados", default=None)


def _extrair_metadados(cfg):
    caps = dict(_CAPACIDADES_PADRAO)
    for conta, info in cfg.get("contas", {}).items():
        if isinstance(info, dict):
            cap = info.get("capacidade")
            if _eh_numero(cap) and cap > 0:
                caps[conta] = float(cap)
    fabricantes = {chave: info.get("fabricante") for chave, info in cfg.get("modelos", {}).items()
                   if isinstance(info, dict)}
    fabricantes_contas = {chave: info.get("fabricante") for chave, info in cfg.get("contas", {}).items()
                          if isinstance(info, dict)}
    return caps, fabricantes, fabricantes_contas


@contextmanager
def usar_metadados(cfg):
    """2026-12-22 (auditoria): reaproveita o catálogo já carregado na decisão, sem reler por oferta."""
    anterior = _METADADOS_ATUAIS.set(_extrair_metadados(cfg))
    try:
        yield
    finally:
        _METADADOS_ATUAIS.reset(anterior)


def _metadados_catalogo():
    atuais = _METADADOS_ATUAIS.get()
    if atuais is not None:
        return atuais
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
    return _extrair_metadados(cfg)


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


@lru_cache(maxsize=2)
def _ler_cauda(caminho, revisao):
    """Indexa por tarefa as medições no fim do JSONL, em ordem da mais recente."""
    from jasei.ia.catalogo import normalizar_tarefa

    _, _, _, tamanho = revisao
    with caminho.open("rb") as arq:
        inicio = max(0, tamanho - _MAX_BYTES_CAUDA)
        if inicio:
            arq.seek(inicio - 1)
            if arq.read(1) != b"\n":
                arq.readline(tamanho - inicio)
        dados = arq.read(max(0, tamanho - arq.tell()))

    por_tarefa = defaultdict(list)
    for linha in dados.splitlines():
        try:
            ev = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("resultado") != "ok" or ev.get("virada") or ev.get("concorrente"):
            continue
        t = _parse_dt(ev.get("t"))
        tarefa, modelo = ev.get("tarefa"), ev.get("modelo")
        if t is not None and isinstance(tarefa, str) and isinstance(modelo, str):
            por_tarefa[normalizar_tarefa(tarefa)].append((t, ev))
    for eventos in por_tarefa.values():
        eventos.reverse()  # preserva o último registro primeiro quando os horários são iguais
        eventos.sort(key=lambda item: item[0], reverse=True)
    return por_tarefa


def _amostras_recentes(tarefa, agora):
    caminho = _caminho_historico()
    try:
        stat = caminho.stat()
        eventos = _ler_cauda(caminho, (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)).get(tarefa, ())
    except OSError:
        return
    desde = agora - timedelta(days=JANELA_AMOSTRAS_DIAS)
    for t, ev in eventos:
        if t < desde:
            break
        if t <= agora:
            yield ev


def _deltas(ev, capacidade):
    antes, depois = ev.get("antes"), ev.get("depois")
    if not isinstance(antes, dict) or not isinstance(depois, dict):
        return
    for periodo in ("janela", "semana"):
        a, d = antes.get(periodo), depois.get(periodo)
        if _eh_numero(a) and _eh_numero(d) and d >= a:
            yield periodo, (d - a) * capacidade


def _percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    pos = p * (len(ordenados) - 1)
    inf = math.floor(pos)
    sup = math.ceil(pos)
    if inf == sup:
        return ordenados[inf]
    frac = pos - inf
    return ordenados[inf] + frac * (ordenados[sup] - ordenados[inf])


def custo_previsto(modelo: str, tarefa: str, conta: str, capacidade: float, *, agora=None, tamanho=None) -> dict[str, float]:
    """Estima o custo em fração da janela e da semana para a conta, capacidade e porte informados."""
    from jasei.ia.catalogo import normalizar_tarefa

    if not _eh_numero(capacidade) or capacidade <= 0:
        raise ValueError(f"capacidade inválida: {capacidade!r}")

    tarefa = normalizar_tarefa(tarefa)
    faixa = faixa_de_tamanho(tamanho)
    semente_j, semente_s = _semente_base(modelo, tarefa, faixa=faixa)
    caps, fabricantes, fabricantes_contas = _metadados_catalogo()
    fabricante = fabricantes.get(modelo) or fabricantes_contas.get(conta)

    # Em ordem de prioridade, mesmo modelo e faixa, mesmo modelo, mesmo fabricante.
    amostras = {"janela": ([], [], []), "semana": ([], [], [])}
    faltam = {(periodo, nivel) for periodo in amostras for nivel in (0, 1, 2)
              if (nivel != 0 or faixa is not None) and (nivel != 2 or fabricante)}
    mult = _MULT_FAIXA.get(faixa, 1)
    agora = _parse_dt(agora or datetime.now())
    for ev in _amostras_recentes(tarefa, agora):
        modelo_ev = ev["modelo"]
        conta_ev = ev.get("conta")
        if not isinstance(conta_ev, str):
            conta_ev = None
        fabricante_ev = ev.get("fabricante") or fabricantes.get(modelo_ev) or fabricantes_contas.get(conta_ev)
        faixa_ev = ev.get("faixa")
        if not isinstance(faixa_ev, str) or faixa_ev not in _MULT_FAIXA:
            faixa_ev = faixa_de_tamanho(ev.get("tamanho"))
        niveis = []
        if modelo_ev == modelo:
            if faixa is not None and faixa_ev == faixa:
                niveis.append(0)
            niveis.append(1)
        if fabricante and fabricante_ev == fabricante:
            niveis.append(2)
        if not niveis:
            continue

        cap_ev = ev.get("capacidade")
        if not (_eh_numero(cap_ev) and cap_ev > 0):
            cap_ev = caps.get(conta_ev, 1.0)
        escala = mult / _MULT_FAIXA.get(faixa_ev, 1)
        # O delta medido é uma fração da conta de origem. Converte para capacidade 1 antes de agregar.
        for periodo, delta in _deltas(ev, cap_ev):
            for nivel in niveis:
                grupo = amostras[periodo][nivel]
                if (periodo, nivel) in faltam:
                    grupo.append(delta if nivel == 0 else delta * escala)
                    if len(grupo) == _MAX_AMOSTRAS:
                        faltam.remove((periodo, nivel))
        if not faltam:
            break

    previsto = {}
    for periodo, semente in (("janela", semente_j), ("semana", semente_s)):
        grupos = amostras[periodo]
        grupo = next((g for g in grupos if len(g) >= _MIN_AMOSTRAS), None)
        custo = _percentil(grupo, 0.75) * _FOLGA if grupo is not None else semente
        if faixa in ("G", "GG") and len(grupos[0]) < _MIN_AMOSTRAS:
            # 13/12/2026 (Astra): com 1–2 medições da própria faixa, nunca prever abaixo da maior delas
            custo = max(custo, semente, max(grupos[0], default=0.0) * _FOLGA)
        previsto[periodo] = round(max(_PISO, custo / capacidade), 6)
    return previsto
