"""Tela do administrador (/ia) para gestão de contas, camadas, ofertas e piloto."""
from copy import deepcopy
from datetime import datetime
import hashlib
import re
import threading

from jasei import contas_claude as CC
from jasei import nucleo as N
from jasei import usuarios as US
from jasei.ia import catalogo, cotas, descoberta, onboarding, pausas

try:
    from jasei.ia import piloto
except ImportError:
    piloto = None


_LENDO = threading.Lock()

_CAMADAS = (
    ("complexa", "🏗️ Complexa"),
    ("dia", "💬 Dia a dia"),
    ("planejamento", "🧭 Planejamento"),
    ("economica", "🪙 Econômica"),
)
_FAB_LABEL = {"claude": "Claude", "gemini": "Gemini", "codex": "Codex"}


def _piloto_mod():
    if piloto is not None:
        return piloto
    try:
        from jasei.ia import piloto as mod
        return mod
    except ImportError:
        return None


def _eh_admin() -> bool:
    return US.nivel_de(N.chat_atual()) == "admin"


def _token(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()[:10]


def _mostrar(msg_id, texto: str, botoes: list[list[dict]]):
    markup = {"inline_keyboard": botoes}
    if msg_id:
        return N.editar(msg_id, texto, html=True, botoes=markup)
    return N.enviar(texto, html=True, botoes=markup)


def _traduzir_erro(erro: Exception) -> str:
    msg = str(erro).strip()
    if not msg:
        return "Não foi possível salvar a alteração."
    return msg


def _gravar_ou_avisar(cfg: dict, msg_id, voltar: str = "gia:ver") -> bool:
    try:
        catalogo.gravar(cfg)
        return True
    except (ValueError, OSError) as erro:
        _mostrar(
            msg_id,
            "⚠️ <b>Não foi possível salvar</b>\n\n"
            f"Motivo: {N.esc(_traduzir_erro(erro))}\n"
            "Nenhuma alteração foi mantida.",
            [[N.b("◀️ Voltar", voltar), N.b("🏠 Início", "aj:inicio")]],
        )
        return False


def _modelos_novos(cfg: dict) -> list[str]:
    """2026-12-08 (dono): reúne os modelos descobertos fora do catálogo ainda não ignorados."""
    ignorados = set(cfg.get("novos_ignorados") or ())
    conhecidos = {
        m.get("id_cli")
        for m in (cfg.get("modelos") or {}).values()
        if isinstance(m, dict) and m.get("id_cli")
    }
    saida = []
    vistos = set()
    for id_cli in cfg.get("novos") or ():
        if isinstance(id_cli, str) and id_cli and id_cli not in conhecidos and id_cli not in ignorados and id_cli not in vistos:
            vistos.add(id_cli)
            saida.append(id_cli)
    inv = descoberta.ler_inventario()
    for reg in (inv.get("contas") or {}).values():
        if not isinstance(reg, dict):
            continue
        for id_cli in reg.get("modelos") or ():
            if isinstance(id_cli, str) and id_cli and id_cli not in conhecidos and id_cli not in ignorados and id_cli not in vistos:
                vistos.add(id_cli)
                saida.append(id_cli)
    return saida


def _inferir_fabricante(id_cli: str, cfg: dict, inv: dict) -> str:
    for conta, reg in ((inv or {}).get("contas") or {}).items():
        if isinstance(reg, dict) and id_cli in (reg.get("modelos") or ()):
            fab = (cfg.get("contas") or {}).get(conta, {}).get("fabricante")
            if fab:
                return fab
            fab = descoberta._fabricante_conta(conta, cfg)
            if fab:
                return fab
    low = id_cli.lower()
    if low.startswith("gemini") or "neon" in low or "carbon" in low or "hydrogen" in low:
        return "gemini"
    if low.startswith("gpt") or "codex" in low or "astra" in low or "sol" in low:
        return "codex"
    return "claude"


def _chave_nova(id_cli: str, cfg: dict) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", id_cli.lower()).strip("_")[:24] or "modelo"
    chave = base
    n = 2
    modelos = cfg.get("modelos") or {}
    while chave in modelos:
        chave = f"{base}_{n}"
        n += 1
    return chave


def _linha_conta(conta: str, dados: dict, leitura: dict | None, agora: datetime,
                 *, mesma_cota_de: str | None = None, pausa=None) -> list[str]:
    nome = CC.nome(conta)
    rotulo = f"{nome} ({conta})" if nome.lower() != conta.lower() else conta
    fab = _FAB_LABEL.get(dados.get("fabricante", ""), dados.get("fabricante", ""))
    ligada = dados.get("ligada", False)
    cap_pct = float(dados.get("capacidade", 1.0)) * 100
    status = "ligada" if ligada else "desligada"
    if catalogo.em_teste(dados, agora):
        status += " · teste"
    icone = "⏸️" if pausa else "🟢" if ligada else "⚪"
    # 2026-12-09 (dono): indica na linha quando a conta compartilha a cota de outra.
    cabecalho = f"{icone} <b>{N.esc(rotulo)}</b> · {fab} · {status} · cap. {cap_pct:.0f}%"
    if mesma_cota_de:
        cabecalho += f" · mesma cota de {N.esc(mesma_cota_de)}"
    linhas = [cabecalho]
    if pausa:
        linhas.append(f"   ⏸️ Pausada até {pausa['ate']:%d/%m às %H:%M} · {N.esc(pausa.get('motivo', ''))}")

    if not leitura:
        linhas.append("   ⚠️ leitura ausente")
        return linhas

    j_pct = f"{leitura['janela'] * 100:.0f}%" if leitura.get("janela") is not None else "?"
    j_vira = f" (vira {leitura['janela_vira']:%d/%m às %H:%M})" if leitura.get("janela_vira") else ""
    s_pct = f"{leitura['semana'] * 100:.0f}%" if leitura.get("semana") is not None else "?"
    s_vira = f" (vira {leitura['semana_vira']:%d/%m às %H:%M})" if leitura.get("semana_vira") else ""
    linhas.append(f"   5 h {j_pct}{j_vira} · semana {s_pct}{s_vira}")
    if leitura.get("valida") and leitura.get("semana_vira") and leitura["semana_vira"] > agora:
        teto = cotas.tetos(leitura, agora, noite=cotas.noite(agora), interativo=True)["semana"]
        linhas.append(f"   Teto semanal de hoje (base): {teto:.0%}")
    if not leitura.get("valida"):
        linhas.append(f"   ⚠️ {N.esc(leitura.get('motivo') or 'leitura inválida')}")
    return linhas


def tela(msg_id=None, *, agora=None) -> None:
    """Painel principal do administrador (/ia)."""
    if not _eh_admin():
        US.avisar_bloqueio()
        return
    agora_dt = agora or datetime.now()
    cfg = catalogo.ler()
    inv = descoberta.ler_inventario()
    leituras = cotas.leituras(agora_dt)

    contas_cfg = cfg.get("contas") or {}
    lideres_cota = {}
    for c, d_c in contas_cfg.items():
        if isinstance(d_c, dict):
            lideres_cota.setdefault((d_c.get("fabricante", ""), catalogo.grupo_cota(cfg, c)), c)

    p = _piloto_mod()
    piloto_on = bool(p.ligado()) if p and hasattr(p, "ligado") else False
    contas_pausadas = pausas.ler(agora_dt) if piloto_on else {}
    linhas = ["🎠 <b>Gestão das IAs</b>",
              "🎠 Ligado · escolho conta, modelo e esforço a cada chamada." if piloto_on
              else "🎠 Desligado · vale a escolha do modo anterior.", ""]
    for conta, dados in contas_cfg.items():
        if isinstance(dados, dict):
            grupo = catalogo.grupo_cota(cfg, conta)
            lider = lideres_cota.get((dados.get("fabricante", ""), grupo), conta)
            ref = grupo if (grupo in contas_cfg and grupo != conta) else (lider if lider != conta else None)
            linhas.extend(_linha_conta(conta, dados, leituras.get(conta), agora_dt, mesma_cota_de=ref,
                                       pausa=contas_pausadas.get(conta)))

    linhas.append("")
    linhas.append("<b>Camadas</b>")
    for camada, titulo in _CAMADAS:
        modelos = (cfg.get("camadas") or {}).get(camada) or []
        ofertas = list(catalogo._ofertas_da_camada(cfg, camada, inv, agora=agora_dt))
        por_modelo: dict[str, list[str]] = {m: [] for m in modelos}
        for c, m in ofertas:
            por_modelo.setdefault(m, []).append(c)
        linhas.append(titulo)
        if not modelos:
            linhas.append("   (sem modelos)")
        else:
            for m in modelos:
                contas_m = ", ".join(por_modelo.get(m) or ()) or "nenhuma conta"
                linhas.append(f"   • {N.esc(m)}: {N.esc(contas_m)}")

    novos = _modelos_novos(cfg)
    botoes = [
        [N.b("🏗️ Complexa", "gia:cam:complexa"), N.b("💬 Dia a dia", "gia:cam:dia")],
        [N.b("🧭 Planej.", "gia:cam:planejamento"), N.b("🪙 Econômica", "gia:cam:economica")],
    ]
    if novos:
        linhas.append("")
        linhas.append("<b>Modelos novos esperando aprovação</b>")
        for id_cli in novos:
            linhas.append(f"   • <code>{N.esc(id_cli)}</code>")
            h = _token(id_cli)
            curto = id_cli if len(id_cli) <= 10 else id_cli[:9] + "…"
            botoes.append([N.b(f"✅ Aprovar {curto}", f"gia:apr:{h}"), N.b("✖️ Ignorar", f"gia:ign:{h}")])

    linhas += ["", "➕ Conta nova · faça o login no terminal e escolha a conta aqui."]
    if N.LEITURA_USO_MIN:
        linhas.append(f"🔄 Atualizo o uso a cada {N.LEITURA_USO_MIN} min. Para antecipar, toque em Ler uso agora.")
    else:
        linhas.append("🔄 Para atualizar o uso, toque em Ler uso agora.")

    botoes.append([N.b("🎠 Desligar carrossel" if piloto_on else "🎠 Ligar carrossel", "gia:piloto")])
    botoes.append([N.b("🔄 Ler uso agora", "gia:ler"), N.b("➕ Conta nova", "gia:nc:ini")])
    botoes.append([N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")])
    _mostrar(msg_id, "\n".join(linhas), botoes)


def _tela_camada(camada: str, msg_id) -> None:
    cfg = catalogo.ler()
    if camada not in (cfg.get("camadas") or {}):
        tela(msg_id)
        return
    titulo = dict(_CAMADAS).get(camada, camada)
    desligadas = set(cfg.get("ofertas_desligadas") or ())
    modelos_cam = (cfg.get("camadas") or {}).get(camada) or []

    linhas = [f"{titulo} · <b>Ofertas</b>", ""]
    botoes = []
    for modelo in modelos_cam:
        dados_m = (cfg.get("modelos") or {}).get(modelo) or {}
        fab = dados_m.get("fabricante")
        linhas.append(f"<b>{N.esc(modelo)}</b> ({N.esc(dados_m.get('id_cli', modelo))})")
        for conta, dados_c in (cfg.get("contas") or {}).items():
            if not isinstance(dados_c, dict) or dados_c.get("fabricante") != fab:
                continue
            modelos_c = dados_c.get("modelos")
            if modelos_c is not None and modelo not in modelos_c:
                continue
            oferta = f"{conta}/{modelo}"
            ativa = dados_c.get("ligada", True) and dados_m.get("ligado", True) and oferta not in desligadas
            marca = "🟢" if ativa else "⚪"
            linhas.append(f"   {marca} {N.esc(oferta)}")
            h = _token(oferta)
            botoes.append([N.b(f"{marca} {oferta}"[:20], f"gia:of:{camada}:{h}")])
        linhas.append("")

    botoes.append([N.b("🔀 Modelos da camada", f"gia:cm:{camada}")])
    botoes.append([N.b("◀️ Voltar", "gia:ver"), N.b("🏠 Início", "aj:inicio")])
    _mostrar(msg_id, "\n".join(linhas).strip(), botoes)


def _tela_modelos_camada(camada: str, msg_id) -> None:
    cfg = catalogo.ler()
    if camada not in (cfg.get("camadas") or {}):
        tela(msg_id)
        return
    titulo = dict(_CAMADAS).get(camada, camada)
    atuais = set((cfg.get("camadas") or {}).get(camada) or ())
    linhas = [f"{titulo} · <b>Modelos na camada</b>", "", "Toque para incluir ou tirar da camada:"]
    botoes = []
    for modelo, dados_m in (cfg.get("modelos") or {}).items():
        marca = "✅" if modelo in atuais else "⬜"
        linhas.append(f"• {marca} <code>{N.esc(modelo)}</code> ({N.esc(dados_m.get('fabricante', ''))})")
        botoes.append([
            N.b(f"{marca} {modelo}"[:18], f"gia:tm:{camada}:{_token(modelo)}"),
            N.b("🔀 Camadas", f"gia:mod:{_token(modelo)}"),
        ])
    botoes.append([N.b("◀️ Voltar", f"gia:cam:{camada}"), N.b("🏠 Início", "aj:inicio")])
    _mostrar(msg_id, "\n".join(linhas), botoes)


def _tela_camadas_modelo(h_modelo: str, msg_id) -> None:
    cfg = catalogo.ler()
    modelo = next((m for m in (cfg.get("modelos") or {}) if _token(m) == h_modelo), None)
    if not modelo:
        tela(msg_id)
        return
    linhas = [f"🔀 <b>Camadas de {N.esc(modelo)}</b>", "", "Um modelo pode estar em várias camadas:"]
    botoes = []
    for c_chave, c_titulo in _CAMADAS:
        presente = modelo in ((cfg.get("camadas") or {}).get(c_chave) or [])
        marca = "✅" if presente else "⬜"
        linhas.append(f"• {marca} {c_titulo}")
        botoes.append([N.b(f"{marca} {c_titulo}"[:20], f"gia:mc:{h_modelo}:{c_chave}")])
    botoes.append([N.b("◀️ Voltar", "gia:ver"), N.b("🏠 Início", "aj:inicio")])
    _mostrar(msg_id, "\n".join(linhas), botoes)


def _tela_aprovar_novo(h_novo: str, msg_id) -> None:
    cfg = catalogo.ler()
    inv = descoberta.ler_inventario()
    id_cli = next((m for m in _modelos_novos(cfg) if _token(m) == h_novo), None)
    if not id_cli:
        tela(msg_id)
        return
    fab = _inferir_fabricante(id_cli, cfg, inv)
    texto = (
        "🆕 <b>Aprovar modelo novo</b>\n\n"
        f"Modelo: <code>{N.esc(id_cli)}</code>\n"
        f"Fabricante: {_FAB_LABEL.get(fab, fab)}\n\n"
        "Em qual camada deseja incluir?"
    )
    botoes = [
        [N.b("🏗️ Complexa", f"gia:aprl:{h_novo}:complexa"), N.b("💬 Dia a dia", f"gia:aprl:{h_novo}:dia")],
        [N.b("🧭 Planej.", f"gia:aprl:{h_novo}:planejamento"), N.b("🪙 Econômica", f"gia:aprl:{h_novo}:economica")],
        [N.b("◀️ Voltar", "gia:ver")],
    ]
    _mostrar(msg_id, texto, botoes)


def _alternar_oferta(camada: str, h_oferta: str, msg_id) -> None:
    cfg = deepcopy(catalogo.ler())
    desligadas = list(cfg.get("ofertas_desligadas") or [])
    alvo = None
    for modelo in (cfg.get("camadas") or {}).get(camada) or []:
        fab = ((cfg.get("modelos") or {}).get(modelo) or {}).get("fabricante")
        for conta, dados_c in (cfg.get("contas") or {}).items():
            if isinstance(dados_c, dict) and dados_c.get("fabricante") == fab:
                cand = f"{conta}/{modelo}"
                if _token(cand) == h_oferta:
                    alvo = cand
                    break
        if alvo:
            break
    if not alvo:
        _tela_camada(camada, msg_id)
        return
    if alvo in desligadas:
        desligadas.remove(alvo)
    else:
        desligadas.append(alvo)
    cfg["ofertas_desligadas"] = desligadas
    if _gravar_ou_avisar(cfg, msg_id, voltar=f"gia:cam:{camada}"):
        _tela_camada(camada, msg_id)


def _alternar_modelo_na_camada(camada: str, h_modelo: str, msg_id, *, voltar_para: str = "cm") -> None:
    cfg = deepcopy(catalogo.ler())
    modelo = next((m for m in (cfg.get("modelos") or {}) if _token(m) == h_modelo), None)
    if not modelo or camada not in (cfg.get("camadas") or {}):
        tela(msg_id)
        return
    lista = list(cfg["camadas"][camada])
    if modelo in lista:
        lista.remove(modelo)
    else:
        lista.append(modelo)
    cfg["camadas"][camada] = lista
    voltar = f"gia:mod:{h_modelo}" if voltar_para == "mod" else f"gia:cm:{camada}"
    if _gravar_ou_avisar(cfg, msg_id, voltar=voltar):
        if voltar_para == "mod":
            _tela_camadas_modelo(h_modelo, msg_id)
        else:
            _tela_modelos_camada(camada, msg_id)


def _aprovar_novo_em_camada(h_novo: str, camada: str, msg_id) -> None:
    cfg = deepcopy(catalogo.ler())
    inv = descoberta.ler_inventario()
    id_cli = next((m for m in _modelos_novos(cfg) if _token(m) == h_novo), None)
    if not id_cli or camada not in (cfg.get("camadas") or {}):
        tela(msg_id)
        return
    fab = _inferir_fabricante(id_cli, cfg, inv)
    chave = _chave_nova(id_cli, cfg)
    entry = {"fabricante": fab, "id_cli": id_cli, "ligado": True}
    if fab == "gemini":
        entry["grupo"] = "Claude and GPT models" if id_cli.lower().startswith(("claude ", "gpt ", "gpt-")) else "Gemini Models"
    cfg["modelos"][chave] = entry
    if chave not in cfg["camadas"][camada]:
        cfg["camadas"][camada].append(chave)
    cfg["novos"] = [x for x in (cfg.get("novos") or []) if x != id_cli]
    if "novos_ignorados" in cfg:
        cfg["novos_ignorados"] = [x for x in cfg["novos_ignorados"] if x != id_cli]
    if _gravar_ou_avisar(cfg, msg_id):
        tela(msg_id)


def _ignorar_novo(h_novo: str, msg_id) -> None:
    cfg = deepcopy(catalogo.ler())
    id_cli = next((m for m in _modelos_novos(cfg) if _token(m) == h_novo), None)
    if not id_cli:
        tela(msg_id)
        return
    ignorados = list(cfg.get("novos_ignorados") or [])
    if id_cli not in ignorados:
        ignorados.append(id_cli)
    cfg["novos_ignorados"] = ignorados
    cfg["novos"] = [x for x in (cfg.get("novos") or []) if x != id_cli]
    if _gravar_ou_avisar(cfg, msg_id):
        tela(msg_id)


def _ler_uso_agora(msg_id) -> None:
    if not _LENDO.acquire(blocking=False):
        N.enviar("⏳ Já estou lendo o uso das contas.")
        return
    chat = N.chat_atual()

    def _tarefa():
        try:
            N.ATUAL.chat = chat
            CC.atualizar_uso_periodico(intervalo_min=0.01, forcar=True)  # 09/12 (dono): pedido lê tudo
            try:
                descoberta.atualizar_inventario(cfg=catalogo.ler())
            except Exception as erro:
                N.evento("erro", onde="ia.admin.atualizar_inventario", erro=repr(erro)[:200])
            tela(msg_id)
        except Exception as erro:
            N.evento("erro", onde="ia.admin.ler_uso", erro=repr(erro)[:200])
        finally:
            _LENDO.release()

    _mostrar(msg_id, "⏳ Lendo o uso das contas de IA…", [[N.b("◀️ Voltar", "gia:ver")]])
    threading.Thread(target=_tarefa, daemon=True).start()


def tratar_botao(resto: str, msg_id) -> None:
    """Despacha todos os callbacks gia:* com revalidação de administrador."""
    if not _eh_admin():
        US.avisar_bloqueio()
        return

    acao, _, valor = resto.partition(":")
    if acao == "nc":
        onboarding.tratar_botao(valor, msg_id)
        return
    if acao in ("", "ver"):
        tela(msg_id)
        return
    if acao == "cam":
        _tela_camada(valor, msg_id)
        return
    if acao == "cm":
        _tela_modelos_camada(valor, msg_id)
        return
    if acao == "of":
        camada, _, h_oferta = valor.partition(":")
        _alternar_oferta(camada, h_oferta, msg_id)
        return
    if acao == "tm":
        camada, _, h_modelo = valor.partition(":")
        _alternar_modelo_na_camada(camada, h_modelo, msg_id, voltar_para="cm")
        return
    if acao == "mod":
        _tela_camadas_modelo(valor, msg_id)
        return
    if acao == "mc":
        h_modelo, _, camada = valor.partition(":")
        _alternar_modelo_na_camada(camada, h_modelo, msg_id, voltar_para="mod")
        return
    if acao == "apr":
        _tela_aprovar_novo(valor, msg_id)
        return
    if acao == "aprl":
        h_novo, _, camada = valor.partition(":")
        _aprovar_novo_em_camada(h_novo, camada, msg_id)
        return
    if acao == "ign":
        _ignorar_novo(valor, msg_id)
        return
    if acao == "piloto":
        p = _piloto_mod()
        if p and hasattr(p, "ligar") and hasattr(p, "ligado"):
            p.ligar(not bool(p.ligado()))
            tela(msg_id)
        else:
            _mostrar(
                msg_id,
                "⚠️ Chave do carrossel novo ainda não está disponível.",
                [[N.b("◀️ Voltar", "gia:ver")]],
            )
        return
    if acao == "ler":
        _ler_uso_agora(msg_id)
        return
    if acao == "lib":
        from jasei.ia import pausas
        pausas.liberar(valor)          # 2026-12-09 (dono): admin libera a conta pausada por teto + 10 %
    tela(msg_id)
