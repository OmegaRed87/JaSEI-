#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_planilha.py - Monta a planilha da caixa do SEI (sem IA, sem custo).

Abas:
  Painel             quantos processos estão na unidade, faixas de dias, prioridades e
                     os processos mais problemáticos
  Judiciais          processos judiciais, do Ministério Público e de defesa judicial
  Servidores         carga e último andamento de cada responsável
  Caixa              um processo por linha (dados do SEI + análise do Claude Code)
  Saíram da unidade  processos enviados, concluídos ou sobrestados desde a última coleta,
                     com quem fez e quando
  Leia-me            como cada coluna é calculada

Fontes: dados.json e estado/ (sei_caixa.py) e analise.json (Claude Code, /analisar-caixa).

Uso:
  python sei_planilha.py              a caixa de agora: a coleta mais recente de CADA processo
                                      (uma varredura de um processo só não esconde os outros)
  python sei_planilha.py AAAA-MM-DD   só os processos coletados naquele dia (histórico)
Saída: ~/sei_coleta/caixa/<dia mais recente>/Caixa <SIGLA> <DD-MM-AA da geração>.xlsx
Grava também _sem_analise.txt (processos na caixa ainda sem análise, do mais antigo na
unidade para o mais novo), usado por /analisar pendentes.
"""
from sei_arquivo import caminho_atomico, gravar_atomico
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from textwrap import wrap

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.formatting.rule import CellIsRule, DataBarRule, FormulaRule
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
import sei_unidades
from sei_resumo import (
    _parse_data_ext, curto, data_flex, estado_do_processo, eh_judicial, ler_json, listagem_mais_nova,
    nome_curto, somente_registros_distribuicao, tem_analise,
)
from sei_visibilidade import CAMPO_SERVIDORES_DONO, limpar_dados

BASE = Path.home() / "sei_coleta"
DIAS_NOVO = 7      # autuado há até N dias  -> "Novo"
DIAS_RECEM = 3     # chegou à unidade há até N dias -> "Recém-chegado"
DATA_REFERENCIA = "Painel!$B$2"
FORMATO_DATA = "dd/mm/yyyy"

VISIVEIS = [
    ("Processo", 23), ("Servidor responsável", 30), ("Pedido (em poucas palavras)", 43),
    ("Prioridade", 12), ("Prazo", 13), ("Dias na unidade", 13), ("Último andamento", 14),
    ("Competência", 13), ("Classificação", 26), ("Marcador", 22), ("Origem", 18),
]
COLUNAS = VISIVEIS + [
    ("Origem completa", 26), ("Situação", 21), ("Andamento", 38),
    ("Autuação", 13), ("Dias de tramitação", 15), ("Chegada na unidade", 16),
    ("Enviado por (unidade)", 26), ("Enviado por (usuário)", 26), ("Atribuído por", 24),
    ("Atribuído desde", 15), ("Dias atribuído", 13), ("Histórico de atribuição", 40),
    ("Pedido", 50), ("Sugestão de resposta", 50), ("Fundamentação", 50),
    ("Parecer de competência", 50), ("Competência da GEREST", 30), ("Pendências", 45),
    ("Confiança", 16), ("Documentos", 45), ("Observações", 45), ("Palavras-chave", 45),
    ("Situação na GEREST", 45),
]
FORMULAS_DA_LINHA = {i for i, (nome, _) in enumerate(COLUNAS, 1)
                     if nome in ("Situação", "Dias de tramitação", "Dias na unidade", "Dias atribuído")}

FONTE = Font(name="Calibri", size=10, color="1F2937")
NEGRITO = Font(name="Calibri", size=10, bold=True)
CAB = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
FUNDO_CAB = PatternFill("solid", start_color="1F4E78")
FUNDO_SECAO = PatternFill("solid", start_color="DDEBF7")
BORDA = Border(bottom=Side(style="thin", color="D9D9D9"), right=Side(style="hair", color="E7E6E6"))
TOPO = Alignment(wrap_text=True, vertical="top")
ALTURA_LINHA = 28               # linhas com altura fixa: a planilha fica legível; o texto inteiro aparece ao clicar
# cores (fundo, fonte) por prioridade e destaques
COR_PRIORIDADE = {"alta": ("FDE8E8", "9B1C1C"), "média": ("FEF3C7", "92400E")}
COR_FORA = "FCE4D6"             # processo fora da competência da GEREST
COR_ZEBRA = "F5F7FA"


def data(texto, formato):
    try:
        return datetime.strptime(texto, formato) if texto else None
    except ValueError:
        return None


def texto(v):
    if isinstance(v, list):
        return "\n".join(f"• {x}" for x in v)
    return "" if v is None else str(v)


def _ler_analise(arq):
    analise = json.loads(arq.read_text(encoding="utf-8"))
    analise.pop(CAMPO_SERVIDORES_DONO, None)
    return analise


def analise_de(pasta_proc, dia, novidade):
    arq = pasta_proc / "analise.json"
    if arq.exists():
        try:
            atual = _ler_analise(arq)
            if not somente_registros_distribuicao(atual):
                return atual, ""
        except Exception:                          # arquivo truncado/ilegível = sem análise (como sei_resumo.ler_json)
            return {}, "sem análise"
    anterior_arq = pasta_proc / "analise_anterior.json"     # 10/12/2026: novidade ainda não incorporada (como sei_resumo)
    if anterior_arq.exists():
        try:
            antiga = _ler_analise(anterior_arq)
            if antiga and not somente_registros_distribuicao(antiga):
                return antiga, "análise anterior (há novidades a analisar)"
        except Exception:
            pass
    if novidade in ("sem mudança", "sem andamento"):
        for anterior in sorted((p for p in (sei_unidades.raiz() / "caixa").iterdir() if p.is_dir() and p.name < dia), reverse=True):
            arq = anterior / pasta_proc.name / "analise.json"
            if tem_analise(arq.parent):
                try:
                    antiga = _ler_analise(arq)
                    if not somente_registros_distribuicao(antiga):
                        return antiga, f"análise de {anterior.name}"
                except Exception:
                    continue
    return {}, "sem análise"


def estilizar_tabela(ws, ncol, nlin, cor_aba=None, *, linha_cab=1):
    """Cabeçalho alto e centralizado, linhas alternadas, zoom e cor da aba."""
    ws.row_dimensions[linha_cab].height = 30
    ws.sheet_view.zoomScale = 90
    ws.sheet_properties.tabColor = cor_aba
    for i in range(linha_cab + 1, nlin + 1):
        ws.row_dimensions[i].height = ALTURA_LINHA
        for c in ws[i][:ncol]:
            c.fill = PatternFill("solid", fgColor=COR_ZEBRA if i % 2 == 0 else "FFFFFF")


def cabecalho(ws, colunas, cor="1B365D", *, linha_cab=1):
    escrever(ws, linha_cab, [nome for nome, _ in colunas])
    for i, (_, largura) in enumerate(colunas, 1):
        c = ws.cell(linha_cab, i)
        c.font, c.fill = CAB, PatternFill("solid", fgColor=cor)
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.row_dimensions[linha_cab].height = 30


def agrupar(ws, inicio, fim):
    ws.sheet_properties.outlinePr.summaryRight = False
    # Abrange cada dimensão sem perder as larguras individuais.
    for i in range(inicio, fim + 1):
        dim = ws.column_dimensions[get_column_letter(i)]
        dim.hidden = True
        dim.outlineLevel = 1
    ws.column_dimensions[get_column_letter(inicio - 1)].collapsed = True


def destaque(fundo, fonte=None, **kwargs):
    return dict(fill=PatternFill("solid", fgColor=fundo),
                font=Font(color=fonte, **kwargs) if fonte else None)


def nome_planilha(unidade, dia):
    """11/12/2026 (dono): "Caixa GEREST 11-12-26.xlsx". dia vem como AAAA-MM-DD."""
    return f"Caixa {unidade} {datetime.strptime(dia, '%Y-%m-%d'):%d-%m-%y}.xlsx"


def localizar_planilha(pasta, unidade):
    """A mais nova da unidade; aceita os nomes antigos (planilha_caixa_<SIGLA>_AAAA-MM-DD e sem sigla)."""
    if pasta is None:
        return None
    def data_de(arq):
        m = re.search(r"(\d{2})-(\d{2})-(\d{2})\.xlsx$", arq.name)
        return f"20{m[3]}-{m[2]}-{m[1]}" if m and arq.name.startswith("Caixa ") else arq.stem[-10:]
    atuais = list(pasta.glob(f"Caixa {unidade} ??-??-??.xlsx")) + list(pasta.glob(f"planilha_caixa_{unidade}_????-??-??.xlsx"))
    antigas = sorted(pasta.glob("planilha_caixa_????-??-??.xlsx"))
    return max(atuais, key=data_de, default=None) or next(reversed(antigas), None)


ORDEM_PRIORIDADE = {"alta": 0, "média": 1, "media": 1, "baixa": 2}
# 10/12/2026 (dono): "Trabalhando agora" não mostra assunto de RH nem processo fora da matéria da unidade.
RH_OU_FORA = re.compile(r"f[ée]rias|licen[çc]a|progress[ãa]o|est[áa]gio probat|insalubr|carga hor[áa]ria|abono|"
                        r"aposentad|afastament|recursos humanos|\bpessoal\b|frequ[êe]ncia|gratifica|exonera|nomea[çc]|"
                        r"lota[çc][ãa]o|remo[çc][ãa]o de servidor|\bRH\b", re.I)


def ordem_prioridade(linha):
    palavras = str(linha.get("Prioridade") or "").split()
    return ORDEM_PRIORIDADE.get(palavras[0].lower() if palavras else "", 3)


def fora_do_trabalho(linha):
    if str(linha.get("Classificação") or "").startswith(("Não é competência", "Ciência")):
        return True
    alvo = " ".join(str(linha.get(c) or "") for c in ("Pedido (em poucas palavras)", "Marcador", "Classificação"))
    return bool(RH_OU_FORA.search(alvo))


def nome_servidor(matricula, nomes):
    nome = nomes.get(matricula)
    return f"{nome} ({matricula})" if nome and matricula else nome or matricula


def com_distribuicao(dados):
    """Responsável e marcador gravados pelo robô no SEI depois da coleta valem até a próxima coleta (10/12/2026)."""
    from sei_resumo import arquivo_distribuicao, ler_json
    numero, coletado = dados.get("numero"), dados.get("coletado_em") or ""
    registros = ler_json(arquivo_distribuicao(numero)) if numero else {}
    if not isinstance(registros, dict) or not registros:
        return dados
    novo = dict(dados)
    atrib, marc = registros.get("atribuicao_aplicada") or {}, registros.get("marcador_aplicado") or {}
    # 11/12/2026: gravação do robô conferida no SEI depois da coleta vale mesmo sobre valor antigo (troca autorizada).
    if atrib.get("valor") and atrib.get("em", "") >= coletado:
        novo["atribuido_a"] = atrib["valor"]
    if not novo.get("marcadores") and marc.get("valor") and marc.get("em", "") >= coletado:
        novo["marcadores"] = [marc["valor"]]
    return novo


def campos_do_processo(dados, analise, nomes, catalogo):
    matricula = dados.get("atribuido_a") or ""
    marcadores = dados.get("marcadores") or []
    sugestao = analise.get("marcador_sugerido")
    return {
        "Processo": dados.get("numero", ""),
        "Pedido (em poucas palavras)": texto(analise.get("pedido_curto")),
        "Origem": dados.get("origem_unidade") or "",
        "Origem completa": "\n".join(x for x in (dados.get("origem_orgao", ""),
                                         com_nome(dados.get("origem_unidade", ""), dados.get("origem_unidade_nome", ""))) if x),
        "Servidor responsável": nome_servidor(matricula, nomes),
        "Marcador": ", ".join(marcadores) if marcadores else f"{sugestao} (sugerido)" if sugestao in catalogo else "",
    }


def ultimo_andamento(dados, matricula, unidade):
    if not matricula:
        return None
    datas = (data_flex(a.get("data")) for a in dados.get("andamentos") or []
             if a.get("usuario") == matricula and (a.get("unidade") or "").rsplit("/", 1)[-1] == unidade)
    return max((d for d in datas if d), default=None)


# 11/12/2026 (dono): aba com os processos judiciais (Judiciário, Ministério Público e defesa judicial pela PGM).
ORGAOS_JUDICIAIS = [  # (padrão, rótulo; None = usa o trecho achado)
    (r"\d+ª Promotoria de Justiça(?: de [A-ZÀ-Ú][\wÀ-ú]+)?", None),
    (r"\d+ª Vara [^,.;()]{3,50}", None),
    (r"Tribunal de Justiça", "Tribunal de Justiça de Goiás"),
    (r"Minist[ée]rio P[úu]blico|\bMP-?GO\b|Promotoria", "Ministério Público de Goiás"),
    (r"Defensoria", "Defensoria Pública"),
    (r"PGM/PJUD|Procuradoria Judicial|defesa judicial", "Procuradoria-Geral do Município (defesa judicial)"),
    (r"Procuradoria[- ]Geral do Munic|\bPGM\b", "Procuradoria-Geral do Município"),
    (r"Ju[ií]zo|\bjuiz|Poder Judici|judicial", "Poder Judiciário"),
]


def orgao_judicial(*textos):
    for texto in textos:
        for padrao, rotulo in ORGAOS_JUDICIAIS:
            if m := re.search(padrao, str(texto or ""), re.I):
                return rotulo or m.group(0).strip()
    return "Não identificado"


def info_judicial(r, a):
    """Órgão e prazo quando o processo é judicial (Judiciário, MP ou defesa judicial); None quando não é."""
    if not eh_judicial(r, a):
        return None
    pe = a.get("prazo_externo") if isinstance(a.get("prazo_externo"), dict) else {}
    pistas = " ".join(str(x or "") for x in (pe.get("orgao"), r.get("tipo"), r.get("especificacao"),
                                             " ".join(r.get("marcadores") or []), a.get("documento_pedido")))
    pedido = str(a.get("pedido") or "")
    interessado = pedido.split("Chefia", 1)[0]
    return {"orgao": pe.get("orgao") or orgao_judicial(interessado, pistas, pedido),
            "prazo": _parse_data_ext(pe.get("prazo")), "multa": pe.get("multa_diaria")}


def orgao_para_exibicao(nome):
    for sigla, padrao in (
        ("TJGO", r"tribunal de justiça de goiás|^\d+ª vara"),
        ("MPGO", r"ministério público de goiás|^\d+ª promotoria"),
        ("PGM", r"procuradoria-geral do município|defesa judicial"),
    ):
        if re.search(padrao, nome, re.I) and not nome.upper().startswith(sigla):
            return f"{sigla} — {nome}"
    return nome


def dias_na_caixa(rng, linha):
    return f'=IFERROR(INDEX({rng("Dias na unidade")},MATCH(A{linha},{rng("Processo")},0)),"")'


def aba_judicial(ws, linhas, rng):
    colunas = [("Processo", 23), ("Pedido", 44), ("Órgão que pediu", 38), ("Servidor responsável", 34),
               ("Prazo", 13), ("Dias na unidade", 13), ("Multa diária (R$)", 16)]
    cabecalho(ws, colunas, "7F1D1D")
    judiciais = [l for l in linhas if l["_judicial"]]
    judiciais.sort(key=lambda l: (l["Prazo"] is None, l["Prazo"], -l["_dias"], l["Processo"]))
    for i, l in enumerate(judiciais, 2):
        j = l["_judicial"]
        escrever(ws, i, [l["Processo"], l["Pedido (em poucas palavras)"], orgao_para_exibicao(j["orgao"]),
                         l["Servidor responsável"] or "Sem responsável", l["Prazo"],
                         dias_na_caixa(rng, i), j["multa"]], {6})
        ws.cell(i, 5).number_format = FORMATO_DATA
        ws.cell(i, 7).number_format = '#,##0.00'
    fim = max(len(judiciais) + 1, 2)
    estilizar_tabela(ws, len(colunas), fim, "7F1D1D")
    if judiciais:
        faixa = f"E2:E{fim}"
        ws.conditional_formatting.add(faixa, FormulaRule(
            formula=["AND(ISNUMBER(E2),E2<DataReferencia)"], **destaque("FDE8E8", "9B1C1C")))
        ws.conditional_formatting.add(faixa, FormulaRule(
            formula=["AND(ISNUMBER(E2),E2>=DataReferencia,E2<=DataReferencia+15)"],
            **destaque("FEF3C7", "92400E")))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:G{fim}"
    return fim


def aba_servidores(ws, linhas, equipe, nomes, rng, fim_judiciais):
    colunas = [("Servidor", 34), ("Área", 16), ("Especialidade", 34), ("Atribuídos", 12), ("Trabalhando agora", 55),
               ("Prioridade alta", 14), ("Judiciais", 11), ("Mais de 500 dias", 14)]
    cabecalho(ws, colunas, "2E7D32", linha_cab=2)
    grupos = defaultdict(list)
    for linha in linhas:
        if linha["_matricula"]:
            grupos[linha["_matricula"]].append(linha)
    responsavel, processo = rng("Servidor responsável"), rng("Processo")
    escrever(ws, 1, ["Sem responsável", "", "", f'=COUNTIFS({processo},"<>",{responsavel},"")'], {4})
    todos = sorted(equipe.keys() | grupos.keys(),
                   key=lambda m: (-len(grupos[m]), nome_servidor(m, nomes).casefold()))
    for i, matricula in enumerate(todos, 3):
        pessoa = equipe.get(matricula, {})
        candidatos = [l for l in grupos[matricula] if not fora_do_trabalho(l)]
        recentes = [l for l in candidatos if l["_ultimo_andamento"]]
        atual = max(recentes, key=lambda l: l["_ultimo_andamento"], default=None)
        if atual is None and candidatos:  # Sem andamento dele, escolhe o mais urgente e depois o recém-chegado.
            atual = min(candidatos, key=lambda l: (ordem_prioridade(l), -(l["Chegada na unidade"].timestamp()
                                                                         if l["Chegada na unidade"] else 0)))
        trabalhando = "Sem processo atribuído"
        if atual:
            sobre = atual["Pedido (em poucas palavras)"] or atual["Classificação"] or "assunto não registrado no SEI"
            trabalhando = f"{atual['Processo']} — {sobre}"
        if pessoa.get("usa_sei") is False:
            trabalhando = f"{trabalhando} (não usa o SEI)"
        escrever(ws, i, [nome_servidor(matricula, nomes), pessoa.get("area", "") if pessoa else "Fora da equipe",
                         pessoa.get("especialidade", ""), f"=COUNTIF({responsavel},A{i})", trabalhando,
                         f'=COUNTIFS({responsavel},A{i},{rng("Prioridade")},"alta*")',
                         f'=COUNTIFS(Judiciais!D2:D{fim_judiciais},A{i})',
                         f'=COUNTIFS({responsavel},A{i},{rng("Dias na unidade")},">500")'], {4, 6, 7, 8})
    fim = len(todos) + 2
    estilizar_tabela(ws, len(colunas), fim + 1, "2E7D32", linha_cab=2)
    for c in ws[1]:
        c.fill = PatternFill("solid", fgColor="FEF3C7")
        c.font = Font(name="Calibri", size=10, bold=True, color="92400E")
    soma_atribuidos = f"+SUM(D3:D{fim})" if todos else ""
    escrever(ws, fim + 1, ["Total", "", "", f"=D1{soma_atribuidos}"], {4})
    for c in ws[fim + 1]:
        c.font = NEGRITO
    if todos:
        faixa = f"D3:D{fim}"
        ws.conditional_formatting.add(f"A3:H{fim}", FormulaRule(
            formula=['$B3="Fora da equipe"'], **destaque("FEF3C7")))
        ws.conditional_formatting.add(faixa, FormulaRule(
            formula=['AND(D3=0,$B3<>"Gerência",$B3<>"Fora da equipe")'], **destaque("E6F4EA")))
        ws.conditional_formatting.add(faixa, DataBarRule(start_type="num", start_value=0, end_type="max", color="93C5FD"))
    ws.freeze_panes = "B3"
    ws.auto_filter.ref = f"A2:H{fim}"


def escrever(ws, linha, valores, formulas=(), *, coluna=1):
    """Grava textos literalmente. Só as colunas explicitamente autorizadas recebem fórmulas."""
    for i, v in enumerate(valores, coluna):
        c = ws.cell(row=linha, column=i, value=v)
        if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) and i not in formulas:
            c.data_type = "s"
        c.font, c.border, c.alignment = FONTE, BORDA, TOPO
    return ws.cell(linha, coluna)


def descrever_documentos(docs):
    lidos = [d for d in docs if d["tipo"] in ("pdf_processo", "html", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "imagem_ocr")]
    outros = [d for d in docs if d["tipo"] not in ("pdf_processo", "html", "pdf", "doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "imagem_ocr")]
    txt = f"{len(docs)} documentos: {len(lidos)} lidos"
    if outros:
        txt += f"; {len(outros)} não lidos:\n" + "\n".join(
            f"• {d['nome']} — {d.get('motivo') or d['tipo']}" for d in outros)
    return txt


def com_nome(sigla, nome):
    return f"{sigla} — {nome}" if sigla and nome else (sigla or nome or "")


def gravidade(l, referencia):
    """Ordena por risco e registra os motivos exibidos no Painel."""
    pontos = {"alta": 90, "média": 60, "baixa": 30}.get(l["Prioridade"], 0) + min(max(l["_dias"], 0), 90)
    motivos = []
    if l["_judicial"]:
        pontos += 35
        motivos.append("Judicial")
    if prazo := l["Prazo"]:
        falta = (prazo - referencia).days
        pontos += 90 if falta < 0 else 60 if falta <= 15 else 0
        motivos.append(f"prazo {'vencido em ' if falta < 0 else ''}{prazo:%d/%m}")
    motivo = {"multa_diaria": "multa diária", "cobranca": "cobrança / reiteração",
              "licitacao_prazo": "licitação", "externo_sem_prazo": "órgão externo sem prazo"}.get(l["_motivo_prioridade"])
    if l["_judicial"] and l["_judicial"]["multa"]:
        motivo = "multa diária"
    if motivo:
        motivos.append(motivo)
    if not l["_matricula"]:
        pontos += 20
        motivos.append("sem responsável")
    if l["Competência"] == "Não":
        motivos.append("encaminhar")
    if l["Pendências"]:
        n = l["Pendências"].count("•") or 1
        motivos.append(f"{n} pendência{'s' if n != 1 else ''}")
    return pontos, " · ".join(motivos)


def producao_gerest_texto(r, a):
    """Mesmo texto do robô (Situação na GEREST), sem depender dele se faltar."""
    try:
        import sei_resumo
        return (sei_resumo.situacao_gerest(r, a) or {}).get("resumo", "")
    except Exception:
        return ""


def competencia_texto(a):
    try:
        import sei_resumo
        fora = sei_resumo.fora_da_competencia(a)
        if fora:
            return f"Não — encaminhar a {fora}"
        v = texto(a.get("competencia_gerest") or a.get("competencia")).strip().lower()
        if re.match(r"^sim\b", v):
            return "Sim"
        return "Em parte" if v.startswith("em parte") else ""
    except Exception:
        return ""


def prioridade_texto(r, a, referencia):
    try:
        import sei_resumo
        return sei_resumo.prioridade_de(a, r, hoje=referencia)
    except Exception:
        return texto((a or {}).get("prioridade")).split(" ")[0].lower()


def sugestao_texto(a):
    try:
        import sei_resumo
        return sei_resumo.sugestao_de_resposta(a)
    except Exception:
        return texto(a.get("provavel_resposta"))


def arquivos_pelo_estado():
    """dados.json da coleta mais recente de cada processo que está na caixa (mesma lista do robô)."""
    try:
        import sei_resumo
        return [p / "dados.json" for p in sei_resumo.pastas_da_caixa()]
    except Exception as e:
        print(f"Aviso: lista da caixa pelo robô indisponível ({e}); usando só o estado/.")
    arquivos = []
    for arq in sorted((sei_unidades.raiz() / "estado").glob("*.json")) if (sei_unidades.raiz() / "estado").exists() else []:
        if arq.name.startswith("_"):  # _rotina.json, _relacionados_avisados.json etc. não são processos
            continue
        try:
            e = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        dados = Path(e.get("pasta", "") or "") / "dados.json"
        if e.get("em_caixa") is not False and e.get("pasta") and dados.exists():
            arquivos.append(dados)
    return arquivos


def saiu_depois(numero):
    """O estado/ registra saída posterior a esta coleta (ex.: coletado de manhã, saiu à tarde)."""
    import re
    arq = sei_unidades.raiz() / "estado" / (re.sub(r"[^\w\-]+", "_", numero, flags=re.UNICODE).strip("_")[:80] + ".json")
    try:
        return json.loads(arq.read_text(encoding="utf-8")).get("em_caixa") is False
    except Exception:
        return False


SAIDAS_DIAS = 90   # a aba "Saíram da unidade" mostra as saídas dos últimos N dias


def historico_de_saidas(nomes=None, catalogo=(), *, referencia=None):
    """Todas as saídas registradas em estado/ (uma por processo), dos últimos SAIDAS_DIAS dias,
    da mais recente para a mais antiga. Completa o que faltar com a última coleta do processo."""
    referencia = referencia or datetime.now().date()
    lista = []
    for arq in (sei_unidades.raiz() / "estado").glob("*.json"):
        if arq.name.startswith("_"):  # _rotina.json, _relacionados_avisados.json etc. não são processos
            continue
        try:
            e = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        s = e.get("saida")
        if e.get("em_caixa") is not False or not s:
            continue
        quando = data(s.get("data", ""), "%d/%m/%Y %H:%M") or data(s.get("data", "")[:10], "%d/%m/%Y")
        if quando and (referencia - quando.date()).days > SAIDAS_DIAS:
            continue
        x = {**s, "numero": e.get("numero", s.get("numero", "")), "_quando": quando}
        pasta = Path(e.get("pasta", "") or "")
        r = ler_json(pasta / "dados.json") if e.get("pasta") else {}
        a = ler_json(pasta / "analise.json") if e.get("pasta") else {}
        x.setdefault("tipo", r.get("tipo", ""))
        x.setdefault("data_chegada", r.get("data_chegada", ""))
        x.setdefault("remetente_unidade", r.get("remetente_unidade", ""))
        x.setdefault("classificacao", a.get("classificacao", ""))
        x.setdefault("pedido", a.get("pedido", ""))
        x.update(campos_do_processo({**r, "numero": x["numero"]}, a, nomes or {}, catalogo))
        x["Pedido (em poucas palavras)"] = (x["Pedido (em poucas palavras)"]
                                            or curto(x["pedido"], 90) or x["tipo"])
        lista.append(x)
    lista.sort(key=lambda x: x["_quando"] or datetime.min, reverse=True)
    return lista


def aba_saidas(ws, historico, unidade, mostrar_usuario):
    visiveis = [("Processo", 23), ("Pedido", 40), ("Data de saída", 14), ("Como saiu", 12),
                ("Destino", 18), ("Dias na unidade", 13), ("Por (usuário)", 26), ("Documento da saída", 30)]
    colunas = visiveis + [("Servidor responsável", 30), ("Origem completa", 26), ("Marcador", 22),
                         ("Na unidade desde", 16), ("Tinha sido enviado por", 22), ("Tipo", 22),
                         ("Classificação (última análise)", 26), ("Motivo (trecho do documento)", 45),
                         ("Pedido (última análise)", 45), ("Detectada na coleta de", 18), ("Andamento registrado", 45)]
    cabecalho(ws, colunas, "475569")
    for i, x in enumerate(historico, 2):
        quando = x["_quando"]
        chegou = data_flex(x.get("data_chegada"))
        usuario = x.get("usuario") or ""
        por = nome_servidor(usuario, {usuario: x.get("usuario_nome")})
        doc, doc_data = x.get("documento") or "", x.get("documento_data")
        motivo = x.get("motivo") or ""
        if re.fullmatch(r"\d{6,9}", doc.strip()):  # Número solto, sem documento na árvore.
            doc = ""
            motivo = f"saída sem documento oficial da {unidade} (tramitado sem despacho da unidade)"
        else:
            motivo = re.sub(r"(saída sem documento oficial da )(?:SEINFRA/)?[A-Z0-9_-]+",
                            lambda m: m[1] + unidade, motivo, flags=re.I)
        if doc and doc_data:
            doc += f", de {doc_data}"
        escrever(ws, i, [x["Processo"], x["Pedido (em poucas palavras)"], quando,
                         x.get("como") or x.get("acao", ""), x.get("destino", ""),
                         (quando.date() - chegou.date()).days if quando and chegou else None,
                         por if mostrar_usuario else "", doc, x["Servidor responsável"], x["Origem completa"],
                         x["Marcador"], chegou, x.get("remetente_unidade", ""), x.get("tipo", ""),
                         x.get("classificacao", ""), motivo, x.get("pedido", ""), x.get("detectada_em", ""),
                         x.get("descricao", "")])
        ws.cell(i, 1).number_format = "@"
        ws.cell(i, 3).number_format = FORMATO_DATA
        ws.cell(i, 12).number_format = FORMATO_DATA
    fim = max(len(historico) + 1, 2)
    estilizar_tabela(ws, len(colunas), fim, "607D8B")
    agrupar(ws, len(visiveis) + 1, len(colunas))
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:H{fim}"
    return fim


def aba_painel(ws, linhas, unidade, gerada, dia, rng, fim_judiciais, fim_saidas):
    for col, largura in zip("ABCDEFG", (46, 24, 13, 40, 39, 20, 14)):
        ws.column_dimensions[col].width = largura
    ws.merge_cells("A1:G1")
    titulo = escrever(ws, 1, [f"Caixa de processos — {unidade}"])
    titulo.font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    titulo.fill = PatternFill("solid", fgColor="1B365D")
    ws.row_dimensions[1].height = 26
    ws.sheet_properties.tabColor = "1B365D"
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85
    ws.freeze_panes = "A3"
    ws.print_title_rows = "1:2"
    escrever(ws, 2, ["Data de referência", gerada.date(), "Judiciais", "Servidores", "Caixa",
                     "Saíram da unidade", "Leia-me"])
    ws["B2"].number_format = FORMATO_DATA
    for c in ws[2][2:]:
        c.hyperlink = Hyperlink(ref=c.coordinate, location=f"'{c.value}'!A1", display=c.value)
        c.font = Font(name="Calibri", size=10, color="2B579A", underline="single")
    ws.merge_cells("A3:G3")
    escrever(ws, 3, [f"Última coleta da unidade em {datetime.strptime(dia, '%Y-%m-%d'):%d/%m/%Y}"]).font = FONTE

    def secao(linha, coluna, titulo, *, percentual=False, fim=None):
        if percentual:
            escrever(ws, linha, ["% do total"], coluna=coluna + 2)
        escrever(ws, linha, [titulo], coluna=coluna)
        for c in ws[linha][coluna - 1:fim or coluna + 2]:
            c.font, c.fill = NEGRITO, FUNDO_SECAO
        ws.row_dimensions[linha].height = max(ws.row_dimensions[linha].height or 0, 18)

    def indicador(linha, rotulo, valor, *, coluna=1, percentual=True):
        formulas = {coluna + 1} if isinstance(valor, str) and valor.startswith("=") else set()
        valores = [rotulo, valor]
        if percentual:
            letra = get_column_letter(coluna + 1)
            valores.append(f'=IF($B$5=0,"",{letra}{linha}/$B$5)')
            formulas.add(coluna + 2)
        escrever(ws, linha, valores, formulas, coluna=coluna)
        num = ws.cell(linha, coluna + 1)
        num.font = Font(name="Calibri", size=11, bold=True, color="1F4E78")
        num.alignment = Alignment(horizontal="center", vertical="center")
        if percentual:
            ws.cell(linha, coluna + 2).number_format = "0.0%"
        largura = int(ws.column_dimensions[get_column_letter(coluna)].width) - 4
        altura = max(18, 4 + 13 * len(wrap(rotulo, largura)))
        ws.row_dimensions[linha].height = max(ws.row_dimensions[linha].height or 0, altura)

    proc, serv, marc, dn = (rng(nome) for nome in ("Processo", "Servidor responsável", "Marcador", "Dias na unidade"))
    prio, prazo, comp = (rng(nome) for nome in ("Prioridade", "Prazo", "Competência"))
    saida = f"'Saíram da unidade'!C2:C{fim_saidas}"
    movimentados = sum(bool(re.match(r"^[1-9]\d* novo\(s\) andamento\(s\)", l["Andamento"] or ""))
                      for l in linhas)
    secao(4, 1, "Resumo da caixa", percentual=True)
    for linha, (rotulo, valor) in enumerate([
        ("Total na caixa", f'=COUNTIF({proc},"<>")'),
        ("Sem responsável", f'=COUNTIFS({proc},"<>",{serv},"")'),
        ("Sem marcador", f'=COUNTIFS({proc},"<>",{marc},"")+COUNTIF({marc},"*(sugerido)")'),
        ("Prioridade alta", f'=COUNTIF({prio},"alta*")'),
        ("Prioridade média", f'=COUNTIF({prio},"média*")'),
        ("Prioridade baixa", f'=COUNTIF({prio},"baixa*")'),
        ("Demandas judiciais / MP", f'=COUNTA(Judiciais!A2:A{fim_judiciais})'),
        ("Prazos vencidos ou vencendo em até 15 dias", f'=COUNTIFS({prazo},">0",{prazo},"<="&($B$2+15))'),
        ("Fora da competência (encaminhar)", f'=COUNTIF({comp},"Não")'),
        ("Movimentados desde a última leitura", movimentados),
        ("Saíram nos últimos 7 dias", f'=COUNTIFS({saida},">="&($B$2-7),{saida},"<"&($B$2+1))'),
        ("Média de dias na unidade", f'=IFERROR(ROUND(AVERAGE({dn}),0),"")'),
    ], 5):
        indicador(linha, rotulo, valor, percentual=linha != 16)
    for celula, cor in (("B6", "FEF3C7"), ("B8", "FDE8E8"), ("B12", "FDE8E8")):
        ws.conditional_formatting.add(celula, CellIsRule(operator="greaterThan", formula=["0"], **destaque(cor)))

    secao(18, 1, "Tempo na unidade", percentual=True)
    for linha, (rotulo, baixo, alto) in enumerate(
        (("0–30 dias", 0, 30), ("31–180 dias", 31, 180), ("181–500 dias", 181, 500)), 19
    ):
        indicador(linha, rotulo, f'=COUNTIFS({dn},">={baixo}",{dn},"<={alto}",{dn},"<>")')
    indicador(22, "Mais de 500 dias", f'=COUNTIF({dn},">500")')
    indicador(23, "Sem data de chegada", "=B5-SUM(B19:B22)")
    ws.conditional_formatting.add("B19:B23", DataBarRule(start_type="num", start_value=0,
                                                       end_type="max", color="2B579A"))

    secao(4, 5, "Por classificação", percentual=True)
    outras = "Outras / sem classificação"
    classes = Counter(l["Classificação"] for l in linhas
                      if l["Classificação"] and not l["Classificação"].casefold().startswith("não é competência")
                      and l["Classificação"] != outras)
    linha = 5
    for rotulo, valor in sorted(classes.items(), key=lambda item: (-item[1], item[0].casefold())):
        indicador(linha, rotulo, valor, coluna=5)
        linha += 1
    indicador(linha, outras, f"=B5-SUM(F5:F{linha - 1})" if classes else "=B5", coluna=5)

    secao(linha + 2, 5, "Marcadores mais frequentes")
    contagem = Counter(m for l in linhas for m in set(l["_marcadores"]))
    linha += 3
    for nome, valor in sorted(contagem.items(), key=lambda item: (-item[1], item[0].casefold()))[:8]:
        rotulo = re.sub(r"^ASSUNTOS DE INFRAESTRUTURA\s*-\s*", "", nome, flags=re.I)
        rotulo = {"DESCISÃO JUDICIAL": "DECISÃO JUDICIAL",
                  "ANÁLISE A APROVAÇÃO DE PROJETOS": "ANÁLISE E APROVAÇÃO DE PROJETOS"}.get(rotulo, rotulo)
        indicador(linha, rotulo, valor, coluna=5, percentual=False)
        linha += 1

    linha = max(25, linha + 1)
    secao(linha, 1, "Processos mais problemáticos", fim=7)
    linha += 1
    ws.merge_cells(start_row=linha, start_column=6, end_row=linha, end_column=7)
    escrever(ws, linha, ["Processo", "Responsável", "Dias na unidade", "Pedido", "Motivo do alerta", "Próxima ação"])
    for c in ws[linha]:
        c.font, c.fill = CAB, FUNDO_CAB
    ws.row_dimensions[linha].height = 27
    ranking = sorted(((gravidade(l, gerada.date()), l) for l in linhas), key=lambda x: x[0][0], reverse=True)[:10]
    for (_, motivo), l in ranking:
        linha += 1
        ws.merge_cells(start_row=linha, start_column=6, end_row=linha, end_column=7)
        escrever(ws, linha, [l["Processo"], nome_curto(l["_nome"]) or "Sem responsável",
                             dias_na_caixa(rng, linha), l["Pedido (em poucas palavras)"],
                             motivo, curto(l["Sugestão de resposta"], 120)], {3})
        ws.row_dimensions[linha].height = 52
    if not ranking:
        linha += 1
        escrever(ws, linha, ["Nenhum processo na unidade."])

    linha += 2
    ws.merge_cells(start_row=linha, start_column=1, end_row=linha, end_column=7)
    nota = escrever(ws, linha, [f'="Confiança baixa: "&COUNTIF({rng("Confiança")},"baixa*")'
                               f'&"  ·  Ainda sem análise: "&COUNTIF({rng("Observações")},"*sem análise*")'], {1})
    nota.font = Font(name="Calibri", size=9, color="64748B", italic=True)


def aba_leia_me(ws):
    notas = [
        ("Data de referência", "Data da geração. Prazos e dias na unidade são calculados com essa data fixa."),
        ("Prioridade", "Alta para prazo urgente, multa, cobrança ou licitação com prazo. Média para demanda de órgão "
                      "externo sem prazo ou 500 dias ou mais na unidade. Baixa para os demais casos analisados."),
        ("Judiciais e prazos", "Judiciário, Ministério Público e defesa judicial. Vermelho para prazo vencido e âmbar "
                              "para vencimento em até 15 dias. Prazo em branco indica data indisponível na análise."),
        ("Fora da competência", "Filtre Competência = Não na Caixa e consulte o parecer nas colunas recolhidas "
                                "para identificar a unidade de destino."),
        ("Processos mais problemáticos", "Até dez processos, ordenados por prioridade, prazo, idade, demanda judicial "
                                       "e falta de responsável. Consulte a próxima ação sugerida."),
        ("Colunas recolhidas (+)", "Clique no + acima das colunas para consultar a tramitação, os pareceres e os documentos."),
        ("Servidores", "Carga por servidor e processo com o andamento mais recente feito pelo próprio servidor na unidade."),
    ]
    cabecalho(ws, [("Tópico", 33), ("Orientação", 95)])
    for i, (topico, orientacao) in enumerate(notas, 2):
        escrever(ws, i, [topico, orientacao]).font = NEGRITO
    estilizar_tabela(ws, 2, len(notas) + 1, "9E9E9E")


def nome_demandas(unidade, gerada):
    return f"Demandas por servidor {unidade} {gerada:%d-%m-%y}.xlsx"


def _aba_demandas(ws, colunas, grupos, equipe, nomes, rodape):
    cab = PatternFill("solid", fgColor="DDE5F0")
    for c, matricula in enumerate(colunas, 1):
        nome = nomes.get(matricula) or matricula if matricula else "Sem responsável"
        info = (equipe.get(matricula) or {}).get("especialidade", "") if matricula else ""
        qtd = len(grupos.get(matricula, []))
        for linha, valor, fonte in ((1, nome, Font(name="Arial", size=10, bold=True)),
                                    (2, f"{info} · {qtd}" if info else str(qtd), Font(name="Arial", size=9, italic=True))):
            celula = ws.cell(linha, c, valor)
            celula.font, celula.fill = fonte, cab
            celula.alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions[get_column_letter(c)].width = 34
        for i, l in enumerate(sorted(grupos.get(matricula, []), key=lambda l: (ordem_prioridade(l), -l["_dias"])), 3):
            servico = curto(l["Pedido (em poucas palavras)"] or l.get("_assunto") or l["_pedido"]
                            or l["Classificação"], 60)
            celula = ws.cell(i, c, f"{l['Processo']} · {servico}" if servico else l["Processo"])
            celula.font = Font(name="Arial", size=10)
            celula.alignment = Alignment(wrap_text=True, vertical="top")
    ws.cell(3 + max((len(grupos.get(m, [])) for m in colunas), default=0) + 1, 1, rodape).font = \
        Font(name="Arial", size=9, italic=True)
    ws.row_dimensions[2].height = 30
    ws.freeze_panes = "A3"


def planilha_demandas(linhas, equipe, nomes, unidade, gerada, destino):
    """14/12/2026 (dono): uma coluna por servidor, o serviço de cada processo em poucas palavras; com a equipe
    dividida por área, uma aba Infraestrutura e uma Civil (os demais e os sem responsável no fim da primeira)."""
    grupos = defaultdict(list)
    for linha in linhas:
        grupos[linha["_matricula"]].append(linha)
    servidores = sorted((m for m in grupos if m), key=lambda m: (-len(grupos[m]), nome_servidor(m, nomes).casefold()))
    servidores += [m for m in sorted(equipe, key=lambda m: nomes.get(m, m).casefold())
                   if m not in grupos and equipe[m].get("usa_sei") is not False]
    sem = [""] if grupos.get("") else []
    area = lambda m: (equipe.get(m) or {}).get("area")
    civil = [m for m in servidores if area(m) == "Civil"]
    infra = [m for m in servidores if area(m) == "Infraestrutura"]
    outros = [m for m in servidores if area(m) not in ("Civil", "Infraestrutura")]   # gerência, administrativo, de fora
    abas = ([("Infraestrutura", infra + outros + sem), ("Civil", civil)]
            if civil else [("Demandas", servidores + sem)])
    rodape = (f"Caixa {unidade} · atribuições da última leitura do SEI · gerada em {gerada:%d/%m/%Y %H:%M}. "
              "Cada coluna em ordem de prioridade.")
    wb = Workbook()
    wb.remove(wb.active)
    for titulo, colunas in abas:
        _aba_demandas(wb.create_sheet(titulo), colunas, grupos, equipe, nomes, rodape)
    with caminho_atomico(destino) as temporario:
        wb.save(temporario)
    print(f"Planilha salva em: {destino}")
    return 0


def main(*, pode_ver=None, diretorio=None, argv=None, demandas=False):
    caixa = sei_unidades.raiz() / "caixa"
    dias = sorted(p.name for p in caixa.iterdir() if p.is_dir() and data(p.name, "%Y-%m-%d")
                  and len(p.name) == 10) if caixa.exists() else []
    args = sys.argv[1:] if argv is None else argv
    historico_dia = bool(args)
    dia = args[0] if historico_dia else (dias[-1] if dias else "")
    pasta_dia = sei_unidades.raiz() / "caixa" / dia
    if not data(dia, "%Y-%m-%d") or len(dia) != 10 or not pasta_dia.is_dir():
        print("Nenhuma coleta encontrada. Rode primeiro o sei_caixa.py.")
        return 1

    novidades_por_dia = {}

    def novidade_de(pasta_proc, numero):
        """Situação do processo no _indice.tsv do dia em que ele foi coletado."""
        d = pasta_proc.parent
        if d.name not in novidades_por_dia:
            nov = {}
            arq_ind = d / "_indice.tsv"
            if arq_ind.exists():
                linhas_tsv = arq_ind.read_text(encoding="utf-8").splitlines()
                cab = linhas_tsv[0].split("\t") if linhas_tsv else []
                for l in linhas_tsv[1:]:
                    v = dict(zip(cab, l.split("\t")))
                    nov[v.get("Processo", "")] = v.get("Situação", "")
            novidades_por_dia[d.name] = nov
        return novidades_por_dia[d.name].get(numero, "")

    arquivos = [] if historico_dia else arquivos_pelo_estado()
    if not arquivos:                       # sem estado/ (ou pedido de um dia): só a pasta do dia
        arquivos = sorted(pasta_dia.glob("*/dados.json"))

    atualizar_busca = diretorio is None and pode_ver is None
    try:                                   # palavras-chave: Claude Code + lista monitorada + contratos
        import sei_busca
        indice = sei_busca.atualizar_indice() if atualizar_busca else sei_busca.carregar_indice()
        indice_busca = indice.get("processos", {})
    except Exception as e:
        print(f"Aviso: palavras-chave indisponíveis ({e}).")
        sei_busca, indice_busca = None, {}

    gerada = datetime.now()
    referencia = gerada.date()
    unidade = sei_unidades.ativa()
    equipe, _ = sei_unidades.equipe(unidade)
    nomes = {m: p["nome"] for m, p in equipe.items()}
    cadastrados = ler_json(sei_unidades.estado("_usuarios.json"))
    if isinstance(cadastrados, dict):
        nomes.update(cadastrados)
    catalogo = sei_unidades.marcadores(unidade)
    linhas = []
    for arq in arquivos:
        try:
            r = json.loads(arq.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"Aviso: {arq} ilegível ({e}); pulado.")
            continue
        if pode_ver is not None and not pode_ver(r.get("numero")):
            continue
        if not r.get("em_caixa", True) or saiu_depois(r.get("numero", "")):
            continue                      # vai para a aba "Saíram da unidade"
        a, origem = analise_de(arq.parent, arq.parent.parent.name, novidade_de(arq.parent, r["numero"]))
        docs = r.get("documentos", [])
        ref, pedido = texto(a.get("documento_pedido")), texto(a.get("pedido"))
        if sei_busca:
            item = indice_busca.get(arq.parent.name) or {}
            if item.get("pasta") != str(arq.parent):
                item = (sei_busca.atualizar_indice([arq.parent]).get("processos", {}).get(arq.parent.name, {})
                        if atualizar_busca else {})
            chaves = sei_busca.juntar_chaves(a, item)
        else:
            chaves = list(a.get("palavras_chave", []) or [])
        if not historico_dia:
            lista = listagem_mais_nova(arq.parent, r, estado_do_processo(r["numero"]))
            r.update({k: lista[k] for k in ("atribuido_a", "marcadores", "coletado_em") if k in lista})
        r = com_distribuicao(r)
        chegada = data_flex(r.get("data_chegada"))
        dias_na_unidade = max(0, (referencia - chegada.date()).days) if chegada else -1
        dados_prioridade = {**r, "dias_na_unidade": dias_na_unidade} if chegada else r
        prazo_externo = a.get("prazo_externo")
        prazo = _parse_data_ext(prazo_externo.get("prazo")) if isinstance(prazo_externo, dict) else None
        competencia = competencia_texto(a)
        linhas.append({
            "Situação na GEREST": producao_gerest_texto(r, a),
            "Palavras-chave": ", ".join(chaves),
            **campos_do_processo(r, a, nomes, catalogo), "Andamento": r.get("andamento_status", ""),
            "_matricula": r.get("atribuido_a") or "",
            "_marcadores": r.get("marcadores") or [],
            "_nome": nomes.get(r.get("atribuido_a"), r.get("atribuido_a") or ""),
            "_assunto": " - ".join(x for x in (r.get("tipo"), r.get("especificacao")) if x),
            "_judicial": info_judicial(r, a),
            "_ultimo_andamento": ultimo_andamento(r, r.get("atribuido_a"), unidade),
            "Classificação": texto(a.get("classificacao")).strip(),
            "Prioridade": prioridade_texto(dados_prioridade, a, referencia), "Prazo": prazo,
            "Último andamento": max((dt.date() for andamento in r.get("andamentos") or []
                                     if isinstance(andamento, dict) and (dt := data_flex(andamento.get("data")))),
                                    default=None),
            "Autuação": data(r.get("data_autuacao", ""), "%d/%m/%Y"),
            "Chegada na unidade": chegada,
            "Atribuído por": r.get("atribuicao", {}).get("atribuido_por", ""),
            "Atribuído desde": data(r.get("atribuicao", {}).get("atribuido_desde", ""), "%d/%m/%Y %H:%M"),
            "Histórico de atribuição": "\n".join(x for x in (
                r.get("atribuicao", {}).get("situacao", "") if r.get("atribuicao", {}).get("atribuido_a") else "",
                r.get("atribuicao", {}).get("historico", "")) if x),
            "Enviado por (unidade)": com_nome(r.get("remetente_unidade", ""), r.get("remetente_unidade_nome", "")),
            "Enviado por (usuário)": (f"{r['remetente_nome']} ({r.get('remetente_usuario', '')})"
                                      if r.get("remetente_nome") else r.get("remetente_usuario", "")),
            "Pedido": f"{ref}: {pedido}" if ref and pedido else (ref or pedido),
            "_pedido": pedido,
            "_motivo_prioridade": a.get("prioridade_motivo"),
            "Sugestão de resposta": sugestao_texto(a), "Fundamentação": texto(a.get("fundamentacao")),
            "Competência": competencia.split(" — ", 1)[0],
            "Parecer de competência": texto(a.get("competencia")), "Pendências": texto(a.get("pendencias")),
            "Competência da GEREST": competencia,
            "Confiança": texto(a.get("confianca")), "Documentos": descrever_documentos(docs),
            "Observações": " ".join(x for x in (
                "Gerado na unidade." if r.get("coluna") == "Gerados" else "",
                f"Atribuído a {r['atribuido_a']}." if pode_ver is None and r.get("atribuido_a") else "",
                r.get("observacao", ""), r.get("obs_datas", ""), origem) if x),
            "_dias": dias_na_unidade,
            "_pasta": str(arq.parent), "_sem_dados": not r.get("andamentos")})
    linhas.sort(key=lambda l: (bool(l["_matricula"]), ordem_prioridade(l), -l["_dias"]))
    if demandas:      # chefia vê os nomes: é a distribuição da própria equipe
        for l in linhas:
            l["Pedido (em poucas palavras)"] = l["Pedido (em poucas palavras)"] or l["_assunto"]
        return planilha_demandas(linhas, equipe, nomes, unidade, gerada,
                                 (diretorio or pasta_dia) / nome_demandas(unidade, gerada))

    arq_sairam = pasta_dia / "_sairam.json"
    try:
        sairam = json.loads(arq_sairam.read_text(encoding="utf-8"))
        if not isinstance(sairam, list):
            raise ValueError("esperava uma lista de saídas")
    except FileNotFoundError:
        sairam = []
    except (OSError, ValueError) as e:
        print(f"Aviso: {arq_sairam} ilegível ({e}).")
        sairam = []
    historico = historico_de_saidas(nomes, catalogo, referencia=referencia)

    if pode_ver is not None:
        linhas = limpar_dados(linhas, pode_ver)
        for l in linhas:
            l["Servidor responsável"] = "Com atribuição" if l["_matricula"] else ""
            l["_matricula"] = l["_nome"] = l["Servidor responsável"]
            l["_ultimo_andamento"] = None
            l["_assunto"] = ""
            for campo in ("Atribuído por", "Atribuído desde", "Histórico de atribuição", "Enviado por (usuário)"):
                l[campo] = ""

        sairam = limpar_dados([x for x in sairam if pode_ver(x.get("numero"))], pode_ver)
        historico = limpar_dados([x for x in historico if pode_ver(x.get("numero"))], pode_ver)
        for x in historico:
            x["Servidor responsável"] = "Com atribuição" if x["Servidor responsável"] else ""
        equipe = {}
    for l in linhas:
        # Resumo salvo; sem ele, o assunto do SEI (tipo - especificação, vazio no modo restrito); por fim, o pedido cortado.
        l["Pedido (em poucas palavras)"] = (l["Pedido (em poucas palavras)"]
                                            or l.get("_assunto", "")
                                            or curto(l["_pedido"], 90))

    wb = Workbook()
    wb.properties.title = f"{unidade} {gerada:%Y-%m-%d}"
    painel = wb.active
    painel.title = "Painel"
    wb.defined_names.add(DefinedName("DataReferencia", attr_text=DATA_REFERENCIA))
    judiciais = wb.create_sheet("Judiciais")
    servidores = wb.create_sheet("Servidores")
    ws = wb.create_sheet("Caixa")
    ws_s = wb.create_sheet("Saíram da unidade")
    info = wb.create_sheet("Leia-me")

    # ------------------------------------------------------------ aba Caixa
    pos = {nome: i + 1 for i, (nome, _) in enumerate(COLUNAS)}
    L = lambda nome: get_column_letter(pos[nome])
    # COLUNAS mantém as chaves usadas nas linhas e fórmulas. Só o cabeçalho usa a sigla ativa.
    rotulos = {"Situação na GEREST": sei_unidades.rotulo_situacao(), "Competência da GEREST": f"Competência da {unidade}",
               # 11/12/2026 (dono): o resumo aparece como "Pedido"; o texto longo, como "Pedido detalhado".
               "Pedido (em poucas palavras)": "Pedido", "Pedido": "Pedido detalhado"}
    cabecalho(ws, [(rotulos.get(nome, nome), largura) for nome, largura in COLUNAS])
    for i, l in enumerate(linhas, 2):
        g, a_ = f"{L('Dias de tramitação')}{i}", f"{L('Dias na unidade')}{i}"
        for destino, fonte in (("Dias de tramitação", "Autuação"), ("Dias na unidade", "Chegada na unidade"),
                               ("Dias atribuído", "Atribuído desde")):
            celula = f"{L(fonte)}{i}"
            l[destino] = f'=IF({celula}="","",MAX(0,{DATA_REFERENCIA}-INT({celula})))'
        l["Situação"] = (f'=IF(AND({g}<>"",{g}<={DIAS_NOVO}),"Novo (autuado há "&{g}&" dia(s))",'
                         f'IF({a_}="","Na unidade",IF({a_}<={DIAS_RECEM},"Recém-chegado (há "&{a_}&" dia(s))",'
                         f'"Há "&{a_}&" dias na unidade")))')
        escrever(ws, i, [l.get(nome, "") for nome, _ in COLUNAS], FORMULAS_DA_LINHA)
        for nome in ("Prazo", "Último andamento", "Autuação", "Chegada na unidade", "Atribuído desde"):
            ws.cell(i, pos[nome]).number_format = FORMATO_DATA
        for nome in ("Dias de tramitação", "Dias na unidade", "Dias atribuído"):
            ws.cell(i, pos[nome]).number_format = "0"
        proc = ws.cell(row=i, column=pos["Processo"])
        proc.number_format = "@"
        proc.font = Font(name="Calibri", size=10, bold=True, color="1F4E78")
    ultima = max(len(linhas) + 1, 2)
    estilizar_tabela(ws, len(COLUNAS), ultima, "2B579A")
    for i in range(len(VISIVEIS) + 1, len(COLUNAS) + 1):
        ws.cell(1, i).fill = PatternFill("solid", fgColor="475569")
    agrupar(ws, len(VISIVEIS) + 1, len(COLUNAS))

    def regra(nome, formula, **estilo):
        letra = L(nome)
        ws.conditional_formatting.add(f"{letra}2:{letra}{ultima}", FormulaRule(formula=[formula(letra)], **estilo))

    for prioridade, (fundo, fonte) in COR_PRIORIDADE.items():
        regra("Prioridade", lambda l: f'LEFT({l}2,{len(prioridade)})="{prioridade}"',
              **destaque(fundo, fonte, b=prioridade == "alta"))
    regra("Dias na unidade", lambda l: f'AND(ISNUMBER({l}2),{l}2>500)', **destaque("FDE8E8", "9B1C1C"))
    regra("Dias na unidade", lambda l: f'AND(ISNUMBER({l}2),{l}2>=181,{l}2<=500)', **destaque("FEF3C7", "92400E"))
    regra("Marcador", lambda l: f'RIGHT({l}2,10)="(sugerido)"', font=Font(italic=True, color="6B7280"))
    faixa = f"A2:{get_column_letter(len(VISIVEIS))}{ultima}"
    comp, resp = L("Competência"), L("Servidor responsável")
    ws.conditional_formatting.add(faixa, FormulaRule(formula=[f'AND($A2<>"",${resp}2="")'],
                                                     **destaque("FEF3C7")))
    ws.conditional_formatting.add(faixa, FormulaRule(formula=[f'${comp}2="Não"'], **destaque(COR_FORA)))
    validacao = DataValidation(type="list", formula1='"alta,média,baixa"', allow_blank=True)
    ws.add_data_validation(validacao)
    validacao.add(f"{L('Prioridade')}2:{L('Prioridade')}{ultima}")
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(VISIVEIS))}{ultima}"

    # ------------------------------------------------------------ abas gerenciais
    rng = lambda nome: f"Caixa!{L(nome)}2:{L(nome)}{ultima}"
    fim_judiciais = aba_judicial(judiciais, linhas, rng)
    aba_servidores(servidores, linhas, equipe, nomes, rng, fim_judiciais)
    fim_saidas = aba_saidas(ws_s, historico, unidade, pode_ver is None)
    aba_painel(painel, linhas, unidade, gerada, dia, rng, fim_judiciais, fim_saidas)
    aba_leia_me(info)

    for aba in wb:
        aba.page_setup.orientation = "landscape"
        aba.page_setup.fitToWidth = 1
        aba.page_setup.fitToHeight = 0
        aba.sheet_properties.pageSetUpPr.fitToPage = True
    destino = (diretorio or pasta_dia) / nome_planilha(unidade, gerada.strftime("%Y-%m-%d"))
    with caminho_atomico(destino) as temporario:
        wb.save(temporario)
    sem = sum(1 for l in linhas if "sem análise" in l["Observações"] and not l.get("_sem_dados"))
    nao_vis = sum(1 for l in linhas if l.get("_sem_dados"))
    print(f"Planilha salva em: {destino}")
    pend = sorted((l for l in linhas if "sem análise" in l["Observações"] and not l.get("_sem_dados")),
                  key=lambda l: -l["_dias"])          # não visualizados não têm documentos para analisar
    if diretorio is None and pode_ver is None:
        gravar_atomico(pasta_dia / "_sem_analise.txt",
            "# Processos na caixa sem análise (do mais antigo na unidade para o mais novo)\n"
            + "".join(f"{l['Processo']}\t{l['_pasta']}\n" for l in pend))
    print(f"  {len(linhas)} processo(s) na unidade, {len(sairam)} saíram, {sem} ainda sem análise"
          + (f", {nao_vis} não visualizados ou sem coleta" if nao_vis else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
