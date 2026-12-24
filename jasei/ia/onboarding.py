"""Fluxo guiado (Telegram) para cadastro de conta nova de IA e revisão pós-teste."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import subprocess
import threading

from jasei import antigravity as AG
from jasei import contas_claude as CC
from jasei import cota_claude as Q
from jasei import nucleo as N
from jasei import usuarios as US
from jasei.ia import catalogo, cotas, descoberta, historico, perfis


SESSAO_TTL_S = 600  # 10 minutos
_TRAVA = threading.RLock()
_SESSOES: dict[int, dict] = {}
_DESFAZER: dict[int, dict] = {}

_CAMADAS_ORDEM = (
    ("padrao", "💬 Padrão"),
    ("ponta", "🏗️ Ponta"),
)
_FAB_ROTULO = {"claude": "🟠 Claude", "gemini": "🔵 Gemini", "codex": "🟢 Codex"}
_FAB_NOME = {"claude": "Claude", "gemini": "Gemini", "codex": "Codex"}


def _agora_dt() -> datetime:
    return datetime.now()


def _agora_ts() -> float:
    return _agora_dt().timestamp()


def _eh_admin(chat=None) -> bool:
    chat = N.chat_atual() if chat is None else chat
    return US.nivel_de(chat) == "admin"


def _caminho_avisados() -> Path:
    return N.BASE / "estado" / "ia_testes_avisados.json"


def _ler_avisados() -> dict:
    try:
        dados = json.loads(_caminho_avisados().read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, ValueError):
        return {}


def _gravar_avisados(dados: dict) -> None:
    N._gravar_json_atomico(_caminho_avisados(), dados, indent=2)


def _apagar_mensagem_digitada(chat: int) -> None:
    msg_id = getattr(N.ATUAL, "msg_id", None)
    if not msg_id:
        return
    try:
        N.api("deleteMessage", {"chat_id": chat, "message_id": msg_id}, timeout=15)
    except Exception:
        pass


def _mostrar(msg_id, texto: str, botoes: list[list[dict]]):
    markup = {"inline_keyboard": botoes}
    if msg_id:
        return N.editar(msg_id, texto, html=True, botoes=markup) or msg_id
    return N.enviar(texto, html=True, botoes=markup)


def _expirar_se_preciso(chat: int, msg_id=None) -> dict | None:
    sessao = _SESSOES.get(chat)
    if not sessao:
        return None
    if _agora_ts() - sessao["atualizado_em"] > SESSAO_TTL_S:
        _SESSOES.pop(chat, None)
        if (N.ESPERAS.get(chat) or {}).get("acao", "").startswith("gia_"):
            N.ESPERAS.pop(chat, None)
        ancora = msg_id or sessao.get("msg_id")
        _mostrar(
            ancora,
            "⏱️ <b>Cadastro encerrado por tempo</b>\n\n"
            "Sem resposta há 10 minutos.\n"
            "Nada foi salvo. Comece de novo quando precisar.",
            [[N.b("➕ Recomeçar", "gia:nc:ini"), N.b("🏠 Menu", "gia:ver")]],
        )
        return None
    return sessao


def _tocar_sessao(sessao: dict) -> None:
    sessao["atualizado_em"] = _agora_ts()


def _limpar_espera(chat: int) -> None:
    if (N.ESPERAS.get(chat) or {}).get("acao", "").startswith("gia_"):
        N.ESPERAS.pop(chat, None)


def _formatar_virada(dt_valor, *, com_dia: bool = False) -> str:
    if not dt_valor:
        return "não informada"
    if isinstance(dt_valor, str):
        dt_valor = CC._hora(dt_valor)
    if not dt_valor:
        return "não informada"
    agora = _agora_dt()
    if com_dia:
        dias = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
        return f"{dias[dt_valor.weekday()]} às {dt_valor:%H:%M}"
    if dt_valor.date() == agora.date():
        return f"hoje às {dt_valor:%H:%M}"
    if dt_valor.date() == agora.date() + timedelta(days=1):
        return f"amanhã às {dt_valor:%H:%M}"
    return f"{dt_valor:%d/%m às %H:%M}"


def _sondar_cota(candidato: dict) -> dict | None:
    """2026-12-08 (dono): lê a cota do login candidato sem gravar no registro de contas."""
    fab = candidato["fabricante"]
    home = Path(candidato["home"])
    estado = Path(candidato["estado_cli"])
    try:
        if fab == "claude":
            env = dict(os.environ)
            env.pop("CLAUDE_CONFIG_DIR", None)
            if estado.resolve() != (Path.home() / ".claude").resolve():
                env["CLAUDE_CONFIG_DIR"] = str(estado)
            leitura = Q.ler_uso_pelo_claude_code(env=env, conta=candidato["id"])
            return leitura if isinstance(leitura, dict) and leitura.get("ok") else None
        if fab == "gemini":
            env = {**os.environ, "HOME": str(home), "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
            proc = subprocess.run(
                [str(candidato["bin"]), "usage"],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            if proc.returncode != 0:
                return None
            return AG.interpretar_uso(proc.stdout, _agora_dt(), "Gemini Models")
        if fab == "codex":
            arquivos = list((estado / "sessions").glob("*/*/*/*.jsonl"))
            arq = max(arquivos, key=lambda p: p.stat().st_mtime, default=None)
            if arq is None:
                return None
            ultimo = None
            with arq.open(encoding="utf-8", errors="replace") as linhas:
                for linha in linhas:
                    if '"rate_limits"' not in linha:
                        continue
                    try:
                        ev = json.loads(linha)
                    except ValueError:
                        continue
                    dados = ev.get("payload") or {}
                    if ev.get("type") == "event_msg" and dados.get("type") == "token_count":
                        lido = AG.interpretar_uso_codex(dados.get("rate_limits"), ev.get("timestamp"), _agora_dt())
                        if lido:
                            ultimo = lido
            return ultimo
    except Exception:
        return None
    return None


def _listar_modelos(candidato: dict, cfg: dict) -> list[str]:
    """2026-12-08 (dono): lista os modelos iniciais do candidato conforme o fabricante."""
    fab = candidato["fabricante"]
    if fab == "claude":
        return ["opus", "sonnet", "haiku"]
    if fab == "gemini":
        encontrados = descoberta.descobrir_perfil("gemini", candidato["home"], candidato["estado_cli"], candidato["bin"])
        extras = ["Gemini Neon (High)", "Gemini Carbon (Medium)"]
        saida = list(encontrados)
        for item in extras:
            if item not in saida:
                saida.append(item)
        return saida
    # Codex: catálogo mais modelos do cache local (sem duplicatas)
    do_catalogo = [m["id_cli"] for m in (cfg.get("modelos") or {}).values()
                   if isinstance(m, dict) and m.get("fabricante") == "codex" and m.get("id_cli")]
    do_cache = descoberta.descobrir_perfil("codex", candidato["home"], candidato["estado_cli"], candidato["bin"])
    saida = []
    for item in [*do_catalogo, *do_cache]:
        if item and item not in saida:
            saida.append(item)
    return saida


def _chave_para_modelo(id_cli: str, fab: str, cfg: dict, reservados: set[str]) -> str:
    for chave, dados in (cfg.get("modelos") or {}).items():
        if isinstance(dados, dict) and dados.get("fabricante") == fab and dados.get("id_cli") == id_cli:
            return chave
    base = re.sub(r"[^a-z0-9]+", "_", id_cli.lower()).strip("_")[:24] or f"{fab}_modelo"
    chave = base
    n = 2
    while chave in reservados or chave in (cfg.get("modelos") or {}):
        chave = f"{base}_{n}"
        n += 1
    reservados.add(chave)
    return chave


def _sugerir_camadas(chave: str, cfg: dict) -> list[str]:
    camadas = [c for c, _ in _CAMADAS_ORDEM if chave in (catalogo.PADRAO["camadas"].get(c) or [])]
    if not camadas:
        camadas = [c for c, _ in _CAMADAS_ORDEM if chave in ((cfg.get("camadas") or {}).get(c) or [])]
    return camadas or ["padrao"]


def _preparar_modelos_draft(ids_cli: list[str], fab: str, cfg: dict) -> list[dict]:
    reservados: set[str] = set()
    draft = []
    for id_cli in ids_cli:
        chave = _chave_para_modelo(id_cli, fab, cfg, reservados)
        draft.append({
            "chave": chave,
            "id_cli": id_cli,
            "ligado": True,
            "camadas": _sugerir_camadas(chave, cfg),
            "manual": False,
            "a_testar": False,
        })
    return draft


def _tela_passo1(sessao: dict) -> None:
    cfg = catalogo.ler()
    cands = perfis.candidatos(cfg)
    sessao["candidatos"] = cands
    sessao["etapa"] = "passo1"
    if not cands:
        texto = (
            "➕ <b>Nova conta de IA</b>\n"
            "Passo 1 de 6: Escolher o login\n\n"
            "Nenhum login novo encontrado nas pastas locais.\n"
            "Entre na conta no terminal (ex.: claude4, agy, codex) e toque em Atualizar."
        )
        botoes = [
            [N.b("🔄 Atualizar", "gia:nc:ini"), N.b("❌ Cancelar", "gia:nc:canc")],
        ]
    else:
        linhas = [
            "➕ <b>Nova conta de IA</b>",
            "Passo 1 de 6: Escolher o login",
            "",
            "Escolha um login feito no terminal. Vou conferir uso e modelos. Depois você define o período de teste.",
        ]
        botoes = []
        for idx, c in enumerate(cands):
            fab_tag = _FAB_ROTULO.get(c["fabricante"], c["fabricante"])
            email_m = c.get("email_mascarado") or "sem e-mail"
            dup = f" (já em {c['duplicada_de']})" if c.get("duplicada_de") else ""
            linhas.append(f"• {fab_tag} · <code>{N.esc(c['id'])}</code> ({N.esc(c['caminho_exibicao'])}) · {N.esc(email_m)}{N.esc(dup)}")
            rotulo = f"{fab_tag.split()[0]} {c['id']}"
            botoes.append([N.b(rotulo if len(rotulo) <= 20 else rotulo[:19] + "…", f"gia:nc:esc:{idx}")])
        linhas.append("\nToque no login que deseja cadastrar:")
        botoes.append([N.b("🔄 Atualizar", "gia:nc:ini"), N.b("❌ Cancelar", "gia:nc:canc")])
        texto = "\n".join(linhas)
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _tela_conferencia(sessao: dict) -> None:
    cand = sessao["candidato"]
    ident = cand.get("identidade") or {}
    email_m = perfis.mascarar_email(ident.get("email", "")) or "não lido"
    org = ident.get("org") or "não informada"
    status = "Login válido" if ident.get("email") else "Pasta encontrada (sem e-mail lido)"
    texto = (
        "➕ <b>Nova conta de IA</b>\n"
        "Passo 1 de 6: Conferência\n\n"
        f"Conta: <code>{N.esc(sessao['conta'])}</code>\n"
        f"Fabricante: {_FAB_NOME.get(cand['fabricante'], cand['fabricante'])}\n"
        f"Caminho: <code>{N.esc(cand['caminho_exibicao'])}</code>\n\n"
        f"Status: {status}\n"
        f"Titular: {N.esc(email_m)}\n"
        f"Organização: {N.esc(org)}\n\n"
        "Esta conta pertence ao titular certo?"
    )
    botoes = [
        [N.b("✅ Sim, continuar", "gia:nc:ok1")],
        [N.b("✏️ Trocar apelido", "gia:nc:nome"), N.b("⬅️ Voltar", "gia:nc:ini")],
        [N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["etapa"] = "conferencia"
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _tela_duplicada(sessao: dict, cand: dict, dup_conta: str, cfg: dict) -> None:
    email_m = cand.get("email_mascarado") or "desconhecido"
    ligada = (cfg.get("contas") or {}).get(dup_conta, {}).get("ligada", True)
    texto = (
        "⚠️ <b>Conta já cadastrada</b>\n\n"
        "Este login já está ativo no robô:\n"
        f"• Nome atual: <code>{N.esc(dup_conta)}</code>\n"
        f"• Titular: {N.esc(email_m)}\n"
        f"• Status: {'Ligada' if ligada else 'Desligada'}\n\n"
        "Escolha outro login para cadastrar uma nova conta."
    )
    botoes = [
        [N.b("⬅️ Escolher outro", "gia:nc:ini"), N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _executar_passo2(sessao: dict) -> None:
    sessao["etapa"] = "passo2"
    sessao["msg_id"] = _mostrar(
        sessao.get("msg_id"),
        "➕ <b>Nova conta de IA</b>\n\nPasso 2 de 6: Limites de uso\n⏳ Consultando o uso da conta…",
        [[N.b("❌ Cancelar", "gia:nc:canc")]],
    )
    cota = _sondar_cota(sessao["candidato"])
    sessao["cota"] = cota
    if not cota:
        texto = (
            "⚠️ <b>Não consegui consultar o uso da conta</b>\n\n"
            f"Conta: <code>{N.esc(sessao['conta'])}</code>\n"
            "Motivo: não foi possível obter os percentuais sem alterar o registro.\n\n"
            "O que você pode fazer:\n"
            "1. Tentar ler novamente.\n"
            "2. Seguir sem leitura."
        )
        botoes = [
            [N.b("🔄 Tentar de novo", "gia:nc:ok1")],
            [N.b("🛡️ Seguir sem leitura", "gia:nc:p3"), N.b("❌ Cancelar", "gia:nc:canc")],
        ]
        sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)
        return

    j_pct = f"{cota['sessao_pct'] * 100:.0f}%" if cota.get("sessao_pct") is not None else "?"
    s_pct = f"{cota['semana_pct'] * 100:.0f}%" if cota.get("semana_pct") is not None else "?"
    j_renova = _formatar_virada(cota.get("sessao_reinicia"))
    s_renova = _formatar_virada(cota.get("semana_reinicia"), com_dia=True)
    texto = (
        "➕ <b>Nova conta de IA</b>\n"
        "Passo 2 de 6: Leitura da cota\n\n"
        f"Conta: <code>{N.esc(sessao['conta'])}</code>\n"
        "Chamada mínima: OK\n\n"
        "Janela de 5 horas:\n"
        f"• Uso atual: {j_pct}\n"
        f"• Renova: {N.esc(j_renova)}\n\n"
        "Janela semanal:\n"
        f"• Uso atual: {s_pct}\n"
        f"• Renova: {N.esc(s_renova)}"
    )
    botoes = [
        [N.b("➡️ Avançar", "gia:nc:p3")],
        [N.b("🔄 Reler cota", "gia:nc:ok1"), N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _tela_passo3(sessao: dict) -> None:
    cfg = catalogo.ler()
    if not sessao.get("modelos_draft"):
        ids = _listar_modelos(sessao["candidato"], cfg)
        sessao["modelos_draft"] = _preparar_modelos_draft(ids, sessao["candidato"]["fabricante"], cfg)
    sessao["etapa"] = "passo3"
    modelos = sessao["modelos_draft"]
    linhas = [
        "➕ <b>Nova conta de IA</b>",
        "Passo 3 de 6: Modelos da conta",
        "",
        f"Conta: <code>{N.esc(sessao['conta'])}</code>",
        "Modelos no rascunho:",
    ]
    if modelos:
        for m in modelos:
            marca = " (a testar)" if m.get("a_testar") else ""
            linhas.append(f"• <code>{N.esc(m['id_cli'])}</code>{marca}")
    else:
        linhas.append("• Nenhum modelo listado")
    linhas.append("\nFaltou algum modelo que o fabricante não listou?")
    botoes = [
        [N.b("➕ Incluir modelo", "gia:nc:addmod"), N.b("➡️ Avançar", "gia:nc:p4a")],
    ]
    if any(m.get("manual") for m in modelos):
        botoes.append([N.b("🗑️ Remover último", "gia:nc:rmmod")])
    botoes.append([N.b("⬅️ Voltar", "gia:nc:ok1"), N.b("❌ Cancelar", "gia:nc:canc")])
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), "\n".join(linhas), botoes)


def _tela_passo4a(sessao: dict) -> None:
    cfg = catalogo.ler()
    fab = sessao["candidato"]["fabricante"]
    sessao["etapa"] = "passo4a"
    cap = sessao.get("capacidade", 1.0)
    texto = (
        "➕ <b>Nova conta de IA</b>\n"
        "Passo 4 de 6: Capacidade da conta\n\n"
        f"Conta: <code>{N.esc(sessao['conta'])}</code>\n"
        f"Capacidade atual no rascunho: {cap * 100:.0f}%\n\n"
        "Confirme ou ajuste a capacidade desta conta:"
    )
    botoes = [
        [N.b("✅ Cheia (100%)", "gia:nc:cap:1.0")],
        [N.b("🌗 Metade (50%)", "gia:nc:cap:0.5"), N.b("✏️ Outra (%)", "gia:nc:cap:outra")],
    ]
    mesmo_fab = [c for c, d in (cfg.get("contas") or {}).items()
                 if isinstance(d, dict) and d.get("fabricante") == fab]
    for conta_ref in mesmo_fab[:3]:
        rotulo = f"📋 Copiar de {conta_ref}"
        botoes.append([N.b(rotulo if len(rotulo) <= 20 else rotulo[:19] + "…", f"gia:nc:cop:{conta_ref}")])
    botoes.append([N.b("⬅️ Voltar", "gia:nc:p3"), N.b("❌ Cancelar", "gia:nc:canc")])
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _tela_passo4b(sessao: dict, idx: int) -> None:
    modelos = sessao["modelos_draft"]
    if not modelos:
        _tela_passo5(sessao)
        return
    idx = max(0, min(idx, len(modelos) - 1))
    sessao["etapa"] = "passo4b"
    sessao["modelo_idx"] = idx
    m = modelos[idx]
    cap_pct = sessao.get("capacidade", 1.0) * 100
    estado_txt = "🟢 Ligado" if m["ligado"] else "⚪ Desligado"
    linhas = [
        "➕ <b>Nova conta de IA</b>",
        f"Passo 4 de 6: Modelo {idx + 1} de {len(modelos)}",
        "",
        f"Modelo: <code>{N.esc(m['id_cli'])}</code>" + (" (a testar)" if m.get("a_testar") else ""),
        f"Capacidade da conta: {cap_pct:.0f}%",
        "",
        "Configuração no rascunho:",
        f"• Estado: {estado_txt}",
    ]
    for c_chave, c_rotulo in _CAMADAS_ORDEM:
        nome_c = c_rotulo.split(" ", 1)[1]
        marca = "✅ Sim" if c_chave in m["camadas"] else "⬜ Não"
        linhas.append(f"• {nome_c}: {marca}")
    linhas.append("\nAjuste abaixo ou confirme:")

    botoes = [
        [N.b(estado_txt, f"gia:nc:ml:{idx}")],
        [N.b("🏗️ Ponta", f"gia:nc:mc:{idx}:ponta"), N.b("💬 Padrão", f"gia:nc:mc:{idx}:padrao")],
        [N.b("✅ Confirmar e seguir", f"gia:nc:mp:{idx}")],
        [N.b("⬅️ Voltar", f"gia:nc:mprev:{idx}"), N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), "\n".join(linhas), botoes)


def _tela_passo5(sessao: dict) -> None:
    sessao["etapa"] = "passo5"
    texto = (
        "➕ <b>Nova conta de IA</b>\n"
        "Passo 5 de 6: Período de teste\n\n"
        "Para medir o consumo real com segurança:\n"
        "• Modo inicial: só Padrão\n"
        "• Duração sugerida: 3 dias\n"
        "• Limite de segurança: pausa aos 70%\n\n"
        "Após o teste, envio os números para você liberar o uso pleno."
    )
    botoes = [
        [N.b("✅ Aceitar 3 dias", "gia:nc:tst:3")],
        [N.b("⏱️ 1 dia", "gia:nc:tst:1"), N.b("📅 5 dias", "gia:nc:tst:5")],
        [N.b("⚡ Pular teste", "gia:nc:tst:0")],
        [N.b("⬅️ Voltar", "gia:nc:p4b_last"), N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), texto, botoes)


def _tela_passo6(sessao: dict) -> None:
    sessao["etapa"] = "passo6"
    cand = sessao["candidato"]
    fab = _FAB_NOME.get(cand["fabricante"], cand["fabricante"])
    email_m = cand.get("email_mascarado") or "não lido"
    cap_pct = sessao.get("capacidade", 1.0) * 100
    dias = sessao.get("dias_teste", 3)
    entrada_txt = f"Teste ({dias} {'dia' if dias == 1 else 'dias'}, Padrão)" if dias else "Uso pleno imediato"
    nomes_cam = dict(_CAMADAS_ORDEM)
    linhas = [
        "➕ <b>Nova conta de IA</b>",
        "Passo 6 de 6: Resumo final",
        "",
        f"Fabricante: {fab}",
        f"Conta: <code>{N.esc(sessao['conta'])}</code>",
        f"Titular: {N.esc(email_m)}",
        f"Capacidade: {cap_pct:.0f}%",
        f"Entrada: {entrada_txt}",
        "",
        "Modelos configurados:",
    ]
    for m in sessao["modelos_draft"]:
        if not m["ligado"]:
            linhas.append(f"• {N.esc(m['id_cli'])}: Desligado")
        else:
            cams = ", ".join(nomes_cam[c].split(" ", 1)[1] for c in m["camadas"] if c in nomes_cam) or "Nenhuma"
            tag = " (a testar)" if m.get("a_testar") else ""
            linhas.append(f"• {N.esc(m['id_cli'])}{tag}: {cams}")
    linhas.append("\nSalvar esta conta?")
    botoes = [
        [N.b("💾 Salvar conta", "gia:nc:salvar")],
        [N.b("⬅️ Voltar", "gia:nc:p5"), N.b("❌ Cancelar", "gia:nc:canc")],
    ]
    sessao["msg_id"] = _mostrar(sessao.get("msg_id"), "\n".join(linhas), botoes)


def _aplicar_copia(sessao: dict, conta_ref: str, cfg: dict) -> bool:
    dados_ref = (cfg.get("contas") or {}).get(conta_ref)
    if not isinstance(dados_ref, dict):
        return False
    sessao["capacidade"] = float(dados_ref.get("capacidade", 1.0))
    desligadas = set(cfg.get("ofertas_desligadas") or ())
    modelos_ref = dados_ref.get("modelos")
    if isinstance(modelos_ref, list):
        modelos_ref = modelos_ref.copy()
        catalogo.incluir_neon_medium({**dados_ref, "modelos": modelos_ref},
                                     [m["id_cli"] for m in sessao["modelos_draft"] if not m.get("manual")])
    for m in sessao["modelos_draft"]:
        chave = m["chave"]
        permitido = modelos_ref is None or chave in modelos_ref
        m["ligado"] = bool(permitido and f"{conta_ref}/{chave}" not in desligadas)
        cm_ref = dados_ref.get("camadas_modelos") or {}
        cams = (list(cm_ref[chave]) if isinstance(cm_ref.get(chave), list)
                else [c for c, _ in _CAMADAS_ORDEM if chave in ((cfg.get("camadas") or {}).get(c) or [])])
        if cams:
            m["camadas"] = cams
    return True


def _sem_grupos_cota(cfg: dict) -> dict:
    return {k: v for k, v in cfg.items() if k != "_grupos_cota"}


def _salvar_rascunho(chat: int, sessao: dict) -> None:
    cand = sessao["candidato"]
    conta = sessao["conta"]
    fab = cand["fabricante"]
    cfg_antes = catalogo.ler()
    perfis_antes = perfis.ler()
    cfg = deepcopy(cfg_antes)

    dias = int(sessao.get("dias_teste", 0))
    conta_cfg = {
        "fabricante": fab,
        "capacidade": float(sessao.get("capacidade", 1.0)),
        "ligada": True,
    }
    if dias > 0:
        conta_cfg["teste_ate"] = (_agora_dt() + timedelta(days=dias)).replace(microsecond=0).isoformat()

    modelos_conta = []
    camadas_modelos = {}
    desligadas = list(cfg.get("ofertas_desligadas") or [])
    for m in sessao["modelos_draft"]:
        chave = m["chave"]
        eh_novo = chave not in cfg["modelos"]
        if eh_novo:
            entry = {"fabricante": fab, "id_cli": m["id_cli"], "ligado": True}
            if fab == "gemini":
                # 2026-12-22 (auditoria): usa o grupo real do modelo (Gemini ou Claude/GPT).
                entry["grupo"] = AG.grupo_uso_modelo(m["id_cli"])
            cfg["modelos"][chave] = entry
        modelos_conta.append(chave)
        oferta = f"{conta}/{chave}"
        if m["ligado"] and m["camadas"]:
            if oferta in desligadas:
                desligadas.remove(oferta)
            if eh_novo:
                for cam in m["camadas"]:
                    if chave not in cfg["camadas"][cam]:
                        cfg["camadas"][cam].append(chave)
            else:
                # 2026-12-22 (auditoria): camadas customizadas ficam só nesta conta.
                camadas_modelo = [c for c in cfg["camadas"] if chave in cfg["camadas"][c]]
                if set(m["camadas"]) != set(camadas_modelo):
                    camadas_modelos[chave] = list(m["camadas"])
        else:
            if oferta not in desligadas:
                desligadas.append(oferta)

    conta_cfg["modelos"] = modelos_conta
    if camadas_modelos:
        conta_cfg["camadas_modelos"] = camadas_modelos
    inventariadas = catalogo.ler_inventario().get("contas")
    registro = inventariadas.get(conta) if isinstance(inventariadas, dict) else None
    if isinstance(registro, dict):
        catalogo.incluir_neon_medium(conta_cfg, registro.get("modelos"))
    cfg["contas"][conta] = conta_cfg
    cfg["ofertas_desligadas"] = desligadas

    primeiro_ligado = next((m["id_cli"] for m in sessao["modelos_draft"] if m["ligado"]), "")
    if not primeiro_ligado and sessao["modelos_draft"]:
        primeiro_ligado = sessao["modelos_draft"][0]["id_cli"]

    catalogo.gravar(cfg)
    try:
        perfis.registrar(
            conta,
            {
                "fabricante": fab,
                "home": str(cand["home"]),
                "estado_cli": str(cand["estado_cli"]),
                "bin": str(cand["bin"]),
                "nome": cand.get("nome") or conta,
                "modelo": primeiro_ligado,
                "ligada": True,
            },
        )
        perfis.aplicar()
    except Exception:
        catalogo.gravar(cfg_antes)
        perfis.gravar(perfis_antes)
        perfis.aplicar()
        raise

    _DESFAZER[chat] = {
        "antes_cfg": cfg_antes,
        "antes_perfis": perfis_antes,
        "depois_cfg": deepcopy(_sem_grupos_cota(catalogo.ler())),
        "depois_perfis": deepcopy(perfis.ler()),
        "conta": conta,
        "expira_em": _agora_ts() + SESSAO_TTL_S,
    }
    cota = sessao.get("cota")
    if not cota:
        # 2026-12-08 (dono): se não houve leitura prévia, tenta ler após Salvar sem falhar o cadastro.
        cota = _sondar_cota(cand)
    if cota and cota.get("sessao_pct") is not None and cota.get("semana_pct") is not None:
        cota_txt = f"{cota['sessao_pct'] * 100:.0f}% (5h) | {cota['semana_pct'] * 100:.0f}% (sem.)"
    else:
        cota_txt = "sem leitura (use 🔄 Ler uso agora)"
    status_txt = f"Em período de teste ({dias} {'dia' if dias == 1 else 'dias'})" if dias > 0 else "Uso pleno"
    msg_id = sessao.get("msg_id")
    _SESSOES.pop(chat, None)
    _limpar_espera(chat)
    _mostrar(
        msg_id,
        "✅ <b>Conta cadastrada</b>\n\n"
        f"Conta: <code>{N.esc(conta)}</code>\n"
        f"Status: {status_txt}\n"
        f"Cota atual: {cota_txt}\n\n"
        "Se mudou de ideia, pode desfazer agora.",
        [[N.b("↩️ Desfazer cadastro", "gia:nc:desf"), N.b("🏠 Menu", "gia:ver")]],
    )


def _desfazer(chat: int, msg_id) -> None:
    registro = _DESFAZER.get(chat)
    if not registro:
        _mostrar(msg_id, "ℹ️ Nenhum cadastro recente para desfazer.", [[N.b("🏠 Menu", "gia:ver")]])
        return
    if _agora_ts() > registro["expira_em"]:
        _DESFAZER.pop(chat, None)
        _mostrar(msg_id, "⏱️ O prazo de 10 minutos para desfazer expirou.", [[N.b("🏠 Menu", "gia:ver")]])
        return
    _DESFAZER.pop(chat, None)
    atual_cfg = _sem_grupos_cota(catalogo.ler())
    # 2026-12-22 (auditoria): recusa desfazer se catálogo ou perfis mudaram depois do cadastro.
    if catalogo.ultimo_erro is not None or (
        "depois_cfg" in registro and atual_cfg != registro["depois_cfg"]
    ) or (
        "depois_perfis" in registro and perfis.ler() != registro["depois_perfis"]
    ):
        _mostrar(
            msg_id,
            "⚠️ <b>Não foi possível desfazer</b>\n\n"
            "Houve alterações depois deste cadastro.\n"
            "Ajuste manualmente pelo menu das IAs para não apagar mudanças posteriores.",
            [[N.b("🎠 IAs", "gia:ver"), N.b("🏠 Início", "aj:inicio")]],
        )
        return
    catalogo.gravar(registro["antes_cfg"])
    perfis.gravar(registro["antes_perfis"])
    perfis.aplicar()
    _mostrar(
        msg_id,
        "↩️ Cadastro desfeito. Nenhuma alteração foi mantida.",
        [[N.b("➕ Cadastrar outra", "gia:nc:ini"), N.b("🏠 Menu", "gia:ver")]],
    )


def iniciar(msg_id=None):
    """Inicia o fluxo guiado de cadastro de conta nova (somente administrador)."""
    chat = N.chat_atual()
    if not _eh_admin(chat):
        US.avisar_bloqueio()
        return None
    with _TRAVA:
        _limpar_espera(chat)
        sessao = {
            "msg_id": msg_id,
            "criado_em": _agora_ts(),
            "atualizado_em": _agora_ts(),
            "etapa": "passo1",
            "candidatos": [],
            "candidato": None,
            "conta": "",
            "cota": None,
            "modelos_draft": [],
            "capacidade": 1.0,
            "dias_teste": 3,
            "modelo_idx": 0,
        }
        _SESSOES[chat] = sessao
        _tela_passo1(sessao)
        return sessao["msg_id"]


def cancelar(msg_id=None) -> None:
    """Cancela a sessão em memória sem gravar nada."""
    chat = N.chat_atual()
    if not _eh_admin(chat):
        US.avisar_bloqueio()
        return
    with _TRAVA:
        sessao = _SESSOES.pop(chat, None)
        _limpar_espera(chat)
        ancora = msg_id or (sessao or {}).get("msg_id")
        _mostrar(
            ancora,
            "❌ <b>Cadastro cancelado</b>\n\n"
            "Nenhuma conta foi salva.\n"
            "Os dados temporários foram descartados.",
            [[N.b("➕ Recomeçar", "gia:nc:ini"), N.b("🏠 Menu", "gia:ver")]],
        )


def responder_texto(acao: str, extra: str, texto: str) -> bool:
    """Trata respostas digitadas pelo administrador durante o onboarding."""
    chat = N.chat_atual()
    if not _eh_admin(chat):
        _limpar_espera(chat)
        US.avisar_bloqueio()
        return True
    _apagar_mensagem_digitada(chat)
    with _TRAVA:
        sessao = _expirar_se_preciso(chat)
        if not sessao:
            return True
        _tocar_sessao(sessao)
        valor = (texto or "").strip()
        if acao == "gia_nome":
            apelido = re.sub(r"[^a-zA-Z0-9_-]", "", valor)[:32]
            cfg = catalogo.ler()
            if len(apelido) < 2 or apelido in (cfg.get("contas") or {}) or apelido in AG.CONTAS:
                N.ESPERAS[chat] = {"acao": "gia_nome", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
                sessao["msg_id"] = _mostrar(
                    sessao.get("msg_id"),
                    "⚠️ Apelido inválido ou já em uso.\n"
                    "Digite um apelido curto (letras, números, - ou _):",
                    [[N.b("⬅️ Voltar", "gia:nc:voltar_conf"), N.b("❌ Cancelar", "gia:nc:canc")]],
                )
                return True
            sessao["conta"] = apelido
            _tela_conferencia(sessao)
            return True

        if acao == "gia_modelo":
            modelo_nome = " ".join(valor.split())[:80]
            if not modelo_nome:
                N.ESPERAS[chat] = {"acao": "gia_modelo", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
                return True
            cfg = catalogo.ler()
            fab = sessao["candidato"]["fabricante"]
            reservados = {m["chave"] for m in sessao["modelos_draft"]}
            chave = _chave_para_modelo(modelo_nome, fab, cfg, reservados)
            if not any(m["id_cli"] == modelo_nome for m in sessao["modelos_draft"]):
                sessao["modelos_draft"].append({
                    "chave": chave,
                    "id_cli": modelo_nome,
                    "ligado": True,
                    "camadas": _sugerir_camadas(chave, cfg),
                    "manual": True,
                    "a_testar": True,
                })
            _tela_passo3(sessao)
            return True

        if acao == "gia_cap":
            bruto = valor.replace("%", "").replace(",", ".").strip()
            try:
                num = float(bruto)
            except ValueError:
                num = -1.0
            cap = num / 100.0 if num > 2.0 else num
            if not (0.0 < cap <= 2.0):
                N.ESPERAS[chat] = {"acao": "gia_cap", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
                sessao["msg_id"] = _mostrar(
                    sessao.get("msg_id"),
                    "⚠️ Percentual inválido.\nDigite um número entre 10 e 200 (ex.: 75):",
                    [[N.b("⬅️ Voltar", "gia:nc:p4a"), N.b("❌ Cancelar", "gia:nc:canc")]],
                )
                return True
            sessao["capacidade"] = round(cap, 4)
            _tela_passo4b(sessao, 0)
            return True
    return False


def relatorio_teste(conta: str, *, desde=None, agora=None) -> str:
    """2026-12-08 (dono): monta o resumo pós-teste da conta com números de historico.ler()."""
    cfg = catalogo.ler()
    dados_conta = (cfg.get("contas") or {}).get(conta) or {}
    evs = [ev for ev in historico.ler(desde=desde) if isinstance(ev, dict) and ev.get("conta") == conta]
    tarefas = len(evs)
    deltas = []
    picos = []
    semanas = []
    falhas = 0
    for ev in evs:
        if ev.get("resultado") not in (None, "ok"):
            falhas += 1
        antes = ev.get("antes") if isinstance(ev.get("antes"), dict) else {}
        depois = ev.get("depois") if isinstance(ev.get("depois"), dict) else {}
        aj, dj = antes.get("janela"), depois.get("janela")
        if isinstance(aj, (int, float)) and isinstance(dj, (int, float)):
            picos.extend((aj, dj))
            if dj >= aj and not ev.get("virada") and ev.get("resultado") == "ok":
                deltas.append(dj - aj)
        elif isinstance(dj, (int, float)):
            picos.append(dj)
        ds = depois.get("semana")
        if isinstance(ds, (int, float)):
            semanas.append(ds)

    media = (sum(deltas) / len(deltas)) if deltas else 0.0
    pico = max(picos) if picos else 0.0
    if semanas:
        semana = semanas[-1]
    else:
        leitura = cotas.leituras(agora or _agora_dt()).get(conta) or {}
        semana = leitura.get("semana") or 0.0

    periodo_txt = "período concluído"
    ate = catalogo._parse_iso(dados_conta.get("teste_ate"))
    if ate and evs:
        t0 = historico._parse_dt(evs[0].get("t"))
        if t0:
            dias = max(1, round((ate - t0).total_seconds() / 86400))
            periodo_txt = f"{dias} {'dia' if dias == 1 else 'dias'}"

    return (
        "📊 Fim do período de teste\n\n"
        f"Conta: {conta}\n"
        f"Período: {periodo_txt} ({tarefas} tarefas leves)\n\n"
        "Consumo real medido:\n"
        f"• Média por tarefa: {media * 100:.1f}% da janela 5h\n"
        f"• Pico na janela 5h: {pico * 100:.0f}%\n"
        f"• Consumo semanal acumulado: {semana * 100:.0f}%\n"
        f"• Falhas ou bloqueios: {falhas}\n\n"
        "Deseja liberar para as camadas configuradas?"
    )


def botoes_fim_teste(conta: str) -> dict:
    """Botões de decisão do relatório pós-teste."""
    return {
        "inline_keyboard": [
            [N.b("🚀 Liberar uso pleno", f"gia:nc:lib:{conta}")],
            [N.b("⚙️ Ajustar camadas", "gia:ver"), N.b("Reduzir capacidade", f"gia:nc:red:{conta}")],
            [N.b("🧪 Estender teste", f"gia:nc:est:{conta}"), N.b("⏸️ Pausar conta", f"gia:nc:pau:{conta}")],
        ]
    }


def verificar_testes(agora=None) -> list[str]:
    """2026-12-08 (dono): avisa o admin uma vez quando teste_ate passa."""
    agora_dt = agora or _agora_dt()
    if getattr(agora_dt, "tzinfo", None) is not None:
        agora_dt = agora_dt.astimezone().replace(tzinfo=None)
    cfg = catalogo.ler()
    avisados = _ler_avisados()
    notificadas = []
    for conta, dados in (cfg.get("contas") or {}).items():
        if not isinstance(dados, dict):
            continue
        teste_ate = dados.get("teste_ate")
        ate = catalogo._parse_iso(teste_ate)
        if ate is None or ate > agora_dt:
            continue
        if avisados.get(conta) == teste_ate:
            continue
        texto = relatorio_teste(conta, agora=agora_dt)
        # 2026-12-22 (auditoria): só marca como avisada se o envio foi aceito (0 = adiada após bom dia).
        if N.enviar(texto, botoes=botoes_fim_teste(conta), chat=N.CHAT_ID) is None:
            continue
        avisados[conta] = teste_ate
        notificadas.append(conta)
    if notificadas:
        _gravar_avisados(avisados)
    return notificadas


def _tratar_pos_teste(acao: str, conta: str, msg_id) -> None:
    cfg = catalogo.ler()
    dados = (cfg.get("contas") or {}).get(conta)
    if not isinstance(dados, dict):
        _mostrar(msg_id, f"⚠️ Conta {N.esc(conta)} não encontrada no catálogo.", [[N.b("🏠 Menu", "gia:ver")]])
        return
    if acao == "lib":
        dados.pop("teste_ate", None)
        catalogo.gravar(cfg)
        _mostrar(msg_id, f"🚀 <b>Uso pleno liberado</b> para <code>{N.esc(conta)}</code>.", [[N.b("🎠 IAs", "gia:ver")]])
    elif acao == "red":
        atual = float(dados.get("capacidade", 1.0))
        dados["capacidade"] = 0.5 if atual >= 0.9 else round(max(0.25, atual / 2), 2)
        catalogo.gravar(cfg)
        _mostrar(
            msg_id,
            f"🌗 Capacidade de <code>{N.esc(conta)}</code> reduzida para {dados['capacidade'] * 100:.0f}%.",
            [[N.b("🎠 IAs", "gia:ver")]],
        )
    elif acao == "est":
        base = max(_agora_dt(), catalogo._parse_iso(dados.get("teste_ate")) or _agora_dt())
        dados["teste_ate"] = (base + timedelta(days=3)).replace(microsecond=0).isoformat()
        catalogo.gravar(cfg)
        avisados = _ler_avisados()
        if conta in avisados:
            avisados.pop(conta, None)
            _gravar_avisados(avisados)
        _mostrar(
            msg_id,
            f"🧪 Teste de <code>{N.esc(conta)}</code> estendido até {dados['teste_ate'][:16].replace('T', ' ')}.",
            [[N.b("🎠 IAs", "gia:ver")]],
        )
    elif acao == "pau":
        dados["ligada"] = False
        catalogo.gravar(cfg)
        _mostrar(msg_id, f"⏸️ Conta <code>{N.esc(conta)}</code> pausada.", [[N.b("🎠 IAs", "gia:ver")]])


def tratar_botao(resto: str, msg_id) -> None:
    """Despacha callbacks do onboarding (sub-rotas nc:... de gia:)."""
    chat = N.chat_atual()
    if not _eh_admin(chat):
        US.avisar_bloqueio()
        return
    acao, _, valor = resto.partition(":")

    if acao == "ini":
        iniciar(msg_id)
        return
    if acao == "canc":
        cancelar(msg_id)
        return
    if acao == "desf":
        with _TRAVA:
            _desfazer(chat, msg_id)
        return
    if acao in ("lib", "red", "est", "pau"):
        with _TRAVA:
            _tratar_pos_teste(acao, valor, msg_id)
        return

    with _TRAVA:
        havia_sessao = chat in _SESSOES
        sessao = _expirar_se_preciso(chat, msg_id)
        if not sessao:
            if acao not in ("ini", "canc", "desf"):
                # botão antigo sem sessão; a expirada já mostrou "encerrado por tempo"
                if not havia_sessao:
                    _mostrar(
                        msg_id,
                        "⏱️ Sessão de cadastro não encontrada ou expirada.",
                        [[N.b("➕ Recomeçar", "gia:nc:ini"), N.b("🏠 Menu", "gia:ver")]],
                    )
            return
        _tocar_sessao(sessao)
        _limpar_espera(chat)
        sessao["msg_id"] = msg_id or sessao.get("msg_id")

        if acao == "esc":
            cands = sessao.get("candidatos") or []
            if not valor.isdigit() or int(valor) >= len(cands):
                _tela_passo1(sessao)
                return
            cand = cands[int(valor)]
            cfg = catalogo.ler()
            dup = perfis.duplicada(cand.get("identidade"), cfg)
            if dup:
                _tela_duplicada(sessao, cand, dup, cfg)
                return
            sessao["candidato"] = cand
            sessao["conta"] = cand["id"]
            sessao["modelos_draft"] = []
            sessao["cota"] = None
            _tela_conferencia(sessao)
        elif acao == "voltar_conf":
            _tela_conferencia(sessao)
        elif acao == "nome":
            N.ESPERAS[chat] = {"acao": "gia_nome", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
            sessao["msg_id"] = _mostrar(
                sessao.get("msg_id"),
                "➕ <b>Nova conta de IA</b>\nPasso 1 de 6: Apelido da conta\n\n"
                "Digite um apelido curto (ex.: claude-obras-02):",
                [[N.b("⬅️ Voltar", "gia:nc:voltar_conf"), N.b("❌ Cancelar", "gia:nc:canc")]],
            )
        elif acao == "ok1":
            _executar_passo2(sessao)
        elif acao == "p3":
            _tela_passo3(sessao)
        elif acao == "addmod":
            N.ESPERAS[chat] = {"acao": "gia_modelo", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
            sessao["msg_id"] = _mostrar(
                sessao.get("msg_id"),
                "➕ <b>Nova conta de IA</b>\nPasso 3 de 6: Incluir modelo\n\n"
                "Digite o nome exato do modelo no CLI (ex.: gpt-6.2-codex):",
                [[N.b("⬅️ Voltar", "gia:nc:p3"), N.b("❌ Cancelar", "gia:nc:canc")]],
            )
        elif acao == "rmmod":
            for i in range(len(sessao["modelos_draft"]) - 1, -1, -1):
                if sessao["modelos_draft"][i].get("manual"):
                    sessao["modelos_draft"].pop(i)
                    break
            _tela_passo3(sessao)
        elif acao == "p4a":
            _tela_passo4a(sessao)
        elif acao == "cap":
            if valor == "outra":
                N.ESPERAS[chat] = {"acao": "gia_cap", "extra": "", "ate": _agora_ts() + SESSAO_TTL_S}
                sessao["msg_id"] = _mostrar(
                    sessao.get("msg_id"),
                    "➕ <b>Nova conta de IA</b>\nPasso 4 de 6: Outra capacidade\n\n"
                    "Digite o percentual (ex.: 75):",
                    [[N.b("⬅️ Voltar", "gia:nc:p4a"), N.b("❌ Cancelar", "gia:nc:canc")]],
                )
            else:
                try:
                    sessao["capacidade"] = float(valor)
                except ValueError:
                    sessao["capacidade"] = 1.0
                _tela_passo4b(sessao, 0)
        elif acao == "cop":
            if _aplicar_copia(sessao, valor, catalogo.ler()):
                _tela_passo5(sessao)
            else:
                _tela_passo4a(sessao)
        elif acao == "ml" and valor.isdigit():
            idx = int(valor)
            if 0 <= idx < len(sessao["modelos_draft"]):
                sessao["modelos_draft"][idx]["ligado"] = not sessao["modelos_draft"][idx]["ligado"]
            _tela_passo4b(sessao, idx)
        elif acao == "mc":
            idx_s, _, camada = valor.partition(":")
            if idx_s.isdigit() and camada in dict(_CAMADAS_ORDEM):
                idx = int(idx_s)
                if 0 <= idx < len(sessao["modelos_draft"]):
                    cams = sessao["modelos_draft"][idx]["camadas"]
                    if camada in cams:
                        cams.remove(camada)
                    else:
                        cams.append(camada)
                _tela_passo4b(sessao, idx)
        elif acao == "mp" and valor.isdigit():
            idx = int(valor)
            if idx + 1 < len(sessao["modelos_draft"]):
                _tela_passo4b(sessao, idx + 1)
            else:
                _tela_passo5(sessao)
        elif acao == "mprev" and valor.isdigit():
            idx = int(valor)
            if idx > 0:
                _tela_passo4b(sessao, idx - 1)
            else:
                _tela_passo4a(sessao)
        elif acao == "p4b_last":
            if sessao["modelos_draft"]:
                _tela_passo4b(sessao, len(sessao["modelos_draft"]) - 1)
            else:
                _tela_passo4a(sessao)
        elif acao == "tst" and valor.isdigit():
            sessao["dias_teste"] = int(valor)
            _tela_passo6(sessao)
        elif acao == "p5":
            _tela_passo5(sessao)
        elif acao == "salvar":
            try:
                _salvar_rascunho(chat, sessao)
            except (ValueError, OSError) as erro:
                _mostrar(
                    sessao.get("msg_id"),
                    f"⚠️ Não foi possível salvar o cadastro: {N.esc(str(erro))}",
                    [[N.b("⬅️ Voltar", "gia:nc:p5"), N.b("❌ Cancelar", "gia:nc:canc")]],
                )
