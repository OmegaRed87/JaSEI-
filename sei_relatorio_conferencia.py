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
import re
import sys
from datetime import datetime
from pathlib import Path

BASE = Path.home() / "sei_coleta"


def pasta_saida():
    return sei_unidades.raiz() / "relatorios" / "conferencia"
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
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
_CACHE = {}


def dispositivos(citacao):
    """'Diretrizes de Microdrenagem (2010), item 4.9, V ; Lei 9.511/2014, art. 15, II' →
    [{norma (nome completo), referencia, texto, arquivo, achado}] — texto tirado dos arquivos de normas/."""
    citacao = str(citacao or "").strip()
    if citacao in _CACHE:
        return _CACHE[citacao]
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
    _CACHE[citacao] = saida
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
def pranchas_faltando(pasta, a=None):
    """2026-11-13: confere se a análise registrou uma linha por prancha (.claude/regras/pranchas.md). Para cada desenho
    do processo, o esperado é o número de folhas (páginas com imagem do PDF; folhas com imagem do DWG) e o achado são
    as linhas de "pranchas" que citam o número SEI dele. PDF e DWG de mesmo nome são o mesmo jogo de pranchas (vale o
    maior). Devolve [{"desenho", "esperado", "achado"}] só dos que ficaram incompletos."""
    pasta = Path(pasta)
    a = a if a is not None else R.ler_json(pasta / "analise.json")
    linhas = [str(p.get("documento") or "") for p in a.get("pranchas") or (a.get("conferencia_tecnica") or {}).get("pranchas")
              or [] if isinstance(p, dict)]
    grupos = {}
    for d in R.ler_json(pasta / "dados.json").get("documentos") or []:
        if not d.get("desenho"):
            continue
        nome = str(d.get("nome") or "")
        num = re.search(r"\((\d{6,})\)", nome)
        if d.get("formato") in ("dwg", "dxf"):
            txt = pasta / "documentos" / f"{int(d.get('ordem') or 0):03d}_dwg.txt"
            if not txt.exists():
                continue                                 # DWG não lido: a falta já aparece em _cad.txt
            legenda = next((l for l in txt.read_text(encoding="utf-8", errors="ignore").splitlines()[:4]
                            if l.startswith("Imagens:")), "")
            folhas = len(re.findall(r"folha[^;]*? inteira", legenda)) or 1
        else:
            folhas = sum(1 for x in d.get("imagens") or [] if re.search(r"_img_p\d+\.png$", x))
        if not folhas:
            continue
        g = grupos.setdefault(re.sub(r"\s*\(\d+\)\s*$", "", nome).strip().lower(), {"desenho": nome, "esperado": 0, "nums": []})
        g["esperado"] = max(g["esperado"], folhas)
        if num:
            g["nums"].append(num.group(1))
    falta = []
    for g in grupos.values():
        achado = sum(1 for l in linhas if any(n in l for n in g["nums"]))
        if achado < g["esperado"]:
            falta.append({"desenho": re.sub(r"\s*\(\d+\)\s*$", "", g["desenho"]) + " (" + ", ".join(g["nums"]) + ")",
                          "esperado": g["esperado"], "achado": achado})
    return falta


def lacunas(pasta, a=None):
    """2026-11-13: o que a análise aprofundada de projeto deixou incompleto ou incoerente, em frases para o servidor:
    prancha sem linha de conferência, dados de cálculo não gravados (sem eles o robô não refaz as contas) e número
    de itens "não conferem" da sugestão de resposta diferente do da conferência técnica."""
    pasta = Path(pasta)
    a = a if a is not None else R.ler_json(pasta / "analise.json")
    ct = a.get("conferencia_tecnica")
    avisos = [f"Pranchas sem registro de conferência — {f['desenho']}: {f['achado']} de {f['esperado']}"
              for f in pranchas_faltando(pasta, a)]
    if isinstance(ct, dict):
        if not (pasta / "calculos_entrada.json").exists():
            avisos.append("A análise não gravou os dados de cálculo: as contas não foram refeitas pelo robô. "
                          "Use 🧮 Conferir cálculos no cartão do processo")
        nc = sum(1 for chave, _, _ in EIXOS for x in ct.get(chave) or [] if isinstance(x, dict) and situacao(x)[0] == "nc")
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
        raise ValueError("a análise não tem conferência técnica (faça a análise aprofundada do processo)")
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
    return sit[2] + r"\ " + sit[1]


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
                                  + (rf" \newline{{\scriptsize\color{{neutro}} {esc(disp['arquivo'])}}}" if disp.get("arquivo") else "") + r" \\")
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
        add(rf"O Já SEI! refaz as contas do projeto (drenagem, pavimentação e terraplenagem) com os dados que a análise extraiu do processo (sei\_calculos): "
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
    add(r"\notarodape{Rascunho para conferência do servidor. Texto dos dispositivos copiado dos arquivos de normas/ do "
        r"Já SEI!; valores do projeto lidos dos documentos do processo pela análise aprofundada.}")

    reg = d["reg"]
    sub = " · ".join(x for x in (esc(R.curto(reg.get("especificacao") or reg.get("tipo", ""), 110)),
                                 esc(f"análise aprofundada de {a.get('analisado_em', '')}") if a.get("analisado_em") else "",
                                 esc(a.get("modelo", ""))) if x)
    return S.documento_latex("Conferência técnica do projeto", esc(d["numero"]), sub, "\n".join(c), d["gerado"])


def gerar(numero, so_tex=False):
    """Devolve (caminho do PDF, erro, resumo {itens, nc, at, nv, ok, robo})."""
    d = dados(numero)
    tex = gerar_tex(d)
    pasta_saida().mkdir(parents=True, exist_ok=True)
    nome = f"conferencia_{R.so_digitos(d['numero'])}"
    (pasta_saida() / f"{nome}.tex").write_text(tex, encoding="utf-8")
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
