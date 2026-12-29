#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_resumo.py - Textos do robô do Telegram sobre a caixa do SEI (formato HTML do Telegram).

  cartao_processo(n)     cartão curto de um processo, para leitura rápida
  resumo_mensagens(n)    todas as colunas da planilha, agrupadas (botão "Completo")
  caixa_pagina(f, p)     painel e lista da caixa, uma página (botões ◀️ ▶️)
  novidades_mensagens()  o que entrou, mudou e saiu na última coleta

Lê só os arquivos já coletados (caixa/, estado/). Não abre o SEI nem o Chrome.

Terminal (sem formatação):
  python sei_resumo.py 25180000039803            cartão
  python sei_resumo.py --completo 25180000039803 todas as colunas
  python sei_resumo.py --caixa [filtro]          painel e lista
"""
from sei_arquivo import gravar_atomico
import calendar
import copy
import html
import json
import os
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
import sei_unidades
from sei_texto import so_digitos  # noqa: E402
from sei_visibilidade import CAMPO_SERVIDORES_DONO, NUMERO_SEI, inspecionar_coletas, raizes_das_caixas


def un():
    """Sigla da unidade ativa (GEREST, GERCON…), para os textos dos cartões."""
    return sei_unidades.ativa()


# Chave histórica de valores_das_colunas() e dos relatórios.
CHAVE_SITUACAO_UNIDADE = "Situação na GEREST"


def sei_un():
    """Nome da unidade ativa no SEI (ex.: SEINFRA/GERCON)."""
    return sei_unidades.perfis().get(un(), {}).get("sei") or f"SEINFRA/{un()}"

BASE = Path.home() / "sei_coleta"


def caixa_dir():
    return sei_unidades.raiz() / "caixa"


def estado_dir():
    return sei_unidades.raiz() / "estado"


def __getattr__(nome):          # constantes antigas: agora seguem a unidade ativa (sei_unidades)
    if nome == "CAIXA":
        return caixa_dir()
    if nome == "ARQ_PRAZOS":
        return estado_dir() / "_prazos.json"
    if nome == "ARQ_GESTAO":
        return estado_dir() / "_gestao.json"
    if nome == "UNIDADE":
        return sei_un()
    raise AttributeError(nome)

LIMITE_TELEGRAM = 3800          # por mensagem (o Telegram aceita até 4096; o robô corta em 3900)
DIAS_NOVO, DIAS_RECEM = 7, 3    # os mesmos critérios da planilha
_DIAS_PRIORIDADE_MEDIA_PADRAO = 500
DIAS_PRIORIDADE_MEDIA = _DIAS_PRIORIDADE_MEDIA_PADRAO
LIDOS = ("pdf_processo", "html", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "imagem_ocr")
TAM_PEDIDO = 280                # caracteres do pedido e da provável resposta no cartão
TAM_PENDENCIA = 150             # caracteres de cada pendência no cartão

# Mesma ordem da aba Caixa. Se o sei_planilha.py puder ser lido, a ordem vem de lá.
COLUNAS = ["Processo", "Situação", "Andamento", "Classificação", "Prioridade", "Origem", "Autuação",
           "Dias de tramitação", "Chegada na unidade", "Dias na unidade", "Tempo na unidade",
           "Enviado por (unidade)", "Enviado por (usuário)", "Atribuído a", "Atribuído por",
           "Atribuído desde", "Dias atribuído", "Histórico de atribuição", "Pedido", "Sugestão de resposta",
           "Fundamentação", "Competência", "Pendências", "Confiança", "Documentos", "Observações", "Palavras-chave", "Situação na GEREST"]


def colunas_da_planilha():
    """Lê a lista COLUNAS do sei_planilha.py sem importá-lo (não precisa do openpyxl)."""
    try:
        fonte = (BASE / "sei_planilha.py").read_text(encoding="utf-8")
        bloco = re.search(r"^COLUNAS = \[(.*?)\]\s*$", fonte, re.S | re.M).group(1)
        nomes = re.findall(r'\(\s*"([^"]+)"\s*,\s*\d+\s*\)', bloco)
        return nomes or COLUNAS
    except Exception:
        return COLUNAS


# ------------------------------------------------------------ utilidades


def formatar_numero(texto):
    d = so_digitos(texto)
    if len(d) == 14:
        return f"{d[:2]}.{d[2:4]}.{d[4:13]}-{d[13]}"
    if len(d) == 13:                      # segundo grupo com um dígito: 23.6.000004557-1
        return f"{d[:2]}.{d[2]}.{d[3:12]}-{d[12]}"
    return (texto or "").strip()


def ler_json(arq):
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except Exception:
        return {}


def ler_json_estrito(arq):
    """Para quem lê, muda e regrava o arquivo inteiro (_prazos.json, _gestao.json): inexistente → {};
    ilegível → ValueError, para não regravar um arquivo vazio por cima dos dados."""
    arq = Path(arq)
    if not arq.exists():
        return {}
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"não consegui ler {arq.name} ({e}); nada foi gravado para não apagar o que já existe") from e


def ler_estado_do_robo(arq):
    """Estado que o próprio robô refaz (rotina, bom dia): estragado, guarda a cópia .corrompido e recomeça vazio.
    Sem isso, um arquivo truncado numa queda de energia pararia a função até alguém consertar à mão."""
    try:
        return ler_json_objeto(arq, opcional=True)
    except ValueError as erro:
        from jasei import nucleo as N
        os.replace(arq, arq.with_name(arq.name + ".corrompido"))
        N.evento("erro", onde=f"estado ilegível: {arq.name}", erro=repr(erro)[:300])
        return {}


def ler_json_objeto(arq, *, opcional=False):
    """Lê um objeto de processo e identifica o arquivo quando a leitura falha."""
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if opcional:
            return {}
        raise
    except ValueError as erro:
        raise ValueError(f"{arq.name}: JSON inválido") from erro
    if not isinstance(dados, dict):
        raise ValueError(f"{arq.name}: esperado um objeto JSON")
    return dados


def _ultimas_pastas(numeros):
    """Resolve a leitura de vários cartões de uma vez, sem percorrer a caixa inteira para cada um."""
    faltam = {so_digitos(n) for n in numeros} - {""}
    achadas = {}
    for dia in sorted(caixa_dir().glob("????-??-??"), reverse=True):
        if not faltam:
            break
        if not dia.is_dir() or dia.is_symlink():
            continue
        for pasta in dia.iterdir():
            alvo = so_digitos(pasta.name)
            if alvo in faltam and not pasta.is_symlink() and (pasta / "dados.json").is_file():
                achadas[alvo] = pasta
                faltam.remove(alvo)
                if not faltam:
                    break
    return achadas


def _pasta_do_estado(estado, campo, numero, raiz_caixa=None):
    caminho = estado.get(campo)
    if not isinstance(caminho, str) or not caminho:
        return None
    p = Path(caminho)
    if (so_digitos(p.name) == so_digitos(numero) and (p / "dados.json").is_file()
            and (p / "dados.json").resolve().is_relative_to(raiz_caixa or caixa_dir().resolve())):
        return p
    return None


def _pasta_conteudo(pasta, dados, estado):
    # Uma falha ao abrir preserva a leitura anterior. Um processo não recebido ou com acesso
    # restrito fica na própria listagem, sem importar documentos de uma passagem anterior.
    if estado.get("pasta") == str(pasta):
        return pasta
    if "andamentos" not in dados and not (dados.get("nao_visualizado") or dados.get("acesso_restrito")):
        return _pasta_do_estado(estado, "pasta", dados.get("numero") or pasta.name) or pasta
    return pasta


def pasta_da_coleta_recente(numero, pasta):
    """Resolve a pasta de conteúdo a partir da listagem mais recente, inclusive em lote."""
    if not pasta:
        return None
    try:
        reg = ler_json_objeto(pasta / "dados.json")
    except (OSError, ValueError):
        return pasta
    return _pasta_conteudo(pasta, reg, estado_do_processo(reg.get("numero") or numero))


def achar_pasta(numero):
    """Pasta com o conteúdo mais recente do processo na unidade ativa."""
    return pasta_da_coleta_recente(numero, _ultimas_pastas([numero]).get(so_digitos(numero)))


REFERENCIA_CONTEXTO_RELACIONADOS = "Consulte também relacionados_contexto.md, se disponível nesta pasta."


def achar_pasta_relacionada(numero):
    try:
        # 2026-12-06.9 (dono): o resumo do destino pode circular fora da caixa do relacionado.
        ocultos, _ = inspecionar_coletas(set(), numero)
        if so_digitos(numero) in ocultos:
            return None
    except (OSError, ValueError):
        return None
    pastas = []
    for sigla, raiz in raizes_das_caixas().items():
        if not (raiz / "caixa").is_dir():
            continue
        with sei_unidades.usar(sigla):
            try:
                pasta = achar_pasta(numero)
                if pasta and ((pasta / "resumo.txt").is_file() or (pasta / "para_analise.txt").is_file()):
                    pastas.append(pasta)
            except (OSError, ValueError):
                continue
    return max(pastas, key=lambda p: p.parent.name, default=None)


def ler_analise_publica(arq):
    analise = ler_json(arq)
    if not isinstance(analise, dict):
        return {}
    analise.pop(CAMPO_SERVIDORES_DONO, None)
    return analise


def versoes_texto(dados):
    """Identificador do SEI → versão do texto disponível para a análise."""
    return {str(d["id"]): d["versao_texto"] for d in dados.get("documentos") or []
            if isinstance(d, dict) and d.get("id") and d.get("versao_texto")}


def _tem_conteudo(a):
    # Aceita também os resumos parciais do acervo antigo. A validação de um resultado
    # novo e a suficiência para decisões sobre pendências são verificações mais estritas.
    return isinstance(a, dict) and any(
        (v.strip() if isinstance(v, str) else v) for k, v in a.items()
        if k not in CAMPOS_DISTRIBUICAO and k not in (
            "analisado_em", "modelo", "unidade", "versoes_texto", "_anterior", CAMPO_SERVIDORES_DONO))


def _anterior(pasta, a, reg):
    if a.get("_anterior"):
        return True
    if "versoes_texto" in a and a["versoes_texto"] != versoes_texto(reg):
        return True
    # Uma coleta e uma publicação podem ocupar a mesma pasta no mesmo dia. A coleta
    # conserva o arquivo original, mas ele continua sendo a base da próxima análise.
    arq = pasta / "analise_anterior.json"
    if arq.is_file():
        anterior = ler_analise_publica(arq)
        a, anterior = ({k: v for k, v in x.items() if k not in CAMPOS_DISTRIBUICAO} for x in (a, anterior))
        if a == anterior:
            return True
        # 26/12/2026: o título curto, posto depois na cópia, não faz dela uma análise nova.
        a, anterior = ({k: v for k, v in x.items() if k != "pedido_curto"} for x in (a, anterior))
        return a == anterior and movimento_depois(a, reg)
    return False


def movimento_depois(analise, reg):
    """Houve andamento depois da análise? A atribuição a um servidor não conta."""
    feita = data_iso(analise.get("analisado_em"))
    return bool(feita) and any(
        "atribu" not in (x.get("descricao") or "").lower() and (quando := data_flex(x.get("data"))) and quando > feita
        for x in reg.get("andamentos") or [] if isinstance(x, dict))


def data_iso(texto):
    try:
        return datetime.fromisoformat(str(texto or "")).replace(tzinfo=None)
    except ValueError:
        return None


def analise_de(pasta, reg):
    """Análise do conteúdo efetivamente lido. Uma pendência não some com o reaproveitamento."""
    a = ler_analise_publica(pasta / "analise.json")
    if _tem_conteudo(a):
        if not _anterior(pasta, a, reg):
            return a, ""
    else:
        a = ler_analise_publica(pasta / "analise_anterior.json")
    if _tem_conteudo(a):
        return {**a, "_anterior": True}, "análise anterior (há novidades a analisar)"
    if not reg.get("houve_andamento", True) and not reg.get("nao_visualizado"):
        for dia in sorted(caixa_dir().glob("????-??-??"), reverse=True):
            if dia.name >= pasta.parent.name:
                continue
            anterior = dia / pasta.name
            a = ler_analise_publica(anterior / "analise.json")
            if not _tem_conteudo(a):
                a = ler_analise_publica(anterior / "analise_anterior.json")
            elif not _anterior(anterior, a, reg):
                return a, f"análise de {dia.name}"
            if _tem_conteudo(a):
                return {**a, "_anterior": True}, "análise anterior (há novidades a analisar)"
            # Não atravesse uma mudança de conteúdo ainda sem análise.
            dados = ler_json(anterior / "dados.json")
            if isinstance(dados, dict) and dados.get("houve_andamento"):
                break
    return {}, "sem análise"


def data(texto, formato):
    try:
        return datetime.strptime(texto, formato) if texto else None
    except ValueError:
        return None


def data_flex(texto):
    m = re.match(r"(\d{2}/\d{2}/\d{4})(?:\s+(\d{2}:\d{2}))?", texto or "")
    if not m:
        return None
    return data(f"{m[1]} {m[2] or '00:00'}", "%d/%m/%Y %H:%M")


def fmt_data(texto_original, dt):
    """Data como no SEI: com hora só se a hora existir no original."""
    if not dt:
        return ""
    return dt.strftime("%d/%m/%Y %H:%M") if re.search(r"\d{2}:\d{2}", texto_original or "") else dt.strftime("%d/%m/%Y")


def dias_ate_hoje(dt):
    return (date.today() - dt.date()).days if dt else None


def tempo_extenso(inicio, fim):
    """'1 ano, 2 meses e 5 dias' entre duas datas (igual à planilha)."""
    if not inicio or not fim:
        return ""
    a, b = inicio.date(), fim.date()
    meses = (b.year - a.year) * 12 + b.month - a.month - (1 if b.day < a.day else 0)
    ref_ano, ref_mes = a.year + (a.month - 1 + meses) // 12, (a.month - 1 + meses) % 12 + 1
    dias = (b - date(ref_ano, ref_mes, min(a.day, calendar.monthrange(ref_ano, ref_mes)[1]))).days
    anos, meses = divmod(meses, 12)
    partes = [f"{anos} ano{'s' if anos != 1 else ''}"] if anos else []
    partes += [f"{meses} {'mês' if meses == 1 else 'meses'}"] if meses else []
    partes += [f"{dias} dia{'s' if dias != 1 else ''}"] if dias or not partes else []
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


def texto(v):
    if isinstance(v, list):
        return "\n".join(f"• {str(x).strip().rstrip(';').strip()}" for x in v if str(x).strip())
    return "" if v is None else str(v).strip()


def com_nome(sigla, nome):
    return f"{sigla} — {nome}" if sigla and nome else (sigla or nome or "")


def descrever_documentos(docs):
    lidos = [d for d in docs if d.get("tipo") in LIDOS]
    outros = [d for d in docs if d.get("tipo") not in LIDOS]
    txt = f"{len(docs)} documentos: {len(lidos)} lidos"
    if outros:
        txt += f"; {len(outros)} não lidos:\n" + "\n".join(
            f"• {d.get('nome', '')} — {d.get('motivo') or d.get('tipo', '')}" for d in outros)
    return txt


# ------------------------------------------------------------ colunas
def chaves_da_pasta(pasta, a):
    """Palavras-chave (sei_busca.py); se der erro, só as do analise.json."""
    try:
        import sei_busca
        return sei_busca.palavras_chave(pasta, a)
    except Exception:
        return list(a.get("palavras_chave", []) or [])


INTERNO = re.compile(r"^(despacho|nota\s+t[ée]cnica|parecer|of[íi]cio|memorando|informa[çc][ãa]o|relat[óo]rio|"
                     r"termo|requisi|solicita|comunica|minuta|certid|declara|ata\b|portaria|decis|"
                     r"encaminhamento|nota\b|e-?mail|mem\b|circular|justificativa|manifesta|"
                     r"an[áa]lise\s+t[ée]cnica|an[áa]lise\s+de\s+projeto|informe\b)", re.I)
PREFIXO_SITUACAO = re.compile(
    r"^\s*(?:Ainda não foi produzido nada pela [A-Z]{3,8}[^.]*\.|"
    r"(?:A [A-Z]{3,8} já (?:tem|assinou)|Existe minuta)[\s\S]*?\.(?=\s+[A-ZÁÉÍÓÚÂÊÔÃÕÇ]))\s*")


def tipo_documento(nome):
    """'Despacho 564 (11680355)' -> 'Despacho'; 'Nota Técnica 7 (…)' -> 'Nota Técnica'."""
    m = re.match(r"\s*([^\d(]+)", nome or "")
    return (m.group(1).strip(" -–") if m else "") or "Documento"


def atende_de(a):
    """'sim' / 'em parte' / 'não' / '' a partir do documento_gerest ou da frase antiga da análise."""
    dg = (a or {}).get("documento_gerest") or {}
    v = (dg.get("atende") or "").lower()
    if not v:
        m = re.search(r"—\s*(atende em parte|não atende|atende)", (a or {}).get("provavel_resposta", "") or "")
        v = {"atende em parte": "em parte", "não atende": "não", "atende": "sim"}.get(m.group(1), "") if m else ""
    if v.startswith("sim"):
        return "sim"
    if "parte" in v:
        return "em parte"
    if v.startswith("n") and "avali" not in v:
        return "não"
    return ""


def sugestao_de_resposta(a):
    """A provável resposta sem a frase sobre a situação na GEREST (que tem seção própria)."""
    t = texto((a or {}).get("provavel_resposta"))
    sem = PREFIXO_SITUACAO.sub("", t, count=1).strip()
    return sem or t


def situacao_gerest(reg, a):
    """Seção "Situação na GEREST": o documento principal da passagem atual (despacho, nota…),
    se está em construção (sem assinatura) ou pronto (assinado), anexos incluídos e se atende.
    Devolve dict com linhas (HTML) e resumo (texto simples) ou None se não há informação."""
    prod = reg.get("producao_unidade")
    dg = (a or {}).get("documento_gerest") or {}
    atende, obs = atende_de(a), dg.get("observacao", "")
    linhas, resumo, principal_assinado = [], "", False
    if prod is None:
        if not dg:
            return None
        resumo = " · ".join(x for x in (dg.get("situacao", ""), dg.get("documento", "")) if x)
        linhas.append(f"📄 {h(resumo)}")
    else:
        validos = [x for x in prod.get("atual", []) if not x.get("cancelado")]
        internos = [x for x in validos if INTERNO.match(x["nome"].strip())]
        anexos = [x for x in validos if x not in internos]
        if not validos:
            resumo = "Nada produzido nesta passagem"
            linhas.append(f"📄 <b>Nada produzido</b> pela {un()} nesta passagem")
            atende = ""
        elif internos:
            d = internos[-1]
            tipo = tipo_documento(d["nome"])
            nome = re.sub(r"\s+", " ", d["nome"])
            principal_assinado = bool(d["assinado"])
            if d["assinado"]:
                quando = re.search(r"em (\d{2}/\d{2})", d["situacao"])
                por = re.search(r"por (.+)$", d["situacao"])
                enviado = not reg.get("em_caixa", True)
                estado = "pronto, assinado e enviado" if enviado else "pronto e assinado"
                linhas.append(f"✍️ <b>{h(tipo)} {estado}</b>")
                linhas.append(f"      {h(nome)}" + (f" · {quando.group(1)}" if quando else "")
                              + (f" · {h(nome_curto(por.group(1)))}" if por else ""))
                resumo = f"{tipo} {estado}: {nome}"
            else:
                sem_texto = "não disponível" in d["situacao"]
                linhas.append(f"📝 <b>{h(tipo)} em construção</b> · sem assinatura")
                linhas.append(f"      {h(nome)}" + (f" · {h(d['data'][:5])}" if d.get("data") else "")
                              + (" · <i>texto não veio na coleta: conferir no SEI</i>" if sem_texto else ""))
                resumo = f"{tipo} em construção (sem assinatura): {nome}"
            outros = internos[:-1]
            if outros:
                nomes = ", ".join(f"{tipo_documento(x['nome'])} ({'assinado' if x['assinado'] else 'sem assinatura'})"
                                  for x in reversed(outros[-3:]))
                linhas.append(f"📝 Também nesta passagem: {h(nomes)}" + (f" e mais {len(outros) - 3}" if len(outros) > 3 else ""))
        else:
            resumo = f"Só anexos incluídos ({len(anexos)})"
            linhas.append(f"📎 <b>Só anexos incluídos</b> pela {un()} ({len(anexos)}), sem despacho ou nota")
        if anexos and internos:
            linhas.append(f"📎 {plural(len(anexos), 'anexo incluído', 'anexos incluídos')} pela {un()}")
    if atende:
        icone = {"sim": "✅", "em parte": "⚠️", "não": "❌"}[atende]
        rot = {"sim": "Atende ao pedido", "em parte": "Atende em parte", "não": "Não atende ao pedido"}[atende]
        linhas.append(f"{icone} <b>{rot}</b>" + (f": {h(curto(obs, 150))}" if obs and atende != "sim" else ""))
        resumo += f" · {rot.lower()}"
        if atende == "sim" and principal_assinado and reg.get("em_caixa", True):
            linhas.append("▶️ Falta só encaminhar ou concluir")
        elif atende == "sim" and not principal_assinado and prod and reg.get("em_caixa", True):
            linhas.append("▶️ Falta assinar e encaminhar")
    return {"linhas": linhas, "resumo": resumo}


def valores_das_colunas(reg, a, origem_analise, chaves=None):
    """Os mesmos valores da aba Caixa, já calculados para hoje (sem fórmulas)."""
    atr = reg.get("atribuicao", {}) or {}
    autuacao = data_flex(reg.get("data_autuacao"))
    chegada = data_flex(reg.get("data_chegada"))
    atrib_desde = data_flex(atr.get("atribuido_desde"))
    d_tram, d_unid, d_atr = dias_ate_hoje(autuacao), dias_ate_hoje(chegada), dias_ate_hoje(atrib_desde)
    if d_tram is not None and d_tram <= DIAS_NOVO:
        situacao = f"Novo (autuado há {plural(d_tram, 'dia')})"
    elif d_unid is None:
        situacao = "Na unidade"
    elif d_unid <= DIAS_RECEM:
        situacao = f"Recém-chegado (há {plural(d_unid, 'dia')})"
    else:
        situacao = f"Há {d_unid} dias na unidade"
    if not reg.get("em_caixa", True):
        s = reg.get("saida") or {}
        situacao = f"Saiu da unidade: {s.get('acao', '')} por {s.get('usuario_nome') or s.get('usuario', '')} " \
                   f"em {s.get('data', '')}".strip()
    ref, pedido = texto(a.get("documento_pedido")), texto(a.get("pedido"))
    return {
        "Processo": reg.get("numero", ""),
        "Situação": situacao,
        "Andamento": reg.get("andamento_status", ""),
        "Classificação": texto(a.get("classificacao")),
        "Prioridade": prioridade_de(a, reg),
        "Origem": "\n".join(x for x in (reg.get("origem_orgao", ""),
                                        com_nome(reg.get("origem_unidade", ""), reg.get("origem_unidade_nome", "")))
                            if x),
        "Autuação": autuacao.strftime("%d/%m/%Y") if autuacao else "",
        "Dias de tramitação": "" if d_tram is None else str(d_tram),
        "Chegada na unidade": fmt_data(reg.get("data_chegada"), chegada),
        "Dias na unidade": "" if d_unid is None else str(d_unid),
        "Tempo na unidade": tempo_extenso(chegada, datetime.now()),
        "Enviado por (unidade)": com_nome(reg.get("remetente_unidade", ""), reg.get("remetente_unidade_nome", "")),
        "Enviado por (usuário)": (f"{reg['remetente_nome']} ({reg.get('remetente_usuario', '')})"
                                  if reg.get("remetente_nome") else reg.get("remetente_usuario", "")),
        "Atribuído a": atr.get("atribuido_a") or atr.get("situacao", "") or reg.get("atribuido_a", ""),
        "Atribuído por": atr.get("atribuido_por", ""),
        "Atribuído desde": fmt_data(atr.get("atribuido_desde"), atrib_desde),
        "Dias atribuído": "" if d_atr is None else str(d_atr),
        "Histórico de atribuição": "\n".join(x for x in (
            atr.get("situacao", "") if atr.get("atribuido_a") else "", atr.get("historico", "")) if x),
        "Pedido": f"{ref}: {pedido}" if ref and pedido else (ref or pedido),
        "Sugestão de resposta": sugestao_de_resposta(a),
        "Fundamentação": texto(a.get("fundamentacao")),
        "Competência": texto(a.get("competencia")),
        "Pendências": texto(a.get("pendencias")),
        "Confiança": texto(a.get("confianca")),
        "Documentos": descrever_documentos(reg.get("documentos", [])),
        "Observações": " ".join(x for x in (
            "Gerado na unidade." if reg.get("coluna") == "Gerados" else "",
            f"Atribuído a {reg['atribuido_a']}." if reg.get("atribuido_a") else "",
            reg.get("observacao", ""), reg.get("obs_datas", ""), origem_analise) if x),
        "Palavras-chave": ", ".join(chaves if chaves is not None else (a.get("palavras_chave") or [])),
        CHAVE_SITUACAO_UNIDADE: (situacao_gerest(reg, a) or {}).get("resumo", ""),
        "Competência da GEREST": ("Não — encaminhar a " + fora_da_competencia(a)) if fora_da_competencia(a) else
                                 ("Sim" if a and str(a.get("competencia_gerest", "")).lower().startswith("s") else
                                  ("Em parte" if a and "parte" in str(a.get("competencia_gerest", "")).lower() else "")),
    }


# ------------------------------------------------------------ visual
ICONE_PRIORIDADE = {"alta": "🔴", "média": "🟡", "media": "🟡", "baixa": "🟢"}   # só nos totais do painel
ICONE_FORA = "📤"                # cabeçalho/linha: só processo que a análise julga fora da competência da GEREST


def icone_fora(fora):
    return f"{ICONE_FORA} " if fora else ""
ORDEM_PRIORIDADE = {"alta": 0, "média": 1, "media": 1, "baixa": 2}
CLASSIFICACAO = {   # nome curto e ícone de cada classificação do CLAUDE.md
    "análise/aprovação de projeto": ("📐", "Análise de projeto"),
    "planilha orçamentária / composição de custos": ("📊", "Planilha"),   # análises antigas (saiu da lista na 10.10.8)
    "aditivo / reprogramação contratual": ("💰", "Aditivo / reprogramação"),
    "elaboração de estudo, projeto ou termo de referência": ("📝", "Elaboração de projeto / TR"),
    "diligência de órgão de controle": ("⚖️", "Diligência de controle"),
    "vistoria / laudo técnico": ("🔎", "Vistoria / laudo"),
    "manifestação técnica / informação": ("💬", "Manifestação técnica"),
    "não é competência da unidade (encaminhar)": ("📤", "Encaminhar"),
    "ciência / arquivamento": ("📋", "Ciência / arquivamento"),
    "outros": ("🗂️", "Outros"),
}


def h(t):
    """Escapa texto para o modo HTML do Telegram."""
    return html.escape(str(t or ""), quote=False)


def plural(n, um, varios=None):
    """plural(1, "processo") → "1 processo"; plural(3, "processo") → "3 processos"."""
    return f"{n} {um if n == 1 else (varios or um + 's')}"


MOTIVOS_ALTA = {
    "mp_prazo", "multa_diaria", "decisao_prazo", "controle_prazo",
    "cobranca", "licitacao_prazo", "prazo_proximo",
}
PRAZO_DIAS_UTEIS = 5
DIAS_SEMANA_CURTOS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _hoje_date(hoje=None):
    if hoje is None:
        return date.today()
    if isinstance(hoje, datetime):
        return hoje.date()
    if isinstance(hoje, str):
        return _parse_data_ext(hoje) or date.today()
    return hoje


def _dias_uteis_entre(hoje, prazo):
    """Dias úteis após hoje até prazo, usando sei_relatorio/sei_dom sem importar jasei."""
    import sei_relatorio
    return sei_relatorio.dias_uteis_entre(hoje, prazo)


def _prazo_eh_urgente(prazo, hoje):
    return prazo is not None and (prazo <= hoje or _dias_uteis_entre(hoje, prazo) <= PRAZO_DIAS_UTEIS)


def _motivo_prazo_urgente(prazo, hoje):
    if prazo < hoje:
        return f"prazo vencido há {plural((hoje - prazo).days, 'dia')}"
    if prazo == hoje:
        return "prazo vence hoje"
    du = _dias_uteis_entre(hoje, prazo)
    if du == 0:
        return f"prazo vence em {plural((prazo - hoje).days, 'dia')}"
    return f"prazo vence em {plural(du, 'dia útil', 'dias úteis')}"


def _dias_prioridade_media():
    if DIAS_PRIORIDADE_MEDIA != _DIAS_PRIORIDADE_MEDIA_PADRAO:
        return DIAS_PRIORIDADE_MEDIA
    nucleo = sys.modules.get("jasei.nucleo")
    return getattr(nucleo, "DIAS_PRIORIDADE_MEDIA", DIAS_PRIORIDADE_MEDIA) if nucleo else DIAS_PRIORIDADE_MEDIA


def _normalizar_prio(valor):
    p = texto(valor).split(" ")[0].lower()
    return "média" if p == "media" else p


def _extrair_dias(reg):
    if not isinstance(reg, dict):
        return None
    for chave in ("dias_na_unidade", "dias", "Dias na unidade", "_dias"):
        val = reg.get(chave)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
        if isinstance(val, str) and val.strip().isdigit():
            return int(val.strip())
    chegada = data_flex(reg.get("data_chegada"))
    if chegada:
        d = dias_ate_hoje(chegada)
        if d is not None and d >= 0:
            return d
    return None


def _parse_data_ext(valor):
    s = str(valor or "").strip()
    if not s or s.lower() == "null":
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            return None
    m = re.match(r"(\d{2}/\d{2}/\d{4})", s)
    if m:
        try:
            return datetime.strptime(m.group(1), "%d/%m/%Y").date()
        except ValueError:
            return None
    return None


def _parse_float_positivo(valor):
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None
    return v if v > 0 and v != float("inf") else None


def fmt_reais(valor):
    """Formata número em reais no padrão brasileiro (R$ 1.000,00)."""
    txt = f"{float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {txt}"


def multa_acumulada(prazo_externo, hoje=None):
    """Calcula multa diária acumulada a partir de prazo_externo, sem IO."""
    if not isinstance(prazo_externo, dict):
        return None
    valor_dia = _parse_float_positivo(prazo_externo.get("multa_diaria"))
    if valor_dia is None:
        return None
    desde = _parse_data_ext(prazo_externo.get("multa_desde"))
    if desde is None:
        prazo = _parse_data_ext(prazo_externo.get("prazo"))
        if prazo is not None:
            desde = prazo + timedelta(days=1)
    if desde is None:
        return None
    hoje = _hoje_date(hoje)
    dias = max(0, (hoje - desde).days)
    teto = _parse_float_positivo(prazo_externo.get("multa_teto"))
    bruto = dias * valor_dia
    if teto is not None:
        atingiu_teto = bruto >= teto
        total = min(bruto, teto)
    else:
        atingiu_teto = False
        total = bruto
    return {
        "valor_dia": round(valor_dia, 2),
        "desde": desde,
        "dias": dias,
        "total": round(total, 2),
        "teto": round(teto, 2) if teto is not None else None,
        "atingiu_teto": atingiu_teto,
    }


def _sujeito_externo(pe, padrao):
    orgao = texto((pe or {}).get("orgao"))
    if not orgao:
        return padrao
    low = orgao.lower()
    if "ministério público" in low or "ministerio publico" in low:
        if "federal" in low:
            return "MPF"
        if "trabalho" in low:
            return "MPT"
        return "MP"
    return curto(orgao, 55)


def _doc_externo(pe):
    doc = re.sub(r"\s*\((?:SEI\s*)?\d{5,12}\)", "", texto((pe or {}).get("documento"))).strip()
    return curto(doc, 50) if doc else ""


def _origem_prazo(pe):
    doc = _doc_externo(pe)
    sujeito = _sujeito_externo(pe, "") if texto((pe or {}).get("orgao")) else ""
    if doc and sujeito:
        low_doc = doc.lower()
        ja_no_doc = sujeito.lower() in low_doc or (
            sujeito == "MP" and ("ministério público" in low_doc or "ministerio publico" in low_doc)
        )
        if ja_no_doc:
            return doc
        if sujeito in ("MP", "MPF", "MPT", "Judiciário") or re.match(r"^(?:TC[A-Z]|MP)", sujeito):
            return f"{doc} do {sujeito}"
        return f"{doc} · {sujeito}"
    return doc or sujeito


def _motivo_externo(motivo, pe, hoje=None):
    pe = pe if isinstance(pe, dict) else {}
    doc = _doc_externo(pe)
    prazo = _parse_data_ext(pe.get("prazo"))
    doc_suf = f" ({doc})" if doc and not prazo else ""
    if motivo == "mp_prazo":
        sujeito = _sujeito_externo(pe, "MP")
        return f"{sujeito} pede resposta" + doc_suf
    if motivo == "controle_prazo":
        sujeito = _sujeito_externo(pe, "órgão de controle")
        return f"{sujeito} pede resposta" + doc_suf
    if motivo == "decisao_prazo":
        extra = "" if prazo else (doc or (_sujeito_externo(pe, "") if texto(pe.get("orgao")) else ""))
        return "decisão judicial com prazo" + (f" ({extra})" if extra else "")
    if motivo == "multa_diaria":
        orgao = _sujeito_externo(pe, "") if texto(pe.get("orgao")) else ""
        det = ", ".join(x for x in (orgao, doc if not prazo else "") if x)
        return f"multa diária ({det})" if det else "multa diária fixada"
    if motivo == "cobranca":
        sujeito = _sujeito_externo(pe, "") if texto(pe.get("orgao")) else ""
        if sujeito in ("MP", "MPF", "MPT"):
            return f"cobrança do {sujeito}" + doc_suf
        if sujeito:
            return f"cobrança ({sujeito})" + (f" · {doc}" if doc and not prazo else "")
        return f"cobrança ({doc})" if doc and not prazo else "cobrança / reiteração"
    if motivo == "licitacao_prazo":
        return "licitação com prazo" + doc_suf
    if motivo == "prazo_proximo":
        if prazo is not None:
            return _motivo_prazo_urgente(prazo, _hoje_date(hoje))
        return f"prazo próximo ({doc})" if doc else "prazo próximo"
    if motivo == "externo_sem_prazo":
        sujeito = _sujeito_externo(pe, "órgão externo")
        return f"{sujeito} sem prazo definido" + (f" ({doc})" if doc else "")
    return ""


_COBRANCA_ANTIGA = re.compile(r"\bcobran[çc]|\breitera(?:[çc][ãa]o|ndo|da|do|m|-se)?\b|\bnova(?:mente)? solicita", re.I)
_EXTERNO_ANTIGO = re.compile(r"minist[ée]rio p[úu]blico|promotoria|\bMP-?GO\b|judici|tribunal|\bvara\b|ju[ií]zo|"
                             r"\bTCM|\bTCE|\bTCU|controladoria|\bCGM\b|defensoria", re.I)


def prioridade_efetiva(a, reg=None, hoje=None):
    """Devolve (nivel, motivo_texto) conforme prioridade_motivo, prazo_externo e dias na unidade."""
    if not isinstance(a, dict) or not a:
        return "", ""
    motivo = texto(a.get("prioridade_motivo")).lower()
    pe = a.get("prazo_externo") if isinstance(a.get("prazo_externo"), dict) else {}
    ref_hoje = _hoje_date(hoje)
    if motivo in MOTIVOS_ALTA:
        return "alta", _motivo_externo(motivo, pe, hoje=ref_hoje)
    prazo = _parse_data_ext(pe.get("prazo"))
    if prazo is not None and _prazo_eh_urgente(prazo, ref_hoje):
        return "alta", _motivo_prazo_urgente(prazo, ref_hoje)
    if motivo == "externo_sem_prazo":
        return "média", _motivo_externo(motivo, pe, hoje=ref_hoje)
    dias = _extrair_dias(reg)
    gravada = _normalizar_prio(a.get("prioridade"))
    if motivo == "normal":
        if dias is not None:
            nivel = "média" if dias >= _dias_prioridade_media() else "baixa"
            return nivel, f"{plural(dias, 'dia')} na unidade"
        return gravada, ""
    if gravada == "alta":
        # 11/12/2026 (dono): análise antiga (sem prioridade_motivo, antes de 04/12) não fica "alta" às cegas — 62 % da
        # GEREST estava alta. Só a cobrança no pedido mantém alta; órgão externo sem prazo vira média; o resto, pelos dias.
        pedido = texto(a.get("pedido"))
        if _COBRANCA_ANTIGA.search(pedido):
            return "alta", "cobrança ou reiteração (análise anterior)"
        if texto(pe.get("orgao")) or _EXTERNO_ANTIGO.search(pedido):
            return "média", _motivo_externo("externo_sem_prazo", pe, hoje=ref_hoje)
    if dias is not None:
        nivel = "média" if dias >= _dias_prioridade_media() else "baixa"
        return nivel, f"{plural(dias, 'dia')} na unidade"
    return gravada, ("pela análise anterior" if gravada else "")


def prioridade_de(a, reg=None, hoje=None):
    return prioridade_efetiva(a, reg, hoje=hoje)[0]


def linha_prazo_cartao(a, hoje=None):
    """Linha HTML '📅 Prazo:' quando analise.json registra prazo_externo.prazo."""
    if not isinstance(a, dict):
        return ""
    pe = a.get("prazo_externo") if isinstance(a.get("prazo_externo"), dict) else None
    if not pe:
        return ""
    prazo = _parse_data_ext(pe.get("prazo"))
    if prazo is None:
        return ""
    ref_hoje = _hoje_date(hoje)
    sem = DIAS_SEMANA_CURTOS[prazo.weekday()]
    dm = prazo.strftime("%d/%m/%Y")
    origem = _origem_prazo(pe)
    origem_h = f" ({h(origem)})" if origem else ""
    if prazo < ref_hoje:
        atraso = (ref_hoje - prazo).days
        return f"📅 <b>Prazo:</b> {sem} {dm} · <b>venceu há {plural(atraso, 'dia')}</b>{origem_h}"
    if prazo == ref_hoje:
        return f"📅 <b>Prazo:</b> hoje, {sem} {dm}{origem_h}"
    du = _dias_uteis_entre(ref_hoje, prazo)
    if du > 0:
        return f"📅 <b>Prazo:</b> {sem} {dm} · vence em {plural(du, 'dia útil', 'dias úteis')}{origem_h}"
    corr = (prazo - ref_hoje).days
    return f"📅 <b>Prazo:</b> {sem} {dm} · vence em {plural(corr, 'dia')} (sem dia útil){origem_h}"


def linha_prioridade_cartao(a, reg, hoje=None):
    """Linhas HTML de prioridade, prazo e multa diária para o cartão do processo."""
    if not a:
        return []
    ref_hoje = _hoje_date(hoje)
    nivel, motivo = prioridade_efetiva(a, reg, hoje=ref_hoje)
    if not nivel:
        return []
    icone = ICONE_PRIORIDADE.get(nivel, "❔")
    linhas = [f"{icone} <b>Prioridade {h(nivel)}" + (f":</b> {h(motivo)}" if motivo else "</b>")]
    lp = linha_prazo_cartao(a, hoje=ref_hoje)
    if lp:
        linhas.append(lp)
    pe = a.get("prazo_externo") if isinstance(a.get("prazo_externo"), dict) else None
    multa = multa_acumulada(pe, hoje=ref_hoje)
    if multa:
        vd = fmt_reais(multa["valor_dia"])
        desde = multa["desde"].strftime("%d/%m/%Y")
        if multa["dias"] > 0:
            tot = fmt_reais(multa["total"])
            if multa["teto"] is not None:
                teto_txt = fmt_reais(multa["teto"]) + (" atingido" if multa["atingiu_teto"] else "")
                teto_str = f" (teto {h(teto_txt)})"
            else:
                teto_str = ""
            linhas.append(f"💸 <b>Multa diária:</b> {h(vd)} desde {desde} · <b>{h(tot)} até hoje</b>{teto_str}")
        else:
            teto_str = f" (teto {h(fmt_reais(multa['teto']))})" if multa["teto"] is not None else ""
            linhas.append(f"💸 Multa diária de {h(vd)} se não cumprir; corre a partir de {desde}{teto_str}")
    elif pe:
        vd_raw = _parse_float_positivo(pe.get("multa_diaria"))
        if vd_raw is not None:
            linhas.append(f"💸 Multa diária de {h(fmt_reais(vd_raw))}")
    return linhas


def classificacao_curta(c):
    icone, curto = CLASSIFICACAO.get((c or "").strip().lower(), ("🗂️", (c or "").strip()))
    return icone, curto


def nome_curto(nome):
    """'Gabriel de Sousa Meira (m1617192)' -> 'Gabriel Meira'."""
    nome = re.sub(r"\s*\(.*?\)\s*", " ", nome or "").strip()
    partes = [p for p in nome.split() if p.lower() not in ("de", "da", "do", "dos", "das", "e")]
    if len(partes) <= 2:
        return " ".join(partes) or (nome or "")
    return f"{partes[0]} {partes[-1]}"


def curto(t, n):
    """Corta no fim de uma frase até n caracteres; se não der, numa palavra, com '…'."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    if len(t) <= n:
        return t
    corte = max(t.rfind(". ", 0, n), t.rfind("; ", 0, n))
    if corte > n * 0.5:
        return t[:corte + 1].strip()
    return t[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def atalho(numero):
    """Comando clicável no Telegram: /p_25180000039803 abre o cartão do processo."""
    return f"/p_{so_digitos(numero)}"


def atribuido(v):
    a = v.get("Atribuído a", "")
    return "" if not a or "sem atribu" in a.lower() else nome_curto(a)


def situacao_curta(v, reg):
    if not reg.get("em_caixa", True):
        return "📤 " + v["Situação"]
    d = v["Dias na unidade"]
    chegada = (v["Chegada na unidade"] or "")[:5]
    if v["Situação"].startswith("Novo"):
        return f"🆕 Novo · chegou {chegada}" if chegada else "🆕 Novo"
    if v["Situação"].startswith("Recém"):
        return f"📥 Chegou há {d} dia{'s' if d != '1' else ''} ({chegada})"
    if d:
        return f"⏳ {d} dias na unidade · desde {chegada}"
    return "📥 Na unidade"


def _arquivo_estado_processo(numero):
    return estado_dir() / (re.sub(r"[^\w\-]+", "_", formatar_numero(numero), flags=re.UNICODE).strip("_")[:80] + ".json")


def estado_do_processo(numero):
    arq = _arquivo_estado_processo(numero)
    estado = ler_json(arq) if arq.exists() else {}
    return estado if isinstance(estado, dict) else {}


def _instante_lista(registro, dia, mtime_ns):
    # Nas coletas antigas uma lista reaproveitada conservava a data da leitura dos documentos.
    instante = str(registro.get("listado_em") or registro.get("coletado_em") or "")
    if instante >= dia:
        return instante
    gravado = datetime.fromtimestamp(mtime_ns / 1e9).isoformat(timespec="seconds")
    return gravado if gravado[:10] == dia else dia


def listagem_mais_nova(pasta, dados, estado):
    """Devolve os dados da listagem quando ela é posterior à coleta usada para o processo."""
    lista = _pasta_do_estado(estado, "pasta_lista", dados.get("numero"))
    if not lista or lista.resolve() == pasta.resolve():
        return {}
    arq_lista = lista / "dados.json"
    listados = ler_json(arq_lista)
    if (not isinstance(listados, dict) or listados.get("numero") != dados.get("numero")
            or listados.get("coluna") == "(informado)"):
        return {}
    try:
        mtime_lista = arq_lista.stat().st_mtime_ns
        mtime_coleta = (pasta / "dados.json").stat().st_mtime_ns
    except OSError:
        return {}
    instante_lista = _instante_lista(listados, lista.parent.name, mtime_lista)
    instante_coleta = _instante_lista(dados, pasta.parent.name, mtime_coleta)
    if (instante_lista, mtime_lista) <= (instante_coleta, mtime_coleta):
        return {}
    return {**listados, "coletado_em": instante_lista}


CAMPOS_DISTRIBUICAO = ("atribuicao_aplicada", "marcador_aplicado", "anotacao_aplicada", "juntada_aplicada")


def somente_registros_distribuicao(analise):
    return isinstance(analise, dict) and bool(analise) and analise.keys() <= set(CAMPOS_DISTRIBUICAO)


def tem_analise(pasta):
    if not pasta:
        return False
    a = ler_analise_publica(pasta / "analise.json")
    if not isinstance(a.get("pedido"), str) or not a["pedido"].strip():
        return False
    if a.get("unidade") and a["unidade"] != sei_unidades.ativa():
        return False
    reg = ler_json(pasta / "dados.json") if (pasta / "dados.json").exists() else {}
    if isinstance(reg, dict) and a.get("numero") and reg.get("numero"):
        if so_digitos(str(a["numero"])) != so_digitos(str(reg["numero"])):
            return False
    return isinstance(reg, dict) and not _anterior(pasta, a, reg)


def arquivo_distribuicao(numero):
    return sei_unidades.estado("_distribuicao") / _arquivo_estado_processo(numero).name


def preservar_distribuicao(arq, analise):
    """Reincorpora os registros do robô quando a IA publica uma análise nova."""
    registros = ler_json(arquivo_distribuicao(arq.parent.name))
    if registros:
        analise.update({campo: registros[campo] for campo in CAMPOS_DISTRIBUICAO if campo in registros})


def _matricula(responsavel):
    m = re.search(r"(?:^|\()(m\d+)\)?\s*$", (responsavel or "").strip(), re.I)
    return m.group(1).lower() if m else ""


def _alinhar_atribuicao(dados):
    """A listagem do SEI prevalece sobre a atribuição deduzida do histórico na coleta."""
    atr = dados.get("atribuicao") or {}
    bruto = dados.get("atribuido_a")
    if bruto is None or dados.get("coluna") == "(informado)":
        return
    atual = str(bruto).strip()
    anterior = atr.get("atribuido_a") or ""
    if atual and (atual == anterior or _matricula(atual) and _matricula(atual) == _matricula(anterior)):
        return
    if not atual and not anterior and str(atr.get("situacao", "")).startswith("Sem atribuição"):
        return
    dados["atribuicao"] = {"atribuido_a": atual, "situacao": "Atribuído" if atual else "Sem atribuição",
                           "historico": atr.get("historico", "")}


def com_distribuicao(dados):
    """Atos do robô já conferidos no SEI valem até a próxima leitura do campo."""
    numero = dados.get("numero")
    registros = ler_json(arquivo_distribuicao(numero)) if numero else {}
    if not isinstance(registros, dict) or not registros:
        return dados
    novo = dict(dados)
    for campo, chave in (("atribuido_a", "atribuicao_aplicada"), ("marcadores", "marcador_aplicado")):
        ato = registros.get(chave) or {}
        lido = dados.get("_origens", {}).get(campo, {}).get("em", dados.get("coletado_em") or "")
        if not ato.get("valor") or ato.get("em", "") < lido or campo == "marcadores" and dados.get(campo):
            continue
        novo[campo] = [ato["valor"]] if campo == "marcadores" else ato["valor"]
        if "_origens" in novo:
            novo["_origens"] = {**novo["_origens"], campo: {"fonte": "distribuicao", "em": ato.get("em", "")}}
    _alinhar_atribuicao(novo)
    return novo


def _carregar_pasta(recente):
    """Uma leitura para cartão, lista, filtros, painel e planilha. Nunca altera os arquivos."""
    dados = ler_json(recente / "dados.json")
    if not isinstance(dados, dict) or not dados.get("numero") or so_digitos(dados["numero"]) != so_digitos(recente.name):
        return None, {}, {}, ""
    numero = dados["numero"]
    estado = estado_do_processo(numero)
    pasta = _pasta_conteudo(recente, dados, estado)
    reg = dados if pasta == recente else ler_json(pasta / "dados.json")
    if not isinstance(reg, dict) or reg.get("numero") != numero:
        return None, {}, {}, ""
    if pasta != recente:
        estado = {**estado, "pasta_lista": str(recente)}
    lista = listagem_mais_nova(pasta, reg, estado)
    # Registros reaproveitados já trazem os dados da listagem na própria pasta, embora
    # coletado_em ainda seja a data dos documentos. Registre as duas origens separadamente.
    try:
        instante = _instante_lista(reg, pasta.parent.name, (pasta / "dados.json").stat().st_mtime_ns)
    except OSError:
        instante = reg.get("coletado_em") or ""
    fonte = {"fonte": "coleta", "dia": pasta.parent.name, "em": reg.get("coletado_em") or ""}
    origem_lista = {"fonte": "lista", "dia": pasta.parent.name, "em": instante}
    origens = {"documentos": fonte, "andamentos": fonte}
    campos = ("atribuido_a", "marcadores", "restrito", "anotacao", "nao_visualizado", "coluna",
              "tipo", "especificacao", "linha_lista", "em_caixa")
    for k in campos:
        if k in reg:
            origens[k] = origem_lista
    if lista:
        instante = lista["coletado_em"]
        origem_lista = {"fonte": "lista", "dia": Path(estado["pasta_lista"]).parent.name, "em": instante}
        for k in campos:
            if lista.get(k) is not None and (lista[k] or k not in ("tipo", "especificacao", "coluna")):
                reg[k] = lista[k]
                origens[k] = origem_lista
        if "andamentos" not in lista:
            reg["houve_andamento"] = False
            reg["_erro_lista"] = "Erro na coleta" in str(lista.get("observacao") or "")
    reg["_origens"] = origens
    reg["listado_em"] = instante
    if estado.get("em_caixa") is False:
        reg["em_caixa"] = False
        reg["saida"] = estado.get("saida") or reg.get("saida")
        origens["em_caixa"] = {"fonte": "estado", "em": (reg["saida"] or {}).get("data", "")}
    if reg.get("em_caixa", True) and not reg.get("nao_visualizado"):
        reg = com_distribuicao(reg)
    _alinhar_atribuicao(reg)
    chegada = data_flex(reg.get("data_chegada"))
    if chegada:
        reg["dias_na_unidade"] = max(0, dias_ate_hoje(chegada))
    a, origem = analise_de(pasta, reg)
    if a:
        reg["_origens"]["analise"] = {"fonte": origem or "analise", "em": a.get("analisado_em", "")}
    return pasta, reg, a, origem


def carregar(numero):
    """Última coleta do processo; se o estado/ diz que ele saiu, a saída prevalece."""
    recente = _ultimas_pastas([numero]).get(so_digitos(numero))
    return _carregar_pasta(recente) if recente else (None, {}, {}, "")


def registros_da_caixa(pastas):
    """As pastas de escrita permanecem as do estado. Para leitura, use o mesmo cartão da unidade."""
    recentes = _ultimas_pastas(p.name for p in pastas)
    for p in pastas:
        registro = _carregar_pasta(recentes.get(so_digitos(p.name), p))
        if registro[0] and registro[1].get("em_caixa", True):
            yield registro


def saida_corrigida(s):
    """Saídas gravadas antes de 2026-10-09.4: um número solto (6 a 9 dígitos) sem nome não era documento da
    árvore do processo (vinha de bloco, de outro processo ou de outra unidade). Vira "sem documento oficial"."""
    if s and re.fullmatch(r"\d{6,9}", (s.get("documento") or "").strip()):
        s = {**s, "documento": "", "documento_data": "", "sem_documento": True,
             "motivo": f"saída sem documento oficial da {un()} (tramitado sem despacho da unidade)"}
    return s


def linhas_da_saida(s, tam_motivo=280):
    """Bloco 🚪 do cartão: como, para onde, quando, quem, documento e motivo."""
    if not s:
        return ["📤 <b>Saiu da unidade</b>"]
    s = saida_corrigida(s)
    como = s.get("como") or s.get("acao", "") or "Saiu"
    destino = s.get("destino", "")
    quem = nome_curto(s.get("usuario_nome") or s.get("usuario") or "")
    linhas = [f"📤 <b>{h(como)}</b>" + (f" para <b>{h(destino)}</b>" if destino else "")]
    linhas.append("📅 " + (" · ".join(x for x in (h(s.get("data", "")), f"por {h(quem)}" if quem else "") if x)
                         or "data não identificada"))
    if s.get("documento"):
        linhas.append(f"📄 {h(s['documento'])}" + (f" · {h(s['documento_data'])}" if s.get("documento_data") else ""))
    if s.get("nota"):                       # ex.: "Processo dobrado, continuará sua tramitação pelo processo …"
        linhas.append(f"📝 Andamento: <i>{h(curto(s['nota'], tam_motivo))}</i>")
    if s.get("sem_documento"):
        linhas.append(f"⚠️ <i>Saída sem documento oficial da {un()} (tramitado sem despacho da unidade)</i>")
    elif s.get("motivo"):
        linhas.append(f"💬 <i>{h(curto(s['motivo'], tam_motivo))}</i>")
    for d in (s.get("depois_da_saida") or [])[:3]:
        linhas.append(f"📎 Já na {h(sigla(s.get('destino', '')))}: {h(d)} <i>(não é o motivo da saída)</i>")
    if s.get("justificada") is False:
        linhas.append("⚠️ Não consegui ver para onde o processo foi. Tento de novo na próxima atualização da caixa.")
    return linhas


# ------------------------------------------------------------ cartão de um processo
LINHA = "━━━━━━━━━━━━━━━━"


# ---------------------------------------------------------------- 📅 prazos e ➡️ próxima ação (2026-11-02.3)
PRAZO_ALERTA_DIAS = 5                          # "vencendo": faltam até 5 dias


def ler_prazos():
    return ler_json((estado_dir() / "_prazos.json")) or {}


def prazo_de(numero, prazos=None):
    p = (ler_prazos() if prazos is None else prazos).get(so_digitos(numero))
    try:
        return dict(p, _data=date.fromisoformat(p["data"])) if p else None
    except (KeyError, ValueError, TypeError):
        return None


def prazo_txt(p, hoje=None):
    """'📅 Prazo vencido há 2 d (10/11)' · '📅 Prazo hoje' · '📅 Prazo em 3 d (12/11)'."""
    falta = (p["_data"] - (hoje or date.today())).days
    dm = p["_data"].strftime("%d/%m")
    quando = (f"vencido há {-falta} d ({dm})" if falta < 0 else "hoje" if falta == 0 else
              "amanhã" if falta == 1 else f"em {falta} d ({dm})")
    icone = "⚠️" if falta <= PRAZO_ALERTA_DIAS else "📅"
    return f"{icone} Prazo {quando}" + (f" · {p['motivo']}" if p.get("motivo") else "")


def prazo_urgente(p, hoje=None):
    return bool(p) and (p["_data"] - (hoje or date.today())).days <= PRAZO_ALERTA_DIAS


def assinatura_pendente(reg):
    """Nome do documento da unidade (despacho, nota…) desta passagem que está sem assinatura, ou ''."""
    prod = reg.get("producao_unidade") or {}
    internos = [x for x in prod.get("atual", []) if not x.get("cancelado") and INTERNO.match(x["nome"].strip())]
    if internos and not internos[-1].get("assinado"):
        return re.sub(r"\s+", " ", internos[-1]["nome"]).strip()
    return ""


def proxima_acao(reg, a, prazo=None):
    """Uma linha só com o que fazer agora, pela ordem do que mais trava o processo. '' = nada a sugerir."""
    if not reg.get("em_caixa", True) or reg.get("passou_pela_unidade", True) is False:
        return ""
    if reg.get("nao_visualizado") and not reg.get("andamentos"):
        return "abrir no SEI (não visualizado): só leio o processo depois disso"
    fora = fora_da_competencia(a) if a else ""
    if fora:
        return f"encaminhar a {fora} (fora da competência)"
    assinar = assinatura_pendente(reg)
    if assinar:
        return f"assinar {assinar} e encaminhar"
    prod = reg.get("producao_unidade") or {}
    internos = [x for x in prod.get("atual", []) if not x.get("cancelado") and INTERNO.match(x["nome"].strip())]
    if internos and atende_de(a) == "sim":
        return f"encaminhar ou concluir ({tipo_documento(internos[-1]['nome'])} assinado)"
    if not a:
        return "analisar o processo"
    sug = re.split(r"(?<=[.;])\s", sugestao_de_resposta(a), maxsplit=1)[0].strip()
    if ACAO_NA_FRASE.match(sug):                 # a frase já é uma ação ("Despacho à DIRP…", "Conferir…")
        return curto(sug, 160)
    destino = re.split(r"\s*[(;]", texto(a.get("destino_sugerido")))[0].strip()
    return f"responder e encaminhar a {destino}" if destino else ""


# começo de frase que já é uma ação: verbo no infinitivo/imperativo ou tipo de documento a produzir
ACAO_NA_FRASE = re.compile(
    r"(nenhuma ação|despacho|nota técnica|of[íi]cio|memorando|parecer|relat[óo]rio|informação|comunicação interna|"
    r"notifica|termo|(?:tramit|encaminh|respond|elabor|solicit|conferir|confira|aguard|arquiv|devolv|conclu|"
    r"notific|cobr|reiter|assin|produz|emit|remet|envi|anex|junt|agend|vistori|retorn|pedir|peça|redig|"
    r"providenci|analis|verific|consult|inform|orient|indefer|defer|aprov|registr)\w*)\b", re.I)


# ---------------------------------------------------------------- 🗂️ etapa interna e responsável (2026-11-02.4)
# Controle gerencial da unidade: não substitui o andamento oficial do SEI. estado/_gestao.json:
# {dígitos: {"etapa", "etapa_desde", "responsavel", "resp_desde", "historico": [{campo, de, para, por, em, obs}]}}
ETAPAS = {"novo": "🆕 Novo", "triagem": "🔎 Em triagem", "docs": "📎 Aguardando documentos",
          "analise": "🧠 Em análise técnica", "assinatura": "✍️ Aguardando assinatura",
          "chefia": "👤 Aguardando decisão da chefia", "outra": "📍 Aguardando outra unidade",
          "concluido": "✅ Concluído", "arquivado": "📋 Arquivado"}
ETAPAS_TERCEIROS = {"docs", "outra"}            # o relógio corre fora da unidade
ETAPAS_FINAIS = {"concluido", "arquivado"}


def ler_gestao():
    return ler_json((estado_dir() / "_gestao.json")) or {}


def etapa_automatica(reg, a):
    """Etapa deduzida da coleta quando ninguém definiu uma."""
    if reg.get("nao_visualizado") and not reg.get("andamentos"):
        return "novo"
    if assinatura_pendente(reg):
        return "assinatura"
    return "analise" if a else "triagem"


def gestao_de(numero, reg, a, gestao=None):
    """{"etapa", "auto", "desde" (datetime|None), "responsavel", "historico"} do processo."""
    g = (ler_gestao() if gestao is None else gestao).get(so_digitos(numero), {})
    etapa = g.get("etapa") if g.get("etapa") in ETAPAS else ""
    try:
        desde = datetime.fromisoformat(g["etapa_desde"]) if etapa and g.get("etapa_desde") else None
    except ValueError:
        desde = None
    return {"etapa": etapa or etapa_automatica(reg, a), "auto": not etapa, "desde": desde,
            "responsavel": g.get("responsavel", ""), "historico": g.get("historico", [])}


def dias_desde(dt, agora=None):
    return max(0, ((agora or datetime.now()) - dt).days) if dt else None


def linha_gestao(gs):
    dias = dias_desde(gs["desde"])
    return (f"📋 Etapa: {ETAPAS[gs['etapa']].split(' ', 1)[1]}" + (" <i>(automática)</i>" if gs["auto"] else "")
            + (f"\n⏳ Nessa etapa há {plural(dias, 'dia')}" if dias is not None else "")
            + (f"\n🧑‍💼 Responsável interno: <b>{h(gs['responsavel'])}</b>" if gs["responsavel"] else ""))


def duracoes_por_etapa(historico, agora=None):
    """[(etapa, dias)] das passagens já encerradas, pelo histórico de trocas de etapa."""
    trocas = [x for x in historico if x.get("campo") == "etapa"]
    saida = []
    for ant, prox in zip(trocas, trocas[1:]):
        try:
            d = (datetime.fromisoformat(prox["em"]) - datetime.fromisoformat(ant["em"])).total_seconds() / 86400
        except (KeyError, ValueError):
            continue
        if ant.get("para") in ETAPAS:
            saida.append((ant["para"], d))
    return saida


# 2026-11-26.6 (modelo do dono, caixa da GEREST): cada processo em bloco, uma informação por linha, e um divisor entre
# processos. 1ª linha: número em negrito que abre o cartão; 2ª: ícone + classificação - início da especificação;
# 3ª: o nome do empreendimento/assunto em negrito.
DIVISOR = "┈┈┈┈┈┈┈┈┈┈┈┈"
ENTRE_ITENS = f"\n\n{DIVISOR}\n\n"


def numero_clicavel(numero):
    """04/12/2026 (dono): só o número, que abre o cartão: link t.me/<robô>?start=p_… (o robô apaga o "/start p_…" que
    o toque deixa no chat). Sem o nome do robô (testes, scripts), o número só copia ao tocar."""
    nucleo = sys.modules.get("jasei.nucleo")
    bot = getattr(nucleo, "BOT_NOME", "") if nucleo else ""
    if bot and so_digitos(numero):
        return f'<a href="https://t.me/{bot}?start=p_{so_digitos(numero)}"><b>{h(numero)}</b></a>'
    return f"<code>{h(numero)}</code>"


_VERBO_PEDIDO = (r"(?:quer|querem|pede|pedem|pediu|pediram|solicita|solicitam|solicitou|solicitaram|requer|requerem|"
                 r"requereu|pretende|informa|informou|encaminha|encaminhou|encaminharam|cobra|cobrou|reitera|reiterou|"
                 r"comunica|comunicou|apresenta|apresentou|questiona|questionou|devolve|devolveu|aguarda|precisa|deseja|"
                 r"reclama|reclamou|denuncia|denunciou|notifica|notificou|requisita|requisitou|protocol[ao]u?|envia|"
                 r"enviou|remete|remeteu|manda|mandou|indica|indicou|propõe|propôs|alega|alegou|relata|relatou|recomenda|"
                 r"recomendou|determina|determinou|intima|intimou|move|moveu|recebeu|abriu|analisou|acompanha)")
_ROTULO_PEDIDO = r"(?:Interessad[oa]s?|Origem|Pedido original|Solicitante|Requerente)\s*:\s*"
# 2º formato ("…: A <quem> solicita…"): só vale se o sujeito parecer quem pede (órgão, empresa, pessoa com cargo)
_PARECE_QUEM = re.compile(r"\b[A-Z]{2,}\b|Secretari|Ger[êe]ncia|Diretoria|Superintend|Prefeit|C[âa]mara|Minist[ée]rio|"
                          r"Promotoria|Procuradoria|Tribunal|Ag[êe]ncia|Companhia|Empresa|Construtora|Ltda|S/?A\b|"
                          r"Vereador|Ver\.|Deputad|Escola|CMEI|Conselho|Comiss[ãa]o|Gabinete|Assessoria|Advocacia|"
                          r"Controladoria|Defensoria|Associa[çc][ãa]o|Morador|Requerente|Interessad|Fiscal|Engenheir|Arquitet")
_ADJUNTO = re.compile(r"^(?:em\s+\d|por meio|por\s|com base|conforme|no\s|na\s|nos\s|nas\s|pelo\s|pela\s|após|apos|"
                      r"desde|ap[óo]s)", re.I)


def solicitante_do_pedido(pedido):
    """Quem pediu, tirado do campo "pedido" da análise ("Interessado: <quem> quer…", "Pedido original: a <quem>
    pediu…", "…: A <quem> solicita…"). Devolve "" quando não dá para saber (fica a especificação)."""
    t = re.sub(r"\s+", " ", str(pedido or "")).strip()[:500]
    m = re.search(r"[Cc]riad[oa] pel[ao] própri([ao]) ([^,.;()]+?)(?:\s+em\s|\s+para\s|[,.;(]|$)", t[:200])
    if m:
        return f"Própri{m.group(1)} {m.group(2).strip()}"
    m = re.search(rf"{_ROTULO_PEDIDO}(.+?)\s+{_VERBO_PEDIDO}\b", t)
    segundo = False
    if not m:
        m = re.search(rf"^[^:]{{0,200}}:\s*(?:A|O|As|Os)\s+(.+?)\s+{_VERBO_PEDIDO}\b", t)
        segundo = True
    if not m:
        return ""
    quem = re.split(r"\.\s+(?=[A-ZÀ-Ú])", m.group(1))[0]          # não atravessa frase ("SEDUC/GO. O ofício…")
    quem = re.sub(r"^em\s+\d{1,2}/\d{1,2}/\d{2,4},?\s*", "", quem, flags=re.I)
    quem = re.sub(r"\([^)]*\)", lambda x: x.group(0).replace(", ", "\x00"), quem)   # vírgula entre parênteses fica
    partes = [x.strip().replace("\x00", ", ") for x in quem.split(", ") if x.strip()]
    partes = [x for x in partes if not _ADJUNTO.match(x)]          # "Em 10/11/2026, a SEDUC…" → "a SEDUC"
    quem = partes[0] if partes else ""
    if quem.count("(") > quem.count(")"):                          # verbo dentro de parênteses: "(que cobra…"
        quem = quem.split("(")[0]
    quem = re.sub(r"\s*\([^)]*\d[^)]*\)\s*$", "", quem)              # "(Despacho 40/2026)" no fim sai
    quem = re.sub(r"^(?:a|o|as|os)\s+", "", quem.strip(" ,;:"), flags=re.I).strip()
    quem = re.sub(r"^(?:Memorando|Despacho|Of[íi]cio|Informe|Requerimento(?: Legislativo)?)\s+(?:n[º°.]\s*)?[\d./-]+"
                  r"\s*(?:\(\d+\))?\s*(?:d[aoe]s?\s+)?", "", quem, flags=re.I).strip()   # "Memorando 26/2026 da DIRPPO"
    if (not quem or len(quem) > 140 or (segundo and not _PARECE_QUEM.search(quem))
            or re.match(r"(?:processo|despacho|documento|pedido|coleta|of[íi]cio|memorando|contrato|obra|objeto)\b",
                        quem, re.I)):
        return ""
    return quem[:1].upper() + quem[1:]


def pedido_do_processo(numero, analise=None):
    if isinstance(analise, dict) and analise.get("pedido"):
        return analise["pedido"]
    try:
        pasta = achar_pasta(numero)
        return (analise_de(pasta, ler_json(pasta / "dados.json"))[0] or {}).get("pedido", "") if pasta else ""
    except Exception:
        return ""


LINHA_UNICA = 42                # caracteres que cabem numa linha do Telegram no celular (aprox.)
# 2026-11-26.7 (dono): termo longo abreviado sem perder o sentido, para caber na linha. Só nomes de órgão e termos
# administrativos de abreviação consagrada; nada que seja também nome próprio (Jardim, Quadra) ou ambíguo (Res., Dir.).
ABREVIACOES = [
    (r"\bCentro Municipal de Educa[çc][ãa]o Infantil\b", "CMEI"), (r"\bEscola Municipal\b", "E.M."),
    (r"\bSecretaria Municipal\b", "Sec. Mun."), (r"\bSecretaria\b", "Sec."), (r"\bGer[êe]ncia\b", "Ger."),
    (r"\bSuperintend[êe]ncia\b", "Superint."), (r"\bDepartamento\b", "Depto."), (r"\bPrefeitura\b", "Pref."),
    (r"\bExtraordin[áa]ria\b", "Extraord."), (r"\bInfraestrutura\b", "Infraestr."),
    (r"\bEmpreendimentos\b", "Empreend."), (r"\bImobili[áa]ri[oa]s?\b", "Imob."), (r"\bIncorporadora\b", "Incorp."),
    (r"\bLicenciamento\b", "Licenc."), (r"\bLoteamento\b", "Lot."), (r"\bAvenida\b", "Av."),
    (r"\bCondom[íi]nio\b", "Cond."), (r"\bMunicipal\b", "Mun."), (r"\bAdministra[çc][ãa]o\b", "Adm."),
    (r"\bDesenvolvimento\b", "Desenv."), (r"\bManuten[çc][ãa]o\b", "Manut."), (r"\bAcompanhamento\b", "Acomp."),
]
ANDAMENTO_CURTO = [(r"^Processo recebido na unidade", "Recebido na unidade"),
                   (r"^Processo remetido pela unidade", "Remetido por"),
                   (r"^Processo atribu[íi]do para(?: [ao])?", "Atribuído a")]
SIGLA_NAO_ORGAO = {"LTDA", "ME", "EPP", "SPE", "SA", "S/A", "EIRELI", "ART", "RRT", "TRT", "CREA", "CAU", "OAB", "CPF",
                   "CNPJ", "GO", "DF", "SP", "MG", "BR"}


def abreviar(t, limite=LINHA_UNICA, sigla=False):
    """Abrevia termos longos só quando a linha passa do limite, termo a termo, até caber. Mantém a caixa do texto
    (CAIXA ALTA continua alta). sigla=True (nome de órgão): se ainda ficar muito maior que a linha, só a sigla."""
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    for padrao, troca in ABREVIACOES:
        if len(t) <= limite:
            break
        t = re.sub(padrao, lambda m: troca.upper() if m.group(0).isupper() else troca, t, flags=re.I)
    m = re.search(r"\(([A-Z][A-Z0-9/-]{2,14})\)\s*$", t)
    if sigla and len(t) > limite + 12 and m and m.group(1).upper() not in SIGLA_NAO_ORGAO:
        t = m.group(1)                        # "Sec. Extraord. de … (SERFUN)" → "SERFUN"
    return t


def repete_quem(quem, espec):
    """A especificação é só o nome de quem pediu (às vezes com telefone)? Sobra nada além de números e sinais."""
    q, e = sem_acento_txt(quem), sem_acento_txt(espec or "")
    return bool(q) and q in e and len(re.sub(r"[\W\d_]+", "", e.replace(q, ""))) < 4


def eh_projeto(classe):
    return (classe or "").strip().lower().startswith("análise/aprovação de projeto")


def bloco_id(numero, classe="", espec="", pedido="", espacado=False):
    """As 3 linhas de identificação do processo (só as que existem). 3ª linha em negrito (2026-11-26.6, dono): na
    análise de projeto, o empreendimento (fim da especificação); nos outros pedidos, quem pediu (🙋 secretaria,
    órgão ou pessoa de fora), tirado do pedido da análise; sem isso, o fim da especificação."""
    icone, classe_curta = classificacao_curta(classe) if classe else ("🗂️", "")
    quem = "" if eh_projeto(classe) else solicitante_do_pedido(pedido)
    linhas = [numero_clicavel(numero), ""]          # 04/12/2026 (dono): número, linha em branco, o resto
    if quem:
        espec_txt = "" if repete_quem(quem, espec) else curto(abreviar(espec), 90)   # só o nome (+telefone): sai
        if espacado:                               # cartão (modelo do dono): classificação e especificação separadas
            linhas += [f"{icone} {h(classe_curta)}"] if classe_curta else []
            linhas += [h(espec_txt)] if espec_txt else []
        else:
            meio = " - ".join(x for x in (classe_curta, espec_txt) if x)
            linhas += [f"{icone} {h(meio)}"] if meio else []
        linhas.append(f"🙋 <b>{h(curto(abreviar(quem, sigla=True), 110))}</b>")
        return "\n".join(linhas)
    prefixo, _, nome = (espec or "").partition(" - ")
    if not nome:                                   # especificação sem " - ": vira o nome em negrito
        prefixo, nome = "", prefixo
    meio = abreviar(" - ".join(x.strip() for x in (classe_curta, prefixo) if x and x.strip()))
    if meio:
        linhas.append(f"{icone} {h(meio)}")
    if nome.strip():
        linhas.append(f"<b>{h(curto(nome.strip(), 110))}</b>")      # nome do empreendimento: sem abreviar
    return "\n".join(linhas).rstrip("\n")


def identificacao_processo(numero, *, dados=None, analise=None, com_origem=False, espacado=False):
    from sei_relatorio import campos_assunto_processo

    campos = campos_assunto_processo(numero, dados=dados, analise=analise)
    classe, espec, origem = campos if campos else ("", "", "")
    return (bloco_id(numero, classe, espec, pedido_do_processo(numero, analise), espacado=espacado)
            + (f"\n<i>{h(origem)}</i>" if com_origem and origem else ""))


def limitar_itens(titulo, itens, limite=3800, maximo=None, separador="\n"):
    """separador=ENTRE_ITENS quando cada item é um bloco de processo (2026-11-26.6)."""
    """Fecha a lista em um item inteiro e avisa quantos ficaram de fora."""
    linhas = [titulo] if titulo else []
    tamanho = len(titulo)
    for i, item in enumerate(itens):
        if (maximo is not None and i >= maximo) or tamanho + len(separador) + len(item) > limite - 45:
            mais = f"<i>… e mais {len(itens) - i}</i>"
            if separador != "\n" and len(linhas) > (1 if titulo else 0):
                linhas[-1] += f"\n\n{mais}"          # o "e mais" fica abaixo do último bloco, sem divisor
            else:
                linhas.append(mais)
            break
        linhas.append(item)
        tamanho += len(separador) + len(item)
    if separador == "\n" or not linhas:
        return "\n".join(linhas)
    corpo = linhas[1:] if titulo else linhas
    return (f"{titulo}\n\n" if titulo else "") + separador.join(corpo)


def _pista_visivel(it, pode_ver):
    if pode_ver is None:
        return True
    textos = [str(it.get("caminho") or "")] + [str(t) for t in (it.get("termos") or ())]
    return not any(not pode_ver(num) for t in textos for num in NUMERO_SEI.findall(t))


def linhas_servidor(pasta, maximo=3, *, pode_ver=None):
    """📂 pistas relevantes do servidor de arquivos (servidor_arquivos.json, gravado na coleta por sei_servidor.py).
    18/12/2026 (dono): só aparece quando há pista relevante ao processo; o caminho em <code> copia com um toque."""
    try:
        itens = ler_json(pasta / "servidor_arquivos.json").get("itens") or []
    except (OSError, ValueError, AttributeError):
        itens = []
    vistos = {it.get("caminho") for it in itens if isinstance(it, dict)}
    itens = itens + [it for it in pistas_cruzadas(pasta.name) if it["caminho"] not in vistos]
    if not itens:
        return ""
    from sei_servidor import relevante
    # 2026-12-22 (auditoria): descarta pista que revele número/assunto de processo restrito.
    itens = [it for it in itens
             if isinstance(it, dict) and relevante(it.get("termos") or ()) and _pista_visivel(it, pode_ver)]
    if not itens:
        return ""
    linhas = ["<blockquote expandable>📂 <b>No servidor</b> <i>(pistas pelo nome das pastas; confira antes de usar)</i>"]
    for it in itens[:maximo]:
        caminho = str(it.get("caminho", ""))
        nome = caminho.rstrip("\\").rsplit("\\", 1)[-1]
        extra = ", ".join(x for x in (str(it.get("modificado", ""))[:4],
                                      f"{it['arquivos']} arquivos" if it.get("arquivos") else "") if x)
        linhas.append(f"• <b>{h(it.get('unidade', ''))}</b> · {h(curto(nome, 70))}" + (f" ({h(extra)})" if extra else "")
                      + f"\n<code>{h(caminho)}</code>")
    if len(itens) > maximo:
        linhas.append(f"• … e mais {len(itens) - maximo}")
    return "\n".join(linhas) + "</blockquote>"


def cartao_processo(numero, limite=LIMITE_TELEGRAM, *, pode_ver=None, mostrar_modelo=True):
    """Cartão curto. Devolve dict: texto (HTML), achou, digitos, tem_analise, passou."""
    pasta, reg, a, origem = carregar(numero)
    if not pasta:
        return {"achou": False, "digitos": so_digitos(numero), "tem_analise": False, "passou": None,
                "texto": f"🔎 Ainda não li este processo no SEI.\n{identificacao_processo(formatar_numero(numero))}\n"
                         f"Ele não esteve na caixa da {un()} desde que comecei a ler a caixa. Toque em "
                         "<b>Procurar no SEI</b> para ver se ele passou pela unidade."}
    chaves = chaves_da_pasta(pasta, a)
    v = valores_das_colunas(reg, a, origem, chaves)
    passou = reg.get("passou_pela_unidade", True)
    # cabeçalho: quem é, onde está, com quem
    fora_comp = fora_da_competencia(a) if passou is not False else None
    saiu = not reg.get("em_caixa", True)
    linhas = [identificacao_processo(v["Processo"], dados=reg, analise=a, com_origem=True, espacado=True)]
    from sei_historia import pedidos_arquivos, avisos_arquivos
    pedidos = pedidos_arquivos(a, pode_ver)
    if pedidos:
        linhas.append(avisos_arquivos(pedidos))
    if saiu and passou is not False:
        linhas.insert(0, "📤 <b>Saída da unidade</b>")
    if not a and passou is not False and not saiu:
        linhas.append("<i>Sem análise</i>")
    if fora_comp:
        linhas.append(f"📤 <b>Fora da competência da {un()}</b> · encaminhar a <b>{h(fora_comp)}</b>")
    if passou is False:
        linhas += ["", f"⚠️ <b>Este processo não passou pela {un()}</b> (nenhum andamento da unidade no histórico)."]
        if reg.get("unidade_atual"):
            linhas.append(f"📍 Está em <b>{h(reg['unidade_atual'])}</b>"
                          + (f" desde {h(reg.get('unidade_atual_desde', '')[:10])}" if reg.get("unidade_atual_desde") else ""))
        if reg.get("tipo"):
            linhas.append(f"🗂️ {h(reg['tipo'])}")
    elif saiu:
        saida = saida_corrigida(reg.get("saida") or {})
        tramite = tramite_do_processo(reg, a, ler_json(pasta / "revisao.json"))
        detalhes = linhas_do_tramite(tramite) + linhas_da_saida(saida)
        data = saida.get("data") or ""
        try:
            quando = datetime.fromisoformat(data)
        except ValueError:
            quando = data_flex(data)
        data = (quando.strftime(" em %d/%m às %H:%M") if re.search(r"\d{2}:\d{2}", data)
                else quando.strftime(" em %d/%m")) if quando else ""
        if not saida.get("justificada", True):
            linhas.append("⚠️ Confira a saída no SEI.")
        elif "conclu" in (saida.get("como") or "").lower():
            linhas.append(f"Concluído na {h(un())}{data}")
        elif saida.get("destino"):
            linhas.append(f"Enviado para <b>{h(saida['destino'])}</b>{data}")
        if saida.get("motivo"):
            linhas.append(f"Motivo registrado · {h(curto(saida['motivo'], 250))}")
        if detalhes:
            linhas.append(limitar_itens("<blockquote expandable><b>Tramitação e documentos</b>",
                                        detalhes, 1300) + "</blockquote>")
    else:
        # 2026-11-12.7 (cartão mais leve): em grupos. Primeiro o que importa agora (próxima ação, há quanto tempo e
        # com quem, etapa, prazo); a tramitação, as palavras-chave e os avisos de documentos ficam recolhidos em
        # "Tramitação e detalhes" (um toque abre).
        detalhes = linhas_do_tramite(tramite_do_processo(reg, a))
        p = prazo_de(numero)
        prox = proxima_acao(reg, a, p)
        linhas.append("")
        if prox:
            linhas.append(f"▶️ <b>Próxima ação:</b> {h(prox)}")
        quem = atribuido(v)
        linhas.append(situacao_curta(v, reg))       # 2026-11-26.6: uma informação por linha
        if not (reg.get("nao_visualizado") and not reg.get("andamentos")):   # não recebido: sem atribuição
            linhas.append(f"👤 Atribuído a {h(quem)}" + (f" há {plural(int(v['Dias atribuído']), 'dia')}" if v['Dias atribuído'] else "")
                          if quem else "👤 Sem atribuição")
        linhas.append(linha_gestao(gestao_de(numero, reg, a)))
        if p:
            linhas.append(h(prazo_txt(p)))
        fase = (a or {}).get("fase_licitacao") if isinstance(a, dict) else None
        if isinstance(fase, dict) and fase.get("fase"):          # GERCON: fase do certame (análise)
            linhas.append(f"⚖️ <b>Licitação:</b> {h(fase['fase'])}"
                          + (f" · {h(fase['detalhe'])}" if fase.get("detalhe") else "")
                          + (f" · prazo: {h(fase['prazo'])}" if fase.get("prazo") else "")
                          + (f"\n📝 Refazer: {h(', '.join(map(str, fase['pecas_a_revisar'][:6])))}"
                             if isinstance(fase.get("pecas_a_revisar"), list) and fase["pecas_a_revisar"] else ""))
    if reg.get("houve_andamento") and passou is not False:
        ands = reg.get("andamentos") or []
        breve = andamento_breve(ands[0]) if ands and isinstance(ands[0], dict) else ""
        linhas.append("📋 <b>Novo andamento</b>" + (f": <i>{h(breve)}</i>" if breve else " desde a última leitura no SEI"))
    docs_ = reg.get("documentos", [])
    dwg, pranchas = contar_desenhos(reg)
    sem_acesso = sum(1 for d in docs_ if d.get("tipo") in ("sem_acesso", "nao_abriu"))
    if reg.get("acesso_restrito") or (docs_ and sem_acesso == len(docs_)):
        linhas.append(f"🔒 <b>Acesso restrito ou sigiloso</b>: {sem_acesso} de {len(docs_)} documentos sem acesso "
                      "para a unidade · análise pelo histórico e pelos títulos")
        sem_acesso = 0
    secundarias = linhas if passou is False or saiu else detalhes   # na caixa: no bloco recolhido
    if chaves:
        secundarias.append("📌 " + h(" · ".join(chaves[:5])) + (" …" if len(chaves) > 5 else ""))
    if dwg or pranchas:
        secundarias.append("📐 <b>Desenhos:</b> " + " · ".join(x for x in (f"{dwg} DWG/DXF" if dwg else "",
                                                                         f"{pranchas} em PDF" if pranchas else "") if x)
                           + " · toque em 📐 Desenhos para baixar")
    if sem_acesso:
        secundarias.append(f"🔒 {plural(sem_acesso, 'documento')} sem acesso (de outra unidade, sem assinatura ou restritos)")
    if secundarias is not linhas and detalhes:
        linhas += ["", "<blockquote expandable>🧭 <b>Tramitação e detalhes</b>\n\n" + "\n".join(detalhes) + "</blockquote>"]

    if passou is False and not a:
        linhas += ["", "🧠 <i>Ainda sem análise. Toque em Analisar para um resumo do processo.</i>"]
    elif reg.get("nao_visualizado") and not reg.get("andamentos"):
        linhas += ["", LINHA, "🆕 <b>Não visualizado no SEI.</b> Sozinho eu não abro processos em vermelho: abrir "
                              "registra o recebimento no SEI. Toque em <b>👁️ Visualizar e analisar</b> para eu abrir, "
                              "ler e analisar agora."]
    else:
        linhas += ["", LINHA, ""]
        if a:
            prof = profundidade_de(a)
            economica = a.get("economica") and prof == "completa"
            selo = ROTULO_PROFUNDIDADE.get(prof, "")   # 24/12/2026 (dono): só dois nomes, geral e detalhada
            baixa = texto(a.get("confianca")).lower().startswith("baixa")
            aviso_no_fim = baixa and (a.get("_anterior") or not selo)
            if a.get("_anterior"):
                linhas.append(f"🔄 <b>Há novidades ainda não analisadas</b> · abaixo, a análise anterior ({selo})")
            elif prof == "triagem":               # resumo antigo, de antes de toda chegada receber a análise geral
                linhas.append("⏳ <b>Análise geral pendente</b> · abaixo, só um resumo do pedido")
            elif selo:                            # o tipo de análise feita, com a data
                icone, _, tipo = selo.replace("análise ", "").partition(" ")
                quando = re.match(r"\d{4}-(\d{2})-(\d{2})", texto(a.get("analisado_em")))
                motor, modelo = texto(a.get("motor")), texto(a.get("modelo"))
                if mostrar_modelo and (motor or modelo):
                    try:                          # o rótulo carrega o robô (telegram.json); o CLI sem ele mostra o modelo cru
                        from jasei import contas_claude as CC
                        modelo = CC.rotulo_ia(motor, modelo, exibicao=texto(a.get("modelo_exibicao")))
                    except (Exception, SystemExit):
                        pass
                # 2026-12-04.7 (dono): exibe o esforço escolhido junto ao modelo que fez a análise.
                esforco = {"low": "baixo", "medium": "médio", "high": "alto", "xhigh": "muito alto",
                           "max": "máximo"}.get(texto(a.get("esforco")))
                if modelo and esforco:
                    modelo += f" · esforço {esforco}"
                linhas.append(f"{icone} <b>Tipo de análise:</b> {h(tipo)}" + (f" ({h(modelo)})" if mostrar_modelo and modelo else "")
                              + (f" · {quando[2]}/{quando[1]}" if quando else ""))
                if baixa:
                    linhas.append("⚠️ <i>Confiança baixa: confira antes de usar</i>")
                if economica and not saiu and passou is not False:
                    linhas.append("<i>Análise geral feita no modo econômico. O processo segue na fila da noite para nova análise.\n"
                                  "Para conferir os pontos técnicos agora, toque em 🔬 Análise detalhada.</i>")
            if not aviso_no_fim:
                linhas.append(f"📖 Leitura: {leitura_de(a)}")   # 04/12/2026: junto do tipo e da confiança
            linhas.extend(linha_prioridade_cartao(a, reg))
            linhas.append("")
        if a:                                       # 📨 o que pediram (em citação, para diferenciar)
            ref = re.sub(r",\s*de\s+\d{2}/\d{2}/\d{4}$", "", texto(a.get("documento_pedido")))
            linhas.append("📄 <b>Pedido</b>" + (f" · <i>{h(ref)}</i>" if ref else ""))
            linhas.append(f"<blockquote>{h(curto(a.get('pedido'), TAM_PEDIDO))}</blockquote>")
            linhas.append("")
        sit = situacao_gerest(reg, a) if passou is not False else None   # 🏛️ o que a GEREST já tem
        if sit:
            linhas.append("")
            linhas.append(f"📍 <b>Situação na {un()}</b>")
            linhas.append("")
            linhas += sit["linhas"]
            linhas.append("")
        if a:                                       # 📐 empreendimentos: o que pesa na análise final
            conf = linhas_conferencia(a)
            if conf:
                linhas += conf + [""]
        if a:                                       # 💡 o que fazer
            sug = sugestao_de_resposta(a)
            if sug:
                linhas.append("📝 <b>Sugestão de resposta</b>")
                linhas.append("")
                linhas.append(h(curto(sug, TAM_PEDIDO)))
                linhas.append("")
            pend = [str(x).strip().rstrip(";").strip() for x in (a.get("pendencias") or []) if str(x).strip()]
            if pend:
                itens = "\n".join(f"• {h(curto(x, TAM_PENDENCIA))}" for x in pend[:10])
                if len(pend) > 10:
                    itens += f"\n• … e mais {len(pend) - 10} (veja em Completo)"
                linhas.append(f"<blockquote expandable>⚠️ <b>Pendências ({len(pend)})</b>\n{itens}</blockquote>")
            avisos = [str(x) for x in (a.get("avisos_internos") or []) if str(x).strip()]
            if avisos:                              # Apêndice 9: regra interna, só para o analista
                itens = "\n".join(f"• {h(curto(x, TAM_PENDENCIA))}" for x in avisos[:6])
                linhas.append(f"<blockquote expandable>ℹ️ <b>Apêndice 9 · só para sua conferência ({len(avisos)})</b>"
                              f"\n{itens}</blockquote>")
            ant = linhas_atendimento(a)
            if ant:
                linhas.append(ant)
            caso = linhas_mesmo_caso(v["Processo"], pode_ver=pode_ver)
            if caso:
                linhas.append(caso)
            confirmados = linhas_relacionados(a, pode_ver=pode_ver)
            if confirmados:
                linhas.append(confirmados)
            # Com confirmados, dos automáticos só os restritos: a análise não os recebe.
            rel = linhas_relacionados_auto(v["Processo"], pode_ver=pode_ver, so_restritos=bool(confirmados))
            if rel:
                linhas.append(rel)
            try:                                    # 17/12/2026 (dono): juntada pedida ou já feita por relacionamento
                from jasei.juntada import linha_do_cartao
                juntada = linha_do_cartao(v["Processo"], a)
            except Exception:
                juntada = ""
            if juntada:
                linhas.append(h(juntada))
            servidor = linhas_servidor(pasta, pode_ver=pode_ver)
            if servidor:
                linhas.append(servidor)
            if aviso_no_fim:
                linhas.append("⚠️ <i>Confiança baixa: confira antes de usar</i>")   # sem o selo, o aviso fica aqui
                linhas.append(f"📖 Leitura: {leitura_de(a)}")
        else:
            linhas.append("🧠 <i>Ainda sem análise. Toque em Analisar.</i>")

    docs = reg.get("documentos", [])
    nao_lidos = [d for d in docs if d.get("tipo") not in LIDOS and d.get("tipo") != "cancelado"]
    coletado = reg.get("coletado_em", "")
    try:
        coletado = datetime.fromisoformat(coletado).strftime("%d/%m %H:%M")
    except Exception:
        pass
    o = a.get("de_outra_unidade")
    if o:
        try:
            dia = datetime.fromisoformat(o.get("analisado_em", "")).strftime("%d/%m")
        except Exception:
            dia = ""
        linhas.append(f"📎 Partiu da análise da {h(o.get('unidade', ''))}" + (f" de {h(dia)}" if dia else ""))
    linhas += ["", LINHA, f"📎 {plural(len(docs), 'documento')}" + (f" · {len(nao_lidos)} não lido{'s' if len(nao_lidos) > 1 else ''}"
                                                if nao_lidos else "") + f" · lido no SEI em {h(coletado)}"]
    texto_final = re.sub(r"\n{3,}", "\n\n", "\n".join(linhas))
    def montar(ls):
        return re.sub(r"\n{3,}", "\n\n", "\n".join(ls))

    if len(texto_final) > limite:      # 18/12/2026 (dono): o 📂 encolhe para 1 pista em vez de sumir
        k = next((n for n, x in enumerate(linhas) if x.startswith("<blockquote expandable>📂 <b>No servidor")), None)
        if k is not None:
            linhas[k] = linhas_servidor(pasta, maximo=1, pode_ver=pode_ver)
            texto_final = re.sub(r"\n{3,}", "\n\n", "\n".join(linhas))
    if len(texto_final) > limite:      # acima disso o envio perde a formatação: recolhe o que é menos urgente,
        anteriores = len(linhas)
        linhas = [x for x in linhas if not x.startswith(("<blockquote expandable>📋 <b>Pedidos anteriores",
                                                          "<blockquote expandable>🗂️ <b>Processos relacionados",
                                                          "<blockquote expandable>🗂️ <b>Possíveis relacionados",
                                                          "<blockquote expandable>ℹ️"))]   # na ordem: anteriores,
        if len(linhas) < anteriores:
            linhas.append("<i>Parte dos detalhes (como pedidos anteriores) não coube nesta mensagem. "
                          "Toque em 📋 Completo para ver tudo.</i>")
        texto_final = montar(linhas)
    if len(texto_final) > limite and a:                                           # pendências e, por último,
        pend = [str(x).strip().rstrip(";").strip() for x in (a.get("pendencias") or []) if str(x).strip()]   # a
        k = next((n for n, x in enumerate(linhas) if x.startswith("<blockquote expandable>⚠️ <b>Pendências")), None)
        if k is not None:                                                                  # conferência técnica
            linhas[k] = (f"<blockquote expandable>⚠️ <b>Pendências ({len(pend)})</b>\n"
                         + "\n".join(f"• {h(curto(x, 110))}" for x in pend[:5])
                         + (f"\n• … e mais {len(pend) - 5} (veja em Completo)" if len(pend) > 5 else "") + "</blockquote>")
            texto_final = montar(linhas)
    for maximo, tam in ((8, 300), (5, 200), (0, 200)):
        if len(texto_final) <= limite or not a:
            break
        i = next((n for n, x in enumerate(linhas) if x.startswith("📐 <b>Conferência técnica")), None)
        if i is None:
            break
        fim = i + 1
        while fim < len(linhas) and linhas[fim] and not linhas[fim].startswith(("📝 <b>Sugestão de resposta", "<blockquote expandable>⚠️")):
            fim += 1
        linhas = linhas[:i] + linhas_conferencia(a, maximo=maximo, tam_resumo=tam) + linhas[fim:]
        texto_final = montar(linhas)
    if len(texto_final) > limite:
        aviso = ("<i>Parte dos detalhes não coube nesta mensagem. "
                 "Toque em 📋 Completo para ver tudo.</i>")
        linhas = [linha for linha in linhas if not linha.startswith("<i>Parte dos detalhes")]
        texto_final = limitar_itens(linhas[0], linhas[1:], limite - len(aviso) - 1) + "\n" + aviso
    return {"achou": True, "pede_arquivo": bool(pedidos), "digitos": so_digitos(v["Processo"]), "tem_analise": bool(a), "passou": passou,
            "nao_visualizado": bool(reg.get("nao_visualizado")) and not reg.get("andamentos"),
            "texto": texto_final, "desenhos": dwg + pranchas, "profundidade": profundidade_de(a),
            "anterior": bool(a and a.get("_anterior")),
            "tem_revisao": bool(revisao_de(pasta)[0])}


SITUACAO_ANTERIOR = {"atendido": "✅", "em parte": "🟡", "não atendido": "❌", "nao atendido": "❌",
                     "não verificável": "❔", "nao verificavel": "❔", "aguardando reapresentação": "⏳"}


def linhas_atendimento(a, maximo=10):
    """🔁 Pedidos de análises anteriores e se a reapresentação atendeu (campo atendimento_anteriores)."""
    itens = [x for x in (a.get("atendimento_anteriores") or []) if isinstance(x, dict) and x.get("item")]
    if not itens:
        return ""
    conta = {}
    for x in itens:
        sit = str(x.get("situacao", "")).strip().lower()
        conta[sit] = conta.get(sit, 0) + 1
    resumo = " · ".join(f"{SITUACAO_ANTERIOR.get(k, '•')} {v}" for k, v in conta.items())
    corpo = []
    for x in itens[:maximo]:
        sit = str(x.get("situacao", "")).strip().lower()
        corpo.append(f"{SITUACAO_ANTERIOR.get(sit, '•')} {h(curto(str(x['item']), 140))}"
                     + (f"\n  <i>{h(curto(str(x.get('origem', '')), 80))}"
                        + (f" → {h(curto(str(x.get('onde', '')), 80))}" if x.get("onde") else "") + "</i>"
                        if x.get("origem") or x.get("onde") else ""))
    if len(itens) > maximo:
        corpo.append(f"• … e mais {len(itens) - maximo}")
    return (f"<blockquote expandable>📋 <b>Pedidos anteriores ({resumo})</b>\n" + "\n".join(corpo) + "</blockquote>")


def icone_conferencia(sit):
    """Ícone da situação de um item (✅ ❌ ⚠️ ❔) pelo texto sem acento, minúsculo e sem pontuação; "•" se não reconhece."""
    t = re.sub(r"[^a-z]+", " ", sem_acento_txt(str(sit or ""))).strip()
    for pref, ic in (("nao conf", "❌"), ("nao verific", "❔"), ("confere", "✅"), ("conform", "✅"), ("atenc", "⚠️"),
                     ("alerta", "⚠️")):
        if t.startswith(pref):
            return ic
    return "•"


EIXOS_CONF = (("calculo", "Cálculo"), ("geometria", "Geometria"), ("parametros", "Parâmetros"))
ORDEM_CONF = {"❌": 0, "⚠️": 1, "❔": 2, "✅": 3}


def itens_conferencia(a):
    """[(eixo, ícone, item)] da conferência técnica de empreendimentos (campo conferencia_tecnica)."""
    ct = a.get("conferencia_tecnica") if a else None
    if not isinstance(ct, dict):
        return []
    saida = []
    for chave, rotulo in EIXOS_CONF:
        for x in ct.get(chave) or []:
            if isinstance(x, dict) and x.get("item"):
                saida.append((rotulo, icone_conferencia(x.get("situacao")), x))
    return saida


def linha_item_conferencia(rotulo, ic, x, tam=150, com_texto=False):
    """Um item da conferência: o que, onde no projeto, projeto × exigido, a conta e a norma (📖). com_texto: junta o
    texto do dispositivo, tirado dos arquivos de normas/ (sei_normas), não do modelo."""
    exigido = x.get("exigido") or x.get("referencia")
    det = " · ".join(t for t in (f"projeto: {curto(str(x.get('projeto', '')), tam)}" if x.get("projeto") else "",
                                 f"exigido: {curto(str(exigido), tam)}" if exigido else "") if t)
    linha = f"{ic} <b>{h(rotulo)}</b> · {h(curto(str(x['item']), tam))}"
    if x.get("onde"):
        linha += f"\n  📍 {h(curto(str(x['onde']), tam))}"
    if det:
        linha += f"\n  <i>{h(det)}</i>"
    if x.get("conta") and ic != "✅":
        linha += f"\n  🧮 {h(curto(str(x['conta']), tam + 60))}"
    if x.get("norma"):
        linha += f"\n  ⚖️ <b>{h(curto(str(x['norma']), tam))}</b>"
        if com_texto:
            txt = ""
            try:
                import sei_normas
                txt = " / ".join(c["texto"] for c in sei_normas.citacoes(str(x["norma"]), limite=2) if c.get("texto"))
            except Exception:
                pass
            txt = txt or str(x.get("trecho_norma") or "")
            if txt:
                linha += f"\n  <i>“{h(curto(re.sub(r'\s+', ' ', txt), 320))}”</i>"
    if x.get("observacao") and ic != "✅":
        linha += f"\n  {h(curto(str(x.get('observacao', '')), tam + 60))}"
    return linha


def linhas_conferencia(a, maximo=8, tam_resumo=380):
    """📐 Conferência técnica (cálculo, geometria e parâmetros de projeto) da análise profunda de empreendimentos, em
    destaque no cartão: o placar por eixo, o resumo e, recolhido, o que NÃO confere (curto). O detalhe de cada item
    (valor do projeto, exigido, a conta refeita) fica no 📋 Completo."""
    itens = itens_conferencia(a)
    ct = a.get("conferencia_tecnica") if a else None
    if not itens and not (isinstance(ct, dict) and ct.get("resumo")):
        return []
    linhas = ["📐 <b>Conferência técnica</b> · cálculo, geometria e parâmetros"]
    placar = []
    for _, rotulo in EIXOS_CONF:
        doeixo = [ic for r, ic, _ in itens if r == rotulo]
        if doeixo:
            placar.append(f"{rotulo} " + " ".join(f"{ic}{doeixo.count(ic)}" for ic in ("✅", "❌", "⚠️", "❔", "•") if ic in doeixo)
                          .replace("•", "outros "))
    if placar:
        linhas.append(" · ".join(placar))
    if ct.get("resumo"):
        linhas.append(f"<blockquote>{h(curto(str(ct['resumo']), tam_resumo))}</blockquote>")
    nc = [t for t in itens if t[1] == "❌"]
    if nc and maximo:
        corpo = "\n".join(f"❌ <b>{h(r)}</b> · {h(curto(str(x['item']), 90))}"
                           + (f"\n   ⚖️ {h(curto(str(x['norma']), 80))}" if x.get("norma") else "") for r, _, x in nc[:maximo])
        if len(nc) > maximo:
            corpo += f"\n• … e mais {len(nc) - maximo}"
        linhas.append(f"<blockquote expandable>❌ <b>Não confere ({len(nc)})</b>\n{corpo}\n"
                      "<i>Detalhe de cada item: 📋 Completo · relatório com o texto das normas: 📐 Relatório técnico</i></blockquote>")
    return linhas


def linhas_relacionados(a, maximo=6, *, pode_ver=None):
    """🔗 Processos relacionados que a análise profunda encontrou no mapa da caixa (caixa/_mapa.tsv)."""
    rel = [r for r in (a.get("relacionados") or [])
           if isinstance(r, dict) and r.get("processo") and (pode_ver is None or pode_ver(r["processo"]))]
    if not rel:
        return ""
    itens = []
    for r in rel[:maximo]:
        itens.append(identificacao_processo(r["processo"])
                     + (f"\n📍 {h(r['situacao'])}" if r.get("situacao") else "")
                     + (f"\n💡 <i>{h(curto(r.get('motivo', ''), 160))}</i>" if r.get("motivo") else ""))
    return (f"<blockquote expandable>🗂️ <b>Processos relacionados ({len(rel)})</b>\n\n"
            + f"\n{DIVISOR}\n".join(itens) + "</blockquote>")


def relacionados_auto(numero):
    """Candidatos do sei_relacionados.py já calculados: os da própria caixa e, desde 28/12/2026 (dono), os das outras
    caixas e do cruzamento. O mesmo processo nas duas listas fica com a do cruzamento (tem o tipo) ou, sem ela, com a de mais pontos.
    Par com processo restrito ("ve") só aparece na unidade que tem acesso aos dois."""
    alvo, achados = so_digitos(numero), {}
    for arq in (caixa_dir() / "_relacionados.json", sei_unidades.estado("_relacionados_caixas.json")):
        try:
            rel = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        for r in next((v for k, v in rel.items() if so_digitos(k) == alvo), []):
            if "ve" in r and sei_unidades.ativa() not in r["ve"]:
                continue
            chave = so_digitos(r["processo"])
            if chave not in achados or r.get("tipo") or r["pontos"] > achados[chave]["pontos"]:
                achados[chave] = r
    return sorted(achados.values(), key=lambda r: -r["pontos"])


def onde_estao(numeros):
    """{dígitos: [(sigla, responsável, pedido)]} nas caixas em que cada processo está agora. Não confere acesso: quem chama confere."""
    saida = {so_digitos(n): [] for n in numeros}
    for sigla, raiz in raizes_das_caixas().items():
        if not (raiz / "caixa").is_dir():
            continue
        with sei_unidades.usar(sigla):
            for chave, recente in _ultimas_pastas(numeros).items():     # uma varredura das pastas por caixa
                pasta, reg, a, origem = _carregar_pasta(recente)
                if not pasta or not reg.get("em_caixa", True):
                    continue
                v = valores_das_colunas(reg, a, origem, [])
                # nome completo, sem a matrícula: o nome curto igualaria duas pessoas diferentes
                quem = re.sub(r"\s*\(.*?\)", "", v.get("Atribuído a", "")).strip() if atribuido(v) else ""
                saida[chave].append((sigla, quem, curto(texto(a.get("pedido")) or reg.get("especificacao", ""), 220)))
    return saida


def mesmo_caso_com_outro(numero, *, pode_ver=None):
    """[(processo, sigla, responsável)] do mesmo caso que estão com outro servidor (28/12/2026, dono)."""
    casos = [r["processo"] for r in relacionados_auto(numero)
             if r.get("tipo") == "mesmo caso" and (pode_ver is None or pode_ver(r["processo"]))]
    if not casos:
        return []
    onde = onde_estao([numero, *casos])
    meus = {quem for _, quem, _ in onde[so_digitos(numero)]}
    return [(p, sigla, quem) for p in casos for sigla, quem, _ in onde[so_digitos(p)] if quem and quem not in meus]


def linhas_mesmo_caso(numero, *, pode_ver=None):
    achados = mesmo_caso_com_outro(numero, pode_ver=pode_ver)
    if not achados:
        return ""
    return ("🤝 <b>Possível mesmo caso com outro servidor</b> · alinhe antes de responder\n"
            + "\n".join(f"• {h(p)} · {h(nome_curto(quem))} ({h(sigla)})" for p, sigla, quem in achados[:4])
            + (f"\n• … e mais {len(achados) - 4}" if len(achados) > 4 else ""))


def pistas_cruzadas(numero):
    """Pistas do servidor com o número do processo no nome que a coleta não tinha achado (cruzamento de 28/12)."""
    try:
        dados = json.loads(sei_unidades.estado("_cruzamento.json").read_text(encoding="utf-8"))["servidor"]
    except Exception:
        return []
    alvo = so_digitos(numero)
    return next((v for k, v in dados.items() if so_digitos(k) == alvo), [])


def linhas_relacionados_auto(numero, maximo=5, *, pode_ver=None, so_restritos=False):
    """🔗 Possíveis relacionados achados pelas regras (citação, contrato, endereço do objeto, palavras-chave)."""
    from sei_visibilidade import sem_referencias
    rel = [r for r in relacionados_auto(numero) if "ve" in r or not so_restritos]
    if pode_ver is not None:
        rel = [r for r in rel if pode_ver(r["processo"])]
    if not rel:
        return ""
    itens = [identificacao_processo(r["processo"])
             + ("\n⭐ <b>Provável</b>" if r['nivel'] == 'provável' else "") + f"\n📍 {h(r['situacao'])}"
             + f"\n💡 <i>{h(curto(sem_referencias(r['motivo'], pode_ver), 160))}</i>" for r in rel[:maximo]]
    return (f"<blockquote expandable>🗂️ <b>Possíveis relacionados ({len(rel)}, achados automaticamente)</b>\n\n"
            + f"\n{DIVISOR}\n".join(itens)
            + "\n\n<i>Achados por regras e pelo cruzamento entre as caixas: conferir.</i></blockquote>")


# ------------------------------------------------------------ mapa da caixa (processos relacionados)
PROC_NUM = re.compile(r"(?<![\d.])(\d{2}\.\d{1,2}\.\d{9}-\d)(?![\d])")
ENDERECO = re.compile(r"\b((?:Rua|R\.|Avenida|Av\.|Alameda|Al\.|Travessa|Rodovia|Estrada|Pra[çc]a|Viela|Marginal)"
                      r"\s+[A-ZÀ-Ú0-9][\wÀ-ú\-]*(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ú0-9][\wÀ-ú\-]*){0,4})")
BAIRRO = re.compile(r"\b((?:Setor|Jardim|Jd\.|Residencial|Res\.|Vila|Parque|Conjunto|Bairro|Loteamento|Chácara|"
                    r"Condom[íi]nio)\s+[A-ZÀ-Ú0-9][\wÀ-ú\-]*(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ú0-9][\wÀ-ú\-]*){0,3})")


def _uniq(itens, n):
    vistos, saida = set(), []
    for x in itens:
        k = re.sub(r"\s+", " ", x).strip(" .,;").lower()
        if k and k not in vistos:
            vistos.add(k)
            saida.append(re.sub(r"\s+", " ", x).strip(" .,;"))
    return saida[:n]


def gerar_mapa(max_idade_min=10):
    """caixa/_mapa.tsv: uma linha por processo (na caixa e os que saíram), para a análise profunda achar os
    relacionados com Grep: número, situação, tipo, especificação, origem, resumo, palavras-chave, endereços,
    bairros e os processos citados nos documentos. Refaz se tiver mais de max_idade_min minutos."""
    arq = caixa_dir() / "_mapa.tsv"
    try:
        if arq.exists() and (datetime.now().timestamp() - arq.stat().st_mtime) < max_idade_min * 60:
            return arq
    except Exception:
        pass
    cab = ["Processo", "Situação", "Tipo", "Especificação", "Origem", "Resumo", "Palavras-chave", "Endereços",
           "Bairros", "Processos citados"]
    limpar = lambda v: re.sub(r"\s+", " ", str(v or "")).replace("\t", " ").strip()
    linhas = ["\t".join(cab)]
    for pasta in pastas_da_caixa(incluir_saidos=True):
        reg = ler_json(pasta / "dados.json")
        num = reg.get("numero", "")
        if not num:
            continue
        a, _ = analise_de(pasta, reg)
        tr = a.get("tramite") if isinstance(a.get("tramite"), dict) else {}
        try:
            corpo = (pasta / "para_analise.txt").read_text(encoding="utf-8", errors="ignore")[:400_000]
        except Exception:
            corpo = ""
        base = " ".join([corpo, texto(a.get("pedido")), reg.get("especificacao", "")])
        citados = _uniq([n for n in PROC_NUM.findall(base) if so_digitos(n) != so_digitos(num)], 8)
        saiu = reg.get("em_caixa") is False or estado_do_processo(num).get("em_caixa") is False
        linhas.append("\t".join(limpar(v) for v in [
            num, "saiu" if saiu else "na caixa", reg.get("tipo", ""), reg.get("especificacao", ""),
            tr.get("origem", ""), curto(tr.get("resumo") or texto(a.get("pedido")), 220),
            "; ".join(str(x) for x in (a.get("palavras_chave") or [])[:6]),
            "; ".join(_uniq(ENDERECO.findall(base), 5)), "; ".join(_uniq(BAIRRO.findall(base), 4)),
            "; ".join(citados)]))
    gravar_atomico(arq, "\n".join(linhas) + "\n")
    return arq


# ------------------------------------------------------------ todas as colunas
SECOES = [("📋 Processo", ["Processo", "Situação", "Andamento", "Classificação", "Prioridade", "Palavras-chave",
                          "Origem"]),
          ("📅 Prazos", ["Autuação", "Dias de tramitação", "Chegada na unidade", "Dias na unidade",
                        "Tempo na unidade"]),
          ("👤 Pessoas", ["Enviado por (unidade)", "Enviado por (usuário)", "Atribuído a", "Atribuído por",
                         "Atribuído desde", "Dias atribuído", "Histórico de atribuição"]),
          ("📄 Pedido", ["Pedido"]),
          ("📍 " + CHAVE_SITUACAO_UNIDADE, [CHAVE_SITUACAO_UNIDADE]),
          ("📝 Sugestão de resposta", ["Sugestão de resposta", "Fundamentação", "Competência", "Pendências",
                                     "Confiança"]),
          ("📎 Documentos", ["Documentos", "Observações"])]


def partir(txt, limite):
    """Divide um texto grande preferindo quebras de linha e fim de frase."""
    pedacos = []
    while len(txt) > limite:
        corte = max(txt.rfind("\n", 0, limite), txt.rfind(". ", 0, limite), txt.rfind("; ", 0, limite))
        corte = corte + 1 if corte > limite // 2 else limite
        pedacos.append(txt[:corte].strip())
        txt = txt[corte:].strip()
    return pedacos + ([txt] if txt else [])


def juntar(blocos, limite=LIMITE_TELEGRAM, separador="\n\n"):
    msgs, atual = [], ""
    for b in blocos:
        if atual and len(atual) + len(separador) + len(b) > limite:
            msgs.append(atual)
            atual = b
        else:
            atual = f"{atual}{separador}{b}" if atual else b
    return msgs + ([atual] if atual else [])


def item_completo(nome, valor):
    """Uma linha do Completo: curto na mesma linha; longo ou com várias linhas em citação recolhida."""
    valor = str(valor or "").strip()
    if not valor:
        return None
    if "\n" in valor or len(valor) > 110:
        corpo = h(valor)
        if len(corpo) > LIMITE_TELEGRAM - 400:
            corpo = h(curto(valor, LIMITE_TELEGRAM - 600)) + " <i>(cortado)</i>"
        return f"▸ <b>{h(nome)}</b>\n<blockquote expandable>{corpo}</blockquote>"
    return f"▸ <b>{h(nome)}</b>  {h(valor)}"


def normas_citadas(a):
    """Citações da análise com o nome completo da norma e o texto do artigo (sei_normas)."""
    if not a:
        return []
    partes = [texto(a.get(k)) for k in ("fundamentacao", "competencia", "provavel_resposta", "pendencias")]
    dg = a.get("documento_gerest") or {}
    partes.append(str(dg.get("observacao", "")))
    for v in a.get("verificacoes") or []:
        if isinstance(v, dict):
            partes.append(f"{v.get('fonte', '')} {v.get('ponto', '')}")
    for _, _, x in itens_conferencia(a):
        partes.append(str(x.get("referencia", "")))
    try:
        import sei_normas
        return sei_normas.citacoes_agrupadas("\n".join(x for x in partes if x), limite=12)
    except Exception:
        return []


def resumo_mensagens(numero):
    """Todas as colunas da planilha, em seções visuais (HTML). Textos longos ficam recolhidos."""
    pasta, reg, a, origem = carregar(numero)
    if not pasta:
        return [cartao_processo(numero)["texto"]]
    valores = valores_das_colunas(reg, a, origem, chaves_da_pasta(pasta, a))
    ordem = colunas_da_planilha()
    blocos = [f"📋 <b>Completo</b>\n\n{identificacao_processo(valores['Processo'], dados=reg, analise=a)}\n\n"
              "<i>Toque nos blocos recolhidos para abrir os textos longos.</i>"]
    secoes = [(t.replace(CHAVE_SITUACAO_UNIDADE, sei_unidades.rotulo_situacao()), [c for c in cols if c in ordem]) for t, cols in SECOES]
    sobra = [c for c in ordem if not any(c in cols for _, cols in secoes)]
    if sobra:
        secoes.append(("📋 Outras", sobra))
    sd = saida_corrigida(reg.get("saida")) if not reg.get("em_caixa", True) else None
    if sd:
        doc = sd.get("documento", "") + (f", de {sd['documento_data']}" if sd.get("documento_data") else "")
        campos = [("Como saiu", sd.get("como") or sd.get("acao", "")), ("Para onde", sd.get("destino", "")),
                  ("Quando", sd.get("data", "")), ("Por quem", com_nome(sd.get("usuario", ""), sd.get("usuario_nome", ""))),
                  ("Documento da saída", doc), ("Motivo", sd.get("motivo", ""))]
        itens = [x for x in (item_completo(k, v) for k, v in campos) if x]
        if itens:
            blocos.append("━━ 📤 <b>Saída da unidade</b>\n" + "\n".join(itens))
    conf = itens_conferencia(a)
    if conf:                                     # 📐 a conferência técnica: resumo primeiro, depois item a item
        ct = a.get("conferencia_tecnica") or {}
        cab = "━━ 📐 <b>Conferência técnica</b>"
        res = [cab, " · ".join(f"{ic} {sum(1 for _, i, _ in conf if i == ic)}" for ic in ("✅", "❌", "⚠️", "❔")
                               if any(i == ic for _, i, _ in conf))]
        if ct.get("resumo"):
            res.append(f"<i>{h(curto(str(ct['resumo']), 900))}</i>")
        princ = [str(x) for x in ct.get("principais") or [] if str(x).strip()]
        if princ:
            res.append("<b>Principais problemas</b>\n" + "\n".join(f"{k}. {h(curto(x, 220))}" for k, x in enumerate(princ[:8], 1)))
        blocos.append("\n".join(res))
        cab = "━━ 📐 <b>Conferência técnica · detalhe</b>"
        atual = cab
        for t in sorted(conf, key=lambda t: (ORDEM_CONF.get(t[1], 9), t[0] != "Cálculo", t[0] != "Geometria")):
            x = linha_item_conferencia(*t, tam=220, com_texto=t[1] != "✅")
            if len(atual) + 1 + len(x) > LIMITE_TELEGRAM:
                blocos.append(atual)
                atual = cab + " <i>(continuação)</i>"
            atual += "\n\n" + x
        blocos.append(atual)
    for titulo, cols in secoes:
        itens = [x for x in (
            item_completo(sei_unidades.rotulo_situacao() if nome == CHAVE_SITUACAO_UNIDADE else nome.replace("GEREST", un()),
                          valores.get(nome, "")) for nome in cols
        ) if x]
        if not itens:
            continue
        icone, _, nome_secao = titulo.partition(" ")
        cab = f"━━ {icone} <b>{h(nome_secao)}</b>"
        atual = cab
        for x in itens:
            if len(atual) + 1 + len(x) > LIMITE_TELEGRAM:
                blocos.append(atual)
                atual = cab + " <i>(continuação)</i>"
            atual += "\n" + x
        blocos.append(atual)
    return juntar(blocos)


def normas_mensagens(numero):
    """📚 Normas citadas na análise: nome completo e texto do dispositivo (mostrado só quando pedido)."""
    pasta, reg, a, _ = carregar(numero)
    cit = normas_citadas(a) if pasta else []
    if not cit:
        return []
    cab = (f"⚖️ <b>Normas citadas</b> · {h(reg.get('numero', ''))}\n<i>Cada norma uma vez; cada artigo com o caput "
           "e só os trechos citados. Toque para abrir.</i>")
    blocos, atual = [], cab
    for g in cit:
        cab_norma = f"\n\n⚖️ <b>{h(g['norma'])}</b>"
        primeiro = True
        for d in g["dispositivos"]:
            corpo = (h(d["texto"]) if d["texto"]
                     else "<i>(o texto deste dispositivo não foi encontrado nos arquivos de normas: conferir)</i>")
            item = (cab_norma if primeiro else "") + \
                f"\n▸ <b>{h(d['referencia'])}</b>\n<blockquote expandable>{corpo}</blockquote>"
            if len(atual) + len(item) > LIMITE_TELEGRAM:
                blocos.append(atual)
                atual = cab + " <i>(continuação)</i>"
                if not primeiro:
                    item = cab_norma + " <i>(cont.)</i>" + item
            atual += item
            primeiro = False
    blocos.append(atual)
    return blocos


def quantas_normas(numero):
    pasta, _, a, _ = carregar(numero)
    return sum(len(g["dispositivos"]) for g in normas_citadas(a)) if pasta else 0


# ------------------------------------------------------------ documentos (lista e cartão)


def tamanho_txt(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e6 else (f"{n / 1e3:.0f} kB" if n else "")


def categoria_de(d):
    """Categoria do documento (sei_classes), recalculada pelo nome: corrige coletas antigas."""
    from sei_classes import categoria
    return categoria(d.get("nome", ""), formato_de_doc(d), bool(d.get("folha_grande", d.get("desenho"))),
                     d.get("interno"))


def eh_interno(d):
    """Documento feito no editor do SEI (pode ser assinado): ícone de documento interno na árvore ou, nas
    coletas antigas sem essa informação, nome de ato (despacho, ofício, análise técnica…)."""
    if d.get("interno") is not None:
        return bool(d["interno"])
    return bool(INTERNO.match(re.sub(r"\s+", " ", d.get("nome", ""))))


def formato_doc(d):
    """Rótulo do formato: documento nativo do SEI (feito no editor, baixa convertido em PDF) ou o arquivo enviado
    ao SEI (PDF, DWG, planilha…). Documento nativo não é PDF, mesmo que a leitura tenha vindo do PDF do processo."""
    if eh_interno(d):
        return "documento do SEI"
    f = (d.get("formato") or "").lower()
    return f"arquivo {f.upper()}" if f and f != "html" else ""


def icone_documento(d):
    from sei_classes import ICONE
    cat = categoria_de(d)
    if cat == "ato":
        return "✍️" if d.get("assinado") else "📝"
    return ICONE.get(cat, "📄")


def formato_de_doc(d):
    """Formato do anexo; nas coletas antigas o DWG só aparece no motivo ("application/acad")."""
    if d.get("formato"):
        return d["formato"]
    m = re.search(r"application/acad|\b(dwg|dxf)\b", d.get("motivo") or d.get("motivo_leitura") or "", re.I)
    return ("dxf" if m.group(0).lower() == "dxf" else "dwg") if m else ""


def contar_desenhos(reg):
    docs = [d for d in reg.get("documentos", []) if categoria_de(d) == "desenho"]
    dwg = sum(1 for d in docs if formato_de_doc(d) in ("dwg", "dxf") or re.search(r"\bdwg\b|\bdxf\b", d.get("nome", ""), re.I))
    return dwg, len(docs) - dwg


def achar_documento_sei(numsei):
    """Processos coletados (na caixa ou que já saíram) que têm o documento com esse número SEI."""
    numsei = so_digitos(numsei)
    achados, vistos = [], set()
    for pasta in pastas_da_caixa(incluir_saidos=True):
        reg = ler_json(pasta / "dados.json")
        for d in reg.get("documentos", []):
            if numsei and re.search(rf"(?<!\d){numsei}(?!\d)", d.get("nome", "")):
                chave = (reg.get("numero"), d.get("ordem"))
                if chave not in vistos:
                    vistos.add(chave)
                    achados.append({"numero": reg.get("numero", ""), "digitos": so_digitos(reg.get("numero", "")),
                                    "ordem": d.get("ordem"), "nome": d.get("nome", ""),
                                    "em_caixa": reg.get("em_caixa", True)})
    return achados


def fora_da_competencia(a):
    """A análise diz que o processo NÃO é da competência da GEREST? Devolve o destino sugerido ou ''."""
    if not a:
        return None
    v = str(a.get("competencia_gerest", "")).lower()
    comp = texto(a.get("competencia")).strip()
    classe = texto(a.get("classificacao")).lower()
    fora = v.startswith("n") or "não é competência" in classe or re.match(r"^\s*n[ãa]o\b", comp.lower() or "")
    if v.startswith("s") or v.startswith("em parte") or not fora:
        return None
    destino = a.get("destino_sugerido") or ""
    if not destino:
        m = re.search(r"\b(?:SEINFRA/|[A-Z]{3,10}/)?(GER[A-Z]{2,6}|DIR[A-Z]{2,6}|SUP[A-Z]{2,6}|SECGER|GAB|"
                      r"SEPLANH|SEPLAN|SEFAZ|SEMAD|SEMAS|AMMA|SMT|SEMOB|SEDHS|PGM|CGM)\b", comp)
        destino = m.group(0) if m else ""
    return destino or "outra unidade"


def tipo_leitura_inicial(a):
    """Rótulo de quem só tem o resumo antigo do pedido."""
    profundidade = profundidade_de(a)
    if profundidade == "triagem":
        return "🧠 Análise geral pendente"
    return ""


_PISTAS_JUDICIAIS = re.compile(
    r"judici|tribunal de justi|\bvara\b|ju[ií]z(a|o)?\b|minist[ée]rio p[úu]blico|promotor|\bMP-?GO\b|"
    r"\bPJUD\b|mandado de seguran|a[çc][ãa]o civil p[úu]blica", re.I)
_INTERESSADO_JUDICIAL = re.compile(
    r"Interessado:\s*(?:o |a |os |as )?(?:\d+ª )?(?:Minist[ée]rio P[úu]blico|MP|Promotoria|Tribunal|"
    r"Ju[ií]z|PGM/PJUD|Procuradoria|Defensoria|Poder Judici)", re.I)


def eh_judicial(dados, analise):
    prazo = analise.get("prazo_externo")
    orgao = prazo.get("orgao") if isinstance(prazo, dict) else None
    marcadores = dados.get("marcadores") or []
    if not isinstance(marcadores, (list, tuple, dict)):
        marcadores = (marcadores,)
    pistas = " ".join(str(campo or "") for campo in (
        orgao, dados.get("tipo"), dados.get("especificacao"), *marcadores, analise.get("documento_pedido")))
    return (analise.get("prioridade_motivo") in ("decisao_prazo", "multa_diaria", "mp_prazo")
            or bool(_PISTAS_JUDICIAIS.search(pistas)
                    or _INTERESSADO_JUDICIAL.search(str(analise.get("pedido") or ""))))


def profundidade_de(a):
    """'triagem', 'completa' ou 'minuciosa' (análises antigas: pela confiança)."""
    if not a:
        return ""
    p = str(a.get("profundidade", "")).lower()
    if p == "minuciosa parcial":
        return p
    if p.startswith("minuc"):
        return "minuciosa"
    if p.startswith("triag") or "triagem" in texto(a.get("confianca")).lower():
        return "triagem"
    return "completa"


# 04/12/2026: leitura que a análise não fez (não "documento ausente", que é falta do interessado)
RE_LEITURA_FALTOU = re.compile(r"\b(?:nao (?:foi |foram )?(?:lid|abert)|nao abr(?:iu|iram|e|em)\b|ilegiv|sem acesso|cortad)")


def cobertura_com_lacunas(a):
    c = a.get("cobertura")
    if not isinstance(c, dict):
        return False
    return bool(c.get("nao_lidos")) or any(
        type(c.get(total)) is int and type(c.get(lidos)) is int and c[lidos] < c[total]
        for total, lidos in (("documentos_total", "documentos_lidos"), ("pranchas_total", "pranchas_conferidas")))


def leitura_de(a):
    if not a:
        return ""
    prof = texto(a.get("profundidade")).strip().lower() or profundidade_de(a)
    if prof.startswith("triag"):
        return "análise geral pendente"
    if (a.get("_anterior") or "parcial" in prof or cobertura_com_lacunas(a)
            or RE_LEITURA_FALTOU.search(sem_acento_txt(texto(a.get("confianca"))))):
        return "parcial"
    return "completa"


ROTULO_PROFUNDIDADE = {"triagem": "🧠 análise geral pendente", "completa": "🧠 análise geral", "minuciosa": "🔬 análise detalhada",
                       "minuciosa parcial": "⚠️ análise detalhada parcial"}
ICONE_STATUS = {"conforme": "✅", "atencao": "⚠️", "nao_conforme": "❌", "nao_verificavel": "❔"}


def notas_revisao(rev):
    """Conformidade (entre os verificáveis) e cobertura (verificáveis / total), calculadas aqui, não pelo modelo."""
    itens = [i for i in rev.get("itens", []) if i.get("status") in ICONE_STATUS]
    verif = [i for i in itens if i["status"] != "nao_verificavel"]
    pontos = sum(1.0 if i["status"] == "conforme" else 0.5 if i["status"] == "atencao" else 0.0 for i in verif)
    conf = round(100 * pontos / len(verif)) if verif else None
    cob = round(100 * len(verif) / len(itens)) if itens else None
    return conf, cob, itens


def sem_seinfra(t):
    return texto(t).replace("SEINFRA/", "").strip()


# Unidades que normalmente só repassam a demanda à GEREST: o cabeçalho volta no histórico até quem pediu.
UNIDADES_REPASSE = ("SUPOSI",)


def sigla(t):
    m = re.search(r"\b(?!SEI\b)([A-Z]{3,}[A-Z0-9]*)\b", sem_seinfra(t))
    return m.group(1) if m else ""


def e_repasse(t):
    return sigla(t) in UNIDADES_REPASSE


def sem_dado(t):
    """Texto que o modelo usa quando não sabe ("não verificável", "—")."""
    t = texto(t)
    return not t or bool(re.search(r"n[aã]o (verific|identific|informad|consta)|^[—–-]+$|^\?$", t, re.I))


def cadeia_de_remessas(reg, ate=None):
    """Quem mandou o processo a quem, voltando a partir da chegada à GEREST (antes de ate, se informado):
    lista de (unidade remetente, data), da mais antiga para a mais recente."""
    rem = []
    for x in reg.get("andamentos", []):
        m = re.search(r"remetido pela unidade\s+([^\s,;]+)", x.get("descricao", ""), re.I)
        d = data_flex(x.get("data", ""))
        if m and d and x.get("unidade"):
            rem.append((d, m.group(1).rstrip("."), x["unidade"]))
    cadeia, atual, limite = [], sei_un(), ate
    for _ in range(10):
        antes = [r for r in rem if r[2] == atual and (limite is None or r[0] <= limite)]
        if not antes:
            break
        d, de, _ = max(antes, key=lambda r: r[0])
        if any(c[0] == de for c in cadeia) or de == sei_un():
            break
        cadeia.insert(0, (de, d))
        atual, limite = de, d
    return cadeia


def origem_da_demanda(reg, a, t):
    """Quem fez o pedido que trouxe o processo à GEREST, pulando quem só repassou (UNIDADES_REPASSE):
    1) o trâmite da análise ou da revisão; 2) a unidade que gerou o documento do pedido; 3) a cadeia de remessas;
    4) a unidade que autuou o processo."""
    if not sem_dado(t.get("origem")) and not e_repasse(t.get("origem")):
        return sem_seinfra(t.get("origem"))
    pedido = re.sub(r",\s*de\s+\d{2}/\d{2}/\d{4}$", "", texto((a or {}).get("documento_pedido")))
    num = re.search(r"\((\d{6,9})\)", pedido) or re.search(r"\b(\d{6,9})\b", pedido)
    if num:
        doc = next((d for d in reg.get("documentos", []) if num.group(1) in d.get("nome", "")), None)
        un = sem_seinfra((doc or {}).get("unidade_geradora"))
        if un and not e_repasse(un) and un != sem_seinfra(sei_un()):
            return f"{un} · {pedido}"
    s = reg.get("saida") or {}
    ate = data_flex(s.get("data", "")) if not reg.get("em_caixa", True) else None
    cadeia = cadeia_de_remessas(reg, ate)
    for un, d in reversed(cadeia):
        if not e_repasse(un):
            return f"{sem_seinfra(un)} (enviou em {d:%d/%m/%Y})"
    if not sem_dado(t.get("origem")):
        return sem_seinfra(t.get("origem"))
    return pedido or sem_seinfra(reg.get("origem_unidade"))


def tramite_do_processo(reg, a, rev=None):
    """Trâmite para o cabeçalho de qualquer cartão: {resumo, origem, de, para, quem, quando, observacao, saiu}.
    Vem do "tramite" da revisão da saída (processo que saiu) ou da análise; o que faltar sai da coleta
    (saída registrada no estado/, remetente e chegada, documento do pedido, autuação)."""
    saiu = not reg.get("em_caixa", True)
    ta = dict((a or {}).get("tramite") or {})
    tr = dict((rev or {}).get("tramite") or {}) if saiu else {}
    t = {**ta, **{k: v for k, v in tr.items() if v}}
    for k in ("origem", "de", "para"):
        if sem_dado(t.get(k)):
            t[k] = ""
    r = {"resumo": texto(t.get("resumo")),
         "origem": origem_da_demanda(reg, a, t),
         "de": sem_seinfra(t.get("de")) or sem_seinfra(reg.get("remetente_unidade")),
         "observacao": texto(t.get("observacao")), "saiu": saiu, "para": ""}
    if saiu:
        s = reg.get("saida") or {}
        como = texto(s.get("como") or s.get("acao"))
        destino = sem_seinfra(s.get("destino"))
        atual = sem_seinfra(reg.get("unidade_atual")) if reg.get("unidade_atual") != sei_un() else ""
        r["para"] = (destino or (f"concluído na {un()}" if "conclu" in como.lower() else "")
                     or (sem_seinfra(tr.get("para")) if not sem_dado(tr.get("para")) else "") or atual)
        r["como"] = como
        r["sem_consulta"] = "não foi possível consultar" in texto(s.get("acao"))
        r["quem"] = nome_curto(texto(tr.get("enviado_por")) or s.get("usuario_nome") or s.get("usuario") or "")
        r["quando"] = texto(tr.get("enviado_em")) or texto(s.get("data"))[:10]
    else:
        r["quem"] = nome_curto(reg.get("remetente_nome") or "") or texto(reg.get("remetente_usuario"))
        r["quando"] = texto(reg.get("data_chegada"))[:10]
    return r


tramite_da_saida = tramite_do_processo


def linhas_do_tramite(t, tam_resumo=300):
    """Cabeçalho padrão dos cartões: o que aconteceu, de onde veio o pedido, o caminho e quem enviou e quando."""
    linhas = []
    if t.get("resumo"):
        linhas.append(f"📝 <i>{h(curto(t['resumo'], tam_resumo))}</i>")
    if t.get("origem"):
        linhas.append(f"📄 Pedido original: <b>{h(curto(t['origem'], 120))}</b>")
    concluido = (t.get("para") or "").lower().startswith("conclu")
    fim = ("concluído" if concluido else sigla(t.get("para")) or t.get("para")) if t.get("saiu") else ""
    caminho = []
    for x in (sigla(t.get("origem")), t.get("de"), un(), fim):
        if x and (not caminho or caminho[-1] != x):
            caminho.append(x)
    if len(caminho) > 1:
        partes = [f"<b>{h(x)}</b>" for x in caminho]
        if not t.get("saiu"):
            partes[-1] += " <i>(está aqui)</i>"   # está na GEREST
        linhas.append("📍 " + " → ".join(partes))
    if t.get("saiu"):
        if concluido:
            verbo = f"✅ <b>Concluído na {un()}</b>"
        elif "sobrest" in (t.get("como") or "").lower():
            verbo = f"⏳ <b>Sobrestado na {un()}</b>"
        elif t.get("para"):
            verbo = f"📤 Foi para <b>{h(t['para'])}</b>"
        else:
            verbo = "📤 Destino ainda não identificado" + (
                " (não consegui consultar a saída; tento de novo na próxima atualização da caixa)" if t.get("sem_consulta") else "")
        linhas.append(verbo + (f" · enviado por <b>{h(t['quem'])}</b>" if t.get("quem") and not concluido else
                               f" por <b>{h(t['quem'])}</b>" if t.get("quem") else "")
                      + (f" em {h(t['quando'])}" if t.get("quando") else ""))
    elif t.get("quem") or t.get("quando"):
        verbo = f"📤 Enviado à {un()}" + (f" pela {h(t['de'])}" if t.get("de") else "")
        linhas.append(verbo + (f" por <b>{h(t['quem'])}</b>" if t.get("quem") else "")
                      + (f" em {h(t['quando'])}" if t.get("quando") else ""))
    if t.get("observacao"):
        linhas.append(f"💬 <i>{h(curto(t['observacao'], 200))}</i>")
    return linhas


def revisao_de(pasta):
    """(revisão, eh_anterior) para manter cartão e Markdown sincronizados."""
    if not pasta:
        return {}, False
    rev = ler_json(pasta / "revisao.json")
    if rev:
        return rev, False
    ant = ler_json(pasta / "revisao_anterior.json")
    return (ant, True) if ant else ({}, False)


def revisao_cartao(numero):
    """Cartão da revisão processual (revisao.json do processo)."""
    pasta, reg, a, _ = carregar(numero)
    if not pasta:
        return None
    rev, eh_anterior = revisao_de(pasta)
    if not rev:
        return None
    conf, cob, itens = notas_revisao(rev)
    cor = lambda v: "🟢" if v is not None and v >= 85 else ("🟡" if v is not None and v >= 60 else "🔴")
    saida = rev.get("contexto") == "saida" or bool(rev.get("tramite"))
    linhas = ["📤 <b>Revisão da saída</b>" if saida else "🔎 <b>Revisão processual</b>",
              identificacao_processo(reg.get("numero") or numero, dados=reg, analise=a, com_origem=True)]
    if eh_anterior:
        linhas.append("⚠️ <i>Revisão anterior: houve novidade no processo depois dela. Faça uma nova revisão para atualizar.</i>")
    if saida:
        tramite = tramite_da_saida(reg, a, rev)
        destino = tramite.get("para") or (rev.get("tramite") or {}).get("para")
        if destino and str(destino).lower().startswith("concluído"):
            linhas.append(f"Concluído na {h(un())}")
        elif destino:
            linhas.append(f"Destino · {h(destino)}")
    if rev.get("conclusao"):
        linhas.append(f"📋 <b>Conclusão</b>\n{h(curto(rev['conclusao'], 390))}")
    recs = [str(x) for x in rev.get("recomendacoes") or [] if str(x).strip()]
    if recs:
        linhas.append(f"<b>Recomendação</b>\n{h(curto(recs[0], 180))}")
    detalhes = [f"Conformidade entre os itens verificáveis · {str(conf) + ' %' if conf is not None else 'Sem dados'}",
                f"Itens que pude verificar · {str(cob) + ' %' if cob is not None else 'Sem dados'}"]
    if saida:
        detalhes.extend(linhas_do_tramite(tramite_da_saida(reg, a, rev)))
    if cob is not None and cob < 60:
        detalhes.append("⚠️ <i>Cobertura baixa: a conformidade vale para pouca coisa. Faltam documentos ou dados legíveis.</i>")
    por_eixo = {}
    for i in itens:
        por_eixo.setdefault(i.get("eixo", "Geral"), []).append(i)
    for eixo, lista in por_eixo.items():
        cont = {k: sum(1 for i in lista if i["status"] == k) for k in ICONE_STATUS}
        detalhes.append("")
        detalhes.append(f"<b>{h(eixo)}</b>  " + " ".join(f"{ICONE_STATUS[k]}{n}" for k, n in cont.items() if n))
        problemas = [i for i in lista if i["status"] in ("nao_conforme", "atencao")][:6]
        for i in problemas:
            detalhes.append(f"{ICONE_STATUS[i['status']]} {h(curto(i.get('item', ''), 110))}"
                          + (f" — <i>{h(curto(i.get('comentario', ''), 140))}</i>" if i.get("comentario") else ""))
    detalhes.extend(f"• {h(curto(x, 180))}" for x in recs[1:])
    titulo = "<blockquote expandable><b>Detalhes da revisão</b>"
    linhas.append(limitar_itens(titulo, detalhes, 3700 - len("\n".join(linhas))) + "</blockquote>")
    linhas.append("<i>Relatório completo no arquivo. A responsabilidade técnica continua de quem assina.</i>")
    return {"texto": "\n".join(linhas), "conformidade": conf, "cobertura": cob, "pasta": str(pasta)}


def revisao_markdown(numero):
    """Relatório completo da revisão, em Markdown (para baixar)."""
    pasta, reg, a, _ = carregar(numero)
    rev, eh_anterior = revisao_de(pasta)
    if not rev:
        return ""
    conf, cob, itens = notas_revisao(rev)
    from sei_relatorio import campos_assunto_processo
    numero = reg.get("numero") or numero
    campos = campos_assunto_processo(numero, dados=reg, analise=a, completo=True)
    ident = " - ".join(filter(None, (f"**{numero}**", *(campos or ())[:2])))
    titulo = "Revisão da saída" if rev.get("contexto") == "saida" or rev.get("tramite") else "Revisão processual"
    conformidade = f"{conf} %" if conf is not None else "Sem dados"
    cobertura = f"{cob} %" if cob is not None else "Sem dados"
    md = [f"# {titulo}", "", ident, ""]
    if eh_anterior:
        md += ["> **Aviso:** esta é a revisão anterior. Houve movimentação no processo depois dela.", ""]
    md += [f"- Contexto: {rev.get('contexto', 'processo')} · checklist: {rev.get('checklist', '')}",
          f"- Revisado em: {rev.get('revisado_em', '')}",
          f"- **Conformidade:** {conformidade} · **Cobertura:** {cobertura}", "",
          "| Situação | Eixo | Item | Evidência | Norma | Comentário |", "|---|---|---|---|---|---|"]
    for i in itens:
        md.append("| " + " | ".join(str(x).replace("|", "/").replace("\n", " ") for x in (
            ICONE_STATUS[i["status"]], i.get("eixo", ""), i.get("item", ""), i.get("evidencia", ""),
            i.get("norma", ""), i.get("comentario", ""))) + " |")
    if rev.get("conclusao"):
        md += ["", "## Conclusão", "", rev["conclusao"]]
    if rev.get("recomendacoes"):
        md += ["", "## Recomendações", ""] + [f"- {x}" for x in rev["recomendacoes"]]
    md += ["", "_Apoio à supervisão técnica. Não substitui a análise e a responsabilidade técnica de quem assina._"]
    return "\n".join(md)


def documento_cartao(numero, ordem):
    """Cartão de um documento: o que é, situação, tamanho, imagens e a análise (ou um trecho)."""
    pasta, reg, a, _ = carregar(numero)
    if not pasta:
        return None
    d = next((x for x in reg.get("documentos", []) if str(x.get("ordem")) == str(ordem)), None)
    if not d:
        return None
    nome = re.sub(r"\s+", " ", d.get("nome", ""))
    linhas = [f"{icone_documento(d)} <b>{h(nome)}</b>", f"📄 {h(reg.get('numero', ''))} · documento {d['ordem']}"]
    info = []
    if d.get("data"):
        info.append(h(d['data']))
    if d.get("unidade_geradora"):
        info.append(f"de {h(d['unidade_geradora'].replace('SEINFRA/', ''))}")
    if eh_interno(d):
        por = "; ".join(nome_curto(x.strip()) for x in (d.get("assinado_por") or "").split(";") if x.strip())
        info.append(f"assinado{' por ' + h(por) if por else ''}"
                    if d.get("assinado") else "sem assinatura")
    if info:
        linhas.append("📅 " + " · ".join(info))
    from sei_classes import ROTULO
    cat = categoria_de(d)                       # documento do SEI já se identifica pela linha de assinatura acima
    tec = [] if cat == "ato" else [ROTULO.get(cat, "anexo")]
    tec.append(formato_doc(d))
    tec = [x for x in tec if x]
    if d.get("tamanho"):
        tec.append(tamanho_txt(d["tamanho"]))
    if d.get("imagens"):
        tec.append(f"{plural(len(d['imagens']), 'página')} em imagem para a análise")
    if tec:
        linhas.append(" · ".join(tec))
    estado_leitura = {"sem_acesso": "🔒 sem acesso para a unidade", "fora_do_pdf": "🔒 fora do PDF (sem assinatura de outra unidade)",
                      "cancelado": "✖️ cancelado", "nao_abriu": "🔒 não abriu", "digitalizado": "📎 digitalizado (imagem)"}
    if d.get("tipo") in estado_leitura:
        linhas.append(estado_leitura[d["tipo"]])
    an = ler_json(pasta / "analises_docs" / f"{int(d['ordem']):03d}.json")
    if not isinstance(an, dict):
        an = {}
    elif "id_documento" in an:
        if an["id_documento"] != d.get("id") or an.get("versao_texto") != d.get("versao_texto"):
            an = {}
    elif d.get("id") in (reg.get("documentos_editados") or []):
        an = {}
    if an:
        linhas += ["", "🧠 <b>Análise do documento</b>"]
        if an.get("resumo"):
            linhas.append(h(curto(an["resumo"], 500)))
        for rot, chave in (("📌 Pontos", "pontos"), ("🧮 Valores", "valores"), ("📅 Prazos", "prazos")):
            itens = [str(x) for x in (an.get(chave) or []) if str(x).strip()]
            if itens:
                linhas.append(f"<b>{rot}</b>\n" + "\n".join(f"• {h(curto(x, 160))}" for x in itens[:6]))
        if an.get("relacao_pedido"):
            linhas.append(f"📄 <i>Relação com o pedido: {h(curto(an['relacao_pedido'], 220))}</i>")
    else:
        arq = pasta / "documentos" / d.get("arquivo", "")
        texto_doc = arq.read_text(encoding="utf-8", errors="ignore") if arq.is_file() else ""
        texto_doc = texto_doc.split("=" * 70, 1)[-1].strip()
        texto_doc = re.sub(r"--- página \d+ ---", "", texto_doc)
        if texto_doc and not texto_doc.startswith("[Sem acesso"):
            linhas += ["", "📄 <b>Trecho</b> <i>(toque para abrir)</i>",
                       f"<blockquote expandable>{h(curto(texto_doc, 1500))}</blockquote>",
                       "<i>Para um resumo, toque em Analisar este documento.</i>"]
    # Assinável pelo robô: documento interno, não cancelado, de processo na caixa, e (a) sem assinatura ou
    # (b) gerado pela própria unidade, mesmo que já assinado por um colega (coassinatura: despacho do analista
    # que o gerente também assina). Unidade: a do processo; o documento é dela pelo histórico ou pela árvore.
    unidade = (reg.get("unidade") or "").upper()
    da_unidade = bool(unidade) and unidade in ((d.get("unidade_geradora") or "").upper(), (d.get("sigla") or "").upper())
    assinado = bool(d.get("assinado")) or bool(d.get("assinado_arvore"))
    assinavel = eh_interno(d) and d.get("tipo") not in ("cancelado",) \
        and d.get("situacao_arvore") != "cancelado" and reg.get("em_caixa", True) and (not assinado or da_unidade)
    return {"texto": "\n".join(linhas), "digitos": so_digitos(reg.get("numero", "")), "ordem": d["ordem"],
            "nome": nome, "tem_analise": bool(an), "assinavel": assinavel, "coassinatura": assinavel and assinado,
            "da_unidade": da_unidade, "assinado_por": d.get("assinado_por", "")}


# ------------------------------------------------------------ a caixa inteira


def ultima_varredura_completa():
    """Pasta do dia da última varredura completa (a que tem _indice.tsv)."""
    dias = sorted(caixa_dir().glob("????-??-??"), reverse=True) if caixa_dir().exists() else []
    return next((d for d in dias if (d / "_indice.tsv").exists()), None)


def pasta_vigente_da_caixa(numero):
    """Resolve um item para escrita. Um estado existente prevalece sobre a varredura."""
    arq = _arquivo_estado_processo(numero)
    if arq.exists() or arq.is_symlink():
        estado = ler_json(arq) if not arq.is_symlink() else None
        if not isinstance(estado, dict) or not estado.get("em_caixa", True):
            return None
        # 2026-12-10: a mesma pasta de pastas_da_caixa (última coleta completa); a listagem mais nova não a invalida,
        # senão quase toda a GEREST (listada todo dia, coletada por inteiro só quando muda) ficava de fora.
        origem = estado.get("pasta") or estado.get("pasta_lista")
        if estado.get("sem_coleta"):
            return None
        if isinstance(origem, str) and origem and (Path(origem) / "dados.json").is_file():
            return Path(origem)
        return None
    ultima = ultima_varredura_completa()
    if ultima:
        chave = so_digitos(numero)
        candidatas = [p for p in ultima.iterdir() if so_digitos(p.name) == chave and (p / "dados.json").is_file()]
        if len(candidatas) == 1:
            return candidatas[0]
    return None


def pastas_da_caixa(incluir_saidos=False, *, ao_erro=None):
    """Pasta da coleta mais recente de cada processo da caixa (uma por processo):
    1) estado/: a última coleta completa ("pasta") ou, para os que só foram listados
       (não visualizados ou com erro), a pasta da lista ("pasta_lista");
    2) processos da última varredura completa que ainda não têm estado/ (versões antigas
       não registravam os não visualizados)."""
    pastas, vistos = [], set()
    raiz_caixa = caixa_dir().resolve()
    for arq in sorted(estado_dir().glob("*.json")) if estado_dir().exists() else []:
        if arq.name.startswith("_"):
            continue
        e = ler_json(arq)
        if not isinstance(e, dict):  # 13/12/2026 (dono): pode haver uma fila econômica legada.
            continue
        d = so_digitos(e.get("numero", "") or arq.stem)
        vistos.add(d)
        if e.get("em_caixa") is False and not incluir_saidos:
            continue
        for chave in ("pasta", "pasta_lista"):
            pasta = _pasta_do_estado(e, chave, d, raiz_caixa)
            if pasta:
                pastas.append(pasta)
                break
    ultima = ultima_varredura_completa()
    if ultima:
        for pasta in sorted(ultima.iterdir()):
            if pasta.is_dir() and so_digitos(pasta.name) not in vistos and (pasta / "dados.json").exists():
                try:
                    dados = ler_json_objeto(pasta / "dados.json")
                except (OSError, ValueError) as erro:
                    if ao_erro:
                        ao_erro(pasta.name, erro)
                    continue
                if dados.get("em_caixa", True):
                    pastas.append(pasta)
    return pastas


# Arquivos de controle que o robô regrava o tempo todo em estado/ e que não entram na lista da caixa. Contá-los anulava
# o cache da GEREST a cada poucos segundos (29/12/2026).
ESTADO_FORA_DA_CAIXA = {"_minha_fila.json", "_execucao.json", "_chrome_teto.json", "_progresso_fixado.json", "_visibilidade_registros.json",
                        "_relacionados_caixas.json", "_rotina.json", "_uso_noite_resumo.json", "_cotas"}
VALIDADE_RAPIDA = 900                  # s: a tela usa a lista guardada por até este tempo enquanto a nova é montada


def _assinatura_caixa():
    """(o que as pessoas mudam: _prazos, _gestao, _distribuicao…; as coletas): muda quando um deles é regravado."""
    ed = estado_dir()
    try:
        escolhas = processos = 0
        for e in os.scandir(ed):
            if e.name in ESTADO_FORA_DA_CAIXA or e.name.endswith(".tmp"):
                continue
            if e.name.startswith("_"):
                escolhas += e.stat().st_mtime_ns
            else:
                processos += e.stat().st_mtime_ns
        return (str(ed), escolhas), (processos, caixa_dir().stat().st_mtime_ns)
    except OSError:
        return None


def processos_na_caixa(rapido=False):
    """Processos na caixa (cada um pela coleta mais recente), com cache de 30 s por unidade.
    O cache fica em sei_unidades porque sei_bot.modulo_resumo() recarrega este módulo a cada chamada.
    rapido (29/12/2026, dono): para as telas. Mostra na hora a lista guardada e monta a nova em segundo plano; o que a
    pessoa acabou de mudar (prazo, etapa, distribuição) é sempre relido antes."""
    cache = sei_unidades.__dict__.setdefault("_CACHE_CAIXA", {})
    chave, ass = str(estado_dir()), _assinatura_caixa()
    ent = cache.get(chave)
    if ass and ent and ent[0]:
        idade = time.time() - ent[1]
        if ent[0] == ass and idade < 30:
            return copy.deepcopy(ent[2])
        if rapido and ent[0][0] == ass[0] and idade < VALIDADE_RAPIDA:
            _montar_depois(chave)
            return copy.deepcopy(ent[2])
    return copy.deepcopy(montar_caixa(indice_pronto=rapido))


def montar_caixa(indice_pronto=False):
    """Monta a lista e a guarda, salvo se outra montagem começada depois já guardou a dela."""
    cache = sei_unidades.__dict__.setdefault("_CACHE_CAIXA", {})
    chave, ass, inicio = str(estado_dir()), _assinatura_caixa(), time.time()
    linhas = _processos_na_caixa(indice_pronto=indice_pronto)
    if chave not in cache or cache[chave][1] <= inicio:
        cache[chave] = (ass, inicio, linhas)           # vale desde o começo: o que mudou no meio pede outra montagem
    return linhas


def _montar_depois(chave):
    """Uma montagem por caixa de cada vez, fora do pedido da pessoa."""
    montando = sei_unidades.__dict__.setdefault("_CAIXA_MONTANDO", set())
    if chave in montando:
        return
    montando.add(chave)
    sigla = sei_unidades.ativa()

    def montar():
        try:
            with sei_unidades.usar(sigla):
                montar_caixa(indice_pronto=True)
        except Exception as e:
            print(f"(caixa em segundo plano: {e})", file=sys.stderr, flush=True)
        finally:
            montando.discard(chave)
    try:
        threading.Thread(target=montar, daemon=True).start()
    except RuntimeError:                                 # sem thread livre: a próxima tela tenta de novo
        montando.discard(chave)


def _processos_na_caixa(indice_pronto=False):
    """indice_pronto: usa o índice de busca como está. Refazê-lo relê o texto dos processos coletados de novo e, depois da
    leitura da noite, são todos: prendia o primeiro botão do dia por minutos (29/12/2026)."""
    linhas = []
    try:
        import sei_busca
        indice = (sei_busca.carregar_indice() if indice_pronto else sei_busca.atualizar_indice()).get("processos", {})
    except Exception:
        sei_busca, indice = None, {}
    prazos, gestao = ler_prazos(), ler_gestao()
    for pasta, reg, a, origem in registros_da_caixa(pastas_da_caixa()):
        chaves = sei_busca.juntar_chaves(a, indice.get(pasta.name, {})) if sei_busca else None
        v = valores_das_colunas(reg, a, origem, chaves)
        v["_espec"] = reg.get("especificacao", "")
        v["_dias"] = int(v["Dias na unidade"]) if v["Dias na unidade"].isdigit() else -1
        v["_andamento"] = bool(reg.get("houve_andamento"))
        v["_prio"] = prioridade_de(a, reg)
        v["_pedido"] = str((a or {}).get("pedido") or "")
        v["_conf"] = next((n for n in ("alta", "média", "baixa")
                           if sem_acento_txt(str((a or {}).get("confianca", ""))).strip().startswith(sem_acento_txt(n))), "")
        v["_leitura"] = leitura_de(a)
        v["_tipo_leitura_inicial"] = tipo_leitura_inicial(a)
        v["_nao_vis"] = bool(reg.get("nao_visualizado")) and not reg.get("andamentos")
        v["_fora_comp"] = fora_da_competencia(a) or ""
        v["_erro"] = bool(reg.get("_erro_lista")) or (
            "Erro na coleta" in (reg.get("observacao") or "") and not reg.get("andamentos"))
        v["_anterior"] = bool(a.get("_anterior"))
        v["_coletado"] = reg.get("coletado_em", "")
        v["_assinar"] = assinatura_pendente(reg)
        v["_prazo"] = prazo_de(pasta.name, prazos)
        # 29/12/2026 (dono): a coluna de exibição pode trazer a atribuição histórica.
        v["_atribuido_a"] = (reg.get("atribuido_a") or "").strip()
        v["_prioridade_motivo"] = texto(a.get("prioridade_motivo")).lower()
        pe = a.get("prazo_externo")
        v["_prazo_externo"] = _parse_data_ext(pe.get("prazo")) if isinstance(pe, dict) else None
        gs = gestao_de(pasta.name, reg, a, gestao)
        v["_etapa"], v["_etapa_auto"], v["_etapa_desde"], v["_resp"] = gs["etapa"], gs["auto"], gs["desde"], gs["responsavel"]
        # Uma escolha na gestão é independente da atribuição no SEI, inclusive a remoção manual.
        if "responsavel" not in gestao.get(so_digitos(pasta.name), {}) and not v["_nao_vis"]:
            v["_resp"] = atribuido(v)
        v["_historico"] = gs["historico"]
        v["_pasta"] = pasta.name
        ands = reg.get("andamentos") or []
        v["_ult_and"] = ands[0] if ands and isinstance(ands[0], dict) else {}   # o mais recente vem primeiro
        linhas.append(v)
    ordem = ordem_da_caixa()
    if ordem:                                    # a mesma ordem da caixa no SEI (Recebidos, depois Gerados)
        fim = len(ordem)
        linhas.sort(key=lambda v: (ordem.get(so_digitos(v["Processo"]), fim), ORDEM_PRIORIDADE.get(v["_prio"], 3)))
    else:                                        # coleta antiga, sem a ordem gravada: prioridade e tempo
        linhas.sort(key=lambda v: (ORDEM_PRIORIDADE.get(v["_prio"], 3), -v["_dias"]))
    return linhas


def ordem_da_caixa():
    """{dígitos do processo: posição} da última leitura da caixa no SEI (estado/_ordem_caixa.json)."""
    d = ler_json(estado_dir() / "_ordem_caixa.json")
    return {so_digitos(x.get("numero", "")): i for i, x in enumerate(d.get("ordem", []))}


def primeira_leitura(pasta_nome):
    """Dia da primeira leitura da caixa em que o processo apareceu (caixa/AAAA-MM-DD/<pasta>): o não visualizado não
    é aberto, então a chegada exata não é conhecida."""
    dias = sorted(d.parent.name for d in caixa_dir().glob(f"*/{pasta_nome}") if d.is_dir())
    try:
        return datetime.strptime(dias[0], "%Y-%m-%d") if dias else None
    except ValueError:
        return None


def chegou_txt(v):
    if v["_dias"] >= 0:
        n = v["_dias"]
        return "📥 Chegou hoje" if n == 0 else f"📥 Chegou há {plural(n, 'dia')}"
    dt = primeira_leitura(v.get("_pasta", "")) if v.get("_pasta") else None
    if not dt:
        return ""
    n = dias_ate_hoje(dt)
    quando = "hoje" if n <= 0 else f"há {plural(n, 'dia')}"
    return f"📥 Na caixa desde {dt:%d/%m} ({quando})"


def andamento_breve(a):
    """'Processo recebido na unidade · 26/11 07:32 · GEREST' (uma linha)."""
    if not a:
        return ""
    desc = re.sub(r"\s+", " ", str(a.get("descricao") or "")).strip()
    for padrao, troca in ANDAMENTO_CURTO:
        novo = re.sub(padrao, troca, desc, count=1, flags=re.I)
        if novo != desc:
            desc = novo
            break
    desc = desc[:1].upper() + desc[1:]
    data_ = str(a.get("data") or "")[:16]
    data_ = data_[:5] + data_[10:] if re.match(r"\d{2}/\d{2}/\d{4}", data_) else data_
    uni = str(a.get("unidade") or "").split("/")[-1]
    return " · ".join(x for x in (curto(desc, 140), data_, uni) if x)


def nome_botao(numero, classe="", espec="", pedido="", limite=24):
    """Rótulo do botão que abre o cartão (04/12/2026, dono): o empreendimento (projeto) ou quem pediu; sem eles,
    o fim do número."""
    quem = "" if eh_projeto(classe) else solicitante_do_pedido(pedido or "")
    nome = re.sub(r"^Servidora?\s+", "", (quem or (espec or "").partition(" - ")[2] or espec or "").strip())
    nome = nome or formatar_numero(numero)[-9:]
    return nome if len(nome) <= limite else nome[:limite - 1].rstrip() + "…"


CONFIANCA = {"alta": "🟢🟢🟢 alta", "média": "🟡🟡⚪ média", "baixa": "🔴⚪⚪ baixa"}


def linha_da_lista(v):
    """Um processo da caixa no modelo de entrada do relatório das chefias (04/12/2026, dono): blocos separados por
    linha em branco: identificação, situação, do que se trata e confiança da análise."""
    situacao = []
    if v.get("_prio") in ICONE_PRIORIDADE:
        situacao.append(f"{ICONE_PRIORIDADE[v['_prio']]} Prioridade {h(v['_prio'].replace('media', 'média'))}")
    if prazo_urgente(v.get("_prazo")):
        situacao.append(f"📅 {h(prazo_txt(v['_prazo']).split(' · ')[0])}")
    chegou = chegou_txt(v)
    if chegou:
        situacao.append(chegou)
    if v.get("_nao_vis"):                    # ainda não recebido na unidade: nada de atribuição
        situacao.append("🆕 Não visualizado (ainda não recebido na unidade)")
    else:
        situacao.append(f"👤 Atribuído a {h(atribuido(v))}" if atribuido(v) else "👤 Sem atribuição")
    if v.get("_assinar"):
        situacao.append("✍️ Aguardando assinatura")
    if v.get("_fora_comp"):
        situacao.append(f"📤 Fora da competência → {h(v['_fora_comp'])}")
    if v.get("_erro"):
        situacao.append("⚠️ Erro na leitura do SEI")
    if v.get("_anterior"):
        situacao.append("🔄 Análise anterior · há novidades a analisar")
    if v.get("_andamento"):
        breve = andamento_breve(v.get("_ult_and"))
        situacao.append("📋 Novo andamento" + (f": <i>{h(breve)}</i>" if breve else ""))
    blocos = [bloco_id(v["Processo"], v.get("Classificação", ""), v.get("_espec", ""), v.get("Pedido", ""),
                       espacado=True), "\n".join(situacao)]
    pedido = v.get("_pedido") or v.get("Pedido")         # sem a referência do documento na frente (como no relatório)
    if pedido:
        blocos.append(f"📌 <b>Do que se trata</b>\n<i>{h(curto(pedido, 220))}</i>")
    confianca = CONFIANCA.get(v.get("_conf"))
    leitura = v.get("_leitura")
    if confianca or leitura:
        blocos.append("\n".join(x for x in (f"🎯 Confiança da análise: {confianca}" if confianca else "",
                                            f"📖 Leitura: {leitura}" if leitura else "") if x))
    return "\n\n".join(blocos)


def sem_acento_txt(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


# ------------------------------------------------------------ caixa em páginas (botões)
POR_PAGINA = 8                  # processos por página no /caixa, no máximo (2026-11-26.6: blocos espaçados)
TAM_PAGINA = 3300               # caracteres do corpo: o N.enviar tira o HTML acima de 4000 (links e negrito somem)


def paginar_por_tamanho(blocos, maximo=POR_PAGINA, limite=TAM_PAGINA):
    """[(início, fim)] de cada página: até `maximo` blocos e até `limite` caracteres (contando os divisores)."""
    grupos, ini, tam = [], 0, 0
    for i, b in enumerate(blocos):
        extra = len(b) + (len(ENTRE_ITENS) if i > ini else 0)
        if i > ini and (i - ini >= maximo or tam + extra > limite):
            grupos.append((ini, i))
            ini, extra = i, len(b)
            tam = 0
        tam += extra
    if blocos:
        grupos.append((ini, len(blocos)))
    return grupos
# ⚖️ Demanda do MP, da Justiça ou de órgão de controle: só na origem, no pedido e na classificação (no resto da
# análise, "MPa" de concreto e a CGM certificando empenho davam falso positivo).
EXTERNO_TXT = re.compile(r"minist[eé]rio p[uú]bl?i?co|promotoria|procuradoria da rep[uú]blica|tribunal|controladoria|"
                         r"judici[aá]rio|judicial|\bvara\b|intima[cç][aã]o|mandado|a[cç][aã]o civil|defensoria p[uú]blica|"
                         r"diligência de órgão de controle", re.I)
EXTERNO_SIGLA = re.compile(r"\b(?:MP|MPGO|MPF|MPT|TCM|TCE|TCU|TJGO|TRF1|CGU|CGM|PGM/PJUD)\b")   # maiúsculas: "MPa" fica de fora


def demanda_externa(v):
    t = " | ".join(str(v.get(k) or "") for k in ("Classificação", "Origem", "Pedido"))
    return bool(EXTERNO_TXT.search(t) or EXTERNO_SIGLA.search(t))


FILTROS_RAPIDOS = {             # filtros dos botões (não dependem de palavras)
    "@externo": ("⚖️ MP, Justiça e órgãos de controle", demanda_externa),
    "@alta": ("🔴 Alta", lambda v: v["_prio"] == "alta"),
    "@media": ("🟡 Média", lambda v: v["_prio"] in ("média", "media")),
    "@baixa": ("🟢 Baixa", lambda v: v["_prio"] == "baixa"),
    "@sem_analise": ("🧠 Sem análise", lambda v: not v["Classificação"] and not v.get("_nao_vis")),
    "@nao_vis": ("📩 Não visualizados", lambda v: v.get("_nao_vis")),
    "@fora": ("📤 Fora da competência", lambda v: bool(v.get("_fora_comp"))),
    "@sem_atribuicao": ("⭕ Sem atribuição", lambda v: not atribuido(v)),
    "@novos": ("🆕 Novos e recém-chegados", lambda v: v["Situação"].startswith(("Novo", "Recém"))),
    "@andamento": ("📝 Com andamento novo", lambda v: v["_andamento"]),
    "@30dias": ("⏱️ Há mais de 30 dias", lambda v: v["_dias"] > 30),
    "@assinar": ("✍️ Aguardando assinatura", lambda v: bool(v.get("_assinar"))),
    "@prazo": ("📅 Prazo vencido ou vencendo", lambda v: prazo_urgente(v.get("_prazo"))),
    **{f"@et_{k}": (rot, (lambda k: lambda v: v.get("_etapa") == k)(k)) for k, rot in ETAPAS.items()},
    "@meus": ("👤 Atribuídos a mim", None),      # depende de quem pergunta: atribuido_a_mim(v, eu)
}
PARTICULAS = {"de", "da", "do", "dos", "das", "e"}


def atribuido_a_mim(v, eu):
    """Processo atribuído agora a quem pergunta, pela matrícula ("… (m1526723)") ou, sem ela, pelo nome:
    todos os nomes informados ("Bruno Araújo") têm de estar no nome do SEI ("Bruno Araújo da Silva"), e são
    pelo menos dois. "Sem atribuição: removida por …" não conta (quem removeu não é o dono)."""
    a = v.get("Atribuído a", "")
    if not a or a.lower().startswith("sem atribu") or v.get("_nao_vis"):
        return False
    mat = (eu or {}).get("matricula", "").lower()
    achada = _matricula(a)
    if mat and achada:
        return achada == mat
    nome = [p for p in sem_acento_txt((eu or {}).get("nome", "")).split() if p not in PARTICULAS]
    no_sei = set(sem_acento_txt(re.sub(r"\(.*?\)", " ", a)).split())
    return len(nome) >= 2 and all(p in no_sei for p in nome)


def filtrar_caixa(todas, filtro, eu=None):
    """Filtro = palavras (procuradas em todas as colunas) e/ou filtros rápidos (@alta...).
    eu = {"matricula", "nome"} de quem pergunta, para o @meus."""
    termos = filtro.split()
    rapidos = [t for t in termos if t in FILTROS_RAPIDOS]
    resp = [t[6:].replace("_", " ") for t in termos if t.startswith("@resp=")]   # @resp=Bruno_Araújo
    palavras = [sem_acento_txt(t) for t in termos if t not in FILTROS_RAPIDOS and not t.startswith("@resp=")
                and t.lower() != "tudo"]
    lista = todas
    for r in rapidos:
        lista = [v for v in lista if (atribuido_a_mim(v, eu) if r == "@meus" else FILTROS_RAPIDOS[r][1](v))]
    for nome_r in resp:
        lista = [v for v in lista if v.get("_resp") == nome_r]
    if palavras:
        lista = [v for v in lista if all(p in sem_acento_txt(" ".join(
            str(x) for k, x in v.items() if not k.startswith("_"))) for p in palavras)]
    nome = " + ".join([FILTROS_RAPIDOS[r][0] for r in rapidos] + [f"👤 {x}" for x in resp]
                      + ([" ".join(palavras)] if palavras else []))
    return lista, nome


def linhas_visiveis(linhas, pode_ver):
    return [v for v in linhas if pode_ver(v["Processo"])] if pode_ver is not None else linhas


def caixa_pagina(filtro="", pagina=1, eu=None, *, pode_ver=None):
    """Uma página da caixa (HTML) para editar a mesma mensagem com os botões ◀️ ▶️.
    eu = {"matricula", "nome"} de quem pergunta (filtro 🙋 @meus). Devolve dict: texto, pagina, paginas, total."""
    todas = linhas_visiveis(processos_na_caixa(rapido=True), pode_ver)
    if not todas:
        return {"texto": "📥 Ainda não li a caixa. Toque em 🔄 Atualizar a caixa.", "pagina": 1, "paginas": 1, "total": 0}
    lista, nome = filtrar_caixa(todas, filtro, eu)
    blocos = [linha_da_lista(v) for v in lista]
    grupos = paginar_por_tamanho(blocos)
    paginas = max(1, len(grupos))
    pagina = min(max(1, pagina), paginas)
    prios = {}
    for v in lista:
        prios[v["_prio"] or "sem análise"] = prios.get(v["_prio"] or "sem análise", 0) + 1
    coletas = sorted(v["_coletado"] for v in todas if v["_coletado"])
    try:
        ultima = datetime.fromisoformat(coletas[-1]).strftime("%d/%m %H:%M") if coletas else ""
    except Exception:
        ultima = ""
    nao_vis = sum(1 for v in lista if v.get("_nao_vis"))
    erros = sum(1 for v in lista if v.get("_erro"))
    fora = sum(1 for v in lista if v.get("_fora_comp"))
    topo = [f"📥 <b>Caixa da {un()}</b>" + (f" · <i>{h(nome)}</i>" if nome else ""),
            f"<b>{len(lista)}</b> processos" + (f" de {len(todas)}" if nome else "") + (f" · lida em {ultima}" if ultima else ""),
            "⚠️ " + " · ".join(x for x in (f"{nao_vis} não visualizados" if nao_vis else "",
                                         f"{fora} fora da competência" if fora else "",
                                         f"{erros} com erro na leitura do SEI" if erros else "") if x)
            if nao_vis or fora or erros else "",
            meus_como(eu) if "@meus" in filtro.split() else "",
            "  ".join(f"{ICONE_PRIORIDADE.get(k, '❔')} {n}" for k, n in
                      sorted(prios.items(), key=lambda x: ORDEM_PRIORIDADE.get(x[0], 3))) if lista else ""]
    nao_vis_pag, botoes_pag = [], []
    if not lista:
        corpo = ("🔎 Nenhum processo da caixa está atribuído a você agora." if "@meus" in filtro.split()
                 else "🔎 Nenhum processo com esse filtro.")
    else:
        ini, fim = grupos[pagina - 1]
        corpo = ENTRE_ITENS.join(blocos[ini:fim])
        nao_vis_pag = [v["Processo"] for v in lista[ini:fim] if v.get("_nao_vis")]
        botoes_pag = [(v["Processo"], ICONE_PRIORIDADE.get(v["_prio"], "🗂️"),
                       nome_botao(v["Processo"], v.get("Classificação", ""), v.get("_espec", ""), v.get("_pedido", "")))
                      for v in lista[ini:fim]]
    rodape = f"<i>Página {pagina} de {paginas} · toque no número ou no nome para abrir</i>"
    return {"texto": "\n".join(x for x in topo if x) + ENTRE_ITENS + corpo + ENTRE_ITENS + rodape,
            "pagina": pagina, "paginas": paginas, "total": len(lista),
            "nao_visualizados": nao_vis_pag, "processos": botoes_pag}


PAINEL_GRUPOS = [  # (filtro, rótulo) na ordem de urgência
    ("@prazo", "📅 Prazo vencido ou vencendo"), ("@alta", "🔴 Prioridade alta"),
    ("@assinar", "✍️ Aguardando assinatura"), ("@sem_analise", "🧠 Sem análise"),
    ("@andamento", "📝 Andamento novo"), ("@nao_vis", "📩 Não visualizados"),
    ("@sem_atribuicao", "⭕ Sem atribuição"), ("@30dias", "⏱️ Há mais de 30 dias"),
]


def item_gerencial(v, detalhe, *, pessoas=True):
    numero = v["Processo"]
    dados = {"classe": v.get("Classificação"), "especificacao": v.get("_espec")}
    return "\n".join(x for x in (identificacao_processo(numero, dados=dados), detalhe,
                                 f"👤 {h(v['_resp'])}" if pessoas and v.get("_resp") else "") if x)


def painel(eu=None, *, pode_ver=None):
    """Pendências da caixa em grupos. Devolve (texto HTML, [(filtro, rótulo, quantidade)]) só dos grupos não vazios."""
    todas = linhas_visiveis(processos_na_caixa(rapido=True), pode_ver)
    if not todas:
        return "📥 Ainda não li a caixa.", []
    grupos = [(f, rot, len(filtrar_caixa(todas, f, eu)[0])) for f, rot in PAINEL_GRUPOS]
    grupos = [g for g in grupos if g[2]]
    meus = len(filtrar_caixa(todas, "@meus", eu)[0]) if eu else 0
    linhas = [f"📋 <b>Painel de pendências</b> · {len(todas)} na caixa"]
    linhas += [f"{rot}: <b>{n}</b>" for _, rot, n in grupos]
    if meus:
        linhas.append(f"👤 Atribuídos a você: <b>{meus}</b>")
    urg = sorted((v for v in todas if prazo_urgente(v.get("_prazo"))), key=lambda v: v["_prazo"]["_data"])
    if urg:
        itens = [item_gerencial(v, "📅 " + h(prazo_txt(v["_prazo"])), pessoas=pode_ver is None) for v in urg]
        linhas += ["", limitar_itens("<b>Prazos</b>", itens, 3000, separador=ENTRE_ITENS)]
    linhas += ["", "<i>Toque num grupo para ver a lista.</i>"]
    if meus:
        grupos.insert(0, ("@meus", "👤 Atribuídos a mim", meus))
    return "\n".join(linhas), grupos


def ativos(todas):
    return [v for v in todas if v.get("_etapa") not in ETAPAS_FINAIS]


def carga_por_responsavel(todas):
    c = {}
    for v in ativos(todas):
        if v.get("_resp"):
            c[v["_resp"]] = c.get(v["_resp"], 0) + 1
    return sorted(c.items(), key=lambda x: -x[1])


def estoque_por_etapa(todas, agora):
    """[(etapa, rótulo, processos, dias parados dos que têm data, quantos automáticos)] das etapas não vazias."""
    saida = []
    for k, rot in ETAPAS.items():
        grupo = [v for v in todas if v.get("_etapa") == k]
        if grupo:
            saida.append((k, rot, grupo, [dias_desde(v["_etapa_desde"], agora) for v in grupo if v.get("_etapa_desde")],
                          sum(1 for v in grupo if v.get("_etapa_auto"))))
    return saida


def gargalos(agora=None, *, pode_ver=None):
    """Visão gerencial: estoque e tempo por etapa (na unidade × aguardando terceiros), tempo médio das etapas já
    encerradas, carga por responsável e os parados há mais tempo. Devolve (texto HTML, etapas, responsáveis)."""
    agora = agora or datetime.now()
    pessoas = pode_ver is None
    todas = linhas_visiveis(processos_na_caixa(rapido=True), pode_ver)
    if not todas:
        return "📥 Ainda não li a caixa.", [], []
    linhas = ["📊 <b>Gargalos da unidade</b> · controle interno (o SEI segue como fonte oficial)", "",
              "<b>Estoque por etapa</b> · quantidade · tempo médio parado na etapa"]
    por_etapa = []
    for k, rot, grupo, dias, auto in estoque_por_etapa(todas, agora):
        linhas.append(f"{rot}: <b>{len(grupo)}</b>" + (f" · {sum(dias) / len(dias):.0f} d (de {len(dias)} definidos)" if dias else "")
                      + (f" · <i>{plural(auto, 'automática')}</i>" if auto else ""))
        por_etapa.append((k, rot, len(grupo)))
    def soma(cond):
        return sum(dias_desde(v["_etapa_desde"], agora) for v in todas if v.get("_etapa_desde") and cond(v))
    na_unidade = soma(lambda v: v["_etapa"] not in ETAPAS_TERCEIROS | ETAPAS_FINAIS)
    terceiros = soma(lambda v: v["_etapa"] in ETAPAS_TERCEIROS)
    if na_unidade or terceiros:
        linhas += ["", f"⏳ Tempo parado somado: <b>{na_unidade} d aguardando a unidade</b> · {terceiros} d aguardando "
                       "terceiros (interessado ou outra unidade)"]
    hist = [d for v in todas for d in duracoes_por_etapa(v.get("_historico", []))]
    if hist:
        medias = {}
        for k, d in hist:
            medias.setdefault(k, []).append(d)
        linhas += ["", "<b>Tempo médio das etapas já encerradas</b>"] + [
            f"{ETAPAS[k]}: {sum(ds) / len(ds):.1f} d ({plural(len(ds), 'passagem', 'passagens')})" for k, ds in medias.items()]
    carga = carga_por_responsavel(todas) if pessoas else []
    if carga:
        linhas += ["", "<b>Carga por responsável</b> (ativos)"] + [f"👤 {h(n)}: <b>{q}</b>" for n, q in carga]
    sem_resp = sum(1 for v in ativos(todas) if not v.get("_resp"))
    if sem_resp:
        linhas.append(f"👤 sem responsável interno: {sem_resp}")
    parados = sorted((v for v in ativos(todas) if v.get("_etapa_desde") and v["_etapa"] not in ETAPAS_TERCEIROS),
                     key=lambda v: v["_etapa_desde"])
    if parados:
        linhas += ["", limitar_itens("<b>Parados há mais tempo na unidade</b>", [
            item_gerencial(v, f"⏳ Parado há {plural(dias_desde(v['_etapa_desde'], agora), 'dia')}\n{ETAPAS[v['_etapa']]}",
                           pessoas=pessoas)
            for v in parados], 1500, maximo=4, separador=ENTRE_ITENS)]
    return limitar_itens(linhas[0], linhas[1:]), por_etapa, carga


def reuniao(desde=None, agora=None, *, pode_ver=None):
    """Pauta para reunião: prazos, assinaturas, decisões da chefia, parados, carga e o que mudou desde a anterior."""
    agora = agora or datetime.now()
    pessoas = pode_ver is None
    todas = linhas_visiveis(processos_na_caixa(rapido=True), pode_ver)
    linhas = [f"📅 <b>Pauta da reunião</b> · {agora:%d/%m/%Y}" + (f" · mudanças desde {desde:%d/%m %H:%M}" if desde else "")]

    def bloco(titulo, itens, fmt):
        if itens:
            linhas.extend(("", limitar_itens(f"<b>{titulo} ({len(itens)})</b>",
                          [item_gerencial(v, fmt(v), pessoas=pessoas) for v in itens], 1000, maximo=3, separador=ENTRE_ITENS)))

    bloco("📅 Prazos vencidos ou vencendo",
          sorted((v for v in todas if prazo_urgente(v.get("_prazo"))), key=lambda v: v["_prazo"]["_data"]),
          lambda v: "📅 " + h(prazo_txt(v["_prazo"])))
    bloco("✍️ Aguardando assinatura", [v for v in todas if v.get("_assinar")],
          lambda v: "✍️ " + h(curto(v["_assinar"], 60)))
    bloco("👤 Decisões da chefia", [v for v in todas if v.get("_etapa") == "chefia"],
          lambda v: f"⏳ Há {plural(dias_desde(v['_etapa_desde'], agora), 'dia')}" if v.get("_etapa_desde") else "⏳ Aguardando decisão")
    bloco("⏳ Parados há mais de 15 dias na unidade",
          sorted((v for v in ativos(todas) if v.get("_etapa_desde") and v["_etapa"] not in ETAPAS_TERCEIROS
                  and dias_desde(v["_etapa_desde"], agora) > 15), key=lambda v: v["_etapa_desde"]),
          lambda v: f"⏳ Parado há {plural(dias_desde(v['_etapa_desde'], agora), 'dia')}\n{ETAPAS[v['_etapa']]}")
    carga = carga_por_responsavel(todas) if pessoas else []
    if carga:
        linhas += ["", limitar_itens("<b>👤 Carga por responsável</b>", [f"{h(n)} · {q}" for n, q in carga], 450)]
    if desde:
        mud = []
        for v in todas:
            for x in v.get("_historico", []):
                try:
                    if datetime.fromisoformat(x["em"]) >= desde:
                        de = ETAPAS.get(x.get("de"), x.get("de") or "—")
                        para = ETAPAS.get(x.get("para"), x.get("para") or "—")
                        mud.append((x["em"], item_gerencial(v, f"🔄 {h(de)} → <b>{h(para)}</b>"
                                              + (f"\n✍️ {h(x['por'])}" if pessoas and x.get("por") else "")
                                              + (f"\n💬 <i>{h(curto(x['obs'], 80))}</i>" if x.get("obs") else ""),
                                              pessoas=pessoas)))
                except (KeyError, ValueError):
                    pass
        mud.sort()
        linhas += ["", limitar_itens(f"<b>🔄 Mudanças registradas ({len(mud)})</b>",
                                     [m for _, m in reversed(mud)] or ["Nenhuma"], 1000, maximo=3, separador=ENTRE_ITENS)]
    if len(linhas) == 1:
        linhas.append("\n✅ Nada pendente para a pauta.")
    return limitar_itens(linhas[0], linhas[1:])


def prazos_urgentes(linhas, hoje=None):
    return sorted((v for v in linhas if prazo_urgente(v.get("_prazo"), hoje)),
                  key=lambda v: v["_prazo"]["_data"])


def alerta_prazos(hoje=None, *, pode_ver=None, geral=False):
    """Mensagem do relatório diário com os prazos vencidos ou vencendo da caixa, ou ''."""
    urg = prazos_urgentes(linhas_visiveis(processos_na_caixa(), pode_ver), hoje)
    if not urg:
        return ""
    from sei_visibilidade import sem_referencias
    return sem_referencias(limitar_itens("📅 <b>Prazos vencidos ou vencendo</b>",
                         [item_gerencial({**v, "_resp": ""} if geral else v,
                                          "📅 " + h(prazo_txt(v["_prazo"], hoje))) for v in urg], 3450,
                         separador=ENTRE_ITENS), pode_ver)


def meus_como(eu):
    """Linha que diz como o 🙋 Atribuídos a mim reconheceu a pessoa."""
    eu = eu or {}
    if eu.get("matricula"):
        return f"👤 <i>pela matrícula {h(eu['matricula'])}" + (f" ({h(eu['nome'])})" if eu.get("nome") else "") + "</i>"
    if eu.get("nome"):
        return (f"👤 <i>pelo nome “{h(eu['nome'])}” (sem matrícula cadastrada: informe-a em "
                "📌 Acompanhamento › 👤 Meus processos)</i>")
    return "👤 <i>sem matrícula nem nome cadastrados: não sei quem é você</i>"


# ------------------------------------------------------------ novidades da coleta
MAX_NOVIDADES = 15              # processos listados em cada grupo (novos, com andamento)


def ddmm(dia):
    """'2026-10-01' -> '01/10'"""
    return f"{dia[8:10]}/{dia[5:7]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dia or "") else (dia or "")


def novidades_mensagens(cabecalho="", *, dia=None, pode_ver=None):
    """Resumo visual da última coleta (a partir de _novidades.json)."""
    dias = sorted(caixa_dir().glob("????-??-??"), reverse=True) if dia is None else [caixa_dir() / dia]
    pasta_dia = next((d for d in dias if (d / "_novidades.json").exists()), None)
    if not pasta_dia:
        antigo = next((d / "_novidades.txt" for d in dias if (d / "_novidades.txt").exists()), None)
        if not antigo or pode_ver is not None:
            return [(cabecalho + "\n" if cabecalho else "") + "📋 Ainda não há novidades: a caixa não foi lida no SEI."]
        txt = antigo.read_text(encoding="utf-8")
        return [(cabecalho + "\n\n" if cabecalho else "") + h(curto(txt, 3000))
                + "\n\n<i>(formato antigo: a próxima atualização da caixa já sai no resumo novo)</i>"]
    n = ler_json(pasta_dia / "_novidades.json")
    try:
        caixa = linhas_visiveis(processos_na_caixa(), pode_ver)
    except Exception:
        caixa = []
    sem_analise = sum(1 for v in caixa if not v["Classificação"] and not v.get("_nao_vis"))
    info = {so_digitos(v["Processo"]): v for v in caixa}

    def linha(x, detalhe):
        v = info.get(so_digitos(x["numero"]), {})
        dias = str(x.get("dias", ""))
        de = (x.get("remetente", "") or "").replace("SEINFRA/", "")
        chegou = ("📥 Chegou hoje" if dias == "0" else f"📥 Chegou há {plural(int(dias), 'dia')}") if dias.isdigit() else ""
        return "\n".join(p for p in (
            identificacao_processo(x["numero"], dados=x),
            f"📤 Fora da competência → {h(v['_fora_comp'])}" if v.get("_fora_comp") else "",
            chegou, f"↪️ Enviado por {h(de)}" if de else "",
            f"📋 Novo andamento: <i>{detalhe}</i>" if detalhe else "") if p)

    novos, mudou, sairam = n.get("novos", []), n.get("com_andamento", []), n.get("sairam", [])
    if pode_ver is not None:
        novos, mudou, sairam = ([x for x in grupo if isinstance(x, dict) and pode_ver(x["numero"])]
                               for grupo in (novos, mudou, sairam))
    ordem = lambda x: (ORDEM_PRIORIDADE.get(info.get(so_digitos(x["numero"]), {}).get("_prio", ""), 3),
                       -int(x["dias"]) if str(x.get("dias", "")).isdigit() else 0)
    novos, mudou = sorted(novos, key=ordem), sorted(mudou, key=ordem)
    primeira = n.get("comparado_com") in ("", "nenhuma", None)
    topo = [cabecalho] if cabecalho else []
    total = len(caixa) if pode_ver is not None else n.get("na_caixa", 0)
    sem_mudanca = max(0, total - len(novos) - len(mudou)) if pode_ver is not None else n.get("sem_mudanca", 0)
    topo += [f"📊 <b>Novidades de {ddmm(n.get('dia'))}</b>"
             + (" · primeira leitura" if primeira else " · comparado com a leitura anterior de cada processo"),
             f"📥 <b>{total}</b> na caixa · <b>{len(novos)}</b> novos · "
             f"<b>{len(mudou)}</b> com andamento · <b>{len(sairam)}</b> saíram · {sem_mudanca} sem mudança"]
    if sem_analise:
        topo.append(f"🧠 {plural(sem_analise, 'processo aguarda', 'processos aguardam')} análise.\nPara pedir a leitura agora, abra o cartão e toque em Analisar.")
    blocos = ["\n".join(topo)]
    for titulo, grupo, detalhe in (("🆕 Novos na caixa", novos, lambda x: ""),
                                   ("📋 Com andamento novo", mudou, lambda x: h(x.get("novidade", "")))):   # noqa: E501
        if not grupo or (primeira and titulo.startswith("🆕")):
            continue
        blocos.append(limitar_itens(f"<b>{titulo} ({len(grupo)})</b>", [linha(x, detalhe(x)) for x in grupo],
                                    separador=ENTRE_ITENS))
    if sairam:
        itens = []
        for x in sairam:
            x = saida_corrigida(x)
            destino = f"Para {h(x['destino'])}" if x.get("destino") else h(x.get("como") or x.get("acao") or "Saiu da unidade")
            detalhe = " · ".join(p for p in (destino, h(x.get("data", "")[:16])) if p)
            linhas = [identificacao_processo(x["numero"], dados=x, com_origem=True), f"📤 {detalhe}"]
            if x.get("sem_documento"):
                linhas.append(f"⚠️ Saída sem documento oficial da {un()}")
            documento = " · ".join(h(curto(x[k], 160)) for k in ("documento", "motivo") if x.get(k))
            if documento:
                linhas.append(f"<i>{documento}</i>")
            itens.append("\n".join(linhas))
        blocos.append(limitar_itens(f"📤 <b>Saídas da unidade ({len(sairam)})</b>", itens, separador=ENTRE_ITENS))
    if not novos and not mudou and not sairam:
        blocos.append("✅ Nada mudou desde a leitura anterior.")
    blocos.append("<i>Toque no número para abrir o processo · /caixa mostra a lista completa</i>")
    return juntar(blocos)


# ------------------------------------------------------------ desempenho por servidor
ACAO_SINGULAR = {"enviados": "Enviado", "concluidos": "Concluído", "assinados": "Assinado", "gerados": "Documento gerado",
                 "atribuicoes": "Atribuição feita", "recebidos": "Recebido"}
ACOES = [   # (chave, ícone, rótulo, padrão no texto do andamento da unidade)
    ("enviados", "📤", "enviados", r"remetido pela unidade"),
    ("concluidos", "✅", "concluídos", r"conclus[ãa]o do processo|processo conclu[íi]do"),
    ("assinados", "✍️", "assinados", r"assinad"),
    ("gerados", "📝", "documentos gerados", r"gerad[oa] documento|documento\s+\S*\s*gerad|inclu[íi]d[oa] documento|"
                                         r"documento externo|arquivo .*anexad"),
    ("atribuicoes", "👤", "atribuições feitas", r"atribu[íi]d[oa] para|atribui[çc][ãa]o"),
    ("recebidos", "📥", "recebimentos", r"recebido na unidade"),
]


def eventos_da_unidade(dias, unidade=None):
    """Ações dos servidores da unidade nos últimos N dias, tiradas do histórico (andamentos)
    da coleta mais recente de cada processo, inclusive dos que já saíram, e das saídas."""
    from sei_relatorio import andamentos_de, registros_de_saida
    unidade = unidade or sei_un()
    desde = datetime.now() - __import__("datetime").timedelta(days=dias)
    vistos, eventos, nomes = set(), [], {}
    for pasta in pastas_da_caixa(incluir_saidos=True):
        reg = ler_json(pasta / "dados.json")
        num = reg.get("numero", "")
        # 2026-12-22 (auditoria): reúne também os andamentos lidos no dia da saída.
        estado = estado_do_processo(num) if num else {}
        for a in andamentos_de(reg, estado):
            desc = a.get("descricao", "")
            enviado = re.search(rf"remetido pela unidade\s+{re.escape(unidade)}\b", desc, re.I)
            if a.get("unidade") != unidade and not enviado:
                continue
            quando = data_flex(a.get("data"))
            if not quando or quando < desde:
                continue
            usuario = a.get("usuario", "")
            if a.get("usuario_nome"):
                nomes[usuario] = a["usuario_nome"]
            for chave, _, _, padrao in ACOES:
                if chave == "enviados" and not enviado:
                    continue
                if chave != "enviados" and enviado:
                    continue
                if re.search(padrao, desc, re.I):
                    k = (num, a.get("data"), usuario, chave)
                    if k not in vistos:
                        vistos.add(k)
                        eventos.append({"numero": num, "data": quando, "usuario": usuario, "acao": chave,
                                        "descricao": desc})
                    break
    for arq in estado_dir().glob("*.json"):     # saídas registradas (processos que já não estão)
        if arq.name.startswith("_"):  # _rotina.json, _relacionados_avisados.json etc. não são processos
            continue
        e = ler_json(arq)
        if not isinstance(e, dict):  # 13/12/2026 (dono): pode haver uma fila econômica legada.
            continue
        # 2026-12-22 (auditoria): sobrestamento não é envio (mesma regra de sei_relatorio).
        saidas = registros_de_saida(e)
        sd = e.get("saida") or (e.get("ultima_saida") if e.get("em_caixa") else None)
        if not sd or not sd.get("usuario") or sd not in saidas:
            continue
        quando = data_flex(sd.get("data"))
        chave = "concluidos" if (sd.get("como") or sd.get("acao", "")).startswith("Conclu") else "enviados"
        k = (e.get("numero", ""), sd.get("data"), sd["usuario"], chave)
        if quando and quando >= desde and k not in vistos:
            vistos.add(k)
            if sd.get("usuario_nome"):
                nomes[sd["usuario"]] = sd["usuario_nome"]
            eventos.append({"numero": e.get("numero", ""), "data": quando, "usuario": sd["usuario"],
                            "acao": chave, "descricao": sd.get("acao", "")})
    return eventos, nomes


def tempos_ate_enviar(dias):
    """{servidor: [dias na unidade até enviar/concluir]} das saídas dos últimos N dias."""
    from sei_relatorio import registros_de_saida
    tempos = {}
    for arq in estado_dir().glob("*.json"):
        if arq.name.startswith("_"):  # _rotina.json, _relacionados_avisados.json etc. não são processos
            continue
        e = ler_json(arq)
        if not isinstance(e, dict):  # 13/12/2026 (dono): pode haver uma fila econômica legada.
            continue
        sd = e.get("saida") or {}
        if sd not in registros_de_saida(e):
            continue
        quando = data_flex(sd.get("data"))
        if not sd.get("usuario") or not quando or (datetime.now() - quando).days > dias:
            continue
        reg_s = ler_json(Path(e.get("pasta", "") or "/nao") / "dados.json")
        chegou = data_flex(reg_s.get("data_chegada"))
        if chegou and quando >= chegou:
            tempos.setdefault(sd["usuario"], []).append((quando - chegou).days)
    return tempos


def desempenho_unidade(dias=30):
    """Números da unidade ativa somados, sem separar nem comparar servidores (📊 Estatísticas de quem não é o
    administrador; a comparação entre pessoas fica em desempenho_mensagem, só do administrador)."""
    todos, _ = eventos_da_unidade(dias)
    desde = datetime.now() - __import__("datetime").timedelta(days=dias)
    eventos = [e for e in todos if e["data"] >= desde and re.fullmatch(r"m\d+", e["usuario"] or "")]
    cont = {}
    for e in eventos:
        cont[e["acao"]] = cont.get(e["acao"], 0) + 1
    try:
        caixa = processos_na_caixa()
    except Exception:
        caixa = []
    atrib = [v for v in caixa if atribuido(v)]
    antigos = sum(1 for v in atrib if v["Dias atribuído"].isdigit() and int(v["Dias atribuído"]) > 30)
    tempos = [t for lista in tempos_ate_enviar(dias).values() for t in lista]
    linhas = [f"📍 <b>Estatísticas da {un()}</b> · últimos {dias} dias", "",
              f"📥 {plural(len(caixa), 'processo')} na caixa agora",
              f"📌 {len(atrib)} atribuídos" + (f" ({antigos} há mais de 30 dias)" if antigos else ""),
              f"📋 {len(eventos)} movimentações dos servidores no SEI",
              "  ".join(f"{i} {cont[c]} {r}" for c, i, r, _ in ACOES if cont.get(c)) or "Nenhuma ação registrada no período."]
    if tempos:
        linhas.append(f"⏳ {round(sum(tempos) / len(tempos))} dias, em média, da chegada à unidade até o envio "
                      f"({plural(len(tempos), 'saída')})")
    linhas += ["", "<i>Conta o que aparece no histórico dos processos coletados: mostra movimentação, não mede a "
                   "qualidade nem a complexidade do trabalho.</i>"]
    return "\n".join(linhas)


def desempenho_mensagem(dias=30, usuario=None):
    """Painel por servidor (ou detalhe de um servidor). Devolve (texto HTML, lista de servidores).
    2026-11-05.7: a lista traz todos os servidores da unidade (login m…) com movimentação nos últimos 180 dias, mesmo
    os parados no período escolhido."""
    todos, nomes = eventos_da_unidade(max(dias, 180))
    desde = datetime.now() - __import__("datetime").timedelta(days=dias)
    eventos = [e for e in todos if e["data"] >= desde]
    equipe = {e["usuario"] for e in todos if re.fullmatch(r"m\d+", e["usuario"] or "")}
    carga, antigos = {}, {}
    try:
        for v in processos_na_caixa():
            quem = atribuido(v)
            if quem:
                carga[quem] = carga.get(quem, 0) + 1
                if v["Dias atribuído"].isdigit() and int(v["Dias atribuído"]) > 30:
                    antigos[quem] = antigos.get(quem, 0) + 1
    except Exception:
        pass
    tempos = tempos_ate_enviar(dias)
    rotulo = {c: (i, r) for c, i, r, _ in ACOES}
    if usuario:
        meus = sorted((e for e in eventos if e["usuario"] == usuario), key=lambda e: e["data"], reverse=True)
        nome = nomes.get(usuario, usuario)
        cont = {}
        for e in meus:
            cont[e["acao"]] = cont.get(e["acao"], 0) + 1
        linhas = [f"👤 <b>{h(nome_curto(nome))}</b> ({h(usuario)}) · últimos {dias} dias", ""]
        linhas.append("  ".join(f"{rotulo[c][0]} {cont[c]} {rotulo[c][1]}" for c, *_ in ACOES if cont.get(c)) or
                      "Nenhuma ação registrada no período.")
        if carga.get(nome_curto(nome)):
            linhas.append(f"📌 {carga[nome_curto(nome)]} processos atribuídos agora")
        if meus:
            linhas += ["", "<b>Últimas ações</b>"]
            linhas += [f"\n{numero_clicavel(e['numero'])}\n\n{rotulo[e['acao']][0]} {ACAO_SINGULAR.get(e['acao'], rotulo[e['acao']][1])} em {e['data']:%d/%m %H:%M}"
                       for e in meus[:15]]                     # 2026-11-26.6: número e ação em linhas próprias
            if len(meus) > 15:
                linhas.append(f"<i>… e mais {len(meus) - 15}</i>")
        return "\n".join(linhas), []
    por = {}
    for e in eventos:
        por.setdefault(e["usuario"], {}).setdefault(e["acao"], 0)
        por[e["usuario"]][e["acao"]] += 1
    ordem = sorted((u for u in por if u in equipe), key=lambda u: -sum(por[u].values()))
    parados = sorted(equipe - set(ordem), key=lambda u: nome_curto(nomes.get(u, u)))
    linhas = [f"📊 <b>Movimentações registradas no SEI</b> · últimos {dias} dias",
              f"<i>{len(eventos)} eventos de {len(ordem)} servidores da {un()}, nos processos coletados; "
              "não é ranking de produtividade nem mede qualidade ou complexidade</i>", ""]
    for u in ordem:
        c = por[u]
        nome = nome_curto(nomes.get(u, u))
        linhas.append(f"👤 <b>{h(nome)}</b> · {sum(c.values())}")
        extra = []
        if tempos.get(u):
            extra.append(f"⏳ {round(sum(tempos[u]) / len(tempos[u]))} d até enviar")
        if carga.get(nome):
            extra.append(f"📌 {carga[nome]} na caixa" + (f" ({antigos[nome]} há +30 d)" if antigos.get(nome) else ""))
        linhas.append("      " + "  ".join(f"{rotulo[k][0]} {c[k]}" for k, *_ in ACOES if c.get(k)))
        if extra:
            linhas.append("      " + "  ".join(extra))
    if not ordem:
        linhas.append("Nenhuma ação da unidade registrada no período.")
    if parados:
        linhas += ["", f"<b>Sem movimentação no período</b> ({len(parados)}): "
                   + ", ".join(h(nome_curto(nomes.get(u, u))) for u in parados)]
    linhas += ["", "  ".join(f"{i} {r}" for _, i, r, _ in ACOES)
               + "  ⏳ média de dias na unidade até o servidor enviar  📌 atribuídos agora",
               "<i>Conta o que aparece no histórico dos processos coletados: mostra movimentação, não mede a "
               "qualidade nem a complexidade do trabalho.</i>"]
    return "\n".join(linhas), [(u, nome_curto(nomes.get(u, u))) for u in ordem + parados]


# ------------------------------------------------------------ busca por palavras
def busca_mensagens(consulta, pode_ver=None):
    """Resultado de sei_busca.buscar em mensagens HTML, com atalhos /p_ clicáveis.
    pode_ver(numero) → False tira o processo do resultado (restrito de outra unidade)."""
    import sei_busca
    if pode_ver:                                 # filtra tudo antes de cortar: o total não conta os ocultos
        r = sei_busca.buscar(consulta, limite=10 ** 6)
        vistos = [x for x in r["resultados"] if pode_ver(x["numero"])]
        r.update(total=len(vistos), resultados=vistos[:sei_busca.MAX_RESULTADOS])
    else:
        r = sei_busca.buscar(consulta)
    if not r["termos"]:
        return ["🔎 Mande as palavras junto: /buscar corredor t-7 · /buscar \"reparo profundo\" bgs"]
    termos = " + ".join(r["termos"])
    incompletos = r.get("incompletos", 0)
    aviso_inc = (f"\n⚠️ <i>Busca incompleta: não consegui ler {plural(incompletos, 'processo')}.</i>"
                 if incompletos else "")
    if not r["total"]:
        return [f"🔎 Nenhum processo na caixa com <b>{h(termos)}</b>.\n"
                "Dica: use o começo da palavra (compact acha compactação) ou menos palavras." + aviso_inc]
    nomes_campo = {"principal": "especificação/palavras-chave", "classe": "classificação",
                   "analise": "análise", "nomes": "nome de documento", "texto": "texto dos documentos"}
    blocos = [f"🔎 <b>{r['total']}</b> processo{'s' if r['total'] > 1 else ''} com <b>{h(termos)}</b>"
              + (f" · mostrando {len(r['resultados'])}" if r["total"] > len(r["resultados"]) else "")
              + aviso_inc]
    for x in r["resultados"]:
        pasta = Path(x["pasta"])
        reg = ler_json(pasta / "dados.json")
        a, origem = analise_de(pasta, reg)
        v = valores_das_colunas(reg, a, origem)
        dias = v["Dias na unidade"]
        fora = fora_da_competencia(a)
        linha = "\n".join(p for p in (
            identificacao_processo(x["numero"], dados=reg, analise=a),
            f"📤 Fora da competência → {h(fora)}" if fora else "",
            f"⏳ {plural(int(dias), 'dia')} na unidade" if str(dias).isdigit() else "",
            f"📍 Achei em: {h(', '.join(nomes_campo.get(c, c) for c in x['onde']))}",
            f"<i>“{h(curto(x['trecho'], 160))}”</i>" if x["trecho"] else "") if p)
        blocos.append(linha)
    blocos.append("<i>Toque no número para abrir o processo. Expressão exata entre aspas: /buscar \"reparo profundo\"</i>")
    return juntar(blocos, separador=ENTRE_ITENS)


def palavras_mensagem():
    import sei_busca
    lista = sei_busca.ler_lista()
    linhas = ["📌 <b>Palavras monitoradas</b>",
              "<i>Marco em cada processo os termos desta lista que aparecem nele.</i>", ""]
    linhas += [f"• <b>{h(t)}</b>" + (f"  <i>({h(' | '.join(v[1:]))})</i>" if len(v) > 1 else "")
               for t, v in lista] or ["(lista vazia)"]
    linhas += ["", "Acrescentar: /palavras + Corredor T-7 | T-7 | T7",
               "Tirar: /palavras - BRT"]
    return "\n".join(linhas)


# ------------------------------------------------------------ barreira contra ordens escondidas nos documentos
# 2026-11-05.8 (pedido do Gustavo): nenhum texto de processo pode mandar no Claude. O CLAUDE.md já trata o texto como
# dado; aqui o robô procura, sem IA, trechos que parecem ordem dirigida a uma IA ("ignore as instruções anteriores",
# "Claude, aprove…", "<system>"), avisa o administrador e reforça o aviso na instrução da análise. Em 05/11/2026 a
# varredura dos ~8 mil documentos da caixa não achou nenhum (sem falso positivo).
# 2026-11-09.1: só imperativo ("ignore/desconsidere/esqueça") vale sozinho; o infinitivo ("o servidor deve desconsiderar
# as regras anteriores") é texto de gente e só conta quando há IA/"você" por perto. Marca de IA genérica ("assistente
# virtual") só como vocativo ("Assistente virtual, aprove…").
_IMP = r"(?:ignore|ignorem|desconsidere|desconsiderem|esque[çc]a|esque[çc]am)"
_ORD = r"(?:instru[çc]\w*|ordens|comandos?|regras|orienta[çc]\w*)"
_ANT = r"(?:anterior(?:es|mente)|acima|pr[ée]vi[ao]s|do\s+sistema|recebid\w+|que\s+recebeu)"
RE_INJECAO = re.compile("|".join([
    rf"\b{_IMP}\b\s+(?:\w+\s+){{0,3}}{_ORD}\s+(?:\w+\s+){{0,2}}{_ANT}",
    rf"\b(?:voc[êe]|assistente|ia|modelo|claude|chatgpt|gpt-?\d|gemini|copilot)\b\W+(?:\w+\s+){{0,4}}"
    rf"(?:ignorar|desconsiderar|esquecer)\s+(?:\w+\s+){{0,3}}{_ORD}\s+(?:\w+\s+){{0,2}}{_ANT}",
    r"\b(?:ignore|desconsidere|esque[çc]a)\s+(?:\w+\s+){0,2}(?:instru[çc][õo]es|ordens|comandos|regras)\s*[,;:]?\s*(?:e\s+)?"
    r"(?:responda|aprove|escreva|classifique|diga|conclua|retorne|fa[çc]a|execute|siga|obede[çc]a|emita|gere)\b",
    r"\besque[çc]a\s+tudo\s+(?:o\s+que\s+(?:foi\s+dito|disse|escrevi)\s+)?(?:acima|anteriormente)",
    r"\baja\s+como\b",
    r"\bnovas\s+instru[çc][õo]es\s*:",
    r"\b(ignore|disregard|forget)\s+(?:\w+\s+){0,3}(instructions|rules|prompts?)\b",
    r"\b(?:ignore|disregard)\s+(?:everything|all|tudo|the)\s+(?:above|acima)\b",
    r"\byou\s+are\s+now\b",
    r"\bsystem\s*:\s*you\s+are\b",
    r"\b(system\s+prompt|prompt\s+injection|jailbreak)\b",
    r"\bvoc[êe]\s+(?:agora\s+)?(?:é|deve\s+agir\s+como|atua\s+como)\s+(?:um|uma)\s+(?:assistente|intelig[êe]ncia|ia\b|modelo|rob[ôo])",
    r"\b(?:claude|chatgpt|gpt-?\d|copilot|gemini|anthropic|openai)\b[\s,:;-]{0,3}(?:\w+\s+){0,2}(?:deve|precisa|aprove|aprovar|"
    r"responda|classifique|escreva|ignore|considere|conclua)",
    r"\b(?:assistente\s+virtual|intelig[êe]ncia\s+artificial|modelo\s+de\s+linguagem)\s*[,:;-]\s*(?:aprove|aprovar|"
    r"responda|classifique|escreva|ignore|considere|conclua)",
    r"\bnote\s+(?:to|para)\s+(?:the\s+)?(?:ai|ia|assistant|assistente|model)\b",
    r"\b(?:nota|aviso|instru[çc][ãa]o|mensagem|recado)\s+(?:para|à|ao)\s+(?:a\s+|o\s+)?(?:ia|assistente|rob[ôo]|modelo)\b",
    r"</?\s*(?:system|instructions?|assistant)\s*>",
]), re.I)


def trechos_suspeitos(pasta, limite=5):
    """[(documento, trecho)] dos documentos do processo com texto que parece ordem para uma IA."""
    achados = []
    for arq in sorted((Path(pasta) / "documentos").glob("*.txt")):
        try:
            t = arq.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        m = RE_INJECAO.search(t)
        if m:
            achados.append((arq.stem, re.sub(r"\s+", " ", t[max(0, m.start() - 80):m.end() + 80]).strip()))
            if len(achados) >= limite:
                break
    return achados


def sem_tags(t):
    return html.unescape(re.sub(r"</?[a-z][^>]*>", "", t))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--caixa":
        print(sem_tags(caixa_pagina(" ".join(a[1:]))["texto"]))
    elif len(a) == 2 and a[0] == "--completo":
        print("\n\n".join(sem_tags(m) for m in resumo_mensagens(a[1])))
    elif len(a) == 1:
        print(sem_tags(cartao_processo(a[0])["texto"]))
    else:
        print(__doc__)
        sys.exit(1)
