"""Descoberta de modelos disponíveis por conta e atualização do inventário."""

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile

from jasei import antigravity as AG
from jasei import nucleo as N

# shortcut: o CLI do Claude não lista modelos disponíveis, então mantemos a lista fixa.
MODELOS_CLAUDE = ("opus", "sonnet", "haiku")
CONTAS_CLAUDE = ("conta1", "conta2", "conta3")


def _caminho_inventario() -> Path:
    return N.BASE / "estado" / "gestao_ia_inventario.json"


def _caminho_config() -> Path:
    return N.BASE / "estado" / "gestao_ia.json"


def _gravar_atomico(caminho: Path, dados: dict) -> None:
    """Grava JSON de forma atômica usando arquivo temporário no mesmo diretório."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_nome = tempfile.mkstemp(prefix=f".{caminho.name}.", suffix=".tmp", dir=str(caminho.parent))
    tmp_path = Path(tmp_nome)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arq:
            json.dump(dados, arq, ensure_ascii=False, indent=2)
            arq.write("\n")
            arq.flush()
            os.fsync(arq.fileno())
        os.replace(tmp_path, caminho)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _ler_cfg() -> dict:
    """Lê a configuração via catalogo (Parte A) ou diretamente do arquivo JSON, se existir."""
    try:
        from jasei.ia import catalogo  # import tardio para não exigir Parte A durante testes isolados

        return catalogo.ler()
    except ImportError:
        arq = _caminho_config()
        if arq.exists():
            try:
                dados = json.loads(arq.read_text(encoding="utf-8"))
                if isinstance(dados, dict):
                    return dados
            except (OSError, ValueError):
                pass
        return {}


def _eh_conta_claude(conta: str, cfg: dict | None = None) -> bool:
    if conta in CONTAS_CLAUDE:
        return True
    if cfg:
        info = cfg.get("contas", {}).get(conta)
        if isinstance(info, dict) and info.get("fabricante") == "claude":
            return True
    try:
        from jasei import contas_claude as CC
        return any(isinstance(p, dict) and p.get("id") == conta for p in (CC.ler().get("perfis") or []))
    except Exception:
        return False


def _fabricante_conta(conta: str, cfg: dict | None = None) -> str:
    if cfg:
        info = cfg.get("contas", {}).get(conta)
        if isinstance(info, dict) and info.get("fabricante"):
            return info["fabricante"]
    if _eh_conta_claude(conta, cfg):
        return "claude"
    perfil = AG.CONTAS.get(conta)
    if perfil:
        return "gemini" if perfil.get("tipo") == "agy" else "codex"
    return ""


def _modelos_gemini_cadastrados(cfg: dict) -> list[str]:
    """Retorna os id_cli do fabricante gemini cadastrados na configuração, sem duplicatas."""
    modelos = cfg.get("modelos", {})
    if not isinstance(modelos, dict):
        return []
    vistos = set()
    saida = []
    for item in modelos.values():
        if not isinstance(item, dict) or item.get("fabricante") != "gemini":
            continue
        id_cli = item.get("id_cli")
        if isinstance(id_cli, str):
            nome = id_cli.strip()
            if nome and nome not in vistos:
                vistos.add(nome)
                saida.append(nome)
    return saida


def _limpar_lista_modelos(brutos) -> list[str]:
    if not isinstance(brutos, list):
        return []
    vistos = set()
    saida = []
    for item in brutos:
        if isinstance(item, str):
            nome = item.strip()
            if nome and nome not in vistos:
                vistos.add(nome)
                saida.append(nome)
    return saida


def descobrir(conta: str, *, listar=None, cfg=None) -> list[str]:
    """Retorna os IDs de modelo do CLI para a conta; [] em caso de falha ou conta desconhecida.

    Formato assumido para Gemini (``agy models`` via ``AG.modelos_disponiveis``):
    linhas ``slug\\tNome Exibido``; retorna o nome exibido (ex.: ``"Gemini 4 Hydrogen (High)"``).
    Para Codex, ``AG.modelos_disponiveis`` lê ``models_cache.json`` do perfil e retorna os slugs.
    Para Claude, retorna a lista fixa ``["opus", "sonnet", "haiku"]``.
    """
    if _fabricante_conta(conta, cfg) == "claude":
        return list(MODELOS_CLAUDE)
    if conta not in AG.CONTAS and listar is None:
        return []
    fn = AG.modelos_disponiveis if listar is None else listar
    try:
        brutos = fn(conta)
    except Exception:
        return []
    return _limpar_lista_modelos(brutos)


def descobrir_perfil(fabricante: str, home, estado_cli, bin_path=None, *, listar=None) -> list[str]:
    """2026-12-08 (dono): descobre modelos de um perfil local antes de ele entrar em AG.CONTAS ou CC."""
    if fabricante == "claude":
        return list(MODELOS_CLAUDE)
    if listar is not None:
        try:
            return _limpar_lista_modelos(listar(fabricante, home, estado_cli))
        except Exception:
            return []
    if fabricante == "codex":
        try:
            dados = json.loads((Path(estado_cli) / "models_cache.json").read_text(encoding="utf-8"))
            brutos = [m["slug"] for m in dados.get("models", []) if m.get("visibility") == "list" and m.get("slug")]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return []
        return _limpar_lista_modelos(brutos)
    if fabricante == "gemini":
        binario = str(bin_path or (Path.home() / ".local/bin/agy"))
        env = {**os.environ, "HOME": str(home), "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
        try:
            r = subprocess.run([binario, "models"], capture_output=True, text=True, timeout=60, env=env)
        except Exception:
            return []
        if r.returncode != 0:
            return []
        brutos = [c[1].strip() for c in (l.split("\t") for l in r.stdout.splitlines()) if len(c) == 2 and c[1].strip()]
        return _limpar_lista_modelos(brutos)
    return []


def ler_inventario() -> dict:
    """Lê o inventário salvo em disco; devolve estrutura vazia se ausente ou inválido."""
    caminho = _caminho_inventario()
    if not caminho.exists():
        return {"contas": {}}
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        if isinstance(dados, dict) and isinstance(dados.get("contas"), dict):
            return dados
    except (OSError, ValueError):
        pass
    return {"contas": {}}


def atualizar_inventario(
    contas=None,
    agora=None,
    *,
    listar=None,
    ids_conhecidos=None,
    cfg=None,
) -> dict:
    """Atualiza e grava o inventário de forma atômica, preservando o último bom em falhas.

    Retorna ``{"contas": {...}, "novos": [...]}``, onde ``novos`` contém os IDs do CLI
    presentes no inventário que não constam em nenhum ``id_cli`` da configuração.
    """
    agora_dt = datetime.now() if agora is None else agora
    lido_em = agora_dt.replace(microsecond=0).isoformat()
    cfg_efetiva = _ler_cfg() if cfg is None else cfg

    if contas is not None:
        lista_contas = list(contas)
    elif isinstance(cfg_efetiva.get("contas"), dict) and cfg_efetiva["contas"]:
        lista_contas = list(cfg_efetiva["contas"].keys())
    else:
        lista_contas = list(CONTAS_CLAUDE) + [c for c in AG.CONTAS if c not in CONTAS_CLAUDE]

    anterior = ler_inventario()
    novas_contas = dict(anterior.get("contas", {}))
    gemini_cadastrados = _modelos_gemini_cadastrados(cfg_efetiva)

    for conta in lista_contas:
        fab = _fabricante_conta(conta, cfg_efetiva)
        if fab == "claude":
            descobertos = list(MODELOS_CLAUDE)
        else:
            descobertos = descobrir(conta, listar=listar, cfg=cfg_efetiva)

        # Se a descoberta falhou (lista vazia), preserva o último inventário bom da conta.
        if not descobertos:
            continue

        registro = {
            "modelos": list(descobertos),
            "lido_em": lido_em,
        }
        if fab == "gemini" and gemini_cadastrados:
            cadastrados = [m for m in gemini_cadastrados if m not in descobertos]
            if cadastrados:
                registro["modelos"].extend(cadastrados)
                registro["cadastrados"] = cadastrados

        novas_contas[conta] = registro

    dados_gravar = {"contas": novas_contas}
    _gravar_atomico(_caminho_inventario(), dados_gravar)

    if ids_conhecidos is not None:
        conhecidos = set(ids_conhecidos)
    else:
        conhecidos = {
            m.get("id_cli")
            for m in cfg_efetiva.get("modelos", {}).values()
            if isinstance(m, dict) and m.get("id_cli")
        }

    novos = []
    vistos_novos = set()
    for conta in lista_contas:
        modelos_conta = novas_contas.get(conta, {}).get("modelos", [])
        for id_cli in modelos_conta:
            if id_cli not in conhecidos and id_cli not in vistos_novos:
                vistos_novos.add(id_cli)
                novos.append(id_cli)

    return {"contas": novas_contas, "novos": novos}
