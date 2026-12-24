"""Perfis Claude Code, credenciais e leituras de uso por conta."""
import json
import os
import re
import sei_tokens
import threading
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import jasei.antigravity as AG
import jasei.nucleo as N  # noqa: E402,F401

TRAVA = threading.RLock()
PADRAO = [("conta1", "~/.claude"), ("conta2", "~/.claude-conta2"), ("conta3", "~/.claude-conta3")]
LENDO = threading.Lock()
TRAVA_AVISO_IA = threading.Lock()


def arq():
    """Resolvido na hora (e sem criar a pasta). Na suíte de testes o registro real fica invisível: sem ele não há troca
    nem gravação de uso (um teste antigo chegou a gravar uso falso no registro real em 26/11)."""
    import sys
    if "unittest" in sys.modules:                # o robô nunca importa unittest; os testes das contas trocam arq()
        return N.PRIVADO / "contas_claude.teste-nao-existe.json"
    return N.PRIVADO / "contas_claude.json"


def _pasta(dir_):
    return Path(str(dir_).replace("~", str(Path.home()), 1))


def _ler_registro(caminho):
    try:
        bruto = caminho.read_bytes()
    except FileNotFoundError:
        return None
    dados = json.loads(bruto.decode("utf-8"))
    if not isinstance(dados, dict) or not dados.get("perfis"):
        raise ValueError("registro sem perfis")
    return dados


def _registrar_ilegivel(caminho, erro):
    N.evento("erro", onde="contas_claude.ler", arquivo=str(caminho), erro=repr(erro)[:300])
    try:
        if any(caminho.parent.glob(f"{caminho.name}.ilegivel-*")):
            return
        bruto = caminho.read_bytes()
        copia = caminho.with_name(f"{caminho.name}.ilegivel-{datetime.now():%Y%m%d-%H%M%S}")
        with open(copia, "xb", opener=lambda nome, flags: os.open(nome, flags, 0o600)) as destino:
            destino.write(bruto)
    except FileExistsError:
        pass
    except OSError as e:
        N.evento("erro", onde="contas_claude.ler", arquivo=str(caminho), erro_copia=repr(e)[:300])
    else:
        # 2026-12-05.8 (dono): avisa o admin só ao criar a cópia.
        try:
            N.enviar("⚠️ O registro das contas do Claude (contas_claude.json) não pôde ser lido. "
                     f"Guardei uma cópia ({copia.name}) e não vou gravar por cima até ele ser corrigido.",
                     chat=N.CHAT_ID)
        except Exception:
            pass


def ler(criar=False):
    """Sem registro, devolve o padrão em memória e só cria o arquivo com criar=True."""
    with TRAVA:
        caminho = arq()
        try:
            d = _ler_registro(caminho)
            if d is not None:
                return d
        except (OSError, ValueError) as e:
            _registrar_ilegivel(caminho, e)
            criar = False
        perfis = [{"id": i, "dir": p} for i, p in PADRAO if _pasta(p).is_dir()] or [{"id": "conta1", "dir": "~/.claude"}]
        d = {"perfis": perfis, "ativo": perfis[0]["id"], "uso": {}}
        if criar:
            _gravar(d)
        return d


def _gravar(d):
    with TRAVA:
        caminho = arq()
        # 17/12/2026: um teste gravou este arquivo em 10/12 e perfis sem "dir" quebraram 6 testes; nos testes nada grava.
        if caminho.name == "contas_claude.teste-nao-existe.json":
            return
        # 2026-12-05.7 (dono): o padrão em memória não pode sobrescrever um registro ilegível.
        try:
            _ler_registro(caminho)
        except (OSError, ValueError) as e:
            _registrar_ilegivel(caminho, e)
            return
        N._gravar_json_atomico(caminho, d)


def _perfil(pid, d=None):
    return next((p for p in (d or ler())["perfis"] if p["id"] == pid), None)


def pasta(pid):
    p = _perfil(pid)
    return _pasta(p["dir"]) if p else None


def ativo():
    """Perfil associado ao saldo anterior quando o arquivo não registra a identidade."""
    d = ler()
    pid = d.get("ativo")
    return pid if _perfil(pid, d) else d["perfis"][0]["id"]


def nome(pid):
    """Nome exibido em todas as telas: Claude 1, Codex 1, Gemini 1 (24/12/2026, dono). O id interno não muda."""
    pid = pid or ""
    familia = sei_tokens.nome_conta(pid)
    return familia if familia != pid else AG.CONTAS.get(pid, {}).get("nome", pid)


def nome_conta_ia(pid):
    return nome(pid) if pid in AG.CONTAS or (pid or "").startswith("conta") else "Claude"


def rotulo_ia(pid, modelo, *, exibicao=None):
    """Identifica a conta e o modelo da chamada, inclusive nos registros sem slot."""
    if pid in AG.CONTAS:
        if not modelo:
            modelo = {"agy": "Hydrogen", "agy2": "Orchestrator"}.get(pid) or AG.CONTAS[pid]["modelo"]
        modelo = exibicao or AG.nome_modelo(pid, modelo)
        if AG.CONTAS[pid]["tipo"] == "agy":
            modelo = re.sub(r"^Gemini (?:\d+ )?| \(.*\)$", "", modelo) if modelo.startswith("Gemini ") else modelo
    else:
        familia = re.search(r"opus|sonnet|haiku|fable", (modelo or "").lower())
        modelo = familia[0].capitalize() if familia else modelo
    ia = nome_conta_ia(pid)
    return f"{ia} · {modelo}" if modelo else ia


def _padrao(pid):
    p = _perfil(pid)
    return bool(p) and _pasta(p["dir"]) == Path.home() / ".claude"


def env_do_perfil(pid, base_env, *, exigir_perfil=False):
    """Conta 1 usa a pasta padrão do Claude Code: sem CLAUDE_CONFIG_DIR. As outras apontam para a própria pasta."""
    pasta_perfil = pasta(pid)
    # 2026-12-08 (dono): um perfil removido durante a espera não cai no diretório padrão.
    if exigir_perfil and (pasta_perfil is None or not pasta_perfil.is_dir()):
        raise ValueError("Perfil do Claude indisponível.")
    env = dict(base_env)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if pasta_perfil and pasta_perfil != Path.home() / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(pasta_perfil)
    return env


def arquivos_login(pid):
    """(.claude.json, .credentials.json) do perfil; o da pasta padrão fica em ~/.claude.json."""
    p = pasta(pid) or Path.home() / ".claude"
    return (Path.home() / ".claude.json" if _padrao(pid) else p / ".claude.json"), p / ".credentials.json"


def tem_credencial(pid):
    """Confere a credencial do perfil antes de usar a identidade para admissão."""
    return pasta(pid) is not None and arquivos_login(pid)[1].is_file()


def identidade(pid):
    try:
        if pasta(pid) is None:
            return {}
        c = json.loads(arquivos_login(pid)[0].read_text(encoding="utf-8")).get("oauthAccount") or {}
    except Exception:
        return {}
    return {"email": (c.get("emailAddress") or "").strip().lower(), "org": c.get("organizationName") or ""}


def _identidade_slot(pid, registro):
    # 2026-12-04.5 (dono): preserva a identificação do Google após a rotação dos logs.
    atual = AG.identidade(pid)
    if AG.CONTAS[pid]["tipo"] == "codex":
        return atual
    anterior = (registro.get("identidades") or {}).get(pid, {})
    if atual and atual != anterior:
        with TRAVA:
            d = ler()
            d.setdefault("identidades", {})[pid] = atual
            _gravar(d)
    return atual or anterior


def guardar_uso(pid, leitura, *, apenas_grupo=False):
    if pid not in AG.CONTAS and not arq().exists():
        return
    try:                                         # só informativo: não pode derrubar a leitura do plano
        with TRAVA:
            d = ler()
            i = _identidade_slot(pid, d) if pid in AG.CONTAS else identidade(pid)
            entrada = {**{k: v for k, v in leitura.items() if k in
                          ("sessao_pct", "sessao_reinicia", "semana_pct", "semana_reinicia", "lido_em")},
                       "email": i.get("email", ""), "org": i.get("org", "")}
            usos = d.setdefault("uso", {})
            from jasei.ia import cotas

            def atualizar(anterior):
                antes = cotas._hora_local(anterior.get("lido_em"))
                agora = cotas._hora_local(entrada.get("lido_em"))
                if antes is None:
                    return True
                if agora is None:
                    return False
                return agora >= antes or any(anterior.get(k, "") != entrada.get(k, "") for k in ("email", "org", "grupo"))

            atualizar_principal = not apenas_grupo or pid not in usos
            if pid in AG.CONTAS and AG.CONTAS[pid]["tipo"] == "agy":
                # 2026-12-09 (dono): guarda leitura por grupo de uso sem sobrescrever o grupo principal.
                grupo = leitura.get("grupo", AG.grupo_uso(pid, d))
                entrada["grupo"] = grupo
                grupos = d.setdefault("uso_grupos", {}).setdefault(pid, {})
                if atualizar(grupos.get(grupo, {})):
                    grupos[grupo] = dict(entrada)
                else:
                    return
            else:
                atualizar_principal = True
            if atualizar_principal:
                if not atualizar(usos.get(pid, {})):
                    return
                usos[pid] = entrada
            _gravar(d)
        if i.get("email"):
            from jasei.ia import saude

            agora = datetime.now()
            normalizada = cotas._normalizar_uso(entrada, agora)
            if normalizada["valida"]:
                saude.registrar_leitura_valida(pid, normalizada["lido_em"], agora)
        # 2026-12-06.7 (dono): mantém o histórico de uso do Gemini e do Codex, sem dados de login.
        if pid in AG.CONTAS:
            N.evento("cota", etapa="leitura_auto", conta=pid, ok=True, sessao=leitura.get("sessao_pct"),
                     semana=leitura.get("semana_pct"), sessao_reinicia=leitura.get("sessao_reinicia"),
                     semana_reinicia=leitura.get("semana_reinicia"))
    except Exception as e:
        N.evento("erro", onde="contas_claude.guardar_uso", erro=repr(e)[:200])


def restricao(pid, agora=None):
    """2026-11-27.12 (dono): regra temporária por conta em contas_claude.json["restricoes"][pid] =
    {"ate": ISO, "so_noite": bool, "semana_max": fração, "sessao_max": fração}. Devolve o motivo do bloqueio ou "" (vencida = sem efeito)."""
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    d = ler()
    r = (d.get("restricoes") or {}).get(pid)
    fim = _hora((r or {}).get("ate"))
    if not r or not fim or agora >= fim:
        return ""
    if r.get("so_noite") and Q.periodo_atual(agora) != "noturna":
        return f"regra temporária do dono: de dia a {nome(pid).lower()} não é usada (até {fim:%d/%m %H:%M})"
    u = (d.get("uso") or {}).get(pid) or {}
    if pid not in AG.CONTAS and u:
        ident = identidade(pid) or {}
        if ((ident.get("email") and u.get("email") and ident["email"].strip().lower() != u["email"].strip().lower())
                or (ident.get("org") and u.get("org") and ident["org"].strip().lower() != u["org"].strip().lower())):
            u = {}
    teto = r.get("semana_max")
    w = u.get("semana_pct")
    if teto is not None and w is not None and w >= teto:
        return f"regra temporária do dono: a {nome(pid).lower()} vai até {teto * 100:.0f} % da semana (está em {w * 100:.0f} %)"
    teto_s, s = r.get("sessao_max"), u.get("sessao_pct")   # 2026-11-28.5: teto da janela de 5 h por conta
    vira = _hora(u.get("sessao_reinicia"))
    if teto_s is not None and s is not None and s >= teto_s and not (vira and agora >= vira):
        return (f"regra temporária do dono: a {nome(pid).lower()} vai até {teto_s * 100:.0f} % do limite de 5 h "
                f"(está em {s * 100:.0f} %)")
    return ""


def ler_uso(pid):
    """Uso da conta pedida sem trocar (chamada mínima com o ambiente dela); None se não leu."""
    import jasei.analise as AN
    import jasei.cota_claude as Q
    conta_anterior = getattr(AN.USO_MODELO, "conta", "")
    try:
        leitura = Q.ler_uso_pelo_claude_code(env=AN.ambiente_claude(pid), conta=pid)  # 2026-12-06.8 (dono)
    except AG.AcessoRevogado:
        raise
    except Exception as e:
        leitura = {"ok": False, "motivo": repr(e)[:120]}
    finally:
        AN.USO_MODELO.conta = conta_anterior
    if not leitura.get("ok"):
        return None
    guardar_uso(pid, leitura)
    if arq().exists():                           # 2026-11-27.6: alimenta _cotas/ da conta para calibração por conta
        Q.registrar_leitura_da_conta(pid, leitura, fonte="lida no Claude Code")
        N.evento("cota", etapa="leitura_auto", conta=pid, ok=True, depois="ler_uso", detalhado=True,
                 sessao=leitura.get("sessao_pct"), semana=leitura.get("semana_pct"),
                 sessao_reinicia=leitura.get("sessao_reinicia"), semana_reinicia=leitura.get("semana_reinicia"))
    return leitura


def arq_aviso_ia():
    if "unittest" in sys.argv[0]:      # 2026-12-06.5: teste sem arquivo próprio não mexe no aviso real do robô
        return None
    return N.BASE / "estado" / "_aviso_ia.json"


def _ler_aviso_ia():
    if arq_aviso_ia() is None:
        return {}
    try:
        dados = json.loads(arq_aviso_ia().read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        N.evento("erro", onde="ler_aviso_ia", erro=repr(e)[:300])
        return {}


def _gravar_aviso_ia(dados):
    if arq_aviso_ia() is None:
        return
    try:
        N._gravar_json_atomico(arq_aviso_ia(), dados)
    except OSError as e:
        N.evento("erro", onde="gravar_aviso_ia", erro=repr(e)[:300])


# Limita o aviso de executável ausente a uma mensagem por dia.
def avisar_programa_claude_ausente(texto):
    with TRAVA_AVISO_IA:
        dados = _ler_aviso_ia()
        dia = datetime.now().date().isoformat()
        if dados.get("dia_programa_ausente") != dia:
            if N.enviar(texto, html=True, chat=N.CHAT_ID, enriquecer=False):
                dados["dia_programa_ausente"] = dia
                _gravar_aviso_ia(dados)


MARGEM_FOLGA = 0.02
LEITURA_VELHA_H = 6


def _hora(txt):
    try:
        return datetime.fromisoformat(txt) if txt else None
    except (TypeError, ValueError):
        return None


def leitura_vale(pid, agora=None):
    """A leitura guardada ainda descreve esta conta? Não vale se o perfil passou a ter outro login, se a virada da
    semana lida já passou (a nova data só a conta diz) ou se a leitura tem mais de LEITURA_VELHA_H horas."""
    agora = agora or datetime.now()
    d = ler()
    u = (d.get("uso") or {}).get(pid) or {}
    gemini = pid in AG.CONTAS
    codex = gemini and AG.CONTAS[pid]["tipo"] == "codex"
    if gemini:
        if codex:
            email = AG.identidade(pid).get("email", "")
            if (u.get("email") or "") != email:
                return False
        else:
            # 2026-12-09 (dono): troca de identidade invalida a leitura salva também no Gemini.
            email = _identidade_slot(pid, d).get("email", "")
            if email and (u.get("email") or "") != email:
                return False
            if (u.get("grupo") or "Gemini Models") != AG.grupo_uso(pid, d):
                return False
        for campo in ("sessao", "semana"):
            pct = u.get(f"{campo}_pct")
            fim = _hora(u.get(f"{campo}_reinicia"))
            if not isinstance(pct, (int, float)) or not 0 <= pct <= 1 or not fim or fim.tzinfo:
                return False
    else:
        i = identidade(pid)
        if (u.get("email") or "") != i.get("email", "") or (u.get("org") or "") != i.get("org", ""):
            return False
    virada, lido = _hora(u.get("semana_reinicia")), _hora(u.get("lido_em"))
    if virada and virada <= agora and not codex:
        return False
    if codex and (u.get("semana_pct") or 0) >= 1 and virada and virada > agora:
        return True                              # esgotada até a virada: reler só gastaria chamadas que falham
    validade = timedelta(minutes=15) if gemini and not codex else timedelta(hours=LEITURA_VELHA_H)
    return bool(lido) and not lido.tzinfo and agora - lido <= validade


def _observar_saude(pid, registro, agora, login):
    from jasei.ia import cotas, saude

    if pid in saude.problemas():
        return
    uso = (registro.get("uso") or {}).get(pid) or {}
    leitura = cotas._normalizar_uso(uso, agora, ident=login)
    motivo = "sem login" if not login.get("email") else leitura["motivo"]
    if motivo in ("sem login", "identidade da conta mudou"):
        saude.registrar_leitura_invalida(pid, motivo, agora)
    elif leitura["valida"]:
        saude.registrar_leitura_valida(pid, leitura["lido_em"], agora)


def _atualizar_conta(pid, agora, *, manual=False, sem_login=False):
    from jasei.ia import saude

    if sem_login:
        return
    problema = pid in saude.problemas()
    try:
        with saude.sondagem(pid, agora, manual=manual) as permitida:
            if permitida:
                if AG.eh_codex(pid) and problema:
                    return AG.ler_uso(pid, forcar=True)
                return (AG.ler_uso if pid in AG.CONTAS else ler_uso)(pid)
    except AG.AcessoRevogado:
        N.evento("leitura_uso", conta=pid, erro="acesso revogado")


def atualizar_leituras(agora=None, todas=False):
    """Lê de novo as contas cuja leitura não vale mais (ou todas): cada uma com o próprio login, sem trocar."""
    from jasei.ia import catalogo, saude

    cfg = catalogo.ler_piloto()
    agora = agora or datetime.now()
    for p in ler()["perfis"]:
        pid = p["id"]
        if catalogo.conta_ligada(cfg, pid):
            if todas or pid in saude.problemas() or not leitura_vale(pid, agora):
                _atualizar_conta(pid, agora)


def atualizar_gemini(agora=None, *, todas=False, so_ligadas=False, manual=False):
    from jasei.ia import catalogo, saude

    cfg = catalogo.ler_piloto() if so_ligadas else None
    agora = agora or datetime.now()
    for pid in AG.CONTAS:
        if cfg is not None and not catalogo.conta_ligada(cfg, pid):
            continue
        if todas or pid in saude.problemas() or (AG.disponivel(pid) and not leitura_vale(pid, agora)):
            _atualizar_conta(pid, agora, manual=manual, sem_login=AG.eh_codex(pid) and not AG.identidade(pid))


def atualizar_uso_periodico(agora=None, intervalo_min=None, forcar=False):
    """2026-12-08 (dono): lê o uso das contas ligadas sem trocar o login ativo.
    forcar (09/12, dono): pedido do admin lê todas, até a recente e o Codex esgotado."""
    intervalo_min = N.LEITURA_USO_MIN if intervalo_min is None else intervalo_min
    if intervalo_min <= 0 or N.KILL["ativo"]:
        return []
    agora = agora or datetime.now()
    intervalo = timedelta(minutes=intervalo_min)
    from jasei.ia import catalogo, saude
    saude.reenviar_avisos()
    cfg_ia = catalogo.ler_piloto()
    d = ler()
    lidas = []
    for pid in _slots(d):
        if N.KILL["ativo"]:
            break
        try:
            externa = pid in AG.CONTAS
            if not catalogo.conta_ligada(cfg_ia, pid):
                continue
            uso = (d.get("uso") or {}).get(pid) or {}
            codex = AG.eh_codex(pid)
            if externa:
                login = AG.identidade(pid)
                if not codex:
                    login = login or (d.get("identidades") or {}).get(pid, {})
            else:
                login = identidade(pid)
            login_saude = login
            if login.get("email") and (externa and not codex and not AG.tem_credencial_agy(pid)
                                       or not externa and not tem_credencial(pid)):
                login_saude = {}
            if pid in cfg_ia["contas"]:
                _observar_saude(pid, d, agora, login_saude)
            mesmo_login = (uso.get("email") or "") == login.get("email", "")
            if not codex:
                mesmo_login = mesmo_login and (uso.get("org") or "") == login.get("org", "")
            if externa and not codex:
                mesmo_login = mesmo_login and (uso.get("grupo") or "Gemini Models") == AG.grupo_uso(pid, d)
            if mesmo_login and not forcar and pid not in saude.problemas():
                virada = _hora(uso.get("semana_reinicia"))
                if codex and (uso.get("semana_pct") or 0) >= 1 and virada and not virada.tzinfo and virada > agora:
                    continue
                lido = _hora(uso.get("lido_em"))
                if lido and not lido.tzinfo and agora - lido < intervalo:
                    continue
            if _atualizar_conta(pid, agora, manual=forcar, sem_login=codex and not login):
                lidas.append(pid)
        except Exception as e:
            print(f"(leitura de uso {pid}: {e})", flush=True)
            N.evento("leitura_uso", conta=pid, erro=repr(e)[:300])
    return lidas


def prazo_de_perda(a, agora=None):
    """2026-12-08.12 (dono): a escolha olha os 4 dados de cada conta (uso e virada da janela de 5 h e da semana).
    Devolve quando a conta começa a perder cota se ficar parada: a virada da janela de 5 h já aberta e com sobra
    até o teto, senão a virada da semana (se ainda sobra semana). Sem nada a perder: datetime.max."""
    agora = agora or a.get("agora") or datetime.now()
    prazos = []
    s, fim = a.get("janela"), a.get("janela_fim")
    if s and fim and fim > agora and s < (a.get("teto_janela") or 1.0) - MARGEM_FOLGA:
        prazos.append(fim)                       # janela aberta com sobra: o que sobra nela some ao virar
    w, virada = a.get("usado"), a.get("virada")
    if virada and virada > agora and (w is None or w < 0.99):
        prazos.append(virada)
    return min(prazos, default=datetime.max)


def ligado(pid, d=None):
    """Slot ligado? A chave histórica "gemini_desligadas" vale para todos os slots."""
    d = ler() if d is None else d
    if pid in AG.CONTAS:
        return AG.ligada(pid, d)
    return pid not in (d.get("gemini_desligadas") or [])


def _slots(d):
    """2026-12-04.3 (dono): todas as contas de IA em slots iguais, na ordem: as do Claude e depois as do agy."""
    return [p["id"] for p in d["perfis"]] + list(AG.CONTAS)


def tela(msg_id=None):
    from jasei import usuarios as US
    from jasei.ia import admin, catalogo, cotas

    if US.nivel_de(N.chat_atual()) != "admin":
        US.avisar_bloqueio()
        return
    agora = datetime.now()
    cfg = catalogo.ler_piloto()
    leituras = cotas.leituras(agora)
    linhas = ["📊 <b>Contas de IA</b>", ""]
    registro = ler()
    for pid, dados in cfg["contas"].items():
        linhas.extend(admin._linha_conta(pid, dados, leituras.get(pid), agora))
        identidade_atual = (_identidade_slot(pid, registro) if pid in AG.CONTAS else identidade(pid)) or {}
        if identidade_atual.get("email"):
            linhas.append("   Login " + N.esc(identidade_atual["email"]))
    botoes = [
        [N.b("🔄 Ler uso", "ccl:ler"), N.b("🎠 Gerir ofertas", "gia:ver")],
        [N.b("➕ Cadastrar conta", "gia:nc:ini"), N.b("🔑 Login no claude.ai", "go:claude_login")],
        [N.b("🔑 Entrar pela tela", "go:claude_deck"), N.b("🏠 Início", "aj:inicio")],
    ]
    teclado = {"inline_keyboard": botoes}
    if msg_id:
        N.editar(msg_id, "\n".join(linhas), html=True, botoes=teclado)
    else:
        N.enviar("\n".join(linhas), html=True, botoes=teclado)


def ler_todas(msg_id=None, notificar=True):
    """Lê o uso de todas as contas numa thread (uma chamada mínima por conta). Com notificar=True, avisa e mostra o
    quadro ao administrador; False roda em silêncio. False se já há uma leitura em curso."""
    if not LENDO.acquire(blocking=False):        # dois pedidos seguidos: uma leitura só
        return False

    def _todas():
        try:
            for p in ler()["perfis"]:
                _atualizar_conta(p["id"], datetime.now(), manual=notificar)
            atualizar_gemini(todas=notificar, manual=notificar)
            if notificar:
                N.ATUAL.chat = N.CHAT_ID
                tela(msg_id)
        except Exception as e:
            N.evento("erro", onde="contas_claude.ler_todas", erro=repr(e)[:200])
        finally:
            LENDO.release()
    if notificar:
        N.enviar("⏳ Lendo o uso das contas. Leva alguns minutos.", chat=N.CHAT_ID)
    threading.Thread(target=_todas, daemon=True).start()
    return True


def tratar_botao(resto, msg_id):
    acao = resto.partition(":")[0]
    if acao == "ler":
        if not ler_todas(msg_id):
            N.enviar("⏳ Já estou lendo o uso das contas.")
        return
    tela(msg_id)
