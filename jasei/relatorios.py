"""jasei/relatorios.py - parte do robô do Já SEI! separada do sei_bot.py.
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
from collections import Counter

import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401


ARQ_ACOMP = N.BASE / "estado" / "_acompanhamento.json"
ACOMP_TRAVA = threading.Lock()
IGNORAR_ACOMP = re.compile(r"arquivo pdf|\bpdf\b|\bzip\b|visualiza", re.I)   # ações da própria coleta


def ler_acomp():
    # 2026-12-22 (auditoria): só FileNotFoundError inicia vazio; erro de leitura preserva o arquivo existente.
    from sei_resumo import ler_json_objeto
    d = ler_json_objeto(ARQ_ACOMP, opcional=True)
    d.setdefault("processos", {})
    d.setdefault("rodadas", [])
    return d


def acomp_novos():
    """Quantos acompanhados têm novidade (só exibição: lista ilegível não derruba o menu)."""
    try:
        return sum(1 for it in ler_acomp()["processos"].values() if it.get("novos"))
    except (OSError, ValueError):
        return 0


def _aviso_acomp_ilegivel(erro, msg_id=None, painel=None):
    N.evento("erro", onde="ler_acomp", erro=repr(erro)[:200])
    texto = "⚠️ Não consegui ler a lista de acompanhamentos. Nada foi alterado; tente de novo em instantes."
    if painel:
        painel.concluir(texto, "⚠️")
    elif msg_id:
        N.editar(msg_id, texto)
    else:
        N.enviar(texto)


def gravar_acomp(d):
    ARQ_ACOMP.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ_ACOMP.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ARQ_ACOMP)


def chave_andamento(a):
    return f"{a.get('data')}|{a.get('unidade')}|{a.get('descricao')}"


def dados_do_processo(numero):
    pasta = AN.pasta_do_processo(numero)
    try:
        return json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if pasta else {}
    except Exception:
        return {}


def acomp_atualizar_item(item, reg):
    """Compara os andamentos da coleta mais recente com o último já visto. Devolve os novos."""
    ands = reg.get("andamentos") or []
    if not ands:
        return []
    chaves = [chave_andamento(a) for a in ands]
    novos = []
    visto = item.get("visto_ate")
    if visto and visto in chaves:
        novos = [a for a in ands[:chaves.index(visto)] if not IGNORAR_ACOMP.search(a.get("descricao", ""))]
    item["visto_ate"] = chaves[0]
    item["unidade_atual"] = ands[0].get("unidade", "")
    item["ultimo"] = {"data": ands[0].get("data", ""), "unidade": ands[0].get("unidade", ""),
                      "descricao": ands[0].get("descricao", "")[:220]}
    item["em_caixa"] = reg.get("em_caixa")
    item["especificacao"] = (reg.get("especificacao") or reg.get("tipo") or "")[:120]
    item["verificado_em"] = datetime.now().isoformat(timespec="minutes")
    if novos:
        ja = {chave_andamento(x) for x in item.get("novos", [])}
        item["novos"] = ([{"data": a.get("data", ""), "unidade": a.get("unidade", ""),
                           "descricao": a.get("descricao", "")[:220]} for a in novos if chave_andamento(a) not in ja]
                         + item.get("novos", []))[:40]
    return novos


def acomp_adicionar(texto):
    nums = N.numeros_do_texto(texto)
    if not nums:
        acomp_painel()
        return
    nota = _nota_do_texto(texto)
    coletados, faltam = [], []
    with ACOMP_TRAVA:
        try:
            d = ler_acomp()
        except (OSError, ValueError) as e:
            _aviso_acomp_ilegivel(e)
            return
        for n in nums:
            dig = so_digitos(n)
            item = d["processos"].get(dig) or {"numero": n, "desde": datetime.now().isoformat(timespec="minutes"),
                                               "novos": []}
            if nota:
                item["nota"] = nota
            reg = dados_do_processo(n)
            if reg.get("andamentos"):
                acomp_atualizar_item(item, reg)       # ponto de partida: só o que vier depois vira novidade
                coletados.append(n)
            else:
                faltam.append(n)
            d["processos"][dig] = item
        gravar_acomp(d)
    titulo = f"📌 <b>Acompanhamento atualizado ({len(d['processos'])})</b>"
    partes = [titulo]
    for rotulo, processos in (("Já lidos no SEI", coletados),
                              ("Aguardando primeira leitura no SEI", faltam)):
        if processos:
            partes.append(N.modulo_resumo().limitar_itens(f"<b>{rotulo}</b>",
                          [N.identificacao_processo(n) for n in processos], 1750, separador=N.modulo_resumo().ENTRE_ITENS))
    N.enviar("\n\n".join(partes), html=True, botoes={"inline_keyboard": [[N.b("🔄 Verificar", "ac:verificar"),
                                                                         N.b("📌 Acompanhamento", "ac:painel")]]})


def _nota_do_texto(texto):
    """O que sobra do texto tirando o comando e os números: o marcador (🏷️) do processo."""
    nota = N.NUMERO.sub("", texto.split(maxsplit=1)[1] if texto.startswith("/") and len(texto.split()) > 1 else texto)
    return re.sub(r"\s+", " ", nota).strip(" -–:·,")[:120]


def acomp_marcar(texto):
    """🏷️ Põe, troca ou apaga (texto vazio ou "-") o marcador dos processos acompanhados citados."""
    nums = N.numeros_do_texto(texto)
    if not nums:
        N.enviar("🏷️ Mande o número do processo e, depois, o marcador (ex.: <code>25.18.000003980-3 Corredor T-7</code>).",
                 html=True)
        return
    nota = _nota_do_texto(texto)
    with ACOMP_TRAVA:
        try:
            d = ler_acomp()
        except (OSError, ValueError) as e:
            _aviso_acomp_ilegivel(e)
            return
        feitos = [d["processos"][so_digitos(n)]["numero"] for n in nums if so_digitos(n) in d["processos"]]
        for n in nums:
            it = d["processos"].get(so_digitos(n))
            if it is None:
                continue
            if nota:
                it["nota"] = nota
            else:
                it.pop("nota", None)
        gravar_acomp(d)
    if not feitos:
        N.enviar("ℹ️ Esse processo não está em acompanhamento. Toque em 📌 Acompanhar no cartão dele primeiro.",
                 botoes={"inline_keyboard": [[N.b("📌 Acompanhamento", "ac:painel"), N.b("🏠 Início", "aj:inicio")]]})
        return
    acomp_painel()


def acomp_remover(texto):
    nums = N.numeros_do_texto(texto) or ([texto] if so_digitos(texto) else [])
    with ACOMP_TRAVA:
        try:
            d = ler_acomp()
        except (OSError, ValueError) as e:
            _aviso_acomp_ilegivel(e)
            return
        tirados = [d["processos"].pop(so_digitos(n))["numero"] for n in nums if so_digitos(n) in d["processos"]]
        gravar_acomp(d)
    N.enviar(N.modulo_resumo().limitar_itens("✖️ <b>Acompanhamento encerrado</b>",
             [N.identificacao_processo(n) for n in tirados], separador=N.modulo_resumo().ENTRE_ITENS) if tirados else
             "ℹ️ Esse processo não estava em acompanhamento.", html=True,
           botoes={"inline_keyboard": [[N.b("📌 Acompanhamento", "ac:painel"), N.b("🏠 Início", "aj:inicio")]]})


def _data_and(txt):
    for f in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
        try:
            return datetime.strptime((txt or "")[:16 if f.endswith("M") else 10], f)
        except ValueError:
            pass
    return datetime.min


def acomp_painel(msg_id=None, pagina=1):
    try:
        d = ler_acomp()
    except (OSError, ValueError) as e:
        _aviso_acomp_ilegivel(e, msg_id=msg_id)
        return
    procs = list(d["processos"].items())
    procs.sort(key=lambda x: ((x[1].get("nota") or "").casefold() or "\uffff", not x[1].get("novos"), -_data_and((x[1].get("ultimo") or {}).get("data")).timestamp()
                              if (x[1].get("ultimo") or {}).get("data") else 0))
    com_nov = sum(1 for _, it in procs if it.get("novos"))
    linhas = [f"📌 <b>Acompanhamento processual</b> · {N.plural(len(procs), 'processo')}"
              + (f" · {com_nov} com novidade" if com_nov else ""),
              f"<i>Verificação automática: {', '.join(N.ACOMP_HORAS)} ({'seg a sex' if tuple(N.ACOMP_DIAS) == (0, 1, 2, 3, 4) else 'dias configurados'})"
              + (f" · última: {d['ultima_verificacao'][8:10]}/{d['ultima_verificacao'][5:7]} {d['ultima_verificacao'][11:16]}"
                 if d.get("ultima_verificacao") else "") + "</i>", ""]
    if not procs:
        linhas.append("Nenhum processo em acompanhamento. Toque em 📌 Adicionar ou mande "
                      "<code>/acompanhar 25.18.000003980-3 marcador opcional</code>. No cartão do processo também há o botão 📌.")
    # 2026-12-05.11 (dono): mantém os blocos inteiros e repete o marcador na página seguinte.
    cabecalho = linhas.copy()
    paginas, grupo = [], None
    agrupar = any(it.get("nota") for _, it in procs)
    for _, it in procs:
        bloco = []
        chave = (it.get("nota") or "").casefold()
        marcador = [(f"🏷️ <b>{N.h_(it['nota'])}</b>" if chave else "🏷️ <i>Sem marcador</i>") + "\n"] if agrupar else []
        bloco.append(N.identificacao_processo(it["numero"]))
        if it.get("em_caixa"):
            bloco.append("📥 Na caixa")
        ult = it.get("ultimo") or {}
        if ult:
            bloco.append(f"📍 {N.h_(it.get('unidade_atual', ''))}")
            bloco.append(f"📅 {ult.get('data', '')[:16]}")
            bloco.append(f"📋 Último andamento: <i>{N.h_(ult.get('descricao', '')[:160])}</i>")
        else:
            bloco.append("⏳ Ainda não verificado")
        if it.get("novos"):
            bloco.append(f"🆕 {N.plural(len(it['novos']), 'andamento novo', 'andamentos novos')}")
        divisor = [f"\n{N.modulo_resumo().DIVISOR}\n"] if grupo is not None else []
        trecho = divisor + (marcador if chave != grupo else []) + bloco
        if grupo is not None and len("\n".join(linhas + trecho)) > 3700:
            paginas.append("\n".join(linhas))
            linhas = cabecalho + marcador + bloco
        else:
            linhas += trecho
        grupo = chave
    paginas.append("\n".join(linhas))
    pagina = min(max(1, pagina), len(paginas))
    texto = paginas[pagina - 1]
    botoes = [[N.b("🔄 Verificar", "ac:verificar"), N.b("🆕 Adicionar", "ask:acompanhar")]]
    if com_nov:
        botoes.append([N.b(f"📋 Novidades ({com_nov})", "ac:novidades"), N.b("✅ Tudo visto", "ac:visto")])
    if procs:
        botoes.append([N.b("🏷️ Marcador", "ask:marcar"), N.b("✖️ Remover", "ask:desacompanhar")])
    botoes.append([N.b("◀️ Voltar", "aj:acompanhar"), N.b("🏠 Início", "aj:inicio")])
    if len(paginas) > 1:
        texto += f"\n\nPágina {pagina} de {len(paginas)}"
        navegacao = []
        if pagina > 1:
            navegacao.append(N.b("◀️ Anterior", f"ac:pagina:{pagina - 1}"))
        if pagina < len(paginas):
            navegacao.append(N.b("▶️ Próximo", f"ac:pagina:{pagina + 1}"))
        botoes.insert(0, navegacao)
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": botoes})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": botoes})


def acomp_texto_novidades(itens, max_linhas=5):
    blocos = []
    for dig, it, novos in itens:
        linhas = [N.identificacao_processo(it["numero"]),
                  f"📍 {N.h_(it.get('unidade_atual', ''))}"]
        if it.get("nota"):
            linhas.append(f"🏷️ <i>{N.h_(it['nota'])}</i>")
        if len(novos) == 1:                     # um só: numa linha, como na caixa
            a = novos[0]
            linhas.append("📋 Novo andamento: <i>" + " · ".join(N.h_(x) for x in (a.get("descricao", "")[:140],
                          a.get("data", "")[:16], a.get("unidade", "")) if x) + "</i>")
            blocos.append(N.com_assunto("\n".join(linhas)))
            continue
        linhas.append(f"🆕 {N.plural(len(novos), 'andamento novo', 'andamentos novos')}:")
        for a in novos[:max_linhas]:
            linhas.append("• " + " · ".join(N.h_(x) for x in (a.get("data", "")[:16], a.get("unidade", ""),
                                                             a.get("descricao", "")[:120]) if x))
        if len(novos) > max_linhas:
            linhas.append(f"… e mais {N.plural(len(novos) - max_linhas, 'andamento')}")
        blocos.append(N.com_assunto("\n".join(linhas)))
    return blocos


def acomp_ver_novidades():
    try:
        d = ler_acomp()
    except (OSError, ValueError) as e:
        _aviso_acomp_ilegivel(e)
        return
    itens = [(dig, it, it["novos"]) for dig, it in d["processos"].items() if it.get("novos")]
    if not itens:
        N.enviar("✅ Nenhuma novidade pendente no acompanhamento.",
                 botoes={"inline_keyboard": [[N.b("📌 Acompanhamento", "ac:painel"), N.b("🏠 Início", "aj:inicio")]]})
        return
    texto = N.modulo_resumo().limitar_itens("📌 <b>Novidades do acompanhamento</b>",
                                            acomp_texto_novidades(itens, 8), separador=N.modulo_resumo().ENTRE_ITENS)
    N.enviar(texto, html=True, botoes={"inline_keyboard": [[N.b("✅ Tudo visto", "ac:visto")],
                                                           [N.b("◀️ Voltar", "ac:painel"), N.b("🏠 Início", "aj:inicio")]]})


def acomp_marcar_visto(msg_id=None):
    with ACOMP_TRAVA:
        try:
            d = ler_acomp()
        except (OSError, ValueError) as e:
            _aviso_acomp_ilegivel(e, msg_id=msg_id)
            return
        for it in d["processos"].values():
            it["novos"] = []
        gravar_acomp(d)
    acomp_painel(msg_id)


def acomp_comparar(automatico, painel=None, problema=""):
    """Depois da coleta: compara cada processo acompanhado com o último andamento já visto."""
    with ACOMP_TRAVA:
        try:
            d = ler_acomp()
        except (OSError, ValueError) as e:
            _aviso_acomp_ilegivel(e, painel=painel)
            return
        com_novos, sem_dados = [], []
        for dig, it in d["processos"].items():
            reg = dados_do_processo(it["numero"])
            if not reg.get("andamentos"):
                sem_dados.append(it["numero"])
                continue
            novos = acomp_atualizar_item(it, reg)
            if novos:
                com_novos.append((dig, it, novos))
        d["ultima_verificacao"] = datetime.now().isoformat(timespec="minutes")
        gravar_acomp(d)
    N.evento("acompanhamento", processos=len(d["processos"]), com_novidade=len(com_novos), sem_dados=len(sem_dados),
           automatico=automatico, problema=problema[:120])
    resumo = N.modulo_resumo()
    extra = f"\n⚠️ {N.h_(problema)}" if problema else ""
    if sem_dados:
        aviso = resumo.limitar_itens(
            "⚠️ <b>Histórico indisponível</b>\nConfira o número e se você consegue abrir o processo no SEI.",
            [N.identificacao_processo(n) for n in sem_dados], 3200, separador=resumo.ENTRE_ITENS)
        if painel:
            extra += "\n" + aviso
        else:
            N.enviar(aviso, html=True, chat=N.CHAT_ID)
    if com_novos:
        if painel:
            painel.concluir(f"{N.plural(len(com_novos), 'processo')} com andamento novo." + extra)
        texto = resumo.limitar_itens(f"📌 <b>Acompanhamento: andamento novo em {N.plural(len(com_novos), 'processo')}</b>",
                                      acomp_texto_novidades(com_novos), separador=resumo.ENTRE_ITENS)
        N.enviar(texto, html=True, chat=N.CHAT_ID,
               botoes={"inline_keyboard": [[N.b("✅ Tudo visto", "ac:visto"), N.b("📌 Acompanhamento", "ac:painel")]]})
    elif painel:
        painel.concluir(f"Nenhum andamento novo: {N.plural(len(d['processos']), 'processo acompanhado', 'processos acompanhados')}." + extra)
    elif problema:
        N.enviar(f"⚠️ Não consegui verificar o acompanhamento no SEI ({problema}). Tento de novo no próximo horário.", chat=N.CHAT_ID)


def acomp_conferir(automatico=False, rodadas=()):
    """Coleta no SEI os processos acompanhados (os conferidos há pouco pela varredura não são reabertos)
    e avisa os andamentos novos. Automático: só manda mensagem se houver novidade."""
    if not automatico:
        return FP.pedir("verificação do acompanhamento", _acomp_conferir, False,
                        permissao=lambda nivel: nivel == "admin")
    if not N.tarefa.ocupada():
        return _acomp_conferir(True, rodadas)


def _acomp_conferir(automatico, rodadas=()):
    try:
        d = ler_acomp()
    except (OSError, ValueError) as e:
        _aviso_acomp_ilegivel(e)
        return
    if not d["processos"]:
        if not automatico:
            acomp_painel()
        return
    agora, numeros = datetime.now(), []
    r = N.modulo_resumo()
    for it in d["processos"].values():
        e = r.estado_do_processo(it["numero"])
        quando = e.get("verificado_em") or e.get("coletado_em") or ""
        try:
            fresco = quando and agora - datetime.fromisoformat(quando) < timedelta(minutes=N.ACOMP_FRESCO_MIN)
        except ValueError:
            fresco = False
        if not fresco:
            numeros.append(it["numero"])
    if not numeros:
        acomp_comparar(automatico)
        return
    painel = None
    if not automatico:
        painel = N.Painel(f"Acompanhamento processual · {N.plural(len(numeros), 'processo')} no SEI", "📌")
        painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", forcar=True)

    def ao_ler(linha):
        m = re.match(r"\[(\d+)/(\d+)\]\s+(\S+)", linha)
        if m and painel:
            painel.atualizar((int(m.group(1)) - 1) / int(m.group(2)), etapa=f"Etapa {m.group(1)} de {m.group(2)}: lendo o processo",
                             detalhe=m.group(3))

    def fim(codigo, ultimas):
        # 12/12 (dono): devolve ao relógio a rodada que não conseguiu usar o Chrome.
        if automatico and codigo == 6:
            with ACOMP_TRAVA:
                try:
                    dados = ler_acomp()
                except (OSError, ValueError) as e:
                    N.evento("erro", onde="ler_acomp", erro=repr(e)[:200])
                    return
                dados["rodadas"] = [h for h in dados["rodadas"] if h not in rodadas]
                dados["tentar_apos"] = time.time() + 120
                gravar_acomp(dados)
            return
        if codigo == 8:
            aviso = SC.explicar_coleta(codigo, ultimas)[0]
            if painel:
                painel.concluir(aviso, "⚠️")
            else:
                N.enviar("⚠️ " + aviso, chat=N.CHAT_ID)
            return
        problema = ""
        if codigo in (3, 4):
            problema = SC.explicar_coleta(codigo, ultimas)[0]
            if not automatico:
                SC.avisar_erro_admin(codigo, ultimas)
        elif codigo == 6:
            problema = "o navegador do SEI estava ocupado com outra tarefa"
        elif codigo != 0 and not (automatico and any(x.startswith("COM_ERRO:") for x in ultimas)):
            # no automático, um processo sem acesso não vira aviso a cada horário: os demais foram conferidos
            problema = f"a leitura no SEI terminou com erro (código {codigo})"
        acomp_comparar(automatico, painel, N.sem_tags(problema))

    N.rodar_em_segundo_plano("acompanhamento processual", [N.PY, "sei_caixa.py", *numeros], fim, ao_ler=ao_ler,
                           painel=painel)


def acomp_relogio(agora):
    """Verificações automáticas do acompanhamento (ACOMP_HORAS), fora da rotina e sem tarefa em curso."""
    if not N.ACOMP_ATIVO or agora.weekday() not in N.ACOMP_DIAS:
        return
    try:
        d = ler_acomp()
    except (OSError, ValueError) as e:
        N.evento("erro", onde="ler_acomp", erro=repr(e)[:200])
        return
    if not d["processos"] or time.time() < d.get("tentar_apos", 0):
        return
    # Horário perdido (robô fora do ar) é feito na volta, no mesmo dia; vários perdidos viram uma conferência só.
    perdidas = [f"{agora.date().isoformat()} {h}" for h in N.ACOMP_HORAS
                if datetime.combine(agora.date(), N._hm(h)) <= agora
                and f"{agora.date().isoformat()} {h}" not in d["rodadas"]]
    if perdidas:
        if N.tarefa.ocupada() or RT.ROTINA.get("em_curso"):
            return                                  # tenta de novo em 30 s
        with ACOMP_TRAVA:
            try:
                d = ler_acomp()
            except (OSError, ValueError) as e:
                N.evento("erro", onde="ler_acomp", erro=repr(e)[:200])
                return
            d["rodadas"] = (d["rodadas"] + perdidas)[-30:]
            gravar_acomp(d)
        N.em_thread(acomp_conferir, True, perdidas)


def acompanhado(digitos):
    try:
        return so_digitos(digitos) in ler_acomp()["processos"]
    except Exception:
        return False


def tratar_acomp(resto, msg_id):
    acao, _, arg = resto.partition(":")
    if acao == "painel":
        acomp_painel(msg_id)
    elif acao == "pagina" and re.fullmatch(r"[0-9]{1,9}", arg):
        acomp_painel(msg_id, int(arg))
    elif acao == "verificar":
        acomp_conferir(False)
    elif acao == "novidades":
        acomp_ver_novidades()
    elif acao == "visto":
        acomp_marcar_visto(msg_id)
    elif acao == "add" and arg:
        acomp_adicionar(arg)
    elif acao == "rm" and arg:
        acomp_remover(arg)


ARQ_RELATORIO = N.BASE / "estado" / "_relatorio.json"     # semanas já enviadas
RELATORIO_TRAVA = threading.Lock()


def modulo_relatorio():
    import importlib, sei_relatorio
    return N._recarregar(sei_relatorio)


def destinatarios_relatorio():
    """O administrador e quem estiver marcado (👥 Usuários › 📊 Receber o relatório semanal)."""
    chats = [N.CHAT_ID]
    for c, u in US.ler_usuarios()["usuarios"].items():
        if u.get("relatorio") and US.recebe_relatorios(u, caixa=sei_unidades.ativa()) and not u.get("suspenso") and str(c).lstrip("-").isdigit() \
                and int(c) != N.CHAT_ID:
            chats.append(int(c))
    return chats


def pode_entregar_relatorio(chat, caixa):
    if chat == N.CHAT_ID:
        return True
    u = US.ler_usuarios()["usuarios"].get(str(chat)) or {}
    return US.recebe_relatorios(u, caixa=caixa)


def recorte_ainda_autorizado(chat, filtro):
    return pode_entregar_relatorio(chat, sei_unidades.ativa()) and (
        filtro is None or filtro.visiveis <= US.filtro_exportacao(chat).visiveis)


def enviar_pdf(chat, caminho, legenda):
    try:
        N.api("sendDocument", {"chat_id": chat, "caption": legenda[:1000], "parse_mode": "HTML"}, arquivo=caminho,
            timeout=180)
        return True
    except Exception as e:
        print(f"(relatório para {chat}: {e})", flush=True)
        return False


def legenda_relatorio(ini, geral=False):
    fim = ini + timedelta(days=6)
    return (f"📊 <b>Relatório semanal da {N.modulo_resumo().UNIDADE}</b>\n{ini:%d/%m} a {fim:%d/%m/%Y}: painel da gestão "
            "com comparativos, fluxo, lead e cycle time, capacidade e qualidade (erro, retorno, conformidade), "
            + ("" if geral else "a equipe com férias e licenças, ")
            + "as aprovações de projeto concluídas (com mapa) e os pontos de atenção.")


def legenda_semanal(rel, ini, opcoes, geral=False):
    """2026-12-07.4 (dono): a legenda do PDF é o resumo com os pontos principais (dá para ler sem abrir o PDF)."""
    try:
        return (f"📊 <b>Relatório semanal da {N.modulo_resumo().UNIDADE}</b>\n{N.h_(rel.resumo_semana(ini, **opcoes))}\n\n"
                "📎 Gráficos, listas e comparativos no PDF.")
    except Exception as e:
        N.evento("erro", onde="resumo do semanal", erro=repr(e)[:200])
        return legenda_relatorio(ini, geral)


def _estado_relatorio(arq):
    return arq if sei_unidades.ativa() == sei_unidades.PADRAO else sei_unidades.raiz() / "estado" / arq.name


def _caixas_de_envio(destinatarios):
    for sigla in sei_unidades.perfis():
        with sei_unidades.usar(sigla):
            enviar = sigla in (sei_unidades.PADRAO, *N.RELATORIO_CAIXAS_ADMIN) or any(c != N.CHAT_ID for c in destinatarios())
        if enviar:
            yield sigla


def _estado_relatorio_semanal():
    try:
        return N.modulo_resumo().ler_json_objeto(_estado_relatorio(ARQ_RELATORIO), opcional=True)
    except (OSError, ValueError):
        return None


def ler_relatorio_semanal():
    """Semanas já enviadas, ou None se o arquivo existe e não dá para ler (não reenvia às cegas)."""
    est = _estado_relatorio_semanal()
    return None if est is None else est.get("enviados", [])


def marcar_relatorio_semanal(ini):
    est = _estado_relatorio_semanal()
    if est is None:
        return
    feitos = est.get("enviados", [])
    semana = ini.isoformat()
    if semana not in feitos:
        est["enviados"] = (feitos + [semana])[-60:]
        N._gravar_json_atomico(_estado_relatorio(ARQ_RELATORIO), est)


def gerar_e_enviar_relatorio(ini=None, chats=None, automatico=False):
    """Gera e entrega o semanal com o recorte vigente de cada destinatário."""
    with RELATORIO_TRAVA:
        rel = modulo_relatorio()
        ini = ini or rel.semana_anterior()[0]
        semana = ini.isoformat()
        chats_informados = chats is not None
        caixa = sei_unidades.ativa()
        est_sem = _estado_relatorio_semanal() if automatico else None
        entregues_ant = set(((est_sem or {}).get("entregues") or {}).get(semana) or [])
        pendentes_ant = list(((est_sem or {}).get("pendentes") or {}).get(semana) or [])
        if chats_informados:
            chats = list(chats)
        elif automatico and pendentes_ant:
            chats = [c for c in pendentes_ant if pode_entregar_relatorio(c, caixa)]
        else:
            chats = destinatarios_relatorio()
        if automatico is True and entregues_ant:
            chats = [c for c in chats if c not in entregues_ant]
        enviados, pendentes, entregues_ok = 0, [], []
        for chat in chats:
            if not pode_entregar_relatorio(chat, caixa):
                continue
            opcoes = None
            ok_env = False
            filtro = None
            try:
                filtro = US.filtro_exportacao(chat)
                opcoes = {} if filtro is None else {"pode_ver": filtro}
                with tempfile.TemporaryDirectory(prefix="jasei-semanal-") as pasta:
                    destino = {} if filtro is None else {"diretorio": Path(pasta)}
                    caminho, erro = rel.gerar(ini, **opcoes, **destino)
                    if caminho:
                        # 2026-12-22 (auditoria): monta a legenda antes da última verificação de autorização.
                        legenda = legenda_semanal(rel, ini, opcoes or {}, geral=filtro is not None)
                        if recorte_ainda_autorizado(chat, filtro):
                            ok_env = bool(enviar_pdf(chat, caminho, legenda))
                            enviados += int(ok_env)
            except Exception as e:
                caminho, erro = None, repr(e)[:300]
            N.evento("relatorio", semana=semana, ok=bool(caminho and ok_env), automatico=automatico, erro=(erro or "")[:300])
            if ok_env:
                entregues_ok.append(chat)
                continue
            if caminho and not recorte_ainda_autorizado(chat, filtro):
                continue
            if automatico and automatico != "repeticao" and pode_entregar_relatorio(chat, caixa):
                pendentes.append(chat)
            if not caminho:
                try:
                    aviso = " Tento de novo em 1 h." if chat in pendentes else ""
                    N.enviar(f"⚠️ Não consegui gerar o relatório semanal ({ini:%d/%m}).{aviso}\n"
                             f"<code>{N.h_(erro or '')[:800]}</code>", html=True, chat=N.CHAT_ID)
                except Exception as e:
                    N.evento("erro", onde="aviso de falha do relatório semanal", erro=repr(e)[:300])
                if automatico and opcoes is not None:
                    try:
                        if recorte_ainda_autorizado(chat, filtro):
                            txt = rel.texto_semana(ini, **opcoes)
                            if recorte_ainda_autorizado(chat, filtro):
                                N.enviar(f"📊 <b>Relatório semanal da {caixa}</b> (o PDF falhou; resumo em texto)\n"
                                         f"{N.h_(txt)}", chat=chat, html=True)
                    except Exception as e:
                        N.evento("relatorio", semana=semana, ok=False, texto=False, erro=repr(e)[:200])
        if pendentes:
            def tentar_de_novo():
                with sei_unidades.usar(caixa):
                    gerar_e_enviar_relatorio(ini, pendentes, automatico="repeticao")

            timer = threading.Timer(3600, tentar_de_novo)
            timer.daemon = True
            timer.start()
        if automatico and est_sem is not None:
            # 2026-12-22 (auditoria): guarda entregues e pendentes por destinatário sem reenviar a quem já recebeu.
            ent_map = dict(est_sem.get("entregues") or {})
            pend_map = dict(est_sem.get("pendentes") or {})
            ent_sem = sorted(entregues_ant | set(entregues_ok))
            pend_sem = [c for c in dict.fromkeys([x for x in pendentes_ant if x not in chats] + pendentes)
                        if c not in ent_sem and pode_entregar_relatorio(c, caixa)]
            if ent_sem:
                ent_map[semana] = ent_sem
            if pend_sem:
                pend_map[semana] = pend_sem
            else:
                pend_map.pop(semana, None)
            feitos = list(est_sem.get("enviados") or [])
            if not pend_sem and (ent_sem or enviados) and semana not in feitos:
                feitos = (feitos + [semana])[-60:]
            est_sem["enviados"] = feitos
            if ent_map:
                est_sem["entregues"] = dict(list(ent_map.items())[-20:])
            else:
                est_sem.pop("entregues", None)
            if pend_map:
                est_sem["pendentes"] = pend_map
            else:
                est_sem.pop("pendentes", None)
            N._gravar_json_atomico(_estado_relatorio(ARQ_RELATORIO), est_sem)
        if automatico or len(chats) > 1:
            N.enviar(f"📊 Relatório semanal ({ini:%d/%m}) enviado para {enviados} de {N.plural(len(chats), 'destinatário')}.",
                     chat=N.CHAT_ID)
        elif not enviados:
            N.enviar(f"⚠️ Não consegui entregar o relatório semanal ({ini:%d/%m}).", chat=N.CHAT_ID)
        return enviados > 0


def tela_relatorio(msg_id=None):
    """🛡️ Administração › 📑 Relatórios: quando vão, para quem, e os botões de gerar e reenviar."""
    nomes = [US.nome_de(c) for c in destinatarios_relatorio()]
    nomes_d = [US.nome_de(c) for c in destinatarios_relatorio_diario()]
    dia = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"][N.RELATORIO_DIA]
    corte = ler_relatorio_diario().get("corte", "")
    texto = (f"📊 <b>Relatórios da {sei_unidades.ativa()}</b>\n\n"
             f"📊 <b>Relatório semanal da gestão</b> (PDF)\n"
             f"{'✅ Envio automático: toda ' + dia + ' às ' + N.RELATORIO_HORA if N.RELATORIO_ATIVO else '🛑 Envio automático desligado'}"
             f", com a semana anterior.\n👤 Recebem: <b>{N.h_(', '.join(nomes))}</b>\n\n"
             f"📅 <b>Relatório diário</b> (mensagem e PDF quando disponível): chegadas, saídas (a resposta estava "
             f"correta?) e o que foi produzido na {sei_unidades.ativa()} no dia útil anterior.\n"
             f"{'✅ Envio automático: de segunda a sexta (dias úteis) às ' + N.RELATORIO_DIARIO_HORA if N.RELATORIO_DIARIO_ATIVO else '🛑 Envio automático desligado'}"
             f"{' · último até ' + corte[8:10] + '/' + corte[5:7] + ' ' + corte[11:16] if corte else ''}\n"
             f"👤 Recebem: <b>{N.h_(', '.join(nomes_d))}</b>\n"
             f"📅 <b>Mensal</b> (PDF): {'no 1º dia útil do mês, junto com o diário' if N.RELATORIO_MENSAL_ATIVO else 'desligado'}. "
             f"<b>Anual</b> (PDF): {'no 1º dia útil a partir de 2 de janeiro' if N.RELATORIO_ANUAL_ATIVO else 'desligado'}; "
             "vão para quem recebe o diário (o anual também para quem recebe o semanal).\n"
             "<i>Para incluir alguém: 👤 Usuários e convites › a pessoa › 📊 (semanal) ou 📅 (diário).</i>\n\n"
             "📄 <b>… para mim</b>: só neste chat · 📤 <b>… a todos</b>: para todos que recebem\n"
             "<i>Outra semana: /relatorio AAAA-MM-DD (a segunda-feira dela). Outro dia: /relatorio dia AAAA-MM-DD. "
             "Outro mês: /relatorio mes AAAA-MM. Outro ano: /relatorio ano AAAA.</i>")
    botoes = {"inline_keyboard": [[N.b("📥 Semanal p/ mim", "rl:eu"), N.b("📤 Semanal p/ todos", "rl:todos")],
                                  [N.b("📥 Diário p/ mim", "rl:dia"), N.b("📤 Diário p/ todos", "rl:dia_todos")],
                                  [N.b("📅 Mensal", "rl:mes"), N.b("📅 Anual", "rl:ano")],
                                  [N.b("◀️ Admin", "aj:admin"), N.b("🏠 Início", "aj:inicio")]]}
    if msg_id:
        N.editar(msg_id, texto, botoes=botoes)
    else:
        N.enviar(texto, html=True, botoes=botoes)


def cmd_relatorio(texto):
    """/relatorio: gera o da semana anterior e manda só para você. /relatorio enviar: manda a todos os
    destinatários. /relatorio AAAA-MM-DD: semana que começa nessa segunda.
    /relatorio dia: o relatório diário da última varredura (/relatorio dia AAAA-MM-DD: o daquele dia).
    /relatorio mes [AAAA-MM]: o mensal (padrão: o mês anterior). /relatorio ano [AAAA]: o anual (padrão: o anterior)."""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", texto)
    todos = bool(re.search(r"\benviar\b|\btodos\b", texto, re.I))
    for tipo, pad in (("mensal", r"\bm[eê]s\b|\bmensal\b"), ("anual", r"\bano\b|\banual\b")):
        if re.search(pad, texto, re.I):
            mm = re.search(r"\b(\d{4})(?:-(\d{2}))?\b", texto)
            ini = (date(int(mm[1]), int(mm[2] or 1), 1) if mm and (mm[2] or tipo == "anual") else None)
            nomes = [US.nome_de(c) for c in destinatarios_relatorio_periodo(tipo)]
            N.enviar(f"📅 Gerando o relatório {tipo} em PDF (cerca de 1 min)…"
                   + (f" Vai para: {', '.join(nomes)}." if todos else ""))
            N.em_thread(gerar_e_enviar_relatorio_periodo, tipo, ini, None if todos else [N.chat_atual()])
            return
    if re.search(r"\bdi[aá]ri[oa]\b|\bdia\b|\bhoje\b|\bontem\b", texto, re.I):
        dia = datetime.strptime(m.group(1), "%Y-%m-%d").date() if m else None
        nomes = [US.nome_de(c) for c in destinatarios_relatorio_diario()]
        N.enviar("📅 Montando o relatório diário…" + (f" Vai para: {', '.join(nomes)}." if todos else ""))
        N.em_thread(gerar_e_enviar_relatorio_diario, None if todos else [N.chat_atual()], False, dia)
        return
    ini = None
    if m:
        ini = datetime.strptime(m.group(1), "%Y-%m-%d").date()
        ini -= timedelta(days=ini.weekday())
    nomes = [US.nome_de(c) for c in destinatarios_relatorio()]
    N.enviar("📊 Gerando o relatório semanal em PDF (cerca de 1 min)…"
           + (f" Vai para: {', '.join(nomes)}." if todos else ""))
    N.em_thread(gerar_e_enviar_relatorio, ini, None if todos else [N.chat_atual()])


ARQ_RELATORIO_DIARIO = N.BASE / "estado" / "_relatorio_diario.json"   # dia do último envio e até onde ele foi (corte)
RELATORIO_DIARIO_TRAVA = threading.Lock()


def modulo_relatorio_diario():
    import importlib, sei_relatorio, sei_relatorio_diario
    N._recarregar(sei_relatorio)
    return N._recarregar(sei_relatorio_diario)


def destinatarios_relatorio_diario():
    """O administrador e quem estiver marcado (👥 Usuários › 📅 Receber o relatório diário)."""
    chats = [N.CHAT_ID]
    for c, u in US.ler_usuarios()["usuarios"].items():
        if u.get("relatorio_diario") and US.recebe_relatorios(u, caixa=sei_unidades.ativa()) and not u.get("suspenso") \
                and str(c).lstrip("-").isdigit() and int(c) != N.CHAT_ID:
            chats.append(int(c))
    return chats


def ler_relatorio_diario():
    try:
        return json.loads(_estado_relatorio(ARQ_RELATORIO_DIARIO).read_text(encoding="utf-8"))
    except Exception:
        return {}


def gravar_relatorio_diario(**campos):
    d = {**ler_relatorio_diario(), **campos}
    for chave, valor in list(d.items()):
        if chave == "pendentes" and not valor:
            d.pop(chave, None)
    try:
        N._gravar_json_atomico(_estado_relatorio(ARQ_RELATORIO_DIARIO), d)
    except Exception as e:
        print(f"(não gravei o estado do relatório diário: {e})")


def proxima_varredura_txt(agora=None):
    """Quando a rotina noturna roda de novo (ROTINA_DIAS, ROTINA_HORA), em texto."""
    agora = agora or datetime.now()
    nomes = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    for k in range(0, 15):                       # 15: feriado prolongado
        d = agora.date() + timedelta(days=k)
        if d.weekday() in N.ROTINA_DIAS and N.noite_de_expediente(d) and (k or agora.time() < N._hm(N.ROTINA_HORA)):
            return ("hoje" if not k else "amanhã" if k == 1 else nomes[d.weekday()]) + f" às {N.ROTINA_HORA}"
    return "na próxima rotina"


def varredura_em_curso():
    return bool((RT.ROTINA.get("em_curso") and RT.ROTINA.get("etapa") == "varredura") or re.search(r"varredura", N.tarefa.nome))


def legenda_diario(pdf):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", pdf.name)
    return (f"📅 Relatório diário da {N.modulo_resumo().UNIDADE}" + (f" · {m[3]}/{m[2]}/{m[1]}" if m else "")
            + " (PDF para arquivar ou repassar)")


def _arq_foto_uso():
    return N.BASE / "estado" / "_uso_contas_dia.json"


def _uso_semana_por_conta():
    """{pid: {"semana", "vira", "janela"}} das contas ligadas; sem leitura válida, {"semana": None}."""
    from jasei.ia import catalogo, cotas

    cfg = catalogo.ler_piloto()
    leituras = cotas.leituras()
    atuais = {}
    for pid in cfg["contas"]:
        if not catalogo.conta_ligada(cfg, pid):
            continue
        leitura = leituras.get(pid)
        if (not leitura or not cotas._leitura_valida(leitura)
                or not isinstance(leitura.get("semana"), (int, float))):
            atuais[pid] = {"semana": None}
            continue
        vira = leitura.get("semana_vira")
        atuais[pid] = {"semana": float(leitura["semana"]), "vira": vira.isoformat() if vira else None,
                       "janela": leitura.get("janela")}
    return atuais


def enviar_gestao_tokens(horas=24, *, automatico=False):
    """Envie ao administrador o uso das IAs: gasto de cada conta desde ontem e os tokens do dia.
    17/12/2026 (dono): a foto do uso só avança no envio automático, junto com o relatório diário."""
    try:
        import sei_tokens

        T = N._recarregar(sei_tokens)
        variacao, desde = None, None
        try:
            atuais = _uso_semana_por_conta()
            arq = _arq_foto_uso()
            foto = json.loads(arq.read_text(encoding="utf-8")) if arq.is_file() else {}
            variacao = T.linhas_variacao(atuais, foto.get("contas"))
            desde = datetime.fromisoformat(foto["em"]) if foto.get("em") else None
            validas = {pid: a for pid, a in atuais.items() if a["semana"] is not None}
            if automatico and validas:
                # sem leitura hoje, guarda a de ontem: o gasto de amanhã sai sobre a última leitura boa
                N._gravar_json_atomico(_arq_foto_uso(), {"em": datetime.now().isoformat(timespec="minutes"),
                                                          "contas": {**(foto.get("contas") or {}), **validas}})
        except Exception as e:
            N.evento("erro", onde="uso_contas_dia", erro=repr(e)[:300])
        N.enviar(T.relatorio(horas, variacao=variacao, desde_foto=desde), html=True, chat=N.CHAT_ID)
    except Exception as e:
        N.enviar(f"⚠️ Não consegui montar o relatório de tokens. Peça de novo com /tokens.\n<code>{N.h_(repr(e))[:300]}</code>", html=True, chat=N.CHAT_ID)


def _gestao_ia_diario():
    from jasei.ia import saude

    try:
        fila = RT.resumo_fila_aprofundamento()
    except (OSError, ValueError) as erro:
        N.evento("erro", onde="fila_aprofundamento_diario", erro=repr(erro)[:300])
        fila = None
    return {"fila": fila, "problemas": saude.problemas()}


def gerar_e_enviar_relatorio_diario(chats=None, automatico=False, dia=None):
    """Monta as mensagens e o PDF (sei_relatorio_diario.py) e manda. Automático: a janela começa no corte do último
    relatório enviado e o corte avança; sem varredura nova, avisa uma vez. Manual: a última janela (ou a do dia
    pedido), só para quem pediu ou para todos, sem mexer no corte."""
    def alerta_prazos(filtro=None):
        try:
            resumo = N.modulo_resumo()
            return resumo.alerta_prazos(**({"pode_ver": filtro, "geral": True} if filtro is not None else {}))
        except Exception as e:
            N.evento("erro", onde="alerta_prazos", erro=repr(e)[:300])
            return ""

    with RELATORIO_DIARIO_TRAVA, tempfile.TemporaryDirectory(prefix="jasei-diario-") as pasta_dono:
        chats = chats or destinatarios_relatorio_diario()
        so_dono = set(chats) == {N.CHAT_ID}
        mod_d = modulo_relatorio_diario()
        opcoes = ({"destinatario": N.CHAT_ID, "diretorio": Path(pasta_dono), "gestao_ia": _gestao_ia_diario}
                  if so_dono else {})
        est = ler_relatorio_diario()
        pendentes = dict(est.get("pendentes") or {})
        desde = None
        desde_ini_txt = ""
        if automatico and est.get("corte"):
            try:
                desde = datetime.fromisoformat(est["corte"])
                desde_ini_txt = est["corte"]
            except ValueError:
                desde = None
        if automatico and not desde:
            try:
                j_ini = mod_d.janela(desde=None, dia=dia)
                if j_ini:
                    desde_ini_txt = j_ini[0]["corte"].isoformat(timespec="minutes")
            except Exception:
                desde_ini_txt = ""
        try:
            msgs, corte, pdf = mod_d.gerar(      # 02/12 (dono): o automático vai só em mensagens
                desde=desde, dia=dia, pdf=not automatico, alerta_prazos=alerta_prazos, **opcoes)
            erro = "" if msgs else str(corte)
        except Exception as e:
            msgs, corte, pdf, erro = None, None, None, type(e).__name__ if so_dono else repr(e)[:300]
        N.evento("relatorio_diario", ok=bool(msgs), automatico=automatico, erro=erro[:300], pdf=bool(pdf),
               corte=corte.isoformat(timespec="minutes") if msgs else "")
        so_pendentes = False
        if not msgs and erro == "sem varredura nova":
            if automatico and pendentes:
                so_pendentes = True
            else:
                if not automatico:
                    N.enviar(f"📅 Ainda não há duas varreduras completas da caixa para comparar. A próxima é {proxima_varredura_txt()}.", chat=chats[0])
                elif est.get("aviso_corte") != est.get("corte"):
                    gravar_relatorio_diario(aviso_corte=est.get("corte"))
                    c = est.get("corte", "")
                    aviso = ("📅 <b>Relatório diário</b>: sem varredura nova da caixa"
                             + (f" desde {c[8:10]}/{c[5:7]} {c[11:16]}" if c else "")
                             + f". A rotina da noite volta {proxima_varredura_txt()}; a movimentação acumulada vai no relatório seguinte.")
                    for ch in chats:
                        N.enviar(aviso, html=True, chat=ch)
                if automatico:
                    gravar_relatorio_diario(dia=date.today().isoformat())         # sem varredura: nada a reenviar hoje
                return False
        if not msgs and not so_pendentes:
            N.enviar(f"⚠️ Não consegui montar o relatório diário. Peça de novo com /relatorio dia.\n<code>{N.h_(erro)[:800]}</code>", html=True, chat=N.CHAT_ID)
            return False
        caixa = sei_unidades.ativa()
        chats_alvo = [ch for ch in chats if str(ch) in pendentes] if so_pendentes else chats
        enviados = 0
        for ch in chats_alvo:
            if not pode_entregar_relatorio(ch, caixa):
                pendentes.pop(str(ch), None)
                continue
            pend_ch = pendentes.get(str(ch)) if automatico else None
            desde_ch, desde_ch_txt = desde, desde_ini_txt
            if pend_ch is not None:
                desde_ch_txt = pend_ch.get("desde") or ""
                try:
                    desde_ch = datetime.fromisoformat(desde_ch_txt) if desde_ch_txt else None
                except ValueError:
                    desde_ch = None
            with tempfile.TemporaryDirectory(prefix="jasei-diario-") as pasta:
                ok = False
                pdf_ok = False
                msgs_ch, pdf_ch = None, None
                try:
                    filtro = US.filtro_exportacao(ch)
                    msgs_ch, pdf_ch = (None, None) if so_pendentes else (msgs, pdf)
                    if ch == N.CHAT_ID and (not so_dono or so_pendentes or desde_ch != desde):
                        msgs_ch, _, pdf_ch = mod_d.gerar(
                            desde=desde_ch, dia=dia, pdf=not automatico, alerta_prazos=alerta_prazos,
                            destinatario=ch, diretorio=Path(pasta), gestao_ia=_gestao_ia_diario)
                    elif filtro is not None:
                        msgs_ch, _, pdf_ch = mod_d.gerar(
                            desde=desde_ch, dia=dia, pdf=not automatico, alerta_prazos=lambda: alerta_prazos(filtro),
                            pode_ver=filtro, diretorio=Path(pasta))
                    elif so_pendentes or desde_ch != desde:
                        msgs_ch, _, pdf_ch = mod_d.gerar(
                            desde=desde_ch, dia=dia, pdf=not automatico, alerta_prazos=alerta_prazos)
                    if not msgs_ch or not recorte_ainda_autorizado(ch, filtro):
                        if not pode_entregar_relatorio(ch, caixa):
                            pendentes.pop(str(ch), None)
                        continue
                    ok = all((res := N.enviar(texto, html=True, chat=ch, enriquecer=filtro is None, botoes=botoes))
                             is not None and res is not False for texto, botoes in msgs_ch)
                    pdf_ok = bool(pdf_ch and enviar_pdf(ch, pdf_ch, legenda_diario(pdf_ch)))
                except Exception as e:
                    N.evento("erro", onde="entrega_relatorio_diario",
                             erro=type(e).__name__ if ch == N.CHAT_ID else repr(e)[:300])
            if not automatico and pdf_ch:
                ok = pdf_ok and ok
            if ok:
                enviados += 1
                if automatico:
                    pendentes.pop(str(ch), None)
            elif automatico and pode_entregar_relatorio(ch, caixa):
                # 2026-12-22 (auditoria): guarda a janela pendente por destinatário, preservando o corte mais antigo.
                if _vale_repetir(f"diário {date.today()}", ch):
                    pendentes.setdefault(str(ch), {"desde": desde_ch_txt})
                else:
                    pendentes.pop(str(ch), None)
        if not pdf and not automatico and not so_pendentes:
            N.enviar("⚠️ As mensagens do relatório diário foram enviadas, mas o PDF não saiu (erro na montagem do PDF).", chat=N.CHAT_ID)
        if automatico:
            campos = {"pendentes": pendentes}
            if not so_pendentes and enviados:
                campos.update(corte=corte.isoformat(timespec="minutes"), dia=date.today().isoformat())
            if enviados or pendentes != (est.get("pendentes") or {}):
                gravar_relatorio_diario(**campos)
        if len(chats_alvo) > 1 and not so_pendentes:
            N.enviar(f"📅 Relatório diário enviado para {enviados} de {N.plural(len(chats_alvo), 'destinatário')}.", chat=N.CHAT_ID)
        if N.CHAT_ID in chats_alvo and not so_pendentes:
            enviar_gestao_tokens(automatico=automatico)   # 2026-10-30.1: só para o administrador
        return enviados > 0


_TENTOU = {}


_FALHAS_ENTREGA = Counter()


def _vale_repetir(relatorio, chat):
    """Até 5 falhas de entrega por pessoa e relatório: quem bloqueou o robô não faz o relatório ser refeito o dia todo.
    shortcut: a contagem recomeça no reinício do robô; gravar no estado se isso incomodar."""
    chave = (sei_unidades.ativa(), relatorio, str(chat))
    _FALHAS_ENTREGA[chave] += 1
    if _FALHAS_ENTREGA[chave] < 5:
        return True
    N.evento("erro", onde="desistiu da entrega", relatorio=relatorio, chat=chat)
    return False


def _espera(chave, minutos=10):
    """True se `chave` foi tentada há menos de N min: a marca de "enviado" só sai depois do envio, então a falha
    é repetida na volta do relógio, no máximo uma vez a cada N min (não a cada 30 s)."""
    agora = time.time()
    if agora - _TENTOU.get(chave, 0) < minutos * 60:
        return True
    _TENTOU[chave] = agora
    return False


def relatorio_diario_relogio(agora):
    """Dia útil a partir de RELATORIO_DIARIO_HORA, uma vez. Sábado, domingo e feriado não têm relatório (não há
    expediente a relatar): o que acontecer neles vai no do próximo dia útil. Varredura em curso: espera por ela até
    RELATORIO_DIARIO_ESPERA_MIN. Robô fora do ar no horário: vai na volta. No 1º dia útil do mês vai também o
    mensal; a partir de 2 de janeiro, o anual."""
    if not N.RELATORIO_DIARIO_ATIVO or agora.time() < N._hm(N.RELATORIO_DIARIO_HORA):
        return
    if RELATORIO_DIARIO_TRAVA.locked() or not modulo_relatorio().dia_util(agora.date()):
        return
    import jasei.mensagem_do_dia as MD
    if not MD.concluida_hoje(agora):             # primeiro o bom dia, depois as entradas e saídas
        return
    limite = datetime.combine(agora.date(), N._hm(N.RELATORIO_DIARIO_HORA)) + timedelta(minutes=N.RELATORIO_DIARIO_ESPERA_MIN)
    if varredura_em_curso() and agora < limite:
        return
    caixas = []
    for sigla in list(_caixas_de_envio(destinatarios_relatorio_diario)):
        with sei_unidades.usar(sigla):
            est_d = ler_relatorio_diario()
            if (est_d.get("dia") != agora.date().isoformat() or est_d.get("pendentes")) and not _espera(f"diario:{sigla}"):
                caixas.append(sigla)
    if not caixas:
        return

    def diario_e_periodos():
        for sigla in caixas:
            with sei_unidades.usar(sigla):
                gerar_e_enviar_relatorio_diario(None, True)
                relatorios_de_periodo_devidos(agora.date())
    N.em_thread(diario_e_periodos)


ARQ_RELATORIO_PERIODO = N.BASE / "estado" / "_relatorio_periodo.json"   # meses e anos já enviados
RELATORIO_PERIODO_TRAVA = threading.RLock()


def modulo_relatorio_periodo():
    import importlib, sei_relatorio, sei_relatorio_periodo
    N._recarregar(sei_relatorio)
    return N._recarregar(sei_relatorio_periodo)


def ler_relatorio_periodo():
    try:
        d = json.loads(_estado_relatorio(ARQ_RELATORIO_PERIODO).read_text(encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("mensal", [])
    d.setdefault("anual", [])
    return d


def destinatarios_relatorio_periodo(tipo):
    """Mensal: quem recebe o diário (vai junto). Anual: quem recebe o diário ou o semanal."""
    chats = destinatarios_relatorio_diario()
    if tipo == "anual":
        chats += [c for c in destinatarios_relatorio() if c not in chats]
    return chats


def legenda_periodo(tipo, r):
    # 2026-12-07.4 (dono): resumo com os pontos principais, uma informação por linha, para ler sem abrir o PDF
    nome = "anual" if tipo == "anual" else "mensal"
    txt = (f"📅 <b>Relatório {nome} da {N.modulo_resumo().UNIDADE}</b>\n{N.h_(r['nome'])}\n"
           f"📥 Chegaram: {r['chegadas']}\n📤 Saíram: {r['saidas']}\n"
           f"📦 Na caixa: {r['estoque'] if r['estoque'] is not None else '—'}")
    if r["avaliadas"]:
        txt += f"\n✅ Respostas corretas: {r['corretas']} de {r['avaliadas']} avaliadas" + (
            f" ({r['ressalvas']} com ressalva)" if r.get("ressalvas") else "") + (
            f"\n⚠️ Com problema: {r['problemas']}" if r["problemas"] else "")
    if r["sem_dados"]:
        txt += "\n<i>Sem coleta neste período.</i>"
    elif r["parcial"]:
        txt += "\n<i>Período parcial: a coleta completa da caixa começou depois do início.</i>"
    return txt + "\n\n📎 Gráficos, listas e comparativos no PDF."


def gerar_e_enviar_relatorio_periodo(tipo, ini=None, chats=None, automatico=False):
    """Gera o PDF mensal ou anual (sei_relatorio_periodo.py) e manda."""
    with RELATORIO_PERIODO_TRAVA:
        caixa = sei_unidades.ativa()
        chave = (f"{ini:%Y-%m}" if tipo == "mensal" else str(ini.year)) if (automatico and ini) else ""
        est = ler_relatorio_periodo() if chave else {}
        entregues_ant = set(((est.get("entregues") or {}).get(tipo) or {}).get(chave) or []) if chave else set()
        pendentes_ant = list(((est.get("pendentes") or {}).get(tipo) or {}).get(chave) or []) if chave else []
        if chats is not None:
            chats = list(chats)
        elif chave and pendentes_ant:
            chats = [c for c in pendentes_ant if pode_entregar_relatorio(c, caixa)]
        else:
            chats = destinatarios_relatorio_periodo(tipo)
        if chave and entregues_ant:
            chats = [c for c in chats if c not in entregues_ant]
        enviados = 0
        falhas, entregues_ok, pendentes, desistiu = [], [], [], False
        for chat in chats:
            if not pode_entregar_relatorio(chat, caixa):
                continue
            with tempfile.TemporaryDirectory(prefix="jasei-periodo-") as pasta:
                ok_env = False
                filtro = None
                try:
                    filtro = US.filtro_exportacao(chat)
                    opcoes = {} if filtro is None else {"pode_ver": filtro, "diretorio": Path(pasta)}
                    caminho, erro, resumo = modulo_relatorio_periodo().gerar(tipo, ini, **opcoes)
                    if caminho and recorte_ainda_autorizado(chat, filtro):
                        ok_env = bool(enviar_pdf(chat, caminho, legenda_periodo(tipo, resumo)))
                        enviados += int(ok_env)
                except Exception as e:
                    caminho, erro, resumo = None, repr(e)[:300], {}
                N.evento("relatorio_" + tipo, ok=bool(caminho and ok_env), automatico=automatico,
                         periodo=resumo.get("nome", ""), erro=(erro or "")[:300])
                if ok_env:
                    entregues_ok.append(chat)
                elif pode_entregar_relatorio(chat, caixa):
                    if not caminho:
                        falhas.append(erro or "PDF indisponível")
                    if not chave or _vale_repetir(f"{tipo} {chave}", chat):
                        pendentes.append(chat)
                    else:
                        desistiu = True
        if chave:
            ent_tipo = dict((est.get("entregues") or {}).get(tipo) or {})
            pend_tipo = dict((est.get("pendentes") or {}).get(tipo) or {})
            ent_ch = sorted(entregues_ant | set(entregues_ok))
            pend_ch = [c for c in dict.fromkeys([x for x in pendentes_ant if x not in chats] + pendentes)
                       if c not in ent_ch and pode_entregar_relatorio(c, caixa)]
            if ent_ch:
                ent_tipo[chave] = ent_ch
            if pend_ch:
                pend_tipo[chave] = pend_ch
            else:
                pend_tipo.pop(chave, None)
            if not pend_ch and (ent_ch or desistiu) and chave not in est[tipo]:
                limite = 36 if tipo == "mensal" else 10
                est[tipo] = (est[tipo] + [chave])[-limite:]
            ent_all = dict(est.get("entregues") or {})
            pend_all = dict(est.get("pendentes") or {})
            if ent_tipo:
                ent_all[tipo] = ent_tipo
            if pend_tipo:
                pend_all[tipo] = pend_tipo
            else:
                pend_all.pop(tipo, None)
            if ent_all:
                est["entregues"] = ent_all
            if pend_all:
                est["pendentes"] = pend_all
            else:
                est.pop("pendentes", None)
            N._gravar_json_atomico(_estado_relatorio(ARQ_RELATORIO_PERIODO), est)
        if falhas:
            detalhe = N.h_("\n".join(dict.fromkeys(falhas))[:800])
            N.enviar(f"⚠️ Não consegui gerar o relatório {tipo} para {N.plural(len(falhas), 'destinatário')}. "
                     f"Peça de novo pela tela 📊 Relatórios.\n<code>{detalhe}</code>", html=True, chat=N.CHAT_ID)
        if len(chats) > 1:
            N.enviar(f"📅 Relatório {tipo} enviado para {enviados} de {N.plural(len(chats), 'destinatário')}.", chat=N.CHAT_ID)
        elif not enviados and not falhas:
            N.enviar(f"⚠️ Não consegui entregar o relatório {tipo}.", chat=N.CHAT_ID)
        return enviados > 0


def relatorios_de_periodo_devidos(hoje):
    """Depois do diário: o mensal do mês anterior a partir do 1º dia útil do mês e o anual do ano anterior a partir
    do 1º dia útil desde 2 de janeiro, uma vez cada (estado/_relatorio_periodo.json)."""
    with RELATORIO_PERIODO_TRAVA:
        rel = modulo_relatorio()
        est = ler_relatorio_periodo()
        fim_mes = hoje.replace(day=1) - timedelta(days=1)
        chave_m = f"{fim_mes:%Y-%m}"
        if N.RELATORIO_MENSAL_ATIVO and hoje >= rel.primeiro_dia_util(hoje.year, hoje.month) and chave_m not in est["mensal"]:
            gerar_e_enviar_relatorio_periodo("mensal", fim_mes.replace(day=1), automatico=True)
        chave_a = str(hoje.year - 1)
        if N.RELATORIO_ANUAL_ATIVO and hoje >= rel.primeiro_dia_util(hoje.year, 1, 2) and chave_a not in est["anual"]:
            gerar_e_enviar_relatorio_periodo("anual", date(hoje.year - 1, 1, 1), automatico=True)


RELACIONADOS = {"ultima": 0.0, "rodando": False}
RELACIONADOS_MIN = 60           # 🔗 recalcula os possíveis relacionados (sei_relacionados.py) a cada N min
RELACIONADOS_AVISO_DE, RELACIONADOS_AVISO_ATE = "07:00", "20:00"   # aviso de novo com relacionado: fora da madrugada
def arq_rel_avisados():
    return sei_unidades.raiz() / "estado" / "_relacionados_avisados.json"


def relacionados_relogio():
    if RELACIONADOS["rodando"] or time.time() - RELACIONADOS["ultima"] < RELACIONADOS_MIN * 60:
        return
    RELACIONADOS.update(rodando=True, ultima=time.time())

    def alvo():
        try:
            modulo_relacionados().atualizar(RELACIONADOS_MIN)
            if N.no_intervalo(RELACIONADOS_AVISO_DE, RELACIONADOS_AVISO_ATE):
                avisar_relacionados_novos(recalcular=False)    # depois da análise, os novos têm mais sinais
        except Exception as e:
            print(f"(relacionados: {e})", flush=True)
        finally:
            RELACIONADOS["rodando"] = False
    threading.Thread(target=alvo, daemon=True).start()


def modulo_relacionados():
    import importlib, sei_relacionados
    return N._recarregar(sei_relacionados)


def avisar_relacionados_novos(recalcular=True, *, dia=None):
    """🔗 Processo que chegou na última varredura e tem relacionado PROVÁVEL (citação, contrato, endereço do objeto…):
    avisa o administrador uma vez por processo, para conferir pedido repetido, duplicidade ou dependência."""
    if N.tarefa_interrompida():
        return False
    try:
        rel_mod = modulo_relacionados()
        rel_mod.atualizar(0 if recalcular else RELACIONADOS_MIN)
        if N.tarefa_interrompida():
            return False
        caixa = sei_unidades.raiz() / "caixa"
        pastas = caixa.glob("????-??-??") if dia is None else [caixa / dia]
        dias = sorted((p for p in pastas if (p / "_novidades.json").exists()), reverse=True)
        novos = json.loads((dias[0] / "_novidades.json").read_text(encoding="utf-8")).get("novos", []) if dias else []
        try:
            avisados = json.loads(arq_rel_avisados().read_text(encoding="utf-8"))
            if not isinstance(avisados, list):
                raise ValueError("formato inválido")
        except FileNotFoundError:
            avisados = []
        except (OSError, ValueError) as e:
            N.evento("erro", onde="ler_relacionados_avisados", erro=repr(e)[:200])
            return False
        r = N.modulo_resumo()
        itens = []
        for item in novos:
            num = item.get("numero", "")
            if not num or num in avisados:
                continue
            cands = [c for c in r.relacionados_auto(num) if c.get("nivel") == "provável"]
            if not cands:
                continue
            linhas = [f"🆕 Chegou:\n{r.identificacao_processo(num, dados=item)}"]
            for c in cands[:3]:
                candidato = c["processo"]
                linhas.extend(("", f"↳ Provável relacionado:\n{N.identificacao_processo(candidato)}",
                               f"📍 {N.h_(c['situacao'])}", f"ℹ️ {N.h_(r.curto(c['motivo'], 160))}"))
            itens.append((num, N.com_assunto("\n".join(linhas))))
        titulo = "🔎 <b>Chegou processo com provável relacionado</b>\nConfira se é pedido repetido, duplicidade ou dependência."
        if itens:
            # 2026-12-22 (auditoria): pagina os avisos e só grava como avisado o que foi enviado.
            paginas, nums_pag, blocos_pag, tamanho = [], [], [], len(titulo) + 2
            sep = r.ENTRE_ITENS
            for num, bloco in itens:
                custo = len(bloco) + (len(sep) if blocos_pag else 0)
                if blocos_pag and tamanho + custo > 3800:
                    paginas.append((nums_pag, blocos_pag))
                    nums_pag, blocos_pag, tamanho = [], [], len(titulo) + 2
                    custo = len(bloco)
                nums_pag.append(num)
                blocos_pag.append(bloco)
                tamanho += custo
            if blocos_pag:
                paginas.append((nums_pag, blocos_pag))
            for nums_pag, blocos_pag in paginas:
                if N.tarefa_interrompida():
                    return False
                texto = f"{titulo}\n\n" + sep.join(blocos_pag)
                env = N.enviar(texto, html=True, chat=N.CHAT_ID)
                if env is None or env is False:
                    return False
                avisados += nums_pag
                N._gravar_json_atomico(arq_rel_avisados(), avisados[-500:])
        return True
    except Exception as e:
        print(f"(aviso de relacionados: {e})", flush=True)
        return False



AFASTAMENTOS = {"ultima": 0.0, "rodando": False}
AFASTAMENTOS_MIN = 30           # relê os processos de pessoal e confere os avisos a cada N min
AFASTAMENTOS_AVISO_DE, AFASTAMENTOS_AVISO_ATE = "07:00", "20:00"   # avisos fora da madrugada


def modulo_afastamentos():
    import importlib, sei_afastamentos
    return N._recarregar(sei_afastamentos)


def afastamentos_relogio():
    """🏖️ Avisa o administrador quando um afastamento começa (com a data de retorno) e no dia em que termina:
    só enquanto o servidor está em gozo (sem aviso de afastamento futuro ou de processo novo)."""
    if AFASTAMENTOS["rodando"] or time.time() - AFASTAMENTOS["ultima"] < AFASTAMENTOS_MIN * 60:
        return
    if not N.no_intervalo(AFASTAMENTOS_AVISO_DE, AFASTAMENTOS_AVISO_ATE):
        return
    AFASTAMENTOS.update(rodando=True, ultima=time.time())

    def alvo():
        try:
            A = modulo_afastamentos()
            regs = A.atualizar()
            avisos = A.avisos_pendentes(regs=regs)
            if not avisos:
                return
            r = N.modulo_resumo()
            linhas = []
            for chave, txt, numero in avisos:
                icone = "✅" if chave.startswith("fim:") else "📅"
                linhas.append(f"{N.identificacao_processo(numero)}\n{icone} {N.h_(txt[0].upper() + txt[1:])}")
            if N.enviar("📅 <b>Férias, licenças e afastamentos</b>\n\n" + r.ENTRE_ITENS.join(linhas), html=True, chat=N.CHAT_ID):
                A.marcar_avisados([c for c, _, _ in avisos])
        except Exception as e:
            print(f"(afastamentos: {e})", flush=True)
        finally:
            AFASTAMENTOS["rodando"] = False
    threading.Thread(target=alvo, daemon=True).start()


ARQ_PESSOAL_AVISADOS = lambda: sei_unidades.estado("_pessoal_avisados.json")


def responsaveis_pessoal(gerencia, diretoria):
    """👤 Quem recebe o aviso de um processo de pessoal: o administrador, o gerente da gerência do servidor e o
    diretor da diretoria dela, pelas caixas do cadastro (unidades_de: lotação, gerências da diretoria, extras)."""
    alvo = {US.sigla_curta(x) for x in (gerencia, diretoria) if x}
    chats = [N.CHAT_ID]
    for c, u in US.ler_usuarios()["usuarios"].items():
        if u.get("suspenso") or not str(c).lstrip("-").isdigit() or int(c) == N.CHAT_ID:
            continue
        siglas = set(US.caixas_da_lotacao(u))
        # gerência sem perfil no robô não cabe em lotação: só para ela vale o local digitado (aviso de 20/11/2026)
        local = US.sigla_curta(u.get("gerencia")) if US.sigla_curta(gerencia) not in sei_unidades.perfis() else ""
        if (u.get("nivel") == "gerente" and US.sigla_curta(gerencia) in siglas | {local} - {""}) or \
                (u.get("nivel") == "diretor" and siglas & alvo):
            chats.append(int(c))
    return chats


def ve_pessoal(chat, nivel, item):
    """O item de pessoal aparece no cartão de quem é responsável por ele (o administrador vê todos)."""
    return nivel == "admin" or (int(chat) in responsaveis_pessoal(item.get("gerencia", ""), item.get("diretoria", ""))
                                and US.pode_ver_processo(chat, item.get("numero", "")))


def ler_pessoal_avisados():
    try:
        d = json.loads(ARQ_PESSOAL_AVISADOS().read_text(encoding="utf-8"))
    except Exception:
        d = {}
    return d if isinstance(d.get("itens"), dict) else {"itens": {}}


def avisar_pessoal_da_analise(arq, a):
    """2026-11-01.5 (pedido do Gustavo): a análise de um processo de pessoal grava o campo "pessoal" (servidor,
    tipo, período, gerência, diretoria); ao fim dela, o robô avisa o gerente e o diretor responsáveis (e o
    administrador) e guarda o item para o cartão de Início deles. Avisa de novo só se servidor/tipo/período mudarem."""
    pes = a.get("pessoal")
    if not isinstance(pes, dict) or not (pes.get("servidor") or pes.get("tipo")):
        return
    try:
        numero = json.loads((arq.parent / "dados.json").read_text(encoding="utf-8")).get("numero", "") \
            or arq.parent.name.replace("_", ".")
    except Exception:
        numero = arq.parent.name.replace("_", ".")
    chave = "|".join(str(pes.get(k, "")).strip().lower() for k in ("servidor", "tipo", "periodo"))
    d = ler_pessoal_avisados()
    if (d["itens"].get(numero) or {}).get("chave") == chave:
        return
    item = {k: str(pes.get(k, "") or "")[:200] for k in ("servidor", "tipo", "periodo", "gerencia", "diretoria",
                                                          "providencia")}
    item.update(chave=chave, numero=numero, em=date.today().isoformat())
    d["itens"][numero] = item
    N._gravar_json_atomico(ARQ_PESSOAL_AVISADOS(), d)
    unidade = " / ".join(x for x in (item["gerencia"], item["diretoria"]) if x) or "unidade não identificada"
    texto = (f"👤 <b>Processo de pessoal</b>\n📍 {N.h_(unidade)}\n\n{N.identificacao_processo(numero)}\n"
             f"📋 {N.h_(item['tipo'] or 'Pessoal')}: <b>{N.h_(item['servidor'] or 'servidor não identificado')}</b>"
             + (f"\n📅 {N.h_(item['periodo'])}" if item["periodo"] else "")
             + (f"\n→ {N.h_(item['providencia'])}" if item["providencia"] else ""))
    for chat in responsaveis_pessoal(item["gerencia"], item["diretoria"]):
        if not US.pode_ver_processo(chat, numero):
            continue
        anterior = getattr(N.ATUAL, "aviso_pessoal", None)
        N.ATUAL.aviso_pessoal = {k: item[k] for k in ("numero", "gerencia", "diretoria")}
        N.ATUAL.aviso_pessoal["unidade"] = sei_unidades.ativa()
        try:
            N.enviar(texto, html=True, chat=chat)
        except Exception as e:
            print(f"(pessoal → {chat}: {e})", flush=True)
        finally:
            N.ATUAL.aviso_pessoal = anterior


def linhas_pessoal_inicio(chat, nivel, dias=30):
    """Bloco do cartão de Início do gerente, do diretor e do administrador: processos de pessoal da unidade
    avisados nos últimos `dias` dias."""
    corte = (date.today() - timedelta(days=dias)).isoformat()
    try:
        itens = [x for x in ler_pessoal_avisados()["itens"].values()
                 if x.get("em", "") >= corte and ve_pessoal(chat, nivel, x)]
    except Exception as e:
        print(f"(pessoal no início: {e})", flush=True)
        return ""
    linhas = [f"• {N.h_(x.get('gerencia') or x.get('diretoria') or 'SEINFRA')} · {N.h_(x.get('tipo') or 'Pessoal')}: <b>{N.h_(x.get('servidor') or '?')}</b>"
              + (f" — {N.h_(x['periodo'])}" if x.get("periodo") else "") + (f"\n{N.identificacao_processo(x['numero'])}" if x.get('numero') else "")
              for x in sorted(itens, key=lambda x: x.get("em", ""), reverse=True)[:5]]
    return ("\n\n👤 <b>Processos de pessoal</b>\n" + "\n\n".join(linhas)) if linhas else ""


def linhas_afastamentos_inicio():
    """Bloco do cartão inicial (só o administrador): só quem está afastado hoje."""
    try:
        A = modulo_afastamentos()
        s = A.situacao()
    except Exception as e:
        print(f"(afastamentos no início: {e})", flush=True)
        return ""
    linhas = []
    for p in s["em_curso"]:
        linhas.append(f"• {N.h_(A.rotulo(p))} · volta em {A.retorno(p):%d/%m}")
    return ("\n\n📅 <b>Afastamentos da equipe</b>\n" + "\n".join(linhas)) if linhas else ""


def cmd_afastamento(texto):
    """/afastamento: lista o que foi achado. /afastamento <processo> dd/mm/aaaa a dd/mm/aaaa [e …]: corrige o período.
    /afastamento <processo> limpar: volta à leitura automática."""
    A = modulo_afastamentos()
    r = N.modulo_resumo()
    nums = N.numeros_do_texto(texto)
    if not nums:
        regs = A.atualizar()
        s = A.situacao(regs=regs)
        linhas = []
        for rotulo, lista in (("Em curso", s["em_curso"]), ("Próximos 30 dias", s["proximos"]),
                              ("Voltaram (últimos 7 dias)", s["voltaram"])):
            if lista:
                linhas.append(f"\n<b>{rotulo}</b>\n")
                linhas.append(r.ENTRE_ITENS.join(f"{N.identificacao_processo(p['numero'])}\n👤 {N.h_(A.rotulo(p, com_status=True))}"
                                                 for p in lista))
        outros = [x for x in regs if not any(x["numero"] == p["numero"] for k in ("em_curso", "proximos", "voltaram") for p in s[k])]
        if outros:
            linhas.append("\n<b>Outros processos de pessoal</b>\n")
            outros_txt = []
            for x in outros:
                ps = "; ".join(f"{datetime.fromisoformat(i):%d/%m/%Y} a {datetime.fromisoformat(f):%d/%m/%Y}"
                               for i, f in x.get("periodos") or []) or "período não identificado"
                outros_txt.append(f"{N.identificacao_processo(x['numero'])}\n👤 {N.h_(A.nome_de(x))}\n"
                                  f"📋 {N.h_(x['tipo'].capitalize())}: {ps}" + (" (corrigido à mão)" if x.get("corrigido") else ""))
            linhas.append(r.ENTRE_ITENS.join(outros_txt))
        N.enviar("📅 <b>Férias, licenças e afastamentos</b>\n<i>Achados nos processos de pessoal (tipo e especificação "
               "do SEI).</i>\n\n" + ("\n".join(linhas) or "Nenhum processo de pessoal na caixa.")
               + "\n\n<i>Corrigir: /afastamento &lt;processo&gt; dd/mm/aaaa a dd/mm/aaaa (vários: … e …) · "
               "limpar: /afastamento &lt;processo&gt; limpar</i>", html=True)
        return
    numero = nums[0]
    resto = texto.split(numero, 1)[-1] if numero in texto else texto
    A.atualizar()
    if re.search(r"\blimpar\b|\bapagar\b", resto, re.I):
        ok = A.definir_manual(numero, periodos=[])
        N.enviar(f"✅ Período de {numero} volta à leitura automática." if ok else
               f"❔ {numero} não está entre os processos de pessoal que achei. Confira o número.")
        return
    periodos = []
    for m in re.finditer(r"(\d{1,2}/\d{1,2}/\d{4})\s*(?:a|até|-|–)\s*(\d{1,2}/\d{1,2}/\d{4})", resto):
        try:
            i, f = datetime.strptime(m[1], "%d/%m/%Y").date(), datetime.strptime(m[2], "%d/%m/%Y").date()
        except ValueError:
            continue
        if f >= i:
            periodos.append((i, f))
    if not periodos:
        N.enviar("❌ Não entendi o período. Mande assim: /afastamento 26.18.000003278-2 05/10/2026 a 24/10/2026")
        return
    ok = A.definir_manual(numero, periodos=periodos)
    if not ok:
        N.enviar(f"❔ {numero} não está entre os processos de pessoal que achei (tipo do SEI de férias, licença ou afastamento). Confira o número.")
        return
    N.enviar(f"✅ {ok}: " + "; ".join(f"{i:%d/%m/%Y} a {f:%d/%m/%Y}" for i, f in periodos)
           + ". Aviso no início e no fim do afastamento, no cartão inicial e no relatório semanal.")


def relatorio_relogio(agora):
    """Segunda (RELATORIO_DIA) a partir de RELATORIO_HORA: uma vez por semana; segunda feriado → o próximo dia útil.
    Robô fora do ar no horário: vai na volta (no mesmo dia)."""
    if not N.RELATORIO_ATIVO or agora.time() < N._hm(N.RELATORIO_HORA):
        return
    seg = agora.date() - timedelta(days=(agora.weekday() - N.RELATORIO_DIA) % 7)
    if agora.date() != modulo_relatorio().proximo_dia_util(seg):
        return
    ini = seg - timedelta(days=7)
    ini -= timedelta(days=ini.weekday())
    if RELATORIO_TRAVA.locked():
        return
    import jasei.mensagem_do_dia as MD
    if not MD.concluida_hoje(agora):             # 2026-12-07.2 (dono): material vai junto com o bom dia, nunca antes
        return
    caixas = []
    for sigla in list(_caixas_de_envio(destinatarios_relatorio)):
        with sei_unidades.usar(sigla):
            feitos = ler_relatorio_semanal()
            if feitos is None:
                if not _espera(f"semanal_ilegivel:{sigla}", 24 * 60):
                    N.enviar(f"⚠️ Registro de envio semanal da {sigla} ilegível. Confira {ARQ_RELATORIO.name}.", chat=N.CHAT_ID)
            elif ini.isoformat() not in feitos and not _espera(f"semanal:{sigla}", 90):
                caixas.append(sigla)
    if not caixas:
        return

    def semanal_das_caixas():
        for sigla in caixas:
            with sei_unidades.usar(sigla):
                gerar_e_enviar_relatorio(ini, None, True)
    N.em_thread(semanal_das_caixas)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.cota_claude as Q  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
