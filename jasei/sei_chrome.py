"""jasei/sei_chrome.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
from contextlib import contextmanager
import functools
import hashlib
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401
import jasei.redacao as RD  # noqa: E402,F401


def chrome_na_porta():
    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=3).read()
        return True
    except Exception:
        return False


def reabrir_chrome_fechado(modo="", *, vaga_reservada=False):
    """Chrome do SEI sumiu da porta 9222 (fechado, travou ou a janela não abriu): reabre no modo pedido
    (ou no guardado) e entra no SEI de novo. Devolve True se a porta voltou."""
    if chrome_na_porta() or not (N.BASE / "abrir_chrome_sei.sh").exists():
        return chrome_na_porta()
    ok = _reabrir_sem_login(modo)
    if ok and tem_credencial():
        entrar_no_sei(avisar=False, vaga_reservada=vaga_reservada)
    return ok


def _reabrir_sem_login(modo):
    try:
        subprocess.run(["bash", str(N.BASE / "abrir_chrome_sei.sh")] + ([modo] if modo else []), capture_output=True,
                       timeout=90, close_fds=True, env={**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")})
    except Exception:
        pass
    ok = chrome_na_porta()
    N.evento("chrome", modo=modo or modo_chrome(), ok=ok, reaberto=True)
    return ok


ARQ_MODO_CHROME = N.BASE / ".modo_chrome"
ROTULO_MODO = {"oculto": "em segundo plano", "visivel": "visível"}


def modo_chrome():
    try:
        m = ARQ_MODO_CHROME.read_text(encoding="utf-8").strip()
        return m if m in ROTULO_MODO else "oculto"
    except Exception:
        return "oculto"


@contextmanager
def _reservar_chrome():
    import fcntl
    try:
        arquivo = open(N.BASE / ".sei_caixa.lock", "a")
    except OSError as erro:
        N.evento("erro", onde="trava do navegador", erro=repr(erro)[:300])
        yield False
        return
    with arquivo:
        try:
            fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def chrome_em_uso():
    with _reservar_chrome() as livre:
        return not livre


def trocar_modo_chrome(modo, msg_id=None):
    """Fecha o Chrome da automação e reabre no modo pedido; depois entra no SEI com a credencial."""
    # 2026-12-06.3 (dono): o resultado da troca volta ao Sistema.
    voltar = [N.b("◀️ Sistema", "aj:sistema"), N.b("🏠 Início", "aj:inicio")]
    if N.tarefa.ocupada() and N.tarefa.chrome:
        N.enviar(f"⏳ {N.MSG_NAVEGADOR_OCUPADO} Troque o modo quando ela terminar ({N.tarefa.nome}).")
        return
    if RT.FUNDO.get("proc"):                      # a profunda de fundo também usa o Chrome (DWG) e não marca a tarefa
        N.enviar(f"⏳ {N.MSG_NAVEGADOR_OCUPADO} Uma análise detalhada automática pode estar usando o navegador. Troque o modo quando ela terminar.")
        return
    with _reservar_chrome() as livre:
        if not livre:                        # leitura de desenhos antes da análise aprofundada: não marca a tarefa
            N.enviar(f"⏳ {N.MSG_NAVEGADOR_OCUPADO} Troque o modo em alguns minutos.")
            return
        script = N.BASE / "abrir_chrome_sei.sh"
        if not script.exists():
            N.enviar("❌ Falta o arquivo que abre o navegador do SEI (abrir_chrome_sei.sh). Reinstale o pacote.")
            return
        N.enviar(f"🔄 Reabrindo o navegador do SEI "
               f"{'em segundo plano (sem janela)' if modo == 'oculto' else 'em janela normal'}…")
        import os
        env = {**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")}
        try:
            r = subprocess.run(["bash", str(script), modo], capture_output=True, text=True, timeout=90, close_fds=True, env=env)
            saida = (r.stdout or r.stderr).strip()
            ok = r.returncode == 0
        except Exception as e:
            saida, ok = f"não consegui reabrir: {e}", False
        fechou = False
        if ok and modo == "visivel":
            time.sleep(8)
            if not chrome_na_porta():
                fechou = True
                N.evento("chrome", modo=modo, ok=False, fechou_sozinho=True)
                ok = _reabrir_sem_login("oculto")
    # 2026-12-22 (auditoria): o login também precisa da trava do navegador.
    if fechou:
        if not ok:
            N.enviar("⚠️ A janela fechou e não consegui reabrir o navegador em segundo plano. Tente de novo em alguns minutos.",
                     botoes={"inline_keyboard": [voltar]})
            return False
        if tem_credencial():
            entrar_no_sei(avisar=False)
        N.enviar("⚠️ A janela do navegador do SEI abriu e fechou sozinha. No computador do Já SEI!, a janela visível precisa de "
               "monitor ligado e da área de trabalho aberta: confira e toque de novo. Reabri o navegador em segundo plano.", html=True,
               botoes={"inline_keyboard": [voltar]})
        return False
    N.evento("chrome", modo=modo, ok=ok)
    entrou = ok and tem_credencial() and entrar_no_sei(avisar=False)
    N.enviar(f"{'✅' if ok else '⚠️'} {saida}\n" + ("🔑 Entrei no SEI de novo com a senha guardada." if entrou else
                              "🔑 Faça o login no SEI no computador do Já SEI! ou toque em 🔑 Entrar no SEI." if ok else ""),
           botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status")],
                                       voltar]})
    if ok and msg_id:
        # 2026-12-06.1 (dono): renderiza o botão a partir do modo salvo após a troca.
        B.MN.mostrar_menu("sistema", msg_id)
    return ok


def abrir_chrome():
    """Abre o Chrome da automação no computador do Já SEI! (o login no SEI continua sendo seu)."""
    script = N.BASE / "abrir_chrome_sei.sh"
    if not script.exists():
        N.enviar("❌ Falta o arquivo que abre o navegador do SEI (abrir_chrome_sei.sh). Reinstale o pacote.")
        return
    if RT.FUNDO.get("proc") and chrome_na_porta():  # não reinicia um Chrome vivo sob a profunda de fundo
        N.enviar("✅ O navegador do SEI já está aberto (em uso por uma análise detalhada automática).")
        return
    N.enviar(f"🔑 Abrindo o navegador do SEI ({ROTULO_MODO[modo_chrome()]})…")
    import os
    env = {**os.environ, "DISPLAY": os.environ.get("DISPLAY", ":0")}
    try:
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=45, env=env)
        saida = (r.stdout or r.stderr).strip()
    except Exception as e:
        saida = f"não consegui abrir: {e}"
    N.enviar(f"{saida}\n🔑 Se a senha estiver guardada, toque em 🔑 Entrar no SEI; senão, faça o login na tela do aparelho.",
           botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status"), N.b("🏠 Início", "aj:inicio")]]})


SESSAO = {"ultima": "", "codigo": None, "ts": 0.0, "motivo": ""}       # última conferência automática da sessão do SEI


def explicar_coleta(codigo, ultimas):
    """Mensagem e botões (só para o administrador) para os erros do sei_caixa/sei_preparar."""
    if codigo == 8:
        return "Não consegui confirmar a unidade no SEI. Tente novamente em alguns minutos.", []
    texto = "\n".join(ultimas or [])
    if codigo == 4 or "CHROME_FECHADO" in texto or "9222" in texto:
        return ("❌ <b>O navegador do SEI está fechado.</b> Toque em 🔑 Abrir o navegador para reabri-lo.",
                [N.b("🔑 Abrir o navegador", "go:chrome")])
    if codigo in (2, 3) or "SEM_SESSAO" in texto or "login" in texto.lower():
        return ("🔑 <b>O login no SEI caiu.</b> Toque em 🔑 Entrar no SEI para entrar de novo com a senha guardada.",
                [N.b("🔑 Entrar no SEI", "go:entrar")])
    if codigo == 6:
        return "⏳ " + N.MSG_NAVEGADOR_OCUPADO + " Peça de novo em alguns minutos.", []
    if codigo == 7 or "SEM ACESSO" in texto:
        return (f"🔒 <b>Sem acesso à caixa {sei_unidades.ativa()} no SEI.</b> O login usado pelo Já SEI! ainda não "
                "tem essa unidade. Peça a liberação ao responsável pelo SEI na SEINFRA.", [])
    return "", []


def avisar_erro_admin(codigo, ultimas):
    """Manda ao administrador a explicação com o botão que resolve (abrir Chrome, entrar no SEI)."""
    texto, botoes = explicar_coleta(codigo, ultimas)
    if texto and (botoes or codigo == 6) and not N.tarefa_interrompida():
        N.enviar(texto, html=True, chat=N.CHAT_ID, botoes={"inline_keyboard": [botoes]} if botoes else None)


def tem_credencial():
    try:
        from sei_credencial import ler
        return bool(ler())
    except Exception:
        return False


LOGIN = {"falhas": 0, "avisou": False, "recusada": False}   # M-20261107-2: login automático com registro e aviso
LOGIN_AVISAR_APOS = 2
LOGIN_TENTATIVAS_OCUPADO, LOGIN_ESPERA_OCUPADO_S = 3, 20


def entrar_no_sei(avisar=True, *, vaga_reservada=False, _tentativa=0):
    """Login com a credencial guardada (sem tarefa em andamento). Devolve True se entrou.
    Cada tentativa vira evento("login", ok, motivo). Depois de LOGIN_AVISAR_APOS falhas seguidas o administrador é
    avisado (a qualquer hora); com a credencial recusada pelo SEI, o login automático para até alguém entrar."""
    if not tem_credencial() or N.KILL["ativo"]:    # 🛑 Finalizar tudo: nem login automático
        return False
    if N.tarefa.ocupada() and not vaga_reservada:
        N.evento("login", ok=False, motivo=f"não tentou: tarefa em andamento ({N.tarefa.nome})"[:200])
        return False
    if LOGIN["recusada"] and not avisar:
        N.evento("login", ok=False, motivo="não tentou: o SEI recusou a credencial; aguardando login manual")
        return False
    try:
        cmd = [N.PY, "sei_preparar.py", "entrar"]
        if vaga_reservada:
            with N.tarefa.trava:
                if N.KILL["ativo"] or N.tarefa.parar or N.tarefa.proc is not None:
                    return False
                p_ = N.tarefa.proc = subprocess.Popen(cmd, cwd=N.BASE, stdout=subprocess.PIPE,
                                                       stderr=subprocess.STDOUT, text=True)
            try:
                stdout, stderr = p_.communicate(timeout=120)
            except subprocess.TimeoutExpired:
                p_.kill()
                p_.communicate()
                raise
            finally:
                with N.tarefa.trava:
                    N.tarefa.proc = None
            if N.tarefa.parar or N.KILL["ativo"]:
                return False
        else:
            p_ = subprocess.run(cmd, cwd=N.BASE, capture_output=True, text=True, timeout=120)
            stdout, stderr = getattr(p_, "stdout", ""), getattr(p_, "stderr", "")
        if p_.returncode == 6:                   # Chrome ocupado: o _preparar.json que existe é de outra execução
            N.evento("login", ok=False, motivo="não tentou: Chrome ocupado por outra execução")
            if _tentativa < LOGIN_TENTATIVAS_OCUPADO - 1:   # 2026-12-08 (dono): depois do reinício o ping ocupava o Chrome
                time.sleep(LOGIN_ESPERA_OCUPADO_S)
                return entrar_no_sei(avisar, vaga_reservada=vaga_reservada, _tentativa=_tentativa + 1)
            return False
        try:
            res = json.loads((sei_unidades.raiz(sei_unidades.PADRAO) / "envios" / "_preparar.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            res = {}
        if not isinstance(res, dict) or res.get("acao") != "entrar":
            res = {}
        linhas = ((stderr or "") + "\n" + (stdout or "")).strip().splitlines()
        if p_.returncode != 0:
            if res.get("ok") and linhas:
                res["mensagem"] = linhas[-1]
            res["ok"] = False
        if not res.get("mensagem"):
            res["mensagem"] = linhas[-1] if linhas else f"o login terminou com código {p_.returncode}"
    except Exception as e:
        res = {"ok": False, "mensagem": f"não consegui rodar o login ({e})"}
    ok, motivo = bool(res.get("ok")), str(res.get("mensagem", ""))[:200]
    N.evento("login", ok=ok, motivo=motivo, automatico=not avisar)
    if ok:
        if LOGIN["avisou"] and not avisar:
            N.enviar("🔑 Entrei de novo no SEI sozinho. " + motivo, chat=N.CHAT_ID)
        LOGIN.update(falhas=0, avisou=False, recusada=False)
    else:
        LOGIN["falhas"] += 1
        LOGIN["recusada"] = bool(re.search(r"recusou|inválid|incorret|senha", motivo, re.I))
        if not avisar and not LOGIN["avisou"] and (LOGIN["falhas"] >= LOGIN_AVISAR_APOS or LOGIN["recusada"]):
            LOGIN["avisou"] = True
            N.enviar(f"⚠️ <b>Não consigo entrar no SEI sozinho</b> ({N.plural(LOGIN['falhas'], 'tentativa')}): {N.h_(motivo)}"
                   + ("\nO SEI recusou a senha guardada. Parei de tentar para não bloquear a conta: entre pelo "
                      "navegador do SEI ou atualize a senha guardada." if LOGIN["recusada"] else
                      "\nContinuo tentando, porque a rotina da noite precisa do login."),
                   chat=N.CHAT_ID, html=True, botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status")]]})
    if avisar:
        N.enviar(("🔑 " if ok else "⚠️ ") + motivo, chat=N.CHAT_ID,
               botoes={"inline_keyboard": [[N.b("⏳ Situação", "go:status"), N.b("🏠 Início", "aj:inicio")]]})
    return ok


def coletar_processo(numero, painel, de=0.0, ate=1.0, mostrar=True):
    """sei_caixa.py de um processo só, dentro da tarefa atual (bloqueia). Devolve o código de saída."""
    if N.KILL["ativo"]:                            # 🛑 Finalizar tudo: nada de SEI, nem pedido
        return -1
    try:
        proc = subprocess.Popen([N.PY, "sei_caixa.py", numero], cwd=N.BASE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, bufsize=1,
                                env={**N.env_unidade(), "PYTHONUNBUFFERED": "1"})
    except Exception as e:
        print(f"(coleta de {numero}: {e})")
        return -1
    with N.acompanhar_subprocesso(proc):
        painel.atualizar(de, etapa=f"Lendo o processo {numero} no SEI…" if mostrar else "Lendo o processo no SEI…",
                         detalhe="andamentos e documentos", forcar=True)   # mostrar=False: acesso ainda não conferido (agy A23)
        for linha in proc.stdout:
            linha = linha.rstrip()
            print(linha)
            if mostrar and linha.strip() and not linha.startswith("["):
                painel.atualizar(detalhe=linha.strip()[:80])
        codigo = proc.wait()
    painel.atualizar(ate, forcar=True)
    return codigo


def sessao_para_tarefa():
    """Confere a sessão do SEI antes de uma tarefa no Chrome; entra sozinho se a sessão caiu. 0 = ok."""
    sessao = N.verificar_sessao()
    if sessao in (2, 3) and tem_credencial():
        sessao = 0 if entrar_no_sei(avisar=False) else sessao
    return sessao


def restricoes_do_processo(numero):
    """Linhas curtas com o que limita o processo: documentos sem acesso, sem assinatura, sigiloso."""
    r = DC.sei_docs("listar", numero)
    if "erro" in r:
        return []
    docs = r["documentos"]
    sem_acesso = [x for x in docs if x["via"] == "indisponivel"]
    sem_assinatura = [x for x in docs if x.get("assinado") is False and x["via"] != "indisponivel"]
    linhas = []
    if docs and len(sem_acesso) == len(docs):
        linhas.append(("🔒 O único documento do processo não está acessível para a unidade (sigiloso ou restrito)" if len(docs) == 1 else f"🔒 Nenhum dos {len(docs)} documentos está acessível para a unidade (sigiloso ou restrito)"))
    elif sem_acesso:
        linhas.append(f"🔒 {N.plural(len(sem_acesso), 'documento')} sem acesso: " + N.esc(", ".join(x["nome"] for x in sem_acesso[:3]))
                      + (" …" if len(sem_acesso) > 3 else ""))
    if sem_assinatura:
        linhas.append(f"✍️ {N.plural(len(sem_assinatura), 'documento')} sem assinatura: "
                      + N.esc(", ".join(x["nome"] for x in sem_assinatura[:3])) + (" …" if len(sem_assinatura) > 3 else ""))
    return linhas


def perguntar_analise_achado(numero):
    d = so_digitos(numero)
    pasta = AN.pasta_do_processo(numero)
    ja = (pasta / "analise.json").exists() if pasta else False
    N.enviar(f"🧠 <b>Analisar o processo {numero}?</b>" + (" <i>(já há uma análise anterior)</i>" if ja else "")
           + "\n🧠 <b>Análise geral</b>: lê o processo e sugere a resposta (2 a 6 min)."
           "\n🔬 <b>Análise detalhada</b>: lê todos os documentos e confere cada ponto nas normas (5 a 15 min"
           + ("; usa mais do limite da conta escolhida" if US.nivel_de(N.chat_atual()) == "admin" else "") + ").",
           html=True, botoes=CM._filtrar([[N.b("🧠 Análise geral", f"anl:{d}"), N.b("🔬 Análise detalhada", f"am:{d}")],
                                       [N.b("▶️ Agora não", f"sa:{d}")]]))


@FP.pesado("busca no SEI", processo=lambda numero, documento=False: numero, botao="ps:")
def procurar_no_sei(numero, documento=False):
    """Número que não está na base local: Pesquisa Rápida no SEI (só leitura), varredura do processo achado,
    documentos com download e a pergunta da análise (padrão, profunda ou nenhuma)."""
    rotulo = f"documento SEI {numero}" if documento else f"processo {numero}"
    sessao = sessao_para_tarefa()
    if sessao != 0:
        N.enviar(f"⚠️ Não procurei no SEI: o SEI não está pronto ({N.DESCR_SESSAO.get(sessao, sessao)}). Toque em "
               "🔑 Entrar no SEI e depois em 🔄 Tentar de novo.",
               botoes=CM._filtrar([[N.b("🔑 Entrar no SEI", "go:entrar"), N.b("🔄 Tentar de novo", f"ps:{so_digitos(numero)}")]]))
        return
    painel = N.Painel(f"Procurando o {rotulo} no SEI", "🔎")
    painel.atualizar(0.0, etapa="Procurando na Pesquisa Rápida do SEI…", detalhe="só leitura: nada é criado nem enviado", forcar=True)
    if not N.tarefa.ocupar(f"busca do {rotulo} no SEI", painel, True):
        # 2026-12-05.10 (dono): encerra o painel sem vaga.
        painel.concluir(N.msg_ocupado(), "⏳")
        return
    achado = {}

    def alvo():
        try:
            r = PN.rodar_preparar(["localizar", numero], painel, 0.0, 0.15)
            if not r.get("ok"):
                painel.concluir(N.esc(r.get("mensagem") or "A busca não terminou."), "⚠️")
                return
            if not r.get("achou"):
                restrito = r.get("situacao") == "restrito"
                painel.concluir(("<b>Restrito</b>: " if restrito else "<b>Não encontrado</b>: ") + N.esc(r["mensagem"])
                                + ("" if restrito else "\nConfira o número; documento cancelado ou de processo sigiloso "
                                   "também não aparece na Pesquisa Rápida."), "🔒" if restrito else "❔")
                return
            processo, doc = r["processo"], r.get("documento") or {}
            painel.atualizar(0.2, etapa="Encontrado no SEI. Conferindo o acesso e lendo o processo…", forcar=True)
            codigo = coletar_processo(processo, painel, 0.2, 1.0, mostrar=False)   # nome só depois do acesso (agy A23)
            if codigo != 0:
                painel.concluir("A leitura do SEI terminou antes de confirmar o acesso. Tente de novo.", "⚠️")
                return
            if not US.pode_ver_processo(N.chat_atual(), processo):   # restrito de outra unidade: nem o nome do documento
                painel.concluir(N.esc(US.NEGADO_RESTRITO.removeprefix("🔒 ")), "🔒")
                return
            achado.update(processo=processo, doc=doc)
            painel.concluir(f"Encontrado no SEI: processo <b>{N.esc(processo)}</b>"
                            + (f", onde está o documento <b>{N.esc(doc.get('nome') or numero)}</b>" if doc else "")
                            + ". Li o processo. O cartão e os documentos vêm a seguir.", "✅")
        finally:
            N.tarefa.liberar()
            N.tarefa.chrome = False
        if achado:
            mostrar_achado(achado["processo"], achado["doc"])

    N.em_thread(alvo, _entregar_tarefa=True)


def _documento_exato(processo, numsei):
    if not numsei:
        return None
    resposta = DC.sei_docs("procurar", processo, str(numsei))
    if "erro" in resposta:
        return None
    exatos = [x for x in resposta.get("achados") or [] if x.get("numsei") == str(numsei)]
    return exatos[0] if len(exatos) == 1 else None


def mostrar_achado(processo, doc):
    """Depois da busca no SEI: cartão, restrições, o documento procurado, a lista com download e a análise."""
    if not US.pode_ver_processo(N.chat_atual(), processo):   # a coleta acabou de gravar acesso_restrito
        N.enviar(US.NEGADO_RESTRITO)
        return
    pasta = AN.pasta_do_processo(processo)
    dados = {}
    try:
        dados = json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if pasta else {}
    except Exception:
        pass
    if not dados.get("andamentos"):
        N.enviar(f"🔒 Encontrei o processo <b>{processo}</b> no SEI, mas não consegui ler os andamentos: em geral, "
               "o processo é <b>sigiloso</b> ou restrito a outra unidade.\nConfira seu acesso no SEI.", html=True)
        return
    CM.enviar_cartao(processo, buscar_no_sei=False)
    restricoes = restricoes_do_processo(processo)
    d = so_digitos(processo)
    if doc:
        x = _documento_exato(processo, doc.get("numero_sei"))
        if not x:
            N.enviar(f"⚠️ O documento <b>{N.esc(doc.get('numero_sei', ''))}</b> está no processo <b>{processo}</b>, mas não "
                   "consegui identificá-lo na leitura. Confira o documento no SEI.", html=True)
        else:
            if x["via"] == "indisponivel":
                N.enviar(f"🔒 <b>{N.esc(x['nome'])}</b>: {N.esc(x['motivo'] or 'sem acesso')}.", html=True)
            elif x.get("assinado") is False:
                N.enviar(f"✍️ <b>{N.esc(x['nome'])}</b> ainda <b>não tem assinatura</b>.", html=True)
            DC.cmd_documento(d, x["ordem"])
    if restricoes:
        N.enviar("⚠️ <b>Restrições no processo</b>\n" + "\n".join(restricoes), html=True)
    DC.cmd_docs(f"/docs {processo}")
    perguntar_analise_achado(processo)


def _despacho_da_reprovacao(digitos, mid, m):
    """2026-12-29.7 (dono): a AT de correções já criada pede o despacho mesmo se a releitura do processo falhou
    (o número da AT está na minuta; o e-mail, nos documentos já lidos)."""
    if m.get("modelo_id") == "at_correcoes" and not m.get("despacho_saida"):
        N.em_thread(RT.depois_da_tarefa, RD.abrir_despacho_de_saida, digitos, mid)


@FP.pesado("atualização do processo", processo=lambda digitos, mid: digitos, admin=True)
def depois_de_criar(digitos, mid):
    """Documento criado no SEI: varre o processo (o documento entra na base do robô) e oferece baixar
    para conferir, assinar e uma análise rápida."""
    m = RD.ler_minuta(mid) or {}
    numero = N.modulo_resumo().formatar_numero(digitos)
    painel = N.Painel(f"Atualizando o processo {numero}", "🔄")
    if not N.tarefa.ocupar(f"atualização de {numero}", painel, True):
        # 2026-12-05.10 (dono): encerra o painel sem vaga.
        painel.concluir(N.msg_ocupado(), "⏳")
        _despacho_da_reprovacao(digitos, mid, m)
        return
    try:
        codigo = coletar_processo(numero, painel)
        painel.concluir("Li o processo de novo: o documento novo já aparece aqui." if codigo == 0 else
                        "A leitura do processo terminou com problema; confira o documento no SEI.",
                        "✅" if codigo == 0 else "⚠️")
    except Exception:
        _despacho_da_reprovacao(digitos, mid, m)
        raise
    finally:
        N.tarefa.liberar()
    if codigo != 0:
        N.enviar(f"{AN.FALHA_LEITURA_SEI} O documento criado pode ser baixado e assinado pelo SEI."
                 + CM.detalhe_erro(f"Processo {numero}: código {codigo}"), html=True,
                 botoes=CM._filtrar([[N.b("🔄 Atualizar SEI", f"var:{digitos}")],
                                     [N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")]]))
        _despacho_da_reprovacao(digitos, mid, m)
        return
    numsei = m.get("numero_sei", "")
    if not US.pode_ver_processo(N.chat_atual(), numero):
        N.enviar(US.NEGADO_RESTRITO)
        return
    x = _documento_exato(numero, numsei)
    nome = m.get("documento_sei") or m.get("tipo", "Documento")
    linhas = []
    if x:
        linhas.append([N.b("📎 Baixar", f"dl:{digitos}:{x['ordem']}")]
                      + ([N.b("✍️ Assinar", f"sg:{digitos}:{numsei}")] if US.pode_assinar(N.chat_atual()) else []))
    linhas += [[N.b("🧠 Análise rápida", f"ar:{digitos}"), N.b("▶️ Sem análise", f"sa:{digitos}")],
               [N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")]]
    N.enviar(f"📄 <b>{N.esc(nome)}</b>\n\n{N.identificacao_processo(numero)}\n"
           + ("" if x else "\n⚠️ <i>Não encontrei o documento na leitura do processo; baixe e assine pelo SEI.</i>\n")
           + "\n🧠 <b>Análise rápida</b>: atualizo a análise só com o que mudou (o documento novo), sem reler "
             "o processo inteiro. Quer?", html=True, botoes=CM._filtrar(linhas))
    # 2026-12-08.6 (dono): prepara o despacho após oferecer baixar e assinar a peça.
    if m.get("modelo_id") in RD.MODELOS_DESPACHO_SAIDA and not m.get("despacho_saida"):
        N.em_thread(RT.depois_da_tarefa, RD.abrir_despacho_de_saida, digitos, mid)


def analise_rapida(digitos):
    numero = N.modulo_resumo().formatar_numero(digitos)
    AN.tarefa_claude(f"Análise rápida de {numero}", "🧠", numero, "atualizar-analise.md", "analise.json",
                  lambda: CM.enviar_resumo(numero), "só o que mudou desde a última análise; 1 a 3 min", manual=True)


def abrir_documento_sei(numsei, msg_id=None):
    """Número SEI de documento digitado no chat (ex.: 11655647): abre o cartão do documento."""
    import html as _html
    try:
        achados = N.modulo_resumo().achar_documento_sei(numsei)
    except Exception as e:
        N.enviar(f"⚠️ Não consegui procurar o documento. Tente de novo; se repetir, avise o administrador. ({e})")
        return
    if achados:
        visiveis = [a for a in achados if US.pode_ver_processo(N.chat_atual(), a["digitos"])]
        if not visiveis:
            N.enviar(US.NEGADO_RESTRITO)
            return
        achados = visiveis
    if not achados:
        if US.permitido(US.nivel_de(N.chat_atual()), botao="ps:"):
            N.enviar(f"🔎 Ainda não li o documento SEI <b>{numsei}</b>. Vou procurar no SEI.", html=True)
            procurar_no_sei(numsei, documento=True)
        else:
            N.enviar(f"🔎 Não encontrei o documento SEI <b>{numsei}</b> nos processos já lidos.\nConfira o número ou procure o documento no SEI.", html=True)
        return
    if len(achados) == 1:
        a = achados[0]
        DC.cmd_documento(a["digitos"], a["ordem"], msg_id)
        return
    bts = [N.b(f"{a['numero']} · {a['nome'][:28]}", f"dk:{a['digitos']}:{a['ordem']}") for a in achados[:8]]
    N.enviar(f"📎 O documento <b>{numsei}</b> aparece em {len(achados)} processos:", html=True,
           botoes={"inline_keyboard": [[x] for x in bts] +
                   [[N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]})
    del _html


SESSAO_AVISAR_APOS = 3          # conferências seguidas sem sessão (de MANTER_SESSAO_MIN em MANTER_SESSAO_MIN) antes de avisar
SESSAO_AVISO_DE, SESSAO_AVISO_ATE = "07:00", "22:00"   # de madrugada o SEI às vezes não responde: só tenta de novo


def recuperar_sessao(codigo):
    """Tenta voltar à sessão sem incomodar ninguém: Chrome fechado (4) ou travado (5) → reabre (e entra);
    sessão caída (2) ou sem aba (3) → entra com a credencial. Devolve o código da nova conferência."""
    if codigo in (4, 5):
        if codigo == 5 or not reabrir_chrome_fechado():
            return codigo
    elif codigo in (2, 3) and N.ENTRAR_SOZINHO and tem_credencial():
        entrar_no_sei(avisar=False)
    else:
        return codigo
    return N.verificar_sessao()


def laco_sessao():
    """Conferência da sessão do SEI a cada MANTER_SESSAO_MIN, fora do laço do Telegram (o ping abre o Python e o
    Playwright: no Raspberry leva vários segundos e, antes, segurava as respostas).
    21/10/2026: a sessão caía a cada reinício do robô (o Chrome morria junto com o serviço) e cada queda virava um
    pedido de login, além de um "🔐 sessão já estava ativa" a cada 20 min nas madrugadas em que o SEI não responde.
    Agora o robô reabre o Chrome e entra sozinho, calado; só avisa se a sessão continuar fora depois de
    SESSAO_AVISAR_APOS conferências seguidas, dentro do horário de aviso, e uma vez só (com aviso de volta)."""
    falhas, avisou = 0, False
    time.sleep(120)
    while True:
        try:
            chrome_livre = not N.tarefa.ocupada() or not N.tarefa.chrome
            if N.MANTER_SESSAO_MIN and chrome_livre and not N.KILL["ativo"]:   # travado: nem o ping abre o SEI
                codigo_ping = N.verificar_sessao()
                SESSAO["ultima"], SESSAO["codigo"], SESSAO["ts"] = datetime.now().strftime("%d/%m %H:%M"), codigo_ping, time.time()
                N.evento("sessao", codigo=codigo_ping, durante=N.tarefa.nome or "", motivo=SESSAO.get("motivo", ""))
                if codigo_ping not in (0, 6):
                    novo = recuperar_sessao(codigo_ping)
                    if novo != codigo_ping or novo == 0:
                        N.evento("sessao", codigo=novo, durante="recuperação", antes=codigo_ping,
                               motivo=SESSAO.get("motivo", ""))
                    codigo_ping = novo
                    SESSAO["codigo"], SESSAO["ts"] = codigo_ping, time.time()
                if codigo_ping == 0:
                    if avisou:
                        N.enviar("✅ O login no SEI voltou.", chat=N.CHAT_ID)
                    falhas, avisou = 0, False
                elif codigo_ping != 6:
                    falhas += 1
                    agora = datetime.now().time()
                    if (falhas >= SESSAO_AVISAR_APOS and not avisou
                            and N._hm(SESSAO_AVISO_DE) <= agora < N._hm(SESSAO_AVISO_ATE)):
                        avisou = True
                        N.ATUAL.chat = N.CHAT_ID
                        N.enviar(f"⚠️ O login no SEI caiu há cerca de {falhas * N.MANTER_SESSAO_MIN} min "
                               f"({falhas} verificações seguidas): {N.DESCR_SESSAO.get(codigo_ping, codigo_ping)}"
                               + (f" — {SESSAO['motivo']}" if SESSAO.get("motivo") else "")
                               + ". Já tentei reabrir o navegador do SEI e entrar com a credencial. Toque em "
                               "🔑 Entrar no SEI ou faça o login na tela do computador onde o Já SEI! roda.",
                               chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar")]]})
        except Exception as e:
            N.evento("erro", onde="laco_sessao", erro=repr(e)[:300])
        time.sleep(max(N.MANTER_SESSAO_MIN, 1) * 60)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.documentos as DC  # noqa: E402
import jasei.comandos as CM  # noqa: E402
