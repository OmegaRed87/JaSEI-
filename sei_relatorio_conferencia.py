#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Relatório da conferência técnica de um empreendimento (PDF no modelo modelos/relatorio_gerest.tex).

Monta, a partir da análise profunda (analise.json, campo conferencia_tecnica) e da conferência automática das
contas (conferencia_calculos.json, sei_calculos.py), um relatório que começa pelo resumo e termina no detalhe:

  1. Resumo: placar, síntese, principais problemas, quadro das não conformidades e pontos de atenção com a norma
     de cada um, o índice "onde procurar na norma" (cada dispositivo com os itens que dependem dele) e a conclusão.
  2. Detalhamento: cada item conferido, por eixo (cálculo, geometria, parâmetros), com onde está no projeto, o
     valor adotado, o exigido, a conta refeita, a norma e o TEXTO do dispositivo.
  3. Conferência automática das contas (robô) e as pendências da análise.

O texto dos dispositivos vem dos arquivos de normas/ (sei_normas.py), não do modelo; quando a norma não está na
biblioteca, vale a transcrição da análise, marcada como tal.

Uso:  python sei_relatorio_conferencia.py 26.18.000002758-4 [--tex]
"""
from sei_arquivo import gravar_atomico
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path

BASE = Path.home() / "sei_coleta"


def pasta_saida():
    return sei_unidades.raiz() / "relatorios" / "conferencia"
import sei_resumo as R  # noqa: E402
import sei_relatorio as S  # noqa: E402
import sei_unidades

EIXOS = (("calculo", "Cálculo", "C"), ("geometria", "Geometria", "G"), ("parametros", "Parâmetros de projeto", "P"))
SITUACAO = {"não confere": ("nc", "Não confere", r"\respostanc"), "nao confere": ("nc", "Não confere", r"\respostanc"),
            "atenção": ("at", "Atenção", r"\respostaat"), "atencao": ("at", "Atenção", r"\respostaat"),
            "não verificável": ("nv", "Não verificável", r"\respostanr"),
            "nao verificavel": ("nv", "Não verificável", r"\respostanr"),
            "não verificada": ("nv", "Não verificada", r"\respostanr"),
            "nao verificada": ("nv", "Não verificada", r"\respostanr"),
            "confere": ("ok", "Confere", r"\respostaok")}
ORDEM = {"nc": 0, "at": 1, "nv": 2, "ok": 3}
MAX_TRECHO = 900                # caracteres do texto de cada dispositivo no detalhamento

esc = S.esc


def situacao(x):
    return SITUACAO.get(str(x.get("situacao", "")).strip().lower(), ("nv", str(x.get("situacao") or "—"), r"\respostanr"))


# ------------------------------------------------------------ normas
def dispositivos(citacao):
    """'Diretrizes de Microdrenagem (2010), item 4.9, V ; Lei 9.511/2014, art. 15, II' →
    [{norma (nome completo), referencia, texto, arquivo, achado}] — texto tirado dos arquivos de normas/."""
    citacao = str(citacao or "").strip()
    return _dispositivos(citacao)


@lru_cache(maxsize=256)
def _dispositivos(citacao):
    saida = []
    try:
        import sei_normas
        for parte in [p.strip() for p in re.split(r"\s;\s|;\s(?=[A-ZÁÉÍÓÚ])", citacao) if p.strip()]:
            achados = sei_normas.citacoes(parte, limite=4)
            al = re.search(r"al[íi]nea\s+([a-z])\b|,\s*([a-z])\)", parte, re.I)
            for c in achados:
                if al and c["referencia"].startswith("item") and c.get("texto"):
                    c = {**c, "texto": so_alinea(c["texto"], (al[1] or al[2]).lower()),
                         "referencia": c["referencia"] + f", alínea {(al[1] or al[2]).lower()}"}
                saida.append({**c, "achado": bool(c.get("texto"))})
            if not achados and not re.search(r"coer[êe]ncia interna", parte, re.I):
                saida.append({"norma": parte, "referencia": "", "texto": "", "arquivo": "", "achado": False})
    except Exception as e:
        print(f"(normas de '{citacao[:60]}': {e})", file=sys.stderr)
    return saida


def so_alinea(texto, letra):
    """Do inciso inteiro, só o cabeçalho (até a alínea a) e a alínea citada."""
    m = re.search(rf"(?ms)^\s*{letra}\)\s.*?(?=^\s*[a-z]\)\s|\Z)", texto)
    if not m:
        return texto
    cab = texto[:re.search(r"(?m)^\s*a\)\s", texto).start()] if re.search(r"(?m)^\s*a\)\s", texto) else ""
    return (cab.strip() + " […] " + m.group(0).strip()).strip()


def rotulo_norma(d):
    """Nome curto da norma + dispositivo, para os quadros do resumo."""
    nome = d["norma"]
    curtos = ((r"Microdrenagem", "Diretrizes de Microdrenagem (2010)"), (r"Pavimenta[çc][ãa]o Urbana", "Diretrizes de Pavimentação (2010)"),
              (r"9\.511", "Lei 9.511/2014"), (r"DNER, Publica[çc][ãa]o 667", "DNER 667"), (r"043/2021", "Portaria 043/2021"), (r"2\.827", "Decreto 2.827/2025"),
              (r"2\.845", "Decreto 2.845/2025"), (r"Regimento Interno da Secretaria Municipal de Infraestrutura", "Regimento SEINFRA"),
              (r"IN-01", "IN-01/2024 (interna)"), (r"Plano Diretor", "LC 349/2022"), (r"C[óo]digo de Obras", "LC 364/2023"))
    for pad, curto in curtos:
        if re.search(pad, nome):
            nome = curto
            break
    return f"{nome}, {d['referencia']}" if d.get("referencia") else nome


# ------------------------------------------------------------ pranchas
def _folhas_de_desenho_do_pdf(pasta, d, *, paginas=None):
    """Páginas do PDF que são prancha. Sem o aviso "[Desenho/prancha: G de N" da coleta, toda página com imagem.
    2026-11-27.5 (dono): volume de 252 págs. com 14 pranchas cobrava 252; com o aviso e G < N, conta só a página
    maior que a folha de texto do volume (imagem com área > 1,5× a da menor página; A3 entra; nunca menos que G nem mais que as imagens) ou sem texto nenhum."""
    imgs = {int(m[1]): x for x in d.get("imagens") or [] if (m := re.search(r"_img_p(\d+)\.png$", x))}
    if paginas is not None:
        paginas.update(imgs)
    txt = pasta / "documentos" / str(d.get("arquivo") or "-")
    try:
        corpo = txt.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return len(imgs)
    m = re.search(r"^\[Desenho/prancha: (\d+) de (\d+) folha", corpo[:600], re.M)
    if not m or int(m[1]) >= int(m[2]) or not imgs:
        return len(imgs)
    if d.get("folhas_desenho"):           # medidas no PDF, na coleta
        folhas = imgs.keys() & set(d["folhas_desenho"])
        if paginas is not None:
            paginas.intersection_update(folhas)
        return len(folhas)
    com_texto = {int(n) for n in re.findall(r"^--- página (\d+)", corpo, re.M)}
    areas = {}
    for n, x in imgs.items():
        try:
            with open(pasta / "documentos" / x, "rb") as f:
                cab = f.read(24)
            areas[n] = int.from_bytes(cab[16:20], "big") * int.from_bytes(cab[20:24], "big")
        except OSError:
            areas[n] = 0
    validas = sorted(v for v in areas.values() if v)
    if not validas:
        return len(imgs)
    menor = validas[0]                    # G < N: há página de texto; a menor do PDF é a referência
    desenho = {n for n, v in areas.items() if n not in com_texto or v > 1.5 * menor}
    if paginas is not None and len(desenho) >= int(m[1]):
        paginas.intersection_update(desenho)
    return min(len(imgs), max(int(m[1]), len(desenho)))


def pranchas_faltando(pasta, a=None, *, conferir_fonte=False, detalhar=False, contar_folhas_sem_imagem=False):
    """2026-11-13: confere se a análise registrou uma linha por prancha (.claude/regras/pranchas.md). Para cada desenho
    do processo, o esperado é o número de folhas (páginas com imagem do PDF; folhas com imagem do DWG) e o achado são
    as linhas de "pranchas" que citam o número SEI dele. PDF e DWG de mesmo nome são o mesmo jogo de pranchas (vale o
    maior). Na conferência avulsa, conta também o total declarado pela coleta da fonte, inclusive nas prévias.
    No inventário da minuciosa, soma às pranchas as folhas da fonte que ficaram sem imagem na coleta.
    Devolve [{"desenho", "esperado", "achado"}] só dos que ficaram incompletos."""
    pasta = Path(pasta)
    a = a if a is not None else R.ler_json(pasta / "analise.json")
    linhas = [(str(p.get("documento") or ""), str(p.get("folha") or ""))
              for p in linhas_de_pranchas(a) if isinstance(p, dict)]

    def paginas(folha):
        """'págs. 1–8 e 11' → {1..8, 11}; sem página escrita, None (a linha vale uma prancha)."""
        m = re.search(r"p[áa]gs?\.?\s*([\d\s,e–—-]+)", folha, re.I)
        if not m:
            return None
        ps = set()
        for a_, b_ in re.findall(r"(\d+)\s*(?:[–—-]\s*(\d+))?", m.group(1)):
            ps.update(range(int(a_), int(b_ or a_) + 1) if int(b_ or a_) - int(a_) < 500 else [])
        return ps
    grupos = {}
    for d in R.ler_json(pasta / "dados.json").get("documentos") or []:
        if not d.get("desenho") or RE_PADRAO.search(str(d.get("nome") or "")):
            continue
        nome = str(d.get("nome") or "")
        num = re.search(r"\((\d{6,})\)", nome)
        fontes = {}
        if d.get("formato") in ("dwg", "dxf"):
            txt = pasta / "documentos" / f"{int(d.get('ordem') or 0):03d}_dwg.txt"
            if not txt.exists():
                continue                                 # DWG não lido: a falta já aparece em _cad.txt
            legenda = next((l for l in txt.read_text(encoding="utf-8", errors="ignore").splitlines()[:4]
                            if l.startswith("Imagens:")), "")
            folhas = len(re.findall(r"folha[^;]*? inteira", legenda)) or 1
            if detalhar:
                # 31/12/2026: folha do DWG sem nome precisa de um; em branco, a leitura dela nunca era aceita
                fontes = {f"folha {m[2].removesuffix(' (prancha ativa)').strip() or 'sem nome ' + m[1]}": f"{txt.stem}_{m[1]}.png"
                          for m in re.finditer(r"\b(p\d+) (?:folha:?)?([^;,]*?) inteira", legenda)}
        else:
            imagens = set() if detalhar else None
            folhas = _folhas_de_desenho_do_pdf(pasta, d, paginas=imagens)
            if imagens:
                fontes = {f"pág. {n}": arquivo for arquivo in d.get("imagens") or []
                          if (m := re.search(r"_img_p(\d+)\.png$", arquivo)) and (n := int(m[1])) in imagens}
        total_fonte = 0
        if (conferir_fonte or contar_folhas_sem_imagem) and d.get("formato") not in ("dwg", "dxf"):
            txt = pasta / "documentos" / (d.get("arquivo") or "")
            if txt.is_file():
                corpo = txt.read_text(encoding="utf-8", errors="ignore")
                totais = re.findall(r"^\[(?:PDF de |Desenho/prancha: \d+ de )(\d+) (?:página|folha)", corpo, re.M)
                total_fonte = max(map(int, totais), default=0)
                if contar_folhas_sem_imagem:
                    total_fonte = max(total_fonte, len(re.findall(r"^--- página \d+", corpo, re.M)))
            if intervalo := re.fullmatch(r"(\d+)-(\d+)", d.get("paginas_pdf") or ""):
                total_fonte = max(total_fonte, int(intervalo[2]) - int(intervalo[1]) + 1)
            if contar_folhas_sem_imagem and not conferir_fonte:
                renderizadas = {int(m[1]) for arquivo in d.get("imagens") or []
                                if (m := re.search(r"_img_p(\d+)\.png$", arquivo))}
                misto = txt.is_file() and re.search(r"^\[Desenho/prancha: (\d+) de (\d+) folha", corpo[:600], re.M)
                if d.get("folhas_desenho"):
                    folhas = len(d["folhas_desenho"])
                    if detalhar:                         # a folha ainda sem imagem já entra com o número da página
                        fontes = {f"pág. {n}": fontes.get(f"pág. {n}") for n in d["folhas_desenho"]}
                elif misto and int(misto[1]) < int(misto[2]):    # 23/12/2026: página de texto sem imagem não é prancha
                    vistas = renderizadas | {int(n) for n in re.findall(r"^--- página (\d+)", corpo, re.M)}
                    folhas = max(folhas + len(set(range(1, total_fonte + 1)) - vistas), int(misto[1]))   # a que a coleta não viu conta
                else:
                    folhas += max(0, total_fonte - len(renderizadas))
                total_fonte = 0
        if not (folhas or total_fonte):
            continue
        chave = re.sub(r"\s*\(\d+\)\s*$", "", nome).strip().lower()
        g = grupos.setdefault(chave, {"desenho": nome, "esperado": 0, "nums": [], "total_fonte": 0})
        g["esperado"] = max(g["esperado"], folhas, total_fonte)
        g["total_fonte"] = max(g["total_fonte"], total_fonte)
        if num:
            g["nums"].append(num.group(1))
        if detalhar and fontes:
            g.setdefault("fontes", []).append((nome, fontes))
    falta = []
    for g in grupos.values():
        dele = [f for doc, f in linhas if any(n in doc for n in g["nums"])]
        if g["total_fonte"]:
            unicas = set()
            for folha in dele:
                ps = paginas(folha)
                if ps is not None:
                    unicas.update(p for p in ps if 1 <= p <= g["esperado"])
                elif carimbo := re.fullmatch(r"\s*(\d+)(?:\s*/\s*(\d+))?\s*", folha):
                    num_f = int(carimbo[1])
                    # 2026-12-22 (auditoria): "3/2" não existe; "12/47" num PDF de 3 folhas é a numeração do projeto inteiro.
                    if carimbo[2] is None or 1 <= num_f <= int(carimbo[2]):
                        unicas.add(num_f)
                else:
                    unicas.add(" ".join(folha.casefold().split()))
            achado = len(unicas)
        else:
            por_pagina = [paginas(f) for f in dele]
            achado = sum(1 for p in por_pagina if p is None) + len(set().union(*[p for p in por_pagina if p]))
        if achado < g["esperado"]:
            falta.append({"desenho": re.sub(r"\s*\(\d+\)\s*$", "", g["desenho"]) + " (" + ", ".join(g["nums"]) + ")",
                          "esperado": g["esperado"], "achado": achado})
            if detalhar:
                # 2026-11-30: páginas do PDF e nomes do CAD disponíveis para a retomada.
                carimbos = [re.match(r"\s*(\d+)\s*/\s*(\d+)\b", folha) for folha in dele]
                if (len(g["nums"]) == 1 and carimbos
                        and all(m and 1 <= int(m[1]) <= int(m[2]) == g["esperado"] for m in carimbos)):
                    vistos = {int(m[1]) for m in carimbos}
                    if len(vistos) == achado:
                        falta[-1]["carimbos"] = [f"{n}/{g['esperado']}" for n in range(1, g["esperado"] + 1)
                                                if n not in vistos]
                falta[-1]["fontes"] = g.get("fontes", [])
    return falta


# ------------------------------------------------------------ lista de conferência (cobertura)
ROTEIRO = Path(__file__).resolve().parent / ".claude" / "roteiros" / "empreendimento_profunda.md"
DISCIPLINAS = (("D", "Drenagem", "dren"), ("P", "Pavimentação", "pavim"), ("G", "Projeto geométrico", "geom"),
               ("T", "Terraplenagem", "terrap"))
RESULTADO_LISTA = {**SITUACAO, "não se aplica": ("na", "Não se aplica", r"\respostanr"),
                   "nao se aplica": ("na", "Não se aplica", r"\respostanr"),
                   "não verificado": ("nv", "Não verificado", r"\respostanr"),
                   "nao verificado": ("nv", "Não verificado", r"\respostanr")}


def lista_do_roteiro(arq=None):
    """{código: texto do item} da Parte 3 do roteiro (linhas "- D01 [eixo] o que conferir — regra")."""
    try:
        texto = Path(arq or ROTEIRO).read_text(encoding="utf-8")
    except OSError:
        return {}
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^- ([DPGT]\d{2}) (\[.+)$", texto, re.M)}


def cobertura(a, roteiro=None):
    """2026-11-13: a análise respondeu a todos os itens da lista de conferência das disciplinas pedidas?
    Devolve None se a análise não usa a lista (formato antigo); senão {"itens": [(código, texto, resultado, obs)],
    "faltam": [códigos sem resultado]}. As disciplinas vêm de "disciplinas" ou, sem ele, dos códigos gravados."""
    lista = a.get("lista_conferencia")
    if not isinstance(lista, dict):
        return None
    esperado = lista_do_roteiro(roteiro)
    ditas = " ".join(str(x).lower() for x in a.get("disciplinas") or [])
    letras = {l for l, _, chave in DISCIPLINAS if chave in ditas} or {str(c)[:1] for c in lista}
    itens, faltam = [], []
    for cod, texto in esperado.items():
        if cod[0] not in letras:
            continue
        r = lista.get(cod)
        r = r if isinstance(r, dict) else {"resultado": r} if isinstance(r, str) else {}
        res = str(r.get("resultado") or "").strip()
        if res.lower() not in RESULTADO_LISTA:
            faltam.append(cod)
        itens.append((cod, texto, res, str(r.get("obs") or "").strip()))
    return {"itens": itens, "faltam": faltam}


RE_PADRAO = re.compile(r"projeto[s]? padr[ãa]o|desenho[s]? padr[ãa]o|10940430", re.I)   # padrão da SEINFRA anexado não é prancha do projeto
RE_SEM_LEITURA = re.compile(r"ileg[ií]ve|pouco leg[ií]ve|não (?:ficou|ficaram) leg[ií]ve|não distingu|não deu para (?:ler|abrir)"
                            r"|recortes?\b[^.;]{0,40}não (?:foram |foi )?abert|não identifiquei", re.I)  # 2026-11-14


def linhas_de_pranchas(a):
    """Linhas de "pranchas" da análise; na antiga, dentro de conferencia_tecnica, que a IA às vezes grava como lista."""
    ct = a.get("conferencia_tecnica")
    return a.get("pranchas") or (ct.get("pranchas") if isinstance(ct, dict) else None) or []


def pranchas_a_reabrir(pasta, a=None):
    """2026-11-13: pranchas que a análise anterior registrou sem leitura completa ("não verificada", ou observação de
    texto ilegível). A análise que parte da anterior tem de reabri-las (com os recortes), não repetir a linha."""
    a = a if a is not None else R.ler_json(Path(pasta) / "analise.json")
    saida, anterior = [], False
    for p in linhas_de_pranchas(a):
        if not isinstance(p, dict) or RE_PADRAO.search(str(p.get("documento") or "")):
            continue
        texto = f"{p.get('observacao') or ''} {p.get('conferido') or ''}"
        if re.match(r"\s*idem\b", str(p.get("observacao") or ""), re.I):
            sem = anterior                           # "Idem" repete a situação da prancha de cima
        else:
            sem = situacao({"situacao": p.get("resultado")})[0] == "nv" or bool(RE_SEM_LEITURA.search(texto))
        if sem:
            saida.append(f"{p.get('documento') or ''}, folha {p.get('folha') or '?'}")
        anterior = sem
    return saida


def alinhar_contagem(pasta):
    """2026-11-13: a sugestão de resposta abre com a contagem da conferência técnica, escrita à mão pelo modelo; quando
    ela diverge dos itens gravados (26.18.000002045-8: "5 não conferem" com 4 itens), o robô troca os números pelos
    da conferência. Mexe só nos números da frase de abertura. Devolve True se corrigiu."""
    arq = Path(pasta) / "analise.json"
    a = R.ler_json(arq)
    ct, texto = a.get("conferencia_tecnica"), str(a.get("provavel_resposta") or "")
    if not isinstance(ct, dict) or not texto:
        return False
    cont = Counter(situacao(x)[0] for chave, _, _ in EIXOS for x in ct.get(chave) or [] if isinstance(x, dict))
    fim = min([i for i in (texto.find(". "), texto.find("\n")) if i > 0] or [len(texto)])
    frase = texto[:fim]
    if "conferência técnica" not in frase.lower():
        return False
    trocas = ((r"(\d+)(\s+(?:itens?\s+)?não\s+conferem?)", cont["nc"]),
              (r"(\d+)(\s+(?:itens?\s+)?(?:pedem\s+atenção|em\s+atenção|com\s+atenção))", cont["at"]),
              (r"(\d+)(\s+(?:itens?\s+)?(?:não\s+(?:é|são)\s+verificáve(?:l|is)|não\s+verificáve(?:l|is)))", cont["nv"]),
              (r"(\d+)(\s+(?:itens?\s+)?conferem?)", cont["ok"]))
    nova = frase
    for padrao, n in trocas:
        nova = re.sub(padrao, lambda m, n=n: f"{n}{m.group(2)}", nova, count=1)
    nova = re.sub(r"\b1 itens\b", "1 item", nova)                     # singular depois da troca
    nova = re.sub(r"\b1((?: item)?) (não )?conferem\b", lambda m: f"1{m.group(1)} {m.group(2) or ''}confere", nova)
    if nova == frase:
        return False
    a["provavel_resposta"] = nova + texto[fim:]
    tmp = arq.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, arq)
    return True


def lacunas(pasta, a=None):
    """2026-11-13: o que a análise aprofundada de projeto deixou incompleto ou incoerente, em frases para o servidor:
    prancha sem linha de conferência, dados de cálculo não gravados (sem eles o robô não refaz as contas) e número
    de itens "não conferem" da sugestão de resposta diferente do da conferência técnica."""
    pasta = Path(pasta)
    a = a if a is not None else R.ler_json(pasta / "analise.json")
    ct = a.get("conferencia_tecnica")
    avisos = [f"Pranchas sem registro de conferência — {f['desenho']}: {f['achado']} de {f['esperado']}"
              for f in pranchas_faltando(pasta, a)]
    for d in R.ler_json(pasta / "dados.json").get("documentos") or []:      # digitalizado com página que ninguém viu
        arq = pasta / "documentos" / str(d.get("arquivo") or "-")
        m = re.search(r"\[PDF de (\d+) página\(s\) com pouco ou nenhum texto", arq.read_text(encoding="utf-8", errors="ignore")[:600]) \
            if arq.is_file() else None
        vistas = sum(1 for x in d.get("imagens") or [] if re.search(r"_img_p\d+\.png$", x))
        if m and vistas < int(m.group(1)):
            avisos.append(f"{d.get('nome')}: {int(m.group(1)) - vistas} de {m.group(1)} páginas digitalizadas ficaram sem "
                          "imagem para leitura; o que está nelas não foi visto")
    if isinstance(ct, dict):
        cob = cobertura(a)
        if cob is None and a.get("pranchas"):
            avisos.append("A análise não trouxe a lista de conferência por item (cada item da norma com seu resultado)")
        elif cob and cob["faltam"]:
            avisos.append(f"{len(cob['faltam'])} item(ns) da lista de conferência ficaram sem resultado: "
                          + ", ".join(cob["faltam"][:30]) + ("…" if len(cob["faltam"]) > 30 else ""))
        if cob:                                      # item com problema na lista que não virou pendência
            pend = " ".join(str(p) for p in a.get("pendencias") or [])
            soltos = [cod for cod, _, res, obs in cob["itens"]
                      if RESULTADO_LISTA.get(res.lower(), ("",))[0] in ("nc", "at") and not re.search(rf"\b{cod}\b", pend)
                      and "sem exigência" not in obs.lower()]
            if soltos:
                avisos.append(f"{len(soltos)} item(ns) da lista com \"não confere\" ou \"atenção\" não aparecem nas "
                              "pendências: " + ", ".join(soltos[:30]) + ("…" if len(soltos) > 30 else ""))
        pend = [p for p in a.get("pendencias") or [] if str(p).startswith("📐")]
        just = [j for j in a.get("justificativas") or [] if isinstance(j, dict)]
        if len(just) < len(pend):                    # 2026-11-13: cada 📐 tem a sua justificativa para o analista
            avisos.append(f"Só {len(just)} justificativa(s) para {len(pend)} pendência(s) 📐: o analista fica sem o "
                          "fundamento de parte delas")
        if not (pasta / "calculos_entrada.json").exists():
            avisos.append("A análise não gravou os dados de cálculo: as contas não foram refeitas pelo robô. "
                          "Use 🧮 Conferir cálculos no cartão do processo")
        nc = sum(1 for chave, _, _ in EIXOS for x in ct.get(chave) or [] if isinstance(x, dict) and situacao(x)[0] == "nc")
        sem = pranchas_a_reabrir(pasta, a)
        if sem:
            avisos.append(f"{len(sem)} prancha(s) ficaram sem leitura completa (texto ilegível na imagem): "
                          + "; ".join(sem[:12]) + ("…" if len(sem) > 12 else ""))
        dito = re.search(r"(\d+)\s+(?:itens\s+)?não conferem", str(a.get("provavel_resposta") or ""))
        if dito and int(dito.group(1)) != nc:
            avisos.append(f"A sugestão de resposta fala em {dito.group(1)} itens que não conferem, e a conferência "
                          f"técnica tem {nc}: vale a conferência técnica")
    return avisos


# ------------------------------------------------------------ dados
def dados(numero):
    pasta = R.achar_pasta(numero)
    if not pasta:
        raise ValueError(f"processo {numero} não coletado")
    a = R.ler_json(pasta / "analise.json")
    ct = a.get("conferencia_tecnica")
    if not isinstance(ct, dict):
        raise ValueError("a análise não tem conferência técnica (faça a análise detalhada do processo)")
    reg = R.ler_json(pasta / "dados.json")
    itens = []
    for chave, rotulo, prefixo in EIXOS:
        lista = [x for x in ct.get(chave) or [] if isinstance(x, dict) and x.get("item")]
        lista.sort(key=lambda x: ORDEM[situacao(x)[0]])
        for k, x in enumerate(lista, 1):
            citacao = x.get("norma") or ""
            if not citacao:                    # análise no formato antigo: a norma vinha dentro de "referencia"
                citacao = x.get("referencia") or ""
            disp = dispositivos(citacao)
            itens.append({**x, "id": f"{prefixo}{k}", "eixo": rotulo, "sit": situacao(x), "disp": disp,
                          "exigido": x.get("exigido") or x.get("referencia") or ""})
    conf = R.ler_json(pasta / "conferencia_calculos.json")
    robo = []
    for s in conf.get("secoes") or []:
        for it in s.get("itens") or []:
            if it.get("status") == "VERIFICAR":
                robo.append({**it, "secao": s.get("titulo", ""), "disp": dispositivos(it.get("base", ""))
                             if it.get("tipo") == "norma" else []})
    return {"numero": reg.get("numero") or numero, "pasta": pasta, "a": a, "ct": ct, "reg": reg, "itens": itens,
            "robo": robo, "robo_contagem": conf.get("contagem") or {}, "gerado": datetime.now()}


# ------------------------------------------------------------ LaTeX
def chave_item(x):
    """Situação (não confere primeiro), depois C, G, P e o número (G6 antes de G10)."""
    return ORDEM[x["sit"][0]], "CGP".find(x["id"][0]), int(x["id"][1:])


def marca(sit):
    return sit[2] + r"\ " + esc(sit[1])


def celula_normas(disp, curto=True):
    if not disp:
        return r"\textit{coerência interna do projeto}"
    return r" \newline ".join(esc(rotulo_norma(d) if curto else d["norma"]) for d in disp)


def gerar_tex(d):
    a, ct, itens = d["a"], d["ct"], d["itens"]
    cont = {k: sum(1 for x in itens if x["sit"][0] == k) for k in ORDEM}
    c = []
    add = c.append

    # ================= 1. RESUMO
    add(r"\section{Resumo}")
    add(r"\begin{kpis}{5}")
    add(rf"\kpi{{{len(itens)}}}{{itens conferidos}}{{cálculo, geometria, parâmetros}} & "
        rf"\kpi{{{cont['ok']}}}{{conferem}}{{}} & \kpi{{\textcolor{{problema}}{{{cont['nc']}}}}}{{não conferem}}{{}} & "
        rf"\kpi{{\textcolor{{atencao}}{{{cont['at']}}}}}{{pedem atenção}}{{}} & \kpi{{{cont['nv']}}}{{não verificáveis}}"
        rf"{{{len(d['robo'])} contas refeitas pelo Já SEI! não conferem}} \\")
    add(r"\end{kpis}")
    if ct.get("resumo"):
        add(esc(ct["resumo"]))
    principais = [p for p in ct.get("principais") or [] if str(p).strip()]
    if principais:
        add(r"\subsection{Principais problemas}")
        add(r"\begin{enumerate}" + "".join(rf"\item {esc(p)}" for p in principais[:10]) + r"\end{enumerate}")

    probl = [x for x in itens if x["sit"][0] in ("nc", "at")]
    probl.sort(key=chave_item)
    if probl:
        add(r"\subsection{Não conformidades e pontos de atenção}")
        add(r"{\small\begin{longtable}{@{}L{9mm}L{24mm}L{62mm}L{73mm}@{}}\toprule "
            r"Item & Situação & O que & Onde procurar na norma \\ \midrule\endhead")
        for x in probl:
            add(rf"\textbf{{{x['id']}}} & {marca(x['sit'])} & {esc(x['item'], 120)} & {{\footnotesize {celula_normas(x['disp'])}}} \\")
        add(r"\bottomrule\end{longtable}}")
        add(r"\notarodape{O número do item (C = cálculo, G = geometria, P = parâmetros) leva ao detalhamento, com o valor "
            r"do projeto, o exigido, a conta refeita e o texto do dispositivo.}")

    # Índice por norma: cada dispositivo e os itens que dependem dele
    indice = {}
    for x in itens:
        for disp in x["disp"]:
            g = indice.setdefault(disp["norma"], {})
            g.setdefault(disp.get("referencia") or "(sem dispositivo)", []).append(x)
    if indice:
        add(r"\subsection{Onde procurar na norma}")
        add(r"{\small\begin{longtable}{@{}L{72mm}L{98mm}@{}}\toprule Norma e dispositivo & Itens (situação) \\ \midrule\endhead")
        for norma in sorted(indice, key=lambda n: -sum(len(v) for v in indice[n].values())):
            add(rf"\multicolumn{{2}}{{@{{}}l}}{{\textbf{{{esc(norma, 140)}}}}} \\")
            for ref in sorted(indice[norma], key=lambda r: [(0, int(n), "") if n.isdigit() else (1, 0, n)
                                                            for n in re.findall(r"\d+|[A-Za-z]+", r)]):
                lista = sorted(indice[norma][ref], key=chave_item)
                add(rf"\quad {esc(ref)} & " + ", ".join(rf"{x['sit'][2]}\,{x['id']}" for x in lista) + r" \\")
        add(r"\bottomrule\end{longtable}}")
        add(r"\notarodape{\respostanc\ não confere · \respostaat\ atenção · \respostanr\ não verificável · \respostaok\ confere.}")

    pranchas = [p for p in a.get("pranchas") or ct.get("pranchas") or [] if isinstance(p, dict) and (p.get("folha") or p.get("titulo"))]
    if pranchas:                                     # 2026-11-13: toda prancha do projeto tem a sua linha
        sit = [SITUACAO.get(str(p.get("resultado", "")).strip().lower(), ("nv", str(p.get("resultado") or "—"), r"\respostanr"))
               for p in pranchas]
        fora = sum(1 for s in sit if s[0] == "nv")
        add(rf"\subsection{{Pranchas conferidas ({len(pranchas) - fora} de {len(pranchas)})}}")
        add(r"{\small\begin{longtable}{@{}L{40mm}L{13mm}L{38mm}L{24mm}L{48mm}@{}}\toprule "
            r"Documento & Folha & Título & Resultado & O que foi conferido e o que se achou \\ \midrule\endhead")
        for p, s in zip(pranchas, sit):
            texto = " — ".join(t for t in (str(p.get("conferido") or "").strip(), str(p.get("observacao") or "").strip()) if t)
            add(rf"{esc(p.get('documento') or '', 90)} & {esc(p.get('folha') or '', 12)} & {esc(p.get('titulo') or '', 80)} & "
                rf"{marca(s)} & {{\footnotesize {esc(texto, 400)}}} \\")
        add(r"\bottomrule\end{longtable}}")
        if fora:
            add(rf"\notarodape{{{fora} prancha(s) não verificada(s): o motivo está na última coluna.}}")
    cob = cobertura(a)
    if cob:                                          # 2026-11-13: cada item da lista de conferência com seu resultado
        feitos = len(cob["itens"]) - len(cob["faltam"])
        nv = sum(1 for _, _, res, _ in cob["itens"] if RESULTADO_LISTA.get(res.lower(), ("",))[0] == "nv")
        add(rf"\subsection{{Lista de conferência ({feitos} de {len(cob['itens'])} itens com resultado; {nv} não verificados)}}")
        add(r"{\small\begin{longtable}{@{}L{9mm}L{66mm}L{26mm}L{62mm}@{}}\toprule "
            r"Item & O que a norma pede & Resultado & Onde foi visto ou por que não \\ \midrule\endhead")
        for letra, nome, _ in DISCIPLINAS:
            doeixo = [x for x in cob["itens"] if x[0][0] == letra]
            if not doeixo:
                continue
            add(rf"\multicolumn{{4}}{{@{{}}l}}{{\textbf{{{esc(nome)}}}}} \\")
            for cod, texto, res, obs in doeixo:
                s = RESULTADO_LISTA.get(res.lower())
                celula = marca(s) if s else r"\textcolor{problema}{\textbf{Sem resultado}}"
                add(rf"\textbf{{{cod}}} & {{\footnotesize {esc(re.sub(r'^\[[^]]*\]\s*', '', texto), 170)}}} & {celula} & "
                    rf"{{\footnotesize {esc(obs, 260)}}} \\")
        add(r"\bottomrule\end{longtable}}")
        add(r"\notarodape{Todos os itens da lista de conferência das disciplinas pedidas aparecem aqui, inclusive os que "
            r"não se aplicam e os que não puderam ser verificados: o que não está nesta tabela não foi olhado.}")

    try:
        avisos = lacunas(d["pasta"], a)
    except Exception:
        avisos = []
    if avisos:                                       # o que ficou incompleto na análise fica à vista
        add(r"\aviso{\textbf{Conferir nesta análise:} " + "; ".join(esc(x) for x in avisos) + ".}")

    if a.get("provavel_resposta"):
        add(r"\subsection{Conclusão e sugestão de resposta}")
        add(esc(a["provavel_resposta"]))
    if a.get("confianca"):
        add(rf"\notarodape{{Confiança da análise: {esc(a['confianca'], 600)}}}")

    # ================= 2. DETALHAMENTO
    add(r"\section{Detalhamento}")
    for _, rotulo, prefixo in EIXOS:
        doeixo = [x for x in itens if x["eixo"] == rotulo]
        if not doeixo:
            continue
        add(rf"\subsection{{{rotulo} ({len(doeixo)})}}")
        for x in doeixo:
            linhas = []
            for campo, rot in (("onde", "Onde no projeto"), ("projeto", "Projeto"), ("exigido", "Exigido"), ("conta", "Conta")):
                if str(x.get(campo) or "").strip():
                    linhas.append(rf"{rot} & {esc(x[campo], 700)} \\")
            if x["disp"]:
                for disp in x["disp"]:
                    txt = disp.get("texto") or ""
                    fonte = ""
                    if not txt and x.get("trecho_norma"):
                        txt, fonte = x["trecho_norma"], r" \newline{\scriptsize\itshape (transcrição da análise; a norma não está na biblioteca do Já SEI! ou o dispositivo não foi achado no arquivo)}"
                    linhas.append(rf"Norma & \textbf{{{esc(disp['norma'], 200)}}}" + (rf", {esc(disp['referencia'])}" if disp.get("referencia") else "")
                                  + r" \\")
                    if txt:
                        linhas.append(rf"Texto & {{\footnotesize\itshape ``{esc(txt, MAX_TRECHO)}''}}{fonte} \\")
            else:
                linhas.append(r"Norma & \textit{coerência interna do projeto} \\")
                if x.get("trecho_norma"):
                    linhas.append(rf"Texto & {{\footnotesize\itshape ``{esc(x['trecho_norma'], MAX_TRECHO)}''}} \\")
            if str(x.get("observacao") or "").strip():
                linhas.append(rf"Observação & {esc(x['observacao'], 900)} \\")
            add(r"\par\noindent\begin{minipage}{\textwidth}"
                rf"{{\normalsize\textbf{{{x['id']}}}\quad {marca(x['sit'])}\quad\textbf{{{esc(x['item'], 200)}}}}}\par\vspace{{2pt}}"
                r"{\small\begin{tabular}{@{}L{25mm}L{145mm}@{}}" + "\n".join(linhas) + r"\end{tabular}}"
                r"\end{minipage}\par\medskip{\color{neutro!30}\hrule}\medskip")

    # ================= 3. CONTAS DO ROBÔ E PENDÊNCIAS
    if d["robo"]:
        add(r"\section{Conferência automática das contas}")
        rc = d["robo_contagem"]
        add(rf"O Já SEI! refaz as contas do projeto (drenagem, pavimentação e terraplenagem) com os dados extraídos dos documentos do processo: "
            rf"{rc.get('OK', 0)} conferem, {rc.get('VERIFICAR', 0)} não conferem e {rc.get('ALERTA', 0)} avisos. Abaixo, o que não confere.")
        add(r"{\small\begin{longtable}{@{}L{30mm}L{82mm}L{58mm}@{}}\toprule Trecho/item & O que não confere & Norma ou bibliografia \\ \midrule\endhead")
        for it in d["robo"]:
            base = celula_normas(it["disp"]) if it["disp"] else esc(it.get("base", ""), 160)
            add(rf"{esc(it.get('ref', ''), 40)} & {esc(it.get('texto', ''), 300)} & {{\footnotesize {base}}} \\")
        add(r"\bottomrule\end{longtable}}")
    pend = [str(p).strip() for p in a.get("pendencias") or [] if str(p).strip()]
    if pend:
        add(r"\section{Pendências da análise}")
        add(r"{\small\begin{enumerate}" + "".join(rf"\item {esc(re.sub(r'^[^A-Za-zÀ-ú0-9]+', '', p), 600)}" for p in pend)
            + r"\end{enumerate}}")
    add(r"\notarodape{Rascunho para conferência do servidor. Texto dos dispositivos consultado na biblioteca de normas do "
        r"Já SEI!; valores do projeto lidos dos documentos do processo pela análise detalhada.}")

    reg = d["reg"]
    sub = " · ".join(x for x in (esc(f"análise detalhada de {a.get('analisado_em', '')}") if a.get("analisado_em") else "",
                                 esc(a.get("modelo", ""))) if x)
    identificacao = S.num_tex(d["numero"], dados=reg, analise=a)
    capa = identificacao + (r"\par " + sub if sub else "")
    return S.documento_latex("Conferência técnica", "", capa, "\n".join(c), d["gerado"])


def gerar(numero, so_tex=False):
    """Devolve (caminho do PDF, erro, resumo {itens, nc, at, nv, ok, robo})."""
    d = dados(numero)
    tex = gerar_tex(d)
    pasta_saida().mkdir(parents=True, exist_ok=True)
    nome = f"conferencia_{R.so_digitos(d['numero'])}"
    gravar_atomico(pasta_saida() / f"{nome}.tex", tex)
    cont = {k: sum(1 for x in d["itens"] if x["sit"][0] == k) for k in ORDEM}
    resumo = {"numero": d["numero"], "itens": len(d["itens"]), **cont, "robo": len(d["robo"])}
    if so_tex:
        return pasta_saida() / f"{nome}.tex", "", resumo
    destino = pasta_saida() / f"{nome}.pdf"
    ok, erro = S.compilar(tex, destino)
    return (destino if ok else None), erro, resumo


def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    if not args:
        print(__doc__)
        return 1
    caminho, erro, resumo = gerar(args[0], so_tex="--tex" in sys.argv)
    print(caminho or f"Não gerei o PDF: {erro}")
    print(resumo)
    return 0 if caminho else 1


if __name__ == "__main__":
    sys.exit(main())
