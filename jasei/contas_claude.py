"""jasei/contas_claude.py - qual conta (perfil) do Claude Code o Já SEI! usa nas análises, no Pergunte e no Diário.
Cada perfil é uma pasta de configuração do Claude Code; a conta 1 é a padrão (~/.claude, sem CLAUDE_CONFIG_DIR)."""
import json
import os
import re
import threading
import sys
import time
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path

import jasei.admissao as ADM
import jasei.antigravity as AG
import jasei.nucleo as N  # noqa: E402,F401

TRAVA = threading.RLock()          # ler-alterar-gravar do registro inteiro sob ela (guardar_uso × usar)
TROCA = threading.RLock()         # uma troca por vez (automática ou do administrador); quem chega depois espera
PADRAO = [("conta1", "~/.claude"), ("conta2", "~/.claude-conta2"), ("conta3", "~/.claude-conta3")]
LENDO = threading.Lock()
ESPERA_TROCA_S = 20 * 60          # só depois de uma tentativa sem sucesso
COOLDOWN_VIRADA_S = 10 * 60       # 2026-11-27.6: evita repetir leitura de virada de 5 h em sequência
_ultima_tentativa = 0.0
_ultima_virada_lida = 0.0
TRAVA_AVISO_IA = threading.Lock()
trocou_em = 0.0                   # time.time() da última troca efetiva; chamada que começou antes não grava na cota nova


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
        d = {"perfis": perfis, "ativo": perfis[0]["id"], "auto": True, "uso": {}}
        if criar:
            _gravar(d)
        return d


def _gravar(d):
    with TRAVA:
        caminho = arq()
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
    d = ler()
    return d["ativo"] if _perfil(d["ativo"], d) else d["perfis"][0]["id"]


def ultima_troca():
    """2026-12-08.10: hora da última troca, também a feita por outro processo (gravada no arquivo das contas)."""
    try:
        return max(trocou_em, float(ler().get("trocou_em") or 0))
    except (TypeError, ValueError):
        return trocou_em


def nome(pid):
    if pid in AG.CONTAS:
        return AG.CONTAS[pid]["nome"]
    return "Conta " + pid.removeprefix("conta")


def nome_conta_ia(pid):
    if pid in AG.CONTAS:
        return "Codex 1" if pid == "codex" else nome(pid)
    return f"Claude {nome(pid).removeprefix('Conta ')}" if pid and pid.startswith("conta") else "Claude"


def rotulo_ia(pid, modelo, *, exibicao=None):
    """Identifica a conta e o modelo da chamada, inclusive nos registros sem slot."""
    if pid in AG.CONTAS:
        if not modelo:
            modelo = {"agy": "Hydrogen", "agy2": "Orchestrator"}.get(pid) or AG.CONTAS[pid]["modelo"]
        modelo = exibicao or AG.nome_modelo(pid, modelo)
        if AG.CONTAS[pid]["tipo"] == "agy":
            modelo = re.sub(r"^Gemini \d+ | \(.*\)$", "", modelo) if modelo.startswith("Gemini ") else modelo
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
        i = _identidade_slot(pid, ler()) if pid in AG.CONTAS else identidade(pid)
        with TRAVA:
            d = ler()
            entrada = {**{k: v for k, v in leitura.items() if k in
                          ("sessao_pct", "sessao_reinicia", "semana_pct", "semana_reinicia", "lido_em")},
                       "email": i.get("email", ""), "org": i.get("org", "")}
            if pid in AG.CONTAS and AG.CONTAS[pid]["tipo"] == "agy":
                # 2026-12-09 (dono): guarda leitura por grupo de uso sem sobrescrever o grupo principal.
                grupo = leitura.get("grupo", AG.grupo_uso(pid, d))
                entrada["grupo"] = grupo
                d.setdefault("uso_grupos", {}).setdefault(pid, {})[grupo] = dict(entrada)
                if not apenas_grupo or pid not in (d.get("uso") or {}):
                    d.setdefault("uso", {})[pid] = dict(entrada)
            else:
                d.setdefault("uso", {})[pid] = entrada
            _gravar(d)
        # 2026-12-06.7 (dono): mantém o histórico de uso do Gemini e do Codex, sem dados de login.
        if pid in AG.CONTAS:
            N.evento("cota", etapa="leitura_auto", conta=pid, sessao=leitura.get("sessao_pct"),
                     semana=leitura.get("semana_pct"), sessao_reinicia=leitura.get("sessao_reinicia"),
                     semana_reinicia=leitura.get("semana_reinicia"))
        from jasei.ia import piloto
        if not piloto.ligado():
            if leitura.get("lido_em"):
                ADM.marcar_leitura(pid, falhou=False)
    except Exception as e:
        from jasei.ia import piloto
        if not piloto.ligado():
            ADM.marcar_leitura(pid, falhou=True)
        N.evento("erro", onde="contas_claude.guardar_uso", erro=repr(e)[:200])


def _resumo_uso_troca(u):
    if not isinstance(u, dict):
        return {}
    return {k: u.get(k) for k in ("sessao_pct", "sessao_reinicia", "semana_pct", "semana_reinicia", "lido_em")
            if u.get(k) is not None}


def _registrar_troca(de, para, motivo="", por="troca automática", agora=None):
    """2026-11-27.6: guarda as últimas 30 trocas em contas_claude.json['trocas'] para os relatórios."""
    if not arq().exists():
        return
    try:
        with TRAVA:
            d = ler()
            uso = d.get("uso") or {}
            reg = {
                "em": (agora or datetime.now()).isoformat(timespec="seconds"),
                "de": de,
                "para": para,
                "motivo": str(motivo or "")[:200],
                "por": str(por or ""),
                "uso_de": _resumo_uso_troca(uso.get(de)),
                "uso_para": _resumo_uso_troca(uso.get(para)),
            }
            d["trocas"] = (d.get("trocas") or [])[-29:] + [reg]
            _gravar(d)
        n, minutos = N.TROCAS_ALERTA
        limite = ((agora or datetime.now()) - timedelta(minutes=minutos)).isoformat(timespec="seconds")
        recentes = [t for t in d["trocas"] if t.get("em", "") >= limite and t.get("por") != "administrador"]
        if len(recentes) >= n and d.get("alerta_trocas", "") < limite:
            with TRAVA:
                d2 = ler()
                d2["alerta_trocas"] = reg["em"]
                _gravar(d2)
            N.enviar(f"⚠️ <b>Modo anterior do Claude</b>\n🔄 {len(recentes)} trocas automáticas em {minutos} min\n"
                     + "\n".join(f"• {t['em'][11:16]} {nome(t['de'])} → {nome(t['para'])}" for t in recentes[-6:])
                     + "\n\nPode ser leitura de uso errada. Confira em /contas.", html=True, chat=N.CHAT_ID)
    except Exception as e:
        N.evento("erro", onde="contas_claude.registrar_troca", erro=repr(e)[:200])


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
    from jasei.ia import piloto

    # 2026-12-09 (dono): só o piloto descarta uso de outra identidade na regra do dono.
    if piloto.ligado() and pid not in AG.CONTAS and u:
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


def em_rodizio():
    """Troca automática ligada com 2 ou mais contas conectadas: o teto da semana é só a tabela (sem o piso)."""
    if not arq().exists():
        return False
    d = ler()
    return bool(d.get("auto")) and sum(1 for p in d["perfis"] if identidade(p["id"]).get("email")) >= 2


def livre(pid, agora=None):
    """2026-11-28.6 (dono): restricoes[pid]["livre"] = conta usada inteira até "ate": sem os tetos do robô
    (janela de 5 h, teto do dia); só o limite real do Claude para."""
    r = (ler().get("restricoes") or {}).get(pid) or {}
    fim = _hora(r.get("ate"))
    return bool(r.get("livre") and fim and (agora or datetime.now()) < fim)


def usar(pid, por="administrador"):
    """Passa a usar o perfil. Devolve (True, "") ou (False, motivo); sem login volta ao perfil anterior."""
    global trocou_em
    import jasei.cota_claude as Q
    from jasei.ia import piloto
    silencioso = por != "administrador"          # 2026-11-27.6: só troca manual do administrador manda aviso em tempo real
    with TROCA:                                  # o botão do administrador espera a troca automática em curso
        por_identidade = piloto.ligado()
        with (Q.COTA_TRAVA if por_identidade else nullcontext()), TRAVA:
            d = ler(criar=True)
            if not _perfil(pid, d):
                return False, "conta desconhecida"
            antes = d["ativo"]
            if pid == antes:
                return True, ""
            if por_identidade:
                Q.reconciliar_cota_ativa(para_piloto=True)
            trocou_em = time.time()              # antes de gravar: chamada que pegar a conta nova não grava na antiga
            d["ativo"], d["trocou_em"] = pid, trocou_em
            _gravar(d)
        Q.conferir_conta(silencioso=silencioso)  # passa a cota guardada para a conta nova (e lê o uso dela)
        i, lc = identidade(pid), Q.ler_conta()
        if Q.conta_logada() is None or not i.get("email") or lc.get("email") != i["email"] \
                or (lc.get("org") and i.get("org") and lc["org"] != i["org"]):
            with TRAVA:                          # sem login, ou a cota não acompanhou a conta: volta à anterior
                d = ler()
                trocou_em = time.time()
                d["ativo"], d["trocou_em"] = antes, trocou_em
                _gravar(d)
            Q.conferir_conta(silencioso=True)
            N.evento("conta_claude", etapa="usar_falhou", de=antes, para=pid, por=por)
            return False, (f"Não consegui passar para a {nome(pid).lower()}: ela não está conectada. Entre nela no "
                           f"terminal com <code>claude{pid.removeprefix('conta')}</code> e use /login.")
        N.evento("conta_claude", etapa="usar", de=antes, para=pid, por=por)
        return True, ""


def ler_uso(pid):
    """Uso da conta pedida sem trocar (chamada mínima com o ambiente dela); None se não leu."""
    import jasei.analise as AN
    import jasei.cota_claude as Q
    try:
        leitura = Q.ler_uso_pelo_claude_code(env=env_do_perfil(pid, AN.ambiente_claude()), conta=pid)  # 2026-12-06.8 (dono)
    except Exception as e:
        leitura = {"ok": False, "motivo": repr(e)[:120]}
    if not leitura.get("ok"):
        from jasei.ia import piloto
        if not piloto.ligado():
            ADM.marcar_leitura(pid, falhou=True)
        return None
    guardar_uso(pid, leitura)
    if arq().exists():                           # 2026-11-27.6: alimenta _cotas/ da conta para calibração por conta
        Q.registrar_leitura_da_conta(pid, leitura, fonte="lida no Claude Code")
        N.evento("cota", etapa="leitura_auto", conta=pid, ok=True, depois="ler_uso", detalhado=True,
                 sessao=leitura.get("sessao_pct"), semana=leitura.get("semana_pct"),
                 sessao_reinicia=leitura.get("sessao_reinicia"), semana_reinicia=leitura.get("semana_reinicia"))
    return leitura


# 2026-12-06.4 (dono): o aviso de pausa tem uma mensagem por dia e sobrevive ao reinício.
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


def _aviso_e_o_ultimo(msg_id):
    """2026-12-06.4 (dono): editar só se nada veio depois do aviso; senão a edição some no meio da conversa.
    Sem registro (robô reiniciado), não dá para saber: manda de novo, embaixo."""
    return N.ultima_msg(N.CHAT_ID) == msg_id


def avisar_pausa_ia(agora, cedo, gemini):
    estado = "claude" if gemini else "todas"
    dia = agora.date().isoformat()
    volta = ""
    if cedo:
        if cedo.date() == agora.date():
            volta = f"{cedo:%H:%M}"
        elif cedo.date() == agora.date() + timedelta(days=1):
            volta = f"amanhã às {cedo:%H:%M}"
        else:
            volta = f"{cedo:%d/%m} às {cedo:%H:%M}"
    ate = f" até {volta}" if volta else ""
    texto = (f"⏳ <b>Claude em pausa{ate}</b> (limite do plano)\n"
             "🧠 Análises seguem com outra IA\n"
             "💬 Pergunte e Diário esperam a volta" if gemini else
             f"⏳ <b>IAs em pausa{ate}</b> · a fila retoma sozinha")
    from jasei.ia import piloto

    if piloto.ligado():
        # 2026-12-09 (dono): com o carrossel, a pausa da contagem antiga do Claude não vale nada (quem decide é o
        # carrossel; conta que passa do teto + 10 tem aviso próprio em jasei/ia/pausas.py): não avisa.
        return
    with TRAVA_AVISO_IA:
        dados = _ler_aviso_ia()
        anterior = dados.get("msg_id") if dados.get("dia") == dia else None
        if anterior and dados.get("estado") == estado and dados.get("volta") == volta:
            return
        msg_id = None
        if anterior and _aviso_e_o_ultimo(anterior):
            N.EDICAO.ok = False
            msg_id = N.editar(anterior, texto, chat=N.CHAT_ID, so_editar=True, enriquecer=False,
                              reenviar_se_apagada=False)
            if not N.EDICAO.ok:
                msg_id = None
        if not msg_id:                       # sem aviso hoje, ou já há mensagens depois dele: manda embaixo
            msg_id = N.enviar(texto, html=True, chat=N.CHAT_ID, enriquecer=False)
        if msg_id:
            dados.update(msg_id=msg_id, estado=estado, volta=volta, dia=dia)
            _gravar_aviso_ia(dados)


def avisar_volta_claude(agora=None):
    agora = agora or datetime.now()
    with TRAVA_AVISO_IA:
        dados = _ler_aviso_ia()
        msg_id = dados.get("msg_id")
        if not msg_id or dados.get("estado") not in ("claude", "todas"):
            return
        texto = f"✅ Claude de volta ({agora:%H:%M})"
        N.EDICAO.ok = False
        if _aviso_e_o_ultimo(msg_id):
            N.editar(msg_id, texto, chat=N.CHAT_ID, so_editar=True, reenviar_se_apagada=False, enriquecer=False)
        if N.EDICAO.ok or N.enviar(texto, chat=N.CHAT_ID, enriquecer=False):
            dados.update(estado="encerrado", volta="")
            _gravar_aviso_ia(dados)


def avisar_programa_claude_ausente(texto):
    with TRAVA_AVISO_IA:
        dados = _ler_aviso_ia()
        dia = datetime.now().date().isoformat()
        if dados.get("dia_programa_ausente") != dia:
            if N.enviar(texto, html=True, chat=N.CHAT_ID, enriquecer=False):
                dados["dia_programa_ausente"] = dia
                _gravar_aviso_ia(dados)


def limite_real(agora=None):
    """Motivo se o limite do plano acabou de fato (reinício informado pelo Claude ou leitura em 100 %); senão ""."""
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    try:
        ate = datetime.fromisoformat(Q.ler_cota().get("bloqueado_ate") or "")
        if ate > agora:
            return f"o limite do Claude acabou e volta às {ate:%H:%M}"
    except (TypeError, ValueError):
        pass
    d = Q.PLANO.get("dados") or {}
    for chave, nome_ in (("semana", "limite semanal do Claude"), ("sessao", "limite de 5 h do Claude")):
        pct, quando = d.get(f"{chave}_pct"), d.get(f"{chave}_reinicia")
        try:
            if pct is not None and pct >= 0.99 and (not quando or datetime.fromisoformat(quando) > agora):
                return nome_
        except (TypeError, ValueError):
            pass
    return ""


def esgotada(previsto=0.0, regra_manha=True, agora=None, so_limite_real=False, reserva_manha=False):
    """Motivo (texto) se a conta em uso não pode chamar o Claude agora; "" se pode. Critério único da troca.
    so_limite_real: 🔬 Aprofundar todas (dono, 26/11) ignora as travas do plano; só o limite de fato conta.
    reserva_manha: com so_limite_real=True, também respeita COTA_LIVRE_FRACAO entre ROTINA_HORA e COTA_LIVRE_AS."""
    import jasei.cota_claude as Q
    if arq().exists():                           # 2026-11-28.7: regra temporária do dono vale também no Aprofundar todas
        mot_r = restricao(ativo(), agora)
        if mot_r:
            return mot_r
    so_limite_real = so_limite_real or N.pedido_do_admin()   # 2026-12-01.5: troca de conta pelo limite real
    if so_limite_real:
        mot = limite_real(agora)
        if mot or not reserva_manha:
            return mot
        pode, motivo = Q.cota_permite(agora, previsto=previsto, regra_manha=regra_manha, so_limite_real=True)
        return "" if pode else motivo
    pausa = Q.pausa_semanal()
    if pausa:
        return "o limite semanal pausou as análises"
    batida = Q.cota_batida(agora)
    if batida:
        return batida[0]
    pode, motivo = Q.cota_permite(agora, previsto=previsto, regra_manha=regra_manha)
    return "" if pode else motivo


def _bloqueada_salva(pid, agora):
    """A cota guardada da conta já tem bloqueio vigente? Então nem a sondo (não abre janela de 5 h à toa)."""
    import jasei.cota_claude as Q
    i = identidade(pid)
    if not i.get("email"):
        return False
    base = Q.arq_cota_de({"email": i["email"], "org": i.get("org", ""), "plano": ""})
    for f in Q._pasta_cotas().glob(base.stem + "*.json"):
        try:
            ate = json.loads(f.read_text(encoding="utf-8")).get("bloqueado_ate")
            if ate and datetime.fromisoformat(ate) > agora:
                return True
        except Exception:
            pass
    return False


def trocar_se_esgotada(agora=None, previsto=0.0, regra_manha=True, so_limite_real=False, reserva_manha=False):
    """Conta em uso esgotada: passa para a primeira outra que sirva. Devolve o id da nova conta se a conta
    em uso mudou (por mim ou por outra thread) e serve; senão None. Erro aqui nunca derruba quem chamou."""
    from jasei.ia import piloto

    # 2026-12-09 (dono): com carrossel ligado não troca a conta global.
    if piloto.ligado():
        return None
    if not arq().exists():                       # o registro nasce na partida do robô (sei_bot): teste nunca troca de verdade
        return None
    try:
        return _trocar_se_esgotada(agora, previsto, regra_manha, so_limite_real, reserva_manha)
    except Exception as e:
        N.evento("erro", onde="contas_claude.trocar", erro=repr(e)[:300])
        return None


def permite_com_troca(previsto=0.0, regra_manha=True, **kw):
    """Q.cota_permite; se negar, tenta outra conta e confere de novo (laços da rotina e do Diário)."""
    import jasei.cota_claude as Q
    pode, motivo = Q.cota_permite(previsto=previsto, regra_manha=regra_manha, **kw)
    antes = ativo()
    if not pode and (trocar_se_esgotada(previsto=previsto, regra_manha=regra_manha,
                                        so_limite_real=kw.get("so_limite_real", False),
                                        reserva_manha=kw.get("so_limite_real", False) and regra_manha)
                     or ativo() != antes):
        pode, motivo = Q.cota_permite(previsto=previsto, regra_manha=regra_manha, **kw)
    return pode, motivo


def _trocar_se_esgotada(agora=None, previsto=0.0, regra_manha=True, so_limite_real=False, reserva_manha=False):
    global _ultima_tentativa
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    entrada = ativo()
    with TROCA:
        motivo = esgotada(previsto, regra_manha, agora, so_limite_real, reserva_manha)
        if not motivo:
            return ativo() if ativo() != entrada else None   # outra thread trocou enquanto eu esperava
        d = ler(criar=True)
        if not d.get("auto") or time.time() - _ultima_tentativa < ESPERA_TROCA_S:
            return None
        original = ativo()
        ids = [p["id"] for p in d["perfis"]]
        k = ids.index(original)
        candidatas = ids[k + 1:] + ids[:k]
        if Q.periodo_atual(agora) == "noturna":   # noite: a ordem do plano (a que vira primeiro antes), não a dos números
            PULAR[original] = time.time() + PULAR_S
            atualizar_leituras(agora)
            plano = [a["pid"] for a in ordem(agora) if a["pode"] and a["pid"] != original]
            # 2026-12-07 (dono): só as que o plano aprova; antes ativava as reprovadas e voltava (ida e volta a cada 20 min)
            candidatas = plano
        for pid in candidatas:
            # 2026-12-05.7 (dono): a troca automática respeita slots desligados e restrições.
            if not ligado(pid, d) or restricao(pid, agora) or _bloqueada_salva(pid, agora):
                continue
            if not usar(pid, por="troca automática")[0]:
                continue
            if Q.ler_plano_auto(forcar=True) and not esgotada(previsto, regra_manha, agora, so_limite_real, reserva_manha):
                _registrar_troca(original, pid, motivo=motivo, por="troca automática", agora=agora)
                N.evento("conta_claude", etapa="troca_auto", de=original, para=pid, motivo=motivo[:200])
                ler_todas(notificar=False)       # 2026-11-27.6: troca silenciosa; relato vai para o aviso de uso
                # 2026-12-06.4 (dono): a leitura confirmou que a conta da troca serve.
                avisar_volta_claude(agora)
                return pid
        melhor = menos_acima_do_teto(agora, original)
        if melhor != original and usar(melhor, por="equilíbrio (nenhuma abaixo do teto)")[0]:
            _registrar_troca(original, melhor, motivo=f"nenhuma conta abaixo do teto ({motivo}); "
                             "passa para a de menor excesso na semana", por="troca automática", agora=agora)
        elif ativo() != original and not usar(original, por="volta (nenhuma serviu)")[0]:
            N.enviar(f"⚠️ Nenhuma conta do Claude serviu e não consegui voltar para a {nome(original).lower()}. "
                     f"Fiquei na {nome(ativo()).lower()}.", chat=N.CHAT_ID)
        _ultima_tentativa = time.time()
        # 2026-12-06.4 (dono): atualiza o aviso quando muda a previsão ou a disponibilidade do Gemini.
        reinicios = [str(r) for r in [(Q.cota_batida(agora) or (0, None))[1]] +
                     [(u or {}).get("sessao_reinicia") for pid, u in (ler().get("uso") or {}).items() if pid in ids] if r]
        reinicios = [r for r in reinicios if r.replace(" ", "T")[:16] > agora.isoformat()[:16]]
        cedo = min((volta for r in reinicios if (volta := _hora(r[:16]))), default=None)
        if cedo and cedo > agora:   # 2026-12-07 (dono): a janela vira antes dos 20 min: tenta de novo logo depois
            _ultima_tentativa = min(_ultima_tentativa, cedo.timestamp() + 60 - ESPERA_TROCA_S)
        from jasei import analise as AN
        avisar_pausa_ia(agora, cedo, AN.gemini_no_rodizio(so_gemini=True))
        return None


# ---------------------------------------------------------------- plano da noite (2026-11-26.11)
# Pedido do dono: antes das profundas da madrugada, olhar as 3 contas e usar primeiro a que vira a semana mais cedo
# (o que sobra nela se perde na virada), cada uma até o próprio teto: o degrau da semana pelas horas até a virada
# DELA (Q.teto_ate_virada: degraus por noite, reta final 90 % → 100 %) e TETO_JANELA_NOITE na janela de 5 h. Acabou a folga de uma, passa
# para a próxima da ordem; se uma conta da frente volta a ter folga (a janela de 5 h dela virou), volta para ela.
PULAR = {}                        # pid → time.time() até quando a noite não volta a ela (a troca a achou esgotada)
PULAR_S = 30 * 60
REVER_S = 10 * 60                 # durante a noite, reavalia a ordem no máximo a cada 10 min (entre uma análise e outra)
MARGEM_FOLGA = 0.02               # menos que isso de folga na semana não compensa começar uma profunda
LEITURA_VELHA_H = 6               # leitura mais antiga que isso é refeita antes de decidir (a conta pode ter sido usada à mão)
_revisto = 0.0


def _hora(txt):
    try:
        return datetime.fromisoformat(txt) if txt else None
    except (TypeError, ValueError):
        return None


def _cota_salva(pid):
    """Cota guardada da conta (a da conta em uso é a ativa): dá a virada e as medidas dela."""
    import jasei.cota_claude as Q
    from jasei.ia import piloto

    if piloto.ligado():
        return Q.cota_por_identidade(pid)
    if pid == ativo():
        return Q.ler_cota()
    i = identidade(pid)
    if not i.get("email"):
        return {}
    base = Q.arq_cota_de({"email": i["email"], "org": i.get("org", ""), "plano": ""})
    arqs = sorted(Q._pasta_cotas().glob(base.stem + "*.json"), key=lambda f: f.stat().st_mtime)
    try:
        return json.loads(arqs[-1].read_text(encoding="utf-8")) if arqs else {}
    except Exception:
        return {}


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


def atualizar_leituras(agora=None, todas=False):
    """Lê de novo as contas cuja leitura não vale mais (ou todas): cada uma com o próprio login, sem trocar."""
    for p in ler()["perfis"]:
        if todas or not leitura_vale(p["id"], agora):
            ler_uso(p["id"])


def atualizar_gemini(agora=None, *, todas=False):
    for pid in AG.CONTAS:
        if AG.eh_codex(pid) and not AG.identidade(pid):
            continue
        if todas or (AG.disponivel(pid) and not leitura_vale(pid, agora)):
            AG.ler_uso(pid)


def atualizar_uso_periodico(agora=None, intervalo_min=None, forcar=False):
    """2026-12-08 (dono): lê o uso das contas ligadas sem trocar o login ativo.
    forcar (09/12, dono): pedido do admin lê todas, até a recente e o Codex esgotado."""
    intervalo_min = N.LEITURA_USO_MIN if intervalo_min is None else intervalo_min
    if intervalo_min <= 0 or N.KILL["ativo"]:
        return []
    agora = agora or datetime.now()
    intervalo = timedelta(minutes=intervalo_min)
    from jasei.ia import catalogo, piloto
    cfg_ia = None
    if piloto.ligado():
        cfg_ia = catalogo.ler_piloto()
    d = ler()
    lidas = []
    for pid in _slots(d):
        if N.KILL["ativo"]:
            break
        try:
            externa = pid in AG.CONTAS
            if cfg_ia is not None:
                esta_ligada = catalogo.conta_ligada(cfg_ia, pid)
            else:
                esta_ligada = AG.ligada(pid) if externa else ligado(pid)
            if not esta_ligada:
                continue
            uso = (d.get("uso") or {}).get(pid) or {}
            codex = AG.eh_codex(pid)
            if externa:
                login = AG.identidade(pid)
                if codex and not login:
                    continue
                if not codex:
                    login = login or (d.get("identidades") or {}).get(pid, {})
            else:
                login = identidade(pid)
            mesmo_login = (uso.get("email") or "") == login.get("email", "")
            if not codex:
                mesmo_login = mesmo_login and (uso.get("org") or "") == login.get("org", "")
            if externa and not codex:
                mesmo_login = mesmo_login and (uso.get("grupo") or "Gemini Models") == AG.grupo_uso(pid, d)
            if mesmo_login and not forcar:
                virada = _hora(uso.get("semana_reinicia"))
                if codex and (uso.get("semana_pct") or 0) >= 1 and virada and not virada.tzinfo and virada > agora:
                    continue
                lido = _hora(uso.get("lido_em"))
                if lido and not lido.tzinfo and agora - lido < intervalo:
                    continue
            if (AG.ler_uso if externa else ler_uso)(pid):
                lidas.append(pid)
            else:
                raise RuntimeError("não foi possível ler o uso")
        except Exception as e:
            print(f"(leitura de uso {pid}: {e})", flush=True)
            N.evento("leitura_uso", conta=pid, erro=repr(e)[:300])
    return lidas


def avaliar(pid, agora=None, *, noite=True):
    """Quanto a conta ainda pode ser usada nesta noite, pelo uso REAL lido nela (registro "uso").
    {"pid", "pode", "folga" (fração da semana, None sem leitura), "limite", "usado", "virada", "reta", "motivo"}."""
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    u = (ler().get("uso") or {}).get(pid) or {}
    av = {"pid": pid, "pode": False, "folga": None, "limite": None, "usado": None, "virada": None, "reta": False,
          "motivo": ""}
    # 2026-12-04.2 (dono): Gemini usa os mesmos tetos, com cota e estado próprios.
    gemini = pid in AG.CONTAS
    if gemini:
        volta = AG.volta_cota(pid, agora)
        if not AG.ligada(pid):
            av["motivo"] = "desligada"
            return av
        if volta:
            av["motivo"] = f"cota até {volta:%H:%M}"
            return av
    elif not ligado(pid):
        av["motivo"] = "desligada"
        return av
    elif not identidade(pid).get("email"):
        av["motivo"] = "sem login"
        return av
    s, s_fim = u.get("sessao_pct"), _hora(u.get("sessao_reinicia"))
    if s_fim and s_fim <= agora:
        s = 0.0                                  # a janela de 5 h da leitura já virou
    if not leitura_vale(pid, agora):             # sem leitura válida desta conta: não supõe nada
        av["motivo"] = "uso desta conta ainda não lido (ou a leitura é de antes da virada ou de outro login)"
        return av
    w, virada = u.get("semana_pct"), _hora(u.get("semana_reinicia"))
    if AG.eh_codex(pid) and virada and virada <= agora:
        w, virada = 0.0, None
    c = {} if gemini else _cota_salva(pid)
    if not virada and c and w is not None:       # a conta não disse a virada nesta leitura: a última que ela disse
        virada = Q.proximo_reset_semanal(agora, c)
    av["virada"], av["usado"] = virada, w
    if w is not None:
        faltam = (virada - agora).total_seconds() / 3600 if virada else None
        av["reta"] = faltam is not None and faltam <= N.RETA_FINAL_H
        if faltam is None:
            limite = 1.0                         # sem virada conhecida: só o 5 h conta
        else:
            limite = Q.teto_ate_virada(agora, virada)   # 2026-12-04.10 (dono): degraus por noite, reta 90 % → 100 %
        if not av["reta"] and faltam is not None:
            try:
                piso = Q.piso_semana(agora, c) if c.get("reset_semanal") else None
                limite = max(limite, piso) if piso is not None else limite
            except Exception:
                pass
        av["limite"], av["folga"] = limite, round(limite - w, 4)
    teto = N.TETO_JANELA_NOITE if noite else N.TETO_JANELA_DIA
    av.update(janela=s, janela_fim=s_fim, teto_janela=teto, agora=agora)   # para a escolha (prazo_de_perda)
    if not gemini and _bloqueada_salva(pid, agora):
        av["motivo"] = "limite esgotado (bloqueio guardado)"
    elif noite and PULAR.get(pid, 0) > time.time():
        av["motivo"] = "esgotada há pouco nesta noite"
    elif s is not None and s >= teto:
        periodo = "da noite" if noite else "do dia"
        av["motivo"] = f"janela de 5 h em {_pct(s)} (teto {periodo} {_pct(teto)})" + (
            f", vira às {s_fim:%H:%M}" if s_fim else "")
    elif av["folga"] is not None and av["folga"] <= MARGEM_FOLGA:
        av["motivo"] = f"semana em {_pct(w)}, teto de agora {_pct(av['limite'])}"
        av["ritmo"] = w < 0.99                   # só o ritmo da semana segura: serve de reserva do pool (reserva_do_pool)
    else:
        av["pode"] = True
    return av


def _janela_no_teto(pid, agora):
    """A janela de 5 h lida da conta está no teto do dia (e ainda não virou)?"""
    u = (ler().get("uso") or {}).get(pid) or {}
    s, fim = u.get("sessao_pct"), _hora(u.get("sessao_reinicia"))
    return s is not None and s >= N.TETO_JANELA_DIA and not (fim and fim <= agora)


def menos_acima_do_teto(agora, original):
    """2026-12-03.1 (dono): nenhuma conta serve, mas o trabalho do dia segue. Fica na de maior folga da semana sobre o
    próprio teto (menor excesso), para não gastar só uma conta. Folga empatada (até MARGEM_FOLGA) fica na atual."""
    atualizar_leituras(agora)
    avs = [a for a in (avaliar(p["id"], agora) for p in ler()["perfis"])
           if a["folga"] is not None and not _bloqueada_salva(a["pid"], agora) and not restricao(a["pid"], agora)
           and not _janela_no_teto(a["pid"], agora)]
    if not avs:
        return original
    melhor = max(avs, key=lambda a: a["folga"])
    atual = next((a for a in avs if a["pid"] == original), None)
    return original if atual and atual["folga"] >= melhor["folga"] - MARGEM_FOLGA else melhor["pid"]


def reserva_do_pool(avs, noite):
    """2026-12-08.10 (dono): de dia, sem nenhuma conta abaixo do teto de ritmo da semana, o trabalho não para: segue
    nas contas Gemini/Codex que só passaram do ritmo (janela de 5 h e cota de verdade ainda livres), a de maior folga
    primeiro. De noite vale o degrau (2026-12-04.10). O Claude segue a própria regra (menos_acima_do_teto)."""
    if noite:
        return []
    return sorted((a for a in avs if a.get("ritmo") and a["pid"] in AG.CONTAS), key=_chave)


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


def _chave(a):
    """Ordem de uso (dia e noite): reta final antes; depois a que perde cota mais cedo (janela de 5 h aberta com
    sobra antes de abrir janela nova; senão a que vira a semana primeiro); empate, a semana que vira antes e a de maior folga."""
    return (not a.get("reta"), prazo_de_perda(a), a.get("virada") or datetime.max,
            -(a["folga"] if a.get("folga") is not None else 0.0))


def ordem(agora=None, *, incluir_gemini=False, noite=True):
    """Avaliação de todas as contas: as que podem, na ordem da noite, e depois as que não podem."""
    agora = agora or datetime.now()
    ids = [p["id"] for p in ler()["perfis"]]
    if incluir_gemini:
        ids.extend(AG.CONTAS)
    avs = [avaliar(pid, agora, noite=noite) for pid in ids]
    return sorted([a for a in avs if a["pode"]], key=_chave) + [a for a in avs if not a["pode"]]


def _linha_plano(a, i=None):
    cab = f"{i}. " if i else "• "
    partes = [f"{cab}<b>{nome(a['pid'])}</b>" + (" 🏁 reta final" if a["reta"] else "")]
    if a["usado"] is not None:
        partes.append(f"    📅 semana {_pct(a['usado'])} de {_pct(a['limite'])} permitidos agora")
    if a["virada"]:
        partes.append(f"    🔄 vira {N.esc(a['virada'].strftime('%d/%m %H:%M'))}")
    if not a["pode"]:
        partes.append(f"    ⛔ {N.esc(a['motivo'])}")
    return "\n".join(partes)


def plano_noite(agora=None, ler_agora=True):
    """Antes da rotina da noite: lê o uso real das contas (cada leitura abre a janela de 5 h da conta), escolhe a primeira
    da ordem (silencioso; registra em trocas) e devolve a ordem (ids das que podem)."""
    from jasei.ia import piloto

    agora = agora or datetime.now()
    if piloto.ligado():
        # 2026-12-09 (dono): com carrossel ligado mantém só a releitura de uso, sem trocar a conta global.
        if ler_agora:
            atualizar_leituras(agora, todas=True)
            if N.AGY_MODO == "rodizio":
                atualizar_gemini(agora)
        antes = ativo()
        with TRAVA:
            d = ler(criar=True)
            d["noite"] = {"data": agora.date().isoformat(), "ordem": []}
            _gravar(d)
        N.evento("conta_claude", etapa="plano_noite", piloto=True, de=antes, para=antes)
        return []
    d = ler(criar=True)
    trocar = d.get("auto") and len(d["perfis"]) >= 2
    rodizio = N.AGY_MODO == "rodizio"
    if not trocar and not rodizio:
        return []
    if ler_agora:
        atualizar_leituras(agora, todas=True)    # cada leitura também abre a janela de 5 h da conta
        if rodizio:
            atualizar_gemini(agora)
    PULAR.clear()
    avs = ordem(agora, incluir_gemini=True) if rodizio else ordem(agora)
    pode = [a for a in avs if a["pode"]]
    claude = next((a["pid"] for a in pode if a["pid"] not in AG.CONTAS), None)
    antes = ativo()
    if trocar and claude and claude != antes:
        ok_u, _ = usar(claude, por="plano da noite")
        if ok_u and ativo() != antes:
            _registrar_troca(antes, ativo(), motivo="plano da noite", por="plano da noite", agora=agora)
    with TRAVA:
        d = ler()
        d["noite"] = {"data": agora.date().isoformat(), "ordem": [a["pid"] for a in pode]}
        if rodizio:
            d["noite"]["contas"] = [a["pid"] for a in avs]
        _gravar(d)
    N.evento("conta_claude", etapa="plano_noite", ordem=[a["pid"] for a in pode], de=antes, para=ativo(),
             folgas={a["pid"]: a["folga"] for a in avs})
    return [a["pid"] for a in pode]


def plano_noite_relogio(agora):
    """Relógio: uma vez por noite de rotina, entre PLANO_NOITE_AS e ROTINA_HORA."""
    import jasei.cota_claude as Q
    if not (N.ROTINA_ATIVA and N.ANALISE_ATIVA) or not arq().exists():
        return
    data = Q.noite_de_rotina(agora, N.PLANO_NOITE_AS)
    if not data or (ler().get("noite") or {}).get("data") == agora.date().isoformat():
        return
    plano_noite(agora)


def plano_dia(agora=None, ler_agora=True):
    """2026-11-27.6 (decisão 5): às PLANO_DIA_AS (07:55), escolhe para o dia a conta com mais folga na janela de 5 h."""
    from jasei.ia import piloto

    agora = agora or datetime.now()
    if piloto.ligado():
        # 2026-12-09 (dono): com carrossel ligado mantém só a releitura de uso, sem trocar a conta global.
        if ler_agora:
            atualizar_leituras(agora, todas=True)
            if N.AGY_MODO == "rodizio":
                atualizar_gemini(agora)
        antes = ativo()
        with TRAVA:
            d = ler(criar=True)
            d["dia"] = {"data": agora.date().isoformat(), "escolhida": antes}
            _gravar(d)
        N.evento("conta_claude", etapa="plano_dia", piloto=True, de=antes, para=antes)
        return antes
    d = ler(criar=True)
    trocar = d.get("auto") and len(d["perfis"]) >= 2
    rodizio = N.AGY_MODO == "rodizio"
    if not trocar and not rodizio:
        return None
    if ler_agora:
        atualizar_leituras(agora, todas=True)
    if ler_agora and rodizio:
        atualizar_gemini(agora)
    d = ler()
    antes = ativo()
    folgas = {}
    candidatas = []
    for p in d["perfis"]:
        pid = p["id"]
        # 2026-12-05.7 (dono): só calcula folga para slots ligados e sem restrição.
        if not ligado(pid, d) or restricao(pid, agora):
            continue
        if not identidade(pid).get("email") or _bloqueada_salva(pid, agora) or not leitura_vale(pid, agora):
            continue
        u = (d.get("uso") or {}).get(pid) or {}
        w, w_fim = u.get("semana_pct"), _hora(u.get("semana_reinicia"))
        if w is not None and w >= 0.99 and (not w_fim or w_fim > agora):
            continue
        s, s_fim = u.get("sessao_pct"), _hora(u.get("sessao_reinicia"))
        livre_as = datetime.combine(agora.date(), N._hm(N.COTA_LIVRE_AS)) + timedelta(minutes=N.COTA_LIVRE_TOLERANCIA_MIN)
        if s_fim and s_fim <= max(agora, livre_as):
            s = 0.0                               # 2026-11-27.7 (Neon): vira até o início do dia = conta como zerada
        if s is None or s >= 0.99:
            continue
        folga = round(1.0 - s, 4)
        folgas[pid] = folga
        candidatas.append((-folga, pid != antes, w if w is not None else 1.0, pid))
    if trocar and candidatas:
        candidatas.sort()
        escolhida = candidatas[0][-1]
        if escolhida != antes:
            ok_u, _ = usar(escolhida, por="plano do dia")
            if ok_u and ativo() != antes:
                _registrar_troca(antes, ativo(),
                                 motivo=f"plano do dia (5 h {folgas[escolhida] * 100:.0f} % livre)",
                                 por="plano do dia", agora=agora)
    avs = ordem(agora, incluir_gemini=True, noite=False) if rodizio else []
    with TRAVA:
        d = ler()
        d["dia"] = {"data": agora.date().isoformat(), "escolhida": ativo()}
        if rodizio:
            d["dia"]["ordem"] = [a["pid"] for a in avs if a["pode"]]
            d["dia"]["contas"] = [a["pid"] for a in avs]
        _gravar(d)
    N.evento("conta_claude", etapa="plano_dia", de=antes, para=ativo(), folgas_5h=folgas)
    return ativo()


def plano_dia_relogio(agora=None):
    """2026-11-27.6: uma vez por dia, a partir de PLANO_DIA_AS (07:55) até 08:30."""
    agora = agora or datetime.now()
    hora_dia = getattr(N, "PLANO_DIA_AS", "07:55")
    if N.KILL["ativo"] or not hora_dia or not N.ANALISE_ATIVA or not arq().exists():
        return
    if not N.no_intervalo(hora_dia, "08:30", agora):
        return
    if (ler().get("dia") or {}).get("data") == agora.date().isoformat():
        return
    plano_dia(agora)


_VIRADA_TENTADA = {}              # pid → (virada já tentada, quando): leitura que falha não relê todas a cada 10 min
VIRADA_FALHA_S = 60 * 60


def virada_5h_relogio(agora=None):
    """2026-11-27.6 (Pedido 1): no minuto seguinte à virada de 5 h de qualquer conta, relê todas em silêncio."""
    global _ultima_virada_lida
    import jasei.cota_claude as Q
    from jasei.ia import piloto

    por_identidade = piloto.ligado()
    if N.KILL["ativo"] or not arq().exists():
        return False
    if time.time() - _ultima_virada_lida < COOLDOWN_VIRADA_S:
        return False
    agora = agora or datetime.now()
    d = ler()
    gatilho = None
    for p in d.get("perfis") or []:
        pid = p["id"]
        u = (d.get("uso") or {}).get(pid) or {}
        if por_identidade and u:
            ident = identidade(pid) or {}
            if ((ident.get("email") and u.get("email") and ident["email"].strip().lower() != u["email"].strip().lower())
                    or (ident.get("org") and u.get("org") and ident["org"].strip().lower() != u["org"].strip().lower())):
                u = {}
        s_fim, lido = _hora(u.get("sessao_reinicia")), _hora(u.get("lido_em"))
        if s_fim and agora >= s_fim + timedelta(minutes=1) and (not lido or lido < s_fim):
            tentou = _VIRADA_TENTADA.get(pid)
            if tentou and tentou[0] == u.get("sessao_reinicia") and time.time() - tentou[1] < VIRADA_FALHA_S:
                continue                          # 2026-11-27.7 (Neon): leitura desta virada falhou (semana esgotada?)
            _VIRADA_TENTADA[pid] = (u.get("sessao_reinicia"), time.time())
            gatilho = (pid, u.get("sessao_reinicia"))
            break
    if not gatilho:
        at = ativo()
        u_at = (d.get("uso") or {}).get(at) or {}
        if not u_at.get("sessao_reinicia"):
            c = Q.ler_cota()
            s_fim, lido = _hora(c.get("fim")), _hora(u_at.get("lido_em"))
            if s_fim and agora >= s_fim + timedelta(minutes=1) and (not lido or lido < s_fim):
                gatilho = (at, c.get("fim"))
    if not gatilho:
        return False
    if not ler_todas(notificar=False):
        return False
    _ultima_virada_lida = time.time()
    N.evento("conta_claude", etapa="virada_5h_todas", gatilho=gatilho[0], reiniciou_em=gatilho[1])
    return True


def rever_noite(agora=None):
    """Durante a rotina da noite, entre uma análise e outra: se uma conta passou à frente da em uso (a janela de 5 h
    dela virou, ou a em uso chegou ao teto), troca em silêncio. Devolve o id da nova conta ou None."""
    global _revisto
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    if not arq().exists() or time.time() - _revisto < REVER_S or Q.periodo_atual(agora) != "noturna":
        return None
    _revisto = time.time()
    from jasei.ia import piloto
    if piloto.ligado():
        # 2026-12-09 (dono): com carrossel ligado mantém só a releitura de uso, sem trocar a conta global.
        try:
            atualizar_leituras(agora)
        except Exception as e:
            N.evento("erro", onde="contas_claude.rever_noite", erro=repr(e)[:300])
        return None
    try:
        with TROCA:
            d = ler()
            if not d.get("auto") or len(d["perfis"]) < 2:
                return None
            atual = ativo()
            atualizar_leituras(agora)            # a virada de cada conta vem da leitura dela, nunca de conta feita aqui
            pode = [a for a in ordem(agora) if a["pode"]]
            if not pode or pode[0]["pid"] == atual:
                return None
            mesma = next((a for a in pode if a["pid"] == atual), None)
            if mesma and _chave(mesma) <= _chave(pode[0]):
                return None
            novo = pode[0]["pid"]
            if not usar(novo, por="plano da noite")[0]:
                PULAR[novo] = time.time() + PULAR_S
                return None
            if Q.ler_plano_auto(forcar=True) and esgotada(Q.custo_previsto("minuciosa"), True, agora):
                PULAR[novo] = time.time() + PULAR_S    # a leitura nova discorda da guardada: volta e não insiste
                usar(atual, por="plano da noite (volta)")
                return None
            _registrar_troca(atual, novo, motivo="conta mais adiantada no plano da noite",
                             por="plano da noite", agora=agora)
            N.evento("conta_claude", etapa="rever_noite", de=atual, para=novo)
            return novo
    except Exception as e:
        N.evento("erro", onde="contas_claude.rever_noite", erro=repr(e)[:300])
        return None


def _pct(x):
    return "?" if x is None else f"{x * 100:.0f} %"       # utilization vem como fração (0,41)


def _linha_uso(l):
    quando = (l.get("lido_em") or "")[11:16]
    return f"5 h: {_pct(l.get('sessao_pct'))} · semana: {_pct(l.get('semana_pct'))}" + (f" · lido às {quando}" if quando else "")


DIAS_CURTOS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _vira(txt, dia=False):
    """' · vira às 10:50' (5 h) ou ' · vira dom 29/11 às 20:00' (semana); '' sem horário lido."""
    t = _hora(txt)
    if not t:
        return ""
    return f" · vira {DIAS_CURTOS[t.weekday()]} {t:%d/%m} às {t:%H:%M}" if dia else f" · vira às {t:%H:%M}"


def _linhas_uso(l):
    quando = (l.get("lido_em") or "")[11:16]
    out = [f"    ⏱️ Limite de 5 h: {_pct(l.get('sessao_pct'))}" + _vira(l.get("sessao_reinicia")),
           f"    📅 Semana: {_pct(l.get('semana_pct'))}" + _vira(l.get("semana_reinicia"), dia=True)]
    if quando:
        out.append(f"    🕒 Lido às {quando}")
    return out


def _curto(email):
    ate, _, _ = email.partition("@")
    return ate[:3] + "…" if len(ate) > 3 else ate


# 2026-12-04.6 (dono): todo slot liga/desliga e troca de IA. No Claude, "conforme a tarefa" é o padrão.
MODELOS_CLAUDE = [("", "Claude conforme a tarefa"), ("opus", "Claude Opus"), ("sonnet", "Claude Sonnet"),
                  ("haiku", "Claude Haiku")]


def ligado(pid, d=None):
    """Slot ligado? A chave histórica "gemini_desligadas" vale para todos os slots."""
    d = ler() if d is None else d
    if pid in AG.CONTAS:
        return AG.ligada(pid, d)
    return pid not in (d.get("gemini_desligadas") or [])


def modelo_fixo(pid=None):
    """Modelo escolhido para o slot do Claude ("opus"/"sonnet"/"haiku") ou None (conforme a tarefa)."""
    return (ler().get("modelos") or {}).get(pid or ativo()) or None


def _slots(d):
    """2026-12-04.3 (dono): todas as contas de IA em slots iguais, na ordem: as do Claude e depois as do agy."""
    return [p["id"] for p in d["perfis"]] + list(AG.CONTAS)


def tela(msg_id=None, escolher=None):
    """Quadro das contas de IA em slots iguais (IA, conta, cota). Com escolher=<pid>, os botões são os modelos daquela
    conta (os que o CLI dela lista no Pi)."""
    from jasei.ia import piloto

    d = ler(criar=True)
    at = ativo()
    gestao_atual = piloto.ligado()
    linhas = ["📊 <b>Contas do modo anterior</b>" if gestao_atual else "📊 <b>Contas de IA</b>", "",
              "Cada slot é uma conta com a IA que roda nela. Todos os slots ligados entram no rodízio das análises de "
              "processo, pela folga de cada um. O Pergunte e o Diário Oficial usam o perfil padrão do Claude.", ""]
    if gestao_atual:
        linhas[2] = ("🎠 Carrossel ligado. A conta e o modelo são escolhidos a cada chamada, inclusive no Pergunte e no Diário.\n"
                     "Veja contas, modelos e limites em /ia.")
    botoes = []
    for n, pid in enumerate(_slots(d), 1):
        gemini = pid in AG.CONTAS
        liga = ligado(pid, d)
        volta = AG.volta_cota(pid) if gemini else None
        estado = ("ligado" if liga else "desligado") + (f" · cota até {volta:%H:%M}" if volta else "")
        em_uso = (not gestao_atual and pid == at) or pid in AG.EM_USO      # 2026-12-04.8 (dono): o ✅ só em quem está em uso agora
        if em_uso:
            estado += " · em uso agora"
        if gestao_atual and pid == at:
            estado += " · perfil padrão do Claude"
        linhas.append(f"{'✅' if em_uso else ('⚪' if liga else '⏸️')} <b>Slot {n}</b> · {estado}")
        if gemini:
            ia = AG.nome_modelo(pid, AG.modelo(pid, d))
        else:
            fixo = (d.get("modelos") or {}).get(pid)
            ia = dict(MODELOS_CLAUDE).get(fixo or "") if fixo else "Claude (Opus, Sonnet ou Haiku, conforme a tarefa)"
        linhas.append(f"    🧠 {'Modelo do modo anterior' if gestao_atual else 'IA'}: {N.esc(ia)}")
        botoes.append([N.b(f"{'⏸️ Desligar' if liga else '▶️ Ligar'} slot {n}", f"ccl:gem:{pid}"),
                       N.b(f"🔄 Modelo do slot {n}" if gestao_atual else f"🔄 IA do slot {n}", f"ccl:mods:{pid}")])
        i = _identidade_slot(pid, d) if gemini else identidade(pid)
        email_c, org = _curto(i.get("email", "")), i.get("org", "")
        org = "pessoal" if org.endswith("'s Organization") else org   # o nome padrão traz o e-mail inteiro
        quem = f"{email_c} ({org})" if email_c and org else (email_c or org or "sem login")
        linhas.append(f"    👤 Conta: {N.esc(nome(pid))} · {N.esc(quem)}")
        u = d.get("uso", {}).get(pid)
        if gemini and AG.CONTAS[pid]["tipo"] == "agy" and u:
            if (u.get("grupo") or "Gemini Models") != AG.grupo_uso(pid, d):
                u = None
        if AG.eh_codex(pid) and u:
            u = dict(u)
            agora = datetime.now()
            for campo in ("sessao", "semana"):
                fim = _hora(u.get(f"{campo}_reinicia"))
                if fim and not fim.tzinfo and fim <= agora:
                    u.update({f"{campo}_pct": 0.0, f"{campo}_reinicia": None})
        linhas += _linhas_uso(u) if u else ["    ⏳ Uso ainda não lido"]
        linhas.append("")
    linhas.append(("🔄 Troca do modo anterior: " if gestao_atual else "🔄 Troca automática do Claude: ")
                  + ("ligada. Quando o perfil padrão atingir o limite, passo para o "
                                                     "próximo que tiver folga." if d.get("auto")
                                                     else "desligada. Só troco quando você pedir."))
    for periodo in ("dia", "noite"):
        plano = d.get(periodo) or {}
        if plano.get("contas"):
            aptas = set(plano["ordem"])
            contas = (nome(pid) if pid in aptas else f"{nome(pid)} ⛔" for pid in plano["contas"])
            linhas.append(f"\n{'Plano anterior' if gestao_atual else 'Plano'} ({periodo}): " + " → ".join(contas))
    if escolher in _slots(d):
        n = _slots(d).index(escolher) + 1
        opcoes = ((d.get("modelos_disp") or {}).get(escolher) or []) if escolher in AG.CONTAS \
            else [m for m, _ in MODELOS_CLAUDE]
        linhas.append(f"\n🔄 <b>Escolha a IA do slot {n}</b>" + ("" if opcoes else " (o CLI não listou modelos agora)"))
        atual = AG.modelo(escolher, d) if escolher in AG.CONTAS else (d.get("modelos") or {}).get(escolher, "")
        botoes = []
        for k, m in enumerate(opcoes):
            exibicao = AG.nome_modelo(escolher, m) if escolher in AG.CONTAS else dict(MODELOS_CLAUDE)[m]
            marca = "✅ " if m == atual else ""
            rotulo = marca + exibicao
            if len(rotulo) > 20:
                prefixo = f"{marca}{k + 1}. "
                rotulo = prefixo + exibicao[:19 - len(prefixo)] + "…"
                linhas.append(f"{k + 1}. {N.esc(exibicao)}")
            botoes.append([N.b(rotulo, f"ccl:mod:{escolher}:{k}")])
        botoes.append([N.b("◀️ Voltar", "ccl:ver")])
    else:
        from jasei import usuarios as US

        # 2026-12-08 (dono): o administrador pode voltar ao rodízio antigo pela tela Contas de IA.
        if US.nivel_de(N.chat_atual()) == "admin":
            botoes.append([N.b("🎠 Carrossel " + ("✅" if gestao_atual else "❌"), "ccl:piloto")])
        botoes += [[N.b("🔄 Ler uso", "ccl:ler"), N.b("🔄 " + ("Desligar troca" if d.get("auto") else "Ligar troca"), "ccl:auto")],
                   [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]
    markup = {"inline_keyboard": botoes}
    texto = "\n".join(linhas)
    if msg_id:
        N.editar(msg_id, texto, html=True, botoes=markup)
    else:
        N.enviar(texto, html=True, botoes=markup)


def ler_todas(msg_id=None, notificar=True):
    """Lê o uso de todas as contas numa thread (uma chamada mínima por conta). Com notificar=True, avisa e mostra o
    quadro ao administrador; False roda em silêncio. False se já há uma leitura em curso."""
    if not LENDO.acquire(blocking=False):        # dois pedidos seguidos: uma leitura só
        return False

    def _todas():
        try:
            for p in ler()["perfis"]:
                ler_uso(p["id"])
            if notificar or N.AGY_MODO == "rodizio":
                atualizar_gemini(todas=notificar)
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
    acao, _, valor = resto.partition(":")
    if acao == "usar" and _perfil(valor):
        ok, motivo = usar(valor)
        if not ok:
            N.enviar("⚠️ " + motivo, html=True)
        else:
            tela(msg_id)
            ler_todas(msg_id)                    # troca feita: o quadro volta com o uso de todas as contas
            return
    elif acao == "piloto":
        from jasei import usuarios as US
        from jasei.ia import piloto

        if US.nivel_de(N.chat_atual()) != "admin":
            return
        piloto.alternar()
    elif acao == "auto":
        with TRAVA:
            d = ler(criar=True)
            d["auto"] = not d.get("auto", True)
            _gravar(d)
    elif acao == "gem" and valor in _slots(ler()):
        with TRAVA:
            d = ler(criar=True)
            claude = [p["id"] for p in d["perfis"]]
            desligar = ligado(valor, d)
            if desligar and valor in claude and sum(ligado(p, d) for p in claude) == 1:
                N.enviar("⚠️ Pelo menos um slot do Claude fica ligado: o Pergunte e o Diário Oficial usam o Claude.")
                return
            desligadas = {pid for pid in _slots(d) if not ligado(pid, d)}
            desligadas.symmetric_difference_update({valor})
            # a chave histórica vale para todos os slots (Claude, Gemini e Codex)
            d["gemini_desligadas"] = sorted(desligadas)
            _gravar(d)
        if desligar and valor == ativo():           # o slot em uso desligado: passa ao Claude ligado com mais folga
            agora = datetime.now()
            aptos = [a["pid"] for a in sorted((avaliar(p, agora, noite=False) for p in claude),
                                              key=lambda a: (not a["pode"], -(a["folga"] or 0)))
                     if ligado(a["pid"])]
            if aptos:
                ok, motivo = usar(aptos[0], por="slot desligado")
                if not ok:
                    N.enviar("⚠️ " + motivo, html=True)
    elif acao == "mods" and valor in _slots(ler()):
        opcoes = AG.modelos_disponiveis(valor) if valor in AG.CONTAS else []
        if opcoes:                               # a lista muda com o plano da conta: lida na hora
            with TRAVA:
                d = ler(criar=True)
                d.setdefault("modelos_disp", {})[valor] = opcoes
                _gravar(d)
        tela(msg_id, escolher=valor)
        return
    elif acao == "mod":
        pid, _, k = valor.partition(":")
        with TRAVA:
            d = ler(criar=True)
            if pid in AG.CONTAS:
                opcoes = (d.get("modelos_disp") or {}).get(pid) or []
            else:
                opcoes = [m for m, _ in MODELOS_CLAUDE] if _perfil(pid, d) else []
            if k.isdigit() and int(k) < len(opcoes):
                if opcoes[int(k)]:
                    d.setdefault("modelos", {})[pid] = opcoes[int(k)]
                else:                            # Claude "conforme a tarefa": volta ao modelo de cada serviço
                    (d.get("modelos") or {}).pop(pid, None)
                _gravar(d)
    elif acao == "ler":
        if not ler_todas(msg_id):
            N.enviar("⏳ Já estou lendo o uso das contas.")
        return
    tela(msg_id)
