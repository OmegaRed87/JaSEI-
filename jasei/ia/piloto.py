"""Chave, admissão e histórico das chamadas do carrossel piloto."""
import json
import threading
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei.ia import catalogo, cotas, descoberta, historico, seletor


_TAREFAS = ("triagem", "contexto", "dom", "pergunta")
_PERIODOS = ("janela", "semana")
_TRAVA = threading.RLock()
_RESERVAS = {}
_POR_IDENT = {}
_DEBITOS = {}


def _caminho():
    return N.BASE / "estado" / "ia_piloto.json"


def _estado():
    try:
        dados = json.loads(_caminho().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dados = {}
    if not isinstance(dados, dict):
        dados = {}
    lista = dados.get("tarefas", _TAREFAS)
    if not isinstance(lista, (list, tuple)):
        lista = _TAREFAS
    return {"ligado": dados.get("ligado") is True, "tarefas": [t for t in lista if t in _TAREFAS]}


def ligado():
    return _estado()["ligado"]


def tarefas():
    return _estado()["tarefas"]


def ligar(valor: bool):
    # 2026-12-08 (dono): começa desligado e conserva a lista de tarefas ao alternar.
    with _TRAVA:
        N._gravar_json_atomico(_caminho(), {**_estado(), "ligado": bool(valor)})


def alternar():
    with _TRAVA:
        ligar(not ligado())


def no_piloto(tarefa):
    estado = _estado()
    return estado["ligado"] and tarefa in estado["tarefas"]


def decidir(tarefa, *, interativo, agora=None):
    """Escolhe e reserva na mesma seção crítica."""
    agora = agora or datetime.now()
    # 2026-12-08 (dono): o seletor vê as reservas em curso de todas as threads.
    with _TRAVA:
        cfg = catalogo.ler()
        contas = cfg["contas"]
        leituras = {
            conta: leitura for conta, leitura in cotas.leituras(agora).items()
            if conta in contas and (CC.ligado(conta) if contas[conta]["fabricante"] == "claude"
                                     else AG.ligada(conta))
        }
        for conta, leitura in leituras.items():
            leituras[conta] = _com_debito(conta, leitura, agora)
        inventario = descoberta.ler_inventario()
        custos = {}

        def custo(modelo, tarefa, conta):
            chave = modelo, tarefa, conta
            if chave not in custos:
                custos[chave] = historico.custo_previsto(
                    modelo, tarefa, conta, contas[conta]["capacidade"], agora=agora)
            return custos[chave]

        d = seletor.escolher(tarefa, interativo=interativo, agora=agora, cfg=cfg, leituras=leituras,
                            inventario=inventario if inventario.get("contas") else {},
                            custo=custo, reservas={c: r.copy() for c, r in _RESERVAS.items()})
        if not d["ok"]:
            return d
        conta, modelo = d["conta"], d["modelo"]
        previsto = custo(modelo, tarefa, conta)
        ident = uuid4().hex
        _POR_IDENT[ident] = conta, previsto
        total = _RESERVAS.setdefault(conta, dict.fromkeys(_PERIODOS, 0.0))
        for periodo in _PERIODOS:
            total[periodo] += previsto[periodo]
        return {**d, "ident": ident, "tarefa": tarefa, "fabricante": contas[conta]["fabricante"],
                "capacidade": contas[conta]["capacidade"], "grupo": cfg["modelos"][modelo].get("grupo")}


def _com_debito(conta, leitura, agora):
    # 2026-12-08 (dono): até a próxima leitura, o custo estimado continua ocupando cota.
    atual = leitura.copy()
    pendentes = []
    for periodo, fim, virada, custo in _DEBITOS.get(conta, ()):
        lido = leitura.get("lido_em")
        if (lido is not None and lido >= fim) or (virada is not None and virada <= agora):
            continue
        pendentes.append((periodo, fim, virada, custo))
        atual[periodo] = (atual.get(periodo) or 0.0) + custo
    if pendentes:
        _DEBITOS[conta] = pendentes
    else:
        _DEBITOS.pop(conta, None)
    return atual


def liberar(ident):
    with _TRAVA:
        reserva = _POR_IDENT.pop(ident, None)
        if reserva is None:
            return
        conta, previsto = reserva
        if any(c == conta for c, _ in _POR_IDENT.values()):
            for periodo in _PERIODOS:
                _RESERVAS[conta][periodo] -= previsto[periodo]
        else:
            del _RESERVAS[conta]


def validar_claude(slot):
    # 2026-12-08 (dono): verifica o perfil selecionado sem trocar o Claude ativo.
    pasta = CC.pasta(slot)
    if pasta is None or not pasta.is_dir() or not CC.ligado(slot):
        return "Perfil do Claude indisponível."
    pode, motivo = Q.cota_permite(so_limite_real=True, regra_manha=False, perfil=slot)
    return "" if pode else motivo or "Conta sem cota agora."


def _medir(d):
    leitura = cotas.leituras().get(d["conta"], {})
    if d.get("grupo") and leitura.get("grupo") not in (None, d["grupo"]):
        return {}
    return leitura


def preparar_tentativa(d):
    """Atualiza a medida antes do CLI, depois da espera pela vaga."""
    if d is not None:
        d["_inicio"], d["_antes"] = datetime.now(), _medir(d)


def iniciar(d):
    """Marca que o subprocesso iniciou. Uma exceção posterior conta como erro."""
    if d is not None:
        d["resultado"] = "erro"


def concluir(d):
    """Registra uma tentativa iniciada, inclusive antes de uma repetição interna."""
    resultado = d.pop("resultado", None)
    if resultado is None:
        return
    fim = datetime.now()
    antes, depois = d["_antes"], _medir(d)
    medidas = cotas.medidas_da_chamada(antes, depois, d["_inicio"], fim)
    with _TRAVA:
        _, previsto = _POR_IDENT[d["ident"]]
        for periodo in _PERIODOS:
            if periodo in medidas["depois"]:
                continue
            virada = antes.get(f"{periodo}_vira")
            if virada is not None and virada <= d["_inicio"]:
                virada = None
            _DEBITOS.setdefault(d["conta"], []).append((periodo, fim, virada, previsto[periodo]))
        evento = {k: d[k] for k in ("tarefa", "conta", "modelo", "id_cli", "capacidade")}
        historico.registrar({**evento, "resultado": resultado, **medidas})


@contextmanager
def chamada(tarefa, *, interativo, agora=None):
    d = decidir(tarefa, interativo=interativo, agora=agora)
    if not d["ok"]:
        yield d
        return
    try:
        preparar_tentativa(d)
        yield d
    finally:
        with _TRAVA:
            try:
                concluir(d)
            finally:
                liberar(d["ident"])
