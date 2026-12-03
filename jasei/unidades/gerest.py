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
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401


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
                "Nada foi aberto no SEI. ✅ abre o processo e manda o número por e-mail; ❌ recusa (os arquivos ficam em portal/recusados/).",
            ]
            botoes = {"inline_keyboard": [[N.b("✅ Abrir no SEI", f"ptl:ok:{pasta.name}"),
                                           N.b("❌ Recusar", f"ptl:no:{pasta.name}")]]}
            N.enviar("\n".join(linhas), html=True, chat=N.CHAT_ID, botoes=botoes, enriquecer=False)
            try:
                sei_portal.anotar(pasta, avisado_admin=True, avisado_admin_em=agora.isoformat(timespec="seconds"))
            except FileNotFoundError:  # o administrador pode ter recusado por um cartão anterior
                continue
        if pedido.get("estado") == "aguardando_analista" and not pedido.get("avisado"):
            sei_portal.anotar(pasta, avisado=True)
            r = pedido["requerimento"]
            N.enviar(f"🌐 <b>Pedido de reaprovação pelo portal</b>: {N.esc(r['empreendimento'])} ({N.esc(r['nome'])}), processo "
                   f"original nº <code>{N.esc(r['processo'])}</code>, {N.plural(len(pedido['arquivos']), 'arquivo', 'arquivos')}. "
                   "Não juntei nada: confira o processo original. Os arquivos estão em "
                   f"<code>portal/fila/{pasta.name}</code>.", html=True, chat=N.CHAT_ID)
        if (pedido.get("estado") == "iniciando" and not pedido.get("avisado_iniciando")
                and "portal" not in N.tarefa.nome.lower()):     # ficou "iniciando" e a abertura não está rodando
            sei_portal.anotar(pasta, avisado_iniciando=True)
            r = pedido["requerimento"]
            N.enviar(f"⚠️ <b>Pedido do portal parado no meio da abertura</b>: {N.esc(r['empreendimento'])}. Parei quando o "
                   "processo estava sendo criado no SEI, então não sei se ele chegou a existir. Confira no SEI: se foi "
                   "criado, anote o número; se não foi, o pedido pode voltar para a fila. Os arquivos estão em "
                   f"<code>portal/fila/{pasta.name}</code>.", html=True, chat=N.CHAT_ID)
    if N.tarefa.ocupada() or RT.ROTINA.get("em_curso") or R.varredura_em_curso():
        return
    pasta = sei_portal.proximo_da_fila()
    if pasta:
        N.em_thread(abrir_pedido_do_portal, pasta)


def decidir_portal(resto, msg_id):
    """Registra a decisão do administrador e retira os botões do cartão."""
    import sei_portal
    acao, _, ident = resto.partition(":")
    texto = "Este pedido já foi decidido ou não existe mais."
    if acao == "ok" and sei_portal.aprovar(ident, N.chat_atual()) is not None:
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
        nome = pedido["requerimento"]["empreendimento"]
        sessao = SC.sessao_para_tarefa()               # entra sozinho também sem aba logada (código 3)
        if sessao != 0:
            if not pedido.get("avisado_sessao"):                # um aviso só; abre sozinho quando a sessão voltar
                sei_portal.anotar(pasta, avisado_sessao=True)
                N.enviar(f"🌐 Chegou um pedido pelo portal ({N.esc(nome)}), mas o SEI não está pronto "
                       f"({N.DESCR_SESSAO.get(sessao, sessao)}). Abro o processo sozinho quando a sessão voltar.", html=True,
                       chat=N.CHAT_ID, botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar")]]})
            return
        painel = N.Painel(f"Pedido do portal: {N.esc(nome[:40])}", "🌐")
        painel.atualizar(0.0, etapa="Preparando o requerimento…", detalhe="nada é assinado nem enviado", forcar=True)
        if not N.tarefa.ocupar("abertura de processo do portal", painel, True):
            painel.concluir("O robô ficou ocupado; abro este pedido em seguida.", "⏳")
            return
        try:
            sei_portal.anotar(pasta, tentativas=pedido.get("tentativas", 0) + 1, avisado_sessao=False)
            arq = sei_portal.preparar_abertura(pasta)
            novo = json.loads(arq.read_text(encoding="utf-8"))
            numero = novo.get("numero", "")
            if not numero:
                # "iniciando" até o número ficar anotado: se o robô cair entre o Salvar e a anotação, o pedido não
                # volta sozinho para a fila (só "recebido" volta) e um servidor confere no SEI se o processo existe
                sei_portal.anotar(pasta, estado="iniciando")
                r = PN.rodar_preparar(["iniciar", str(arq)], painel, 0.0, 0.1)
                if not r.get("ok"):
                    # pode ter sido criado: não repetir sozinho; senão nada foi criado e o pedido volta para a fila
                    sei_portal.anotar(pasta, estado="conferir" if "número do processo" in r.get("mensagem", "")
                                      else "recebido")
                    painel.concluir(N.esc(r.get("mensagem") or "A criação não terminou.")
                                    + f"\nPedido em <code>portal/fila/{pasta.name}</code>.", "⚠️")
                    SC.avisar_erro_admin(1, [r.get("mensagem", "")])
                    return
                numero = r["numero"]
                novo = json.loads(arq.read_text(encoding="utf-8"))
                novo["numero"] = numero
                N._gravar_json_atomico(arq, novo, indent=1)
                sei_portal.anotar(pasta, processo_sei=numero, estado="recebido")   # número anotado: pode seguir e repetir
                N.registrar("processo novo (portal)", numero)
            painel.atualizar(0.1, etapa=f"Processo {numero} criado. Incluindo os documentos…", forcar=True)
            r = PN.rodar_preparar(["externo", numero, str(arq)], painel, 0.1, 0.9)
            novo = json.loads(arq.read_text(encoding="utf-8"))
            faltam = len(novo["classificacao"]) - len(novo.get("anexados") or [])
            if faltam:
                painel.concluir(f"Processo <b>{numero}</b> criado pelo portal ({N.esc(nome)}), mas "
                                f"{N.plural(faltam, 'documento ficou', 'documentos ficaram')} de fora: {N.esc(r.get('mensagem', ''))} "
                                + ("Tento de novo em seguida" if pedido.get("tentativas", 0) + 1 < sei_portal.MAX_TENTATIVAS
                                   else f"Parei de tentar (pedido em <code>portal/fila/{pasta.name}</code>)")
                                + "; o requerente só recebe o número com tudo incluído.", "⚠️")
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
            trocados = [d["arquivo"] for d in r.get("documentos") or [] if d.get("tipo_trocado")]
            final = [f"Processo <b>{numero}</b> aberto na GEREST pelo portal: {N.esc(nome)}, "
                     f"{N.plural(len(novo['classificacao']), 'documento', 'documentos')}. <b>Nada foi assinado nem tramitado.</b>"]
            final.append("📧 Número enviado ao requerente por e-mail." if not correio else
                         f"⚠️ O e-mail ao requerente ({N.esc(pedido['requerimento']['email'])}) não saiu: {N.esc(correio)}")
            if trocados:
                final.append(f"⚠️ {N.plural(len(trocados), 'documento entrou', 'documentos entraram')} com o tipo genérico do SEI.")
            painel.concluir("\n".join(final), "✅" if not correio else "⚠️")
        except Exception as e:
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
