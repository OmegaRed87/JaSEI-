"""Fila dos pedidos pesados e arbitragem com as tarefas automáticas."""
import functools
import json
import re
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import uuid4

import sei_unidades
from sei_arquivo import gravar_atomico
from sei_texto import so_digitos


@dataclass
class Pedido:
    chat: int
    unidade: str
    rotulo: str
    executar: object
    chave: tuple
    processos: tuple
    permissao: object
    nivel: str
    id: str = field(default_factory=lambda: uuid4().hex)
    confirmado: bool = False
    solicitado: float = field(default_factory=time.monotonic, init=False)
    ao_sair_da_fila: object = None
    ainda_vale: object = None
    admin: bool = False                       # 2026-12-01.5: pedido do administrador (sem as travas do plano)


trava = threading.Condition(threading.RLock())
pendentes = []
avisos_reinicio = []
local = threading.local()
reserva = None
worker = None
ENFILEIRADO = object()
entrada = ContextVar("permissao_do_pedido", default=None)


def atendimento(funcao):
    """Limita a permissão original ao atendimento que abriu o pedido."""
    @functools.wraps(funcao)
    def chamar(*args, **kwargs):
        anterior = entrada.set(None)
        try:
            return funcao(*args, **kwargs)
        finally:
            entrada.reset(anterior)
    return chamar


def arquivo():
    return N.BASE / "estado" / "_fila_pedidos.json"


def _gravar():
    try:
        caminho = arquivo()
        caminho.parent.mkdir(parents=True, exist_ok=True)
        avisos = avisos_reinicio + [{"chat": p.chat, "rotulo": p.rotulo} for p in pendentes]
        gravar_atomico(caminho, json.dumps(avisos, ensure_ascii=False), modo=0o600)
    except OSError as erro:
        N.evento("erro", onde="gravar fila de pedidos", erro=repr(erro)[:300])


def _avisar(chat, texto, **opcoes):
    try:
        return N.enviar(texto, chat=chat, enriquecer=False, **opcoes)
    except Exception as erro:
        N.evento("erro", onde="aviso da fila de pedidos", erro=repr(erro)[:300])


def _concluir_na_fila(pedido):
    if pedido.ao_sair_da_fila is None:
        return
    try:
        pedido.ao_sair_da_fila()
    except Exception as erro:
        N.evento("erro", onde="conclusão na fila de pedidos", pedido=pedido.rotulo, erro=repr(erro)[:300])


def avisar_reinicio():
    try:
        perdidos = json.loads(arquivo().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="ler fila de pedidos", erro=repr(erro)[:300])
        return
    if not isinstance(perdidos, list):
        return
    with trava:
        avisos_reinicio[:] = [item for item in perdidos if isinstance(item, dict)
                             and isinstance(item.get("chat"), int) and isinstance(item.get("rotulo"), str)]
    _enviar_avisos_reinicio()
    if avisos_reinicio:
        threading.Thread(target=_repetir_avisos_reinicio, name="avisos-fila", daemon=True).start()


def _enviar_avisos_reinicio():
    for item in avisos_reinicio[:]:
        mensagem = f"⚠️ Seu pedido saiu da fila quando reiniciei.\n{item['rotulo']}\nFaça o pedido de novo."
        if _avisar(item["chat"], mensagem) is not None:
            with trava:
                avisos_reinicio.remove(item)
                _gravar()


def _repetir_avisos_reinicio():
    while avisos_reinicio:
        time.sleep(60)
        _enviar_avisos_reinicio()


def tem_preferencia():
    """Chamado com a trava da fila, inclusive ao ocupar uma tarefa."""
    if reserva is not None:
        return getattr(local, "reserva", None) is not reserva
    return bool(pendentes)


def _livre():
    # 24/12/2026 (dono): a análise de fundo roda em outra conta e não põe ninguém na fila.
    return (reserva is None and not N.tarefa.ocupada() and not N.analise_da_fila.ocupada()
            and not N.TRAVA_CLAUDE.locked())


def _abrir_caminho(processos):
    """O pedido da pessoa passa à frente da análise paralela do mesmo processo; o que ela já leu fica salvo."""
    from jasei import rotinas as RT

    for vaga in (N.analise_de_fundo, *N.analises_extras):
        chave = (RT.FUNDO["chave"] if vaga is N.analise_de_fundo else None) or vaga.chave_analise
        if chave and chave[1] in processos and chave[0] == sei_unidades.ativa():
            vaga.interromper(local=True, inicio=vaga.inicio)


def _soltar():
    global reserva
    with trava:
        reserva = local.reserva = None
        trava.notify_all()


def _autorizado(p):
    from jasei import usuarios as US

    nivel = US.nivel_de(p.chat)
    return (nivel not in (None, "suspenso") and p.unidade in US.unidades_do_chat(p.chat)
            and (p.permissao(nivel) if p.permissao else nivel == p.nivel)
            and all(US.pode_ver_processo(p.chat, n) for n in p.processos))


def _medir_espera(pedido, enfileirado):
    """Espera até a vaga, sem identificar o usuário, o processo ou a operação."""
    N.evento("inicio_pedido", enfileirado=enfileirado,
             espera_s=round(max(0, time.monotonic() - pedido.solicitado), 3))


def _trabalhar():
    global reserva, worker
    while True:
        with trava:
            while pendentes and not N.KILL["ativo"] and not (_livre() and pendentes[0].confirmado):
                trava.wait()
            if not pendentes or N.KILL["ativo"]:
                worker = None
                return
            pedido = pendentes.pop(0)
            reserva = local.reserva = pedido
            _gravar()
        N.ATUAL.chat = pedido.chat
        N.ATUAL.pedido_admin = pedido.admin
        anterior = entrada.set(pedido.permissao)
        try:
            with sei_unidades.usar(pedido.unidade):
                if pedido.ainda_vale is not None and not pedido.ainda_vale():
                    continue
                if not _autorizado(pedido):
                    _avisar(pedido.chat, "🔒 Seu acesso mudou. Fale com o administrador se precisar refazer o pedido.")
                elif N.KILL["ativo"]:
                    _avisar(pedido.chat, f"🛑 Pedido cancelado ({pedido.rotulo}).")
                else:
                    _medir_espera(pedido, True)
                    _avisar(pedido.chat, f"▶️ Começando seu pedido: {pedido.rotulo}.")
                    if not N.KILL["ativo"]:
                        _abrir_caminho(pedido.processos)
                        pedido.executar()
        except Exception as erro:
            if N.tarefa.dono is threading.current_thread():
                N.tarefa.liberar()
            N.evento("erro", onde="fila de pedidos", pedido=pedido.rotulo, erro=repr(erro)[:300])
            _avisar(pedido.chat, f"⚠️ Não consegui concluir seu pedido ({pedido.rotulo}). Faça o pedido de novo.")
        finally:
            N.ATUAL.pedido_admin = False
            entrada.reset(anterior)
            _soltar()
            _concluir_na_fila(pedido)


def pedir(rotulo, funcao, *args, processos=(), chave=None, permissao=None, ao_sair_da_fila=None,
          ainda_vale=None, **kwargs):
    """Executa na vaga livre ou registra a chamada em memória.

    Com ao_sair_da_fila, devolve ENFILEIRADO se aceito para depois. O callback
    roda após liberar a vaga, inclusive se o pedido for cancelado ou barrado.
    """
    from jasei import usuarios as US

    global reserva, worker
    if getattr(local, "reserva", None) is not None:
        if not N.KILL["ativo"]:
            return funcao(*args, **kwargs)
        return
    chat = N.chat_atual()
    unidade = sei_unidades.ativa()
    processos = tuple(dict.fromkeys(so_digitos(n) for n in processos if n))
    nivel = US.nivel_de(chat)
    origem = entrada.get()
    if origem is not None:
        propria = permissao

        def permissao(atual):
            return origem(atual) and (propria is None or propria(atual))
    pedido = Pedido(chat, unidade, rotulo, functools.partial(funcao, *args, **kwargs),
                    (funcao, processos or chave), processos, permissao, nivel,
                    ao_sair_da_fila=ao_sair_da_fila, ainda_vale=ainda_vale, admin=N.pedido_do_admin())
    novo = False
    botoes = None
    with trava:
        if N.KILL["ativo"]:
            aviso = N.MSG_TRAVADO
        elif not pendentes and _livre():
            reserva = local.reserva = pedido
            aviso = None
        else:
            existente = next(((i, p) for i, p in enumerate(pendentes, 1)
                              if (p.chat, p.unidade, p.chave) == (chat, unidade, pedido.chave)), None)
            if existente:
                pos, atual = existente
                aviso = f"📋 Pedido já na fila · {pos}º lugar\n{atual.rotulo}\nAviso quando começar."
            elif sum(p.chat == chat for p in pendentes) >= 3:
                aviso = "📋 Você já tem 3 pedidos na fila. Aguarde ou cancele um deles."
            else:
                pendentes.append(pedido)
                pos, atual = len(pendentes), pedido
                aviso = f"📋 Pedido na fila · {pos}º lugar\n{rotulo}\nAviso quando começar."
                _gravar()
                novo = True
            if existente or novo:
                botoes = {"inline_keyboard": [[N.b("✖️ Cancelar", f"fp:{atual.id}")]]}
    if aviso is None:
        try:
            if not N.KILL["ativo"]:
                _medir_espera(pedido, False)
                _abrir_caminho(processos)
                return pedido.executar()
        finally:
            _soltar()
    else:
        try:
            _avisar(chat, aviso, botoes=botoes)
        finally:
            if novo:
                with trava:
                    pedido.confirmado = True
                    if pendentes and worker is None:
                        worker = threading.Thread(target=_trabalhar, name="fila-pedidos", daemon=True)
                        worker.start()
                    trava.notify_all()
        if novo and ao_sair_da_fila:
            return ENFILEIRADO


def cancelar(id_pedido, chat):
    from jasei import usuarios as US

    with trava:
        pedido = next((p for p in pendentes if p.id == id_pedido), None)
        if pedido is not None and (pedido.chat == chat or US.nivel_de(chat) == "admin"):
            pendentes.remove(pedido)
            _gravar()
            trava.notify_all()
        else:
            pedido = None
    if pedido is None:
        _avisar(chat, "📋 Não consegui cancelar o pedido. Ele já saiu da fila ou pertence a outra pessoa.\nConsulte seus pedidos em ⏳ Situação.")
    else:
        _avisar(pedido.chat, f"✖️ Pedido cancelado ({pedido.rotulo}).")
        if pedido.chat != chat:
            _avisar(chat, f"✖️ Pedido cancelado ({pedido.rotulo}).")
        _concluir_na_fila(pedido)


def esvaziar():
    with trava:
        removidos = pendentes[:]
        pendentes.clear()
        _gravar()
        trava.notify_all()
    for pedido in removidos:
        _avisar(pedido.chat, f"🛑 Pedido cancelado ({pedido.rotulo}).")
        _concluir_na_fila(pedido)


def linhas(chat, admin):
    from jasei import usuarios as US

    with trava:
        visiveis = [(i, p) for i, p in enumerate(pendentes, 1) if admin or p.chat == chat]
    return ["📋 <b>Fila de pedidos</b>"] + [
        f"• {i}º · {N.h_(p.rotulo)} · {N.h_(US.nome_de(p.chat))}" for i, p in visiveis
    ] + ([] if visiveis else ["• Nenhum pedido na fila."])


def numeros(texto):
    texto = str(texto)
    return tuple(dict.fromkeys(so_digitos(n) for n in (
        *N.numeros_do_texto(texto), *re.findall(r"(?<!\d)\d{13,17}(?!\d)", texto))))


def pesado(rotulo, *, processo=None, identidade=None, comando=None, botao=None, admin=False,
           ao_sair_da_fila=None, ainda_vale=None):
    """Marca a entrada de um pedido e dá à chamada a vaga até ela assumir N.tarefa."""
    def decorar(funcao):
        @functools.wraps(funcao)
        def chamar(*args, **kwargs):
            from jasei import usuarios as US

            alvos = numeros(processo(*args, **kwargs)) if processo else ()
            texto = args[0] if comando and args else kwargs.get("texto", "")
            permissao = None
            if admin:
                permissao = lambda nivel: nivel == "admin"
            elif comando or botao:
                def permissao(nivel):
                    return US.permitido(nivel, comando=comando or "", texto=texto, botao=botao or "")
            nome = rotulo(*args, **kwargs) if callable(rotulo) else rotulo
            if alvos and alvos[0] not in so_digitos(nome):
                nome += " " + next(iter(N.numeros_do_texto(alvos[0])), alvos[0])
            opcoes = {}
            if ao_sair_da_fila:
                opcoes["ao_sair_da_fila"] = functools.partial(ao_sair_da_fila, *args, **kwargs)
            if ainda_vale:
                opcoes["ainda_vale"] = functools.partial(ainda_vale, *args, **kwargs)
            return pedir(nome, funcao, *args, processos=alvos,
                         chave=identidade(*args, **kwargs) if identidade else None, permissao=permissao,
                         **opcoes, **kwargs)
        return chamar
    return decorar


def rodar_automatico(funcao, *args, aguardar=True):
    """Reserva a vaga se livre. Uma rotina periódica pode tentar de novo no ciclo seguinte."""
    global reserva
    with trava:
        while not N.KILL["ativo"] and (pendentes or not _livre()):
            if not aguardar:
                return
            trava.wait(timeout=0.2)
        if N.KILL["ativo"]:
            return
        reserva = local.reserva = object()
    try:
        return funcao(*args)
    finally:
        _soltar()


def aguardar_vaga(tarefa, nome, parar, painel=None, chrome=False):
    with trava:
        while not parar():
            if tarefa.ocupar(nome, painel, chrome):
                return True
            trava.wait(timeout=0.2)
    return False


def ceder(tarefa, parar):
    """Entre itens da rotina, devolve a vaga e retoma quando os pedidos acabarem."""
    with trava:
        if tarefa.parar or parar():
            return False
        if not pendentes:
            return True
        nome, inicio, painel, chrome, prazo = tarefa.nome, tarefa.inicio, tarefa.painel, tarefa.chrome, tarefa.prazo_claude
        grupo = tarefa.grupo
        tarefa.liberar()
        # O chamador ainda fará a limpeza da sua vaga, inclusive após uma parada.
        aguardar_vaga(tarefa, nome, lambda: False, painel, chrome)
        tarefa.inicio, tarefa.prazo_claude, tarefa.grupo = inicio, prazo, grupo
        tarefa.parar = tarefa.parar or parar()
        return not tarefa.parar


import jasei.nucleo as N  # noqa: E402
