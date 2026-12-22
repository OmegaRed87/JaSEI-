"""jasei/unidades/gerest.py - parte do robô do Já SEI! separada do sei_bot.py.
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
from jasei import anexos
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401


def _cartao_portal(pasta, pedido, previa, agora):
    import sei_portal
    lembrete = pedido.get("avisado_admin")
    p = pedido["requerimento"]
    projetos = p["projetos"] + ([p["outro_projeto"]] if p["outro_projeto"] else [])
    arquivos = pedido["arquivos"]
    total_mb = f"{sum(a['tamanho'] for a in arquivos.values()) / 2**20:.2f}".replace(".", ",")
    doc = "CPF" if p["natureza"] == "fisica" else "CNPJ"
    linhas = [
        f"🌐 <b>{'⏰ Lembrete — ' if lembrete else ''}Pedido do portal aguardando sua aprovação</b>",
        "",
        f"<b>Empreendimento:</b> {N.esc(p['empreendimento'])}",
        f"<b>Requerente:</b> {N.esc(p['nome'])} ({doc} {N.esc(p['doc'])}, pessoa {N.esc(p['natureza'])})",
        f"<b>Representante:</b> {N.esc(p['representante'])} (CPF {N.esc(p['docRep'])})",
        f"<b>E-mail:</b> {N.esc(p['email'])}",
        f"<b>Telefone:</b> {N.esc(p['telefone'] or '—')}",
        f"<b>Tipo / modalidade / licença:</b> {N.esc(p['tipo'])} / {N.esc(p['modalidade'] or '—')} / {N.esc(p['licenca'])}",
        f"<b>Projetos:</b> {N.esc(', '.join(projetos))}",
        f"<b>Arquivos:</b> {N.esc(len(arquivos))} ({N.esc(total_mb)} MB)",
        f"<b>IP:</b> {N.esc(pedido.get('ip'))}",
        f"<b>Protocolo:</b> {N.esc(pasta.name.upper())}",
        f"<b>Processo público na GEREST</b> · {N.esc(previa['tipo_processo'])}\n{N.esc(previa['especificacao'])}",
        *anexos.linhas_previa(previa, N.esc),
        "Confira cada arquivo e nível de acesso. A aprovação abre o processo e envia o número por e-mail "
        "após a confirmação de todos os anexos. A recusa arquiva o pedido.",
    ]
    chave = f"{pasta.name}:{previa['versao_portal'][:20]}"
    pendente = next((i for i, d in enumerate(previa["classificacao"], 1)
                     if d.get("nivel") not in anexos.NIVEIS), None)
    revisar = N.b("🔒 Rever níveis", f"ptl:nv:{chave}:{pendente or 1}")
    recusar = N.b("❌ Recusar", f"ptl:no:{pasta.name}")
    if pendente:
        linhas.append(f"🔒 Escolha o nível do arquivo {pendente} para liberar a aprovação.")
        teclado = [[revisar, recusar]]
    else:
        teclado = [[N.b("✅ Abrir no SEI", f"ptl:ok:{chave}"), recusar], [revisar]]
    if PN.enviar_previa(linhas, {"inline_keyboard": teclado}, chat=N.CHAT_ID):
        try:
            sei_portal.anotar(pasta, avisado_admin=True, avisado_admin_em=agora.isoformat(timespec="seconds"))
        except FileNotFoundError:
            pass  # o administrador pode ter recusado por um cartão anterior


def portal_relogio(agora):
    """Avisa o administrador sobre pedidos pendentes e abre os liberados, um por vez, quando o robô estiver livre.
    Reaprovações esperam a conferência do processo original."""
    import sei_portal
    agora = agora or datetime.now()
    fila = sei_portal.PASTA / "fila"
    if not fila.exists():
        return
    for pasta in sorted(fila.glob("*")):
        try:
            pedido = sei_portal.ler_pedido(pasta)
        except Exception:
            continue
        if pedido.get("estado") == "aguardando_admin":
            lembrete = pedido.get("avisado_admin")
            if lembrete:
                ultimo_aviso = pedido.get("avisado_admin_em") or pedido["recebido_em"]
                if agora - datetime.fromisoformat(ultimo_aviso) <= timedelta(hours=24):
                    continue
            try:
                arq = sei_portal.preparar_abertura(pasta)
                previa = json.loads(arq.read_text(encoding="utf-8"))
            except (OSError, ValueError, KeyError, RuntimeError) as erro:
                sei_portal.anotar(pasta, estado="conferir")
                N.enviar(f"⚠️ Confira o pedido do portal {pasta.name}. {N.esc(str(erro))}",
                         html=True, chat=N.CHAT_ID)
                continue
            _cartao_portal(pasta, pedido, previa, agora)
        if pedido.get("estado") == "aguardando_analista" and not pedido.get("avisado"):
            r = pedido["requerimento"]
            aviso = N.enviar(f"🌐 <b>Pedido de reaprovação pelo portal</b>: {N.esc(r['empreendimento'])} ({N.esc(r['nome'])}), processo "
                   f"original nº <code>{N.esc(r['processo'])}</code>, {N.plural(len(pedido['arquivos']), 'arquivo', 'arquivos')}. "
                   "Não juntei nada: confira o processo original. Os arquivos estão em "
                   f"<code>portal/fila/{pasta.name}</code>.", html=True, chat=N.CHAT_ID)
            if aviso is not None:
                sei_portal.anotar(pasta, avisado=True)
        if (pedido.get("estado") in ("iniciando", "conferir") and not pedido.get("avisado_iniciando")
                and "portal" not in N.tarefa.nome.lower()):     # ficou "iniciando" e a abertura não está rodando
            r = pedido["requerimento"]
            aviso = N.enviar(f"⚠️ <b>Pedido do portal parado no meio da abertura</b>: {N.esc(r['empreendimento'])}. "
                   "Confira o número do processo e os anexos no SEI. A retomada automática está suspensa. Os arquivos estão em "
                   f"<code>portal/fila/{pasta.name}</code>.", html=True, chat=N.CHAT_ID)
            if aviso is not None:
                sei_portal.anotar(pasta, avisado_iniciando=True)
    if N.tarefa.ocupada() or RT.ROTINA.get("em_curso") or R.varredura_em_curso():
        return
    pasta = sei_portal.proximo_da_fila()
    if pasta:
        N.em_thread(abrir_pedido_do_portal, pasta)


def _nivel_portal(ident, dados, msg_id):
    """Percorre a prévia de um pedido ainda pendente e exige nova aprovação após cada ajuste."""
    import sei_portal
    partes = dados.split(":")
    if len(partes) not in (2, 3) or not re.fullmatch(r"[0-9]{1,4}", partes[1]):
        return
    versao, indice = partes[0], int(partes[1])
    escolha = None
    if len(partes) == 3:
        if partes[2] not in ("0", "1", "2"):
            return
        escolha = (indice, anexos.NIVEIS[int(partes[2])], N.chat_atual())
    previa = sei_portal.rever_niveis(ident, versao, escolha=escolha)
    if not previa:
        return N.editar(msg_id, "Este cartão venceu. Confira a prévia mais recente.")
    docs = previa["classificacao"]
    if escolha or indice == 0:
        pasta = sei_portal.PASTA / "fila" / ident
        N.editar(msg_id, "Confira a prévia completa antes de aprovar a abertura.")
        _cartao_portal(pasta, sei_portal.ler_pedido(pasta), previa, datetime.now())
        return
    if not 1 <= indice <= len(docs):
        return
    doc = docs[indice - 1]
    chave = f"ptl:nv:{ident}:{versao}"
    botoes = [[N.b(nome, f"{chave}:{indice}:{i}") for i, nome in enumerate(anexos.NIVEIS)]]
    voltar = [N.b("◀️ Anterior", f"{chave}:{indice-1}")] if indice > 1 else []
    seguir = [N.b("Próximo ▶️", f"{chave}:{indice+1}")] if indice < len(docs) else []
    botoes.append(voltar + [N.b("Ver prévia", f"{chave}:0")] + seguir)
    texto = (f"🔒 <b>Arquivo {indice} de {len(docs)}</b> · {N.esc(doc['arquivo'])}\n"
             f"{N.esc(doc['tipo_sei'])} · {N.esc(doc.get('nome_arvore'))}\n"
             f"Nível atual · {N.esc(doc.get('nivel') or 'a definir')} · {N.esc(doc.get('motivo_nivel'))}\n"
             "A escolha atualiza a prévia. A abertura depende da sua aprovação.")
    N.editar(msg_id, texto, botoes={"inline_keyboard": botoes}, enriquecer=False)


def decidir_portal(resto, msg_id):
    """Registra a decisão do administrador e retira os botões do cartão."""
    import sei_portal
    acao, _, dados = resto.partition(":")
    ident, _, versao = dados.partition(":")
    if acao == "nv":
        return _nivel_portal(ident, versao, msg_id)
    texto = "Este pedido já foi decidido ou não existe mais."
    if acao == "ok" and sei_portal.aprovar(ident, N.chat_atual(), versao) is not None:
        texto = "✅ Aprovado. Abro o processo no SEI assim que o robô estiver livre."
    elif acao == "no" and sei_portal.recusar(ident, N.chat_atual()) is not None:
        texto = f"❌ Recusado. Nada foi aberto; os arquivos estão em portal/recusados/{ident}."
    N.editar(msg_id, N.esc(texto))


def abrir_pedido_do_portal(pasta):
    """Abre no SEI o processo de um pedido completo do portal: o requerimento e os documentos (os de dados pessoais,
    restritos) e, no fim, o e-mail com o número ao requerente. Nada é assinado nem tramitado."""
    import sei_portal
    with sei_unidades.usar(sei_unidades.PADRAO):                # os pedidos do portal são da GEREST
        pedido = sei_portal.ler_pedido(pasta)
        if pedido.get("estado") != "recebido":
            return
        nome = pedido["requerimento"]["empreendimento"]
        sessao = SC.sessao_para_tarefa()               # entra sozinho também sem aba logada (código 3)
        if sessao != 0:
            if not pedido.get("avisado_sessao"):                # um aviso só; abre sozinho quando a sessão voltar
                aviso = N.enviar(f"🌐 Chegou um pedido pelo portal ({N.esc(nome)}), mas o SEI não está pronto "
                       f"({N.DESCR_SESSAO.get(sessao, sessao)}). Abro o processo sozinho quando a sessão voltar.", html=True,
                       chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar")]]})
                if aviso is not None:
                    sei_portal.anotar(pasta, avisado_sessao=True)
            return
        painel = N.Painel(f"Pedido do portal: {N.esc(nome[:40])}", "🌐")
        painel.atualizar(0.0, etapa="Preparando o requerimento…", detalhe="nada é assinado nem enviado", forcar=True)
        if not N.tarefa.ocupar("abertura de processo do portal", painel, True):
            painel.concluir("O robô ficou ocupado; abro este pedido em seguida.", "⏳")
            return
        try:
            pedido = sei_portal.reservar_abertura(pasta)
            if pedido is None:
                painel.concluir("A abertura precisa de uma aprovação vigente.", "⚠️")
                return
            arq = sei_portal.preparar_abertura(pasta)
            novo = json.loads(arq.read_text(encoding="utf-8"))
            numero = novo.get("numero", "")
            if not numero:
                r = PN.rodar_preparar(["iniciar", str(arq)], painel, 0.0, 0.1)
                novo = json.loads(arq.read_text(encoding="utf-8"))
                if (not r.get("ok") or not r.get("numero") or novo.get("numero") != r["numero"]
                        or (novo.get("recibo_abertura") or {}).get("numero") != r["numero"]):
                    repetir = (not r.get("ok") and r.get("sem_gravacao") is True and not r.get("incerto")
                               and not novo.get("pendente_sei") and not novo.get("numero")
                               and pedido.get("tentativas", 0) < sei_portal.MAX_TENTATIVAS)
                    sei_portal.anotar(pasta, estado="recebido" if repetir else "conferir")
                    painel.concluir(N.esc(r.get("mensagem") or "A criação não terminou.")
                                    + ("" if repetir else " Confira no SEI. Suspendi as tentativas.")
                                    + f"\nPedido em <code>portal/fila/{pasta.name}</code>.", "⚠️")
                    SC.avisar_erro_admin(1, [r.get("mensagem", "")])
                    return
                numero = r["numero"]
                sei_portal.anotar(pasta, processo_sei=numero)
                N.registrar("processo novo (portal)", numero)
            painel.atualizar(0.1, etapa=f"Processo {numero} criado. Incluindo os documentos…", forcar=True)
            r = PN.rodar_preparar(["externo", numero, str(arq)], painel, 0.1, 0.9)
            novo = json.loads(arq.read_text(encoding="utf-8"))
            faltam = len(novo["classificacao"]) - len(anexos.comprovados(novo))
            if faltam or not r.get("ok") or novo.get("pendente_sei") or r.get("incerto"):
                repetir = (faltam and r.get("seguro_retomar") is True and not r.get("incerto")
                           and not novo.get("pendente_sei") and pedido["tentativas"] < sei_portal.MAX_TENTATIVAS)
                sei_portal.anotar(pasta, estado="recebido" if repetir else "conferir")
                painel.concluir(f"Processo <b>{numero}</b> criado pelo portal ({N.esc(nome)}), mas "
                                f"faltam confirmações de inclusão. {N.esc(r.get('mensagem', ''))} "
                                + ("Tento de novo em seguida." if repetir else "Confira os anexos no SEI.")
                                + " O requerente só recebe o número com tudo incluído.", "⚠️")
                return
            pedido = sei_portal.ler_pedido(pasta)
            try:
                import sei_correio
                assunto, texto, formatado = sei_portal.mensagem_do_processo(pedido, numero)
                sei_correio.enviar(pedido["requerimento"]["email"], assunto, texto, html=formatado)
                correio = ""
            except Exception as e:
                correio = str(e)[:200] or type(e).__name__
            sei_portal.anotar(pasta, email="enviado" if not correio else f"não enviado: {correio}")
            sei_portal.concluir(pasta, numero)
            final = [f"Processo <b>{numero}</b> aberto na GEREST pelo portal: {N.esc(nome)}, "
                     f"{N.plural(len(novo['classificacao']), 'documento', 'documentos')}. <b>Nada foi assinado nem tramitado.</b>"]
            final.append("📧 Número enviado ao requerente por e-mail." if not correio else
                         f"⚠️ O e-mail ao requerente ({N.esc(pedido['requerimento']['email'])}) não saiu: {N.esc(correio)}")
            painel.concluir("\n".join(final), "✅" if not correio else "⚠️")
        except Exception as e:
            if pasta.is_dir() and sei_portal.ler_pedido(pasta).get("estado") == "iniciando":
                sei_portal.anotar(pasta, estado="conferir")
            N.evento("erro", onde="abrir_pedido_do_portal", erro=repr(e)[:300])
            painel.concluir(f"A abertura do pedido do portal ({N.esc(nome)}) parou: {N.esc(repr(e)[:200])}", "⚠️")
        finally:
            N.tarefa.liberar()
            N.tarefa.chrome = False


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.processo_novo as PN  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
