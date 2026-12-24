"""jasei/processo_novo.py - parte do robô do Já SEI! separada do sei_bot.py.
O que ainda mora no sei_bot.py é chamado por B.nome; o de outros módulos, pelo alias deles."""
import functools
import hashlib
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
from sei_resumo import tem_analise
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path

import jasei.antigravity as AG
from jasei import anexos as AX
import jasei.fila_pedidos as FP
import jasei.nucleo as N  # noqa: E402,F401
import jasei.dom as D  # noqa: E402,F401
import jasei.unidades.gercon as G  # noqa: E402,F401
import jasei.relatorios as R  # noqa: E402,F401
import jasei.pergunte as PG  # noqa: E402,F401
import jasei.unidades.gerest as E  # noqa: E402,F401


PASTA_NOVOS = N.BASE / "novos"
PASTA_MODELOS = N.BASE / "modelos"
LIMITE_TELEGRAM_MB = 20                         # o Telegram não entrega ao robô arquivos maiores que isto
NOVO_ATIVO = {}                                 # chat -> processo novo que está recebendo arquivos
NOVO_TRAVA = threading.Lock()
DOWNLOADS_PENDENTES = {}
DOWNLOADS_TRAVA = threading.Lock()
ETAPAS_GRAVACAO = ("criando", "anexando", "conferir")
ETAPAS_ABERTAS = ("destino", "numero_destino", "dados", "arquivos", "conferencia", "falhou", *ETAPAS_GRAVACAO)
ETAPAS_RECEBENDO = ("destino", "numero_destino", "dados", "arquivos")   # arquivos mandados agora entram neste
ARQ_TIPOS_PROCESSO = N.BASE / "estado" / "_tipos_processo.json"         # lista lida do SEI (sei_preparar.py tipos)


def ler_modelos():
    """Modelos da unidade ativa: modelos/modelos.json (GEREST) ou modelos/<sigla>/modelos.json (as outras)."""
    sigla = sei_unidades.ativa()
    arq = PASTA_MODELOS / ("modelos.json" if sigla == sei_unidades.PADRAO else f"{sigla.lower()}/modelos.json")
    try:
        return json.loads(arq.read_text(encoding="utf-8")).get("modelos", [])
    except Exception:
        return []


def caminho_novo(nid):
    return PASTA_NOVOS / re.sub(r"[^0-9_]", "", nid) / "novo.json"


def ler_novo(nid):
    try:
        n = json.loads(caminho_novo(nid).read_text(encoding="utf-8"))
        return n if n.get("id") == nid and n.get("unidade", sei_unidades.ativa()) == sei_unidades.ativa() else None
    except Exception:
        return None


def gravar_novo(n, *, previa=False):
    arq = caminho_novo(n["id"])
    arq.parent.mkdir(parents=True, exist_ok=True)
    if not previa:
        n.pop("confirmacao", None)
    AX.gravar_duravel(arq, n)


def _bloqueado(n):
    return n.get("etapa") in (*ETAPAS_GRAVACAO, "concluido", "encerrado") or bool(n.get("pendente_sei"))


def alterar_novo(nid, *, executor=False, **campos):
    with NOVO_TRAVA:
        n = ler_novo(nid)
        if n is not None and (executor or not _bloqueado(n)):
            n.update(campos)
            gravar_novo(n)
        return n


def novos_em_aberto():
    saida = []
    for arq in sorted(PASTA_NOVOS.glob("*/novo.json"), reverse=True) if PASTA_NOVOS.exists() else []:
        try:
            n = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        idade = time.time() - arq.stat().st_mtime
        if (n.get("etapa") in ETAPAS_ABERTAS and idade < 14 * 86400
                and n.get("unidade", sei_unidades.ativa()) == sei_unidades.ativa()):
            saida.append(n)
    return saida[:5]


def tipos_usados():
    """Tipos de processo já usados (mais recentes primeiro)."""
    vistos = []
    for arq in sorted(PASTA_NOVOS.glob("*/novo.json"), reverse=True) if PASTA_NOVOS.exists() else []:
        try:
            t = json.loads(arq.read_text(encoding="utf-8")).get("tipo_processo", "")
        except Exception:
            continue
        if t and t not in vistos:
            vistos.append(t)
    return vistos[:4]


def tipos_processo_sei():
    try:
        return json.loads(ARQ_TIPOS_PROCESSO.read_text(encoding="utf-8")).get("tipos") or []
    except Exception:
        return []


def buscar_tipos(texto):
    """Tipos da lista do SEI que contêm todas as palavras digitadas (sem acento)."""
    palavras = [p for p in N.normalizar_txt(texto) if len(p) > 1]
    tipos = tipos_processo_sei()
    if not palavras:
        return []
    return [(i, t) for i, t in enumerate(tipos) if all(p in " ".join(N.normalizar_txt(t)) for p in palavras)]


def novo_menu(msg_id=None):
    """🆕 Novo processo: criar um processo no SEI, analisar um já montado ou continuar um em preparação."""
    abertos = novos_em_aberto()
    linhas = [[N.b("🆕 Criar processo", "np:novo"), N.b("📝 Produzir documento", "np:ja")]]
    linhas += [[N.b(f"▶️ Continuar: {(n.get('especificacao') or n.get('tipo_processo') or 'sem dados')[:30]}",
                    f"np:vw:{n['id']}")] for n in abertos]
    linhas.append([N.b("🏠 Início", "aj:inicio")])
    texto = ("🆕 <b>Novo processo</b>\n\n🆕 <b>Criar processo</b>: você manda os dados e os arquivos; eu inicio o "
             "processo no SEI, incluo os documentos, analiso e redijo a peça técnica.\n"
             "📝 <b>Produzir documento</b>: para um processo que já existe no SEI. Leio o processo, analiso (ou uso a "
             "análise que já existe) e você escolhe o documento: análise técnica (com a revisão das pendências), termo, "
             "despacho ou outro. O mesmo botão está no cartão do processo.\n"
             "📎 <b>Ou mande o arquivo aqui</b>: pergunto se ele vai para um processo existente ou para um novo.")
    if msg_id:
        N.editar(msg_id, texto, botoes={"inline_keyboard": linhas})
    else:
        N.enviar(texto, html=True, botoes={"inline_keyboard": linhas})


@FP.pesado("leitura de processo", processo=lambda numero: numero, admin=True)
def processo_montado(numero):
    """Processo que já existe no SEI: coleta agora (dados e documentos) e pergunta da análise e da peça."""
    nid = datetime.now().strftime("%Y%m%d_%H%M%S%f")
    gravar_novo({"id": nid, "numero": numero, "origem": "existente", "etapa": "montado", "arquivos": [], "anexados": [],
                 "criado_em": datetime.now().isoformat(timespec="minutes"), "por": US.nome_de(N.chat_atual())})
    painel = N.Painel(f"Lendo {numero} no SEI", "🔄")
    painel.atualizar(0.0, etapa="Lendo o processo e os documentos…", forcar=True)

    def fim(codigo, ultimas):
        pasta = AN.pasta_do_processo(numero)
        dados = {}
        try:
            dados = json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if pasta else {}
        except Exception:
            pass
        if not dados.get("andamentos"):
            painel.concluir("Não consegui abrir este processo no SEI: o número pode não existir ou a unidade não tem "
                            "acesso a ele. Confira o número e mande de novo."
                            + ("" if codigo == 0 else f" <code>código {codigo}</code>"), "⚠️")
            return
        painel.concluir("Li o processo no SEI." + ("" if codigo == 0 else " A leitura teve problema; sigo com o que foi lido."),
                        "✅" if codigo == 0 else "⚠️")
        if tem_analise(pasta):                       # já analisado: direto às pendências (refazer fica no botão)
            N.enviar("Este processo já tem análise. Quer refazer antes ou seguir com ela?",
                   botoes={"inline_keyboard": [[N.b("▶️ Escolher doc", f"px:{so_digitos(numero)}")],
                                               [N.b("🔬 Aprofundada", f"np:ap:{nid}"), N.b("🧠 Reanalisar", f"np:as:{nid}")]]})
        else:
            perguntar_analise_novo(nid)

    N.rodar_em_segundo_plano(f"leitura de {numero} no SEI", [N.PY, "sei_caixa.py", numero], fim, painel=painel)


def novo_comecar(msg_id=None):
    nid = datetime.now().strftime("%Y%m%d_%H%M%S%f")
    (PASTA_NOVOS / nid / "arquivos").mkdir(parents=True, exist_ok=True)
    gravar_novo({"id": nid, "unidade": sei_unidades.ativa(), "etapa": "dados", "criado_em": datetime.now().isoformat(timespec="minutes"),
                 "por": US.nome_de(N.chat_atual()), "arquivos": [], "anexados": []})
    NOVO_ATIVO[N.chat_atual()] = nid                  # arquivo mandado durante as perguntas já entra neste
    texto = ("🆕 <b>Novo processo</b>\n\nVou pedir, nesta ordem: o <b>tipo</b> do processo, a <b>especificação</b>, o "
             "<b>interessado</b> e os <b>arquivos</b>. Nada vai para o SEI antes da sua confirmação no fim.\n\n")
    if msg_id:
        N.editar(msg_id, texto + "<i>Responda à pergunta abaixo.</i>")
    else:
        N.enviar(texto + "<i>Responda à pergunta abaixo.</i>", html=True)
    novo_perguntar(nid)


def novo_perguntar(nid):
    """Faz a próxima pergunta que falta (tipo, especificação, interessado) ou pede os arquivos."""
    n = ler_novo(nid)
    if not n:
        N.enviar("❌ Este processo novo não existe mais. Comece de novo em 🆕 Novo processo.")
        return
    chat = N.chat_atual()
    if not n.get("tipo_processo"):
        sug = tipos_usados()
        linhas = [[N.b(t[:60], f"np:tp:{nid}:{i}")] for i, t in enumerate(sug)]
        N.ESPERAS[chat] = {"acao": "novo_tipo", "extra": nid, "ate": time.time() + 1800}
        if tipos_processo_sei():
            texto = ("📋 <b>Tipo do processo</b>\nEscreva uma ou duas palavras (ex.: \"aprovação projeto\", \"drenagem\") "
                     f"e mostro os tipos do SEI que combinam ({len(tipos_processo_sei())} na lista)"
                     + (", ou toque em um dos já usados" if sug else "") + ".")
            linhas.append([N.b("🔄 Reler lista", f"np:lt:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")])
        else:
            texto = ("📋 <b>Tipo do processo</b>\nAinda não tenho a lista de tipos do SEI. Toque em 📋 Ler os tipos do SEI "
                     "(só leio, não crio nada) ou escreva o tipo como aparece em Iniciar Processo "
                     "(ex.: \"Infraestrutura: Aprovação de Projeto\")" + (", ou toque em um dos já usados" if sug else "") + ".")
            linhas.append([N.b("📋 Ler tipos SEI", f"np:lt:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")])
        N.enviar(texto, html=True, botoes={"inline_keyboard": linhas})
    elif not n.get("especificacao"):
        N.ESPERAS[chat] = {"acao": "novo_espec", "extra": nid, "ate": time.time() + 1800}
        N.enviar("📝 <b>Especificação</b> do processo (até 100 caracteres). Ex.: \"Aprovação de projetos de drenagem e "
               "pavimentação – Residencial Bela Vista\".", html=True,
               botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"np:x:{nid}")]]})
    elif "interessado" not in n:
        N.ESPERAS[chat] = {"acao": "novo_interessado", "extra": nid, "ate": time.time() + 1800}
        N.enviar("👤 <b>Interessado</b> (empresa ou pessoa, como está cadastrado no SEI). Se não estiver cadastrado, "
               "aviso e você inclui depois.", html=True,
               botoes={"inline_keyboard": [[N.b("▶️ Sem interessado", f"np:si:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")]]})
    else:
        novo_pedir_arquivos(nid)


@FP.pesado("leitura de tipos de processo", identidade=lambda nid: nid, admin=True)
def ler_tipos_no_sei(nid):
    """Lê no SEI a lista de tipos de processo (Iniciar Processo, sem criar nada) e volta à pergunta do tipo."""
    sessao = SC.sessao_para_tarefa()               # entra sozinho também sem aba logada (código 3)
    if sessao != 0:
        N.enviar(f"⚠️ Não consegui ler a lista de tipos (SEI: {N.DESCR_SESSAO.get(sessao, sessao)}). Toque em 🔑 Entrar no SEI "
               "ou escreva o tipo como aparece no SEI.",
               botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar")]]})
        return
    painel = N.Painel("Lendo os tipos de processo do SEI", "📋")
    painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", detalhe="só leitura: nada é criado", forcar=True)
    if not N.tarefa.ocupar("leitura dos tipos de processo", painel, True):
        # 2026-12-05.10 (dono): encerra o painel sem vaga.
        painel.concluir(N.msg_ocupado(), "⏳")
        return

    def alvo():
        try:
            r = rodar_preparar(["tipos"], painel)
            painel.concluir(N.esc(r.get("mensagem") or "A leitura não terminou."), "✅" if r.get("ok") else "⚠️")
        finally:
            N.tarefa.liberar()
            N.tarefa.chrome = False
        novo_perguntar(nid)

    N.em_thread(alvo, _entregar_tarefa=True)


def novo_pedir_arquivos(nid):
    n = alterar_novo(nid, etapa="arquivos")
    NOVO_ATIVO[N.chat_atual()] = nid
    pasta = PASTA_NOVOS / nid / "arquivos"
    if n and n.get("origem") == "anexar":
        N.enviar(f"📎 Os arquivos vão para o processo <b>{N.esc(n['numero'])}</b>"
               + (f" ({N.esc(n['especificacao'])})" if n.get("especificacao") else " (ainda não lido no SEI)")
               + ". Mande mais arquivos, se houver, e toque em ✅ Terminei. Depois, mostro o tipo e o nome de cada "
                 "um para você conferir antes de incluir.", html=True,
               botoes={"inline_keyboard": [[N.b("✅ Terminei", f"np:fim:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")]]})
        if n.get("arquivos"):
            alterar_novo(nid, msg_lista=None)
            atualizar_lista_novo(nid)
        return
    N.enviar(f"📎 <b>Mande os arquivos do processo</b>\n\nVocê pode mandar vários de uma vez.\nPara preservar a qualidade, escolha "
           "<b>Arquivo</b> em vez de Foto.\nA legenda, se "
           "houver, ajuda a definir o nome do documento no SEI.\n\n"
           f"<i>O Telegram não entrega arquivos acima de {LIMITE_TELEGRAM_MB} MB. Para esses, copie o arquivo no "
           "computador onde o Já SEI! funciona, na pasta deste processo. Peça apoio ao administrador antes de tocar em "
           "Terminei.</i>",
           html=True, botoes={"inline_keyboard": [[N.b("✅ Terminei", f"np:fim:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")]]})
    if n and n.get("arquivos"):
        atualizar_lista_novo(nid)


def tamanho_txt(nbytes):
    return f"{nbytes / 1048576:.1f} MB".replace(".", ",") if nbytes >= 1048576 else f"{max(1, nbytes // 1024)} kB"


def atualizar_lista_novo(nid):
    """Uma mensagem só com os arquivos recebidos, editada a cada arquivo novo."""
    with NOVO_TRAVA:
        n = ler_novo(nid)
        if not n or _bloqueado(n):
            return
        linhas = [f"📎 <b>Arquivos recebidos ({len(n['arquivos'])})</b>"]
        linhas += [f"{i}. {N.esc(a['arquivo'])} · {tamanho_txt(a.get('tamanho', 0))}" for i, a in enumerate(n["arquivos"], 1)]
        if n.get("etapa") == "destino":
            if not n["arquivos"]:
                linhas.append("<i>baixando…</i>")
            linhas.append("\n❔ <b>Para onde vão?</b>\n📎 <b>Processo existente</b>: você informa o número e incluo os "
                          "arquivos como documentos externos.\n🆕 <b>Processo novo</b>: você escolhe o tipo e conduzo as "
                          "próximas etapas.\n<i>Pode mandar mais arquivos antes de escolher.</i>")
            botoes = {"inline_keyboard": [[N.b("📎 Processo existente", f"np:dx:{nid}"), N.b("🆕 Novo processo", f"np:dn:{nid}")],
                                          [N.b("✖️ Cancelar", f"np:x:{nid}")]]}
        else:
            botoes = {"inline_keyboard": [[N.b("✅ Terminei", f"np:fim:{nid}"), N.b("✖️ Cancelar", f"np:x:{nid}")]]}
        texto = N.modulo_resumo().limitar_itens("", linhas, 3900)   # corta em linha inteira, não no meio da tag (agy r3 A11)
        msg = n.get("msg_lista")
        novo_msg = N.editar(msg, texto, botoes=botoes, so_editar=True) if msg else None
        if not novo_msg:
            novo_msg = N.enviar(texto, html=True, botoes=botoes)
        if novo_msg and novo_msg != msg:
            n["msg_lista"] = novo_msg
            gravar_novo(n)


def nome_livre(pasta, nome):
    nome = re.sub(r"[\\/\x00-\x1f]", "_", nome).strip() or "arquivo"
    alvo, i = pasta / nome, 2
    while alvo.exists():
        alvo = pasta / f"{Path(nome).stem}_{i}{Path(nome).suffix}"
        i += 1
    return alvo


def receber_arquivo(msg):
    """Arquivo ou foto mandado ao robô: entra no processo novo em preparação."""
    chat = N.chat_atual()
    nid = NOVO_ATIVO.get(chat)
    try:
        recente = bool(nid) and time.time() - caminho_novo(nid).stat().st_mtime < 2 * 3600
    except Exception:
        recente = False
    if not recente or (ler_novo(nid) or {}).get("etapa") not in ETAPAS_RECEBENDO:
        # arquivo solto: abre o protocolo e pergunta se vai para um processo existente ou para um novo
        nid = base_nid = datetime.now().strftime("%Y%m%d_%H%M%S")
        i = 2
        while caminho_novo(nid).exists():
            nid, i = f"{base_nid}_{i}", i + 1
        (PASTA_NOVOS / nid / "arquivos").mkdir(parents=True, exist_ok=True)
        gravar_novo({"id": nid, "unidade": sei_unidades.ativa(), "etapa": "destino", "criado_em": datetime.now().isoformat(timespec="minutes"),
                     "por": US.nome_de(chat), "arquivos": [], "anexados": []})
        NOVO_ATIVO[chat] = nid
        atualizar_lista_novo(nid)
    if msg.get("document"):
        d = msg["document"]
        nome = d.get("file_name") or f"arquivo_{msg.get('message_id')}"
    else:
        d = sorted(msg["photo"], key=lambda f: f.get("file_size", 0))[-1]
        nome = f"foto_{msg.get('message_id')}.jpg"
    if d.get("file_size", 0) > LIMITE_TELEGRAM_MB * 1048576:
        pasta = PASTA_NOVOS / nid / "arquivos"
        N.enviar(f"⚠️ <b>{N.esc(nome)}</b> tem {tamanho_txt(d['file_size'])}, e o Telegram não entrega arquivos acima "
               f"de {LIMITE_TELEGRAM_MB} MB. Copie-o no computador do Já SEI!, em <code>{N.esc(str(pasta).replace(str(Path.home()), '~'))}"
               "</code>; ele entra quando você tocar em ✅ Terminei.", html=True)
        return
    # 2026-12-22 (auditoria): chave por operação para downloads repetidos do mesmo file_id não liberarem cedo.
    chave_dl = uuid.uuid4().hex
    with DOWNLOADS_TRAVA:
        DOWNLOADS_PENDENTES.setdefault(nid, set()).add(chave_dl)
    N.em_thread(baixar_anexo, nid, d["file_id"], nome, (msg.get("caption") or "").strip(), chave_dl)


def baixar_do_telegram(file_id):
    """Bytes de um arquivo mandado ao robô (até LIMITE_TELEGRAM_MB; download cortado vira erro)."""
    caminho = N.api("getFile", {"file_id": file_id}, timeout=30)["result"]["file_path"]
    with urllib.request.urlopen(f"https://api.telegram.org/file/bot{N.TOKEN}/{caminho}", timeout=300) as r:
        dados = r.read(LIMITE_TELEGRAM_MB * 1048576 + 1)
        if len(dados) > LIMITE_TELEGRAM_MB * 1048576:
            raise ValueError(f"passou de {LIMITE_TELEGRAM_MB} MB")
        if r.length:                       # read(n) não acusa download cortado; read() acusava
            raise ValueError("download incompleto")
    return dados


def baixar_anexo(nid, file_id, nome, dica="", pendencia=None):
    try:
        try:
            dados = baixar_do_telegram(file_id)
        except Exception as e:
            N.enviar(f"⚠️ Não consegui baixar {nome} do Telegram. Mande o arquivo de novo. ({str(e).replace(N.TOKEN, '***')})")
            return
        with NOVO_TRAVA:
            n = ler_novo(nid)
            if not n or n.get("etapa") not in ETAPAS_RECEBENDO:
                return
            alvo = nome_livre(PASTA_NOVOS / nid / "arquivos", nome)
            alvo.write_bytes(dados)
            n["arquivos"].append({"arquivo": alvo.name, "caminho": str(alvo), "tamanho": len(dados),
                                  **({"dica": dica[:200]} if dica else {})})
            gravar_novo(n)
        atualizar_lista_novo(nid)
    finally:
        with DOWNLOADS_TRAVA:
            pendentes = DOWNLOADS_PENDENTES.get(nid)
            if pendentes:
                pendentes.discard(pendencia or file_id)
                if not pendentes:
                    DOWNLOADS_PENDENTES.pop(nid, None)


def sincronizar_pasta(n):
    """Arquivos copiados direto no computador do Já SEI! (acima de 20 MB) entram na lista."""
    pasta = PASTA_NOVOS / n["id"] / "arquivos"
    conhecidos = {a["arquivo"] for a in n["arquivos"]}
    for p in sorted(pasta.iterdir()) if pasta.exists() else []:
        if not p.is_symlink() and p.is_file() and p.name not in conhecidos and not p.name.startswith("."):
            excluido = n.get("excluidos", {}).get(p.name)
            if excluido and excluido == AX.resumo_arquivo(p):
                continue
            n["arquivos"].append({"arquivo": p.name, "caminho": str(p), "tamanho": p.stat().st_size, "origem": "copiado no aparelho"})
    n["arquivos"] = [a for a in n["arquivos"] if Path(a["caminho"]).exists()]
    return n


TIPOS_PELO_NOME = [(r"\bart\b|anota[cç][aã]o de responsabilidade", "Anotação de Responsabilidade Técnica"),
                   (r"\brrt\b", "Registro de Responsabilidade Técnica"), (r"memorial.*c[aá]lculo|\bcalculo", "Memorial de Cálculo"),
                   (r"memorial", "Memorial Descritivo"), (r"planta|prancha|projeto|\bdwg\b|\.dwg$", "Projeto"),
                   (r"requerimento|solicita", "Requerimento"), (r"of[ií]cio", "Ofício"), (r"licen[cç]a", "Licença"),
                   (r"decreto", "Decreto"), (r"contrato social|estatuto", "Contrato Social"), (r"procura[cç][aã]o", "Procuração"),
                   (r"cnpj|cart[aã]o", "Comprovante"), (r"rg|cnh|identidade|cpf", "Documento de Identificação"),
                   (r"foto|\.jpe?g$|\.png$|\.heic$", "Relatório Fotográfico"), (r"declara", "Declaração"),
                   (r"certid", "Certidão"), (r"or[cç]amento|planilha|\.xlsx?$", "Planilha")]


def classificacao_padrao(n):
    """Sem o Claude: tipo pelo nome do arquivo, nome na árvore pelo nome do arquivo."""
    saida = []
    for a in n["arquivos"]:
        base = f"{a['arquivo']} {a.get('dica', '')}".lower()
        tipo = next((t for padrao, t in TIPOS_PELO_NOME if re.search(padrao, base)), "Anexo")
        nome = re.sub(r"[_\-]+", " ", Path(a["arquivo"]).stem).strip()
        saida.append({"arquivo": a["arquivo"], "caminho": a["caminho"], "tipo_sei": tipo,
                      "nome_arvore": (a.get("dica") or nome)[:50], "data": "",
                      "formato": "digitalizado" if re.search(r"\.(jpe?g|png|heic)$", a["arquivo"], re.I) else "nato",
                      "observacao": "", "sha256": AX.resumo_arquivo(a["caminho"])})
        AX.definir_nivel(saida[-1], dica=a.get("dica", ""))
    return saida


def novo_terminei(nid, msg_id=None):
    with DOWNLOADS_TRAVA:
        pendentes = len(DOWNLOADS_PENDENTES.get(nid, ()))
    if pendentes:
        N.enviar(f"⏳ Ainda estou baixando {N.plural(pendentes, 'arquivo')}. Toque em ✅ Terminei de novo daqui a pouco.")
        return
    with NOVO_TRAVA:
        n = ler_novo(nid)
        if not n or _bloqueado(n):
            return
        n = sincronizar_pasta(n)
        gravar_novo(n)
    with DOWNLOADS_TRAVA:
        pendentes = len(DOWNLOADS_PENDENTES.get(nid, ()))
    if pendentes:
        N.enviar(f"⏳ Ainda estou baixando {N.plural(pendentes, 'arquivo')}. Toque em ✅ Terminei de novo daqui a pouco.")
        return
    if not n["arquivos"]:
        N.enviar("Ainda não recebi nenhum arquivo. Mande os arquivos e toque em ✅ Terminei.")
        return
    if n.get("origem") != "anexar" and not all(n.get(k) for k in ("tipo_processo", "especificacao")):
        novo_perguntar(nid)                           # ainda faltam dados do processo novo
        return
    NOVO_ATIVO.pop(N.chat_atual(), None)
    alterar_novo(nid, etapa="conferencia")
    if msg_id:
        CM.trocar_botoes(msg_id, {"inline_keyboard": []})
    classificar_novo(nid)


def _classificar_anexos(nid, anterior, painel, *, decisao):
    if anterior.get("id") != nid:
        raise ValueError("Identidade do pedido mudou.")
    arq = caminho_novo(nid)
    tipos = N.BASE / "estado" / "_tipos_externo.json"
    arquivos = anterior["arquivos"]
    oficiais = None
    entradas = []
    if tipos.exists():
        tipos = AG.arquivo_da_pasta(tipos.parent, tipos.name)
        oficiais = json.loads(tipos.read_text(encoding="utf-8"))["tipos"]
        entradas.append((tipos, tipos.name))
    copia = dict(anterior)
    for k in ("classificacao", "confirmacao", "resumo", "faltando", "excluidos", "anexos_sei", "recibo_abertura"):
        copia.pop(k, None)
    copia["arquivos"] = []
    hashes = {}
    for a in arquivos:
        origem = AG.arquivo_da_pasta(arq.parent / "arquivos", Path(a["caminho"]).name)
        if origem != Path(a["caminho"]):
            raise ValueError("Anexo fora da pasta do pedido.")
        hashes[a["arquivo"]] = AX.resumo_arquivo(origem)
        relativo = Path("arquivos") / origem.name
        entradas.append((origem, relativo))
        copia["arquivos"].append(dict(a, caminho=str(relativo)))
    roteiro = (N.BASE / ".claude/commands/classificar-anexos.md").read_text(encoding="utf-8")
    prompt = roteiro.replace("$ARGUMENTS", "novo.json e _tipos_externo.json no diretório atual")
    prompt += ("\nSe reconhecer dados pessoais, sugira nivel Restrito em cada item afetado. "
               "Se houver dúvida, deixe nivel vazio. A escolha final cabe ao servidor.")
    iniciais = {"novo.json": json.dumps(copia)}
    candidatos = AN.executar_arquivos_avulsos(anterior.get("numero") or "", prompt, "triagem",
                                             entradas, ("novo.json",), iniciais=iniciais, painel=painel,
                                             **AN.opcoes_ia_avulsa(decisao))
    novo = json.loads(candidatos["novo.json"])
    cl = novo.get("classificacao") if isinstance(novo, dict) else None
    campos = ("tipo_sei", "nome_arvore", "data", "formato", "observacao")
    if (not isinstance(cl, list) or novo.get("id") != nid or novo.get("numero") != anterior.get("numero")
            or len(cl) != len(arquivos) or not all(isinstance(c, dict) and
                all(isinstance(c.get(k, ""), str) for k in campos) and c.get("tipo_sei", "").strip()
                for c in cl)):
        raise ValueError("A tarefa terminou sem gravar uma classificação válida para todos os arquivos.")
    if oficiais is not None and (not isinstance(oficiais, list) or any(c["tipo_sei"] not in oficiais for c in cl)):
        raise ValueError("Tipo de documento ausente da lista oficial.")
    classificacao = []
    antigos = {d.get("arquivo"): d for d in anterior.get("classificacao") or []}
    for c, a in zip(cl, arquivos):
        nome = Path(a["caminho"]).name
        if c.get("arquivo") not in (None, "", nome, f"arquivos/{nome}", a["arquivo"]):
            raise ValueError("Classificação fora da ordem dos anexos.")
        doc = {**{k: c.get(k, "") for k in campos}, "arquivo": a["arquivo"], "caminho": a["caminho"],
               "sha256": hashes[a["arquivo"]]}
        doc["nome_arvore"] = doc["nome_arvore"][:50]
        doc["observacao"] = doc["observacao"][:300]
        if doc["formato"] not in ("", "digitalizado", "nato", "nato-digital"):
            raise ValueError("O formato do documento não foi reconhecido.")
        AX.conferir_arquivo(doc)
        antigo = antigos.get(a["arquivo"]) or {}
        AX.definir_nivel(doc, sugestao=c.get("nivel"), dica=a.get("dica", ""),
                         anterior=antigo if antigo.get("sha256") == doc["sha256"] else None)
        classificacao.append(doc)
    resumo, faltando = novo.get("resumo", ""), novo.get("faltando", [])
    if (not isinstance(resumo, str) or not isinstance(faltando, list)
            or not all(isinstance(x, str) for x in faltando)):
        raise ValueError("A síntese dos anexos é inválida.")
    with NOVO_TRAVA:
        atual = ler_novo(nid)
        if (not atual or _bloqueado(atual)
                or any(atual.get(k) != anterior.get(k) for k in ("id", "numero", "arquivos", "classificacao"))):
            raise ValueError("O pedido mudou durante a classificação.")
        if N.tarefa_interrompida():
            raise ValueError("Tarefa interrompida.")
        atual.update(classificacao=classificacao, resumo=resumo[:1200], faltando=[x[:300] for x in faltando])
        atual.pop("aviso_classificacao", None)
        gravar_novo(atual)


def _classificar_pelo_nome(nid, anterior, motivo):
    with NOVO_TRAVA:
        atual = ler_novo(nid)
        if (not atual or _bloqueado(atual) or atual.get("anexados")
                or any(atual.get(k) != anterior.get(k) for k in ("id", "numero", "arquivos", "classificacao"))):
            return False
        # Pedidos antigos sem versão podem conter correções humanas. A falha da IA
        # não autoriza sobrescrevê-las ou assumir que o conteúdo do arquivo é o mesmo.
        if any(not d.get("sha256") for d in atual.get("classificacao") or []):
            return False
        anteriores = {(d["arquivo"], d.get("sha256")): d for d in atual.get("classificacao") or []}
        classificacao = [anteriores.get((d["arquivo"], d["sha256"]), d) for d in classificacao_padrao(atual)]
        if classificacao != atual.get("classificacao"):
            atual.pop("resumo", None)
            atual.pop("faltando", None)
        gravar_novo(dict(atual, classificacao=classificacao,
                         aviso_classificacao=f"pelo nome dos arquivos: {motivo}"))
        return True


@FP.pesado("classificação de documentos", identidade=lambda nid: nid, processo=lambda nid: (ler_novo(nid) or {}).get("numero", ""), admin=True)
def classificar_novo(nid):
    """Propõe tipo, nome na árvore e data. Sem IA, preserva a classificação ou usa os nomes."""
    n = ler_novo(nid)
    if not n or n.get("id") != nid or _bloqueado(n):
        return N.enviar("⚠️ Esse pedido não está mais disponível.")
    painel = N.Painel(f"Classificando {N.plural(len(n['arquivos']), 'documento')}", "📋")
    painel.atualizar(None, etapa="Lendo cada arquivo para escolher o tipo no SEI…",
                     detalhe="costuma levar de 1 a 4 min", forcar=True)

    def alvo():
        try:
            with RT.trava_processo(n["numero"]) if n.get("numero") else nullcontext():
                anterior = ler_novo(nid)
                if not anterior:
                    painel.concluir("O processo novo não foi encontrado.", "⚠️")
                    return
                try:
                    anexos = caminho_novo(nid).parent / "arquivos"
                    entradas = [AG.arquivo_da_pasta(anexos, Path(a["caminho"]).name)
                                for a in anterior["arquivos"]]
                    tamanho = {"arquivos": len(entradas), "bytes": sum(a.stat().st_size for a in entradas)}
                    with AN.admitir_ia("triagem", interativo=True, tamanho=tamanho, item=nid) as d:
                        if d is None:
                            raise AN.EsperaIA({"motivo": "Triagem sem oferta do piloto."}, item=nid)
                        _classificar_anexos(nid, anterior, painel, decisao=d)
                        AN.marcar_ia_ok(d)
                except AN.EsperaIA as espera:
                    painel.concluir(str(espera), "⏳")
                    return
                except (OSError, ValueError, KeyError, TypeError) as erro:
                    if not N.tarefa_interrompida() and _classificar_pelo_nome(nid, anterior, N.sem_tags(str(erro))[:150]):
                        painel.concluir("Usei o nome dos arquivos para classificar. Confira abaixo.", "⚠️")
                    else:
                        painel.concluir(str(erro), "⚠️")
            mostrar_novo(nid)
        finally:
            N.tarefa.liberar()

    if not N.tarefa.ocupar("classificação dos documentos", painel):
        # 2026-12-05.10 (dono): encerra o painel sem vaga.
        painel.concluir(N.msg_ocupado(), "⏳")
        return
    N.em_thread(alvo, _entregar_tarefa=True)


def enviar_previa(linhas, botoes, *, chat=None):
    """Sem truncar anexos. Um erro em qualquer página impede o envio do botão final."""
    paginas, parte = [], ""
    for item in linhas:
        for linha in item.split("\n"):
            if len(linha) > 3900:
                return False
            if len(parte) + len(linha) + 1 > 3900:
                paginas.append(parte)
                parte = ""
            parte += ("\n" if parte else "") + linha
    paginas.append(parte)
    for i, texto in enumerate(paginas, 1):
        if not N.enviar(texto, chat=chat, html=True, botoes=botoes if i == len(paginas) else None, enriquecer=False):
            return False
    return True


def mostrar_novo(nid, msg_id=None):
    n = ler_novo(nid)
    if not n:
        N.enviar("❌ Não encontrei este pedido na unidade atual.")
        return
    cl = n.get("classificacao") or []
    feitos = set(n.get("anexados") or [])
    faltam = [c for c in cl if c["arquivo"] not in feitos]
    if n.get("numero"):
        linhas = ["📎 <b>Incluir no processo</b>", N.identificacao_processo(n["numero"])]
    else:
        linhas = ["🆕 <b>Novo processo</b>", f"🗂️ Tipo · {N.esc(n.get('tipo_processo'))}",
                  f"📝 Especificação · {N.esc(n.get('especificacao'))}",
                  f"🙋 Interessado · {N.esc(n.get('interessado') or 'sem interessado')}"]
    if n.get("resumo"):
        linhas.append(N.esc(str(n["resumo"])[:600]))
    linhas += [f"\n📎 <b>Documentos externos ({len(cl)})</b>", *AX.linhas_previa(n, N.esc)]
    if n.get("aviso_classificacao"):
        linhas.append(f"<i>Classificação {N.esc(n['aviso_classificacao'])}.</i>")
    teclado = []
    if n.get("etapa") in ETAPAS_GRAVACAO or n.get("pendente_sei"):
        pendente = n.get("pendente_sei") or {}
        alvo = N.esc(pendente.get("arquivo") or n.get("numero") or "a abertura")
        linhas.append(f"⚠️ Gravação em andamento ou sem confirmação. Confira {alvo} no SEI. "
                      "Suspendi novas tentativas para este pedido.")
        if not n.get("numero") and not N.tarefa.ocupada():
            teclado.append([N.b("📝 Informar nº do SEI", f"np:numero:{nid}")])
    elif not _bloqueado(n):
        indice = next((i for i, c in enumerate(cl, 1) if c.get("nivel") not in AX.NIVEIS), None)
        if indice:
            linhas.append(f"\n🔒 Escolha o nível do item {indice} · <b>{N.esc(cl[indice-1]['arquivo'])}</b>.\n"
                          "Para escolher vários, use Corrigir e escreva uma linha por item, como “2 nível restrito”.")
            chave = AX.versao_pedido(n)[:12]
            teclado.append([N.b(v, f"np:nv:{nid}:{indice}:{i}:{chave}") for i, v in enumerate(AX.NIVEIS)])
        elif faltam:
            teclado.append([N.b(f"📎 Conferir inclusão ({len(faltam)})", f"np:ia:{nid}") if n.get("numero")
                            else N.b("✅ Criar processo", f"np:ok:{nid}")])
        if faltam or not feitos:
            teclado.append([N.b("✏️ Corrigir", f"np:ed:{nid}")])
        if not feitos:
            teclado[-1].append(N.b("📎 Mais arquivos", f"np:mais:{nid}"))
            teclado.append([N.b("✖️ Cancelar", f"np:x:{nid}")])
    if n.get("numero"):
        teclado.append([N.b("🗂️ Cartão", f"pc:{so_digitos(n['numero'])}")])
    teclado.append([N.b("🏠 Início", "aj:inicio")])
    botoes = {"inline_keyboard": teclado}
    if msg_id and len("\n".join(linhas)) <= 3900:
        N.editar(msg_id, "\n".join(linhas), botoes=botoes, enriquecer=False)
    else:
        enviar_previa(linhas, botoes)


def confirmar_novo(nid, msg_id=None):
    with NOVO_TRAVA:
        n = ler_novo(nid)
        if not n or _bloqueado(n) or n.get("etapa") not in ("conferencia", "falhou"):
            return N.enviar("⚠️ Etapa encerrada. Reabra o pedido pelo menu.")
        if n.get("origem") == "anexar" and not n.get("numero"):
            return N.enviar("Informe o processo de destino.")
        try:
            AX.validar_pedido(n)
        except (ValueError, OSError, KeyError) as erro:
            return N.enviar(f"⚠️ {erro}", botoes={"inline_keyboard": [[N.b("Voltar", f"np:vw:{nid}")]]})
        token = uuid.uuid4().hex[:20]
        n["unidade"] = sei_unidades.ativa()
        n["confirmacao"] = {"token": token, "chat": N.chat_atual(), "versao": AX.versao_pedido(n),
                            "ate": time.time() + 1800}
        gravar_novo(n, previa=True)
    if n.get("numero"):
        linhas = [f"📤 <b>Incluir os documentos pendentes no processo {N.esc(n['numero'])}?</b>"]
        botao = N.b("✅ Sim, incluir", f"np:re:{nid}:{token}")
    else:
        linhas = ["📤 <b>Iniciar um processo público no SEI?</b>", "⚠️ Não posso desfazer a abertura. Confira os dados antes de confirmar.",
                  f"{N.esc(n.get('tipo_processo'))} · {N.esc(n.get('especificacao'))}",
                  f"Interessado · {N.esc(n.get('interessado') or 'sem interessado')}"]
        botao = N.b("✅ Sim, criar", f"np:go:{nid}:{token}")
    linhas += [f"Unidade · <b>{N.esc(n['unidade'])}</b>", *AX.linhas_previa(n, N.esc),
               "Confira os arquivos e os níveis de acesso. A confirmação vale por 30 minutos. "
               "Nada será assinado, enviado ou tramitado."]
    if msg_id:
        CM.trocar_botoes(msg_id, {"inline_keyboard": []})
    enviar_previa(linhas, {"inline_keyboard": [[botao], [N.b("◀️ Voltar", f"np:vw:{nid}")]]})


def _consumir_confirmacao(nid, token):
    with NOVO_TRAVA:
        n = ler_novo(nid)
        c = (n or {}).get("confirmacao") or {}
        if (not n or not token or _bloqueado(n) or n.get("etapa") not in ("conferencia", "falhou")
                or c.get("token") != token or c.get("chat") != N.chat_atual() or c.get("ate", 0) < time.time()
                or n.get("unidade") != sei_unidades.ativa() or c.get("versao") != AX.versao_pedido(n)):
            raise ValueError("Esta confirmação venceu. Confira o pedido novamente.")
        AX.validar_pedido(n)
        n["versao_confirmada"] = AX.versao_envio(n)
        n["etapa"] = "anexando" if n.get("numero") else "criando"
        n["confirmado_em"] = datetime.now().isoformat(timespec="seconds")
        gravar_novo(n)
        return n


def corrigir_novo(nid, texto, *, versao=""):
    """Correções em texto: "2 tipo Memorial Descritivo", "3 nome Drenagem - Planta", "1 data 12/09/2026",
    "4 formato digitalizado", "5 remover", "tipo do processo X", "especificação Y", "interessado Z"."""
    with NOVO_TRAVA:
        n = ler_novo(nid)
        if not n or _bloqueado(n):
            return
        if versao and versao != AX.versao_pedido(n)[:12]:
            return N.enviar("A lista mudou. Confira os arquivos novamente.")
        cl, feitas, nao = n.get("classificacao") or [], [], []
        remover = set()
        for linha in [x.strip() for x in texto.splitlines() if x.strip()]:
            m = re.match(r"^(\d{1,4})\s*[-.:)]?\s*(tipo|nome|data|formato|n[ií]vel|remover|apagar|excluir)\b\s*[:=]?\s*(.*)$", linha, re.I)
            g = re.match(r"^(tipo do processo|tipo de processo|especifica[cç][aã]o|interessado)\s*[:=]?\s*(.+)$", linha, re.I)
            if m and 1 <= int(m.group(1)) <= len(cl):
                i, campo, valor = int(m.group(1)) - 1, m.group(2).lower(), m.group(3).strip()
                if cl[i]["arquivo"] in (n.get("anexados") or []):
                    nao.append(linha)
                    continue
                if campo in ("remover", "apagar", "excluir"):
                    remover.add(i)
                elif campo == "tipo" and valor:
                    cl[i]["tipo_sei"] = valor[:60]
                    AX.definir_nivel(cl[i], anterior=cl[i])
                elif campo == "nome" and valor:
                    cl[i]["nome_arvore"] = valor[:50]
                    AX.definir_nivel(cl[i], anterior=cl[i])
                elif campo in ("nivel", "nível") and AX.nivel(valor):
                    cl[i].update(nivel=AX.nivel(valor), nivel_manual=True, motivo_nivel="escolha do servidor")
                elif campo == "data" and re.fullmatch(r"\d{2}/\d{2}/\d{4}", valor):
                    cl[i]["data"] = valor
                elif campo == "formato" and valor.lower().startswith(("dig", "nat")):
                    cl[i]["formato"] = "digitalizado" if valor.lower().startswith("dig") else "nato"
                else:
                    nao.append(linha)
                    continue
                feitas.append(linha)
            elif g and not n.get("numero"):
                chave = {"tipo do processo": "tipo_processo", "tipo de processo": "tipo_processo"}.get(
                    g.group(1).lower(), "interessado" if g.group(1).lower() == "interessado" else "especificacao")
                n[chave] = g.group(2).strip()[:100]
                feitas.append(linha)
            else:
                nao.append(linha)
        if remover:
            for i in remover:
                arquivo = cl[i]
                n.setdefault("excluidos", {})[arquivo["arquivo"]] = AX.resumo_arquivo(arquivo["caminho"])
            n.pop("resumo", None)
            n.pop("faltando", None)
            n["arquivos"] = [a for a in n["arquivos"] if a["arquivo"] not in {cl[i]["arquivo"] for i in remover}]
            cl = [c for i, c in enumerate(cl) if i not in remover]
        n["classificacao"] = cl
        gravar_novo(n)
    if nao:
        N.enviar("❔ Não entendi: " + "; ".join(nao)[:300] + ". Escreva o número do item, o campo e o valor, por exemplo: "
               "\"2 tipo Memorial Descritivo\".")
    mostrar_novo(nid)


def rodar_preparar(args, painel, de=0.0, ate=1.0, *, chat_distribuicao=None):
    """sei_preparar.py dentro da tarefa atual (bloqueia). Devolve o _preparar.json."""
    if N.KILL["ativo"]:                            # 🛑 Finalizar tudo: nada de SEI, nem pedido
        return {"ok": False, "mensagem": N.MSG_TRAVADO}
    env = {**N.env_unidade(), "PYTHONUNBUFFERED": "1"}
    if args[0] == "aplicar-lote" and chat_distribuicao is not None:
        env["SEI_DISTRIBUICAO_CHAT"] = str(chat_distribuicao)
    proc = subprocess.Popen([N.PY, "sei_preparar.py", *args], cwd=N.BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True, bufsize=1,
                            env=env)
    with N.acompanhar_subprocesso(proc):
        ultimas = []
        for linha in proc.stdout:
            linha = linha.rstrip()
            print(linha)
            ultimas = (ultimas + [linha])[-10:]
            m = re.match(r"\[(\d+)/(\d+)\]\s+(.+)", linha)
            if m:
                i, total = int(m.group(1)), int(m.group(2))
                item = "Processo" if args[0] == "aplicar-lote" else "Documento"
                painel.atualizar(de + (ate - de) * (i - 1) / total, etapa=f"{item} {i} de {total}", detalhe=m.group(3)[:60])
            elif linha.startswith("ETAPA:"):
                painel.atualizar(etapa=linha[6:].strip()[:90])
        codigo = proc.wait()
    try:
        if codigo == 6:                          # OCUPADO: o _preparar.json que existe é de outra execução, não deste pedido
            raise RuntimeError("ocupado")
        resultado = (Path(args[2]) if args[0] == "aplicar-lote" and len(args) == 3
                     else sei_unidades.raiz() / "envios" / "_preparar.json")
        r = json.loads(resultado.read_text(encoding="utf-8"))
        if not isinstance(r, dict) or r.get("acao") != args[0]:
            raise ValueError("resultado inválido")
        if codigo != 0 and r.get("ok"):
            if args[0] != "aplicar-lote" or len(args) != 3:
                raise ValueError("resultado inválido")
            r.update(ok=False, mensagem="O lote confirmou os itens listados, mas houve erro ao finalizar a sessão.")
    except Exception:
        r = {"ok": False, "mensagem": "\n".join(ultimas[-4:]) or f"A tarefa no SEI não terminou (código {codigo})."}
    N.evento("preparar", acao=args[0], ok=r.get("ok"), mensagem=str(r.get("mensagem", ""))[:200])
    return r


@FP.pesado("criação de processo", identidade=lambda nid, token: nid,
           processo=lambda nid, token: (ler_novo(nid) or {}).get("numero", ""), admin=True)
def criar_novo_no_sei(nid, token):
    """Inicia o processo (se ainda não foi), inclui os externos que faltam, coleta e pergunta da análise."""
    if not token or ((ler_novo(nid) or {}).get("confirmacao") or {}).get("token") != token:
        return N.enviar("⚠️ Confirmação antiga. Confira os arquivos novamente.")
    sessao = SC.sessao_para_tarefa()
    if sessao != 0:
        N.enviar(f"⚠️ Não comecei: o SEI não está pronto ({N.DESCR_SESSAO.get(sessao, sessao)}). Toque em 🔑 Entrar no SEI "
               "e depois em 🔄 Tentar de novo.",
               botoes={"inline_keyboard": [[N.b("🔑 Entrar no SEI", "go:entrar"), N.b("🔄 Tentar de novo", f"np:vw:{nid}")]]})
        return
    painel = N.Painel("Novo processo no SEI", "📤")
    painel.atualizar(0.0, etapa="Abrindo o navegador do SEI…", detalhe="nada é assinado nem enviado", forcar=True)
    if not N.tarefa.ocupar("criação de processo", painel, True):
        # 2026-12-05.10 (dono): encerra o painel sem vaga.
        painel.concluir(N.msg_ocupado(), "⏳")
        return

    def alvo():
        try:
            try:
                n = _consumir_confirmacao(nid, token)
            except (OSError, ValueError, KeyError) as erro:
                painel.concluir(N.esc(str(erro)), "⚠️")
                return
            numero = n.get("numero", "")
            ja_existia, avisos = bool(numero), []
            if not numero:
                r = rodar_preparar(["iniciar", str(caminho_novo(nid))], painel, 0.0, 0.1)
                atual = ler_novo(nid) or {}
                if (not r.get("ok") or not r.get("numero") or atual.get("numero") != r["numero"]
                        or (atual.get("recibo_abertura") or {}).get("numero") != r["numero"]):
                    seguro = (not r.get("ok") and r.get("sem_gravacao") is True and not r.get("incerto")
                              and not atual.get("pendente_sei") and not atual.get("numero"))
                    alterar_novo(nid, executor=True, etapa="falhou" if seguro else "conferir")
                    painel.concluir(N.esc(r.get("mensagem") or "A criação não terminou.")
                                    + ("" if seguro else " Confira o número no SEI."), "⚠️")
                    N.enviar("Abra o pedido para conferir a situação.",
                             botoes={"inline_keyboard": [[N.b("📎 Ver pedido", f"np:vw:{nid}")]]})
                    SC.avisar_erro_admin(1, [r.get("mensagem", "")])
                    return
                numero, avisos = r["numero"], r.get("avisos") or []
                alterar_novo(nid, executor=True, tipo_sei_usado=r.get("tipo", ""), etapa="anexando")
                N.registrar("processo novo", numero)
            painel.atualizar(0.1, etapa=f"Processo {numero} criado. Incluindo os documentos…", forcar=True)
            r = rodar_preparar(["externo", numero, str(caminho_novo(nid))], painel, 0.1, 0.85)
            n2 = ler_novo(nid) or {}
            faltam = len(n2["classificacao"]) - len(AX.comprovados(n2))
            if faltam or not r.get("ok") or r.get("incerto") or n2.get("pendente_sei"):
                seguro = faltam and r.get("seguro_retomar") is True and not r.get("incerto") and not n2.get("pendente_sei")
                alterar_novo(nid, executor=True, etapa="falhou" if seguro else "conferir")
                painel.concluir(f"Processo {numero}. {faltam} anexo(s) sem comprovante. "
                                + N.esc(r.get("mensagem") or "Confira os documentos no SEI."), "⚠️")
                mostrar_novo(nid)
                return
            alterar_novo(nid, executor=True, etapa="concluido")
            painel.atualizar(0.9, etapa="Lendo o processo novo no SEI…", forcar=True)
            try:
                subprocess.run([N.PY, "sei_caixa.py", numero], cwd=N.BASE, env=N.env_unidade(), capture_output=True, text=True, timeout=900, check=True)
            except Exception as e:
                avisos.append(f"a leitura do processo não terminou ({e}); toque em 🔄 Atualizar do SEI no cartão")
            final = [(f"Processo <b>{numero}</b>: {N.plural(r.get('incluidos', 0), 'documento externo incluído', 'documentos externos incluídos')} agora"
                      if ja_existia else f"Processo <b>{numero}</b> iniciado na {sei_unidades.ativa()}, com "
                      f"{N.plural(len(n2.get('anexados') or []), 'documento externo', 'documentos externos')}") + ". <b>Nada foi assinado nem enviado.</b>"]
            final += [f"📎 {N.esc(arq)} · SEI {recibo['numero_sei']}" for arq, recibo in n2["anexos_sei"].items()]
            final += [f"⚠️ {N.esc(a)}" for a in avisos]
            painel.concluir("\n".join(final))
            perguntar_analise_novo(nid)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as erro:
            painel.concluir(f"A execução parou. Confira o processo e os documentos no SEI. {N.esc(str(erro))}", "⚠️")
        finally:
            N.tarefa.liberar()
            N.tarefa.chrome = False

    N.em_thread(alvo, _entregar_tarefa=True)


def perguntar_analise_novo(nid):
    n = ler_novo(nid) or {}
    if not n.get("numero"):
        return
    N.enviar(f"🧠 <b>Analisar o processo {n['numero']} agora?</b>\n🔬 <b>Análise aprofundada</b>: lê todos os documentos "
           "e confere cada ponto nas normas (5 a 15 min" + ("; usa mais do limite da conta escolhida" if US.nivel_de(N.chat_atual()) == "admin" else "")
           + ").\n🧠 <b>Análise</b>: leitura "
           "completa, mais rápida (2 a 6 min).\nDepois, mostro as pendências para você manter, justificar ou descartar, "
           "e redijo a análise técnica.", html=True,
           botoes={"inline_keyboard": [[N.b("🔬 Aprofundada", f"np:ap:{nid}"), N.b("🧠 Análise", f"np:as:{nid}")],
                                       [N.b("▶️ Agora não", f"np:an:{nid}")]]})


def analisar_novo(nid, profunda):
    n = ler_novo(nid) or {}
    numero = n.get("numero")
    if not numero:
        return
    if not AN.pasta_do_processo(numero):
        N.enviar(AN.aviso_processo_nao_lido(numero), html=True,
               botoes={"inline_keyboard": [[N.b("🔄 Atualizar SEI", f"var:{so_digitos(numero)}")]]})
        return

    def depois():
        CM.enviar_resumo(numero)
        if profunda:
            CM.enviar_relatorio_conferencia(numero, avisar_sem=False)
            CM.avisar_pranchas(numero)
        RD.produzir_analise(so_digitos(numero), nid)

    if profunda:
        AN.tarefa_claude(f"Análise aprofundada de {numero}", "🔬", numero, "analisar-minucioso.md", "analise.json", depois,
                      "lê todos os documentos e confere cada ponto nas normas; 5 a 15 min", manual=True)
    else:
        AN.tarefa_claude(f"Análise de {numero}", "🧠", numero, "analisar-processo.md", "analise.json", depois,
                      "costuma levar de 2 a 6 min", manual=True)


def tratar_botao_novo(acao, resto, msg_id):
    if acao == "pn":                                 # sem número ainda (XX/202X)
        mid, _, depois = resto.partition(":")
        # 2026-12-06.6 (dono): o novo botão inicia a redação só na etapa correspondente.
        if depois == "redigir":
            if not MN.cancelar_espera("novo_pecanum", resto, sei_unidades.ativa()):
                MN.etapa_encerrada(msg_id)
                return
        else:
            N.ESPERAS.pop(N.chat_atual(), None)
        if msg_id:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
        RD.gravar_numero_peca(mid, None, depois or "orientacao")
        return
    if acao == "pnx" and resto.startswith("x:"):
        # 2026-12-06.3 (dono): volta à minuta existente ou ao cartão do processo.
        extra = resto[2:]
        mid, _, depois = extra.partition(":")
        if MN.cancelar_espera("novo_pecanum", extra, sei_unidades.ativa()):
            if depois == "minuta":
                RD.mostrar_minuta(mid, msg_id)
            else:
                # 2026-12-06.6 (dono): remove a minuta vazia da peça nova.
                RD.descartar_minuta(mid)
                N.editar(msg_id, "✖️ Numeração cancelada.")
                CM.enviar_cartao(mid.partition("_")[0], buscar_no_sei=False)
        else:
            MN.etapa_encerrada(msg_id)
        return
    if acao == "pnx":                                # informar ou trocar o número depois
        m = RD.ler_minuta(resto)
        if m:
            RD.pedir_numero_peca(m, "minuta")
        return
    if acao == "pnm":                                # gravar o nome na árvore no SEI (administrador)
        mid, _, versao = resto.partition(":")
        m = RD.ler_minuta(mid)
        if not m or versao != RD.MI.referencia(m) or not RD.nome_arvore_da_minuta(m):
            return N.enviar(RD.MI.EXPIRADA)
        if msg_id:
            N.editar(msg_id, "✅ Pedido recebido. O andamento aparece na próxima mensagem.")
        RD.preparar_no_sei("nome", mid.split("_")[0], mid, token=versao)
        return
    if acao == "pp":                                 # 📐 Peça técnica no cartão
        RD.oferecer_peca(resto)
        return
    if acao == "pt":
        partes = resto.split(":")
        digitos, indice, *contexto = partes
        RD.gerar_peca(digitos, int(indice), *contexto)
        return
    sub, _, nid = resto.partition(":")
    if sub in ("tp", "tq", "lt", "dx", "dn", "si", "fim", "mais", "cl", "ed", "x"):
        pedido = ler_novo(nid.partition(":")[0])
        if not pedido or _bloqueado(pedido) or (pedido.get("anexados") and sub != "ed"):
            return N.enviar("⚠️ Pedido indisponível para alterações. Confira a situação no menu.")
    if sub == "inicio":
        novo_menu(msg_id)
    elif sub == "novo":
        novo_comecar(msg_id)
    elif sub == "ja":                                # processo já montado no SEI
        N.ESPERAS[N.chat_atual()] = {"acao": "novo_existente", "extra": "", "ate": time.time() + 1800}
        N.enviar("🗂️ Mande o <b>número do processo</b> que já existe no SEI (com ou sem pontuação).", html=True,
               botoes=MN.teclado("Ex.: 26.18.000001234-5"))
    elif sub == "tp":                                # tipo já usado
        nid, _, i = nid.partition(":")
        sug = tipos_usados()
        if i.isdigit() and int(i) < len(sug):
            N.ESPERAS.pop(N.chat_atual(), None)
            alterar_novo(nid, tipo_processo=sug[int(i)])
            if msg_id:
                N.editar(msg_id, f"📋 Tipo: <b>{N.esc(sug[int(i)])}</b>")
            novo_perguntar(nid)
    elif sub == "tq":                                # tipo escolhido na lista do SEI
        nid, _, i = nid.partition(":")
        tipos = tipos_processo_sei()
        if i.isdigit() and int(i) < len(tipos):
            N.ESPERAS.pop(N.chat_atual(), None)
            alterar_novo(nid, tipo_processo=tipos[int(i)])
            if msg_id:
                N.editar(msg_id, f"📋 Tipo: <b>{N.esc(tipos[int(i)])}</b>")
            novo_perguntar(nid)
    elif sub == "lt":                                # ler a lista de tipos no SEI (só leitura)
        ler_tipos_no_sei(nid)
    elif sub == "dx":                                # arquivos recebidos: processo existente
        alterar_novo(nid, etapa="numero_destino")
        if msg_id:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
        N.ESPERAS[N.chat_atual()] = {"acao": "novo_anexar", "extra": nid, "ate": time.time() + 3600}
        N.enviar("📎 Mande o <b>número do processo</b> em que os arquivos serão incluídos.", html=True,
               botoes=MN.teclado("Ex.: 26.18.000001234-5"))
    elif sub == "dn":                                # arquivos recebidos: processo novo
        alterar_novo(nid, etapa="dados", origem="novo")
        if msg_id:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
        N.enviar("🆕 <b>Abrir processo novo</b> com estes arquivos. Vou pedir o <b>tipo</b>, a <b>especificação</b> e o "
               "<b>interessado</b>. Nada vai para o SEI antes da sua confirmação no fim.", html=True)
        novo_perguntar(nid)
    elif sub == "si":                                # sem interessado
        N.ESPERAS.pop(N.chat_atual(), None)
        alterar_novo(nid, interessado="")
        if msg_id:
            N.editar(msg_id, "👤 Sem interessado.")
        novo_perguntar(nid)
    elif sub == "fim":
        novo_terminei(nid, msg_id)
    elif sub == "mais":
        alterar_novo(nid, etapa="arquivos")
        novo_pedir_arquivos(nid)
    elif sub == "cl":
        classificar_novo(nid)
    elif sub == "vw":
        with NOVO_TRAVA:
            n = ler_novo(nid)
            if n and n.get("confirmacao"):
                gravar_novo(n)   # voltar invalida o botão de confirmação anterior
        if not n:
            N.enviar("❌ Este processo novo não existe mais. Comece de novo em 🆕 Novo processo.")
        elif _bloqueado(n):
            mostrar_novo(nid)
        elif n.get("etapa") in ("destino", "numero_destino"):
            alterar_novo(nid, etapa="destino", msg_lista=None)
            NOVO_ATIVO[N.chat_atual()] = nid
            atualizar_lista_novo(nid)
        elif n.get("origem") != "anexar" and (n.get("etapa") == "dados" or
                                              not all(k in n for k in ("tipo_processo", "especificacao", "interessado"))):
            novo_perguntar(nid)
        elif n.get("etapa") == "arquivos":
            novo_pedir_arquivos(nid)
        elif not n.get("classificacao"):
            novo_terminei(nid)
        else:
            mostrar_novo(nid)
    elif sub == "ed":
        N.ESPERAS[N.chat_atual()] = {"acao": "novo_corrigir", "extra": nid + ":" + AX.versao_pedido(pedido)[:12],
                                     "ate": time.time() + 1800, "unidade": sei_unidades.ativa()}
        N.enviar("📝 Mande as correções, uma por linha, começando pelo número do item na lista:\n"
               "<code>2 tipo Memorial Descritivo</code>\n<code>3 nome Drenagem - Planta Geral</code>\n"
               "<code>1 data 12/09/2026</code>\n<code>4 formato digitalizado</code>\n<code>5 remover</code>\n"
               "<code>1 nível restrito</code> (público, restrito ou sigiloso)\n"
               "ou <code>tipo do processo …</code>, <code>especificação …</code>, <code>interessado …</code>", html=True)
    elif sub == "nv":
        dados = nid.split(":")
        if len(dados) == 4 and dados[1].isdecimal() and dados[2] in ("0", "1", "2") and dados[3]:
            corrigir_novo(dados[0], f"{dados[1]} nível {AX.NIVEIS[int(dados[2])]}", versao=dados[3])
    elif sub in ("ok", "ia"):
        confirmar_novo(nid, msg_id)
    elif sub in ("go", "re"):
        nid, _, token = nid.partition(":")
        if not token:
            return N.enviar("⚠️ Este botão venceu. Confira a lista novamente.",
                            botoes={"inline_keyboard": [[N.b("Ver pedido", f"np:vw:{nid}")]]})
        if msg_id:
            N.editar(msg_id, "✅ Pedido recebido. Vou verificar a confirmação.")
        criar_novo_no_sei(nid, token)
    elif sub == "numero" and not N.tarefa.ocupada():
        n = ler_novo(nid)
        if n and n.get("etapa") in ("criando", "conferir") and not n.get("numero"):
            N.ESPERAS[N.chat_atual()] = {"acao": "novo_numero", "extra": nid, "ate": time.time() + 1800,
                                         "unidade": sei_unidades.ativa()}
            N.enviar("Confira a abertura no SEI. Se foi criado, informe o número do processo para rever os anexos.")

    elif sub in ("ap", "as"):
        if msg_id:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
        analisar_novo(nid, sub == "ap")
    elif sub == "an":
        if msg_id:
            CM.trocar_botoes(msg_id, {"inline_keyboard": []})
        n = ler_novo(nid) or {}
        if n.get("numero") and tem_analise(AN.pasta_do_processo(n["numero"])):
            RD.produzir_analise(so_digitos(n["numero"]), nid)
        elif n.get("numero"):
            RD.oferecer_peca(so_digitos(n["numero"]), nid)
    elif sub == "x":
        with NOVO_TRAVA:
            n = ler_novo(nid)
            if not n or _bloqueado(n) or not re.fullmatch(r"[0-9_]+", nid):
                return N.enviar("Confira a situação do pedido. Mantive os arquivos e os comprovantes.")
            N.ESPERAS.pop(N.chat_atual(), None)
            NOVO_ATIVO.pop(N.chat_atual(), None)
            if n.get("numero") and (n.get("anexados") or n.get("origem") != "anexar"):
                n["etapa"] = "encerrado"
                gravar_novo(n)
                texto = f"Fechei a preparação. O processo {n['numero']} continua no SEI como está."
            else:
                N.apagar(PASTA_NOVOS / nid, "Preparações canceladas", diretorio=True, ignore_errors=True)
                texto = "✖️ Cancelado. Apaguei os arquivos recebidos, e nada foi para o SEI."
        N.editar(msg_id, texto) if msg_id else N.enviar(texto)


def responder_novo(acao, nid, texto):
    """Respostas às perguntas do processo novo."""
    if acao == "novo_tipo":
        if not tipos_processo_sei():
            alterar_novo(nid, tipo_processo=texto.strip()[:120])
            novo_perguntar(nid)
            return
        achados = buscar_tipos(texto)
        exato = [t for _, t in achados if N.normalizar_txt(t) == N.normalizar_txt(texto)]
        if exato or len(achados) == 1:
            alterar_novo(nid, tipo_processo=(exato or [achados[0][1]])[0])
            N.enviar(f"📋 Tipo: <b>{N.esc((exato or [achados[0][1]])[0])}</b>", html=True)
            novo_perguntar(nid)
            return
        N.ESPERAS[N.chat_atual()] = {"acao": "novo_tipo", "extra": nid, "ate": time.time() + 1800}
        if not achados:
            N.enviar(f"❔ Nenhum tipo do SEI tem \"{N.esc(texto[:40])}\". Tente outra palavra.", html=True,
                   botoes={"inline_keyboard": [[N.b("✖️ Cancelar", f"np:x:{nid}")]]})
            return
        linhas = [[N.b(t[:60], f"np:tq:{nid}:{i}")] for i, t in achados[:12]]
        N.enviar(f"📋 <b>{N.plural(len(achados), 'tipo')}</b> com \"{N.esc(texto[:40])}\"" + (": mostro os 12 primeiros; "
               "escreva mais uma palavra para filtrar." if len(achados) > 12 else ". Toque no tipo certo."), html=True,
               botoes={"inline_keyboard": linhas + [[N.b("✖️ Cancelar", f"np:x:{nid}")]]})
    elif acao == "novo_espec":
        espec = texto.strip()
        if len(espec) > 100:
            N.enviar(f"⚠️ A especificação ficou com {len(espec)} caracteres, e o SEI aceita até 100. Usei os 100 primeiros. "
                   "Se quiser, corrija na conferência (\"especificação …\").")
        alterar_novo(nid, especificacao=espec[:100])
        novo_perguntar(nid)
    elif acao == "novo_interessado":
        alterar_novo(nid, interessado=texto.strip()[:100])
        novo_perguntar(nid)
    elif acao == "novo_corrigir":
        nid, _, chave = nid.partition(":")
        corrigir_novo(nid, texto, versao=chave)
    elif acao == "novo_justif":
        digitos, _, dados = nid.partition(":")
        chave, _, i = dados.partition(":")
        with RD.trava_revisao(digitos):
            if not RD.conferir_cartao_pend(digitos, chave) or not i.isdecimal():
                return
            if len(texto.strip()) < 5:
                N.ESPERAS[N.chat_atual()] = {"acao": "novo_justif", "extra": nid, "ate": time.time() + 1800}
                N.enviar("Escreva a justificativa com um pouco mais de detalhe.")
                return
            RD.marcar_pendencia(digitos, int(i), "justificada", justificativa=texto)
    elif acao == "novo_pecanum":
        mid, _, depois = nid.partition(":")
        RD.gravar_numero_peca(mid, texto, depois or "orientacao")
    elif acao == "novo_existente":
        nums = N.numeros_do_texto(texto)
        if not nums:
            N.ESPERAS[N.chat_atual()] = {"acao": "novo_existente", "extra": "", "ate": time.time() + 1800}
            N.enviar("❔ Não reconheci o número do processo. Mande no formato 26.18.000001234-5.")
            return
        processo_montado(N.modulo_resumo().formatar_numero(nums[0]))
    elif acao == "novo_anexar":
        nums = N.numeros_do_texto(texto)
        if not nums:
            N.ESPERAS[N.chat_atual()] = {"acao": "novo_anexar", "extra": nid, "ate": time.time() + 3600}
            N.enviar("❔ Não reconheci o número do processo. Mande no formato 26.18.000001234-5.")
            return
        numero = N.modulo_resumo().formatar_numero(nums[0])
        espec = ""
        pasta = AN.pasta_do_processo(numero)
        try:
            dados = json.loads((pasta / "dados.json").read_text(encoding="utf-8")) if pasta else {}
            espec = dados.get("especificacao") or dados.get("tipo") or ""
        except Exception:
            pass
        alterar_novo(nid, numero=numero, origem="anexar", especificacao=espec[:100], tipo_processo="", interessado="")
        novo_pedir_arquivos(nid)
    elif acao == "novo_numero":
        nums = N.numeros_do_texto(texto)
        if not nums:
            N.ESPERAS[N.chat_atual()] = {"acao": "novo_numero", "extra": nid, "ate": time.time() + 3600}
            N.enviar("❔ Não reconheci o número do processo. Mande no formato 26.18.000001234-5.")
            return
        with NOVO_TRAVA:
            n = ler_novo(nid)
            if (not n or n.get("numero") or n.get("etapa") not in ("criando", "conferir")
                    or N.tarefa.ocupada() or (n.get("pendente_sei") or {}).get("acao", "iniciar") != "iniciar"):
                return N.enviar("A conferência de abertura não está disponível neste momento.")
            numero = N.modulo_resumo().formatar_numero(nums[0])
            n["recibo_abertura"] = {**n.pop("pendente_sei", {}), "numero": numero, "manual": True,
                                    "por": N.chat_atual(), "confirmado_em": datetime.now().isoformat(timespec="seconds")}
            n.update(numero=numero, etapa="conferencia")
            gravar_novo(n)
        N.enviar(f"Anotei o processo {numero}. Confirme os arquivos antes de incluí-los.")
        mostrar_novo(nid)


# --- importações em ciclo, no fim de propósito: só são usadas dentro das funções ---
import sei_bot as B  # noqa: E402
import jasei.redacao as RD  # noqa: E402
import jasei.sei_chrome as SC  # noqa: E402
import jasei.usuarios as US  # noqa: E402
import jasei.analise as AN  # noqa: E402
import jasei.menu as MN  # noqa: E402
import jasei.comandos as CM  # noqa: E402
import jasei.rotinas as RT  # noqa: E402
