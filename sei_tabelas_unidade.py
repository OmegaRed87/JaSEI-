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
import json
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import sei_tabelas as T
from sei_arquivo import gravar_atomico, rodar_em_grupo

TRAVA = Path("/tmp/claude-1000/sei-pesado.lock")
# fonte: (pasta dentro de "40_Tabelas Atuais", prefixo da pasta da edição AAAA_MM)
PASTAS = {"SINAPI": ("6-SINAPI", "SINAPI"), "SICRO": ("2-DNIT/DNIT_OBRA", "DNIT_OBRA"),
          "GOINFRA_INFRA": ("4-GOINFRA_INFRA", "GO_INF"), "GOINFRA_CIVIS": ("3-GOINFRA_CIVIL", "GO_CIV"),
          "GOINFRA_PROJETOS": ("5-GOINFRA_PROJETOS", "GOINFRA_PRJ")}
PLANILHA = (".xls", ".xlsx")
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


def garantir(fonte, mes):
    """Índice da fonte no mês ("AAAA-MM"). Se não existe, indexa a edição do mês da biblioteca do robô ou da pasta
    da unidade, grava com "_origem" e devolve. Sem a edição, sem item aproveitável ou com arquivo que não converteu
    ou não pôde ser lido → None, nada gravado (um índice parcial ficaria para sempre) e o motivo em MOTIVO."""
    if fonte not in PASTAS or not re.fullmatch(r"\d{4}-\d\d", str(mes or "")):
        return None
    d = T.indice(fonte, mes)
    if d:
        return d
    sub, prefixo = PASTAS[fonte]
    motivo = f"As pastas de tabelas não têm a edição {mes[5:]}/{mes[:4]}"
    for base in (T.BIBLIOTECA, T.PASTA_UNIDADE):
        pasta = _achar_em(base, f"{sub}/{prefixo}_{mes.replace('-', '_')}")
        if not pasta or not pasta.is_dir():
            continue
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
    MOTIVO[(fonte, mes)] = motivo
    return None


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
    copias, saida = {}, {}
    for i, a in enumerate(arqs):
        if a.suffix.lower() == ".xlsx":
            saida[a] = a
            continue
        copias[a] = Path(tmp) / f"{i}_{a.stem}.xls"
        shutil.copyfile(a, copias[a])
    if copias:
        try:
            rodar_em_grupo(["soffice", f"-env:UserInstallation=file://{tmp}/perfil", "--headless", "--convert-to",
                            "xlsx", "--outdir", str(tmp), *map(str, copias.values())], capture_output=True,
                           timeout=3600)
        except (OSError, subprocess.TimeoutExpired):
            pass                                                # sai como "não converteu"
    for a, c in copias.items():
        saida[a] = c.with_suffix(".xlsx") if c.with_suffix(".xlsx").exists() else None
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


def _ler_tabela(xlsx, rel, rotulos):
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
            itens[cod] = [preco, str(g("descricao") or "").strip()[:160], str(g("unidade") or "").strip()]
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


def _ler_sinapi(pasta, base, mes):
    ref = [a for d in (pasta, pasta / "Arquivos") if d.is_dir() for a in sorted(d.iterdir())
           if _planilha(a) and T._sem_acento(a.stem).startswith("sinapi_referencia")]
    if ref:                                                   # formato novo (2025_02 em diante)
        indice, tmp = T.INDICE, tempfile.mkdtemp()
        try:
            T.INDICE = Path(tmp)                              # indexar_sinapi grava: aqui só se aproveita a leitura
            return dict(json.loads(Path(T.indexar_sinapi(ref[0], "x")).read_text(encoding="utf-8")), _alertas=[])
        except Exception:
            return {"_alertas": [], "_falhas": [f"{ref[0].relative_to(base).as_posix()}: o arquivo não pôde ser lido"]}
        finally:
            T.INDICE = indice
            shutil.rmtree(tmp, ignore_errors=True)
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
                itens, al, topo = _ler_tabela(xlsx[a], rel, SINAPI_SINTETICO if sint else SINAPI_INSUMO)
            except Exception:
                falhas.append(f"{rel}: o arquivo não pôde ser lido")
                continue
            m = re.search(r"(?:DATA DE PRECO|MES DE COLETA)\s*:\s*(\d\d)/(\d{4})", " ".join(topo))
            alertas += al + _mes_diferente(rel, m and f"{m[2]}-{m[1]}", mes)
            regime, pct = _encargos(topo)
            if not sint:
                insumos.append((rel, itens, regime, pct))
                continue
            if not regime:
                alertas.append(f"{rel}: o cabeçalho não diz se os encargos são desonerados; arquivo ignorado")
                continue
            if _regime_pasta(rel) and _regime_pasta(rel) != regime:
                alertas.append(f"{rel}: a pasta indica {_regime_pasta(rel)}, mas o cabeçalho declara encargos "
                               f"{regime}s; indexado como {regime}")
            horista.setdefault(pct, set()).add(regime)
            _guardar(dados, de, regime, "composicao", itens, rel, alertas)
    for rel, itens, regime, pct in insumos:     # vale o regime declarado; o % horista só se o cabeçalho é mudo (2021)
        reg = horista.get(pct, set())
        reg = regime or (next(iter(reg)) if len(reg) == 1 else None)
        if not reg:
            alertas.append(f"{rel}: encargos de {pct}% não batem com nenhum sintético da edição; arquivo ignorado")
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
                meta, itens = T.ler_goinfra(xlsx[a])
                # ler_goinfra descarta em silêncio o preço que não é número: segunda passada só para o alerta
                # shortcut: se o cabeçalho não casar com GOINFRA_ROTULOS, o negativo sai do índice sem alerta
                alertas += _ler_tabela(xlsx[a], rel, GOINFRA_ROTULOS)[1][:1] if itens else []
            except Exception:
                falhas.append(f"{rel}: o arquivo não pôde ser lido")
                continue
            alertas = [x for x in alertas if not x.startswith(f"{rel}: cabeçalho")]
            regime = _regime_pasta(rel)                       # as cópias regravadas perdem regime e data no título
            if regime and meta["regime"] and meta["regime"] != regime:
                alertas.append(f"{rel}: o título diz {meta['regime']}, a pasta diz {regime}; vale a pasta")
            alertas += _mes_diferente(rel, meta["mes"], mes)
            ok = {}
            for cod, v in itens.items():
                cod = _codigo(cod)
                if v[0] >= 0:
                    ok[cod.zfill(6) if civil and tipo == "servico" and cod.isdigit() else cod] = v
            if not ok:
                alertas.append(f"{rel}: nenhum item com preço lido")
            regime = regime or meta["regime"]
            for r in [regime] if regime else ["onerado", "desonerado"]:   # projetos: sem regime
                dados.setdefault(r, {}).setdefault(tipo, {}).update(ok)
                if tipo == "servico" and meta["bdi"]:
                    dados.setdefault("_bdi", {})[r] = meta["bdi"]
    return dict(dados, _alertas=alertas, _falhas=falhas)


def _ler_edicao(fonte, base, rel, mes):
    """Lê a edição (base/rel) da fonte: {regime: {tipo: {código: [preço, descrição, unidade]}}, "_alertas": [...],
    "_falhas": [...]} (_falhas: arquivo que não converteu ou não pôde ser lido; garantir não grava). O regime e o mês
    valem pela pasta; mês diferente no arquivo vira alerta."""
    pasta, base = Path(base) / rel, Path(base)
    if fonte == "SINAPI":
        return _ler_sinapi(pasta, base, mes)
    if fonte == "SICRO":
        return _ler_sicro(pasta, base)
    return _ler_goinfra(pasta, base, fonte == "GOINFRA_CIVIS", mes)


if __name__ == "__main__" and sys.argv[1:2] == ["--ler"]:
    _f, _base, _rel, _mes, _saida, _indice = sys.argv[2:8]
    T.INDICE = Path(_indice)
    _dados = T.indice(_f, _mes)
    if not _dados:
        _dados = _ler_edicao(_f, _base, _rel, _mes)
        if not _dados.get("_falhas") and any(v for k, v in _dados.items() if not k.startswith("_")):
            _dados["_origem"] = _rel
            _dados.pop("_falhas", None)
            T._gravar_indice(_f, _mes, _dados)
    # 2026-12-05.9 (dono): publica inteiro o resultado do subprocesso.
    gravar_atomico(Path(_saida), json.dumps(_dados, ensure_ascii=False))
