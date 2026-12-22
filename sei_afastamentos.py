#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Férias, licenças e afastamentos dos servidores, achados nos processos de pessoal da caixa (por regras, sem IA).

Reconhece o processo pelo tipo e pela especificação do SEI ("Férias-Servidores", "Requerimento — Licença
Paternidade…"), tira o servidor e o período (de dd/mm/aaaa a dd/mm/aaaa, N dias a partir de…) primeiro do
resumo da análise e depois dos documentos, do mais novo para o mais antigo. Licenciamento ambiental, licença
de software e a escala coletiva de férias ficam de fora.

O período pode ser corrigido à mão (/afastamento no robô): a correção fica em estado/_afastamentos.json e
vale mais que a leitura automática.

Uso:  python sei_afastamentos.py          → lista o que achou (em curso, próximos, sem data)
"""
import fcntl
import json
import re
import os
import sys
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"
import sei_resumo as R  # noqa: E402
import sei_unidades  # noqa: E402

ARQ = BASE / "estado" / "_afastamentos.json"
PROXIMOS_DIAS = 30              # "próximos": começam em até N dias
ENCERRADOS_DIAS = 7             # "voltaram": terminaram há até N dias
MAX_DIAS_PERIODO = 180          # período maior que isto não é férias/licença (é aquisitivo, vigência etc.)

PESSOAL = re.compile(r"f[ée]rias|licen[çc]a[\s-]*(pr[êe]mio|paternidade|maternidade|gestante|m[ée]dica|para\s+trat|"
                     r"por\s+motivo|sa[úu]de|ado[çc][ãa]o|luto|nojo|gala|casamento|capacita|interesse|sem\s+venc)|"
                     r"afastamento|abono|atestado|recesso|folga\s+compens", re.I)
NAO_PESSOAL = re.compile(r"ambiental|licenciamento|instala[çc][ãa]o|pr[ée]via|opera[çc][ãa]o|supress|software|"
                         r"autocad|\baec\b|programa[çc][ãa]o\s+de\s+f[ée]rias|escala|circular|horas?\s+extra", re.I)
COLETIVO = re.compile(r"circular|escala|programa[çc][ãa]o\s+de\s+f[ée]rias|todas\s+as\s+unidades", re.I)
DOC_HISTORICO = re.compile(r"ficha|hist[óo]rico|certid|pessoa_f[íi]sica|identidade|comprovante", re.I)
TIPOS_GENERICOS = re.compile(r"^(requerimento|solicita|comunica|memorando|of[íi]cio|documentos?)", re.I)

GENERO = [(r"f[ée]rias", "Férias"), (r"paternidade", "Licença-paternidade"), (r"maternidade|gestante", "Licença-maternidade"),
          (r"m[ée]dica|sa[úu]de|para\s+trat|atestado", "Licença médica"), (r"pr[êe]mio", "Licença-prêmio"),
          (r"ado[çc][ãa]o", "Licença-adoção"), (r"luto|nojo", "Licença por luto"), (r"gala|casamento", "Licença-gala"),
          (r"capacita", "Licença para capacitação"), (r"afastamento", "Afastamento"), (r"abono", "Abono"),
          (r"recesso|folga", "Folga/recesso"), (r"licen[çc]a", "Licença")]

DATA = r"(\d{1,2}/\d{1,2}/\d{4})"
INTERVALO = re.compile(rf"{DATA}\s*(?:a|at[ée]|à|ao|-|–)\s*{DATA}", re.I)
A_PARTIR = re.compile(rf"(\d{{1,3}})\s*\(?[\wç ]*\)?\s*dias[^.;]{{0,40}}?a\s+(?:partir|contar)\s+d[eo]\s+{DATA}", re.I)
NAO_E_GOZO = re.compile(r"aquisitiv|j[áa]\s+(?:foi\s+|fora\s+)?gozad|gozad[oa]s?\s+anteriormente|inicial|previst|estava|"
                        r"anterior|exerc[íi]cio|vig[êe]ncia|validade|refer[êe]ncia", re.I)
NOME = r"([A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]+(?:\s+(?:d[aeo]s?\s+|e\s+)?[A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]+){1,6})"
NOME_EU = re.compile(rf"\bEu,?\s+{NOME}", re.I)
NOME_SERVIDOR = re.compile(rf"\bservidora?\s+(?:p[úu]blic[oa]\s+(?:municipal\s+)?)?{NOME}")
DEFERIDO = re.compile(r"\bdefiro\b|\bdeferid[oa]|\bconcedo\b|\bconcede\b|\bconcedid[oa]|\bautorizo\b|\bhomologo\b", re.I)
ANUENCIA = re.compile(r"anu[êe]ncia|de acordo|ci[êe]ncia e", re.I)


# ------------------------------------------------------------ leitura
def _data(txt):
    try:
        return datetime.strptime(txt, "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def _clausula(texto, pos):
    """O trecho antes da data, até a pontuação anterior: "(aquisitivo …): 10 dias de" só olha "10 dias de".
    A vírgula também separa: em "período aquisitivo de 01/04/2008 a 31/03/2013, para gozo de 04/01/2027 a …"
    o segundo período é o de gozo (21/10/2026)."""
    antes = texto[max(0, pos - 90):pos]
    corte = max(antes.rfind(c) for c in "):;.,\n")
    return antes[corte + 1:]


MESES = {m: i for i, m in enumerate(("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                                      "setembro", "outubro", "novembro", "dezembro"), 1)}
DATA_EXTENSO = re.compile(r"\b(\d{1,2})º?\s+de\s+(janeiro|fevereiro|mar[çc]o|abril|maio|junho|julho|agosto|setembro|"
                          r"outubro|novembro|dezembro)\s+de\s+(\d{4})\b", re.I)


def datas_numericas(texto):
    """'04 de janeiro de 2027' → '04/01/2027' (requerimentos costumam trazer o período por extenso)."""
    return DATA_EXTENSO.sub(lambda m: f"{int(m[1]):02d}/{MESES[m[2].lower().replace('marco', 'março')]:02d}/{m[3]}",
                            texto or "")


def periodos_do_texto(texto):
    """Períodos de gozo citados no texto, sem os aquisitivos, os já gozados e os da programação anterior."""
    texto = datas_numericas(texto)
    achados = []
    for m in INTERVALO.finditer(texto or ""):
        ini, fim = _data(m[1]), _data(m[2])
        antes = _clausula(texto, m.start())
        if ini and fim and 0 <= (fim - ini).days <= MAX_DIAS_PERIODO and not NAO_E_GOZO.search(antes):
            achados.append((ini, fim))
    for m in A_PARTIR.finditer(texto or ""):
        ini, n = _data(m[2]), int(m[1])
        antes = _clausula(texto, m.start())
        if ini and 0 < n <= MAX_DIAS_PERIODO and not NAO_E_GOZO.search(antes):
            achados.append((ini, ini + timedelta(days=n - 1)))
    vistos, final = set(), []
    for p in achados:
        if p not in vistos:
            vistos.add(p)
            final.append(p)
    return final


def eh_pessoal(reg, a):
    tipo, esp = reg.get("tipo", "") or "", reg.get("especificacao", "") or ""
    pedido = str(a.get("pedido", ""))[:400]
    if NAO_PESSOAL.search(f"{tipo} {esp}") or COLETIVO.search(pedido[:200]):
        return False
    if PESSOAL.search(f"{tipo} {esp}"):
        return True
    return bool(TIPOS_GENERICOS.search(tipo) and PESSOAL.search(pedido) and re.search(r"servidor", pedido, re.I)
                and not NAO_PESSOAL.search(pedido))


def genero(texto):
    return next((rot for pad, rot in GENERO if re.search(pad, texto or "", re.I)), "Afastamento")


def textos_dos_documentos(pasta):
    """Texto de cada documento da pasta, do mais novo (número de ordem maior) para o mais antigo."""
    docs = sorted((pasta / "documentos").glob("[0-9][0-9][0-9]_*.txt"), reverse=True) if pasta else []
    for arq in docs:
        try:
            yield arq.name, arq.read_text(encoding="utf-8", errors="replace")[:20000]
        except OSError:
            continue


def servidor_de(reg, a, docs):
    esp = reg.get("especificacao", "") or ""
    m = re.search(rf"[-–]\s*{NOME}\s*(?:,|$|/|\s+matr)", esp)
    if m:
        return m[1]
    m = NOME_SERVIDOR.search(str(a.get("pedido", "")))
    if m:
        return m[1]
    for _, txt in docs:
        m = NOME_EU.search(txt)
        if m:
            return m[1]
    return ""


def ler_processo(pasta):
    reg = R.ler_json(pasta / "dados.json")
    a, _ = R.analise_de(pasta, reg)
    if not eh_pessoal(reg, a):
        return None
    docs = list(textos_dos_documentos(pasta))
    resumo = f"{a.get('pedido', '')} {a.get('provavel_resposta', '')}"
    periodos, fonte = periodos_do_texto(resumo), "resumo da análise"
    if not periodos:
        for nome, txt in docs:
            if DOC_HISTORICO.search(nome):          # ficha funcional, histórico de férias: períodos passados
                continue
            periodos = periodos_do_texto(txt)
            if periodos:
                fonte = re.sub(r"^\d{3}_|_\d+\.txt$|\.txt$", "", nome).replace("_", " ")
                break
    autuacao = min((R.data_flex(x.get("data")) for x in reg.get("andamentos", []) if R.data_flex(x.get("data"))),
                   default=None)
    if autuacao:                                     # período que acabou antes de o processo existir é histórico
        periodos = [(i, f) for i, f in periodos if f >= autuacao.date() - timedelta(days=30)]
    tudo = " ".join(t for n, t in docs if not DOC_HISTORICO.search(n))
    status = "deferido" if DEFERIDO.search(tudo) else ("com anuência da chefia" if ANUENCIA.search(tudo) else "solicitado")
    return {"numero": reg.get("numero", ""), "servidor": servidor_de(reg, a, docs),
            "tipo": genero(f"{reg.get('tipo', '')} {reg.get('especificacao', '')} {a.get('pedido', '')}"),
            "periodos": [[i.isoformat(), f.isoformat()] for i, f in periodos], "fonte": fonte if periodos else "",
            "status": status, "na_caixa": bool(reg.get("em_caixa", True)),
            "assunto": reg.get("especificacao") or reg.get("tipo", "")}


# ------------------------------------------------------------ estado
@contextmanager
def _trava_estado():
    ARQ.parent.mkdir(parents=True, exist_ok=True)
    with ARQ.with_suffix(".lock").open("a") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX)
        yield


def ler_estado():
    # 2026-12-22 (auditoria): só arquivo inexistente começa vazio; erro de leitura impede regravação.
    d = R.ler_json_objeto(ARQ, opcional=True)
    d.setdefault("processos", {})
    d.setdefault("avisos", [])
    return d


def gravar_estado(d):
    ARQ.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARQ.with_name(f"{ARQ.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ARQ)


def atualizar():
    """Relê os processos de pessoal (inclusive os que já saíram da caixa) e grava o estado.
    Devolve a lista de registros, com a correção manual aplicada."""
    with _trava_estado():
        d = ler_estado()
        unidade = sei_unidades.ativa()
        antigos, d["processos"] = d["processos"], {}
        vistos = set()
        for pasta in R.pastas_da_caixa(incluir_saidos=True):
            try:
                r = ler_processo(pasta)
            except Exception as e:
                print(f"(afastamentos {pasta.name}: {e})", file=sys.stderr)
                continue
            if not r or not r["numero"] or r["numero"] in vistos:
                continue
            vistos.add(r["numero"])
            antigo = antigos.get(r["numero"], {})
            r["unidades"] = sorted(set(antigo.get("unidades", ())) | {unidade})
            r["manual"] = antigo.get("manual") or {}
            r["achado_em"] = antigo.get("achado_em") or date.today().isoformat()
            d["processos"][r["numero"]] = r
        for n, a in antigos.items():
            if n in vistos:
                continue
            donas = a.get("unidades")
            if donas is None:
                # Registros antigos não traziam a unidade. Usa a presença do processo no estado de cada caixa.
                digitos = R.so_digitos(n)
                donas = [s for s in sei_unidades.perfis()
                         if any(R.so_digitos(p.stem) == digitos
                                for p in (sei_unidades.raiz(s) / "estado").glob("[0-9]*.json"))]
                donas = donas or [sei_unidades.PADRAO]
            outras = sorted(set(donas) - {unidade})
            if outras or a.get("manual"):
                d["processos"][n] = {**a, "unidades": outras}
        gravar_estado(d)
        return [efetivo(r) for n, r in d["processos"].items()
                if n in vistos or (r.get("manual") and not r.get("unidades"))]


def efetivo(r):
    """Registro com a correção manual (servidor, tipo, períodos) por cima da leitura automática."""
    m = r.get("manual") or {}
    return {**r, **{k: v for k, v in m.items() if v}, "corrigido": bool(m)}


def registros(d=None):
    if not d:
        try:
            d = ler_estado()
        except (OSError, ValueError) as erro:      # relatório e painel saem sem os afastamentos; gravar continua recusado
            print(f"(afastamentos: {erro})", file=sys.stderr)
            return []
    return [efetivo(r) for r in d["processos"].values()]


def definir_manual(numero, periodos=None, servidor="", tipo=""):
    """Correção do administrador. periodos: [(date, date)]; lista vazia apaga a correção dos períodos."""
    with _trava_estado():
        d = ler_estado()
        num = next((n for n in d["processos"] if R.so_digitos(n) == R.so_digitos(numero)), None)
        if not num:
            return False
        m = d["processos"][num].setdefault("manual", {})
        if periodos is not None:
            m["periodos"] = [[i.isoformat(), f.isoformat()] for i, f in periodos]
        if servidor:
            m["servidor"] = servidor
        if tipo:
            m["tipo"] = tipo
        gravar_estado(d)
        return num


# ------------------------------------------------------------ consulta
def periodos(regs=None):
    """Um item por período: {numero, servidor, tipo, ini, fim, status, ...}, em ordem de início."""
    itens = []
    for r in regs if regs is not None else registros():
        for i, f in r.get("periodos") or []:
            itens.append({**r, "ini": date.fromisoformat(i), "fim": date.fromisoformat(f)})
    return sorted(itens, key=lambda x: (x["ini"], x["servidor"]))


def situacao(hoje=None, regs=None):
    """{"em_curso", "proximos", "voltaram", "sem_data"} para o cartão inicial e os avisos."""
    hoje = hoje or date.today()
    regs = regs if regs is not None else registros()
    ps = periodos(regs)
    return {"em_curso": [p for p in ps if p["ini"] <= hoje <= p["fim"]],
            "proximos": [p for p in ps if hoje < p["ini"] <= hoje + timedelta(days=PROXIMOS_DIAS)],
            "voltaram": [p for p in ps if hoje - timedelta(days=ENCERRADOS_DIAS) <= p["fim"] < hoje],
            "sem_data": [r for r in regs if not r.get("periodos") and r.get("na_caixa")]}


def no_intervalo(ini, fim, regs=None):
    """Períodos que tocam [ini, fim] (para o relatório semanal)."""
    return [p for p in periodos(regs) if p["ini"] <= fim and p["fim"] >= ini]


def dias_uteis(ini, fim):
    import sei_relatorio                             # import local: sei_relatorio puxa sei_resumo como este módulo
    return sum(1 for k in range((fim - ini).days + 1) if sei_relatorio.dia_util(ini + timedelta(days=k)))


def retorno(p):
    """Primeiro dia útil (sem feriado) depois do fim do período."""
    import sei_relatorio
    return sei_relatorio.proximo_dia_util(p["fim"] + timedelta(days=1))


def nome_de(r):
    nome = r.get("servidor") or ""
    if nome.isupper():                               # "MARCUS MIRANDA MAGALHÃES" (requerimento em maiúsculas)
        nome = " ".join(p if p.lower() in ("de", "da", "do", "dos", "das", "e") else p.capitalize()
                        for p in nome.lower().split())
    return R.nome_curto(nome) or "servidor não identificado"


def rotulo(p, com_status=False):
    nome = nome_de(p)
    txt = f"📅 {nome} · {p['tipo'].lower()} de {p['ini']:%d/%m} a {p['fim']:%d/%m}"
    if com_status and p.get("status") != "deferido":
        txt += f" ({p['status']})"
    return txt


def avisos_pendentes(hoje=None, regs=None):
    """Avisos ainda não dados ao administrador: [(chave, texto, numero)]. Só enquanto o servidor está em gozo:
    início no dia em que começa (ou na primeira conferência dentro do período, se o robô estava fora) e término
    no último dia. Afastamento futuro, já encerrado ou sem período não gera aviso."""
    hoje = hoje or date.today()
    d = ler_estado()
    regs = regs if regs is not None else registros(d)
    feitos = set(d["avisos"])
    saida = []
    for p in periodos(regs):
        base = f"{p['numero']}:{p['ini'].isoformat()}"
        if p["ini"] <= hoje <= p["fim"] and f"ini:{base}" not in feitos:
            txt = (f"começa hoje" if p["ini"] == hoje else f"começou em {p['ini']:%d/%m}") + \
                  f": {rotulo(p)} — {dias_uteis(p['ini'], p['fim'])} dias úteis, retorno em {retorno(p):%d/%m}"
            saida.append((f"ini:{base}", txt, p["numero"]))
        if p["fim"] == hoje and f"fim:{base}" not in feitos:
            saida.append((f"fim:{base}", f"termina hoje: {rotulo(p)} — retorno em {retorno(p):%d/%m}", p["numero"]))
    return saida


def marcar_avisados(chaves):
    with _trava_estado():
        d = ler_estado()
        d["avisos"] = (d["avisos"] + [c for c in chaves if c not in d["avisos"]])[-1000:]
        gravar_estado(d)


def main():
    regs = atualizar()
    s = situacao(regs=regs)
    print(f"{len(regs)} processos de pessoal")
    for r in sorted(regs, key=lambda x: x["numero"]):
        ps = ", ".join(f"{i}→{f}" for i, f in r.get("periodos") or []) or "sem período"
        print(f"  {r['numero']}  {r['tipo']:<22} {R.nome_curto(r['servidor']) or '?':<22} {ps}  [{r['status']}; {r['fonte']}]")
    for k in ("em_curso", "proximos", "voltaram"):
        print(k, [rotulo(p) for p in s[k]])
    for chave, txt, _ in avisos_pendentes(regs=regs):
        print("aviso:", chave, txt)


if __name__ == "__main__":
    main()
