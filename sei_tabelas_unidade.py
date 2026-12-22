#!/usr/bin/env python3
"""📚 Pasta de tabelas da unidade ("40_Tabelas Atuais") como biblioteca do robô e índice de datas-base antigas.

achar(relativo)     arquivo pelo caminho relativo: biblioteca do robô primeiro, depois a pasta da unidade
garantir(fonte, mes) índice <FONTE>_<AAAA-MM>.json; se falta, indexa a edição do mês achada nas pastas (sem rede)
edicoes(fonte)      meses que a pasta da unidade tem para a fonte

A pasta da unidade é só leitura: .xls é copiado e convertido em pasta temporária. A leitura de uma edição roda
num processo à parte, com a trava comum dos serviços pesados e prioridade baixa (o Pi é de produção).
Conteúdo das planilhas é dado: preço com erro (#REF!, "a", texto, negativo) vira alerta com o local, nunca valor;
R$ 0,00 publicado na tabela é dado e entra (o leitor do robô faz igual: o mesmo mês dá o mesmo índice).
"""
from contextlib import closing
from functools import lru_cache
import json
import math
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import sei_tabelas as T
from sei_arquivo import gravar_atomico, rodar_em_grupo

TRAVA = Path("/tmp/claude-1000/sei-pesado.lock")
# fonte: (pasta dentro de "40_Tabelas Atuais", prefixo da pasta da edição AAAA_MM)
PASTAS = {"SINAPI": ("6-SINAPI", "SINAPI"), "SICRO": ("2-DNIT/DNIT_OBRA", "DNIT_OBRA"),
          "GOINFRA_INFRA": ("4-GOINFRA_INFRA", "GO_INF"), "GOINFRA_CIVIS": ("3-GOINFRA_CIVIL", "GO_CIV"),
          "GOINFRA_PROJETOS": ("5-GOINFRA_PROJETOS", "GOINFRA_PRJ")}
PLANILHA = (".xls", ".xlsx")
PASTA_ORSE = "7-DIVERSAS/ORSE SINAPI OUTROS"
FORA = ("ORIGINAIS", "TESTE", "ALGUMAS COMPOSICOES", "PDF")   # cópias, ensaios, parciais e PDF convertido
CURTO = r"_(SER|MA|MO|EQ|COMP_SINT)$"     # nome dado pela unidade; o nome oficial do órgão tem preferência
LIMITE = 7200                             # segundos para ler uma edição, contando a espera pela trava
MOTIVO = {}                               # (fonte, mes) → por que garantir devolveu None (para quem chama explicar)


def _chave(s):
    return unicodedata.normalize("NFC", s).casefold()


def _txt(v):
    """Rótulo sem acento, maiúsculo e com espaços simples (cabeçalhos e nomes de arquivo)."""
    return " ".join(T._sem_acento(str(v)).upper().split()) if v is not None else ""


def _achar_em(base, relativo):
    p = Path(base)
    for parte in Path(relativo).parts:
        q = p / parte
        if not q.exists():
            try:
                q = next(x for x in p.iterdir() if _chave(x.name) == _chave(parte))
            except (OSError, StopIteration):
                return None
        p = q
    return p


def achar(relativo):
    """Arquivo pelo caminho relativo dentro de "40_Tabelas Atuais" (biblioteca do robô, depois a da unidade),
    sem distinguir acento composto/decomposto nem maiúsculas. Devolve Path ou None. O caminho pode vir de vínculo
    de planilha de terceiros: absoluto, com ".." ou que resolva para fora da pasta → None."""
    if Path(relativo).is_absolute() or ".." in Path(relativo).parts:
        return None
    for base in (T.BIBLIOTECA, T.PASTA_UNIDADE):
        p = _achar_em(base, relativo)
        if p and p.exists() and p.resolve().is_relative_to(Path(base).resolve()):
            return p
    return None


def edicoes(fonte):
    """Meses ("AAAA-MM", em ordem) que a pasta da unidade tem, com planilha, para a fonte."""
    if fonte == "ORSE":
        return sorted({mes for _, _, _, mes, _ in _arquivos_orse((T.BIBLIOTECA, T.PASTA_UNIDADE))})
    sub, prefixo = PASTAS[fonte]
    pasta = _achar_em(T.PASTA_UNIDADE, sub)
    meses = []
    try:
        for d in pasta.iterdir() if pasta else []:
            m = re.fullmatch(rf"{prefixo}_(\d{{4}})_(\d\d)", d.name, re.I)
            if m and d.is_dir() and any(_planilha(a) for a in d.rglob("*")):
                meses.append(f"{m[1]}-{m[2]}")
    except OSError:
        return []
    return sorted(meses)


_VERSAO_VALIDACAO_CIVIL = 1


def _cache_civil_atual(dados, entradas):
    return (dados and dados.get("_versao_validacao_civil") == _VERSAO_VALIDACAO_CIVIL
            and dados.get("_descricoes_integrais") and dados.get("_entradas") == entradas)


def garantir(fonte, mes):
    """Índice da fonte no mês ("AAAA-MM"). Se não existe, indexa a edição do mês da biblioteca do robô ou da pasta
    da unidade, grava com "_origem" e devolve. Sem a edição, sem item aproveitável ou com arquivo que não converteu
    ou não pôde ser lido → None, nada gravado (um índice parcial ficaria para sempre) e o motivo em MOTIVO."""
    if not re.fullmatch(r"\d{4}-\d\d", str(mes or "")):
        return None
    if fonte == "ORSE":
        return _garantir_orse(mes)
    if fonte not in PASTAS:
        return None
    d = T.indice(fonte, mes)
    rastreado = fonte == "GOINFRA_CIVIS" and d and "_entradas" in d
    if d and fonte != "GOINFRA_CIVIS":
        return d
    sub, prefixo = PASTAS[fonte]
    motivo = f"As pastas de tabelas não têm a edição {mes[5:]}/{mes[:4]}"
    encontrou_pasta = False
    for base in (T.BIBLIOTECA, T.PASTA_UNIDADE):
        pasta = _achar_em(base, f"{sub}/{prefixo}_{mes.replace('-', '_')}")
        if not pasta or not pasta.is_dir():
            continue
        encontrou_pasta = True
        if rastreado and _cache_civil_atual(d, _entradas_civis(pasta, base)):
            MOTIVO.pop((fonte, mes), None)
            return d
        rel = pasta.relative_to(base).as_posix()
        # shortcut: edição sem nada aproveitável é relida a cada chamada (minutos sob a trava); marcar se pesar
        dados = _ler_em_segundo_plano(fonte, base, rel, mes)
        falhas = dados.pop("_falhas", [])
        if falhas:
            motivo = "; ".join(falhas)
        elif any(v for k, v in dados.items() if not k.startswith("_")):
            MOTIVO.pop((fonte, mes), None)
            return dados
        else:
            motivo = f"{rel}: nenhum preço aproveitável"
    if fonte == "GOINFRA_CIVIS" and d and not rastreado and not encontrou_pasta:
        return d
    MOTIVO[(fonte, mes)] = motivo
    return None


def _pastas_sinapi_civil(mes):
    sub, prefixo = PASTAS["SINAPI"]
    relativo = f"{sub}/{prefixo}_{mes.replace('-', '_')}"
    for base in (T.DL, T.BIBLIOTECA, T.PASTA_UNIDADE):
        rel = f"sinapi/{mes}/extraido-xlsx" if base == T.DL else relativo
        pasta = _achar_em(base, rel)
        if pasta and pasta.is_dir() and pasta.resolve().is_relative_to(Path(base).resolve()):
            entradas = _entradas_civis(pasta, base)
            if entradas:
                yield base, pasta, entradas


def entradas_sinapi_civil(mes):
    return {arq: assinatura for _, _, entradas in _pastas_sinapi_civil(mes)
            for arq, assinatura in entradas.items()}


def garantir_sinapi_civil(mes):
    """Usa o índice civil integral quando a edição está disponível em planilha."""
    falhou = False
    for base, pasta, entradas in _pastas_sinapi_civil(mes):
        dados = T.indice("SINAPI_CIVIL", mes)
        if _cache_civil_atual(dados, entradas):
            return dados
        dados = _ler_em_segundo_plano("SINAPI_CIVIL", base, pasta.relative_to(base).as_posix(), mes)
        if dados.get("_falhas"):
            MOTIVO["SINAPI", mes] = "; ".join(dados["_falhas"])
            falhou = True
            continue
        if any(v for k, v in dados.items() if not k.startswith("_")):
            MOTIVO.pop(("SINAPI", mes), None)
            return dados
        MOTIVO["SINAPI", mes] = f"{pasta}: nenhum preço aproveitável"
        falhou = True
    if falhou:
        return None
    dados = T.indice("SINAPI", mes)
    if not dados:
        MOTIVO["SINAPI", mes] = f"Não há planilha ou índice SINAPI para {mes}"
    return dados


def _ler_em_segundo_plano(fonte, base, rel, mes):
    """Roda _ler_edicao em outro processo: trava comum + nice 15, como manda a regra dos serviços pesados."""
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        saida = Path(tmp) / "saida.json"
        # sessão própria: no tempo esgotado mata flock, python e LibreOffice juntos; TMPDIR aqui: nada fica para trás
        p = subprocess.Popen(["flock", str(TRAVA), "nice", "-n", "15", sys.executable, str(Path(__file__).resolve()),
                              "--ler", fonte, str(base), rel, mes, str(saida), str(T.INDICE.resolve())], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, env={**os.environ, "TMPDIR": tmp})
        try:
            p.wait(timeout=LIMITE)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            return {"_alertas": [], "_falhas": [f"Não foi possível ler {rel} a tempo"]}
        try:
            return json.loads(saida.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"_alertas": [], "_falhas": [f"Não foi possível ler {rel}"]}


# ------------------------------------------------------------------ leitura (roda no processo de baixa prioridade)

def _planilha(arq):
    return arq.suffix.lower() in PLANILHA and not arq.name.startswith("~$") and arq.is_file()


def _arquivos(pasta, base):
    """Planilhas da edição, fora as cópias/ensaios: [(arquivo, caminho relativo à base)]."""
    return [(a, a.relative_to(base).as_posix()) for a in sorted(Path(pasta).rglob("*"))
            if _planilha(a) and not _txt(a.name).startswith("COPIA DE")
            and not any(f in _txt(p) for p in a.relative_to(pasta).parts[:-1] for f in FORA)]


def _assinatura_arquivo(arq):
    st = arq.stat()
    return [st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _entradas_civis(pasta, base):
    return {str(arq): _assinatura_arquivo(arq) for arq, _ in _arquivos(pasta, base)}


def entradas_civis(mes):
    sub, prefixo = PASTAS["GOINFRA_CIVIS"]
    rel = f"{sub}/{prefixo}_{mes.replace('-', '_')}"
    return {arq: assinatura for base in (T.BIBLIOTECA, T.PASTA_UNIDADE)
            if (pasta := _achar_em(base, rel)) and pasta.is_dir()
            for arq, assinatura in _entradas_civis(pasta, base).items()}


def _escolher(cands, alertas):
    """cands [(chave, arquivo, rel, …)]: um por chave (regime, tipo), preferindo .xls e nome oficial; alerta o resto."""
    fica = {}
    for c in sorted(cands, key=lambda c: (c[1].suffix.lower() != ".xls", bool(re.search(CURTO, _txt(c[1].stem))),
                                          c[2])):
        if c[0] in fica:
            alertas.append(f"Dois arquivos para o mesmo regime e tipo: ficou {fica[c[0]][2]}; ignorado {c[2]}")
        else:
            fica[c[0]] = c
    return sorted(fica.values(), key=lambda c: c[2])


def _nao_converteu(rel):
    return f"{rel}: o programa de planilhas não converteu o arquivo"


def _mes_diferente(rel, achado, mes):
    """Alerta quando o arquivo declara outro mês (achado e mes em "AAAA-MM")."""
    if achado and achado != mes:
        return [f"{rel}: o arquivo é de {achado[5:]}/{achado[:4]}, a edição é {mes[5:]}/{mes[:4]}"]
    return []


def _regime_pasta(rel):
    t = _txt(rel)
    if re.search(r"(^|[/_ ])(DES|DESONERADA)([/_ ]|$)", t):
        return "desonerado"
    if re.search(r"(^|[/_ ])(ONE|ONERADA)([/_ ]|$)", t):
        return "onerado"
    return None


def _converter(arqs, tmp):
    """.xls → .xlsx numa só chamada do LibreOffice, com cópias em pasta temporária (nunca grava na pasta da
    unidade) e perfil próprio. .xlsx passa direto. Devolve {arquivo: xlsx ou None}."""
    from sei_conversao_orcamento import _validar, converter_xlsx
    copias, saida = {}, {}
    pasta = None
    for i, a in enumerate(arqs):
        if a.suffix.lower() == ".xlsx":
            saida[a] = a
            continue
        if pasta is None:
            pasta = Path(tempfile.mkdtemp(prefix="conversao-", dir=tmp)).resolve()
        copias[a] = pasta / f"{i}_{a.stem}.xls"
        shutil.copyfile(a, copias[a])
    inicio = time.monotonic()
    tentar_separado = False
    if copias:
        try:
            proc = rodar_em_grupo(["soffice", f"-env:UserInstallation={(pasta / 'perfil').as_uri()}", "--headless",
                                   "--convert-to", "xlsx", "--outdir", str(pasta), *map(str, copias.values())],
                                  capture_output=True, timeout=3600)
            tentar_separado = getattr(proc, "returncode", 0) in (1, 127)
        except FileNotFoundError:
            tentar_separado = True
        except (OSError, subprocess.TimeoutExpired):
            pass                                                # sai como "não converteu"
    for a, c in copias.items():
        novo = c.with_suffix(".xlsx")
        saida[a] = novo if _validar(novo) else None
        restante = 3600 - (time.monotonic() - inicio)
        if tentar_separado and not novo.exists() and restante > 0:
            try:
                saida[a] = converter_xlsx(c, pasta, executar=rodar_em_grupo, timeout=restante)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass
    return saida


def _codigo(v):
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\.0$", "", str(v).strip())


def _preco(v):
    """Preço ≥ 0 ou None (texto, erro ou negativo: o chamador alerta)."""
    if isinstance(v, str):
        try:
            v = float(v.strip().replace(",", "."))
        except ValueError:
            return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        return None
    return round(float(v), 4)


def _alerta_precos(rel, ruins):
    if ruins:
        return [f"{rel}: {len(ruins)} item(ns) com preço inválido ficaram fora (ex.: {', '.join(ruins[:3])})"]
    return []


# ORSE ------------------------------------------------------------------------------------------------------------
MESES_ORSE = ("JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO",
              "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")


def _cabecalho_orse(ws):
    topo = []
    for linha, row in enumerate(ws.iter_rows(max_row=30, values_only=True), 1):
        campos = [_txt(v) for v in row]
        topo.extend(campos)
        colunas = [next((i for i, t in enumerate(campos) if t.startswith(rotulo)), None)
                   for rotulo in ("CODIGO", "DESCRICAO DA COMPOSICAO", "UNID", "CUSTO UNIT")]
        if None not in colunas:
            break
    else:
        return None
    meses = {f"{m[2]}-{MESES_ORSE.index(m[1]) + 1:02d}" for t in topo
             if (m := re.fullmatch(rf"({'|'.join(MESES_ORSE)})\s*/\s*(\d{{4}})(?:-\d+)?", t))}
    if len(meses) != 1:
        return None
    regimes = set()
    rotulos_regime = {"ONERADO": "onerado", "ONERADA": "onerado", "SEM DESONERACAO": "onerado",
                      "DESONERADO": "desonerado", "DESONERADA": "desonerado", "COM DESONERACAO": "desonerado"}
    for t in topo:
        declaracao = re.fullmatch(r"(?:REGIME(?: DA TABELA)?\s*[:=-]\s*|TABELA ORSE\s*[:=-]?\s*)(.+)", t)
        if declaracao and declaracao[1] in rotulos_regime:
            regimes.add(rotulos_regime[declaracao[1]])
    custo = re.fullmatch(r"CUSTO UNIT(?:ARIO)?\.?\s*(?:\(R\$\)\s*)?[:=-]?\s*\(?([^()]+?)\)?",
                         campos[colunas[3]])
    if custo and custo[1] in rotulos_regime:
        regimes.add(rotulos_regime[custo[1]])
    return meses.pop(), next(iter(regimes)) if len(regimes) == 1 else None, linha, colunas


def _aba_orse(wb):
    return next((ws for ws in wb if _txt(ws.title) == "ORSE"), None)


@lru_cache(maxsize=64)
def _mes_orse(arquivo, assinatura):
    import openpyxl
    try:
        with closing(openpyxl.load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)) as wb:
            ws = _aba_orse(wb)
            cab = _cabecalho_orse(ws) if ws is not None else None
            return cab[0] if cab else None
    except (OSError, ValueError, KeyError, BadZipFile, ParseError):
        return None


def _arquivos_orse(bases):
    for base in dict.fromkeys(bases):
        pasta = _achar_em(base, PASTA_ORSE)
        if not pasta or not pasta.is_dir() or not pasta.resolve().is_relative_to(Path(base).resolve()):
            continue
        for arq, rel in _arquivos(pasta, base):
            if arq.suffix.lower() != ".xlsx" or not arq.resolve().is_relative_to(pasta.resolve()):
                continue
            try:
                assinatura = tuple(_assinatura_arquivo(arq))
            except FileNotFoundError:
                continue
            if mes := _mes_orse(arq, assinatura):
                yield base, pasta, rel, mes, assinatura


def entradas_orse(mes, bases=None):
    """Arquivos da edição, incluindo a assinatura usada para detectar alterações na planilha."""
    bases = (T.BIBLIOTECA, T.PASTA_UNIDADE) if bases is None else bases
    return {str(base / rel): list(assinatura) for base, _, rel, competencia, assinatura in _arquivos_orse(bases)
            if competencia == mes}


def _garantir_orse(mes):
    dados = T.indice("ORSE", mes)
    encontrou = False
    for base in dict.fromkeys((T.BIBLIOTECA, T.PASTA_UNIDADE)):
        entradas = entradas_orse(mes, (base,))
        if not entradas:
            continue
        encontrou = True
        if dados and dados.get("_entradas") == entradas and dados.get("_regime_confirmado"):
            MOTIVO.pop(("ORSE", mes), None)
            return dados
        pasta = _achar_em(base, PASTA_ORSE)
        dados = _ler_em_segundo_plano("ORSE", base, pasta.relative_to(base).as_posix(), mes)
        if dados.get("_publicado", {}).get("composicao") and not dados.get("_falhas"):
            MOTIVO.pop(("ORSE", mes), None)
            return dados
        MOTIVO["ORSE", mes] = "; ".join(dados.get("_falhas") or [f"{pasta}: nenhum custo ORSE aproveitável"])
    if not encontrou:
        if dados and "_entradas" not in dados:     # índice independente da pasta da unidade
            return dados
        MOTIVO["ORSE", mes] = f"Não há planilha ORSE com competência {mes} no cabeçalho"
    return None


def _ler_orse(pasta, base, mes, entradas):
    import openpyxl
    dados = {"_publicado": {"composicao": {}}, "_proveniencia": {}, "_alertas": [], "_falhas": [],
             "_entradas": entradas, "_regime_confirmado": True}
    for arquivo in entradas:
        arq = Path(arquivo)
        if not arq.is_relative_to(pasta):
            continue
        rel = arq.relative_to(base).as_posix()
        try:
            with closing(openpyxl.load_workbook(arq, read_only=True, data_only=True, keep_links=False)) as wb:
                ws = _aba_orse(wb)
                cab = _cabecalho_orse(ws) if ws is not None else None
                if not cab or cab[0] != mes:
                    dados["_falhas"].append(f"{rel}: competência ORSE não confirmada")
                    continue
                _, regime, linha, colunas = cab
                if regime is None:
                    dados["_alertas"].append(f"{rel}: custo publicado sem evidência de regime")
                publicados = dados["_publicado"]["composicao"]
                precos = dados.setdefault(regime, {}).setdefault("composicao", {}) if regime else None
                for i, row in enumerate(ws.iter_rows(min_row=linha + 1, max_col=max(colunas) + 1,
                                                     values_only=True), linha + 1):
                    cod, desc, un, custo = (row[j] for j in colunas)
                    cod, preco = _codigo(cod), _preco(custo)
                    if not cod.isdigit() or not desc or not un:
                        continue
                    if preco is None or not math.isfinite(preco):
                        dados["_alertas"].append(f"{rel}, ORSE, linha {i}: custo inválido")
                        continue
                    registro = [preco, str(desc).strip(), str(un).strip()]
                    origem = {"arquivo": rel, "aba": ws.title, "linha": i}
                    prov = dados["_proveniencia"].setdefault("composicao", {}).setdefault(cod, {})
                    if cod not in publicados:
                        publicados[cod] = registro
                        prov["publicado"] = origem
                        dados.setdefault("_origem", rel)
                    if precos is not None:
                        if cod in precos:
                            dados["_alertas"].append(f"{rel}, ORSE, linha {i}: código repetido para {regime}: {cod}")
                            continue
                        precos[cod] = registro
                        prov[regime] = origem
        except (OSError, ValueError, KeyError, BadZipFile, ParseError) as erro:
            dados["_falhas"].append(f"{rel}: a aba ORSE não pôde ser lida ({erro})")
    return dados


def _ler_tabela(xlsx, rel, rotulos, *, descricao_integral=False):
    """Primeira aba; cabeçalho achado pelo nome das colunas (rotulos: campo → começos aceitos, em ordem de
    preferência; codigo e preco obrigatórios). Devolve ({código: [preço, descrição, unidade]}, alertas, topo),
    topo = texto das linhas acima do cabeçalho."""
    import openpyxl
    from openpyxl.utils import get_column_letter
    with closing(openpyxl.load_workbook(xlsx, read_only=True, data_only=True)) as wb:
        ws = wb.worksheets[0]
        cols, itens, ruins, topo = None, {}, [], []
        for i, row in enumerate(ws.iter_rows(values_only=True), 1):
            if cols is None:
                txt = [_txt(v) for v in row]
                achou = {c: next((j for k in ks for j, t in enumerate(txt) if t.startswith(k)), None)
                         for c, ks in rotulos.items()}
                if achou["codigo"] is not None and achou["preco"] is not None:
                    cols = achou
                elif i > 30:
                    break
                else:
                    topo.append(" ".join(t for t in txt if t))
                continue
            g = lambda c: row[cols[c]] if cols.get(c) is not None and len(row) > cols[c] else None
            cod, bruto = _codigo(g("codigo")), g("preco")
            if not cod or bruto in (None, "") or _txt(cod).startswith("CODIGO"):   # cabeçalho repetido no relatório
                continue
            preco = _preco(bruto)
            if preco is None:
                ruins.append(f"célula {get_column_letter(cols['preco'] + 1)}{i} = {str(bruto)[:15]!r}")
                continue
            descricao = str(g("descricao") or "").strip()
            itens[cod] = [preco, descricao if descricao_integral else descricao[:160],
                          str(g("unidade") or "").strip()]
    if cols is None:
        return {}, [f"{rel}: cabeçalho com código e preço não encontrado; arquivo ignorado"], topo
    return itens, _alerta_precos(rel, ruins), topo


# SINAPI ----------------------------------------------------------------------------------------------------------
SINAPI_SINTETICO = {"codigo": ["CODIGO DA COMPOSICAO"], "preco": ["CUSTO TOTAL"],
                    "descricao": ["DESCRICAO DA COMPOSICAO"], "unidade": ["UNIDADE"]}
SINAPI_INSUMO = {"codigo": ["CODIGO"], "preco": ["PRECO MEDIANO"], "descricao": ["DESCRICAO"], "unidade": ["UNIDADE"]}


def _encargos(topo):
    """(regime declarado ou None, % horista) do cabeçalho do SINAPI antigo."""
    t = " ".join(topo)
    m = re.search(r"(\d+,\d+)\s*%\s*\(HORA\)|HORISTA\s+(\d+,\d+)", t)
    regime = "desonerado" if re.search(r"(?<!NAO )DESONERAD", t) else ("onerado" if "SOBRE PRECOS" in t else None)
    return regime, m and (m[1] or m[2])


def _ler_sinapi(pasta, base, mes, *, civil=False):
    ref = [a for d in (pasta, pasta / "Arquivos") if d.is_dir() for a in sorted(d.iterdir())
           if _planilha(a) and T._sem_acento(a.stem).startswith("sinapi_referencia")]
    if ref:                                                   # formato novo (2025_02 em diante)
        rel = ref[0].relative_to(base).as_posix()
        try:
            return dict(T._ler_referencia_sinapi(ref[0], mes_civil=mes if civil else None), _alertas=[], _falhas=[])
        except Exception as erro:
            detalhe = str(erro) if civil and isinstance(erro, ValueError) else "o arquivo não pôde ser lido"
            return {"_alertas": [], "_falhas": [f"{rel}: {detalhe}"]}
    arqs = [(a, r) for a, r in _arquivos(pasta, base)
            if "CATALOGO" not in _txt(a.name) and "FAMILIA" not in _txt(a.name)
            and ("SINTETIC" in _txt(a.stem) or "INSUMO" in _txt(a.stem))]
    dados, alertas, falhas, insumos, horista, de = {}, [], [], [], {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = _converter([a for a, _ in arqs], tmp)
        for a, rel in arqs:
            if not xlsx[a]:
                falhas.append(_nao_converteu(rel))
                continue
            sint = "SINTETIC" in _txt(a.stem)
            try:
                itens, al, topo = _ler_tabela(xlsx[a], rel, SINAPI_SINTETICO if sint else SINAPI_INSUMO,
                                              descricao_integral=civil)
            except Exception:
                falhas.append(f"{rel}: o arquivo não pôde ser lido")
                continue
            meses = re.findall(r"(?:DATA DE PRECO|MES DE COLETA)\s*:\s*(\d\d)/(\d{4})", " ".join(topo))
            divergencias = _mes_diferente(rel, f"{meses[0][1]}-{meses[0][0]}", mes) if meses else []
            if civil:
                if not meses:
                    falhas.append(f"{rel}: competência SINAPI não confirmada pelo cabeçalho")
                    continue
                divergencias = [aviso for m, ano in meses for aviso in _mes_diferente(rel, f"{ano}-{m}", mes)]
                if divergencias:
                    falhas.extend(divergencias)
                    continue
            alertas += al + divergencias
            regime, pct = _encargos(topo)
            pasta_regime = _regime_pasta(rel)
            if civil:
                explicitos = {"onerado" if prefixo == "SEM" else "desonerado"
                              for prefixo in re.findall(r"\b(SEM|COM)\s+DESONERACAO\b", " ".join(topo))}
                if len(explicitos) > 1:
                    falhas.append(f"{rel}: cabeçalho declara regimes SINAPI conflitantes")
                    continue
                regime = next(iter(explicitos), regime)
            if civil and pasta_regime and regime and pasta_regime != regime:
                falhas.append(f"{rel}: o cabeçalho diz {regime}, a pasta diz {pasta_regime}")
                continue
            if not sint:
                insumos.append((rel, itens, regime, pct))
                continue
            if not regime:
                (falhas if civil else alertas).append(
                    f"{rel}: o cabeçalho não diz se os encargos são desonerados; arquivo ignorado")
                continue
            if _regime_pasta(rel) and _regime_pasta(rel) != regime:
                alertas.append(f"{rel}: a pasta indica {_regime_pasta(rel)}, mas o cabeçalho declara encargos "
                               f"{regime}s; indexado como {regime}")
            if pct is not None:
                horista.setdefault(pct, set()).add(regime)
            _guardar(dados, de, regime, "composicao", itens, rel, alertas)
    for rel, itens, regime, pct in insumos:     # vale o regime declarado; o % horista só se o cabeçalho é mudo (2021)
        reg = horista.get(pct, set()) if pct is not None else set()
        reg = regime or (next(iter(reg)) if len(reg) == 1 else None)
        if not reg:
            (falhas if civil else alertas).append(
                f"{rel}: não identifiquei o regime nem o percentual de encargos. Ignorei o arquivo."
                if pct is None else f"{rel}: encargos de {pct}% não batem com nenhum sintético da edição; arquivo ignorado")
            continue
        if civil and _regime_pasta(rel) not in (None, reg):
            falhas.append(f"{rel}: os encargos indicam {reg}, a pasta diz {_regime_pasta(rel)}")
            continue
        _guardar(dados, de, reg, "insumo", itens, rel, alertas)
    for regime in ("onerado", "desonerado"):
        if arqs and regime not in dados:
            alertas.append(f"Esta edição não tem tabela {regime[:-1]}a (os arquivos declaram outro regime)")
    return dict(dados, _alertas=alertas, _falhas=falhas)


def _guardar(dados, de, regime, tipo, itens, rel, alertas):
    """Um arquivo por (regime, tipo): o segundo é ignorado com alerta (não mistura dois arquivos em silêncio)."""
    if (regime, tipo) in de:
        alertas.append(f"Dois arquivos para o mesmo regime e tipo: ficou {de[regime, tipo]}; ignorado {rel}")
        return
    de[regime, tipo] = rel
    dados.setdefault(regime, {})[tipo] = itens


# SICRO -----------------------------------------------------------------------------------------------------------
SICRO_TIPOS = (("composicao", ("SINTETICO DE COMPOSICOES", "COMP_SINT"), "_SER"),
               ("material", ("SINTETICO DE MATERIAIS",), "_MA"),
               ("mao_de_obra", ("SINTETICO DE MAO DE OBRA",), "_MO"),
               ("equipamento", ("SINTETICO DE EQUIPAMENTOS",), "_EQ"))
SICRO_ROTULOS = {"codigo": ["CODIGO"], "descricao": ["DESCRICAO"], "unidade": ["UNID"],
                 "preco": ["CUSTO UNITARIO", "PRECO UNITARIO", "CUSTO PRODUTIVO", "CUSTO (R$)"]}


def _ler_sicro(pasta, base):
    dados, alertas, falhas, cands = {"onerado": {}, "desonerado": {}, "_composicao_desonerada": False}, [], [], []
    for a, rel in _arquivos(pasta, base):
        nome = _txt(a.stem)
        tipo = next((t for t, chaves, fim in SICRO_TIPOS if any(k in nome for k in chaves) or nome.endswith(fim)),
                    None)
        if not tipo or a.suffix.lower() != ".xlsx":
            continue
        des = "DESONERA" in nome or _regime_pasta(rel) == "desonerado"
        if tipo == "composicao" and des:                     # o DNIT não publica: é planilha parcial da unidade
            alertas.append(f"{rel}: sintético desonerado feito pela unidade, não é tabela oficial; não indexado")
            continue
        cands.append((("ambos" if tipo == "material" else des, tipo), a, rel, tipo, des))
    for _, a, rel, tipo, des in _escolher(cands, alertas):
        try:
            itens, al, _ = _ler_tabela(a, rel, SICRO_ROTULOS)
        except Exception:
            falhas.append(f"{rel}: o arquivo não pôde ser lido")
            continue
        alertas += al
        for cod, v in list(itens.items()):
            if tipo == "composicao" and cod.isdigit():
                itens[cod.zfill(7)] = itens.pop(cod)        # a cópia regravada perdeu o zero à esquerda
            elif tipo == "equipamento":
                v[2] = "h"                                   # custo horário
        for r in (["onerado", "desonerado"] if tipo == "material" else ["desonerado" if des else "onerado"]):
            dados[r].setdefault(tipo, {}).update(itens)
    return dict(dados, _alertas=alertas, _falhas=falhas)


# GOINFRA ---------------------------------------------------------------------------------------------------------
GOINFRA_TIPOS = (("servico", r"SERVICO|CUSTO_REFERENCIAL|_SER$"), ("material", r"MATERIA|_MA$"),
                 ("mao_de_obra", r"MAO.DE.OBRA|_MO$"), ("equipamento", r"EQUIPAMENTO|_EQ$"))
GOINFRA_FORA = r"COMPOSI|ADMINISTRA|CANTEIRO|BDI|_(CP|COM|AD)$"
GOINFRA_ROTULOS = {"codigo": ["CODIGO"], "preco": ["PRECO UNIT", "CUSTO UNIT", "VALOR COM ENCARGOS", "VL.PROD",
                                                   "VL. PROD", "PRODUT", "TOTAL"]}   # os de T.ROTULOS_GOINFRA


def _ler_goinfra(pasta, base, civil, mes):
    dados, alertas, falhas, cands = {}, [], [], []
    for a, rel in _arquivos(pasta, base):
        nome = _txt(a.stem)
        tipo = next((t for t, rx in GOINFRA_TIPOS if re.search(rx, nome)), None)
        if tipo and not re.search(GOINFRA_FORA, nome):
            cands.append(((_regime_pasta(rel), tipo), a, rel, tipo))
    alvo = _escolher(cands, alertas)
    with tempfile.TemporaryDirectory() as tmp:
        xlsx = _converter([a for _, a, _, _ in alvo], tmp)
        for _, a, rel, tipo in alvo:
            if not xlsx[a]:
                falhas.append(_nao_converteu(rel))
                continue
            try:
                meta, itens = T.ler_goinfra(xlsx[a], civil=civil)
                # ler_goinfra descarta em silêncio o preço que não é número: segunda passada só para o alerta
                # shortcut: se o cabeçalho não casar com GOINFRA_ROTULOS, o negativo sai do índice sem alerta
                alertas += _ler_tabela(xlsx[a], rel, GOINFRA_ROTULOS)[1][:1] if itens else []
            except Exception as erro:
                detalhe = str(erro) if civil and isinstance(erro, ValueError) else "o arquivo não pôde ser lido"
                falhas.append(f"{rel}: {detalhe}")
                continue
            alertas = [x for x in alertas if not x.startswith(f"{rel}: cabeçalho")]
            regime = _regime_pasta(rel)                       # as cópias regravadas perdem regime e data no título
            pasta_regime = _regime_pasta(Path(rel).parent.as_posix()) if civil else None
            if pasta_regime and regime != pasta_regime:
                falhas.append(f"{rel}: o nome do arquivo diz {regime}, a pasta diz {pasta_regime}")
                continue
            if regime and meta["regime"] and meta["regime"] != regime:
                conflito = f"{rel}: o título diz {meta['regime']}, a pasta diz {regime}"
                if civil:
                    falhas.append(conflito)
                    continue
                alertas.append(conflito + "; vale a pasta")
            if civil and not meta["mes"]:
                alertas.append(f"{rel}: o cabeçalho não traz a competência; vale a pasta")
            alertas += _mes_diferente(rel, meta["mes"], mes)
            if civil and meta["mes"] and meta["mes"] != mes:
                falhas.extend(_mes_diferente(rel, meta["mes"], mes))
                continue
            ok = {}
            for cod, v in itens.items():
                cod = _codigo(cod)
                if v[0] >= 0:
                    ok[cod.zfill(6) if civil and tipo == "servico" and cod.isdigit() else cod] = v
            if not ok:
                alertas.append(f"{rel}: nenhum item com preço lido")
            regime = regime or meta["regime"]
            if civil and not regime:
                falhas.append(f"{rel}: regime da tabela civil não identificado")
                continue
            for r in [regime] if regime else ["onerado", "desonerado"]:   # projetos: sem regime
                dados.setdefault(r, {}).setdefault(tipo, {}).update(ok)
                if civil:
                    dados.setdefault("_arquivos", {}).setdefault(r, {})[tipo] = rel
                if tipo == "servico" and (meta["bdi"] or civil and meta["bdi"] is not None):
                    dados.setdefault("_bdi", {})[r] = meta["bdi"]
    return dict(dados, _alertas=alertas, _falhas=falhas)


def _ler_edicao(fonte, base, rel, mes):
    """Lê a edição (base/rel) da fonte: {regime: {tipo: {código: [preço, descrição, unidade]}}, "_alertas": [...],
    "_falhas": [...]} (_falhas: arquivo que não converteu ou não pôde ser lido; garantir não grava). O regime e o mês
    valem pela pasta; mês diferente no arquivo vira alerta."""
    pasta, base = Path(base) / rel, Path(base)
    if fonte == "SINAPI":
        return _ler_sinapi(pasta, base, mes)
    if fonte == "SINAPI_CIVIL":
        entradas = _entradas_civis(pasta, base)
        dados = _ler_sinapi(pasta, base, mes, civil=True)
        if entradas != _entradas_civis(pasta, base):
            dados["_falhas"].append(f"{rel}: os arquivos mudaram durante a indexação")
        return dict(dados, _entradas=entradas, _descricoes_integrais=True, _mes=mes,
                    _versao_validacao_civil=_VERSAO_VALIDACAO_CIVIL)
    if fonte == "SICRO":
        return _ler_sicro(pasta, base)
    if fonte == "ORSE":
        entradas = entradas_orse(mes, (base,))
        dados = _ler_orse(pasta, base, mes, entradas)
        if entradas != entradas_orse(mes, (base,)):
            dados["_falhas"].append(f"{rel}: os arquivos mudaram durante a indexação")
        return dados
    civil = fonte == "GOINFRA_CIVIS"
    entradas = _entradas_civis(pasta, base) if civil else None
    dados = _ler_goinfra(pasta, base, civil, mes)
    if civil:
        dados["_entradas"] = entradas
        dados["_descricoes_integrais"] = True
        dados["_versao_validacao_civil"] = _VERSAO_VALIDACAO_CIVIL
        if entradas != _entradas_civis(pasta, base):
            dados["_falhas"].append(f"{rel}: os arquivos mudaram durante a indexação")
    return dados


if __name__ == "__main__" and sys.argv[1:2] == ["--ler"]:
    _f, _base, _rel, _mes, _saida, _indice = sys.argv[2:8]
    T.INDICE = Path(_indice)
    _dados = T.indice(_f, _mes)
    if _f == "ORSE" and (not (_dados or {}).get("_regime_confirmado")
                         or _dados["_entradas"] != entradas_orse(_mes, (Path(_base),))):
        _dados = None
    if _f in ("GOINFRA_CIVIS", "SINAPI_CIVIL") and _dados:
        if not _cache_civil_atual(_dados, _entradas_civis(Path(_base) / _rel, Path(_base))):
            _dados = None
    if not _dados:
        _dados = _ler_edicao(_f, _base, _rel, _mes)
        _tem_dados = any(v for k, v in _dados.items() if not k.startswith("_"))
        if _f == "ORSE":
            _tem_dados = bool(_dados["_publicado"]["composicao"])
        if not _dados.get("_falhas") and _tem_dados:
            _dados.setdefault("_origem", _rel)
            _dados.pop("_falhas", None)
            T._gravar_indice(_f, _mes, _dados)
    # 2026-12-05.9 (dono): publica inteiro o resultado do subprocesso.
    gravar_atomico(Path(_saida), json.dumps(_dados, ensure_ascii=False))
