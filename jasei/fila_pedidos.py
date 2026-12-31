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
    paralelo: bool = False
    solicitado: float = field(default_factory=time.monotonic, init=False)
    ao_sair_da_fila: object = None
    ainda_vale: object = None
    admin: bool = False                       # 2026-12-01.5: pedido do administrador (sem as travas do plano)


trava = threading.Condition(threading.RLock())
pendentes = []
avisos_reinicio = []
local = threading.local()
reserva = None
reservas_extras = {}
_despachados = set()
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


def pedido_da_vaga(vaga):
    atual = getattr(local, "reserva", None)
    reservado = reserva if vaga is N.tarefa else reservas_extras.get(vaga)
    return atual if atual is reservado and isinstance(atual, Pedido) else None


def tem_preferencia(vaga=None):
    """Chamado com a trava da fila, inclusive ao ocupar uma tarefa."""
    if vaga in N.pedidos_extras:
        return pedido_da_vaga(vaga) is None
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

    for vaga in N.vagas_automaticas():
        with vaga.trava:
            chave = (RT.FUNDO["chave"] if vaga is N.analise_de_fundo else None) or vaga.chave_analise
            if chave and chave[1] in processos and chave[0] == sei_unidades.ativa():
                vaga.interromper(local=True, inicio=vaga.inicio)


def _reservar(pedido, vaga):
    global reserva
    if vaga is N.tarefa:
        reserva = pedido
    else:
        reservas_extras[vaga] = pedido


def _soltar(vaga):
    global reserva
    with trava:
        if vaga is N.tarefa:
            reserva = None
        else:
            del reservas_extras[vaga]
        trava.notify_all()


def _mesmo_processo(pedido, vagas):
    alvos = set(pedido.processos)
    for vaga in vagas:
        atual = (reserva if vaga is N.tarefa else reservas_extras.get(vaga))
        if (any(isinstance(p, Pedido) and alvos.intersection(p.processos) for p in (atual, vaga.pedido))
                or (vaga.chave_analise and vaga.chave_analise[1] in alvos)):
            return True
    return False


def tem_pedido_no_processo(chave):
    """Chamado com a trava da fila."""
    unidade, numero = chave
    return any(isinstance(p, Pedido) and p.unidade == unidade and numero in p.processos
               for p in (reserva, *reservas_extras.values(), N.tarefa.pedido,
                         *(vaga.pedido for vaga in N.pedidos_extras), *pendentes))


def _em_coleta(unidade):
    """A varredura diz a caixa no nome; a que passa por várias caixas segura todas."""
    from jasei import comandos as CM

    m = re.match(r"(?:\[([^\]]+)\] )?(varredura|verificação de movimentações)( das caixas)?", N.tarefa.nome)
    return bool(m and (m[1] in (None, unidade) or m[3] or m[2] != "varredura") and CM.varredura_rodando())


def _conflito_a_frente(pedido):
    alvos = set(pedido.processos)
    for p in pendentes:
        if p is pedido:
            break
        if (alvos.intersection(p.processos)
                or (p.chat, p.unidade, p.chave) == (pedido.chat, pedido.unidade, pedido.chave)):
            return True
    return False


def _vaga_extra(pedido, memoria):
    if (not pedido.paralelo or memoria < N.ANALISES_EXTRAS_MEMORIA_MB
            or (pedido.processos and _em_coleta(pedido.unidade))
            or _mesmo_processo(pedido, (N.tarefa, N.analise_da_fila, *N.pedidos_extras))
            or _conflito_a_frente(pedido)):
        return None
    return next((v for v in N.pedidos_extras if not v.ocupada() and v not in reservas_extras), None)


def _memoria():
    from jasei import rotinas as RT

    try:
        return RT._memoria_livre_mb()
    except (OSError, ValueError, StopIteration):
        return 0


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


def _executar(pedido, vaga, *, enfileirado):
    anterior = getattr(local, "reserva", None)
    local.reserva = pedido
    try:
        with N.usar_tarefa(vaga):
            if enfileirado or vaga is not N.tarefa:
                if pedido.ainda_vale is not None and not pedido.ainda_vale():
                    return
                if not _autorizado(pedido):
                    _avisar(pedido.chat, "🔒 Seu acesso mudou. Fale com o administrador se precisar refazer o pedido.")
                    return
            if N.KILL["ativo"]:
                if enfileirado:
                    _avisar(pedido.chat, f"🛑 Pedido cancelado ({pedido.rotulo}).")
                return
            _medir_espera(pedido, enfileirado)
            if enfileirado:
                _avisar(pedido.chat, f"▶️ Começando seu pedido: {pedido.rotulo}.")
            if not N.KILL["ativo"]:
                _abrir_caminho(pedido.processos)
                return pedido.executar()
    except BaseException:
        if vaga is N.tarefa and enfileirado and vaga.dono is threading.current_thread():
            vaga.liberar()
        raise
    finally:
        if vaga is not N.tarefa and vaga.dono is threading.current_thread():
            vaga.liberar()
        local.reserva = anterior
        _soltar(vaga)


def _despachar(pedido, vaga):
    N.ATUAL.chat = pedido.chat
    N.ATUAL.pedido_admin = pedido.admin
    anterior = entrada.set(pedido.permissao)
    try:
        with sei_unidades.usar(pedido.unidade):
            _executar(pedido, vaga, enfileirado=True)
    except Exception as erro:
        N.evento("erro", onde="fila de pedidos", pedido=pedido.rotulo, erro=repr(erro)[:300])
        _avisar(pedido.chat, f"⚠️ Não consegui concluir seu pedido ({pedido.rotulo}). Faça o pedido de novo.")
    finally:
        N.ATUAL.pedido_admin = False
        entrada.reset(anterior)
        try:
            _concluir_na_fila(pedido)
        finally:
            with trava:
                _despachados.remove(pedido.id)
                trava.notify_all()


def _proximo(memoria):
    primeiro = pendentes[0]
    if primeiro.confirmado and _livre() and not _mesmo_processo(primeiro, N.pedidos_extras):
        return 0, N.tarefa
    for i, pedido in enumerate(pendentes):
        if pedido.confirmado and (vaga := _vaga_extra(pedido, memoria)):
            return i, vaga
    return None


def _trabalhar():
    global worker
    while True:
        with trava:
            tem_paralelo = any(p.paralelo for p in pendentes)
        memoria = _memoria() if tem_paralelo else 0
        with trava:
            if N.KILL["ativo"] or not (pendentes or _despachados):
                worker = None
                return
            if pendentes and (escolha := _proximo(memoria)):
                i, vaga = escolha
                pedido = pendentes.pop(i)
                _reservar(pedido, vaga)
                _despachados.add(pedido.id)
                _gravar()
            else:
                trava.wait(timeout=5 if any(p.paralelo for p in pendentes) else None)
                continue
        try:
            threading.Thread(target=_despachar, args=(pedido, vaga), daemon=True).start()
        except RuntimeError:
            _despachar(pedido, vaga)


def pedir(rotulo, funcao, *args, processos=(), chave=None, permissao=None, ao_sair_da_fila=None,
          ainda_vale=None, paralelo=False, **kwargs):
    """Executa na vaga livre ou registra a chamada em memória.

    Com ao_sair_da_fila, devolve ENFILEIRADO se aceito para depois. O callback
    roda após liberar a vaga, inclusive se o pedido for cancelado ou barrado.
    """
    from jasei import usuarios as US

    global worker
    if reserva is not None and getattr(local, "reserva", None) is reserva and N.tarefa_atual() is N.tarefa:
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
                    ao_sair_da_fila=ao_sair_da_fila, ainda_vale=ainda_vale, admin=N.pedido_do_admin(), paralelo=paralelo)
    novo = False
    botoes = informe = botoes_admin = None
    memoria = _memoria() if paralelo else 0
    with trava:
        if N.KILL["ativo"]:
            aviso = N.MSG_TRAVADO
        elif not pendentes and _livre() and not _mesmo_processo(pedido, N.pedidos_extras):
            vaga, aviso = N.tarefa, None
            _reservar(pedido, vaga)
        elif vaga := _vaga_extra(pedido, memoria):
            _reservar(pedido, vaga)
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
                informe = linhas(N.CHAT_ID, True)
                botoes_admin = {"inline_keyboard": [[N.b("✖️ Cancelar", f"fp:{p.id}")] for p in pendentes]}
            if existente or novo:
                botoes = {"inline_keyboard": [[N.b("✖️ Cancelar", f"fp:{atual.id}")]]}
    if aviso is None:
        return _executar(pedido, vaga, enfileirado=False)
    else:
        try:
            if novo:
                informe = "\n".join([*linhas_em_andamento(), "", *informe])
            if novo and nivel == "admin":
                _avisar(chat, f"{N.h_(aviso)}\n\n{informe}", html=True, botoes=botoes_admin)
            else:
                _avisar(chat, aviso, botoes=botoes)
        finally:
            if novo:
                with trava:
                    pedido.confirmado = True
                    if pendentes and worker is None:
                        worker = threading.Thread(target=_trabalhar, name="fila-pedidos", daemon=True)
                        worker.start()
                    trava.notify_all()
        if novo and nivel != "admin":
            _avisar(N.CHAT_ID, informe, html=True, botoes=botoes_admin)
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


def linhas_em_andamento():
    from jasei import comandos as CM

    trabalhos = CM.trabalhos_ativos()
    return ["⏳ <b>Em andamento</b>"] + (
        [f"• {N.h_(detalhe or rotulo)}" for rotulo, detalhe, _ in trabalhos.values()]
        or ["• Nenhuma tarefa em andamento."])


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
           ao_sair_da_fila=None, ainda_vale=None, paralelo=False):
    """Marca a entrada de um pedido e reserva a vaga até a chamada assumir a tarefa."""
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
                         paralelo=paralelo, **opcoes, **kwargs)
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
        local.reserva = None
        _soltar(N.tarefa)


def aguardar_vaga(tarefa, nome, parar, painel=None, chrome=False, *, chave_analise=None):
    with trava:
        while not parar():
            if tarefa.ocupar(nome, painel, chrome, chave_analise=chave_analise):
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
        with tarefa.trava:
            tarefa.inicio, tarefa.prazo_claude, tarefa.grupo = inicio, prazo, grupo
        tarefa.parar = tarefa.parar or parar()
        return not tarefa.parar


import jasei.nucleo as N  # noqa: E402
