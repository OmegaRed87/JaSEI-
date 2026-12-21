"""Medição local da economia de consultas de uso antes da admissão da fila."""
from collections import Counter
from datetime import datetime
import json
import threading

from jasei import nucleo as N
from jasei.ia import cotas, seletor

MODOS = {"observar": "Observar", "economizar": "Economizar", "normal": "Padrão anterior"}
_LOCK = threading.Lock()
_TOTAIS = Counter()
_RECENTES = {}


def _arquivo():
    return N.BASE / "estado" / "_consultas_ia.json"


def modo():
    try:
        valor = json.loads(_arquivo().read_text(encoding="utf-8"))
        if isinstance(valor, str) and valor in MODOS:
            return valor
    except (OSError, ValueError):
        pass
    return "observar"


def definir(valor):
    if valor not in MODOS:
        raise ValueError("Modo de consultas inválido.")
    with _LOCK:
        N._gravar_json_atomico(_arquivo(), valor)
    N.evento("consultas_ia", etapa="modo", modo=valor)


class Medicao:
    """Uma oferta sem folga não dispensa a leitura de outra que compartilha a cota."""

    def __init__(self, modo_atual):
        self.modo = modo_atual
        self.grupos = {}
        self.renovados = set()
        self.liberados = set()

    def anotar(self, chave, leitura, tetos, previsto):
        self.grupos.setdefault(chave, []).append((cotas._dt_valor(leitura.get("lido_em")), tetos, previsto))

    def comparar(self, chave, leitura):
        if chave not in self.grupos or not cotas._leitura_valida(leitura):
            return
        nova = cotas._dt_valor(leitura.get("lido_em"))
        for antiga, tetos, previsto in self.grupos[chave]:
            if antiga is None or nova is None or nova <= antiga:
                continue
            self.renovados.add(chave)
            if min(seletor._folgas(leitura, tetos, previsto).values()) >= 0:
                self.liberados.add(chave)

    def concluir(self, tarefa, decisao, agora, repetiu):
        campos = dict(candidatas=len(self.grupos), novas=len(self.renovados), liberadas=len(self.liberados),
                      poupadas=len(self.grupos) if self.modo == "economizar" and not repetiu else 0,
                      reconsultas=int(repetiu))
        with _LOCK:
            _RECENTES[tarefa] = (agora, bool(decisao.get("ok")), decisao.get("espera_ate"))
            _TOTAIS.update(campos)
        if self.grupos:
            N.evento("consultas_ia", etapa="previa", tarefa=tarefa, modo=self.modo, **campos)


def resumo(agora):
    with _LOCK:
        totais = _TOTAIS.copy()
        ultimas = sorted(_RECENTES.items(), key=lambda par: par[1][0], reverse=True)[:3]
    linhas = [f"Consultas antes da fila · <b>{MODOS[modo()]}</b>"]
    if totais["candidatas"]:
        linhas.append(f"Desde o início do bot · {totais['poupadas']} poupadas · "
                      f"{totais['liberadas']} de {totais['novas']} releituras voltaram a caber nos tetos")
    for tarefa, (quando, ok, ate) in ultimas:
        idade = int((agora - quando).total_seconds() // 60)
        if not 0 <= idade < 60:
            continue
        estado = "havia oferta" if ok else "sem oferta disponível"
        if not ok and isinstance(ate, datetime) and ate > agora:
            estado += f" · tentar a partir de {ate:%d/%m %H:%M}"
        linhas.append(f"• {N.esc(tarefa)} há {idade} min · {estado}")
    return linhas
