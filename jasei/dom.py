"""jasei/dom.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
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

from sei_arquivo import gravar_atomico
import jasei.nucleo as N  # noqa: E402,F401
import jasei.avisos_norma as AV
from jasei import antigravity as AG
from jasei.dom_medicao import comparar_marcas, relatorio_md
from jasei.ia import piloto, saude


PASTA_DOM_CLAUDE = Path.home() / ".cache" / "sei_dom_claude"   # fora de ~/sei_coleta: o CLAUDE.md do SEI não entra
DOM_SEM_FERRAMENTAS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep", "WebFetch", "WebSearch", "NotebookEdit", "Task"]
DOM_MODELOS_TESTE = ("haiku", "sonnet", "opus", "sol", "neon")
DOM = {"ativo": False, "parar": False, "proc": None, "fila": [], "trava": threading.Lock(), "atual": "",
       "ultima_busca": "", "ultima_retomada": 0.0}
DOM_FOCO = {}                    # chat → dia (aaaa-mm-dd) da edição em uso na tela do Diário
DOM_REF = {}                     # id curto → pedido ou termo (os botões só levam 64 bytes)
_DOM_MOD = {"mod": None, "mtime": 0.0}


def modulo_dom():
    """sei_dom.py, recarregado só quando o arquivo muda (versão nova instalada sem reiniciar o robô)."""
    import sei_dom
    try:
        mtime = Path(sei_dom.__file__).stat().st_mtime
    except Exception:
        mtime = 0.0
    if _DOM_MOD["mod"] is None:
        _DOM_MOD.update(mod=sei_dom, mtime=mtime)
    elif mtime and mtime != _DOM_MOD["mtime"]:
        _DOM_MOD.update(mod=N._recarregar(_DOM_MOD["mod"]), mtime=mtime)
    return _DOM_MOD["mod"]


def dom_ref(valor):
    chave = hashlib_curto(json.dumps(valor, ensure_ascii=False, sort_keys=True))
    DOM_REF[chave] = valor
    return chave


def hashlib_curto(t):
    import hashlib
    return hashlib.sha1(t.encode()).hexdigest()[:10]


def dom_pode_ler(chat=None):
    return US.permitido(US.nivel_de(chat or N.chat_atual()), comando="/varrer")


def dom_claude(instrucao, texto, modelo=None, acum=None, *, chat=None, com_modelo=False):
    """Executa uma chamada do Diário e, se solicitado, informa o modelo usado em caso de sucesso."""
    if DOM["parar"] or N.KILL["ativo"]:
        return False, "parado a pedido"
    # 2026-12-09 (dono): também no teste, o modelo pedido precisa de uma oferta autorizada.
    chat = N.chat_de_ia() if chat is None else chat
    opcoes = {"restricoes": {"modelos": [modelo]}} if modelo is not None else {}
    with piloto.chamada("dom", interativo=bool(chat), **opcoes) as d:
        if not d["ok"]:
            quando = Q.quando_tentar(d.get("espera_ate"))
            aviso = f"Sem oferta autorizada para o modelo {modelo}. " if modelo is not None else ""
            return False, aviso + d["motivo"] + (f" Previsão da conta: {quando}." if quando else "")
        try:
            if d["fabricante"] == "claude":
                try:
                    with AN.usar_claude_pedido({"slot": d["conta"], "piloto": d}):
                        ok, resposta = _dom_claude(instrucao, texto, d["id_cli"], acum, chat=chat, decisao_piloto=d)
                finally:
                    AN.USO_MODELO.conta = AN.USO_MODELO.nome = ""
            else:
                ok, resposta = _dom_ag(instrucao, texto, d, fundo=chat == 0)
        except AN.EsperaIA as espera:
            return False, str(espera)
        if ok and "resultado" in d:
            d["resultado"] = "ok"
        return (ok, resposta, d["id_cli"]) if ok and com_modelo else (ok, resposta)


def _dom_ag(instrucao, texto, d, *, fundo):
    try:
        # O texto inteiro da parte vai como arquivo, pois pode ultrapassar o limite de um argumento do CLI.
        with tempfile.TemporaryDirectory(prefix="jasei-dom-") as tmp:
            parte = Path(tmp) / "diario.txt"
            parte.write_text(texto, encoding="utf-8")
            pedido = instrucao(transporte="arquivo") if callable(instrucao) else (
                instrucao + "\n" + modulo_dom().LEITURA_ARQUIVO)
            resposta, _ = AG.executar_tarefa(
                d["conta"], "", "dom", pedido,
                [(parte, parte.name)], texto_final=True, modelo_pedido=d["id_cli"], decisao_piloto=d,
                parar_extra=lambda: DOM["parar"], timeout_s=N.DOM_TIMEOUT_MIN * 60, fundo=fundo)
    except AN.EsperaIA:
        raise
    except (OSError, ValueError, AG.SlotIndisponivel) as erro:
        return False, "parado a pedido" if DOM["parar"] else str(erro)[:300]
    return (False, "parado a pedido") if DOM["parar"] else (True, resposta)


def _dom_claude(instrucao, texto, modelo, acum, *, chat, decisao_piloto):
    claude = AN.achar_claude()
    if not claude:
        return False, "o Claude não está disponível neste computador"
    PASTA_DOM_CLAUDE.mkdir(parents=True, exist_ok=True)
    if callable(instrucao):
        instrucao = instrucao(transporte="stdin")
    AN.USO_MODELO.nome = modelo
    cmd = ([claude, "-p", instrucao, "--output-format", "json", "--tools", "",
            "--disallowedTools", ",".join(DOM_SEM_FERRAMENTAS)]
           + N.CLAUDE_ENXUTO
           + (["--model", modelo] if modelo else [])
           + ["--no-session-persistence"])
    inicio = time.time()
    try:
        with N.vez_do_claude(lambda: DOM["parar"] or N.KILL["ativo"]) as livre:
            if not livre:
                return False, "Leitura interrompida."
            if DOM["parar"] or N.KILL["ativo"]:
                return False, "parado a pedido"
            motivo = piloto.validar_claude(decisao_piloto["conta"])
            if motivo:
                return False, motivo
            piloto.preparar_tentativa(decisao_piloto)
            DOM["proc"] = subprocess.Popen(cmd, cwd=PASTA_DOM_CLAUDE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True, env=AN.ambiente_claude())
            piloto.iniciar(decisao_piloto)
            try:
                saida, _ = DOM["proc"].communicate(texto, timeout=N.DOM_TIMEOUT_MIN * 60)
                codigo = DOM["proc"].returncode
            except subprocess.TimeoutExpired:
                DOM["proc"].kill()
                saida, _ = DOM["proc"].communicate()
                codigo = -1
                saida = (saida or "") + f"\npassou de {N.DOM_TIMEOUT_MIN} min e foi interrompido"
    except AN.EsperaIA:
        raise
    except Exception as e:
        return False, str(e)[:200]
    finally:
        DOM["proc"] = None
    resposta, custo = AN.resultado_claude(saida)
    saude.registrar_chamada(decisao_piloto, codigo=codigo, saida=resposta)
    lim = Q.limite_do_plano(resposta) and codigo != 0
    if acum is not None:                          # 🧪 teste de modelos: soma consumo, tokens e tempo
        tk = getattr(AN.TOKENS, "ultimo", None) or {}
        acum["consumo"] = acum.get("consumo", 0.0) + (custo or 0.0)
        acum["tokens"] = acum.get("tokens", 0) + sum(int(tk.get(k) or 0) for k in ("tk_entrada", "tk_gravado", "tk_lido", "tk_saida"))
        acum["saida"] = acum.get("saida", 0) + int(tk.get("tk_saida") or 0)
        acum["segundos"] = acum.get("segundos", 0.0) + (time.time() - inicio)
        acum["chamadas"] = acum.get("chamadas", 0) + 1
    if lim:
        decisao_piloto["resultado"] = "limite"
    Q.registrar_uso_claude(inicio, resposta, lim, custo, "dom", detalhado=True,
                           perfil=decisao_piloto["conta"])
    # 2026-12-06.8 (dono): cada parte do Diário recebe a autoria do pedido.
    N.evento("claude", finalidade="dom", chat=N.chat_de_ia() if chat is None else chat, segundos=round(time.time() - inicio), codigo=codigo, limite=lim, chamada="dom",
           consumo=custo, modelo=modelo or "", conta=getattr(AN.USO_MODELO, "conta", ""), **AN.tokens_ultimos())
    if DOM["parar"]:
        return False, "parado a pedido"
    if codigo != 0:
        if lim:
            return False, "o limite de uso do Claude acabou"
        return False, (resposta or "o Claude não respondeu").strip()[:300]
    # 2026-12-06.4 (dono): uma leitura bem-sucedida do Diário também confirma a volta.
    return True, resposta


def _consumo_leitura_guardada(ref):
    soma = {"consumo": 0.0, "tokens": 0, "saida": 0, "chamadas": 0}
    ini, fim = ref.get("inicio"), ref.get("fim")
    if not ini or not fim:
        return soma
    try:
        with (N.BASE / "logs" / "eventos.jsonl").open(encoding="utf-8") as eventos:
            for linha in eventos:
                if '"dom"' not in linha:
                    continue
                e = json.loads(linha)
                if e.get("tipo") == "claude" and e.get("chamada") == "dom" and ini <= e.get("t", "")[:16] <= fim:
                    soma["consumo"] += e.get("consumo") or 0.0
                    soma["saida"] += e.get("tk_saida") or 0
                    soma["tokens"] += sum(e.get(k) or 0 for k in ("tk_entrada", "tk_gravado", "tk_lido", "tk_saida"))
                    soma["chamadas"] += 1
    except (OSError, ValueError):
        pass
    return soma


def _resumo_consumo(acum):
    return (f"{acum.get('chamadas', 0)} chamadas · {acum.get('tokens', 0) / 1000:.0f} mil tokens · "
            f"saída {acum.get('saida', 0) / 1000:.0f} mil · consumo {acum.get('consumo', 0.0):.2f}")


def dom_teste_modelos(modelos=("haiku",), dias=None):
    """Relê edições locais para medir concordância com a leitura padrão guardada."""
    modelos = tuple(dict.fromkeys(m for m in modelos if m in DOM_MODELOS_TESTE))
    if not modelos:
        return
    with DOM["trava"]:
        ocupado = DOM["ativo"]
        if not ocupado:
            DOM.update(ativo=True, parar=False, atual=f"teste de modelos ({', '.join(modelos)})", dono=None)
    if ocupado:
        N.enviar("⏳ Há uma leitura do Diário Oficial em andamento; o teste de modelos fica para depois.", chat=N.CHAT_ID)
        return
    try:
        _dom_medir_edicoes(modulo_dom(), modelos, dias)
    finally:
        with DOM["trava"]:
            DOM.update(ativo=False, atual="", parar=False)
            seguinte = DOM["fila"].pop(0) if DOM["fila"] else None
        if seguinte:
            N.ATUAL.chat = seguinte[0]
            dom_ler(*seguinte[1:])


def _motivo_referencia_dom(dm, ref, atos, dia):
    gold = (ref or {}).get("linhas") or {}
    if not (ref and atos and atos.keys() <= gold.keys() and not (ref.get("cobertura") or {}).get("faltam")):
        return "sem leitura do Opus completa"
    if not dm.resumo_referencia_valido(ref.get("final")):
        return "resumo guardado inválido"
    modelo = dm.modelo_leitura(ref, dia)
    autores = modelo if isinstance(modelo, list) else [modelo]
    if not autores or any(not isinstance(autor, str) or not autor for autor in autores):
        return "autoria indeterminada"
    if not all(autor == "opus" or autor.startswith("claude-opus-") for autor in autores):
        nome = ", ".join(autores) if isinstance(modelo, list) else modelo.capitalize()
        return f"leitura guardada com {nome}"
    return ""


def _dom_medir_edicoes(dm, modelos, dias):
    recente = dias is None
    inicio = datetime.now()
    datas = [inicio.date() - timedelta(days=i) for i in range(21)] if recente else list(dict.fromkeys(dias))
    resultados, arquivos = [], []
    linhas = ["📊 Diário Oficial · comparação de modelos"]
    palavras = dom_palavras_todas()
    iniciou = False
    for dia in datas:
        if DOM["parar"] or N.KILL["ativo"]:
            break
        eds = dm.edicoes_locais(dia)
        if recente and not eds:
            continue
        chave = dm.chave_leitura(eds, "padrao", palavras) if eds else None
        ref = dm.ler_leitura(eds, chave) if chave else None
        atos = dm.unidades(eds)
        motivo = _motivo_referencia_dom(dm, ref, atos, dia)
        if motivo and chave:
            chave_operacional = dm.chave_leitura_operacional(chave)
            if dm.caminho_leitura(eds, chave_operacional).is_file():
                operacional = dm.ler_leitura(eds, chave_operacional)
                motivo_operacional = _motivo_referencia_dom(dm, operacional, atos, dia)
                if not motivo_operacional or ref is None:
                    ref, motivo = operacional, motivo_operacional
        if motivo:
            resultados.append({"dia": dia, "motivo": motivo})
            linhas.append(f"{dia}: {motivo}.")
            continue

        gold = ref["linhas"]
        if not iniciou:
            N.enviar(f"🧪 Teste de modelos no Diário Oficial · {', '.join(modelos)}", chat=N.CHAT_ID)
            iniciou = True
        pasta_t = dm.pasta_do_dia(dia) / "leituras_teste"
        pasta_t.mkdir(parents=True, exist_ok=True)
        linhas.append(f"\n{dia} · {dm.resumo_edicoes(eds)}")
        consumo_ref = 0.0
        if recente:
            uso_ref = _consumo_leitura_guardada(ref)
            consumo_ref = uso_ref["consumo"]
            linhas.append(f"Opus guardado: {sum(marca for marca, _ in gold.values())} atos com ★ · {_resumo_consumo(uso_ref)}")
            arq = pasta_t / "resumo_referencia.md"
            gravar_atomico(arq, ref["final"])
            arquivos.append((arq, f"📰 Resumo guardado do Diário de {dia:%d/%m} · Opus"))
        for modelo in modelos:
            if DOM["parar"] or N.KILL["ativo"]:
                break
            acum = {}
            arq = pasta_t / f"{chave}_{modelo}.json"
            try:
                res = dm.ler_completo(eds, "padrao", palavras,
                                      functools.partial(dom_claude, modelo=modelo, acum=acum, com_modelo=True),
                                      parar=lambda: DOM["parar"] or N.KILL["ativo"], refazer=True, arq=arq,
                                      transporte_dinamico=True)
            except Exception as erro:
                res = {"ok": False, "parou": f"{type(erro).__name__}: {erro}"[:300]}
            N.evento("dom", etapa="teste_modelo", modelo=modelo, dia=dia.isoformat(), ok=res["ok"], **acum)
            if not res["ok"]:
                motivo = res.get("parou") or "a leitura não terminou"
                resultados.append({"dia": dia, "modelo": modelo, "motivo": motivo})
                linhas.append(f"{modelo}: não terminou ({motivo[:200]})")
                continue
            medida = comparar_marcas(gold, res["linhas"], atos)
            resultados.append({"dia": dia, "modelo": modelo, "medida": medida,
                               "gold": gold, "linhas": res["linhas"], "atos": atos})
            linhas.append(f"{modelo}: {medida['concordancia']:.1%} de concordância · "
                          f"{len(medida['perdidas'])} ★ perdidas · {len(medida['a_mais'])} ★ a mais · "
                          f"{len(medida['pulados'])} IDs pulados · "
                          f"{len(medida['perdidas_seinfra'])} ★ perdidas da SEINFRA")
            if recente:
                perdidas, a_mais = medida["perdidas"], medida["a_mais"]
                comum = medida["estrelas_gold"] - len(perdidas)
                linhas.append(f"• ★ em comum: {comum} · só no Opus: "
                              f"{len(perdidas)} · só no {modelo.capitalize()}: {len(a_mais)}")
                linhas.extend(f"  − perdeu: {gold[uid][1][:110]}" for uid in sorted(perdidas)[:8])
                linhas.extend(f"  + a mais: {res['linhas'][uid][1][:110]}" for uid in sorted(a_mais)[:8])
                if modelo in ("haiku", "sonnet", "opus"):
                    linhas.append(f"• {_resumo_consumo(acum)} · {N.duracao(acum.get('segundos', 0))}")
                    if consumo_ref:
                        linhas.append(f"• Consumo: {acum.get('consumo', 0.0) / consumo_ref:.0%} da leitura guardada")
                arq = pasta_t / f"resumo_{modelo}.md"
                gravar_atomico(arq, res["final"])
                arquivos.append((arq, f"📰 Resumo do Diário de {dia:%d/%m} · {modelo.capitalize()}"))
        if recente:
            break

    if DOM["parar"] or N.KILL["ativo"]:
        linhas.append("🛑 Teste parado a pedido.")
    elif recente and not iniciou:
        linhas[0] = "❔ Não encontrei edição do Diário Oficial com referência válida do Opus nos últimos 21 dias."
        N.enviar("\n".join(linhas), chat=N.CHAT_ID)
        return
    pasta = dm.pasta_do_dia(inicio.date()).parent / "_medicao"
    pasta.mkdir(parents=True, exist_ok=True)
    relatorio = pasta / f"{inicio:%Y-%m-%d_%H%M}.md"
    gravar_atomico(relatorio, relatorio_md(resultados))
    N.enviar("\n".join(linhas), chat=N.CHAT_ID)
    pasta_pendentes, pendentes = None, []
    for arq, legenda in [(relatorio, "📊 Medição de modelos do Diário Oficial"), *arquivos]:
        if not R.enviar_pdf(N.CHAT_ID, arq, legenda):
            if pasta_pendentes is None:
                pasta_pendentes = Path(tempfile.mkdtemp(prefix=f"pendentes-{inicio:%Y-%m-%d_%H%M}-", dir=pasta))
            copia = pasta_pendentes / arq.name
            gravar_atomico(copia, arq.read_bytes())
            pendentes.append(f"• {copia}")
    if pendentes:
        N.enviar("⚠️ Arquivos com envio pendente no Telegram. Cópias guardadas para reenvio:\n"
                 + "\n".join(pendentes), chat=N.CHAT_ID)


def dom_foco(dm, chat=None):
    """(dia, edições) em uso na tela do Diário: o dia escolhido ou a edição mais recente guardada."""
    chat = chat or N.chat_atual()
    if DOM_FOCO.get(chat):
        d = __import__("datetime").date.fromisoformat(DOM_FOCO[chat])
        eds = dm.edicoes_locais(d)
        if eds:
            return d, eds
    return dm.ultimo_guardado()


AVISO_LEITURA_PENDENTE = "⏳ A leitura do Diário ficou para depois. Você já pode pesquisar na edição."


def dom_situacao_hoje(dm, e):
    hoje = datetime.now().date()
    if e.get("dia_ok") == hoje.isoformat():
        eds = dm.edicoes_locais(hoje)
        t = f"✅ Edição de hoje baixada ({N.esc(dm.resumo_edicoes(eds))})." if eds else "✅ Edição de hoje baixada."
        if e.get("lido_ok") == hoje.isoformat():
            t += "\n✅ Edição lida por inteiro."
        elif (e.get("auto_parou") or {}).get("dia") == hoje.isoformat():
            if US.nivel_de(N.chat_atual()) != "admin":
                return t + "\n" + AVISO_LEITURA_PENDENTE
            t = "⚠️" + t[1:] + (f" A leitura automática parou ({N.esc(dom_motivo(e['auto_parou'].get('motivo', ''))[:80])}). Tento de novo "
                                f"a cada {N.DOM_RETOMAR_MINUTOS} min; para resumir agora, toque em 🧠 Resumir edição.")
        return t
    if not N.DOM_ATIVO:
        return "🛑 A busca automática do Diário Oficial está desligada."
    if dom_dia_fixo(dm, hoje, e):
        motivo = dm.sem_diario(hoje, e.get("extras", []), e.get("com_expediente", [])) or "sábado"
        quando = "domingo" if motivo == "domingo" else "sábado" if motivo == "sábado" else f"feriado ({motivo})"
        ultima = f" Última busca às {DOM['ultima_busca']}." if DOM["ultima_busca"] else ""
        return f"📅 Hoje é {N.esc(quando)}: procuro a edição só às {' e às '.join(N.DOM_HORARIOS_FIXOS)}.{ultima}"
    ultima = f" Última busca às {DOM['ultima_busca']}." if DOM["ultima_busca"] else ""
    return f"⏳ A edição de hoje ainda não saiu. Procuro a cada {N.DOM_MINUTOS} min, até encontrar.{ultima}"


def dom_tela(msg_id=None, antes=""):
    dm = modulo_dom()
    e = dm.ler_estado()
    dia, eds = dom_foco(dm)
    admin = US.nivel_de(N.chat_atual()) == "admin"
    linhas = ([antes, ""] if antes else []) + ["📰 <b>Diário Oficial do Município de Goiânia</b>", "",
                                               dom_situacao_hoje(dm, e)]
    if eds:
        linhas.append(f"📅 <b>Edição em uso:</b> {dm.rotulo_dia(dia)} · {N.esc(dm.resumo_edicoes(eds))}")
    else:
        linhas.append("<i>Nenhuma edição baixada ainda. Toque em 📰 Atos da edição.</i>")
    if DOM["ativo"]:
        linhas.append(f"⏳ <i>Lendo agora: {N.esc(DOM['atual'])}</i>")
    u = None if admin else US.ler_usuarios()["usuarios"].get(str(N.chat_atual()))
    if admin or u is not None:
        pal = dom_palavras_de(N.chat_atual())
        linhas += ["", "📌 <b>Suas palavras monitoradas</b> <i>(" + ("padrão; " if dom_palavras_padrao(N.chat_atual()) else "")
                   + "a leitura do dia traz à parte os atos que as citam)</i>", "",
                   N.esc(" · ".join(pal)) if pal else "<i>nenhuma</i>"]
    if admin:
        n = len(destinatarios_dom())
        linhas += ["", "📰 A leitura do dia chega para você" + (f" e para {N.plural(n, 'usuário')}" if n else "") + "."]
    elif u is not None:
        linhas += ["", "📰 <b>Leitura do dia</b>: " + ("chega aqui sozinha quando a edição sai." if u.get("dom_auto")
                   else "desligada. Toque em 📥 Receber leitura para receber aqui o que importa de cada edição.")]
    linhas += ["", "🔎 <b>Pesquisar</b> procura palavras, nomes ou números na edição já baixada. Use aspas para buscar uma expressão exata.",
               "🧠 <b>Resumir edição</b> pede a leitura do dia (SEINFRA, servidores e suas palavras monitoradas).",
               "📰 Leio a edição inteira, ato por ato. No fim, mostro quantas páginas e atos foram lidos.",
               "📖 Se a leitura já estiver pronta, envio o que guardei."]
    # 2026-12-06.5 (dono): agrupa as ações do Diário e põe Início junto da sobra.
    acoes = []
    if eds:
        acoes += [N.b("🧠 Resumir edição", "dml:ler"), N.b("📋 Último resumo", "dmr:geral")]
    # 2026-12-06.6 (dono): distingue os atos do resumo da edição.
    acoes += [N.b("📰 Atos da edição", "dm:ult"), N.b("📅 Outra data", "dm:data")]
    if eds:
        acoes += [N.b("🔎 Pesquisar", "dm:busca"), N.b("📎 Baixar PDF", "dm:pdf")]
    if admin or u is not None:
        acoes.append(N.b("🏷️ Palavras", "dmp:lista"))
    if u is not None:
        acoes.append(N.b("🛑 Parar envio" if u.get("dom_auto") else "📥 Receber leitura", "dm:auto"))
    teclado = {"inline_keyboard": MN.montar_teclado(acoes, rodape=[N.b("🏠 Início", "aj:inicio")])}
    if msg_id:
        N.editar(msg_id, "\n".join(linhas), botoes=teclado)
    else:
        N.enviar("\n".join(linhas), html=True, botoes=teclado)


def dom_baixar(dia=None, msg_id=None):
    """Baixa a edição do dia (ou a mais recente) e mostra a tela com ela."""
    dm = modulo_dom()
    aviso = N.editar(msg_id, "⏳ Procurando a edição " + (f"de {dia:%d/%m/%Y}" if dia else "mais recente")
                   + " no site da Prefeitura…", botoes={"inline_keyboard": []}) if msg_id else \
        N.enviar("⏳ Procurando a edição " + (f"de {dia:%d/%m/%Y}" if dia else "mais recente") + " no site da Prefeitura…")
    try:
        if dia:
            eds = dm.baixar_dia(dia)
        else:
            dia, eds = dm.mais_recente()
    except Exception as e:
        N.evento("erro", onde="dom_baixar", erro=repr(e)[:300])
        eds = []
    if not eds:
        texto = (f"⚠️ Não encontrei edição de {dia:%d/%m/%Y}: nesse dia pode não ter saído o Diário Oficial, ou o site "
                 "da Prefeitura não respondeu. Tente outra data ou peça de novo mais tarde."
                 if dia else "⚠️ Não encontrei nenhuma edição nos últimos 12 dias. O site da Prefeitura pode estar fora "
                 "do ar; peça de novo mais tarde.")
        N.editar(aviso, texto, html=False, botoes={"inline_keyboard": [[N.b("📅 Outra data", "dm:data")],
                                                                      [N.b("◀️ Diário", "dm:tela"), N.b("🏠 Início", "aj:inicio")]]})
        return
    DOM_FOCO[N.chat_atual()] = dia.isoformat()
    dom_tela(aviso, antes=f"✅ Edição de {dm.rotulo_dia(dia)} pronta.")


def dom_pdf():
    dm = modulo_dom()
    dia, eds = dom_foco(dm)
    if not eds:
        N.enviar("Baixe uma edição primeiro: toque em 📰 Atos da edição.")
        return
    for ed in eds:
        arq = dm.arquivo_pdf(ed)
        if not arq:
            N.enviar(f"📎 O PDF da edição {dm.rotulo_edicao(ed)} já foi apagado daqui (guardo só {dm.PDF_DIAS} dias). "
                   f"Baixe pelo site: {ed['url']}")
        elif arq.stat().st_size > 50 * 1024 * 1024:
            N.enviar(f"📎 A edição {dm.rotulo_edicao(ed)} passa de 50 MB, o limite do Telegram. Baixe pelo site: {ed['url']}")
        else:
            N.enviar_arquivo(str(arq), f"📰 Diário Oficial de Goiânia – {dia:%d/%m/%Y} – {dm.rotulo_edicao(ed)}")


def dom_pesquisar(termo, todas=False, msg_id=None):
    dm = modulo_dom()
    termo = termo.strip()[:120]
    if not termo:
        MN.perguntar("dom_buscar")
        return
    if todas:
        achados, total = dm.pesquisar(termo)
        onde = f"nas edições guardadas (últimos {dm.TEXTO_DIAS} dias)"
    else:
        dia, eds = dom_foco(dm)
        if not eds:
            N.enviar("Baixe uma edição primeiro.", botoes={"inline_keyboard": [[N.b("📰 Atos da edição", "dm:ult")]]})
            return
        achados, total = dm.pesquisar(termo, edicoes=eds)
        onde = f"no Diário de {dm.rotulo_dia(dia)}"
    ref = dom_ref({"termo": termo})
    cab = [f"🔎 <b>“{N.esc(termo)}”</b> {onde}", ""]
    if total:
        itens_txt = []
        for a in achados:
            quando = f"{a['dia'][8:10]}/{a['dia'][5:7]} · " if todas else ""
            ato = " · ".join(x for x in (a["secao"], a["ato"]) if x)
            itens_txt.append(f"• <b>{quando}pág. {a['pag']}</b>" + (f" · {N.esc(ato[:110])}" if ato else "")
                             + f"\n<i>{N.esc(a['trecho'][:300])}</i>")
        k = len(itens_txt)
        while True:
            mostrando = "" if total <= k else (", mostrando a primeira" if k == 1 else f", mostrando as {k} primeiras")
            sub = f"<i>{N.plural(total, 'ocorrência')}{mostrando}</i>"
            corpo = "\n\n".join(itens_txt[:k])
            rod = f"\n\n<i>… e mais {total - k}</i>" if total > k else ""
            texto = "\n".join(cab + [sub, "", corpo]) + rod
            if len(texto) <= 3900 or k <= 1:      # um trecho só (até ~500 caracteres) sempre cabe
                break
            k -= 1
    else:
        texto = "\n".join(cab + ["<i>Não aparece" + (" em nenhuma edição guardada." if todas else " nesta edição.") + "</i>"])
    teclado = [[N.b("🔎 Buscar", "dm:busca")] + ([] if todas else [N.b("📰 Todas as edições", f"dm:bt:{ref}")])
               + [N.b("🏷️ Monitorar", f"dmp:add:{ref}")]]
    teclado.append([N.b("◀️ Diário", "dm:tela"), N.b("🏠 Início", "aj:inicio")])
    N.registrar("/dom", f"busca: {termo[:80]}")
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": teclado})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": teclado})


NOME_PEDIDO = {"padrao": "o que afeta a SEINFRA e os servidores", "geral": "resumo completo da edição"}


def dom_motivo(motivo):
    if motivo.startswith("COTA_RESERVADA:"):
        return "o limite de uso do Claude está reservado agora (" + motivo.split(":", 1)[1].strip() + ")"
    return motivo


def dom_ler(pedido, dia_iso="", automatico=False, refazer=False):
    """Leitura completa da edição, uma por vez. As outras esperam na fila."""
    with DOM["trava"]:
        if DOM["ativo"]:
            DOM["fila"].append((N.chat_atual(), pedido, dia_iso, automatico))
            if not automatico:
                N.enviar(f"⏳ Já estou lendo o Diário Oficial ({DOM['atual']}). O seu pedido é o {len(DOM['fila'])}º da fila e "
                       "começa assim que esta leitura terminar.")
            return
        DOM.update(ativo=True, parar=False, dono=None if automatico else N.chat_atual())
    saiu = False                                  # saída normal já liberou DOM["ativo"] sob a trava
    try:
        while True:
            try:
                _dom_ler(pedido, dia_iso, automatico, refazer)
            except Exception as e:
                N.evento("erro", onde="dom_ler", erro=repr(e)[:300])
                try:
                    if automatico and dia_iso:
                        dom_auto_marcar(__import__("datetime").date.fromisoformat(dia_iso), parou=f"falha interna: {e}")
                    else:
                        N.enviar(f"⚠️ A leitura do Diário Oficial falhou por um erro interno. Peça de novo; se repetir, "
                               f"avise o administrador. ({e})")
                except Exception as e2:             # Telegram fora do ar não pode deixar a leitura "ativa" para sempre
                    N.evento("erro", onde="dom_ler aviso", erro=repr(e2)[:200])
            with DOM["trava"]:
                prox = None
                while DOM["fila"] and prox is None:
                    c = DOM["fila"].pop(0)
                    if not (c[3] and c[2] and modulo_dom().ler_estado().get("lido_ok") == c[2]):
                        prox = c                    # automático de dia já lido: não repassa 2× a todos
                if prox is None:
                    DOM.update(ativo=False, atual="", parar=False)
                    saiu = True
                    return
                chat, pedido, dia_iso, automatico = prox
                refazer = False
                DOM["parar"] = False
                DOM["dono"] = None if automatico else chat   # o próximo da fila passa a ser o dono do 🛑 Parar
            N.ATUAL.chat = chat
    finally:
        if not saiu:
            DOM.update(ativo=False, atual="", parar=False)


def _dom_autorizado(chat, pedido):
    nivel = US.nivel_de(chat)
    return (nivel and nivel != "suspenso" and US.permitido(nivel, comando="/dom")
            and (pedido in NOME_PEDIDO or dom_pode_ler(chat)))


def _dom_ler(pedido, dia_iso, automatico, refazer):
    if not automatico and not _dom_autorizado(N.chat_atual(), pedido):
        return
    dm = modulo_dom()
    if dia_iso:
        dia = __import__("datetime").date.fromisoformat(dia_iso)
        eds = dm.baixar_dia(dia)
    else:
        dia, eds = dom_foco(dm)
    if not eds:
        if not automatico:
            N.enviar("Não há edição do Diário Oficial para ler. Toque em 📰 Atos da edição.",
                   botoes={"inline_keyboard": [[N.b("📰 Atos da edição", "dm:ult")]]})
        return
    if not N.ANALISE_ATIVA:
        N.enviar("🛑 O administrador desligou a leitura do Diário Oficial.")
        return
    palavras = dom_palavras_todas()               # ★ para as palavras de todos; cada um recebe a parte das suas
    nome = NOME_PEDIDO.get(pedido, f"“{pedido[:80]}”")
    rotulo = NOME_PEDIDO.get(pedido, "leitura personalizada")
    DOM["atual"] = f"{dia:%d/%m} · {rotulo}"
    ref = dom_ref({"pedido": pedido, "dia": dia.isoformat()})
    cab = f"📰 <b>Leitura do Diário Oficial de {dm.rotulo_dia(dia)}</b>\n{N.esc(dm.resumo_edicoes(eds))}\n<i>Pedido: {N.esc(nome)}</i>"
    painel = {"msg": None, "ultima": 0.0}
    parar = {"inline_keyboard": [[N.b("🛑 Parar", "dmr:parar")]]}

    def progresso(n, total, etapa):
        DOM["atual"] = f"{dia:%d/%m} · {rotulo} · parte {n} de {total}"
        if automatico:                           # leitura da edição do dia: sem aviso nem barra, só o resultado
            return
        texto = f"{cab}\n\n{N.barra(max(0.0, (n - 1) / max(total, 1)) if etapa != 'escrevendo o resumo' else 0.97)} " \
                f"parte {n} de {total} · {etapa}"
        if not painel["msg"]:
            painel["msg"] = N.enviar(texto, html=True, botoes=parar)
        elif time.time() - painel["ultima"] > 3:
            N.editar(painel["msg"], texto, botoes=parar, so_editar=True)
        painel["ultima"] = time.time()

    chat = 0 if automatico else N.chat_de_ia()
    res = dm.ler_completo(eds, pedido, palavras, functools.partial(dom_claude, chat=chat, com_modelo=True),
                          progresso, parar=lambda: DOM["parar"], refazer=refazer, transporte_dinamico=True)
    N.evento("dom", finalidade="dom", chat=chat, dia=dia.isoformat(), ok=res["ok"], parou=res.get("parou", "")[:120],
           lidos=res["cobertura"]["lidos"], atos=res["cobertura"]["atos"], reaproveitada=res.get("reaproveitada"))
    if not res["ok"]:
        if automatico:                           # sem aviso: o relógio tenta de novo e só avisa no fim do dia
            dom_auto_marcar(dia, parou=res["parou"])
            return
        motivo = res["parou"]
        if US.nivel_de(N.chat_atual()) == "admin":
            aviso = f"🛑 <b>A leitura parou</b>: {N.esc(dom_motivo(motivo))}."
        elif motivo != "parado a pedido":
            aviso = AVISO_LEITURA_PENDENTE
        else:
            aviso = "🛑 <b>A leitura parou</b>."
        texto = (f"{cab}\n\n{aviso}\n"
                 f"{N.esc(res['texto_cobertura'])}\n<i>O que já foi lido ficou guardado: ao continuar, não leio de novo.</i>")
        botoes = {"inline_keyboard": [[N.b("▶️ Continuar", f"dmr:c:{ref}")]]}
        if painel["msg"]:
            N.editar(painel["msg"], texto, botoes=botoes)
        else:
            N.enviar(texto, html=True, botoes=botoes)
        return
    if painel["msg"]:                            # a barra some: fica só a mensagem com o resultado
        try:
            N.api("deleteMessage", {"chat_id": N.chat_atual(), "message_id": painel["msg"]}, timeout=15)
        except Exception:
            N.editar(painel["msg"], f"{cab}\n\n✅ Leitura concluída.", botoes={"inline_keyboard": []})
    links = "\n".join(f"📎 {dm.rotulo_edicao(e)}: {e['url']}" for e in eds)
    reaproveitada = res.get("reaproveitada")
    titulo = f"📰 Diário Oficial de Goiânia – {dia:%d/%m/%Y} ({', '.join(dm.rotulo_edicao(e) for e in eds)})"
    if res["nada"]:
        corpo = ("Li a edição inteira e não há nada que afete a SEINFRA ou os servidores."
                 if pedido == "padrao" else "O Diário não trata do que foi pedido.")
    else:
        corpo = res["final"]

    subtitulo = (f"🔎 Pedido: {nome}" if pedido != "padrao"
                 else "📌 O que importa: SEINFRA, servidores e as suas palavras monitoradas")

    def texto_para(chat):
        """A parte comum (SEINFRA e servidores) + os atos das palavras monitoradas de quem recebe, das anotações já feitas."""
        sua = dm.secao_palavras(eds, dom_palavras_de(chat), res.get("linhas") or {}) if pedido == "padrao" else ""
        reap = ""
        if reaproveitada:
            reap = "\n📖 Esta leitura já estava pronta."
        return (f"{titulo}\n\n{subtitulo}"
                f"\n\n{corpo}" + (f"\n\n{sua}" if sua else "") + f"\n\n{res['texto_cobertura']}{reap}\n\n{links}")

    base_arq = dm.caminho_leitura(eds, res["chave"])
    e = dm.ler_estado()
    diaria = pedido == "padrao" and (automatico or e.get("dia_ok") == dia.isoformat()) and e.get("lido_ok") != dia.isoformat()
    if diaria:
        dom_repassar(dm, dia, eds, res, texto_para, base_arq, e, None if automatico else N.chat_atual())
        return
    if automatico or not _dom_autorizado(N.chat_atual(), pedido):
        return
    texto = texto_para(N.chat_atual())
    botoes = {"inline_keyboard": [[N.b("🔄 Ler faltantes", f"dmr:c:{ref}")]]} if res["cobertura"]["faltam"] else None
    N.enviar(_resumo_dom_telegram(texto), botoes=botoes, previa=False)
    dom_enviar_pdfs(eds, N.chat_atual())
    arq = dom_arquivo_longo(texto, base_arq, N.chat_atual())
    if arq:
        N.enviar_arquivo(str(arq), "📎 O mesmo resumo em arquivo")


def dom_avisos_de_impacto(dm, dia, eds, res):
    """2026-12-07.6 (dono): ato do Diário que muda regra, procedimento, competência ou estrutura de uma caixa em que o
    Já SEI! está instalado vira aviso (com o PDF do ato) na fila do próximo bom dia de quem trabalha nela."""
    caixas = {}
    for sigla in sei_unidades.perfis():
        perfil = next((a.read_text(encoding="utf-8") for a in (N.BASE / "unidades" / sigla / "perfil.md",
                                                             sei_unidades.raiz(sigla) / "perfil.md") if a.exists()), "")
        contexto = re.search(r"^## Contexto[ \t]*$\n(.*?)(?=^#{1,2} |\Z)", perfil, re.M | re.S)
        materia = " ".join(contexto[1].split())[:600] if contexto else ""
        caixas[sigla] = materia or f"SEINFRA/{sigla}"
    if not caixas:
        return

    unidades = dm.unidades(eds)
    linhas = res.get("linhas") or {}
    candidatos = {}
    for uid, ato in unidades.items():
        if uid not in linhas:
            continue
        relevante, anotacao = linhas[uid]
        titulo = ato["titulo"]
        normativo = re.search(r"(?:^| · )(?:lei|decreto|instrucao normativa|portaria|resolucao)\b",
                              dm.normalizar(titulo))
        if anotacao.strip() and (normativo or relevante):
            marca = "★" if relevante else "·"
            candidatos[uid] = " ".join(f"{uid} | {marca} | {titulo} | {anotacao}".split())
    if not candidatos:
        return

    ok, resposta = dom_claude(functools.partial(dm.instrucao_impacto, dia, caixas),
                              "\n".join(candidatos.values()), chat=0)
    if not ok:
        return
    atos = dm.ler_impacto(resposta, candidatos, caixas)
    if not atos:
        return

    edicoes = {ed["letra"]: ed for ed in eds}
    existentes = {aviso["id"] for aviso in AV.ler()["avisos"]}
    por_edicao = dict.fromkeys(edicoes, 0)
    for uid, ato in unidades.items():
        letra = ato["letra"]
        if f"dom{edicoes[letra]['num']}-{uid}" in existentes:
            por_edicao[letra] += 1

    enfileirados = []
    for ato in atos:
        uid, afetadas = ato["id"], ato["caixas"]
        letra = unidades[uid]["letra"]
        num = edicoes[letra]["num"]
        ident = f"dom{num}-{uid}"
        if ident in existentes or por_edicao[letra] >= 5:
            continue
        titulo = unidades[uid]["titulo"]
        if unidades[uid].get("secao"):            # "Instrução Normativa nº 4/2026" sozinho não diz de quem é
            titulo += f" ({unidades[uid]['secao'].title().replace(' De ', ' de ').replace(' Da ', ' da ').replace(' Do ', ' do ')})"
        integral = dm.texto_do_ato(eds, uid)
        if not integral:
            continue
        ok, aviso = dom_claude(functools.partial(dm.instrucao_aviso, dia, titulo, afetadas, ato.get("tipo", "norma")),
                               integral, chat=0)
        if not ok or not aviso.strip():
            continue
        _, ini, fim = dm.paginas_do_ato(eds, uid)
        pdf = dm.pdf_do_ato(eds, uid, N.BASE / "estado" / "avisos_norma" / f"dom{num}_{uid}.pdf")
        if pdf is None:
            continue
        siglas = " e ".join(afetadas)
        cabeca = (f"👤 <b>Troca de chefia na {N.esc(siglas)}</b>" if ato.get("tipo") == "chefia"
                  else f"📢 <b>Mudança normativa que afeta a {N.esc(siglas)}</b>")
        texto = (f"{cabeca}\n"
                 f"📰 Diário Oficial nº {num}, de {dia:%d/%m/%Y} (págs. {ini} a {fim})\n"
                 f"📜 <b>{N.esc(titulo)}</b>\n┈\n{N.esc(aviso.strip())}\n┈\n"
                 "📎 O ato completo vai no PDF abaixo, para leitura e consulta.")
        legenda = f"📜 {N.esc(titulo)} · DOM nº {num}, {dia:%d/%m/%Y}"
        if AV.adicionar(ident, afetadas, texto, [pdf], legenda=legenda):
            por_edicao[letra] += 1
            enfileirados.append(f"• {titulo} — {siglas}")
    if enfileirados:
        N.enviar("📢 Avisos para o próximo bom dia (mudança normativa ou troca de chefia):\n" + "\n".join(enfileirados), chat=N.CHAT_ID)


def destinatarios_dom():
    """Usuários que pediram a leitura automática do Diário (📰 Diário › 📥 Receber leitura), além do
    administrador, que sempre recebe (pedido do Gustavo, 20/10/2026)."""
    chats = []
    for c, u in US.ler_usuarios()["usuarios"].items():
        if u.get("dom_auto") and not u.get("suspenso") and str(c).lstrip("-").isdigit() and int(c) != N.CHAT_ID:
            chats.append(int(c))
    return chats


DOM_PALAVRAS_PADRAO = ["Gerência de Estudos e Projetos", "GEREST",
                       "Diretoria de Políticas e Programação de Obras Públicas", "DIRPPO"]


def dom_palavras_de(chat=None):
    """Palavras monitoradas do Diário de uma pessoa: as do administrador ficam em estado/_dom.json ("palavras"),
    as dos usuários em "dom_palavras" no cadastro (cada um tem a sua lista, pedido do Gustavo, 20/10/2026).
    Usuário sem nenhuma usa DOM_PALAVRAS_PADRAO (GEREST e DIRPPO; a SEINFRA já vem na parte comum)."""
    chat = chat or N.chat_atual()
    if str(chat) == str(N.CHAT_ID):
        return list(modulo_dom().ler_estado().get("palavras") or [])
    u = US.ler_usuarios()["usuarios"].get(str(chat)) or {}
    return com_nome(u, u["dom_palavras"] if u.get("dom_palavras") is not None else palavras_padrao_de(u))


def com_nome(u, lista):
    """O nome completo do cadastro entra na lista da pessoa (pedido do Gustavo, 17/11/2026), a não ser que ela o
    tenha retirado ("dom_nome_fora", gravado em dom_palavras_gravar).
    shortcut: nome de uma palavra só fica de fora (pegaria qualquer ato com esse nome)."""
    lista, nome = list(lista), " ".join((u.get("nome") or "").split())
    dm = modulo_dom()
    if not u.get("dom_nome_fora") and len(nome.split()) >= 2 and dm.normalizar(nome) not in {dm.normalizar(p) for p in lista}:
        lista.append(nome)
    return lista


def palavras_padrao_de(u):
    """Palavras padrão do Diário: as das unidades da pessoa (só GEREST = DOM_PALAVRAS_PADRAO, como antes)."""
    saida = []
    for s in sei_unidades.unidades_de(u):
        for p_ in sei_unidades.perfis()[s].get("dom_palavras") or []:
            if p_ not in saida:
                saida.append(p_)
    return saida or list(DOM_PALAVRAS_PADRAO)


def dom_palavras_padrao(chat):
    return str(chat) != str(N.CHAT_ID) and (US.ler_usuarios()["usuarios"].get(str(chat)) or {}).get("dom_palavras") is None


def dom_palavras_gravar(chat, pal):
    if str(chat) == str(N.CHAT_ID):
        dm = modulo_dom()
        e = dm.ler_estado()
        e["palavras"] = pal
        dm.gravar_estado(e)
        return True
    with US.USUARIOS_TRAVA:
        d = US.ler_usuarios()
        u = d["usuarios"].get(str(chat))
        if u is None:
            return False
        u["dom_palavras"] = pal
        nome = modulo_dom().normalizar(" ".join((u.get("nome") or "").split()))
        u["dom_nome_fora"] = nome not in {modulo_dom().normalizar(p) for p in pal}
        US.gravar_usuarios(d)
    return True


def dom_palavras_todas():
    """União das listas (administrador + usuários ativos): a leitura pelo Claude, feita uma vez só, dá ★ e
    anotação completa aos atos de todas; depois cada leitor recebe só os das suas (sei_dom.secao_palavras)."""
    dm = modulo_dom()
    todas = dom_palavras_de(N.CHAT_ID)
    for u in US.ler_usuarios()["usuarios"].values():
        if not u.get("suspenso"):
            todas += com_nome(u, u["dom_palavras"] if u.get("dom_palavras") is not None else palavras_padrao_de(u))
    vistas, saida = set(), []
    for p in todas:
        if dm.normalizar(p) not in vistas:
            vistas.add(dm.normalizar(p))
            saida.append(p)
    return saida


def dom_enviar_pdfs(eds, chat, enviados=(), confirmar=None):
    """O PDF da edição vai como arquivo de verdade. A prévia do link no Telegram abria o endereço sem "www."
    (goiania.go.gov.br/Download/...), que dá 404 no site da Prefeitura (17/11/2026)."""
    dm = modulo_dom()
    for ed in eds:
        arq = dm.arquivo_pdf(ed)
        if arq and arq.stat().st_size <= 50 * 1024 * 1024:     # acima disso o Telegram recusa; fica o link
            if arq.name in enviados:
                continue
            if not R.enviar_pdf(chat, str(arq), f"📰 Diário Oficial de Goiânia – {dm.rotulo_edicao(ed)}"):
                return False
            if confirmar:
                confirmar(arq.name)
    return True


def dom_arquivo_longo(texto, base, chat):
    """Resumo longo (passa de 3.800 caracteres): também em arquivo, para guardar ou repassar. Um por leitor,
    porque a parte das palavras monitoradas muda de um para outro."""
    if len(texto) <= 3800:
        return None
    arq = base.with_name(f"{base.stem}-{chat}.txt")  # .txt: o celular abre; .md não abre no Telegram do celular
    try:
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text(texto, encoding="utf-8")
        return arq
    except Exception as e:
        print(f"(resumo do Diário em arquivo: {e})")
        return None


def _resumo_dom_telegram(texto, limite=3900):
    """Leitura do Diário numa mensagem (<= limite), cortada em parágrafo inteiro (um ato ou um bloco), nunca no meio;
    o arquivo .txt que vai junto (dom_arquivo_longo, acima de 3.800) leva o texto completo."""
    if len(texto) <= limite:
        return texto
    i_rod = max(texto.rfind("\n\n✅ Leitura completa"), texto.rfind("\n\n⚠️ Leitura incompleta"))
    corpo, rod = (texto[:i_rod], texto[i_rod:]) if i_rod > 0 else (texto, "")
    partes = corpo.split("\n\n")
    for k in range(len(partes) - 1, 0, -1):
        cand = "\n\n".join(partes[:k]) + f"\n\n… e mais {N.plural(len(partes) - k, 'trecho')}: o resumo completo está no arquivo abaixo." + rod
        if len(cand) <= limite:
            return cand
    return texto[:limite - 60].rsplit("\n", 1)[0] + "\n\n… resumo completo no arquivo abaixo."


def _entrega_dom(dia, solicitante=None):
    chats = [N.CHAT_ID] + destinatarios_dom()
    if solicitante is not None:
        chats.insert(0, solicitante)
    return {"dia": dia.isoformat(), "pendentes": {str(c): [] for c in chats}}


def dom_repassar(dm, dia, eds, res, texto_para, base_arq, e, solicitante):
    """Confirma separadamente o resumo e os anexos para retomar só o que faltou."""
    if (e.get("auto_entrega") or {}).get("dia") != dia.isoformat():
        e["auto_entrega"] = _entrega_dom(dia, solicitante)
        dm.gravar_estado(e)
    elif solicitante is not None and solicitante != N.CHAT_ID and solicitante not in destinatarios_dom():
        e["auto_entrega"]["pendentes"].setdefault(str(solicitante), [])
        dm.gravar_estado(e)

    def confirmar(item):
        e["auto_entrega"]["pendentes"][chave].append(item)
        dm.gravar_estado(e)

    repassado = 0
    for chave in list(e["auto_entrega"]["pendentes"]):
        c = int(chave)
        try:
            if _dom_autorizado(c, "padrao") and (c in (N.CHAT_ID, solicitante) or c in destinatarios_dom()):
                texto = texto_para(c)
                enviados = e["auto_entrega"]["pendentes"][chave]
                if "resumo" not in enviados:
                    if N.enviar(_resumo_dom_telegram(texto), chat=c, previa=False) is None:
                        continue
                    confirmar("resumo")
                if not dom_enviar_pdfs(eds, c, enviados, confirmar):
                    continue
                if len(texto) > 3800:
                    arq = dom_arquivo_longo(texto, base_arq, c)
                    if not arq or not R.enviar_pdf(c, str(arq), "📎 O mesmo resumo em arquivo"):
                        continue
                repassado += 1
            del e["auto_entrega"]["pendentes"][chave]
            dm.gravar_estado(e)
        except Exception as erro:
            N.evento("erro", onde="dom_repassar", chat=c, erro=repr(erro)[:200])
    N.evento("dom", repassado=repassado)
    if not e["auto_entrega"].get("impactos"):
        try:
            dom_avisos_de_impacto(dm, dia, eds, res)
        except Exception as erro:
            N.evento("erro", onde="avisos de impacto", erro=repr(erro)[:300])
        e["auto_entrega"]["impactos"] = True
        dm.gravar_estado(e)
    faltam = e["auto_entrega"]["pendentes"]
    parou = e.get("auto_parou") or {}
    if (faltam and str(N.CHAT_ID) not in faltam and parou.get("dia") == dia.isoformat()
            and parou.get("tentativas", 0) >= 3):
        # quem bloqueou o robô não segura a leitura de todos nem vira aviso diário ao administrador
        N.evento("dom", desistiu_de_entregar=len(faltam), dia=dia.isoformat())
        faltam = {}
    if faltam:
        dom_auto_marcar(dia, parou="faltou enviar a leitura a alguns destinatários")
    else:
        dom_auto_marcar(dia, ok=True)


def dom_auto_marcar(dia, ok=False, parou=""):
    """Situação da leitura automática da edição do dia (estado/_dom.json): lido_ok, tentativas e motivo."""
    try:
        dm = modulo_dom()
        e = dm.ler_estado()
        if ok:
            e["lido_ok"] = dia.isoformat()
            e.pop("auto_entrega", None)
            e.pop("auto_parou", None)
        else:
            e["auto_parou"] = {"dia": dia.isoformat(), "motivo": parou[:200],
                               "tentativas": (e.get("auto_parou") or {}).get("tentativas", 0) + 1
                               if (e.get("auto_parou") or {}).get("dia") == dia.isoformat() else 1}
        dm.gravar_estado(e)
    except Exception as ex:
        N.evento("erro", onde="dom_auto_marcar", erro=repr(ex)[:200])
        return
    N.evento("dom", automatico=True, dia=dia.isoformat(), ok=ok, parou=parou[:120])


def dom_pedido_livre(texto):
    """"resumo do diário de hoje", "o que saiu no DOM sobre licitações de drenagem?" → leitura com esse pedido."""
    dm = modulo_dom()
    dia = dm.data_do_texto(texto)
    resto = dm.normalizar(texto)
    resto = re.sub(r"\b\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?\b", " ", resto)
    vazias = {"resumo", "resuma", "resumir", "resume", "faca", "faz", "fazer", "me", "um", "uma", "o", "a", "os", "as",
              "do", "da", "de", "dos", "das", "no", "na", "diario", "oficial", "municipio", "dom", "hoje", "ontem",
              "edicao", "completo", "completa", "geral", "inteiro", "inteira", "tudo", "todo", "que", "saiu", "tem",
              "ha", "leia", "ler", "le", "mande", "manda", "por", "favor", "pf", "qual", "quais", "foi", "publicado",
              "publicou", "e", "em", "goiania", "ultimo", "ultima", "mais", "recente", "atual", "novidades", "sobre"}
    sobra = [w for w in re.findall(r"[a-z0-9º°\-]+", resto) if w not in vazias]
    pedido = "geral" if len(sobra) < 2 and not re.search(r"\bsobre\b", resto) else texto.strip()[:300]
    if pedido != "geral" and re.search(r"\b(seinfra|servidor|servidores)\b", resto) and len(sobra) <= 3:
        pedido = "padrao"
    if dia and not dm.edicoes_locais(dia):
        N.enviar(f"⏳ Baixando a edição de {dia:%d/%m/%Y}…")
        if not dm.baixar_dia(dia):
            N.enviar(f"⚠️ Não encontrei edição de {dia:%d/%m/%Y}: nesse dia pode não ter saído o Diário Oficial. "
                   "Tente outra data.", botoes={"inline_keyboard": [[N.b("◀️ Diário", "dm:tela"), N.b("🏠 Início", "aj:inicio")]]})
            return
    if dia:
        DOM_FOCO[N.chat_atual()] = dia.isoformat()
    elif not dom_foco(dm)[1]:
        dia, eds = dm.mais_recente()
        if not eds:
            N.enviar("⚠️ Não consegui baixar o Diário Oficial agora. Tente de novo em alguns minutos.")
            return
    dom_ler(pedido, dia.isoformat() if dia else "")


DOM_PALAVRAS_MAX = 30                 # palavras monitoradas do Diário por pessoa


def dom_palavras(acao="lista", valor="", msg_id=None, quieto=False):
    dm = modulo_dom()
    e = dm.ler_estado()
    chat = N.chat_atual()
    admin = str(chat) == str(N.CHAT_ID)
    pal = dom_palavras_de(chat)
    aviso = ""
    if acao == "add" and dm.sem_aspas(valor):
        v = dm.sem_aspas(valor)[:80]            # termo composto já vale como expressão: aspas digitadas saem
        if dm.normalizar(v) in [dm.normalizar(x) for x in pal]:
            aviso = f"“{N.esc(v)}” já estava na lista."
        elif len(pal) >= DOM_PALAVRAS_MAX:
            aviso = f"A lista já tem {DOM_PALAVRAS_MAX} palavras monitoradas: retire alguma antes."
        elif len(dm.normalizar(v)) < 3:
            aviso = "Palavra monitorada curta demais: use pelo menos 3 letras."
        else:
            pal.append(v)
            aviso = f"✅ “{N.esc(v)}” virou palavra monitorada do Diário Oficial."
    elif acao == "rm":
        try:
            aviso = f"✖️ Palavra monitorada retirada: {N.esc(pal.pop(int(valor) - 1))}"
        except (ValueError, IndexError):
            aviso = "❔ Não encontrei esse número na lista."
    if acao in ("add", "rm") and aviso.startswith(("✅", "✖️")):
        if not dom_palavras_gravar(chat, pal):
            aviso = "⚠️ Não encontrei o seu cadastro, e a lista não foi gravada. Avise o administrador."
        else:
            N.registrar("/dom", f"palavra monitorada {'+' if acao == 'add' else '-'} {valor.strip()[:60]}")
    if quieto:
        return
    linhas = ([aviso, ""] if aviso else []) + ["📌 <b>Suas palavras monitoradas do Diário Oficial</b>",
              "<i>A lista é só sua. Na leitura do dia, os atos que citam estas palavras chegam à parte, só para você.</i>", ""]
    linhas += [f"{i}. {N.esc(p)}" for i, p in enumerate(pal, 1)] or ["<i>nenhuma</i>"]
    if dom_palavras_padrao(chat):
        linhas.append("\n<i>Lista padrão (GEREST e DIRPPO), usada enquanto você não cadastra as suas. Ao incluir ou "
                      "retirar uma palavra, a lista passa a ser sua.</i>")
    if not admin and not (US.ler_usuarios()["usuarios"].get(str(chat)) or {}).get("dom_auto"):
        linhas.append("\n<i>Para receber a leitura do dia, toque em 📥 Receber leitura na tela do Diário Oficial.</i>")
    if admin and e.get("importado_de") and not e.get("importado_avisado"):
        linhas.append("\n<i>Lista trazida do robô antigo do Diário Oficial.</i>")
    bts = [N.b(f"✖️ {i}. {p[:9]}", f"dmp:rm:{i}") for i, p in enumerate(pal, 1)]
    teclado = [bts[i:i + 2] for i in range(0, len(bts), 2)] + [[N.b("🏷️ Nova palavra", "dmp:nova")]]
    teclado.append([N.b("◀️ Diário", "dm:tela"), N.b("🏠 Início", "aj:inicio")])
    if msg_id:
        N.editar(msg_id, "\n".join(linhas), botoes={"inline_keyboard": teclado})
    else:
        N.enviar("\n".join(linhas), html=True, botoes={"inline_keyboard": teclado})


def cmd_dom(texto):
    """/dom · /dom 14/10 · /dom buscar <termo> · /dom resumo [pedido] · /dom + palavra · /dom - 2"""
    resto = texto.split(maxsplit=1)[1].strip() if len(texto.split()) > 1 else ""
    if not resto:
        dom_tela()
        return
    dm = modulo_dom()
    acao, _, arg = resto.partition(" ")
    acao_n = dm.normalizar(acao)
    if acao_n in ("+", "add", "adicionar") or acao_n in ("-", "rm", "remover"):
        dom_palavras("add" if acao_n in ("+", "add", "adicionar") else "rm", arg)
        return
    if acao_n in ("palavras", "palavra", "chaves"):
        dom_palavras()
        return
    if acao_n in ("resumo", "resumir", "ler", "leia", "importa", "seinfra"):
        if not dom_pode_ler():
            US.avisar_bloqueio()
        elif acao_n in ("importa", "seinfra"):
            N.em_thread(dom_ler, "padrao")
        else:
            N.em_thread(dom_pedido_livre, arg.strip() or "resumo")
        return
    if acao_n in ("buscar", "busca", "pesquisar", "procurar", "b"):
        dom_pesquisar(arg) if arg.strip() else MN.perguntar("dom_buscar")
        return
    dia = dm.data_do_texto(resto)
    if dia and len(resto) <= 12:
        N.em_thread(dom_baixar, dia)
        return
    dom_pesquisar(resto)


def dom_responder(acao, extra, texto):
    dm = modulo_dom()
    if acao == "dom_buscar":
        dom_pesquisar(texto)
    elif acao == "dom_data":
        dia = dm.data_do_texto(texto)
        if not dia:
            N.enviar("❔ Não entendi a data. Mande, por exemplo, 14/10, 14/10/2026 ou ontem.")
            MN.perguntar("dom_data")
        else:
            N.em_thread(dom_baixar, dia)
    elif acao == "dom_resumo":
        if dom_pode_ler():
            N.em_thread(dom_ler, texto.strip()[:300] or "geral", extra)
    elif acao == "dom_palavra":
        dom_palavras("add", texto)
    elif acao == "dom_cad_palavras":
        if texto.strip().lower().strip(".!") not in ("não", "nao", "n", "nenhuma"):
            for p in re.split(r"[;\n]+", texto):
                if p.strip():
                    dom_palavras("add", p, quieto=True)
        dom_palavras()
        N.enviar("✅ Cadastro pronto. Mande \"menu\" quando quiser começar.",
               botoes={"inline_keyboard": [[N.b("🏠 Início", "aj:inicio")]]})
        import jasei.midia as MI
        N.em_thread(MI.boas_vindas, N.chat_atual())


def tratar_botao_dom(acao, resto, msg_id):
    sub, _, arg = resto.partition(":")
    if acao == "dml":                            # 📖 Ler a edição agora: aberto a todos (a leitura é uma por edição)
        N.em_thread(dom_ler, "padrao", DOM_FOCO.get(N.chat_atual(), ""))
        return
    if acao == "dm":
        if sub == "tela":
            dom_tela(msg_id)
        elif sub == "ult":
            DOM_FOCO.pop(N.chat_atual(), None)
            N.em_thread(dom_baixar, None, msg_id)
        elif sub == "data":
            MN.perguntar("dom_data")
        elif sub == "busca":
            MN.perguntar("dom_buscar")
        elif sub == "bt":
            termo = (DOM_REF.get(arg) or {}).get("termo")
            dom_pesquisar(termo, todas=True) if termo else MN.perguntar("dom_buscar")
        elif sub == "pdf":
            N.em_thread(dom_pdf)
        elif sub == "cad":                       # última pergunta do cadastro de quem entrou (17/11/2026)
            with US.USUARIOS_TRAVA:
                d = US.ler_usuarios()
                u = d["usuarios"].get(str(N.chat_atual()))
                if u:
                    u["dom_auto"] = arg == "s"
                    u.pop("dom_pendente", None)
                    US.gravar_usuarios(d)
            if not u:
                return
            if msg_id:
                N.editar(msg_id, "📰 Leitura do Diário Oficial: " + ("✅ vai chegar aqui." if arg == "s" else "✖️ não."))
            if arg != "s":
                N.enviar("✅ Cadastro pronto. Se mudar de ideia, toque em 📥 Receber leitura na tela do Diário. "
                         "Mande \"menu\" quando quiser começar.", botoes={"inline_keyboard": [[N.b("🏠 Início", "aj:inicio")]]})
                import jasei.midia as MI
                N.em_thread(MI.boas_vindas, N.chat_atual())
                return
            pal = dom_palavras_de(N.chat_atual())
            N.ESPERAS[N.chat_atual()] = {"acao": "dom_cad_palavras", "extra": "", "ate": time.time() + 7 * 24 * 3600}
            N.enviar("📌 Suas palavras monitoradas hoje: " + "; ".join(N.esc(p) for p in pal) + "\n\n"
                     "Quer monitorar <b>mais alguma</b> (obra, bairro, contrato, outro nome)? Mande uma por linha ou "
                     "separadas por ponto e vírgula. Se não, mande \"não\".", html=True)
        elif sub == "auto":                      # 📬 recebe (ou não) a leitura automática da edição do dia
            with US.USUARIOS_TRAVA:
                d = US.ler_usuarios()
                u = d["usuarios"].get(str(N.chat_atual()))
                if u:
                    u["dom_auto"] = not u.get("dom_auto")
                    US.gravar_usuarios(d)
                    N.registrar("/dom", "leitura do dia " + ("ligada" if u["dom_auto"] else "desligada"))
            dom_tela(msg_id, antes=("✅ A leitura do dia vai chegar aqui quando cada edição sair." if u and u.get("dom_auto")
                                    else "✖️ Você não recebe mais a leitura do dia." if u else ""))
    elif acao == "dmr":
        if sub == "parar":
            if US.nivel_de(N.chat_atual()) != "admin" and DOM.get("dono") != N.chat_atual():
                N.enviar("🔒 Esta leitura do Diário Oficial não foi pedida por você. Só quem pediu ou o administrador "
                         "pode parar.")                # parava a leitura e a fila de todos (agy r3 A5)
                return
            DOM["parar"] = True
            if DOM.get("proc"):
                try:
                    DOM["proc"].terminate()
                except Exception:
                    pass
            admin = US.nivel_de(N.chat_atual()) == "admin"
            with DOM["trava"]:                       # admin limpa a fila; os outros, só os próprios pedidos
                DOM["fila"][:] = [] if admin else [f for f in DOM["fila"] if f[0] != N.chat_atual()]
            N.enviar("🛑 Parando a leitura do Diário Oficial. O que já foi lido fica guardado.")
        elif sub in ("padrao", "geral"):
            N.em_thread(dom_ler, sub, DOM_FOCO.get(N.chat_atual(), ""))
        elif sub == "pedir":
            dia = DOM_FOCO.get(N.chat_atual(), "")
            MN.perguntar("dom_resumo", dia)
        elif sub == "c":
            r = DOM_REF.get(arg)
            if not r:
                N.enviar("Este botão é de antes de eu reiniciar. Peça a leitura de novo pela tela do Diário Oficial.",
                       botoes={"inline_keyboard": [[N.b("◀️ Diário", "dm:tela"), N.b("🏠 Início", "aj:inicio")]]})
            else:
                N.em_thread(dom_ler, r["pedido"], r["dia"])
        elif sub == "t":
            termo = (DOM_REF.get(arg) or {}).get("termo")
            if termo:
                N.em_thread(dom_ler, f"Tudo o que a edição traz sobre “{termo}”: o que cada ato decide, quem é citado, "
                                   "números, valores, prazos e datas.", DOM_FOCO.get(N.chat_atual(), ""))
    elif acao == "dmp":
        if sub == "lista":
            dom_palavras(msg_id=msg_id)
        elif sub == "rm":
            dom_palavras("rm", arg, msg_id)
        elif sub == "nova":
            MN.perguntar("dom_palavra")
        elif sub == "add":
            termo = (DOM_REF.get(arg) or {}).get("termo")
            dom_palavras("add", termo) if termo else N.enviar("Pesquise um termo antes (🔎 Pesquisar, na tela do Diário Oficial).")


def dom_avisar_nova(dm, dia, eds, e):
    """Edição do dia saiu. Com a leitura automática ligada, não há aviso: o Claude lê a edição inteira e o
    administrador recebe só o resultado, com os pontos de interesse e o PDF (pedido do Gustavo, 16/10/2026).
    Sem leitura automática, avisa as palavras monitoradas encontradas."""
    DOM_FOCO[N.CHAT_ID] = dia.isoformat()
    N.evento("dom", nova=dia.isoformat(), edicoes=dm.resumo_edicoes(eds))
    if dom_le_sozinho():
        dom_ler("padrao", dia.isoformat(), automatico=True)
        return
    quando = "de hoje" if dia == datetime.now().date() else f"de {dia:%d/%m}"
    for c in [N.CHAT_ID] + destinatarios_dom():    # cada um com as suas palavras monitoradas
        pal = dom_palavras_de(c)
        achados = dm.palavras_nas_edicoes(eds, pal)
        linhas = [f"📰 <b>Saiu o Diário Oficial {quando}</b> ({N.esc(dm.resumo_edicoes(eds))})"]
        if achados:
            linhas.append(f"\n📌 <b>Suas palavras monitoradas</b> ({N.plural(len(achados), 'ocorrência')})")
            for p, ed, pag, ato, trecho in achados[:8]:
                linhas.append(f"• <b>{N.esc(p)}</b> · {N.esc(ed)}, pág. {pag}" + (f" · {N.esc(ato[:70])}" if ato else "")
                              + f"\n<i>{N.esc(trecho[:220])}</i>")
        elif pal:
            linhas.append("\n📌 Nenhuma das suas palavras monitoradas aparece nesta edição.")
        linhas.append("\n" + "\n".join(f"📎 {dm.rotulo_edicao(x)}: {x['url']}" for x in eds))
        try:
            N.enviar("\n".join(linhas), html=True, chat=c, previa=False)
        except Exception as ex:
            print(f"(Diário para {c}: {ex})", flush=True)


def dom_le_sozinho():
    return bool(N.DOM_LER_SOZINHO and N.ANALISE_ATIVA)


def dom_retomar_automatica(dm, e, agora):
    """A leitura automática da última edição achada parou (cota, limite, falha): tenta de novo a cada
    DOM_RETOMAR_MINUTOS, sem avisar, até DOM_FIM (edição de ontem achada de madrugada: até DOM_INICIO).
    Passado esse horário sem conseguir, avisa uma vez, com o botão para continuar."""
    dia = e.get("dia_ok") or ""
    madrugada = agora.time() < N._hm(N.DOM_INICIO) and dia == (agora.date() - timedelta(days=1)).isoformat()
    if (dia != agora.date().isoformat() and not madrugada) or e.get("lido_ok") == dia \
            or not dom_le_sozinho() or DOM["ativo"]:
        return False
    parou = e.get("auto_parou") or {}
    if (parou.get("dia") != dia
            and (e.get("auto_entrega") or {}).get("dia") != dia):
        return False
    if madrugada or N.no_intervalo(N.DOM_INICIO, N.DOM_FIM, agora):
        if time.time() - DOM["ultima_retomada"] < N.DOM_RETOMAR_MINUTOS * 60:
            return False
        DOM["ultima_retomada"] = time.time()
        N.ATUAL.chat = N.CHAT_ID
        N.em_thread(dom_ler, "padrao", dia, True)
        return True
    if agora.strftime("%H:%M") > N.DOM_FIM and e.get("auto_avisado") != dia:
        N.ATUAL.chat = N.CHAT_ID
        DOM_FOCO[N.CHAT_ID] = dia
        envio = N.enviar(f"📰 Não consegui terminar hoje a leitura do Diário Oficial ({dom_motivo(parou.get('motivo') or 'motivo não informado')}). "
               "O que já foi lido ficou guardado.", chat=N.CHAT_ID,
               botoes={"inline_keyboard": [[N.b("▶️ Continuar", "dmr:padrao")]]})
        if envio is not None:
            e["auto_avisado"] = dia
            dm.gravar_estado(e)
    return False


def avisar_expediente(itens):
    """Aviso ao administrador do que o Diário mudou no expediente (as rotinas já seguem a anotação)."""
    from datetime import date as _d
    linhas = [f"• {_d.fromisoformat(d):%d/%m/%Y}: " + ("<b>com expediente</b> (data original do feriado transferido)"
                                                     if m == "com expediente" else f"<b>sem expediente</b> ({N.esc(m)})")
              + f" · Diário de {_d.fromisoformat(ed):%d/%m}" for d, m, ed in itens]
    N.enviar("📅 <b>Expediente anotado pelo Diário Oficial</b>\n" + "\n".join(linhas)
             + "\n\n<i>A rotina da noite, a varredura completa e a conferência de 2 em 2 h seguem esta anotação.</i>",
             html=True, chat=N.CHAT_ID)


def dom_dia_fixo(dm, dia, e):
    """2026-10-31.1: sábado, domingo e feriado: a edição é procurada só em DOM_HORARIOS_FIXOS, não a cada DOM_MINUTOS."""
    return dia.weekday() >= 5 or bool(dm.sem_diario(dia, e.get("extras", []), e.get("com_expediente", [])))


def dom_dia_pendente(dm, e, agora):
    """Dia cuja edição ainda se procura: hoje, a partir de DOM_INICIO; antes disso, ontem, se ainda não foi achada
    (a busca não para à noite). None se não há o que procurar (já achada, ou sábado, domingo e feriado, que têm
    horários fixos: dom_fixo_pendente)."""
    dia = agora.date() if agora.time() >= N._hm(N.DOM_INICIO) else agora.date() - timedelta(days=1)
    if (e.get("dia_ok") or "") >= dia.isoformat() or dom_dia_fixo(dm, dia, e):
        return None
    return dia


def dom_fixo_pendente(dm, e, agora):
    """Sábado, domingo e feriado: o horário de DOM_HORARIOS_FIXOS que chegou e ainda não teve busca bem-sucedida
    (até DOM_FIXOS_TOLERANCIA_MIN depois dele), ou None."""
    hoje = agora.date()
    if (e.get("dia_ok") or "") >= hoje.isoformat() or not dom_dia_fixo(dm, hoje, e):
        return None
    feitas = e.get("fixos_feitos") or []
    for hm in N.DOM_HORARIOS_FIXOS:
        inicio = datetime.combine(hoje, N._hm(hm))
        if inicio <= agora < inicio + timedelta(minutes=N.DOM_FIXOS_TOLERANCIA_MIN) and f"{hoje} {hm}" not in feitas:
            return hm
    return None


def relogio_dom():
    """A partir de DOM_INICIO procura a edição do dia a cada DOM_MINUTOS, sem horário para parar, até ela sair;
    depois só no dia seguinte, de novo a partir de DOM_INICIO."""
    ultima = 0.0
    while True:
        time.sleep(60)
        try:
            if not N.DOM_ATIVO or not N.CHAT_ID:
                continue
            agora = datetime.now()
            if time.time() - ultima < N.DOM_MINUTOS * 60:
                continue
            dm = modulo_dom()
            e = dm.ler_estado()
            hoje = agora.date()
            if dom_retomar_automatica(dm, e, agora):
                continue
            dia, fixo = dom_dia_pendente(dm, e, agora), dom_fixo_pendente(dm, e, agora)
            if fixo:
                dia = hoje
            if not dia:
                continue
            ultima = time.time()
            DOM["ultima_busca"] = agora.strftime("%H:%M")
            eds = dm.baixar_dia(dia, e)
            if fixo:                        # busca feita (com ou sem edição): este horário fixo não se repete
                e = dm.ler_estado()
                e["fixos_feitos"] = ((e.get("fixos_feitos") or []) + [f"{hoje} {fixo}"])[-10:]
                dm.gravar_estado(e)
                N.evento("dom", etapa="horario_fixo", horario=fixo, achou=bool(eds))
            if not eds:
                continue
            e = dm.ler_estado()
            e["dia_ok"] = dia.isoformat()
            if dom_le_sozinho():
                e["auto_entrega"] = _entrega_dom(dia)
            avisar = e.pop("expediente_avisar", None)
            dm.gravar_estado(e)
            N.ATUAL.chat = N.CHAT_ID
            if avisar:
                avisar_expediente(avisar)
            dom_avisar_nova(dm, dia, eds, e)
        except Exception as ex:
            N.evento("erro", onde="relogio_dom", erro=repr(ex)[:300])
            print(f"(Diário Oficial: {ex})")


def linha_dom_status():
    try:
        dm = modulo_dom()
        t = dom_situacao_hoje(dm, dm.ler_estado())
        if DOM["ativo"]:
            t += f" Lendo agora: {N.esc(DOM['atual'])}."
        return [f"• {t}"]
    except Exception as e:
        return [f"• indisponível ({N.esc(str(e)[:80])})"]


RE_DOM = re.compile(r"\b(diario( oficial)?|dom)\b")
RE_DOM_PEDIDO = re.compile(r"\b(resum\w*|leia|ler|le|o que (saiu|tem|ha|foi publicado)|saiu|publicou|publicado|"
                           r"novidades?|mande|manda)\b")
RE_DOM_BUSCA = re.compile(r"^\s*(?:pesquis\w*|busc\w*|procur\w*)\s+(.+?)\s+n[oa]\s+(?:di[aá]rio(?:\s+oficial)?|dom)\b.*$",
                          re.I)


def texto_do_diario(texto):
    """Pedidos sobre o Diário em texto livre: "diário", "resumo do diário de hoje", "o que saiu no DOM sobre
    licitações?", "procure SEINFRA no diário". Devolve True se tratou."""
    t = " ".join(N.normalizar_txt(texto))
    if not RE_DOM.search(t) or len(texto) > 400:
        return False
    if t in ("dom", "diario", "diario oficial", "diario oficial do municipio", "o diario", "abrir o diario"):
        dom_tela()
        return True
    m = RE_DOM_BUSCA.match(texto)
    if m:
        dom_pesquisar(m.group(1).strip(" \"'“”"))
        return True
    if RE_DOM_PEDIDO.search(t):
        if dom_pode_ler():
            N.em_thread(dom_pedido_livre, texto)
        else:
            dom_tela(antes="ℹ️ Seu acesso permite pesquisar na edição e baixar o PDF.")
        return True
    return False


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.relatorios as R  # noqa: E402
import jasei.cota_claude as Q  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.contas_claude as CC  # noqa: E402
