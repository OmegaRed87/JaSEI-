"""jasei/contas_claude.py - qual conta (perfil) do Claude Code o Já SEI! usa nas análises, no Pergunte e no Diário.
Cada perfil é uma pasta de configuração do Claude Code; a conta 1 é a padrão (~/.claude, sem CLAUDE_CONFIG_DIR)."""
import json
import threading
import time
from datetime import datetime
from pathlib import Path

import jasei.nucleo as N  # noqa: E402,F401

TRAVA = threading.RLock()          # ler-alterar-gravar do registro inteiro sob ela (guardar_uso × usar)
TROCA = threading.RLock()         # uma troca por vez (automática ou do administrador); quem chega depois espera
PADRAO = [("conta1", "~/.claude"), ("conta2", "~/.claude-conta2"), ("conta3", "~/.claude-conta3")]
LENDO = threading.Lock()
ESPERA_TROCA_S = 20 * 60          # só depois de uma tentativa sem sucesso
_ultima_tentativa = 0.0
_avisou_todas = ""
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


def ler(criar=False):
    """Registro. Sem arquivo devolve o padrão (perfis cujas pastas existem) em memória; só grava com criar=True."""
    with TRAVA:
        try:
            d = json.loads(arq().read_text(encoding="utf-8"))
            if d.get("perfis"):
                return d
        except Exception:
            pass
        perfis = [{"id": i, "dir": p} for i, p in PADRAO if _pasta(p).is_dir()] or [{"id": "conta1", "dir": "~/.claude"}]
        d = {"perfis": perfis, "ativo": perfis[0]["id"], "auto": True, "uso": {}}
        if criar:
            N._gravar_json_atomico(arq(), d)
        return d


def _gravar(d):
    with TRAVA:
        N._gravar_json_atomico(arq(), d)


def _perfil(pid, d=None):
    return next((p for p in (d or ler())["perfis"] if p["id"] == pid), None)


def pasta(pid):
    p = _perfil(pid)
    return _pasta(p["dir"]) if p else None


def ativo():
    d = ler()
    return d["ativo"] if _perfil(d["ativo"], d) else d["perfis"][0]["id"]


def nome(pid):
    return "Conta " + pid.removeprefix("conta")


def _padrao(pid):
    p = _perfil(pid)
    return bool(p) and _pasta(p["dir"]) == Path.home() / ".claude"


def env_do_perfil(pid, base_env):
    """Conta 1 usa a pasta padrão do Claude Code: sem CLAUDE_CONFIG_DIR. As outras apontam para a própria pasta."""
    env = dict(base_env)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if pasta(pid) and not _padrao(pid):
        env["CLAUDE_CONFIG_DIR"] = str(pasta(pid))
    return env


def arquivos_login(pid):
    """(.claude.json, .credentials.json) do perfil; o da pasta padrão fica em ~/.claude.json."""
    p = pasta(pid) or Path.home() / ".claude"
    return (Path.home() / ".claude.json" if _padrao(pid) else p / ".claude.json"), p / ".credentials.json"


def identidade(pid):
    try:
        c = json.loads(arquivos_login(pid)[0].read_text(encoding="utf-8")).get("oauthAccount") or {}
    except Exception:
        return {}
    return {"email": (c.get("emailAddress") or "").strip().lower(), "org": c.get("organizationName") or ""}


def guardar_uso(pid, leitura):
    if not arq().exists():                       # o registro só nasce em tela/usar/troca
        return
    try:                                         # só informativo: não pode derrubar a leitura do plano
        with TRAVA:
            d = ler()
            d.setdefault("uso", {})[pid] = {k: v for k, v in leitura.items() if k in
                                            ("sessao_pct", "sessao_reinicia", "semana_pct", "semana_reinicia", "lido_em")}
            _gravar(d)
    except Exception as e:
        N.evento("erro", onde="contas_claude.guardar_uso", erro=repr(e)[:200])


def usar(pid, por="administrador"):
    """Passa a usar o perfil. Devolve (True, "") ou (False, motivo); sem login volta ao perfil anterior."""
    global trocou_em
    import jasei.cota_claude as Q
    with TROCA:                                  # o botão do administrador espera a troca automática em curso
        with TRAVA:
            d = ler(criar=True)
            if not _perfil(pid, d):
                return False, "conta desconhecida"
            antes = d["ativo"]
            if pid == antes:
                return True, ""
            trocou_em = time.time()              # antes de gravar: chamada que pegar a conta nova não grava na antiga
            d["ativo"] = pid
            _gravar(d)
        Q.conferir_conta()                       # passa a cota guardada para a conta nova (e lê o uso dela)
        i, lc = identidade(pid), Q.ler_conta()
        if Q.conta_logada() is None or not i.get("email") or lc.get("email") != i["email"] \
                or (lc.get("org") and i.get("org") and lc["org"] != i["org"]):
            with TRAVA:                          # sem login, ou a cota não acompanhou a conta: volta à anterior
                d = ler()
                trocou_em = time.time()
                d["ativo"] = antes
                _gravar(d)
            Q.conferir_conta()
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
        leitura = Q.ler_uso_pelo_claude_code(env=env_do_perfil(pid, AN.ambiente_claude()))
    except Exception as e:
        leitura = {"ok": False, "motivo": repr(e)[:120]}
    if not leitura.get("ok"):
        return None
    guardar_uso(pid, leitura)
    return leitura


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


def esgotada(previsto=0.0, regra_manha=True, agora=None, so_limite_real=False):
    """Motivo (texto) se a conta em uso não pode chamar o Claude agora; "" se pode. Critério único da troca.
    so_limite_real: 🔬 Aprofundar todas (dono, 26/11) ignora as travas do plano; só o limite de fato conta."""
    import jasei.cota_claude as Q
    if so_limite_real:
        return limite_real(agora)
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
    for f in Q.PASTA_COTAS.glob(base.stem + "*.json"):
        try:
            ate = json.loads(f.read_text(encoding="utf-8")).get("bloqueado_ate")
            if ate and datetime.fromisoformat(ate) > agora:
                return True
        except Exception:
            pass
    return False


def trocar_se_esgotada(agora=None, previsto=0.0, regra_manha=True, so_limite_real=False):
    """Conta em uso esgotada: passa para a primeira outra que sirva. Devolve o id da nova conta se a conta
    em uso mudou (por mim ou por outra thread) e serve; senão None. Erro aqui nunca derruba quem chamou."""
    if not arq().exists():                       # o registro nasce na partida do robô (sei_bot): teste nunca troca de verdade
        return None
    try:
        return _trocar_se_esgotada(agora, previsto, regra_manha, so_limite_real)
    except Exception as e:
        N.evento("erro", onde="contas_claude.trocar", erro=repr(e)[:300])
        return None


def permite_com_troca(previsto=0.0, regra_manha=True, **kw):
    """Q.cota_permite; se negar, tenta outra conta e confere de novo (laços da rotina e do Diário)."""
    import jasei.cota_claude as Q
    pode, motivo = Q.cota_permite(previsto=previsto, regra_manha=regra_manha, **kw)
    antes = ativo()
    if not pode and (trocar_se_esgotada(previsto=previsto, regra_manha=regra_manha) or ativo() != antes):
        pode, motivo = Q.cota_permite(previsto=previsto, regra_manha=regra_manha, **kw)
    return pode, motivo


def _trocar_se_esgotada(agora=None, previsto=0.0, regra_manha=True, so_limite_real=False):
    global _ultima_tentativa, _avisou_todas
    import jasei.cota_claude as Q
    agora = agora or datetime.now()
    entrada = ativo()
    with TROCA:
        motivo = esgotada(previsto, regra_manha, agora, so_limite_real)
        if not motivo:
            return ativo() if ativo() != entrada else None   # outra thread trocou enquanto eu esperava
        d = ler(criar=True)
        if not d.get("auto") or time.time() - _ultima_tentativa < ESPERA_TROCA_S:
            return None
        original = ativo()
        ids = [p["id"] for p in d["perfis"]]
        k = ids.index(original)
        for pid in ids[k + 1:] + ids[:k]:
            if _bloqueada_salva(pid, agora) or not usar(pid, por="troca automática")[0]:
                continue
            if Q.ler_plano_auto(forcar=True) and not esgotada(previsto, regra_manha, agora, so_limite_real):
                uso = ler().get("uso", {}).get(pid)
                N.enviar(f"🔄 <b>Troquei de conta do Claude</b>\nSaí da {nome(original)} e passei para a {nome(pid)}.\n"
                         f"Motivo: {N.esc(motivo)}.\n" + (f"Uso lido: {_linha_uso(uso)}" if uso else "")
                         + "\nLeio agora o uso das outras contas e mando o quadro.", html=True, chat=N.CHAT_ID)
                ler_todas()
                return pid
        if ativo() != original and not usar(original, por="volta (nenhuma serviu)")[0]:
            N.enviar(f"⚠️ Nenhuma conta do Claude serviu e não consegui voltar para a {nome(original).lower()}. "
                     f"Fiquei na {nome(ativo()).lower()}.", chat=N.CHAT_ID)
        _ultima_tentativa = time.time()
        hoje = agora.date().isoformat()
        if _avisou_todas != hoje:
            _avisou_todas = hoje
            reinicios = [str(r) for r in [(Q.cota_batida(agora) or (0, None))[1]] +
                         [(u or {}).get("sessao_reinicia") for u in (ler().get("uso") or {}).values()] if r]
            reinicios = [r for r in reinicios if r.replace(" ", "T")[:16] > agora.isoformat()[:16]]   # só os futuros
            cedo = min(r.replace("T", " ")[:16] for r in reinicios) if reinicios else ""
            N.enviar("🛑 <b>Nenhuma conta do Claude pode ser usada agora.</b>\nEspero o limite voltar"
                     + (f" (o mais cedo volta em {N.esc(cedo)})." if cedo else "."), html=True, chat=N.CHAT_ID)
        return None


def _pct(x):
    return "?" if x is None else f"{x * 100:.0f} %"       # utilization vem como fração (0,41)


def _linha_uso(l):
    quando = (l.get("lido_em") or "")[11:16]
    return f"5 h: {_pct(l.get('sessao_pct'))} · semana: {_pct(l.get('semana_pct'))}" + (f" · lido às {quando}" if quando else "")


def _linhas_uso(l):
    quando = (l.get("lido_em") or "")[11:16]
    out = [f"    ⏱️ Limite de 5 h: {_pct(l.get('sessao_pct'))}",
           f"    📅 Semana: {_pct(l.get('semana_pct'))}"]
    if quando:
        out.append(f"    🕒 Lido às {quando}")
    return out


def _curto(email):
    ate, _, _ = email.partition("@")
    return ate[:3] + "…" if len(ate) > 3 else ate


def tela(msg_id=None):
    d = ler(criar=True)
    at = ativo()
    linhas = ["📊 <b>Contas do Claude</b>", "",
              "Uso a conta marcada com ✅ nas análises, no Pergunte e no Diário Oficial.", ""]
    usar_bts = []
    for idx, p in enumerate(d["perfis"]):
        if idx:
            linhas.append("")
        i = identidade(p["id"])
        email_c, org = _curto(i.get("email", "")), i.get("org", "")
        quem = f"{email_c} ({org})" if email_c and org else (email_c or org or "sem login")
        linhas.append(f"{'✅' if p['id'] == at else '•'} <b>{nome(p['id'])}</b>" + (" — em uso" if p["id"] == at else ""))
        linhas.append(f"    👤 {N.esc(quem)}")
        u = d.get("uso", {}).get(p["id"])
        linhas += _linhas_uso(u) if u else ["    ⏳ Uso ainda não lido"]
        if p["id"] != at:
            usar_bts.append(N.b(f"▶️ Usar a {nome(p['id']).lower()}", f"ccl:usar:{p['id']}"))
    linhas += ["", "🔄 Troca automática: " + ("ligada. Quando a conta em uso atingir o limite, passo para a próxima que tiver folga."
                                           if d.get("auto") else "desligada. Só troco de conta quando você pedir.")]
    botoes = [usar_bts[i:i + 2] for i in range(0, len(usar_bts), 2)]
    botoes += [[N.b("🔄 Ler o uso", "ccl:ler"), N.b("Troca: " + ("desligar" if d.get("auto") else "ligar"), "ccl:auto")],
               [N.b("🔒 Administração", "aj:admin")]]
    markup = {"inline_keyboard": botoes}
    texto = "\n".join(linhas)
    if msg_id:
        N.editar(msg_id, texto, html=True, botoes=markup)
    else:
        N.enviar(texto, html=True, botoes=markup)


def ler_todas(msg_id=None):
    """Lê o uso de todas as contas numa thread (uma chamada mínima por conta) e mostra o quadro: edita msg_id ou
    manda um novo ao administrador. False se já há uma leitura em curso."""
    if not LENDO.acquire(blocking=False):        # dois pedidos seguidos: uma leitura só
        return False

    def _todas():
        try:
            for p in ler()["perfis"]:
                ler_uso(p["id"])
            N.ATUAL.chat = N.CHAT_ID
            tela(msg_id)
        except Exception as e:
            N.evento("erro", onde="contas_claude.ler_todas", erro=repr(e)[:200])
        finally:
            LENDO.release()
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
    elif acao == "auto":
        with TRAVA:
            d = ler(criar=True)
            d["auto"] = not d.get("auto", True)
            _gravar(d)
    elif acao == "ler":
        if not ler_todas(msg_id):
            N.enviar("⏳ Já estou lendo o uso das contas.")
        return
    tela(msg_id)
