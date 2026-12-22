#!/usr/bin/env python3
"""Gabarito de qualidade para comparar motores de análise em modo sombra.

Subcomandos:
  montar   --n 30
  rodar    --motor {claude-opus,claude-sonnet,agy,agy2,codex,codex2} [--caso X] [--limite N]
  avaliar  [--juiz]

Tudo que o script grava vai por padrão em ~/sei_coleta_arquivo/gabarito/.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict, deque
from datetime import datetime
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

REPO_BASE = Path(__file__).resolve().parent.parent
if str(REPO_BASE) not in sys.path:
    sys.path.insert(0, str(REPO_BASE))

from sei_arquivo import gravar_atomico  # noqa: E402


def _home_real():
    """Retorna o HOME efetivo com sei_coleta/sei_coleta_arquivo, preservando HOME isolado em testes."""
    casa = Path.home()
    if (casa / "sei_coleta").exists() or (casa / "sei_coleta_arquivo").exists():
        return casa
    if casa.name.startswith(".") and (
        (casa.parent / "sei_coleta").exists() or (casa.parent / "sei_coleta_arquivo").exists()
    ):
        return casa.parent
    return casa


ORIGEM_PADRAO = _home_real() / "sei_coleta"
SAIDA_PADRAO = _home_real() / "sei_coleta_arquivo" / "gabarito"
MOTORES = ("claude-opus", "claude-sonnet", "agy", "agy2", "codex", "codex2")
ROTEIRO_PADRAO = "analisar-processo.md"
MEM_MIN_GB = 2.5
N_PADRAO = 30

ARQUIVOS_EXCLUIDOS_EXATOS = {
    "analise.json",
    "correcao.json",
    "analise_anterior.json",
    "minuta.md",
    "calculos_entrada.json",
    "calculos_entrada.anterior.json",
    "conferencia_calculos.json",
    "conferencia_calculos.xlsx",
    "pranchas_conferidas.md",
    "gold.json",
}
ARQUIVOS_COLETA_NUCLEO = {
    "dados.json",
    "andamentos.txt",
    "para_analise.txt",
    "processo_completo.txt",
    "resumo.txt",
}

STOPWORDS = {
    "a", "ao", "aos", "as", "com", "como", "da", "das", "de", "do", "dos", "e", "em",
    "entre", "essa", "esse", "esta", "este", "foi", "for", "ha", "ja", "na", "nas",
    "nao", "no", "nos", "ou", "para", "pela", "pelas", "pelo", "pelos", "por", "qual",
    "que", "se", "sem", "ser", "seu", "sua", "suas", "seus", "sob", "sobre", "um", "uma",
    "processo", "projeto", "conferir", "verificar", "apresentar", "item", "itens",
    "art", "inciso", "paragrafo", "alinea", "folha", "pagina", "documento", "documentos",
    "analise", "tecnica", "unidade", "servidor", "procede", "exigir", "novo",
}
SIGLAS_CURTAS_VALIDAS = {"pv", "bl", "lp", "li", "rt", "at", "mp", "os"}
SIGLAS_NAO_UNIDADE = {
    "SEI", "ART", "RRT", "PDF", "DWG", "CBR", "GAP", "APP", "IDF", "NBR", "BDI",
    "PV", "BL", "LP", "LI", "NAO", "ABNT", "RT", "AT", "MP", "OS", "OK", "DN",
    "PAV", "R00", "R01", "CAD", "OCR", "CPF", "CNPJ", "RG", "UF", "GO", "LT", "QD",
}
ORDEM_PROFUNDIDADE = {"minuciosa": 3, "completa": 2, "triagem": 1}
TIPOS_DOCUMENTO = {
    "despacho": "Despacho",
    "analise tecnica": "Análise Técnica",
    "at": "Análise Técnica",
    "a t": "Análise Técnica",
    "oficio": "Ofício",
    "parecer": "Parecer",
    "nota tecnica": "Nota Técnica",
    "memorando": "Memorando",
    "informe": "Informe",
    "informacao": "Informação",
    "relatorio": "Relatório",
    "termo": "Termo",
    "certidao": "Certidão",
    "declaracao": "Declaração",
    "comunicado": "Comunicado",
    "notificacao": "Notificação",
    "laudo": "Laudo",
    "ata": "Ata",
    "circular": "Circular",
    "manifestacao": "Manifestação",
}
PADRAO_TIPO_DOCUMENTO = r"(" + "|".join(TIPOS_DOCUMENTO) + r")\b"
RE_TIPO_DOCUMENTO = re.compile(PADRAO_TIPO_DOCUMENTO)
RE_ATO_SUGERIDO = re.compile(
    r"\b(?:elaborar|emitir|redigir|expedir|lavrar|preparar|assinar|juntar|encaminhar|"
    r"responder (?:por|com|via)|formalizar (?:por|em))\s+(?:(?:o|a|um|uma|novo|nova)\s+)*"
    + PADRAO_TIPO_DOCUMENTO
)
RE_REMESSA = re.compile(r"^Processo remetido pela unidade\s+(\S+)", re.I)
RE_ASSINATURA = re.compile(r"assinado eletronicamente por .{0,200}? em (\d{2}/\d{2}/\d{4})", re.I | re.S)
RE_CONCLUSAO = re.compile(r"^Conclusão do processo na unidade\b", re.I)


def sem_acento(texto):
    """Normaliza texto para minúsculas sem acentuação."""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(texto or "").lower())
        if unicodedata.category(c) != "Mn"
    )


def so_digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def formatar_numero(nome_pasta):
    """Converte nome de pasta (26_18_000002874-2) em número SEI (26.18.000002874-2)."""
    return str(nome_pasta).replace("_", ".")


def _ler_json(caminho, padrao=None):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return padrao


def _gravar_json(caminho, dados):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    gravar_atomico(caminho, json.dumps(dados, ensure_ascii=False, indent=2) + "\n")


def extrair_nao_procede(textos):
    """Extrai itens marcados como NÃO PROCEDE dos textos de correcao.json, deduplicando na ordem."""
    vistos = set()
    itens = []
    for texto in textos or []:
        for linha in str(texto).splitlines():
            limpa = re.sub(r"^\s*(?:[-*•·]+|\d+[.)])\s*", "", linha).strip()
            if not limpa:
                continue
            norm = sem_acento(limpa)
            item = None
            m = re.match(r"^nao\s+procede\s*(?:[:\-–—]+\s*|\s+)(.+)$", norm)
            if m:
                # Preserva a capitalização/pontuação original após "NÃO PROCEDE"
                m_orig = re.match(
                    r"^\s*(?:[-*•·]+|\d+[.)])?\s*n[aã]o\s+procede\s*(?:[:\-–—]+\s*|\s+)(.+)$",
                    linha,
                    flags=re.IGNORECASE,
                )
                item = (m_orig.group(1) if m_orig else m.group(1)).strip()
            elif re.search(r"(?:\bnao\s+procede|—\s*nao\s+procede|\(\s*nao\s+procede\s*\))\s*\.?$", norm):
                item = re.sub(
                    r"\s*(?:[:\-–—]*\s*\(?\s*n[aã]o\s+procede\s*\)?\.?)\s*$",
                    "",
                    limpa,
                    flags=re.IGNORECASE,
                ).strip()
            if item:
                chave = sem_acento(re.sub(r"\s+", " ", item))
                if chave and chave not in vistos:
                    vistos.add(chave)
                    itens.append(item)
    return itens


def extrair_competencia_destino_gold(textos):
    """Extrai indicação explícita de competência e unidade de destino a partir do texto das correções."""
    combinado = "\n".join(str(t) for t in (textos or []))
    norm = sem_acento(combinado)

    competencia = None
    if re.search(r"\bcompetencia\s*[:\-–—]?\s*em\s+parte\b|\bparte\s+da\s+competencia\b", norm):
        competencia = "em parte"
    elif re.search(
        r"\b(?:nao\s+e\s+(?:de\s+)?competencia|fora\s+da\s+competencia|competencia\s*[:\-–—]?\s*nao|sem\s+competencia)\b",
        norm,
    ):
        competencia = "não"
    elif re.search(r"\bcompetencia\s*[:\-–—]?\s*sim\b|\be\s+(?:de\s+)?competencia\s+da\s+unidade\b", norm):
        competencia = "sim"

    explicitos, outros = set(), set()
    padrao_dest = re.compile(
        r"(?i:\b(encaminh\w*|remet\w*|destino(?:\s+sugerido)?|compet[eê]ncia\s+(?:d[aeo]|pel[ao])))"
        r"[^.\n]{0,40}?\b((?:[A-Z]{2,10}/)?[A-Z]{3,10})\b"
    )
    for trecho in re.split(r"[.\n;]+|,\s*(?=(?i:destino)\b)", combinado):
        if re.search(r"\b(?:nao|nunca|jamais)\b", sem_acento(trecho)):
            continue
        for m in padrao_dest.finditer(trecho):
            verbo, cand = m.groups()
            if cand.split("/")[-1] not in SIGLAS_NAO_UNIDADE:
                (explicitos if verbo.lower().startswith("destino") else outros).add(cand)
    destinos = explicitos or outros
    destino = next(iter(destinos)) if len(destinos) == 1 else None

    return {"competencia": competencia, "destino": destino}


def pontuacao_substantiva(correcoes):
    """Calcula tupla de ordenação privilegiando correções com conteúdo substantivo."""
    textos = [str(c.get("texto", "")).strip() for c in (correcoes or []) if isinstance(c, dict)]
    n_np = len(extrair_nao_procede(textos))
    tamanho = len(re.sub(r"\s+", " ", " ".join(textos)).strip())
    eh_substantivo = n_np >= 1 or tamanho >= 30
    return (eh_substantivo, n_np > 0, n_np, tamanho)


def palavras_significativas(texto):
    """Extrai conjunto de tokens normalizados sem acento relevantes para casamento semântico simples."""
    norm = sem_acento(texto)
    tokens = re.findall(r"[a-z0-9]+", norm)
    saida = set()
    for tok in tokens:
        if tok in STOPWORDS:
            continue
        if len(tok) >= 3 or tok in SIGLAS_CURTAS_VALIDAS or tok.isdigit():
            saida.add(tok)
    return saida


def _texto_pendencia(pend):
    if isinstance(pend, str):
        return pend
    if isinstance(pend, dict):
        return " ".join(str(v) for v in pend.values() if v is not None)
    return str(pend or "")


def casar_nao_procede(itens_nao_procede, pendencias):
    """Casa itens NÃO PROCEDE do gold com pendências da nova análise por palavras significativas."""
    pends = [_texto_pendencia(p) for p in (pendencias or [])]
    tokens_pends = [palavras_significativas(p) for p in pends]
    casamentos = []

    for item in itens_nao_procede or []:
        a = palavras_significativas(item)
        if not a:
            continue
        melhor = None
        melhor_score = -1.0
        for pend_txt, b in zip(pends, tokens_pends):
            if not b:
                continue
            comuns = a & b
            if not comuns:
                continue
            cobertura = len(comuns) / min(len(a), len(b))
            razao_gold = len(comuns) / len(a)
            casa = (len(comuns) >= 3 and (cobertura >= 0.45 or razao_gold >= 0.35)) or (
                len(comuns) >= 2 and min(len(a), len(b)) <= 4 and cobertura >= 0.5
            )
            if casa:
                score = len(comuns) + cobertura
                if score > melhor_score:
                    melhor_score = score
                    melhor = (pend_txt, sorted(comuns))
        if melhor:
            casamentos.append({"gold": item, "pendencia": melhor[0], "palavras": melhor[1]})

    return casamentos


def _trechos_relevantes_correcao(textos):
    """Extrai trechos longos da correção (sem cabeçalhos genéricos) para detectar vazamento."""
    trechos = []
    for txt in textos or []:
        for linha in str(txt).splitlines():
            limpa = re.sub(r"^\s*(?:[-*•·]+|\d+[.)])\s*", "", linha).strip()
            limpa = re.sub(r"^n[aã]o\s+procede\s*[:\-–—]*\s*", "", limpa, flags=re.IGNORECASE).strip()
            norm = re.sub(r"\s+", " ", sem_acento(limpa))
            if "pendencias revisadas pelo servidor" in norm:
                continue
            if len(norm) >= 40:
                trechos.append(norm[:80])
    return trechos


def _raizes_unidades(origem):
    origem = Path(origem)
    yield "GEREST", origem
    unidades_dir = origem / "unidades"
    if unidades_dir.is_dir():
        for u in sorted(unidades_dir.iterdir()):
            if u.is_dir() and not u.is_symlink():
                yield u.name, u


def _pastas_coleta(raiz):
    caixa = raiz / "caixa"
    if caixa.is_dir():
        for pasta in sorted(caixa.iterdir(), reverse=True):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pasta.name) and pasta.is_dir() and not pasta.is_symlink():
                yield pasta


def _coletas_com_correcao(origem):
    for unidade, raiz in _raizes_unidades(origem):
        for data_dir in reversed(list(_pastas_coleta(raiz))):
            for proc_dir in sorted(data_dir.iterdir()):
                if not proc_dir.is_dir() or proc_dir.is_symlink():
                    continue
                arq_cor = proc_dir / "correcao.json"
                if arq_cor.is_file() and not arq_cor.is_symlink():
                    yield unidade, data_dir.name, proc_dir.name, proc_dir


def achar_correcoes(origem):
    """Localiza todas as correções válidas e escolhe a pasta mais recente de cada processo."""
    por_processo = {}
    for unidade, data, processo, pasta in _coletas_com_correcao(origem):
        bruto = _ler_json(pasta / "correcao.json")
        if not isinstance(bruto, list):
            continue
        correcoes = [c for c in bruto if isinstance(c, dict) and str(c.get("texto", "")).strip()]
        if not correcoes:
            continue

        analise = _ler_json(pasta / "analise.json", {})
        if not isinstance(analise, dict):
            analise = {}

        classificacao = str(analise.get("classificacao") or "(sem classificação)").strip()
        profundidade = str(analise.get("profundidade") or "").strip().lower()
        score = pontuacao_substantiva(correcoes)
        chave_ordem = (
            data,
            score,
            ORDEM_PROFUNDIDADE.get(profundidade, 0),
            1 if unidade == "GEREST" else 0,
        )

        atual = por_processo.get(processo)
        if atual is None or chave_ordem > atual["_chave_ordem"]:
            por_processo[processo] = {
                "tipo": "correcao",
                "processo": processo,
                "numero": formatar_numero(processo),
                "unidade": unidade,
                "data_coleta": data,
                "origem_pasta": str(pasta),
                "classificacao": classificacao,
                "correcoes": correcoes,
                "analise": analise,
                "score": score,
                "_chave_ordem": chave_ordem,
            }

    candidatos = list(por_processo.values())
    for c in candidatos:
        c.pop("_chave_ordem", None)
    return candidatos


def _data_sei(valor):
    texto = str(valor or "").strip()
    try:
        return datetime.fromisoformat(texto).replace(tzinfo=None)
    except ValueError:
        for formato, tamanho in (("%d/%m/%Y %H:%M", 16), ("%d/%m/%Y", 10)):
            try:
                return datetime.strptime(texto[:tamanho], formato)
            except ValueError:
                continue
    return None


def _tipo_documento(titulo):
    titulo = re.sub(r"[.\s]+", " ", sem_acento(titulo)).strip()
    m = RE_TIPO_DOCUMENTO.match(titulo)
    return TIPOS_DOCUMENTO[m[1]] if m else None


def _metadados_saida(arq, unidade, iddoc, andamentos):
    """Cruza o número SEI do documento e as remessas registradas no histórico."""
    referencia = re.compile(rf"\b{iddoc}\b(?:\s*\(([^)]+)\))?")
    eventos = [(d, a.get("unidade"), a.get("descricao") or "")
               for a in andamentos if isinstance(a, dict) and (d := _data_sei(a.get("data")))]
    mencoes = [(d, m[1]) for d, un, desc in eventos
               if _normalizar_sigla(un) == unidade and (m := referencia.search(desc))]

    # O estado vincula a ocorrência da saída ao arquivo quando há várias passagens pela unidade.
    processo = arq.stem.rsplit("_", 1)[0]
    estado = _ler_json(arq.parent.parent / f"{processo}.json", {})
    registro = {}
    if isinstance(estado, dict):
        for chave in ("saida", "ultima_saida"):
            s = estado.get(chave)
            if isinstance(s, dict) and Path(s.get("arquivo_motivo") or ".").name == arq.name:
                registro = s
                break
    data_estado = _data_sei(registro.get("documento_data"))
    datas_doc = [d for d, _ in mencoes]
    if data_estado and (not datas_doc or data_estado.date() < min(datas_doc).date()):
        datas_doc.append(data_estado)
    if not datas_doc:
        return None, None, None
    # A primeira evidência limita a coleta mesmo quando o SEI registra outra assinatura depois.
    data_doc = min(datas_doc)
    tipo = _tipo_documento(registro.get("documento"))
    if not tipo:
        tipo = next((t for _, nome in sorted(mencoes, key=lambda x: x[0])
                     if (t := _tipo_documento(nome))), None)

    saidas = []
    for data, un, desc in eventos:
        if data < data_doc:
            continue
        remessa = RE_REMESSA.match(desc)
        destino = _normalizar_sigla(un)
        if remessa and _normalizar_sigla(remessa[1]) == unidade and destino and destino != unidade:
            saidas.append((data, destino))
        elif destino == unidade and RE_CONCLUSAO.match(desc):
            saidas.append((data, None))

    data_saida = _data_sei(registro.get("data"))
    if data_saida:
        saidas = [s for s in saidas if s[0] == data_saida]
    # Prioriza a remessa se houver também uma conclusão no mesmo minuto.
    saida = min(saidas, key=lambda s: (s[0], s[1] is None), default=None)
    return data_doc, tipo, saida


def _coleta_anterior(pastas, processo, data_documento):
    for pasta in pastas:
        if pasta.name >= data_documento.date().isoformat():
            continue
        proc = pasta / processo
        arq = proc / "analise.json"
        if proc.is_symlink() or arq.is_symlink():
            continue
        analise = _ler_json(arq)
        if not isinstance(analise, dict):
            continue
        data_analise = _data_sei(analise.get("analisado_em"))
        if data_analise and data_analise >= data_documento:
            continue
        return proc, analise
    return None


def achar_saidas(origem):
    """Localiza documentos finais com histórico e uma análise anterior na unidade."""
    candidatos = []
    descartes = Counter()
    for unidade, raiz in _raizes_unidades(origem):
        pastas = list(_pastas_coleta(raiz))
        for arq in sorted((raiz / "estado" / "saidas").glob("*.txt")):
            if not arq.is_file() or arq.is_symlink():
                continue
            processo, _, iddoc = arq.stem.rpartition("_")
            if not processo or not iddoc.isdecimal():
                descartes["sem número SEI do documento"] += 1
                continue
            arq_hist = arq.with_name(f"{processo}_andamentos.json")
            andamentos = _ler_json(arq_hist) if not arq_hist.is_symlink() else None
            if not isinstance(andamentos, list) or not andamentos:
                # Sem histórico: a 1ª assinatura do documento dá a data; o destino fica desconhecido (só o juiz avalia).
                datas = [datetime.strptime(d, "%d/%m/%Y") for d in RE_ASSINATURA.findall(
                    arq.read_text(encoding="utf-8", errors="replace"))]
                if not datas:
                    descartes["sem histórico nem data de assinatura"] += 1
                    continue
                data_doc, tipo, saida = min(datas), None, (None, None)
            else:
                data_doc, tipo, saida = _metadados_saida(arq, unidade, iddoc, andamentos)
            if data_doc is None:
                descartes["sem data comprovada do documento"] += 1
                continue
            coleta = _coleta_anterior(pastas, processo, data_doc)
            if coleta is None:
                descartes["sem coleta anterior com análise"] += 1
                continue
            if saida is None:
                descartes["sem remessa ou conclusão confirmada"] += 1
                continue
            texto = arq.read_text(encoding="utf-8", errors="replace").strip()
            if not texto:
                descartes["sem texto no documento"] += 1
                continue
            pasta, analise = coleta
            candidatos.append({
                "caso_id": f"{processo}__saida_{unidade}_{iddoc}",
                "tipo": "saida",
                "processo": processo,
                "numero": formatar_numero(processo),
                "unidade": unidade,
                "data_coleta": pasta.parent.name,
                "origem_pasta": str(pasta),
                "classificacao": str(analise.get("classificacao") or "(sem classificação)").strip(),
                "analise": analise,
                "score": (),
                "id_documento_final": iddoc,
                "data_documento_final": data_doc.date().isoformat(),
                "tipo_documento_final": tipo or next(
                    (t for linha in texto.splitlines()[:15] if (t := _tipo_documento(linha))), None
                ),
                "texto_documento_final": texto[:8000],
                "destino_real": saida[1],
                "destino_desconhecido": saida == (None, None) and not andamentos,
            })
    return candidatos, dict(descartes)


def selecionar_estratificado(candidatos, n=N_PADRAO):
    """Alterna unidades, fontes e classificações, priorizando correções substantivas no estrato."""
    if n <= 0 or not candidatos:
        return []

    estratos = defaultdict(lambda: defaultdict(lambda: defaultdict(deque)))
    for c in sorted(candidatos, key=lambda x: (x["score"], x["data_coleta"], x["processo"]), reverse=True):
        estratos[c["unidade"]][c.get("tipo", "correcao")][c["classificacao"]].append(c)
    unidades = deque(
        deque(deque(classes[cl] for cl in sorted(classes)) for _, classes in sorted(fontes.items()))
        for _, fontes in sorted(estratos.items())
    )
    selecionados = []
    while unidades and len(selecionados) < n:
        fontes = unidades.popleft()
        classes = fontes.popleft()
        fila = classes.popleft()
        selecionados.append(fila.popleft())
        if fila:
            classes.append(fila)
        if classes:
            fontes.append(classes)
        if fontes:
            unidades.append(fontes)

    return selecionados


def _texto_cita_vazamento(texto, processo, numero, digitos, trechos):
    if numero in texto or processo in texto or (digitos and digitos in texto):
        return True
    norm = re.sub(r"\s+", " ", sem_acento(texto))
    return any(t in norm for t in trechos)


def detectar_vazamentos_regras(processo, numero, textos_correcao, unidade, repo_base):
    """Identifica aprendizados.md e arquivos de regras que citam o processo/correção."""
    repo_base = Path(repo_base)
    digitos = so_digitos(numero)
    trechos = _trechos_relevantes_correcao(textos_correcao)
    retirados = []

    ap = repo_base / "aprendizados.md"
    motivo_ap = "sempre removido para evitar vazamento"
    if ap.is_file():
        txt = ap.read_text(encoding="utf-8", errors="replace")
        if _texto_cita_vazamento(txt, processo, numero, digitos, trechos):
            motivo_ap = "cita o processo/correção"
    retirados.append({"arquivo": "aprendizados.md", "motivo": motivo_ap})

    alvos = [repo_base / "CLAUDE.md", repo_base / "siglas.md"]
    perfil = repo_base / "unidades" / unidade / "perfil.md"
    if perfil.is_file():
        alvos.append(perfil)
    claude_dir = repo_base / ".claude"
    if claude_dir.is_dir():
        alvos.extend(sorted(claude_dir.rglob("*.md")))

    vistos = set()
    for arq in alvos:
        if not arq.is_file() or arq.is_symlink():
            continue
        rel = str(arq.relative_to(repo_base))
        if rel in vistos:
            continue
        vistos.add(rel)
        txt = arq.read_text(encoding="utf-8", errors="replace")
        if _texto_cita_vazamento(txt, processo, numero, digitos, trechos):
            retirados.append({"arquivo": rel, "motivo": "cita o processo/correção"})

    return retirados


def _limpar_bloco_incremental(texto):
    """Remove o bloco ##### ANÁLISE INCREMENTAL de para_analise.txt, se existir."""
    marcador = "##### ANÁLISE INCREMENTAL:"
    if marcador not in texto:
        return texto, False
    inicio = texto.find(marcador)
    resto = texto[inicio + len(marcador):]
    m = re.search(r"\n#####\s+", resto)
    if m:
        limpo = texto[:inicio].rstrip() + "\n\n" + resto[m.start() + 1:].lstrip()
    else:
        limpo = texto[:inicio].rstrip() + "\n"
    return limpo, True


def _filtrar_coleta_saida(pasta, saida):
    """Retira documentos e movimentos do dia do documento final em diante."""
    iddoc = saida["id_documento_final"]
    corte = saida["data_documento_final"]
    dados_arq = pasta / "dados.json"
    dados = _ler_json(dados_arq, {})
    if not isinstance(dados, dict):
        dados = {}
    docs = dados.get("documentos", [])
    ids = {iddoc}
    ordens = set()
    arquivos = set()

    def no_corte(valor):
        data = _data_sei(valor)
        return data is not None and data.date().isoformat() >= corte

    final = re.compile(rf"(?<!\d){iddoc}(?!\d)")
    ordens_final = [
        d["ordem"] for d in docs
        if isinstance(d.get("ordem"), int) and any(
            final.search(str(d.get(k) or "")) for k in ("id", "nome", "arquivo")
        )
    ]
    ordem_final = min(ordens_final, default=None)

    def depois_do_final(d):
        ordem = d.get("ordem")
        return (any(final.search(str(d.get(k) or "")) for k in ("id", "nome", "arquivo"))
                or no_corte(d.get("data"))
                or (not d.get("data") and ordem_final is not None
                    and isinstance(ordem, int) and ordem >= ordem_final))

    sobreviventes = []
    for d in docs:
        if depois_do_final(d):
            ordens.add(str(d.get("ordem")))
            arquivos.update(d.get("imagens") or [])
            if d.get("arquivo"):
                arquivos.add(d["arquivo"])
            num = re.search(r"\((\d+)\)\s*$", d.get("nome", ""))
            if num:
                ids.add(num[1])
        else:
            sobreviventes.append(d)

    re_ids = re.compile(r"(?<!\d)(?:" + "|".join(sorted(ids)) + r")(?!\d)")

    def ordem_removida(valor):
        return isinstance(valor, str) and valor.isdecimal() and str(int(valor)) in ordens

    retirados = []
    pasta_docs = pasta / "documentos"
    for arquivo in sorted(pasta_docs.glob("*")):
        if not arquivo.is_file():
            continue
        if (arquivo.name in arquivos or re_ids.search(arquivo.name)
                or ordem_removida(arquivo.name.split("_", 1)[0])):
            retirados.append(str(arquivo.relative_to(pasta)))
            arquivo.unlink()
    imgs_arq = pasta_docs / "_imagens.json"
    if imgs_arq.is_file() and ordens:
        imgs = _ler_json(imgs_arq, {})
        if isinstance(imgs, dict):
            _gravar_json(imgs_arq, {k: v for k, v in imgs.items() if not ordem_removida(k)})

    if "documentos" in dados:
        dados["documentos"] = sobreviventes
    if "andamentos" in dados:
        dados["andamentos"] = [
            a for a in dados["andamentos"]
            if not no_corte(a.get("data")) and not re_ids.search(a.get("descricao") or "")
        ]
    producao = dados.get("producao_unidade") or {}
    for chave in ("atual", "anteriores"):
        if chave in producao:
            producao[chave] = [d for d in producao[chave] if d.get("arquivo") not in arquivos
                               and str(d.get("ordem")) not in ordens and not depois_do_final(d)]
    registro = dados.get("saida")
    if isinstance(registro, dict) and (
        no_corte(registro.get("data")) or re_ids.search(str(registro.get("documento") or ""))
    ):
        del dados["saida"]
    if dados:
        _gravar_json(dados_arq, dados)

    def manter_linha(linha):
        ordem = re.match(r"(\d+)\s", linha)
        if (ordem and ordem_removida(ordem[1])) or re_ids.search(linha):
            return False
        cabecalho = linha.removeprefix("Último andamento: ")
        return not (" | " in cabecalho and no_corte(cabecalho.split(" | ", 1)[0]))

    for nome in sorted(ARQUIVOS_COLETA_NUCLEO - {"dados.json"}):
        arq = pasta / nome
        if not arq.is_file():
            continue
        antes = arq.read_text(encoding="utf-8", errors="replace")
        cabecalho, *blocos = re.split(r"(?m)(?=^##### DOCUMENTO \d+:)", antes)
        partes = ["".join(linha for linha in cabecalho.splitlines(keepends=True) if manter_linha(linha))]
        for bloco in blocos:
            titulo = bloco.splitlines()[0]
            ordem = re.match(r"##### DOCUMENTO (\d+):", titulo)
            if not ordem_removida(ordem[1]) and not re_ids.search(titulo):
                partes.append(bloco)
        depois = "".join(partes)
        if depois != antes:
            arq.write_text(depois, encoding="utf-8")
            retirados.append(f"{nome} (documentos ou andamentos da saída)")
    return retirados


def copiar_pasta_congelada(origem_pasta, destino_pasta, textos_correcao, *, saida=None):
    """Copia a pasta do processo congelada sem analise/correcao/vazamentos, de forma idempotente."""
    origem_pasta = Path(origem_pasta)
    destino_pasta = Path(destino_pasta)
    destino_pasta.parent.mkdir(parents=True, exist_ok=True)

    trechos = _trechos_relevantes_correcao(textos_correcao)
    retirados = []

    tmp_dir = Path(tempfile.mkdtemp(prefix=f".tmp-{destino_pasta.name}-", dir=destino_pasta.parent))
    try:
        for item in sorted(origem_pasta.iterdir()):
            nome = item.name
            nome_low = nome.lower()
            if item.is_symlink():
                retirados.append(f"{nome} (symlink)")
                continue
            if item.is_dir():
                shutil.copytree(item, tmp_dir / nome, ignore=_ignorar_symlinks if saida else None,
                                ignore_dangling_symlinks=True)
                continue
            if not item.is_file():
                continue

            if nome in ARQUIVOS_EXCLUIDOS_EXATOS or nome_low.startswith(("analise", "revisao")):
                retirados.append(nome)
                continue

            if nome == "para_analise.txt":
                conteudo = item.read_text(encoding="utf-8", errors="replace")
                limpo, removeu = _limpar_bloco_incremental(conteudo)
                (tmp_dir / nome).write_text(limpo, encoding="utf-8")
                if removeu:
                    retirados.append("para_analise.txt (bloco ANÁLISE INCREMENTAL)")
                continue

            if nome not in ARQUIVOS_COLETA_NUCLEO:
                conteudo = item.read_text(encoding="utf-8", errors="replace")
                norm = re.sub(r"\s+", " ", sem_acento(conteudo))
                if "nao procede" in norm or any(t in norm for t in trechos):
                    retirados.append(f"{nome} (conteúdo com correção)")
                    continue

            shutil.copyfile(item, tmp_dir / nome)

        if saida is not None:
            retirados.extend(_filtrar_coleta_saida(tmp_dir, saida))
        if destino_pasta.exists():
            shutil.rmtree(destino_pasta)
        tmp_dir.replace(destino_pasta)
    except Exception:
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    return sorted(retirados)


def _ignorar_symlinks(pasta, nomes):
    return [nome for nome in nomes if (Path(pasta) / nome).is_symlink()]


def _resumir_analise_original(analise, tipo="correcao"):
    if tipo == "saida":
        return {k: analise.get(k) for k in (
            "provavel_resposta", "resposta", "destino_sugerido", "competencia", "documento_gerest", "modelo",
        )}
    campos = (
        "classificacao",
        "provavel_resposta",
        "resposta",
        "competencia",
        "competencia_gerest",
        "destino_sugerido",
        "pendencias",
        "confianca",
        "modelo",
        "unidade",
        "profundidade",
        "analisado_em",
    )
    return {k: analise.get(k) for k in campos if k in analise}


def _conferir_acesso(caso, congelada=None):
    import sei_unidades
    from jasei import analise as AN
    from sei_resumo import ler_json_objeto

    numero = caso.get("numero")
    if not caso.get("origem_pasta") or not so_digitos(numero) or caso.get("unidade") not in sei_unidades.perfis():
        raise ValueError("Não foi possível confirmar a origem do caso.")
    with sei_unidades.usar(caso["unidade"]):
        for pasta in (Path(caso["origem_pasta"]), congelada):
            if pasta is None:
                continue
            dados = ler_json_objeto(AN.AG.arquivo_da_pasta(pasta, "dados.json"))
            if so_digitos(dados.get("numero")) != so_digitos(numero):
                raise ValueError("O número da coleta diverge do caso.")
            if AN._pasta_avulsa_restrita(pasta, nivel_restrito_ok=AN._restrito_da_unidade_ativa(numero, pasta)):
                raise ValueError(AN.US.NEGADO_RESTRITO)


def montar(n=N_PADRAO, origem=ORIGEM_PADRAO, saida=SAIDA_PADRAO, repo_base=REPO_BASE):
    """Monta os casos congelados e seus gold.json em <saida>/casos/."""
    origem = Path(origem)
    saida = Path(saida)
    casos_dir = saida / "casos"
    casos_dir.mkdir(parents=True, exist_ok=True)

    correcoes = achar_correcoes(origem)
    saidas, descartes = achar_saidas(origem)
    candidatos = correcoes + saidas
    selecionados = selecionar_estratificado(candidatos, n=n)

    resumo_casos = []
    for c in selecionados:
        try:
            _conferir_acesso(c)
        except (OSError, ValueError) as erro:
            print(f"Caso {c['processo']} recusado. {erro}", file=sys.stderr)
            continue
        processo = c["processo"]
        tipo = c["tipo"]
        caso_id = c.get("caso_id", processo)
        caso_dir = casos_dir / caso_id
        caso_dir.mkdir(parents=True, exist_ok=True)

        textos = [x["texto"].strip() for x in c.get("correcoes", [])]
        referencia = [c["texto_documento_final"]] if tipo == "saida" else textos

        retirados_pasta = copiar_pasta_congelada(
            Path(c["origem_pasta"]),
            caso_dir / "processo",
            textos,
            saida=c if tipo == "saida" else None,
        )
        retirados_regras = detectar_vazamentos_regras(
            processo,
            c["numero"],
            referencia,
            c["unidade"],
            repo_base,
        )

        gold = {
            "caso_id": caso_id,
            "tipo": tipo,
            "processo": processo,
            "numero": c["numero"],
            "unidade": c["unidade"],
            "data_coleta": c["data_coleta"],
            "origem_pasta": c["origem_pasta"],
            "classificacao": c["classificacao"],
            "modelo_original": c["analise"].get("modelo"),
            "analise_original": _resumir_analise_original(c["analise"], tipo),
            "vazamento_retirado": {
                "pasta_processo": retirados_pasta,
                "regras_e_aprendizados": retirados_regras,
            },
        }
        if tipo == "saida":
            gold.update({k: c[k] for k in (
                "id_documento_final", "data_documento_final", "tipo_documento_final",
                "texto_documento_final", "destino_real", "destino_desconhecido",
            )})
            metrica = {"destino_real": c["destino_real"], "destino_desconhecido": c.get("destino_desconhecido", False)}
        else:
            nao_procede = extrair_nao_procede(textos)
            indicacoes = extrair_competencia_destino_gold(textos)
            gold.update(
                correcoes=c["correcoes"], textos_correcao=textos, nao_procede=nao_procede,
                indicacao_competencia=indicacoes["competencia"], indicacao_destino=indicacoes["destino"],
            )
            metrica = {"qtd_nao_procede": len(nao_procede)}
        _gravar_json(caso_dir / "gold.json", gold)
        resumo_casos.append(
            {
                "caso_id": caso_id,
                "tipo": tipo,
                "processo": processo,
                "numero": c["numero"],
                "unidade": c["unidade"],
                "data_coleta": c["data_coleta"],
                "classificacao": c["classificacao"],
                "modelo_original": gold["modelo_original"],
                **metrica,
                "vazamento_regras": [r["arquivo"] for r in retirados_regras],
            }
        )

    _gravar_json(
        casos_dir / "_indice.json",
        {
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "origem": str(origem),
            "total_candidatos_unicos": len({c["processo"] for c in candidatos}),
            "candidatos_por_tipo": {"correcao": len(correcoes), "saida": len(saidas)},
            "saidas_descartadas": descartes,
            "total_montados": len(resumo_casos),
            "casos": resumo_casos,
        },
    )
    return resumo_casos


def mem_disponivel_gb(caminho=Path("/proc/meminfo")):
    """Lê MemAvailable de /proc/meminfo e devolve o valor em GB."""
    try:
        for linha in Path(caminho).read_text(encoding="utf-8", errors="replace").splitlines():
            if linha.startswith("MemAvailable:"):
                partes = linha.split()
                if len(partes) >= 2:
                    return int(partes[1]) / (1024 * 1024)
    except (OSError, ValueError):
        return None
    return None


def _remover_linhas_vazamento(caminho, processo, numero, digitos, trechos):
    txt = caminho.read_text(encoding="utf-8", errors="replace")
    novas = []
    alterou = False
    for linha in txt.splitlines(keepends=True):
        if _texto_cita_vazamento(linha, processo, numero, digitos, trechos):
            alterou = True
            continue
        novas.append(linha)
    if alterou:
        caminho.write_text("".join(novas), encoding="utf-8")


def sanitizar_area(area, gold, roteiro=ROTEIRO_PADRAO):
    """Remove aprendizados.md e qualquer vazamento em arquivos de regras dentro da área preparada."""
    area = Path(area)
    ap = area / "aprendizados.md"
    if ap.exists() or ap.is_symlink():
        ap.unlink()

    processo = gold["processo"]
    numero = gold["numero"]
    digitos = so_digitos(numero)
    referencia = ([gold["texto_documento_final"]] if gold.get("tipo") == "saida"
                  else gold.get("textos_correcao", []))
    trechos = _trechos_relevantes_correcao(referencia)

    essenciais = {"CLAUDE.md", "perfil.md", f".claude/commands/{roteiro}"}
    marcados = {
        r["arquivo"]
        for r in (gold.get("vazamento_retirado") or {}).get("regras_e_aprendizados", [])
        if isinstance(r, dict) and r.get("arquivo")
    }

    alvos = [area / "CLAUDE.md", area / "perfil.md", area / "siglas.md"]
    if (area / ".claude").is_dir():
        alvos.extend(sorted((area / ".claude").rglob("*.md")))

    for arq in alvos:
        if not arq.is_file() or arq.is_symlink():
            continue
        rel = str(arq.relative_to(area))
        txt = arq.read_text(encoding="utf-8", errors="replace")
        tem_vazamento = rel in marcados or _texto_cita_vazamento(txt, processo, numero, digitos, trechos)
        if not tem_vazamento:
            continue
        if rel in essenciais:
            _remover_linhas_vazamento(arq, processo, numero, digitos, trechos)
        else:
            arq.unlink()

    pasta_proc = area / processo
    for nome_proibido in ("analise.json", "analise_anterior.json", "correcao.json"):
        alvo = pasta_proc / nome_proibido
        if alvo.exists() or alvo.is_symlink():
            alvo.unlink()


def preparar_area_isolada(caso_dir, gold, saida, repo_base, roteiro=ROTEIRO_PADRAO):
    """Usa AG.preparar_area apontando para pasta descartável e caixa vazia (sem vazar produção)."""
    import sei_unidades
    from jasei import antigravity as AG
    from jasei import nucleo as N

    _conferir_acesso(gold, Path(caso_dir) / "processo")
    areas_dir = (Path(saida) / "areas").resolve()
    areas_dir.mkdir(parents=True, exist_ok=True)
    caixa_vazia = areas_dir / "_caixa_vazia"
    (caixa_vazia / "caixa").mkdir(parents=True, exist_ok=True)
    for sigla in sei_unidades.perfis():
        if sigla != sei_unidades.PADRAO:
            (caixa_vazia / "unidades" / sigla / "caixa").mkdir(parents=True, exist_ok=True)

    with patch.object(AG, "AREAS", areas_dir), \
            patch.object(N, "BASE", Path(repo_base)), patch.object(N, "evento"), \
            patch.object(sei_unidades, "BASE", caixa_vazia):
        area = AG.preparar_area(gold["numero"], Path(caso_dir) / "processo", roteiro, gold["unidade"])

    sanitizar_area(area, gold, roteiro=roteiro)
    return area


def _negacoes_claude_gabarito(area, saida, repo_base):
    from jasei import analise as AN

    casa = _home_real()
    bloqueados = {
        casa / ".config/sei_coleta",
        casa / ".ssh",
        casa / ".claude",
        casa / ".claude-conta2",
        casa / ".claude-conta3",
        ORIGEM_PADRAO,
        Path(saida) / "casos",
        Path(saida) / "resultados",
    }
    if Path.home() != casa:
        bloqueados.update({Path.home() / ".config/sei_coleta", Path.home() / ".ssh", Path.home() / ".claude*"})
    regras = AN.negar_leitura(bloqueados)
    regras += [f"Edit(//{str(p).lstrip('/')}/**)" for p in sorted(bloqueados)]
    regras += [
        f"Edit(//{str(Path(repo_base)).lstrip('/')}/**)",
        f"Edit(//{str(Path(area) / 'normas').lstrip('/')}/**)",
    ]
    return regras


def comando_claude_gabarito(area, modelo_curto, prompt, saida, repo_base):
    """Monta comando claude -p equivalente ao comando_claude de jasei/analise.py, isolado na área."""
    from jasei import analise as AN
    from jasei import nucleo as N

    normas_area = Path(area) / "normas"
    normas_repo = Path(repo_base) / "normas"
    if normas_repo.is_dir():
        if normas_area.is_dir() and not normas_area.is_symlink() and not any(normas_area.iterdir()):
            normas_area.rmdir()
        if not normas_area.exists() and not normas_area.is_symlink():
            os.symlink(normas_repo.resolve(), normas_area)

    claude_bin = AN.achar_claude() or "claude"
    bloqueadas = list(N.FERRAMENTAS_BLOQUEADAS) + _negacoes_claude_gabarito(area, saida, repo_base)
    cmd = [
        claude_bin,
        "-p",
        prompt,
        "--permission-mode",
        "acceptEdits",
        "--output-format",
        "json",
        "--tools",
        ",".join(N.FERRAMENTAS_CLAUDE),
    ]
    if normas_repo.is_dir():
        cmd += ["--add-dir", str(normas_repo)]
    cmd += [
        "--disallowedTools",
        ",".join(bloqueadas),
        *N.CLAUDE_ENXUTO,
    ]
    perfil = Path(area) / "perfil.md"
    if perfil.is_file():
        cmd += ["--append-system-prompt-file", str(perfil)]
    cmd += ["--model", modelo_curto]
    return cmd


def _prompt_gabarito(numero, roteiro, area, para_claude=False):
    from jasei import antigravity as AG

    texto = AG.pedido(numero, roteiro, area)
    if para_claude:
        texto = re.sub(
            r"No terminal, use somente estes comandos.*?gravar arquivos\.",
            "Não use o terminal; use apenas as ferramentas de arquivo.",
            texto,
            flags=re.DOTALL,
        )
    return texto


def _carregar_casos(saida, filtro_caso=None, limite=None):
    casos_dir = Path(saida) / "casos"
    if not casos_dir.is_dir():
        return []
    dig_filtro = so_digitos(filtro_caso) if filtro_caso else ""
    indice = _ler_json(casos_dir / "_indice.json", {})
    if isinstance(indice, dict) and isinstance(indice.get("casos"), list):
        vigentes = {c.get("caso_id", c.get("processo")) for c in indice["casos"]}
    else:
        vigentes = None
    selecionados = []
    for p in sorted(casos_dir.iterdir()):
        if not p.is_dir() or p.name.startswith(".") or (vigentes is not None and p.name not in vigentes):
            continue
        gold = _ler_json(p / "gold.json")
        if not isinstance(gold, dict):
            continue
        if filtro_caso:
            bate = filtro_caso in (p.name, gold.get("processo"), gold.get("numero")) or (
                dig_filtro and dig_filtro == so_digitos(gold.get("processo", p.name))
            )
            if not bate:
                continue
        selecionados.append((p, gold))
    if limite is not None and limite >= 0:
        selecionados = selecionados[:limite]
    return selecionados


def _versao_referencia(gold):
    return hashlib.sha256(json.dumps(gold, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=16384)
def _hash_norma(arq, dispositivo, inode, tamanho, modificado, alterado):
    with arq.open("rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


def _versao_entrada(area, roteiro, repo_base=REPO_BASE):
    """Identifica os autos e as regras efetivamente disponibilizados, depois do isolamento."""
    h = hashlib.sha256(roteiro.encode() + b"\0")
    for arq in sorted(area.rglob("*")):
        if arq.is_symlink():
            raise ValueError("A área de comparação contém um link simbólico.")
        if arq.is_file():
            h.update(os.fsencode(arq.relative_to(area)) + b"\0")
            with arq.open("rb") as f:
                h.update(hashlib.file_digest(f, "sha256").digest())
    normas = Path(repo_base) / "normas"
    if normas.is_dir():
        for arq in sorted(normas.rglob("*")):
            if arq.is_symlink():
                raise ValueError("A biblioteca de normas contém um link simbólico.")
            if arq.is_file():
                st = arq.stat()
                h.update(os.fsencode(arq.relative_to(repo_base)) + b"\0")
                h.update(_hash_norma(arq, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    return h.hexdigest()


def _ler_resultado_area(area, numero, unidade=None):
    from jasei import antigravity as AG

    try:
        return AG.ler_analise(area, numero, unidade=unidade), True, None
    except Exception as err:
        try:
            bruto = AG._ler_saida(area, numero, "analise.json")
            if isinstance(bruto, dict):
                return bruto, False, str(err)
        except Exception:
            pass
        return None, False, str(err)


def rodar(
    motor,
    *,
    caso=None,
    limite=None,
    saida=SAIDA_PADRAO,
    repo_base=REPO_BASE,
    roteiro=ROTEIRO_PADRAO,
    prazo_s=900,
    meminfo_path=Path("/proc/meminfo"),
):
    """Executa o motor escolhido sobre os casos congelados, um por vez."""
    if motor not in MOTORES:
        raise ValueError(f"Motor inválido: {motor!r}. Use um de: {', '.join(MOTORES)}")

    from jasei import analise as AN
    from jasei import antigravity as AG
    from jasei import nucleo as N

    saida = Path(saida)
    casos = _carregar_casos(saida, filtro_caso=caso, limite=limite)
    if not casos:
        print("Nenhum caso encontrado para executar.")
        return 1

    areas_dir = (saida / "areas").resolve()
    codex_sessoes = (saida / "codex_sessoes").resolve()

    for caso_dir, gold in casos:
        mem_gb = mem_disponivel_gb(meminfo_path)
        if mem_gb is None or mem_gb < MEM_MIN_GB:
            msg_mem = "indisponível" if mem_gb is None else f"{mem_gb:.2f} GB"
            print(
                f"Recusado antes do caso {gold['processo']}: MemAvailable={msg_mem} "
                f"(mínimo exigido: {MEM_MIN_GB:.1f} GB)."
            )
            return 2

        area = preparar_area_isolada(caso_dir, gold, saida, repo_base, roteiro=roteiro)
        res_dir = saida / "resultados" / motor / caso_dir.name
        res_dir.mkdir(parents=True, exist_ok=True)
        inicio = time.monotonic()
        tokens = {}
        custo_usd = None
        codigo_saida = 1
        saida_cli = ""
        analise = None
        analise_valida = False
        erro = None
        versao_entrada = None

        try:
            versao_entrada = _versao_entrada(area, roteiro, repo_base)
            eh_claude = motor.startswith("claude-")
            prompt = _prompt_gabarito(gold["numero"], roteiro, area, para_claude=eh_claude)

            if eh_claude:
                modelo_curto = motor.split("-", 1)[1]
                cmd = comando_claude_gabarito(area, modelo_curto, prompt, saida, repo_base)
                env = dict(os.environ)
                claude_dir = str(Path(cmd[0]).parent)
                if claude_dir and claude_dir not in env.get("PATH", ""):
                    env["PATH"] = f"{claude_dir}:{env.get('PATH', '')}"
                _conferir_acesso(gold, caso_dir / "processo")
                proc = subprocess.run(
                    cmd,
                    cwd=area,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=prazo_s,
                )
                codigo_saida = proc.returncode
                saida_cli = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                _, custo_usd = AN.resultado_claude(proc.stdout or "")
                tokens = AN.tokens_ultimos()
            else:
                env = {
                    k: os.environ[k]
                    for k in ("PATH", "LANG", "LC_ALL", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
                    if k in os.environ
                }
                env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
                with patch.object(N, "BASE", Path(repo_base)), \
                        patch.object(AG, "AREAS", areas_dir), \
                        patch.object(AG, "CODEX_SESSOES", codex_sessoes):
                    cmd = AG.comando(motor, area, prompt, prazo_s)
                _conferir_acesso(gold, caso_dir / "processo")
                proc = subprocess.run(
                    cmd,
                    cwd=area,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=prazo_s + 30,
                )
                codigo_saida = proc.returncode
                saida_cli = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")

            analise, analise_valida, erro_leitura = _ler_resultado_area(area, gold["numero"], gold.get("unidade"))
            analise_valida = analise_valida and codigo_saida == 0
            if erro_leitura and not analise_valida:
                erro = erro_leitura
        except subprocess.TimeoutExpired:
            codigo_saida = -1
            erro = f"Tempo limite excedido ({prazo_s}s)"
        except Exception as exc:
            codigo_saida = 1
            erro = f"{type(exc).__name__}: {exc}"
        finally:
            segundos = round(time.monotonic() - inicio, 2)
            if analise is not None:
                _gravar_json(res_dir / "meta.json", {"analise_valida": False})
                analise_gravar = dict(analise, motor=motor)
                _gravar_json(res_dir / "analise.json", analise_gravar)
            meta = {
                "motor": motor,
                "processo": gold["processo"],
                "numero": gold["numero"],
                "unidade": gold["unidade"],
                "codigo_saida": codigo_saida,
                "versao_entrada": versao_entrada,
                "versao_referencia": _versao_referencia(gold),
                "segundos": segundos,
                "tokens": tokens,
                "custo_usd": custo_usd,
                "analise_valida": analise_valida,
                "analise_sha256": _versao_referencia(analise_gravar) if analise is not None else None,
                "erro": erro,
                "executado_em": datetime.now().isoformat(timespec="seconds"),
            }
            _gravar_json(res_dir / "meta.json", meta)
            if saida_cli:
                gravar_atomico(res_dir / "saida.txt", saida_cli)
            shutil.rmtree(area, ignore_errors=True)

    return 0


def _normalizar_sigla(valor):
    return sem_acento(valor).split("/")[-1].strip().upper()


def _resposta(analise):
    r = analise.get("resposta")
    return {k: r[k] for k in ("tipo_sei", "destinatario", "modelo_id", "motivo")
            if isinstance(r, dict) and isinstance(r.get(k), str)}


def _tipo_documento_sugerido(analise):
    if "resposta" in analise:
        return _tipo_documento(_resposta(analise).get("tipo_sei"))
    # Resultados antigos só são comparáveis se a própria recomendação indicar o ato.
    resposta = analise.get("provavel_resposta")
    tipo = _tipo_documento(resposta)
    if tipo:
        return tipo
    ato = RE_ATO_SUGERIDO.search(re.sub(r"[.\s]+", " ", sem_acento(resposta)))
    if ato:
        return TIPOS_DOCUMENTO[ato[1]]
    return None


def avaliar_caso_deterministico(gold, analise):
    """Calcula métricas determinísticas de um caso para uma análise gerada."""
    if gold.get("tipo") == "saida":
        destino_real = _normalizar_sigla(gold.get("destino_real"))
        tipo_real = _tipo_documento(gold.get("tipo_documento_final"))
        destinatario = _normalizar_sigla(_resposta(analise).get("destinatario"))
        tipo_sugerido = _tipo_documento_sugerido(analise)
        return {
            "destino_ok": destinatario == destino_real if destino_real and destinatario else None,
            "tipo_documento_ok": tipo_sugerido == tipo_real if tipo_real and tipo_sugerido else None,
        }

    itens_np = gold.get("nao_procede") or []
    pendencias = analise.get("pendencias") or []
    repetidos = casar_nao_procede(itens_np, pendencias)

    ind_comp = gold.get("indicacao_competencia")
    comp_ok = None
    if ind_comp is not None:
        comp_nova = sem_acento(analise.get("competencia_gerest") or "")
        comp_ok = comp_nova == sem_acento(ind_comp)

    ind_dest = gold.get("indicacao_destino")
    dest_ok = None
    if ind_dest is not None:
        alvo = _normalizar_sigla(ind_dest)
        dest_novo = _normalizar_sigla(analise.get("destino_sugerido"))
        comp_txt = str(analise.get("competencia") or "").upper()
        dest_ok = bool(alvo and (dest_novo == alvo or re.search(rf"\b{re.escape(alvo)}\b", comp_txt)))

    return {
        "nao_procede_total": len(itens_np),
        "falsos_positivos_repetidos": len(repetidos),
        "casamentos": repetidos,
        "competencia_ok": comp_ok,
        "destino_ok": dest_ok,
    }


def prompt_juiz(gold, analise):
    """Monta prompt cego (sem identificar o motor) para o juiz Codex read-only."""
    analise_cega = {
        k: analise.get(k)
        for k in (
            "classificacao",
            "prioridade",
            "pedido",
            "provavel_resposta",
            "competencia",
            "competencia_gerest",
            "destino_sugerido",
            "pendencias",
            "confianca",
        )
        if k in analise
    }
    if "resposta" in analise:
        analise_cega["resposta"] = _resposta(analise)
    gold_cego = {
        "numero": gold.get("numero"),
        "unidade": gold.get("unidade"),
        "classificacao": gold.get("classificacao"),
    }
    if gold.get("tipo") == "saida":
        referencia = "o documento final do servidor e a movimentação efetiva do processo"
        gold_cego.update({k: gold.get(k) for k in (
            "texto_documento_final", "tipo_documento_final", "destino_real",
        )})
        if "documento_gerest" in analise:
            analise_cega["documento_gerest"] = analise["documento_gerest"]
    else:
        referencia = "as correções dos servidores"
        gold_cego.update(
            textos_correcao=gold.get("textos_correcao") or [],
            nao_procede=gold.get("nao_procede") or [],
            indicacao_competencia=gold.get("indicacao_competencia"),
            indicacao_destino=gold.get("indicacao_destino"),
        )
    return (
        f"Avalie a análise abaixo comparando-a com {referencia} (gabarito).\n"
        "Responda SOMENTE com um objeto JSON válido no formato:\n"
        '{"acertos": <int>, "falsos_positivos": <int>, "omissoes": <int>, "nota": <float 0-10>, "motivo": "<texto curto>"}\n\n'
        f"GABARITO:\n{json.dumps(gold_cego, ensure_ascii=False, indent=2)}\n\n"
        f"ANÁLISE AVALIADA:\n{json.dumps(analise_cega, ensure_ascii=False, indent=2)}\n"
    )


def _extrair_json_juiz(texto):
    bruto = str(texto or "").strip()
    candidatos = [bruto]
    for bloco in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", bruto, flags=re.DOTALL | re.IGNORECASE):
        candidatos.append(bloco)
    if "{" in bruto and "}" in bruto:
        candidatos.append(bruto[bruto.find("{"):bruto.rfind("}") + 1])
    for cand in candidatos:
        try:
            obj = json.loads(cand)
        except ValueError:
            continue
        if isinstance(obj, dict) and {"acertos", "falsos_positivos", "omissoes", "nota", "motivo"} <= set(obj):
            nota = float(obj["nota"])
            if 0 <= nota <= 10:
                return {
                    "acertos": int(obj["acertos"]),
                    "falsos_positivos": int(obj["falsos_positivos"]),
                    "omissoes": int(obj["omissoes"]),
                    "nota": nota,
                    "motivo": str(obj["motivo"]),
                }
    raise ValueError("Saída do juiz não contém JSON válido no formato esperado.")


def executar_juiz(gold, analise, codex_bin=None, timeout=180, *, congelada):
    """Chama codex exec -s read-only com prompt cego ao motor."""
    binario = codex_bin or shutil.which("codex") or str(_home_real() / ".local/bin/codex")
    _conferir_acesso(gold, congelada)
    prompt = prompt_juiz(gold, analise)
    proc = subprocess.run(
        [binario, "exec", "--skip-git-repo-check", "-s", "read-only", "--", prompt],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Juiz codex falhou (código {proc.returncode}): {proc.stderr.strip()[:200]}")
    return _extrair_json_juiz(proc.stdout)


def _entrega_valida(gold, analise, meta):
    from jasei.validacao_analise import validar_analise

    if (not isinstance(analise, dict) or not isinstance(meta, dict) or meta.get("analise_valida") is False
            or meta.get("codigo_saida", 0) != 0 or meta.get("erro")):
        return False
    if "analise_sha256" in meta and meta["analise_sha256"] != _versao_referencia(analise):
        return False
    if "versao_referencia" in meta and meta["versao_referencia"] != _versao_referencia(gold):
        return False
    try:
        validar_analise(analise, numero=gold.get("numero"), unidade=gold.get("unidade"), legado=True)
    except (TypeError, ValueError):
        return False
    return True


def _medida(valor):
    if type(valor) in (int, float) and 0 <= valor <= sys.float_info.max and math.isfinite(valor):
        return valor
    return None


def _por_entrega(casos, campo, entregas):
    valores = [_medida(caso.get(campo)) for caso in casos]
    if entregas and None not in valores and _medida(sum(valores)) is not None:
        return round(sum(valores) / entregas, 6)
    return None


def _resumo_avaliacao(motor, tipo, casos):
    tentativas = len(casos)
    validas = [d for d in casos if d["entrega_valida"]]
    consumo = {campo + "_por_entrega": _por_entrega(casos, campo, len(validas))
               for campo in ("segundos", "custo_usd", "tk_entrada", "tk_saida", "tk_lido", "tk_gravado")}
    casos = validas
    notas = [d["juiz"]["nota"] for d in casos if d["juiz"]]
    tempos = [d["segundos"] for d in casos if _medida(d["segundos"]) is not None]
    resumo = {
        "motor": motor,
        "tipo": tipo,
        "casos": tentativas,
        "entregas_validas": len(casos),
        "falhas_entrega": tentativas - len(casos),
        **consumo,
        "nota_media_juiz": round(sum(notas) / len(notas), 2) if notas else None,
        "tempo_medio_s": round(sum(tempos) / len(tempos), 2) if tempos else None,
    }
    if tipo == "saida":
        metricas = {"destino": ("destino_ok",), "tipo_documento": ("tipo_documento_ok",)}
    else:
        resumo.update(
            falsos_positivos_repetidos=sum(d["falsos_positivos_repetidos"] for d in casos),
            nao_procede_total=sum(d["nao_procede_total"] for d in casos),
        )
        metricas = {"comp_dest": ("competencia_ok", "destino_ok")}
    for nome, chaves in metricas.items():
        valores = [d[chave] for d in casos for chave in chaves if d[chave] is not None]
        resumo[f"{nome}_ok"] = sum(valores)
        resumo[f"{nome}_total"] = len(valores)
    return resumo


def _pares(detalhes):
    """Compara o mesmo campo nos mesmos casos, com os mesmos arquivos disponíveis."""
    grupos = defaultdict(lambda: defaultdict(dict))
    for d in detalhes:
        grupos[d["tipo"]][d["motor"]][d["caso_id"]] = d
    pares = []
    for tipo, motores in sorted(grupos.items()):
        for a, b in combinations(sorted(motores), 2):
            ids = motores[a].keys() & motores[b].keys()
            if not ids:
                continue
            comuns, sem_versao = [], 0
            for caso in sorted(ids):
                x, y = motores[a][caso], motores[b][caso]
                if not (x["versao_entrada"] and y["versao_entrada"]):
                    sem_versao += 1
                elif x["versao_entrada"] == y["versao_entrada"] and x["referencia_atual"] and y["referencia_atual"]:
                    comuns.append((x, y))
            validos = [(x, y) for x, y in comuns if x["entrega_valida"] and y["entrega_valida"]]
            campos = ("tipo_documento_ok", "destino_ok") if tipo == "saida" else ("competencia_ok", "destino_ok")
            acertos = {}
            for campo in campos:
                validas = [(x[campo], y[campo]) for x, y in validos if None not in (x[campo], y[campo])]
                acertos[campo] = {"total": len(validas), "acertos": [sum(coluna) for coluna in zip(*validas)] or [0, 0]}
            pares.append({"tipo": tipo, "motores": [a, b], "em_comum": len(ids), "sem_versao": sem_versao,
                          "divergentes": len(ids) - len(comuns) - sem_versao, "mesma_entrada": len(comuns),
                          "validas_nos_dois": len(validos), "por_unidade": dict(Counter(x["unidade"] for x, _ in comuns)),
                          "acertos": acertos})
    return pares


def _relatorio_avaliacao(resumo_motores, detalhes, pares=(), *, agregado=False):
    linhas = ["# Relatório do Gabarito", "", f"Gerado em {datetime.now().isoformat(timespec='seconds')}"]
    fontes = (
        ("correcao", "Correções", "Falsos positivos repetidos", "Competência/Destino OK"),
        ("saida", "Saídas", "Destinatário × remessa OK", "Tipo de documento OK"),
    )
    linhas += ["", "Cada pasta de resultado conta como uma tentativa. As notas comparam somente campos disponíveis "
               "nas entregas válidas. Para saídas, a remessa observada serve de referência para o destinatário e "
               "pode diferir do destinatário final. A unidade competente é medida separadamente nas correções."]
    for tipo, titulo, coluna_1, coluna_2 in fontes:
        linhas += [
            "", f"## {titulo}", "",
            f"| Motor | Entregas válidas/tentativas | {coluna_1} | {coluna_2} | Nota média (juiz) | Tempo médio das válidas (s) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in resumo_motores:
            if r["tipo"] != tipo:
                continue
            if tipo == "saida":
                m1 = f"{r['destino_ok']}/{r['destino_total']}" if r["destino_total"] else "-"
                m2 = (f"{r['tipo_documento_ok']}/{r['tipo_documento_total']}"
                      if r["tipo_documento_total"] else "-")
            else:
                m1 = f"{r['falsos_positivos_repetidos']}/{r['nao_procede_total']}"
                m2 = f"{r['comp_dest_ok']}/{r['comp_dest_total']}" if r["comp_dest_total"] else "-"
            nota = f"{r['nota_media_juiz']:.2f}" if r["nota_media_juiz"] is not None else "-"
            tempo = f"{r['tempo_medio_s']:.2f}" if r["tempo_medio_s"] is not None else "-"
            linhas.append(f"| {r['motor']} | {r['entregas_validas']}/{r['casos']} | {m1} | {m2} | {nota} | {tempo} |")

        if agregado:
            continue
        casos = [d for d in detalhes if d["tipo"] == tipo]
        if casos:
            linhas += ["", "### Detalhamento por caso", ""]
        for d in casos:
            if not d["entrega_valida"]:
                linhas.append(f"- `{d['motor']}` · `{d['caso_id']}` ({d['unidade']}) · entrega ausente ou inválida")
                continue
            if tipo == "saida":
                resultado = f"destino OK={d['destino_ok']}, tipo de documento OK={d['tipo_documento_ok']}"
            else:
                resultado = f"FP repetidos {d['falsos_positivos_repetidos']}/{d['nao_procede_total']}"
            nota = f"{d['juiz']['nota']:.1f}" if d["juiz"] else "-"
            linhas.append(
                f"- `{d['motor']}` · `{d['caso_id']}` ({d['unidade']}) · "
                f"{resultado}, nota juiz={nota}, tempo={d['segundos']}s"
            )
    linhas += ["", "## Consumo por entrega válida", "",
               "O total inclui as tentativas que falharam. Um traço indica medição incompleta ou nenhuma entrega válida. "
               "O valor em dólares é uma estimativa de API.",
               "", "| Motor | Tarefa | Segundos | US$ | Tokens de entrada | Tokens de saída |",
               "|---|---|---:|---:|---:|---:|"]
    tarefas = {"correcao": "Correção", "saida": "Saída"}
    for r in resumo_motores:
        valores = [r[k + "_por_entrega"] for k in ("segundos", "custo_usd", "tk_entrada", "tk_saida")]
        linha = " | ".join("-" if v is None else f"{v:.4f}" if i == 1 else f"{v:.2f}" for i, v in enumerate(valores))
        linhas.append(f"| {r['motor']} | {tarefas.get(r['tipo'], r['tipo'])} | {linha} |")
    if pares:
        linhas += ["", "## Comparações com a mesma entrada", "",
                   "Só entram nos acertos as entregas válidas dos dois motores com o campo comparável. "
                   "Casos sem versão ou com dados diferentes ficam fora da comparação.", ""]
    nomes = {"tipo_documento_ok": "tipo de documento", "destino_ok": "destino", "competencia_ok": "competência"}
    for par in pares:
        a, b = par["motores"]
        tarefa = tarefas.get(par["tipo"], par["tipo"])
        linhas.append(f"- **{a} e {b}** ({tarefa}) · {par['em_comum']} em comum · "
                      f"{par['sem_versao']} sem versão · {par['divergentes']} divergentes · "
                      f"{par['mesma_entrada']} com mesma entrada · {par['validas_nos_dois']} válidas nos dois.")
        if par["por_unidade"]:
            linhas.append("  - Por unidade · " + ", ".join(f"{k} {v}" for k, v in sorted(par["por_unidade"].items())))
        for campo, r in par["acertos"].items():
            if r["total"]:
                x, y = r["acertos"]
                linhas.append(f"  - {nomes[campo]} · {a} acertou {x}/{r['total']} e {b} acertou {y}/{r['total']}.")
    return "\n".join(linhas) + "\n"


def avaliar(juiz=False, saida=SAIDA_PADRAO, codex_bin=None, *, somente_leitura=False):
    """Em leitura local, dispensa o juiz e não grava arquivos nem exibe casos individuais."""
    if somente_leitura and juiz:
        raise ValueError("O juiz exige uma avaliação com gravação.")
    saida = Path(saida)
    golds = {p.name: gold for p, gold in _carregar_casos(saida)}
    resultados_dir = saida / "resultados"
    resumo_motores = []
    detalhes = []
    for mdir in sorted(resultados_dir.glob("*")):
        if not mdir.is_dir():
            continue
        por_tipo = defaultdict(list)
        for pdir in sorted(mdir.iterdir()):
            gold = golds.get(pdir.name)
            if not gold or not pdir.is_dir():
                continue
            analise = _ler_json(pdir / "analise.json")
            meta = _ler_json(pdir / "meta.json") if (pdir / "meta.json").exists() else {}
            valida = _entrega_valida(gold, analise, meta)
            meta = meta if isinstance(meta, dict) else {}
            tokens = meta.get("tokens") if isinstance(meta.get("tokens"), dict) else {}
            arq_juiz = pdir / "juiz.json"
            res_juiz = _ler_json(arq_juiz) if valida else None
            if res_juiz and arq_juiz.stat().st_mtime_ns < (pdir / "analise.json").stat().st_mtime_ns:
                res_juiz = None
            if juiz and valida:
                res_juiz = executar_juiz(gold, analise, codex_bin=codex_bin,
                                         congelada=saida / "casos" / pdir.name / "processo")
                _gravar_json(arq_juiz, res_juiz)
            if not isinstance(res_juiz, dict) or not isinstance(res_juiz.get("nota"), (int, float)):
                res_juiz = None
            tipo = gold.get("tipo", "correcao")
            detalhe = {
                "motor": mdir.name,
                "tipo": tipo,
                "caso_id": pdir.name,
                "processo": gold.get("processo", pdir.name),
                "unidade": gold.get("unidade"),
                "segundos": _medida(meta.get("segundos")),
                "custo_usd": _medida(meta.get("custo_usd")),
                **{k: _medida(tokens.get(k)) for k in ("tk_entrada", "tk_saida", "tk_lido", "tk_gravado")},
                "versao_entrada": (meta["versao_entrada"] if re.fullmatch(r"[0-9a-f]{64}", str(meta.get("versao_entrada")))
                                   else None),
                "referencia_atual": meta.get("versao_referencia") == _versao_referencia(gold),
                "entrega_valida": valida,
                **(avaliar_caso_deterministico(gold, analise) if valida else {}),
                "juiz": res_juiz,
            }
            detalhes.append(detalhe)
            por_tipo[tipo].append(detalhe)
        resumo_motores.extend(_resumo_avaliacao(mdir.name, tipo, casos) for tipo, casos in sorted(por_tipo.items()))

    pares = _pares(detalhes)
    relatorio_md = _relatorio_avaliacao(resumo_motores, detalhes, pares, agregado=somente_leitura)
    resumo = {"motores": resumo_motores, "pares": pares}
    if not somente_leitura:
        saida.mkdir(parents=True, exist_ok=True)
        gravar_atomico(saida / "relatorio.md", relatorio_md)
        resumo["detalhes"] = detalhes
        _gravar_json(saida / "avaliacao.json", resumo)
    return {**resumo, "relatorio": relatorio_md}


def _imprimir_resumo_montar(casos, descartes):
    print(f"Casos montados: {len(casos)}")
    print(f"Saídas descartadas: {sum(descartes.values())}")
    for motivo, total in sorted(descartes.items()):
        print(f"- {total} {motivo}")
    for c in casos:
        metrica = (f"destino real={c['destino_real'] or ('desconhecido' if c.get('destino_desconhecido') else 'concluído na unidade')}" if c["tipo"] == "saida"
                   else f"NÃO PROCEDE={c['qtd_nao_procede']}")
        print(
            f"- {c['numero']} | {c['unidade']} | {c['classificacao']} | {c['tipo']} | {metrica}"
        )


def main(argv=None):
    ap = argparse.ArgumentParser(description="Gabarito de qualidade para comparar motores do Já SEI!.")
    sub = ap.add_subparsers(dest="subcomando", required=True)

    ap_montar = sub.add_parser("montar", help="Monta casos congelados a partir das correções e das saídas.")
    ap_montar.add_argument("--n", type=int, default=N_PADRAO, help="Número máximo de casos (padrão: %(default)s).")
    ap_montar.add_argument("--origem", type=Path, default=ORIGEM_PADRAO, help="Pasta raiz da coleta.")
    ap_montar.add_argument("--saida", type=Path, default=SAIDA_PADRAO, help="Pasta de saída do gabarito.")

    ap_rodar = sub.add_parser("rodar", help="Executa um motor nos casos congelados, um por vez.")
    ap_rodar.add_argument("--motor", required=True, choices=MOTORES, help="Motor a executar.")
    ap_rodar.add_argument("--caso", default=None, help="Executa apenas o processo informado.")
    ap_rodar.add_argument("--limite", type=int, default=None, help="Limita a quantidade de casos.")
    ap_rodar.add_argument("--saida", type=Path, default=SAIDA_PADRAO, help="Pasta do gabarito.")
    ap_rodar.add_argument("--prazo", type=int, default=900, help="Prazo máximo por caso em segundos.")

    ap_avaliar = sub.add_parser("avaliar", help="Avalia os resultados dos motores e gera relatorio.md.")
    modo = ap_avaliar.add_mutually_exclusive_group()
    modo.add_argument("--juiz", action="store_true", help="Chama codex exec -s read-only como juiz cego.")
    modo.add_argument("--somente-leitura", action="store_true", help="Só imprime totais, sem gravar nem chamar modelos.")
    ap_avaliar.add_argument("--saida", type=Path, default=SAIDA_PADRAO, help="Pasta do gabarito.")

    args = ap.parse_args(argv)
    if args.subcomando == "montar":
        casos = montar(n=args.n, origem=args.origem, saida=args.saida)
        indice = _ler_json(args.saida / "casos" / "_indice.json")
        _imprimir_resumo_montar(casos, indice["saidas_descartadas"])
        return 0
    if args.subcomando == "rodar":
        return rodar(args.motor, caso=args.caso, limite=args.limite, saida=args.saida, prazo_s=args.prazo)
    if args.subcomando == "avaliar":
        res = avaliar(juiz=args.juiz, saida=args.saida, somente_leitura=args.somente_leitura)
        print(res["relatorio"])
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
