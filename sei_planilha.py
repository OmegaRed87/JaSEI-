#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_planilha.py - Monta a planilha da caixa do SEI (sem IA, sem custo).

Abas:
  Painel             quantos processos estão na unidade, faixas de dias, prioridades e
                     os processos mais problemáticos
  Caixa              um processo por linha (dados do SEI + análise do Claude Code)
  Saíram da unidade  processos enviados, concluídos ou sobrestados desde a última coleta,
                     com quem fez e quando
  Leia-me            como cada coluna é calculada

Fontes: dados.json e estado/ (sei_caixa.py) e analise.json (Claude Code, /analisar-caixa).

Uso:
  python sei_planilha.py              a caixa de agora: a coleta mais recente de CADA processo
                                      (uma varredura de um processo só não esconde os outros)
  python sei_planilha.py AAAA-MM-DD   só os processos coletados naquele dia (histórico)
Saída: ~/sei_coleta/caixa/<dia mais recente>/planilha_caixa_<dia>.xlsx
Grava também _sem_analise.txt (processos na caixa ainda sem análise, do mais antigo na
unidade para o mais novo), usado por /analisar pendentes.
"""
from sei_arquivo import caminho_atomico, gravar_atomico
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.formatting.rule import ColorScaleRule, FormulaRule
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
import sei_unidades
from sei_visibilidade import CAMPO_SERVIDORES_DONO, limpar_dados

BASE = Path.home() / "sei_coleta"
DIAS_NOVO = 7      # autuado há até N dias  -> "Novo"
DIAS_RECEM = 3     # chegou à unidade há até N dias -> "Recém-chegado"
CLASSIFICACOES = [
    "Análise/aprovação de projeto",
    "Aditivo / reprogramação contratual", "Elaboração de estudo, projeto ou termo de referência",
    "Diligência de órgão de controle", "Vistoria / laudo técnico", "Manifestação técnica / informação",
    "Não é competência da unidade (encaminhar)", "Ciência / arquivamento", "Outros"]

# Ordem definida pelo usuário
COLUNAS = [("Processo", 21), ("Situação", 18), ("Andamento", 30), ("Classificação", 24), ("Prioridade", 11),
           ("Origem", 32), ("Autuação", 11), ("Dias de tramitação", 11), ("Chegada na unidade", 15),
           ("Dias na unidade", 10), ("Tempo na unidade", 20), ("Enviado por (unidade)", 26),
           ("Enviado por (usuário)", 26), ("Atribuído a", 26), ("Atribuído por", 24), ("Atribuído desde", 15),
           ("Dias atribuído", 10), ("Histórico de atribuição", 40), ("Pedido", 50),
           ("Sugestão de resposta", 55), ("Fundamentação", 35), ("Competência", 26),
           ("Competência da GEREST", 22), ("Pendências", 38),
           ("Confiança", 16), ("Documentos", 42), ("Observações", 28), ("Palavras-chave", 34),
           ("Situação na GEREST", 40)]
FORMULAS_DA_LINHA = {i for i, (nome, _) in enumerate(COLUNAS, 1)        # colunas com fórmula nossa em cada linha
                     if nome in ("Situação", "Dias de tramitação", "Dias na unidade", "Tempo na unidade", "Dias atribuído")}

FONTE = Font(name="Arial", size=10)
NEGRITO = Font(name="Arial", size=10, bold=True)
CAB = Font(name="Arial", size=10, bold=True, color="FFFFFF")
FUNDO_CAB = PatternFill("solid", start_color="1F4E78")
FUNDO_SECAO = PatternFill("solid", start_color="DDEBF7")
BORDA = Border(bottom=Side(style="thin", color="D9D9D9"), right=Side(style="hair", color="E7E6E6"))
TOPO = Alignment(wrap_text=True, vertical="top")
ALTURA_LINHA = 48               # linhas com altura fixa: a planilha fica legível; o texto inteiro aparece ao clicar
# cores (fundo, fonte) por prioridade e destaques
COR_PRIORIDADE = {"alta": ("FFC7CE", "9C0006"), "média": ("FFEB9C", "9C5700"), "baixa": ("C6EFCE", "006100")}
COR_FORA = "FCE4D6"             # processo fora da competência da GEREST
COR_ZEBRA = "F6F8FB"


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
            return _ler_analise(arq), ""
        except Exception:                          # arquivo truncado/ilegível = sem análise (como sei_resumo.ler_json)
            return {}, "sem análise"
    if novidade in ("sem mudança", "sem andamento"):
        for anterior in sorted((p for p in (sei_unidades.raiz() / "caixa").iterdir() if p.is_dir() and p.name < dia), reverse=True):
            arq = anterior / pasta_proc.name / "analise.json"
            if arq.exists():
                try:
                    return _ler_analise(arq), f"análise de {anterior.name}"
                except Exception:
                    continue
    return {}, "sem análise"


def estilizar_tabela(ws, ncol, nlin, cor_aba=None):
    """Cabeçalho alto e centralizado, linhas alternadas, zoom e cor da aba."""
    ws.row_dimensions[1].height = 34
    for c in ws[1][:ncol]:
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    if nlin >= 2:
        faixa = f"A2:{get_column_letter(ncol)}{nlin}"
        ws.conditional_formatting.add(faixa, FormulaRule(formula=["MOD(ROW(),2)=0"],
                                                          fill=PatternFill("solid", start_color=COR_ZEBRA)))
    ws.sheet_view.zoomScale = 90
    if cor_aba:
        ws.sheet_properties.tabColor = cor_aba


def cabecalho(ws, colunas, linha=1):
    for i, (nome, largura) in enumerate(colunas, 1):
        c = ws.cell(row=linha, column=i, value=nome)
        c.font, c.fill = CAB, FUNDO_CAB
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.row_dimensions[linha].height = 32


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


def historico_de_saidas():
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
        if (pasta / "dados.json").exists() and not x.get("data_chegada"):
            try:
                r = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
                x.setdefault("tipo", r.get("tipo", ""))
                x["data_chegada"] = r.get("data_chegada", "")
                x.setdefault("remetente_unidade", r.get("remetente_unidade", ""))
            except Exception:
                pass
        if (pasta / "analise.json").exists() and not x.get("classificacao"):
            try:
                a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
                x["classificacao"], x["pedido"] = a.get("classificacao", ""), a.get("pedido", "")
            except Exception:
                pass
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

    linhas, unidade = [], ""
    for arq in arquivos:
        try:
            r = json.loads(arq.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"Aviso: {arq} ilegível ({e}); pulado.")
            continue
        if pode_ver is not None and not pode_ver(r.get("numero")):
            continue
        unidade = unidade or r.get("unidade", "")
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
        linhas.append({
            "Situação na GEREST": producao_gerest_texto(r, a),
            "Palavras-chave": ", ".join(chaves),
            "Processo": r["numero"], "Andamento": r.get("andamento_status", ""),
            "Classificação": texto(a.get("classificacao")), "Prioridade": prioridade_texto(r, a),
            "Autuação": data(r.get("data_autuacao", ""), "%d/%m/%Y"),
            "Chegada na unidade": data(r.get("data_chegada", ""), "%d/%m/%Y %H:%M"),
            "Origem": "\n".join(x for x in (r.get("origem_orgao", ""), com_nome(r.get("origem_unidade", ""),
                                                                              r.get("origem_unidade_nome", ""))) if x),
            "Atribuído a": (r.get("atribuicao", {}).get("atribuido_a") or r.get("atribuicao", {}).get("situacao", "")
                            or r.get("atribuido_a", "")),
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
    linhas.sort(key=lambda x: x["_dias"], reverse=True)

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
    historico = historico_de_saidas()      # acumulado, para a aba "Saíram da unidade"

    if pode_ver is not None:
        linhas = limpar_dados(linhas, pode_ver)
        for l in linhas:
            atribuido = l["Atribuído a"]
            l["Atribuído a"] = ("Com atribuição" if atribuido and not atribuido.startswith("Sem atribuição")
                               else "Sem atribuição")
            for campo in ("Atribuído por", "Atribuído desde", "Histórico de atribuição", "Enviado por (usuário)"):
                l[campo] = ""

        sairam = limpar_dados([x for x in sairam if pode_ver(x.get("numero"))], pode_ver)
        historico = limpar_dados([x for x in historico if pode_ver(x.get("numero"))], pode_ver)

    wb = Workbook()
    painel = wb.active
    painel.title = "Painel"
    ws = wb.create_sheet("Caixa")
    ws_s = wb.create_sheet("Saíram da unidade")
    info = wb.create_sheet("Leia-me")

    # ------------------------------------------------------------ aba Caixa
    pos = {nome: i + 1 for i, (nome, _) in enumerate(COLUNAS)}
    L = lambda nome: get_column_letter(pos[nome])
    unidade = sei_unidades.ativa()
    # COLUNAS mantém as chaves usadas nas linhas e fórmulas. Só o cabeçalho usa a sigla ativa.
    rotulos = {"Situação na GEREST": sei_unidades.rotulo_situacao(), "Competência da GEREST": f"Competência da {unidade}"}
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
        ws.cell(row=i, column=pos["Autuação"]).number_format = "DD/MM/YYYY"
        ws.cell(row=i, column=pos["Chegada na unidade"]).number_format = "DD/MM/YYYY HH:MM"
        ws.cell(row=i, column=pos["Atribuído desde"]).number_format = "DD/MM/YYYY HH:MM"
        ws.cell(row=i, column=pos["Dias atribuído"]).number_format = "0"
        for nome in ("Dias de tramitação", "Dias na unidade"):
            ws.cell(row=i, column=pos[nome]).number_format = "0"
        ws.row_dimensions[i].height = ALTURA_LINHA
        proc = ws.cell(row=i, column=pos["Processo"])
        proc.font = Font(name="Arial", size=10, bold=True, color="1F4E78")
        prio = str(l.get("Prioridade", "")).split(" ")[0].lower()
        if prio in COR_PRIORIDADE:
            fundo, fonte = COR_PRIORIDADE[prio]
            c = ws.cell(row=i, column=pos["Prioridade"])
            c.fill, c.font = PatternFill("solid", start_color=fundo), Font(name="Arial", size=10, bold=True, color=fonte)
            c.alignment = Alignment(horizontal="center", vertical="top")
        if str(l.get("Competência da GEREST", "")).startswith("Não"):
            c = ws.cell(row=i, column=pos["Competência da GEREST"])
            c.font = Font(name="Arial", size=10, bold=True, color="C55A11")
    ultima = max(len(linhas) + 1, 2)
    estilizar_tabela(ws, len(COLUNAS), ultima, "1F4E78")
    comp = L("Competência da GEREST")
    ws.conditional_formatting.add(f"A2:{get_column_letter(len(COLUNAS))}{ultima}",
                                  FormulaRule(formula=[f'LEFT(${comp}2,3)="Não"'], stopIfTrue=True,
                                              fill=PatternFill("solid", start_color=COR_FORA)))
    for nome in ("Dias na unidade", "Dias atribuído"):
        ws.conditional_formatting.add(f"{L(nome)}2:{L(nome)}{ultima}", ColorScaleRule(
            start_type="num", start_value=0, start_color="63BE7B", mid_type="num", mid_value=15,
            mid_color="FFEB84", end_type="num", end_value=60, end_color="F8696B"))
    validacao = DataValidation(type="list", formula1='"alta,média,baixa"', allow_blank=True)
    ws.add_data_validation(validacao)
    validacao.add(f"{L('Prioridade')}2:{L('Prioridade')}{ultima}")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS))}{ultima}"

    # ------------------------------------------------------------ aba Saíram da unidade
    col_s = [("Processo", 21), ("Como saiu", 12), ("Para onde", 22), ("Data/hora", 16), ("Por (usuário)", 28),
             ("Documento da saída", 30), ("Motivo (trecho do documento)", 70), ("Na unidade desde", 15),
             ("Dias na unidade até sair", 12), ("Tempo na unidade até sair", 20), ("Tinha sido enviado por", 18),
             ("Tipo", 22), ("Classificação (última análise)", 26), ("Pedido (última análise)", 50),
             ("Detectada na coleta de", 14), ("Andamento registrado", 40)]
    cabecalho(ws_s, col_s)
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
        escrever(ws_s, i, [x["numero"], x.get("como") or x.get("acao", ""), x.get("destino", ""), quando, por if pode_ver is None else "", doc,
                           x.get("motivo", ""), chegou,
                           (quando.date() - chegou.date()).days if quando and chegou else "",
                           tempo_extenso(chegou, quando), x.get("remetente_unidade", ""), x.get("tipo", ""),
                           x.get("classificacao", ""), x.get("pedido", ""), x.get("detectada_em", ""),
                           x.get("descricao", "")])
        ws_s.cell(row=i, column=4).number_format = "DD/MM/YYYY HH:MM"
        ws_s.cell(row=i, column=8).number_format = "DD/MM/YYYY HH:MM"
    if not historico:
        ws_s.cell(row=2, column=1, value=f"Nenhuma saída registrada nos últimos {SAIDAS_DIAS} dias.").font = FONTE
    for i in range(2, len(historico) + 2):
        ws_s.row_dimensions[i].height = ALTURA_LINHA
    estilizar_tabela(ws_s, len(col_s), max(len(historico) + 1, 2), "7F7F7F")
    ws_s.freeze_panes = "B2"

    # ------------------------------------------------------------ aba Painel
    n = ultima
    rng = lambda nome: f"Caixa!{L(nome)}2:{L(nome)}{n}"
    painel.column_dimensions["A"].width = 44
    for col, larg in zip("BCDEF", (14, 12, 34, 60, 60)):
        painel.column_dimensions[col].width = larg
    painel["A1"] = f"Caixa da {unidade or 'unidade'} — coleta de {datetime.strptime(dia, '%Y-%m-%d'):%d/%m/%Y}"
    painel["A1"].font = Font(name="Arial", size=16, bold=True, color="1F4E78")
    painel.row_dimensions[1].height = 26
    painel.sheet_properties.tabColor = "548235"
    painel.sheet_view.showGridLines = False
    painel["A2"] = f"Gerado em {datetime.now():%d/%m/%Y %H:%M}. Os números se atualizam a partir da aba Caixa."
    painel["A2"].font = Font(name="Arial", size=9, italic=True)

    def secao(linha, titulo):
        c = painel.cell(row=linha, column=1, value=titulo)
        c.font, c.fill = NEGRITO, FUNDO_SECAO
        painel.cell(row=linha, column=2).fill = FUNDO_SECAO

    def indicador(linha, rotulo, formula):
        painel.cell(row=linha, column=1, value=rotulo).font = FONTE
        c = painel.cell(row=linha, column=2, value=formula)
        c.font, c.alignment = Font(name="Arial", size=11, bold=True, color="1F4E78"), Alignment(horizontal="center")
        c.border = Border(bottom=Side(style="thin", color="D9D9D9"))

    linha = 4
    secao(linha, "Situação da caixa")
    andam = rng("Andamento")
    for rotulo, formula in [
            ("Processos na unidade", f"=COUNTA({rng('Processo')})"),
            (f"Novos (autuados há até {DIAS_NOVO} dias)", f'=COUNTIF({rng("Situação")},"Novo*")'),
            (f"Recém-chegados (há até {DIAS_RECEM} dias)", f'=COUNTIF({rng("Situação")},"Recém*")'),
            ("Com andamento novo desde a última coleta",
             f'=COUNTIF({andam},"*novo(s) andamento*")+COUNTIF({andam},"Primeira coleta*")'),
            ("Saíram da unidade desde a última coleta", len(sairam)),
            (f"Fora da competência da {unidade} (encaminhar)", f'=COUNTIF({rng("Competência da GEREST")},"Não*")'),
            ("Média de dias na unidade", f'=IFERROR(ROUND(AVERAGE({rng("Dias na unidade")}),0),"")')]:
        linha += 1
        indicador(linha, rotulo, formula)

    linha += 2
    secao(linha, "Tempo na unidade")
    dn = rng("Dias na unidade")
    for rotulo, formula in [("Até 5 dias", f'=COUNTIF({dn},"<=5")'),
                            ("De 6 a 15 dias", f'=COUNTIFS({dn},">5",{dn},"<=15")'),
                            ("De 16 a 30 dias", f'=COUNTIFS({dn},">15",{dn},"<=30")'),
                            ("Mais de 30 dias", f'=COUNTIF({dn},">30")')]:
        linha += 1
        indicador(linha, rotulo, formula)

    linha += 2
    secao(linha, "Prioridade e análise")
    for rotulo, formula in [("Prioridade alta", f'=COUNTIF({rng("Prioridade")},"alta*")'),
                            ("Prioridade média", f'=COUNTIF({rng("Prioridade")},"média*")'),
                            ("Prioridade baixa", f'=COUNTIF({rng("Prioridade")},"baixa*")'),
                            ("Análise com confiança baixa", f'=COUNTIF({rng("Confiança")},"baixa*")'),
                            ("Ainda sem análise", f'=COUNTIF({rng("Observações")},"*sem análise*")')]:
        linha += 1
        indicador(linha, rotulo, formula)

    linha += 2
    secao(linha, "Atribuição na unidade")
    linha += 1
    indicador(linha, "Sem atribuição", f'=COUNTIF({rng("Atribuído a")},"Sem atribuição*")')
    servidores = sorted({l["Atribuído a"] for l in linhas if l["Atribuído a"] and
                         not l["Atribuído a"].startswith("Sem atribuição")})
    for nome in servidores if pode_ver is None else ():
        linha += 1
        indicador(linha, nome, f'=COUNTIF({rng("Atribuído a")},"{nome.replace(chr(34), "")}")')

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
        for i, v in enumerate([l["Processo"], l["Prioridade"], l["_dias"] if l["_dias"] >= 0 else "",
                               l["Classificação"], motivo, l["Pedido"][:300]], 1):
            c = painel.cell(row=linha, column=i, value=v)
            c.font, c.alignment, c.border = FONTE, TOPO, BORDA
    if not ranking:
        painel.cell(row=linha + 1, column=1, value="Nenhum processo na unidade.").font = FONTE

    # ------------------------------------------------------------ Leia-me
    notas = [
        ("Coleta", dia), ("Gerado em", datetime.now().strftime("%d/%m/%Y %H:%M")),
        ("Situação", f"Novo = autuado há até {DIAS_NOVO} dias; Recém-chegado = chegou à unidade há até "
                     f"{DIAS_RECEM} dias; senão, há quantos dias está na unidade. Fórmula: atualiza sozinha."),
        ("Andamento", "Se houve movimentação desde a coleta anterior. Sem andamento = nada foi baixado e a "
                      "análise anterior foi mantida."),
        ("Dias", "Fórmulas HOJE() − data. Dias na unidade contam desde a última remessa de outra unidade."),
        ("Tempo na unidade", "O mesmo período em anos, meses e dias, contado desde a data de chegada."),
        ("Atribuição", "Só eventos da nossa unidade na passagem atual: a quem está atribuído, quem atribuiu, desde "
                       "quando, e o histórico (reatribuições e remoções). Mudar só a atribuição não gera novo PDF."),
        ("Origem", "Órgão onde o processo foi criado (cabeçalho do primeiro documento) e a unidade que o autuou."),
        ("Documentos", "Total, lidos e, para cada documento não lido, o motivo: sem assinatura (só a unidade "
                       "geradora vê), cancelado, excluído, digitalizado ou formato não legível."),
        ("Pedido", "Começa pelo documento que contém o pedido, no formato 'Tipo nº/ano (número SEI), de "
                   "dd/mm/aaaa', para localizar direto no SEI."),
        ("Classificação, provável resposta...", "Rascunho do Claude Code a partir dos documentos e das normas "
                                                "da pasta 'normas'. Conferir sempre antes de usar."),
        ("Saíram da unidade", f"Saídas dos últimos {SAIDAS_DIAS} dias (enviados, concluídos ou sobrestados): como, "
                              f"para onde, quando, por quem e o documento da {unidade} que justificou a saída, com um "
                              "trecho do texto. Cada saída é pesquisada uma vez só, na leitura da caixa em que é notada."),
        ("Mais problemáticos", "Ordenados por prioridade, dias na unidade, confiança baixa, documentos sem "
                               "acesso e ausência de análise."),
        (f"Competência da {unidade}", "Sim, Não (encaminhar a…) ou Em parte, pela análise do Claude com base nos regimentos. "
                                  "Linhas fora da competência ficam em laranja."),
        ("Cores", "Prioridade: vermelho alta, amarelo média, verde baixa. Dias na unidade e dias atribuído: verde até "
                  "15 dias, amarelo perto de 15, vermelho a partir de 60."),
        ("Corrigir uma análise", "No Já SEI!, no cartão do processo, toque em 📝 Corrigir a análise. A correção vale para a próxima "
                                 "análise e entra na lista de aprendizados que o Claude consulta."),
        ("Sem análise", "Mande /analisar no Já SEI! e gere a planilha de novo.")]
    for i, (k, v) in enumerate(notas, 1):
        info.cell(row=i, column=1, value=k).font = NEGRITO
        c = info.cell(row=i, column=2, value=v)
        c.font, c.alignment = FONTE, TOPO
    info.column_dimensions["A"].width = 34
    info.column_dimensions["B"].width = 100

    destino = (diretorio or pasta_dia) / f"planilha_caixa_{dia}.xlsx"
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
