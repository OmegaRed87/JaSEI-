"""jasei/roteador.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
import hashlib
import sei_unidades
import sei_historia
import jasei.arquivos_servidor as AS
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

import jasei.fila_pedidos as FP
import jasei.minha_fila as MF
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
import jasei.gestao as GS  # noqa: E402,F401
import jasei.documentos as DC  # noqa: E402,F401
import jasei.menu as MN  # noqa: E402,F401
import jasei.distribuicao as DIST


ETAPAS_SECRETAS = {"claude_codigo", "senha_assinatura"}
SENHA_PEDIDA = {}                              # chat → quando o robô esperava a senha de assinatura


@FP.atendimento
def tratar(msg):
    chat = msg.get("chat", {}).get("id")
    texto = (msg.get("text") or "").strip()
    comando = texto.split()[0].split("@")[0].lower() if texto else ""
    # Atalhos clicáveis (expandidos antes da permissão, do portão de restrito e da aprovação; agy A20): /caixa_tudo_alta = "/caixa tudo alta"; /analisar_pendentes_20 = "/analisar pendentes 20"
    m = re.fullmatch(r"/start\s+p_(\d{13,14})", texto, re.I)   # número clicável (t.me/<robô>?start=p_…) abre o cartão
    if m:
        texto = comando = f"/p_{m.group(1)}"
        if msg.get("message_id"):                # 04/12/2026 (dono): o toque no número não deixa "/start" no chat
            try:
                N.api("deleteMessage", {"chat_id": chat, "message_id": msg["message_id"]}, timeout=15)
            except Exception:
                pass
    m = re.fullmatch(r"/(caixa|analisar|buscar|novidades)_([a-z0-9_]+)", comando)
    if m:
        texto = f"/{m.group(1)} " + m.group(2).replace("_", " ")
        comando = f"/{m.group(1)}"
    if comando == "/id":
        N.enviar(f"Seu chat_id é {chat}", chat=chat)
        return
    if msg.get("chat", {}).get("type", "private") != "private":
        return                                   # só conversas individuais (nada de grupos)
    N.liberar_envio(chat)
    etapa = (N.ESPERAS.get(chat) or {}).get("acao")
    secreta = etapa in ETAPAS_SECRETAS
    if etapa == "senha_assinatura":
        SENHA_PEDIDA[chat] = time.time()   # conta da digitação: a redigitada vem logo depois
    if (not secreta and chat in SENHA_PEDIDA and time.time() - SENHA_PEDIDA[chat] <= 180
            and len(texto.split()) == 1 and not texto.startswith("/")
            and not (N.NUMERO.fullmatch(texto) and N.numeros_do_texto(texto))
            and not MN.botao_do_rotulo(texto) and texto.lower() not in MN.ROTULOS_FIXOS
            and texto.casefold() != "parar" and not (texto.isalpha() and " ".join(N.normalizar_txt(texto)) in MN.MENU_PALAVRAS)):
        if msg.get("message_id"):
            try:
                N.api("deleteMessage", {"chat_id": chat, "message_id": msg["message_id"]}, timeout=15)
            except Exception:
                pass
        N.enviar("Não guardei esse texto. Se era a senha, toque em Assinar de novo.", chat=chat)
        return
    # Botões transformados em comando também ficam fora do registro da conversa.
    if secreta or "message_id" not in msg:
        pass
    elif chat in US.ler_usuarios()["recusados"]:     # recusado não enche o registro
        pass
    else:
        N.conversa(chat, "pessoa", msg.get("text") or ("[arquivo] " + (msg.get("caption") or "")
                                                       if msg.get("document") or msg.get("photo") else ""))
    nivel = US.nivel_de(chat)
    if not nivel:
        US.tratar_desconhecido(msg, texto)          # pede acesso ao administrador ou usa um convite
        return
    if nivel == "suspenso":
        N.enviar("🔒 O seu acesso ao Já SEI! está <b>suspenso</b>. Fale com o administrador.\n\n" + US.contato_admin(), html=True, chat=chat)
        return
    N.ATUAL.chat = chat
    if (msg.get("from") or {}).get("first_name"):
        N.NOMES[chat] = msg["from"]["first_name"]
    if chat == N.CHAT_ID and (msg.get("from") or {}).get("username") and not US.ADMIN_CONTATO["telegram"]:
        US.ADMIN_CONTATO["telegram"] = "@" + msg["from"]["username"]
        try:
            cfg = json.loads(N.CONFIG.read_text(encoding="utf-8"))
            if not cfg.get("admin_telegram"):
                cfg["admin_telegram"] = US.ADMIN_CONTATO["telegram"]
                N._gravar_json_atomico(N.CONFIG, cfg)
        except Exception:
            pass
    N.ATUAL.msg_id = msg.get("message_id")
    N.marcar_ultima_msg(chat, msg.get("message_id"))     # 2026-12-06.4 (dono): mensagem do usuário também conta
    RT.avisar_rotina_em_curso(chat)
    if not comando.startswith("/start"):
        MN.garantir_teclado(chat)
    if texto.startswith("/"):
        MN.cancelar_senha_assinatura(chat)
    if not secreta:
        N.registrar(comando if comando.startswith("/") else "texto", texto[:150])
    # 2026-12-04.11 (dono): /parar só abre a confirmação ou o Status.
    if comando == "/parar" or (not secreta and texto.casefold() == "parar"):
        CM.botao_kill("pedir") if nivel == "admin" else CM.cmd_status()
        return
    # 2026-12-05.11 (dono): orienta a enviar texto em vez de áudio.
    if not texto and (msg.get("voice") or msg.get("audio") or msg.get("video_note")):
        N.enviar("🎙️ Por enquanto só leio texto. Escreva a sua pergunta ou o número do processo.")
        return
    # 2026-12-05.11 (dono): trata a resposta tardia antes das rotas de texto livre.
    espera = N.ESPERAS.get(chat)
    if texto and not comando.startswith("/") and espera and espera["acao"] != "pensar" and 0 < time.time() - espera["ate"] <= MN.ESPERA_VENCIDA_AVISO_S:
        MN.responder_pergunta(texto)
        return
    if not US.permitido(nivel, comando, texto):
        US.avisar_bloqueio("dca:abrir" if comando == "/distribuir" else "")
        return
    if secreta and texto and not comando.startswith("/"):
        MN.texto_livre(texto)
        return
    alvo = texto + " " + (msg.get("caption") or "")   # a legenda do arquivo também leva o número (m7)
    numeros = set(re.findall(r"(?<!\d)\d{13,17}(?!\d)", alvo)) | {so_digitos(x) for x in N.NUMERO.findall(alvo)}
    numeros |= {so_digitos(x) for x in N.numeros_do_texto(alvo)}   # "2518 0000 0398 03" com espaços (agy A1)
    if any(not US.pode_ver_processo(chat, n) for n in numeros):   # portão único de processo restrito (texto digitado)
        N.enviar(US.NEGADO_RESTRITO)
        return
    if US.precisa_aprovacao(nivel, comando=comando, texto=texto):
        US.pedir_aprovacao(chat, texto=texto)
        return
    if comando.startswith("/"):
        texto_permissao = texto if comando == "/varrer" else ""
        FP.entrada.set(lambda atual: (US.permitido(atual, comando, texto_permissao)
                                      and not (nivel == "admin" and US.precisa_aprovacao(atual, comando=comando, texto=texto))))
    pedido = re.fullmatch(r"or[çc]ar\s+autom[aá]tico\s+([0-9]{2}\.[0-9]{2}\.[0-9]{9}-[0-9]|[0-9]{14})",
                          texto, re.I)
    if pedido and not msg.get("document") and not msg.get("photo") and not (espera and espera["ate"] >= time.time()):
        digitos = so_digitos(pedido[1])
        if nivel == "observador" or not US.permitido(nivel, botao=f"op:ok:{digitos}"):
            return US.avisar_bloqueio("op:")
        N.em_thread(G.abrir_previa, digitos)
        return
    if espera and espera["acao"] == "ha" and (msg.get("document") or msg.get("photo")):
        N.ESPERAS.pop(chat, None)
        if nivel != "admin" or time.time() > espera["ate"]:
            N.enviar("Não guardei o arquivo. Abra o cartão e toque em Mandar o arquivo de novo.")
            return
        with sei_unidades.usar(espera["unidade"]):
            N.em_thread(AS.receber, msg, espera["extra"])
        return
    dig_projeto = G.projeto_para_orcar(msg) if US.tem_ferramenta("orcamento") and nivel != "observador" else None
    if dig_projeto and not G._montagem().papel_do_nome((msg.get("document") or {}).get("file_name", "")):
        if not US.permitido(nivel, botao=f"op:ok:{dig_projeto}"):
            return US.avisar_bloqueio("op:")
        N.em_thread(G.receber_projeto, msg, dig_projeto)  # 📐 arquivo de projeto para orçar (orçamento pronto: conferência)
        return
    if G.planilha_para_conferir(msg, nivel):        # 💰 planilha orçamentária → conferência (GERCON ou legenda "conferir")
        if not US.tem_ferramenta("orcamento"):      # legenda "conferir" numa caixa sem orçamento (vale para o admin)
            US.avisar_bloqueio("op:")
            return
        N.em_thread(G.conferir_planilha, msg)
        return
    if msg.get("document") or msg.get("photo"):  # arquivos: só para o processo novo (administrador)
        if nivel == "admin":
            PN.receber_arquivo(msg)
        else:
            N.enviar("📎 Recebi o arquivo, mas não o guardei.\nPara juntá-lo ao processo, envie o arquivo pelo SEI.")
        return
    if comando == "/novo":
        PN.novo_menu()
        return
    if comando == "/agy":
        AN.cmd_agy(texto)
        return
    if comando == "/domteste":                   # 🧪 Diário Oficial com outros modelos (administrador)
        modelos, dias = [], []
        for arg in texto.split()[1:]:
            if arg.lower() in D.DOM_MODELOS_TESTE:
                modelos.append(arg.lower())
                continue
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", arg):
                try:
                    dias.append(date.fromisoformat(arg))
                except ValueError:
                    pass
                else:
                    continue
            N.enviar(f"Argumento não reconhecido em /domteste: {arg}", chat=chat)
            return
        modelos = tuple(modelos) or ("haiku",)
        if dias:
            N.em_thread(D.dom_teste_modelos, modelos, dias)
        else:
            N.em_thread(D.dom_teste_modelos, modelos)
        return
    if comando == "/tokens":                     # 🧮 gestão dos tokens da conta (administrador)
        m = re.search(r"\d+", texto[7:])
        N.em_thread(R.enviar_gestao_tokens, int(m.group()) if m else 24)
        return
    if comando in ("/dom", "/diario"):
        D.cmd_dom(texto)
        return
    if comando == "/atividade":
        US.cmd_atividade()
        return
    if comando == "/chrome":
        SC.abrir_chrome()
        return
    if comando in ("/conferencia", "/conferência"):
        nums = N.numeros_do_texto(texto)
        if not US.tem_ferramenta("projeto"):        # 📐 relatório técnico = ferramenta de projeto (como o ctr:)
            US.avisar_bloqueio("ctr:")
        elif not nums:
            N.enviar("📐 Mande o número do processo junto: /conferencia 26.18.000002758-4. Mando o relatório técnico (PDF) da análise detalhada do projeto.")
        else:
            aviso = N.enviar("📐 Gerando o relatório técnico em PDF…")
            N.em_thread(CM.enviar_relatorio_conferencia, nums[0], True, aviso)
        return
    if comando in ("/minuciosa", "/profunda"):
        if "parar" in texto.lower():
            RT.parar_minuciosa()
        else:
            FP.pedir("análises detalhadas em sequência", N.em_thread, RT.minuciosa_continua,
                     chave=RT.minuciosa_continua, permissao=lambda atual: atual == "admin")
        return
    if comando == "/pergunta":
        resto_p = texto.split(maxsplit=1)[1].strip() if len(texto.split()) > 1 else ""
        if resto_p:
            PG.responder_ja_sei(resto_p)
        else:
            MN.perguntar("pergunta")
        return
    if comando == "/revisoes":
        AN.cmd_revisoes()
        return
    if comando == "/log":
        N.em_thread(RT.cmd_log_estudo)
        return
    if comando == "/melhorias":
        RT.avaliar_agentes_manual()
        return
    if comando == "/rotina":
        if "agora" in texto.lower():
            FP.pedir("rotina da noite", N.em_thread, RT.rotina_noturna, chave=RT.rotina_noturna,
                     permissao=lambda nivel: nivel == "admin")
        else:
            N.enviar(f"🌙 <b>Rotina da noite</b>: {'ligada' if N.ROTINA_ATIVA else 'desligada'}, de {N.ROTINA_HORA} às {N.ROTINA_FIM} "
                   f"({Q.dias_da_rotina()}). Última: {RT.ROTINA['ultima'] or 'nunca'}.\n"
                   f"Começa com a varredura completa das caixas. Enquanto a caixa seguinte é lida, analisa as novidades, "
                   f"os pendentes do dia e os processos sem análise da caixa anterior. Depois vêm a "
                   f"conferência de {AN.qtd_saidas_noite()} e as análises detalhadas "
                   f"(as mais urgentes primeiro).\n"
                   + ("🎠 Confiro os limites de cada conta antes de cada tarefa. Detalhes em /ia.\n"
                      "Para rodar agora: /rotina agora" if nivel == "admin" else "")
                   + (f"\n🔄 Verificação de movimentações nos dias úteis, às {', '.join(N.CONFERENCIA_LEVE_HORARIOS)}: "
                      "confere a lista de cada caixa no SEI e coleta os processos que chegaram, subiram na lista "
                      "(andamento na unidade) ou saíram." if N.CONFERENCIA_LEVE_HORARIOS else "")
                   + ("\n📋 Nas chegadas, faço a análise geral quando possível." if N.TRIAGEM_NA_LEVE else ""),
                   html=True)
        return
    if comando == "/minutas":
        RD.cmd_minutas()
        return
    if comando == "/cota":
        Q.cmd_cota()
        return
    if comando == "/plano":
        N.em_thread(Q.cmd_plano_agora)
        return
    if comando == "/arvore":
        CM.cmd_arvore(texto)
        return
    if comando in ("/acompanhar", "/acompanhamento"):
        if N.numeros_do_texto(texto):
            R.acomp_adicionar(texto)
        else:
            R.acomp_painel()
        return
    if comando == "/marcar":
        R.acomp_marcar(texto)
        return
    if comando == "/desacompanhar":
        R.acomp_remover(texto)
        return
    if comando in ("/varrer", "/analisar") and nivel != "admin" and not N.tarefa.ocupada():
        US.avisar_admin(f"ℹ️ <b>{N.sem_tags_h(US.nome_de(chat))}</b> pediu: <code>{N.sem_tags_h(texto[:80])}</code>")
    if comando == "/usuarios":
        US.cmd_usuarios()
        return
    if comando == "/ia":
        IA_ADM.tela()
        return
    if comando == "/nova_conta":
        IA_ONB.iniciar()
        return
    if comando == "/painel":
        US.cmd_painel()
        return
    if comando == "/convidar":
        US.cmd_convidar()
        return
    if texto and not texto.startswith("/"):
        MN.texto_livre(texto, (msg.get("from") or {}).get("first_name", ""))
        return
    m = re.fullmatch(r"/p_(\d{13,14})", comando)
    if m:
        CM.enviar_cartao(m.group(1))
        return
    m = re.fullmatch(r"/d_(\d{13,14})_(\d{1,3})", comando)
    if m:
        DC.cmd_doc(f"/doc {m.group(1)} {m.group(2)}")
        return
    if comando == "/varrer":
        CM.cmd_varrer(texto)
    elif comando == "/analisar":
        AN.cmd_analisar(texto)
    elif comando == "/resolver_caixa":
        from jasei import resolucao_bot
        resolucao_bot.abrir()
    elif comando == "/distribuir":
        DIST.abrir()
    elif comando == "/planilha":
        CM.perguntar_planilha()
    elif comando == "/planilha_ja":
        if N.tarefa.ocupada():
            detalhe = f": {N.tarefa.nome}" if chat == N.CHAT_ID else ""
            N.enviar(f"⚠️ Estou fazendo outra tarefa{detalhe}. A planilha pode sair incompleta; "
                     "se faltar algo, peça de novo quando ela terminar.")
        CM.gerar_e_enviar_planilha()
    elif comando == "/processo":
        CM.cmd_processo(texto)
    elif comando == "/caixa":
        CM.cmd_caixa(texto)
    elif comando == "/pendencias":           # o /painel é o do gestor (acima); este era inalcançável (agy A12)
        CM.cmd_painel()
    elif comando == "/gargalos":
        GS.cmd_gargalos()
    elif comando == "/reuniao":
        GS.cmd_reuniao()
    elif comando == "/auditoria":
        CM.cmd_auditoria(texto)
    elif comando == "/buscar":
        CM.cmd_buscar(texto)
    elif comando == "/palavras":
        CM.cmd_palavras(texto)
    elif comando == "/docs":
        DC.cmd_docs(texto)
    elif comando == "/doc":
        DC.cmd_doc(texto)
    elif comando == "/novidades":
        CM.enviar_novidades()
    elif comando == "/status":
        CM.cmd_status(texto)
    elif comando == "/fila":
        MF.mostrar()
    elif comando == "/desempenho":
        CM.cmd_desempenho(texto)
    elif comando == "/relatorio":
        R.cmd_relatorio(texto)
    elif comando == "/afastamento":
        R.cmd_afastamento(texto)
    elif comando == "/finalizar":
        CM.botao_kill("pedir")
    elif comando == "/liberar":
        CM.liberar_kill()
    else:                                        # /ajuda, /start, /menu ou comando desconhecido
        if comando == "/start":                  # 🏠 Início do teclado chega como /ajuda: só o menu
            N.enviar(MN.MSG_TECLADO, botoes=MN.teclado_fixo())
            MN.garantir_teclado(N.chat_atual(), so_marcar=True)
        MN.mostrar_menu("inicio")


def responder_revisao(resto, msg_id, texto):
    """Grava a resposta em estado/_neon_respostas.jsonl (o Claude da sessão lê e corrige) e marca a mensagem."""
    ident, _, r = resto.rpartition(":")
    if r not in ("s", "n"):  # 2026-12-05.8 (dono): só aceita Sim ou Não.
        return
    pasta = N.BASE / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    linha = json.dumps({"id": ident, "resposta": "sim" if r == "s" else "nao",
                        "em": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n"
    with open(pasta / "_neon_respostas.jsonl", "a", encoding="utf-8") as f:
        f.write(linha)
    N.editar(msg_id, f"{texto}\n\n{'✅ Sim' if r == 's' else '❌ Não'}", html=False, botoes=None)


@FP.atendimento
def tratar_botao(cq):
    """Toque num botão (menus, páginas, cartão do processo, confirmações)."""
    chat = cq.get("message", {}).get("chat", {}).get("id")
    msg_id = cq.get("message", {}).get("message_id")
    dado = cq.get("data") or ""
    acao, _, resto = dado.partition(":")
    avisos = {"docs": "Listando os documentos…", "full": "Montando todas as colunas…", "anl": "Pedindo a análise…",
              "var": "Pedindo a atualização…", "nv": "Abrindo no SEI…", "ok": "Começando…", "go": "", "cx": "", "dc": "", "aj": ""}
    try:
        N.api("answerCallbackQuery", {"callback_query_id": cq["id"], "text": avisos.get(acao, "")}, timeout=15)
    except Exception:
        pass
    nivel = US.nivel_de(chat)
    if not nivel or nivel == "suspenso" or dado == "noop":
        return
    N.ATUAL.chat = chat
    if acao == "fp":
        FP.cancelar(resto, chat)
        return
    if acao == "nrv" and chat == N.CHAT_ID:     # 2026-12-05.7 (dono): Sim/Não às correções da revisão do Neon
        responder_revisao(resto, msg_id, (cq.get("message") or {}).get("text") or "")
        return
    RT.avisar_rotina_em_curso(chat)
    if (cq.get("from") or {}).get("first_name"):
        N.NOMES[chat] = cq["from"]["first_name"]
    if acao in ("rg", "hc", "ha"):
        # 29/12/2026: cartão antigo age na caixa dele. Troca a ativa: os botões da minuta e do arquivo seguem a caixa ativa.
        resto, _, caixa = resto.partition(":")
        if caixa and caixa != sei_unidades.ativa() and caixa in US.unidades_do_chat(chat) and US.permitido(nivel, botao=dado):
            MN.ativar_caixa(caixa)
            N.enviar(f"📍 Caixa trocada para <b>{caixa}</b>, a deste cartão.", html=True)
            with sei_unidades.usar(caixa):
                return tratar_botao({**cq, "data": f"{acao}:{resto}"})
    if not US.permitido(nivel, botao=dado):
        US.avisar_bloqueio(dado)
        return
    # 2026-12-04.11 (dono): o identificador da execução não é um número de processo.
    nums = set()
    if acao not in ("ks", "ufi") and not dado.startswith("go:parar:"):
        nums = set(re.findall(r"(?<!\d)\d{13,17}(?!\d)", dado)) | {so_digitos(x) for x in N.NUMERO.findall(dado)}
    if any(not US.pode_ver_processo(chat, n) for n in nums):   # também "ctr:25.18.000003980-3" (agy A1)
        N.enviar(US.NEGADO_RESTRITO)
        return
    if dado != "noop":
        N.registrar("botão", dado)
    # 2026-12-04.7 (dono): a aprovação é do pedido com a IA definida, depois dos passos do seletor.
    pedido_ia = AN.pedido_aprofundar(acao, resto) if acao in ("aqm", "aqe") else None
    if acao in ("aqm", "aqe") and pedido_ia is None:
        # 2026-12-05.10 (dono): permite voltar ao cartão pelo botão expirado.
        digitos = resto.partition(":")[0]
        aviso = "Abra o cartão e escolha a IA de novo. Esse botão expirou."
        if re.fullmatch(r"[0-9]{13,14}", digitos):
            N.enviar(aviso, botoes={"inline_keyboard": [[N.b("🗂️ Cartão do processo", f"pc:{digitos}")]]})
        else:
            N.enviar(aviso)
        return
    acao_aprovacao = acao
    if acao == "aq" or (acao == "aqm" and AN.permite_esforco(pedido_ia["conta"])):
        acao_aprovacao = ""
    if US.precisa_aprovacao(nivel, acao=acao_aprovacao):
        US.pedir_aprovacao(chat, botao=dado)
        return
    FP.entrada.set(lambda atual: (US.permitido(atual, botao=dado)
                                  and not (nivel == "admin" and US.precisa_aprovacao(atual, acao=acao_aprovacao))))
    if acao == "rc":
        from jasei import resolucao_bot
        resolucao_bot.tratar(resto)
        return
    if acao == "dca":
        DIST.tratar_botao(resto, msg_id)
        return
    if acao == "jtd":                                # 🔗 juntada por relacionamento (17/12/2026)
        import jasei.juntada as JT
        JT.tratar_botao(resto, msg_id)
        return
    if acao == "dsv":
        N.em_thread(CM.gerar_e_enviar_demandas)
        return
    if dado == "aj:inicio" or acao == "go":
        PJ.sair(chat)
    if acao == "pjv":
        PZ.tratar_botao(resto, msg_id)
        return
    if acao == "apv":                            # ✅/❌ pedido de análise de um usuário (administrador)
        US.decidir_aprovacao(resto, msg_id)
        return
    if acao == "ptl":
        E.decidir_portal(resto, msg_id)
        return
    # 2026-12-05.10 (dono): cancela só a espera de prazo desse processo.
    if acao == "pzc":
        espera = N.ESPERAS.get(chat) or {}
        if espera.get("acao") == "prazo" and espera.get("extra") == resto:
            N.ESPERAS.pop(chat, None)
            N.editar(msg_id, "✖️ Registro de prazo cancelado.")
        return
    if acao == "pz" and resto.isdigit():         # 📅 prazo do processo
        GS.pedir_prazo(resto)
        return
    if acao in ("gs", "ge", "gr", "gu", "gh", "gob"):   # 🗂️ etapa interna e responsável
        GS.tratar_botao_gestao(acao, resto, msg_id)
        return
    if acao == "rn" and resto == "fim":          # 🗓️ encerrar a reunião: as mudanças passam a contar daqui
        GS.gravar_reuniao(datetime.now())
        N.editar(msg_id, "✅ Reunião encerrada. A próxima pauta mostra as mudanças a partir de agora.")
        return
    # 2026-12-05.10 (dono): retira a ação do botão de assinatura removido.
    if acao in ("ua", "ut", "uv", "ur", "um", "ug", "uy", "un", "ux", "uxs", "uc", "at", "uz", "uw", "ue", "ub", "up", "uq", "ud", "ufi"):
        US.tratar_botao_admin(acao, resto, msg_id)
        return
    if acao in ("dm", "dmr", "dmp", "dml"):      # Diário Oficial do Município
        D.tratar_botao_dom(acao, resto, msg_id)
        return
    if acao == "ac":                             # acompanhamento processual (administrador)
        R.tratar_acomp(resto, msg_id)
        return
    if acao == "pa":                             # 📝 produzir análise técnica (revisão das pendências)
        RD.tratar_botao_pend(resto, msg_id)
        return
    if acao == "px":                             # 📝 produzir documento: escolher qual
        RD.menu_produzir(resto, msg_id)
        return
    if acao == "pjd":
        PJ.levar_para_documento(resto, msg_id)
        return
    if acao in ("np", "pt", "pp", "pn", "pnx", "pnm"):               # processo novo e peça técnica pelos modelos
        PN.tratar_botao_novo(acao, resto, msg_id)
        return
    if acao == "pg":                             # 🏛️ painel do gestor (administrador)
        US.tratar_botao_painel(resto, msg_id)
        return
    if acao == "gia":
        IA_ADM.tratar_botao(resto, msg_id)
        return
    if dado == "go:usuarios":
        US.cmd_usuarios(msg_id)
        return
    if dado == "aj:video":                       # 🎬 vídeo institucional (Ajuda)
        import jasei.midia as MI
        N.em_thread(MI.botao_video)
    elif dado == "aj:video_funcoes":             # 🎬 tutorial das funções (Ajuda)
        import jasei.midia as MI
        N.em_thread(MI.botao_video, "funcoes")
    elif acao == "aj":                           # menus da ajuda: edita a mesma mensagem
        MN.mostrar_menu("desempenho" if resto == "estatisticas" and nivel == "admin" else resto, msg_id)
    elif acao == "cx" and resto.partition(":")[0] in ("continuar", "encerrar"):
        decisao, _, geracao = resto.partition(":")
        vigente = not geracao or re.fullmatch(r"[0-9]{1,12}", geracao)
        if not vigente or not RT.resolver_queda(decisao, qid=int(geracao) if geracao else None):
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
    elif acao == "cx":                           # caixa: página e filtro
        pag, _, filtro = resto.partition(":")
        filtro = CM.FILTROS_LONGOS.get(filtro, filtro)
        menu = pag.startswith("f")                # 🎛️ Filtros: o submenu na mesma mensagem
        pag = pag[1:] if menu else pag
        CM.cmd_caixa(f"/caixa {filtro}", msg_id=msg_id, pagina=int(pag) if pag.isdigit() else 1, menu_filtros=menu)
    elif acao == "rl":                           # 📑 relatórios semanal e diário (administração)
        if resto == "tela":
            R.tela_relatorio(msg_id)
        elif resto in ("dia", "dia_todos"):
            R.cmd_relatorio("/relatorio dia enviar" if resto == "dia_todos" else "/relatorio dia")
        elif resto in ("mes", "ano"):
            R.cmd_relatorio(f"/relatorio {resto}")
        else:
            R.cmd_relatorio("/relatorio enviar" if resto == "todos" else "/relatorio")
    elif acao == "ds":
        CM.cmd_desempenho(f"/desempenho {resto}", msg_id=msg_id)
    elif acao == "dp":
        dias, _, usuario = resto.partition(":")
        CM.cmd_desempenho(f"/desempenho {dias}", msg_id=msg_id, usuario=usuario)
    elif acao == "dr":                          # 📅 relatório do mês de um servidor
        mes, _, usuario = resto.partition(":")
        N.em_thread(CM.cmd_desempenho_mes, usuario, mes)
    elif acao == "dq":                          # 📄 PDF do mês de um servidor (gráficos e comparação com a unidade)
        mes, _, usuario = resto.partition(":")
        N.em_thread(CM.cmd_desempenho_pdf, usuario, mes)
    elif acao == "dc":
        partes = resto.split(":")
        DC.cmd_docs(f"/docs {partes[0]}", msg_id=msg_id, pagina=int(partes[1] if len(partes) > 1 and partes[1] else 1),
                 filtro=partes[2] if len(partes) > 2 else "")
    elif acao in ("rd", "rt", "ro", "mg", "mj", "ma", "mu", "mx", "mxs", "mt", "mf", "ms", "mm", "mk", "pe", "pd", "pk", "rs"):
        RD.tratar_botao_minuta(acao, resto, msg_id)
    elif acao in ("mc", "mcx", "mcf", "mv"):
        RD.tratar_botao_conferir(acao, resto, msg_id)
    elif acao in ("lp", "lm", "lq", "lx"):
        G.tratar_botao_licitacao(acao, resto, msg_id)
    # 2026-12-06.1 (dono): submenu usa o mesmo prefixo e permissão do orçamento.
    elif acao == "op" and resto.startswith("menu:"):
        digitos = resto[5:]
        if re.fullmatch(r"[0-9]{13,17}", digitos):
            CM.trocar_botoes(msg_id, CM.teclado_orcamento(digitos))
    elif acao == "op" and resto in ("rec", "prc", "cmp"):
        # 2026-12-06.3 (dono): recupera o cartão pelo retorno do submenu sem trocar os callbacks.
        linhas = ((cq.get("message") or {}).get("reply_markup") or {}).get("inline_keyboard") or []
        processo = next((b["callback_data"][3:] for linha in linhas for b in linha
                         if re.fullmatch(r"pm:[0-9]{13,17}", b.get("callback_data", ""))), "")
        G.tratar_botao_orcar(acao, resto, msg_id, processo=processo)
    elif acao in ("op", "oj", "od"):
        G.tratar_botao_orcar(acao, resto, msg_id)
    elif acao in ("sg", "sk"):
        if (cq.get("from") or {}).get("id") != chat or cq["message"]["chat"].get("type", "private") != "private":
            return
        digitos, _, referencia = resto.partition(":")
        if acao == "sg":
            RD.confirmar_assinatura(digitos, referencia, msg_id)
        else:
            token, _, pagina = referencia.partition(":")
            if pagina:
                RD.pagina_assinatura(digitos, token, msg_id, pagina)
            elif not re.fullmatch(r"[A-Za-z0-9_-]{24}", token):
                N.enviar(RD.AVISO_PREVIA)
            elif RD.usa_credencial_guardada(chat) or not RD.avisar_navegador_ocupado_para_assinar():
                N.editar(msg_id, "✍️ Pedido de assinatura recebido. Aguarde a conferência.")
                RD.assinar(digitos, token)
    elif acao == "md":
        CM.cmd_meu_desempenho(int(resto) if resto in ("7", "30", "90") else 30, msg_id)
    elif acao == "du":                          # 🏢 estatísticas da caixa (somadas, sem comparar pessoas)
        CM.cmd_estatisticas_unidade(int(resto) if resto in ("7", "30", "90") else 30, msg_id)
    elif acao == "rg":
        RD.MG.responder(resto, msg_id)
    elif acao == "li":                          # 🚫 tira uma lição das conferências (só o administrador)
        RD.LI.recusar(resto, msg_id)
    elif acao == "er":
        digitos, _, caixa = resto.partition(":")          # a caixa do cartão, mesmo que a pessoa tenha trocado depois
        with sei_unidades.usar(caixa if caixa in sei_unidades.perfis() else sei_unidades.ativa()):
            MN.perguntar("erro", f"{digitos}:{sei_unidades.ativa()}")
    elif acao == "erx":
        AN.aplicar_erro(resto, msg_id)
    elif acao == "ca":
        MN.perguntar("correcao", resto)
    elif acao == "pj":
        digitos, _, caixa = resto.partition(":")
        if caixa and caixa != sei_unidades.ativa():       # a conversa é de outra caixa da pessoa: abre o cartão nela
            MN.trabalhar_como(caixa, digitos)
        else:
            PJ.abrir(digitos, msg_id)
    elif acao == "pjs":
        espera = N.ESPERAS.get(chat) or {}
        if espera.get("extra") == resto and espera.get("unidade") == sei_unidades.ativa():
            PJ.sair(chat, "💬 Conversa encerrada.")
    elif acao == "pjn":
        PJ.recomecar(resto)
    elif acao == "pjo" and resto.isascii() and resto.isdigit():
        N.em_thread(PM.ouvir, resto, msg_id)
    elif acao == "am":
        AN.analise_minuciosa(resto)
    elif acao == "ao":                          # ✨ profunda com oferta restrita a Opus
        AN.analise_minuciosa(resto, opus=True)
    elif acao == "aq":
        if resto.isascii() and resto.isdigit():
            N.em_thread(AN.escolher_ia_aprofundar, resto)
    elif acao == "aqm" and AN.permite_esforco(pedido_ia["conta"]):
        AN.escolher_esforco_aprofundar(resto, pedido_ia)
    elif acao in ("aqm", "aqe"):
        AN.analise_minuciosa(resto.split(":", 1)[0], pedido_ia=pedido_ia)
    elif acao == "ps":                          # procurar no SEI (processo de 13/14 dígitos ou documento)
        if len(resto) in (13, 14):
            SC.procurar_no_sei(N.modulo_resumo().formatar_numero(resto))
        else:
            SC.procurar_no_sei(resto, documento=True)
    elif acao == "ar":                          # ⚡ análise rápida depois de produzir um documento
        SC.analise_rapida(resto)
    elif acao == "sa":
        N.editar(msg_id, "✅ Você pode pedir a análise depois, pelo cartão do processo.",
               botoes={"inline_keyboard": [[N.b("🗂️ Cartão", f"pc:{resto}")]]})
    elif acao == "nc":                          # 📚 normas citadas (depois do Completo)
        CM.enviar_normas(resto)
    elif acao == "pq":                          # texto solto enviado como pergunta
        pergunta = MN.SUGESTOES.get(resto, "")
        if pergunta:
            PG.responder_ja_sei(pergunta)
    elif acao in ("pm", "pv"):                  # 🛠️ Mais ações / ⬅️ Voltar no próprio cartão
        CM.menu_do_cartao(resto, msg_id, acao == "pm")
    elif acao == "rz":                          # 🔄 menu de retomada depois de reiniciar
        RT.escolher_retomada(resto)
    elif acao == "ks":                          # 🛑 Parar TUDO e 🔓 Liberar
        CM.botao_kill(resto, msg_id)
    elif acao == "rq":                          # 🌙 noite perdida: rodar agora ou deixar para a noite
        N.em_thread(RT.escolher_recuperacao, resto)
    elif acao == "ctr":                         # 📐 relatório da conferência técnica (PDF)
        aviso = N.enviar("📐 Gerando o relatório técnico em PDF…")
        N.em_thread(CM.enviar_relatorio_conferencia, resto, True, aviso)
    elif acao == "cc":                          # 🧮 conferência dos cálculos (drenagem, pavimentação, terraplenagem)
        digitos, _, modo = resto.partition(":")
        AN.conferir_calculos(digitos, refazer=modo == "novo")
    elif acao == "mdc":                         # 📏 conferência da medição (GERAAM)
        digitos, _, modo = resto.partition(":")
        AN.conferir_medicao(digitos, refazer=modo == "novo")
    elif acao == "mds":
        AN.minuta_da_medicao(resto, msg_id)
    elif acao == "rv":
        AN.revisao_processual(resto)
    elif acao == "rsa":
        unidade, _, pagina = resto.partition(":")
        if unidade in sei_unidades.perfis() and pagina.isdigit():
            with sei_unidades.usar(unidade):
                AN.tela_saidas_atencao(int(pagina), msg_id)
    elif acao == "rr":
        digitos, _, unidade = resto.partition(":")          # a lista das saídas é da caixa dela, não da que a pessoa usa
        with sei_unidades.usar(unidade if unidade in sei_unidades.perfis() else sei_unidades.ativa()):
            AN.mostrar_revisao(digitos)
    elif acao in ("dk", "dl", "da"):
        digitos, _, ordem = resto.partition(":")
        if acao == "dk":
            # 2026-12-06.6 (dono): aceita o botão antigo e o botão com a origem da ficha.
            ordem, _, origem = ordem.partition(":")
            pagina, _, filtro = origem.partition(":")
            pagina = int(pagina) if re.fullmatch(r"[0-9]{1,8}", pagina) else 1
            DC.cmd_documento(digitos, ordem, msg_id, pagina=max(1, pagina),
                             filtro=filtro if filtro in DC.FILTROS_DOCS else "")
        elif acao == "dl":
            DC.baixar_documento(digitos, ordem)
        else:
            DC.analisar_documento(digitos, ordem)
    elif acao in ("hc", "ha") and re.fullmatch(r"[0-9]{13,17}", resto):
        if acao == "ha":
            AS.pedir(resto)
            return
        texto, pede_arquivo = sei_historia.tela(resto, pode_ver=US.filtro_processos(chat))
        botoes = [N.b("📎 Mandar o arquivo", f"ha:{resto}:{sei_unidades.ativa()}")] if pede_arquivo else []
        voltar = [N.b("↩️ Voltar ao cartão", f"pc:{resto}")]
        N.enviar(texto, html=True, enriquecer=False,
                 botoes={"inline_keyboard": MN.montar_teclado(botoes, rodape=voltar)})
    elif acao == "pc":
        MN.cancelar_espera("ha", resto)
        conversa = PJ.em_conversa(chat)
        if conversa is not None and conversa != so_digitos(resto):
            PJ.sair(chat)
        CM.enviar_cartao(resto)
    elif acao == "mf2":
        MF.mostrar(resto, msg_id)
    elif acao == "sx":                           # 🔁 seletor de caixa (quem tem mais de uma lotação)
        if resto == "?":
            MN.mostrar_seletor(msg_id)
        else:
            espera = N.ESPERAS.get(chat, {})
            if espera.get("acao") == "pensar" and espera.get("unidade") != resto:
                PJ.sair(chat)
            MN.escolher_caixa(resto, msg_id)
    elif acao == "tc":                           # Trabalhar como <unidade>: cartão de outra caixa da pessoa
        sigla, _, digitos = resto.partition(":")
        MN.trabalhar_como(sigla, digitos)
    elif acao == "ask":
        tipo, _, extra = resto.partition(":")
        if tipo not in US.ASK_POR_BOTAO:            # botão forjado (ex.: ask:edit_usuario): as demais perguntas só o
            US.avisar_bloqueio()                    # próprio robô abre, depois de conferir a permissão
            return
        MN.perguntar(tipo, extra)
    elif acao == "bs":
        CM.cmd_buscar(f"/buscar {MN.SUGESTOES.get(resto, '')}")
    elif acao == "cf":                           # confirmação antes das tarefas longas
        texto, _ = MN.CONFIRMAR.get(resto, ("", ""))
        if resto == "minuciosa":
            texto = MN.CONFIRMAR_MINUCIOSA_COM_IA
        if resto == "analisar" and nivel == "admin":
            texto += MN.AVISO_COTA_ANALISE
        if texto:
            N.editar(msg_id, texto, botoes={"inline_keyboard": [[N.b("✅ Sim, começar", f"ok:{resto}"),
                                                                N.b("✖️ Cancelar", "aj:acoes")]]})
    elif acao == "ok":
        _, comando = MN.CONFIRMAR.get(resto, ("", ""))
        if comando:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
            tratar({"chat": {"id": chat}, "text": comando})
    elif acao == "go":
        if resto == "status_editar":
            CM.cmd_status(msg_id=msg_id)
        elif resto == "parar" or resto.startswith("parar:"):
            CM.parar_trabalho(resto.partition(":")[2])
        else:
            if resto == "chrome":
                SC.abrir_chrome()
                return
            if resto == "parar_minuc":
                CM.parar_trabalho("minuc")
                return
            if resto == "fundo_retomar":
                CM.pausar_fundo(0)
                N.registrar("/parar", "profundas de fundo retomadas")
                N.enviar("🔬 As análises detalhadas automáticas voltam a rodar quando o limite das contas de IA permitir.")
                return
            if resto in ("chrome_oculto", "chrome_visivel"):
                # 2026-12-06.1 (dono): atualiza o alternador quando o toque veio do Sistema.
                texto_menu = (cq.get("message") or {}).get("text") or ""
                args = (resto.split("_")[1],)
                if "🔒 Sistema" in texto_menu.splitlines():
                    args += (msg_id,)
                N.em_thread(SC.trocar_modo_chrome, *args)
                return
            if resto == "meus":
                CM.cmd_meus_processos(msg_id)
                return
            if resto == "revisoes":
                AN.cmd_revisoes()
                return
            if resto == "log":
                N.em_thread(RT.cmd_log_estudo)
                return
            if resto == "rotina":
                tratar({"chat": {"id": N.chat_atual()}, "text": "/rotina"})
                return
            if resto == "revsaidas":
                verificar_saidas_pedidas()
                return
            if resto == "meudes":
                CM.cmd_meu_desempenho(30)
                return
            if resto == "plano":
                N.em_thread(Q.cmd_plano_agora)
                return
            if resto.startswith("fundo_dia"):      # 2026-10-30.1: o botão 🔬 saiu (de dia, nada automático)
                N.enviar("ℹ️ Este botão saiu. Veja a situação das análises em /status.")
                return
            if resto == "cota":
                Q.cmd_cota()
                return
            if resto == "claude_deck":
                N.em_thread(Q.login_claude_pelo_deck)
                return
            if resto == "claude_pronto":
                N.em_thread(Q.login_claude_pronto)
                return
            if resto == "claude_login":
                N.enviar("🔑 Abrindo o login do claude.ai no navegador do SEI…")
                N.em_thread(Q.entrar_no_claude)
                return
            if resto == "planilha_atualizar":
                N.em_thread(RT.planilha_atualizada)
                return
            if resto == "entrar":
                if not SC.tem_credencial():
                    N.enviar("🔑 Não há senha do SEI guardada, então não consigo entrar sozinho. O administrador guarda a senha no "
                           "terminal do aparelho com:\n<code>~/sei-venv/bin/python ~/sei_coleta/sei_credencial.py salvar</code>",
                           html=True)
                else:
                    entrar_no_sei_pedido()
                return
            comando = {"caixa": "/caixa", "painel": "/pendencias", "gargalos": "/gargalos", "reuniao": "/reuniao", "novidades": "/novidades", "status": "/status", "planilha": "/planilha", "planilha_ja": "/planilha_ja",
                       "palavras": "/palavras", "desempenho": "/desempenho",
                       "minutas": "/minutas"}.get(resto)
            if comando:
                tratar({"chat": {"id": chat}, "text": comando})
    elif resto.isdigit():                        # botões do cartão do processo
        if acao == "docs":
            DC.cmd_docs(f"/docs {resto}")
        elif acao == "full":
            CM.enviar_completo(resto)
        elif acao in ("anl", "var"):
            tratar({"chat": {"id": chat}, "text": f"/{'analisar' if acao == 'anl' else 'varrer'} {resto}"})
        elif acao == "nv":                       # 👁️ Visualizar e analisar (caixa): lê no SEI mesmo em vermelho e analisa
            tratar({"chat": {"id": chat}, "text": f"/varrer {resto} visualizar"})



@FP.pesado("verificação das saídas", botao="go:revsaidas")
def verificar_saidas_pedidas():
    if not N.tarefa.ocupar("verificação das saídas"):
        return

    def alvo():
        try:
            AN.revisar_saidas()
        finally:
            N.tarefa.liberar()

    N.em_thread(alvo, _entregar_tarefa=True)


@FP.pesado("login no SEI", botao="go:entrar")
def entrar_no_sei_pedido():
    if not N.tarefa.ocupar("login no SEI", chrome=True):
        return
    N.enviar("🔑 Entrando no SEI…")

    def alvo():
        try:
            SC.entrar_no_sei(vaga_reservada=True)
        finally:
            N.tarefa.liberar()

    N.em_thread(alvo, _entregar_tarefa=True)


FILAS = {}                       # chat → fila de atualizações (cada pessoa na sua ordem, uma de cada vez)
FILAS_TRAVA = threading.Lock()


def despachar(u):
    """Cada mensagem ou botão vai para a fila da pessoa e é tratado numa thread dela. O laço do Telegram não espera
    a resposta: uma ação demorada (status, caixa, cartão) não segura as outras pessoas nem a leitura das próximas
    mensagens. Na mesma pessoa a ordem é mantida."""
    origem = u.get("callback_query") or u.get("message") or {}
    chat = ((origem.get("message") or {}).get("chat") or origem.get("chat") or {}).get("id")
    import queue
    try:                                         # quem não tem cadastro divide uma fila só: antes, cada chat ou grupo
        chave = chat if (chat == N.CHAT_ID or US.nivel_de(chat)) else "sem cadastro"   # desconhecido criava uma thread
    except Exception:                            # permanente, sem limite
        chave = chat
    with FILAS_TRAVA:
        f = FILAS.get(chave)
        if f is None:
            f = FILAS[chave] = {"fila": queue.Queue(), "ocupada": False}
            threading.Thread(target=_trabalhar_fila, args=(f,), daemon=True).start()
        ocupada = f["ocupada"]
    if ocupada and "callback_query" in u:      # o botão responde na hora, mesmo com o pedido anterior em curso
        try:
            N.api("answerCallbackQuery", {"callback_query_id": u["callback_query"]["id"],
                                        "text": "⏳ Terminando o pedido anterior…"}, timeout=15)
        except Exception:
            pass
    f["fila"].put(u)


def _aviso_de_fixada(msg):
    """O Telegram anuncia "fixou uma mensagem": não é pedido de ninguém, e o do próprio robô só polui a conversa."""
    if (msg.get("from") or {}).get("is_bot"):
        try:
            N.api("deleteMessage", {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"]}, timeout=15)
        except Exception:
            pass


def atender_update(u):
    """Uma mensagem ou botão, atendido na caixa (unidade) que a pessoa escolheu."""
    origem = u.get("callback_query") or u.get("message") or {}
    chat = ((origem.get("message") or {}).get("chat") or origem.get("chat") or {}).get("id")
    try:
        unidade = US.unidade_ativa_de(chat) if chat else sei_unidades.PADRAO
    except Exception:
        unidade = sei_unidades.PADRAO
    N.ATUAL.pedido_admin = chat == N.CHAT_ID      # 2026-12-01.5: pedido do administrador ignora as travas do plano
    with sei_unidades.usar(unidade):
        if "callback_query" in u:
            try:
                tratar_botao(u["callback_query"])
            except Exception:
                N.evento("erro", onde="tratar botão", erro="falha_atendimento")
                N.enviar("⚠️ Não consegui executar a ação. Tente de novo. Se o problema continuar, avise o administrador.", chat=chat)
        elif "pinned_message" in (u.get("message") or {}):
            _aviso_de_fixada(u["message"])
        elif "message" in u:
            try:
                tratar(u["message"])
            except Exception:
                N.evento("erro", onde="tratar mensagem", erro="falha_atendimento")
                N.enviar("⚠️ Não consegui concluir o pedido. Tente de novo. Se o problema continuar, avise o administrador.", chat=chat)
    N.ATUAL.pedido_admin = False


def _digitando(u, fim):
    """Passou de 1,5 s: o Telegram mostra "digitando…" até a resposta sair (29/12/2026, dono)."""
    origem = u.get("callback_query") or u.get("message") or {}
    chat = ((origem.get("message") or {}).get("chat") or origem.get("chat") or {}).get("id")
    espera = 1.5
    while not fim.wait(espera):
        try:
            if not US.nivel_de(chat):
                return
            N.api("sendChatAction", {"chat_id": chat, "action": "typing"}, timeout=15)
        except Exception:
            pass
        espera = 4.5                                 # o aviso do Telegram dura 5 s


def _trabalhar_fila(f):
    while True:
        u = f["fila"].get()
        f["ocupada"] = True
        inicio, fim = time.time(), threading.Event()
        try:
            try:
                threading.Thread(target=_digitando, args=(u, fim), daemon=True).start()
            except RuntimeError:                     # sem thread livre: atende sem o aviso
                pass
            atender_update(u)
        finally:
            fim.set()
            f["ocupada"] = False
            seg = time.time() - inicio
            if seg > N.LENTO_SEG:
                acao = "botão" if "callback_query" in u else "mensagem"
                N.evento("lento", acao=acao, segundos=round(seg, 1))


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.contas_claude as CC  # noqa: E402
import jasei.pensar as PJ  # noqa: E402
import jasei.pensar_modelos as PM  # noqa: E402
import jasei.pensar_ponto as PZ  # noqa: E402
import jasei.ia.admin as IA_ADM  # noqa: E402
import jasei.ia.onboarding as IA_ONB  # noqa: E402
