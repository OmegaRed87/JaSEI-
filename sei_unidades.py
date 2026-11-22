"""Unidades do Já SEI! (DIRPPO, GERCON, GEREST, GERAAM…): perfis, pasta de dados e a unidade ativa.

A GEREST continua em ~/sei_coleta (BASE); as outras têm ~/sei_coleta/unidades/<SIGLA>/ com caixa/, estado/,
envios/, minutas/ e relatorios/ próprios. A unidade ativa é por thread (cada atendimento e cada tarefa de fundo
roda na sua); fora disso vale a variável SEI_UNIDADE (subprocessos) ou a GEREST.
"""
import contextlib
import json
import os
import threading
from pathlib import Path

BASE = Path.home() / "sei_coleta"
PERFIS_DIR = Path(__file__).resolve().parent / "unidades"
PADRAO = "GEREST"
SUBPASTAS = ("caixa", "estado", "envios", "minutas", "relatorios")
ESTADO_GLOBAL = {"_afastamentos.json", "_conta_claude.json", "_cota_claude.json", "_cotas", "_dom.json",
                 "_fundo_pausa.json", "_geocode.json", "_hipoteses_legais.json", "_manutencao.json",
                 "_melhorias.json", "_rotina.json", "_teclado.json", "_tipos_documento.json", "_usuarios.json",
                 "_ultima_hipotese.json", "_unidade_ativa.json"}

_LOCAL = threading.local()
_PERFIS = None


def perfis():
    """{sigla: perfil} na ordem do campo "ordem" dos arquivos unidades/*.json."""
    global _PERFIS
    if _PERFIS is None:
        lidos = [json.loads(a.read_text(encoding="utf-8")) for a in PERFIS_DIR.glob("*.json")]
        _PERFIS = {p["sigla"]: p for p in sorted(lidos, key=lambda p: p.get("ordem", 99))}
    return _PERFIS


def ativa():
    return getattr(_LOCAL, "sigla", None) or os.environ.get("SEI_UNIDADE") or PADRAO


@contextlib.contextmanager
def usar(sigla):
    anterior = getattr(_LOCAL, "sigla", None)
    _LOCAL.sigla = sigla
    try:
        yield sigla
    finally:
        _LOCAL.sigla = anterior


def raiz(sigla=None):
    sigla = sigla or ativa()
    if sigla == PADRAO:
        return BASE
    r = BASE / "unidades" / sigla
    for sub in SUBPASTAS:
        (r / sub).mkdir(parents=True, exist_ok=True)
    return r


def estado(nome, sigla=None):
    return BASE / "estado" / nome if nome in ESTADO_GLOBAL else raiz(sigla) / "estado" / nome


def gerencias_da_diretoria(sigla):
    sei = perfis().get(sigla, {}).get("sei")
    return [s for s, p in perfis().items() if sei and p.get("diretoria") == sei]


def unidades_de(usuario):
    """Caixas da pessoa: a lotação (+ gerências, se diretor) + extras; sem lotação, as `unidades` antigas; senão nenhuma."""
    u = usuario or {}
    if u.get("lotacao"):
        marcadas = [u["lotacao"], *(u.get("extras") or [])]
        if u.get("nivel") == "diretor":
            marcadas += gerencias_da_diretoria(u["lotacao"])
    else:
        marcadas = u.get("unidades") or []
    return [s for s in perfis() if s in marcadas]


def rotulo_situacao():
    return f"Situação na {ativa()}"


def rotulo(sigla):
    return f"{perfis()[sigla]['icone']} {sigla}"
