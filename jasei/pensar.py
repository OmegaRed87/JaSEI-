"""Entrada e histórico do Pensar junto por pessoa, processo e unidade."""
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
ESPERA_S = 1800
JUNTAR_S = 20

BUFFER: dict[int, list[str]] = {}
RODANDO: dict[int, bool] = {}
_temporizadores: dict[int, threading.Timer] = {}
_trava_buffer = threading.Lock()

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


def abrir(digitos: str, msg_id=None) -> None:
    _abrir(digitos, msg_id)


def recomecar(digitos: str) -> None:
    _abrir(digitos, recomecar=True)


def _abrir(digitos: str, msg_id=None, *, recomecar=False) -> None:
    if not digitos.isascii() or not digitos.isdigit():
        return
    chat = N.chat_atual()
    nivel = US.nivel_de(chat)
    if nivel not in ("admin", *US.TRABALHAM):
        US.avisar_bloqueio(f"pj:{digitos}")
        return
    unidade = sei_unidades.ativa()
    if nivel != "admin" and unidade not in US.unidades_do_chat(chat):
        N.enviar("🔒 O acesso à caixa deste processo mudou. Abra o cartão com o acesso atual.")
        return
    if not US.pode_ver_processo(chat, digitos):
        N.enviar(US.NEGADO_RESTRITO)
        return
    if recomecar:
        apagar(chat, digitos)
    turnos = carregar(chat, digitos)["turnos"]
    numero = N.modulo_resumo().formatar_numero(digitos)
    texto = (f"🤔 <b>Pensar junto</b> · {N.identificacao_processo(numero)}\n"
             "Escreva sua dúvida sobre este processo. Enquanto a conversa estiver aberta, suas mensagens vêm para cá.")
    linhas = [[N.b("🚪 Sair", f"pjs:{digitos}"), N.b("📄 Cartão", f"pc:{digitos}")]]
    if turnos:
        data = datetime.fromisoformat(turnos[0]["em"]).strftime("%d/%m")
        mensagens = N.plural(len(turnos), "mensagem", "mensagens")
        texto += f"\nContinuando a conversa de {data} ({mensagens})"
        linhas.append([N.b("🧹 Começar de novo", f"pjn:{digitos}")])
    with _trava_buffer:
        espera = N.ESPERAS.get(chat) or {}
        if recomecar or em_conversa(chat) != digitos or espera.get("unidade") != unidade:
            _limpar_buffer(chat)
            espera = {"acao": "pensar", "extra": digitos, "unidade": unidade}
        espera["ate"] = time.time() + ESPERA_S
        N.ESPERAS[chat] = espera
    botoes = {"inline_keyboard": linhas}
    if msg_id:
        N.editar(msg_id, texto, botoes=botoes)
    else:
        N.enviar(texto, html=True, botoes=botoes)


def sair(chat: int, aviso: str | None = None) -> None:
    with _trava_buffer:
        if (N.ESPERAS.get(chat) or {}).get("acao") != "pensar":
            return
        N.ESPERAS.pop(chat, None)
        _limpar_buffer(chat)
    if aviso:
        N.enviar(aviso, chat=chat)


def _limpar_buffer(chat: int) -> None:
    BUFFER.pop(chat, None)
    temporizador = _temporizadores.pop(chat, None)
    if temporizador is not None:
        temporizador.cancel()


def em_conversa(chat: int) -> str | None:
    espera = N.ESPERAS.get(chat) or {}
    if espera.get("acao") == "pensar" and time.time() <= espera["ate"]:
        return espera["extra"]
    return None


def receber(texto: str) -> None:
    chat = N.chat_atual()
    with _trava_buffer:
        if em_conversa(chat) is None:
            return
        N.ESPERAS[chat]["ate"] = time.time() + ESPERA_S
        if chat in BUFFER:
            BUFFER[chat].append(texto)
            return
        BUFFER[chat] = [texto]
        temporizador = threading.Timer(JUNTAR_S, lambda c: _disparar(c, temporizador), [chat])
        temporizador.daemon = True
        _temporizadores[chat] = temporizador
        temporizador.start()


def _disparar(chat: int, temporizador=None) -> None:
    with _trava_buffer:
        if temporizador is not None:
            if _temporizadores.get(chat) is not temporizador:
                return
            _temporizadores.pop(chat)
        if RODANDO.get(chat) or chat in _temporizadores or chat not in BUFFER:
            return
        digitos = em_conversa(chat)
        texto = "\n".join(BUFFER.pop(chat))
        if digitos is None:
            return
        espera = N.ESPERAS[chat]
        RODANDO[chat] = True

    chat_anterior = getattr(N.ATUAL, "chat", None)
    N.ATUAL.chat = chat
    try:
        with sei_unidades.usar(espera["unidade"]):
            nivel = US.nivel_de(chat)
            if nivel not in ("admin", *US.TRABALHAM) or (
                nivel != "admin" and espera["unidade"] not in US.unidades_do_chat(chat)
            ):
                aviso = "🔒 O acesso à caixa deste processo mudou. Abra o cartão com o acesso atual."
            elif not US.pode_ver_processo(chat, digitos):
                aviso = US.NEGADO_RESTRITO
            else:
                turno(chat, digitos, texto)
                return
            with _trava_buffer:
                if N.ESPERAS.get(chat) is espera:
                    N.ESPERAS.pop(chat)
                    _limpar_buffer(chat)
            N.enviar(aviso, chat=chat)
    finally:
        N.ATUAL.chat = chat_anterior
        with _trava_buffer:
            RODANDO.pop(chat, None)
            pronto = chat in BUFFER and chat not in _temporizadores
        if pronto:
            _disparar(chat)


def turno(chat: int, digitos: str, mensagem: str) -> None:
    """Ponto de entrada para a execução do turno na Task 5."""
    N.enviar("O Pensar junto ainda não pode responder. Tente novamente mais tarde.", chat=chat)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import jasei.nucleo as N  # noqa: E402
import jasei.pergunte as PG  # noqa: E402
import jasei.usuarios as US  # noqa: E402
