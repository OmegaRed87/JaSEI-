"""Descoberta local e registro dinâmico de perfis de IA fora das 7 contas base."""
import base64
import json
from pathlib import Path
import re
import threading

from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import nucleo as N
from jasei.ia import catalogo


_TRAVA = threading.RLock()
_CONTAS_BASE_AG = frozenset({"agy", "agy2", "codex", "codex2"})
_CONTAS_BASE_CC = frozenset({pid for pid, _ in CC.PADRAO})
_APLICADAS_AG: set[str] = set()


def _caminho_perfis() -> Path:
    return N.BASE / "estado" / "ia_perfis.json"


def ler() -> dict:
    """Lê os perfis dinâmicos salvos em N.BASE/estado/ia_perfis.json."""
    try:
        dados = json.loads(_caminho_perfis().read_text(encoding="utf-8"))
        if isinstance(dados, dict) and isinstance(dados.get("contas"), dict):
            return dados
    except (OSError, ValueError):
        pass
    return {"contas": {}}


def gravar(dados: dict) -> None:
    """Grava os perfis dinâmicos de forma atômica."""
    if not isinstance(dados, dict) or not isinstance(dados.get("contas"), dict):
        raise ValueError("estrutura de ia_perfis inválida")
    N._gravar_json_atomico(_caminho_perfis(), dados, indent=2)


def registrar(conta: str, dados: dict) -> None:
    """Adiciona ou atualiza um perfil dinâmico em ia_perfis.json."""
    with _TRAVA:
        atual = ler()
        atual["contas"][conta] = dict(dados)
        gravar(atual)


def remover(conta: str) -> bool:
    """Remove um perfil dinâmico de ia_perfis.json; devolve True se existia."""
    with _TRAVA:
        atual = ler()
        if conta not in atual["contas"]:
            return False
        atual["contas"].pop(conta, None)
        gravar(atual)
        return True


def _modelo_padrao(fabricante: str) -> str:
    return {
        "gemini": "Gemini 4 Neon (High)",
        "codex": "gpt-6.2-sol",
        "claude": "sonnet",
    }.get(fabricante, "")


def _aplicar_claude(contas_claude: dict[str, dict]) -> None:
    # 2026-12-08 (dono): contas_claude.py não expõe função pública de cadastro; se existir registro em disco, sincroniza sob trava.
    if hasattr(CC, "registrar_perfil"):
        for cid, info in contas_claude.items():
            CC.registrar_perfil(cid, info["home"])
        return
    if not CC.arq().exists():
        return
    with CC.TRAVA:
        reg = CC.ler()
        perfis = list(reg.get("perfis") or [])
        atuais_fixos = [p for p in perfis if not (isinstance(p, dict) and p.get("dinamico")) or p.get("id") in _CONTAS_BASE_CC]
        ids_existentes = {p.get("id") for p in atuais_fixos if isinstance(p, dict)}
        novos_perfis = list(atuais_fixos)
        for cid, info in contas_claude.items():
            if cid in _CONTAS_BASE_CC or cid in ids_existentes:
                continue
            novos_perfis.append({"id": cid, "dir": str(info.get("home") or info.get("estado_cli")), "dinamico": True})
        if novos_perfis != perfis:
            reg["perfis"] = novos_perfis
            CC._gravar(reg)


def aplicar() -> None:
    """2026-12-08 (dono): aplica os perfis dinâmicos em AG.CONTAS e CC sem alterar as 7 contas base."""
    with _TRAVA:
        dados = ler().get("contas") or {}
        dinamicas_ag = {c: info for c, info in dados.items()
                        if isinstance(info, dict) and info.get("fabricante") in ("gemini", "codex")
                        and c not in _CONTAS_BASE_AG}
        for c in list(_APLICADAS_AG):
            if c not in dinamicas_ag and c not in _CONTAS_BASE_AG:
                AG.CONTAS.pop(c, None)
                _APLICADAS_AG.discard(c)
        for conta, info in dinamicas_ag.items():
            if conta in AG.CONTAS and conta not in _APLICADAS_AG:
                continue
            fab = info["fabricante"]
            AG.CONTAS[conta] = {
                "tipo": "agy" if fab == "gemini" else "codex",
                "nome": info.get("nome") or conta,
                "bin": Path(info["bin"]),
                "home": Path(info["home"]),
                "estado_cli": Path(info["estado_cli"]),
                "modelo": info.get("modelo") or _modelo_padrao(fab),
                "ligada": bool(info.get("ligada", True)),
            }
            _APLICADAS_AG.add(conta)

        dinamicas_cc = {c: info for c, info in dados.items()
                        if isinstance(info, dict) and info.get("fabricante") == "claude"
                        and c not in _CONTAS_BASE_CC}
        _aplicar_claude(dinamicas_cc)


def _resolver_caminho(valor, home_dir: Path) -> Path:
    texto = str(valor)
    if texto.startswith("~"):
        texto = str(home_dir) + texto[1:]
    try:
        return Path(texto).resolve()
    except OSError:
        return Path(texto)


def mascarar_email(email: str) -> str:
    """Mascara um e-mail no formato ab***@dominio."""
    email = (email or "").strip()
    if "@" not in email:
        return ""
    local, dominio = email.split("@", 1)
    prefixo = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefixo}***@{dominio}"


def identidade_de_pasta(fabricante: str, home, estado_cli=None, *, home_dir: Path | None = None) -> dict:
    """Lê a identidade (e-mail e organização) usando as mesmas regras de CC.identidade e AG.identidade."""
    home_base = Path(home_dir) if home_dir is not None else Path.home()
    pasta_home = Path(home)
    pasta_estado = Path(estado_cli) if estado_cli is not None else pasta_home
    try:
        if fabricante == "claude":
            arq = (home_base / ".claude.json") if pasta_home.resolve() == (home_base / ".claude").resolve() else (pasta_estado / ".claude.json")
            conta_oauth = json.loads(arq.read_text(encoding="utf-8")).get("oauthAccount") or {}
            email = (conta_oauth.get("emailAddress") or "").strip().lower()
            org = conta_oauth.get("organizationName") or ""
            return {"email": email, "org": org} if (email or org) else {}
        if fabricante == "codex":
            token = json.loads((pasta_estado / "auth.json").read_text(encoding="utf-8"))["tokens"]["id_token"]
            payload = token.split(".")[1]
            dados = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            plano = (dados.get("https://api.openai.com/auth") or {}).get("chatgpt_plan_type")
            email = dados.get("email") or (dados.get("https://api.openai.com/profile") or {}).get("email")
            return {"email": email.strip().lower(), "org": "ChatGPT" + (f" {plano}" if plano else "")} if email else {}
        if fabricante == "gemini":
            log_dir = pasta_estado / "antigravity-cli" / "log"
            if not log_dir.is_dir() and (pasta_home / "antigravity-cli" / "log").is_dir():
                log_dir = pasta_home / "antigravity-cli" / "log"
            if not log_dir.is_dir():
                return {}
            arq = max((p for p in log_dir.iterdir() if p.is_file()), key=lambda p: p.stat().st_mtime, default=None)
            if arq:
                emails = re.findall(r"authenticated successfully as[ \t]+<?([^\s<>]+@[^\s<>]+)",
                                    arq.read_text(encoding="utf-8", errors="replace"), re.I)
                if emails:
                    return {"email": emails[-1].lower(), "org": "Google"}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass
    return {}


def identidades_cadastradas(cfg: dict | None = None) -> dict[str, dict]:
    """Retorna {conta: {email, org}} para as contas já presentes no catálogo."""
    cfg = catalogo.ler() if cfg is None else cfg
    cc_reg = CC.ler()
    uso = cc_reg.get("uso") or {}
    idents_salvas = cc_reg.get("identidades") or {}
    saida = {}
    for conta, dados in (cfg.get("contas") or {}).items():
        if not isinstance(dados, dict):
            continue
        ident = {}
        if conta in AG.CONTAS:
            ident = AG.identidade(conta) or idents_salvas.get(conta) or {}
        elif dados.get("fabricante") == "claude":
            ident = CC.identidade(conta) or {}
        if not ident and isinstance(uso.get(conta), dict):
            u = uso[conta]
            if u.get("email"):
                ident = {"email": u.get("email", ""), "org": u.get("org", "")}
        if ident:
            saida[conta] = ident
    return saida


def duplicada(ident: dict | None, cfg: dict | None = None) -> str | None:
    """2026-12-08 (dono): barra login com mesmo e-mail e organização de conta já cadastrada."""
    if not isinstance(ident, dict):
        return None
    email = (ident.get("email") or "").strip().lower()
    if not email:
        return None
    org = (ident.get("org") or "").strip().lower()
    for conta, outro in identidades_cadastradas(cfg).items():
        if (outro.get("email") or "").strip().lower() == email and (outro.get("org") or "").strip().lower() == org:
            return conta
    return None


def _id_de_pasta(fabricante: str, pasta: Path, reservados: set[str]) -> str:
    nome = pasta.name.lstrip(".")
    if fabricante == "claude":
        base = "conta1" if nome == "claude" else nome.removeprefix("claude-")
    elif fabricante == "gemini":
        base = "agy" + nome.removeprefix("agy-conta") if nome.startswith("agy-conta") else nome
    else:
        base = "codex" + nome.removeprefix("codex-conta") if nome.startswith("codex-conta") else nome
    base = re.sub(r"[^a-zA-Z0-9_-]", "", base) or fabricante
    candidato = base
    n = 2
    while candidato in reservados:
        candidato = f"{base}_{n}"
        n += 1
    return candidato


def _nome_exibicao(fabricante: str, cid: str) -> str:
    if fabricante == "claude":
        return "Conta " + cid.removeprefix("conta")
    if fabricante == "gemini":
        suf = cid.removeprefix("agy")
        return f"Gemini {suf or '1'}"
    suf = cid.removeprefix("codex")
    return f"Codex {suf or '1'}"


def _caminho_curto(pasta: Path, home_dir: Path) -> str:
    try:
        rel = pasta.relative_to(home_dir)
        return "~/" + str(rel)
    except ValueError:
        return str(pasta)


def candidatos(cfg: dict | None = None, *, home=None) -> list[dict]:
    """2026-12-08 (dono): lista os logins locais encontrados fora do catálogo."""
    home_dir = Path(home) if home is not None else Path.home()
    cfg = catalogo.ler() if cfg is None else cfg
    cadastradas_cat = set((cfg.get("contas") or {}).keys())

    cc_dados = CC.ler()
    cc_perfis = cc_dados.get("perfis") or []
    cc_ids = {p["id"] for p in cc_perfis if isinstance(p, dict) and p.get("id")}
    cc_dirs = {_resolver_caminho(p["dir"], home_dir) for p in cc_perfis if isinstance(p, dict) and p.get("dir")}

    ag_ids = set(AG.CONTAS.keys())
    ag_homes = {_resolver_caminho(v["home"], home_dir) for v in AG.CONTAS.values() if v.get("home")}
    ag_estados = {_resolver_caminho(v["estado_cli"], home_dir) for v in AG.CONTAS.values() if v.get("estado_cli")}

    reservados = cadastradas_cat | cc_ids | ag_ids
    encontrados = []
    pastas_claude_vistas: set[Path] = set()

    # Claude: pastas de CC.PADRAO e ~/.claude-contaN com .credentials.json, fora de CC.ler()["perfis"]
    fontes_claude: list[tuple[str | None, Path]] = [(pid, _resolver_caminho(d, home_dir)) for pid, d in CC.PADRAO]
    for pasta in sorted(home_dir.glob(".claude-conta*")):
        if pasta.is_dir() and (pasta / ".credentials.json").is_file():
            fontes_claude.append((None, pasta.resolve()))

    for pid_padrao, pasta in fontes_claude:
        if not pasta.is_dir() or pasta in pastas_claude_vistas:
            continue
        if pid_padrao is None and not (pasta / ".credentials.json").is_file():
            continue
        if pid_padrao is not None and not ((pasta / ".credentials.json").is_file() or (pasta / ".claude.json").is_file()):
            continue
        pastas_claude_vistas.add(pasta)
        if pasta in cc_dirs or (pid_padrao and (pid_padrao in cc_ids or pid_padrao in cadastradas_cat)):
            continue
        cid = pid_padrao if (pid_padrao and pid_padrao not in reservados) else _id_de_pasta("claude", pasta, reservados)
        reservados.add(cid)
        ident = identidade_de_pasta("claude", pasta, pasta, home_dir=home_dir)
        encontrados.append({
            "id": cid,
            "fabricante": "claude",
            "nome": _nome_exibicao("claude", cid),
            "home": str(pasta),
            "estado_cli": str(pasta),
            "bin": "claude",
            "caminho_exibicao": _caminho_curto(pasta, home_dir),
            "identidade": ident,
            "email_mascarado": mascarar_email(ident.get("email", "")),
            "duplicada_de": duplicada(ident, cfg),
        })

    # Gemini: pastas ~/.agy-contaN
    for pasta in sorted(home_dir.glob(".agy-conta*")):
        if not pasta.is_dir():
            continue
        pasta_res = pasta.resolve()
        estado_cli = pasta_res / ".gemini"
        if pasta_res in ag_homes or estado_cli.resolve() in ag_estados:
            continue
        cid = _id_de_pasta("gemini", pasta, reservados)
        reservados.add(cid)
        ident = identidade_de_pasta("gemini", pasta_res, estado_cli, home_dir=home_dir)
        encontrados.append({
            "id": cid,
            "fabricante": "gemini",
            "nome": _nome_exibicao("gemini", cid),
            "home": str(pasta_res),
            "estado_cli": str(estado_cli),
            "bin": str(home_dir / ".local/bin/agy"),
            "caminho_exibicao": _caminho_curto(pasta, home_dir),
            "identidade": ident,
            "email_mascarado": mascarar_email(ident.get("email", "")),
            "duplicada_de": duplicada(ident, cfg),
        })

    # Codex: pastas ~/.codex-contaN com auth.json
    for pasta in sorted(home_dir.glob(".codex-conta*")):
        if not pasta.is_dir() or not (pasta / "auth.json").is_file():
            continue
        pasta_res = pasta.resolve()
        if pasta_res in ag_estados:
            continue
        cid = _id_de_pasta("codex", pasta, reservados)
        reservados.add(cid)
        ident = identidade_de_pasta("codex", home_dir, pasta_res, home_dir=home_dir)
        encontrados.append({
            "id": cid,
            "fabricante": "codex",
            "nome": _nome_exibicao("codex", cid),
            "home": str(home_dir),
            "estado_cli": str(pasta_res),
            "bin": str(home_dir / ".local/bin/codex"),
            "caminho_exibicao": _caminho_curto(pasta, home_dir),
            "identidade": ident,
            "email_mascarado": mascarar_email(ident.get("email", "")),
            "duplicada_de": duplicada(ident, cfg),
        })

    return encontrados
