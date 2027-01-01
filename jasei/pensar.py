"""Entrada e histórico do Pensar junto por pessoa, processo e unidade."""
import json
import os
import re
import threading
import time
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from textwrap import shorten
from uuid import uuid4

import sei_unidades
from sei_texto import so_digitos
from sei_visibilidade import CAMPO_SERVIDORES_DONO


PASTA = "estado/pensar"
ARQ_PENDENTES = f"{PASTA}/_pendentes.json"
HIST_MAX = 12000
GUARDA_S = 7 * 86400
ESPERA_S = 300                   # 01/01/2027 (dono): a conversa fecha após 5 min sem mensagens
JUNTAR_S = 20
MARCA = "PONTO_CONTESTADO:"
ACESSO_CAIXA_MUDOU = "🔒 O acesso à caixa deste processo mudou. Abra o cartão com o acesso atual."

BUFFER: dict[int, list[str]] = {}
RODANDO: dict[int, bool] = {}
PARA_DOCUMENTO: dict[tuple[int, str], tuple[str, str]] = {}
_temporizadores: dict[int, threading.Timer] = {}
_trava_buffer = threading.Lock()
_fim_na_fila = ContextVar("fim_do_turno_na_fila", default=None)

_trava_historico = threading.Lock()
_trava_pendentes = threading.Lock()


def arquivo(chat: int, digitos: str) -> Path:
    return sei_unidades.raiz() / PASTA / f"{chat}_{digitos}.json"


def _ultima_atividade(hist: dict) -> float:
    quando = hist["turnos"][-1]["em"] if hist["turnos"] else hist["criado_em"]
    return datetime.fromisoformat(quando).timestamp()


def _carregar(caminho: Path) -> dict:
    try:
        hist = json.loads(caminho.read_text(encoding="utf-8"))
        if time.time() - _ultima_atividade(hist) <= GUARDA_S:
            return hist
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        pass
    return {"turnos": [], "analise_mtime": None, "pontos": [], "resumo_antigo": ""}


def carregar(chat: int, digitos: str) -> dict:
    return _carregar(arquivo(chat, digitos))


def resumo_para_documento(hist: dict, *, ocultos=frozenset()) -> str:
    """Extrai os pontos contestados e o começo das respostas para orientar a minuta."""
    pontos = [p["ponto"] for p in hist["pontos"] if not PG._cita_oculto(p["ponto"], ocultos)]
    respostas = [re.split(r"(?<=[.!?])\s+|\n", t["texto"].strip(), maxsplit=1)[0]
                 for t in hist["turnos"] if t["quem"] == "claude"
                 and not PG._cita_oculto(t["texto"], ocultos)]
    linhas = [shorten(texto, width=300, placeholder="…") for texto in pontos + respostas if texto.strip()]
    resumo = "\n".join(linhas)
    return resumo if len(resumo) <= 1500 else resumo[:1499].rstrip() + "…"


def levar_para_documento(digitos: str, msg_id=None) -> None:
    if not re.fullmatch(r"[0-9]{13,14}", digitos):
        return
    chat, unidade = N.chat_atual(), sei_unidades.ativa()
    if not US.permitido(US.nivel_de(chat), botao=f"px:{digitos}"):
        US.avisar_bloqueio(f"px:{digitos}")
        return
    aviso = _aviso_sem_acesso(chat, digitos, unidade)
    if aviso:
        N.enviar(aviso)
        return
    resumo = resumo_para_documento(carregar(chat, digitos), ocultos=PG.restritos_ocultos(chat, None))
    chave = chat, unidade
    if resumo:
        PARA_DOCUMENTO[chave] = (digitos, resumo)
    else:
        PARA_DOCUMENTO.pop(chave, None)
    RD.menu_produzir(digitos, None)       # revisor: em mensagem nova; msg_id é a resposta do Claude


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
    linhas = [f"{'Pessoa' if t['quem'] == 'pessoa' else 'Já SEI!'}: {t['texto']}" for t in turnos]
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


def marcar_ponto(chat: int, digitos: str, em: str, estado: str) -> None:
    _atualizar_ponto(chat, digitos, em, estado=estado)


def _atualizar_ponto(chat: int, digitos: str, em: str, **campos) -> None:
    caminho = arquivo(chat, digitos)
    with _trava_historico:
        hist = _carregar(caminho)
        for ponto in hist["pontos"]:
            if ponto.get("em") == em:
                ponto.update(campos)
        if hist["turnos"] or hist["pontos"]:
            N._gravar_json_atomico(caminho, hist)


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


def limpar_antigos() -> int:
    """Apaga históricos expirados na caixa padrão e nas demais caixas."""
    base = sei_unidades.raiz(sei_unidades.PADRAO)
    limite = time.time() - GUARDA_S
    apagados = 0
    pastas = [base / PASTA, *(base / "unidades").glob(f"*/{PASTA}")]
    with _trava_historico:
        for pasta in pastas:
            for caminho in pasta.glob("*.json"):
                if not re.fullmatch(r"-?[0-9]+_[0-9]+", caminho.stem):
                    continue
                try:
                    hist = json.loads(caminho.read_text(encoding="utf-8"))
                    ultimo = _ultima_atividade(hist)
                except (FileNotFoundError, ValueError, TypeError, KeyError, IndexError):
                    continue
                if ultimo < limite:
                    # 2026-12-06.8 (dono): mede históricos expirados.
                    N.apagar(caminho, "Históricos de Pensar junto expirados", missing_ok=True)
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
        N.enviar(ACESSO_CAIXA_MUDOU)
        return
    if not US.pode_ver_processo(chat, digitos):
        N.enviar(US.NEGADO_RESTRITO)
        return
    if recomecar:
        apagar(chat, digitos)
        # 2026-12-22 (auditoria): descarta pergunta guardada antes de recomeçar a conversa.
        caminho_pendentes = sei_unidades.raiz() / ARQ_PENDENTES
        with _trava_pendentes:
            pendentes = _ler_pendentes(caminho_pendentes)
            restantes = [
                p for p in pendentes
                if (p.get("chat"), p.get("digitos"), p.get("unidade", unidade)) != (chat, digitos, unidade)
            ]
            if len(restantes) != len(pendentes):
                N._gravar_json_atomico(caminho_pendentes, restantes)
    turnos = carregar(chat, digitos)["turnos"]
    numero = N.modulo_resumo().formatar_numero(digitos)
    texto = (f"💬 <b>Pensar junto</b> · {N.identificacao_processo(numero)}\n"
             "Escreva sua dúvida sobre este processo. Enquanto a conversa estiver aberta, suas mensagens vêm para cá. "
             f"Ela fecha sozinha após {ESPERA_S // 60} minutos sem mensagens.")
    linhas = [[N.b("✖️ Sair", f"pjs:{digitos}")]]
    if turnos:
        data = datetime.fromisoformat(turnos[0]["em"]).strftime("%d/%m")
        mensagens = N.plural(len(turnos), "mensagem", "mensagens")
        texto += f"\nContinuando a conversa de {data} ({mensagens})"
        linhas[0].append(N.b("🔄 Começar de novo", f"pjn:{digitos}"))
    linhas.append([N.b("◀️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    with _trava_buffer:
        espera = N.ESPERAS.get(chat) or {}
        if recomecar or em_conversa(chat) != digitos or espera.get("unidade") != unidade:
            _limpar_buffer(chat)
            espera = {"acao": "pensar", "extra": digitos, "unidade": unidade}
        espera["ate"] = _prazo(chat)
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


def _prazo(chat: int) -> float:
    """O prazo não corre enquanto o robô responde: a pergunta na fila seria descartada."""
    return float("inf") if RODANDO.get(chat) else time.time() + ESPERA_S


def fechar_paradas() -> None:
    fechadas = []
    with _trava_buffer:
        for chat, espera in list(N.ESPERAS.items()):
            if espera.get("acao") == "pensar" and time.time() > espera["ate"]:
                _limpar_buffer(chat)
                if N.ESPERAS.get(chat) is espera:        # outra pergunta pode ter entrado no lugar
                    N.ESPERAS.pop(chat, None)
                    fechadas.append((chat, espera))
    chat_anterior = getattr(N.ATUAL, "chat", None)
    for chat, espera in fechadas:
        digitos = espera["extra"]
        N.ATUAL.chat = chat                  # a pessoa está usando o robô: o aviso não espera o bom dia
        try:
            with sei_unidades.usar(espera["unidade"]):
                if not _tem_acesso(chat, digitos, espera["unidade"]):
                    continue
                N.enviar(f"💬 Fechei a conversa sobre {N.modulo_resumo().formatar_numero(digitos)} após "
                         f"{ESPERA_S // 60} minutos sem mensagens. O histórico fica guardado por até 7 dias.",
                         chat=chat, botoes=_botao_voltar(digitos))
        finally:
            N.ATUAL.chat = chat_anterior


def _botao_voltar(digitos: str) -> dict:
    return {"inline_keyboard": [[N.b("💬 Voltar à conversa", f"pj:{digitos}:{sei_unidades.ativa()}")]]}


def laco_fechar() -> None:
    while True:
        try:
            fechar_paradas()
        except Exception as erro:
            N.evento("erro", onde="fechar Pensar junto", erro=repr(erro)[:300])
        time.sleep(15)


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
        N.ESPERAS[chat]["ate"] = _prazo(chat)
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
        espera["ate"] = _prazo(chat)

    chat_anterior = getattr(N.ATUAL, "chat", None)
    admin_anterior = N.pedido_do_admin()
    N.ATUAL.chat = chat
    N.ATUAL.pedido_admin = chat == N.CHAT_ID      # 2026-12-01.5: conversa do administrador ignora as travas do plano
    contexto = _fim_na_fila.set(lambda: _fim_do_turno_na_fila(chat, digitos, espera, unidade=espera["unidade"]))
    enfileirado = False
    try:
        with sei_unidades.usar(espera["unidade"]):
            aviso = _aviso_sem_acesso(chat, digitos, espera["unidade"])
            if not aviso:
                enfileirado = turno(chat, digitos, texto) is FP.ENFILEIRADO
                return
            _encerrar_sem_acesso(chat, digitos, espera)
            N.enviar(aviso, chat=chat)
    finally:
        _fim_na_fila.reset(contexto)
        N.ATUAL.chat = chat_anterior
        N.ATUAL.pedido_admin = admin_anterior
        if not enfileirado:
            _fim_do_turno(chat)


def _fim_do_turno(chat: int) -> None:
    with _trava_buffer:
        RODANDO.pop(chat, None)
        espera = N.ESPERAS.get(chat) or {}
        if espera.get("acao") == "pensar" and espera["ate"] == float("inf"):
            espera["ate"] = _prazo(chat)     # os 5 min contam a partir da resposta
    _disparar(chat)


def _fim_do_turno_na_fila(chat: int, digitos: str, espera: dict | None, *, unidade: str) -> None:
    try:
        with sei_unidades.usar(unidade):
            if not _tem_acesso(chat, digitos, unidade):
                _encerrar_sem_acesso(chat, digitos, espera)
                caminho = sei_unidades.raiz() / ARQ_PENDENTES
                with _trava_pendentes:
                    pendente = _achar_pendente(_ler_pendentes(caminho), chat, digitos)
                if pendente:
                    _remover_pendente(caminho, pendente)
    finally:
        _fim_do_turno(chat)


def _tem_acesso(chat: int, digitos: str, unidade: str) -> bool:
    return _aviso_sem_acesso(chat, digitos, unidade) is None


def _aviso_sem_acesso(chat: int, digitos: str, unidade: str) -> str | None:
    nivel = US.nivel_de(chat)
    if nivel not in ("admin", *US.TRABALHAM) or (
        nivel != "admin" and unidade not in US.unidades_do_chat(chat)
    ):
        return ACESSO_CAIXA_MUDOU
    if not US.pode_ver_processo(chat, digitos):
        return US.NEGADO_RESTRITO
    return None


def _encerrar_sem_acesso(chat: int, digitos: str, espera: dict | None) -> None:
    apagar(chat, digitos)
    with _trava_buffer:
        if espera is not None and N.ESPERAS.get(chat) is espera:
            N.ESPERAS.pop(chat)
            _limpar_buffer(chat)


def montar_instrucao(numero: str, pasta_proc: Path | None, analise: dict, resumo: str,
                     hist_txt: str, mensagem: str) -> str:
    fixa = (Path(__file__).resolve().parents[1] / ".claude/commands/pensar-junto.md").read_text(encoding="utf-8")
    return (
        f"{fixa.rstrip()}\n\n"
        f"Processo: {numero}\nPasta do processo: {pasta_proc or 'indisponível'}\n"
        f"Normas: {(N.BASE / 'normas').resolve()}\n"
        f"Regra de competências (o arquivo fica fora da sua pasta; o texto vai aqui):\n{_regra_competencias()}\n\n"
        f"Resumo do processo:\n{resumo}\n\n"
        f"Análise atual:\n{json.dumps(analise, ensure_ascii=False)}\n\n"
        f"Histórico da conversa:\n{hist_txt}\n\n"
        f"Última mensagem da pessoa:\n{mensagem}"
    )


def _regra_competencias() -> str:
    """Revisor: no turno o Claude só lê a pasta da consulta e normas/, então a regra vai no texto."""
    try:
        return (Path(__file__).resolve().parents[1] / ".claude/regras/rede_competencias.md").read_text(encoding="utf-8").strip()
    except OSError:
        return "Grep no Regimento completo (normas/regimento/regimento_completo.txt) pelas palavras do ato; nunca chute a unidade."


def separar_ponto(resposta: str) -> tuple[str, str | None]:
    linhas = resposta.strip().splitlines()
    ponto = None
    if linhas and linhas[-1].lstrip().startswith(MARCA):
        ponto = linhas[-1].lstrip()[len(MARCA):].strip() or None
    texto = "\n".join(linha for linha in linhas if not linha.lstrip().startswith(MARCA))
    return texto.strip(), ponto


def _filtrar_parcial(texto: str) -> str:
    anterior, quebra, ultima = texto.rpartition("\n")
    if MARCA.startswith(ultima.lstrip()):
        texto = anterior if quebra else ""
    return separar_ponto(texto)[0]


def _ler_analise(pasta: Path) -> tuple[dict, float | None]:
    try:
        with (pasta / "analise.json").open(encoding="utf-8") as arq:
            analise = json.load(arq)
            mtime = os.fstat(arq.fileno()).st_mtime
        if isinstance(analise, dict):
            analise.pop(CAMPO_SERVIDORES_DONO, None)
            return analise, mtime
    except (OSError, ValueError):
        pass
    return {}, None


def _carregar_para_turno(chat: int, digitos: str) -> dict:
    caminho = arquivo(chat, digitos)
    with _trava_historico:
        hist = _carregar(caminho)
        if "geracao" not in hist:
            hist["geracao"] = uuid4().hex
            hist["criado_em"] = datetime.now().astimezone().isoformat()
            N._gravar_json_atomico(caminho, hist)
        return hist


def _gravar_turno(chat, digitos, mensagem, resposta, ponto, mtime, hist_inicial, ocultos):
    caminho = arquivo(chat, digitos)
    agora = datetime.now().astimezone().isoformat()
    with _trava_historico:
        hist = _carregar(caminho)
        if hist.get("geracao") != hist_inicial["geracao"]:
            return
        for quem, texto in (("pessoa", mensagem), ("claude", resposta)):
            if not PG._cita_oculto(texto, ocultos):
                hist["turnos"].append({"quem": quem, "texto": texto, "em": agora})
        if ponto:
            hist["pontos"].append({"ponto": ponto, "em": agora, "estado": "aberto"})
        hist["analise_mtime"] = mtime
        hist["resumo_antigo"] = hist_inicial["resumo_antigo"]
        N._gravar_json_atomico(caminho, hist)


def _ler_pendentes(caminho: Path) -> list:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _achar_pendente(pendentes: list, chat: int, digitos: str) -> dict | None:
    return next((p for p in pendentes if (p["chat"], p["digitos"]) == (chat, digitos)), None)


def guardar_pendente(chat: int, digitos: str, texto: str, *, em_espera=False, avisar=True, espera_ate=None) -> None:
    agora = datetime.now()
    caminho = sei_unidades.raiz() / ARQ_PENDENTES
    with _trava_pendentes:
        pendentes = _ler_pendentes(caminho)
        pendente = _achar_pendente(pendentes, chat, digitos)
        if pendente:
            pendente["texto"] += "\n" + texto
            pendente["em"] = agora.isoformat()           # revisor: a mensagem nova renova as 24 h
        else:
            pendente = {"chat": chat, "digitos": digitos, "unidade": sei_unidades.ativa(),
                        "texto": texto, "em": agora.isoformat()}
            pendentes.append(pendente)
        if espera_ate:
            pendente["espera_ate"] = str(espera_ate)
        N._gravar_json_atomico(caminho, pendentes)
    if not avisar:
        return
    if em_espera:
        aviso = "⏳ Sua mensagem ficou guardada junto com a anterior."
    else:
        aviso = ("⏳ O robô está terminando outra tarefa. Sua mensagem ficou guardada e eu "
                 "respondo assim que ele terminar.")
    N.enviar(aviso, chat=chat)


def _remover_pendente(caminho: Path, pendente: dict) -> None:
    with _trava_pendentes:
        pendentes = _ler_pendentes(caminho)
        if pendente in pendentes:
            pendentes.remove(pendente)
            N._gravar_json_atomico(caminho, pendentes)


def _expirar_pendente(caminho: Path, pendente: dict) -> None:
    _remover_pendente(caminho, pendente)
    numero = N.modulo_resumo().formatar_numero(pendente["digitos"])
    N.enviar(f"⏳ Sua pergunta de ontem sobre {numero} expirou. Mande de novo se ainda precisar.",
             chat=pendente["chat"])


def _retomar_pendentes(agora: datetime) -> None:
    if N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, agora):
        return
    pendentes = []
    with _trava_pendentes:
        for unidade in dict.fromkeys((sei_unidades.PADRAO, *sei_unidades.perfis())):
            caminho = sei_unidades.raiz(unidade) / ARQ_PENDENTES
            pendentes.extend((datetime.fromisoformat(p["em"]).timestamp(), caminho, p)
                             for p in _ler_pendentes(caminho) if p["unidade"] == unidade)
    pode_retomar = True
    for em, caminho, pendente in sorted(pendentes, key=lambda item: item[0]):
        chat, digitos, unidade = pendente["chat"], pendente["digitos"], pendente["unidade"]
        with _trava_buffer:
            if RODANDO.get(chat):              # revisor (agy): só pula esta pessoa, não trava os outros
                continue
            RODANDO[chat] = True
        resultado = None
        try:
            with sei_unidades.usar(unidade):
                with _trava_pendentes:
                    if pendente not in _ler_pendentes(caminho):
                        continue
                espera = _espera_do_turno(chat, digitos, unidade)
                if not _tem_acesso(chat, digitos, unidade):
                    _encerrar_sem_acesso(chat, digitos, espera)
                    _remover_pendente(caminho, pendente)
                elif agora.timestamp() - em > 86400:
                    _expirar_pendente(caminho, pendente)
                elif pendente.get("espera_ate") and (
                        agora.timestamp() < datetime.fromisoformat(pendente["espera_ate"]).timestamp()):
                    continue
                elif pode_retomar:
                    admin_anterior = N.pedido_do_admin()
                    N.ATUAL.pedido_admin = chat == N.CHAT_ID     # revisor: pendente do admin sem as travas do plano
                    try:
                        cabe = not N.KILL["ativo"] and not N.tarefa.ocupada()
                        if not cabe and chat == N.CHAT_ID:
                            continue                                  # o admin sem vez não segura a fila dos outros
                        pode_retomar = cabe
                        if pode_retomar:
                            if espera:
                                espera["ate"] = _prazo(chat)
                            resultado = _enviar_turno_pendente(pendente, espera)
                            if resultado is FP.ENFILEIRADO:
                                return
                            pode_retomar = resultado is True
                    finally:
                        N.ATUAL.pedido_admin = admin_anterior
        finally:
            if resultado is not FP.ENFILEIRADO:
                _fim_do_turno(chat)


def _enviar_turno_pendente(pendente: dict, espera: dict | None):
    chat, digitos, unidade = pendente["chat"], pendente["digitos"], pendente["unidade"]
    chat_anterior = getattr(N.ATUAL, "chat", None)
    admin_anterior = N.pedido_do_admin()
    N.ATUAL.chat = chat
    N.ATUAL.pedido_admin = chat == N.CHAT_ID      # 2026-12-01.5: pendente do administrador também sem as travas
    contexto = _fim_na_fila.set(lambda: _fim_do_turno_na_fila(chat, digitos, espera, unidade=unidade))
    try:
        return turno(chat, digitos, pendente["texto"], pendente=pendente)
    finally:
        _fim_na_fila.reset(contexto)
        N.ATUAL.chat = chat_anterior
        N.ATUAL.pedido_admin = admin_anterior


def laco_pendentes() -> None:
    while True:
        try:
            _retomar_pendentes(datetime.now())
        except Exception as erro:
            N.evento("erro", onde="pendentes do Pensar junto", erro=repr(erro)[:300])
        time.sleep(300)


def turno(chat: int, digitos: str, mensagem: str, *, pendente=None):
    if PG._pergunta_bloqueada():
        return
    espera = _espera_do_turno(chat, digitos, sei_unidades.ativa())
    return _turno_na_fila(chat, digitos, mensagem, _fim_na_fila.get(), pendente, espera)


def _espera_do_turno(chat: int, digitos: str, unidade: str) -> dict | None:
    espera = N.ESPERAS.get(chat)
    if espera is not None and (espera.get("acao"), espera.get("extra"), espera.get("unidade")) != (
        "pensar", digitos, unidade
    ):
        return None
    return espera


def _turno_ainda_vale(chat, digitos, mensagem, concluir, pendente, espera_enfileirada):
    return bool(pendente) or (
        espera_enfileirada is not None
        and _espera_do_turno(chat, digitos, sei_unidades.ativa()) is espera_enfileirada
        and em_conversa(chat) == digitos
    )


def _executar_turno(chat: int, digitos: str, mensagem: str, concluir, pendente, espera_enfileirada):
    unidade = sei_unidades.ativa()
    espera = _espera_do_turno(chat, digitos, unidade)
    if not _turno_ainda_vale(chat, digitos, mensagem, concluir, pendente, espera_enfileirada):
        return
    caminho = sei_unidades.raiz() / ARQ_PENDENTES
    with _trava_pendentes:
        anterior = _achar_pendente(_ler_pendentes(caminho), chat, digitos)
    aviso = _aviso_sem_acesso(chat, digitos, unidade)
    if aviso:
        _encerrar_sem_acesso(chat, digitos, espera)
        if anterior:
            _remover_pendente(caminho, anterior)
        if not pendente:
            N.enviar(aviso, chat=chat)
        return
    if PG._pergunta_bloqueada():
        return
    if pendente:
        agora = datetime.now()
        if anterior != pendente or N.no_intervalo(N.ROTINA_HORA, N.ROTINA_FIM, agora):
            return
        em = datetime.fromisoformat(pendente["em"])
        if agora.timestamp() - em.timestamp() > 86400:
            _expirar_pendente(caminho, pendente)
            return True
    if anterior and not pendente:
        guardar_pendente(chat, digitos, mensagem, em_espera=True)
        return
    numero = N.modulo_resumo().formatar_numero(digitos)
    pasta = AN.pasta_do_processo(numero)
    if not pasta:
        N.enviar("Não consegui preparar a conversa sobre este processo. Tente novamente mais tarde.", chat=chat)
        return
    if not N.tarefa.ocupar(f"Pensar junto {numero}"):
        if not pendente:
            guardar_pendente(chat, digitos, mensagem)
        return
    try:
        if pendente:
            N.enviar(f"▶️ Voltando à sua conversa sobre {numero}", chat=chat,
                     botoes=None if em_conversa(chat) == digitos else _botao_voltar(digitos))
        concluido = _responder_turno(chat, digitos, mensagem, unidade, numero, pasta, espera,
                                    pendente=pendente)
        if concluido is False:
            return
        if pendente:
            _remover_pendente(caminho, pendente)
    except Exception as erro:
        N.evento("erro", onde="pensar junto", erro=repr(erro)[:300])
        if pendente:
            N.enviar("⚠️ Não consegui retomar agora. Sua mensagem continua guardada.", chat=chat)
            return
        N.enviar("⚠️ Não consegui responder. Faça a pergunta de novo.", chat=chat)
    finally:
        N.tarefa.liberar()
    return True


def _dados_da_pasta(pasta, unidade, digitos):
    try:
        caixa = sei_unidades.raiz(unidade).resolve() / "caixa"
        arquivo = pasta / "dados.json"
        if caixa.is_symlink() or not pasta.resolve().is_relative_to(caixa) or arquivo.is_symlink():
            return None
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        if isinstance(dados, dict) and so_digitos(str(dados.get("numero", ""))) == digitos:
            return dados
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _responder_turno(chat, digitos, mensagem, unidade, numero, pasta, espera, *, pendente=None):
    hist = _carregar_para_turno(chat, digitos)
    dados = _dados_da_pasta(pasta, unidade, digitos)
    analise, mtime = (_ler_analise(pasta)
                      if dados is not None and not (pasta / "analise.json").is_symlink() else ({}, None))
    analise_txt = json.dumps(analise, ensure_ascii=False)
    relacionados = {so_digitos(m[0]) for m in PG.NUMERO_INDICE.finditer(analise_txt)} - {digitos}
    resumo = ""
    if dados is not None and not (pasta / "resumo.txt").is_symlink():
        try:
            resumo = (pasta / "resumo.txt").read_text(encoding="utf-8")
        except (OSError, ValueError):
            pass
    classificacao = dados.get("classificacao", "") if isinstance(dados, dict) else ""
    pessoal = (bool(analise.get("pessoal"))
               or any("pessoal" in str(campo).casefold()
                      for campo in (classificacao, analise.get("classificacao", ""))))

    aviso = ""
    if hist["turnos"] and mtime is not None and hist["analise_mtime"] != mtime:
        horario = datetime.fromtimestamp(mtime).strftime("%H:%M")
        aviso = f"ℹ️ A análise foi atualizada às {horario}; uso a nova daqui em diante.\n"
    cabecalho = f"{aviso}🤔 Conversa sobre {numero}"
    inicio = time.time()
    consulta = AN.pasta_consulta()
    consulta.mkdir(parents=True, exist_ok=True)
    cwd = None
    with PG.TRAVA_BASE:
        PG.BASES["perguntas"] += 1
    try:
        cwd, _, atuais, ocultos = PG._base_pronta(chat, consulta, selecionar=(digitos, unidade, relacionados))
        visiveis = {sigla: {n for n in processos if so_digitos(n) not in ocultos}
                    for sigla, processos in atuais.items()}
        fornecidos = {so_digitos(n) for processos in visiveis.values() for n in processos} | {digitos}
        pasta_proc = pasta_extra = None
        if dados is not None and digitos not in ocultos:
            relativo = Path(unidade) / pasta.parent.name / pasta.name
            pasta_proc = cwd / relativo
            if not any(origem.parts[-2:] == pasta.parts[-2:] for origem in atuais.get(unidade, {}).values()):
                pasta_extra = (relativo, pasta)
        if PG._cita_oculto(analise_txt, ocultos):
            analise = {}
        if PG._cita_oculto(resumo, ocultos):
            resumo = ""
        if PG._cita_oculto(mensagem, ocultos):
            N.enviar("Os dados disponíveis são insuficientes para responder a esta pergunta.", chat=chat)
            return
        instrucao = montar_instrucao(numero, pasta_proc, analise, resumo, para_prompt(hist, ocultos=ocultos), mensagem)

        def acesso_ok():
            return (_tem_acesso(chat, digitos, unidade)
                    and atuais.keys() <= set(US.unidades_do_chat(chat)))

        aviso = _aviso_sem_acesso(chat, digitos, unidade)
        if aviso:
            _encerrar_sem_acesso(chat, digitos, espera)
            N.enviar(aviso, chat=chat)
            return
        msg = N.enviar(f"{cabecalho}\n\n🔎 Preparando a consulta…", html=False, enriquecer=False)
        try:
            with AN.admitir_ia("pensar", interativo=True, pasta=pasta, item=numero) as d:
                resultado = PG.ler_avulsa(d, instrucao, cwd, consulta / "pergunta-pensar", atuais, ocultos,
                                          msg, cabecalho, acesso_ok, inicio, filtrar_parcial=_filtrar_parcial,
                                          finalidade="pensar", numero=numero, chat=chat, pasta_extra=pasta_extra)
                if (resultado.get("resposta") and not resultado.get("citou_oculto") and acesso_ok()
                        and PG._ocultos_atualizados(chat, fornecidos, ocultos) is not None):
                    AN.marcar_ia_ok(d)
        except AN.EsperaIA as recusa:
            if not pendente:
                guardar_pendente(chat, digitos, mensagem, avisar=False,
                                 espera_ate=recusa.espera_ate)
            elif recusa.espera_ate:
                caminho = sei_unidades.raiz() / ARQ_PENDENTES
                with _trava_pendentes:
                    fila = _ler_pendentes(caminho)
                    if pendente in fila:
                        fila[fila.index(pendente)]["espera_ate"] = str(recusa.espera_ate)
                        N._gravar_json_atomico(caminho, fila)
            quando = Q.quando_tentar(recusa.espera_ate)
            N.editar(msg, "⏳ Guardei sua mensagem para tentar de novo"
                     + (f" em {quando}." if quando else " mais tarde."), html=False)
            return False
    finally:
        with PG.TRAVA_BASE:
            PG._soltar_base(cwd)
            PG.BASES["perguntas"] -= 1

    interrupcao = resultado.get("interrupcao")
    aviso = _aviso_sem_acesso(chat, digitos, unidade)
    if aviso:
        _encerrar_sem_acesso(chat, digitos, espera)
        N.editar(msg, aviso, html=False)
        return
    if resultado.get("acesso_revogado") or not acesso_ok():
        N.editar(msg, US.NEGADO_RESTRITO, html=False)
        return
    if interrupcao:
        if not pendente:
            guardar_pendente(chat, digitos, mensagem, avisar=False)
        N.editar(msg, "🛑 Consulta interrompida. Sua mensagem ficou guardada.", html=False)
        return False
    ocultos = PG._ocultos_atualizados(chat, fornecidos, ocultos)
    if ocultos is None or resultado.get("visibilidade_revogada"):
        N.editar(msg, US.NEGADO_RESTRITO, html=False)
        return
    resposta, ponto = separar_ponto(resultado["resposta"])
    if resultado.get("citou_oculto") or PG._cita_oculto(resposta, ocultos) or PG._cita_oculto(ponto or "", ocultos):
        resposta = "Os dados disponíveis são insuficientes para responder a esta pergunta."
        ponto = None
    if not resposta:
        if resultado.get("falha_avulsa") or "codigo" not in resultado:
            N.editar(msg, "🤔 Não consegui responder. Faça a pergunta de novo.", html=False)
            return
        codigo, bruto = resultado["codigo"], resultado["bruto"]
        aviso = Q.explicar_claude(codigo or 1, bruto)
        if US.nivel_de(N.chat_atual()) != "admin" and Q.erro_de_cota(bruto):
            N.editar(msg, aviso, html=True)
        else:
            N.editar(msg, "🤔 Não consegui responder.\n" + N.sem_tags(aviso), html=False)
        return
    pedacos = PG.formatar_resposta(resposta, limite=3300, caixas=visiveis)
    if any(PG._cita_oculto(pedaco, ocultos) for pedaco in pedacos):
        pedacos = ["Os dados disponíveis são insuficientes para responder a esta pergunta."]
        resposta, ponto = pedacos[0], None
    if not acesso_ok():
        N.editar(msg, US.NEGADO_RESTRITO, html=False)
        return
    _gravar_turno(chat, digitos, mensagem, resposta, ponto, mtime, hist, ocultos)
    botoes = [N.b("✖️ Sair", f"pjs:{digitos}")]
    if ponto and not pessoal:
        botoes.append(N.b("🔎 Ouvir outros modelos", f"pjo:{digitos}"))
    if US.permitido(US.nivel_de(chat), botao="px:"):
        botoes.append(N.b("📝 Usar na minuta", f"pjd:{digitos}"))
    cab = N.com_assunto(cabecalho, caixas=visiveis)
    modelo = N.esc(resultado.get("modelo") or "Claude")
    cab += f" ({modelo})"
    for i, pedaco in enumerate(pedacos):
        if not acesso_ok():
            N.editar(msg, US.NEGADO_RESTRITO, html=False)
            return
        corpo = f"{cab}\n\n{pedaco}"
        teclado = {"inline_keyboard": [botoes]} if i == len(pedacos) - 1 else None
        if i == 0 and msg:
            N.editar(msg, corpo, html=True, botoes=teclado, enriquecer=False)
        else:
            N.enviar(corpo, html=True, botoes=teclado, enriquecer=False)
        N.conversa(chat, "robô", corpo)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import jasei.nucleo as N  # noqa: E402
import jasei.pergunte as PG  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.cota_claude as Q  # noqa: E402
import jasei.fila_pedidos as FP  # noqa: E402
import jasei.redacao as RD  # noqa: E402

# A fila dá precedência aos processos na deduplicação. O turno usa uma chave
# própria e confere o acesso ao processo em _executar_turno.
_turno_na_fila = FP.pesado(
    lambda chat, digitos, *_: f"Pensar junto {N.modulo_resumo().formatar_numero(digitos)}",
    identidade=lambda *_: uuid4().hex,
    ao_sair_da_fila=lambda chat, digitos, mensagem, concluir, *_: concluir() if concluir else None,
    ainda_vale=_turno_ainda_vale,
)(_executar_turno)
