"""Histórico do Pensar junto por pessoa, processo e unidade."""
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from textwrap import shorten

import sei_unidades


PASTA = "estado/pensar"
HIST_MAX = 12000
GUARDA_S = 7 * 86400

_trava_historico = threading.Lock()


def arquivo(chat: int, digitos: str) -> Path:
    return sei_unidades.raiz() / PASTA / f"{chat}_{digitos}.json"


def _carregar(caminho: Path) -> dict:
    try:
        hist = json.loads(caminho.read_text(encoding="utf-8"))
        ultimo = datetime.fromisoformat(hist["turnos"][-1]["em"])
        if time.time() - ultimo.timestamp() <= GUARDA_S:
            return hist
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        pass
    return {"turnos": [], "analise_mtime": None, "pontos": [], "resumo_antigo": ""}


def carregar(chat: int, digitos: str) -> dict:
    return _carregar(arquivo(chat, digitos))


def acrescentar(chat: int, digitos: str, quem: str, texto: str, ocultos: set[str]) -> None:
    if PG._cita_oculto(texto, ocultos):
        return
    caminho = arquivo(chat, digitos)
    with _trava_historico:
        hist = _carregar(caminho)
        hist["turnos"].append({"quem": quem, "texto": texto, "em": datetime.now().astimezone().isoformat()})
        N._gravar_json_atomico(caminho, hist)


def para_prompt(hist: dict, *, ocultos: set[str] | frozenset[str] = frozenset()) -> str:
    """Formata as trocas recentes com os ocultos atuais fornecidos pelo chamador."""
    turnos = [t for t in hist["turnos"] if not PG._cita_oculto(t["texto"], ocultos)]
    resumo = hist["resumo_antigo"]
    if PG._cita_oculto(resumo, ocultos):
        resumo = ""
    resumo = shorten(resumo, width=400, placeholder="…") if resumo else ""

    limite = HIST_MAX - (len(resumo) + 1 if resumo else 0)
    linhas = [f"{'Pessoa' if t['quem'] == 'pessoa' else 'Claude'}: {t['texto']}" for t in turnos]
    total = sum(len(linha) + 1 for linha in linhas) - 1
    if total > limite:
        limite = HIST_MAX - 401  # reserva uma linha para o resumo
        corte = 0
        while corte < len(linhas) - 1 and total > limite:
            total -= len(linhas[corte]) + 1
            corte += 1
        antigos = turnos[:corte] if total <= limite else turnos
        pergunta = next((t["texto"] for t in reversed(antigos) if t["quem"] == "pessoa"), "")
        trecho = shorten(pergunta, width=300, placeholder="…")
        resumo = f"Antes: a pessoa perguntou sobre {trecho}" if trecho else "Antes: houve trocas anteriores."
        linhas = linhas[corte:]
        limite = HIST_MAX - len(resumo) - 1
        if total > limite:
            linhas[0] = linhas[0][:limite - 1] + "…"

    hist["resumo_antigo"] = resumo
    return "\n".join(([resumo] if resumo else []) + linhas)


def apagar(chat: int, digitos: str) -> None:
    with _trava_historico:
        arquivo(chat, digitos).unlink(missing_ok=True)


def apagar_do_chat(chat: int) -> int:
    pasta = sei_unidades.raiz() / PASTA
    apagados = 0
    with _trava_historico:
        for caminho in pasta.glob(f"{chat}_*.json"):
            if caminho.stem.split("_", 1)[1].isdigit() and caminho.is_file():
                caminho.unlink()
                apagados += 1
    return apagados


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import jasei.nucleo as N  # noqa: E402
import jasei.pergunte as PG  # noqa: E402
