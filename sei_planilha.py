#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_planilha.py - Monta a planilha da caixa do SEI (sem IA, sem custo).

Abas:
  Painel             quantos processos estão na unidade, faixas de dias, prioridades e
                     os processos mais problemáticos
  Caixa              um processo por linha (dados do SEI + análise do Claude Code)
  Servidores         carga e último andamento de cada responsável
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

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.formatting.rule import CellIsRule, DataBarRule, FormulaRule
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.hyperlink import Hyperlink
import sei_unidades
from sei_resumo import data_flex, estado_do_processo, ler_json, listagem_mais_nova, somente_registros_distribuicao, tem_analise
from sei_visibilidade import CAMPO_SERVIDORES_DONO, limpar_dados

BASE = Path.home() / "sei_coleta"
DIAS_NOVO = 7      # autuado há até N dias  -> "Novo"
DIAS_RECEM = 3     # chegou à unidade há até N dias -> "Recém-chegado"
CLASSIFICACOES = [
    "Análise/aprovação de projeto",
    "Aditivo / reprogramação contratual", "Elaboração de estudo, projeto ou termo de referência",
    "Diligência de órgão de controle", "Vistoria / laudo técnico", "Manifestação técnica / informação",
    "Não é competência da unidade (encaminhar)", "Ciência / arquivamento", "Outros"]

PRIMEIRAS = [("Processo", 23), ("Servidor responsável", 32), ("Pedido (em poucas palavras)", 40), ("Origem", 22),
             ("Marcador", 22)]

COLUNAS = PRIMEIRAS + [
    ("Situação", 21), ("Andamento", 28), ("Classificação", 24), ("Prioridade", 16),
    ("Autuação", 13), ("Dias de tramitação", 15), ("Chegada na unidade", 16),
    ("Dias na unidade", 14), ("Tempo na unidade", 22),
    ("Enviado por (unidade)", 26), ("Enviado por (usuário)", 26), ("Atribuído por", 24),
    ("Atribuído desde", 15), ("Dias atribuído", 13), ("Histórico de atribuição", 40), ("", 3),
    *((nome, 45) for nome in ("Pedido", "Sugestão de resposta", "Fundamentação", "Competência",
                               "Competência da GEREST", "Pendências", "Confiança", "Documentos",
                               "Observações", "Palavras-chave", "Situação na GEREST")),
]
FORMULAS_DA_LINHA = {i for i, (nome, _) in enumerate(COLUNAS, 1)        # colunas com fórmula nossa em cada linha
                     if nome in ("Situação", "Dias de tramitação", "Dias na unidade", "Tempo na unidade", "Dias atribuído")}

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


def estilizar_tabela(ws, ncol, nlin, cor_aba=None):
    """Cabeçalho alto e centralizado, linhas alternadas, zoom e cor da aba."""
    ws.row_dimensions[1].height = 30
    ws.sheet_view.zoomScale = 90
    ws.sheet_properties.tabColor = cor_aba
    for i in range(2, nlin + 1):
        ws.row_dimensions[i].height = ALTURA_LINHA
        for c in ws[i][:ncol]:
            c.fill = PatternFill("solid", fgColor=COR_ZEBRA if i % 2 == 0 else "FFFFFF")


def cabecalho(ws, colunas, cor="1B365D"):
    for i, (nome, largura) in enumerate(colunas, 1):
        c = ws.cell(row=1, column=i, value=nome)
        c.font, c.fill = CAB, PatternFill("solid", fgColor=cor)
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.row_dimensions[1].height = 30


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
    return f"{matricula} - {nome}" if nome else matricula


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
        "Origem": "\n".join(x for x in (dados.get("origem_orgao", ""),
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
JUDICIAL = re.compile(r"judici|tribunal de justi|\bvara\b|ju[ií]z(a|o)?\b|minist[ée]rio p[úu]blico|promotor|\bMP-?GO\b|"
                      r"\bPJUD\b|mandado de seguran|a[çc][ãa]o civil p[úu]blica", re.I)
MOTIVOS_JUDICIAIS = {"decisao_prazo", "multa_diaria", "mp_prazo"}


INTERESSADO_JUDICIAL = re.compile(r"Interessado:\s*(?:o |a |os |as )?(?:\d+ª )?(?:Minist[ée]rio P[úu]blico|MP|Promotoria|Tribunal|"
                                  r"Ju[ií]z|PGM/PJUD|Procuradoria|Defensoria|Poder Judici)", re.I)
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
    pe = a.get("prazo_externo") if isinstance(a.get("prazo_externo"), dict) else {}
    pistas = " ".join(str(x or "") for x in (pe.get("orgao"), r.get("tipo"), r.get("especificacao"),
                                             " ".join(r.get("marcadores") or []), a.get("documento_pedido")))
    pedido = str(a.get("pedido") or "")
    interessado = pedido.split("Chefia", 1)[0]
    if not (a.get("prioridade_motivo") in MOTIVOS_JUDICIAIS or JUDICIAL.search(pistas) or INTERESSADO_JUDICIAL.search(pedido)):
        return None
    return {"orgao": pe.get("orgao") or orgao_judicial(interessado, pistas, pedido),
            "prazo": data(pe.get("prazo") or "", "%Y-%m-%d"), "multa": pe.get("multa_diaria")}


def aba_judicial(ws, linhas):
    colunas = [("Processo", 23), ("Pedido", 44), ("Órgão que pediu", 38), ("Servidor responsável", 34), ("Prazo", 22)]
    cabecalho(ws, colunas, "7F1D1D")
    hoje = datetime.now()
    judiciais = [l for l in linhas if l.get("_judicial")]
    judiciais.sort(key=lambda l: (l["_judicial"]["prazo"] is None, l["_judicial"]["prazo"] or hoje, l["Processo"]))
    for i, l in enumerate(judiciais, 2):
        j = l["_judicial"]
        if j["prazo"]:
            prazo = f"{j['prazo']:%d/%m/%Y}" + (" (vencido)" if j["prazo"].date() < hoje.date() else "")
        else:
            prazo = "Sem prazo definido"
        if j.get("multa"):
            prazo += f" · multa diária de R$ {j['multa']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        sobre = l["Pedido (em poucas palavras)"] or l.get("_assunto") or l.get("Classificação") or ""
        escrever(ws, i, [l["Processo"], sobre, j["orgao"], l["Servidor responsável"] or "Sem responsável", prazo])
        if j["prazo"] and j["prazo"].date() < hoje.date():
            ws.cell(row=i, column=5).font = Font(name="Calibri", size=10, bold=True, color="B91C1C")
    fim = len(judiciais) + 1
    estilizar_tabela(ws, len(colunas), max(fim, 2), "7F1D1D")
    if not judiciais:
        escrever(ws, 2, ["Nenhum processo judicial na caixa."])
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:E{max(fim, 2)}"


def aba_servidores(ws, linhas, equipe, nomes, rng):
    # 11/12/2026 (dono): Área = Infraestrutura/Civil, Especialidade ao lado; sem prioridade nem 500 dias.
    colunas = [("Servidor", 34), ("Área", 16), ("Especialidade", 34), ("Atribuídos", 12), ("Trabalhando agora", 60)]
    cabecalho(ws, colunas, "2E7D32")
    grupos = defaultdict(list)
    for linha in linhas:
        if linha["_matricula"]:
            grupos[linha["_matricula"]].append(linha)
    responsavel, processo = rng("Servidor responsável"), rng("Processo")
    escrever(ws, 2, ["— Sem responsável (aguardando distribuição) —", "", "",
                     f'=COUNTIFS({processo},"<>",{responsavel},"")'], {4})
    todos = sorted(equipe.keys() | grupos.keys(),
                   key=lambda m: (-len(grupos[m]), nome_servidor(m, nomes).casefold()))
    for i, matricula in enumerate(todos, 3):
        pessoa = equipe.get(matricula, {})
        candidatos = [l for l in grupos[matricula] if not fora_do_trabalho(l)]
        recentes = [l for l in candidatos if l["_ultimo_andamento"]]
        atual = max(recentes, key=lambda l: l["_ultimo_andamento"], default=None)
        if atual is None and candidatos:        # sem andamento dele: o mais urgente; empate, o que chegou por último
            atual = min(candidatos, key=lambda l: (ordem_prioridade(l), -(l["Chegada na unidade"].timestamp()
                                                                          if l.get("Chegada na unidade") else 0)))
        trabalhando = "Sem processo atribuído"
        if atual:
            # sem resumo do pedido: o assunto do SEI (tipo - especificação); nunca "Não informado" (dono, 11/12/2026)
            sobre = atual["Pedido (em poucas palavras)"] or atual.get("_assunto") or atual.get("Classificação") or "assunto não registrado no SEI"
            trabalhando = f"{atual['Processo']} — {sobre}"
        if pessoa.get("usa_sei") is False:
            trabalhando = f"{trabalhando} (não usa o SEI)"
        escrever(ws, i, [nome_servidor(matricula, nomes), pessoa.get("area", "") if pessoa else "Fora da equipe",
                         pessoa.get("especialidade", ""), f"=COUNTIF({responsavel},A{i})", trabalhando], {4})
    fim = len(todos) + 2
    estilizar_tabela(ws, len(colunas), fim + 1, "2E7D32")
    for c in ws[2]:
        c.fill = PatternFill("solid", fgColor="FEF3C7")
        c.font = Font(name="Calibri", size=10, bold=True, color="92400E")
    escrever(ws, fim + 1, ["Total", "", "", f"=SUM(D2:D{fim})"], {4})
    for c in ws[fim + 1]:
        c.font = NEGRITO
    if todos:
        faixa = f"D3:D{fim}"
        ws.conditional_formatting.add(faixa, CellIsRule(operator="equal", formula=["0"], **destaque("E6F4EA")))
        ws.conditional_formatting.add(faixa, DataBarRule(start_type="num", start_value=0, end_type="max", color="93C5FD"))
    ws.freeze_panes = "B3"
    ws.auto_filter.ref = f"A1:E{fim}"


def escrever(ws, linha, valores, formulas=()):
    """formulas: colunas (1 = primeira) que levam fórmula nossa. Texto vindo do SEI que começa com "=" fica
    texto: o openpyxl gravava como fórmula (auditoria agy rodada 1, A5)."""
    for i, v in enumerate(valores, 1):
        c = ws.cell(row=linha, column=i, value=v)
        if isinstance(v, str) and v.startswith("=") and i not in formulas:
            c.data_type = "s"
        c.font, c.border, c.alignment = FONTE, BORDA, TOPO


def tempo_extenso(inicio, fim):
    """'1 ano, 2 meses e 5 dias' entre duas datas."""
    if not inicio or not fim:
        return ""
    a, b = inicio.date(), fim.date()
    meses = (b.year - a.year) * 12 + b.month - a.month - (1 if b.day < a.day else 0)
    ref_ano, ref_mes = a.year + (a.month - 1 + meses) // 12, (a.month - 1 + meses) % 12 + 1
    import calendar
    dia_ref = min(a.day, calendar.monthrange(ref_ano, ref_mes)[1])
    dias = (b - a.__class__(ref_ano, ref_mes, dia_ref)).days
    anos, meses = divmod(meses, 12)
    partes = [f"{anos} ano{'s' if anos != 1 else ''}"] if anos else []
    partes += [f"{meses} {'mês' if meses == 1 else 'meses'}"] if meses else []
    partes += [f"{dias} dia{'s' if dias != 1 else ''}"] if dias or not partes else []
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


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


def gravidade(l):
    """Pontuação para listar os processos mais problemáticos e o motivo de cada um."""
    prio = (l["Prioridade"] or "").split(" ")[0].lower()
    dias = l["_dias"] if l["_dias"] >= 0 else 0
    pontos = {"alta": 90, "média": 60, "media": 60, "baixa": 30}.get(prio, 50) + min(dias, 90)
    motivos = [f"{dias} dias na unidade"] if dias else []
    if prio:
        motivos.insert(0, f"prioridade {prio}")
    if (l["Confiança"] or "").lower().startswith("baixa"):
        pontos += 15
        motivos.append("análise com confiança baixa")
    if l["_fora"]:
        pontos += 5 * l["_fora"]
        motivos.append(f"{l['_fora']} {'documento' if l['_fora'] == 1 else 'documentos'} sem acesso")
    if "sem análise" in l["Observações"]:
        pontos += 10
        motivos.append("ainda sem análise")
    if l["Pendências"]:
        motivos.append(f"{l['Pendências'].count('•') or 1} {'pendência' if (l['Pendências'].count('•') or 1) == 1 else 'pendências'}")
    return pontos, "; ".join(motivos)


def producao_gerest_texto(r, a):
    """Mesmo texto do robô (Situação na GEREST), sem depender dele se faltar."""
    try:
        import sei_resumo
        return (sei_resumo.situacao_gerest(r, a) or {}).get("resumo", "")
    except Exception:
        return ""


def competencia_texto(r, a):
    try:
        import sei_resumo
        fora = sei_resumo.fora_da_competencia(a)
        if fora:
            return f"Não — encaminhar a {fora}"
        v = str((a or {}).get("competencia_gerest", "")).lower()
        return "Sim" if v.startswith("s") else ("Em parte" if "parte" in v else "")
    except Exception:
        return ""


def prioridade_texto(r, a):
    try:
        import sei_resumo
        return sei_resumo.prioridade_de(a, r)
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


def historico_de_saidas(nomes=None, catalogo=()):
    """Todas as saídas registradas em estado/ (uma por processo), dos últimos SAIDAS_DIAS dias,
    da mais recente para a mais antiga. Completa o que faltar com a última coleta do processo."""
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
        if quando and (datetime.now() - quando).days > SAIDAS_DIAS:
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
        lista.append(x)
    lista.sort(key=lambda x: x["_quando"] or datetime.min, reverse=True)
    return lista


def main(*, pode_ver=None, diretorio=None, argv=None):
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

    try:                                   # palavras-chave: Claude Code + lista monitorada + contratos
        import sei_busca
        indice = sei_busca.atualizar_indice() if pode_ver is None else sei_busca.carregar_indice()
        indice_busca = indice.get("processos", {})
    except Exception as e:
        print(f"Aviso: palavras-chave indisponíveis ({e}).")
        sei_busca, indice_busca = None, {}

    gerada = datetime.now()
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
        fora = sum(1 for d in docs if d["tipo"] in ("fora_do_pdf", "sem_acesso"))
        ref, pedido = texto(a.get("documento_pedido")), texto(a.get("pedido"))
        if sei_busca:
            item = indice_busca.get(arq.parent.name)
            if not item or item.get("pasta") != str(arq.parent):
                item = sei_busca.atualizar_indice([arq.parent]).get("processos", {}).get(arq.parent.name, {})
            chaves = sei_busca.juntar_chaves(a, item)
        else:
            chaves = list(a.get("palavras_chave", []) or [])
        if not historico_dia:
            lista = listagem_mais_nova(arq.parent, r, estado_do_processo(r["numero"]))
            r.update({k: lista[k] for k in ("atribuido_a", "marcadores", "coletado_em") if k in lista})
        r = com_distribuicao(r)
        linhas.append({
            "Situação na GEREST": producao_gerest_texto(r, a),
            "Palavras-chave": ", ".join(chaves),
            **campos_do_processo(r, a, nomes, catalogo), "Andamento": r.get("andamento_status", ""),
            "_matricula": r.get("atribuido_a") or "",
            "_assunto": " - ".join(x for x in (r.get("tipo"), r.get("especificacao")) if x),
            "_judicial": info_judicial(r, a),
            "_ultimo_andamento": ultimo_andamento(r, r.get("atribuido_a"), unidade),
            "Classificação": texto(a.get("classificacao")), "Prioridade": prioridade_texto(r, a),
            "Autuação": data(r.get("data_autuacao", ""), "%d/%m/%Y"),
            "Chegada na unidade": data(r.get("data_chegada", ""), "%d/%m/%Y %H:%M"),
            "Atribuído por": r.get("atribuicao", {}).get("atribuido_por", ""),
            "Atribuído desde": data(r.get("atribuicao", {}).get("atribuido_desde", ""), "%d/%m/%Y %H:%M"),
            "Histórico de atribuição": "\n".join(x for x in (
                r.get("atribuicao", {}).get("situacao", "") if r.get("atribuicao", {}).get("atribuido_a") else "",
                r.get("atribuicao", {}).get("historico", "")) if x),
            "Enviado por (unidade)": com_nome(r.get("remetente_unidade", ""), r.get("remetente_unidade_nome", "")),
            "Enviado por (usuário)": (f"{r['remetente_nome']} ({r.get('remetente_usuario', '')})"
                                      if r.get("remetente_nome") else r.get("remetente_usuario", "")),
            "Pedido": f"{ref}: {pedido}" if ref and pedido else (ref or pedido),
            "Sugestão de resposta": sugestao_texto(a), "Fundamentação": texto(a.get("fundamentacao")),
            "Competência": texto(a.get("competencia")), "Pendências": texto(a.get("pendencias")),
            "Competência da GEREST": competencia_texto(r, a),
            "Confiança": texto(a.get("confianca")), "Documentos": descrever_documentos(docs),
            "Observações": " ".join(x for x in (
                "Gerado na unidade." if r.get("coluna") == "Gerados" else "",
                f"Atribuído a {r['atribuido_a']}." if pode_ver is None and r.get("atribuido_a") else "",
                r.get("observacao", ""), r.get("obs_datas", ""), origem) if x),
            "_dias": r["dias_na_unidade"] if isinstance(r.get("dias_na_unidade"), int) else -1, "_fora": fora,
            "_pasta": str(arq.parent), "_sem_dados": not r.get("andamentos")})
    ordem_prioridade = {"alta": 0, "média": 1, "baixa": 2}
    linhas.sort(key=lambda l: (bool(l["_matricula"]),
                               ordem_prioridade.get(l["Prioridade"].split(" ")[0].lower(), 3), -l["_dias"]))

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
    historico = historico_de_saidas(nomes, catalogo)      # acumulado, para a aba "Saíram da unidade"

    if pode_ver is not None:
        linhas = limpar_dados(linhas, pode_ver)
        for l in linhas:
            l["Servidor responsável"] = "Com atribuição" if l["_matricula"] else ""
            l["_matricula"] = l["Servidor responsável"]
            l["_ultimo_andamento"] = None
            l["_assunto"] = ""
            for campo in ("Atribuído por", "Atribuído desde", "Histórico de atribuição", "Enviado por (usuário)"):
                l[campo] = ""

        sairam = limpar_dados([x for x in sairam if pode_ver(x.get("numero"))], pode_ver)
        historico = limpar_dados([x for x in historico if pode_ver(x.get("numero"))], pode_ver)
        for x in historico:
            x["Servidor responsável"] = "Com atribuição" if x["Servidor responsável"] else ""
        equipe = {}
    # 11/12/2026 (dono): sem pedido curto (análise antiga de processo restrito, que não vai às IAs de fora), mostra o
    # tipo e a especificação do SEI. No modo restrito do servidor, _assunto já veio vazio.
    for l in linhas:
        l["Pedido (em poucas palavras)"] = l["Pedido (em poucas palavras)"] or l.get("_assunto", "")

    wb = Workbook()
    wb.properties.title = f"{unidade} {gerada:%Y-%m-%d}"
    painel = wb.active
    painel.title = "Painel"
    ws = wb.create_sheet("Caixa")
    servidores = wb.create_sheet("Servidores")
    judiciais = wb.create_sheet("Judiciais")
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
        l["Dias de tramitação"] = f'=IF({L("Autuação")}{i}="","",INT(TODAY()-INT({L("Autuação")}{i})))'
        l["Dias na unidade"] = f'=IF({L("Chegada na unidade")}{i}="","",INT(TODAY()-INT({L("Chegada na unidade")}{i})))'
        at = f"{L('Atribuído desde')}{i}"
        l["Dias atribuído"] = f'=IF({at}="","",INT(TODAY()-INT({at})))'
        ch = f"{L('Chegada na unidade')}{i}"
        h = f"INT({ch})"   # sem a hora: chegada de hoje dava #NUM! no DATEDIF (agy A1)
        l["Tempo na unidade"] = (f'=IF({ch}="","",TRIM(IF(DATEDIF({h},TODAY(),"y")>0,DATEDIF({h},TODAY(),"y")&" ano(s) ","")'
                                 f'&IF(DATEDIF({h},TODAY(),"ym")>0,DATEDIF({h},TODAY(),"ym")&" mês(es) ","")'
                                 f'&DATEDIF({h},TODAY(),"md")&" dia(s)"))')
        l["Situação"] = (f'=IF(AND({g}<>"",{g}<={DIAS_NOVO}),"Novo (autuado há "&{g}&" dia(s))",'
                         f'IF({a_}="","Na unidade",IF({a_}<={DIAS_RECEM},"Recém-chegado (há "&{a_}&" dia(s))",'
                         f'"Há "&{a_}&" dias na unidade")))')
        escrever(ws, i, [l.get(nome, "") for nome, _ in COLUNAS], FORMULAS_DA_LINHA)
        ws.cell(row=i, column=pos["Autuação"]).number_format = "dd/mm/yyyy"
        ws.cell(row=i, column=pos["Chegada na unidade"]).number_format = "dd/mm/yyyy"
        ws.cell(row=i, column=pos["Atribuído desde"]).number_format = "dd/mm/yyyy"
        ws.cell(row=i, column=pos["Dias atribuído"]).number_format = "0"
        for nome in ("Dias de tramitação", "Dias na unidade"):
            ws.cell(row=i, column=pos[nome]).number_format = "0"
        ws.row_dimensions[i].height = ALTURA_LINHA
        proc = ws.cell(row=i, column=pos["Processo"])
        proc.number_format = "@"
        proc.font = Font(name="Calibri", size=10, bold=True, color="1F4E78")
    ultima = max(len(linhas) + 1, 2)
    estilizar_tabela(ws, len(COLUNAS), ultima, "2B579A")
    for inicio, fim, cor in ((6, 14, "2B579A"), (15, 20, "3B5B7E"), (21, len(COLUNAS), "475569")):
        for i in range(inicio, fim + 1):
            ws.cell(1, i).fill = PatternFill("solid", fgColor=cor)
    agrupar(ws, 15, 20)
    agrupar(ws, 22, len(COLUNAS))

    def regra(nome, formula, **estilo):
        letra = L(nome)
        ws.conditional_formatting.add(f"{letra}2:{letra}{ultima}", FormulaRule(formula=[formula(letra)], **estilo))

    regra("Servidor responsável", lambda l: f'AND(A2<>"",{l}2="")', **destaque("FEF3C7"),
          border=Border(bottom=Side(style="thin", color="F59E0B"), left=Side(style="thin", color="F59E0B"),
                        top=Side(style="thin", color="F59E0B"), right=Side(style="thin", color="F59E0B")))
    for prioridade, (fundo, fonte) in COR_PRIORIDADE.items():
        regra("Prioridade", lambda l: f'LEFT({l}2,{len(prioridade)})="{prioridade}"',
              **destaque(fundo, fonte, b=prioridade == "alta"))
    regra("Dias na unidade", lambda l: f'AND(ISNUMBER({l}2),{l}2>500)', **destaque("FDE8E8", "9B1C1C"))
    regra("Dias na unidade", lambda l: f'AND(ISNUMBER({l}2),{l}2>=181,{l}2<=500)', **destaque("FEF3C7", "92400E"))
    regra("Marcador", lambda l: f'RIGHT({l}2,10)="(sugerido)"', font=Font(italic=True, color="6B7280"))
    comp = L("Competência da GEREST")
    ws.conditional_formatting.add(f"A2:{get_column_letter(len(COLUNAS))}{ultima}",
                                  FormulaRule(formula=[f'LEFT(${comp}2,3)="Não"'],
                                              fill=PatternFill("solid", fgColor=COR_FORA)))
    validacao = DataValidation(type="list", formula1='"alta,média,baixa"', allow_blank=True)
    ws.add_data_validation(validacao)
    validacao.add(f"{L('Prioridade')}2:{L('Prioridade')}{ultima}")
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS))}{ultima}"

    # ------------------------------------------------------------ aba Saíram da unidade
    col_s = PRIMEIRAS + [("Data de saída", 16), ("Destino", 22), ("Dias na unidade", 14),
                         ("Como saiu", 14), ("Por (usuário)", 28), ("Documento da saída", 30),
                         ("Na unidade desde", 16), ("Tempo na unidade até sair", 22),
                         ("Tinha sido enviado por", 22), ("Tipo", 22), ("Classificação (última análise)", 26),
                         ("Motivo (trecho do documento)", 45), ("Pedido (última análise)", 45),
                         ("Detectada na coleta de", 18), ("Andamento registrado", 45)]
    cabecalho(ws_s, col_s, "475569")
    for i, x in enumerate(historico, 2):
        quando = x["_quando"]
        chegou = data(x.get("data_chegada", ""), "%d/%m/%Y %H:%M")
        por = x.get("usuario_nome") or ""
        por = f"{por} ({x['usuario']})" if por and x.get("usuario") else (por or x.get("usuario", ""))
        if re.fullmatch(r"\d{6,9}", (x.get("documento") or "").strip()):   # número solto: não era da árvore
            x = {**x, "documento": "", "documento_data": "",
                 "motivo": f"saída sem documento oficial da {unidade} (tramitado sem despacho da unidade)"}
        doc = x.get("documento", "")
        if doc and x.get("documento_data"):
            doc += f", de {x['documento_data']}"
        escrever(ws_s, i, [*(x.get(nome, "") for nome, _ in PRIMEIRAS), quando, x.get("destino", ""),
                           (quando.date() - chegou.date()).days if quando and chegou else "",
                           x.get("como") or x.get("acao", ""), por if pode_ver is None else "", doc, chegou,
                           tempo_extenso(chegou, quando), x.get("remetente_unidade", ""), x.get("tipo", ""),
                           x.get("classificacao", ""), x.get("motivo", ""), x.get("pedido", ""),
                           x.get("detectada_em", ""), x.get("descricao", "")])
        ws_s.cell(i, 1).number_format = "@"
        for col in (6, 12):
            ws_s.cell(i, col).number_format = "dd/mm/yyyy"
    fim_saidas = max(len(historico) + 1, 2)
    estilizar_tabela(ws_s, len(col_s), fim_saidas, "607D8B")
    agrupar(ws_s, 17, len(col_s))
    ws_s.freeze_panes = "B2"
    ws_s.auto_filter.ref = f"A1:{get_column_letter(len(col_s))}{fim_saidas}"

    # ------------------------------------------------------------ aba Painel
    n = ultima
    rng = lambda nome: f"Caixa!{L(nome)}2:{L(nome)}{n}"
    aba_servidores(servidores, linhas, equipe, nomes, rng)
    aba_judicial(judiciais, linhas)
    painel.column_dimensions["A"].width = 44
    for col, larg in zip("BCDEF", (14, 12, 34, 60, 60)):
        painel.column_dimensions[col].width = larg
    painel.merge_cells("A1:F1")
    painel["A1"] = f"Caixa de processos — {unidade}"
    painel["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    painel["A1"].fill = PatternFill("solid", fgColor="1B365D")
    painel.row_dimensions[1].height = 26
    painel.sheet_properties.tabColor = "1B365D"
    painel.sheet_view.showGridLines = False
    painel["A2"] = f"Gerado em {gerada:%d/%m/%Y %H:%M} · Coleta de {datetime.strptime(dia, '%Y-%m-%d'):%d/%m/%Y}"
    painel["A2"].font = FONTE
    for celula, aba in (("C2", "Caixa"), ("D2", "Servidores")):
        painel[celula] = aba
        painel[celula].hyperlink = Hyperlink(ref=celula, location=f"'{aba}'!A1", display=aba)
        painel[celula].font = Font(name="Calibri", size=10, color="2B579A", underline="single")

    def secao(linha, titulo):
        c = painel.cell(row=linha, column=1, value=titulo)
        c.font, c.fill = NEGRITO, FUNDO_SECAO
        painel.cell(row=linha, column=2).fill = FUNDO_SECAO

    def indicador(linha, rotulo, formula):
        painel.cell(row=linha, column=1, value=rotulo).font = FONTE
        c = painel.cell(row=linha, column=2, value=formula)
        c.font, c.alignment = Font(name="Calibri", size=11, bold=True, color="1F4E78"), Alignment(horizontal="center")
        c.border = Border(bottom=Side(style="thin", color="D9D9D9"))

    linha = 4
    secao(linha, "Situação da caixa")
    andam = rng("Andamento")
    proc, serv, marc, dn = (rng(nome) for nome in ("Processo", "Servidor responsável", "Marcador", "Dias na unidade"))
    for rotulo, formula in [
            ("Total na caixa", f'=COUNTIF({proc},"<>")'),
            ("Sem responsável", f'=COUNTIFS({proc},"<>",{serv},"")'),
            ("Sem marcador", f'=COUNTIFS({proc},"<>",{marc},"")+COUNTIF({marc},"*(sugerido)")'),
            ("Prioridade alta", f'=COUNTIF({rng("Prioridade")},"alta*")'),
            ("Mais de 500 dias na unidade", f'=COUNTIF({dn},">500")'),
            (f"Novos (autuados há até {DIAS_NOVO} dias)", f'=COUNTIF({rng("Situação")},"Novo*")'),
            (f"Recém-chegados (há até {DIAS_RECEM} dias)", f'=COUNTIF({rng("Situação")},"Recém*")'),
            ("Com andamento novo desde a última coleta",
             f'=COUNTIF({andam},"*novo(s) andamento*")+COUNTIF({andam},"Primeira coleta*")'),
            ("Saíram da unidade desde a última coleta", len(sairam)),
            (f"Fora da competência da {unidade} (encaminhar)", f'=COUNTIF({rng("Competência da GEREST")},"Não*")'),
            ("Média de dias na unidade", f'=IFERROR(ROUND(AVERAGE({rng("Dias na unidade")}),0),"")')]:
        linha += 1
        indicador(linha, rotulo, formula)

    painel.conditional_formatting.add("B6", CellIsRule(operator="greaterThan", formula=["0"], **destaque("FEF3C7")))
    painel.conditional_formatting.add("B8", CellIsRule(operator="greaterThan", formula=["0"],
                                                      **destaque("FDE8E8", "9B1C1C", b=True)))
    linha += 2
    secao(linha, "Tempo na unidade")
    inicio = linha + 1
    for rotulo, baixo, alto in (("0–30 dias", 0, 30), ("31–180 dias", 31, 180), ("181–500 dias", 181, 500)):
        linha += 1
        indicador(linha, rotulo, f'=COUNTIFS({dn},">={baixo}",{dn},"<={alto}",{dn},"<>")')
    linha += 1
    indicador(linha, "Mais de 500 dias", f'=COUNTIF({dn},">500")')
    painel.conditional_formatting.add(f"B{inicio}:B{linha}", DataBarRule(start_type="num", start_value=0,
                                                                         end_type="max", color="2B579A"))

    linha += 2
    secao(linha, "Prioridade e análise")
    for rotulo, formula in [("Prioridade média", f'=COUNTIF({rng("Prioridade")},"média*")'),
                            ("Prioridade baixa", f'=COUNTIF({rng("Prioridade")},"baixa*")'),
                            ("Análise com confiança baixa", f'=COUNTIF({rng("Confiança")},"baixa*")'),
                            ("Ainda sem análise", f'=COUNTIF({rng("Observações")},"*sem análise*")')]:
        linha += 1
        indicador(linha, rotulo, formula)

    linha += 2
    secao(linha, "Marcadores mais frequentes")
    contagem = Counter(m for l in linhas if not l["Marcador"].endswith(" (sugerido)")
                       for m in l["Marcador"].split(", ") if m)
    for nome, _ in sorted(contagem.items(), key=lambda item: (-item[1], item[0].casefold()))[:8]:
        linha += 1
        # Delimitadores evitam contar nomes que são partes de outros marcadores.
        criterio = nome.replace("~", "~~").replace("*", "~*").replace("?", "~?").replace('"', '""')
        indicador(linha, nome, f'=COUNTIF({marc},"{criterio}")+COUNTIF({marc},"{criterio}, *")'
                  f'+COUNTIF({marc},"*, {criterio}")+COUNTIF({marc},"*, {criterio}, *")')
        if nome.startswith("="):
            painel.cell(linha, 1).data_type = "s"

    linha += 2
    secao(linha, "Por classificação")
    for cl in CLASSIFICACOES:
        linha += 1
        indicador(linha, cl, f'=COUNTIF({rng("Classificação")},"{cl}")')

    linha += 2
    secao(linha, "Processos mais problemáticos (na data da coleta)")
    for col in "CDEF":
        painel[f"{col}{linha}"].fill = FUNDO_SECAO
    linha += 1
    for i, rot in enumerate(["Processo", "Prioridade", "Dias", "Classificação", "Por que está na lista", "Pedido"], 1):
        c = painel.cell(row=linha, column=i, value=rot)
        c.font, c.fill = CAB, FUNDO_CAB
    ranking = sorted(((gravidade(l), l) for l in linhas), key=lambda x: x[0][0], reverse=True)[:10]
    for (pontos, motivo), l in ranking:
        linha += 1
        escrever(painel, linha, [l["Processo"], l["Prioridade"], l["_dias"] if l["_dias"] >= 0 else "",
                                 l["Classificação"], motivo, l["Pedido"][:300]])
    if not ranking:
        painel.cell(row=linha + 1, column=1, value="Nenhum processo na unidade.").font = FONTE

    # ------------------------------------------------------------ Leia-me
    notas = [
        ("Data de referência", f"Coleta de {datetime.strptime(dia, '%Y-%m-%d'):%d/%m/%Y}. Os dias na Caixa usam a data de hoje."),
        ("Distribuir", "Filtre Servidor responsável vazio na Caixa ou use 🗂️ Distribuir processos no Telegram."),
        ("Judiciais", "Processos do Judiciário, do Ministério Público e de defesa judicial, com o órgão, o responsável e o prazo (vencidos em vermelho). O prazo vem da análise; sem prazo nos documentos, \"Sem prazo definido\"."),
        ("Carga da equipe", "Veja na aba Servidores a área, a especialidade, o total atribuído e o processo em que cada um trabalha agora."),
        ("Colunas recolhidas", "Clique no + acima das colunas para abrir os grupos com a tramitação e os textos."),
        ("Trabalhando agora", "Processo atribuído com o andamento mais recente feito pelo próprio servidor na unidade. A fonte é a coleta do SEI."),
        ("Pedido", "O que foi pedido à unidade, em poucas palavras. O texto completo fica em \"Pedido detalhado\". Marcador com (sugerido) indica uma sugestão da análise."),
    ]
    info.sheet_properties.tabColor = "9E9E9E"
    for i, (k, v) in enumerate(notas, 1):
        info.cell(row=i, column=1, value=k).font = NEGRITO
        c = info.cell(row=i, column=2, value=v)
        c.font, c.alignment = FONTE, TOPO
    info.column_dimensions["A"].width = 34
    info.column_dimensions["B"].width = 100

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
