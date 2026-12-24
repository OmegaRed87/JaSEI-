"""Admissão e histórico das chamadas do carrossel."""
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import uuid4

import sei_unidades
from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei.ia import catalogo, consultas, cotas, descoberta, historico, saude, seletor


_PERIODOS = ("janela", "semana")
_FRESCO_REINICIO_MIN = 10
_TRAVA = threading.RLock()
_RESERVAS = {}
_POR_IDENT = {}
_DEBITOS = {}
_DEBITOS_ID = id(_DEBITOS)
_GRUPOS_VERIFICADOS = set()
_BLOQUEIOS = {}
_SONDAS_ATIVAS = set()
_PROXIMA_SONDA = {}
_INTERVALO_SONDA = timedelta(seconds=5)
_VALIDADE_RECUSA_PREVIA = timedelta(minutes=5)
_REPETICOES = {}      # restrições do pedido -> fim da última conferência completa que terminou em recusa
_DECIDIR = None


def marcar_reinicio():
    """2026-12-09 (dono): reinicia estado em memória (para testes de leitura fresca após reinício)."""
    with _TRAVA:
        _DEBITOS.clear()
        _GRUPOS_VERIFICADOS.clear()
        _BLOQUEIOS.clear()
        _PROXIMA_SONDA.clear()
        _REPETICOES.clear()


def ligado():
    """O carrossel é a política permanente de admissão."""
    return True


def tarefas():
    return list(catalogo.PADRAO["tarefas"])


def no_piloto(tarefa):
    return catalogo.normalizar_tarefa(tarefa) in catalogo.PADRAO["tarefas"]


@contextmanager
def decisao_simulada(decisao=None, **campos):
    """2026-12-09 (dono): injeta uma decisão simulada (callable, dict, sequência ou kwargs) em piloto.decidir."""
    global _DECIDIR
    anterior = _DECIDIR
    if callable(decisao):
        _DECIDIR = decisao
    elif isinstance(decisao, (list, tuple)):
        fila = list(decisao)

        def _da_fila(tarefa, *, interativo, agora=None, tamanho=None, restricoes=None):
            if not fila:
                return {"ok": False, "espera_ate": None, "motivo": "fila de decisões simuladas vazia"}
            item = dict(fila.pop(0))
            return {**item, **campos}

        _DECIDIR = _da_fila
    else:
        base = dict(decisao) if isinstance(decisao, dict) else {"ok": True}
        fixa = {**base, **campos}
        _DECIDIR = lambda tarefa, *, interativo, agora=None, tamanho=None, restricoes=None: dict(fixa)
    try:
        yield
    finally:
        _DECIDIR = anterior


def _normalizar_simulada(d, tarefa, *, interativo, tamanho, restricoes, agora):
    saida = dict(d)
    if "ok" not in saida:
        saida["ok"] = True
    if not saida["ok"]:
        saida.setdefault("espera_ate", None)
        saida.setdefault("motivo", "Decisão simulada recusou a chamada.")
        return saida
    conta = saida["conta"]
    modelo = saida["modelo"]
    cfg = catalogo.ler()
    dados_conta = (cfg.get("contas") or {}).get(conta) or {}
    dados_modelo = (cfg.get("modelos") or {}).get(modelo) or {}
    fab = saida.get("fabricante") or dados_conta.get("fabricante") or (
        "claude" if conta.startswith("conta") else "codex" if AG.eh_codex(conta) else "gemini"
    )
    saida.setdefault("fabricante", fab)
    saida.setdefault("id_cli", dados_modelo.get("id_cli") or modelo)
    saida.setdefault("esforco", None if fab == "gemini" else dados_modelo.get("esforco"))
    saida.setdefault("capacidade", dados_conta.get("capacidade", 1.0))
    saida.setdefault("grupo", dados_modelo.get("grupo"))
    saida.setdefault("grupo_cota", catalogo.grupo_cota(cfg, conta))
    saida.setdefault("ident", uuid4().hex)
    saida["tarefa"] = tarefa
    saida["tamanho"] = tamanho
    saida["_interativo"] = interativo
    saida["_restricoes"] = restricoes
    if agora is not None:
        saida["_agora"] = agora
    saida.setdefault("_simulada", True)
    return saida


def _sincronizar_reinicio():
    global _DEBITOS_ID
    if id(_DEBITOS) != _DEBITOS_ID:
        _DEBITOS_ID = id(_DEBITOS)
        _GRUPOS_VERIFICADOS.clear()
        _BLOQUEIOS.clear()
        _PROXIMA_SONDA.clear()
        _REPETICOES.clear()


def _leitura_grupo(cfg, leituras, conta, modelo, chave_g, agora):
    leitura = cotas.leitura_do_grupo(cfg, leituras, conta, modelo, agora=agora)
    fab, _, gu = chave_g
    membros = cotas.membros_com_leitura(cfg, conta, leituras, fab, gu)
    if fab == "claude":
        voltas = []
        # 2026-12-09 (dono): lê bloqueios reais do grupo e as regras de cada perfil.
        try:
            salvas = Q.cota_por_identidade(conta, agora=agora, cfg=cfg, membros=membros) or {}
            voltas.append(cotas._dt_valor(salvas.get("bloqueado_ate")))
        except (OSError, AttributeError, TypeError, ValueError):
            pass
        if CC.arq().exists():
            restricoes = CC.ler().get("restricoes") or {}
            for membro in membros:
                try:
                    if CC.restricao(membro, agora):
                        r = restricoes.get(membro) or {}
                        ate_r = cotas._dt_valor(r.get("ate"))
                        if ate_r and ate_r > agora:
                            if r.get("so_noite") and Q.periodo_atual(agora) != "noturna":
                                ate_r = min(ate_r, Q.proxima(N.ROTINA_HORA, agora))
                            voltas.append(ate_r)
                except (OSError, AttributeError, TypeError, ValueError):
                    continue
    else:
        # 2026-12-09 (dono): o limite gravado corresponde ao grupo de uso do modelo ofertado.
        voltas = [AG.volta_cota(conta, agora, grupo=gu, cfg=cfg, membros_legados=membros)]
    da_leitura = (leitura or {}).pop("bloqueado_ate", None)
    da_leitura = cotas._dt_valor(da_leitura) if cotas._leitura_valida(leitura) else None
    voltas.extend((_BLOQUEIOS.get(chave_g), da_leitura))
    volta = max((v for v in voltas if v is not None and v > agora), default=None)
    if volta:
        return {**(leitura or {}), "bloqueado_ate": volta}
    _BLOQUEIOS.pop(chave_g, None)
    return leitura


def contas_com_login(cfg):
    disponiveis = set()
    for conta, dados in cfg["contas"].items():
        fabricante = dados["fabricante"]
        claude = fabricante == "claude"
        if not catalogo.conta_ligada(cfg, conta):
            continue
        if claude:
            ident = CC.identidade(conta) if CC.tem_credencial(conta) else {}
        elif conta not in AG.CONTAS:
            continue
        elif fabricante == "gemini":
            # O log pode rodar com a sessão aberta. A credencial continua no perfil.
            ident = catalogo._identidade_conta(conta, fabricante) if AG.tem_credencial_agy(conta) else {}
        else:
            ident = AG.identidade(conta)
        if ident.get("email"):
            disponiveis.add(conta)
    return disponiveis


def leituras_com_login(com_login, agora=None):
    return {c: l for c, l in cotas.leituras(agora).items() if c in com_login}


def _ofertas_candidatas(cfg, tarefa, inventario, restricoes, agora, grupo_exigido, com_login=None):
    if com_login is None:
        com_login = contas_com_login(cfg)
    contas_ok = set(restricoes["contas"]) if restricoes and restricoes.get("contas") is not None else None
    modelos_ok = set(restricoes["modelos"]) if restricoes and restricoes.get("modelos") is not None else None
    extra = N.tarefa_atual() in N.analises_extras
    em_uso = _contas_em_uso()
    candidatas = []
    for camada in catalogo.camadas_da_tarefa(cfg, tarefa):
        for conta, modelo in catalogo._ofertas_da_camada(cfg, camada, inventario, agora=agora, tarefa=tarefa):
            if conta not in com_login:
                continue
            if contas_ok is not None and conta not in contas_ok:
                continue
            id_cli = cfg["modelos"][modelo]["id_cli"]
            if modelos_ok is not None and modelo not in modelos_ok and id_cli not in modelos_ok:
                continue
            # 24/12/2026 (dono): a análise paralela nunca divide a conta com outra em andamento.
            # shortcut: dois agy no mesmo perfil não foram testados; liberar o Gemini depois de um ensaio.
            gemini = cfg["contas"][conta]["fabricante"] == "gemini"
            # A repetição (grupo_exigido) já devolveu a própria reserva: a conta em uso ali é de outra análise.
            if conta in em_uso and (gemini or N.em_paralelo()) or extra and gemini:
                continue
            chave_g = cotas.chave_grupo(cfg, conta, modelo)
            if grupo_exigido is None or chave_g == grupo_exigido:
                candidatas.append((conta, modelo, chave_g))
    return candidatas


def _contas_em_uso():
    return {item["conta"] for item in _POR_IDENT.values()}


def _reservas_por_grupo():
    por_grupo = {}
    for item in _POR_IDENT.values():
        chave_g = item["chave_cota"]
        tot = por_grupo.setdefault(chave_g, dict.fromkeys(_PERIODOS, 0.0))
        for periodo in _PERIODOS:
            tot[periodo] += item["previsto"][periodo]
    return por_grupo


def _debito_pendente(chave_g, leitura, agora):
    total = dict.fromkeys(_PERIODOS, 0.0)
    for periodo, fim, virada, custo in _DEBITOS.get(chave_g, ()):
        if cotas.cobre_periodo(leitura or {}, periodo, fim) or (virada is not None and virada <= agora):
            continue
        total[periodo] += custo
    return total


def _precisa_renovar(chave_g, leitura, deb, res, previsto, cfg, conta, agora, interativo, *,
                     queima_diurna=False, adiadas=None):
    bloqueado_ate = cotas._dt_valor((leitura or {}).get("bloqueado_ate"))
    if bloqueado_ate is not None and bloqueado_ate > agora:
        return False
    if (not leitura or not leitura.get("valida") or leitura.get("janela") is None
            or leitura.get("semana") is None or leitura.get("lido_em") is None):
        return True
    lido_em = cotas._dt_valor(leitura.get("lido_em"))
    if not interativo and chave_g not in _GRUPOS_VERIFICADOS:
        if lido_em is None or (agora - lido_em) >= timedelta(minutes=_FRESCO_REINICIO_MIN):
            return True
    limiar = getattr(N, "IA_RELER_DEBITO", 0.02)
    if deb["janela"] >= limiar - 1e-12 or deb["semana"] >= limiar - 1e-12:
        return True
    tetos = cotas.tetos(leitura, agora, noite=cotas.noite(agora),
                        interativo=interativo, queima_diurna=queima_diurna)
    if catalogo.em_teste(cfg["contas"][conta], agora):
        tetos = {**tetos, "janela": min(tetos["janela"], 0.70)}
    # Na consulta prévia automática, poupa a sonda se o uso medido e o custo
    # previsto já inviabilizam a oferta, mesmo sem reservas ou débitos.
    # Se nenhuma alternativa couber, consultar repete a seleção sem adiar sondas.
    if (adiadas is not None and not interativo and not queima_diurna and lido_em is not None
            and timedelta(0) <= agora - lido_em < _VALIDADE_RECUSA_PREVIA
            and cotas._leitura_valida(leitura)):
        for periodo, folga in seletor._folgas(leitura, tetos, previsto).items():
            virada = cotas._dt_valor(leitura.get(f"{periodo}_vira"))
            if folga < 0 and virada is not None and virada > agora:
                adiadas.add(chave_g)
                return False
    for periodo in _PERIODOS:
        teto_p = min(tetos[periodo], cotas.LIMITE_REAL)
        usado_p = (leitura.get(periodo) or 0.0) + deb[periodo] + res.get(periodo, 0.0)
        folga_p = teto_p - usado_p
        if folga_p < limiar + previsto[periodo] - 1e-12:
            return True
    return False


def _renovar_sonda(fab, conta, gu):
    try:
        with saude.sondagem(conta, datetime.now(), reverificar=False) as permitida:
            if permitida:
                if fab == "claude":
                    CC.ler_uso(conta)
                elif fab == "codex":
                    AG.ler_uso(conta, forcar=True)
                else:
                    AG.ler_uso(conta, grupo=gu)
    except Exception:
        pass


def decidir(tarefa, *, interativo, agora=None, tamanho=None, restricoes=None,
            _grupo_exigido=None, _leitura_minima=None):
    """Escolhe e reserva na mesma seção crítica, com leitura sob demanda fora da trava."""
    return _decidir(tarefa, interativo=interativo, agora=agora, tamanho=tamanho, restricoes=restricoes,
                    reservar=True, _grupo_exigido=_grupo_exigido, _leitura_minima=_leitura_minima)


def consultar(tarefa, *, interativo, agora=None, tamanho=None, restricoes=None):
    """13/12/2026 (dono): verifica as ofertas antes do preparo, sem ocupar cota."""
    pedido = dict(interativo=interativo, agora=agora, tamanho=tamanho, restricoes=restricoes, reservar=False)
    if interativo:
        return _decidir(tarefa, **pedido)
    medicao = consultas.Medicao(consultas.modo())
    decisao = _decidir(tarefa, **pedido, _medicao=medicao)
    chave = tarefa, repr(sorted((restricoes or {}).items(), key=lambda par: par[0]))
    ultima = _REPETICOES.get(chave)
    # 21/12/2026: com todas as contas esgotadas, cada processo da fila relia as 11 (~200 s). A releitura completa vale
    # para os próximos; cada um ainda é comparado com essas leituras pelo próprio porte.
    recente = ultima is not None and timedelta(0) <= (agora or datetime.now()) - ultima < _VALIDADE_RECUSA_PREVIA
    repetiu = bool(medicao.modo == "economizar" and medicao.grupos and not decisao["ok"] and not recente)
    if repetiu:
        # Uma recusa com leituras reaproveitadas não pode adiar a fila inteira.
        decisao = _decidir(tarefa, **pedido)
        if not decisao["ok"]:
            _REPETICOES[chave] = agora or datetime.now()
    medicao.concluir(tarefa, decisao, agora or datetime.now(), repetiu)
    return decisao


def _decidir(tarefa, *, interativo, agora, tamanho, restricoes, reservar,
             _grupo_exigido=None, _leitura_minima=None, _medicao=None):
    tarefa = catalogo.normalizar_tarefa(tarefa)
    if callable(_DECIDIR):
        d = _DECIDIR(tarefa, interativo=interativo, agora=agora, tamanho=tamanho, restricoes=restricoes)
        return _normalizar_simulada(d, tarefa, interativo=interativo, tamanho=tamanho,
                                    restricoes=restricoes, agora=agora)

    # 2026-12-09 (dono): só congela o relógio quando o chamador injeta a hora.
    agora_injetado = agora
    agora = agora_injetado or datetime.now()
    queima_diurna = bool((restricoes or {}).get("queima_diurna"))
    # 2026-12-09 (dono): identifica grupos que precisam de leitura nova antes de sair da trava.
    with _TRAVA:
        _sincronizar_reinicio()
        cfg = catalogo.ler_piloto()
        if camada := (restricoes or {}).get("camada"):
            cfg = {**cfg, "tarefas": {**cfg["tarefas"], tarefa: camada}}
        contas = cfg["contas"]
        inventario = descoberta.ler_inventario()
        inv_efetivo = inventario if inventario.get("contas") else {}
        com_login = contas_com_login(cfg) - saude.problemas().keys()
        candidatas = _ofertas_candidatas(cfg, tarefa, inv_efetivo, restricoes, agora, _grupo_exigido, com_login)
        leituras = leituras_com_login(com_login, agora)
        reservas_g = _reservas_por_grupo()
        custos = {}

        def custo(modelo, tarefa_c, conta_c):
            capacidade = contas[conta_c]["capacidade"]
            chave = modelo, tarefa_c, conta_c, capacidade
            if chave not in custos:
                custos[chave] = historico.custo_previsto(
                    modelo, tarefa_c, conta_c, capacidade,
                    agora=agora, tamanho=tamanho)
            return custos[chave]

        sondas, opcionais = {}, {}
        medir = (_medicao is not None and _medicao.modo != "normal"
                 and len({chave for _, _, chave in candidatas}) >= 2)
        with historico.usar_metadados(cfg):
            for conta, modelo, chave_g in candidatas:
                # 2026-12-09 (dono): decisões do mesmo grupo compartilham a sonda ativa e o intervalo curto.
                if (_leitura_minima is not None or chave_g in sondas or chave_g in _SONDAS_ATIVAS
                        or _PROXIMA_SONDA.get(chave_g, datetime.min) > agora):
                    continue
                leitura_g = _leitura_grupo(cfg, leituras, conta, modelo, chave_g, agora)
                # 13/12/2026 (dono): a queima só sonda ofertas com leitura válida na reta final diurna.
                if queima_diurna and (not cotas._leitura_valida(leitura_g)
                                      or not cotas.virada_da_queima_diurna(leitura_g, agora)):
                    continue
                deb = _debito_pendente(chave_g, leitura_g, agora)
                previsto = custo(modelo, tarefa, conta)
                adiada = set() if medir else None
                if _precisa_renovar(chave_g, leitura_g, deb, reservas_g.get(chave_g, {}),
                                    previsto, cfg, conta, agora, interativo, queima_diurna=queima_diurna,
                                    adiadas=adiada):
                    if chave_g in opcionais:  # outro modelo no mesmo grupo exige nova medição
                        opcionais.pop(chave_g)
                        _medicao.grupos.pop(chave_g)
                    sondas[chave_g] = (chave_g[0], conta, chave_g[2])
                elif adiada:
                    tetos = seletor._tetos_da_oferta(leitura_g, agora, False, contas[conta])
                    _medicao.anotar(chave_g, leitura_g, tetos, previsto)
                    opcionais.setdefault(chave_g, (chave_g[0], conta, chave_g[2]))
        if medir and _medicao.modo == "observar":
            sondas.update(opcionais)
        _SONDAS_ATIVAS.update(sondas)

    # Sonda fora da trava de admissão: uma sonda por grupo de cota.
    try:
        for fab, conta_sonda, gu in sondas.values():
            _renovar_sonda(fab, conta_sonda, gu)
    finally:
        if sondas:
            with _TRAVA:
                proxima = (agora_injetado or datetime.now()) + _INTERVALO_SONDA
                for chave_g in sondas:
                    _SONDAS_ATIVAS.discard(chave_g)
                    _PROXIMA_SONDA[chave_g] = proxima

    agora = agora_injetado or datetime.now()

    # 2026-12-08 (dono): o seletor vê as reservas em curso de todas as threads.
    with _TRAVA:
        _sincronizar_reinicio()
        cfg = catalogo.ler_piloto()
        if camada := (restricoes or {}).get("camada"):
            cfg = {**cfg, "tarefas": {**cfg["tarefas"], tarefa: camada}}
        contas = cfg["contas"]
        inventario = descoberta.ler_inventario()
        inv_efetivo = inventario if inventario.get("contas") else {}
        problemas = saude.problemas()
        com_login = contas_com_login(cfg) - problemas.keys()
        candidatas = _ofertas_candidatas(cfg, tarefa, inv_efetivo, restricoes, agora, _grupo_exigido, com_login)
        leituras_brutas = leituras_com_login(com_login, agora)
        reconciliadas = {}
        for conta, modelo, chave_g in candidatas:
            if chave_g in reconciliadas:
                continue
            leitura_g = _leitura_grupo(cfg, leituras_brutas, conta, modelo, chave_g, agora)
            if medir and _medicao.modo == "observar":
                _medicao.comparar(chave_g, leitura_g)
            if leitura_g is not None:
                leitura_g = _com_debito(chave_g, leitura_g, agora)
                lido_em = cotas._dt_valor(leitura_g.get("lido_em"))
                if _leitura_minima is not None and (lido_em is None or lido_em < _leitura_minima):
                    leitura_g = {**leitura_g, "valida": False, "motivo": "sem leitura nova para repetir"}
                if (not interativo and chave_g not in _GRUPOS_VERIFICADOS
                        and (lido_em is None or agora - lido_em >= timedelta(minutes=_FRESCO_REINICIO_MIN))):
                    leitura_g = {**leitura_g, "valida": False,
                                 "motivo": "sem leitura fresca após reinício"}
            reconciliadas[chave_g] = leitura_g

        reservas_g = _reservas_por_grupo()
        with historico.usar_metadados(cfg):
            def escolher(ofertas):
                return seletor.escolher(tarefa, interativo=interativo, agora=agora, cfg=cfg, leituras=reconciliadas,
                                        inventario=inv_efetivo, custo=custo,
                                        restricoes=restricoes,
                                        reservas={c: r.copy() for c, r in _RESERVAS.items()}, reservas_grupo=reservas_g,
                                        ofertas=ofertas, contas_problema=problemas)

            ofertas = {(conta, modelo) for conta, modelo, _ in candidatas}
            # 24/12/2026 (dono): prefere uma conta sem análise em andamento; divide só quando não há outra que caiba.
            em_uso = _contas_em_uso()
            livres = {oferta for oferta in ofertas if oferta[0] not in em_uso}
            d = escolher(livres or ofertas)
            if not d["ok"] and livres and livres != ofertas:
                d = escolher(ofertas)
            if not d["ok"]:
                return d
            if not reservar:
                return d
            conta, modelo = d["conta"], d["modelo"]
            chave_cota = cotas.chave_grupo(cfg, conta, modelo)
            leitura = {**(reconciliadas.get(chave_cota) or {}), "conta": conta}
            limites = seletor._tetos_da_oferta(leitura, agora, interativo, contas[conta])
            # 2026-12-09 (dono): só a primeira admissão de lote encerra a exigência de frescor pós-reinício.
            if not interativo:
                _GRUPOS_VERIFICADOS.add(chave_cota)
            previsto = custo(modelo, tarefa, conta)
        ident = uuid4().hex
        concorrente = False
        for item in _POR_IDENT.values():
            if item["chave_cota"] == chave_cota:
                item["concorrente"] = True
                concorrente = True
        _POR_IDENT[ident] = {
            "conta": conta, "previsto": previsto,
            "chave_cota": chave_cota, "concorrente": concorrente,
            "vaga": N.tarefa_atual(), "unidade": sei_unidades.ativa(), "desde": time.time(),
        }
        total = _RESERVAS.setdefault(conta, dict.fromkeys(_PERIODOS, 0.0))
        for periodo in _PERIODOS:
            total[periodo] += previsto[periodo]
        return {
            **d,
            "ident": ident,
            "tarefa": tarefa,
            "fabricante": contas[conta]["fabricante"],
            "capacidade": contas[conta]["capacidade"],
            "grupo": cfg["modelos"][modelo].get("grupo"),
            "grupo_cota": chave_cota[1],
            "tamanho": tamanho,
            "previsto": previsto,
            "concorrente": concorrente,
            "_chave_cota": chave_cota,
            "_cfg": cfg,
            "_admissao_cota": (cotas.proxima_virada_semanal(leitura.get("semana_vira"), agora), limites),
            "_interativo": interativo,
            "_restricoes": restricoes,
            **({"_virada_queima": reconciliadas[chave_cota]["semana_vira"]} if queima_diurna else {}),
            **({"_agora": agora_injetado} if agora_injetado is not None else {}),
        }


def _com_debito(chave_cota, leitura, agora):
    # 2026-12-08 (dono): até a próxima leitura, o custo estimado continua ocupando cota.
    atual = leitura.copy()
    pendentes = []
    for periodo, fim, virada, custo in _DEBITOS.get(chave_cota, ()):
        if cotas.cobre_periodo(leitura or {}, periodo, fim) or (virada is not None and virada <= agora):
            continue
        pendentes.append((periodo, fim, virada, custo))
        if atual.get(periodo) is not None:
            atual[periodo] += custo
    if pendentes:
        _DEBITOS[chave_cota] = pendentes
    else:
        _DEBITOS.pop(chave_cota, None)
    return atual


def liberar(ident):
    with _TRAVA:
        reserva = _POR_IDENT.pop(ident, None)
        if reserva is None:
            return
        conta, previsto = reserva["conta"], reserva["previsto"]
        if any(item["conta"] == conta for item in _POR_IDENT.values()):
            for periodo in _PERIODOS:
                _RESERVAS[conta][periodo] -= previsto[periodo]
        else:
            _RESERVAS.pop(conta, None)


def validar_claude(slot):
    # 2026-12-08 (dono): verifica o perfil selecionado sem trocar o Claude ativo.
    # 2026-12-09 (dono): com piloto, disponibilidade do perfil vem do catálogo.
    pasta = CC.pasta(slot)
    if pasta is None or not pasta.is_dir():
        return "Perfil do Claude indisponível."
    if not catalogo.conta_ligada(catalogo.ler_piloto(), slot):
        return "Perfil do Claude indisponível."
    pode, motivo = Q.limite_real_do_perfil(slot)
    return "" if pode else motivo or "Conta sem cota agora."


def _medir(d, agora=None):
    agora_dt = agora if agora is not None else d.get("_agora")
    leituras = cotas.leituras(agora_dt)
    cfg = d.get("_cfg")
    if cfg is not None:
        return cotas.leitura_do_grupo(cfg, leituras, d["conta"], d["modelo"], agora=agora_dt) or {}
    leitura = leituras.get(d["conta"], {})
    grupo = d.get("grupo")
    if grupo and isinstance(leitura.get("grupos"), dict) and grupo in leitura["grupos"]:
        return leitura["grupos"][grupo]
    if grupo and leitura.get("grupo") not in (None, grupo):
        return {}
    return leitura


def preparar_tentativa(d, agora=None, *, revalidar=True):
    """Atualiza a medida antes do CLI, depois da espera pela vaga."""
    if d is not None:
        hora_fixa = agora or d.get("_agora")
        instante = hora_fixa or datetime.now()
        d["_antes"] = _medir(d, agora=instante)
        # 12/12 (dono): leitura de antes com mais de 15 min mistura outros usos e o cartão a descarta: relê.
        lido = cotas._dt_valor(d["_antes"].get("lido_em"))
        if _sonda_permitida(d) and (lido is None or instante - lido > timedelta(minutes=15)):
            _sondar(d)
            instante = hora_fixa or datetime.now()
            d["_antes"] = _medir(d, agora=instante)
        d["_inicio"] = hora_fixa or datetime.now()
        d["_inicio_mono"] = time.monotonic()
        if revalidar and "_admissao_cota" in d:
            _revalidar_tentativa(d, d["_inicio"])


def _revalidar_tentativa(d, agora):
    from jasei.analise import EsperaIA

    anterior, tetos_anteriores = d["_admissao_cota"]
    conta, chave = d["conta"], d["_chave_cota"]
    interativo = d["_interativo"]
    dados_conta = d["_cfg"]["contas"][conta]
    leitura = {**d["_antes"], "conta": conta}
    motivo, espera_ate = "", None
    with _TRAVA:
        vira = leitura.get("semana_vira")
        if problema := saude.problemas().get(conta):
            motivo = saude.motivo_descarte(problema)
        elif not cotas._leitura_valida(leitura):
            motivo = leitura.get("motivo") or "sem leitura válida antes do CLI"
        elif vira is not None and vira <= agora and leitura["semana"] > 0:
            motivo = "semana já virou e o percentual ainda não zerou"
        else:
            leitura = _com_debito(chave, leitura, agora)
            limites = seletor._tetos_da_oferta(leitura, agora, interativo, dados_conta)
            atual = cotas.proxima_virada_semanal(vira, agora)
            adicional = _reservas_por_grupo().get(chave, d["previsto"])
            bloqueio = max(filter(None, (_BLOQUEIOS.get(chave), leitura.get("bloqueado_ate"))), default=None)
            queima = (d.get("_restricoes") or {}).get("queima_diurna")
            if queima and (agora >= d["_virada_queima"] or not cotas.virada_da_queima_diurna(leitura, agora)):
                motivo = "fora da reta final diurna"
            elif anterior is not None and atual != anterior and any(
                    limites[p] != tetos_anteriores[p] for p in _PERIODOS):
                motivo = "a virada semanal mudou o teto antes do CLI"
            elif bloqueio is not None and bloqueio > agora:
                motivo = f"conta bloqueada até {bloqueio:%H:%M}"
            elif min(seletor._folgas(leitura, limites, adicional).values()) < 0:
                motivo = "uso projetado acima do teto antes do CLI"
            if motivo and not queima:
                espera_ate = seletor._proxima_virada(leitura, agora, adicional, interativo,
                                                     dados_conta=dados_conta, bloqueado_ate=bloqueio)
        if motivo:
            liberar(d["ident"])
    if motivo:
        raise EsperaIA({"motivo": motivo, "espera_ate": espera_ate}, item=d.get("_item", ""),
                       etapa=d.get("_etapa", ""), tarefa=d["tarefa"], tamanho=d["tamanho"])


def iniciar(d):
    """Marca que o subprocesso iniciou. Uma exceção posterior conta como erro."""
    if d is not None:
        d["resultado"] = "erro"


MEDIR_DEPOIS_NOS_TESTES = False


def _sonda_permitida(d):
    if not d or d.get("_simulada") or d.get("_agora") is not None:
        return False
    return "unittest" not in sys.modules or MEDIR_DEPOIS_NOS_TESTES


def _sondar(d):
    """Uma sonda por grupo de cota de cada vez, fora da trava."""
    chave = tuple(d.get("_chave_cota") or (d.get("fabricante", ""), d.get("conta", ""), d.get("grupo") or ""))
    with _TRAVA:
        if chave in _SONDAS_ATIVAS:          # outra sonda do grupo já está lendo
            return
        _SONDAS_ATIVAS.add(chave)
    try:
        _renovar_sonda(chave[0], d["conta"], chave[2])
    finally:
        with _TRAVA:
            _SONDAS_ATIVAS.discard(chave)


def ler_depois_do_ok(d):
    """12/12 (dono): o cartão "Uso das IAs" mede antes de a análise ser marcada ok; lê já aqui, e o
    concluir aproveita a mesma leitura (o _fim marcado impede a segunda sonda)."""
    if d is not None and d.get("resultado") in ("erro", "ok"):
        _ler_depois(d, exigir_ok=False)


def _ler_depois(d, *, exigir_ok=True):
    """12/12 (dono): lê a conta logo após a chamada, fora da trava. Sem isso o "depois" era o cache de antes,
    descartado por medidas_da_chamada, e a previsão de custo nunca saía da semente."""
    # Só "ok" ensina a previsão (historico._amostra_valida); erro e limite não pagam a sonda (Astra, 12/12).
    if not _sonda_permitida(d) or (exigir_ok and d.get("resultado") != "ok") or "_fim" in d:
        return
    # lido_em vem em segundos: o fim truncado deixa a leitura da sonda valer (cobre_periodo exige lido_em >= fim).
    d["_fim"] = datetime.now().replace(microsecond=0)
    _sondar(d)


def concluir(d, *, agora=None):
    """Registra uma tentativa iniciada, inclusive antes de uma repetição interna."""
    resultado = d.pop("resultado", None)
    if resultado is None:
        return
    agora_dt = agora or d.get("_agora")
    fim = agora_dt or d.pop("_fim", None) or datetime.now()
    inicio = d.get("_inicio") or fim
    antes = d.get("_antes") or {}
    depois = _medir(d, agora=agora_dt)
    medidas = cotas.medidas_da_chamada(antes, depois, inicio, fim)
    dur_dt = max(0.0, (fim - inicio).total_seconds())
    dur_mono = max(0.0, time.monotonic() - d["_inicio_mono"]) if "_inicio_mono" in d else 0.0
    duracao_s = round(max(dur_dt, dur_mono), 3)
    with _TRAVA:
        info = _POR_IDENT.get(d.get("ident"))
        if info is not None:
            previsto = info["previsto"]
            chave_cota = info["chave_cota"]
            concorrente = bool(info["concorrente"] or d.get("concorrente"))
        else:
            previsto = d.get("previsto") or dict.fromkeys(_PERIODOS, 0.0)
            chave_cota = d.get("_chave_cota") or (
                d.get("fabricante", ""), d.get("grupo_cota") or d.get("conta", ""), d.get("grupo") or ""
            )
            concorrente = bool(d.get("concorrente"))
        if not d.get("_simulada"):
            for periodo in _PERIODOS:
                if periodo in medidas["depois"]:
                    continue
                virada = antes.get(f"{periodo}_vira")
                if virada is not None and virada <= fim:
                    virada = None
                _DEBITOS.setdefault(chave_cota, []).append((periodo, fim, virada, previsto[periodo]))
        if resultado == "limite" and d.get("bloqueado_ate"):
            _BLOQUEIOS[chave_cota] = max(_BLOQUEIOS.get(chave_cota, datetime.min), d["bloqueado_ate"])
        tamanho = d.get("tamanho")
        evento = {
            "tarefa": d["tarefa"],
            "conta": d["conta"],
            "modelo": d["modelo"],
            "id_cli": d["id_cli"],
            "capacidade": d.get("capacidade"),
            "esforco": d.get("esforco"),
            "tamanho": tamanho,
            "faixa": historico.faixa_de_tamanho(tamanho),
            "custo_previsto": previsto,
            "duracao_s": duracao_s,
            "viradas_previstas": {p: v.isoformat() for p in _PERIODOS
                                  if (v := cotas._dt_valor(antes.get(f"{p}_vira")))},
            "concorrente": concorrente,
            "resultado": resultado,
            **medidas,
        }
        historico.registrar(evento)


def encerrar_tentativa(d, resultado="erro", *, agora=None):
    """2026-12-09 (dono): fecha a tentativa no histórico/débito e libera a reserva (para repetição)."""
    if d is None:
        return
    if "resultado" in d:
        d["resultado"] = resultado
    if agora is None:
        _ler_depois(d)
    with _TRAVA:
        try:
            concluir(d, agora=agora)
        finally:
            if d.get("ident"):
                liberar(d["ident"])


def readmitir(d, *, contas, grupo, leitura_minima, agora=None):
    """2026-12-09 (dono): solicita nova decisão do seletor para repetição e atualiza d in-place."""
    if d is None:
        return {"ok": False, "espera_ate": None, "motivo": "sem decisão anterior"}
    restr = dict(d.get("_restricoes") or {})
    permitidas = set(contas)
    if restr.get("contas") is not None:
        permitidas &= set(restr["contas"])
    restr["contas"] = sorted(permitidas)
    nova = decidir(
        d["tarefa"],
        interativo=bool(d.get("_interativo")),
        agora=agora if agora is not None else d.get("_agora"),
        tamanho=d.get("tamanho"),
        restricoes=restr or None,
        _grupo_exigido=grupo,
        _leitura_minima=leitura_minima,
    )
    if not nova.get("ok"):
        return nova
    if nova["conta"] not in permitidas or nova.get("fabricante") != "gemini":
        liberar(nova.get("ident"))
        return {"ok": False, "espera_ate": None, "motivo": "executor indisponível para repetir"}
    for chave in ("ident", "conta", "fabricante", "modelo", "id_cli", "esforco", "camada",
                  "capacidade", "grupo", "grupo_cota", "previsto", "concorrente",
                  "_chave_cota", "_cfg", "_simulada", "_admissao_cota", "_virada_queima"):
        if chave in nova:
            d[chave] = nova[chave]
    d.pop("resultado", None)
    d.pop("_antes", None)
    d.pop("_inicio", None)
    d.pop("_inicio_mono", None)
    return nova


@contextmanager
def chamada(tarefa, *, interativo, tamanho=None, restricoes=None, agora=None):
    d = decidir(tarefa, interativo=interativo, agora=agora, tamanho=tamanho, restricoes=restricoes)
    if not d["ok"]:
        yield d
        return
    # 13/12/2026 (dono): a chamada termina até a virada da conta escolhida, mesmo se outra virar mais tarde.
    vaga = N.tarefa_atual()
    prazo_anterior = vaga.prazo_claude
    vira = d.get("_virada_queima")
    if vira is not None:
        vaga.prazo_claude = min(vira.timestamp(), prazo_anterior or float("inf"))
    try:
        preparar_tentativa(d, agora=agora, revalidar=False)
        yield d
    finally:
        if vira is not None:
            vaga.prazo_claude = prazo_anterior
        if agora is None:
            _ler_depois(d)
        with _TRAVA:
            try:
                concluir(d, agora=agora)
            finally:
                liberar(d.get("ident"))
