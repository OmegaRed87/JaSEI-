#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_preparar.py - "Preparar no SEI": deixa o trabalho pronto no Chrome do computador do Já SEI! para VOCÊ
conferir e concluir. ÚNICA parte do projeto que escreve no SEI, e com limites fixos:

  python sei_preparar.py criar NUMERO MINUTA.json RETORNO.json
                                                     cria o rascunho confirmado pelo robô
                                                     (tipo, descrição, nível de acesso e
                                                     texto) e para na tela do editor
  python sei_preparar.py enviar NUMERO SIGLA         abre "Enviar Processo" e escolhe a
                                                     unidade de destino; para antes de enviar
  python sei_preparar.py entrar                      faz o login no SEI com a credencial guardada
                                                     (sei_credencial.py)
  python sei_preparar.py previa-assinatura NUMERO DOC RETORNO.json
                                                     lê o texto atual de um único número SEI
  python sei_preparar.py assinar NUMERO DOC RETORNO.json
                                                     assina a versão confirmada via entrada padrão,
                                                     sempre por número SEI (nunca pela ordem)
  python sei_preparar.py iniciar NOVO.json           inicia um processo novo na unidade (tipo,
                                                     especificação, assunto, interessado, público) e devolve
                                                     o número; não inclui documento nem envia
                                                     ("so_conferir": true preenche a tela e não salva)
  python sei_preparar.py nome NUMERO DOC "87/2026"   Consultar/Alterar Documento: grava o número da GEREST
                                                     no "Nome na Árvore" de UM documento (DOC = número
                                                     SEI, ordem na árvore ou "ultimo:TIPO")
  python sei_preparar.py externo NUMERO NOVO.json    inclui os arquivos de NOVO.json ("classificacao")
                                                     como documentos externos, um a um (tipo, data,
                                                     nome na árvore, nato-digital, público); pula os
                                                     que já constam em "anexados"
  python sei_preparar.py editar NUMERO DOC [TROCAS.json]
                                                     Editar Conteúdo de UM documento interno ainda SEM assinatura
                                                     (DOC = número SEI ou ordem na árvore). Sem TROCAS.json só lê:
                                                     guarda o HTML das seções editáveis em envios/editar_*.json e
                                                     fecha o editor sem salvar. Com TROCAS.json
                                                     ([{"de": "...", "para": "...", "vezes": 1}]) faz as trocas
                                                     exatas e salva; se alguma não bater com o documento, nada muda
  python sei_preparar.py relacionar ORIGEM DESTINO APROVACAO.json
                                                     Relacionamentos do Processo: relaciona ORIGEM (processo da caixa)
                                                     a DESTINO com a aprovação de uso único do robô; só adiciona,
                                                     confirma na árvore (17/12/2026)
  python sei_preparar.py tipos-doc NUMERO            só lê a lista completa de tipos de documento (processo →
                                                     Incluir Documento → "+" de Escolha o Tipo do Documento) e
                                                     volta, sem escolher nem criar nada (estado/_tipos_documento.json)
  python sei_preparar.py localizar NUMERO            Pesquisa Rápida com um número de processo ou de
                                                     documento: diz o processo achado (só leitura)

NUNCA: clica em "Enviar", conclui, exclui ou tramita. Editar conteúdo só vale para documento ainda sem assinatura,
por trocas exatas de texto (o resto do documento fica como está) e com o conteúdo de antes guardado em envios/.
Documento externo entra sem assinatura
(o SEI não pede assinatura para externo); iniciar processo só acontece com o pedido confirmado no robô ou com pedido
completo recebido pelo site dos empreendedores. Assinar só acontece com o pedido
confirmado no robô, documento a documento; a senha nunca é impressa nem gravada aqui.
Navega só por cliques e digitação nos campos, como uma pessoa; não monta endereços do SEI.

Cada etapa é impressa como "ETAPA: ..." (o robô mostra na barra). Se algo não estiver onde
se espera, para, salva um print e o HTML em diagnostico/ e explica o que faltou.
Resultado em envios/_preparar.json.
"""
from sei_arquivo import gravar_atomico
from jasei import assinaturas as AS, minutas as MI
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.async_api import Error as PlaywrightError, async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sei_unidades  # noqa: E402
import sei_caixa  # noqa: E402
from sei_caixa import (BASE, CDP, SessaoPerdida, abrir_processo, clicar, descendentes, formatar_numero,  # noqa: E402
                       janela_principal, procurar, slug, so_digitos, travar, voltar_controle)

NIVEL_ACESSO_PADRAO = "Público"         # "Público", "Restrito" ou "Sigiloso" (o SEI de Goiânia não pede hipótese legal)
ESPERA = 20
RESULTADO = sei_unidades.raiz() / "envios" / "_preparar.json"   # por unidade (SEI_UNIDADE já vem do robô no import)
URL_INICIAL = "https://sei.goiania.go.gov.br"      # só a página de login (sem infra_hash)


def etapa(texto):
    print(f"ETAPA: {texto}", flush=True)


class Parou(Exception):
    """Algo não estava onde se espera: para sem fazer mais nada."""


async def diagnostico(page, motivo):
    pasta = BASE / "diagnostico" / f"preparar_{datetime.now():%Y%m%d_%H%M%S}"
    pasta.mkdir(parents=True, exist_ok=True)
    try:
        await page.screenshot(path=str(pasta / "tela.png"), full_page=True)
    except Exception:
        pass
    for i, f in enumerate(descendentes(page.main_frame)):
        try:
            (pasta / f"quadro_{i}_{slug(f.name or 'principal')}.html").write_text(await f.content(), encoding="utf-8")
        except Exception:
            pass
    try:                                         # outras janelas (ex.: o editor do documento)
        outras = [p for p in page.context.pages if p is not page]
    except Exception:
        outras = []
    for j, p in enumerate(outras):
        try:
            await p.screenshot(path=str(pasta / f"janela_{j}.png"))
            (pasta / f"janela_{j}.html").write_text(await p.content(), encoding="utf-8")
        except Exception:
            pass
    (pasta / "motivo.txt").write_text(motivo, encoding="utf-8")
    return str(pasta)


async def achar_em_quadros(page, seletores, timeout=ESPERA):
    loc = await procurar(page, seletores, timeout)
    if not loc:
        raise Parou(f"não encontrei na tela: {seletores[0]}")
    return loc


async def clicar_para_gravar(loc):
    """Clique de um ato que grava no SEI (salvar, assinar): sai uma vez só. O ensaio (trial) diz se o botão aceita o
    clique, sem clicar; depois do clique de verdade, qualquer erro é resultado incerto e nunca vira outro clique."""
    try:
        await loc.click(timeout=8000, trial=True)
        pronto = True
    except Exception:
        pronto = False                           # encoberto ou fora da tela: nada foi clicado ainda
    try:
        if pronto:
            await loc.click(timeout=45000)           # SEI lento: espera a resposta em vez de declarar incerto
        else:
            await sei_caixa.avaliar(loc, "e => e.click()")
    except Exception as e:
        raise Parou(f"cliquei, mas o SEI não respondeu ({type(e).__name__}). O ato pode ter sido gravado: "
                    "confira no SEI antes de repetir") from e


async def pagina_sei(browser, logada=True):
    page = await janela_principal(browser)       # a janela do editor de um documento não serve de tela principal
    if not page:
        raise Parou("nenhuma aba do SEI logada no Chrome do computador do Já SEI!")
    return page


# ------------------------------------------------------------ login
def _origem_sei(page):
    return page.url == URL_INICIAL or page.url.startswith(URL_INICIAL + "/")


async def entrar(browser):
    """Login com a credencial guardada. Usa a aba do SEI que estiver na tela de login, ou abre
    a página inicial do SEI (endereço fixo, sem parâmetros)."""
    abas = [p for ctx in browser.contexts for p in ctx.pages if _origem_sei(p)]
    principal = await janela_principal(browser)
    if principal not in abas:
        principal = None
    if principal:
        try:
            if await sei_caixa.contar_na_tela(principal.locator("#lnkControleProcessos, a:has-text('Controle de Processos')")):
                return {"ok": True, "acao": "entrar", "mensagem": "O login no SEI já estava ativo."}
        except Exception:
            pass
    from sei_credencial import ler
    cred = ler()
    if not cred:
        raise Parou("não há credencial guardada: rode  python sei_credencial.py salvar  no computador do Já SEI!")
    # o SEI derruba a sessão em todas as janelas quando uma janela antiga é usada depois de um login novo:
    # entra sempre numa janela que já existe (a de login ou a principal), sem abrir outra
    page = next((p for p in abas if "login.php" in p.url), None) or principal
    if page and "login.php" not in page.url:
        etapa("Voltando a janela do SEI para a tela de login")
        await page.goto(URL_INICIAL, wait_until="domcontentloaded")
    if not page:
        etapa("Abrindo a página de login do SEI")
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await ctx.new_page()
        await page.goto(URL_INICIAL, wait_until="domcontentloaded")
    if not _origem_sei(page):
        raise Parou("a página de login não é do SEI")
    await page.bring_to_front()
    etapa(f"Preenchendo usuário {cred['usuario']}")
    usuario = await procurar(page, ["#txtUsuario", "input[name='txtUsuario']", "input[id*='Usuario']"], ESPERA)
    senha = await procurar(page, ["#pwdSenha", "input[type='password']"], ESPERA)
    if not usuario or not senha:
        raise Parou("a tela de login do SEI não tem os campos esperados")
    for campo in (senha, usuario):
        if not _origem_sei(page) or await sei_caixa.avaliar(campo, "e => location.origin") != URL_INICIAL:
            raise Parou("os campos de login não estão na página oficial do SEI")
    await usuario.fill(cred["usuario"])
    if not _origem_sei(page) or await sei_caixa.avaliar(senha, "e => location.origin") != URL_INICIAL:
        raise Parou("a página de login mudou")
    await senha.fill(cred["senha"])
    orgao = await procurar(page, ["#selOrgao", "select[name='selOrgao']"], 3)
    if orgao and cred.get("orgao"):
        try:
            await orgao.select_option(label=cred["orgao"])
        except Exception:
            pass
    etapa("Entrando")
    botao = await procurar(page, ["#sbmLogin", "button:has-text('Acessar')", "input[type='submit']",
                                  "button[type='submit']"], 5)
    if botao:
        await clicar(botao)
    else:
        await senha.press("Enter")
    fim = time.time() + 40
    while time.time() < fim:
        await asyncio.sleep(1.5)
        if "login.php" not in page.url and await sei_caixa.contar_na_tela(page.locator("text=Controle de Processos")):
            fechadas = 0
            for p in [p for p in abas if p is not page and not p.is_closed()]:
                try:                                 # janelas da sessão anterior: usá-las derrubaria a nova
                    await p.close()
                    fechadas += 1
                except Exception:
                    pass
            return {"ok": True, "acao": "entrar", "mensagem": f"Entrei no SEI como {cred['usuario']}."
                    + (f" Fechei {fechadas} {'janela' if fechadas == 1 else 'janelas'} do SEI do login anterior." if fechadas else "")}
        erro = await procurar(page, [".infraException", "#divInfraExcecao", "text=inválid", "text=incorret"], 1)
        if erro:
            raise Parou(f"o SEI recusou o login: {(await erro.inner_text())[:120]}")
    raise Parou("o login não terminou em 40 s")


# ------------------------------------------------------------ assinatura
async def assinantes_no_documento(page, texto_do_frame):
    """Nomes em "Documento assinado eletronicamente por NOME, cargo, em …" no documento aberto (quadro com mais)."""
    melhor = []
    for f in page.frames:
        try:
            t = await texto_do_frame(f)
        except Exception:
            continue
        nomes = [re.sub(r"\s+", " ", n).strip() for n in
                 re.findall(r"assinado eletronicamente por\s+(.+?)\s*,", t or "", re.I | re.S)]
        if len(nomes) > len(melhor):
            melhor = nomes
    return melhor


async def contar_assinaturas(page, texto_do_frame):
    """Quantas assinaturas aparecem no documento aberto."""
    return len(await assinantes_no_documento(page, texto_do_frame))


def escolher_cargo(opcoes, cargo):
    """O cargo pedido (parte do texto basta); sem cargo pedido, o primeiro da lista. Pedido e ausente: para."""
    if not cargo:
        return opcoes[0] if opcoes else None
    exatos = [o for o in opcoes if cargo.casefold() == o.casefold()]
    candidatos = exatos or [o for o in opcoes if cargo.casefold() in o.casefold()]
    if len(candidatos) > 1:
        raise Parou("mais de um cargo corresponde ao cadastro. Confira o cargo no SEI")
    escolha = candidatos[0] if candidatos else None
    if not escolha:
        raise Parou(f"o cargo {cargo} não está na lista de cargos da assinatura ({', '.join(opcoes) or 'lista vazia'})")
    return escolha


async def abrir_documento(page, arvore, doc, estado):
    """Clica no documento da árvore e espera o quadro trocar para ele (num SEI lento, ler 3 s depois do clique
    lia a tela anterior). Não abriu: para."""
    antes = sei_caixa.urls_vis(page)
    estado["alerta_doc"] = None
    await clicar(arvore.locator(f"#anchor{doc['id']}"))
    if not await sei_caixa.esperar_troca(page, antes, estado):
        raise Parou(f"o documento {doc['texto']} não abriu"
                    + (f" (o SEI avisou: {estado['alerta_doc'][:150]})" if estado.get("alerta_doc") else "")
                    + "; não fiz nada nele")


async def sugestao_do_assinante(page, usuario, timeout):
    """A sugestão que o SEI mostra ao digitar a matrícula, procurada só no quadro que tem o campo do assinante (a
    janela de assinatura). Na barra do topo há um link com a matrícula de quem está logado que só mostra um aviso com
    o nome: clicar nele deixava o assinante vazio ("Informe um Assinante.")."""
    fim = time.time() + timeout
    while True:
        for f in page.frames:
            try:
                if not await sei_caixa.contar_na_tela(f.locator("#txtUsuario, input[name='txtUsuario']")):
                    continue
                for sel in (f"li a:has-text({json.dumps(usuario, ensure_ascii=False)})", f"li:has-text({json.dumps(usuario, ensure_ascii=False)})",
                            f"div[id*='Ajax'] :text({json.dumps(usuario, ensure_ascii=False)})"):
                    loc = f.locator(sel).first
                    if await sei_caixa.contar_na_tela(loc) and await loc.is_visible():
                        return loc
            except Exception:
                pass
        if time.time() > fim:
            return None
        await asyncio.sleep(1)


async def campo_escondido(page, seletor):
    """Campo que existe na tela sem aparecer (procurar() só devolve o que está visível)."""
    for f in page.frames:
        try:
            loc = f.locator(seletor).first
            if await sei_caixa.contar_na_tela(loc):
                return loc
        except Exception:
            pass
    return None


async def conferir_assinante(campo_id, usuario):
    """Só prossegue se o SEI identificou o usuário selecionado no formulário."""
    try:
        valor = (await campo_id.input_value()).strip()
    except Exception:
        valor = ""
    if not valor:
        raise Parou(f"não consegui confirmar o assinante {usuario} na janela de assinatura")
    return valor


def doc_da_arvore(docs, doc_ref, numero_sei):
    """Documento pelo número SEI ou pela posição na árvore (1 = primeiro). "0" não vale: era docs[-1] (agy A3)."""
    return next((d for d in docs if numero_sei(d["texto"]) == doc_ref), None) or (
        docs[int(doc_ref) - 1] if doc_ref.isdigit() and len(doc_ref) <= 3 and 1 <= int(doc_ref) <= len(docs) else None)


async def abrir_para_assinatura(page, estado, numero, doc_ref):
    """A árvore pode mudar entre a coleta, a prévia e a assinatura."""
    if not re.fullmatch(r"[0-9]{6,}", doc_ref):
        raise Parou("a assinatura exige o número SEI do documento")
    etapa(f"Abrindo o processo {numero}")
    await voltar_controle(page, estado)
    arvore = await abrir_processo(page, numero, estado)
    await _conferir_raiz(arvore, numero)
    raiz, docs = await sei_caixa.listar_documentos(arvore, numero)
    if not raiz or estado.get("pastas_fechadas"):
        raise Parou("não consegui conferir a árvore completa do processo")
    encontrados = [d for d in docs if sei_caixa.numero_sei(d["texto"]) == doc_ref]
    if len(encontrados) != 1 or not encontrados[0].get("id"):
        raise Parou(f"não encontrei um único documento {doc_ref} no processo")
    doc = encontrados[0]
    if doc.get("riscado") or doc.get("situacao") == "cancelado":
        raise Parou("o documento foi cancelado")
    etapa(f"Abrindo o documento {doc['texto']}")
    await abrir_documento(page, arvore, doc, estado)
    return doc


async def texto_para_assinatura(page, doc):
    """Não aceita prévia de tela de erro, de arquivo externo ou do quadro de navegação."""
    from urllib.parse import parse_qs, urlsplit
    quadro = sei_caixa.achar_frame(page, "ifrConteudoVisualizacao")
    if not quadro:
        raise Parou("não consegui conferir o conteúdo do documento. Confira no SEI")
    confirmado = False
    for nome in sei_caixa.FRAMES_VIS:
        f = sei_caixa.achar_frame(page, nome)
        if f:
            ids = parse_qs(urlsplit(f.url).query).get("id_documento")
            if ids and ids != [str(doc["id"])]:
                raise Parou("o SEI mostrou outro documento")
            confirmado |= bool(ids)
    if not confirmado:
        raise Parou("não consegui identificar o documento aberto no SEI")
    texto = await sei_caixa.avaliar(quadro, """() => {
        if (document.readyState !== 'complete' || !document.body ||
            document.querySelector('iframe,object,embed,.infraException,#divInfraExcecao')) return '';
        return document.body.innerText;
    }""")
    if not isinstance(texto, str) or not texto.strip():
        raise Parou("texto indisponível para conferir a assinatura. Confira no SEI")
    # 23/12/2026 (dono): o rascunho pode ir ao SEI com itens a conferir; a trava fica aqui, na assinatura
    if re.search(r"\[\s*CONFERIR", texto, re.I):
        raise Parou("o documento ainda tem trecho marcado com [CONFERIR]. Resolva no SEI antes de assinar")
    return texto.strip()


async def previa_assinatura(page, estado, numero, doc_ref):
    doc = await abrir_para_assinatura(page, estado, numero, doc_ref)
    texto = await texto_para_assinatura(page, doc)
    coassinatura = doc.get("assinado_arvore") or await contar_assinaturas(page, sei_caixa.texto_do_frame)
    return {"ok": True, "acao": "previa-assinatura", "texto": texto, "processo": so_digitos(numero),
            "unidade": sei_unidades.ativa(), "numsei": doc_ref, "documento": doc["texto"],
            "id_documento": str(doc["id"]), "coassinatura": bool(coassinatura)}


async def validar_confirmacao_assinatura(page, doc, numero, doc_ref, quem):
    c = quem.get("confirmacao")
    if (not isinstance(c, dict) or not isinstance(c.get("vence"), int)
            or not time.time() < c["vence"] <= time.time() + AS.VALIDADE
            or c.get("chat") != quem.get("chat")
            or c.get("processo") != so_digitos(numero) or c.get("numsei") != doc_ref
            or c.get("id_documento") != str(doc["id"]) or c.get("unidade") != sei_unidades.ativa()
            or not c.get("usuario") or any(c.get(k) != quem.get(k) for k in ("usuario", "cargo", "orgao"))):
        raise Parou("confirmação inválida ou vencida. Abra uma nova prévia")
    if AS.versao(await texto_para_assinatura(page, doc)) != c.get("versao"):
        raise Parou("o texto mudou depois da prévia. Confira o documento novamente")
    from jasei import redacao, usuarios
    chat = quem.get("chat")
    if (not chat or not usuarios.pode_assinar(chat) or usuarios.matricula_de(chat) != c["usuario"]
            or not usuarios.pode_ver_processo(chat, numero)
            or any(quem.get(k) != v for k, v in redacao._dados_assinante(chat).items())
            or time.time() >= c["vence"]):
        raise Parou("o acesso ou a confirmação da assinatura mudou. Confira o documento novamente")


async def _conferir_selecao(campo, esperado, nome):
    if campo is None or not esperado:
        return
    try:
        texto = await sei_caixa.avaliar(campo, "s => s.selectedOptions.length === 1 ? s.selectedOptions[0].text.trim() : ''")
    except Exception:
        texto = ""
    if texto != esperado.strip():
        raise Parou(f"não consegui confirmar o {nome} no formulário")


async def assinar_documento(page, estado, numero, doc_ref, quem):
    doc = await abrir_para_assinatura(page, estado, numero, doc_ref)
    from sei_caixa import texto_do_frame
    antes = await contar_assinaturas(page, texto_do_frame)
    await validar_confirmacao_assinatura(page, doc, numero, doc_ref, quem)
    etapa("Clicando em Assinar Documento")
    await clicar(await achar_em_quadros(page, ['a:has(img[title*="Assinar Documento"])', 'a[title*="Assinar Documento"]',
                                               'img[title*="Assinar Documento"]', 'img[title*="Assinar"]']))
    sel_org = None
    if quem.get("orgao"):                        # "Órgão do Assinante": o órgão de quem assina (vem antes do nome)
        sel_org = await procurar(page, ["#selOrgao", "select[name='selOrgao']", "select[id*='Orgao']"], 8)
        if sel_org:
            try:
                await sel_org.select_option(label=quem["orgao"])
                await asyncio.sleep(1.5)
            except Exception:
                raise Parou(f"o órgão {quem['orgao']} não está na lista de órgãos da assinatura")
    etapa(f"Preenchendo o assinante {quem['usuario']}")
    campo = await achar_em_quadros(page, ["#txtUsuario", "input[name='txtUsuario']", "input[id*='Assinante']",
                                          "input[id*='Usuario']"])
    await campo.fill("")
    await campo.type(quem["usuario"], delay=70)
    await asyncio.sleep(2.5)
    opcao = await sugestao_do_assinante(page, quem["usuario"], 8)
    if not opcao or not re.search(rf"(?<!\w){re.escape(quem['usuario'])}(?!\w)", await opcao.inner_text(), re.I):
        raise Parou("a sugestão do SEI não confirma a matrícula da prévia")
    await clicar(opcao)
    await asyncio.sleep(2)
    campo_id = await campo_escondido(page, "#hdnIdUsuario")
    selecionado = await conferir_assinante(campo_id, quem["usuario"])
    cargo_usado = ""
    sel = await procurar(page, ["#selCargoFuncao", "select[name='selCargoFuncao']", "select[id*='Cargo']"], 8)
    if sel:
        opcoes = [o for o in await sei_caixa.avaliar(sel, "s => [...s.options].map(o => o.text.trim())") if o]
        escolha = escolher_cargo(opcoes, quem.get("cargo"))
        if escolha:
            await sel.select_option(label=escolha)
            cargo_usado = escolha
    elif quem.get("cargo"):
        raise Parou("não consegui conferir o cargo cadastrado no formulário de assinatura")
    etapa("Digitando a senha e assinando")
    senha = await achar_em_quadros(page, ["#pwdSenha", "input[type='password']"])
    await senha.fill(quem["senha"])
    estado["alerta_doc"] = None
    botao = await achar_em_quadros(page, ["#btnAssinar", "button:has-text('Assinar')", "input[value='Assinar']"])
    await validar_confirmacao_assinatura(page, doc, numero, doc_ref, quem)
    if selecionado != await conferir_assinante(campo_id, quem["usuario"]):
        raise Parou("o assinante mudou durante o preenchimento")
    await _conferir_selecao(sel_org, quem.get("orgao"), "órgão")
    await _conferir_selecao(sel, cargo_usado, "cargo")
    estado["gravando"] = True
    await clicar_para_gravar(botao)
    await asyncio.sleep(5)
    if estado.get("alerta_doc"):
        raise Parou(f"o SEI não assinou: {estado['alerta_doc'][:150]}")
    erro = await procurar(page, ["text=Senha inválida", "text=senha incorreta", "text=Usuário ou senha",
                                 ".infraException"], 2)
    if erro:
        raise Parou(f"o SEI não assinou: {(await erro.inner_text())[:150]}")
    etapa("Conferindo a assinatura")
    depois = 0
    for _ in range(3):                           # o documento pode demorar a recarregar com a assinatura nova
        depois = await contar_assinaturas(page, texto_do_frame)
        if depois > antes:
            break
        await asyncio.sleep(3)
    if depois <= antes:
        raise Parou("cliquei em Assinar, mas não vi uma assinatura nova no documento"
                    + (f" (continua com {depois})" if depois else "") + ": confira no SEI")
    await texto_para_assinatura(page, doc)
    nomes = await assinantes_no_documento(page, texto_do_frame)
    if depois != antes + 1 or len(nomes) != depois:
        raise Parou("o resultado da assinatura é incerto. Confira os assinantes no SEI")
    return {"ok": True, "acao": "assinar", "numsei": doc_ref, "documento": doc["texto"], "cargo": cargo_usado,
            "assinantes": nomes, "novo_assinante": nomes[-1] if nomes else "",
            "assinado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "mensagem": f"{doc['texto']} assinado por {(nomes[-1] if nomes else '') or quem['usuario']}"
                        + (f" ({cargo_usado})" if cargo_usado else "") + "."}


def eh_titulo(linha):
    """Título de seção de peça técnica: "HISTÓRICO DO EMPREENDIMENTO", "2.1. Adequações Necessárias"."""
    t = linha.strip()
    if not t or len(t) > 90 or t.endswith((".", ":", ";", ",")):
        return False
    letras = [c for c in t if c.isalpha()]
    if len(letras) > 3 and t.upper() == t:
        return True
    m = re.match(r"^\d+(\.\d+)*\.?\s+(.+)$", t)       # numerado: só se for nome de seção ("Projeto de Terraplenagem")
    palavras = m.group(2).split() if m else []
    return bool(palavras) and len(palavras) <= 6 and all(
        w[0].isupper() or w.lower() in ("de", "da", "do", "das", "dos", "e", "a", "o") for w in palavras)


ESPACO = "<p class=\"Texto_Justificado\">&nbsp;</p>"
LINHAS_ANTES = 1                                  # linha em branco entre o cabeçalho do SEI e o início do texto
NEGRITO = re.compile(r"\*\*(.+?)\*\*")
# 2026-12-08.9 (dono): e-mail citado no texto vira link clicável (mailto), como o servidor faz no SEI
EMAIL = re.compile(r"(?<![\w.@/:+-])([\w.+-]+@[\w-]+(?:\.[\w-]+)+)")
NUM_DOC_CITADO = re.compile(r"(?<![\d.\-/])(\d{7,9})(?![\d.\-/])")
# 2026-12-08 (dono): processo citado também vira link (id da raiz da árvore), como o servidor faz à mão
NUM_CITADO = re.compile(r"\b\d{2}\.\d{1,2}\.\d{9}-\d\b|(?<![\d.\-/])\d{7,9}(?![\d.\-/])")


# Número que não é da árvore só é procurado no SEI se o texto o trata como documento: matrícula, CEP e telefone
# têm os mesmos 7 a 9 dígitos e ganhariam o link de um documento qualquer.
ANTES_DE_DOC = re.compile(r"(?:\(\s*|\bSEI\b[^.;\n]{0,60}|\b(?:documentos?|docs?\.?|eventos?)\b[^.;\n]{0,30})$", re.I)
ANTES_DE_OUTRO = re.compile(r"\b(?:matr[íi]?(?:cula)?s?|cpf|cnpj|cep|crea|cau|art|rrt|rg|iptu|inscri[çc][ãa]o|telefones?|tel|fone|"
                            r"celular|protocolo|cadastro|nota fiscal|nf)\b[\s.:]*(?:n[º°o.]*)?\s*$", re.I)
JS_PROTOCOLO = """(nums) => {
        // a mesma consulta do botão "Inserir um Link para processo ou documento do SEI!" do editor
        if (typeof objAjax === 'undefined' || typeof objAjax.executar !== 'function') return null;
        const alerta = window.alert, r = {};
        window.alert = () => {};                       // "Protocolo não encontrado" travaria a página
        try { for (const n of nums) {
            window._procedimento = n; window._idProtocolo = ''; window._protocoloFormatado = '';
            try { objAjax.executar(); } catch (e) { continue; }
            if (/^\\d+$/.test(window._idProtocolo || '') && (window._protocoloFormatado || '').trim() === n)
                r[n] = window._idProtocolo;
        } } finally { window.alert = alerta; }
        return r; }"""


def citados_sem_link(texto, docs):
    """Processos e documentos citados que ainda não têm o id interno conhecido, na ordem do texto."""
    import html as _html
    texto = _html.unescape(re.sub(r"<[^>]*>", " ", texto or ""))
    saida = []
    for m in NUM_CITADO.finditer(texto):
        antes = texto[max(0, m.start() - 70):m.start()]
        if m[0] not in docs and m[0] not in saida and (
                "." in m[0] or ANTES_DE_DOC.search(antes) and not ANTES_DE_OUTRO.search(antes)):
            saida.append(m[0])
    return saida


async def completar_links(editor, texto, docs):
    """22/12/2026 (dono): todo documento ou processo citado leva a marcação do SEI, mesmo de outro processo.
    Devolve (docs com os que o SEI achou, os que ficaram sem marcação)."""
    faltam = citados_sem_link(texto, docs)
    if not faltam:
        return docs, []
    try:
        achados = await sei_caixa.avaliar(editor, JS_PROTOCOLO, faltam, t=90) or {}
    except Exception as e:                            # a marcação não pode impedir o documento de ser gravado
        print(f"      consulta de links indisponível: {e}")
        achados = {}
    return {**achados, **docs}, [n for n in faltam if n not in achados]


def aviso_sem_link(faltam):
    return f" ⚠️ Sem marcação do SEI (não achei no SEI): {', '.join(faltam)}." if faltam else ""


def ancora_sei(ident, numero):
    """A forma que o próprio editor grava ao inserir o link."""
    return (f'<span contenteditable="false" style="text-indent:0;"><a class="ancora_sei" id="lnkSei{ident}" '
            f'style="text-indent:0;">{numero}</a></span>')


def link_sei(linha, docs):
    """Números de documentos e processos citados viram o link do editor do SEI, pelo id interno em `docs`."""
    if not docs:
        return linha

    def ligar(trecho):
        return NUM_CITADO.sub(lambda m: ancora_sei(docs[m[0]], m[0]) if m[0] in docs else m[0], trecho)

    # 2026-12-06.9 (dono): preserva atributos e links existentes.
    partes = re.split(r"""(<!--.*?-->|<(?:[^>"']|"[^"]*"|'[^']*')*>|&(?:#\d+|#x[\da-fA-F]+|[a-zA-Z][\w]*);)""",
                      linha, flags=re.S)
    dentro_link = False
    for i in range(0, len(partes), 2):
        if i:
            tag = partes[i - 1]
            if re.match(r"<a(?:\s|>)", tag, re.I):
                dentro_link = True
            elif re.match(r"</a\s*>", tag, re.I):
                dentro_link = False
        if not dentro_link:
            partes[i] = ligar(partes[i])
    return "".join(partes)


def html_da_minuta(minuta, texto, docs):
    html = minuta.get("html")
    if html and not MI.html_compativel(texto, html):
        html = None
    return link_sei(html, docs) if html else html_do_texto(texto, docs=docs)


def html_do_texto(texto, com_titulos=True, docs=None):
    """Parágrafos do SEI, com os títulos de seção em negrito, alinhados à esquerda (em qualquer documento).
    Uma linha em branco depois do cabeçalho do SEI, entre os parágrafos e em volta dos títulos."""
    partes = []
    for x in texto.split("\n"):
        if not x.strip():
            continue
        linha = re.sub(r"[<>&]", lambda m: {"<": "&lt;", ">": "&gt;", "&": "&amp;"}[m.group()], x.strip())
        linha = NEGRITO.sub(r"<strong>\1</strong>", linha)   # **…** do modelo (padrão do servidor, Termo 127/2026)
        linha = EMAIL.sub(r'<a href="mailto:\1" target="_blank">\1</a>', linha)
        if com_titulos and not partes and re.match(r"^AN[AÁ]LISE T[EÉ]CNICA\b", x.strip(), re.I):
            partes.append(f"<p class=\"Texto_Centralizado\"><b>{link_sei(linha, docs)}</b></p>")
        elif com_titulos and eh_titulo(x):
            partes.append(f"<p class=\"Texto_Alinhado_Esquerda\"><b>{link_sei(linha, docs)}</b></p>")
        else:
            partes.append(f"<p class=\"Texto_Justificado_Recuo_Primeira_Linha\">{link_sei(linha, docs)}</p>")
    return LINHAS_ANTES * ESPACO + ESPACO.join(partes)     # o texto não fica colado no cabeçalho do SEI


async def documentos_da_arvore(arvore, numero=None):
    """{número SEI: id interno} dos documentos da árvore aberta (para o Link SEI). Vazio se não conseguir ler."""
    try:
        pares = await sei_caixa.avaliar(arvore, """() => [...document.querySelectorAll('a[id^="anchor"]')]
            .filter(a => /^anchor\\d+$/.test(a.id)).map(a => [a.id.slice(6), (a.innerText || a.textContent || '')])""")
    except Exception:
        return {}
    if numero and not any(texto.strip() == numero for _, texto in pares):
        return {}
    docs = {}
    for ident, texto in pares:
        if re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", texto.strip()):
            docs[texto.strip()] = ident             # raiz da árvore: o próprio processo
            continue
        achado = re.search(r"(?<![\d.\-/])\(?(\d{7,9})\)?\s*$", texto.strip())
        if achado:
            docs[achado.group(1)] = ident
    return docs


# ------------------------------------------------------------ criar documento (rascunho)
TIPO_SEI_CORRIGIDO = {"Análise Técnica": "Análise"}   # o SEI de Goiânia não tem "Análise Técnica"


def tipo_oficial(tipo):
    """O nome exato do tipo na lista do SEI (estado/_tipos_documento.json), sem diferença de maiúsculas e acentos.
    2026-10-24.8: "Ofício" no SEI de Goiânia é "OFÍCIO"; digitado errado, o filtro mostrava também "Minuta de Ofício"
    e "Ofício Circular", e o clique podia cair no tipo errado."""
    try:
        lista = json.loads(ARQ_TIPOS_DOCUMENTO.read_text(encoding="utf-8")).get("tipos", [])
    except Exception:
        return tipo
    alvo = _sem_acento(tipo)
    return next((t for t in lista if t == tipo), None) or next((t for t in lista if _sem_acento(t) == alvo), tipo)


def nome_arvore_da_minuta(m):
    modelo = m.get("nome_arvore") or ("Técnica {numero}" if m.get("numerada") else "")
    if not modelo:
        return ""
    # Termo: "de Aprovação de Projeto" ou "...Projetos", como o título do texto (Termos 119 e 120 da GEREST)
    plural = re.search(r"TERMO DE APROVA\w+O DE PROJETOS", m.get("texto") or "")   # só o título, em maiúsculas
    return modelo.replace("{numero}", m.get("numero_peca") or "XX/202X").replace(
        "{projetos}", "Projetos" if plural else "Projeto")


async def link_do_tipo(page, tipo, espera=ESPERA):
    """Link do tipo na lista "Escolha o Tipo do Documento". Nunca procura na árvore do processo,
    onde um documento já criado ("Análise Técnica 87/2026") também tem o nome do tipo."""
    fim = time.time() + espera
    while True:
        # a lista de tipos abre com "arvore=1" no endereço: separa a árvore só pelo nome do quadro e pela ação
        quadros = [f for f in page.frames if f.name != "ifrArvore" and not re.search(r"[?&]acao=arvore_visualizar", f.url)]
        for sel in (f"a:text-is({json.dumps(tipo, ensure_ascii=False)})", f"a:has-text({json.dumps(tipo, ensure_ascii=False)})"):
            for f in quadros:
                try:
                    todos = f.locator(sel)
                    for k in range(min(await sei_caixa.contar_na_tela(todos), 60)):   # a 1ª pode estar na lista curta, escondida
                        loc = todos.nth(k)
                        if await loc.is_visible() and (
                                "text-is" in sel or " ".join((await loc.inner_text()).split()) == tipo):
                            return loc           # has-text só vale com o texto igual ("Termo" ≠ "Extrato do Termo…")
                except Exception:
                    pass
        if time.time() > fim:
            return None
        await asyncio.sleep(1)


NIVEIS_SEI = {"Público": "optPublico", "Restrito": "optRestrito", "Sigiloso": "optSigiloso"}


async def marcar_nivel(page, nivel_pedido):
    """Marca Público/Restrito/Sigiloso no cadastro e confere se ficou marcado (o SEI 4 esconde o círculo
    verdadeiro atrás de um desenho, então o clique pode cair no lugar errado sem dar erro). O SEI de
    Goiânia não pede hipótese legal nem justificativa: o robô não mexe nisso. Aceita "restrito", "PUBLICO"…;
    nível que não seja um dos três para (antes, virava Público)."""
    nivel = {_sem_acento(k): k for k in NIVEIS_SEI}.get(_sem_acento(nivel_pedido))
    if not nivel:
        raise Parou(f"nível de acesso desconhecido ({nivel_pedido}): use Público, Restrito ou Sigiloso; não marquei nada")
    ident = NIVEIS_SEI[nivel]
    for f in page.frames:
        loc = f.locator(f"#{ident}, input[type=radio][value*='{nivel[:4]}']").first
        try:
            if not await sei_caixa.contar_na_tela(loc):
                continue
        except Exception:
            continue
        for tentativa in (lambda: f.locator(f"label[for='{ident}']").first.click(timeout=3000),
                          lambda: loc.check(force=True, timeout=3000),
                          lambda: sei_caixa.avaliar(loc, "e => { e.click(); e.dispatchEvent(new Event('change', {bubbles: true})) }")):
            try:
                await tentativa()
            except Exception:
                pass
            try:
                if await loc.is_checked():
                    break
            except Exception:
                pass
        if not await loc.is_checked():
            raise Parou(f"não consegui marcar o nível de acesso {nivel} no cadastro")
        return
    label = await procurar(page, [f"label:text-is({json.dumps(nivel, ensure_ascii=False)})"], 5)
    if not label:
        raise Parou("não achei o nível de acesso no cadastro do documento")
    await clicar(label)
    if await sei_caixa.avaliar(label, "l => l.control?.type === 'radio' && l.control.checked === true") is not True:
        raise Parou(f"não consegui confirmar o nível de acesso {nivel} no cadastro")


async def preencher_nome_arvore(page, nome):
    """Campo "Nome na Árvore" do cadastro (Gerar Documento). Devolve True se preencheu."""
    campo = await procurar(page, ["#txtNomeArvore", "input[name='txtNomeArvore']", "input[id*='NomeArvore']",
                                  "xpath=//label[contains(normalize-space(.),'Nome na')]/following::input[1]"], 4)
    if not campo:
        return False
    await campo.fill(nome[:50])
    return (await campo.input_value()).strip() == nome[:50].strip()


async def pagina_do_editor(contexto, antes, espera=60):
    """A janela nova do editor do SEI, com o CKEditor pronto (status 'ready')."""
    fim = time.time() + espera
    while time.time() < fim:
        for p in [p for p in contexto.pages if p not in antes]:
            try:
                if await sei_caixa.avaliar(p, """() => typeof CKEDITOR !== 'undefined' &&
                        Object.values(CKEDITOR.instances).some(i => i.status === 'ready')""", t=8):
                    return p
            except Exception:
                pass
        await asyncio.sleep(1)
    return None


SALVAR_EDITOR = ["a.cke_button__save", "[class*='cke_button__save']", "[class*='cke_button__salvar']",
                 "a.cke_button[title*='Salvar']", "a[title^='Salvar']", "[aria-label^='Salvar']",
                 "a.cke_button:has(.cke_button_label:text-is('Salvar'))", "button:has-text('Salvar')"]


async def salvar_editor(editor, espera=20):
    """Salva o texto do editor: botão Salvar da barra (procura por até `espera` s) ou, sem ele,
    o comando save do próprio CKEditor. Confirma pelo indicador de alteração do editor."""
    como = ""
    fim = time.time() + espera
    while time.time() < fim and not como:
        for f in editor.frames:
            for sel in SALVAR_EDITOR:
                try:
                    loc = f.locator(sel).first
                    visivel = await sei_caixa.contar_na_tela(loc) and await loc.is_visible()
                except Exception:
                    continue
                if visivel:
                    try:
                        await clicar_para_gravar(loc)
                    except Exception:
                        return False, "o resultado do clique em Salvar é incerto"
                    como = "botão"
                    break
            if como:
                break
        if not como:
            await asyncio.sleep(1)
    if not como:
        r = await sei_caixa.avaliar(editor, """() => {
            for (const i of Object.values(CKEDITOR.instances)) {
                for (const c of ['save', 'salvar', 'Salvar']) {
                    if (i.commands && i.commands[c]) { i.execCommand(c); return c; }
                }
            }
            return '';
        }""")
        como = f"comando {r}" if r else ""
    if not como:
        return False, "não achei o botão Salvar do editor"
    fim = time.time() + 20
    while time.time() < fim:
        await asyncio.sleep(1.5)
        try:
            sujo = await sei_caixa.avaliar(editor, "() => Object.values(CKEDITOR.instances).some(i => !i.readOnly && i.checkDirty())")
        except Exception:
            return False, "o resultado é incerto porque perdi a conexão com o editor"
        if not sujo:
            return True, como
    return False, f"o resultado de Salvar ({como}) é incerto"


# coloca o texto na 2ª caixa do corpo (fora título e data) e devolve "ok:datas:fixas:posição (tamanhos)"
JS_COLOCAR_TEXTO = """([html, tipo]) => {
        const inst = Object.values(CKEDITOR.instances).filter(i => !i.readOnly);
        if (!inst.length) return 'sem seção editável';
        // a seção de data do modelo do SEI ("Goiânia, 10 de outubro de 2026."): a assinatura já tem a data
        const soTexto = h => { const d = document.createElement('div'); d.innerHTML = h || '';
                               return (d.textContent || '').replace(/ /g, ' ').replace(/\\s+/g, ' ').trim(); };
        const DATA = /^Goi[aâ]nia\\s*[,-]\\s*\\d{1,2}(º|°)?\\s+de\\s+\\S+\\s+de\\s+\\d{4}\\.?$/i;
        const datas = inst.filter(i => DATA.test(soTexto(i.getData())));
        // regra do servidor (17/11/2026): o texto vai SEMPRE na 2ª caixa do corpo, na ordem da página; a 1ª (faixa logo
        // abaixo do título) não aceita formatação. O título do documento ("Termo", "Termo 127 de aprovação…", "Despacho Nº
        // 598/2026") e a data do modelo não contam como caixa. Conferido no Termo 127/2026 (12137550): título, faixa,
        // corpo, data. Posição pela moldura visível (container): o textarea original (element) fica escondido, com top 0
        const pos = i => { const e = (i.container && i.container.$) || (i.element && i.element.$); if (!e) return 0;
                           const r = e.getBoundingClientRect(); return r.top + window.scrollY; };
        const TITULO = /^.{0,60}\\bN[º°o]\\.?\\s*\\d+\\s*\\/\\s*\\d{4}$/i;
        const ehTitulo = i => { const t = soTexto(i.getData()); return t.length > 0 && t.length < 90
            && (TITULO.test(t) || (tipo && t.toLowerCase().startsWith(tipo.toLowerCase()))); };
        const corpo = inst.filter(i => !datas.includes(i) && !ehTitulo(i)).sort((a, b) => pos(a) - pos(b));
        if (!corpo.length) return 'sem seção editável para o texto';
        const tam = i => soTexto(i.getData()).length;
        const alvo = corpo[Math.min(1, corpo.length - 1)];
        // 2026-12-06.9 (dono): a ementa de exemplo não faz parte do despacho.
        const ementas = corpo.filter(i => soTexto(i.getData()).startsWith('Substitua este texto'));
        const destino = ementas.includes(alvo) ? corpo.find(i => !ementas.includes(i) && pos(i) >= pos(alvo))
                                               || corpo.find(i => !ementas.includes(i)) : alvo;
        if (!destino) return 'sem seção editável para o texto';
        destino.setData(html);
        ementas.forEach(i => i.setData(''));
        datas.forEach(i => i.setData(''));
        // 2026-12-11 (dono): na Análise a 1ª caixa repete "ANÁLISE Nº x/2026" (o SEI já numera): fica vazia
        if (/^an[aá]lise/i.test(tipo || '')) inst.filter(i => ehTitulo(i) && /^an[aá]lise/i.test(soTexto(i.getData())))
            .forEach(i => i.setData(''));
        const fixas = Object.values(CKEDITOR.instances).filter(i => i.readOnly
            && /Goi[aâ]nia\\s*[,-]\\s*\\d{1,2}(º|°)?\\s+de\\s+\\S+\\s+de\\s+\\d{4}/i.test(soTexto(i.getData()))).length;
        return 'ok:' + datas.length + ':' + fixas + ':' + (corpo.indexOf(destino) + 1) + '/' + corpo.length
               + ' (tamanhos ' + corpo.map(tam).join(',') + ')';
    }"""


# 2026-12-03.7 (dono, AT 117/2026): a análise que pede adequação ao modelo de brochura ou ao projeto padrão dos PVs
# junta o DWG ao processo (documento externo, tipo Projeto) e o cita pelo número SEI, com link. A minuta escreve a marca.
PADROES_SEINFRA = {
    "brochura": (BASE / "normas" / "desenhos_padrao" / "brochura" / "modelo_brochura_11-24.dwg",
                 "Modelo de Brochura SEINFRA"),
    "pv": (BASE / "normas" / "desenhos_padrao" / "pv_padrao_atual" / "pv_padrao_10940430.dwg",
           "Padrão dos Poços de Visita"),
}
MARCA_PADRAO = re.compile(r"\{PADRAO:(\w+)\}")


def numero_do_padrao_na_arvore(textos, nome):
    """Número SEI do documento da árvore cujo nome traz o nome do padrão (ex.: "Projeto Padrão dos Poços de
    Visita (12306910)"); "" se não houver."""
    for t in textos:
        achado = re.search(r"\((\d{7,9})\)\s*$", t.strip())
        if achado and nome.casefold() in t.casefold():
            return achado.group(1)
    return ""


async def textos_da_arvore(arvore):
    try:
        textos = await sei_caixa.avaliar(arvore, """() => [...document.querySelectorAll('a[id^="anchor"]')]
            .filter(a => /^anchor\\d+$/.test(a.id)).map(a => (a.innerText || a.textContent || ''))""")
    except Exception as e:
        raise Parou(f"não consegui ler a árvore do processo ({type(e).__name__})") from e
    if not textos:                               # a raiz sempre aparece: vazia é árvore que não carregou
        raise Parou("a árvore do processo veio vazia")
    return textos


async def juntar_padroes(page, estado, numero, texto, arvore, *, criacao=None):
    """Troca cada {PADRAO:x} pelo número SEI do DWG padrão no processo; inclui o DWG se ainda não estiver lá."""
    for chave in dict.fromkeys(MARCA_PADRAO.findall(texto)):
        if chave not in PADROES_SEINFRA:
            raise Parou(f"o texto cita o padrão \"{chave}\", que não existe (há: {', '.join(PADROES_SEINFRA)})")
        caminho, nome = PADROES_SEINFRA[chave]
        num = numero_do_padrao_na_arvore(await textos_da_arvore(arvore), nome)
        if not num:
            etapa(f"Juntando ao processo o DWG: {nome}")
            if criacao:
                criacao.antes_do_clique()
            r = await incluir_externo(page, estado, numero, {"arquivo": caminho.name, "caminho": str(caminho),
                                                             "tipo_sei": "Projeto", "nome_arvore": nome, "nivel": "Público"}, [])
            await voltar_controle(page, estado)
            arvore = await abrir_processo(page, numero, estado)
            num = r.get("numero_sei") or numero_do_padrao_na_arvore(await textos_da_arvore(arvore), nome)
            if not num:
                raise Parou(f"juntei o DWG {nome}, mas não achei o número dele na árvore: confira no SEI")
        texto = texto.replace(f"{{PADRAO:{chave}}}", num)
    return texto, arvore


async def conferir_corpo(editor, html):
    secoes = await sei_caixa.avaliar(editor, JS_SECOES)
    if not isinstance(secoes, list) or sum(mesmo_conteudo(s.get("html"), html) for s in secoes) != 1:
        raise Parou("o corpo do editor não corresponde ao texto confirmado. Confira o documento no SEI")


def numero_criado(antes, depois, titulo):
    raiz, antigos = antes
    outra_raiz, atuais = depois
    novos = atuais.keys() - antigos.keys()
    if not raiz or raiz != outra_raiz or not antigos.keys() <= atuais.keys() or len(novos) != 1:
        raise Parou("não identifiquei um único documento novo na árvore")
    doc = atuais[next(iter(novos))]
    numero = sei_caixa.numero_sei(doc["texto"])
    if (not numero or doc.get("riscado") or doc.get("situacao") == "cancelado"
            or not re.search(rf"(?<!\d){re.escape(numero)}(?!\d)", titulo or "")
            or any(sei_caixa.numero_sei(d["texto"]) == numero for d in antigos.values())):
        raise Parou("o número do novo documento no editor e na árvore não confere")
    return numero


async def criar_documento(page, estado, numero, minuta, *, criacao=None):
    tipo = minuta.get("tipo_sei") or minuta.get("tipo") or "Despacho"
    tipo = tipo_oficial(TIPO_SEI_CORRIGIDO.get(tipo, tipo))
    texto = minuta.get("texto", "").strip()
    if not texto:
        raise Parou("a minuta está sem texto")
    if not criacao or MI.vinculada(minuta):
        raise Parou("a criação exige uma confirmação vigente de uma minuta ainda não criada")
    nivel = minuta.get("nivel_acesso")
    if nivel not in MI.NIVEIS.values():
        raise Parou("confira o nível de acesso da minuta")
    etapa(f"Abrindo o processo {numero}")
    await voltar_controle(page, estado)
    arvore = await abrir_processo(page, numero, estado)
    docs_arvore = await documentos_da_arvore(arvore) if arvore else {}
    if MARCA_PADRAO.search(texto):           # 2026-12-03.7: DWG padrão da SEINFRA juntado e citado pelo número
        texto, arvore = await juntar_padroes(page, estado, numero, texto, arvore, criacao=criacao)
        docs_arvore = await documentos_da_arvore(arvore) if arvore else {}
    citados = re.findall(r"\b\d{2}\.\d{1,2}\.\d{9}-\d\b", texto)
    relacionados = list(dict.fromkeys(p for p in [*(minuta.get("processos_link") or []), *citados]
                                       if isinstance(p, str) and re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", p)
                                       and p != numero))
    if relacionados:
        externos = {}
        for relacionado in relacionados:
            try:
                outra_arvore = await abrir_processo(page, relacionado, estado)
                if outra_arvore:
                    externos.update(await documentos_da_arvore(outra_arvore, relacionado))
            except Exception:
                print(f"      links indisponíveis no processo {relacionado}")
        await voltar_controle(page, estado)
        arvore = await abrir_processo(page, numero, estado)
        docs_arvore = {**externos, **docs_arvore}
    await _conferir_raiz(arvore, numero)
    raiz, docs = await sei_caixa.listar_documentos(arvore, numero)
    if not raiz or estado.get("pastas_fechadas"):
        raise Parou("não consegui confirmar a árvore completa antes de criar")
    antes = raiz, {d["id"]: d for d in docs}
    etapa("Clicando em Incluir Documento")
    await clicar(await achar_em_quadros(page, ['a:has(img[title*="Incluir Documento"])', 'a[title*="Incluir Documento"]',
                                               'img[title*="Incluir Documento"]']))
    etapa(f"Escolhendo o tipo: {tipo}")
    filtro = await procurar(page, ["#txtFiltro", "input[id*='Filtro']"], ESPERA)
    todos = await procurar(page, ["#imgExibirSeries", "img[title*='Exibir todos']", "img[alt*='Exibir todos']",
                                  "a:has(img[title*='Exibir todos'])"], 3)
    if todos:                                    # a lista curta (mais usados) não tem todos os tipos, ex.: "Termo"
        await clicar(todos)
        await asyncio.sleep(2.5)
    if filtro:                                   # digitado (não colado): o filtro do SEI reage às teclas
        await filtro.fill("")
        await filtro.type(tipo, delay=40)
        await asyncio.sleep(1.5)
    link = await link_do_tipo(page, tipo)
    if not link:
        raise Parou(f"o tipo de documento \"{tipo}\" não aparece na lista do SEI")
    await clicar(link)
    etapa("Esperando a tela de cadastro (Gerar Documento)")
    desc = await procurar(page, ["#txtDescricao", "input[name='txtDescricao']"], ESPERA)
    if not desc:
        raise Parou("cliquei no tipo, mas a tela de cadastro do documento não abriu")
    await asyncio.sleep(1)
    etapa("Preenchendo o cadastro: descrição, nome na árvore e nível de acesso")
    texto_inicial = await procurar(page, ["#optNenhum", "label:has-text('Nenhum')"], 2)
    if texto_inicial:
        try:
            await clicar(texto_inicial)
        except Exception:
            pass
    if minuta.get("assunto"):
        await desc.fill(minuta["assunto"][:250])
    nome_arvore = nome_arvore_da_minuta(minuta)
    nome_no_cadastro = bool(nome_arvore) and await preencher_nome_arvore(page, nome_arvore)
    await marcar_nivel(page, nivel)
    contexto = page.context
    paginas_antes = set(contexto.pages)
    estado["alerta_doc"] = None
    etapa("Salvando o cadastro (cria o documento, ainda sem texto e sem assinatura)")
    salvar = await achar_em_quadros(page, ["#btnSalvar", "button:has-text('Salvar')", "input[value='Salvar']"])
    try:
        criacao.antes_do_clique()
    except ValueError as e:
        raise Parou(str(e)) from e
    await clicar_para_gravar(salvar)
    etapa("Esperando o editor do SEI abrir")
    editor = await pagina_do_editor(contexto, paginas_antes, 15)
    if not editor and estado.get("alerta_doc"):
        raise Parou(f"o SEI não aceitou o cadastro: {estado['alerta_doc'][:150]}")
    if not editor:
        editor = await pagina_do_editor(contexto, paginas_antes, 45)
    if not editor:
        if await procurar(page, ["#txtDescricao"], 1):
            raise Parou("salvei o cadastro, mas a tela continuou no cadastro e o editor não abriu")
        raise Parou("o documento foi criado, mas o editor não abriu; abra o documento no SEI para colar o texto")
    await editor.bring_to_front()
    await asyncio.sleep(2)
    titulo_editor = await editor.title()
    numero_doc = numero_criado(antes, await _arvore_externos(page, estado, numero), titulo_editor)
    etapa("Colocando o texto no corpo do documento")
    docs_arvore, sem_link = await completar_links(editor, texto, docs_arvore)
    html = html_da_minuta(minuta, texto, docs_arvore)
    ok = await sei_caixa.avaliar(editor, JS_COLOCAR_TEXTO, [html, tipo], t=90)
    datas_removidas, data_fixa = (int(ok.split(":")[1]), int(ok.split(":")[2])) if ok.startswith("ok:") else (0, 0)
    if ok.startswith("ok:"):
        print(f"      texto na seção editável {ok.split(':', 3)[3]}")
    ok = "ok" if ok.startswith("ok:") else ok
    if ok != "ok":
        raise Parou(f"não achei onde escrever no editor ({ok})")
    await asyncio.sleep(2)
    await conferir_corpo(editor, html)
    etapa("Salvando o texto (sem assinar)")
    salvo, como = await salvar_editor(editor)
    if not salvo:
        raise Parou(f"o texto está no editor, mas {como}: confira no SEI se o documento foi salvo")
    await conferir_corpo(editor, html)
    if numero_doc != numero_criado(antes, await _arvore_externos(page, estado, numero), await editor.title()):
        raise Parou("o número do documento mudou durante a gravação")
    aviso_nome = ""
    if nome_arvore and nome_no_cadastro:
        aviso_nome = f" Nome na árvore: {tipo} {nome_arvore}."
    elif nome_arvore:                                # sem o campo no cadastro: Consultar/Alterar Documento
        try:
            await alterar_nome(page, estado, numero, numero_doc, nome_arvore)
            aviso_nome = f" Nome na árvore: {tipo} {nome_arvore}."
        except Parou as e:
            aviso_nome = f" ⚠️ Não gravei o nome na árvore ({e}). Toque em Nome na árvore, na minuta."
    await editor.bring_to_front()
    acesso = f"Nível de acesso: {nivel}."
    if datas_removidas:
        acesso += " Tirei a data do rodapé do modelo (a assinatura já traz a data)."
    elif data_fixa:
        acesso += " ⚠️ A data do rodapé está numa seção que o SEI não deixa editar: ela ficou."
    return {"ok": True, "acao": "criar", "documento": f"{tipo} {numero_doc}".strip(), "numero_sei": numero_doc,
            "nome_gravado": bool(aviso_nome and "⚠️" not in aviso_nome), "nivel_acesso": nivel,
            "mensagem": f"{tipo} {numero_doc} criado no processo {numero} com o texto salvo, pronto para assinar "
                        f"(ainda sem assinatura). {acesso}{aviso_nome}{aviso_sem_link(sem_link)} O editor ficou aberto no navegador do SEI: "
                        "assine com a sua senha."}


# ------------------------------------------------------------ editar o conteúdo de um documento sem assinatura
def aplicar_trocas(secoes, trocas):
    """2026-11-12.9: trocas exatas no HTML das seções editáveis, numa passada só (uma troca não mexe no resultado de
    outra). Cada troca {"de", "para", "vezes" (padrão 1)} tem de aparecer exatamente "vezes" no documento inteiro;
    se alguma não bater, Parou e nada muda. Devolve {nome da seção: HTML novo} só das seções que mudaram."""
    trocas = [t for t in trocas or [] if t.get("de")]
    para = {t["de"]: t.get("para", "") for t in trocas}
    if not trocas or len(para) != len(trocas):
        raise Parou("lista de trocas vazia ou com a mesma expressão repetida")
    padrao = re.compile("|".join(re.escape(d) for d in sorted(para, key=len, reverse=True)))
    achadas = dict.fromkeys(para, 0)

    def trocar(m):
        achadas[m.group()] += 1
        return para[m.group()]

    novas = {s["nome"]: novo for s in secoes if (novo := padrao.sub(trocar, s["html"])) != s["html"]}
    erradas = [f"\"{t['de'][:60]}\": esperava {int(t.get('vezes', 1))}, achei {achadas[t['de']]}"
               for t in trocas if achadas[t["de"]] != int(t.get("vezes", 1))]
    if erradas:
        raise Parou("o documento não está como as trocas esperam (" + "; ".join(erradas[:5]) + "): nada foi alterado")
    return novas


MARCA_LINK = re.compile(r"\{SEI:(\d{7,9}|\d{2}\.\d{1,2}\.\d{9}-\d)\}")


def mesmo_conteudo(x, y):
    """O editor regrava acentos como entidades e reescreve atributos e espaços das tabelas (2026-12-08.15, Despacho
    350 do 3840-3): compara o texto visível e quantas tabelas, linhas e células há, não a marcação."""
    import html as _html
    def chave(h):
        h = h or ""
        texto = " ".join(_html.unescape(re.sub(r"<[^>]*>", " ", h)).replace("\xa0", " ").split())
        return texto, [len(re.findall(rf"<(?:{t})[\s>]", h, re.I)) for t in ("table", "tr", "td|th", "a")]
    return chave(x) == chave(y)


def links_nas_trocas(trocas, ids):
    """2026-12-03.7: "{SEI:12306903}" no "para" vira o Link SEI do documento, na forma que o editor grava (span
    não editável + ancora_sei), para a conferência pós-troca bater. Marca que o SEI não acha: Parou, nada muda.
    22/12/2026 (dono): número citado sem a marca também ganha o link, se for conhecido."""
    def link(m):
        if m.group(1) not in ids:
            raise Parou(f"não achei no SEI o número {m.group(1)}: não dá para linká-lo")
        return ancora_sei(ids[m.group(1)], m.group(1))

    def trocar(t):
        para = MARCA_LINK.sub(link, t.get("para", ""))
        # "de" só com o número pode estar dentro de um link: o texto do link muda, sem pôr um link dentro do outro
        so_numero = NUM_CITADO.fullmatch(t.get("de", "").strip())
        return {**t, "para": para if so_numero else link_sei(para, ids)}
    return [trocar(t) for t in trocas or []]


JS_SECOES = "() => Object.values(CKEDITOR.instances).filter(i => !i.readOnly).map(i => ({nome: i.name, html: i.getData()}))"


async def editar_documento(page, estado, numero, doc_ref, trocas=None):
    """Editar Conteúdo de UM documento interno ainda sem assinatura. Sem trocas: só lê (guarda o HTML das seções
    editáveis em envios/ e fecha o editor sem salvar). Com trocas: confere, guarda o HTML de antes, troca e salva."""
    etapa(f"Abrindo o processo {numero}")
    await voltar_controle(page, estado)
    arvore = await abrir_processo(page, numero, estado)
    from sei_caixa import listar_documentos, numero_sei, texto_do_frame
    _, docs = await listar_documentos(arvore, numero)
    doc = doc_da_arvore(docs, doc_ref, numero_sei)
    if not doc:
        raise Parou(f"o documento {doc_ref} não está na árvore do processo")
    etapa(f"Abrindo o documento {doc['texto']}")
    await abrir_documento(page, arvore, doc, estado)
    assinantes = await assinantes_no_documento(page, texto_do_frame)
    if assinantes:
        raise Parou(f"o documento já está assinado por {', '.join(assinantes[:3])}: só edito documento sem assinatura")
    contexto = page.context
    sei_doc = numero_sei(doc["texto"])
    antigo = None                                # editor deste documento que ficou aberto (o "criar" deixa): tem o texto
    for p in list(contexto.pages):               # antigo, e o SEI reaproveita a janela em vez de abrir uma nova
        try:
            if p is not page and sei_doc and "editor_montar" in p.url \
                    and sei_doc in await asyncio.wait_for(p.title(), 5):     # aba antiga pode estar congelada: não espera
                antigo = p
        except Exception:
            pass
    botao = await achar_em_quadros(page, ['a:has(img[title*="Editar Conte"])', 'a[title*="Editar Conte"]',
                                          'img[title*="Editar Conte"]'])
    if antigo:
        # Janela antiga: o botão do SEI só a traz para a frente, com o texto velho. Ela é recarregada pelo mesmo link que
        # o botão usa numa janela nova (variável linkEditarConteudo da tela do documento; o robô não monta o endereço).
        # Não se fecha a janela: em 12/11/2026, fechar e clicar em seguida travou o navegador do SEI.
        etapa("Recarregando o editor que já estava aberto")
        link = None
        for f in descendentes(page.main_frame):
            try:
                link = await sei_caixa.avaliar(f,
                    "() => typeof linkEditarConteudo === 'string' ? new URL(linkEditarConteudo, location.href).href : null", t=5)
            except Exception:
                link = None
            if link:
                break
        if not link:
            raise Parou("o editor deste documento já estava aberto e não achei como recarregá-lo")
        estado["alerta_doc"] = None
        try:
            alterado = await sei_caixa.avaliar(antigo, """() => {
                const inst = Object.values(CKEDITOR.instances);
                return !inst.length || inst.some(i => i.status !== 'ready' || i.checkDirty());
            }""")
        except Exception:
            alterado = None
        if alterado is not False:
            raise Parou("o editor pode ter alterações sem salvar. Confira o texto no SEI antes de continuar")
        antigo.on("dialog", lambda d: dialogo_do_editor_antigo(d, estado))
        await asyncio.wait_for(antigo.goto(link, wait_until="domcontentloaded"), 60)
        if estado.get("alerta_doc"):             # ex.: "Este documento já foi assinado… Deseja editar?": recusado
            raise Parou(f"o SEI avisou ao reabrir o editor ({estado['alerta_doc'][:150]}); recusei o aviso e não editei nada")
        editor = await pagina_do_editor(contexto, set(contexto.pages) - {antigo}, 60)
    else:
        paginas_antes = set(contexto.pages)
        etapa("Clicando em Editar Conteúdo")
        await clicar(botao)
        etapa("Esperando o editor do SEI abrir")
        editor = await pagina_do_editor(contexto, paginas_antes, 60)
    if not editor:
        raise Parou("o editor do documento não abriu")
    await conferir_editor(editor, sei_doc)
    await asyncio.sleep(2)
    secoes = await sei_caixa.avaliar(editor, JS_SECOES)
    try:
        arq = RESULTADO.parent / (f"editar_{so_digitos(numero)}_{numero_sei(doc['texto']) or doc['id']}_"
                                  f"{datetime.now():%Y%m%d-%H%M%S}.json")
        # 2026-12-05.9 (dono): publica de uma vez o conteúdo anterior à edição.
        gravar_atomico(arq, json.dumps({"processo": numero, "documento": doc["texto"], "secoes": secoes},
                                      ensure_ascii=False, indent=1))
        if trocas is None:
            return {"ok": True, "acao": "editar", "documento": doc["texto"], "arquivo": str(arq),
                    "mensagem": f"Li {doc['texto']} ({len(secoes)} seções editáveis) sem alterar nada. Conteúdo em {arq}."}
        novos = "\n".join(MARCA_LINK.sub(r"SEI \1", t.get("para", "")) for t in trocas)
        ids, sem_link = await completar_links(
            editor, novos, {numero_sei(d["texto"]): d["id"] for d in docs if numero_sei(d["texto"])})
        trocas = links_nas_trocas(trocas, ids)
        novas = aplicar_trocas(secoes, trocas)
        etapa(f"Fazendo {sum(int(t.get('vezes', 1)) for t in trocas if t.get('de'))} trocas no texto")
        for nome, html in novas.items():
            await sei_caixa.avaliar(editor, "([n, h]) => new Promise(r => CKEDITOR.instances[n].setData(h, {callback: r}))",
                                  [nome, html], t=90)
        await asyncio.sleep(2)
        depois = {s["nome"]: s["html"] for s in await sei_caixa.avaliar(editor, JS_SECOES)}
        diferentes = [n for n, h in novas.items() if not mesmo_conteudo(depois.get(n), h)]
        if diferentes:                               # o editor mudou o que recebeu: nada foi salvo; devolve o que estava
            for s in secoes:
                if s["nome"] in novas:
                    await sei_caixa.avaliar(editor, "([n, h]) => CKEDITOR.instances[n].setData(h)", [s["nome"], s["html"]])
            raise Parou(f"o editor não ficou com o texto esperado (seção {diferentes[0]}): não salvei; o documento ficou "
                        "como estava")
        etapa("Salvando o texto (sem assinar)")
        estado["gravando"] = True
        salvo, como = await salvar_editor(editor)
        if not salvo:
            raise Parou(f"as trocas estão no editor, mas {como}: confira no SEI se o documento foi salvo")
        return {"ok": True, "acao": "editar", "documento": doc["texto"], "arquivo": str(arq), "trocas": len(trocas),
                "mensagem": f"{doc['texto']} editado e salvo, ainda sem assinatura.{aviso_sem_link(sem_link)} "
                            f"O conteúdo de antes ficou em {arq}. "
                            "O editor ficou aberto no navegador do SEI."}
    finally:
        pass                                         # o editor fica aberto, como no "criar" (não se fecha janela pelo robô)


def dialogo_do_editor_antigo(d, estado):
    """Janela velha do editor sendo recarregada: só o aviso de sair da página ("alterações não salvas") é aceito.
    Qualquer outro aviso do SEI (documento já assinado, por exemplo) é recusado e guardado, e a edição para: aceitar
    sozinho poderia derrubar as assinaturas do documento."""
    if d.type == "beforeunload":
        asyncio.ensure_future(d.accept())
    else:
        estado["alerta_doc"] = d.message or "aviso sem texto"
        asyncio.ensure_future(d.dismiss())


async def conferir_editor(editor, sei_doc):
    """A janela do editor é de OUTRO documento? Só para quando o título ou o texto da janela trazem número SEI de
    outro documento e não o do pedido. Sem número nenhum para comparar, segue como antes: as trocas exatas já param
    se o texto não bater, e parar aqui bloquearia toda edição caso o SEI não ponha o número no título."""
    if not sei_doc:
        return
    vistos = set()
    for ler in (lambda: editor.title(), lambda: sei_caixa.avaliar(editor, "() => document.body ? document.body.innerText : ''")):
        try:
            texto = await asyncio.wait_for(ler(), 10) or ""
        except Exception:
            continue
        if sei_doc in texto:
            return
        vistos.update(re.findall(r"(?<!\d)\d{6,9}(?!\d)", texto))
    if vistos:
        raise Parou(f"a janela do editor que abriu não é do documento {sei_doc}: não editei nada")


# ------------------------------------------------------------ nome na árvore (Consultar/Alterar Documento)
async def nome_no_documento(page, doc_id, nome):
    """O nome aparece no próprio documento alterado na árvore (não em outro documento qualquer)?"""
    for f in page.frames:
        try:
            if f.name == "ifrArvore" and nome[:30] in await f.locator(f"#anchor{doc_id}").inner_text(timeout=2000):
                return True
        except Exception:
            pass
    return False


async def alterar_nome(page, estado, numero, doc_ref, nome):
    """Abre o documento, Consultar/Alterar Documento, grava o nome na árvore (ex.: "87/2026") e salva."""
    etapa(f"Abrindo o processo {numero}")
    await voltar_controle(page, estado)
    arvore = await abrir_processo(page, numero, estado)
    from sei_caixa import listar_documentos, numero_sei
    _, docs = await listar_documentos(arvore, numero)
    doc = None
    if doc_ref.startswith("ultimo:"):                # o mais recente desse tipo (documento recém-criado)
        tipo = _sem_acento(doc_ref[7:])
        doc = next((d for d in reversed(docs) if _sem_acento(d["texto"]).startswith(tipo)), None)
    else:
        doc = doc_da_arvore(docs, doc_ref, numero_sei)
    if not doc:
        raise Parou(f"o documento {doc_ref} não está na árvore do processo")
    etapa(f"Abrindo o documento {doc['texto']}")
    await clicar(arvore.locator(f"#anchor{doc['id']}"))
    await asyncio.sleep(3)
    etapa("Clicando em Consultar/Alterar Documento")
    await clicar(await achar_em_quadros(page, ['a:has(img[title*="Alterar Documento"])', 'a[title*="Alterar Documento"]',
                                               'img[title*="Alterar Documento"]']))
    etapa(f"Gravando o nome na árvore: {nome}")
    campo = await achar_em_quadros(page, ["#txtNomeArvore", "input[name='txtNomeArvore']", "#txtNumero",
                                          "input[name='txtNumero']", "input[id*='NomeArvore']",
                                          "xpath=//label[contains(normalize-space(.),'Nome na')]/following::input[1]"])
    await campo.fill(nome[:50])
    estado["alerta_doc"] = None
    salvar = await achar_em_quadros(page, ["#btnSalvar", "button:has-text('Salvar')", "input[value='Salvar']"])
    estado["gravando"] = True
    await clicar_para_gravar(salvar)
    await asyncio.sleep(4)
    if estado.get("alerta_doc"):
        raise Parou(f"o SEI não salvou: {estado['alerta_doc'][:150]}")
    for _ in range(10):                              # confere na árvore, no próprio documento
        if await nome_no_documento(page, doc["id"], nome):
            return {"ok": True, "acao": "nome", "documento": doc["texto"], "nome": nome,
                    "mensagem": f"Nome na árvore gravado: {nome} ({doc['texto']})."}
        await asyncio.sleep(2)
    raise Parou(f"salvei, mas não vi \"{nome}\" na árvore: confira o documento no SEI")


# ------------------------------------------------------------ preparar envio
async def preparar_envio(page, estado, numero, sigla):
    etapa(f"Abrindo o processo {numero}")
    await voltar_controle(page, estado)
    await abrir_processo(page, numero, estado)
    etapa("Clicando em Enviar Processo (só abre a tela)")
    await clicar(await achar_em_quadros(page, ['a:has(img[title*="Enviar Processo"])', 'a[title*="Enviar Processo"]',
                                               'img[title*="Enviar Processo"]']))
    etapa(f"Escolhendo a unidade de destino: {sigla}")
    campo = await achar_em_quadros(page, ["#txtUnidade", "input[name='txtUnidade']", "input[id*='Unidade']"])
    await campo.fill("")
    await campo.type(sigla, delay=80)
    await asyncio.sleep(2.5)
    # o SEI mostra "ÓRGÃO/SIGLA - Descrição"; a sigla tem de ser a unidade inteira, não um pedaço do nome
    exata = re.compile(rf"^\s*(?:[\w.-]+/)*{re.escape(sigla)}\s*(?:[-–—(].*)?$", re.I | re.S)
    opcoes, fim = [], time.time() + 10
    while not opcoes and time.time() < fim:
        for seletor in ("li a:visible", "li:visible", "div[id*='Ajax'] a:visible"):
            for quadro in page.frames:
                itens = quadro.locator(seletor, has_text=exata)
                opcoes += [itens.nth(k) for k in range(await sei_caixa.contar_na_tela(itens))]
            if opcoes:
                break
        else:
            await asyncio.sleep(0.5)
    if len(opcoes) > 1:
        raise Parou(f"a unidade {sigla} aparece mais de uma vez. Confira o destino no SEI")
    if not opcoes:
        raise Parou(f"a unidade {sigla} não apareceu na lista do SEI; digite o destino na tela")
    await opcoes[0].click(timeout=8000)
    await asyncio.sleep(1.5)
    return {"ok": True, "acao": "enviar", "destino": sigla,
            "mensagem": f"Tela de envio do processo {numero} aberta no navegador do SEI, com {sigla} escolhida. "
                        "Confira o destino e as opções e clique em Enviar você mesmo."}

# ------------------------------------------------------------ iniciar processo
ARQ_TIPOS_PROCESSO = BASE / "estado" / "_tipos_processo.json"
ARQ_TIPOS_EXTERNO = BASE / "estado" / "_tipos_externo.json"
ARQ_TIPOS_DOCUMENTO = BASE / "estado" / "_tipos_documento.json"   # 2026-10-24.8: lista para o ✍️ Responder
NUM_PROCESSO = re.compile(r"\b\d{2}\.\d{1,2}\.\d{9}-\d\b")
TIPO_EXTERNO_RESERVA = ("Documento", "Anexo", "Outros")   # tipo não achado no SEI: usa o primeiro destes que existir


def gravar_lista(arq, itens):
    try:
        itens = sorted({re.sub(r"\s+", " ", x).strip() for x in itens if x and x.strip()})
        if itens:
            arq.parent.mkdir(parents=True, exist_ok=True)
            # 2026-12-05.9 (dono): publica a lista inteira de uma vez.
            gravar_atomico(arq, json.dumps({"lido_em": datetime.now().isoformat(timespec="minutes"), "tipos": itens},
                                          ensure_ascii=False, indent=1))
    except Exception:
        pass


def _sem_acento(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").lower().strip()


def escolher_opcao(opcoes, desejado, reserva=()):
    """Melhor opção de uma lista do SEI: igual (sem acento), depois contém, depois a reserva."""
    alvo = _sem_acento(desejado)
    for teste in (lambda o: _sem_acento(o) == alvo, lambda o: alvo and alvo in _sem_acento(o),
                  lambda o: _sem_acento(o) and _sem_acento(o) in alvo):
        achou = next((o for o in opcoes if o.strip() and teste(o)), None)
        if achou:
            return achou, False
    for r in reserva:
        achou = next((o for o in opcoes if _sem_acento(o) == _sem_acento(r)), None)
        if achou:
            return achou, True
    return None, False


async def numero_na_tela(page, espera=30):
    """Número do processo aberto, lido no topo da árvore (quadro ifrArvore)."""
    fim = time.time() + espera
    while time.time() < fim:
        for f in page.frames:
            if f.name != "ifrArvore":
                continue
            try:
                m = NUM_PROCESSO.search(await f.locator("body").inner_text(timeout=3000))
                if m:
                    return m.group(0)
            except Exception:
                pass
        await asyncio.sleep(1.5)
    return ""


async def ler_tipos_processo(page, estado):
    """Só lê a lista de tipos de processo (Iniciar Processo → Exibir todos) e volta, sem iniciar nada."""
    etapa("Voltando ao Controle de Processos")
    await voltar_controle(page, estado)
    etapa("Abrindo Iniciar Processo (só para ler os tipos)")
    await clicar(await achar_em_quadros(page, ["a:text-is('Iniciar Processo')", "a:has-text('Iniciar Processo')",
                                               "span:text-is('Iniciar Processo')"]))
    await asyncio.sleep(2)
    todos = await procurar(page, ["#imgExibirTiposProcedimento", "img[title*='Exibir todos']",
                                  "a:has-text('Exibir todos')"], 6)
    if todos:
        await clicar(todos)
        await asyncio.sleep(2)
    etapa("Lendo a lista de tipos")
    nomes = []
    for f in page.frames:
        try:
            nomes += await f.locator("#tblTipoProcedimento a, table a.ancoraOpcao, a.ancoraOpcao").all_inner_texts()
        except Exception:
            pass
    nomes = [x for x in nomes if x.strip()]
    if not nomes:
        raise Parou("não consegui ler a lista de tipos de processo")
    gravar_lista(ARQ_TIPOS_PROCESSO, nomes)
    await voltar_controle(page, estado)
    return {"ok": True, "acao": "tipos", "tipos": len(set(nomes)),
            "mensagem": f"Li {len(set(nomes))} tipos de processo do SEI. Nada foi criado."}


async def ler_tipos_documento(page, estado, numero):
    """Só lê a lista completa de tipos de documento (processo → Incluir Documento → "+" ao lado de "Escolha o Tipo do
    Documento") e volta, sem escolher tipo nem criar nada. Sem o "+", a tela mostra só os tipos mais usados."""
    etapa(f"Abrindo o processo {numero} (só para ler os tipos de documento)")
    await voltar_controle(page, estado)
    await abrir_processo(page, numero, estado)
    etapa("Clicando em Incluir Documento")
    await clicar(await achar_em_quadros(page, ['a:has(img[title*="Incluir Documento"])', 'a[title*="Incluir Documento"]',
                                               'img[title*="Incluir Documento"]']))
    await procurar(page, ["#txtFiltro", "input[id*='Filtro']"], ESPERA)
    etapa("Abrindo a lista completa (o + ao lado de Escolha o Tipo do Documento)")
    todos = await procurar(page, ["#imgExibirSeries", "img[title*='Exibir todos']", "img[alt*='Exibir todos']",
                                  "a:has(img[title*='Exibir todos'])"], 8)
    if todos:
        await clicar(todos)
        await asyncio.sleep(2.5)
    etapa("Lendo os tipos")
    nomes = []
    for f in page.frames:
        if f.name == "ifrArvore":
            continue
        try:
            nomes += await f.locator("#tblSeries a, a.ancoraOpcao").all_inner_texts()
        except Exception:
            pass
    nomes = [x for x in nomes if x.strip()]
    if not nomes:
        raise Parou("não consegui ler a lista de tipos de documento")
    gravar_lista(ARQ_TIPOS_DOCUMENTO, nomes)
    etapa("Voltando ao Controle de Processos (nada foi criado)")
    await voltar_controle(page, estado)
    n = len({re.sub(r"\s+", " ", x).strip() for x in nomes})
    return {"ok": True, "acao": "tipos-doc", "tipos": n, "lista_completa": bool(todos),
            "mensagem": f"Li {n} tipos de documento do SEI" + ("" if todos else " (só os mais usados: não achei o +)")
                        + ". Nada foi criado."}


async def iniciar_processo(page, estado, novo, *, arq_novo=None):
    """A intenção sobrevive a uma queda entre Salvar e o registro do número."""
    from jasei import anexos

    if not arq_novo and not novo.get("so_conferir"):
        raise Parou("falta o caminho do pedido para registrar a abertura")
    if novo.get("pendente_sei") or novo.get("numero"):
        return {"ok": False, "acao": "iniciar", "incerto": True, "mensagem": "Confira a abertura anterior no SEI."}
    try:
        if not novo.get("so_conferir"):
            anexos.conferir_envio(novo, sei_unidades.ativa())
        return await _iniciar_processo(page, estado, novo, arq_novo)
    except Exception as erro:
        incerto = bool(novo.get("pendente_sei"))
        mensagem = str(erro) if isinstance(erro, (Parou, ValueError)) else type(erro).__name__
        if incerto:
            mensagem += ". O processo pode ter sido criado. Confira no SEI antes de prosseguir."
        return {"ok": False, "acao": "iniciar", "incerto": incerto, "sem_gravacao": not incerto,
                "mensagem": mensagem}


def nome_da_sugestao(texto):
    """"Fulano de Tal (fulano@mail)" -> "fulano de tal": o que vem entre parênteses no fim é sigla ou e-mail."""
    return " ".join(_sem_acento(re.sub(r"\s*\([^()]*\)\s*$", "", texto or "")).casefold().split())


async def sugestao_do_interessado(page, nome):
    """(sugestão, motivo). Só aceita uma única sugestão com o nome exato: homônimo ou parecido fica para a pessoa."""
    seletores = ["#divInfraAjaxtxtInteressadoProcedimento li", "div[id*='Ajax'] li", "ul.infraAjaxAutoCompletar li"]
    primeira = await procurar(page, seletores, 6)
    if not primeira:
        return None, "o interessado não está cadastrado no SEI"
    for f in page.frames:
        for sel in seletores:
            itens = f.locator(sel)
            try:
                textos = await itens.all_inner_texts()
            except Exception:
                continue
            if not textos:
                continue
            iguais = [k for k, t in enumerate(textos) if nome_da_sugestao(t) == nome_da_sugestao(nome)]
            if len(iguais) == 1:
                return itens.nth(iguais[0]), ""
            return None, (f"há {len(iguais)} interessados com este nome no SEI" if iguais
                          else "não achei o interessado com o nome exato no SEI")
    return None, "não consegui ler as sugestões de interessado do SEI"


async def _iniciar_processo(page, estado, novo, arq_novo):
    from jasei import anexos

    tipo = (novo.get("tipo_processo") or "").strip()
    espec = (novo.get("especificacao") or "").strip()
    if not tipo or not espec:
        raise Parou("faltou o tipo do processo ou a especificação")
    etapa("Voltando ao Controle de Processos")
    await voltar_controle(page, estado)
    etapa("Clicando em Iniciar Processo")
    await clicar(await achar_em_quadros(page, ["a:text-is('Iniciar Processo')", "a:has-text('Iniciar Processo')",
                                               "span:text-is('Iniciar Processo')"]))
    await asyncio.sleep(2)
    todos = await procurar(page, ["#imgExibirTiposProcedimento", "img[title*='Exibir todos']",
                                  "a:has-text('Exibir todos')"], 6)
    if todos:                                    # o SEI mostra primeiro só os tipos mais usados
        await clicar(todos)
        await asyncio.sleep(2)
    try:                                         # guarda a lista de tipos (o robô sugere os nomes certos depois)
        nomes = []
        for f in page.frames:
            nomes += await f.locator("#tblTipoProcedimento a, table a.ancoraOpcao, a.ancoraOpcao").all_inner_texts()
        gravar_lista(ARQ_TIPOS_PROCESSO, nomes)
    except Exception:
        nomes = []
    etapa(f"Escolhendo o tipo: {tipo}")
    escolhido, _ = escolher_opcao(nomes, tipo) if nomes else (tipo, False)
    escolhido = escolhido or tipo
    filtro = await procurar(page, ["#txtFiltro", "input[id*='Filtro']"], ESPERA)
    if filtro:
        await filtro.fill(escolhido[:40])
        await asyncio.sleep(1.5)
    link = await procurar(page, [f"a:text-is({json.dumps(escolhido, ensure_ascii=False)})", f"a:has-text({json.dumps(escolhido, ensure_ascii=False)})"], ESPERA)
    if not link:
        raise Parou(f"o tipo de processo \"{tipo}\" não aparece na lista do SEI")
    tipo_usado = (await link.inner_text()).strip()
    if anexos.normalizar(tipo_usado) != anexos.normalizar(tipo):
        raise Parou("o tipo de processo disponível difere do confirmado no pedido")
    await clicar(link)
    etapa("Preenchendo a especificação")
    desc = await procurar(page, ["#txtDescricao", "input[name='txtDescricao']", "textarea[name='txtDescricao']"], ESPERA)
    if not desc:
        raise Parou("a tela de cadastro do processo não abriu")
    await desc.fill(espec[:100])
    avisos = []
    if novo.get("interessado"):
        etapa(f"Incluindo o interessado: {novo['interessado'][:40]}")
        campo = await procurar(page, ["#txtInteressadoProcedimento", "input[id*='Interessado']"], 5)
        if campo:
            await campo.fill("")
            await campo.type(novo["interessado"][:60], delay=60)
            await asyncio.sleep(2.5)
            opcao, motivo = await sugestao_do_interessado(page, novo["interessado"])
            if opcao:
                await clicar(opcao)
                await asyncio.sleep(1)
            else:
                await campo.fill("")
                avisos.append(f"{motivo}: inclua-o no processo")
        else:
            avisos.append("não achei o campo de interessados: inclua-o no processo")
    if novo.get("assunto"):                      # tipo sem assunto sugerido: o SEI não salva sem ao menos um
        etapa(f"Classificando por assunto: {novo['assunto'][:40]}")
        lista = await procurar(page, ["#selAssuntos", "select[name='selAssuntos']"], 5)
        tem = lista and await sei_caixa.avaliar(lista, "(s, a) => [...s.options].some(o => o.text.includes(a))", novo["assunto"])
        if not tem:
            campo = await procurar(page, ["#txtAssunto", "input[name='txtAssunto']"], 5)
            if not campo:
                raise Parou("não achei o campo de classificação por assuntos")
            await campo.type(novo["assunto"][:60], delay=60)
            await asyncio.sleep(2.5)
            opcao = await procurar(page, ["#divInfraAjaxtxtAssunto li", "#divInfraAjaxtxtAssunto a",
                                          "div[id*='AjaxtxtAssunto'] li"], 6)
            if not opcao:
                raise Parou(f"o assunto \"{novo['assunto']}\" não aparece na tabela de assuntos do SEI")
            await clicar(opcao)
            await asyncio.sleep(1)
            if not lista or not await sei_caixa.avaliar(lista, "(s, a) => [...s.options].some(o => o.text.includes(a))", novo["assunto"]):
                raise Parou("escolhi o assunto, mas ele não entrou na lista do processo")
    await marcar_nivel(page, "Público")
    if novo.get("so_conferir"):                  # ensaio: preenche tudo, tira o print e não salva
        return {"ok": True, "acao": "iniciar", "numero": "", "tipo": tipo_usado, "avisos": avisos,
                "diagnostico": await diagnostico(page, "ensaio: parei antes de Salvar"),
                "mensagem": "Ensaio: formulário preenchido, nada foi salvo."}
    etapa("Salvando (o SEI gera o número do processo)")
    estado["alerta_doc"] = None
    salvar = await achar_em_quadros(page, ["#btnSalvar", "button:has-text('Salvar')", "input[value='Salvar']"])
    anexos.atualizar_recibo(arq_novo, novo)
    await salvar.click(timeout=10000)  # um só clique, mesmo se a navegação demorar
    await asyncio.sleep(4)
    if estado.get("alerta_doc"):
        raise Parou(f"o SEI não iniciou o processo: {estado['alerta_doc'][:150]}")
    etapa("Lendo o número do processo novo")
    numero = await numero_na_tela(page)
    if not numero or not NUM_PROCESSO.fullmatch(numero):
        raise Parou("salvei o cadastro, mas não consegui ler o número do processo na tela: confira no SEI "
                    "(o processo pode ter sido criado; não tente de novo antes de conferir)")
    await _conferir_raiz(_quadro(page, "ifrArvore"), numero)
    resultado = {"ok": True, "acao": "iniciar", "numero": numero, "tipo": tipo_usado, "avisos": avisos,
                 "mensagem": f"Processo {numero} iniciado ({tipo_usado})."}
    anexos.atualizar_recibo(arq_novo, novo, resultado=resultado)
    return resultado


# ------------------------------------------------------------ documento externo
async def campo_arquivo(page, espera=ESPERA):
    """O input de arquivo do SEI costuma ficar escondido: procura sem exigir que esteja visível."""
    fim = time.time() + espera
    while time.time() < fim:
        for f in page.frames:
            for sel in ("#filArquivo", "input[type='file']"):
                try:
                    loc = f.locator(sel).first
                    if await sei_caixa.contar_na_tela(loc):
                        return loc, f
                except Exception:
                    pass
        await asyncio.sleep(1)
    return None, None


async def nivel_do_externo(page, doc):
    """Só usa o nível exibido e confirmado para este arquivo."""
    from jasei import anexos
    nivel = doc.get("nivel")
    if nivel not in anexos.NIVEIS:
        raise Parou("falta confirmar o nível de acesso do anexo")
    etapa(f"Nível de acesso: {nivel}")
    await marcar_nivel(page, nivel)


async def _conferir_raiz(arvore, numero):
    if not arvore:
        raise Parou("a árvore do processo não apareceu")
    raiz = arvore.locator("#topmenu > a.infraArvoreNo > span")
    if await sei_caixa.contar_na_tela(raiz) != 1 or (await raiz.inner_text()).strip() != numero:
        raise Parou(f"a árvore não confirma o processo {numero}")


async def _arvore_externos(page, estado, numero):
    await voltar_controle(page, estado)
    arvore = await abrir_processo(page, numero, estado)
    await _conferir_raiz(arvore, numero)
    if estado.get("pastas_fechadas"):
        raise Parou("não li todas as pastas da árvore")
    raiz, docs = await sei_caixa.listar_documentos(arvore, numero)
    if not raiz:
        raise Parou("não identifiquei a raiz do processo")
    return raiz, {d["id"]: d for d in docs}


def _confirmar_externo(antes, depois, tipo, nome):
    from jasei import anexos
    raiz, antigos = antes
    outra_raiz, atuais = depois
    novos = set(atuais) - set(antigos)
    if raiz != outra_raiz or len(novos) != 1 or not antigos.keys() <= atuais.keys():
        raise Parou("a árvore não identifica um único anexo novo")
    ident, = novos
    d = atuais[ident]
    numero = sei_caixa.numero_sei(d["texto"])
    titulo = re.sub(r"\s*\(\d+\)\s*$", "", d["texto"])
    if (not numero or d.get("riscado") or anexos.normalizar(titulo) != anexos.normalizar(f"{tipo} {nome}")
            or any(sei_caixa.numero_sei(x["texto"]) == numero for x in antigos.values())):
        raise Parou("o identificador ou o título do novo anexo não confere com o pedido")
    return numero, ident


async def incluir_externo(page, estado, numero, doc, tipos_vistos, *, registrar=None):
    from jasei import anexos
    arq = Path(doc["caminho"])
    if not arq.exists():
        raise Parou(f"o arquivo {arq.name} não está mais na pasta")
    antes = await _arvore_externos(page, estado, numero)
    etapa(f"{arq.name}: Incluir Documento → Externo")
    botao = await achar_em_quadros(page, ['a:has(img[title*="Incluir Documento"])', 'a[title*="Incluir Documento"]',
                                          'img[title*="Incluir Documento"]'])
    await clicar(botao)
    filtro = await procurar(page, ["#txtFiltro", "input[id*='Filtro']"], ESPERA)
    if filtro:
        await filtro.fill("Externo")
        await asyncio.sleep(1.5)
    link = await procurar(page, ["a:text-is('Externo')", "a:has-text('Externo')"], ESPERA)
    if not link:
        raise Parou("a opção \"Externo\" não aparece na lista de tipos de documento")
    await clicar(link)
    serie = await achar_em_quadros(page, ["#selSerie", "select[name='selSerie']"])
    opcoes = [o for o in await sei_caixa.avaliar(serie, "s => [...s.options].map(o => o.text.trim())") if o]
    if not tipos_vistos:
        tipos_vistos.extend(opcoes)
        gravar_lista(ARQ_TIPOS_EXTERNO, opcoes)
    tipo = next((t for t in opcoes if anexos.normalizar(t) == anexos.normalizar(doc.get("tipo_sei"))), None)
    if not tipo:
        raise Parou(f"o tipo confirmado para {arq.name} não consta na lista do SEI. Corrija a classificação")
    await serie.select_option(label=tipo)
    await asyncio.sleep(1)
    data = await procurar(page, ["#txtDataElaboracao", "input[name='txtDataElaboracao']"], 5)
    if data:
        await data.fill(doc.get("data") or datetime.now().strftime("%d/%m/%Y"))
    # o complemento do nome vai em "Nome na Árvore"; "Número" só se o cadastro não tiver esse campo
    nome = await procurar(page, ["#txtNomeArvore", "input[id*='NomeArvore']", "#txtNumero", "input[name='txtNumero']"], 5)
    complemento = doc.get("nome_arvore") or ""
    if complemento:
        if not nome or len(complemento) > 50:
            raise Parou("não consigo preencher o nome confirmado para a árvore")
        await nome.fill(complemento)
    digitalizado = doc.get("formato") == "digitalizado"
    fmt = await procurar(page, ["#optDigitalizado" if digitalizado else "#optNato",
                                "label:has-text('Digitalizado')" if digitalizado else "label:has-text('Nato')"], 5)
    if fmt:
        await clicar(fmt)
        await asyncio.sleep(1)
    if digitalizado:
        conf = await procurar(page, ["#selTipoConferencia", "select[name='selTipoConferencia']"], 5)
        ops = await sei_caixa.avaliar(conf, "s => [...s.options].map(o => o.text.trim())") if conf else []
        simples = [o for o in ops if anexos.normalizar(o) == "copia simples"]
        if len(simples) != 1:
            raise Parou("não encontrei uma única opção Cópia Simples no SEI")
        await conf.select_option(label=simples[0])
        await _conferir_selecao(conf, simples[0], "tipo de conferência Cópia Simples")
    await nivel_do_externo(page, doc)
    etapa(f"{arq.name}: enviando o arquivo ao SEI")
    entrada, quadro = await campo_arquivo(page)
    if not entrada:
        raise Parou("não achei o campo para escolher o arquivo")
    if registrar:
        anexos.conferir_arquivo(doc)
    await entrada.set_input_files(str(arq))
    fim = time.time() + 180                      # o SEI sobe o arquivo e lista na tabela de anexos
    subiu = False
    while time.time() < fim:
        await asyncio.sleep(2)
        if estado.get("alerta_doc"):
            raise Parou(f"o SEI recusou o arquivo {arq.name}: {estado['alerta_doc'][:150]}")
        try:
            if await sei_caixa.contar_na_tela(quadro.locator("table").get_by_text(arq.name, exact=True)) == 1:
                subiu = True
                break
        except Exception:
            pass
    if not subiu:
        raise Parou(f"o arquivo {arq.name} não apareceu na lista de anexos do SEI (envio lento ou recusado)")
    etapa(f"{arq.name}: confirmando os dados")
    estado["alerta_doc"] = None
    salvar = await achar_em_quadros(page, ["#btnSalvar", "button:has-text('Confirmar')", "input[value*='Confirmar']",
                                           "button:has-text('Salvar')"])
    if registrar:
        anexos.conferir_arquivo(doc)
        registrar()
    await salvar.click(timeout=10000)
    await asyncio.sleep(4)
    if estado.get("alerta_doc"):
        raise Parou(f"o SEI não incluiu {arq.name}: {estado['alerta_doc'][:150]}")
    depois = await _arvore_externos(page, estado, numero)
    numsei, ident = _confirmar_externo(antes, depois, tipo, complemento)
    return {"arquivo": arq.name, "ok": True, "tipo": tipo, "nivel": doc["nivel"], "processo": numero,
            "sha256": doc.get("sha256"), "numero_sei": numsei, "id_sei": ident}


async def incluir_externos(page, estado, numero, novo, arq_novo):
    from jasei import anexos

    try:
        if novo.get("numero") != numero:
            raise ValueError("O processo ou a unidade diverge do pedido.")
        anexos.conferir_envio(novo, sei_unidades.ativa())
        concluidos = anexos.comprovados(novo)
    except (OSError, KeyError, ValueError) as erro:
        return {"ok": False, "acao": "externo", "incerto": True, "mensagem": str(erro)}
    docs = [d for d in novo["classificacao"] if d["arquivo"] not in concluidos]
    feitos, tipos_vistos = [], []
    for i, doc in enumerate(docs, 1):
        print(f"[{i}/{len(docs)}] {doc.get('arquivo')}", flush=True)
        try:
            r = await incluir_externo(page, estado, numero, doc, tipos_vistos,
                                      registrar=lambda: anexos.atualizar_recibo(arq_novo, novo, doc=doc))
            anexos.atualizar_recibo(arq_novo, novo, doc=doc, resultado=r)
        except Exception as e:
            motivo = str(e) if isinstance(e, (Parou, ValueError)) else type(e).__name__
            if novo.get("pendente_sei"):
                motivo += ". Inclusão sem comprovante. Confira o documento no SEI antes de prosseguir"
            feitos.append({"arquivo": doc["arquivo"], "ok": False, "erro": motivo})
            break
        feitos.append(r)
    ok = [x for x in feitos if x.get("ok")]
    faltam = len(docs) - len(ok)
    erro = next((x["erro"] for x in feitos if not x.get("ok")), "")
    return {"ok": faltam == 0, "acao": "externo", "documentos": feitos, "incluidos": len(ok), "faltam": faltam,
            "incerto": bool(novo.get("pendente_sei")), "seguro_retomar": not novo.get("pendente_sei"),
            "mensagem": f"{len(ok)} de {len(docs)} {'documento incluído' if len(docs) == 1 else 'documentos incluídos'} no processo {numero}."
                        + (f" Parei em {feitos[-1]['arquivo']}: {erro}." if erro else "")}


SEM_ACESSO_SEI = re.compile(r"sigilos|acesso negado|n[ãa]o (possui|tem) (acesso|permiss)|sem (acesso|permiss)|restrit|credencial", re.I)
NAO_ACHADO_SEI = re.compile(r"n[ãa]o (foi )?encontrad|nenhum (registro|resultado|protocolo)|inexistente|inv[áa]lid", re.I)


async def localizar_no_sei(page, estado, numero):
    """Pesquisa Rápida do SEI com um número de processo ou de documento (só leitura: não abre nada além da
    árvore). Devolve o processo encontrado e, para documento, o nome dele na árvore; ou por que não achou."""
    estado["alerta_doc"] = None
    etapa("Voltando ao Controle de Processos")
    await voltar_controle(page, estado)
    if len(so_digitos(numero)) in (13, 14) and await sei_caixa.nao_visualizado_na_caixa(page, estado, numero):
        return {"ok": False, "acao": "localizar", "achou": False,
                "mensagem": "Esse processo ainda não foi visualizado. Para registrar o recebimento, "
                            "abra o cartão em /caixa e toque em Abrir e analisar."}
    campo = page.locator("#txtPesquisaRapida")
    if not await sei_caixa.contar_na_tela(campo):
        raise Parou("não achei o campo de Pesquisa Rápida no topo do SEI")
    etapa(f"Pesquisando {numero} na Pesquisa Rápida do SEI")
    await campo.fill(numero)
    await campo.press("Enter")
    try:
        await page.wait_for_load_state("load", timeout=30000)
    except Exception:
        pass
    processo, arvore = "", None
    fim = time.time() + 25
    while time.time() < fim and not processo:
        if estado.get("alerta_doc"):
            break
        arvore = next((f for f in page.frames if f.name == "ifrArvore"), None)
        if arvore:
            processo = await numero_na_tela(page, 3)
        else:
            await asyncio.sleep(1)
    if not processo:
        aviso = estado.get("alerta_doc") or ""
        try:
            tela = " ".join([await f.locator("body").inner_text(timeout=3000) for f in page.frames][:4])
        except Exception:
            tela = ""
        texto = f"{aviso} {tela}"
        situacao = "restrito" if SEM_ACESSO_SEI.search(texto) else "nao_encontrado"
        await voltar_controle(page, estado)
        return {"ok": True, "acao": "localizar", "achou": False, "situacao": situacao, "aviso_sei": aviso[:200],
                "mensagem": ("O SEI não deu acesso a esse número (sigiloso ou restrito a outra unidade)."
                             if situacao == "restrito" else "O SEI não encontrou nada com esse número.")
                            + (f" Aviso do SEI: {aviso[:150]}" if aviso else "")}
    documento = {}
    if so_digitos(numero) != so_digitos(processo):
        etapa(f"Processo {processo}: procurando o documento {numero} na árvore")
        try:
            nomes = await sei_caixa.avaliar(arvore, """() => [...document.querySelectorAll('a[id^="anchor"]')]
                .map(a => (a.innerText || a.textContent || '').trim())""")
        except Exception:
            nomes = []
        nome = next((x for x in nomes if re.search(rf"(?<!\d){numero}(?!\d)", x)), "")
        documento = {"numero_sei": numero, "nome": nome}
    return {"ok": True, "acao": "localizar", "achou": True, "processo": processo, "documento": documento,
            "mensagem": f"Encontrado no SEI: processo {processo}"
                        + (f", documento {documento.get('nome') or numero}" if documento else "") + "."}



# 2026-12-10 (dono autorizou uma vez): captura SÓ DE LEITURA das telas de marcador, anotação e atribuição.
# Não clica em Salvar, Adicionar, Excluir nem em nada de formulário: só no ícone da barra do processo.
TELAS_CAPTURA = {"marcador": "Gerenciar Marcador", "anotacao": "Anotações", "atribuir": "Atribuir Processo",
                 "relacionar": "Relacionamentos do Processo"}   # 17/12/2026: tela da juntada por relacionamento
# CAPTURA_SO=relacionar captura só essa tela (sem reabrir as outras).


async def _salvar_tela(page, pasta, nome):
    try:
        await page.screenshot(path=str(pasta / f"{nome}.png"), full_page=True)
    except Exception as e:
        print(f"      sem imagem de {nome}: {type(e).__name__}")
    for i, f in enumerate(page.frames):
        try:
            (pasta / f"{nome}_frame{i}_{f.name or 'raiz'}.html").write_text(await f.content(), encoding="utf-8")
        except Exception:
            pass


async def _relacionados_estrito(arvore):
    """Relacionamentos da árvore; falha de leitura PARA (não vira "nenhum"), para não repetir o clique."""
    if arvore is None:
        raise LeituraDistribuicaoInconclusiva("árvore do processo não carregou")
    if await sei_caixa.contar_na_tela(arvore.locator("#divRelacionados")) == 0:   # existe mesmo vazio (tela real)
        raise LeituraDistribuicaoInconclusiva("bloco de relacionados ausente na árvore")
    itens = await sei_caixa.avaliar(arvore, sei_caixa.JS_RELACIONADOS)
    lidos = sei_caixa.parse_relacionados_sei(itens)
    if len(lidos) != len({str((i or {}).get("processo") or "").strip() for i in itens or []}):
        raise LeituraDistribuicaoInconclusiva("relacionado com número ilegível na árvore")   # não descarta calado
    if len(lidos) != _total_anunciado(await sei_caixa.avaliar(arvore, JS_GRUPOS_RELACIONADOS)):
        raise LeituraDistribuicaoInconclusiva("a árvore anuncia mais relacionados do que os lidos")
    return {r["processo"] for r in lidos}


JS_GRUPOS_RELACIONADOS = "() => Array.from(document.querySelectorAll('#divRelacionadosParciais .ancoraRelacionadosParcial'), a => a.textContent)"


def _total_anunciado(rotulos):
    """Soma das quantidades dos grupos ("Regularização Fundiária (1)", tela real de 15/12)."""
    return sum(int(m.group(1)) for r in rotulos or [] if (m := re.search(r"\((\d+)\)\s*$", str(r).strip())))


def _consumir_aprovacao(caminho, origem, destino):
    """O ✅ do robô (jasei/juntada.py) vira um arquivo de uso único, assinado com a chave privada do robô, na pasta
    estado/_juntadas da unidade: confere tudo e só então apaga, ANTES de gravar no SEI."""
    import hmac
    from jasei.juntada_chave import assinar
    try:
        arq = Path(caminho).resolve()
        if arq.parent != sei_unidades.estado("_juntadas").resolve() or not re.fullmatch(r"aprovacao_[a-f0-9]{32}\.json", arq.name):
            return "aprovação fora da pasta do robô"
        aprov = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return "sem a aprovação do robô (✅ do administrador ou da chefia)"
    if not hmac.compare_digest(str(aprov.get("assinatura") or ""), assinar(aprov)):
        return "aprovação sem a assinatura do robô"
    if arq.name != f"aprovacao_{aprov.get('token')}.json":
        return "aprovação com token trocado"
    try:
        if datetime.fromisoformat(aprov["expira"]) < datetime.now():
            return "a aprovação expirou"
    except (KeyError, ValueError, TypeError):
        return "aprovação sem validade"
    usados = arq.parent / "consumidos.json"
    try:
        lista = json.loads(usados.read_text(encoding="utf-8")) if usados.exists() else {}
    except ValueError:
        return "registro de aprovações usadas ilegível: confira estado/_juntadas/consumidos.json"
    lista = {t: v for t, v in (lista if isinstance(lista, dict) else {}).items() if v >= datetime.now().isoformat()}
    if aprov["token"] in lista:
        return "esta aprovação já foi usada"
    if (so_digitos(aprov.get("origem")) != so_digitos(origem) or so_digitos(aprov.get("destino")) != so_digitos(destino)
            or aprov.get("unidade") != sei_unidades.ativa()):
        return "a aprovação não é deste relacionamento"
    try:
        temp = usados.with_suffix(".tmp")       # gravação atômica; só sai token já vencido
        temp.write_text(json.dumps({**lista, aprov["token"]: aprov["expira"]}), encoding="utf-8")
        os.replace(temp, usados)
        arq.unlink()
    except OSError:
        return "não consegui consumir a aprovação"
    return ""


async def relacionar_processos(page, estado, origem, destino, aprovacao=None):
    """17/12/2026 (dono): juntada por relacionamento. Na origem (processo da caixa, visualizado), Relacionamentos do
    Processo → Processo Destino → Pesquisar → Adicionar; tela real em diagnostico/captura_telas_20261217_114440.
    Só com a aprovação do robô (consumida antes). Só adiciona (nunca remove), não repete o que já existe (leitura
    estrita), e só clica em Adicionar depois de o SEI devolver ESTA pesquisa. Confirma relendo a árvore."""
    origem, destino = formatar_numero(origem), formatar_numero(destino)
    base = {"acao": "relacionar", "origem": origem, "destino": destino}
    if not re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", destino) or so_digitos(origem) == so_digitos(destino):
        return {**base, "ok": False, "mensagem": f"Número de processo destino inválido: {destino}. Nada foi gravado."}
    erro = _consumir_aprovacao(aprovacao, origem, destino)
    if erro:
        return {**base, "ok": False, "mensagem": f"Não relacionei: {erro}. Nada foi gravado."}
    estado["alerta_doc"] = None
    etapa(f"Abrindo {origem} e conferindo os relacionamentos")
    try:
        tela = await _abrir_tela(page, estado, origem, "relacionar")
        ja = await _relacionados_estrito(_quadro(page, "ifrArvore"))
    except (ProcessoForaDaDistribuicao, LeituraDistribuicaoInconclusiva, PlaywrightError, sei_caixa.TimeoutNavegador) as e:
        return {**base, "ok": False, "mensagem": f"Não conferi os relacionamentos de {origem}: {e}. Nada foi gravado."}
    if destino in ja:
        return {**base, "ok": True, "ja_existia": True,
                "mensagem": f"{origem} já estava relacionado a {destino}. Nada foi gravado."}
    try:                                         # o formulário é da origem validada (id_procedimento igual ao da raiz)
        raiz = await _quadro(page, "ifrArvore").locator(
            "#topmenu a[id^='anchor'][href*='id_procedimento=']").first.get_attribute("href")   # o 1º anchor é o ícone
        acao_form = await tela.locator("#frmProcedimentoListarRelacionamentos").get_attribute("action")
        id_raiz = re.search(r"id_procedimento=(\d+)", raiz or "")
        id_form = re.search(r"id_procedimento=(\d+)", acao_form or "")
    except (PlaywrightError, AttributeError):
        id_raiz = id_form = None
    if not id_raiz or not id_form or id_raiz.group(1) != id_form.group(1):
        return {**base, "ok": False, "mensagem": "A tela de relacionamentos não confere com a árvore de "
                f"{origem}. Nada foi gravado."}
    etapa(f"Pesquisando o processo destino {destino}")
    await sei_caixa.avaliar(tela, """() => { for (const id of ['hdnIdProtocolo', 'txtIdentificacaoProtocolo'])
        document.getElementById(id).value = ''; }""")   # resultado de pesquisa anterior não vale
    await tela.locator("#txtProtocolo").fill(destino)
    await tela.locator("#btnPesquisar").click(timeout=8000)
    tipo = ""
    for _ in range(30):
        await asyncio.sleep(0.5)
        if estado.get("alerta_doc"):
            break
        devolvido = await sei_caixa.avaliar(tela, """() => ({id: document.getElementById('hdnIdProtocolo').value,
            num: document.getElementById('txtProtocolo').value, tipo: document.getElementById('txtIdentificacaoProtocolo').value,
            botao: getComputedStyle(document.getElementById('sbmAdicionar')).visibility})""")
        if (devolvido["id"] and devolvido["tipo"].strip() and devolvido["botao"] == "visible"
                and so_digitos(devolvido["num"]) == so_digitos(destino)):
            tipo = devolvido["tipo"].strip()
            break
    if not tipo:
        aviso = estado.get("alerta_doc")
        return {**base, "ok": False, "mensagem": f"O SEI não confirmou o processo destino {destino}"
                + (f" ({aviso})" if aviso else " (não existe ou o login não tem acesso)") + ". Nada foi gravado."}
    etapa(f"Adicionando o relacionamento com {destino} ({tipo})")
    estado["gravando"] = True
    await tela.locator("#sbmAdicionar").click(timeout=8000)
    await asyncio.sleep(3)
    if estado.get("alerta_doc"):
        return {**base, "ok": False, "tipo_destino": tipo, "incerto": True,
                "mensagem": f"O SEI avisou ao adicionar: {estado['alerta_doc']}. Confira a árvore de {origem}."}
    etapa("Conferindo o relacionamento na árvore")
    try:
        await voltar_controle(page, estado)
        confirmado = destino in await _relacionados_estrito(await abrir_processo(page, origem, estado))
    except (LeituraDistribuicaoInconclusiva, PlaywrightError, sei_caixa.TimeoutNavegador):
        confirmado = False
    if not confirmado:
        return {**base, "ok": False, "tipo_destino": tipo, "incerto": True,
                "mensagem": f"Cliquei em Adicionar, mas não confirmei {destino} nos relacionados de {origem}. "
                            "Confira no SEI; se repetir, eu leio a árvore antes e não adiciono de novo."}
    return {**base, "ok": True, "tipo_destino": tipo,
            "mensagem": f"{origem} relacionado a {destino} ({tipo}). Confirmado na árvore."}


async def capturar_telas(page, estado, numeros):
    pasta = BASE / "diagnostico" / f"captura_telas_{datetime.now():%Y%m%d_%H%M%S}"
    pasta.mkdir(parents=True, exist_ok=True)
    feito = []
    for numero in numeros:
        etapa(f"Conferindo se {numero} já foi visualizado")
        await voltar_controle(page, estado)
        if await sei_caixa.nao_visualizado_na_caixa(page, estado, numero):
            feito.append(f"{numero}: não visualizado, não abri")
            continue
        so = os.environ.get("CAPTURA_SO")
        for chave, pedaco in TELAS_CAPTURA.items():
            if so and chave not in so.split(","):
                continue
            etapa(f"{numero}: abrindo a tela {chave} (só leitura)")
            await voltar_controle(page, estado)
            await abrir_processo(page, numero, estado)
            nome = f"{so_digitos(numero)}_{chave}"
            if chave == "marcador":
                await _salvar_tela(page, pasta, f"{so_digitos(numero)}_processo")
            vis = next((f for f in page.frames if f.name == "ifrConteudoVisualizacao"), None)
            titulos = []
            if vis:
                try:
                    titulos = await sei_caixa.avaliar(vis, """() => [...document.querySelectorAll('a img[title], a[title]')]
                        .map(e => e.getAttribute('title'))""")
                except Exception:
                    pass
            alvo = [t for t in titulos if t == pedaco]
            if not vis or len(set(alvo)) != 1:
                feito.append(f"{numero} {chave}: ícone não identificado ({sorted(set(alvo))[:4]})")
                (pasta / f"{nome}_titulos.txt").write_text("\n".join(t or "" for t in titulos), encoding="utf-8")
                continue
            titulo = alvo[0]
            el = vis.locator(f'a:has(img[title={json.dumps(titulo, ensure_ascii=False)}])')
            quantidade = await sei_caixa.contar_na_tela(el)
            if quantidade != 1:
                feito.append(f"{numero} {chave}: {quantidade} links com o ícone, não cliquei")
                continue
            await el.click(timeout=8000)
            await asyncio.sleep(4)
            await _salvar_tela(page, pasta, nome)
            feito.append(f"{numero} {chave}: capturada ({titulo})")
            if chave == "marcador" and os.environ.get("CAPTURA_ADICIONAR") == "1":
                tela = next((f for f in page.frames if f.name == "ifrVisualizacao"), None)
                bot = tela.locator("#btnAdicionar") if tela else None
                if bot is None or await sei_caixa.contar_na_tela(bot) != 1:
                    feito.append(f"{numero} marcador_adicionar: botão Adicionar não achado, não cliquei")
                    continue
                await bot.click(timeout=8000)          # só abre o formulário de inclusão; Salvar nunca é clicado
                await asyncio.sleep(4)
                await _salvar_tela(page, pasta, f"{so_digitos(numero)}_marcador_adicionar")
                feito.append(f"{numero} marcador_adicionar: capturada")
    return {"ok": True, "acao": "capturar-telas", "pasta": str(pasta), "itens": feito,
            "mensagem": f"Telas salvas em {pasta} ({len(feito)} registro(s)). Nada foi gravado no SEI."}



# 2026-12-10 (dono): marcador, anotação e atribuição na GERCON, presos às telas reais capturadas em 10/12
# (diagnostico/captura_telas_20261210_164740). Só grava em campo vazio; confirma relendo.
ICONE = {"marcador": "Gerenciar Marcador", "anotacao": "Anotações", "atribuir": "Atribuir Processo",
         "relacionar": "Relacionamentos do Processo"}
FORM = {"marcador": "#frmGerenciarMarcador, #frmAndamentoMarcadorCadastro", "anotacao": "#frmAnotacaoCadastro", "atribuir": "#frmAtividadeAtribuir",
        "relacionar": "#frmProcedimentoListarRelacionamentos"}


class LeituraDistribuicaoInconclusiva(RuntimeError):
    pass


class ProcessoForaDaDistribuicao(RuntimeError):
    pass


class AcessoDistribuicaoRevogado(RuntimeError):
    pass


def _quadro(page, nome):
    return next((f for f in page.frames if f.name == nome), None)


async def _abrir_alvo_distribuicao(page, estado, numero):
    await voltar_controle(page, estado)
    encontrados = []
    for tabela in ("Recebidos", "Gerados"):
        itens = await sei_caixa.listar_com_nova_tentativa(page, estado, tabela, exigir_tabela=True)
        encontrados.extend(it for it in itens if so_digitos(it["numero"]) == so_digitos(numero))
    if not encontrados:
        raise ProcessoForaDaDistribuicao("processo ausente de Recebidos e Gerados")
    if any(it.get("nao_visualizado") is True for it in encontrados):
        raise ProcessoForaDaDistribuicao("não visualizado")
    if len(encontrados) != 1 or encontrados[0].get("nao_visualizado") is not False:
        raise LeituraDistribuicaoInconclusiva("visualização do processo não confirmada")
    arvore = await abrir_processo(page, numero, estado)
    raiz = arvore.locator("#topmenu > a.infraArvoreNo > span")
    if await sei_caixa.contar_na_tela(raiz) != 1 or (await raiz.inner_text()).strip() != numero:
        raise LeituraDistribuicaoInconclusiva(f"a árvore aberta não confirma o processo {numero}")


async def _abrir_tela(page, estado, numero, chave):
    """Abre a tela pelo ícone da barra e devolve o quadro com o formulário."""
    await _abrir_alvo_distribuicao(page, estado, numero)
    barra = _quadro(page, "ifrConteudoVisualizacao")
    link = barra.locator(f'a:has(img[title={json.dumps(ICONE[chave], ensure_ascii=False)}])') if barra else None
    if link is None or await sei_caixa.contar_na_tela(link) != 1:
        raise LeituraDistribuicaoInconclusiva(f"ícone {ICONE[chave]} não encontrado (ou repetido)")
    await link.click(timeout=8000)
    for _ in range(40):
        await asyncio.sleep(0.5)
        tela = _quadro(page, "ifrVisualizacao")
        try:
            if tela and await sei_caixa.contar_na_tela(tela.locator(FORM[chave])) == 1:
                await asyncio.sleep(1)
                if estado.get("alerta_doc"):
                    raise RuntimeError(f"o SEI avisou: {estado['alerta_doc']}")
                return tela
        except RuntimeError:
            raise
        except Exception:
            pass
    raise LeituraDistribuicaoInconclusiva(f"a tela {chave} não carregou")


async def _ler_marcadores(tela):
    inclusao = await sei_caixa.contar_na_tela(tela.locator("#frmAndamentoMarcadorCadastro #hdnIdMarcador"))
    if inclusao == 1 and await sei_caixa.contar_na_tela(tela.locator("#frmGerenciarMarcador")) == 0:
        return []          # sem marcador nenhum, o SEI abre direto o formulário de inclusão
    tabela = tela.locator("#frmGerenciarMarcador #tblMarcadores")
    legenda = tabela.locator("caption")
    if not inclusao and await sei_caixa.contar_na_tela(legenda) == 1:
        total = re.fullmatch(r"Marcadores \((\d+) registros?\):?", (await legenda.inner_text()).strip())
        nomes = await asyncio.wait_for(tabela.locator("input.infraCheckboxInput[id^='chkInfraItem']").evaluate_all(
            "els => els.map(e => e.getAttribute('title'))"), sei_caixa.PRAZO_NAVEGADOR)
        if total and int(total[1]) == len(nomes) and all(n and n.strip() for n in nomes):
            return [n.strip() for n in nomes]
    raise LeituraDistribuicaoInconclusiva("não foi possível confirmar os marcadores do processo")


async def _ler_anotacao(tela):
    return (await tela.locator("#txaDescricao").input_value()).strip()


async def _ler_atribuicao(tela):
    sel = tela.locator("#selAtribuicao")
    v = await sel.input_value()
    rot = (await sel.locator("option:checked").inner_text()).strip() if v and v != "null" else ""
    opcoes = await asyncio.wait_for(sel.locator("option").evaluate_all(
        "os => os.map(o => [o.value, o.textContent.trim()])"), sei_caixa.PRAZO_NAVEGADOR)
    return ("" if v in ("", "null") else v), rot, opcoes


async def ler_estado(page, estado, numeros):
    saida = {}
    for numero in numeros:
        etapa(f"Lendo {numero}")
        try:
            r = {"marcadores": await _ler_marcadores(await _abrir_tela(page, estado, numero, "marcador")),
                 "anotacao": await _ler_anotacao(await _abrir_tela(page, estado, numero, "anotacao"))}
            v, rot, opcoes = await _ler_atribuicao(await _abrir_tela(page, estado, numero, "atribuir"))
            r["atribuido"] = rot
            saida.setdefault("_usuarios", opcoes)
            saida[numero] = r
        except ProcessoForaDaDistribuicao as e:
            saida[numero] = {"pulado": str(e)}
        except (SessaoPerdida, sei_caixa.ListaIncompleta):
            raise
        except Exception as e:
            saida[numero] = {"erro": str(e)[:200]}
    destino = sei_unidades.raiz() / "estado" / "_estado_sei_lido.json"
    gravar_atomico(destino, json.dumps(saida, ensure_ascii=False, indent=1))
    return {"ok": True, "acao": "ler-estado", "arquivo": str(destino),
            "mensagem": f"Lidos {len(numeros)} processo(s) em {destino}. Nada foi gravado no SEI."}


async def _gravar_marcador(page, estado, numero, nome):
    tela = await _abrir_tela(page, estado, numero, "marcador")
    if await _ler_marcadores(tela):
        return "já tinha marcador; nada feito"
    if await sei_caixa.contar_na_tela(tela.locator("#frmAndamentoMarcadorCadastro")) == 0:
        await tela.locator("#btnAdicionar").click(timeout=8000)
    for _ in range(40):
        await asyncio.sleep(0.5)
        tela = _quadro(page, "ifrVisualizacao")
        if tela and await sei_caixa.contar_na_tela(tela.locator("#frmAndamentoMarcadorCadastro")) == 1:
            break
    else:
        raise RuntimeError("o formulário de inclusão do marcador não abriu")
    await asyncio.sleep(1)
    await tela.locator("#selMarcador .dd-select").click(timeout=8000)
    op = tela.locator("#selMarcador a.dd-option").filter(
        has=tela.locator("label.dd-option-text", has_text=re.compile(rf"^\s*{re.escape(nome)}\s*$")))
    quantidade = await sei_caixa.contar_na_tela(op)
    if quantidade != 1:
        raise RuntimeError(f"marcador '{nome}' achado {quantidade} vez(es) na lista")
    esperado = await op.locator("input.dd-option-value").get_attribute("value")
    await op.click(timeout=8000)
    if await tela.locator("#hdnIdMarcador").input_value() != esperado:
        raise RuntimeError("a escolha do marcador não ficou registrada no formulário")
    _autorizar_distribuicao(estado, numero)
    estado["gravando"] = True
    await tela.locator("#sbmSalvar").click(timeout=8000)
    await asyncio.sleep(3)
    if nome not in await _ler_marcadores(await _abrir_tela(page, estado, numero, "marcador")):
        raise RuntimeError("salvei, mas a releitura não mostra o marcador")
    estado["gravando"] = False
    return f"marcador '{nome}' posto"


async def _gravar_anotacao(page, estado, numero, texto, anotacao_de=None):
    tela = await _abrir_tela(page, estado, numero, "anotacao")
    atual = await _ler_anotacao(tela)
    if anotacao_de is not None and atual.split() != anotacao_de.split():
        return "anotação atual difere da esperada; nada feito"
    if anotacao_de is None and atual:
        return "já tinha anotação; nada feito"
    await tela.locator("#txaDescricao").fill(texto)
    if await tela.locator("#chkSinPrioridade").is_checked():
        raise RuntimeError("a prioridade veio marcada")
    _autorizar_distribuicao(estado, numero)
    estado["gravando"] = True
    await tela.locator("button[name='sbmRegistrarAnotacao']").click(timeout=8000)
    await asyncio.sleep(3)
    if await _ler_anotacao(await _abrir_tela(page, estado, numero, "anotacao")) != texto:
        raise RuntimeError("salvei, mas a releitura não mostra a anotação")
    estado["gravando"] = False
    return "anotação gravada"


def _responsavel_na_linha(txt, sigla):
    linhas = [linha.strip() for linha in txt.splitlines() if linha.strip()]
    linha_unidade = rf"{re.escape(sigla)}(?: \(atribuído para (m[0-9]+)\))?"
    if len(linhas) == 1:
        m = re.fullmatch(r"Processo aberto somente na unidade " + linha_unidade + r"\.", linhas[0])
        if m:
            return m[1] or ""
    elif linhas and linhas[0] == "Processo aberto nas unidades:":
        da_unidade = [linha for linha in linhas[1:] if linha.split(maxsplit=1)[0] == sigla]
        if len(da_unidade) == 1 and (m := re.fullmatch(linha_unidade, da_unidade[0])):
            return m[1] or ""
    raise LeituraDistribuicaoInconclusiva(f"não foi possível confirmar o responsável na {sigla}")


async def _atribuido_na_unidade(page, estado, numero, sigla):
    """Matrícula do responsável na unidade, pela linha 'Processo aberto...'."""
    await _abrir_alvo_distribuicao(page, estado, numero)
    for _ in range(20):
        await asyncio.sleep(0.5)
        tela = _quadro(page, "ifrVisualizacao")
        info = tela.locator("#divArvoreInformacao") if tela else None
        if info is not None and await sei_caixa.contar_na_tela(info) == 1:
            return _responsavel_na_linha(await info.inner_text(), sigla)
    raise LeituraDistribuicaoInconclusiva("não achei a linha 'Processo aberto' do processo")


def _opcao_da_matricula(opcoes, matricula):
    if not re.fullmatch(r"m[0-9]+", matricula):
        raise RuntimeError("matrícula inválida")
    candidatas = [(valor, rotulo) for valor, rotulo in opcoes if rotulo.startswith(f"{matricula} - ")]
    if len(candidatas) != 1 or candidatas[0][0] in ("", "null"):
        raise RuntimeError(f"matrícula {matricula} sem opção única na lista do SEI")
    return candidatas[0]


async def _gravar_atribuicao(page, estado, numero, matricula, trocar_de=None):
    sigla = "SEINFRA/" + sei_unidades.ativa()
    atual = await _atribuido_na_unidade(page, estado, numero, sigla)
    if trocar_de is not None and atual != trocar_de:
        return f"responsável atual: {atual or 'nenhum'} (esperava {trocar_de}); nada feito"
    if trocar_de is None and atual:
        return f"já atribuído a {atual}; nada feito"
    tela = await _abrir_tela(page, estado, numero, "atribuir")
    selecionado, rotulo_atual, opcoes = await _ler_atribuicao(tela)
    # O formulário do SEI não mostra o responsável atual (vem vazio): na troca, vale a conferência da tela do processo.
    if (selecionado or trocar_de is None) and (bool(selecionado) != bool(atual) or (
            atual and (selecionado, rotulo_atual) != _opcao_da_matricula(opcoes, atual))):
        return "responsável mudou na tela de atribuição; nada feito"
    valor, rotulo = _opcao_da_matricula(opcoes, matricula)
    await tela.locator("#selAtribuicao").select_option(value=valor)
    if (await _ler_atribuicao(tela))[:2] != (valor, rotulo):
        raise RuntimeError("a escolha do servidor não ficou registrada")
    _autorizar_distribuicao(estado, numero)
    estado["gravando"] = True
    await tela.locator("#sbmSalvar").click(timeout=8000)
    await asyncio.sleep(3)
    depois = await _atribuido_na_unidade(page, estado, numero, sigla)
    if depois != matricula:
        raise RuntimeError(f"salvei, mas a tela mostra atribuído para '{depois}'")
    estado["gravando"] = False
    return f"atribuído a {rotulo}"


async def ver_unidades(page, estado, numeros):
    saida = {}
    for numero in numeros:
        await voltar_controle(page, estado)
        await abrir_processo(page, numero, estado)
        await asyncio.sleep(2)
        tela = _quadro(page, "ifrVisualizacao")
        txt = await tela.locator("body").inner_text() if tela else ""
        saida[numero] = txt[txt.find("Processo aberto"):][:400]
    return {"ok": True, "acao": "ver-unidades", "itens": saida, "mensagem": "lido"}


async def _nota_revisao(page, estado, numero, nota):
    """Acrescenta a proposta aprovada só se a minuta ainda corresponder à prévia."""
    unidade = sei_unidades.perfis()[sei_unidades.ativa()]["sei"]
    destino, ref, proposta = re.fullmatch(PADRAO_NOTA, nota).groups()
    await _abrir_alvo_distribuicao(page, estado, numero)
    arvore = _quadro(page, "ifrArvore")
    raiz, docs = await sei_caixa.listar_documentos(arvore, numero)
    doc = docs[-1] if docs else {}
    if (not raiz or doc.get("sigla") != unidade or doc.get("situacao") != "normal" or doc.get("riscado")
            or doc.get("assinado_arvore") is not False or sei_caixa.numero_sei(doc["texto"]) != ref):
        return "último despacho mudou ou não foi confirmado"
    await abrir_documento(page, arvore, doc, estado)
    quadro = _quadro(page, "ifrVisualizacao")
    if not quadro:
        return "não foi possível conferir a minuta"
    from urllib.parse import parse_qs, urlsplit
    ids = parse_qs(urlsplit(quadro.url).query).get("id_documento")
    if ids != [str(doc["id"])]:
        return "documento não confirmado"
    texto = " ".join((await quadro.locator("body").inner_text()).split())
    trecho = re.escape(destino + ", " + proposta.removesuffix("…"))
    if not re.search(r"DESPACHO N[º°] [0-9./]+ (?:À|Ao) " + trecho, texto) or "[DONO]" in texto:
        return "a proposta não confere com a minuta"
    tela = await _abrir_tela(page, estado, numero, "anotacao")
    campo = tela.locator("#txaDescricao")
    antes = await campo.input_value()
    if nota.splitlines()[0] in antes:
        return "já havia nota para esse despacho"
    novo = (antes + "\n\n" if antes else "") + nota
    limite = await sei_caixa.avaliar(campo, "x => x.maxLength")
    if limite >= 0 and len(novo.encode("utf-16-le")) // 2 > limite:
        return "sem espaço para a nota"
    prioridade = await tela.locator("#chkSinPrioridade").is_checked()
    await campo.fill(novo)
    if await campo.input_value() != novo or await tela.locator("#chkSinPrioridade").is_checked() != prioridade:
        return "não foi possível preservar o conteúdo da anotação"
    await _conferir_raiz(_quadro(page, "ifrArvore"), numero)
    if await sei_caixa.detectar_unidade(page) != unidade:
        raise LeituraDistribuicaoInconclusiva("unidade mudou")
    _autorizar_distribuicao(estado, numero)
    estado["gravando"] = True
    await tela.locator("button[name='sbmRegistrarAnotacao']").click(timeout=8000)
    await asyncio.sleep(3)
    tela = await _abrir_tela(page, estado, numero, "anotacao")
    if (await _ler_anotacao(tela) != novo.strip()
            or await tela.locator("#chkSinPrioridade").is_checked() != prioridade):
        raise RuntimeError("gravação não confirmada na releitura")
    estado["gravando"] = False
    return "anotação gravada e conferida"


PADRAO_NOTA = (r"Revisão com a chefia • ([A-Z0-9]+/[A-Z0-9]+) • SEI (\d{7,9})\n"
               r"Proposta para avaliação — (.{1,320})")


_CONDICOES_DISTRIBUICAO = {"trocar_de": "matricula", "anotacao_de": "anotacao"}


def _validar_plano_distribuicao(plano, *, admin=False):
    if not isinstance(plano, list) or not plano:
        raise ValueError("O plano deve conter uma lista de itens.")
    if any(isinstance(i, dict) and "nota_revisao" in i for i in plano):
        if not admin or len(plano) > 5 or not all(
                isinstance(i, dict) and set(i) == {"numero", "nota_revisao"}
                and isinstance(i["numero"], str) and re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", i["numero"])
                and isinstance(i["nota_revisao"], str) and re.fullmatch(PADRAO_NOTA, i["nota_revisao"])
                for i in plano):
            raise ValueError("Lote de revisão inválido ou sem permissão.")
        return
    acoes = {"marcador", "matricula", "anotacao"}
    campos = {"numero", "responsavel_nota", "base_sugestao"} | acoes | _CONDICOES_DISTRIBUICAO.keys()
    for i, item in enumerate(plano, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Item {i}: esperado um objeto.")
        numero = item.get("numero")
        nome = f"Item {i} ({numero})"
        if item.keys() & {"valor", "rotulo"}:
            raise ValueError(f"{nome}: migre a atribuição de 'valor' e 'rotulo' para 'matricula'.")
        if not isinstance(numero, str) or not re.fullmatch(r"\d{13,14}|\d{2}\.\d{1,2}\.\d{9}-\d", numero):
            raise ValueError(f"{nome}: número de processo inválido.")
        if item.keys() - campos or not item.keys() & acoes:
            raise ValueError(f"{nome}: campos desconhecidos ou nenhuma ação.")
        for chave in item.keys() & (acoes | {"responsavel_nota"} | _CONDICOES_DISTRIBUICAO.keys()):
            valor = item[chave]
            if not isinstance(valor, str) or not valor.strip():
                raise ValueError(f"{nome}: campo '{chave}' vazio ou inválido.")
            if chave in ("matricula", "responsavel_nota", "trocar_de") and not re.fullmatch(r"m[0-9]+", valor):
                raise ValueError(f"{nome}: matrícula inválida em '{chave}'.")
        for condicao, acao in _CONDICOES_DISTRIBUICAO.items():
            if condicao in item:
                if not admin or "base_sugestao" in item:
                    raise ValueError(f"{nome}: '{condicao}' é reservado ao plano manual do administrador.")
                if acao not in item:
                    raise ValueError(f"{nome}: '{condicao}' exige '{acao}'.")
        if "responsavel_nota" in item and "anotacao" not in item:
            raise ValueError(f"{nome}: 'responsavel_nota' exige 'anotacao'.")
        if "base_sugestao" in item:
            base = item["base_sugestao"]
            obrigatorios = {"marcadores", "sugestao", "classificacao"}
            if (not isinstance(base, dict) or not obrigatorios <= base.keys()
                    or base.keys() - obrigatorios - {"processos_aprendizado"}
                    or not isinstance(base["marcadores"], list)
                    or not all(isinstance(m, str) and m.strip() for m in base["marcadores"])
                    or not all(isinstance(base[k], str) for k in ("sugestao", "classificacao"))):
                raise ValueError(f"{nome}: base da sugestão inválida.")
            exemplos = base.get("processos_aprendizado", [])
            if (not isinstance(exemplos, list)
                    or not all(isinstance(n, str) and re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", n) for n in exemplos)):
                raise ValueError(f"{nome}: processos usados na sugestão inválidos.")


def _autorizar_distribuicao(estado, numero):
    autorizar = estado.get("autorizar_distribuicao")
    if autorizar is not None and not autorizar(numero):
        raise AcessoDistribuicaoRevogado("O acesso ou a permissão de chefia mudou durante a execução.")


async def aplicar_lote(page, estado, plano, *, relatar=None):
    feito = []

    def resultado(ok, mensagem):
        return {"ok": ok, "acao": "aplicar-lote", "itens": feito, "mensagem": mensagem}

    try:
        _validar_plano_distribuicao(plano, admin=estado.get("distribuicao_admin") is True)
    except ValueError as e:
        return resultado(False, str(e))
    if not callable(estado.get("autorizar_distribuicao")):
        return resultado(False, "A distribuição exige confirmação da chefia pelo robô.")

    sigla = "SEINFRA/" + sei_unidades.ativa()
    for i, item in enumerate(plano, 1):
        numero = formatar_numero(item["numero"])
        r = {"numero": numero}
        feito.append(r)
        chave = "conferência"
        try:
            _autorizar_distribuicao(estado, numero)
            print(f"[{i}/{len(plano)}] {numero}", flush=True)
            if "nota_revisao" in item:
                chave = "anotacao"
                if relatar:
                    relatar(resultado(False, f"Conferindo nota em {numero}."))
                r[chave] = await _nota_revisao(page, estado, numero, item["nota_revisao"])
                if relatar:
                    relatar(resultado(False, f"Nota conferida em {numero}."))
                continue
            base = item.get("base_sugestao")
            validar_sugestao = estado.get("validar_sugestao")
            marcadores = await _ler_marcadores(await _abrir_tela(page, estado, numero, "marcador"))
            responsavel = await _atribuido_na_unidade(page, estado, numero, sigla)
            if base is not None and (sorted(marcadores) != sorted(base["marcadores"])
                                     or (item.get("matricula") and responsavel)):
                r["pulado"] = "marcador ou responsável mudou no SEI; revise a sugestão"
                continue
            for chave, fn, valor in (("marcador", _gravar_marcador, item.get("marcador")),
                                     ("atribuir", _gravar_atribuicao, item.get("matricula")),
                                     ("anotacao", _gravar_anotacao, item.get("anotacao"))):
                if not valor:
                    continue
                _autorizar_distribuicao(estado, numero)
                if base is not None and validar_sugestao and not validar_sugestao(item):
                    r["pulado"] = "os dados da sugestão mudaram; revise a sugestão"
                    break
                etapa(f"{numero}: {chave}")
                if relatar:
                    relatar(resultado(False, f"Execução interrompida durante {chave} em {numero}."))
                if chave == "marcador" and marcadores:
                    r[chave] = "já tinha marcador; nada feito"
                elif chave == "atribuir" and responsavel and "trocar_de" not in item:
                    r[chave] = f"já atribuído a {responsavel}; nada feito"
                elif chave == "atribuir" and base is not None:
                    esperados = [item["marcador"]] if item.get("marcador") else base["marcadores"]
                    atuais = await _ler_marcadores(await _abrir_tela(page, estado, numero, "marcador"))
                    if sorted(atuais) != sorted(esperados) or r.get("marcador", "").startswith("já tinha"):
                        r["pulado"] = "marcador mudou no SEI; revise a sugestão"
                        break
                elif (chave == "anotacao" and item.get("matricula") and not item.get("responsavel_nota")
                      and not r.get("atribuir", "").startswith("atribuído a")):
                    r[chave] = "atribuição não feita; nada feito"  # 11/12: a nota cita o novo responsável
                elif chave == "anotacao" and item.get("responsavel_nota"):
                    atual = await _atribuido_na_unidade(page, estado, numero, sigla)
                    if atual != item["responsavel_nota"]:
                        r[chave] = "responsável mudou; nada feito"
                if chave not in r:
                    condicao = {"atribuir": "trocar_de", "anotacao": "anotacao_de"}.get(chave)
                    kwargs = {condicao: item[condicao]} if condicao in item else {}
                    r[chave] = await fn(page, estado, numero, valor, **kwargs)
                if relatar:
                    relatar(resultado(False, f"Execução interrompida após {chave} em {numero}."))
        except AcessoDistribuicaoRevogado as e:
            if len(r) == 1:
                feito.pop()  # o processo atual pode ter gravações já confirmadas
            return resultado(False, str(e))
        except Exception as e:
            if estado.get("gravando"):
                r[chave] = "Resultado incerto. Confira no SEI antes de repetir."
                return {**resultado(False, f"Parei em {numero} ({chave}): {r[chave]}"), "incerto": True}
            if isinstance(e, ProcessoForaDaDistribuicao):
                r["pulado"] = str(e)
            elif isinstance(e, LeituraDistribuicaoInconclusiva):
                r["pulado"] = f"não confirmado: {e}"
            else:
                r[chave] = f"ERRO: {str(e)[:200]}"
                r["diagnostico"] = await diagnostico(page, repr(e))
                return resultado(False, f"Parei em {numero} ({chave}): {e}")
        if relatar:
            relatar(resultado(False, f"Execução interrompida após conferir {numero}."))
    return resultado(True, f"{len(feito)} processo(s) tratados.")


async def principal(args):
    destino = Path(args[2]) if len(args) == 3 and args[0] == "aplicar-lote" else RESULTADO
    if len(args) == 4 and args[0] in ("previa-assinatura", "assinar", "criar"):
        destino = Path(args[3])
    destino.parent.mkdir(parents=True, exist_ok=True)
    minimo = {"criar": 4, "previa-assinatura": 4, "assinar": 4, "entrar": 1, "tipos": 1, "iniciar": 2, "nome": 4, "localizar": 2, "tipos-doc": 2, "capturar-telas": 2, "ler-estado": 2, "aplicar-lote": 2, "ver-unidades": 2, "relacionar": 4}.get(args[0] if args else "", 3)
    if not args or args[0] not in ("criar", "enviar", "entrar", "assinar", "previa-assinatura", "iniciar", "externo", "nome", "tipos", "localizar",
                                   "tipos-doc", "editar", "capturar-telas", "ler-estado", "aplicar-lote", "ver-unidades", "relacionar") \
            or len(args) < minimo:
        print(__doc__)
        return 1
    quem = None
    if args[0] in ("previa-assinatura", "assinar", "criar") and len(args) != 4:
        return 1
    if args[0] == "assinar":
        try:
            quem = json.loads(sys.stdin.read()) if not sys.stdin.isatty() else None
        except ValueError:
            quem = None
        if isinstance(quem, dict) and quem.get("guardada"):
            from sei_credencial import ler
            from jasei import nucleo
            cred = ler() if quem.get("chat") == nucleo.CHAT_ID else None
            if not cred or cred.get("usuario") != quem.get("usuario") or (cred.get("orgao") or "SEINFRA") != quem.get("orgao"):
                quem = None
            else:
                quem["senha"] = cred.get("senha")
        if not isinstance(quem, dict) or not quem.get("confirmacao") or not quem.get("usuario") or not quem.get("senha"):
            gravar_atomico(destino, json.dumps({"ok": False, "acao": "assinar",
                                                 "mensagem": "Confira a confirmação, matrícula e senha."}), modo=0o600)
            return 1
    if not travar():
        print("OCUPADO: outra execução está usando o Chrome agora.")
        return 6
    destino.unlink(missing_ok=True)            # só depois da trava: quem saiu com 6 não pode apagar o resultado de quem roda
    acao = args[0]
    numero = formatar_numero(args[1]) if len(args) > 1 and acao != "iniciar" else ""
    if acao == "localizar":                      # número de processo ou de documento, como veio
        numero = formatar_numero(args[1]) if len(so_digitos(args[1])) in (13, 14) else so_digitos(args[1])
    estado = {"alerta": None, "alerta_doc": None, "pdfs": {}, "dl": {}, "cdp": None, "gerando_pdf": False}
    resultado = {"ok": False, "acao": acao}
    criacao = None
    if acao == "criar":
        try:
            from jasei import redacao, usuarios
            pedido = json.loads(sys.stdin.read()) if not sys.stdin.isatty() else {}
            chat = pedido.get("chat") if isinstance(pedido, dict) else None
            def conferir_criacao(minuta):
                if not chat or usuarios.nivel_de(chat) != "admin" or not usuarios.pode_ver_processo(chat, numero):
                    raise ValueError("Esta ação exige a confirmação do administrador.")
                redacao._conferir_evidencias(minuta)

            if not isinstance(pedido, dict):
                raise ValueError(MI.EXPIRADA)
            criacao = MI.Criacao(args[2], numero, pedido.get("token"), chat, verificar=conferir_criacao)
            conferir_criacao(criacao.minuta)
        except (OSError, ValueError) as e:
            resultado["mensagem"] = str(e)
            gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False), modo=0o600)
            return 1
    if acao == "aplicar-lote":
        try:
            plano = json.loads(Path(args[1]).read_text(encoding="utf-8"))
            chat = int(os.environ.get("SEI_DISTRIBUICAO_CHAT", "0"))
            from jasei import nucleo, usuarios
            from jasei.distribuicao import sugestao_vigente_no_disco

            estado["distribuicao_admin"] = bool(chat and chat == nucleo.CHAT_ID)
            _validar_plano_distribuicao(plano, admin=estado["distribuicao_admin"])
            if not chat:
                raise ValueError("A distribuição exige confirmação da chefia pelo robô.")
            revisao = "nota_revisao" in plano[0]
            estado["autorizar_distribuicao"] = lambda num: (
                (chat == nucleo.CHAT_ID if revisao else usuarios.pode_distribuir(chat, sei_unidades.ativa()))
                and usuarios.pode_ver_processo(chat, num))
            estado["validar_sugestao"] = lambda item: sugestao_vigente_no_disco(item, chat=chat)
        except (OSError, ValueError) as e:
            resultado.update(mensagem=str(e), itens=[])
            gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False))
            print(resultado["mensagem"])
            return 1
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP)
        except Exception:
            resultado["mensagem"] = "O navegador do SEI está fechado ou não responde (porta 9222)."
            gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False))
            return 4
        page = None
        sigla = os.environ.get("SEI_UNIDADE") or sei_unidades.PADRAO
        try:
            if acao == "entrar":
                resultado = await entrar(browser)
                gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False, indent=1))
                print(resultado.get("mensagem", ""))
                return 0
            page = await pagina_sei(browser)
            # 2026-12-03.4: troca sempre, inclusive para a GEREST (padrão): a varredura deixa o Chrome na última caixa
            # lida (em 01/12 ficou na DIRPPO e a AT 115/2026 parou sem o botão Incluir Documento)
            # 12/12 (dono): só executa a ação depois de confirmar a unidade.
            codigo = await sei_caixa.entrar_na_unidade(page, sigla)
            if codigo:
                motivo = (f"O login do Já SEI! não tem acesso à unidade {sigla} no SEI." if codigo == 7 else
                          f"Não consegui confirmar a unidade {sigla} no SEI. Tente de novo em alguns minutos.")
                resultado = {"ok": False, "acao": acao, "codigo": codigo, "mensagem": motivo + " Nada foi feito."}
                gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False, indent=1))
                print(resultado["mensagem"])
                return codigo

            def on_dialog(d):
                estado["alerta_doc"] = d.message
                print(f"      o SEI avisou: {d.message[:120]}")
                asyncio.ensure_future(d.dismiss())

            page.on("dialog", on_dialog)
            if acao == "criar":
                resultado = await criar_documento(page, estado, numero, criacao.minuta, criacao=criacao)
                criacao.concluir(resultado)
            elif acao == "previa-assinatura":
                resultado = await previa_assinatura(page, estado, numero, args[2])
            elif acao == "assinar":
                resultado = await assinar_documento(page, estado, numero, args[2], quem)
            elif acao == "nome":
                resultado = await alterar_nome(page, estado, numero, args[2], args[3])
            elif acao == "editar":
                trocas = json.loads(Path(args[3]).read_text(encoding="utf-8")) if len(args) > 3 else None
                resultado = await editar_documento(page, estado, numero, args[2], trocas)
            elif acao == "tipos":
                resultado = await ler_tipos_processo(page, estado)
            elif acao == "tipos-doc":
                resultado = await ler_tipos_documento(page, estado, numero)
            elif acao == "localizar":
                resultado = await localizar_no_sei(page, estado, numero)
            elif acao == "ler-estado":
                resultado = await ler_estado(page, estado, [formatar_numero(x) for x in Path(args[1]).read_text().split()])
            elif acao == "ver-unidades":
                resultado = await ver_unidades(page, estado, [formatar_numero(x) for x in args[1:]])
            elif acao == "aplicar-lote":
                def relatar(parcial):
                    gravar_atomico(destino, json.dumps(parcial, ensure_ascii=False, indent=1))

                resultado = await aplicar_lote(page, estado, plano,
                                                relatar=relatar if len(args) == 3 else None)
                if len(args) == 3:
                    relatar(resultado)
            elif acao == "relacionar":
                resultado = await relacionar_processos(page, estado, args[1], args[2], args[3])
            elif acao == "capturar-telas":
                resultado = await capturar_telas(page, estado, [formatar_numero(x) for x in args[1:]])
            elif acao == "iniciar":
                arq_novo = Path(args[1])
                resultado = await iniciar_processo(page, estado, json.loads(arq_novo.read_text(encoding="utf-8")),
                                                   arq_novo=arq_novo)
            elif acao == "externo":
                arq_novo = Path(args[2])
                resultado = await incluir_externos(page, estado, numero,
                                                   json.loads(arq_novo.read_text(encoding="utf-8")), arq_novo)
                if not resultado["ok"] and resultado.get("faltam"):
                    resultado["diagnostico"] = await diagnostico(page, resultado["mensagem"])
            else:
                resultado = await preparar_envio(page, estado, numero, args[2].strip().upper())
        except (Parou, SessaoPerdida) as e:
            resultado = {"ok": False, "acao": acao, "mensagem": f"Parei: {e}."}
            if page and acao != "assinar":           # na assinatura, o print poderia mostrar a tela da senha
                resultado["diagnostico"] = await diagnostico(page, str(e))
        except Exception as e:
            resultado = {"ok": False, "acao": acao, "mensagem": f"Erro inesperado: {type(e).__name__}"}
            if page and acao != "assinar":
                resultado["diagnostico"] = await diagnostico(page, repr(e))
        finally:
            if page and acao != "entrar" and not (acao == "enviar" and resultado.get("ok")):
                await sei_caixa.voltar_para_padrao(page, sigla)     # a troca vale para a sessão inteira do Chrome
            if quem:
                quem["senha"] = ""                  # não deixa a senha em memória além do necessário
    if estado.get("gravando") and not resultado.get("ok") and not resultado.get("incerto"):
        resultado.update(incerto=True, mensagem="Resultado incerto. Confira no SEI. " + resultado.get("mensagem", ""))
    if criacao and criacao.iniciada and not resultado.get("ok"):
        resultado.update(incerto=True, mensagem=MI.INCERTA + " " + resultado.get("mensagem", ""))
    if acao == "aplicar-lote" and len(args) == 3 and "itens" not in resultado and destino.is_file():
        resultado["itens"] = json.loads(destino.read_text(encoding="utf-8")).get("itens", [])
    gravar_atomico(destino, json.dumps(resultado, ensure_ascii=False, indent=1), modo=0o600)
    print(resultado.get("mensagem", ""))
    return 0 if resultado.get("ok") else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(principal(sys.argv[1:])))
