"""jasei/gestao.py - parte do robô do Já SEI! separada do sei_bot.py.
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
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401
import jasei.processo_novo as PN  # noqa: E402,F401
import jasei.redacao as RD  # noqa: E402,F401
import jasei.sei_chrome as SC  # noqa: E402,F401
import jasei.cota_claude as Q  # noqa: E402,F401
import jasei.rotinas as RT  # noqa: E402,F401
import jasei.usuarios as US  # noqa: E402,F401
import jasei.analise as AN  # noqa: E402,F401


PRAZOS_TRAVA = threading.Lock()


def pedir_prazo(digitos):
    p = N.modulo_resumo().prazo_de(digitos)
    atual = (f"Hoje: <b>{N.h_(N.modulo_resumo().prazo_txt(p))}</b>" + (f" (por {N.h_(p.get('por', ''))})" if p.get("por") else "")
             + "\n\n") if p else ""
    N.ESPERAS[N.chat_atual()] = {"acao": "prazo", "extra": digitos, "ate": time.time() + 600,
                                     "unidade": sei_unidades.ativa()}
    # 2026-12-05.11 (dono): permite cancelar já na primeira mensagem.
    N.enviar(f"📅 <b>Prazo do processo</b>\n\n{N.identificacao_processo(N.modulo_resumo().formatar_numero(digitos))}\n\n{atual}"
           "Mande a data e, se quiser, o motivo (ex.: <code>10/11 resposta à PGM</code> ou <code>15 dias ofício do TCM</code>)."
           + ("\nPara tirar o prazo, mande <code>apagar</code>." if p else ""), html=True,
             botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"pzc:{digitos}")]]})


def interpretar_prazo(texto, hoje=None):
    """'10/11 motivo', '10/11/2026', '15 dias motivo' -> (date, motivo). 'apagar' -> (None, ''). Inválido: ValueError."""
    hoje = hoje or datetime.now().date()
    t = texto.strip()
    if re.fullmatch(r"(apagar|limpar|tirar|remover|sem prazo)\.?", t, re.I):
        return None, ""
    m = re.match(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b(?!\s*/)\s*(.*)", t, re.S)
    if m:
        ano = int(m.group(3)) if m.group(3) else hoje.year
        ano += 2000 if ano < 100 else 0
        dia = date(ano, int(m.group(2)), int(m.group(1)))
        if not m.group(3) and dia < hoje - timedelta(days=60):   # 05/01 dito em dezembro = ano que vem
            dia = date(ano + 1, dia.month, dia.day)
        return dia, m.group(4).strip(" -–:")[:120]
    m = re.match(r"(\d{1,3})\s*dias?\b\s*(.*)", t, re.I | re.S)
    if m:
        return hoje + timedelta(days=int(m.group(1))), m.group(2).strip(" -–:")[:120]
    raise ValueError("data não reconhecida")


def gravar_prazo(digitos, texto):
    try:
        dia, motivo = interpretar_prazo(texto)
    except ValueError:
        # 2026-12-05.10 (dono): permite cancelar a espera reaberta pela data inválida.
        N.ESPERAS[N.chat_atual()] = {"acao": "prazo", "extra": digitos, "ate": time.time() + 600,
                                     "unidade": sei_unidades.ativa()}
        N.enviar("Não entendi a data.\nMande como <code>10/11</code>, <code>10/11/2026</code> ou <code>15 dias</code>.",
                 html=True, botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"pzc:{digitos}")]]})
        return
    r = N.modulo_resumo()
    with PRAZOS_TRAVA:
        try:                                     # arquivo ilegível não é "sem prazos": gravar por cima apagaria todos
            prazos = r.ler_json_estrito(r.ARQ_PRAZOS)
        except ValueError as e:
            N.enviar(f"⚠️ Não gravei o prazo: {N.esc(str(e))}. Avise o administrador.", html=True)
            return
        if dia is None:
            prazos.pop(digitos, None)
        else:
            prazos[digitos] = {"data": dia.isoformat(), "motivo": motivo, "por": US.nome_de(N.chat_atual()),
                               "em": datetime.now().isoformat(timespec="seconds")}
        tmp = r.ARQ_PRAZOS.with_name(f".prazos-{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(prazos, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(r.ARQ_PRAZOS)
    N.registrar("prazo", f"{r.formatar_numero(digitos)}: " + (f"{dia:%d/%m/%Y} {motivo}" if dia else "apagado"))
    N.enviar("✖️ Prazo apagado." if dia is None else f"✅ Prazo registrado: {dia:%d/%m/%Y}" + (f" · {motivo}" if motivo else ""))
    CM.cmd_processo(f"/processo {digitos}")


GESTAO_TRAVA = threading.Lock()
ARQ_REUNIAO = lambda: sei_unidades.estado("_reuniao.json")


def _gravar_gestao(r, dados):
    tmp = r.ARQ_GESTAO.with_name(f".gestao-{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(r.ARQ_GESTAO)


def alterar_gestao(digitos, campo, valor):
    """Troca a etapa ou o responsável e registra a transição (de → para, quem, quando)."""
    r = N.modulo_resumo()
    with GESTAO_TRAVA:
        try:
            dados = r.ler_json_estrito(r.ARQ_GESTAO)
        except ValueError as e:
            N.enviar(f"⚠️ Não alterei a gestão: {N.esc(str(e))}. Avise o administrador.", html=True)
            return False
        g = dados.setdefault(digitos, {"historico": []})
        if campo == "etapa" and not g.get("etapa"):        # a 1ª troca parte da etapa automática
            pasta, reg, a, _ = r.carregar(digitos)
            anterior = r.etapa_automatica(reg, a) if pasta else ""
            if anterior == valor:                           # só confirma a automática: começa o relógio
                anterior = ""
        else:
            anterior = g.get(campo, "")
        if anterior == valor and g.get(campo):
            return False
        agora_ = datetime.now().isoformat(timespec="seconds")
        g[campo] = valor
        g["etapa_desde" if campo == "etapa" else "resp_desde"] = agora_
        g.setdefault("historico", []).append({"campo": campo, "de": anterior, "para": valor,
                                              "por": US.nome_de(N.chat_atual()), "em": agora_, "obs": ""})
        _gravar_gestao(r, dados)
    N.registrar("gestão", f"{r.formatar_numero(digitos)}: {campo} {anterior or '—'} → {valor}")
    return True


def anotar_obs_gestao(digitos, texto):
    r = N.modulo_resumo()
    with GESTAO_TRAVA:
        try:
            dados = r.ler_json_estrito(r.ARQ_GESTAO)
        except ValueError as e:
            N.enviar(f"⚠️ Não gravei a observação: {N.esc(str(e))}. Avise o administrador.", html=True)
            return
        hist = dados.get(digitos, {}).get("historico", [])
        if hist:
            hist[-1]["obs"] = re.sub(r"\s+", " ", texto).strip()[:300]
            _gravar_gestao(r, dados)
    N.enviar("📝 Observação anotada na última mudança." if hist else "Não há mudança para anotar.",
           botoes={"inline_keyboard": [[N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")]]})


def responsaveis_possiveis():
    """Quem pode ser responsável: o administrador, os usuários ativos do robô e nomes já usados."""
    nomes = [US.ADMIN_CONTATO["nome"]]
    for u in US.ler_usuarios()["usuarios"].values():
        if u.get("nome") and u.get("nivel") in US.NIVEIS:
            nomes.append(u["nome"])
    for g in N.modulo_resumo().ler_gestao().values():
        if g.get("responsavel"):
            nomes.append(g["responsavel"])
    return sorted(set(nomes), key=N.normalizar_txt)


def menu_gestao(digitos, msg_id, topo=""):
    r = N.modulo_resumo()
    pasta, reg, a, _ = r.carregar(digitos)
    if not pasta:
        N.enviar("Processo não encontrado na coleta.")
        return
    gs = r.gestao_de(digitos, reg, a)
    texto_msg = ((topo + "\n\n") if topo else "") + (
        f"📋 <b>Controle interno</b>\n\n{N.identificacao_processo(r.formatar_numero(digitos))}\n\n{r.linha_gestao(gs)}\n\n"
        "<i>Escolha a nova etapa ou o responsável. Não muda nada no SEI.</i>")
    alvo = f"{digitos}:{sei_unidades.ativa()}"
    bts = [N.b(("✅ " if k == gs["etapa"] and not gs["auto"] else "") + rot, f"ge:{alvo}:{k}") for k, rot in r.ETAPAS.items()]
    teclado = [bts[i:i + 2] for i in range(0, len(bts), 2)]
    if gs["historico"]:
        teclado.append([N.b("👤 Resp.", f"gr:{alvo}"), N.b("📋 Hist.", f"gh:{alvo}"), N.b("✏️ Obs.", f"gob:{alvo}")])
    else:
        teclado.append([N.b("👤 Responsável", f"gr:{alvo}"), N.b("📋 Histórico", f"gh:{alvo}")])
    teclado.append([N.b("🗂️ Cartão", f"pc:{digitos}"), N.b("🏠 Início", "aj:inicio")])
    teclado = {"inline_keyboard": teclado}
    N.editar(msg_id, texto_msg, botoes=teclado) if msg_id else N.enviar(texto_msg, html=True, botoes=teclado)


def _id_responsavel(nome):
    return hashlib.sha256(nome.encode()).hexdigest()[:20]


def tratar_botao_gestao(acao, resto, msg_id):
    r = N.modulo_resumo()
    digitos, _, arg = resto.partition(":")
    if not digitos.isdigit():
        return
    unidade, _, arg = arg.partition(":")
    vencido = "Esse botão é de um menu antigo ou de outra caixa. Abra de novo o controle interno do processo."
    if acao != "gs" and unidade != sei_unidades.ativa():
        N.enviar(vencido)
        return
    if acao == "gs":
        menu_gestao(digitos, None)
    elif acao == "ge" and arg in r.ETAPAS:
        mudou = alterar_gestao(digitos, "etapa", arg)
        menu_gestao(digitos, msg_id, f"✅ Etapa: {r.ETAPAS[arg]}" if mudou else "Já estava nessa etapa.")
    elif acao == "gr":
        nomes = responsaveis_possiveis()
        bts = [N.b(n[:16], f"gu:{digitos}:{unidade}:{_id_responsavel(n)}") for n in nomes]
        bts.append(N.b("✏️ Outro nome", f"gu:{digitos}:{unidade}:x"))
        tec = [bts[i:i + 2] for i in range(0, len(bts), 2)] + [[N.b("◀️ Voltar", f"gs:{digitos}"), N.b("🏠 Início", "aj:inicio")]]
        N.editar(msg_id, f"👤 <b>Responsável</b>\n\n{N.identificacao_processo(r.formatar_numero(digitos))}\n\n"
                       "Quem fica com o processo?\n<i>A troca fica no histórico (não há opção de deixar sem responsável).</i>",
                 botoes={"inline_keyboard": tec})
    elif acao == "gu":
        if arg == "x":
            N.ESPERAS[N.chat_atual()] = {"acao": "resp_gestao", "extra": digitos, "ate": time.time() + 600,
                                     "unidade": sei_unidades.ativa()}
            N.enviar("👤 Mande o <b>nome</b> do responsável.", html=True, botoes=MN.teclado("Ex.: Bruno Araújo"))
            return
        nomes = [n for n in responsaveis_possiveis() if _id_responsavel(n) == arg]
        if len(nomes) != 1:
            N.enviar(vencido)
            return
        mudou = alterar_gestao(digitos, "responsavel", nomes[0])
        menu_gestao(digitos, msg_id, f"✅ Responsável: {N.esc(nomes[0])}" if mudou else "Já era o responsável.")
    elif acao == "gh":
        hist = r.ler_gestao().get(digitos, {}).get("historico", [])
        itens = []
        for x in reversed(hist[-12:]):            # 12 mudanças cabem numa mensagem
            de, para = (r.ETAPAS.get(x["de"], x["de"] or "—"), r.ETAPAS.get(x["para"], x["para"])) if x["campo"] == "etapa" \
                else (x["de"] or "—", x["para"])
            itens.append(f"📅 {x['em'][8:10]}/{x['em'][5:7]} {x['em'][11:16]}\n"
                         f"{'🔄 Etapa' if x['campo'] == 'etapa' else '👤 Responsável'}: {N.h_(de)} → <b>{N.h_(para)}</b>\n"
                         f"✍️ {N.h_(x['por'])}" + (f"\n💬 <i>{N.h_(x['obs'])}</i>" if x.get("obs") else ""))
        texto = (f"📋 <b>Histórico interno</b>\n\n{N.identificacao_processo(r.formatar_numero(digitos))}\n\n"
                 + r.limitar_itens("", itens, 3300, separador=r.ENTRE_ITENS)
                 + (f"\n\n<i>… e mais {len(hist) - 12} mudanças mais antigas</i>" if len(hist) > 12 else ""))
        N.enviar(texto if hist else "Ainda não há mudança registrada neste processo.", html=True,
               botoes={"inline_keyboard": [[N.b("◀️ Voltar", f"gs:{digitos}"), N.b("🏠 Início", "aj:inicio")]]})
    elif acao == "gob":
        N.ESPERAS[N.chat_atual()] = {"acao": "obs_gestao", "extra": digitos, "ate": time.time() + 600,
                                     "unidade": sei_unidades.ativa()}
        N.enviar("📝 Mande a observação. Ex.: \"minuta concluída\" ou \"aguardando retorno da GERAAM\".",
               botoes=MN.teclado("Digite aqui"))


def cmd_gargalos():
    try:
        texto_msg, etapas, carga = N.modulo_resumo().gargalos(pode_ver=US.filtro_processos(N.chat_atual()))
    except Exception as e:
        N.enviar(f"❌ Não consegui montar os gargalos. Tente de novo em instantes; se o erro continuar, avise o administrador. ({e})")
        return
    bts = [N.b(f"{rot} ({n})", f"cx:1:@et_{k}") for k, rot, n in etapas]
    bts += [N.b(f"👤 {n[:10]} ({q})", "cx:1:" + CM.codificar_filtro(f"@resp={n.replace(' ', '_')}")) for n, q in carga]
    teclado = [bts[i:i + 2] for i in range(0, len(bts), 2)] + [[N.b("📋 Pendências", "go:painel"), N.b("📅 Reunião", "go:reuniao")],
                                                               [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]
    N.enviar(texto_msg, html=True, botoes=CM._filtrar(teclado))


def ler_reuniao():
    try:
        return datetime.fromisoformat(json.loads(ARQ_REUNIAO().read_text(encoding="utf-8"))["ultima"])
    except Exception:
        return None


def gravar_reuniao(quando):
    N._gravar_json_atomico(ARQ_REUNIAO(), {"ultima": quando.isoformat(timespec="seconds")})


def cmd_reuniao():
    desde = ler_reuniao() or datetime.now() - timedelta(days=7)
    try:
        texto_msg = N.modulo_resumo().reuniao(desde=desde, pode_ver=US.filtro_processos(N.chat_atual()))
    except Exception as e:
        N.enviar(f"❌ Não consegui montar a pauta. Tente de novo em instantes; se o erro continuar, avise o administrador. ({e})")
        return
    for parte in N.modulo_resumo().partir(texto_msg, 3800):
        N.enviar(parte, html=True)
    N.enviar("Ao fim da reunião, toque em ✅ Encerrar reunião: a próxima pauta mostra só o que mudou depois dela.",
           botoes=CM._filtrar([[N.b("✅ Encerrar", "rn:fim")],
                               [N.b("📋 Pendências", "go:painel"), N.b("📊 Gargalos", "go:gargalos")],
                               [N.b("📥 Caixa", "go:caixa"), N.b("🏠 Início", "aj:inicio")]]))


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
