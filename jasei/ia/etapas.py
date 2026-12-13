"""Manifesto de retomada por etapas, por processo e tarefa."""
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import threading

import sei_unidades
from sei_texto import so_digitos
from jasei import nucleo as N


VERSAO = 1
_TAREFA_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_TRAVAS_GERAL = threading.Lock()
_TRAVAS: dict[str, threading.RLock] = {}


def _caminho(processo, tarefa) -> Path:
    digitos = so_digitos(str(processo or ""))
    if not digitos:
        raise ValueError("Número de processo inválido.")
    if not isinstance(tarefa, str) or not _TAREFA_RE.fullmatch(tarefa):
        raise ValueError("Tarefa inválida.")
    return sei_unidades.estado(f"ia_etapas/{digitos}/{tarefa}.json")


def _trava(caminho: Path) -> threading.RLock:
    chave = os.path.abspath(caminho)
    with _TRAVAS_GERAL:
        trava = _TRAVAS.get(chave)
        if trava is None:
            trava = threading.RLock()
            _TRAVAS[chave] = trava
        return trava


def _dedup_chaves(chaves) -> list[str]:
    vistas = set()
    saida = []
    for item in chaves or ():
        chave = str(item)
        if not chave or chave in vistas:
            continue
        vistas.add(chave)
        saida.append(chave)
    return saida


def _agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _ler_arquivo(caminho: Path) -> dict | None:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _importar_parcial_antiga(digitos, assinatura):
    """2026-12-09 (dono): importa o contador legado. A fila antiga não comprova leitura de item."""
    antiga = _ler_arquivo(sei_unidades.estado(f"minuciosas_parciais/{digitos}.json")) or {}
    ids = antiga.get("ids")
    if isinstance(ids, list) and isinstance(assinatura, dict):
        anteriores = {str(id_doc) for id_doc in ids}
        if any(isinstance(item, dict) and item.get("id") and str(item["id"]) not in anteriores
               for item in assinatura.values()):
            return 0
    try:
        return max(0, int(antiga.get("sem_avanco") or 0))
    except (ValueError, TypeError):
        return 0


def ler(processo, tarefa) -> dict | None:
    """Lê o manifesto sem criar arquivo em disco."""
    caminho = _caminho(processo, tarefa)
    with _trava(caminho):
        dados = _ler_arquivo(caminho)
        return deepcopy(dados) if dados is not None else None


def abrir(processo, tarefa, *, assinatura, pendentes) -> dict:
    """2026-12-09 (dono): abre ou revalida o manifesto; assinatura nova invalida só o que saiu do conjunto."""
    caminho = _caminho(processo, tarefa)
    with _trava(caminho):
        chaves = _dedup_chaves(pendentes)
        existente = _ler_arquivo(caminho)
        if existente is not None:
            if existente.get("assinatura_insumos") == assinatura:
                return deepcopy(existente)
            desejadas = set(chaves)
            concluidos_ant = existente.get("concluidos") or {}
            concluidos = {
                k: v for k, v in concluidos_ant.items()
                if k in desejadas and isinstance(v, dict)
            }
            novos_pendentes = [k for k in chaves if k not in concluidos]
            antiga_sem_inventario = existente.get("assinatura_insumos") is None
            existente["assinatura_insumos"] = assinatura
            existente["pendentes"] = novos_pendentes
            existente["concluidos"] = concluidos
            existente["etapa"] = "concluido" if not novos_pendentes else "em_andamento"
            # 13/12/2026 (dono): a espera inicial pode ter sido gravada antes de inventariar a coleta.
            existente["sem_avanco"] = (
                _importar_parcial_antiga(so_digitos(str(processo)), assinatura)
                if tarefa == "minuciosa" and antiga_sem_inventario else 0)
            existente["espera_ate"] = None
            existente["previsao_virada"] = None
            existente["motivo"] = ""
            existente.pop("diagnostico_espera", None)
            N._gravar_json_atomico(caminho, existente, indent=2)
            return deepcopy(existente)

        sem_avanco_ini = _importar_parcial_antiga(so_digitos(str(processo)), assinatura) if tarefa == "minuciosa" else 0

        manifesto = {
            "versao": VERSAO,
            "unidade": sei_unidades.ativa(),
            "processo": str(processo),
            "tarefa": tarefa,
            "assinatura_insumos": assinatura,
            "etapa": "concluido" if not chaves and (tarefa != "minuciosa" or assinatura is not None) else "em_andamento",
            "pendentes": chaves,
            "concluidos": {},
            "sem_avanco": sem_avanco_ini,
            "espera_ate": None,
            "previsao_virada": None,
            "motivo": "",
            "ultima_tentativa": None,
        }
        N._gravar_json_atomico(caminho, manifesto, indent=2)
        return deepcopy(manifesto)


def confirmar(processo, tarefa, chave, *, ref, conta=None, modelo=None) -> dict:
    """2026-12-09 (dono): tira a chave de pendentes e a põe em concluídos de forma idempotente."""
    caminho = _caminho(processo, tarefa)
    with _trava(caminho):
        m = _ler_arquivo(caminho)
        if m is None:
            raise FileNotFoundError(f"Manifesto não aberto para {processo}/{tarefa}.")
        chave_s = str(chave)
        ref_txt = str(ref)
        concluidos = m.setdefault("concluidos", {})
        pendentes = list(m.get("pendentes") or [])
        atual = concluidos.get(chave_s)
        if (isinstance(atual, dict) and atual.get("ref") == ref_txt
                and atual.get("conta") == conta and atual.get("modelo") == modelo):
            if chave_s in pendentes:
                m["pendentes"] = [k for k in pendentes if k != chave_s]
                m["etapa"] = "concluido" if not m["pendentes"] else "em_andamento"
                N._gravar_json_atomico(caminho, m, indent=2)
            return deepcopy(m)

        m["pendentes"] = [k for k in pendentes if k != chave_s]
        em = atual.get("em") if isinstance(atual, dict) and atual.get("em") else _agora_iso()
        concluidos[chave_s] = {"ref": ref_txt, "em": em, "conta": conta, "modelo": modelo}
        m["etapa"] = "concluido" if not m["pendentes"] else "em_andamento"
        N._gravar_json_atomico(caminho, m, indent=2)
        return deepcopy(m)


def registrar_tentativa(processo, tarefa, *, avancou: bool | None, espera_ate=None, motivo="",
                        previsao_virada=None, diagnostico=None) -> dict:
    """2026-12-09 (dono): atualiza sem_avanco (avancou=None preserva em espera de cota)."""
    caminho = _caminho(processo, tarefa)
    with _trava(caminho):
        m = _ler_arquivo(caminho)
        if m is None:
            raise FileNotFoundError(f"Manifesto não aberto para {processo}/{tarefa}.")
        if avancou is True:
            m["sem_avanco"] = 0
        elif avancou is False:
            m["sem_avanco"] = int(m.get("sem_avanco") or 0) + 1
        m["espera_ate"] = espera_ate.isoformat() if isinstance(espera_ate, datetime) else espera_ate
        m["previsao_virada"] = (previsao_virada.isoformat() if isinstance(previsao_virada, datetime)
                                else previsao_virada)
        m["motivo"] = str(motivo or "")
        if diagnostico:
            m["diagnostico_espera"] = diagnostico
        else:
            m.pop("diagnostico_espera", None)
        m["ultima_tentativa"] = _agora_iso()
        N._gravar_json_atomico(caminho, m, indent=2)
        return deepcopy(m)


def faltam(processo, tarefa) -> list[str]:
    """Devolve a lista de chaves ainda pendentes."""
    m = ler(processo, tarefa)
    return list(m.get("pendentes") or []) if m is not None else []


def concluido(processo, tarefa) -> bool:
    """Indica se o manifesto existe e não há mais pendências."""
    m = ler(processo, tarefa)
    return bool(m is not None and not (m.get("pendentes") or [])
                and (tarefa != "minuciosa" or m.get("assinatura_insumos") is not None))


def encerrar(processo, tarefa) -> None:
    """Remove o manifesto quando a análise final é publicada."""
    caminho = _caminho(processo, tarefa)
    with _trava(caminho):
        caminho.unlink(missing_ok=True)
        try:
            caminho.parent.rmdir()
        except OSError:
            pass
