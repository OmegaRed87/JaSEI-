"""Tela do administrador (/ia) para gestão de contas, camadas, ofertas e piloto."""
from copy import deepcopy
from datetime import datetime
import hashlib
import threading

import sei_tokens
from jasei import contas_claude as CC
from jasei import nucleo as N
from jasei import usuarios as US
from jasei.ia import catalogo, consultas, cotas, descoberta, onboarding, saude

_LENDO = threading.Lock()

_CAMADAS = (
    ("padrao", "💬 Padrão"),
    ("ponta", "🏗️ Ponta"),
)
_USO_DA_CAMADA = {"ponta": "análise detalhada e trabalho difícil", "padrao": "análise geral e dia a dia"}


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


def _linha_conta(conta: str, dados: dict, leitura: dict | None, agora: datetime) -> list[str]:
    rotulo = CC.nome(conta)
    ligada = dados.get("ligada", False)
    status = "ligada" if ligada else "desligada"
    if catalogo.em_teste(dados, agora):
        status += " · teste"
    icone = "🟢" if ligada else "⚪"
    linhas = [f"{icone} <b>{N.esc(rotulo)}</b> · {status}"]

    if not leitura:
        linhas.append("⚠️ Sem dados de uso. Atualize a leitura.")
        return linhas

    j_pct = f"{leitura['janela'] * 100:.0f}%" if leitura.get("janela") is not None else "?"
    j_vira = f" (vira {leitura['janela_vira']:%d/%m às %H:%M})" if leitura.get("janela_vira") else ""
    s_pct = f"{leitura['semana'] * 100:.0f}%" if leitura.get("semana") is not None else "?"
    s_vira = f" (vira {leitura['semana_vira']:%d/%m às %H:%M})" if leitura.get("semana_vira") else ""
    lido = cotas._dt_valor(leitura.get("lido_em"))
    idade = int((agora - lido).total_seconds() // 60) if lido else -1
    idade_txt = f"há {idade} min" if idade >= 0 else "horário incerto"
    linhas.append(f"   5 h {j_pct}{j_vira} · semana {s_pct}{s_vira} · {idade_txt}")
    if cotas._leitura_valida(leitura):
        tetos = cotas.tetos({**leitura, "conta": conta}, agora, noite=cotas.noite(agora), interativo=False)
        janela = min(tetos["janela"], 0.70) if catalogo.em_teste(dados, agora) else tetos["janela"]
        linhas.append(f"   Tetos automáticos agora · 5 h {janela:.0%} · semana {tetos['semana']:.1%}")
    if not leitura.get("valida"):
        linhas.append(f"   ⚠️ {N.esc(leitura.get('motivo') or 'leitura inválida')}")
    return linhas


def _nomes_contas(contas) -> str:
    """"Codex 1 a 7, Gemini 2": números seguidos da mesma família viram uma faixa."""
    faixas = []
    for nome in (CC.nome(c) for c in sorted(contas, key=sei_tokens.ordem_conta)):
        familia, _, numero = nome.rpartition(" ")
        if not familia or not numero.isdigit():
            faixas.append([nome, None, None])
        elif faixas and faixas[-1][0] == familia and faixas[-1][2] == int(numero) - 1:
            faixas[-1][2] += 1
        else:
            faixas.append([familia, int(numero), int(numero)])
    return ", ".join(f if a is None else f"{f} {a}" if a == b else f"{f} {a} {'e' if b == a + 1 else 'a'} {b}"
                     for f, a, b in faixas) or "nenhuma conta agora"


def _avisos_da_conta(cfg, problemas, agora):
    """O que foge do normal em cada conta. Sem nada diferente, a tela mostra só o uso."""
    contas, lideres = cfg.get("contas") or {}, {}
    for c, d in contas.items():
        lideres.setdefault((d.get("fabricante", ""), catalogo.grupo_cota(cfg, c)), c)
    regras = CC.ler().get("restricoes") or {}

    def avisos(conta, dados, uso):
        linhas = []
        if not dados.get("ligada"):
            linhas.append("⏸️ Desligada")
        if catalogo.em_teste(dados, agora):
            linhas.append("🧪 Em teste")
        regra = regras.get(conta) or {}
        ate = cotas._dt_valor(regra.get("ate"))
        if ate and ate > agora:
            partes = [f"{regra[campo]:.0%} {nome}" for campo, nome in (("sessao_max", "das 5 horas"), ("semana_max", "da semana"))
                      if regra.get(campo) is not None] + (["só de noite"] if regra.get("so_noite") else [])
            if dia := regra.get("dia"):
                partes.insert(0, f"{dia['sessao_max']:.0%} das {dia['de']} às {dia['ate']}")
            linhas.append(f"✋ Limite do robô: {' · '.join(partes)}, até {ate:%d/%m %H:%M}")
        grupo = catalogo.grupo_cota(cfg, conta)
        lider = grupo if grupo in contas else lideres.get((dados.get("fabricante", ""), grupo), conta)
        if lider != conta:
            linhas.append(f"🔗 Compartilha o limite com {N.esc(CC.nome(lider))}")
        if conta in problemas:
            linhas.append(f"⛔ {N.esc(saude.motivo_descarte(problemas[conta]))}")
        if uso and not uso.get("valida"):
            linhas.append(f"⚠️ {N.esc(uso.get('motivo') or 'leitura inválida')}")
        return linhas
    return avisos


def tela(msg_id=None, *, agora=None) -> None:
    """Painel principal do administrador (/ia), com o mesmo bloco por conta da Situação (26/12/2026, dono)."""
    from jasei import cota_claude as Q

    if not _eh_admin():
        US.avisar_bloqueio()
        return
    agora = agora or datetime.now()
    cfg, problemas = catalogo.ler_piloto(), saude.problemas()
    linhas = ["🎠 <b>Gestão das IAs</b>", "", "<i>🟢 0 a 49% · 🟡 50 a 89% · 🔴 90% ou mais</i>",
              "<i>🕒 hora em que as 5 horas viram / quando a semana vira</i>", "",
              *Q.linhas_uso_por_conta(agora, _avisos_da_conta(cfg, problemas, agora))]
    inv = descoberta.ler_inventario()
    for camada, titulo in reversed(_CAMADAS):
        por_modelo = {m: [] for m in (cfg.get("camadas") or {}).get(camada) or []}
        for conta, modelo in catalogo._ofertas_da_camada(cfg, camada, inv, agora=agora):
            if conta not in problemas:
                por_modelo.setdefault(modelo, []).append(conta)
        linhas += ["", f"<b>{titulo}</b> · {_USO_DA_CAMADA[camada]}"]
        for modelo, contas in por_modelo.items():
            dados = (cfg.get("modelos") or {}).get(modelo) or {}
            nome = dados.get("id_cli") or modelo
            linhas.append(f"• {N.esc(nome.capitalize() if dados.get('fabricante') == 'claude' else nome)}: {N.esc(_nomes_contas(contas))}")
    linhas.append(f"\n<i>Atualizado em {agora:%d/%m/%Y às %H:%M}</i>")
    _mostrar(msg_id, "\n".join(linhas), [
        [N.b("🔄 Ler uso agora", "gia:ler"), N.b("➕ Conta nova", "gia:nc:ini")],
        [N.b("🏗️ Ponta", "gia:cam:ponta"), N.b("💬 Padrão", "gia:cam:padrao")],
        [N.b("📊 Consultas da fila", "gia:sondas")],
        [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]])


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
        for conta, dados_c in sorted((cfg.get("contas") or {}).items(), key=lambda par: sei_tokens.ordem_conta(par[0])):
            if not isinstance(dados_c, dict) or dados_c.get("fabricante") != fab:
                continue
            modelos_c = dados_c.get("modelos")
            if modelos_c is not None and modelo not in modelos_c:
                continue
            oferta = f"{conta}/{modelo}"
            ativa = dados_c.get("ligada", True) and dados_m.get("ligado", True) and oferta not in desligadas
            marca = "🟢" if ativa else "⚪"
            linhas.append(f"   {marca} {N.esc(CC.nome(conta))}")
            h = _token(oferta)
            botoes.append([N.b(f"{marca} {CC.nome(conta)} · {modelo}"[:24], f"gia:of:{camada}:{h}")])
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


def _ligar_conta(conta: str, ligar: bool, msg_id) -> None:
    """2027-01-01 (dono): desativa do carrossel, pelo aviso de problema, a conta que não vai voltar."""
    # Direto do arquivo: ler() devolve o padrão se ele estiver ilegível, e gravá-lo apagaria as escolhas do dono.
    try:
        cfg = catalogo._mesclar_declarado(catalogo._ler_declarado())
    except FileNotFoundError:
        cfg = deepcopy(catalogo.PADRAO)
    except (OSError, ValueError):
        cfg = {"contas": {}}
    if conta not in cfg["contas"]:
        _mostrar(msg_id, "⚠️ Não consegui ler essa conta na configuração. Nada foi alterado.",
                 [[N.b("🎠 Gestão das IAs", "gia:ver")]])
        return
    cfg["contas"][conta]["ligada"] = ligar
    if not _gravar_ou_avisar(cfg, msg_id):
        return
    nome = N.esc(sei_tokens.nome_conta(conta))
    if ligar:
        texto = f"▶️ Conta de IA <b>{nome}</b> de volta ao carrossel."
        if conta in saude.problemas():
            texto += "\nEla ainda consta com problema: só recebe trabalho depois que um teste der certo."
        botao = N.b("⏸️ Desativar do carrossel", f"gia:des:{conta}")
    else:
        texto = (f"⏸️ Conta de IA <b>{nome}</b> desativada do carrossel.\n"
                 "Ela não recebe trabalho novo. O que já estiver rodando nela termina.")
        botao = N.b("▶️ Reativar", f"gia:lig:{conta}")
    _mostrar(msg_id, texto, [[botao], [N.b("🎠 Gestão das IAs", "gia:ver")]])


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
    if acao == "sondas":
        if valor in consultas.MODOS:
            try:
                consultas.definir(valor)
            except OSError:
                _mostrar(msg_id, "Não consegui gravar a opção.", [[N.b("◀️ Voltar", "gia:ver")]])
                return
        atual = consultas.modo()
        linhas = ["📊 <b>Consultas de uso da fila</b>", *consultas.resumo(datetime.now()), "",
                  "Observar mede quando uma leitura recente bastaria e segue consultando.",
                  "Economizar reaproveita, por até 5 min, uma leitura que já exclui um grupo pelo teto. "
                  "Se nenhuma opção couber, confiro de novo.",
                  "Padrão anterior mantém as consultas usuais sem a comparação.",
                  "", "A escolha vale para todas as unidades. Pedidos pessoais e reservas continuam com a verificação normal."]
        botoes = [[N.b(("✅ " if atual == chave else "") + titulo, f"gia:sondas:{chave}")]
                  for chave, titulo in consultas.MODOS.items()]
        _mostrar(msg_id, "\n".join(linhas), botoes + [[N.b("◀️ Voltar", "gia:ver")]])
        return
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
    if acao in ("des", "lig"):
        _ligar_conta(valor, acao == "lig", msg_id)
        return
    if acao == "ler":
        _ler_uso_agora(msg_id)
        return
    tela(msg_id)
