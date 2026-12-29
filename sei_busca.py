#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_busca.py - Busca por palavras nos processos coletados e campo "Palavras-chave".

O campo Palavras-chave de cada processo junta três fontes:
  1. as palavras-chave que o Claude Code grava no analise.json ("palavras_chave");
  2. os termos da sua lista (palavras_monitoradas.txt) que aparecem no processo;
  3. os contratos citados nos documentos (achados automaticamente, ex.: "Contrato 007/2025").

A busca procura em tudo: número, tipo, especificação, palavras-chave, análise, nomes e
texto dos documentos. Não abre o SEI: usa só os arquivos já coletados. Para ser rápida,
guarda uma cópia normalizada do texto de cada processo em indice_busca/ (refeita
sozinha quando o processo é coletado de novo).

Terminal:
  python sei_busca.py corredor t-7              busca (todas as palavras precisam aparecer)
  python sei_busca.py '"reparo profundo"' bgs   aspas = expressão exata
  python sei_busca.py --lista                   mostra a lista de palavras monitoradas
  python sei_busca.py --atualizar               refaz o índice dos processos que mudaram

Lista de palavras monitoradas: ~/sei_coleta/palavras_monitoradas.txt, um termo por linha;
sinônimos na mesma linha separados por "|" (ex.: "Corredor T-7 | T-7 | T7").
"""
import fcntl
from sei_arquivo import gravar_atomico
import hashlib
import json
import os
import threading
import re
import sys
from pathlib import Path

import sei_unidades
from sei_texto import slug  # noqa: E402

BASE = Path.home() / "sei_coleta"
LISTA = BASE / "palavras_monitoradas.txt"
def pasta_indice():           # 2026-11: um índice por unidade (a caixa de cada uma)
    return sei_unidades.raiz() / "indice_busca"


def arq_indice():
    return pasta_indice() / "_indice.json"
MAX_RESULTADOS = 15
MAX_CHAVES = 12                 # palavras-chave mostradas por processo
PESOS = {"principal": 6, "classe": 3, "analise": 3, "nomes": 2, "texto": 1}

EXEMPLO_LISTA = """# Palavras monitoradas: um termo por linha; sinônimos separados por "|".
# O Já SEI! marca em cada processo os termos desta lista que aparecem nele
# (coluna Palavras-chave da planilha e do cartão).
# Linhas que começam com # são ignoradas.
Corredor T-7 | T-7 | T7
BRT
Drenagem | galeria pluvial | microdrenagem
Reparo profundo
Aditivo
Reprogramação
"""

ACENTOS = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçñÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ",
                        "aaaaaeeeeiiiiooooouuuucnaaaaaeeeeiiiiooooouuuucn")
CONTRATO = re.compile(r"contrato\s*(?:n[ºo°.]*\s*)?(\d{1,4}\s*/\s*\d{4})", re.I)


def normalizar(t):
    """Minúsculas, sem acentos e com espaços simples (para comparar)."""
    return re.sub(r"\s+", " ", (t or "").translate(ACENTOS).lower())


def resumo_mod():
    import sei_resumo
    return sei_resumo


# ------------------------------------------------------------ lista monitorada
def ler_lista():
    """[(termo principal, [variações normalizadas])]"""
    if not LISTA.exists():
        try:
            LISTA.write_text(EXEMPLO_LISTA, encoding="utf-8")
        except Exception:
            return []
    termos = []
    for linha in LISTA.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        partes = [p.strip() for p in linha.split("|") if p.strip()]
        if partes:
            termos.append((partes[0], [normalizar(p) for p in partes]))
    return termos


def adicionar_termo(linha):
    linha = " | ".join(p.strip() for p in linha.split("|") if p.strip())
    if not linha:
        return False
    ler_lista()
    atual = LISTA.read_text(encoding="utf-8")
    if normalizar(linha.split("|")[0].strip()) in [normalizar(t) for t, _ in ler_lista()]:
        return False
    gravar_atomico(LISTA, atual.rstrip("\n") + "\n" + linha + "\n")
    return True


def remover_termo(termo):
    alvo = normalizar(termo.strip())
    linhas = LISTA.read_text(encoding="utf-8").splitlines() if LISTA.exists() else []
    fica = [l for l in linhas if l.strip().startswith("#") or not l.strip()
            or normalizar(l.split("|")[0].strip()) != alvo]
    if len(fica) == len(linhas):
        return False
    gravar_atomico(LISTA, "\n".join(fica) + "\n")
    return True


def assinatura_lista(termos):
    return hashlib.md5(json.dumps(termos, ensure_ascii=False).encode()).hexdigest()


def contem(texto_norm, variacao):
    """Termo inteiro (não pedaço de outra palavra): 'brt' não casa com 'abrtura'."""
    return re.search(r"(?<![a-z0-9])" + re.escape(variacao) + r"(?![a-z0-9])", texto_norm) is not None


# ------------------------------------------------------------ índice


def assinatura_pasta(pasta):
    """Muda quando o processo é coletado de novo ou a análise é refeita."""
    partes = []
    for arq in [pasta / "dados.json", pasta / "analise.json", pasta / "documentos"]:
        if arq.exists():
            partes.append(f"{arq.name}:{arq.stat().st_mtime_ns}")
    return f"{pasta}|" + "|".join(partes)


def textos_do_processo(pasta):
    """Texto de busca separado por peso."""
    r = resumo_mod()
    reg = r.ler_json(pasta / "dados.json")
    a, _ = r.analise_de(pasta, reg)
    principal = " ".join(str(x) for x in (reg.get("numero", ""), r.so_digitos(reg.get("numero", "")),
                                          reg.get("tipo", ""), reg.get("especificacao", ""),
                                          " ".join(a.get("palavras_chave", []) or [])))
    analise = " ".join(str(a.get(k, "")) for k in ("documento_pedido", "pedido", "provavel_resposta",
                                                   "fundamentacao", "competencia"))
    analise += " " + " ".join(str(x) for x in (a.get("pendencias") or []))
    analise += " " + " ".join(str(reg.get(k, "")) for k in ("origem_orgao", "remetente_unidade", "remetente_nome"))
    nomes = " ".join(d.get("nome", "") for d in reg.get("documentos", []))
    texto = []
    for arq in sorted((pasta / "documentos").glob("*.txt")) if (pasta / "documentos").exists() else []:
        try:
            texto.append(arq.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            pass
    return reg, a, {"principal": principal, "classe": str(a.get("classificacao", "")), "analise": analise,
                    "nomes": nomes, "texto": "\n".join(texto)}


def carregar_indice():
    try:
        return json.loads(arq_indice().read_text(encoding="utf-8"))
    except Exception:
        return {"_lista": "", "processos": {}}


def _ler_item_indice(chave):
    try:
        d = json.loads((pasta_indice() / f"{chave}.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def atualizar_indice(so_pastas=None, esperar=True):
    """Refaz só os processos que mudaram (ou todos, se a lista monitorada mudou). esperar=False (telas): se outro
    processo já está refazendo, usa o índice como está."""
    pasta_indice().mkdir(parents=True, exist_ok=True)
    with (pasta_indice() / ".indice.lock").open("a") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | (0 if esperar else fcntl.LOCK_NB))
        except BlockingIOError:
            return carregar_indice()
        return _atualizar_indice(so_pastas)


def _atualizar_indice(so_pastas):
    termos = ler_lista()
    ass_lista = assinatura_lista(termos)
    indice = carregar_indice()
    lista_mudou = indice.get("_lista") != ass_lista
    procs = indice.setdefault("processos", {})
    pastas = so_pastas if so_pastas is not None else pastas_na_caixa()
    vivos = set()
    for pasta in pastas:
        chave = pasta.name
        vivos.add(chave)
        ass = assinatura_pasta(pasta)
        item = procs.get(chave)
        # 2026-12-22 (auditoria): arquivo individual ausente ou ilegível força reconstrução.
        if item and item.get("assinatura") == ass and not lista_mudou and (
                _ler_item_indice(chave) is not None if so_pastas else (pasta_indice() / f"{chave}.json").exists()):
            continue
        try:
            reg, a, partes = textos_do_processo(pasta)
            norm = {k: normalizar(v) for k, v in partes.items()}
            _gravar(pasta_indice() / f"{chave}.json", json.dumps(norm, ensure_ascii=False))
        except (OSError, ValueError):
            if pasta.exists():
                procs[chave] = {**(item or {}), "assinatura": "", "numero": (item or {}).get("numero", ""),
                                "pasta": str(pasta)}
            continue
        tudo = " ".join(v for k, v in norm.items() if k != "classe")   # a classificação não vira etiqueta
        monitoradas = [t for t, variacoes in termos if any(contem(tudo, v) for v in variacoes)]
        contratos = sorted({re.sub(r"\s+", "", m) for m in CONTRATO.findall(partes["texto"] + " " + partes["analise"])})
        procs[chave] = {"assinatura": ass, "numero": reg.get("numero", ""), "pasta": str(pasta),
                        "monitoradas": monitoradas, "contratos": [f"Contrato {c}" for c in contratos][:5]}
    if so_pastas is None:
        for chave in [k for k in procs if k not in vivos]:
            procs.pop(chave, None)
            (pasta_indice() / f"{chave}.json").unlink(missing_ok=True)
        indice["_lista"] = ass_lista
    novo = json.dumps(indice, ensure_ascii=False, indent=1)
    try:
        igual = arq_indice().read_text(encoding="utf-8") == novo
    except OSError:
        igual = False
    if not igual:                                        # sem mudança, não regrava o arquivo (SD)
        _gravar(arq_indice(), novo)
    return indice


def _gravar(arq, texto):
    """2026-11-09.5: planilha, resumo e busca gravam o índice em processos diferentes; meio arquivo lido vira
    processo sumido do resultado ou reindexação dos 400."""
    tmp = arq.with_name(f"{arq.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, arq)


def pastas_na_caixa():
    return resumo_mod().pastas_da_caixa()


# ------------------------------------------------------------ palavras-chave de um processo
def palavras_chave(pasta, a=None):
    """Lista para a coluna Palavras-chave: as do Claude Code, as monitoradas e os contratos."""
    pasta = Path(pasta)
    if a is None:
        r = resumo_mod()
        a, _ = r.analise_de(pasta, r.ler_json(pasta / "dados.json"))
    item = carregar_indice().get("processos", {}).get(pasta.name)
    if not item or item.get("assinatura") != assinatura_pasta(pasta):
        item = atualizar_indice([pasta], esperar=False).get("processos", {}).get(pasta.name, {})
    return juntar_chaves(a, item)


def juntar_chaves(a, item):
    vistos, saida = set(), []
    for t in list(a.get("palavras_chave", []) or []) + item.get("monitoradas", []) + item.get("contratos", []):
        t = str(t).strip()
        if t and normalizar(t) not in vistos:
            vistos.add(normalizar(t))
            saida.append(t)
    return saida[:MAX_CHAVES]


# ------------------------------------------------------------ busca
def termos_da_consulta(consulta):
    """'"reparo profundo" bgs' -> ['reparo profundo', 'bgs']"""
    consulta = re.sub(r"[“”„«»]", '"', consulta)       # aspas do teclado do celular
    frases = re.findall(r'"([^"]+)"', consulta)
    resto = re.sub(r'"[^"]+"', " ", consulta)
    return [n for n in (normalizar(t).strip().strip("‘’'") for t in frases + resto.split()) if n]


def trecho(texto_original_norm, termo, largura=70):
    i = texto_original_norm.find(termo)
    if i < 0:
        return ""
    ini, fim = max(0, i - largura), min(len(texto_original_norm), i + len(termo) + largura)
    return ("…" if ini else "") + texto_original_norm[ini:fim].strip() + ("…" if fim < len(texto_original_norm) else "")


def alternativas(termo, lista):
    """Se o termo é um dos sinônimos da lista monitorada, procura também os outros
    (buscar 't7' acha 'Corredor T-7' e 'T-7')."""
    for _, variacoes in lista:
        if termo in variacoes:
            return variacoes
    return [termo]


def contar(texto_norm, termo, maximo=5):
    """Ocorrências que começam no início de uma palavra ('compact' acha 'compactação',
    mas 'brt' não acha 'abrtura'), até `maximo` (a pontuação só usa min(n, 5)).
    2026-11-09.5: str.find em vez de regex com lookbehind: 27 ms → <1 ms por texto grande."""
    n = i = 0
    while n < maximo:
        i = texto_norm.find(termo, i)
        if i < 0:
            break
        if i == 0 or not texto_norm[i - 1].isalnum():
            n += 1
        i += 1
    return n


def casa_numero(termo, numero):
    """O termo é o número do processo sem os zeros do sequencial? "3671", "3671-0" e "26.18.3671-0" acham
    26.18.000003671-0 (o texto do índice só tem o número completo, e a busca exige começo de palavra)."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)-(\d)", numero or "")
    d = re.sub(r"\D", "", termo or "")
    if not m or len(d) < 3 or re.search(r"[^\d.\-/ ]", termo):
        return False
    seq = m[3].lstrip("0")
    return d in (seq, seq + m[4], m[1] + m[2] + seq + m[4], m[1] + m[2] + seq)


def buscar(consulta, limite=MAX_RESULTADOS):
    """Processos em que TODAS as palavras aparecem, do mais relevante ao menos."""
    termos = termos_da_consulta(consulta)
    if not termos:
        return {"termos": [], "resultados": [], "total": 0, "incompletos": 0}
    lista = ler_lista()
    grupos = [alternativas(t, lista) for t in termos]
    indice = atualizar_indice(esperar=False)
    resultados, incompletos = [], 0
    for chave, item in indice.get("processos", {}).items():
        norm = _ler_item_indice(chave)
        if norm is None and item.get("assinatura") and item.get("pasta"):
            pasta = Path(item["pasta"])
            if pasta.is_dir():
                atualizar_indice([pasta], esperar=False)
                norm = _ler_item_indice(chave)
        if norm is None:
            incompletos += 1
            continue
        pontos, onde = 0, set()
        ok = True
        primeiro = ""
        for grupo in grupos:
            achou = False
            for campo, peso in PESOS.items():
                for t in grupo:
                    n = contar(norm.get(campo, ""), t)
                    if n:
                        achou = True
                        primeiro = primeiro or t
                        onde.add(campo)
                        pontos += peso * min(n, 5)
            if not achou and any(casa_numero(t, item.get("numero", "")) for t in grupo):
                achou, primeiro = True, primeiro or grupo[0]
                onde.add("principal")
                pontos += PESOS["principal"]
            if not achou:
                ok = False
                break
        if ok:
            exemplo = ""
            if "principal" not in onde and "analise" not in onde:
                exemplo = trecho(norm.get("texto", "") or norm.get("nomes", ""), primeiro)
            resultados.append({"numero": item.get("numero", ""), "pasta": item.get("pasta", ""),
                               "pontos": pontos, "onde": sorted(onde), "trecho": exemplo})
    resultados.sort(key=lambda x: -x["pontos"])
    return {"termos": termos, "total": len(resultados), "resultados": resultados[:limite], "incompletos": incompletos}


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
    elif a[0] == "--lista":
        for t, v in ler_lista():
            print(f"{t}  ({' | '.join(v[1:])})" if len(v) > 1 else t)
    elif a[0] == "--atualizar":
        print(f"{len(atualizar_indice().get('processos', {}))} processos no índice.")
    else:
        r = buscar(" ".join(a))
        print(f"{r['total']} processo(s) com {r['termos']}")
        for x in r["resultados"]:
            print(f"- {x['numero']} ({x['pontos']} pts; {', '.join(x['onde'])}) {x['trecho']}")
