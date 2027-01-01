#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_caixa.py - Coleta SOMENTE LEITURA da caixa de processos do SEI.

Para cada processo da coluna "Recebidos" do Controle de Processos:
  - dados da lista: número, tipo, especificação, marcadores;
  - histórico completo de andamentos;
  - dias de tramitação, dias na unidade e quem enviou;
  - texto de todos os documentos que a unidade pode ver.

Como os documentos são lidos: o script usa o recurso do próprio SEI "Gerar
Arquivo PDF do Processo" (todos os documentos disponíveis), o mesmo que você
faz à mão, e divide o PDF pelos marcadores de cada documento. Documentos que o
SEI não inclui no PDF (em geral, de outra unidade e ainda não assinados) ficam
marcados como "fora do PDF". O PDF do processo só é gerado na PRIMEIRA coleta
de cada processo. Nas seguintes, se houve andamento, o script abre no navegador
(clicando na árvore) só os documentos que ainda não tem em cache: os novos, os
antes indisponíveis e os internos ainda sem assinatura, que podem ter mudado.
Se a geração do PDF falhar, o script lê documento por documento.

Saída em ~/sei_coleta/caixa/AAAA-MM-DD/:
  _indice.tsv                      uma linha por processo
  _novidades.txt                   o que entrou, mudou ou saiu desde a última coleta (a leve mescla no do dia)
  _movimentacoes.json              cada vez que a lista da caixa foi lida: hora, modo, novos, subiram, sairam
  <processo>/resumo.txt            dados principais
  <processo>/andamentos.txt        histórico completo
  <processo>/documentos/NNN_*.txt  um arquivo por documento, na ordem da árvore
  <processo>/para_analise.txt      versão enxuta para análise (índice com a linha de cada documento; curtos primeiro;
                                   corpo cortado em MAX_CHARS_DOC_ANALISE com a marca "[… continua em documentos/…]")
  <processo>/processo_completo.txt tudo junto
  <processo>/dados.json            dados estruturados

Usa o Chrome já aberto e logado (porta 9222). Não abre navegador e não monta
URLs. Só clica em: Controle de Processos, paginação da lista, Pesquisa Rápida,
itens da árvore, "Consultar Andamento", "histórico completo", "Gerar Arquivo
PDF do Processo" e o botão "Gerar" desse formulário.

ATENÇÃO: abrir um processo ainda não visualizado (em vermelho na lista) faz o
SEI registrar "Processo recebido na unidade" em seu nome. Veja ABRIR_NAO_VISUALIZADOS.

Uso:
  python sei_caixa.py                         coleta a caixa inteira
  python sei_caixa.py 25.18.000003980-3       coleta só os processos informados
  python sei_caixa.py --diagnostico 25.18.000003980-3
                                              mostra a árvore e se o botão de PDF foi
                                              encontrado, sem abrir nem gerar nada
  python sei_caixa.py --sem-pdf ...           lê documento por documento
  python sei_caixa.py --baixar-doc NUMERO ID[:NUMSEI] ...
                                              abre o processo e baixa só esses documentos
                                              (usado pelo sei_bot.py; salva em envios/)
  python sei_caixa.py --guardar-desenhos NUMERO ID ...   (DWG/DXF para a análise profunda: cache_anexos/)
  python sei_caixa.py --completa              confere a caixa toda: abre os que se mexeram na ordem (2026-11-26.13)
  python sei_caixa.py --completa --todos      abre todos os processos, inclusive os que não se mexeram
  python sei_caixa.py --leve                  conferência leve: lê só a lista da caixa e coleta os processos
                                              novos, os que subiram na lista e os que saíram desde a última
                                              conferência (usado pelo sei_bot.py, de 2 em 2 horas nos dias úteis)
  python sei_caixa.py --sem-limite            baixa anexos de qualquer tamanho (usado na madrugada)
  python sei_caixa.py --unidade GERCON --sem-trocar 23.18.000001744-2
                                              coleta para a pasta da unidade sem trocar a unidade no SEI
                                              (o perfil acessa o processo; teste de unidade sem caixa)
  python sei_caixa.py --ping                  só confere a sessão (usado pelo sei_bot.py):
                                              0 = ativa, 2 = caiu, 3 = sem aba do SEI, 4 = Chrome fechado,
                                              6 = outra execução em andamento, 7 = falha após reabrir a página inicial
  Na troca de unidade: 7 = unidade ausente da lista, 8 = falha técnica ao confirmar a unidade.

Pode rodar quantas vezes quiser (diariamente ou sob demanda): o script sempre lê o
histórico, e processos sem andamento desde a última coleta não baixam nada; a
coluna "Andamento" do _indice.tsv informa isso. Se a sessão cair, faça login e
rode de novo.
"""
from sei_arquivo import gravar_atomico, rodar_em_grupo
import asyncio
import logging
import os
import mimetypes
import functools
import hashlib
import io
import json
import re
import shutil
import socket
import subprocess
import sys
import time
import unicodedata
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import sei_unidades
from sei_texto import documento_editavel, documento_interno, slug  # noqa: E402
from sei_texto import so_digitos  # noqa: E402

from playwright import async_api
from playwright.async_api import async_playwright

TimeoutNavegador = getattr(async_api, "TimeoutError", asyncio.TimeoutError)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sei_classes import categoria as categoria_documento  # noqa: E402

try:
    import pymupdf as fitz           # PyMuPDF: texto melhor de desenhos e imagens das páginas
except ImportError:
    try:
        import pymupdf as fitz
    except ImportError:
        fitz = None
try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None
logging.getLogger("pypdf").setLevel(logging.ERROR)   # esconde avisos de fonte (não afetam a coleta)

# ------------------------------------------------------------------ CONFIGURAÇÃO
CDP = "http://127.0.0.1:9222"
BASE = Path.home() / "sei_coleta"
UNIDADE = ""                    # ex.: "SEINFRA/GEREST". Vazio = detectar pelo cabeçalho do SEI
_UNIDADE_ATUAL = ""             # preenchida na varredura (UNIDADE ou a detectada): documento dela nunca é "sem acesso"
INCLUIR_GERADOS = True          # também lê a coluna da direita (processos gerados na unidade)
ABRIR_NAO_VISUALIZADOS = False  # True = abre também os que estão em vermelho (ver aviso acima)
USAR_PDF_DO_PROCESSO = True     # False = sempre ler documento por documento
PASTA_PDF = Path.home() / "Downloads" / "sei_pdf"  # o script manda o Chrome salvar os PDFs aqui
PASTAS_DOWNLOAD = [PASTA_PDF]
TIMEOUT_PDF = 600               # segundos para o SEI gerar o PDF (processos grandes demoram)
MAX_MB_ANEXO = 150               # anexos maiores que isto não são baixados na leitura um a um
MAX_MB_MEMORIA = 80              # teto absoluto, mesmo com --sem-limite: o anexo fica inteiro na memória do Python
                                 # (até 2026-11-14.4 passava pelo Chrome em base64; um de centenas de MB travou o Pi em 27/10)
JANELA_DOC_SAIDA_DIAS = 60      # documento da GEREST que justifica a saída: até N dias antes dela
REDE_ESPERA_MAX_MIN = 30        # internet ou SEI fora no meio da varredura: espera voltar até N min e continua
                                # do mesmo processo; passou disso, interrompe (sem marcar todos como erro)
TENTATIVAS_SAIDA = 3            # se a consulta da saída falhar, tenta de novo nas próximas varreduras
MAX_MB_DOWNLOAD = 200           # limite para baixar um documento pedido pelo robô (--baixar-doc)
MAX_DOCS_NAVEGADOR = 30         # processo já coletado com mais documentos sem cache do que isto
                                # (ex.: cache_docs apagado) volta a usar o PDF do processo
MAX_DOCS_PARA_ANALISE = 10      # limite de documentos no para_analise.txt
MAX_CHARS_DOC_ANALISE = 20000   # corpo de cada documento no para_analise.txt (o resto fica em documentos/); o Read lê 2.000 linhas por vez
DIAS_PARADO = 30                # processo sem andamento há mais que isto é "parado"
VERIFICAR_PARADOS_A_CADA_DIAS = 3   # parados conferidos há menos que isto não são reabertos na varredura rápida
COMPLETA_A_CADA_DIAS = 7        # a cada N dias a varredura vira completa
RECONFERIR_ANTIGOS = 3          # teto adicional por completa, só entre os parados há mais de uma semana
RASCUNHO_RECENTE_DIAS = 3       # documento sem assinatura mais novo que isto é conferido em toda varredura
RELER_PENDENTES_HORAS = 168     # processo SEM andamento: documentos que não abriram são tentados de novo 1x por semana
# (com andamento, são tentados sempre; documento de outra unidade que é assinado gera o andamento "Assinado Documento")
MAX_PAGINAS_HISTORICO = 40      # páginas do histórico completo (100 andamentos cada)
PARAR_NO_CONHECIDO = True       # histórico: para de paginar ao achar os andamentos já coletados (do mais novo ao mais velho)
ANCORA_ANDAMENTOS = 3           # quantos andamentos mais recentes da coleta anterior formam o ponto de parada
PAUSA = 1.2                     # segundos entre cliques (não apresse o SEI)
MAX_MB_GUARDAR = 40             # anexos até este tamanho ficam guardados (cache_anexos/) para envio sem abrir o SEI
MAX_IMAGENS_PROFUNDA = 80       # 2026-11-12.13: na análise aprofundada, todas as folhas do desenho em PDF (teto de segurança; 2026-11-13: 30 → 80)
MAX_PAGINAS_IMAGEM = 8          # páginas de desenho/digitalizado salvas como imagem para o Claude Code olhar
                                # (2026-10-24.8: eram 4; processos antigos manuscritos precisam de mais páginas)
OCR_PAGINAS = 30                # 2026-11-09.5: páginas por documento lidas por OCR (só se o tesseract estiver instalado)
OCR_SEGUNDOS = 90               # ...e tempo máximo de OCR por documento (2,2 s/página a 200 dpi no Pi)
FORMATOS_IMAGEM = ("jpg", "png", "tif", "bmp", "gif", "webp")   # anexos que são foto/print: viram PNG para o Claude Code
TEXTO_MINIMO_PAGINA = 80        # menos caracteres por página que isto = digitalizado ou desenho
TIMEOUT_DOC = 45
TIMEOUT_DOC_RAPIDO = 12         # processo fora da unidade ou restrito: espera menos por documento
SEM_ACESSO_SEGUIDOS = 3         # tantos documentos seguidos sem acesso (e nenhum lido) = para de tentar
TENTATIVAS = 2
# ------------------------------------------------------------------------------

ALERTA_SESSAO = re.compile(r"hash|sess[aã]o|expirad|login|autentica|usu[aá]rio n[aã]o", re.I)
SEM_ACESSO = re.compile(
    r"n[aã]o (possui|tem) (acesso|permiss)|sem (acesso|permiss)|acesso negado|"
    r"n[aã]o (est[aá] )?dispon[ií]vel|n[aã]o encontrad|n[aã]o foi assinado", re.I)
LIDOS = ("pdf_processo", "html", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "imagem_ocr")
FRAMES_VIS = ("ifrConteudoVisualizacao", "ifrVisualizacao")


class SessaoPerdida(Exception):
    pass


class ListaIncompleta(RuntimeError):
    """A lista da caixa não foi lida inteira (paginador sumiu, página não trocou ou lista bem menor que a anterior)."""


def grande_demais(headers):
    """2026-11-14 (revisão): resposta acima de MAX_MB_MEMORIA pelo content-length não é lida (o corpo ficaria inteiro
    na memória do Python). Sem content-length, segue como antes; o caminho do anexo (buscar_arquivo) registra
    "arquivo grande: abrir no SEI"."""
    try:
        return int(headers.get("content-length") or 0) > MAX_MB_MEMORIA * 1_000_000
    except ValueError:
        return False




def formatar_numero(texto):
    """Aceita o número com ou sem pontuação: 25180000039803 -> 25.18.000003980-3 e
    2360000045571 -> 23.6.000004557-1 (segundo grupo com um dígito)."""
    d = so_digitos(texto)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:4]}.{d[4:13]}-{d[13]}"
    if len(d) == 13:
        return f"{d[:2]}.{d[2]}.{d[3:12]}-{d[12]}"
    return (texto or "").strip()




def achar_frame(page, nome):
    for f in page.frames:
        if f.name == nome:
            return f
    return None


async def clicar(loc, timeout=8000):
    """Clique normal; se o elemento não estiver visível (ex.: dentro de pasta fechada da árvore),
    aciona o próprio link via JavaScript, que abre o documento no mesmo quadro do SEI."""
    try:
        await loc.click(timeout=timeout)
    except Exception:
        await avaliar(loc, "e => e.click()")


def descendentes(f):
    saida = [f]
    for c in f.child_frames:
        saida += descendentes(c)
    return saida


def checar_sessao(page, estado):
    if estado["alerta"]:
        raise SessaoPerdida(f"O SEI exibiu um alerta: {estado['alerta'][:120]}")
    if "login.php" in page.url:
        raise SessaoPerdida("O SEI voltou para a tela de login.")


async def esperar_frame(page, nome, timeout=30):
    fim = time.time() + timeout
    while time.time() < fim:
        f = achar_frame(page, nome)
        if f and f.url not in ("", "about:blank"):
            return f
        await asyncio.sleep(0.5)
    return None


def nova_leitura(estado):
    """Começa a leitura de outro documento. O corpo de um PDF grande pode terminar de chegar depois que o robô já
    passou ao documento seguinte: sem esta marca, o seguinte ficava com o arquivo do anterior."""
    estado["leitura"] = estado.get("leitura", 0) + 1
    estado.setdefault("pdfs_vistos", set()).update(estado["pdfs"])   # o visualizador pode pedir de novo o PDF anterior
    estado["pdfs"].clear()


async def ao_responder(estado, r):
    """Guarda o PDF que o SEI devolve, só se ele for do documento (ou da geração de PDF) em curso quando a resposta
    COMEÇOU a chegar."""
    if "pdf" not in r.headers.get("content-type", "").lower():
        return
    leitura, gerando = estado.get("leitura", 0), estado["gerando_pdf"]
    if not gerando and grande_demais(r.headers):     # o PDF do processo (gerando) pode passar disso e segue como antes
        return
    try:
        corpo = await r.body()
    except Exception:
        return
    if gerando and estado["gerando_pdf"]:
        estado["pdf_processo"] = corpo
    elif (not gerando and not estado["gerando_pdf"] and leitura == estado.get("leitura", 0)
          and r.url not in estado.get("pdfs_vistos", ())):
        estado["pdfs"][r.url] = corpo


RE_ANEXO_SEI = re.compile(r"controlador\.php\?acao=documento_download_anexo")
PAGINA_NO_LUGAR_DO_PDF = "<html><body>PDF lido pelo robô</body></html>"   # curta: ler_documento a trata como vazia


async def ao_rotear_anexo(estado, route):
    """2026-11-14.5: o anexo em PDF que o SEI abre no quadro do documento não vai mais ao visualizador do Chrome (que
    chegou a 1,1 GB desenhando o PDF de 44 MB do 23.24.000040466-4). O Playwright busca o arquivo, o robô guarda os
    bytes como ao_responder guardava e o quadro recebe uma página mínima. Outros formatos seguem como antes."""
    if route.request.resource_type != "document":
        await route.continue_()
        return
    leitura, gerando = estado.get("leitura", 0), estado["gerando_pdf"]
    try:
        await _entregar_anexo(estado, route, leitura, gerando)
    except Exception:
        try:
            await route.abort()
        except Exception:
            pass


async def _entregar_anexo(estado, route, leitura, gerando):
    try:
        resp = await route.fetch()
    except Exception:
        await route.continue_()
        return
    try:
        if gerando or "pdf" not in resp.headers.get("content-type", "").lower():
            await route.fulfill(response=resp)
            return
        if not grande_demais(resp.headers):
            corpo = await resp.body()
            if (not estado["gerando_pdf"] and leitura == estado.get("leitura", 0)
                    and route.request.url not in estado.get("pdfs_vistos", ())):
                estado["pdfs"][route.request.url] = corpo
        await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=PAGINA_NO_LUGAR_DO_PDF)
    finally:
        try:
            await resp.dispose()
        except Exception:
            pass


def urls_vis(page):
    return tuple((achar_frame(page, n).url if achar_frame(page, n) else "") for n in FRAMES_VIS)


async def esperar_troca(page, antes, estado, timeout=TIMEOUT_DOC):
    """Espera o quadro de visualização (ou o quadro interno) carregar outro conteúdo."""
    fim = time.time() + timeout
    while time.time() < fim:
        checar_sessao(page, estado)
        if estado.get("alerta_doc"):          # o SEI avisou (sem acesso, restrito…): não adianta esperar
            return None
        atual = urls_vis(page)
        if any(a and a != "about:blank" and a != b for a, b in zip(atual, antes)):
            await asyncio.sleep(PAUSA)
            for n in FRAMES_VIS:
                f = achar_frame(page, n)
                if f:
                    try:
                        await f.wait_for_load_state("load", timeout=15000)
                    except Exception:
                        pass
            await asyncio.sleep(PAUSA)
            return achar_frame(page, FRAMES_VIS[0]) or achar_frame(page, FRAMES_VIS[1])
        await asyncio.sleep(0.5)
    return None


PRAZO_NAVEGADOR = 30            # segundos para um evaluate responder; passou disso, a aba está presa


async def avaliar(alvo, js, arg=None, t=None):
    """evaluate com prazo: aba presa não segura a varredura para sempre. O estouro vira o TimeoutError do Playwright
    ("Timeout ... exceeded"), que erro_de_conexao já trata como queda (recupera a aba e tenta o processo de novo)."""
    t = PRAZO_NAVEGADOR if t is None else t
    try:
        return await asyncio.wait_for(alvo.evaluate(js) if arg is None else alvo.evaluate(js, arg), t)
    except asyncio.TimeoutError:
        raise TimeoutNavegador(f"Timeout {int(t * 1000)}ms exceeded: o navegador não respondeu") from None


async def contar_na_tela(loc, t=None):
    """locator.count() com prazo: o count não tem timeout no Playwright e, com a aba presa, esperava para sempre
    (17/11/2026: fechar_avisos segurou a rápida das 15h por 1 h 26 min)."""
    t = PRAZO_NAVEGADOR if t is None else t
    try:
        return await asyncio.wait_for(loc.count(), t)
    except asyncio.TimeoutError:
        raise TimeoutNavegador(f"Timeout {int(t * 1000)}ms exceeded: o navegador não respondeu") from None


async def texto_do_frame(f):
    partes = []
    for fr in descendentes(f):
        try:
            t = await avaliar(fr, "document.body ? document.body.innerText : ''")
            if t and t.strip():
                partes.append(t.strip())
        except Exception:
            pass
    return "\n\n".join(partes)


class SemConexao(Exception):
    pass


SEI_HOST = "sei.goiania.go.gov.br"
URL_INICIAL = f"https://{SEI_HOST}"   # página inicial do SEI, sem parâmetros (com sessão ativa, cai na tela normal)
RECUPERAR_TELA_MIN = 5                # tela do SEI sem o menu: insiste por N min antes de interromper a varredura
RECUPERAR_PAUSA_S = 20                # pausa entre as tentativas


def rede_ok(timeout=8):
    """O computador do Já SEI! alcança o SEI (DNS e conexão)?"""
    try:
        socket.create_connection((SEI_HOST, 443), timeout=timeout).close()
        return True
    except OSError:
        return False


def erro_de_conexao(e):
    t = str(e)
    return (not rede_ok() or "Controle de Processos" in t or "net::ERR" in t
            or "Timeout" in t and "exceeded" in t
            or "Target crashed" in t or "has been closed" in t)   # aba morta: parar, não gravar processo vazio


async def recuperar_conexao(page, estado):
    """Internet ou SEI caiu: espera voltar (até REDE_ESPERA_MAX_MIN), recarrega a página atual e volta ao
    Controle de Processos. Levanta SemConexao se não voltar. Não monta URL: recarrega, volta e, por último, abre
    a página inicial (endereço fixo). Tela de login no caminho: SessaoPerdida, para o robô entrar de novo."""
    t0 = time.time()
    if not await asyncio.to_thread(rede_ok):
        print(f"      sem conexão com o SEI; esperando voltar (até {REDE_ESPERA_MAX_MIN} min)...", flush=True)
        while not await asyncio.to_thread(rede_ok):
            if time.time() - t0 > REDE_ESPERA_MAX_MIN * 60:
                raise SemConexao(f"sem conexão com o SEI há {REDE_ESPERA_MAX_MIN} min")
            await asyncio.sleep(30)
        print(f"      conexão de volta após {(time.time() - t0) / 60:.1f} min", flush=True)
    # 2026-11-11.1: antes eram 3 tentativas em menos de um minuto, só recarregando e voltando. Em 11/11 a aba ficou
    # numa tela do SEI sem o menu (página de erro passageira), a varredura completa parou no processo 199 de 401 e
    # a aba só saiu de lá quando o login automático a levou à página inicial. Agora insiste por RECUPERAR_TELA_MIN
    # e, da 3ª tentativa em diante, vai à página inicial do SEI (endereço fixo, o mesmo do login no sei_preparar).
    t1, tentativa = time.time(), 0
    while True:
        tentativa += 1
        try:
            if tentativa >= 3:
                await page.goto(URL_INICIAL, wait_until="load", timeout=60000)
            else:
                await page.reload(wait_until="load", timeout=60000)
        except Exception:
            pass
        if "login.php" in page.url:
            raise SessaoPerdida("O SEI voltou para a tela de login.")
        try:
            await voltar_controle(page, estado)
            if tentativa > 1:
                print(f"      o SEI voltou a mostrar a tela normal na {tentativa}ª tentativa", flush=True)
            return
        except SessaoPerdida:
            raise
        except Exception:
            if tentativa < 3:
                try:
                    await page.go_back(wait_until="load", timeout=30000)
                except Exception:
                    pass
        if time.time() - t1 > RECUPERAR_TELA_MIN * 60:
            break
        await asyncio.sleep(RECUPERAR_PAUSA_S)
    if time.time() - t0 > REDE_ESPERA_MAX_MIN * 60 or not rede_ok():
        raise SemConexao("o SEI não respondeu depois que a conexão voltou")
    raise SemConexao("não consegui voltar ao Controle de Processos depois da queda de conexão")


# 2026-11-18.1: nas completas de 17 e 18/11 a aba do SEI inchou (~800 MB -> 1,8 GB) ao longo das 5 h, o Pi encheu o
# swap, a aba parou de responder e a varredura caiu (171/404 e 240/407). O sei_chrome_teto não age durante a
# varredura (espera a trava que ela segura) e recarregar a página mantém o mesmo processo inchado. Encerrar o processo
# da aba mata o objeto page do Playwright ("Page crashed"); abrir uma aba nova e fechar a velha troca o processo e a
# varredura segue. Quem segura a trava é a própria varredura, então ela troca a aba entre um processo e outro.
TETO_ABA_MB = 700       # aba recém-aberta ~200 MB; de 1,4 GB para cima ela trava


def mb_da_aba():
    """Maior processo de página do Chrome do SEI (MB); 0 se não der para medir."""
    try:
        import sei_chrome_teto as T
        return max((T.rss_mb(p) for p in T.renderers_do_sei(T.processos())), default=0)
    except Exception:
        return 0


def aba_presa(erro):
    """Timeout do navegador: a aba não responde mais, recarregar não resolve, só aba nova."""
    t = str(erro)
    return "Timeout" in t and "exceeded" in t


async def trocar_aba(page, preparar):
    """Abre uma aba nova (processo novo do Chrome) na página inicial do SEI e fecha a velha. Devolve a nova;
    se não conseguir abrir, devolve a velha (a recuperação normal segue com ela)."""
    nova = None
    try:
        nova = await page.context.new_page()
        await preparar(nova)
        await nova.goto(URL_INICIAL, wait_until="load", timeout=60000)
    except Exception as e:
        print(f"      não consegui abrir aba nova: {e}"[:300], flush=True)
        if nova is not None:
            try:
                await asyncio.wait_for(nova.close(), 20)
            except Exception:
                pass
        return page
    try:
        await asyncio.wait_for(page.close(), 20)
    except Exception:
        pass                                     # aba presa que não fecha: o sei_chrome_teto encerra depois
    try:
        await nova.bring_to_front()
    except Exception:
        pass
    return nova


async def fechar_avisos(page):
    """Fecha no X as janelas que o SEI abre por cima da tela (ex.: "Novidades", sozinha depois do login):
    enquanto abertas, seguram todos os cliques. Devolve quantas fechou."""
    fechadas = 0
    for _ in range(5):                           # os avisos podem vir empilhados
        x = page.locator(".sparkling-modal-close").last
        if not await contar_na_tela(x):
            break
        await clicar(x, 3000)
        await asyncio.sleep(1)
        fechadas += 1
    return fechadas


async def voltar_controle(page, estado):
    await fechar_avisos(page)                    # voltar à caixa abandona o que estiver aberto por cima
    for sel in ["#lnkControleProcessos", "a:has-text('Controle de Processos')"]:
        link = page.locator(sel).first
        if await contar_na_tela(link):
            await link.click()
            await page.wait_for_load_state("load")
            await asyncio.sleep(PAUSA)
            checar_sessao(page, estado)
            return
    raise RuntimeError("Não achei o link 'Controle de Processos' no topo do SEI.")


async def detectar_unidade(page):
    return await avaliar(page, r"""() => {
        for (const sel of ['#lnkInfraUnidade', '#selInfraUnidades option:checked',
                           'a[title*="Unidade"]']) {
            const el = document.querySelector(sel);
            if (el && el.innerText.trim()) return el.innerText.trim();
        }
        return '';
    }""")


def opcoes_da_linha(args):
    """--unidade SIGLA (padrão: SEI_UNIDADE ou GEREST). Grava SEI_UNIDADE no ambiente: todas as pastas desta
    execução (caixa/, estado/) passam a ser as da unidade (sei_unidades.raiz)."""
    args = list(args)
    unidade = os.environ.get("SEI_UNIDADE") or sei_unidades.PADRAO
    if "--unidade" in args:
        i = args.index("--unidade")
        unidade = args[i + 1].upper() if i + 1 < len(args) else unidade
        del args[i:i + 2]
    os.environ["SEI_UNIDADE"] = unidade
    return {"unidade": unidade, "args": args}


def pasta_do_dia(noite=None):
    return sei_unidades.raiz() / "caixa" / (noite or date.today()).isoformat()


def pastas_da_coleta(completa):
    data_da_noite = os.environ.get("SEI_DATA_DA_NOITE") if completa else None
    retomada = pasta_do_dia(date.fromisoformat(data_da_noite)) if data_da_noite else pasta_do_dia()
    dados = pasta_do_dia() if completa and os.environ.get("SEI_RECUPERACAO_DIURNA") == "1" else retomada
    return dados, retomada


async def trocar_unidade(page, sei_sigla):
    """True = ativa, False = ausente da lista carregada, None = falha técnica."""
    # 12/12 (dono): uma falha de navegação não prova falta de acesso.
    for tentativa in range(2):
        try:
            if tentativa:
                await page.reload(timeout=30000)
            if (await detectar_unidade(page)).upper() == sei_sigla.upper():
                return True
            resultado = await _selecionar_unidade(page, sei_sigla)
            if resultado is not None:
                return resultado
        except Exception as e:
            print(f"Não consegui trocar para {sei_sigla}: {e}")
    return None


async def _selecionar_unidade(page, sei_sigla):
    sel = page.locator("#selInfraUnidades")
    if await contar_na_tela(sel):
        opcoes = await avaliar(page, """() => [...document.querySelectorAll('#selInfraUnidades option')]
            .map(o => [o.innerText.trim().toUpperCase(), o.value])""")
        unidades = dict(opcoes)
        if sei_sigla.upper() not in unidades:
            return False if any("/" in nome and valor for nome, valor in opcoes) else None
        valor = unidades[sei_sigla.upper()]
        if not valor:
            return None
        async with page.expect_navigation(timeout=30000):
            await sel.select_option(valor)
    else:
        link = page.locator("#lnkInfraUnidade")
        lista = page.locator("input.infraRadioInput[title*='/']")
        if not await contar_na_tela(lista):  # a recarga pode ter voltado à própria lista
            if not await contar_na_tela(link):
                return None
            async with page.expect_navigation(timeout=30000):
                await avaliar(link.first, "a => a.click()")  # link escondido na janela estreita
            await page.wait_for_load_state("load")
        alvo = page.locator(f"input.infraRadioInput[title='{sei_sigla}' i]")
        try:
            await alvo.first.wait_for(state="attached", timeout=15000)
        except TimeoutNavegador:
            pass
        if not await contar_na_tela(alvo):
            alvo = page.locator("table a, table td").filter(has_text=sei_sigla)
        if not await contar_na_tela(alvo):
            return False if await contar_na_tela(lista) else None
        async with page.expect_navigation(timeout=30000):
            await avaliar(alvo.first, "e => e.click()")
    if (await detectar_unidade(page)).upper() == sei_sigla.upper():
        return True
    return None


async def voltar_para_padrao(page, sigla):
    """Depois de coletar outra unidade, o SEI volta para a GEREST: a troca de unidade vale para a sessão inteira
    (download de documento, rascunho e assinatura pelo sei_preparar.py usam a mesma sessão)."""
    if sigla == sei_unidades.PADRAO:
        return
    try:
        await trocar_unidade(page, sei_unidades.perfis()[sei_unidades.PADRAO]["sei"])
    except Exception as e:
        print(f"(não voltei o SEI para a {sei_unidades.PADRAO}: {e})")


async def entrar_na_unidade(page, sigla):
    """None = pronto, 7 = sem acesso, 8 = troca inconclusiva."""
    sei_sigla = sei_unidades.perfis().get(sigla, {}).get("sei", f"SEINFRA/{sigla}")
    try:
        if (await detectar_unidade(page)).upper() == sei_sigla.upper():
            return None
    except Exception:
        pass  # trocar_unidade tenta de novo com recarga
    resultado = await trocar_unidade(page, sei_sigla)
    if resultado:
        return None
    if resultado is None:
        print(f"Não consegui confirmar a unidade {sei_sigla} no SEI.")
        return 8
    print(f"SEM ACESSO: {sei_sigla}")
    return 7


# ------------------------------------------------------------ LISTA DA CAIXA
JS_LISTA = r"""(idTabela) => {
    const t = document.getElementById(idTabela);
    if (!t) return [];
    const dica = (el) => {
        const s = el.getAttribute('onmouseover') || '';
        const m = s.match(/infraTooltipMostrar\(\s*(['"])(.*?)\1\s*(?:,\s*(['"])(.*?)\3)?/);
        return m ? {texto: m[2] || '', titulo: m[4] || ''} : null;
    };
    const out = [];
    t.querySelectorAll('tr').forEach(tr => {
        const a = [...tr.querySelectorAll('a')].find(x => /^\s*\d[\d.\/-]{8,}\s*$/.test(x.innerText));
        if (!a) return;
        const dicas = [];
        tr.querySelectorAll('[onmouseover]').forEach(el => {
            if (el === a) return;
            const d = dica(el);
            if (!d) return;
            const img = el.tagName === 'IMG' ? el : el.querySelector('img');
            d.icone = img ? (img.getAttribute('src') || '') : '';
            dicas.push(d);
        });
        tr.querySelectorAll('img[title]').forEach(img =>
            dicas.push({texto: img.title, titulo: '', icone: img.getAttribute('src') || ''}));
        const dn = dica(a) || {texto: '', titulo: ''};
        out.push({
            numero: a.innerText.trim(),
            nao_visualizado: /NaoVisualizado/i.test(a.className),
            especificacao: dn.texto,
            tipo: dn.titulo,
            dicas: dicas,
            linha: tr.innerText.replace(/\s+/g, ' ').trim()
        });
    });
    return out;
}"""


JS_PAGINACAO = r"""(idTabela) => {
    // Paginador da tabela: o <select> com números de página (e as setas ao lado) cujo
    // ancestral mais próximo contém esta tabela e não a outra coluna.
    const t = document.getElementById(idTabela);
    if (!t) return null;
    const tabelas = ['tblProcessosRecebidos', 'tblProcessosGerados']
        .map(i => document.getElementById(i)).filter(Boolean);
    const dono = el => {
        for (let p = el.parentElement; p; p = p.parentElement) {
            const dentro = tabelas.filter(x => p.contains(x));
            if (dentro.length === 1) return dentro[0];
            if (dentro.length > 1) return null;
        }
        return null;
    };
    const selects = [...document.querySelectorAll('select')].filter(s =>
        s.options.length > 1 && [...s.options].every(o => /^\s*\d+\s*$/.test(o.text)) && dono(s) === t);
    if (!selects.length) {
        // 22/12/2026: com só duas páginas o SEI não mostra o seletor, apenas a seta da outra página.
        const seta = qual => document.querySelector(['Superior', 'Inferior'].map(onde =>
            'a#lnk' + idTabela.replace('tblProcessos', '') + qual + onde).join(', '));
        const proxima = seta('ProximaPagina'), anterior = seta('PaginaAnterior');
        if (!proxima === !anterior) return null;      // nenhuma: página única; as duas: há mais páginas do que sei ler
        return {seletor: '#' + (proxima || anterior).id, total: 2, atual: proxima ? 0 : 1};
    }
    const s = selects[0];
    if (!s.id) s.id = 'selPaginacao_' + idTabela;
    return {seletor: '#' + s.id, total: s.options.length, atual: s.selectedIndex};
}"""


# 21/12/2026: total que o próprio SEI escreve na tabela ("346 registros - 1 a 100"), para saber se faltou página.
JS_TOTAL_LISTA = r"""(idTabela) => {
    const t = document.getElementById(idTabela);
    if (!t) return null;
    const m = ((t.caption && (t.caption.innerText || t.caption.textContent)) || '').match(/([\d.]+)\s+registro/i);
    return m ? parseInt(m[1].replace(/\./g, ''), 10) : null;
}"""


# 22/12/2026: a caixa inteira está na tela? "Ver atribuídos a mim" só aparece quando esse filtro está desligado; os
# campos escondidos guardam o marcador, o tipo ou a prioridade escolhidos.
JS_SEM_FILTRO = r"""() => {
    const mim = document.getElementById('lnkAtribuidosMim');
    const campos = [...document.querySelectorAll('input[type=hidden]')]
        .filter(e => /^hdnId(Marcador|TipoProcedimento|TipoPrioridade)\d+$/.test(e.id));
    return !!mim && /atribu[ií]dos a mim/i.test(mim.innerText || '') && campos.length > 0 && campos.every(e => !e.value);
}"""


# Só a moldura da lista (legenda, seletores e setas de página): serve para ver por que o paginador não foi achado.
JS_MOLDURA_LISTA = r"""(idTabela) => {
    const t = document.getElementById(idTabela);
    if (!t) return '';
    const partes = [t.caption ? t.caption.outerHTML : '(sem legenda)'];
    document.querySelectorAll('select, [id*="agina"], [class*="aginacao"]').forEach(e => partes.push(e.outerHTML.slice(0, 1500)));
    return partes.join('\n').slice(0, 20000);
}"""
PAGINA_CHEIA = 100


async def conferir_total_da_lista(page, tabela, id_tabela, lidos, tem_paginas):
    """Lista cortada não pode passar calada: compara com o total do SEI e registra a tela se a 1ª página veio cheia
    e sem paginador (DIRPPO, 21/12/2026: 100 recebidos em quatro leituras seguidas, contra 346 antes).
    Devolve True se o total do SEI confirma a lista lida e a tela está sem filtro."""
    try:
        total = await avaliar(page, JS_TOTAL_LISTA, id_tabela)
    except Exception:
        total = None
    total = total if type(total) is int else None
    if not tem_paginas and lidos and lidos % PAGINA_CHEIA == 0:
        print(f"   {tabela}: página cheia e sem paginador (total no SEI: {total if total is not None else 'não informado'})")
        try:
            pasta = BASE / "diagnostico"
            pasta.mkdir(exist_ok=True)
            gravar_atomico(pasta / f"lista_{sei_unidades.ativa()}_{tabela}.html",
                           str(await avaliar(page, JS_MOLDURA_LISTA, id_tabela)))
        except Exception as e:
            print(f"      não guardei a tela da lista: {type(e).__name__}")
    if total is not None and total - lidos > max(2, total * 0.02):    # a caixa pode mudar um pouco durante a leitura
        raise ListaIncompleta(f"li {lidos} de {total} processos de {tabela} que o SEI informa")
    if abs((total or 0) - lidos) > 2 or (total is None and (lidos or tabela != "Gerados")):
        return False
    try:
        return await avaliar(page, JS_SEM_FILTRO) is True
    except Exception:
        return False


async def trocar_pagina(page, seletor, indice):
    """Escolhe a página no seletor (ou clica na seta, quando só há duas) e espera o SEI recarregar a lista."""
    try:
        async with page.expect_navigation(timeout=30000):
            if seletor.startswith("#lnk"):
                await page.locator(seletor).first.click(timeout=8000)
            else:
                await page.locator(seletor).select_option(index=indice)
    except Exception:
        pass          # se o SEI trocar a página sem recarregar, segue após a pausa
    await page.wait_for_load_state("load")
    await asyncio.sleep(PAUSA * 2)


async def listar_com_nova_tentativa(page, estado, tabela, *, exigir_tabela=False):
    """listar_caixa com uma nova tentativa depois de recuperar a aba (17/11/2026 13:05: a página 2 da caixa não
    terminou de carregar e a rápida inteira caiu). Na 2ª falha, ou se não for queda, o erro segue."""
    opcoes = {"exigir_tabela": True} if exigir_tabela else {}
    try:
        return await listar_caixa(page, estado, tabela, **opcoes)
    except (SessaoPerdida, SemConexao, ListaIncompleta):
        raise
    except Exception as e:
        if not await asyncio.to_thread(erro_de_conexao, e):
            raise
        print(f"      erro ao listar {tabela}: {e}"[:300], flush=True)
        await recuperar_conexao(page, estado)          # SemConexao: interrompe a varredura
        return await listar_caixa(page, estado, tabela, **opcoes)


async def nao_visualizado_na_caixa(page, estado, numero):
    """O processo está em vermelho (não visualizado) na lista de Recebidos? Abrir registraria o recebimento."""
    alvo = so_digitos(numero)
    return any(so_digitos(it["numero"]) == alvo and it.get("nao_visualizado")
               for it in await listar_com_nova_tentativa(page, estado, "Recebidos"))


async def listar_caixa(page, estado, tabela, *, exigir_tabela=False):
    """tabela = 'Recebidos' ou 'Gerados'. Lê todas as páginas usando o seletor de página
    que fica no fim da coluna (o mesmo que você usa à mão)."""
    id_tabela = f"tblProcessos{tabela}"

    async def ler_pagina():
        js = JS_LISTA
        if exigir_tabela:
            js = """(id) => {
                const tabelas = document.querySelectorAll('table[id="' + id + '"]');
                if (tabelas.length !== 1 || !tabelas[0].getClientRects().length || !tabelas[0].rows.length)
                    return null;
                const lidos = (""" + JS_LISTA + """)(id);
                const linhas = [...tabelas[0].rows].filter(tr => tr.querySelector('td') && !tr.querySelector('th'));
                const processos = linhas.filter(tr =>
                    !/^(?:nenhum (?:processo|registro)(?: encontrado)?)[.!]?$/i.test(tr.innerText.trim()));
                return lidos.length === processos.length ? lidos : null;
            }"""
        lidos = await avaliar(page, js, id_tabela)
        if exigir_tabela and not isinstance(lidos, list):
            raise ListaIncompleta(f"não foi possível ler a tabela de {tabela}")
        return lidos

    itens = await ler_pagina()
    pag = await avaliar(page, JS_PAGINACAO, id_tabela)
    if pag and pag["total"] > 1:
        print(f"   {tabela}: {pag['total']} páginas")
        # 2026-12-02.5: a aba recuperada pode estar em outra página (13:08 abriu na 3ª): junta na ordem das páginas,
        # senão a página atual "sobe" inteira e a leve reabre 100 processos parados.
        paginas = {pag["atual"]: itens}
        for k in range(pag["total"]):
            if k == pag["atual"]:
                continue
            info = await avaliar(page, JS_PAGINACAO, id_tabela)
            if not info:          # 2026-11-14 (revisão): lista pela metade virava "saíram da unidade"
                raise ListaIncompleta(f"o paginador de {tabela} sumiu na página {k + 1} de {pag['total']}")
            await trocar_pagina(page, info["seletor"], k)
            checar_sessao(page, estado)
            agora = await avaliar(page, JS_PAGINACAO, id_tabela)
            if not agora or agora["atual"] != k:
                raise ListaIncompleta(f"a lista de {tabela} não foi para a página {k + 1} de {pag['total']}")
            paginas[k] = await ler_pagina()
        itens = [it for k in sorted(paginas) for it in paginas[k]]
        info = await avaliar(page, JS_PAGINACAO, id_tabela)     # volta para a 1ª página
        if info and info["atual"] != 0:
            await trocar_pagina(page, info["seletor"], 0)
    vistos, unicos = set(), []
    for it in itens:
        if it["numero"] not in vistos:
            vistos.add(it["numero"])
            it["coluna"] = tabela
            unicos.append(it)
    print(f"   {tabela}: {len(unicos)} processo(s)")
    confirmada = await conferir_total_da_lista(page, tabela, id_tabela, len(unicos), bool(pag and pag["total"] > 1))
    estado.setdefault("lista_confirmada", {})[tabela] = confirmada
    return unicos


LISTA_MINIMA = 0.9      # lista nova com menos que 90 % da última conferida (de LISTA_PISO processos ou mais) não é confiável
LISTA_PISO = 10
LISTA_METADE = 0.5    # a lista menor repetida só vale com pelo menos metade da anterior (não é só a 1ª página)


def lista_confiavel(n_nova, conferida, recusada=None, *, confirmada=False):
    """A lista da caixa lida agora pode marcar saídas e virar a nova ordem? Lista bem menor que a da última
    conferência quase sempre é leitura pela metade (SEI lento, paginador). Redistribuição real em massa: o
    administrador roda com SEI_ACEITAR_LISTA_MENOR=1, ou a mesma lista menor se repete (recusada = tamanho da
    última lista recusada).
    22/12/2026 (dono): confirmada = o total do SEI bate e não há filtro na tela; vale mesmo com queda grande (a
    limpeza da DIRPPO levou de 353 para 170 e a caixa ficou dois dias sem leitura)."""
    if confirmada and n_nova:
        return True
    n_ant = len((conferida or {}).get("ordem") or [])
    # 17/12/2026 (dono): a DIRPPO esvaziou (621 → 503) e a leitura travou de vez, porque a ordem só muda quando
    # a lista é aceita. Duas leituras seguidas do mesmo tamanho (±2 %) e com pelo menos metade da anterior valem.
    repetida = (recusada is not None and n_nova >= n_ant * LISTA_METADE
                and abs(n_nova - recusada) <= max(2, recusada * 0.02))
    return (os.environ.get("SEI_ACEITAR_LISTA_MENOR") == "1" or n_ant < LISTA_PISO
            or n_nova >= n_ant * LISTA_MINIMA or repetida)


def arq_lista_recusada():
    return sei_unidades.raiz() / "estado" / "_lista_recusada.json"


def registro_basico(it, unidade):
    marcadores, restrito = [], False
    for d in it.get("dicas", []):
        tudo = f"{d.get('icone', '')} {d['titulo']} {d['texto']}".lower()
        if "marcador" in tudo:
            rotulo = " — ".join(x for x in (d["titulo"], d["texto"]) if x and x.lower() != "marcador")
            if rotulo and rotulo not in marcadores:
                marcadores.append(rotulo)
        if "restrit" in tudo or "sigilos" in tudo:
            restrito = True
    linha = it.get("linha") or ""
    atrib = re.search(r"\((m\d+)\)\s*$", linha, re.I)
    listado = bool(linha.strip()) and it.get("coluna") != "(informado)"
    agora = datetime.now()
    return {"numero": it["numero"], "unidade": unidade, "coluna": it.get("coluna", ""),
            **({"atribuido_a": atrib.group(1).lower() if atrib else "",
                "listado_em": agora.isoformat(timespec="seconds")} if listado else {}),
            "tipo": it.get("tipo", ""), "especificacao": it.get("especificacao", ""),
            "marcadores": marcadores, "restrito": restrito,
            "nao_visualizado": it.get("nao_visualizado", False),
            "linha_lista": linha,
            "coletado_em": agora.isoformat(timespec="minutes"), "observacao": ""}


# ------------------------------------------------------------ PROCESSO
async def expandir_pastas(arvore):
    """Abre todas as pastas fechadas da árvore e espera o 'Aguarde...' sumir. Devolve as pastas que
    continuaram fechadas (os documentos delas não aparecem na lista)."""
    clicadas = set()

    async def fechadas():
        return await avaliar(arvore, r"""() => {
            const ids = [];
            document.querySelectorAll('[id^="joinPASTA"]').forEach(el => {
                const n = el.id.replace('joinPASTA', '');
                const div = document.getElementById('divPASTA' + n);
                if (!div || div.offsetParent === null) ids.push(el.id);
            });
            return ids;
        }""")

    async def abrir(pasta):
        await clicar(arvore.locator(f"#{pasta}"))
        await asyncio.sleep(PAUSA)
        fim = time.time() + 40
        while time.time() < fim:
            if "Aguarde" not in await avaliar(arvore, "document.body.innerText"):
                break
            await asyncio.sleep(0.7)

    for _ in range(40):
        pendentes = [i for i in await fechadas() if i not in clicadas]
        if not pendentes:
            break
        clicadas.add(pendentes[0])
        await abrir(pendentes[0])
    # 2026-11-15 (revisão 2): pasta clicada que não abriu sumia com os documentos dela (voltavam como "novos").
    # Tenta de novo, uma por vez (a de dentro só aparece depois da de fora); a coleta trata a que não abrir.
    for _ in range(2):
        tentadas = set()
        while teimosas := [i for i in await fechadas() if i in clicadas and i not in tentadas]:
            tentadas.add(teimosas[0])
            await abrir(teimosas[0])
    return await fechadas()


ETAPAS = {}                      # 2026-11-30: segundos por etapa do processo em coleta (exclusivos: sem os das etapas de dentro)
_PILHA_ETAPAS = []


def medir_etapa(nome):
    """2026-11-30: soma em ETAPAS[nome] o tempo da função, descontado o das funções medidas que ela chama."""
    def deco(f):
        def fim(t):
            dt, filhos = time.monotonic() - t, _PILHA_ETAPAS.pop()
            ETAPAS[nome] = ETAPAS.get(nome, 0.0) + dt - filhos
            if _PILHA_ETAPAS:
                _PILHA_ETAPAS[-1] += dt
        if asyncio.iscoroutinefunction(f):
            @functools.wraps(f)
            async def medida_async(*a, **k):
                _PILHA_ETAPAS.append(0.0)
                t = time.monotonic()
                try:
                    return await f(*a, **k)
                finally:
                    fim(t)
            return medida_async

        @functools.wraps(f)
        def medida(*a, **k):
            _PILHA_ETAPAS.append(0.0)
            t = time.monotonic()
            try:
                return f(*a, **k)
            finally:
                fim(t)
        return medida
    return deco


@medir_etapa("abrir_processo")
async def abrir_processo(page, numero, estado):
    estado["alerta_doc"] = None
    checar_sessao(page, estado)
    campo = page.locator("#txtPesquisaRapida")
    if await contar_na_tela(campo) == 0:
        await voltar_controle(page, estado)
        campo = page.locator("#txtPesquisaRapida")
        if await contar_na_tela(campo) == 0:
            raise RuntimeError("Não achei o campo de Pesquisa Rápida no topo do SEI.")
    await campo.fill(numero)
    await campo.press("Enter")
    await page.wait_for_load_state("load")
    await asyncio.sleep(PAUSA)
    checar_sessao(page, estado)
    arvore = await esperar_frame(page, "ifrArvore", timeout=40)
    if not arvore:
        raise RuntimeError("O processo não abriu (a árvore não apareceu).")
    await arvore.wait_for_load_state("load")
    await asyncio.sleep(PAUSA)
    for _ in range(20):                    # a árvore pode aparecer antes de ser montada
        raiz = await avaliar(arvore, """() => {
            const nos = document.querySelectorAll('#topmenu > a.infraArvoreNo > span');
            return nos.length === 1 ? nos[0].innerText.trim() : '';
        }""")
        if raiz:
            break
        await asyncio.sleep(0.5)
    if raiz != numero:
        raise RuntimeError(f"A árvore não confirma o processo {numero}.")
    estado["pastas_fechadas"] = await expandir_pastas(arvore)
    return arvore


async def reabrir(page, numero, estado):
    print("      travou; voltando ao Controle de Processos e reabrindo o processo...")
    await voltar_controle(page, estado)
    return await abrir_processo(page, numero, estado)

JS_RELACIONADOS = r"""() => Array.from(
    document.querySelectorAll('#divRelacionadosParciais .cardRelacionado'), card => {
        const grupo = card.closest('.divRelacionadosParcial');
        let rotulo = grupo?.previousElementSibling;
        while (rotulo && rotulo.tagName === 'BR') rotulo = rotulo.previousElementSibling;
        return {
            processo: card.querySelector('.cardTitleRelacionado a')?.textContent,
            tipo: rotulo?.matches('.ancoraRelacionadosParcial') ? rotulo.textContent : '',
            especificacao: card.querySelector('.card-text')?.textContent
        };
    })"""


def parse_relacionados_sei(itens):
    relacionados = []
    vistos = set()
    for item in itens if isinstance(itens, list) else []:
        if not isinstance(item, dict):
            continue
        campos = {}
        for chave in ("processo", "tipo", "especificacao"):
            valor = item.get(chave)
            campos[chave] = " ".join(valor.split()) if isinstance(valor, str) else ""
        numero = campos["processo"]
        if numero in vistos or not re.fullmatch(r"\d{2}\.\d{1,2}\.\d{9}-\d", numero):
            continue
        vistos.add(numero)
        campos["tipo"] = re.sub(r"\s*\(\d+\)$", "", campos["tipo"])
        relacionados.append(campos)
    return relacionados


async def ler_relacionados_sei(arvore):
    try:
        return parse_relacionados_sei(await avaliar(arvore, JS_RELACIONADOS))
    except Exception:
        return []


JS_ARVORE = r"""() => {
    const info = el => {
        const out = [];
        const add = e => {
            if (!e || !e.getAttribute) return;
            const t = ((e.getAttribute('title') || '') + ' ' + (e.getAttribute('alt') || '')).replace(/\s+/g, ' ').trim();
            const src = (e.getAttribute('src') || '').split('?')[0].split('/').pop();
            if (t || src) out.push({t: t.slice(0, 160), src});
        };
        add(el);
        if (el && el.querySelectorAll) el.querySelectorAll('[title],[alt],img').forEach(add);
        return out;
    };
    const fronteira = n => n.nodeType === 1 && (n.tagName === 'BR' || n.tagName === 'DIV'
        || /^(anchor\d|join)/.test(n.id || ''));
    const res = [];
    for (const a of document.querySelectorAll('a[id^="anchor"]')) {
        if (!/^anchor\d+$/.test(a.id)) continue;
        const id = a.id.slice(6);
        const icone = [], depois = [], textos = [];
        let n = a.previousSibling, k = 0;               // ícone do documento (à esquerda do nome)
        while (n && k < 6 && !fronteira(n)) { if (n.nodeType === 1) icone.push(...info(n)); n = n.previousSibling; k++; }
        const img = document.getElementById('anchorImg' + id) || document.getElementById('icon' + id);
        if (img && !icone.length) icone.push(...info(img));
        n = a.nextSibling; k = 0;                        // assinatura, sigla da unidade e outros ícones (à direita)
        while (n && k < 15 && !fronteira(n)) {
            if (n.nodeType === 1 && !/^anchorImg/.test(n.id || '')) {
                depois.push(...info(n));
                const tx = (n.innerText || n.textContent || '').trim();
                if (tx) textos.push(tx.slice(0, 40));
            }
            n = n.nextSibling; k++;
        }
        const alvo = a.querySelector('span') || a;
        const cs = getComputedStyle(alvo);
        res.push({id, texto: (a.innerText || a.textContent || '').trim(),
                  riscado: (getComputedStyle(a).textDecorationLine || '').includes('line-through')
                           || (cs.textDecorationLine || '').includes('line-through') || !!a.querySelector('s, del, strike'),
                  visitado: !a.querySelector('.noVisitado'),
                  icone, depois, textos, proprio: info(a).filter(x => x.t),
                  cor: cs.color || '', classe: ((a.className || '') + ' ' + (alvo.className || '')).trim()});
    }
    return res.filter(d => d.texto);
}"""

SIGLA = re.compile(r"^[A-Z0-9][A-Z0-9-]*(/[A-Z0-9-]+)+$")


def _juntar(lista):
    return " ".join(f"{x.get('t', '')} {x.get('src', '')}" for x in lista or []).lower()


def situacao_na_arvore(docs):
    """Lê o que a árvore mostra de cada documento, sem abrir nada:
    - cancelado: ícone de documento cancelado (folha vermelha riscada) ou nome riscado;
    - sigiloso: ícone ou dica com "sigiloso";
    - sem_assinatura: sem o ícone da caneta e com a cor dos documentos que a unidade não abre;
    - sem_acesso_assinado: com a caneta, mas com essa mesma cor (sigiloso/restrito para a unidade);
    - normal: o resto.
    A "cor dos que não abrem" é a cor diferente da mais comum entre os documentos do processo
    (só quando há ao menos 3 documentos e a cor mais comum aparece em pelo menos 2).
    Não contam como "não abre" (2026-10-05.1, conferido com /arvore): documento ainda não visualizado
    (classe noVisitado, que o SEI pinta de verde) e documento da própria unidade (ela sempre abre os seus)."""
    from collections import Counter
    for d in docs:
        icone, depois = _juntar(d.get("icone")) + " " + _juntar(d.get("proprio")), _juntar(d.get("depois"))
        d["assinado_arvore"] = bool(re.search(r"assinad|assinatura", depois))
        d["sigla"] = next((t for t in d.get("textos", []) if SIGLA.match(t)), "")
        d["restrito_arvore"] = bool(re.search(r"restrit", icone + " " + depois))
        if re.search(r"cancelad", icone):
            d["riscado"] = True
        d["_dica_cancelado"] = next((x.get("t") for x in (d.get("icone") or []) + (d.get("proprio") or [])
                                     if re.search(r"cancelad", x.get("t", ""), re.I)), "")
        d["_sigiloso"] = bool(re.search(r"sigilos", icone + " " + depois))
    for d in docs:
        d["_nao_visto"] = "noVisitado" in (d.get("classe") or "") or d.get("visitado") is False
    cores = Counter(d.get("cor", "") for d in docs if not d.get("riscado") and d.get("cor") and not d["_nao_visto"])
    comum, vezes = (cores.most_common(1)[0] if cores else ("", 0))
    confiavel = len(docs) >= 3 and vezes >= 2
    for d in docs:
        diferente = confiavel and d.get("cor") and d.get("cor") != comum
        propria = bool(_UNIDADE_ATUAL) and (d.get("sigla") or "").upper() == _UNIDADE_ATUAL.upper()
        if d["_nao_visto"] or propria:
            diferente = False
        if d.get("riscado"):
            sit = "cancelado"
        elif d.get("_sigiloso"):
            sit = "sigiloso"
        elif diferente and not d["assinado_arvore"]:
            sit = "sem_assinatura"
        elif diferente:
            sit = "sem_acesso_assinado"
        else:
            sit = "normal"
        d["situacao"] = sit
        d["cor_diferente"] = bool(diferente)
    return docs


def assinatura_arvore(d):
    """O que, na árvore, mudaria se o documento passasse a abrir (assinatura, cor, situação)."""
    return [d.get("situacao", ""), bool(d.get("assinado_arvore")), d.get("cor", ""), bool(d.get("riscado"))]


MOTIVO_ARVORE = {
    "sigiloso": "sigiloso: a unidade não tem acesso",
    "sem_acesso_assinado": "assinado, mas sem acesso para a unidade (sigiloso ou restrito)",
    "sem_assinatura": "sem assinatura{gerador}: só a unidade geradora vê; será lido quando for assinado",
    "cancelado": "cancelado",
}


def motivo_da_arvore(d):
    base = MOTIVO_ARVORE.get(d.get("situacao", ""), "não abriu antes e nada mudou na árvore desde então")
    return base.format(gerador=f" (gerado por {d['sigla']})" if d.get("sigla") else "")


async def listar_documentos(arvore, numero):
    """Devolve o id da raiz do processo e os documentos da árvore, na ordem do SEI, com o que a
    árvore mostra de cada um (ícone, caneta de assinatura, sigla da unidade, cor)."""
    try:
        itens = await avaliar(arvore, JS_ARVORE)
    except Exception as e:                        # se o leitor novo falhar, volta ao simples
        print(f"      (leitura da árvore simplificada: {e})")
        itens = await avaliar(arvore, r"""() => [...document.querySelectorAll('a[id^="anchor"]')]
            .filter(a => /^anchor\d+$/.test(a.id))
            .map(a => ({id: a.id.replace('anchor', ''), texto: (a.innerText || a.textContent || '').trim(),
                        riscado: (getComputedStyle(a).textDecorationLine || '').includes('line-through')
                                 || !!a.querySelector('s, del, strike'),
                        visitado: !a.querySelector('.noVisitado')}))
            .filter(d => d.texto)""")
    raiz, vistos, docs = "", set(), []
    for d in itens:
        if numero == d["texto"].strip():
            raiz = raiz or d["id"]
            continue
        if d["id"] not in vistos:
            vistos.add(d["id"])
            docs.append(d)
    return raiz, situacao_na_arvore(docs)


# ------------------------------------------------------------ PDF DO PROCESSO
SELETORES_BOTAO_PDF = ['a:has(img[title*="Gerar Arquivo PDF"])', 'a[title*="Gerar Arquivo PDF"]',
                       'img[title*="Gerar Arquivo PDF"]', 'img[alt*="Gerar Arquivo PDF"]']
# 2026-11-09.6: o carimbo vem na mesma linha do título ("Título (nº)   SEI 26.18.000001921-2 / pg. 103"); antes só se
# reconhecia a linha começando com "SEI", e toda página escaneada parecia ter texto (nunca virava digitalizado)
CARIMBO = re.compile(r"\s*SEI\s+\d[\d.]*-\d+\s*/\s*pg\.\s*\d+\s*$")
CARIMBOS = re.compile(r"\s*SEI\s+\d[\d.]*-\d+\s*/\s*pg\.\s*\d+")   # processo anexado: dois carimbos na mesma linha
CAMSCANNER = re.compile(r"^\s*((digitalizado|scanned)\s+(com|with)\s+)?camscanner\s*$", re.I)
SEM_TEXTO = "[página sem texto: imagem ou digitalização]"
OCR_SEGUNDOS_PROCESSO = 300     # OCR por processo (somando os documentos): varredura de 400 processos não trava o Pi;
OCR_SEGUNDOS_VARREDURA = 1800   # ...e por execução do sei_caixa (uma completa com 200 processos digitalizados espalha o OCR por noites)
_OCR_GASTO = [0.0]
_OCR_PROCESSO = [0.0]           # 2026-12-07.19: OCR gasto no processo atual (zerado em coletar_processo)
                                # o que sobrar fica sem marca de OCR e é lido nas próximas coletas


async def procurar(page, seletores, timeout):
    fim = time.time() + timeout
    while True:
        for f in page.frames:
            for sel in seletores:
                try:
                    loc = f.locator(sel).first
                    if await contar_na_tela(loc) and await loc.is_visible():
                        return loc
                except Exception:
                    pass
        if time.time() > fim:
            return None
        await asyncio.sleep(1)


def pdfs_nas_pastas(sem_cdp=False):
    if sem_cdp:
        raise RuntimeError("Não consegui definir a pasta para baixar o PDF.")
    return set(PASTA_PDF.glob("*.pdf"))


def download_novo(antes, inicio, sem_cdp=False):
    for p in pdfs_nas_pastas(sem_cdp) - antes:
        try:
            if p.stat().st_mtime < inicio - 5 or Path(str(p) + ".crdownload").exists():
                continue
            tamanho = p.stat().st_size
            time.sleep(2)
            if tamanho and p.stat().st_size == tamanho:
                dados = p.read_bytes()
                if dados[:4] == b"%PDF":
                    p.unlink()   # o PDF é guardado no cache do script
                    return dados
        except OSError:
            pass
    return None


async def frame_do_formulario_pdf(page, timeout=30):
    """Quadro que contém o formulário 'Gerar Arquivo PDF do Processo'."""
    fim = time.time() + timeout
    while time.time() < fim:
        for f in page.frames:
            try:
                if await contar_na_tela(f.locator("text=Todos os documentos disponíveis")):
                    return f
            except Exception:
                pass
        await asyncio.sleep(1)
    return None


async def botao_gerar(form):
    candidatos = [form.get_by_role("button", name=re.compile(r"^\s*Gerar\s*$", re.I)),
                  form.locator("#btnGerar"), form.locator("[name='sbmGerar']"),
                  form.locator("button[accesskey='G'], input[accesskey='G']"),
                  form.locator("input[type=submit][value='Gerar'], input[type=button][value='Gerar']"),
                  form.locator("button:has-text('Gerar')")]
    for c in candidatos:
        try:
            if await contar_na_tela(c):
                return c.first
        except Exception:
            pass
    return None


async def erro_do_sei(page):
    for f in page.frames:
        try:
            if await contar_na_tela(f.locator("text=Erro gerando PDF")):
                return True
        except Exception:
            pass
    return False


async def preparar_downloads(browser, estado):
    """Faz o Chrome salvar os downloads em PASTA_PDF com o nome original e avisar o
    andamento. Sem isso, o Playwright desvia o arquivo para uma pasta temporária,
    que é apagada quando o script termina."""
    PASTA_PDF.mkdir(parents=True, exist_ok=True)
    try:
        cdp = await browser.new_browser_cdp_session()
        await cdp.send("Browser.setDownloadBehavior", {
            "behavior": "allow", "downloadPath": str(PASTA_PDF), "eventsEnabled": True})

        def comecou(ev):
            estado["dl"][ev["guid"]] = {"nome": ev.get("suggestedFilename", ""), "estado": "inProgress"}

        def progresso(ev):
            d = estado["dl"].setdefault(ev["guid"], {})
            d["estado"], d["bytes"] = ev.get("state", ""), ev.get("receivedBytes", 0)

        cdp.on("Browser.downloadWillBegin", comecou)
        cdp.on("Browser.downloadProgress", progresso)
        estado["cdp"] = cdp
        print(f"Downloads do Chrome em: {PASTA_PDF}")
    except Exception as e:
        estado["cdp"] = None
        print(f"Aviso: não consegui definir a pasta de downloads do Chrome ({e}).")


@medir_etapa("pdf_processo")
async def gerar_pdf_processo(page, arvore, raiz_id, estado, so_documento=False):
    """'Gerar Arquivo PDF do Processo' > 'Todos os documentos disponíveis' > 'Gerar' > download.
    so_documento: com o documento já aberto, 'Gerar Arquivo PDF do Documento' (o formulário vem com
    'Apenas selecionados' e só ele marcado): o mesmo PDF que o usuário baixa no SEI."""
    if not estado.get("cdp"):
        raise RuntimeError("Não consegui definir a pasta para baixar o PDF.")
    if raiz_id and not so_documento:
        antes = urls_vis(page)
        await clicar(arvore.locator(f"#anchor{raiz_id}"))
        await esperar_troca(page, antes, estado, timeout=15)
    icone = await procurar(page, ['a:has(img[title="Gerar Arquivo PDF do Documento"])',
                                  'img[title="Gerar Arquivo PDF do Documento"]'] if so_documento else SELETORES_BOTAO_PDF,
                           10 if so_documento else 30)
    if not icone:
        raise RuntimeError("ícone 'Gerar Arquivo PDF do " + ("Documento" if so_documento else "Processo") + "' não encontrado")
    estado.update(pdf_processo=None, gerando_pdf=True)
    antes_pastas, inicio = pdfs_nas_pastas(), time.time()
    try:
        await icone.click()
        form = await frame_do_formulario_pdf(page)
        if not form:
            raise RuntimeError("o formulário 'Gerar Arquivo PDF do Processo' não abriu")
        print("      formulário do PDF aberto")
        try:
            if so_documento:
                raise StopIteration           # mantém 'Apenas selecionados' (só este documento)
            radio = form.get_by_label("Todos os documentos disponíveis")
            if await contar_na_tela(radio):
                await radio.check()
            else:
                await form.locator("text=Todos os documentos disponíveis").click()
        except Exception:
            pass
        await asyncio.sleep(0.5)
        gerar = await botao_gerar(form)
        if not gerar:
            raise RuntimeError("botão 'Gerar' do formulário não encontrado")
        estado["dl"] = {}
        await clicar(gerar)
        print("      'Gerar' clicado; aguardando o download (processos grandes demoram)...")
        aviso = inicio
        while time.time() < inicio + TIMEOUT_PDF:
            checar_sessao(page, estado)
            if estado["pdf_processo"]:
                return estado["pdf_processo"]
            concluidos = [g for g, d in estado["dl"].items() if d.get("estado") == "completed"]
            if concluidos:
                dados = download_novo(antes_pastas, inicio)
                if dados:
                    return dados
            if any(d.get("estado") == "canceled" for d in estado["dl"].values()):
                raise RuntimeError("o Chrome cancelou o download do PDF")
            if int(time.time() - inicio) % 6 < 2 and await erro_do_sei(page):
                raise RuntimeError("o SEI respondeu 'Erro gerando PDF' (comum em processos com anexos muito grandes)")
            if time.time() - aviso >= 30:
                aviso = time.time()
                mb = sum(d.get("bytes", 0) for d in estado["dl"].values()) / 1e6
                print(f"      ... {int(aviso - inicio)} s"
                      + (f", {mb:.1f} MB recebidos" if mb else ", o SEI ainda está gerando o arquivo"))
            await asyncio.sleep(2)
        raise RuntimeError(f"o download do PDF não apareceu em {TIMEOUT_PDF} s")
    except Exception:
        try:
            await page.screenshot(path=str(BASE / "_erro_pdf.png"))
            print(f"      (tela salva em {BASE / '_erro_pdf.png'})")
        except Exception:
            pass
        raise
    finally:
        estado["gerando_pdf"] = False


def corrigir_texto(t):
    """Normaliza ligaduras das fontes do SEI (ex.: 'adi>vo' -> 'aditivo', 'O6cio' -> 'Oficio')."""
    t = unicodedata.normalize("NFKC", t)
    t = re.sub(r"(?<=[^\W\d_])>(?=[^\W\d_])", "ti", t)
    t = re.sub(r"(?<=[^\W\d_])6(?=[^\W\d_])", "fi", t)
    t = re.sub(r"(?m)^[ \t]+$\n?", "", t)             # linhas só com espaços
    t = re.sub(r"\(\s*\n\s*", "(", t)                   # "(\n11452236\n)" -> "(11452236)"
    t = re.sub(r"\s*\n\s*(?=[),.;:])", "", t)
    return t


def limpar_pagina(texto, titulo):
    """Corpo de uma página do PDF do processo sem o carimbo do SEI, a linha do título e "CamScanner";
    SEM_TEXTO se sobrar menos de 20 caracteres."""
    linhas = []
    for l in texto.splitlines():
        sem = l
        if CARIMBO.search(l):           # antes de cada carimbo vem o título do documento: "Nome (nº SEI)"
            pedacos = CARIMBOS.split(l)
            sem = "".join(p for p in pedacos[:-1] if not re.search(r"\(\d{6,}\)\s*$", p)) + pedacos[-1]
        if (sem.strip() or not l.strip()) and not CAMSCANNER.match(sem) and (not titulo or normalizar(sem) != normalizar(titulo)):
            linhas.append(sem)
    corpo = "\n".join(linhas).strip()
    return corpo if len(corpo) >= 20 else SEM_TEXTO


CONTEUDO_GIGANTE_BYTES = 2_000_000   # stream de conteúdo da página acima disso: desenho vetorial pesado


def conteudo_gigante(pdf, n):
    try:
        return sum(len(pdf.xref_stream(x) or b"") for x in pdf[n].get_contents()) > CONTEUDO_GIGANTE_BYTES
    except Exception:
        return False


def dividir_pdf(dados):
    """Divide o PDF do processo pelos marcadores (um por documento)."""
    if PdfReader is None:
        raise RuntimeError("pypdf não instalado")
    leitor = PdfReader(io.BytesIO(dados))
    grandes = {n for n, p in enumerate(leitor.pages) if max(float(p.mediabox.width), float(p.mediabox.height)) > A3_PONTOS * 1.05}
    pdf = None
    if fitz is not None:
        try:
            pdf = fitz.open(stream=dados, filetype="pdf")
        except Exception:
            pdf = None
    paginas = []
    try:
        for n, p in enumerate(leitor.pages):
            # 2026-11-28.2: prancha > A3 e página de conteúdo gigante (desenho vetorial) vão direto para a PyMuPDF: a pypdf
            # ficava 30+ min e passava de 1,2 GB numa prancha da GERAAM (23.18.000001134-7) e a guarda de memória matava
            if pdf is not None and (n in grandes or conteudo_gigante(pdf, n)):
                try:
                    paginas.append(corrigir_texto(texto_pagina(pdf[n])))
                    continue
                except Exception:
                    pass
            paginas.append(corrigir_texto(p.extract_text() or ""))
    finally:
        if pdf is not None:
            pdf.close()
    marcos = []
    for item in leitor.outline:
        if isinstance(item, list):
            continue
        try:
            marcos.append((re.sub(r"\s+", " ", item.title).strip(), leitor.get_destination_page_number(item)))
        except Exception:
            pass
    marcos.sort(key=lambda x: x[1])
    if not marcos:
        raise RuntimeError("o PDF não tem marcadores por documento")
    partes = []
    for k, (titulo, ini) in enumerate(marcos):
        fim = max(ini, (marcos[k + 1][1] - 1) if k + 1 < len(marcos) else len(paginas) - 1)
        blocos, vazias = [], 0
        for n in range(ini, fim + 1):
            corpo = limpar_pagina(paginas[n], titulo)
            vazias += corpo == SEM_TEXTO
            blocos.append(f"--- página {n + 1} do PDF ---\n{corpo}")
        if any(n in grandes for n in range(ini, fim + 1)):
            blocos.insert(0, "[Prancha: texto reagrupado por linha]")     # marca para reler_pranchas
        partes.append({"titulo": titulo, "pag_ini": ini + 1, "pag_fim": fim + 1,
                       "digitalizado": vazias == fim - ini + 1, "texto": "\n\n".join(blocos)})
    return partes


def normalizar(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def numero_sei(texto):
    m = re.search(r"\((\d{6,})\)\s*$", texto)
    return m.group(1) if m else ""


def texto_pulado(doc):
    return {"tipo": "sem_acesso", "texto": f"[Sem acesso: {doc['pular']}]", "pulado": doc["pular"]}


def mapear_documentos(docs, partes):
    por_titulo = {normalizar(p["titulo"]): p for p in partes}
    por_numero = {numero_sei(p["titulo"]): p for p in partes if numero_sei(p["titulo"])}
    textos = {}
    for d in docs:
        p = por_titulo.get(normalizar(d["texto"])) or por_numero.get(numero_sei(d["texto"]))
        if d["riscado"]:
            textos[d["id"]] = {"tipo": "cancelado", "texto": "[Documento cancelado no SEI.]"}
        elif d.get("pular"):
            textos[d["id"]] = texto_pulado(d)
        elif p:
            textos[d["id"]] = {"tipo": "digitalizado" if p["digitalizado"] else "pdf_processo",
                               "texto": p["texto"], "paginas": f"{p['pag_ini']}-{p['pag_fim']}"}
        else:
            textos[d["id"]] = {"tipo": "fora_do_pdf", "texto":
                "[Documento não incluído no PDF gerado pelo SEI. Normalmente é documento de outra "
                "unidade ainda não assinado (só a unidade geradora vê) ou cancelado. "
                "Será verificado de novo na próxima coleta.]"}
    return textos


# ------------------------------------------------------------ LEITURA UM A UM (reserva)
A3_PONTOS = 1190                # lado maior de uma folha A3 em pontos; maior que isto = prancha de desenho
# (desenhos são identificados por sei_classes.categoria)


def eh_prancha(pg):
    return max(pg.rect.width, pg.rect.height) > A3_PONTOS * 1.05


def liberar_mupdf():
    """2026-11-14.5: esvazia o cache do MuPDF entre páginas. Sem isso ele guarda tudo o que leu: as 34 folhas do PDF de
    44 MB do 23.24.000040466-4 levaram o Python a 1,8 GB (com a limpeza por página, pico de 760 MB)."""
    if fitz is not None:
        fitz.TOOLS.store_shrink(100)


def texto_pagina(pg):
    """Texto da página. Em prancha > A3 o "text" do PyMuPDF sai um item por linha (rótulo separado do valor): aqui as
    palavras são agrupadas em linhas por y (tolerância de meia altura da palavra) e ordenadas por x."""
    if not eh_prancha(pg):
        return pg.get_text("text") or ""
    linhas = []                                  # [y do centro da 1ª palavra, tolerância, [palavras]]
    for w in sorted(pg.get_text("words"), key=lambda w: w[1] + w[3]):
        cy, tol = (w[1] + w[3]) / 2, min(w[2] - w[0], w[3] - w[1]) / 2
        if linhas and abs(cy - linhas[-1][0]) <= max(tol, linhas[-1][1]):
            linhas[-1][2].append(w)
        else:
            linhas.append([cy, tol, [w]])
    return "\n".join(" ".join(w[4] for w in sorted(l[2], key=lambda w: w[0])) for l in linhas)


def formato_arquivo(dados, tipo=""):
    """Extensão provável do arquivo pelo conteúdo (e pelo tipo informado pelo SEI)."""
    if dados[:4] == b"%PDF":
        return "pdf"
    if dados[:4] == b"AC10" or dados[:3] == b"AC1":
        return "dwg"
    for magica, ext in ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG", "png"), (b"II*\x00", "tif"), (b"MM\x00*", "tif"),
                        (b"GIF8", "gif"), (b"BM", "bmp")):
        if dados.startswith(magica):
            return ext
    if dados[:4] == b"RIFF" and dados[8:12] == b"WEBP":
        return "webp"
    cabeca = dados[:200].decode("latin-1", errors="ignore")
    if re.match(r"\s*0\s*\r?\nSECTION", cabeca):
        return "dxf"
    t = (tipo or "").lower()
    for chave, ext in (("dwg", "dwg"), ("acad", "dwg"), ("dxf", "dxf"), ("spreadsheet", "xlsx"),
                       ("excel", "xls"), ("wordprocessing", "docx"), ("msword", "doc"), ("zip", "zip"),
                       ("jpeg", "jpg"), ("png", "png"), ("tiff", "tif"), ("kml", "kml"), ("kmz", "kmz")):
        if chave in t:
            return ext
    if dados[:2] == b"PK":                          # Office/ODF são zip: decide pelo conteúdo
        inicio = dados[:4000]
        for marca, ext in ((b"word/", "docx"), (b"xl/", "xlsx"), (b"application/vnd.oasis.opendocument.text", "odt"),
                           (b"application/vnd.oasis.opendocument.spreadsheet", "ods")):
            if marca in inicio:
                return ext
        return "zip"
    if dados[:4] == b"\xd0\xcf\x11\xe0":              # OLE2 sem tipo informado: Word ou Excel antigo
        return "doc" if b"W\x00o\x00r\x00d\x00D\x00o\x00c" in dados[:200000] else "xls"
    if dados[:5] == b"{\\rtf":
        return "rtf"
    return "bin"


FORMATOS_TEXTO = ("doc", "docx", "odt", "rtf")
FORMATOS_PLANILHA = ("xls", "xlsx", "ods")
MAX_CHARS_ESCRITORIO = 200_000                  # texto de um anexo Word/Excel (planilha grande: as primeiras linhas)


def _soffice(entrada, formato, pasta, timeout=300):
    perfil = Path(pasta) / ".lo_perfil"           # perfil próprio: não briga com outro LibreOffice aberto
    rodar_em_grupo(["nice", "-n", "10", "soffice", f"-env:UserInstallation=file://{perfil}", "--headless",
                    "--convert-to", formato, "--outdir", str(pasta), str(entrada)],
                   timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@medir_etapa("libreoffice")
def texto_de_escritorio(dados, fmt, *, limite_texto=MAX_CHARS_ESCRITORIO):
    """2026-11-07 (LibreOffice Writer e Tesseract instalados): texto de anexo Word/ODT/RTF, de planilha
    (cada aba vira linhas "a | b | c") e de imagem (OCR). Devolve "" se não deu.
    Para documentos de escritório, limite_texto=None mantém o texto integral."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        arq = Path(tmp) / f"anexo.{fmt}"
        arq.write_bytes(dados)
        try:
            if fmt in FORMATOS_TEXTO:
                _soffice(arq, "txt:Text", tmp)
                out = Path(tmp) / "anexo.txt"
                return corrigir_texto(out.read_text(encoding="utf-8-sig", errors="replace"))[:limite_texto] \
                    if out.exists() else ""
            if fmt in FORMATOS_PLANILHA:
                if fmt != "xlsx":
                    _soffice(arq, "xlsx", Path(tmp) / "x")
                    arq = Path(tmp) / "x" / "anexo.xlsx"
                    if not arq.exists():
                        return ""
                import openpyxl
                with closing(openpyxl.load_workbook(arq, read_only=True, data_only=True)) as wb:
                    linhas, total = [], 0
                    for ws in wb.worksheets:
                        linhas.append(f"=== Aba: {ws.title} ===")
                        for row in ws.iter_rows(values_only=True):
                            cel = [str(v).strip() for v in row if v not in (None, "")]
                            if cel:
                                l = " | ".join(cel)
                                linhas.append(l)
                                total += len(l)
                                if limite_texto is not None and total > limite_texto:
                                    linhas.append("[… planilha cortada: o resto está no arquivo original]")
                                    return "\n".join(linhas)
                    return "\n".join(linhas)
            if fmt in FORMATOS_IMAGEM and shutil.which("tesseract"):
                t = ""
                if OCR_SEGUNDOS_VARREDURA - _OCR_GASTO[0] <= 0:   # 2026-11-14 (revisão): fora do saldo de OCR da execução
                    print("      OCR: limite desta execução; a imagem fica sem texto")
                    return ""
                if fitz is not None:      # 2026-11-09.5: mesmo caminho do PDF, com o giro automático (foto de lado)
                    try:
                        with fitz.open(str(arq)) as im:
                            pdf = fitz.open("pdf", im.convert_to_pdf())
                        t = "\n".join((_ocr_com_saldo(pdf, range(len(pdf))) or ({}, None))[0].values())
                    except Exception as e:
                        print(f"      (OCR da imagem pelo PyMuPDF: {e})")
                if not t:
                    inicio = time.time()
                    try:
                        r = subprocess.run(["nice", "-n", "10", "tesseract", str(arq), "stdout", "-l", "por"],
                                           capture_output=True, text=True, timeout=180)
                    finally:
                        _OCR_GASTO[0] += time.time() - inicio
                    t = corrigir_texto(r.stdout or "")
                return t if len(PALAVRAS_PT.findall(t)) >= 5 else ""
        except Exception as e:
            print(f"      (leitura do anexo {fmt}: {e})")
    return ""


def guardar_original(doc_id, dados, formato):
    """Guarda o arquivo do anexo (para enviar pelo robô sem abrir o SEI e gerar imagens)."""
    limite = MAX_MB_ANEXO if formato in ("dwg", "dxf") else MAX_MB_GUARDAR   # 2026-10-25.1: DWG sempre guardado
    if not doc_id or len(dados) > limite * 1_000_000:
        return ""
    pasta = BASE / "cache_anexos"
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / f"{doc_id}.{formato}"
    try:
        gravar_atomico(arq, dados)
        return str(arq)
    except Exception:
        return ""


@medir_etapa("previa")
def guardar_previa(doc_id, dados, texto, original):
    """Guarda as páginas do PDF digitalizado ou desenho grande para gerar imagens na minuciosa."""
    if original or fitz is None or not doc_id or not ("pouco ou nenhum texto" in texto[:400] or "[Desenho/prancha" in texto[:200]):
        return {}
    try:
        pasta = BASE / "cache_anexos"
        pasta.mkdir(parents=True, exist_ok=True)
        arq = pasta / f"{doc_id}_previa.pdf"
        gravar_atomico(arq, dados)
        return {"previa": str(arq)}
    except Exception as e:
        print(f"      (prévia das páginas: {e})")
        return {"previa_tentada": True}


def ocr_disponivel():
    """Tesseract com português instalado (sudo apt install tesseract-ocr tesseract-ocr-por)."""
    return fitz is not None and shutil.which("tesseract") is not None


PALAVRAS_PT = re.compile(r"\b(de|da|do|que|para|com|os|as|em|no|na|ao|por|se)\b", re.I)


def dpi_ocr(rect, maximo=200, megapixels=12):
    """dpi do OCR: até `maximo`, mas a imagem da página não passa de `megapixels` (foto 4000×3000 sem DPI vira página
    de 1,4 × 1 m: a 200 dpi seriam 480 Mpx, ~1,4 GB por giro, e o Pi travava)."""
    polegadas2 = max(rect.width * rect.height, 1) / 72 ** 2
    return max(1, min(maximo, int((megapixels * 1e6 / polegadas2) ** 0.5)))


def _ocr_com_saldo(pdf, indices, chave=None):
    """ocr_das_paginas dentro do saldo de OCR desta execução (OCR_SEGUNDOS_VARREDURA), somando o tempo gasto em
    _OCR_GASTO como ler_digitalizados. None = sem saldo (nada lido; o documento fica sem marca de OCR).
    2026-11-30: com `chave`, sem saldo ainda devolve as páginas já guardadas no cache_ocr (não se perdem)."""
    # 2026-12-07.19: também o teto por processo; sem ele, 25 PDFs digitalizados de um processo comiam os 30 min da noite
    saldo = min(OCR_SEGUNDOS_VARREDURA - _OCR_GASTO[0], OCR_SEGUNDOS_PROCESSO - _OCR_PROCESSO[0])
    if saldo <= 0:
        feitas = _ocr_feitas(chave)
        if not feitas:
            return None
        pendentes = [i for i in indices if str(i) not in feitas]
        return {i: feitas[str(i)] for i in indices if feitas.get(str(i))}, (pendentes[0] if pendentes else None)
    inicio = time.time()
    try:
        return ocr_das_paginas(pdf, indices, saldo, chave=chave)
    finally:
        _OCR_GASTO[0] += time.time() - inicio
        _OCR_PROCESSO[0] += time.time() - inicio


def _ocr_pagina(pg):
    tp = pg.get_textpage_ocr(language="por", dpi=dpi_ocr(pg.rect), full=True)   # guardar a referência: inline, o PyMuPDF a descarta antes de ler
    return corrigir_texto(pg.get_text("text", textpage=tp))


OCR_CACHE_VERSAO = 1             # 2026-11-30: muda quando o leitor muda (páginas guardadas deixam de valer)


def _ocr_arquivo(chave):
    return BASE / "cache_ocr" / f"{chave}_v{OCR_CACHE_VERSAO}.json" if chave else None


def _ocr_feitas(chave):
    """{índice (str): texto, "" = página tentada sem texto} já lidas por OCR deste PDF (cache_ocr/)."""
    arq = _ocr_arquivo(chave)
    try:
        feitas = json.loads(arq.read_text(encoding="utf-8")) if arq else {}
    except (OSError, ValueError):
        return {}                                # cache descartável: o OCR recomeça e o regrava
    return feitas if isinstance(feitas, dict) else {}


@medir_etapa("ocr")
def ocr_das_paginas(pdf, indices, segundos=OCR_SEGUNDOS, chave=None):
    """OCR das páginas `indices` (0-based) de um PDF digitalizado (pode ter erros; manuscrito quase não sai).
    Devolve ({índice: texto}, índice da página onde parou ou None). Para ao passar de OCR_PAGINAS páginas ou
    OCR_SEGUNDOS (2026-11-09.5; antes eram só as 8 primeiras páginas).
    2026-11-07: página escaneada de lado ou de cabeça para baixo (poucas palavras do português na leitura normal)
    é lida de novo girada 90°, 180° e 270°, e fica a leitura com mais palavras.
    2026-11-30: com `chave` (sha1 do PDF), cada página lida fica em cache_ocr/ e a próxima leitura retoma das que faltam;
    o arquivo some quando o documento termina."""
    feitas, arq = _ocr_feitas(chave), _ocr_arquivo(chave)
    saida, ini = {i: feitas[str(i)] for i in indices if feitas.get(str(i))}, time.time()
    for k, i in enumerate([i for i in indices if str(i) not in feitas]):
        if k >= OCR_PAGINAS or time.time() - ini > min(segundos, OCR_SEGUNDOS):
            return saida, i
        liberar_mupdf()
        try:
            pg = pdf[i]
            giro0 = pg.rotation
            t, rot = _ocr_pagina(pg), 0
            if len(PALAVRAS_PT.findall(t)) < max(8, len(t) // 200):
                melhor = (len(PALAVRAS_PT.findall(t)), t, 0)
                try:
                    for g in (90, 180, 270):
                        pg.set_rotation((giro0 + g) % 360)
                        tg = _ocr_pagina(pg)
                        melhor = max(melhor, (len(PALAVRAS_PT.findall(tg)), tg, g))
                finally:
                    pg.set_rotation(giro0)
                _, t, rot = melhor
        except Exception as e:
            print(f"      Falha no OCR da página {i + 1}: {e}")
            if not arq:
                return saida, i
            if feitas.get("falha") != i:
                feitas["falha"] = i
                arq.parent.mkdir(parents=True, exist_ok=True)
                gravar_atomico(arq, json.dumps(feitas, ensure_ascii=False))
                return saida, i
            t = ""
        if t.strip():
            saida[i] = f"{t.strip()}" if rot == 0 else f"[girada {rot}°]\n{t.strip()}"
        if arq:
            feitas.pop("falha", None)
            feitas[str(i)] = saida.get(i, "")
            arq.parent.mkdir(parents=True, exist_ok=True)
            gravar_atomico(arq, json.dumps(feitas, ensure_ascii=False))
    if arq:
        arq.unlink(missing_ok=True)
    return saida, None


OCR_ADIADO = "[OCR adiado na coleta leve]"
OCR_SEM_SALDO = "[OCR adiado por limite de tempo]"


@medir_etapa("texto_pdf")
def pdf_para_texto(dados, *, leve=False):
    """Texto do PDF. Com o PyMuPDF, lê melhor desenhos (carimbo, notas) e informa o tamanho das
    folhas; sem texto suficiente, indica digitalizado ou desenho (as imagens vêm depois)."""
    if fitz is not None:
        try:
            with closing(fitz.open(stream=dados, filetype="pdf")) as pdf:
                paginas, grandes, grande = [], 0, []
                for pg in pdf:
                    paginas.append(corrigir_texto(texto_pagina(pg)).strip())
                    liberar_mupdf()
                    grande.append(max(pg.rect.width, pg.rect.height) > A3_PONTOS * 1.05)
                    grandes += grande[-1]
                n = len(paginas)
                total = sum(len(p) for p in paginas)
                avisos, ocr, parou, tentou = [], {}, None, False
                # 2026-11-09.5: OCR por página (página sem texto no meio de páginas com texto também); prancha > A3 vai como imagem
                vazias = [i for i, t in enumerate(paginas) if len(t) < TEXTO_MINIMO_PAGINA and not grande[i]]
                if vazias and leve:
                    avisos.append(OCR_ADIADO)
                if vazias and not leve and ocr_disponivel():
                    r = _ocr_com_saldo(pdf, vazias, chave=hashlib.sha1(dados).hexdigest())
                    if r is not None:
                        (ocr, parou), tentou = r, True
                    else:
                        avisos.append(OCR_SEM_SALDO)
                texto = "\n\n".join(f"--- página {i}{' (OCR)' if ocr.get(i - 1) else ''} ---\n{ocr.get(i - 1) or t}"
                                    for i, t in enumerate(paginas, 1))
                if grandes:
                    avisos.append(f"[Desenho/prancha: {grandes} de {n} folha(s) maiores que A3; texto reagrupado por linha]")
                if total < TEXTO_MINIMO_PAGINA * n:
                    avisos.append(f"[PDF de {n} página(s) com pouco ou nenhum texto: digitalizado ou desenho; "
                                  "veja as imagens das páginas, se houver]")
                if tentou:                            # 2026-10-24.8: digitalizado datilografado sai bem no OCR
                    if any(ocr.values()):
                        avisos.append("[Texto das páginas marcadas (OCR) lido por OCR: pode ter erros; confira na imagem da página]")
                    else:                             # a marca evita reler o documento (cache_valido) sem fim
                        avisos.append("[OCR tentado: nenhum texto reconhecido]")
                    if parou is not None:
                        avisos.append(f"[OCR parou na página {parou + 1} de {n}: limite de {OCR_PAGINAS} páginas ou {OCR_SEGUNDOS} s]")
                return "\n".join(avisos + ([texto] if texto else []))
        except Exception:
            pass                                     # cai para o pypdf
    if PdfReader is None:
        return "[pypdf não instalado: não foi possível extrair o texto do PDF]"
    try:
        leitor = PdfReader(io.BytesIO(dados))
        paginas = [corrigir_texto(p.extract_text() or "").strip() for p in leitor.pages]
        if not any(paginas):
            return f"[PDF de {len(paginas)} página(s) sem texto extraível — provavelmente digitalizado]"
        return "\n\n".join(f"--- página {i} ---\n{t}" for i, t in enumerate(paginas, 1))
    except Exception as e:
        return f"[Erro ao ler PDF: {e}]"


def sei_url(url):
    from urllib.parse import urlsplit
    u = urlsplit(url or "")
    return u.scheme == "https" and u.hostname == SEI_HOST


def baixar_direto(url, cabecalhos, limite):
    """Baixa em partes, no Python, com os cookies da sessão do Chrome; desiste ao passar de `limite` bytes.
    Devolve (tipo, bytes) ou (motivo, None)."""
    import urllib.request
    abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open   # o Chrome do SEI não usa proxy
    with abrir(urllib.request.Request(url, headers=cabecalhos), timeout=120) as r:
        from urllib.parse import urlsplit
        if urlsplit(r.geturl()).netloc != urlsplit(url).netloc:   # redirecionado para outro host (agy r5 A2)
            return "link fora do SEI: não baixado", None
        tipo = (r.headers.get("content-type") or "").lower()
        tam = int(r.headers.get("content-length") or 0)
        if tam > limite:
            return f"arquivo grande ({tam / 1e6:.0f} MB): abrir no SEI", None
        partes, total = [], 0
        while True:
            parte = r.read(1 << 20)
            if not parte:
                break
            total += len(parte)
            if total > limite:
                return f"arquivo grande (mais de {total / 1e6:.0f} MB): abrir no SEI", None
            partes.append(parte)
    return tipo, b"".join(partes)


async def buscar_arquivo(frame, url, limite_mb=MAX_MB_ANEXO):
    """Baixa o arquivo de um anexo com a sessão do SEI. Devolve (tipo, bytes) ou (motivo, None).
    2026-11-14.5: o download sai do Chrome. Antes, um fetch dentro da página juntava o arquivo e o devolvia em base64
    pelo Playwright: um PDF de 44 MB (23.24.000040466-4, doc 11211590) levou a aba a 4,2 GB e travou o Pi (14/11).
    Agora o Python baixa direto, em partes, com os cookies da sessão: a aba não toca nos bytes."""
    limite = min(limite_mb, MAX_MB_MEMORIA) * 1_000_000
    if not sei_url(url):                         # link de documento apontando para fora: sem cookie nem Referer (agy r5 A2)
        return "link fora do SEI: não baixado", None
    try:
        cookies = await frame.page.context.cookies(url)
        cabecalhos = {"Cookie": "; ".join(f"{c['name']}={c['value']}" for c in cookies),
                      "User-Agent": await avaliar(frame, "navigator.userAgent"), "Referer": frame.url}
        return await asyncio.to_thread(baixar_direto, url, cabecalhos, limite)
    except Exception as e:
        return f"erro ao baixar ({e})", None


JS_LINKS_ANEXO = r"""() => {
    const urls = [];
    const add = u => { if (u && !/^javascript|^#|^about/i.test(u)) { try { urls.push(new URL(u, location.href).href); } catch (e) {} } };
    document.querySelectorAll('a').forEach(a => {
        add(a.getAttribute('href'));
        const m = (a.getAttribute('onclick') || '').match(/['"]([^'"]*controlador\.php\?[^'"]+)['"]/);
        if (m) add(m[1]);
    });
    document.querySelectorAll('iframe, embed, object').forEach(e => add(e.getAttribute('src') || e.getAttribute('data')));
    // 2026-10-24.8: decide pela ação do endereço. Os botões da barra (Incluir Documento, Alterar Processo,
    // Consultar Documento) levam "acao_origem=arvore_visualizar" e passavam no filtro: o robô baixava a tela
    // "Gerar Documento" no lugar do anexo (208 casos em 03/10/2026).
    const acaoDe = u => { try { return new URL(u).searchParams.get('acao') || ''; } catch (e) { return ''; } };
    return [...new Set(urls)].filter(u => {
        const acao = acaoDe(u);
        if (!acao) return /download|anexo|exibir|visualizar/i.test(u);
        if (/escolher|alterar|consultar|cadastrar|gerar|arvore|procedimento|enviar|concluir|excluir|assinar|ciencia|anotacao|bloco|marcador|acompanhamento/i.test(acao)) return false;
        return /documento_download_anexo|download|anexo|exibir|visualizar/i.test(acao);
    });
}"""


async def anexo_do_quadro(vis, doc_id="", *, leve=False):
    """Documentos externos: procura o endereço do arquivo no link 'Clique aqui...' (href ou
    onclick) e nos quadros/embeds, e baixa pela própria página. Devolve dict tipo/texto ou None."""
    motivo = None
    for fr in descendentes(vis):
        try:
            urls = await avaliar(fr, JS_LINKS_ANEXO)
        except Exception:
            urls = []
        for url in urls:
            tipo, dados = await buscar_arquivo(fr, url)
            if dados is None:
                motivo = tipo
                continue
            if "html" in tipo and dados[:4] != b"%PDF" and (len(dados) < 20000 or b"infra_js" in dados[:8000]
                                                             or b"<title>SEI" in dados[:8000]):
                continue       # página do SEI (intermediária ou tela da barra), não é o arquivo
            fmt = formato_arquivo(dados, tipo)
            original = guardar_original(doc_id, dados, fmt)
            extra = {"original": original, "formato": fmt, "tamanho": len(dados)}
            if fmt == "pdf":
                txt = pdf_para_texto(dados, leve=leve)
                return {"tipo": "pdf", "texto": txt, **extra, **guardar_previa(doc_id, dados, txt, original)}
            escritorio = fmt in FORMATOS_TEXTO + FORMATOS_PLANILHA and len(dados) <= MAX_MB_GUARDAR * 1_000_000
            imagem = fmt in FORMATOS_IMAGEM
            # 2026-11-30: guarda o anexo sem marcar o leitor como tentado.
            if leve and (escritorio or imagem):
                motivo = "conversão adiada na coleta leve"
                return {"tipo": "nao_lido", "texto": f"[{motivo}]", "motivo": motivo,
                        "conversao_pendente": True, "imagem": imagem, **extra}
            if escritorio:
                txt = await asyncio.to_thread(texto_de_escritorio, dados, fmt)
                if txt.strip():
                    rotulo = "Planilha" if fmt in FORMATOS_PLANILHA else "Documento"
                    return {"tipo": fmt, "texto": f"[{rotulo} {fmt.upper()} convertido em texto pelo robô]\n{txt}",
                            **extra}
            if imagem:
                ocr = await asyncio.to_thread(texto_de_escritorio, dados, fmt) if len(dados) <= 15_000_000 else ""
                if ocr.strip():           # foto de documento: texto por OCR + a figura continua em documentos/
                    return {"tipo": "imagem_ocr", "imagem": True, **extra,
                            "texto": "[Imagem lida por OCR: pode ter erros; confira na figura em documentos/]\n" + ocr}
                motivo = f"imagem ({fmt}): o Claude Code olha pela figura em documentos/"
                return {"tipo": "nao_lido", "texto": f"[Imagem {fmt.upper()} ({len(dados) / 1e6:.1f} MB): sem texto; "
                        "veja a figura salva em documentos/, se houver]", "motivo": motivo, "imagem": True,
                        "leitor_novo_tentado": True, **extra}
            if fmt in ("dwg", "dxf"):
                motivo = f"desenho {fmt.upper()} ({len(dados) / 1e6:.1f} MB): lido na análise profunda (sei_dwg)"
                return {"tipo": "nao_lido", "texto": f"[Arquivo de CAD {fmt.upper()} ({len(dados) / 1e6:.1f} MB) guardado. "
                        "Camadas, textos, cotas, áreas e imagem são extraídos na análise profunda "
                        "(documentos/NNN_dwg.txt).]", "motivo": motivo, "desenho": True, **extra}
            nome = tipo.split(";")[0] or "desconhecido"
            motivo = f"formato não legível ({fmt}, {nome}): abrir no SEI"
            return {"tipo": "nao_lido", "texto": f"[{motivo}]", "motivo": motivo, "leitor_novo_tentado": True, **extra}
    return {"tipo": "nao_lido", "texto": f"[{motivo}]", "motivo": motivo} if motivo else None


@medir_etapa("documentos_navegador")
async def ler_documento(page, arvore, doc, estado, timeout=TIMEOUT_DOC, *, leve=False):
    antes = urls_vis(page)
    nova_leitura(estado)
    estado["alerta_doc"] = None
    await clicar(arvore.locator(f"#anchor{doc['id']}"))
    vis = await esperar_troca(page, antes, estado, timeout)
    if estado["alerta_doc"]:
        return {"tipo": "sem_acesso", "texto": f"[Sem acesso: o SEI avisou: {estado['alerta_doc'][:150]}]"}
    if not vis:
        return None
    texto = await texto_do_frame(vis)
    if len(texto) < 600 and SEM_ACESSO.search(texto):
        return {"tipo": "sem_acesso", "texto": f"[Sem acesso: {texto.strip()[:150]}]"}
    externo = "clique aqui para visualizar" in texto.lower()
    if len(texto) > 60 and not externo:
        return {"tipo": "html", "texto": texto}
    await asyncio.sleep(2)
    for dados in list(estado["pdfs"].values()):
        if dados[:4] == b"%PDF":
            txt, original = pdf_para_texto(dados, leve=leve), guardar_original(doc["id"], dados, "pdf")
            return {"tipo": "pdf", "texto": txt, "formato": "pdf", "tamanho": len(dados), "original": original,
                    **guardar_previa(doc["id"], dados, txt, original)}
    anexo = await anexo_do_quadro(vis, doc["id"], leve=leve)
    if anexo:
        return anexo
    return {"tipo": "nao_lido",
            "texto": "[Não foi possível ler: pode ser planilha, imagem ou arquivo não-PDF. Abrir manualmente.]"}


INTERNO_SEI = re.compile(r"refer[êe]ncia:\s*processo", re.I)   # rodapé dos documentos internos


def pdf_com_ocr_pendente(t):
    if not t or t.get("tipo") != "pdf":
        return False
    texto = t.get("texto", "")
    return texto.startswith((OCR_ADIADO, OCR_SEM_SALDO)) or ("[ocr parou" in texto[:600].lower() and ocr_disponivel())


def pdf_local(t):
    for campo in ("original", "previa"):
        if t.get(campo) and (arq := Path(t[campo])).is_file():
            return arq
    return None


def erro_leitura_pdf(texto):
    return str(texto).lstrip().startswith(("[Erro ao ler PDF", "[pypdf não instalado:"))


def cache_valido(t, *, leve=False):
    """True se o texto em cache não precisa ser relido: documento interno assinado,
    anexo (PDF externo), digitalizado ou arquivo em formato não legível. Documento
    interno do SEI ainda sem assinatura pode ser editado, então é relido."""
    if not t or t.get("assinado") is False or erro_leitura_pdf(t.get("texto")):
        return False
    tipo, texto = t.get("tipo"), t.get("texto", "").lower()
    if t.get("conversao_pendente"):
        return leve
    if leve and tipo == "pdf" and (t.get("texto", "").startswith((OCR_ADIADO, OCR_SEM_SALDO)) or "[ocr parou" in texto[:600]):
        return True                         # 2026-11-30: conserva o texto parcial do OCR já feito
    if pdf_com_ocr_pendente(t):
        try:
            return pdf_local(t) is not None  # a coleta completa retoma o OCR no arquivo guardado
        except OSError:
            return False
    if tipo == "html" or (tipo == "pdf_processo" and INTERNO_SEI.search(texto)):
        return "assinado eletronicamente" in texto
    if tipo == "pdf" and fitz is not None and "pouco ou nenhum texto" in texto[:400] and not (
            t.get("original") or t.get("previa") or t.get("previa_tentada")):
        return False                         # digitalizado grande de antes da prévia: relido uma vez para ter as imagens
    if tipo == "pdf" and ocr_disponivel() and "pouco ou nenhum texto" in texto[:400] and "[desenho/prancha" not in texto[:400] \
            and "ocr" not in texto[:600]:
        return False                         # 2026-11-09.5: lido antes do OCR (ou sem marca de OCR tentado): relê uma vez
    if tipo in ("pdf_processo", "pdf", "digitalizado") or tipo in LIDOS:
        return True
    if tipo == "nao_lido" and not t.get("leitor_novo_tentado") and (
            t.get("formato") in FORMATOS_TEXTO + FORMATOS_PLANILHA or (t.get("imagem") and shutil.which("tesseract"))):
        return False                         # 2026-11-07: Word/Excel/imagem de antes do Writer e do OCR: relê uma vez
    if tipo == "nao_lido" and "text/html" in t.get("motivo", "") and t.get("tentativas", 0) < 3:
        return False                         # 2026-10-24.8: era a tela do SEI baixada no lugar do anexo: baixa de novo
    if tipo == "nao_lido" and eh_cad(t) and not (t.get("original") and Path(t["original"]).exists()):
        return False                         # 2026-10-25.1: DWG/DXF sem o arquivo guardado (antes não guardava): baixa
    return tipo == "nao_lido" and ("formato não legível" in t.get("motivo", "") or bool(t.get("desenho"))
                                   or bool(t.get("imagem")))


def eh_cad(t):
    """Registro de leitura (cache_docs ou documento do dados.json) de um arquivo DWG/DXF."""
    return (t.get("formato") in ("dwg", "dxf")
            or bool(re.search(r"application/acad|\b(dwg|dxf)\b", t.get("motivo") or t.get("motivo_leitura") or "", re.I)))


def ler_cache(doc_id):
    arq = BASE / "cache_docs" / f"{doc_id}.json"
    try:
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None
    except Exception:
        return None


def completar_ocr_local(docs):
    """Completa o OCR de anexos guardados e devolve os IDs que precisam ser baixados por erro de leitura local."""
    falhas = set()
    for doc in docs:
        if doc["riscado"] or doc.get("pular") or documento_editavel(doc):
            continue
        i = doc["id"]
        t = ler_cache(i)
        if not pdf_com_ocr_pendente(t) or t.get("assinado") is False:
            continue
        try:
            arq = pdf_local(t)
            if arq is None:
                continue
            if _OCR_GASTO[0] >= OCR_SEGUNDOS_VARREDURA or _OCR_PROCESSO[0] >= OCR_SEGUNDOS_PROCESSO:
                break                         # os registros pendentes ficam para a próxima coleta
            print(f"      OCR local (sem baixar de novo): {doc['texto']}")
            texto = pdf_para_texto(arq.read_bytes(), leve=False)
            if erro_leitura_pdf(texto):
                raise ValueError(texto)
            gravar_json_atomico(BASE / "cache_docs" / f"{i}.json", {**t, "texto": texto})
        except Exception as e:
            falhas.add(i)
            print(f"      (OCR local de {doc['texto']}: {e})")
    return falhas


def _ocr_processo_pendente(texto):
    """Inclui as páginas que ficaram sem tempo antes mesmo de iniciar o OCR."""
    cabecalho = texto[:600]
    return ("[OCR parou" in cabecalho or
            ("[OCR tentado" not in cabecalho and "[Texto das páginas marcadas (OCR)" not in cabecalho
             and SEM_TEXTO in texto and re.search(r"^--- página \d+ do PDF ---\n" + re.escape(SEM_TEXTO),
                                                 texto, re.M) is not None))


def tem_ocr_local_pendente(docs, numero=None):
    """Verifica se algum PDF da última coleta ainda pode retomar o OCR pelo cache."""
    pdf_processo = numero and (BASE / "cache_pdf" / f"{slug(numero)}.pdf").is_file()
    for doc in docs:
        if pdf_processo and doc.get("tipo") in ("pdf_processo", "digitalizado") and doc.get("id"):
            pendente = doc.get("ocr_pendente")
            if pendente is None:  # registro antigo, sem o campo calculado na gravação
                pendente = _ocr_processo_pendente((ler_cache(doc["id"]) or {}).get("texto", ""))
            if pendente and ocr_disponivel() and not documento_editavel(doc):
                return True
        if doc.get("tipo") != "pdf" or not (doc.get("original") or doc.get("previa")) or documento_editavel(doc):
            continue
        t = ler_cache(doc["id"])
        if pdf_com_ocr_pendente(t) and cache_valido(t):
            return True
    return False


def renovar_anexos(t):
    """2026-11-15 (revisão 2): anexo guardado reaproveitado ganha data nova (a limpeza apaga os parados há muito)."""
    for k in ("original", "previa"):
        try:
            if t.get(k):
                os.utime(t[k])
        except OSError:
            pass


def docs_pendentes(docs, *, leve=False, falhas_ocr=()):
    """Documentos da árvore que precisam ser abertos no navegador."""
    return [d for d in docs if not d["riscado"] and not d.get("pular")
            and (documento_editavel(d) or d["id"] in falhas_ocr or not cache_valido(ler_cache(d["id"]), leve=leve))]


def coletado_em_outra_caixa(docs):
    """O cache_docs é comum às 4 caixas: algum documento já lido (em qualquer caixa) = processo já coletado."""
    return any(cache_valido(ler_cache(d["id"])) for d in docs if not d["riscado"] and not d.get("pular"))


def marcar_restrito_sem_leitura(reg, textos):
    """m10 (20/11/2026): nenhum documento abriu e algum deu "sem acesso" → trata como restrito (o portão do robô
    só mostra o processo a quem tem caixa por onde ele tramitou)."""
    tipos = [t.get("tipo") for t in textos.values()]
    if not reg.get("acesso_restrito") and "sem_acesso" in tipos and not any(t in LIDOS for t in tipos):
        reg["acesso_restrito"] = "sem acesso a nenhum documento"


async def ler_um_a_um(page, arvore, numero, docs, estado, rapido=False, ja_falharam=(), *, leve=False, falhas_ocr=()):
    """Abre no navegador só os documentos sem cache válido; os demais vêm de cache_docs.
    rapido=True (processo fora da unidade ou restrito): espera menos e não repete.
    Em qualquer caso, se os primeiros documentos tentados não abrem e nenhum foi lido,
    para de tentar: o processo é restrito/sigiloso para a unidade."""
    textos, pendentes = {}, []
    for doc in docs:
        if doc["riscado"]:       # antes do cache: documento cancelado depois de lido
            textos[doc["id"]] = {"tipo": "cancelado", "texto": "[Documento cancelado no SEI.]"}
            continue
        if doc.get("pular"):
            textos[doc["id"]] = texto_pulado(doc)
            continue
        t = ler_cache(doc["id"])
        if doc["id"] not in falhas_ocr and not documento_editavel(doc) and cache_valido(t, leve=leve):
            textos[doc["id"]] = t
            renovar_anexos(t)
        else:
            pendentes.append(doc)
    espera = TIMEOUT_DOC_RAPIDO if rapido else TIMEOUT_DOC
    tentativas = 0 if rapido else TENTATIVAS
    seguidos_sem, lidos = 0, sum(1 for t in textos.values() if t.get("tipo") in LIDOS)
    for i, doc in enumerate(pendentes, 1):
        arq_cache = BASE / "cache_docs" / f"{doc['id']}.json"
        if rapido and seguidos_sem >= SEM_ACESSO_SEGUIDOS and not lidos:
            for resto in pendentes[i - 1:]:
                textos[resto["id"]] = {"tipo": "sem_acesso", "texto": "[Sem acesso: processo restrito ou sigiloso "
                                       "para a unidade; documento não tentado]"}
            print(f"      {seguidos_sem} documentos seguidos sem acesso: processo restrito/sigiloso, "
                  f"os outros {len(pendentes) - i + 1} não foram tentados")
            break
        print(f"      [{i}/{len(pendentes)}] {doc['texto']}")
        r = None
        # Documento que já não abriu numa coleta anterior: espera curta e sem repetir (antes eram até
        # 3 x 45 s com reabertura do processo — a maior parte do tempo das varreduras longas).
        falhou_antes = doc["id"] in ja_falharam
        espera_doc, tentativas_doc = (TIMEOUT_DOC_RAPIDO, 0) if falhou_antes else (espera, tentativas)
        for tentativa in range(tentativas_doc + 1):
            r = await ler_documento(page, arvore, doc, estado, espera_doc, leve=leve)
            if r or estado.get("alerta_doc"):
                break
            if tentativa < tentativas_doc:
                arvore = await reabrir(page, numero, estado)
        if not r and estado.get("alerta_doc"):
            r = {"tipo": "sem_acesso", "texto": f"[Sem acesso: o SEI avisou: {estado['alerta_doc'][:150]}]"}
        r = r or {"tipo": "nao_abriu", "texto": "[Documento não abriu: sem acesso ou restrito]"}
        if erro_leitura_pdf(r.get("texto")):
            r.update(tipo="nao_abriu", motivo="PDF com erro de leitura")
        if r["tipo"] in ("sem_acesso", "nao_abriu"):
            seguidos_sem += 1
        else:
            seguidos_sem, lidos = 0, lidos + 1
        if documento_editavel(doc) and r["tipo"] in LIDOS:
            r = {**r, "assinado": False}
            gravar_json_atomico(arq_cache, r)
        elif r.get("tipo") == "nao_lido" and "text/html" in r.get("motivo", ""):
            # 2026-11-09.5: o mesmo anexo vinha como tela do SEI a cada coleta; após 3 tentativas vale o registro
            r["tentativas"] = (ler_cache(doc["id"]) or {}).get("tentativas", 0) + 1
            gravar_json_atomico(arq_cache, r)
        elif cache_valido(r, leve=leve):
            gravar_json_atomico(arq_cache, r)
        textos[doc["id"]] = r
        await asyncio.sleep(PAUSA if not rapido else 0.5)
    return textos


JS_HISTORICO = r"""() => {
    const linhas = [];
    const dica = td => { const el = td.querySelector('[title]'); return el ? el.getAttribute('title').trim() : ''; };
    document.querySelectorAll('table tr').forEach(tr => {
        const tds = [...tr.querySelectorAll('td')];
        const c = tds.map(td => td.innerText.replace(/\s+/g, ' ').trim());
        if (c.length >= 4 && /^\d{2}\/\d{2}\/\d{4}/.test(c[0]))
            linhas.push({data: c[0], unidade: c[1], usuario: c[2], descricao: c.slice(3).join(' '),
                         unidade_nome: dica(tds[1]), usuario_nome: dica(tds[2])});
    });
    return linhas;
}"""


async def historico_nos_quadros(page):
    melhor = []
    for n in FRAMES_VIS:
        f = achar_frame(page, n)
        if not f:
            continue
        for fr in descendentes(f):
            try:
                linhas = await avaliar(fr, JS_HISTORICO)
                if len(linhas) > len(melhor):
                    melhor = linhas
            except Exception:
                pass
    return melhor


JS_TOTAL_HISTORICO = r"""() => {
    for (const c of document.querySelectorAll('caption, .infraCaption')) {
        const m = (c.innerText || c.textContent || '').match(/\(([\d.]+)\s+registro/i);
        if (m) return parseInt(m[1].replace(/\./g, ''), 10);
    }
    return null;
}"""


def chave_linha(l):
    return (l.get("data"), l.get("unidade"), l.get("usuario"), l.get("descricao"))


def emendar_historico(linhas, anteriores, k=ANCORA_ANDAMENTOS):
    """O histórico vem do mais recente para o mais antigo. Se os k andamentos mais recentes da coleta
    anterior aparecem em sequência nas linhas já lidas, o resto é igual ao que já temos: devolve
    (linhas novas + andamentos anteriores, quantidade de novas). Senão, None."""
    if not anteriores or not linhas:
        return None
    k = max(1, min(k, len(anteriores)))
    ancora = [chave_linha(a) for a in anteriores[:k]]
    chaves = [chave_linha(l) for l in linhas]
    for i in range(0, len(chaves) - k + 1):
        if chaves[i:i + k] == ancora:
            return linhas[:i] + list(anteriores), i
    return None


async def historico_com_erro_do_sei(page):
    """23/12/2026: em alguns processos o próprio SEI responde "Erro aplicando histórico." numa página; esperar não adianta."""
    for n in FRAMES_VIS:
        f = achar_frame(page, n)
        for fr in descendentes(f) if f else ():
            try:
                if await avaliar(fr, "() => /Erro aplicando hist[óo]rico/i.test((document.body || {}).innerText || '')"):
                    return True
            except Exception:
                pass
    return False


async def total_do_historico(page):
    """Total de andamentos que o SEI informa na legenda da tabela ("N registros"), se houver."""
    total = None
    for n in FRAMES_VIS:
        f = achar_frame(page, n)
        if not f:
            continue
        for fr in descendentes(f):
            try:
                v = await avaliar(fr, JS_TOTAL_HISTORICO)
                if v:
                    total = max(total or 0, int(v))
            except Exception:
                pass
    return total


@medir_etapa("andamentos")
async def ler_andamentos(page, arvore, estado, anteriores=None, repetidas_antes=0):
    """Lê o histórico completo. Com 'anteriores' (andamentos da última coleta), para de paginar assim
    que encontra o último andamento já conhecido e completa com os anteriores. Confere com o total
    de registros do SEI, quando ele aparece; se não bater, lê tudo como antes."""
    estado["alerta_doc"] = None
    estado["historico_parada"] = None
    estado["historico_repetidas"] = 0
    estado["historico_confirmado"] = False
    estado["historico_incompleto"] = None
    link = arvore.locator("a:has-text('Consultar Andamento')").first
    if not await contar_na_tela(link):
        return []
    antes = urls_vis(page)
    await clicar(link)
    if not await esperar_troca(page, antes, estado):
        return []
    completo = await procurar(page, ["a:has-text('histórico completo')", "a:has-text('Histórico Completo')"], 3)
    if completo:
        antes = urls_vis(page)
        await completo.click()
        await esperar_troca(page, antes, estado, timeout=20)
    linhas = await historico_nos_quadros(page)
    if completo:          # 2026-11-30.5: histórico com 400+ andamentos demora a abrir; antes saíam só os 15 do resumo
        fim = time.time() + 60
        while len(linhas) < 50 and (await total_do_historico(page) or 0) > len(linhas) and time.time() < fim:
            await asyncio.sleep(2)
            checar_sessao(page, estado)
            linhas = await historico_nos_quadros(page)
    if not linhas and await historico_com_erro_do_sei(page):
        print("      o SEI deu erro ao abrir o histórico: " + (
            f"mantidos os {len(anteriores)} andamentos da coleta anterior" if anteriores else "nenhum andamento lido"))
        estado["historico_incompleto"] = datetime.now().isoformat(timespec="seconds")
        return list(anteriores or [])
    tentar_parada = bool(PARAR_NO_CONHECIDO and anteriores)
    # 22/12/2026: lido já na 1ª página. No fim, com o SEI lento, a tela em branco não traz o total e o corte passava calado
    total_inicial = await total_do_historico(page)

    async def parar_aqui(pagina):
        nonlocal tentar_parada
        if not tentar_parada:
            return None
        r = emendar_historico(linhas, anteriores)
        if not r:
            return None
        emendado, novas = r
        total = await total_do_historico(page)
        esperado = len(emendado) + repetidas_antes
        if total is not None and total != esperado:
            print(f"      histórico: ponto de parada achado, mas o SEI informa {total} registros e a soma deu "
                  f"{esperado}; lendo tudo")
            tentar_parada = False
            return None
        estado["historico_parada"] = {"pagina": pagina, "novas": novas, "total_sei": total}
        estado["historico_repetidas"] = repetidas_antes
        estado["historico_confirmado"] = total is not None
        if pagina > 1 or len(emendado) > 100:
            print(f"      histórico: {novas} andamento(s) novo(s); parou na página {pagina} "
                  f"(o resto, {len(emendado) - novas}, veio da coleta anterior)")
        return emendado

    pronto = await parar_aqui(1)
    if pronto is not None:
        return pronto
    repetidas, erro_do_sei = 0, False
    # O histórico completo vem em páginas de 100: segue para as próximas (antes, só a 1ª era lida).
    if len(linhas) >= 50 and len(linhas) % 50 == 0:
        chave = chave_linha
        vistas = {chave(l) for l in linhas}
        pagina = 1
        for _ in range(MAX_PAGINAS_HISTORICO):
            prox = await procurar(page, SELETORES_PROXIMA_PAGINA, 2)
            if not prox:
                break
            primeira = chave(linhas[-1])
            await clicar(prox)
            novas = []
            fim = time.time() + 60               # 22/12/2026: com 20 s, 62 processos ficaram sem os andamentos mais antigos
            while time.time() < fim:
                await asyncio.sleep(1)
                checar_sessao(page, estado)
                novas = await historico_nos_quadros(page)
                if novas and chave(novas[-1]) != primeira and chave(novas[0]) not in vistas:
                    break
                if not novas and await historico_com_erro_do_sei(page):
                    print("      o SEI deu erro ao abrir a página seguinte do histórico")
                    erro_do_sei = True
                    break
            bruto = len(novas)
            novas = [l for l in novas if chave(l) not in vistas]
            if not novas:
                break
            repetidas += bruto - len(novas)      # linha igual a outra (mesmo minuto, usuário e texto): o SEI conta as duas
            pagina += 1
            vistas.update(chave(l) for l in novas)
            linhas += novas
            pronto = await parar_aqui(pagina)
            if pronto is not None:
                return pronto
        if len(linhas) > 100:
            print(f"      histórico com {len(linhas)} andamentos (várias páginas)")
    # 2026-11-15 (revisão 2): "histórico completo" que não abriu ou página seguinte que não veio davam histórico parcial
    # em silêncio; com o total do SEI na legenda, menos linhas que ele vira erro do processo (fica a coleta anterior)
    total = await total_do_historico(page) or total_inicial
    if erro_do_sei or total and len(linhas) + repetidas < total:
        # 23/12/2026: página seguinte que o SEI não entrega nem em 60 s. Os andamentos novos vêm na 1ª: junta com a coleta anterior
        emenda = emendar_historico(linhas, anteriores) if len(linhas) >= 100 else None
        if not emenda and erro_do_sei:
            # 27/12/2026: excluir um documento muda o texto dos andamentos dele e desfaz a ligação com a coleta anterior.
            # O SEI não entrega o resto: vale o que veio, mais o que a anterior tinha de mais antigo.
            corte, lidas = ler_data(linhas[-1]["data"]), {chave_linha(l) for l in linhas}
            antigas = [a for a in anteriores or [] if chave_linha(a) not in lidas
                       and corte and (d := ler_data(a.get("data"))) and d <= corte]
            conhecidas = {chave_linha(a) for a in anteriores or []}
            emenda = linhas + antigas, sum(chave_linha(l) not in conhecidas for l in linhas)
        if emenda:
            juntos = max(emenda[0], linhas, key=len)
            print(f"      histórico incompleto: {len(juntos)} de {total or '?'} andamentos; {emenda[1]} novo(s), "
                  "os mais antigos ficam para outra leitura")
            estado["historico_incompleto"] = datetime.now().isoformat(timespec="seconds")
            return juntos
        raise RuntimeError(f"histórico incompleto: {len(linhas)} de {total} andamentos lidos")
    if total == len(linhas) + repetidas:
        estado["historico_repetidas"] = repetidas
        estado["historico_confirmado"] = True
    return linhas


SELETORES_PROXIMA_PAGINA = ["a#lnkInfraProximaPaginaSuperior", "a#lnkInfraProximaPaginaInferior",
                            "a[title*='Próxima Página']", "a:has(img[title*='Próxima Página'])",
                            "a:has(img[alt*='Próxima Página'])", "a[title*='Próxima página']"]


# ------------------------------------------------------------ DATAS
def ler_data(s):
    for fmt, n in (("%d/%m/%Y %H:%M", 16), ("%d/%m/%Y", 10)):
        try:
            return datetime.strptime(s[:n], fmt)
        except (ValueError, TypeError):
            pass
    return None


def calcular_datas(andamentos, unidade, incompleto=False):
    """Autuação = andamento mais antigo. Chegada = última remessa de outra unidade para a nossa."""
    hoje = datetime.now()
    datas = [d for d in (ler_data(a["data"]) for a in andamentos) if d]
    r = {"data_autuacao": "", "dias_tramitacao": "", "data_chegada": "", "dias_na_unidade": "",
         "remetente_unidade": "", "remetente_usuario": "", "remetente_nome": "",
         "remetente_unidade_nome": "", "origem_unidade": "", "origem_unidade_nome": "", "obs_datas": ""}
    nomes_unid = {a["unidade"]: a.get("unidade_nome", "") for a in andamentos if a.get("unidade_nome")}
    validos = [(ler_data(a["data"]), a) for a in andamentos if ler_data(a["data"])]
    if validos:
        primeiro = min(validos, key=lambda x: x[0])[1]
        r["origem_unidade"] = primeiro["unidade"]
        r["origem_unidade_nome"] = primeiro.get("unidade_nome", "") or nomes_unid.get(primeiro["unidade"], "")
    if datas:
        r["data_autuacao"] = min(datas).strftime("%d/%m/%Y")
        r["dias_tramitacao"] = (hoje.date() - min(datas).date()).days
    remessas = []
    for a in andamentos:
        m = re.search(r"remetido pela unidade\s+([^\s,;]+)", a["descricao"], re.I)
        d = ler_data(a["data"])
        if m and d and a["unidade"] == unidade and m.group(1).rstrip(".") != unidade:
            remessas.append((d, m.group(1).rstrip("."), a["usuario"],
                             a.get("usuario_nome", "")))
    chegada = None
    if remessas:
        chegada, un, us, nome = max(remessas, key=lambda x: x[0])
        r.update(remetente_unidade=un, remetente_usuario=us, remetente_nome=nome,
                 remetente_unidade_nome=nomes_unid.get(un, ""))
    else:
        nossas = [d for d in (ler_data(a["data"]) for a in andamentos if a["unidade"] == unidade) if d]
        if nossas:
            chegada = min(nossas)
        r["obs_datas"] = ("Histórico não lido por inteiro no SEI: data de chegada à unidade não confirmada."
                          if incompleto or not andamentos else
                          "Sem remessa registrada: processo gerado ou iniciado na unidade.")
    if chegada:
        r["data_chegada"] = chegada.strftime("%d/%m/%Y %H:%M")
        r["dias_na_unidade"] = (hoje.date() - chegada.date()).days
    return r


# ------------------------------------------------------------ SAÍDA
ROTULO_TIPO = {"pdf_processo": "lido", "html": "lido", "pdf": "lido", "imagem_ocr": "lido por OCR",
               **{f: f"lido ({f})" for f in ("doc", "docx", "odt", "rtf", "xls", "xlsx", "ods")}, "fora_do_pdf": "fora do PDF",
               "sem_acesso": "sem acesso", "cancelado": "cancelado", "digitalizado": "digitalizado",
               "nao_lido": "não lido", "nao_abriu": "não abriu"}


def contar(docs, *tipos):
    return [d for d in docs if d["tipo"] in tipos]


def texto_resumo(reg):
    ult = reg["andamentos"][0] if reg.get("andamentos") else {}
    docs = reg.get("documentos", [])
    lidos = contar(docs, *LIDOS)
    linhas = [
        f"Processo: {reg['numero']}",
        f"Tipo: {reg.get('tipo', '')}",
        f"Especificação: {reg.get('especificacao', '')}",
        f"Marcadores: {', '.join(reg.get('marcadores', [])) or '(nenhum)'}",
        f"Restrito/sigiloso: {'sim' if reg.get('restrito') else 'não'}",
        f"Unidade: {reg['unidade']} (coluna {reg.get('coluna', '')})",
        f"Autuação: {reg.get('data_autuacao', '')} — {reg.get('dias_tramitacao', '')} dias de tramitação",
        f"Chegada na unidade: {reg.get('data_chegada', '')} — {reg.get('dias_na_unidade', '')} dias na unidade",
        f"Origem: {reg.get('origem_orgao', '')} — {reg.get('origem_unidade', '')}"
        f"{(' (' + reg['origem_unidade_nome'] + ')') if reg.get('origem_unidade_nome') else ''}",
        f"Enviado por: {reg.get('remetente_unidade', '')}"
        f"{(' — ' + reg['remetente_unidade_nome']) if reg.get('remetente_unidade_nome') else ''}; "
        f"{reg.get('remetente_nome') or ''} ({reg.get('remetente_usuario', '')})",
        f"Último andamento: {ult.get('data', '')} | {ult.get('unidade', '')} | {ult.get('descricao', '')}",
        f"Andamento desde a última coleta: {reg.get('andamento_status', '')}",
        f"Atribuição: {reg.get('atribuicao', {}).get('situacao', '')}"
        + (f" — {reg['atribuicao']['atribuido_a']}" if reg.get("atribuicao", {}).get("atribuido_a") else "")
        + (f", por {reg['atribuicao']['atribuido_por']} em {reg['atribuicao']['atribuido_desde']}"
           if reg.get("atribuicao", {}).get("atribuido_por") else ""),
        f"Está na caixa da unidade: {'sim' if reg.get('em_caixa', True) else 'NÃO'}"
        + (f" — {reg['saida']['acao']} por {reg['saida'].get('usuario_nome') or reg['saida']['usuario']} "
           f"em {reg['saida']['data']}" if reg.get("saida") else ""),
        f"Documentos: {len(docs)} na árvore, {len(lidos)} lidos ({reg.get('fonte_textos', '')})",
    ]
    for rotulo, tipos in (("Fora do PDF / sem acesso (outra unidade, não assinados)", ("fora_do_pdf", "sem_acesso")),
                          ("Digitalizados (texto só por OCR, se houver; ver imagens)", ("digitalizado",)),
                          ("Cancelados", ("cancelado",)),
                          ("Não lidos (abrir manualmente)", ("nao_lido", "nao_abriu"))):
        lista = contar(docs, *tipos)
        if lista:
            linhas.append(f"{rotulo}: " + "; ".join(
                d["nome"] + (f" — {d['motivo']}" if d.get("motivo") else "") for d in lista))
    obs = " ".join(x for x in (reg.get("observacao", ""), reg.get("obs_datas", "")) if x)
    if obs:
        linhas.append(f"Observações: {obs}")
    linhas.append(f"Coletado em: {reg.get('coletado_em', '')}")
    return "\n".join(linhas)


def texto_andamentos(andamentos):
    return "\n".join(f"{a['data']} | {a['unidade']} | {a['usuario']} | {a['descricao']}"
                     for a in andamentos) or "[Histórico não lido]"


def selecionar_para_analise(reg):
    """Documentos que entraram desde a última saída do processo da unidade (pelo número SEI
    citado nos andamentos); sem correspondência, os mais recentes."""
    docs = contar(reg.get("documentos", []), *LIDOS)
    if not docs:
        return [], "nenhum documento lido"
    unidade = reg["unidade"]
    chegada = ler_data(reg.get("data_chegada", ""))
    inicio = None
    for a in reg.get("andamentos", []):
        d = ler_data(a["data"])
        if (d and chegada and d < chegada and a["unidade"] != unidade
                and re.search(rf"remetido pela unidade\s+{re.escape(unidade)}\b", a["descricao"], re.I)):
            inicio = max(inicio, d) if inicio else d
    protocolos = set()
    for a in reg.get("andamentos", []):
        d = ler_data(a["data"])
        if d and (inicio is None or d >= inicio):
            protocolos |= set(re.findall(r"\b\d{6,9}\b", a["descricao"]))
    escolhidos = [d for d in docs if numero_sei(d["nome"]) in protocolos]
    if inicio is None:
        criterio, escolhidos = "processo nunca saiu da unidade: documentos mais recentes", docs[-MAX_DOCS_PARA_ANALISE:]
    elif not escolhidos:
        criterio, escolhidos = "sem correspondência nos andamentos: documentos mais recentes", docs[-5:]
    else:
        criterio = f"documentos incluídos desde {inicio.strftime('%d/%m/%Y')} (última saída da unidade)"
        escolhidos = escolhidos[-MAX_DOCS_PARA_ANALISE:]
    if docs[-1] not in escolhidos:
        escolhidos.append(docs[-1])
    return escolhidos, criterio


ASSINATURA_TXT = re.compile(r"assinado eletronicamente por\s+(.+?)\s*,.*?\bem\s+(\d{2}/\d{2}/\d{4})"
                            r"(?:,?\s*[àa]s\s+(\d{1,2}[:h]\d{2}))?", re.I | re.S)


def producao_da_unidade(reg, corpo):
    """Documentos gerados pela própria unidade: na passagem atual (desde a última chegada)
    e nas anteriores, com a situação de assinatura. Usa o histórico e, se preciso, o texto."""
    unidade = reg.get("unidade", "")
    chegada = ler_data(reg.get("data_chegada", ""))
    chegada = chegada.replace(hour=0, minute=0) if chegada else None
    atual, anteriores = [], []
    for d in reg.get("documentos", []):
        if d.get("unidade_geradora") != unidade:
            continue
        texto = corpo(d) if d.get("tipo") in LIDOS else ""
        m = ASSINATURA_TXT.search(texto or "")
        if m and not d.get("assinado"):
            d["assinado"], d["assinado_por"] = True, m.group(1).strip()
            d["assinado_em"] = m.group(2) + (f" {m.group(3).replace('h', ':')}" if m.group(3) else "")
        if d.get("tipo") == "cancelado":
            situacao = "cancelado"
        elif d.get("assinado"):
            situacao = "assinado" + (f" em {d['assinado_em']}" if d.get("assinado_em") else "") \
                       + (f" por {d['assinado_por']}" if d.get("assinado_por") else "")
        elif d.get("tipo") in LIDOS:
            situacao = "SEM ASSINATURA (minuta; texto lido)"
        else:
            situacao = "SEM ASSINATURA (texto não disponível na coleta)"
        item = {"ordem": d.get("ordem"), "nome": d.get("nome", ""), "data": d.get("data", ""),
                "situacao": situacao, "assinado": bool(d.get("assinado")), "arquivo": d.get("arquivo", ""),
                "cancelado": d.get("tipo") == "cancelado"}
        data_doc = ler_data(d.get("data", ""))
        (atual if (not chegada or (data_doc and data_doc >= chegada)) else anteriores).append(item)
    return {"desde": reg.get("data_chegada", ""), "atual": atual, "anteriores": anteriores}


def cabeca_arquivo(caminho, n=16):
    try:
        with open(caminho, "rb") as f:
            return f.read(n)
    except Exception:
        return b""


def paginas_escaneadas(corpo):
    """Índices (0-based, no PDF de onde o texto veio) das páginas sem texto ou lidas por OCR, pelos cabeçalhos
    "--- página N[ do PDF] ---" ou "--- página N do documento (M do PDF do processo) ---" (aqui vale o M)."""
    return {int(m or n) - 1 for n, m in re.findall(
        r"^--- página (\d+)(?: do PDF| do documento \((\d+) do PDF do processo\))? (?:\(OCR\) ---|---\n"
        + re.escape(SEM_TEXTO) + ")", corpo, re.M)}


def paginas_do_documento(texto, paginas):
    """2026-11-12.8: documento lido do PDF do processo inteiro ("paginas" = "158-202"): no arquivo gravado, o marcador
    de cada página diz a página do próprio documento, que é a que se cita, e deixa entre parênteses a do PDF do
    processo. Antes só havia a do processo, e as análises citavam "pág. 179" de um memorial de 45 páginas. Documento
    que começa na página 1 do processo, ou lido do seu próprio PDF, fica como está (o número já é o dele)."""
    m = re.fullmatch(r"(\d+)-\d+", paginas or "")
    ini = int(m.group(1)) if m else 1
    primeiro = re.search(r"^--- página (\d+) do PDF", texto, re.M)
    if ini <= 1 or not primeiro or int(primeiro[1]) != ini:    # só quando os marcadores contam mesmo o PDF do processo
        return texto
    return re.sub(r"^--- página (\d+) do PDF( \(OCR\))? ---$",
                  lambda x: (f"--- página {int(x[1]) - ini + 1} do documento ({x[1]} do PDF do processo){x[2] or ''} ---"
                             if int(x[1]) >= ini else x[0]), texto, flags=re.M)


def paginas_para_imagem(indices, corpo, maximo=None):
    """2026-11-09.6: documento misto: primeiro as páginas escaneadas, depois as outras (até MAX_PAGINAS_IMAGEM)."""
    marcadas = paginas_escaneadas(corpo)
    return sorted(indices, key=lambda i: i not in marcadas)[:maximo or MAX_PAGINAS_IMAGEM]


def folhas_de_desenho(pdf, todas, corpo):
    """Páginas (a 1ª do documento é 1) que são prancha num PDF que mistura texto e desenho: maiores que a folha de texto
    (área > 1,5x a menor página, no mínimo a A4) ou sem texto nenhum. Devolve (pranchas, páginas sem texto), ou None se a
    coleta não o marcou como misto. Com o OCR pela metade, página sem texto é digitalização na fila, não desenho."""
    m = re.search(r"^\[Desenho/prancha: (\d+) de (\d+) folha", corpo[:600], re.M)
    if not m or int(m[1]) >= int(m[2]) or int(m[2]) != len(todas):
        return None
    ocr_pendente = OCR_ADIADO in corpo or OCR_SEM_SALDO in corpo or "[OCR parou" in corpo
    partes = re.split(r"^--- página (\d+)[^\n]*---[ \t]*$", corpo, flags=re.M)
    com_texto = {int(n) for n, t in zip(partes[1::2], partes[2::2]) if t.strip() and not t.strip().startswith(SEM_TEXTO)}
    areas = {i - todas.start + 1: pdf[i].rect.width * pdf[i].rect.height for i in todas}
    texto = max(min(areas.values()), 595 * 842)
    sem_texto = areas.keys() - com_texto
    folhas = {n for n, v in areas.items() if v > 1.5 * texto} | (set() if ocr_pendente else sem_texto)
    return (sorted(folhas), sem_texto) if len(folhas) >= int(m[1]) else None


def recortes_quadrantes(pg, destino):
    """Prancha > A3: 4 recortes (q1 NO, q2 SO, q3 NE, q4 SE, com 4% de sobra como em sei_dwg.quadrantes), lado maior
    até 1568 px (o que o modelo enxerga sem reduzir). Salva destino_q1.png ... e devolve os nomes."""
    r = pg.rect
    cx, cy, ox, oy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, r.width * 0.04, r.height * 0.04
    clips = [fitz.Rect(r.x0, r.y0, cx + ox, cy + oy), fitz.Rect(r.x0, cy - oy, cx + ox, r.y1),
             fitz.Rect(cx - ox, r.y0, r.x1, cy + oy), fitz.Rect(cx - ox, cy - oy, r.x1, r.y1)]
    nomes = []
    for n, clip in enumerate(clips, 1):
        zoom = 1560 / max(clip.width, clip.height)   # folga de arredondamento: lado <= 1568
        arq = Path(f"{destino}_q{n}.png")
        if not arq.exists():
            temporario = arq.with_name(f".{arq.stem}.tmp.png")
            try:
                pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip).save(str(temporario))
                os.replace(temporario, arq)
            finally:
                temporario.unlink(missing_ok=True)
        nomes.append(arq.name)
    return nomes


def fonte_pdf_imagens(d, pdf_proc):
    """Caminho efetivo e, para o PDF do processo, intervalo do documento."""
    for chave in ("original", "previa"):
        caminho = d.get(chave) or ""
        if caminho.lower().endswith(".pdf") and Path(caminho).is_file():
            return caminho, None
    if d.get("paginas_pdf") and pdf_proc.is_file():
        ini, fim = (int(x) for x in d["paginas_pdf"].split("-"))
        return str(pdf_proc), range(ini - 1, fim)
    return None, None


@medir_etapa("imagens")
def gerar_imagens(reg, pasta_proc, maximo=None, integral=False):
    """Desenhos e digitalizados: salva as primeiras páginas como PNG em documentos/, para o
    Claude Code olhar (ele lê imagens). Usa o anexo guardado ou o PDF do processo. maximo: teto de páginas por
    documento (padrão MAX_PAGINAS_IMAGEM). A minuciosa usa integral=True."""
    if fitz is None:
        return
    teto = maximo or MAX_PAGINAS_IMAGEM
    pasta_docs = pasta_proc / "documentos"
    pdf_proc = BASE / "cache_pdf" / f"{slug(reg.get('numero', ''))}.pdf"
    # 2026-11-15 (revisão 2): as imagens têm o nome da ordem na árvore e vêm do dia anterior por hardlink; o registro
    # diz de qual documento são, para não mostrar as de outro documento quando a ordem muda
    arq_registro = pasta_docs / "_imagens.json"
    try:
        registro = json.loads(arq_registro.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        registro = {}
    registro_antes = dict(registro)
    for d in reg.get("documentos", []):
        original = d.get("original", "")
        eh_imagem = bool(original) and Path(original).exists() and (
            d.get("formato") in FORMATOS_IMAGEM or formato_arquivo(cabeca_arquivo(original)) in FORMATOS_IMAGEM)
        if d.get("tipo") not in ("pdf", "pdf_processo", "digitalizado") and not eh_imagem:
            continue
        arq_txt = pasta_docs / d.get("arquivo", "")
        corpo = arq_txt.read_text(encoding="utf-8", errors="ignore") if arq_txt.exists() else ""
        pouco_texto = ("pouco ou nenhum texto" in corpo or d.get("tipo") == "digitalizado" or len(corpo) < 400
                       or bool(paginas_escaneadas(corpo)))
        if not (d.get("desenho") or pouco_texto or eh_imagem):
            continue
        base_nome = f"{d['ordem']:03d}_img"
        chave = str(d["ordem"])
        nomes, ampliadas = [], []
        d["imagens"] = []
        d.pop("folhas_desenho", None)
        try:
            fonte, paginas = (original, None) if eh_imagem else fonte_pdf_imagens(d, pdf_proc)
            if not fonte:
                continue
            with fitz.open(fonte) as pdf:
                # sem inode/mtime/ctime: o cache é ligado por hardlink e o PDF do processo é baixado de novo, e as
                # imagens (nome pela folha) continuam valendo quando o tipo da fonte permanece o mesmo.
                tipo_fonte = "pdf_processo" if paginas is not None else "original" if fonte == original else "previa"
                identidade = {"id": d.get("id"), "fonte": tipo_fonte,
                              "folhas": len(pdf) if paginas is None else None,   # PDF do processo cresce
                              "paginas": [paginas.start, paginas.stop] if paginas is not None else None}
                if registro.get(chave) != identidade:
                    for img in pasta_docs.glob(f"{base_nome}_*.png"):
                        img.unlink(missing_ok=True)      # desfaz o hardlink sem alterar a imagem do dia anterior
                    registro[chave] = identidade
                todas = range(len(pdf)) if paginas is None else range(paginas.start, min(paginas.stop, len(pdf)))
                indices = paginas_para_imagem(todas, corpo, len(todas) if integral else teto)
                if d.get("desenho") and not eh_imagem and (misto := folhas_de_desenho(pdf, todas, corpo)):
                    d["folhas_desenho"], sem_texto = misto
                    if integral:      # 23/12/2026 (dono): relatório de 562 págs. com 14 pranchas gerava 562 imagens e estourava o tempo
                        quer = ({todas.start + n - 1 for n in {*d["folhas_desenho"], *sem_texto}} | paginas_escaneadas(corpo)
                                | set(paginas_para_imagem(todas, corpo)))
                        indices = [i for i in indices if i in quer]
                for i in indices:
                    folha = i - todas.start + 1
                    destino = pasta_docs / f"{base_nome}_p{folha}"
                    arq = destino.with_suffix(".png")
                    pg = None
                    try:
                        if not arq.is_file():
                            pg = pdf[i]
                            zoom = min(1.6, 2000 / max(pg.rect.width, pg.rect.height))
                            temporario = arq.with_name(f".{arq.stem}.tmp.png")
                            try:
                                pg.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).save(str(temporario))
                                os.replace(temporario, arq)
                            finally:
                                temporario.unlink(missing_ok=True)
                        nomes.append(arq.name)
                        if (integral and not eh_imagem) or (d.get("desenho") and not ampliadas):
                            if pg is None:
                                pg = pdf[i]
                            if eh_prancha(pg):
                                ampliadas.extend(recortes_quadrantes(pg, destino))
                    finally:
                        if pg is not None:
                            del pg
                            liberar_mupdf()
        except Exception as e:
            print(f"      (imagens de {d.get('nome', '')}: {e})")
        d["imagens"] = nomes + ampliadas
    if registro != registro_antes and pasta_docs.is_dir():
        gravar_json_atomico(arq_registro, registro)


def cortar_corpo(corpo, arquivo):
    """Corpo de documento para o para_analise.txt: até MAX_CHARS_DOC_ANALISE, cortado no fim de uma linha, com a marca de
    onde está o resto (e as páginas, se o texto as marca). O texto inteiro continua em documentos/ e processo_completo.txt."""
    if len(corpo) <= MAX_CHARS_DOC_ANALISE:
        return corpo
    corte = corpo.rfind("\n", 0, MAX_CHARS_DOC_ANALISE)
    corte = corte if corte > 0 else MAX_CHARS_DOC_ANALISE
    marca = r"^--- página (\d+)"
    ate, todas = re.findall(marca, corpo[:corte], re.M), re.findall(marca, corpo, re.M)
    pags = f", págs. {ate[-1]}–{todas[-1]}" if ate and todas else ""
    return f"{corpo[:corte]}\n[… continua em documentos/{arquivo}{pags}]"


def atualizar_marcadores(pasta_proc, docs):
    """Arquivos de documentos/ gravados antes de 2026-11-12.8 e reaproveitados de outra coleta: troca o marcador de
    página do PDF do processo pelo da página do documento (paginas_do_documento). Grava num arquivo novo, porque o
    antigo pode ser hardlink de outro dia ou de outra unidade."""
    for d in docs:
        if not d.get("paginas_pdf") or not d.get("arquivo"):
            continue
        arq = pasta_proc / "documentos" / d["arquivo"]
        try:
            antes = arq.read_text(encoding="utf-8")
            novo = paginas_do_documento(antes, d["paginas_pdf"])
            if novo != antes:
                arq.unlink()
                arq.write_text(novo, encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            pass


def secao_relacionados_sei(reg, pasta_proc, *, achar=None):
    from sei_resumo import REFERENCIA_CONTEXTO_RELACIONADOS, achar_pasta_relacionada, ler_json

    achar = achar or achar_pasta_relacionada
    linhas = []
    for item in parse_relacionados_sei(reg.get("relacionados_sei")):
        numero = item["processo"]
        linhas.append(" · ".join(item[k] for k in ("processo", "tipo", "especificacao") if item[k]))
        pasta = achar(numero)
        if not pasta:
            linhas.append("  não lido pelo robô")
            continue
        try:
            a = ler_json(pasta / "analise.json")
            if isinstance(a, dict) and (a.get("pedido") or a.get("provavel_resposta")):
                for chave, rotulo in (("pedido", "Pedido"), ("provavel_resposta", "Provável resposta")):
                    if a.get(chave):
                        linhas.append(f"  {rotulo}: {' '.join(str(a[chave]).split())[:400]}")
            else:
                resumo = (pasta / "resumo.txt").read_text(encoding="utf-8")
                linhas.extend(f"  {linha[:400]}" for linha in resumo.splitlines()[:5] if linha.strip())
        except (OSError, ValueError):
            linhas.append("  resumo local indisponível")
    if not linhas:
        return ""
    if (pasta_proc / "relacionados_contexto.md").is_file():
        linhas.append(REFERENCIA_CONTEXTO_RELACIONADOS)
    return "##### PROCESSOS RELACIONADOS NO SEI\n" + "\n".join(linhas)


@medir_etapa("gravar")
def gravar_processo(pasta_proc, reg, imagens_integrais=False, maximo_imagens=None, *, leve=False, versao=None):
    import fcntl

    pasta_proc.mkdir(parents=True, exist_ok=True)
    reg.pop("_ids_falharam", None)
    reg.setdefault("relacionados_sei", [])
    with (pasta_proc / ".coleta.lock").open("ab") as trava:
        fcntl.lockf(trava, fcntl.LOCK_EX)
        if versao is not None and (pasta_proc / "dados.json").read_bytes() != versao:
            return False
        if not leve:
            gerar_imagens(reg, pasta_proc, maximo=maximo_imagens, integral=imagens_integrais)
            if tem_ocr_local_pendente(reg.get("documentos", []), reg.get("numero")):
                # 24/12/2026 (dono): só falta ler páginas escaneadas já baixadas; não é motivo para abrir no SEI
                reg["leitura_pendente"] = reg.get("leitura_pendente") or "ocr"
            elif reg.get("leitura_pendente") == "ocr":
                reg.pop("leitura_pendente")
        elif any(d.get("tipo") in ("pdf", "pdf_processo", "digitalizado", "imagem_ocr")
                 or d.get("conversao_pendente") or d.get("formato") in FORMATOS_IMAGEM
                 for d in reg.get("documentos", [])):
            # 2026-11-30: a releitura precisa rodar mesmo sem novo andamento.
            reg["leitura_pendente"] = True
        if versao is not None and (pasta_proc / "dados.json").read_bytes() != versao:
            print("A coleta mudou durante a geração das imagens.")
            return False
        _publicar_processo(pasta_proc, reg)
    return True


def _publicar_processo(pasta_proc, reg):
    atualizar_marcadores(pasta_proc, reg.get("documentos", []))
    resumo = texto_resumo(reg)
    andam = texto_andamentos(reg.get("andamentos", []))
    gravar_atomico(pasta_proc / "resumo.txt", resumo + "\n")
    gravar_atomico(pasta_proc / "andamentos.txt", andam + "\n")

    def corpo(d):
        arq = pasta_proc / "documentos" / d["arquivo"]
        return arq.read_text(encoding="utf-8") if arq.exists() else ""

    docs = reg.get("documentos", [])
    completo = [f"##### RESUMO\n{resumo}", f"##### ANDAMENTOS (mais recente primeiro)\n{andam}"]
    completo += [f"##### DOCUMENTO {d['ordem']:03d}: {d['nome']}{', de ' + d['data'] if d.get('data') else ''} "
                 f"[{ROTULO_TIPO.get(d['tipo'], d['tipo'])}]\n{corpo(d)}"
                 for d in docs]
    gravar_atomico(pasta_proc / "processo_completo.txt", "\n\n".join(completo) + "\n")

    escolhidos, criterio = selecionar_para_analise(reg)
    prod = producao_da_unidade(reg, corpo)
    reg["producao_unidade"] = prod
    sigla = reg.get("unidade", "unidade")
    validos = [x for x in prod["atual"] if not x["cancelado"]]
    if validos:
        linhas_prod = [f"{x['ordem']:03d} {x['nome']}{', de ' + x['data'] if x['data'] else ''} — {x['situacao']}"
                       for x in prod["atual"]]
    else:
        linhas_prod = [f"Nenhum documento produzido pela {sigla} nesta passagem."]
    if prod["anteriores"]:
        linhas_prod.append(f"Em passagens anteriores, a {sigla} produziu {len(prod['anteriores'])} documento(s); "
                           "o mais recente: " + prod["anteriores"][-1]["nome"]
                           + f" ({prod['anteriores'][-1]['situacao']})")
    avisos = []
    if reg.get("passou_pela_unidade") is False:
        avisos.append(f"##### ATENÇÃO: PROCESSO QUE NÃO PASSOU PELA {sigla}\nNenhum andamento da unidade no histórico. "
                      f"Está em {reg.get('unidade_atual', '?')} desde {reg.get('unidade_atual_desde', '?')}.")
    if reg.get("historico_incompleto"):
        avisos.append("##### ATENÇÃO: HISTÓRICO INCOMPLETO\nO SEI deu erro ao abrir os andamentos: "
                      + (f"{len(reg['andamentos'])} lidos, mas a lista não está completa." if reg.get("andamentos") else "nenhum foi lido.")
                      + " Não conclua que um ato não existe só porque ele não aparece no histórico.")
    if reg.get("acesso_restrito"):
        sem = sum(1 for d in docs if d.get("tipo") in ("sem_acesso", "nao_abriu"))
        avisos.append(f"##### ATENÇÃO: PROCESSO COM RESTRIÇÃO DE ACESSO ({reg['acesso_restrito']})\n"
                      f"{sem} de {len(docs)} documentos sem acesso para a unidade: analise pelo histórico e pelos títulos.")
    nov = reg.get("_novidades_analise")
    if nov and (pasta_proc / "analise_anterior.json").exists():
        por_id = {d.get("id"): d for d in docs}
        anterior = _json_de_coleta(pasta_proc / "analise_anterior.json") or {}
        versoes = anterior.get("versoes_texto")
        reler = set(nov.get("ids_texto_alterado", []))
        reler.update(reg.get("documentos_recuperados", []))
        reler.update(reg.get("documentos_editados", []))
        if isinstance(versoes, dict):
            reler.update(i for i, d in por_id.items() if d.get("versao_texto") and
                         d["versao_texto"] != versoes.get(str(i)) and i not in nov.get("ids_novos", []))
        novos = [por_id[i] for i in nov.get("ids_novos", []) if i in por_id and i not in reler]
        agora_lidos = [d for i, d in por_id.items() if d.get("tipo") in LIDOS and
                       (i in reler or i in nov.get("ids_antes_nao_lidos", []))]
        # Retome a instrução mesmo quando uma varredura sem andamento ocorrer antes da análise.
        reg["novidades_analise"] = {**nov, "ids_texto_alterado": [d["id"] for d in agora_lidos]}
        bloco = [f"##### ANÁLISE INCREMENTAL: há uma análise anterior (analise_anterior.json, coleta de {nov.get('desde', '')})",
                 "Na rápida ou completa, complemente a análise anterior conforme a regra incremental. "
                 "Na minuciosa, use a anterior como base da síntese. Com itens_pendentes.json, o inventário do robô "
                 "prevalece: leia por inteiro só os itens pendentes do lote e use os confirmados (inclusive os "
                 "reaproveitados) sem reler as fontes."]
        de = anterior.get("de_outra_unidade")
        if de:
            dd = (de["analisado_em"][8:10] + "/" + de["analisado_em"][5:7]) if len(de.get("analisado_em", "")) >= 10 else "?"
            bloco.insert(2, f"A análise anterior é da {de['unidade']}, de {dd} ({de['profundidade']}). Reaproveite a leitura conforme a regra acima. "
                            "A análise deve atender à função desta unidade "
                            "(.claude/regras/analise_de_outra_unidade.md).")
        if nov.get("andamentos"):
            bloco += ["Andamentos novos:"] + [f"- {x}" for x in nov["andamentos"]]
        if novos:
            bloco += ["Documentos novos:"] + [f"- {d['ordem']:03d} {d['nome']} -> documentos/{d['arquivo']}" for d in novos]
        if agora_lidos:
            bloco += ["Documentos com texto recuperado, ampliado ou alterado. Releia e atualize a cobertura:"] + \
                     [f"- {d['ordem']:03d} {d['nome']} -> documentos/{d['arquivo']}" for d in agora_lidos]
            for d in agora_lidos:
                if d not in escolhidos:
                    escolhidos.append(d)
        if (pasta_proc / "correcao.json").exists():
            bloco.append("Há correção do servidor em correcao.json: ela prevalece.")
        avisos.insert(0, "\n".join(bloco))
    reg.pop("_novidades_analise", None)
    secao_prod = "\n\n".join(avisos + [""]) + (f"##### DOCUMENTOS PRODUZIDOS PELA {sigla} NESTA PASSAGEM"
                  + (f" (desde a chegada em {prod['desde']})" if prod["desde"] else "") + "\n" + "\n".join(linhas_prod))
    for x in validos:                          # o texto deles sempre vai para a análise
        d = next((y for y in docs if y.get("ordem") == x["ordem"]), None)
        if d and d.get("tipo") in LIDOS and d not in escolhidos:
            escolhidos.append(d)
    lista = "\n".join(f"{d['ordem']:03d} {d['nome']}{', de ' + d['data'] if d.get('data') else ''} "
                      f"[{ROTULO_TIPO.get(d['tipo'], d['tipo'])}{': ' + d['motivo'] if d.get('motivo') else ''}]"
                      + (" [DESENHO]" if d.get("desenho") else "")
                      + f" -> documentos/{d['arquivo']}"
                      + (" + imagens: " + ", ".join(f"documentos/{x}" for x in d["imagens"]) if d.get("imagens") else "")
                      for d in docs)
    analise = [f"##### RESUMO\n{resumo}",
               f"##### ÚLTIMOS ANDAMENTOS (mais recente primeiro)\n{texto_andamentos(reg.get('andamentos', [])[:15])}",
               secao_prod,
               f"##### TODOS OS DOCUMENTOS DO PROCESSO (na minuciosa, abra todo documento que não estiver integralmente neste resumo)\n{lista}"]
    relacionados = secao_relacionados_sei(reg, pasta_proc)
    if relacionados:
        analise.insert(2, relacionados)
    try:                                       # 18/12/2026 (dono): pistas no índice do servidor de arquivos
        import sei_servidor
        busca = sei_servidor.arquivo_busca()     # sem índice válido, nem lê os documentos
        servidor = sei_servidor.secao(reg, sei_servidor.texto_dos_arquivos(
            pasta_proc / "documentos" / d["arquivo"] for d in docs if d.get("arquivo")), busca, pasta_proc) if busca else ""
        if not busca:
            (pasta_proc / "servidor_arquivos.json").unlink(missing_ok=True)
    except Exception as erro:                  # a busca nunca derruba a coleta
        print(f"      índice do servidor: {type(erro).__name__}: {erro}"[:200], flush=True)
        servidor = ""
    if servidor:
        analise.append(servidor)
    # Documentos curtos (despacho, ofício, memorando) primeiro, relatórios longos por último: o pedido aparece cedo
    # (nada no roteiro depende da ordem cronológica). Índice com a linha inicial de cada um; sort estável.
    secoes = []
    for d in escolhidos:
        c = cortar_corpo(corpo(d), d["arquivo"])
        secoes.append((len(c), d, f"##### DOCUMENTO {d['ordem']:03d}: {d['nome']}{', de ' + d['data'] if d.get('data') else ''}\n{c}"))
    secoes.sort(key=lambda x: x[0])
    inicios = [0] * len(secoes)
    for _ in range(2):                         # 2ª volta: o índice tem o mesmo nº de linhas, só os números mudam
        indice = "\n".join(f"{d['ordem']:03d} {d['nome']} — linha {ini}" for (_, d, _), ini in zip(secoes, inicios))
        cab = (f"##### DOCUMENTOS SELECIONADOS ({criterio})\nDOCUMENTOS NESTE ARQUIVO (curtos primeiro; corpo longo cortado, "
               f"o resto em documentos/):\n{indice}")
        n = "\n\n".join(analise + [cab]).count("\n") + 3
        for k, (_, _, sec) in enumerate(secoes):
            inicios[k], n = n, n + sec.count("\n") + 2
    gravar_atomico(pasta_proc / "para_analise.txt", "\n\n".join(analise + [cab] + [x[2] for x in secoes]) + "\n")
    gravar_json_atomico(pasta_proc / "dados.json", reg, indent=2)
    registrar_visibilidade_coletada(reg)


def registrar_visibilidade_coletada(reg):
    """Conserva a prova de acesso quando a coleta sai da retenção."""
    numero = reg.get("numero")
    if not numero or not reg.get("unidade"):
        return
    if reg.get("acesso_restrito") or reg.get("restrito"):
        marcar_estado(numero, acesso_coletado="restrito")
    elif reg.get("acesso_restrito") == "" and reg.get("andamentos") and not reg.get("nao_visualizado"):
        arq = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
        anterior = _estado_para_atualizar(arq) or {}
        prova = anterior.get("acesso_coletado", "")
        if prova in ("restrito", "publico"):
            return
        if anterior.get("pasta") or prova is None:
            from sei_visibilidade import historico_impede_prova_publica
            try:
                if historico_impede_prova_publica(numero, arq):
                    return
            except (OSError, ValueError):
                return
        marcar_estado(numero, acesso_coletado="publico")


def registrar_movimentacao(pasta_dia, entrada):
    """2026-11-09.5: uma linha por vez que a lista da caixa foi lida (leve, rápida ou completa), mesmo sem mudança:
    fica registrado que a caixa foi verificada. Lista em caixa/<dia>/_movimentacoes.json (escrita atômica)."""
    pasta_dia.mkdir(parents=True, exist_ok=True)
    arq = pasta_dia / "_movimentacoes.json"
    try:
        lista = json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        lista = []
    gravar_json_atomico(arq, lista + [entrada], indent=1)


def comparar_com_anterior(pasta_dia, regs, sairam=(), total=None, mesclar=False):
    """Compara com a coleta anterior MAIS RECENTE DE CADA PROCESSO (em qualquer dia antes de
    hoje), e não só com a pasta do dia anterior: uma coleta interrompida não gera falsos "novos"."""
    anteriores = sorted((p for p in pasta_dia.parent.iterdir() if p.is_dir() and p.name < pasta_dia.name),
                        reverse=True)
    antes, vistos = {}, set()
    for dia in anteriores:
        for pasta in dia.iterdir():
            if not pasta.is_dir() or pasta.name in vistos or not (pasta / "dados.json").exists():
                continue
            vistos.add(pasta.name)
            try:
                r = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
                antes[so_digitos(r["numero"])] = {d["id"]: d["tipo"] for d in r.get("documentos", [])}
            except Exception:
                pass
    ref = anteriores[0].name if anteriores else "nenhuma"
    grupos = {"novo": [], "mudou": [], "igual": []}
    for r in regs:
        docs = r.get("documentos", [])
        if not r.get("em_caixa", True):
            r["novidade"] = "fora da unidade"
            continue
        if so_digitos(r["numero"]) not in antes:
            r["novidade"] = "novo na caixa"
            grupos["novo"].append(r)
            continue
        if r.get("documentos_editados"):
            r["novidade"] = f"{len(r['documentos_editados'])} documento(s) sem assinatura com texto alterado"
            grupos["mudou"].append(r)
            continue
        if r.get("documentos_recuperados"):
            r["novidade"] = f"{len(r['documentos_recuperados'])} documento(s) com texto recuperado ou ampliado"
            grupos["mudou"].append(r)
            continue
        if r.get("houve_andamento") is False:
            r["novidade"] = "sem andamento"
            grupos["igual"].append(r)
            continue
        if "houve_andamento" not in r and "Erro na coleta" in (r.get("observacao") or ""):
            # 2026-11-15 (revisão 2): erro não é andamento; na mescla, a lista do dia mantém o que já dizia dele
            r["novidade"] = "sem mudança"
            grupos["igual"].append(r)
            continue
        ant = antes[so_digitos(r["numero"])]
        novos = sum(1 for d in docs if d["id"] not in ant)
        liberados = sum(1 for d in docs if ant.get(d["id"]) in ("fora_do_pdf", "sem_acesso") and d["tipo"] in LIDOS)
        partes = ([f"{novos} documento(s) novo(s)"] if novos else []) + \
                 ([f"{liberados} documento(s) liberado(s)"] if liberados else [])
        r["novidade"] = ", ".join(partes) or "andamento sem documento novo"
        grupos["mudou"].append(r)
    saida_txt = [f"  {x['numero']} | {x['acao']} | por {x.get('usuario_nome') or x['usuario'] or '?'} | {x['data']}"
                 for x in sairam]
    linha = lambda r: (f"  {r['numero']} | {r.get('tipo', '')} | {r.get('dias_na_unidade', '')} dias na unidade"
                       f" | de {r.get('remetente_unidade', '')} | {r['novidade']}")
    txt = ([f"Novidades de {pasta_dia.name} (comparado com a coleta de {ref})", "",
            f"NOVOS NA CAIXA ({len(grupos['novo'])}):"] + [linha(r) for r in grupos["novo"]] +
           ["", f"COM MUDANÇAS ({len(grupos['mudou'])}):"] + [linha(r) for r in grupos["mudou"]] +
           ["", f"SAÍRAM DA UNIDADE ({len(saida_txt)}):"] + saida_txt +
           ["", f"SEM ANDAMENTO DESDE A ÚLTIMA COLETA: {len(grupos['igual'])} processo(s)"])
    item = lambda r: {"numero": r["numero"], "tipo": r.get("tipo", ""), "especificacao": r.get("especificacao", ""),
                      "dias": r.get("dias_na_unidade", ""), "remetente": r.get("remetente_unidade", ""),
                      "novidade": r.get("novidade", "")}
    dados = {"dia": pasta_dia.name, "comparado_com": ref, "na_caixa": sum(len(v) for v in grupos.values()),
             "novos": [item(r) for r in grupos["novo"]], "com_andamento": [item(r) for r in grupos["mudou"]],
             "sem_mudanca": len(grupos["igual"]), "sairam": list(sairam)}
    if mesclar:      # 2026-11-09.5: conferência leve não apaga o que a coleta anterior do dia registrou
        try:
            ant = json.loads((pasta_dia / "_novidades.json").read_text(encoding="utf-8"))
        except Exception:
            ant = {}
        for chave in ("novos", "com_andamento"):
            novos_n = {so_digitos(x["numero"]) for x in dados[chave]}
            dados[chave] = [x for x in ant.get(chave, []) if so_digitos(x["numero"]) not in novos_n] + dados[chave]
        dados["comparado_com"] = ant.get("comparado_com") or ref
        vistas = {x["numero"] if isinstance(x, dict) else x for x in ant.get("sairam", [])}
        dados["sairam"] = list(ant.get("sairam", [])) + [x for x in sairam
                                                         if (x["numero"] if isinstance(x, dict) else x) not in vistas]
        dados["na_caixa"] = total if total is not None else dados["na_caixa"]
        dados["sem_mudanca"] = max(dados["na_caixa"] - len(dados["novos"]) - len(dados["com_andamento"]), 0)
        grupos = {"novo": dados["novos"], "mudou": dados["com_andamento"], "igual": [0] * dados["sem_mudanca"]}
        saida_txt = [f"  {x['numero']} | {x.get('acao', '')} | por {x.get('usuario_nome') or x.get('usuario') or '?'} | "
                     f"{x.get('data', '')}" if isinstance(x, dict) else f"  {x}" for x in dados["sairam"]]
        linha = lambda r: (f"  {r['numero']} | {r.get('tipo', '')} | {r.get('dias', '')} dias na unidade"
                           f" | de {r.get('remetente', '')} | {r.get('novidade', '')}")
        txt = ([f"Novidades de {pasta_dia.name} (comparado com a coleta de {dados['comparado_com']})", "",
                f"NOVOS NA CAIXA ({len(grupos['novo'])}):"] + [linha(r) for r in grupos["novo"]] +
               ["", f"COM MUDANÇAS ({len(grupos['mudou'])}):"] + [linha(r) for r in grupos["mudou"]] +
               ["", f"SAÍRAM DA UNIDADE ({len(saida_txt)}):"] + saida_txt +
               ["", f"SEM ANDAMENTO DESDE A ÚLTIMA COLETA: {len(grupos['igual'])} processo(s)"])
    gravar_atomico(pasta_dia / "_novidades.txt", "\n".join(txt) + "\n")
    gravar_json_atomico(pasta_dia / "_novidades.json", dados, indent=1)


def gravar_novidades_do_dia(pasta_dia, regs, sairam, total=None, concluida=True):
    """Fim da varredura da caixa (rápida ou completa). 2026-11-14 (revisão): a 2ª varredura do dia (já existe
    _novidades.json) e a interrompida (exceção, regs parciais) mesclam nas novidades do dia em vez de reescrevê-las;
    a interrompida não regrava o _indice.tsv. A primeira do dia, concluída, grava como sempre."""
    mesclar = not concluida or (pasta_dia / "_novidades.json").exists()
    if sairam:
        # 2026-11-15 (revisão 2): a 2ª varredura do dia soma às saídas da 1ª (mesmo processo: vale a entrada nova)
        try:
            antes = json.loads((pasta_dia / "_sairam.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            antes = []
        agora = {x.get("numero") for x in sairam}
        antes = [x for x in antes if isinstance(x, dict) and x.get("numero") not in agora] if isinstance(antes, list) else []
        gravar_atomico(pasta_dia / "_sairam.json", json.dumps(antes + list(sairam), ensure_ascii=False, indent=2))
    if regs or sairam:
        comparar_com_anterior(pasta_dia, regs, sairam, total=total if mesclar else None, mesclar=mesclar)
        if concluida:
            gravar_indice(pasta_dia, regs)


def gravar_indice(pasta_dia, regs):
    cab = ["Situação", "Andamento", "Processo", "Tipo", "Especificação", "Marcadores", "Autuação", "Dias de tramitação",
           "Chegada na unidade", "Dias na unidade", "Enviado por (unidade)", "Enviado por (usuário)",
           "Último andamento", "Documentos", "Lidos", "Fora do PDF/sem acesso", "Observações"]
    limpar = lambda v: str(v).replace("\t", " ").replace("\n", " ").strip()
    linhas = ["\t".join(cab)]
    for r in regs:
        docs = r.get("documentos", [])
        ult = r["andamentos"][0] if r.get("andamentos") else {}
        linhas.append("\t".join(limpar(v) for v in [
            r.get("novidade", ""), r.get("andamento_status", ""), r["numero"], r.get("tipo", ""), r.get("especificacao", ""),
            "; ".join(r.get("marcadores", [])), r.get("data_autuacao", ""), r.get("dias_tramitacao", ""),
            r.get("data_chegada", ""), r.get("dias_na_unidade", ""), r.get("remetente_unidade", ""),
            r.get("remetente_usuario", ""), f"{ult.get('data', '')} {ult.get('descricao', '')}", len(docs),
            len(contar(docs, *LIDOS)), len(contar(docs, "fora_do_pdf", "sem_acesso")),
            " ".join(x for x in (r.get("observacao", ""), r.get("obs_datas", "")) if x)]))
    gravar_atomico(pasta_dia / "_indice.tsv", "\n".join(linhas) + "\n")


# ------------------------------------------------------------ COLETA
# Andamentos que não indicam movimentação real (gerados pela simples consulta).
ASSINADO_DOC = re.compile(r"assinad[oa]\s+(?:o\s+)?documento\s+(?:n[ºo°.]*\s*)?(\d{6,9})", re.I)
IGNORAR_ANDAMENTO = re.compile(r"Processo recebido na unidade|arquivo pdf|\bpdf\b|\bzip\b|visualiza", re.I)


# Andamentos rotineiros do sistema. O que sobra perto da saída é nota: "Processo dobrado, continuará sua tramitação
# pelo processo relacionado X", "anexado ao processo X" ou o texto livre de "Atualizar Andamento" do servidor.
ROTINEIRO = re.compile(r"^\s*(processo (recebido|remetido|atribu[ií]do|p[uú]blico gerado|restrito gerado)|conclus[aã]o"
                       r"|reabertura|bloco |cancelad|exclus[aã]o|registro de documento|gerado documento|assinado"
                       r"|envio de correspond|documento .*(inserido|retirado)|removida atribui|disponibilizad"
                       r"|arquivo .*anexado no documento|liberad|ci[eê]ncia)", re.I)
NUM_PROCESSO = re.compile(r"\b\d{2}\.\d{2}\.\d{9}-\d\b")


def notas_andamento(andamentos, unidade, perto=None):
    """Notas da unidade de 30 min antes a 10 min depois de 'perto' (a saída; sem ela, o andamento mais recente)."""
    datas = [(ler_data(a["data"]), a) for a in andamentos if a.get("unidade") == unidade]
    datas = [(d, a) for d, a in datas if d]
    perto = perto or max((d for d, _ in datas), default=None)
    if not perto:
        return ""
    notas = [a["descricao"].strip() for d, a in sorted(datas, key=lambda x: x[0])
             if -timedelta(minutes=30) <= d - perto <= timedelta(minutes=10)
             and not ROTINEIRO.search(a["descricao"]) and not IGNORAR_ANDAMENTO.search(a["descricao"])]
    return " · ".join(dict.fromkeys(notas))


def detectar_saida(andamentos, unidade):
    """Última ação da unidade que tirou o processo dela: envio, conclusão ou sobrestamento.
    Devolve None se o evento mais recente for uma entrada (recebimento, reabertura)."""
    eventos = []
    u = re.escape(unidade)
    for a in andamentos:
        d, desc, nossa = ler_data(a["data"]), a["descricao"], a["unidade"] == unidade
        if not d:
            continue
        if nossa and re.search(r"reabertura|remo[cç][aã]o d[eo] sobrestamento|remetido pela unidade", desc, re.I):
            eventos.append((d, "_entrada", a))
        elif nossa and re.search(r"conclus[aã]o do processo|conclu[ií]d[oa] (o )?processo|processo conclu[ií]do", desc, re.I):
            eventos.append((d, "Concluído (fechado) na unidade", a))
        elif nossa and re.search(r"sobrest", desc, re.I):
            eventos.append((d, "Sobrestado", a))
        elif not nossa and re.search(rf"remetido pela unidade\s+{u}\b", desc, re.I):
            eventos.append((d, f"Enviado para {a['unidade']}", a))
    if not eventos:
        return None
    d, acao, a = max(eventos, key=lambda x: x[0])
    if acao == "_entrada":
        return None
    return {"acao": acao, "usuario": a["usuario"], "usuario_nome": a.get("usuario_nome", ""),
            "data": a["data"], "descricao": a["descricao"], "nota": notas_andamento(andamentos, unidade, d)}


def anotar_datas_documentos(reg):
    """Data de cada documento = andamento mais antigo que cita o seu número SEI."""
    datas = {}
    for a in reg.get("andamentos", []):
        d = ler_data(a["data"])
        for num in re.findall(r"\b\d{6,9}\b", a["descricao"]):
            if d and (num not in datas or d < datas[num]):
                datas[num] = d
    for doc in reg.get("documentos", []):
        d = datas.get(numero_sei(doc["nome"]))
        doc["data"] = d.strftime("%d/%m/%Y") if d else ""


def anotar_motivos_documentos(reg):
    """Explica por que cada documento não foi lido, cruzando o tipo com o histórico."""
    eventos = {}
    for a in reg.get("andamentos", []):
        for num in re.findall(r"\b\d{6,9}\b", a["descricao"]):
            eventos.setdefault(num, []).append(a)
    for doc in reg.get("documentos", []):
        num, tipo = numero_sei(doc["nome"]), doc["tipo"]
        hist = eventos.get(num, [])
        texto_hist = " ".join(a["descricao"] for a in hist).lower()
        gerador = next((a["unidade"] for a in reversed(hist)
                        if re.search(r"gerad|inclu|cria|registro de documento", a["descricao"], re.I)), "")   # anexo: "Registro de documento externo"
        doc["unidade_geradora"] = gerador
        assinaturas = [a for a in hist if (m := ASSINADO_DOC.match(a["descricao"].strip())) and m[1] == num]
        if assinaturas:                          # histórico do mais recente para o mais antigo
            a_ = assinaturas[0]
            doc["assinado"] = True
            doc["assinado_em"] = a_["data"]
            nomes = []
            for x in reversed(assinaturas):      # todas as assinaturas, da primeira à última (coassinatura)
                n_ = x.get("usuario_nome") or x.get("usuario", "")
                if n_ and n_ not in nomes:
                    nomes.append(n_)
            doc["assinado_por"] = "; ".join(nomes)
        else:
            doc.setdefault("assinado", False)
        if tipo in LIDOS:
            motivo = ""
        elif doc.get("pulado"):
            motivo = doc["pulado"]
        elif tipo in ("fora_do_pdf", "sem_acesso", "nao_abriu") and doc.get("situacao_arvore") in MOTIVO_ARVORE:
            motivo = motivo_da_arvore({"situacao": doc["situacao_arvore"], "sigla": doc.get("sigla", "")})
        elif tipo == "cancelado" or "cancel" in texto_hist:
            motivo = "cancelado"
        elif "exclu" in texto_hist:
            motivo = "excluído"
        elif tipo in ("fora_do_pdf", "sem_acesso"):
            if not assinaturas:
                motivo = f"sem assinatura{(' (gerado por ' + gerador + ')') if gerador else ''}: só a unidade geradora vê"
            else:
                motivo = "não disponível para a unidade (restrito ou não incluído pelo SEI)"
        elif tipo == "digitalizado":
            motivo = "digitalizado (imagem; texto só por OCR, se houver): conferir no SEI"   # 2026-11-09.6
        elif tipo == "nao_lido":
            motivo = doc.get("motivo_leitura") or "formato não legível (planilha, imagem ou outro arquivo): abrir no SEI"
        else:
            motivo = "não abriu durante a coleta"
        doc["motivo"] = motivo


ORGAO = re.compile(r"^(secretaria|agência|agencia|companhia|procuradoria|controladoria|gabinete|instituto|"
                   r"fundação|fundacao|superintendência|superintendencia|câmara|camara|tribunal|ministério|"
                   r"ministerio|departamento|autarquia|comurg)\b.*", re.I)
MINUSCULAS = {"de", "da", "do", "das", "dos", "e", "em", "para"}


def capitalizar(nome):
    if nome.upper() != nome:
        return nome
    return " ".join(p.lower() if p.lower() in MINUSCULAS and i else p.capitalize()
                    for i, p in enumerate(nome.lower().split()))


def anotar_origem(reg, pasta_proc):
    """Órgão onde o processo nasceu: pelo cabeçalho do primeiro documento legível
    ('Secretaria Municipal de ...'); senão, pela sigla da unidade que autuou."""
    orgao = ""
    for doc in reg.get("documentos", [])[:5]:
        if doc["tipo"] not in LIDOS:
            continue
        arq = pasta_proc / "documentos" / doc["arquivo"]
        if not arq.exists():
            continue
        for linha in arq.read_text(encoding="utf-8").splitlines()[:40]:
            linha = re.sub(r"\s+", " ", linha).strip()
            if ORGAO.match(linha) and 12 < len(linha) < 120:
                orgao = capitalizar(linha.rstrip(" .-"))
                break
        if orgao:
            break
    if not orgao:
        prefixo = (reg.get("origem_unidade") or "").split("/")[0].upper()
        orgao = ORGAOS_CONHECIDOS.get(prefixo, prefixo)
    reg["origem_orgao"] = orgao


ORGAOS_CONHECIDOS = {"SEINFRA": "Secretaria Municipal de Infraestrutura Urbana"}   # complete se quiser


def nomes_usuarios(andamentos):
    """Matrícula -> nome, acumulado entre processos (o SEI mostra o nome ao passar o mouse)."""
    arq = BASE / "estado" / "_usuarios.json"
    legivel = True
    try:
        mapa = json.loads(arq.read_text(encoding="utf-8"))
    except FileNotFoundError:
        mapa = {}
    except Exception:
        mapa, legivel = {}, False
    novos = {a["usuario"]: a["usuario_nome"] for a in andamentos if a.get("usuario") and a.get("usuario_nome")}
    if any(mapa.get(k) != v for k, v in novos.items()):
        mapa.update(novos)
        if legivel:
            arq.parent.mkdir(parents=True, exist_ok=True)
            gravar_json_atomico(arq, mapa, indent=1)
        else:      # 2026-11-15 (revisão 2): não troca a lista de todas as unidades por uma quase vazia
            print(f"      aviso: {arq} ilegível; nomes novos não gravados")
    return mapa


def nome_de(login, mapa):
    return f"{mapa[login]} ({login})" if login and mapa.get(login) else (login or "")


def analisar_atribuicao(reg, unidade):
    """Atribuição na nossa unidade durante a passagem atual: a quem, por quem, desde quando,
    e o histórico (atribuições, reatribuições e remoções)."""
    mapa = nomes_usuarios(reg.get("andamentos", []))
    chegada = ler_data(reg.get("data_chegada", ""))
    eventos = []
    for a in reg.get("andamentos", []):
        desc = a["descricao"]
        if a["unidade"] != unidade or "atribu" not in desc.lower():
            continue
        d = ler_data(a["data"])
        if chegada and d and d < chegada:
            continue
        alvo = re.search(r"\b(m\d{3,})\b", desc) or re.search(r"\bpara\s+([\w.]+)", desc)
        eventos.append({"data": a["data"], "_d": d or datetime.min, "para": alvo.group(1) if alvo else "",
                        "por": a["usuario"], "removida": bool(re.search(r"remo|retir|cancel|desfe|exclu", desc, re.I))})
    eventos.sort(key=lambda e: e["_d"])
    atual, pelo_historico = reg.get("atribuido_a", ""), False
    # A ausência da coluna (ex.: pesquisa direta) permite inferir. A coluna vazia na
    # listagem atual é uma desatribuição e não pode ser desfeita por um evento antigo.
    informado = reg.get("atribuido_a") is not None and reg.get("coluna") != "(informado)"
    if not informado and not atual and eventos and not eventos[-1]["removida"]:
        atual, pelo_historico = eventos[-1]["para"], True
    r = {"atribuido_a": nome_de(atual, mapa), "atribuido_por": "", "atribuido_desde": "", "situacao": "", "historico": ""}
    ultimo = next((e for e in reversed(eventos) if not e["removida"] and (not atual or e["para"] == atual)), None)
    if atual:
        r["situacao"] = "Atribuído" + (" (pelo histórico)" if pelo_historico else "")
        if ultimo:
            r["atribuido_por"], r["atribuido_desde"] = nome_de(ultimo["por"], mapa), ultimo["data"]
            antes = [e for e in eventos if not e["removida"] and e["_d"] < ultimo["_d"] and e["para"] != atual]
            if antes:
                r["situacao"] = f"Reatribuído (antes: {nome_de(antes[-1]['para'], mapa)})"
    elif eventos and eventos[-1]["removida"]:
        e = eventos[-1]
        r["situacao"] = f"Sem atribuição: removida por {nome_de(e['por'], mapa)} em {e['data']}"
    else:
        r["situacao"] = "Sem atribuição"
    r["historico"] = "\n".join(
        f"{e['data']}: " + (f"atribuição {('de ' + nome_de(e['para'], mapa) + ' ') if e['para'] else ''}removida"
                            if e["removida"] else f"atribuído a {nome_de(e['para'], mapa)}")
        + f" por {nome_de(e['por'], mapa)}" for e in eventos)
    reg["atribuicao"] = r


def gravar_json_atomico(arq, dados, indent=None):
    gravar_atomico(arq, json.dumps(dados, ensure_ascii=False, indent=indent), modo=0o600)


def gravar_log(nome, dados):
    """Uma linha em logs/<nome> (processos.jsonl, varreduras.jsonl) com a unidade ativa; falha não para a varredura."""
    try:
        with open(BASE / "logs" / nome, "a", encoding="utf-8") as f:
            f.write(json.dumps({**dados, "unidade": sei_unidades.ativa()}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def pos_coleta(reg, pasta_proc, unidade, *, leve=False):
    """Depois da coleta (ou do reaproveitamento): saída, anotações, atribuição e gravação da pasta do processo.
    2026-11-15 (revisão 2): erro aqui é erro deste processo (fica na observação) e a varredura segue; sessão perdida,
    sem conexão e lista incompleta continuam parando a varredura."""
    try:
        if "Erro na coleta" in (reg.get("observacao") or "") and _json_de_coleta(pasta_proc / "dados.json"):
            return
        if reg.get("andamentos"):
            # Processo procurado fora da caixa: passou alguma vez pela unidade? Onde está agora?
            reg["passou_pela_unidade"] = reg["em_caixa"] or any(
                x.get("unidade") == unidade or unidade in x.get("descricao", "") for x in reg["andamentos"])
            reg["unidade_atual"] = reg["andamentos"][0].get("unidade", "")
            reg["unidade_atual_desde"] = reg["andamentos"][0].get("data", "")
        anotar_datas_documentos(reg)
        anotar_motivos_documentos(reg)    # antes da saída: ela usa a unidade_geradora que isto anota (agy r5 A4)
        if not reg["em_caixa"] and reg.get("andamentos"):
            reg["saida"] = saida_pelos_textos(reg, pasta_proc, unidade)
        if reg["em_caixa"] and reg.get("andamentos"):
            reg["remessas_mantido_aberto"] = remessas_mantendo_aberto(reg, unidade)
        anotar_origem(reg, pasta_proc)
        if reg.get("andamentos"):
            analisar_atribuicao(reg, unidade)
        gravar_processo(pasta_proc, reg, leve=leve)
    except (SessaoPerdida, SemConexao, ListaIncompleta):
        raise
    except Exception as e:
        reg["observacao"] = (reg.get("observacao", "") + f" Erro na coleta: {e}").strip()
        print(f"      erro depois da coleta: {e}")


def _estado_para_atualizar(arq):
    dados = _json_de_coleta(arq)
    if dados is None and arq.exists():
        # Atualizar metadados não comprova a visibilidade de um estado recuperado.
        return {"chaves": [], "ids": [], "acesso_coletado": None}
    return dados


def marcar_estado(numero, **campos):
    arq = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
    dados = _estado_para_atualizar(arq)
    if dados is None:
        dados = {"chaves": [], "ids": []}
    dados.update(numero=numero, **campos)
    gravar_json_atomico(arq, dados)


CABECALHO_DOC = re.compile(r"^(prefeitura|secretaria|ger[êe]ncia|diretoria|superintend|despacho|of[íi]cio|"
                           r"memorando|processo\s*n|processo:|interessad|refer[êe]ncia|goi[âa]nia\s*,|"
                           r"nota t[ée]cnica|parecer|unidade|sei\s*n)", re.I)
FIM_DOC = re.compile(r"documento assinado eletronicamente|a autenticidade d|refer[êe]ncia:\s*processo", re.I)


def curto_txt(t, n):
    t = re.sub(r"\s+", " ", t or "").strip()
    if len(t) <= n:
        return t
    corte = max(t.rfind(". ", 0, n), t.rfind("; ", 0, n))
    return t[:corte + 1] if corte > n * 0.5 else t[:n].rsplit(" ", 1)[0] + "…"


def motivo_do_texto(texto, n=600):
    """O corpo do documento sem o cabeçalho e sem o bloco de assinatura."""
    corpo = []
    for l in (x.strip() for x in (texto or "").splitlines()):
        if not l:
            continue
        if FIM_DOC.search(l) or re.match(r"goi[âa]nia\s*[,/-]?\s*\d", l, re.I):
            break
        if not corpo and (CABECALHO_DOC.search(l) or len(l) < 25):
            continue
        corpo.append(l)
    return curto_txt(" ".join(corpo), n)


def sigla_final(u):
    return (u or "").split("/")[-1].strip().upper()


def documento_da_saida(andamentos, unidade, saida, validos=None):
    """Último documento citado num andamento da própria unidade antes da saída
    (normalmente o despacho que encaminhou, concluiu ou sobrestou o processo).
    validos: números SEI dos documentos da própria unidade na árvore do processo. Número que não está lá
    (de outro processo, de bloco, de documento de outra unidade) não é o documento da saída."""
    limite = ler_data((saida or {}).get("data", ""))
    candidatos = []
    for a in andamentos:
        if a["unidade"] != unidade:
            continue
        d = ler_data(a["data"])
        if not d or (limite and (d > limite + timedelta(minutes=10)
                                 or (limite - d).days > JANELA_DOC_SAIDA_DIAS)):
            continue
        nums = re.findall(r"\b(\d{6,9})\b", a["descricao"])
        if validos is not None:
            nums = [n for n in nums if n in validos]
        if nums:
            candidatos.append((d, nums[-1], a))
    return max(candidatos, key=lambda x: x[0]) if candidatos else None


def completar_saida(s, unidade, numsei="", doc_nome="", texto="", data_doc=""):
    """Acrescenta à saída o destino, o documento e o motivo (para todos os caminhos)."""
    s = dict(s or {})
    m = re.match(r"Enviado para (.+)", s.get("acao", ""))
    s["destino"] = m.group(1).strip() if m else ""
    s["como"] = ("Enviado" if m else "Concluído" if "Conclu" in s.get("acao", "")
                 else "Sobrestado" if "Sobrest" in s.get("acao", "") else "Saiu")
    if doc_nome or numsei:
        s["documento"] = doc_nome or numsei
        s["documento_data"] = data_doc
    if texto:
        s["motivo"] = motivo_do_texto(texto)
        pasta = sei_unidades.raiz() / "estado" / "saidas"
        pasta.mkdir(parents=True, exist_ok=True)
        arq = pasta / f"{slug(s.get('numero', '') or 'processo')}_{numsei or 'doc'}.txt"
        gravar_atomico(arq, texto)
        s["arquivo_motivo"] = str(arq)
    elif "motivo" not in s:
        s["motivo"] = ("" if not (doc_nome or numsei) else
                       f"o documento da {unidade} que acompanhou a saída não tem texto legível (abrir no SEI)")
    s["consultado_em"] = datetime.now().isoformat(timespec="minutes")
    s["justificada"] = bool(s.get("data"))
    return s


async def consultar_saida(page, numero, unidade, estado):
    """Processo que saiu da caixa: abre o histórico (como, quando, quem, para onde) e o
    documento da GEREST que justificou a saída (por quê). Só cliques; só leitura."""
    vazio = {"acao": "", "usuario": "", "usuario_nome": "", "data": "", "descricao": "", "numero": numero}
    try:
        arvore = await abrir_processo(page, numero, estado)
        andamentos = await ler_andamentos(page, arvore, estado)
    except SessaoPerdida:
        raise
    except Exception as e:
        try:
            await voltar_controle(page, estado)
        except SessaoPerdida:
            raise
        except Exception:
            pass
        return {**vazio, "acao": f"Saiu da caixa (não foi possível consultar: {e})", "justificada": False,
                "consultado_em": datetime.now().isoformat(timespec="minutes")}
    s = detectar_saida(andamentos, unidade) or {
        **vazio, "acao": "Saiu da caixa (ação não identificada no histórico)",
        "descricao": andamentos[0]["descricao"] if andamentos else "",
        "nota": notas_andamento(andamentos, unidade)}
    s["numero"] = numero
    if andamentos:
        # O histórico lido aqui é o único registro do que a unidade fez entre a última coleta e a saída
        # (despacho, assinaturas): os relatórios juntam este arquivo ao dados.json, que fica com a coleta antiga.
        pasta = sei_unidades.raiz() / "estado" / "saidas"
        pasta.mkdir(parents=True, exist_ok=True)
        arq = pasta / f"{slug(numero)}_andamentos.json"
        gravar_atomico(arq, json.dumps(andamentos, ensure_ascii=False))
        s["andamentos_arquivo"] = str(arq)
    numsei, doc_nome, texto, data_doc = "", "", "", ""
    achado, docs, arvore = None, None, None
    try:
        arvore = await reabrir(page, numero, estado)
        _, docs = await listar_documentos(arvore, numero)
    except SessaoPerdida:
        raise
    except Exception as e:
        print(f"      não consegui ler a árvore do processo: {e}")
    if docs is not None:
        nossos = {numero_sei(d["texto"]) for d in docs
                  if sigla_final(d.get("sigla")) in ("", sigla_final(unidade))} - {""}
        achado = documento_da_saida(andamentos, unidade, s, validos=nossos)
        s["depois_da_saida"] = producao_do_destino(docs, unidade, s)
    if achado:
        d_doc, numsei, _ = achado
        data_doc = d_doc.strftime("%d/%m/%Y")
        try:
            doc = next((d for d in docs if numero_sei(d["texto"]) == numsei), None)
            if doc:
                doc_nome = doc["texto"]
                print(f"      lendo o documento da saída: {doc_nome}")
                r = await ler_documento(page, arvore, doc, estado)
                if r and r.get("tipo") in ("html", "pdf"):
                    texto = corrigir_texto(r["texto"])
        except SessaoPerdida:
            raise
        except Exception as e:
            print(f"      não consegui ler o documento da saída: {e}")
    try:
        await voltar_controle(page, estado)
    except SessaoPerdida:
        raise
    except Exception:
        pass
    s = completar_saida(s, unidade, numsei, doc_nome, texto, data_doc)
    if not achado and s.get("justificada"):
        if docs is None:
            s["motivo"] = "não consegui ler a árvore do processo para achar o documento da saída"
        else:
            s["motivo"], s["sem_documento"] = SEM_DOC_OFICIAL.format(unidade=unidade), True
    return s


SEM_DOC_OFICIAL = "saída sem documento oficial da {unidade} (tramitado sem despacho da unidade)"


def producao_do_destino(docs, unidade, saida):
    """Documentos da unidade de destino que aparecem na árvore depois do último documento da nossa unidade
    (a árvore está em ordem). Só para notícia: não são o motivo da saída."""
    m = re.match(r"Enviado para (.+)", (saida or {}).get("acao", ""))
    destino = sigla_final((saida or {}).get("destino") or (m.group(1) if m else ""))
    if not destino or destino == sigla_final(unidade):
        return []
    nossa = sigla_final(unidade)
    ultimo = max((i for i, d in enumerate(docs) if sigla_final(d.get("sigla")) == nossa), default=-1)
    return [re.sub(r"\s+", " ", d["texto"]).strip()
            + ("" if d.get("assinado_arvore") else " (sem assinatura)")
            for d in docs[ultimo + 1:] if sigla_final(d.get("sigla")) == destino and not d.get("riscado")][:3]


def saida_pelos_textos(reg, pasta_proc, unidade):
    """Saída de um processo coletado por inteiro (/varrer de um processo fora da caixa):
    o documento da saída já foi lido, então o motivo vem dos arquivos da coleta."""
    s = detectar_saida(reg["andamentos"], unidade)
    if not s:
        return None
    s["numero"] = reg["numero"]
    nossos = {numero_sei(d.get("nome", "")) for d in reg.get("documentos", [])
              if d.get("unidade_geradora") in ("", unidade)} - {""}
    achado = documento_da_saida(reg["andamentos"], unidade, s, validos=nossos)
    numsei, nome, texto, data_doc = "", "", "", ""
    if achado:
        numsei, data_doc = achado[1], achado[0].strftime("%d/%m/%Y")
        doc = next((d for d in reg.get("documentos", []) if numero_sei(d.get("nome", "")) == numsei), None)
        if doc:
            nome = doc.get("nome", "")
            arq = pasta_proc / "documentos" / doc.get("arquivo", "")
            if doc.get("arquivo") and arq.exists():
                texto = arq.read_text(encoding="utf-8", errors="ignore")
    s = completar_saida(s, unidade, numsei, nome, texto, data_doc)
    if not achado and s.get("justificada"):
        s["motivo"], s["sem_documento"] = SEM_DOC_OFICIAL.format(unidade=unidade), True
    return s


def voltou_campos(numero):
    """Processo que estava fora e voltou: guarda a saída antiga como 'ultima_saida'."""
    arq = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
    e = _json_de_coleta(arq) or {}
    if e.get("em_caixa") is False and e.get("saida"):
        return {"ultima_saida": e["saida"], "saida": None, "saida_revisada": None,      # a próxima saída é outra
                "voltou_em": datetime.now().isoformat(timespec="minutes")}
    return {}


def chaves_andamentos(andamentos):
    return [f"{a['data']}|{a['unidade']}|{a['descricao']}" for a in andamentos
            if not IGNORAR_ANDAMENTO.search(a["descricao"])]


def ultimo_andamento(andamentos):
    datas = [d for d in (ler_data(a["data"]) for a in andamentos) if d]
    return max(datas) if datas else None


def so_carimbo(t):
    """Registro do PDF do processo lido antes de 2026-11-09.6 com página que só tem o carimbo do SEI (e "CamScanner")."""
    if not t or t.get("tipo") not in ("pdf_processo", "digitalizado"):
        return False
    for corpo in re.split(r"^--- página \d+ do PDF[^\n]*---$", t.get("texto", ""), flags=re.M)[1:]:
        linhas = [l for l in corpo.splitlines() if l.strip()]
        if linhas and all(CARIMBO.search(l) or CAMSCANNER.match(l) for l in linhas):
            return True
    return False


def reler_pranchas(textos, docs, numero):
    """2026-11-09.7: prancha > A3 lida antes do texto por linha (rótulo separado do valor): refaz o texto a partir do PDF
    já guardado (anexo em cache_anexos/, PDF do processo em cache_pdf/), sem baixar nada. A marca "reagrupado" no texto
    evita repetir. Grava em cache_docs o que mudou."""
    if fitz is None:
        return
    pdf_proc, aberto = BASE / "cache_pdf" / f"{slug(numero)}.pdf", None
    try:
        for d in docs:
            t = textos.get(d["id"])
            if not t or "reagrupado" in t["texto"][:400]:
                continue
            try:
                if t.get("tipo") == "pdf" and "[desenho/prancha" in t["texto"][:400].lower():
                    orig = Path(t.get("original") or "x")
                    orig = orig if orig.is_file() else BASE / "cache_anexos" / orig.name    # o caminho gravado pode ser de outra máquina
                    if not orig.is_file():
                        continue
                    novo = {**t, "texto": pdf_para_texto(orig.read_bytes())}
                    if erro_leitura_pdf(novo["texto"]):
                        continue
                elif t.get("tipo") == "pdf_processo" and t.get("paginas") and pdf_proc.exists():
                    ini, fim = (int(x) for x in t["paginas"].split("-"))
                    aberto = aberto or fitz.open(str(pdf_proc))
                    grandes = [n for n in range(ini - 1, fim) if eh_prancha(aberto[n])]
                    if not grandes:                  # shortcut: sem marca, o PDF é aberto a cada coleta só para medir as páginas; subir se pesar
                        continue
                    texto = t["texto"]
                    for n in grandes:
                        corpo = limpar_pagina(corrigir_texto(texto_pagina(aberto[n])), d["texto"])
                        texto = re.sub(rf"(--- página {n + 1} do PDF(?: \(OCR\))? ---\n).*?(?=\n\n--- página \d+ do PDF|\Z)",
                                       lambda m: m.group(1) + corpo, texto, flags=re.S)
                    novo = {**t, "texto": "[Prancha: texto reagrupado por linha]\n" + texto}
                else:
                    continue
            except Exception as e:
                print(f"      (releitura da prancha {d['texto']}: {e})")
                continue
            textos[d["id"]] = novo
            gravar_json_atomico((BASE / "cache_docs" / f"{d['id']}.json"), novo)
    finally:
        if aberto is not None:
            aberto.close()


def ler_digitalizados(textos, docs, numero):
    """2026-11-09.6: documentos do PDF do processo com páginas sem texto (escaneadas): OCR dessas páginas no PDF guardado
    em cache_pdf/ (até OCR_PAGINAS/OCR_SEGUNDOS por documento e OCR_SEGUNDOS_PROCESSO no processo), com os mesmos avisos
    do pdf_para_texto. Registro antigo só com o carimbo é refeito antes pelo próprio texto guardado (é o texto do pypdf;
    reextrair do PDF custa ~3 s por página escaneada no Pi). Grava em cache_docs o que mudou."""
    mudou = set()
    reler_pranchas(textos, docs, numero)
    for d in docs:
        t = textos.get(d["id"])
        if so_carimbo(t):
            blocos = re.split(r"^(--- página \d+ do PDF ---)\n?", t["texto"], flags=re.M)[1:]
            paginas = [f"{h}\n{limpar_pagina(c, '')}" for h, c in zip(blocos[::2], blocos[1::2])]
            vazias = sum(p.endswith(SEM_TEXTO) for p in paginas)
            textos[d["id"]] = {**t, "tipo": "digitalizado" if vazias == len(paginas) else "pdf_processo",
                               "texto": "\n\n".join(paginas)}
            mudou.add(d["id"])
    arq = BASE / "cache_pdf" / f"{slug(numero)}.pdf"
    if ocr_disponivel() and arq.exists():
        sem_saldo = OCR_SEGUNDOS_VARREDURA - _OCR_GASTO[0] <= 0
        if sem_saldo:                             # segue até a gravação: o que já foi refeito acima não se perde
            print(f"      OCR: limite de {OCR_SEGUNDOS_VARREDURA} s desta execução; fica para a próxima coleta")
        inicio = time.time()
        pdf, versao_pdf = None, None
        fim = inicio + min(OCR_SEGUNDOS_PROCESSO - _OCR_PROCESSO[0], OCR_SEGUNDOS_VARREDURA - _OCR_GASTO[0])
        try:
            for d in ([] if sem_saldo else docs):
                t = textos.get(d["id"])
                if not t or t.get("tipo") not in ("pdf_processo", "digitalizado") or not _ocr_processo_pendente(t["texto"]):
                    continue
                vazias = [int(n) - 1 for n in re.findall(r"^--- página (\d+) do PDF ---\n" + re.escape(SEM_TEXTO), t["texto"], re.M)]
                if not vazias:
                    continue
                if time.time() >= fim:      # sem marca de OCR: fica para a próxima coleta
                    print(f"      OCR: limite de {OCR_SEGUNDOS_PROCESSO} s do processo; o resto fica para a próxima coleta")
                    break
                try:
                    pdf = pdf or fitz.open(str(arq))
                    if not versao_pdf:
                        with arq.open("rb") as fonte:
                            versao_pdf = hashlib.file_digest(fonte, "sha256").hexdigest()
                    # As páginas sem texto também precisam ficar marcadas como tentadas.
                    chave = hashlib.sha256(f"{versao_pdf}:{d['id']}".encode()).hexdigest()
                    ocr, parou = ocr_das_paginas(pdf, vazias, fim - time.time(), chave=chave)
                except Exception as e:
                    print(f"      (OCR de {d['texto']}: {e})")
                    continue
                texto = re.sub(r"\A(?:\[(?:Texto das páginas marcadas \(OCR\)|OCR tentado|OCR parou)[^\n]*\n)+", "", t["texto"])
                ja_lidas = "(OCR) ---" in texto      # 2026-11-30: páginas lidas numa tentativa anterior
                for i, lido in ocr.items():
                    texto = texto.replace(f"--- página {i + 1} do PDF ---\n{SEM_TEXTO}", f"--- página {i + 1} do PDF (OCR) ---\n{lido}")
                avisos = ["[Texto das páginas marcadas (OCR) lido por OCR: pode ter erros; confira na imagem da página]"
                          if ocr or ja_lidas else "[OCR tentado: nenhum texto reconhecido]"]
                if parou is not None:
                    avisos.append(f"[OCR parou na página {parou + 1} do PDF: limite de {OCR_PAGINAS} páginas ou "
                                  f"{OCR_SEGUNDOS} s por documento ({OCR_SEGUNDOS_PROCESSO} s por processo)]")
                textos[d["id"]] = {**t, "tipo": "pdf_processo" if ocr or ja_lidas else t["tipo"],
                                   "texto": "\n".join(avisos + [texto])}
                mudou.add(d["id"])
                print(f"      OCR de {d['texto']}: {len(ocr)} de {len(vazias)} página(s) sem texto lidas")
        finally:
            if pdf is not None:
                pdf.close()
        gasto = time.time() - inicio
        _OCR_GASTO[0] += gasto
        _OCR_PROCESSO[0] += gasto
    for i in mudou:
        gravar_json_atomico((BASE / "cache_docs" / f"{i}.json"), textos[i])


async def obter_textos(page, arvore, reg, raiz_id, docs, estado, usar_pdf, ja_coletado=False, rapido=False, *, leve=False):
    """Processo novo: gera o PDF do processo (se falhar, lê um a um).
    Processo já coletado: lê no navegador só os documentos sem cache válido.
    Processo fora da unidade ou restrito: não gera PDF (falha ou demora) e lê um a um, rápido.
    Na leve, guarda o PDF e os textos extraíveis, deixando o OCR e as conversões para outra coleta."""
    falharam = set(reg.get("_ids_falharam", []))
    numero = reg["numero"]
    falhas_ocr = completar_ocr_local(docs) if ja_coletado and not leve else set()
    if rapido:
        motivo = "restrito/sigiloso" if reg.get("acesso_restrito") else "fora da caixa da unidade"
        print(f"      processo {motivo}: leitura rápida no navegador, sem gerar PDF")
        textos = await ler_um_a_um(page, arvore, numero, docs, estado, rapido=True, ja_falharam=falharam,
                                   leve=leve, falhas_ocr=falhas_ocr)
        sem = sum(1 for t in textos.values() if t.get("tipo") in ("sem_acesso", "nao_abriu"))
        reg["fonte_textos"] = f"navegador (leitura rápida, processo {motivo}): {sem} documento(s) sem acesso"
        marcar_restrito_sem_leitura(reg, textos)
        if not leve and any(t.get("tipo") in ("pdf_processo", "digitalizado") for t in textos.values()):
            ler_digitalizados(textos, docs, numero)
        return arvore, textos
    if ja_coletado:
        pend = docs_pendentes(docs, leve=leve, falhas_ocr=falhas_ocr)
        if len(pend) <= MAX_DOCS_NAVEGADOR or not usar_pdf or any(map(documento_editavel, pend)):
            reaproveitados = len([d for d in docs if not d["riscado"]]) - len(pend)
            print(f"      já coletado antes: {reaproveitados} documento(s) do cache, "
                  f"{len(pend)} para abrir no navegador")
            textos = await ler_um_a_um(page, arvore, numero, docs, estado, ja_falharam=falharam,
                                       leve=leve, falhas_ocr=falhas_ocr)
            if not leve:
                ler_digitalizados(textos, docs, numero)
            reg["fonte_textos"] = (f"navegador (incremental): {len(pend)} documento(s) aberto(s) agora, "
                                   f"{reaproveitados} reaproveitado(s) de coletas anteriores")
            return arvore, textos
        print(f"      já coletado antes, mas {len(pend)} documentos sem cache "
              f"(mais que {MAX_DOCS_NAVEGADOR}): gerando o PDF do processo")
    manifesto = BASE / "cache_pdf" / f"{slug(numero)}.json"
    ids = [d["id"] for d in docs]
    try:                         # 2026-11-14 (revisão): manifesto ilegível (reinício no meio da gravação) = sem manifesto
        m = json.loads(manifesto.read_text(encoding="utf-8")) if manifesto.exists() else None
    except (OSError, ValueError):
        m = None
    if isinstance(m, dict) and m.get("gerado_em"):
        ult = ultimo_andamento(reg.get("andamentos", []))
        if m.get("ids") == ids and (not ult or ult <= datetime.fromisoformat(m["gerado_em"])):
            if any(map(documento_editavel, docs)):
                return await obter_textos(page, arvore, reg, raiz_id, docs, estado, usar_pdf,
                                          ja_coletado=True, leve=leve)
            if not leve and not ja_coletado:
                falhas_ocr = completar_ocr_local(docs)
            textos, sem_cache = {}, set()
            for doc in docs:
                i = doc["id"]
                if doc.get("pular"):
                    textos[i] = texto_pulado(doc)
                    continue
                t = ler_cache(i)
                if not t:
                    sem_cache.add(i)
                textos[i] = t or m.get("fora", {}).get(i)   # cache truncado = sem cache (relê)
            if not falhas_ocr and all(t and not erro_leitura_pdf(t.get("texto")) and t.get("assinado") is not False and (leve or not (
                    t.get("conversao_pendente") or (pdf_com_ocr_pendente(t) and (i in sem_cache or not cache_valido(t)))))
                    for i, t in textos.items()):
                for t in textos.values():
                    renovar_anexos(t)
                reg["fonte_textos"] = f"PDF do processo de {m['gerado_em'][:10]} (sem mudanças desde então)"
                print("      sem mudanças desde o último PDF: textos reaproveitados")
                if not leve:
                    ler_digitalizados(textos, docs, numero)
                return arvore, textos
    if usar_pdf:
        try:
            dados = await gerar_pdf_processo(page, arvore, raiz_id, estado)
            textos = mapear_documentos(docs, dividir_pdf(dados))
            identidade = hashlib.sha256(dados).hexdigest()
            for t in textos.values():
                if t.get("paginas"):
                    t["pdf_sha256"] = identidade
            gravar_atomico(BASE / "cache_pdf" / f"{slug(numero)}.pdf", dados)
            if not leve:
                ler_digitalizados(textos, docs, numero)
            for doc in docs:
                i = doc["id"]
                t = textos.get(i)
                if t and t["tipo"] in ("pdf_processo", "digitalizado"):
                    if documento_editavel(doc):
                        t["assinado"] = False
                    gravar_json_atomico((BASE / "cache_docs" / f"{i}.json"), t)
            reg["fonte_textos"] = "PDF do processo gerado pelo SEI"
            fora = [d for d in docs if textos.get(d["id"], {}).get("tipo") == "fora_do_pdf" and not d["riscado"]]
            print(f"      PDF dividido: {sum(1 for t in textos.values() if t['tipo'] == 'pdf_processo')} "
                  f"documentos com texto, {len(fora)} fora do PDF")
            if fora:                     # o SEI deixa alguns documentos fora do PDF: tenta cada um no navegador
                print(f"      tentando no navegador os {len(fora)} documento(s) fora do PDF")
                arvore = await reabrir(page, numero, estado)
                extra = await ler_um_a_um(page, arvore, numero, fora, estado, rapido=bool(reg.get("acesso_restrito")),
                                          ja_falharam=falharam, leve=leve, falhas_ocr=falhas_ocr)
                for i, t in extra.items():
                    if t.get("tipo") in LIDOS or t.get("tipo") == "sem_acesso" or t.get("desenho") or t.get("original") or t.get("conversao_pendente"):
                        textos[i] = t
                lidos_fora = sum(1 for i in extra if extra[i].get("tipo") in LIDOS)
                reg["fonte_textos"] += f" + {lidos_fora} de {len(fora)} fora do PDF lidos no navegador"
            gravar_json_atomico(manifesto, {
                "ids": ids, "gerado_em": datetime.now().isoformat(timespec="minutes"),
                "fora": {i: t for i, t in textos.items() if t["tipo"] not in ("pdf_processo", "digitalizado")}})
            return arvore, textos
        except SessaoPerdida:
            raise
        except Exception as e:
            print(f"      PDF do processo falhou ({e}); lendo documento por documento")
            reg["observacao"] = (reg.get("observacao", "") + f" PDF falhou: {e}.").strip()
            arvore = await reabrir(page, numero, estado)
    textos = await ler_um_a_um(page, arvore, numero, docs, estado, ja_falharam=falharam,
                               leve=leve, falhas_ocr=falhas_ocr)
    reg["fonte_textos"] = "documento por documento"
    return arvore, textos


def _versao_texto(tipo, corpo):
    """Hash do texto legível. Só a mudança de um aviso de progresso do OCR não é evidência nova."""
    if tipo not in LIDOS and not (tipo == "digitalizado" and "(OCR) ---" in corpo):
        return ""
    if tipo in ("pdf", "pdf_processo", "digitalizado"):
        corpo = re.sub(r"\A(?:\[(?:Texto das páginas marcadas \(OCR\)|OCR tentado|OCR parou|OCR adiado|"
                       r"PDF de \d+ página\(s\) com pouco ou nenhum texto)[^\n]*\n?)+", "", corpo)
        if not re.sub(r"^--- página [^\n]* ---$", "", corpo.replace(SEM_TEXTO, ""), flags=re.M).strip():
            return ""
    corpo = corpo.strip()
    return hashlib.sha256(corpo.encode("utf-8")).hexdigest() if corpo else ""


def _versoes_anteriores(pasta, documentos, editaveis):
    """Lê a versão antes de substituir arquivos na própria pasta. Abrange coletas antigas sem hash."""
    versoes = {}
    for d in documentos:
        i = d.get("id")
        versao = d.get("versao_texto", "")
        if (not versao or i in editaveis) and d.get("arquivo") and d.get("tipo") in (*LIDOS, "digitalizado"):
            try:
                anterior = (pasta / "documentos" / d["arquivo"]).read_text(encoding="utf-8")
                versao = _versao_texto(d.get("tipo"), anterior.split("\n", 2)[-1])
            except (OSError, UnicodeError):
                pass
        versoes[i] = versao
    return versoes


def gravar_documentos(pasta_proc, docs, textos):
    pasta_docs = pasta_proc / "documentos"
    pasta_docs.mkdir(parents=True, exist_ok=True)
    lista = []
    for i, doc in enumerate(docs, 1):
        t = textos.get(doc["id"]) or {"tipo": "nao_lido", "texto": "[sem texto]"}
        nome_arq = f"{i:03d}_{slug(doc['texto'])}.txt"
        corpo = paginas_do_documento(t["texto"], t.get("paginas"))
        conteudo = f"{doc['texto']}\n{'=' * 70}\n{corpo}\n"
        try:
            igual = (pasta_docs / nome_arq).read_text(encoding="utf-8") == conteudo
        except (OSError, UnicodeDecodeError):
            igual = False
        if not igual:                            # idêntico (ex.: hardlink de outra unidade/dia): não regrava
            gravar_atomico(pasta_docs / nome_arq, conteudo)
        item = {"ordem": i, "id": doc["id"], "nome": doc["texto"], "tipo": t["tipo"],
                "paginas_pdf": t.get("paginas", ""), "arquivo": nome_arq, "motivo_leitura": t.get("motivo", "")}
        if t["tipo"] in LIDOS and erro_leitura_pdf(t.get("texto")):
            item["tipo"] = "nao_abriu"           # PDF baixado, mas ilegível: não conta como lido e é tentado de novo
            item["motivo_leitura"] = "PDF com erro de leitura"
        if item["tipo"] in ("pdf_processo", "digitalizado"):
            item["ocr_pendente"] = _ocr_processo_pendente(t["texto"])
        versao = _versao_texto(item["tipo"], corpo)
        if versao:
            item["versao_texto"] = versao
            if item["tipo"] == "digitalizado":
                item["tipo"] = "pdf_processo"
        for k in ("original", "formato", "tamanho", "previa", "pdf_sha256"):
            if t.get(k):
                item[k] = t[k]
        if "situacao" in doc:                # o que a árvore mostrava (decide se vale reabrir depois)
            item["arvore"] = assinatura_arvore(doc)
            item["situacao_arvore"] = doc["situacao"]
            if doc.get("sigla"):
                item["sigla"] = doc["sigla"]
        if "assinado_arvore" in doc:
            item["assinado_arvore"] = doc["assinado_arvore"]
        if t.get("conversao_pendente"):
            item["conversao_pendente"] = True
        if t.get("pulado"):
            item["pulado"] = t["pulado"]
        folha_grande = "[Desenho/prancha" in t.get("texto", "")[:200]
        interno = documento_interno(doc)
        if interno is not None:
            item["interno"] = interno
        item["categoria"] = categoria_documento(doc["texto"], t.get("formato", ""), folha_grande, item.get("interno"))
        if folha_grande:
            item["folha_grande"] = True
        if item["categoria"] == "desenho":
            item["desenho"] = True
        lista.append(item)
    return lista


def formatar(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m/%Y %H:%M")
    except (TypeError, ValueError):
        return iso or ""


JS_RESTRICAO = r"""() => {
    for (const el of document.querySelectorAll('[title],[alt]')) {
        const t = (el.getAttribute('title') || '') + ' ' + (el.getAttribute('alt') || '');
        if (/sigilos|acesso\s*restrito|restrito/i.test(t)) return t.trim().slice(0, 80);
    }
    return '';
}"""


async def detectar_restricao(arvore, *, incerto=""):
    """Lê a restrição da árvore. A coleta usa incerto=None para guardar uma verificação inconclusiva."""
    try:
        return await avaliar(arvore, JS_RESTRICAO)
    except Exception:
        return incerto


def arq_varredura():
    return sei_unidades.raiz() / "estado" / "_varredura.json"



def remessas_mantendo_aberto(reg, unidade):
    """Envios da unidade para outra, nesta passagem, com o processo continuando aberto aqui."""
    chegada = ler_data(reg.get("data_chegada", ""))
    saidas = []
    for a in reg.get("andamentos", []):
        m = re.search(rf"remetido pela unidade\s+{re.escape(unidade)}\b", a.get("descricao", ""), re.I)
        quando = ler_data(a.get("data", ""))
        if m and a.get("unidade") and a["unidade"] != unidade and quando and (not chegada or quando >= chegada):
            saidas.append({"data": a["data"], "destino": a["unidade"], "usuario": a.get("usuario", ""),
                           "chave": f"{a['data']}|{a['unidade']}"})
    return saidas[:10]


# 2026-10-24.7: ordem da caixa. No SEI, o processo sobe para o topo da coluna quando a unidade mexe nele (documento
# criado ou assinado, anexo, atribuição) ou quando chega; quem não mexeu mantém a ordem relativa. Comparando a lista de
# agora com a da última conferência que olhou todos os processos, dá para achar o que mudou sem abrir nenhum.
# Andamentos de outras unidades quase nunca mexem na ordem (21/10/2026: 31 de 621): para eles, a varredura da noite.
def arq_ordem_conferida():
    return sei_unidades.raiz() / "estado" / "_ordem_conferida.json"



def gravar_ordem_conferida(itens):
    arq = arq_ordem_conferida()
    lista = {"em": datetime.now().isoformat(timespec="microseconds"),
             "ordem": [{"numero": it["numero"], "coluna": it.get("coluna", "")} for it in itens]}
    try:
        from jasei.resolucao import registrar
        registrar(arq.parent, lista)
    except (OSError, ValueError, KeyError, TypeError) as erro:
        print(f"(não registrei o histórico da resolução de caixa: {erro})")
    gravar_atomico(arq, json.dumps(lista, ensure_ascii=False))



def mudancas_na_ordem(itens, conferida):
    """(novos, subiram, sairam) entre a lista de agora e a da última conferência ({"ordem": [{numero, coluna}]}).
    subiram: passaram na frente de alguém na coluna ou trocaram de coluna (Gerados ↔ Recebidos)."""
    antes = conferida.get("ordem") or []
    coluna_antes = {so_digitos(x["numero"]): x.get("coluna", "") for x in antes}
    agora = {so_digitos(it["numero"]) for it in itens}
    novos = [it["numero"] for it in itens if so_digitos(it["numero"]) not in coluna_antes]
    sairam = [x["numero"] for x in antes if so_digitos(x["numero"]) not in agora]
    subiram = [it["numero"] for it in itens if so_digitos(it["numero"]) in coluna_antes
               and coluna_antes[so_digitos(it["numero"])] != it.get("coluna", "")]
    for coluna in sorted({x.get("coluna", "") for x in antes}):
        pos = {so_digitos(x["numero"]): i for i, x in enumerate(y for y in antes if y.get("coluna", "") == coluna)}
        seq = [(it["numero"], pos[so_digitos(it["numero"])]) for it in itens
               if it.get("coluna", "") == coluna and so_digitos(it["numero"]) in pos]
        # 2026-10-30.1 (pedido do Gustavo): do ponto em que a lista fica igual à da última conferência até o fim, nada
        # mudou (quem se mexe sobe para o topo). Corta essa cauda e procura quem se mexeu só no começo da lista.
        antes_col = sorted(p for _, p in seq)
        igual = 0
        while igual < len(seq) and seq[-1 - igual][1] == antes_col[-1 - igual]:
            igual += 1
        cabeca = seq[:len(seq) - igual]
        # Se 3 e depois 2 foram para o topo, [2, 3, 1] mantém [2, 3] em ordem. Ambos
        # passaram pelo 1. Uma subsequência crescente excluiria justamente os dois.
        menor, passaram = len(pos), []
        for numero, posicao in reversed(cabeca):
            if posicao > menor:
                passaram.append(numero)
            menor = min(menor, posicao)
        subiram.extend(reversed(passaram))
        CORTE_ORDEM[coluna] = {"olhados": len(cabeca), "iguais_ate_o_fim": igual}
    return novos, subiram, sairam


CORTE_ORDEM = {}                                  # coluna → quantos foram comparados e quantos ficaram iguais até o fim


def _json_de_coleta(arq):
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else None
    except (OSError, ValueError):
        return None


def _data_de_coleta(valor):
    try:
        data = datetime.fromisoformat(valor)
        return data if data.tzinfo is None else None
    except (TypeError, ValueError):
        return None


def antigos_para_conferir(itens, mudaram, lidos, *, agora=None):
    """Amostra limitada na completa, mesmo sem inversão. Uma leitura bem-sucedida gira a fila."""
    limite = (agora or datetime.now()) - timedelta(days=COMPLETA_A_CADA_DIAS)
    candidatos = []
    for item in itens:
        numero = item["numero"]
        if item.get("nao_visualizado") or numero in lidos or so_digitos(numero) in mudaram:
            continue
        e = _json_de_coleta(sei_unidades.raiz() / "estado" / f"{slug(numero)}.json")
        if not e or e.get("em_caixa") is False or e.get("sem_coleta") or not e.get("pasta"):
            continue
        quando = _data_de_coleta(e.get("verificado_em")) or _data_de_coleta(e.get("coletado_em"))
        if quando and quando < limite:
            candidatos.append((quando, so_digitos(numero)))
    return {n for _, n in sorted(candidatos)[:RECONFERIR_ANTIGOS]}


def historico_cortado(dados):
    """Parou no fim de uma página de 100, sem chegar à abertura do processo e sem o total do SEI confirmando."""
    if dados.get("historico_incompleto"):
        return True
    a = dados.get("andamentos") or []
    return (len(a) >= 100 and len(a) % 100 == 0 and not dados.get("historico_confirmado")
            and not re.search(r"\b(?:gerado|autuado|criado)\b", a[-1].get("descricao", ""), re.I))


def reler_cortado(dados):
    """Histórico cortado volta a ser aberto; o que o SEI já não entregou inteiro, só 1x por semana."""
    tentado = _data_de_coleta(dados.get("historico_incompleto"))
    return historico_cortado(dados) and (not tentado or datetime.now() - tentado > timedelta(hours=RELER_PENDENTES_HORAS))


def conferir_rascunho(dados, conferido):
    """Documento sem assinatura pode ser editado sem mexer na ordem da caixa. 23/12/2026 (dono): toda noite só o recente;
    o antigo, 1x por semana (os despachos da limpeza faziam a DIRPPO reabrir 83 processos por noite)."""
    datas = [ler_data(str(d.get("data") or "")) for d in dados.get("documentos", []) if documento_editavel(d)]
    if not datas:
        return False
    agora, visto = datetime.now(), _data_de_coleta(conferido)
    return (not visto or agora - visto > timedelta(hours=RELER_PENDENTES_HORAS)
            or any(not x or agora - x < timedelta(days=RASCUNHO_RECENTE_DIAS) for x in datas))


def ids_conferem(estado, dados):
    return "ids" not in estado or estado["ids"] == [d.get("id") for d in dados.get("documentos", [])]


def pendencia_no_sei(d):
    """Leitura que só se completa abrindo o processo; páginas escaneadas ("ocr") são lidas à parte (ocr_local)."""
    return d.get("leitura_pendente") not in (None, False, "", "ocr")


def pular_pela_ordem(numero):
    """2026-10-30.1: na varredura rápida, processo que não se mexeu na ordem da caixa não teve andamento na unidade:
    reaproveita a última coleta sem abrir (2026-11-26.13: vale também para a completa da noite). Devolve a tupla de
    pode_pular ou None (abre: sem coleta anterior, documentos apagados ou documento pendente para reler)."""
    arq = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
    e = _json_de_coleta(arq)
    if not e or e.get("sem_coleta") or pendencia_no_sei(e) or e.get("em_caixa") is False:
        return None
    pasta = Path(e.get("pasta", "") or "/nao")
    conferido = e.get("verificado_em") or e.get("coletado_em", "")
    if not (pasta / "dados.json").exists() or not _data_de_coleta(conferido) or not (pasta / "documentos").exists():
        return None
    prev = _json_de_coleta(pasta / "dados.json")
    if (prev is None or not ids_conferem(e, prev) or pendencia_no_sei(prev) or reler_cortado(prev)
            or conferir_rascunho(prev, conferido)):
        return None
    releitura = _data_de_coleta(e.get("releitura_em"))
    if any(d.get("tipo") in ("fora_do_pdf", "sem_acesso", "nao_abriu") and not d.get("pulado")
           for d in prev.get("documentos", [])) \
            and (not releitura or datetime.now() - releitura
                 > timedelta(hours=RELER_PENDENTES_HORAS)):
        return None
    ult = ultimo_andamento([a for a in prev.get("andamentos", []) if not IGNORAR_ANDAMENTO.search(a["descricao"])])
    return pasta, prev, ((datetime.now() - ult).days if ult else 0), conferido


def completa_vencida():
    try:
        ultima = json.loads(arq_varredura().read_text(encoding="utf-8")).get("ultima_completa", "")
        return not ultima or datetime.now() - datetime.fromisoformat(ultima) > timedelta(days=COMPLETA_A_CADA_DIAS)
    except Exception:
        return True


def pode_pular(numero):
    """Processo parado (sem andamento há mais de DIAS_PARADO) e conferido há menos de
    VERIFICAR_PARADOS_A_CADA_DIAS: a varredura rápida reaproveita a coleta sem abrir o SEI.
    Devolve (pasta_anterior, dados_anteriores, dias_parado, conferido_em) ou None."""
    arq = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
    e = _json_de_coleta(arq)
    if not e or e.get("sem_coleta") or pendencia_no_sei(e) or e.get("em_caixa") is False:
        return None
    pasta = Path(e.get("pasta", "") or "/nao")
    conferido = e.get("verificado_em") or e.get("coletado_em", "")
    if not (pasta / "dados.json").exists() or not conferido:
        return None
    if not (pasta / "documentos").exists():      # apagada pela limpeza (saiu da unidade): coleta de novo
        return None
    if not _data_de_coleta(conferido) or datetime.now() - _data_de_coleta(conferido) > timedelta(days=VERIFICAR_PARADOS_A_CADA_DIAS):
        return None
    prev = _json_de_coleta(pasta / "dados.json")
    if (prev is None or not ids_conferem(e, prev) or pendencia_no_sei(prev) or reler_cortado(prev)
            or conferir_rascunho(prev, conferido)):
        return None
    releitura = _data_de_coleta(e.get("releitura_em"))
    if any(d.get("tipo") in ("fora_do_pdf", "sem_acesso", "nao_abriu") and not d.get("pulado")
           for d in prev.get("documentos", [])) \
            and (not releitura or datetime.now() - releitura
                 > timedelta(hours=RELER_PENDENTES_HORAS)):
        return None                              # tem documento para tentar de novo: abre
    ult = ultimo_andamento([a for a in prev.get("andamentos", []) if not IGNORAR_ANDAMENTO.search(a["descricao"])])
    if not ult or (datetime.now() - ult).days <= DIAS_PARADO:
        return None
    return pasta, prev, (datetime.now() - ult).days, conferido


def ligar_ou_copiar(origem, destino):
    """Hardlink em vez de cópia: o mesmo documento em vários dias ocupa o disco uma vez só
    (eram ~900 MB por dia de cópias idênticas). Sem suporte a link, copia."""
    if os.path.lexists(destino):
        os.unlink(destino)                   # nunca sobrescreve no lugar: poderia ser link de outro dia
    try:
        os.link(origem, destino)
    except OSError:
        shutil.copy2(origem, destino)


def copiar_documentos(pasta_ant, pasta_proc):
    shutil.copytree(pasta_ant / "documentos", pasta_proc / "documentos", dirs_exist_ok=True,
                    copy_function=ligar_ou_copiar)


def ligar_de_outra_unidade(numero, docs, pasta_proc):
    """Processo que outra unidade já coletou: liga por hardlink os documentos/*.txt com o mesmo id e nome da árvore
    atual (o resto é baixado/gravado normalmente). Só os documentos: estado, análise e minuta são de cada unidade."""
    ativo = (sei_unidades.raiz() / "estado").resolve()
    achados = []
    for est in [sei_unidades.BASE / "estado", *(sei_unidades.BASE / "unidades").glob("*/estado")]:
        try:
            e = json.loads((est / f"{slug(numero)}.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        pasta = Path(e.get("pasta") or "/nao")
        if est.resolve() != ativo and (pasta / "dados.json").exists() and (pasta / "documentos").is_dir():
            achados.append((e.get("coletado_em", ""), pasta))
    if not achados:
        return 0
    pasta = max(achados)[1]
    try:
        itens = {d["id"]: d["arquivo"] for d in json.loads((pasta / "dados.json").read_text(encoding="utf-8"))["documentos"]}
    except Exception:
        return 0
    (pasta_proc / "documentos").mkdir(parents=True, exist_ok=True)
    n = 0
    for i, doc in enumerate(docs, 1):
        nome_arq = f"{i:03d}_{slug(doc['texto'])}.txt"
        origem = pasta / "documentos" / itens.get(doc["id"], "")
        if not doc.get("pular") and itens.get(doc["id"]) and origem.is_file():
            ligar_ou_copiar(origem, pasta_proc / "documentos" / nome_arq)
            n += 1
    return n


def analise_de_outra_unidade(numero, chaves, ids, docs, pasta_proc):
    """Processo sem coleta própria que outra unidade já analisou a fundo: a análise dela vira analise_anterior.json
    desta pasta (a análise daqui será o complemento incremental). Devolve o _novidades_analise ou None."""
    try:
        if (pasta_proc / "analise.json").exists() or (pasta_proc / "analise_anterior.json").exists():
            return None
        ativo = (sei_unidades.raiz() / "estado").resolve()
        achados = []    # (mtime, analise, estado da outra, sigla)
        for est in [sei_unidades.BASE / "estado", *(sei_unidades.BASE / "unidades").glob("*/estado")]:
            if est.resolve() == ativo:
                continue
            try:
                e = json.loads((est / f"{slug(numero)}.json").read_text(encoding="utf-8"))
            except Exception:
                continue
            pasta = Path(e.get("pasta") or "/nao")
            cands = [pasta / "analise.json", *(est.parent / "caixa").glob(f"????-??-??/{pasta.name}/analise.json")]
            for arq in cands:
                try:
                    a = json.loads(arq.read_text(encoding="utf-8"))
                    prof = str(a.get("profundidade", "")).lower()    # triagem não serve
                    if prof.startswith(("complet", "minuc")):
                        achados.append((data_da_analise(arq), arq, a, e, est))
                except Exception:
                    continue
        if not achados:
            return None
        _, arq, a, e, est = max(achados, key=lambda x: x[0])
        sigla = (str(a.get("unidade", "")).replace("SEINFRA/", "").strip()
                 or ("GEREST" if est.parent == sei_unidades.BASE else est.parent.name))
        a["de_outra_unidade"] = {"unidade": sigla, "analisado_em": str(a.get("analisado_em", ""))[:16],
                                 "profundidade": str(a.get("profundidade", "")).lower()}
        pasta_proc.mkdir(parents=True, exist_ok=True)
        gravar_json_atomico(pasta_proc / "analise_anterior.json", a)
        for nome in ("correcao.json", "calculos_entrada.json"):
            if (arq.parent / nome).exists() and not (pasta_proc / nome).exists():
                shutil.copy2(arq.parent / nome, pasta_proc / nome)
        if (arq.parent / "analises_docs").is_dir() and not (pasta_proc / "analises_docs").exists():
            shutil.copytree(arq.parent / "analises_docs", pasta_proc / "analises_docs")
        # O estado pode ser de uma coleta posterior, que ainda não recebeu análise.
        # Para acervo legado sem dados, só use o estado se ele se referir à própria pasta.
        if (arq.parent / "dados.json").exists() or arq.parent != Path(e.get("pasta") or "/nao"):
            return novidades_da_analise(arq, chaves, docs)
        antes = set(e.get("chaves", []))
        return {"desde": str(a.get("analisado_em", ""))[:16],
                "andamentos": [c.split("|", 2)[2] for c in chaves if c not in antes][:30],
                "ids_novos": [d["id"] for d in docs if d["id"] not in set(e.get("ids", []))],
                "ids_antes_nao_lidos": []}
    except Exception as exc:
        print(f"      análise de outra unidade não aproveitada: {exc}")
        return None


def data_da_analise(arq):
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
        return datetime.fromisoformat(str(dados.get("analisado_em", ""))).timestamp()
    except (OSError, ValueError, AttributeError, OverflowError):
        return arq.stat().st_mtime


def extra_mais_recente(pasta_ant, pasta_proc, nome, *, incluir_destino=False):
    """Arquivo de análise (analise.json, minuta.md…) mais novo do processo entre as coletas anteriores.
    A análise profunda grava na coleta mais recente, que pode ser mais nova que a "pasta" do estado/;
    copiar só da pasta do estado/ trazia de volta a análise antiga e a profunda se perdia."""
    achados = []
    for dia in (sei_unidades.raiz() / "caixa").glob("????-??-??"):
        arq = dia / pasta_proc.name / nome
        if arq.exists() and arq.parent.resolve() != pasta_proc.resolve():
            achados.append(arq)
    if pasta_ant and (pasta_ant / nome).exists() and pasta_ant.resolve() != pasta_proc.resolve():
        achados.append(pasta_ant / nome)
    if incluir_destino and (pasta_proc / nome).exists():
        achados.append(pasta_proc / nome)
    if incluir_destino:
        return max(achados, key=lambda a: (data_da_analise(a), a.stat().st_mtime), default=None)
    return max(achados, key=lambda a: a.stat().st_mtime) if achados else None


# 2026-11-13: a conferência dos cálculos acompanha a análise para a coleta nova. Sem isso, o processo parado perdia o
# calculos_entrada.json na pasta do dia e a análise aprofundada seguinte saía sem as contas refeitas (🧮).
EXTRAS_DA_ANALISE = (("analise.json", "analise.json"), ("minuta.md", "minuta.md"), ("correcao.json", "correcao.json"),
                     ("calculos_entrada.json", "calculos_entrada.json"),
                     ("conferencia_calculos.json", "conferencia_calculos.json"),
                     ("conferencia_calculos.xlsx", "conferencia_calculos.xlsx"), ("medicao.json", "medicao.json"),
                     ("relacionados_contexto.md", "relacionados_contexto.md"))


def copiar_extras(pasta_ant, pasta_proc, nomes=EXTRAS_DA_ANALISE):
    base = None
    for nome, novo in nomes:
        incremental = (nome, novo) == ("analise.json", "analise_anterior.json")
        arq = extra_mais_recente(pasta_ant, pasta_proc, nome, incluir_destino=incremental)
        if arq:
            destino = pasta_proc / novo
            if incremental:
                base = arq
                if destino.exists() and destino.samefile(arq):
                    continue
            # M-20261107-1: a profunda gravada hoje nesta pasta (fila contínua rodando junto com a varredura) não
            # pode ser trocada pela análise antiga de outra coleta: só copia se o arquivo daqui for mais velho
            if not incremental and destino.exists() and destino.stat().st_mtime >= arq.stat().st_mtime:
                continue
            pasta_proc.mkdir(parents=True, exist_ok=True)
            shutil.copy2(arq, destino)
    return base


def novidades_da_analise(base, chaves, docs):
    try:
        prev = json.loads((base.parent / "dados.json").read_text(encoding="utf-8"))
        desde = prev.get("coletado_em", "")[:16]
        # Uma coleta posterior ou no mesmo minuto pode ter sobrescrito os dados sem publicar nova análise.
        if desde and datetime.fromisoformat(desde).timestamp() // 60 >= data_da_analise(base) // 60:
            prev, desde = {}, ""
    except (OSError, ValueError, AttributeError, TypeError):
        prev, desde = {}, ""
    chaves_antes = set(chaves_andamentos(prev.get("andamentos", [])))
    documentos = prev.get("documentos", [])
    ids_antes = {d.get("id") for d in documentos}
    nao_lidos_antes = {d["id"] for d in documentos if d.get("id") and
                       (d.get("tipo") in ("fora_do_pdf", "sem_acesso", "nao_abriu", "nao_lido", "digitalizado")
                        or d.get("ocr_pendente") or d.get("conversao_pendente"))}
    return {"desde": desde or base.parent.parent.name,
            "andamentos": [c.split("|", 2)[2] for c in chaves if c not in chaves_antes][:30],
            "ids_novos": [d["id"] for d in docs if d["id"] not in ids_antes],
            "ids_antes_nao_lidos": sorted(nao_lidos_antes)}


def _retomar_incremental(reg, pasta_ant, pasta_proc, prev):
    """Conserva a base e o roteiro depois de uma segunda varredura sem novidades no SEI."""
    from sei_resumo import tem_analise

    reg.pop("novidades_analise", None)
    base = pasta_ant / "analise_anterior.json"
    if not base.is_file() or tem_analise(pasta_ant):
        return
    if pasta_ant.resolve() != pasta_proc.resolve():
        analise = pasta_proc / "analise.json"
        if analise.is_file() and data_da_analise(analise) > data_da_analise(base) and tem_analise(pasta_proc):
            return
        shutil.copy2(base, pasta_proc / base.name)
    reg["_novidades_analise"] = (prev.get("novidades_analise") or
                                 novidades_da_analise(base, chaves_andamentos(reg.get("andamentos", [])),
                                                      reg.get("documentos", [])))


def _incorporar_releitura(reg, pasta_ant, pasta_proc, prev, versoes, editaveis, chaves):
    """Reabre só a evidência alterada, sem inventar um andamento no SEI."""
    for doc in reg["documentos"]:
        i = doc["id"]
        if doc.get("versao_texto") and doc["versao_texto"] != versoes.get(i):
            campo = "documentos_editados" if i in editaveis else "documentos_recuperados"
            reg.setdefault(campo, []).append(i)
    if not (reg.get("documentos_editados") or reg.get("documentos_recuperados")):
        copiar_extras(pasta_ant, pasta_proc)
        _retomar_incremental(reg, pasta_ant, pasta_proc, prev)
        return
    reg["andamento_status"] = ("Sem andamento novo. Texto de documento recuperado ou ampliado"
                               if reg.get("documentos_recuperados") else "Conteúdo de documento sem assinatura alterado")
    base = copiar_extras(pasta_ant, pasta_proc, (("analise.json", "analise_anterior.json"),
                                               ("correcao.json", "correcao.json"),
                                               ("revisao.json", "revisao_anterior.json")))
    if base:
        reg["_novidades_analise"] = novidades_da_analise(base, chaves, reg["documentos"])
    else:
        _retomar_incremental(reg, pasta_ant, pasta_proc, prev)


ARQ_LIDOS_NA_COMPLETA = "_lidos_na_completa.json"


def ler_lidos_na_completa(pasta_dia, *, com_ordem=False):
    """Processos já abertos e ordem da caixa na última tentativa, quando disponível."""
    try:
        dados = json.loads((pasta_dia / ARQ_LIDOS_NA_COMPLETA).read_text(encoding="utf-8"))
        if isinstance(dados, list):       # registro de uma varredura iniciada pela versão anterior
            lidos, ordem = set(dados), None
        else:
            lidos, ordem = set(dados["numeros"]), dados["ordem"]
    except (OSError, ValueError, KeyError, TypeError):
        lidos, ordem = set(), None
    return (lidos, ordem) if com_ordem else lidos


def gravar_lidos_na_completa(pasta_dia, numeros, ordem=None):
    try:
        lidos = sorted(numeros)
        dados = lidos if ordem is None else {"numeros": lidos, "ordem": ordem}
        gravar_atomico(pasta_dia / ARQ_LIDOS_NA_COMPLETA, json.dumps(dados))
    except Exception as e:
        print(f"      (não gravei a lista dos já lidos: {e})")


def retomar_lidos_na_completa(pasta_dia, ordem, mudaram):
    lidos, ordem_anterior = ler_lidos_na_completa(pasta_dia, com_ordem=True)
    if not lidos:
        return lidos
    if ordem_anterior is None:
        mudaram_desde = mudaram
    else:
        novos, subiram, sairam = mudancas_na_ordem(ordem, {"ordem": ordem_anterior})
        mudaram_desde = {so_digitos(n) for n in novos + subiram + sairam}
        mudaram.update(mudaram_desde)
    lidos = {n for n in lidos if so_digitos(n) not in mudaram_desde}
    gravar_lidos_na_completa(pasta_dia, lidos, ordem)
    return lidos


def retomar_sem_abrir(reg, pasta_proc, anterior=None, prev=None):
    """2026-11-18.1: completa repetida no mesmo dia (caiu no meio): o processo lido antes da queda não é reaberto.
    Mantém tudo o que a leitura de hoje gravou (inclusive houve_andamento e o status do andamento, que alimentam as
    novidades da noite); da lista da caixa vêm só os dados que podem ter mudado."""
    origem = anterior or pasta_proc
    if prev is None:
        prev = json.loads((origem / "dados.json").read_text(encoding="utf-8"))
    if origem != pasta_proc:
        pasta_proc.mkdir(parents=True, exist_ok=True)
        if (origem / "documentos").exists():
            copiar_documentos(origem, pasta_proc)
        copiar_extras(origem, pasta_proc)
        if (origem / "analises_docs").exists():
            shutil.copytree(origem / "analises_docs", pasta_proc / "analises_docs", dirs_exist_ok=True)
    da_lista = {k: reg[k] for k in ("numero", "coluna", "tipo", "especificacao", "unidade", "nao_visualizado")
                if reg.get(k) not in (None, "")}
    da_lista.update({k: reg[k] for k in ("atribuido_a", "marcadores", "restrito", "listado_em", "linha_lista") if k in reg})
    reg.update(prev)
    reg.update(da_lista)
    _retomar_incremental(reg, origem, pasta_proc, prev)
    print("      já lido nesta varredura completa, antes da interrupção: não reaberto")


def reaproveitar_sem_abrir(reg, pasta_proc, pulo):
    """Usa a coleta anterior de um processo parado, sem abrir o SEI (dados da lista da caixa
    ficam atualizados: atribuição, marcadores, especificação)."""
    pasta_ant, prev, dias, conferido = pulo
    pasta_proc.mkdir(parents=True, exist_ok=True)
    if pasta_ant.resolve() != pasta_proc.resolve():
        if (pasta_ant / "documentos").exists():
            copiar_documentos(pasta_ant, pasta_proc)
        copiar_extras(pasta_ant, pasta_proc)
        if (pasta_ant / "analises_docs").exists():
            shutil.copytree(pasta_ant / "analises_docs", pasta_proc / "analises_docs", dirs_exist_ok=True)
    da_lista = {k: reg[k] for k in ("numero", "coluna", "tipo", "especificacao", "unidade", "nao_visualizado")
                if reg.get(k) not in (None, "")}
    # 2026-11-15 (revisão 2): atribuição, marcadores e restrição vêm sempre da lista, mesmo vazios (atribuição removida)
    da_lista.update({k: reg[k] for k in ("atribuido_a", "marcadores", "restrito", "listado_em", "linha_lista") if k in reg})
    reg.update({k: v for k, v in prev.items() if k not in ("observacao", "documentos_recuperados", "documentos_editados")})
    reg.update(da_lista)
    _retomar_incremental(reg, pasta_ant, pasta_proc, prev)
    reg["houve_andamento"] = False
    reg["andamento_status"] = (f"Sem movimento na ordem da caixa (último andamento há {dias} dias); conferido em "
                               f"{conferido[8:10]}/{conferido[5:7]} (varredura rápida: não reaberto hoje)")
    print(f"      não se mexeu na ordem (último andamento há {dias} dias), conferido em {conferido[:10]}: "
          "reaproveitado sem abrir")


FALHOU = ("fora_do_pdf", "sem_acesso", "nao_abriu")
PERMANENTES = ("sem_assinatura", "sem_acesso_assinado", "sigiloso")   # só mudam com andamento ou na árvore


def marcar_pulos(docs, prev_docs, andamentos, chaves_antes, unidade):
    """Decide, pela árvore, quais documentos não vale a pena abrir de novo (d["pular"] = motivo):
    - sigiloso explícito na árvore: nunca abre;
    - documento sem assinatura, ou assinado mas sem acesso, que já não abriu numa coleta anterior e
      cuja situação na árvore (caneta, cor, ícone) não mudou, nem foi citado por andamento novo: não reabre. Sem assinatura, cancelado e sigiloso
      só mudam com andamento ("Assinado Documento…") ou mudança na árvore, que liberam a releitura.
    Na primeira coleta depois desta versão o documento é tentado uma vez, para gravar a situação."""
    por_id = {d.get("id"): d for d in prev_docs or []}
    novos_txt = " ".join(a.get("descricao", "") for a in andamentos
                         if f"{a.get('data')}|{a.get('unidade')}|{a.get('descricao')}" not in chaves_antes)
    for d in docs:
        if d.get("riscado"):
            continue
        sigla_propria = d.get("sigla") and unidade and d["sigla"].upper() == unidade.upper()
        if d.get("situacao") == "sigiloso" and not sigla_propria:
            d["pular"] = motivo_da_arvore(d)
            continue
        p = por_id.get(d.get("id"))
        if not p or p.get("tipo") not in FALHOU or "arvore" not in p:
            continue
        num = numero_sei(d.get("texto", ""))
        citado = bool(num) and num in novos_txt
        # Só as situações que a árvore explica; falha "normal" (ex.: o SEI demorou) segue a regra antiga.
        if d.get("situacao") in PERMANENTES and p["arvore"] == assinatura_arvore(d) and not citado:
            d["pular"] = motivo_da_arvore(d)


async def coletar_processo(page, reg, estado, pasta_proc, usar_pdf, *, leve=False):
    """Confere o histórico e relê documentos editáveis mesmo quando não há andamento novo."""
    numero = reg["numero"]
    _OCR_PROCESSO[0] = 0.0
    arvore = await abrir_processo(page, numero, estado)
    if estado.get("pastas_fechadas"):      # documentos da pasta sumiriam e voltariam como novos: fica a coleta anterior
        raise RuntimeError("pasta da árvore não abriu")
    raiz_id, docs = await listar_documentos(arvore, numero)
    reg["relacionados_sei"] = await ler_relacionados_sei(arvore)
    reg["acesso_restrito"] = await detectar_restricao(arvore, incerto=None)
    if reg["acesso_restrito"]:
        print(f"      processo com restrição de acesso ({reg['acesso_restrito']})")
    arq_estado = sei_unidades.raiz() / "estado" / f"{slug(numero)}.json"
    anterior = _estado_para_atualizar(arq_estado)
    pasta_ant0 = Path(anterior["pasta"]) if anterior and anterior.get("pasta") else None
    prev_dados = {}
    if pasta_ant0 and (pasta_ant0 / "dados.json").exists():
        prev_dados = _json_de_coleta(pasta_ant0 / "dados.json") or {}   # ilegível: ids não conferem e o processo é relido
    repetidas_antes = prev_dados.get("historico_repetidas")
    reg["andamentos"] = await ler_andamentos(page, arvore, estado, anteriores=prev_dados.get("andamentos") or None,
                                             repetidas_antes=max(0, repetidas_antes) if type(repetidas_antes) is int else 0)
    if estado.get("historico_repetidas"):
        reg["historico_repetidas"] = estado["historico_repetidas"]
    if estado.get("historico_confirmado"):
        reg["historico_confirmado"] = True
    if estado.get("historico_incompleto"):
        reg["historico_incompleto"] = estado["historico_incompleto"]
    elif (estado.get("historico_parada") and not estado.get("historico_confirmado")
          and prev_dados.get("historico_incompleto")):      # emendado sem o total do SEI para conferir: segue incompleto
        reg["historico_incompleto"] = datetime.now().isoformat(timespec="seconds")
    if not reg["andamentos"] and anterior and anterior.get("chaves"):
        # 2026-11-15 (revisão 2): todo processo tem andamento; vazio é falha ao abrir o histórico. Vira erro deste
        # processo (o laço mantém o estado e a coleta anterior) em vez de "sem andamento" com as chaves apagadas.
        raise RuntimeError("histórico não carregou")
    reg.update(calcular_datas(reg["andamentos"], reg["unidade"], bool(reg.get("historico_incompleto"))))
    print(f"      {len(reg['andamentos'])} andamentos, {len(docs)} documentos")
    chaves = chaves_andamentos(reg["andamentos"])
    if (anterior and prev_dados.get("andamentos") and historico_cortado(prev_dados)
            and (corte := ler_data(prev_dados["andamentos"][-1].get("data")))):
        # o pedaço antigo que faltava não é novidade: não pede análise nova
        anterior["chaves"] = anterior.get("chaves", []) + chaves_andamentos(
            [a for a in reg["andamentos"] if (d := ler_data(a["data"])) and d <= corte])
    marcar_pulos(docs, prev_dados.get("documentos", []), reg["andamentos"],
                 set(anterior.get("chaves", [])) if anterior else set(), reg.get("unidade", ""))
    ids = [d["id"] for d in docs]
    relevantes = [a for a in reg["andamentos"] if not IGNORAR_ANDAMENTO.search(a["descricao"])]
    ult = ultimo_andamento(relevantes or reg["andamentos"])
    ult_txt = ult.strftime("%d/%m/%Y %H:%M") if ult else ""
    # Estado de processo só listado (não visualizado ou com erro) não tem "pasta" nem "coletado_em":
    # é tratado como primeira coleta (antes isso dava o erro 'pasta').
    pasta_ant = Path(anterior["pasta"]) if anterior and anterior.get("pasta") else None

    assinados_robo = set((anterior or {}).get("assinados_robo", []))
    # Assinatura feita pelo robô (já registrada no cartão) não é novidade: não dispara nova análise.
    so_processuais = [c for c in chaves if "atribu" not in c.lower()
                      and not ((m_ := ASSINADO_DOC.search(c)) and m_.group(1) in assinados_robo)]
    completar_leitura = not leve and (prev_dados.get("leitura_pendente") or (anterior or {}).get("leitura_pendente")
                                      or tem_ocr_local_pendente(prev_dados.get("documentos", []), numero))
    editaveis = {d["id"] for d in docs if documento_editavel(d)}
    reler = completar_leitura or bool(editaveis)
    pendentes_descartados = False
    if anterior and pasta_ant and (pasta_ant / "dados.json").exists():
        prev_docs = prev_dados.get("documentos", [])
        if not ids_conferem(anterior, prev_dados):
            reler = True
        pendentes = [d for d in prev_docs if d.get("tipo") in ("fora_do_pdf", "sem_acesso", "nao_abriu")
                     or (d.get("tipo") == "nao_lido" and "text/html" in (d.get("motivo") or ""))]
        reg["_ids_falharam"] = [d.get("id") for d in pendentes if d.get("id")]
        pulados = {d["id"] for d in docs if d.get("pular")}
        if pulados:
            if any(d.get("id") in pulados and not d.get("pulado") for d in prev_docs):
                reler = True
            print(f"      {len(pulados)} documento(s) sem acesso já conhecidos (árvore sem mudança): não serão reabertos")
        pendentes_antes = bool(pendentes)
        pendentes = [d for d in pendentes if d.get("id") not in pulados]
        if reg.get("acesso_restrito"):
            pendentes = []                       # restrito: sem andamento, não adianta tentar de novo
        pendentes_descartados = pendentes_antes and not pendentes
        ultima = anterior.get("releitura_em", "")
        if pendentes and (not ultima or datetime.now() - datetime.fromisoformat(ultima) > timedelta(hours=RELER_PENDENTES_HORAS)):
            reler = True
            print(f"      sem andamento, mas {len(pendentes)} documento(s) ainda sem leitura: tentando de novo")
    if (not reler and anterior and set(so_processuais) <= set(anterior.get("chaves", [])) and anterior.get("ids") == ids
            and pasta_ant and (pasta_ant / "dados.json").exists()
            and (pasta_ant / "documentos").exists()):      # sem documentos/ (limpeza): baixa de novo
        mud_atrib = [c.split("|", 2)[2] for c in chaves if c not in set(anterior.get("chaves", []))]
        prev = prev_dados
        if pasta_ant.resolve() != pasta_proc.resolve():
            copiar_documentos(pasta_ant, pasta_proc)
            copiar_extras(pasta_ant, pasta_proc)
            if (pasta_ant / "analises_docs").exists():           # análises de documentos
                shutil.copytree(pasta_ant / "analises_docs", pasta_proc / "analises_docs", dirs_exist_ok=True)
        reg["documentos"] = prev.get("documentos", [])
        reg["fonte_textos"] = prev.get("fonte_textos", "")
        _retomar_incremental(reg, pasta_ant, pasta_proc, prev)
        reg["houve_andamento"] = False
        reg["andamento_status"] = (f"Sem andamento desde a última coleta ({formatar(anterior.get('coletado_em', ''))}); "
                                   f"último andamento em {ult_txt}"
                                   + (f". Atribuição alterada: {mud_atrib[0]}" if mud_atrib else ""))
        print("      sem andamento desde a última coleta: nada baixado"
              + (" (só a atribuição mudou)" if mud_atrib else ""))
        anterior["chaves"] = chaves
        if historico_cortado(prev_dados):         # vale a leitura de hoje; com a antiga, seria reaberto toda noite
            anterior["pasta"] = str(pasta_proc)
        anterior["verificado_em"] = datetime.now().isoformat(timespec="minutes")
        if pendentes_descartados:
            # 2026-12-02.5: pendente sem acesso/sem assinatura já conferido agora. Sem esta marca, pular_pela_ordem e
            # pode_pular viam a releitura velha e reabriam o processo em TODA varredura (~20 na GEREST, ~25 min/noite).
            anterior["releitura_em"] = anterior["verificado_em"]
        gravar_json_atomico(arq_estado, anterior)
        await fechar_avisos(page)   # 2026-11-26.13: o próximo abre pela Pesquisa Rápida daqui (voltar à caixa custava ~3 s)
        return

    if (anterior and pasta_ant and reler and anterior.get("ids") == ids
            and not [c for c in so_processuais if c not in set(anterior.get("chaves", []))]):
        reg["andamento_status"] = (f"Sem andamento novo; documentos que não tinham aberto foram tentados de novo "
                                   f"(último andamento em {ult_txt})")
        reg["houve_andamento"] = False
        if completar_leitura:
            reg["andamento_status"] = "Completando a leitura que ficou pendente na coleta leve"
        elif editaveis:
            reg["andamento_status"] = "Sem andamento novo; conferindo documentos sem assinatura"
        print(f"      {reg['andamento_status']}")
        ja_coletado = True
        rapido = reg.get("coluna") == "(informado)" or bool(reg.get("acesso_restrito"))
        arvore, textos = await obter_textos(page, arvore, reg, raiz_id, docs, estado, usar_pdf, ja_coletado, rapido, leve=leve)
        versoes = _versoes_anteriores(pasta_ant, prev_dados.get("documentos", []), editaveis)
        reg["documentos"] = gravar_documentos(pasta_proc, docs, textos)
        _incorporar_releitura(reg, pasta_ant, pasta_proc, prev_dados, versoes, editaveis, chaves)
        if (pasta_ant / "analises_docs").is_dir() and pasta_ant.resolve() != pasta_proc.resolve():
            shutil.copytree(pasta_ant / "analises_docs", pasta_proc / "analises_docs", dirs_exist_ok=True)
        agora = datetime.now().isoformat(timespec="minutes")
        gravar_json_atomico(arq_estado, {**anterior, "chaves": chaves, "ids": ids, "pasta": str(pasta_proc),
                                         "coletado_em": agora, "verificado_em": agora, "releitura_em": agora})
        await fechar_avisos(page)   # 2026-11-26.13: o próximo abre pela Pesquisa Rápida daqui (voltar à caixa custava ~3 s)
        return
    if anterior and pasta_ant:
        novas = [c for c in chaves if c not in set(anterior.get("chaves", []))]
        recente = novas[0].split("|", 2)[2] if novas else "documentos alterados"
        reg["andamento_status"] = (f"{len(novas)} novo(s) andamento(s) desde {formatar(anterior.get('coletado_em', ''))}: "
                                   f"{recente}")
    else:
        reg["andamento_status"] = f"Primeira coleta; último andamento em {ult_txt}"
    reg["houve_andamento"] = True
    print(f"      {reg['andamento_status']}")
    if anterior and pasta_ant and (pasta_ant / "dados.json").exists():
        base = copiar_extras(pasta_ant, pasta_proc, (("analise.json", "analise_anterior.json"),
                                                    ("correcao.json", "correcao.json"),
                                                    ("revisao.json", "revisao_anterior.json")))
        if base:
            reg["_novidades_analise"] = novidades_da_analise(base, chaves, docs)
        if (pasta_ant / "analises_docs").exists() and pasta_ant.resolve() != pasta_proc.resolve():
            shutil.copytree(pasta_ant / "analises_docs", pasta_proc / "analises_docs", dirs_exist_ok=True)

    # 2026-11-28.4: lido em outra caixa (textos no cache comum) = incremental: só abre os documentos sem cache
    ja_coletado = bool(anterior and anterior.get("pasta")) or coletado_em_outra_caixa(docs)
    rapido = reg.get("coluna") == "(informado)" or bool(reg.get("acesso_restrito"))
    arvore, textos = await obter_textos(page, arvore, reg, raiz_id, docs, estado, usar_pdf, ja_coletado, rapido, leve=leve)
    if not (pasta_ant and (pasta_ant / "documentos").exists()):    # sem coleta aqui: aproveita a de outra unidade
        nov = analise_de_outra_unidade(numero, chaves, ids, docs, pasta_proc)
        if nov and not reg.get("_novidades_analise"):
            reg["_novidades_analise"] = nov
        ligar_de_outra_unidade(numero, docs, pasta_proc)
    reg["documentos"] = gravar_documentos(pasta_proc, docs, textos)
    arq_estado.parent.mkdir(parents=True, exist_ok=True)
    agora = datetime.now().isoformat(timespec="minutes")
    novo_estado = {**(anterior or {}), "chaves": chaves, "ids": ids, "pasta": str(pasta_proc),
                   "coletado_em": agora, "verificado_em": agora, "releitura_em": agora}
    gravar_json_atomico(arq_estado, novo_estado)
    await fechar_avisos(page)   # 2026-11-26.13: o próximo abre pela Pesquisa Rápida daqui (voltar à caixa custava ~3 s)


async def diagnosticar(page, numero, estado):
    arvore = await abrir_processo(page, numero, estado)
    raiz_id, docs = await listar_documentos(arvore, numero)
    print(f"Raiz do processo: anchor{raiz_id or '(não encontrada)'}")
    for d in docs:
        print(f"  {'CANCELADO ' if d['riscado'] else ''}{d['texto']}")
    botao = await procurar(page, SELETORES_BOTAO_PDF, 15)
    print(f"\n{len(docs)} documentos. Botão 'Gerar Arquivo PDF do Processo': "
          f"{'encontrado' if botao else 'NÃO encontrado'} (nada foi gerado).")
    await voltar_controle(page, estado)


ROTULO_SITUACAO = {"normal": "normal", "cancelado": "CANCELADO", "sigiloso": "SIGILOSO",
                   "sem_assinatura": "SEM ASSINATURA", "sem_acesso_assinado": "ASSINADO, SEM ACESSO"}


async def diagnosticar_arvore(page, numero, estado):
    """Mostra o que a árvore informa de cada documento (sem abrir nenhum) e grava em diagnostico/."""
    arvore = await abrir_processo(page, numero, estado)
    raiz_id, docs = await listar_documentos(arvore, numero)
    print(f"Árvore de {numero}: {len(docs)} documentos")
    for d in docs:
        print(f"  [{ROTULO_SITUACAO.get(d.get('situacao'), d.get('situacao', '?'))}] {d['texto']}"
              f" · sigla {d.get('sigla') or '-'} · caneta {'sim' if d.get('assinado_arvore') else 'não'}"
              f" · cor {d.get('cor', '')}{' (diferente)' if d.get('cor_diferente') else ''}")
        for x in (d.get("icone") or []) + (d.get("depois") or []):
            if x.get("t") or x.get("src"):
                print(f"      · {x.get('src', '')} {('— ' + x['t']) if x.get('t') else ''}")
    pasta = BASE / "diagnostico"
    pasta.mkdir(parents=True, exist_ok=True)
    arq = pasta / f"arvore_{slug(numero)}.json"
    campos = ("id", "texto", "situacao", "sigla", "assinado_arvore", "cor", "cor_diferente", "classe", "riscado",
              "visitado", "icone", "depois", "textos", "proprio")
    # 2026-12-05.9 (dono): publica o diagnóstico inteiro de uma vez.
    gravar_atomico(arq, json.dumps([{k: d.get(k) for k in campos} for d in docs], ensure_ascii=False, indent=1))
    print(f"ARQUIVO: {arq}")
    await voltar_controle(page, estado)


# ------------------------------------------------------------ DOCUMENTO ESPECÍFICO (robô)
def extensao(tipo, dados):
    if dados[:4] == b"%PDF":
        return ".pdf"
    fmt = formato_arquivo(dados, tipo)               # 2026-10-25.1: DWG vinha como .bin (application/acad)
    if fmt not in ("bin", "zip"):
        return f".{fmt}"
    return mimetypes.guess_extension((tipo or "").split(";")[0].strip()) or ".bin"


async def baixar_um_documento(page, arvore, doc, destino, estado):
    """Abre o documento na árvore (clique) e salva o arquivo original: o anexo como veio
    (PDF, DWG, planilha...) ou, para documento interno do SEI, a página em HTML."""
    if doc["riscado"]:
        return {"ok": False, "motivo": "documento cancelado no SEI"}
    nome = f"{doc['id']}_{slug(doc['texto'])}"
    antes = urls_vis(page)
    nova_leitura(estado)
    estado["alerta_doc"] = None
    await clicar(arvore.locator(f"#anchor{doc['id']}"))
    vis = await esperar_troca(page, antes, estado)
    if estado["alerta_doc"]:
        return {"ok": False, "motivo": f"sem acesso: {estado['alerta_doc'][:150]}"}
    if not vis:
        return {"ok": False, "motivo": "o documento não abriu"}
    texto = await texto_do_frame(vis)
    if len(texto) < 600 and SEM_ACESSO.search(texto):
        return {"ok": False, "motivo": f"sem acesso: {texto.strip()[:150]}"}
    if "clique aqui para visualizar" not in texto.lower() and len(texto) > 60:
        alvo = vis
        for fr in descendentes(vis):          # o corpo do documento costuma estar no quadro mais interno
            try:
                if len(await avaliar(fr, "document.body ? document.body.innerText : ''")) > len(texto) * 0.6:
                    alvo = fr
            except Exception:
                pass
        html = await alvo.content()
        try:                                   # o SEI declara ISO-8859-1, mas o arquivo é gravado em UTF-8
            from sei_docs import utf8_sem_mojibake
            html = utf8_sem_mojibake(html)
        except Exception:
            if "<head>" in html and "charset" not in html[:2000].lower():
                html = html.replace("<head>", '<head><meta charset="utf-8">', 1)
        arq = destino / f"{nome}.html"
        arq.write_text(html, encoding="utf-8")
        try:                                   # 2026-11-05.10: o PDF gerado pelo próprio SEI (igual ao download manual)
            dados = await gerar_pdf_processo(page, None, None, estado, so_documento=True)
            if dados and dados[:4] == b"%PDF":
                pdf = destino / f"{nome}.pdf"
                pdf.write_bytes(dados)
                return {"ok": True, "arquivo": str(pdf), "formato": "pdf"}
        except SessaoPerdida:
            raise
        except Exception as e:
            print(f"  (PDF do SEI não veio: {e}; uso a conversão própria)")
        try:                                   # reserva: conversão própria do HTML
            from sei_docs import html_para_pdf
            pdf = html_para_pdf(arq)
            if pdf:                            # 2026-11-14.6: o robô avisa que não é o PDF oficial do SEI
                return {"ok": True, "arquivo": pdf, "formato": "pdf", "convertido": True}
        except Exception as e:
            print(f"  (não converti para PDF: {e})")
        return {"ok": True, "arquivo": str(arq), "formato": "html"}
    await asyncio.sleep(2)
    for dados in list(estado["pdfs"].values()):
        if dados[:4] == b"%PDF":
            arq = destino / f"{nome}.pdf"
            arq.write_bytes(dados)
            return {"ok": True, "arquivo": str(arq), "formato": "pdf"}
    motivo = ""
    for fr in descendentes(vis):
        try:
            urls = await avaliar(fr, JS_LINKS_ANEXO)
        except Exception:
            urls = []
        for url in urls:
            tipo, dados = await buscar_arquivo(fr, url, MAX_MB_DOWNLOAD)
            if dados is None:
                motivo = tipo
                continue
            if "html" in tipo and dados[:4] != b"%PDF" and (len(dados) < 20000 or b"infra_js" in dados[:8000]
                                                             or b"<title>SEI" in dados[:8000]):
                continue                       # página intermediária do SEI
            arq = destino / f"{nome}{extensao(tipo, dados)}"
            arq.write_bytes(dados)
            return {"ok": True, "arquivo": str(arq), "formato": arq.suffix[1:]}
    return {"ok": False, "motivo": motivo or "não encontrei o arquivo do anexo"}


async def baixar_documentos(page, numero, pedidos, estado):
    """pedidos: lista de 'id' ou 'id:numsei'. Grava envios/_resultado.json para o robô."""
    destino = sei_unidades.raiz() / "envios" / slug(numero)
    destino.mkdir(parents=True, exist_ok=True)
    resultados = []
    try:
        arvore = await abrir_processo(page, numero, estado)
        _, docs = await listar_documentos(arvore, numero)
        for pedido in pedidos:
            doc_id, _, numsei = pedido.partition(":")
            doc = next((d for d in docs if d["id"] == doc_id), None) or next(
                (d for d in docs if numsei and numero_sei(d["texto"]) == numsei), None)
            if not doc:
                r = {"ok": False, "motivo": "o documento não está mais na árvore do processo"}
            else:
                print(f"  baixando: {doc['texto']}")
                r = None
                for tentativa in range(TENTATIVAS + 1):
                    try:
                        r = await baixar_um_documento(page, arvore, doc, destino, estado)
                    except SessaoPerdida:
                        raise
                    except Exception as e:
                        r = {"ok": False, "motivo": f"erro: {e}"}
                    if r["ok"] or "sem acesso" in r["motivo"] or "cancelado" in r["motivo"]:
                        break
                    if tentativa < TENTATIVAS:
                        arvore = await reabrir(page, numero, estado)
                r["nome"] = doc["texto"]
            r["pedido"] = pedido
            resultados.append(r)
            print(f"  {'ok: ' + r['arquivo'] if r['ok'] else 'não baixado: ' + r['motivo']}")
            await asyncio.sleep(PAUSA)
        await voltar_controle(page, estado)
    finally:
        gravar_json_atomico(sei_unidades.raiz() / "envios" / "_resultado.json",
                           {"numero": numero, "resultados": resultados}, indent=2)
    return 0 if any(r["ok"] for r in resultados) else 1


async def guardar_desenhos(page, numero, ids, estado):
    """Baixa os anexos pedidos (DWG/DXF sem arquivo e anexos que ficaram sem leitura) como na coleta
    (ler_documento: guarda em cache_anexos/ e grava cache_docs/<id>.json), para o sei_dwg ler na análise
    profunda. Imprime GUARDADO (DWG/DXF), LIDO (outro formato) ou FALHOU por id."""
    arvore = await abrir_processo(page, numero, estado)
    _, docs = await listar_documentos(arvore, numero)
    ok = 0
    for doc_id in ids:
        doc = next((d for d in docs if d["id"] == doc_id), None)
        if not doc or doc["riscado"]:
            print(f"FALHOU {doc_id}: não está mais na árvore (ou cancelado)")
            continue
        print(f"  baixando: {doc['texto']}")
        r = None
        for tentativa in range(TENTATIVAS + 1):
            r = await ler_documento(page, arvore, doc, estado)
            if r:
                break
            if tentativa < TENTATIVAS:
                arvore = await reabrir(page, numero, estado)
        if r and cache_valido(r):              # qualquer leitura válida melhora o cache (a coleta aproveita)
            gravar_json_atomico((BASE / "cache_docs" / f"{doc_id}.json"), r)
        if r and r.get("original") and r.get("formato") in ("dwg", "dxf"):
            print(f"GUARDADO {doc_id} {r.get('formato', '')} {r['original']}")
            ok += 1
        elif r and cache_valido(r):
            print(f"LIDO {doc_id} {r.get('tipo', '')} {r.get('formato', '')}: não é DWG")
            ok += 1
        else:
            print(f"FALHOU {doc_id}: {(r or {}).get('motivo') or (r or {}).get('texto', 'não abriu')[:120]}")
        await asyncio.sleep(PAUSA)
    await voltar_controle(page, estado)
    return 0 if ok else 1


# ------------------------------------------------------------ janela principal do SEI
JANELA_SECUNDARIA = re.compile(r"editor|assinatura|documento_assinar|visualizar_pdf|acao=documento_imprimir", re.I)


def janela_secundaria(url):
    """Janela do editor, da assinatura ou de impressão: não serve de tela principal. Mexer nela
    (ex.: clicar em Controle de Processos ou recarregar) pode derrubar a sessão em todas as janelas."""
    return bool(JANELA_SECUNDARIA.search(url or ""))


async def janela_principal(browser):
    """A janela do SEI logada com o menu (link Controle de Processos), da mais recente para a mais antiga.
    Nunca devolve a janela do editor de um documento nem a tela de login."""
    abas = [p for ctx in browser.contexts for p in ctx.pages
            if "sei.goiania.go.gov.br" in p.url and "login.php" not in p.url and not janela_secundaria(p.url)]
    for p in reversed(abas):
        try:
            if await contar_na_tela(p.locator("#lnkControleProcessos, a:has-text('Controle de Processos')")):
                return p
        except Exception:
            pass
    return abas[-1] if abas else None


async def ping():
    """Confere a sessão sob a trava do Chrome. O código 7 evita login depois de uma falha de rede."""
    estado = {"alerta": None}
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP)
        except Exception:
            print("Chrome fechado ou sem a porta 9222.")
            return 4
        abas = [p for ctx in browser.contexts for p in ctx.pages if "sei.goiania.go.gov.br" in p.url]
        falha = 2
        if len(abas) == 1 and not janela_secundaria(abas[0].url):
            aba = abas[0]
            try:
                if (re.search(r"\b50[234]: |^50[234]\b|bad gateway|gateway time-?out|service unavailable|ERR_[A-Z_]+", await asyncio.wait_for(aba.title(), 10), re.I)
                        or await asyncio.wait_for(aba.evaluate("document.documentURI.startsWith('chrome-error://')"), 10)):
                    # Uma tentativa na mesma aba, ainda sob .sei_caixa.lock, sem usar a credencial.
                    falha = 7
                    await aba.goto(URL_INICIAL, wait_until="load", timeout=60000)
            except Exception as erro:
                if falha == 7:
                    print(f"Falha ao reabrir a página inicial do SEI: {erro}")
                    return falha
        page = await janela_principal(browser)       # nunca a janela do editor: mexer nela derruba a sessão
        if not page:
            print("A aba do SEI está na tela de login." if abas else "Nenhuma aba do SEI aberta.")
            return falha if abas else 3

        def on_dialog(d):
            estado["alerta"] = d.message or "alerta"
            asyncio.ensure_future(d.dismiss())

        page.on("dialog", on_dialog)
        try:
            await voltar_controle(page, estado)
            unidade = await detectar_unidade(page)
        except SessaoPerdida as e:
            print(f"Sessão caiu: {e}")
            return falha
        except Exception as e:
            print(f"Sessão sem resposta: {e}")
            return falha
        if "login.php" in page.url or not unidade:
            print("Sessão caiu: o SEI não mostrou a unidade.")
            return falha
        print(f"Sessão ativa: {unidade}")
        return 0


TRAVA = None


def travar():
    """Impede duas execuções ao mesmo tempo no mesmo Chrome (terminal + robô, por exemplo)."""
    global TRAVA
    import fcntl
    BASE.mkdir(parents=True, exist_ok=True)
    TRAVA = open(BASE / ".sei_caixa.lock", "a+")     # "w" zerava o PID de quem já está rodando (agy r5 A12)
    try:
        fcntl.flock(TRAVA, fcntl.LOCK_EX | fcntl.LOCK_NB)
        TRAVA.seek(0)
        TRAVA.truncate()
        TRAVA.write(f"{os.getpid()} {datetime.now():%d/%m/%Y %H:%M}\n")
        TRAVA.flush()
        return True
    except OSError:
        TRAVA.close()
        return False


def folhas_da_fonte(d, pdf_proc):
    try:
        fonte, paginas = fonte_pdf_imagens(d, pdf_proc)
        if fonte:
            with fitz.open(fonte) as pdf:
                return len(pdf) if paginas is None else max(0, min(paginas.stop, len(pdf)) - paginas.start)
    except (OSError, ValueError, RuntimeError):
        pass
    return 0


def previas_cortadas(reg, pasta, integral=False):
    """Aponta anexos cuja fonte local tem menos folhas que o documento."""
    if fitz is None:
        return []
    ids = []
    pdf_proc = BASE / "cache_pdf" / f"{slug(reg.get('numero', ''))}.pdf"
    for d in reg.get("documentos", []):
        if not (d.get("desenho") or integral and (d.get("previa") or d.get("tipo") in ("pdf_processo", "digitalizado"))):
            continue
        arq = Path(pasta) / "documentos" / d.get("arquivo", "")
        corpo = arq.read_text(encoding="utf-8", errors="ignore") if arq.is_file() else ""
        totais = [int(n) for n in re.findall(
            r"^\[(?:PDF de |Desenho/prancha: \d+ de )(\d+) (?:página|folha)", corpo, re.M)]
        if intervalo := re.fullmatch(r"(\d+)-(\d+)", d.get("paginas_pdf") or ""):
            totais.append(int(intervalo[2]) - int(intervalo[1]) + 1)
        totais.append(len(re.findall(r"^--- página \d+", corpo, re.M)))
        total = max(totais)
        tem = folhas_da_fonte(d, pdf_proc)
        if tem < (total if integral else min(total, MAX_IMAGENS_PROFUNDA)):
            ids.append(d["id"])
    return ids


def mais_imagens(numero, integral=False):
    """Gera imagens dos PDFs locais e atualiza o para_analise. Na minuciosa, gera todas as páginas disponíveis."""
    pasta = _pasta_mais_recente(numero)
    if not pasta:
        return 0
    versao = (pasta / "dados.json").read_bytes()
    reg = json.loads(versao)
    cortadas = set(previas_cortadas(reg, pasta, integral=integral))
    pdf_proc = BASE / "cache_pdf" / f"{slug(reg.get('numero', ''))}.pdf"
    for d in reg.get("documentos", []):
        if d.get("id") not in cortadas:
            continue
        try:
            cache = json.loads((BASE / "cache_docs" / f"{d['id']}.json").read_text(encoding="utf-8"))
            original = cache.get("original") or ""
            if (original != d.get("original") and original.lower().endswith(".pdf") and Path(original).is_file()):
                with fitz.open(original) as pdf:
                    if len(pdf) <= folhas_da_fonte(d, pdf_proc):
                        continue
                d["original"] = original
        except (OSError, ValueError, RuntimeError):
            continue
    if not gravar_processo(pasta, reg, imagens_integrais=integral, maximo_imagens=MAX_IMAGENS_PROFUNDA, versao=versao):
        return 0
    cortadas = previas_cortadas(reg, pasta, integral=integral)
    if cortadas:
        print("CORTADAS: " + " ".join(cortadas))
    return sum(len(d.get("imagens") or []) for d in reg.get("documentos", []))


def _pasta_mais_recente(numero):
    return max((p for p in (sei_unidades.raiz() / "caixa").glob(f"????-??-??/{slug(formatar_numero(numero))}")
                if (p / "dados.json").exists()), default=None)


def _escaneado_pendente(d, pasta):
    """Documento da coleta com página escaneada ainda sem leitura."""
    if documento_editavel(d):
        return False
    if d.get("tipo") in ("pdf_processo", "digitalizado"):
        return bool(d.get("ocr_pendente"))
    if d.get("tipo") != "pdf" or not d.get("arquivo"):
        return False
    try:
        corpo = (pasta / "documentos" / d["arquivo"]).read_text(encoding="utf-8").split("\n", 2)[-1]
    except (OSError, UnicodeError):
        return False
    return pdf_com_ocr_pendente({"tipo": "pdf", "texto": corpo})


def _paginas_escaneadas(reg, pasta):
    return sum(max(1, ((ler_cache(d["id"]) or {}).get("texto") or "").count(SEM_TEXTO))
               for d in reg.get("documentos", []) if _escaneado_pendente(d, pasta))


def ocr_local_pendentes():
    """24/12/2026 (dono): processos da caixa que só esperam leitura de páginas escaneadas. Primeiro os que não têm a
    análise detalhada, que já lê pela imagem; em cada grupo, os de menos páginas."""
    saida = []
    for arq in (sei_unidades.raiz() / "estado").glob("*.json"):
        e = _json_de_coleta(arq)
        if not isinstance(e, dict) or not e.get("leitura_pendente") or not e.get("em_caixa") or not e.get("numero"):
            continue
        pasta = _pasta_mais_recente(e["numero"])
        reg = _json_de_coleta(pasta / "dados.json") if pasta else None
        if not reg or not (paginas := _paginas_escaneadas(reg, pasta)):
            continue
        analise = _json_de_coleta(pasta / "analise.json") or {}
        saida.append({"numero": reg["numero"], "paginas": paginas, "profundidade": str(analise.get("profundidade") or "")})
    return sorted(saida, key=lambda x: (x["profundidade"].startswith("minuciosa"), x["paginas"]))


def ocr_local(numero):
    """Lê páginas escaneadas dos PDFs já baixados, sem o SEI, e atualiza a última coleta. Não mexe na análise pronta.
    Devolve as páginas que faltam, ou None se a coleta mudou no meio ou não serve de base."""
    pasta = _pasta_mais_recente(numero)
    if not pasta:
        return None
    versao = (pasta / "dados.json").read_bytes()
    reg = json.loads(versao)
    numero = reg["numero"]
    e = _json_de_coleta(sei_unidades.raiz() / "estado" / f"{slug(numero)}.json")
    if not e or e.get("em_caixa") is False or not ids_conferem(e, reg) or not (pasta / "documentos").is_dir():
        return None
    alvos = [d for d in reg["documentos"] if _escaneado_pendente(d, pasta)]
    docs = [{**d, "texto": d["nome"], "riscado": False} for d in alvos]
    completar_ocr_local(docs)
    ler_digitalizados({d["id"]: t for d in docs if (t := ler_cache(d["id"]))}, docs, numero)
    if (pasta / "dados.json").read_bytes() != versao:
        return None
    for d in alvos:
        t = ler_cache(d["id"])
        if not t or t.get("tipo") not in ("pdf", "pdf_processo", "digitalizado"):
            continue
        corpo = paginas_do_documento(t["texto"], t.get("paginas"))
        gravar_atomico(pasta / "documentos" / d["arquivo"], f"{d['nome']}\n{'=' * 70}\n{corpo}\n")
        d["tipo"] = t["tipo"]
        if d["tipo"] != "pdf":
            d["ocr_pendente"] = _ocr_processo_pendente(t["texto"])
        if versao_texto := _versao_texto(d["tipo"], corpo):
            d["versao_texto"] = versao_texto
            if d["tipo"] == "digitalizado":
                d["tipo"] = "pdf_processo"
    if pendencia_no_sei(reg) and all(
            cache_valido(ler_cache(d["id"])) for d in reg["documentos"]
            if d.get("id") and not d.get("pulado") and d.get("tipo") not in ("cancelado", *FALHOU)):
        reg.pop("leitura_pendente")          # coleta antiga: a marca não dizia que só faltava o escaneado
    if not gravar_processo(pasta, reg, versao=versao):
        return None
    marcar_estado(numero, pasta=str(pasta), leitura_pendente=reg.get("leitura_pendente") or False)
    return _paginas_escaneadas(reg, pasta)


async def main():
    global OCR_SEGUNDOS_PROCESSO
    opcoes = opcoes_da_linha(a.strip() for a in sys.argv[1:] if a.strip())
    args, unidade_pedida = opcoes["args"], opcoes["unidade"]
    if "--mais-imagens" in args:                 # só arquivos locais: não usa o Chrome nem a trava
        print(f"IMAGENS: {mais_imagens(args[args.index('--mais-imagens') + 1], integral='--integral' in args)}")
        return 0
    if "--ocr-local-lista" in args:              # como acima: só arquivos locais
        print("ESCANEADOS: " + json.dumps(ocr_local_pendentes(), ensure_ascii=False))
        return 0
    if "--ocr-local" in args:
        OCR_SEGUNDOS_PROCESSO = 120              # rodada curta: o robô confere se há pedido entre uma e outra
        print("ESCANEADOS: " + json.dumps(ocr_local(args[args.index("--ocr-local") + 1])))
        return 0
    if not travar():
        print("OCUPADO: outra execução do sei_caixa.py está usando o Chrome agora "
              "(terminal ou robô). Espere ela terminar.")
        return 6
    if "--ping" in args:
        return await ping()
    baixar = None
    if "--guardar-desenhos" in args:             # 2026-10-25.1: análise profunda pede os DWG/DXF que faltam
        resto = args[args.index("--guardar-desenhos") + 1:]
        if len(resto) < 2:
            print("Uso: python sei_caixa.py --guardar-desenhos NUMERO ID ...")
            return 1
        baixar = (formatar_numero(resto[0]), resto[1:], "desenhos")
    elif "--baixar-doc" in args:
        resto = args[args.index("--baixar-doc") + 1:]
        if len(resto) < 2:
            print("Uso: python sei_caixa.py --baixar-doc NUMERO ID[:NUMSEI] ...")
            return 1
        baixar = (formatar_numero(resto[0]), resto[1:])
        (sei_unidades.raiz() / "envios").mkdir(parents=True, exist_ok=True)
        (sei_unidades.raiz() / "envios" / "_resultado.json").unlink(missing_ok=True)
    diagnostico, usar_pdf = "--diagnostico" in args, USAR_PDF_DO_PROCESSO and "--sem-pdf" not in args
    diag_arvore = "--arvore" in args
    completa = "--completa" in args or completa_vencida()
    leve = "--leve" in args
    todos = "--todos" in args                    # 🗃️ Varredura completa (botão): abre todos, sem olhar a ordem
    (BASE / "logs").mkdir(parents=True, exist_ok=True)
    if "--sem-limite" in args:                   # rotina da madrugada: baixa anexos de qualquer tamanho
        global MAX_MB_ANEXO
        MAX_MB_ANEXO = 100_000
        print("Sem limite de tamanho de anexo nesta varredura.")
    so_estes = [] if baixar else [formatar_numero(a) for a in args if not a.startswith("--")]
    escolhidos = bool(so_estes)
    sem_trocar = "--sem-trocar" in args and escolhidos and unidade_pedida != sei_unidades.PADRAO
    if sem_trocar:
        leve = False
    if "--abrir-nao-visualizado" in args and len(so_estes) == 1:   # 👁️ Visualizar e analisar: pedido de UM processo
        global ABRIR_NAO_VISUALIZADOS
        ABRIR_NAO_VISUALIZADOS = True
    if (diagnostico or diag_arvore) and len(so_estes) != 1:
        print("Uso: python sei_caixa.py --diagnostico NUMERO_DO_PROCESSO  (ou --arvore NUMERO_DO_PROCESSO)")
        return 1
    pasta_dia, pasta_retomada = pastas_da_coleta(completa="--completa" in args and not so_estes)
    for p in ((sei_unidades.raiz() / "envios", BASE / "cache_docs") if baixar else
              (pasta_dia, pasta_retomada, BASE / "cache_docs", BASE / "cache_pdf", sei_unidades.raiz() / "estado")):
        p.mkdir(parents=True, exist_ok=True)       # baixar documento não cria a pasta do dia
    estado = {"alerta": None, "alerta_doc": None, "pdfs": {}, "dl": {}, "cdp": None,
              "pdf_processo": None, "gerando_pdf": False}

    from jasei.varreduras import Progresso
    progresso = Progresso(arq_varredura().parent) if completa and not (leve or so_estes or baixar) else None
    motivo_parada = "erro"
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.connect_over_cdp(CDP)
        except Exception:
            if progresso:
                progresso.encerrar("navegador")
            print("CHROME_FECHADO: Chrome não encontrado na porta 9222. Abra o Chrome do SEI.")
            return 4
        page = await janela_principal(browser)       # nunca a janela do editor de um documento
        if not page:
            if progresso:
                progresso.encerrar("sessao")
            print("SEM_SESSAO: nenhuma aba do SEI logada. Faça login (ou toque em Entrar no SEI) e peça de novo.")
            return 3
        await page.bring_to_front()

        def on_dialog(d):
            if ALERTA_SESSAO.search(d.message or ""):
                estado["alerta"] = d.message
                asyncio.ensure_future(d.dismiss())
            elif estado["gerando_pdf"]:
                print(f"      SEI perguntou: {d.message[:100]} -> OK")
                asyncio.ensure_future(d.accept())   # confirmação do próprio formulário de PDF
            else:
                estado["alerta_doc"] = d.message
                asyncio.ensure_future(d.dismiss())

        async def preparar(p):                     # também na aba nova de trocar_aba
            p.on("dialog", on_dialog)
            p.on("response", lambda r: asyncio.ensure_future(ao_responder(estado, r)))
            await p.route(RE_ANEXO_SEI, lambda route: ao_rotear_anexo(estado, route))

        await preparar(page)
        await preparar_downloads(browser, estado)

        global _UNIDADE_ATUAL
        if baixar:
            try:
                await voltar_controle(page, estado)
                codigo = await entrar_na_unidade(page, unidade_pedida)
                if codigo:
                    return codigo
                _UNIDADE_ATUAL = (sei_unidades.perfis().get(unidade_pedida, {}).get("sei")
                                  or UNIDADE or await detectar_unidade(page) or "")
                if len(baixar) > 2:
                    return await guardar_desenhos(page, baixar[0], baixar[1], estado)
                return await baixar_documentos(page, baixar[0], baixar[1], estado)
            except SessaoPerdida as e:
                print(f"\nPARADO: {e}")
                return 2
            finally:
                await voltar_para_padrao(page, unidade_pedida)

        regs, sairam, itens, lista_caixa, concluida = [], [], [], [], False
        try:
            try:
                await voltar_controle(page, estado)
            except SessaoPerdida:
                raise
            except Exception as e:
                # 2026-11-11.1: a aba pode ter ficado numa tela sem o menu (a 2ª tentativa da rotina de 11/11
                # caiu aqui em segundos, com erro genérico); tenta sair dela antes de desistir
                print(f"      erro: {e}"[:300])
                await recuperar_conexao(page, estado)
            # --sem-trocar (2026-11-07): processos informados lidos pelo acesso do perfil ao processo, sem trocar a
            # unidade do SEI; a coleta é feita do ponto de vista da unidade pedida (passagens, documentos dela)
            codigo = None if sem_trocar else await entrar_na_unidade(page, unidade_pedida)
            if codigo:
                motivo_parada = "unidade"
                return codigo
            unidade = (sei_unidades.perfis().get(unidade_pedida, {}).get("sei") if sem_trocar else None) \
                or UNIDADE or await detectar_unidade(page)
            _UNIDADE_ATUAL = unidade or ""
            if not unidade:
                print("Não consegui identificar a unidade. Preencha UNIDADE no topo do script.")
                return 1
            print(f"Unidade: {unidade}")
            if (diagnostico or diag_arvore) and not ABRIR_NAO_VISUALIZADOS and "--abrir-nao-visualizado" not in args \
                    and await nao_visualizado_na_caixa(page, estado, so_estes[0]):   # abrir registra recebimento (agy r5 A15)
                print("NAO_VISUALIZADO: o processo está em vermelho na caixa; abrir registraria o recebimento no SEI. "
                      "Para abrir mesmo assim: --abrir-nao-visualizado")
                return 0
            if diagnostico:
                await diagnosticar(page, so_estes[0], estado)
                return 0
            if diag_arvore:
                await diagnosticar_arvore(page, so_estes[0], estado)
                return 0

            itens, vistos = [], set()
            abas = ["Recebidos", "Gerados"] if INCLUIR_GERADOS else ["Recebidos"]
            for tab in ([] if sem_trocar else abas):
                for it in await listar_com_nova_tentativa(page, estado, tab):
                    if it["numero"] not in vistos:
                        vistos.add(it["numero"])
                        itens.append(it)
            try:
                conferida = json.loads(arq_ordem_conferida().read_text(encoding="utf-8"))
            except Exception:
                conferida = {}
            try:
                recusada = json.loads(arq_lista_recusada().read_text(encoding="utf-8")).get("n")
            except Exception:
                recusada = None
            if not sem_trocar and not lista_confiavel(
                    len(itens), conferida, recusada,
                    confirmada=all((estado.get("lista_confirmada") or {}).get(tab) for tab in abas)):
                try:
                    gravar_atomico(arq_lista_recusada(), json.dumps(
                        {"n": len(itens), "em": datetime.now().isoformat(timespec="minutes")}))
                except OSError:
                    pass
                raise ListaIncompleta(f"a caixa veio com {len(itens)} processos e a última conferência tinha "
                                      f"{len(conferida.get('ordem') or [])}")
            na_caixa = {it["numero"] for it in itens}
            if not sem_trocar:
                try:                               # ordem da caixa como aparece no SEI (Recebidos, depois Gerados)
                    (sei_unidades.raiz() / "estado").mkdir(exist_ok=True)
                    gravar_atomico(sei_unidades.raiz() / "estado" / "_ordem_caixa.json", json.dumps(
                        {"em": datetime.now().isoformat(timespec="minutes"),
                         "ordem": [{"numero": it["numero"], "coluna": it.get("coluna", "")} for it in itens]},
                        ensure_ascii=False))
                except Exception as e:
                    print(f"(não gravei a ordem da caixa: {e})")
            lista_caixa = list(itens)
            novos, subiram, sairam_lista = mudancas_na_ordem(itens, conferida) if conferida else ([], [], [])
            mudaram = {so_digitos(n) for n in novos + subiram}   # a varredura rápida abre estes mesmo se parados
            if leve or not so_estes:                 # 2026-11-09.5: registro de que a caixa foi verificada agora
                try:
                    registrar_movimentacao(pasta_dia, {
                        "em": datetime.now().strftime("%H:%M"),
                        "modo": "leve" if leve else "completa" if completa else "rapida",
                        "na_caixa": len(itens), "novos": novos, "subiram": subiram, "sairam": sairam_lista})
                except Exception as e:
                    print(f"(não registrei a movimentação da caixa: {e})")
            if leve:
                print("LEVE: " + json.dumps({"novos": novos, "subiram": subiram, "sairam": sairam_lista,
                                             "referencia": conferida.get("em", ""), "na_caixa": len(itens),
                                             "corte": CORTE_ORDEM},
                                            ensure_ascii=False))
                if not conferida or not (novos or subiram or sairam_lista):
                    gravar_ordem_conferida(lista_caixa)
                    print("Conferência leve: " + ("referência da ordem criada; a próxima compara com ela." if not conferida
                                                  else "nada mudou na caixa desde a última conferência."))
                    return 0
                so_estes = novos + subiram + sairam_lista
            if so_estes:
                por_numero = {so_digitos(it["numero"]): it for it in itens}
                itens = [por_numero.get(so_digitos(n), {"numero": n, "coluna": "(informado)"}) for n in so_estes]
            print(f"{len(itens)} processo(s) para coletar.")
            if not so_estes:
                print("Varredura completa: abre quem se mexeu na ordem da caixa e reconfere uma amostra dos mais antigos."
                      if completa and conferida and not todos else "Varredura completa: todos os processos serão abertos."
                      if completa else
                      f"Varredura rápida: processos parados há mais de {DIAS_PARADO} dias e conferidos nos últimos "
                      f"{VERIFICAR_PARADOS_A_CADA_DIAS} dias não serão reabertos.")
            pulados = 0
            completa_toda = completa and not so_estes
            if progresso:
                progresso.iniciar_lista(len(itens))
            ordem_completa = [{"numero": it["numero"], "coluna": it.get("coluna", "")} for it in lista_caixa]
            lidos_na_completa = retomar_lidos_na_completa(pasta_retomada, ordem_completa, mudaram) if completa_toda else set()
            conferir = (antigos_para_conferir(itens, mudaram, lidos_na_completa)
                        if completa_toda and conferida and not todos else set())
            if conferir:
                print(f"Conferência por idade: {len(conferir)} processo(s) há mais de {COMPLETA_A_CADA_DIAS} dias sem verificação.")
            if lidos_na_completa:
                print(f"Retomando a varredura completa de hoje: {len(lidos_na_completa)} processo(s) já lido(s) "
                      "antes da interrupção não serão reabertos.")

            inicio_varredura, tempos, modos = time.time(), [], {"aberto": 0, "reaproveitado": 0, "nao_visualizado": 0}
            etapas_por = {}                          # 2026-11-30: processo → segundos por etapa
            inicio_txt = datetime.now().isoformat(timespec="seconds")
            for n, it in enumerate(itens, 1):
                t0 = time.time()
                ETAPAS.clear()
                _PILHA_ETAPAS.clear()
                estado["historico_parada"] = None
                pasta_proc = pasta_dia / slug(it["numero"])
                reg = registro_basico(it, unidade)
                print(f"[{n}/{len(itens)}] {it['numero']}")
                # A ordem continua sendo o critério da completa, além da pequena amostra por idade.
                pulo = (None if (so_estes or todos or it.get("nao_visualizado") or so_digitos(it["numero"]) in mudaram
                                 or so_digitos(it["numero"]) in conferir)
                        else (pular_pela_ordem(it["numero"]) if conferida else None) or pode_pular(it["numero"]))
                origem_retomada = pasta_proc if (pasta_proc / "dados.json").exists() else pasta_retomada / pasta_proc.name
                prev_retomada = (_json_de_coleta(origem_retomada / "dados.json")
                                 if completa_toda and it["numero"] in lidos_na_completa else None)
                retomado = bool(prev_retomada and not pendencia_no_sei(prev_retomada))
                if not (pulo or retomado or it.get("nao_visualizado") and not ABRIR_NAO_VISUALIZADOS):
                    mb = mb_da_aba()
                    if mb > TETO_ABA_MB:
                        print(f"      aba do SEI com {mb} MB (teto {TETO_ABA_MB}): abrindo aba nova", flush=True)
                        page = await trocar_aba(page, preparar)
                        try:
                            await voltar_controle(page, estado)
                        except SessaoPerdida:
                            raise
                        except Exception as e:
                            print(f"      erro: {e}"[:300])
                            await recuperar_conexao(page, estado)
                if it.get("nao_visualizado") and not ABRIR_NAO_VISUALIZADOS:
                    reg["observacao"] = "Não visualizado: não foi aberto (ABRIR_NAO_VISUALIZADOS=False)."
                    print("      não visualizado: pulado")
                elif retomado:
                    retomar_sem_abrir(reg, pasta_proc, origem_retomada, prev_retomada)
                    pulados += 1
                elif pulo:
                    reaproveitar_sem_abrir(reg, pasta_proc, pulo)
                    pulados += 1
                else:
                    for tentativa in (1, 2):
                        try:
                            await coletar_processo(page, reg, estado, pasta_proc, usar_pdf, leve=leve)
                            break
                        except SessaoPerdida:
                            raise
                        except Exception as e:
                            if tentativa == 1 and await asyncio.to_thread(erro_de_conexao, e):
                                print(f"      erro: {e}"[:300])
                                if aba_presa(e):                    # recarregar mantém o processo travado
                                    print("      aba do SEI travada: abrindo aba nova", flush=True)
                                    page = await trocar_aba(page, preparar)
                                await recuperar_conexao(page, estado)   # SemConexao: interrompe a varredura
                                print("      tentando o processo de novo")
                                reg = registro_basico(it, unidade)
                                continue
                            reg["observacao"] = (reg.get("observacao", "") + f" Erro na coleta: {e}").strip()
                            print(f"      erro: {e}")
                            try:
                                await voltar_controle(page, estado)
                            except SessaoPerdida:
                                raise
                            except Exception:
                                pass
                            break
                if reg.get("coluna") == "Gerados" and not reg.get("remetente_unidade"):
                    reg["remetente_unidade"] = f"(gerado na {unidade})"
                reg["em_caixa"] = reg["numero"] in na_caixa
                pos_coleta(reg, pasta_proc, unidade, leve=leve)
                if (completa_toda and not (pulo or retomado) and reg.get("andamentos")
                        and "Erro na coleta" not in (reg.get("observacao") or "")):
                    lidos_na_completa.add(it["numero"])
                    gravar_lidos_na_completa(pasta_retomada, lidos_na_completa, ordem_completa)
                modo = ("reaproveitado" if pulo or retomado else "nao_visualizado" if it.get("nao_visualizado") and not ABRIR_NAO_VISUALIZADOS
                        else "aberto")
                modos[modo] += 1
                dur = time.time() - t0
                tempos.append((dur, it["numero"], modo, len(reg.get("documentos", [])),
                               sum(1 for d in reg.get("documentos", []) if d.get("tipo") in LIDOS)))
                etapas_proc = {k: round(v, 1) for k, v in sorted(ETAPAS.items(), key=lambda x: -x[1]) if v >= 0.05}
                etapas_por[it["numero"]] = etapas_proc
                print(f"      ⏱ {dur:.1f} s · {modo} · {len(reg.get('andamentos', []))} andamentos · "
                      f"{tempos[-1][4]}/{tempos[-1][3]} documentos lidos", flush=True)
                gravar_log("processos.jsonl", {
                    "varredura": inicio_txt, "t": datetime.now().isoformat(timespec="seconds"),
                    "n": n, "de": len(itens), "processo": it["numero"], "segundos": round(dur, 1),
                    "modo": modo, "andamentos": len(reg.get("andamentos", [])), "etapas": etapas_proc,
                    "docs": tempos[-1][3], "lidos": tempos[-1][4],
                    # 2026-12-06.8 (dono): falhas do leitor, sem misturar bloqueios e conversões adiadas.
                    "falhas_leitura": sum(
                        d.get("tipo") == "nao_abriu" or
                        (d.get("tipo") == "nao_lido" and not d.get("pulado")
                         and not d.get("conversao_pendente") and not eh_cad(d))
                        for d in reg.get("documentos", [])),
                    "status": (reg.get("andamento_status") or "")[:80],
                    "erro": "Erro na coleta" in (reg.get("observacao") or ""),
                    "hist_parada": estado.get("historico_parada"),
                    "pulados": sum(1 for d in reg.get("documentos", []) if d.get("pulado"))})
                try:
                    if reg.get("andamentos"):
                        if reg["em_caixa"]:
                            marcar_estado(reg["numero"], em_caixa=True, sem_coleta="", pasta_lista=str(pasta_proc),
                                          leitura_pendente=reg.get("leitura_pendente") or False,
                                          **voltou_campos(reg["numero"]))
                        else:
                            marcar_estado(reg["numero"], em_caixa=False, saida=reg.get("saida"))
                    elif reg["em_caixa"]:
                        # Não visualizado ou erro: não tem histórico, mas está na caixa. Registra para contar
                        # (sem "pasta", que é só de coleta completa e decide o que reaproveitar).
                        marcar_estado(reg["numero"], em_caixa=True, pasta_lista=str(pasta_proc),
                                      sem_coleta="não visualizado" if it.get("nao_visualizado") else "erro na coleta",
                                      **voltou_campos(reg["numero"]))
                except (SessaoPerdida, SemConexao, ListaIncompleta):
                    raise
                except Exception as e:           # 2026-11-15 (revisão 2): erro de um processo não derruba a varredura
                    reg["observacao"] = (reg.get("observacao", "") + f" Erro na coleta: {e}").strip()
                    print(f"      erro ao registrar o estado: {e}")
                regs.append(reg)
                if progresso:
                    progresso.registrar(reg, retomado)

            # Processos que estavam na caixa na coleta anterior e não estão mais (só na coleta completa)
            if not so_estes:
                antes, repetir = [], []
                for arq in (sei_unidades.raiz() / "estado").glob("*.json"):
                    if arq.name.startswith("_"):  # _rotina.json, _relacionados_avisados.json etc. não são processos
                        continue
                    e = _json_de_coleta(arq)
                    if not e or not e.get("numero") or e["numero"] in na_caixa:
                        continue
                    if e.get("em_caixa"):
                        antes.append(e)            # saiu desde a última coleta: pesquisar
                    elif (e.get("saida") and (not e["saida"].get("justificada", True)
                                              or "consultado_em" not in e["saida"])   # saída antiga, sem motivo
                          and e["saida"].get("tentativas", 1) < TENTATIVAS_SAIDA):
                        repetir.append(e)          # consulta falhou ou é anterior a esta versão: uma vez mais
                if antes:
                    print(f"\n{len(antes)} processo(s) saíram da caixa desde a última coleta; consultando:")
                for e in repetir:
                    print(f"  (nova tentativa) {e['numero']}")
                    if not rede_ok():
                        await recuperar_conexao(page, estado)
                    s_ = await consultar_saida(page, e["numero"], unidade, estado)
                    s_["tentativas"] = e["saida"].get("tentativas", 1) + 1
                    marcar_estado(e["numero"], em_caixa=False, saida={**e["saida"], **s_})
                for e in antes:
                    print(f"  {e['numero']}")
                    if not rede_ok():
                        await recuperar_conexao(page, estado)
                    s_ = await consultar_saida(page, e["numero"], unidade, estado)
                    s_["tentativas"] = 1
                    pasta_ant = Path(e.get("pasta") or "/nao")
                    prev = _json_de_coleta(pasta_ant / "dados.json") or {}
                    analise = _json_de_coleta(pasta_ant / "analise.json") or {}
                    s_.update({"tipo": prev.get("tipo", ""), "especificacao": prev.get("especificacao", ""),
                               "data_chegada": prev.get("data_chegada", ""),
                               "remetente_unidade": prev.get("remetente_unidade", ""),
                               "classificacao": analise.get("classificacao", ""),
                               "pedido": analise.get("pedido", ""), "detectada_em": pasta_dia.name})
                    sairam.append({**s_, "numero": e["numero"]})
                    print(f"      {s_['acao']} {('por ' + (s_.get('usuario_nome') or s_['usuario'])) if s_['usuario'] else ''}")
                    if s_.get("motivo"):
                        print(f"      motivo: {s_['motivo'][:150]}")
                    marcar_estado(e["numero"], em_caixa=False, saida=s_)
            if not so_estes and not completa and pulados:
                print(f"\n{pulados} processo(s) parado(s) reaproveitado(s) sem abrir (varredura rápida).")
            if tempos:
                total = time.time() - inicio_varredura
                abertos = [t for t in tempos if t[2] == "aberto"]
                lentos = sorted(abertos, reverse=True)[:5]
                print(f"\nTEMPO: total {total / 60:.1f} min · {len(tempos)} processos · {modos['aberto']} abertos "
                      f"(média {sum(t[0] for t in abertos) / max(len(abertos), 1):.1f} s) · {modos['reaproveitado']} "
                      f"reaproveitados · {modos['nao_visualizado']} não visualizados")
                def dominante(num):
                    e = etapas_por.get(num) or {}
                    return f", {next(iter(e))} {next(iter(e.values())):.0f} s" if e else ""
                print("TEMPO: mais lentos: " + "; ".join(f"{t[1]} {t[0]:.0f} s ({t[3]} docs{dominante(t[1])})" for t in lentos))
                soma_etapas = {}
                for t in abertos:
                    for k, v in (etapas_por.get(t[1]) or {}).items():
                        soma_etapas[k] = soma_etapas.get(k, 0.0) + v
                gravar_log("varreduras.jsonl", {
                    "fim": datetime.now().isoformat(timespec="seconds"), "dia": pasta_dia.name,
                    "total_min": round(total / 60, 1), **modos,
                    "media_aberto_s": round(sum(t[0] for t in abertos) / max(len(abertos), 1), 1),
                    "completa": completa and not so_estes, "leve": leve, "caixa_inteira": not leve and not so_estes,
                    "lentos": [t[1:] + (round(t[0]),) for t in lentos],
                    "etapas_s": {k: round(v) for k, v in sorted(soma_etapas.items(), key=lambda x: -x[1])},
                    "etapas_lentos": {t[1]: etapas_por.get(t[1]) or {} for t in lentos}})
            if leve or not so_estes:                 # todos os processos da caixa foram conferidos agora
                gravar_ordem_conferida(lista_caixa)
                arq_lista_recusada().unlink(missing_ok=True)
            if progresso:
                gravar_atomico(arq_varredura(), json.dumps({"ultima_completa": datetime.now().isoformat(timespec="minutes")}))
                (pasta_retomada / ARQ_LIDOS_NA_COMPLETA).unlink(missing_ok=True)
            concluida = True
            print(f"\nColeta concluída: {pasta_dia}")
        except ListaIncompleta as e:
            motivo_parada = "lista"
            # 2026-11-14 (revisão): sem marcar saídas e sem gravar a ordem; o sei_bot trata como falha da varredura (1)
            print(f"\nLISTA INCOMPLETA: {e}. Varredura interrompida sem marcar saídas; a ordem conferida não mudou. "
                  "Se a caixa diminuiu de verdade (redistribuição), rode de novo com SEI_ACEITAR_LISTA_MENOR=1.")
            return 1
        except SessaoPerdida as e:
            motivo_parada = "sessao"
            print(f"\nPARADO: {e}")
            print("Faça login de novo e rode o mesmo comando; o que já foi coletado hoje será pulado.")
            return 2
        except SemConexao as e:
            motivo_parada = "conexao"
            print(f"\nSEM CONEXÃO: {e}. Varredura interrompida em {len(regs)} de {len(itens)} processo(s); "
                  "os demais ficam com a coleta anterior.")
            return 3
        finally:
            if progresso:
                progresso.encerrar(None if concluida else motivo_parada)
            await voltar_para_padrao(page, unidade_pedida)
            for r in regs:     # processos informados que não estão mais na caixa
                if not r.get("em_caixa", True):
                    s_ = r.get("saida") or {"acao": "Fora da caixa da unidade", "usuario": "", "usuario_nome": "",
                                            "data": "", "descricao": ""}
                    sairam.append({"numero": r["numero"], **s_, "tipo": r.get("tipo", ""),
                                   "data_chegada": r.get("data_chegada", ""),
                                   "remetente_unidade": r.get("remetente_unidade", ""), "classificacao": "", "pedido": ""})
            # Varredura de processos escolhidos não sobrescreve as novidades da varredura completa
            # (o estado/ e a planilha já recebem tudo).
            if leve and regs:         # 2026-11-09.5: leve mescla em _novidades (não mexe em _sairam nem no índice)
                comparar_com_anterior(pasta_dia, regs, sairam, total=len(lista_caixa), mesclar=True)
            if not so_estes:
                gravar_novidades_do_dia(pasta_dia, regs, sairam, total=len(lista_caixa) or None, concluida=concluida)
    falhas = sum("Erro na coleta" in (r.get("observacao") or "") for r in regs) if escolhidos else 0
    if falhas:
        print(f"COM_ERRO: {falhas} de {len(regs)} processo(s)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
