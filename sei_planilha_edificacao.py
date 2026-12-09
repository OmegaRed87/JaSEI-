"""Montagem, devolução e conferência do orçamento de retomada de edificação."""
from collections import defaultdict
from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from shutil import copyfile
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

from jasei import nucleo as N
from sei_catalogo_edificacao import REGIMES
from sei_texto import so_digitos

MODALIDADE = "retomada_edificacao"
IDENTIFICACAO = "_Identificação"
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro")
CENTAVO = Decimal("0.01")
ABAS_PDF = ("Orçamento", "Composições", "Memorial", "BDI", "Cronograma", "ABC", "Mapa")


def _normal(texto):
    return "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").lower())
                   if not unicodedata.combining(c)).strip()


def _numero(valor):
    if valor is None or isinstance(valor, bool):
        return None
    try:
        n = Decimal(str(valor))
        return n if n.is_finite() and n >= 0 else None
    except InvalidOperation:
        return None


def _dinheiro(n):
    return n.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _json(valor):
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, default=str)


def assinatura(valor):
    return hashlib.sha256(_json(valor).encode()).hexdigest()


def _mes_da_pasta(nome):
    iso = re.search(r"(20\d{2})[-_. ](0[1-9]|1[0-2])\b", nome)
    if iso:
        return "-".join(iso.groups())
    mes = re.search(r"\b(" + "|".join(map(_normal, MESES)) + r")[ -]+(?:20)?(\d{2})(?!\d)", _normal(nome))
    if mes:
        return f"20{mes[2]}-{list(map(_normal, MESES)).index(mes[1]) + 1:02d}"
    return ""


def ler_bdi_civil(raiz: Path, mes_planilha: str, regime: str, modalidade: str) -> dict:
    """Lê os fatores do demonstrativo civil correspondente e conserva a origem."""
    modo = re.sub(r"[.\s]", "", _normal(modalidade))
    if regime not in REGIMES or modo not in ("pu", "global"):
        raise ValueError("Informe o regime e a modalidade P.U. ou GLOBAL do BDI civil.")
    edicoes = []
    for arquivo in Path(raiz).glob("**/*.xlsx"):
        if arquivo.name.startswith("~$"):
            continue
        mes = next((m for p in arquivo.relative_to(raiz).parts if (m := _mes_da_pasta(p))), "")
        if mes and mes_planilha and mes <= mes_planilha:
            edicoes.append((mes, arquivo))
    for mes, arquivo in sorted(edicoes, reverse=True):
        try:
            wb = load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)
        except (OSError, ValueError, BadZipFile, InvalidFileException):
            continue
        try:
            for ws in wb:
                if re.sub(r"[.\s]", "", _normal(ws.title)) != f"bdi{regime}{modo}":
                    continue
                linhas = list(ws.iter_rows(min_row=12, max_row=26, max_col=17, values_only=True))
                linha = linhas[-1]
                normal, reduzido = _numero(linha[7]), _numero(linha[15])
                if (_normal(linha[5]) != f"bdi {regime}" or _normal(linha[13]) != f"bdi reduzido {regime}"
                        or normal is None or reduzido is None or not 1 <= reduzido <= normal < 2):
                    continue
                parametros = []
                for i, valores in enumerate(linhas[:10], 12):
                    for rotulo, coluna in ((6, 7), (14, 15)):
                        if valores[rotulo] and _numero(valores[coluna]) is not None:
                            parametros.append([valores[rotulo], valores[coluna], f"{get_column_letter(coluna+1)}{i}"])
                return {"mes": mes, "normal": normal - 1, "reduzido": reduzido - 1,
                        "arquivo": str(arquivo), "aba": ws.title, "celulas": ["H26", "P26"],
                        "modalidade": modalidade, "parametros": parametros}
        finally:
            wb.close()
    return {}


def _chave_insumo(ref):
    return tuple(ref.get(k) for k in ("fonte", "mes", "categoria", "codigo", "descricao", "un"))


def _juntar_grupos(grupos):
    itens, comps, decisoes, cotacoes = {}, {}, {}, {}
    for grupo in grupos:
        ids = {}
        for cot in grupo.get("cotacoes", []):
            id_ = cot["id"]
            if cot["tipo"] == "insumo":
                # O mesmo insumo pode faltar em conjuntos diferentes de regimes em cada grupo.
                id_ = "insumo-" + assinatura(_chave_insumo(cot["referencia"]))[:24]
            ids[cot["id"]] = id_
            atual = cotacoes.setdefault(id_, {**deepcopy(cot), "id": id_, "servicos": [], "regimes": []})
            atual["servicos"] = sorted(set(atual["servicos"]) | set(cot["servicos"]))
            atual["regimes"] = [r for r in REGIMES if r in atual["regimes"] or r in cot["regimes"]]
        for chave, destino in (("itens", itens), ("composicoes", comps), ("decididos", decisoes)):
            for registro in grupo.get(chave, []):
                id_ = registro["id"]
                if id_ in destino:
                    raise ValueError(f"ID civil repetido em {chave}: {id_}.")
                registro = deepcopy(registro)
                if "cotacoes" in registro:
                    registro["cotacoes"] = list(dict.fromkeys(ids[c] for c in registro["cotacoes"]))
                destino[id_] = registro
    return itens, comps, decisoes, cotacoes


def servicos_de_apoio(info):
    """Gera serviços mensuráveis de apoio a partir de prazo e recursos declarados."""
    prazo = _numero(info.get("prazo"))
    servicos, pendencias = [], []
    for chave, grupo, unidade in (("equipe", "Administração local", "h"), ("canteiro", "Canteiro", "mês")):
        recursos = info.get(chave) or []
        validos = bool(prazo and recursos)
        for recurso in recursos:
            descricao = recurso.get("descricao")
            pessoas = _numero(recurso.get("pessoas") if chave == "equipe" else recurso.get("unidades"))
            horas = _numero(recurso.get("horas_por_mes")) if chave == "equipe" else Decimal(1)
            if not descricao or not prazo or not pessoas or not horas:
                validos = False
                continue
            id_ = "apoio-" + assinatura([chave, descricao])[:20]
            origem = {"documento": "Dados da obra", "linha": descricao}
            servicos.append({"id": id_, "bloco": "Geral", "grupo": grupo, "descricao": descricao, "un": unidade,
                             "quant": pessoas * horas * prazo, "origens": [origem],
                             "parcelas": [{"id": id_, "origem": origem, "quant": pessoas * horas * prazo,
                                           "operacao": "produto", "operandos": [horas, prazo, pessoas]}]})
        if not validos:
            pendencias.append({"id": f"apoio-{chave}", "descricao": grupo, "motivo":
                               f"Informe prazo e {'equipe com horas mensais' if chave == 'equipe' else 'recursos de canteiro'} em Dados da obra."})
    return servicos, pendencias


def _tipo_bdi(item, comp):
    tipo = item.get("bdi_tipo")
    if tipo in ("normal", "reduzido"):
        return tipo
    descricao = _normal(item["descricao"])
    instalado = bool(re.search(r"\b(instalacao|montagem|instalado|instalada)\b", descricao))
    if item.get("fornecimento_relevante") is True or (not comp and re.match(
            r"fornecimento (?:de |do |da )?(?:equipamentos?|subestacao)\b", descricao) and not instalado):
        return "reduzido"
    if item.get("fornecimento_relevante") is not False and (
            (not instalado and re.search(r"\bfornecimento\b", descricao)) or item.get("classe_bdi") in ("equipamento", "material_relevante")):
        return "a decidir"
    return "normal"


def _cotacao_do_item(item, cotacoes, regime, tipo, ref=None):
    for id_ in item.get("cotacoes", []):
        cot = cotacoes[id_]
        if cot["tipo"] != tipo or regime not in cot["regimes"]:
            continue
        if ref is None or _chave_insumo(ref) == _chave_insumo(cot["referencia"]):
            return id_
    return None


def _receita(componentes, item, cotacoes, regime):
    partes = []
    for comp in componentes:
        coef = _numero(comp["coeficiente"])
        if coef is None:
            raise ValueError("Coeficiente inválido na composição civil.")
        ref = comp.get("referencia") or {}
        preco = _numero((ref.get("precos") or {}).get(regime))
        filhos = _receita(comp["componentes"], item, cotacoes, regime) if "componentes" in comp else []
        cot_id = _cotacao_do_item(item, cotacoes, regime, "insumo", ref) if not filhos and not preco else None
        if cot_id:
            preco = _numero(cotacoes[cot_id]["preco"])
        elif not preco:
            preco = None
        if filhos:
            preco = _custo(filhos)
        partes.append((comp, coef, preco, cot_id, filhos))
    return partes


def _custo(partes):
    if any(coef and preco is None for _, coef, preco, _, _ in partes):
        return None
    return sum((coef * (preco or 0) for _, coef, preco, _, _ in partes), Decimal(0))


def _decisao_pendente(decisoes, item, tipo, motivo):
    id_ = f"{tipo}-{item['id']}"
    decisoes[id_] = {"id": id_, "servico_id": item["id"], "servico": item, "motivo": motivo}


def _aplicar_devolucoes(info, itens, cotacoes):
    aprovadas = {}
    for dev in info.get("devolucoes", []):
        papel = dev["papel"]
        aprovadas[papel] = {"origem": dev.get("origem", "devolução")}
        for id_, preco in dev["cotacoes"].items():
            if id_ in cotacoes:
                cotacoes[id_].update(preco=preco, origem=f"Devolução {papel} R{dev['rev']}")
        for id_, mudancas in dev["itens"].items():
            item = itens.get(id_)
            if not item or mudancas["base"] != _base_item(item):
                continue
            campos = mudancas["campos"]
            item.update({k: v for k, v in campos.items() if k != "preco_revisado"})
            if "preco_revisado" in campos:
                item.setdefault("precos_revisados", {})[papel] = campos["preco_revisado"]
            item["origem_correcao"] = f"Devolução {papel} R{dev['rev']}"
    return aprovadas


def _base_item(item):
    return assinatura([item[k] for k in ("id", "descricao", "un")])


def _preparar(levantamento, grupos, info):
    itens, comps, decisoes, cotacoes = _juntar_grupos(grupos)
    apoios, faltas = servicos_de_apoio(info)
    for item in apoios:
        if item["id"] not in itens:
            itens[item["id"]] = {**item, "custos": {}}
            _decisao_pendente(decisoes, item, "preco", "Falta referência de preço para o recurso informado.")
    for falta in faltas:
        decisoes[falta["id"]] = falta
    for p in levantamento.get("pendencias", []):
        if isinstance(p, dict):
            linha = p.get("linha_transcrita") or {}
            id_ = f"levantamento-{p['id']}"
            decisoes[id_] = {"id": id_, "descricao": linha.get("descricao") or "Linha do levantamento",
                             "motivo": p["motivo"], "origem": _json(p.get("origem"))}
    aprovadas = _aplicar_devolucoes(info, itens, cotacoes)
    gravadas = {d["id"]: d for d in info.get("decisoes", [])}
    for item in itens.values():
        tipo = _tipo_bdi(item, comps.get(item.get("composicao_id")))
        if tipo == "a decidir":
            _decisao_pendente(decisoes, item, "bdi", "Classifique o fornecimento na devolução (BDI normal ou reduzido).")
        item["bdi_tipo"] = tipo
    retirados = set()
    for id_, d in decisoes.items():
        item = itens.get(d.get("servico_id"))
        servico = d.get("servico") or {}
        valor = servico.get("quant")
        d.update(descricao=d.get("descricao") or servico.get("descricao") or "Levantamento",
                 origem=d.get("origem") or d["motivo"], valor=None if valor is None else float(valor),
                 unidade=servico.get("un"), decisao="a decidir")
        aceita = gravadas.get(id_)
        if aceita and aceita["decisao"] == "retirar" and not item:
            d.update(aceita)
        if aceita and item:
            antes, atual = aceita.get("valor_robo"), d["valor"]
            if antes is not None and atual is not None and abs(atual - antes) > abs(antes) * .02:
                continue
            if aceita["decisao"] == "retirar":
                retirados.add(item["id"])
            elif id_.startswith("bdi-"):
                continue
            elif aceita["decisao"] == "alterar":
                item["quant"] = _numero(aceita["novo_valor"])
                item["justificativa"] = aceita["justificativa"]
            d.update(aceita)
            if aceita["decisao"] == "manter" and d.get("composicao_id"):
                d["estado"] = "confirmada"
    itens = [i for i in itens.values() if i["id"] not in retirados]
    itens.sort(key=lambda i: tuple(_normal(i.get(k)) for k in ("bloco", "grupo", "descricao", "id")))
    cotacoes = {k: v for k, v in cotacoes.items() if any(s not in retirados for s in v["servicos"])}
    return itens, comps, decisoes, cotacoes, aprovadas


def _texto(v):
    return _json(v) if isinstance(v, (dict, list, tuple)) else v


def _linha(ws, valores, *, formulas=()):
    ws.append([_texto(v) for v in valores])
    for c in ws[ws.max_row]:
        if c.data_type == "f" and c.column not in formulas:
            c.data_type = "s"
    return ws.max_row


def _faixa(ws, linha, *, cor="24496A"):
    for c in ws[linha]:
        c.fill = PatternFill("solid", fgColor=cor)
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[linha].height = 28


def _aba(wb, nome, titulos, larguras, *, repetir="1:1"):
    ws = wb.create_sheet(nome)
    _linha(ws, titulos)
    _faixa(ws, 1)
    for i, largura in enumerate(larguras, 1):
        ws.column_dimensions[get_column_letter(i)].width = largura
    ws.freeze_panes = "D2"
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.print_title_rows = repetir
    return ws


def _mapa(wb, cotacoes):
    ws = _aba(wb, "Mapa", ("ID", "Tipo", "Especificação", "Un.", "Regimes", "Preço", "Origem", "Serviços"),
              (26, 12, 56, 9, 26, 12, 26, 32))
    return {id_: _linha(ws, (id_, c["tipo"], c["especificacao"], c["un"], ", ".join(c["regimes"]),
                            _numero(c["preco"]), c.get("origem"), ", ".join(c["servicos"])))
            for id_, c in sorted(cotacoes.items())}


def _memorial(wb, levantamento, itens):
    ws = _aba(wb, "Memorial", ("Serviço ID", "Bloco", "Disciplina", "Serviço", "Ambiente", "Documento", "Página",
                              "Linha", "Operação", "Operandos", "Parcela", "Arquivo", "Desconto", "Multiplicador",
                              "Quantidade adotada", "Critério"),
              (25, 17, 20, 45, 16, 16, 9, 13, 12, 20, 12, 25, 12, 13, 16, 22))
    servicos = {i["id"]: i for i in levantamento.get("servicos", [])}
    servicos.update({i["id"]: i for i in itens if i["id"] in servicos or not i.get("memoria_conjunto")})
    for item in sorted(servicos.values(), key=lambda i: (i.get("bloco", ""), i.get("grupo", ""), i["id"])):
        quant = item.get("origem_quantidade") or {}
        parcelas = item.get("parcelas") or [
            {"origem": o, "quant": quant.get("quant")} for o in quant.get("origens") or item.get("origens", [])]
        for p in parcelas:
            o = p["origem"]
            _linha(ws, (item["id"], item.get("bloco"), item.get("grupo"), item["descricao"], p.get("ambiente"),
                        o.get("documento"), o.get("pagina"), o.get("linha"), p.get("operacao"), p.get("operandos"),
                        _numero(p.get("quant")), o.get("arquivo"), p.get("desconto"), p.get("multiplicador"),
                        _numero(item.get("quant")), item.get("origem_correcao") or quant.get("tipo")))
    return ws


def _bdi(wb, dados):
    ws = _aba(wb, "BDI", ("Tipo", "Taxa", "Competência", "Arquivo", "Aba", "Célula"), (32, 12, 14, 55, 24, 14))
    for i, tipo in enumerate(("normal", "reduzido"), 2):
        _linha(ws, (tipo.capitalize(), _numero(dados.get(tipo)), dados.get("mes"), dados.get("arquivo"),
                    dados.get("aba"), (dados.get("celulas") or ["", ""])[i-2]))
        ws[f"B{i}"].number_format = "0.00%"
    for descricao, valor, celula in dados.get("parametros", []):
        _linha(ws, (descricao, valor, dados.get("mes"), dados.get("arquivo"), dados.get("aba"), celula))


def _registro_composicao(ws, item, partes, mapa):
    linhas = []
    for comp, coef, preco, cot, filhos in partes:
        ref = comp.get("referencia") or {}
        if filhos:
            refs = _registro_composicao(ws, item, filhos, mapa)
            formula = _somar_completos(refs)
        elif cot:
            formula = _preco_mapa(mapa[cot])
        else:
            formula = preco
        n = ws.max_row + 1
        _linha(ws, (item["id"], ref.get("codigo"), ref.get("descricao"), ref.get("un"), coef, formula,
                    f'=IF(E{n}=0,0,IF(ISNUMBER(F{n}),E{n}*F{n},""))',
                    ref, comp.get("fonte_coeficiente") or comp.get("origem_coeficiente")), formulas=(6, 7))
        linhas.append(f"G{n}")
    return linhas


def _somar_completos(refs):
    if not refs:
        return '=0'
    lotes = [",".join(refs[i:i+200]) for i in range(0, len(refs), 200)]
    contagem = "+".join(f"COUNT({lote})" for lote in lotes)
    soma = "+".join(f"SUM({lote})" for lote in lotes)
    return f'=IF({contagem}={len(refs)},{soma},"")'


def _preco_mapa(linha):
    ref = f"Mapa!F{linha}"
    return f'=IF(ISNUMBER({ref}),{ref},"")'


def _orcamento(wb, itens, comps, decisoes, cotacoes, mapa, regime, info, taxas):
    ws = _aba(wb, "Orçamento", (info.get("obra") or "Orçamento de retomada",),
              (24, 17, 21, 17, 56, 9, 11, 13, 10, 13, 14, 14, 28), repetir="1:2")
    _linha(ws, ("ID", "Referência", "Bloco", "Disciplina", "Descrição dos serviços", "Un.", "Qde.", "Sem BDI",
                "BDI", "Com BDI", "Parcial", "Tipo de BDI", "Justificativa"))
    _faixa(ws, 2)
    ws.freeze_panes = "F3"
    cs = _aba(wb, "Composições", ("Serviço ID", "Código", "Componente", "Un.", "Consumo",
                                    "Preço sem BDI", "Consumo × preço", "Referência", "Origem do coeficiente"),
              (24, 15, 44, 9, 12, 14, 14, 32, 40))
    origem = _aba(wb, "ORIGEM", ("Serviço ID", "Descrição", "Origem da quantidade", "Origem do preço", "Correção"),
                  (25, 45, 55, 50, 36))
    linhas, grupos, subtotal, totais = {}, defaultdict(list), [], []
    ultimo = None
    for item in itens:
        id_ = item["id"]
        chave = (item.get("bloco") or "Geral", item.get("grupo") or "Geral")
        if chave != ultimo:
            if subtotal:
                ws[f"K{subtotal[-1]}"] = f"=SUM(K{subtotal[-1]+1}:K{ws.max_row})"
            subtotal.append(_linha(ws, (None, None, *chave, "Subtotal do grupo")))
            _faixa(ws, subtotal[-1], cor="3A668A")
            ultimo = chave
        comp = comps.get(item.get("composicao_id")) or {}
        d = decisoes.get(item.get("decisao_id")) or {}
        bloqueada = comp.get("confirmacao_expressa") and d.get("estado") != "confirmada" and comp.get("estado") != "confirmada"
        receita = (comp.get("por_regime", {}).get(regime) or {}).get("depois")
        cot = _cotacao_do_item(item, cotacoes, regime, "servico")
        custo = _numero(item.get("custos", {}).get(regime))
        preco_revisado = _numero((item.get("precos_revisados") or {}).get(regime))
        if preco_revisado is not None and receita is None and not cot and not bloqueada:
            custo = sem_bdi = preco_revisado
        elif bloqueada:
            custo = None
            sem_bdi = None
        elif receita is not None:
            partes = _receita(receita, item, cotacoes, regime)
            custo = _custo(partes)
            codigo = _registro_composicao(cs, item, partes, mapa)
            linha = _linha(cs, (id_, comp.get("id"), "Custo da composição", None, None, None,
                                _somar_completos(codigo), comp.get("base")), formulas=(7,))
            ref = f"'Composições'!G{linha}"
            sem_bdi = f'=IF(ISNUMBER({ref}),{ref},"")'
        elif cot:
            custo = _numero(cotacoes[cot]["preco"])
            sem_bdi = _preco_mapa(mapa[cot])
        else:
            sem_bdi = custo
        item.setdefault("custos", {})[regime] = None if custo is None else float(custo)
        tipo = item["bdi_tipo"]
        taxa = _numero(taxas.get("reduzido" if tipo == "reduzido" else "normal"))
        quant = _numero(item["quant"])
        if quant is None:
            raise ValueError(f"Quantidade inválida do serviço {id_}.")
        parcial = _dinheiro(quant * _dinheiro(custo * (1 + taxa))) if custo is not None and taxa is not None else None
        ref = item.get("referencia") or comp.get("base") or {}
        n = ws.max_row + 1
        _linha(ws, (id_, ref.get("codigo") or comp.get("id"), *chave, item["descricao"], item["un"], quant, sem_bdi,
                    f'=IF(L{n}="reduzido",IF(ISNUMBER(BDI!$B$3),BDI!$B$3,""),IF(ISNUMBER(BDI!$B$2),BDI!$B$2,""))',
                    f'=IF(AND(ISNUMBER(H{n}),ISNUMBER(I{n})),ROUND(H{n}*(1+I{n}),2),"")',
                    f'=IF(ISNUMBER(J{n}),ROUND(G{n}*J{n},2),"")', tipo, item.get("justificativa")), formulas=(8, 9, 10, 11))
        ws[f"I{n}"].number_format = "0.00%"
        for col in "HJK":
            ws[f"{col}{n}"].number_format = '#,##0.00'
        origem_preco = {"referencia": ref, "cotacao": cot}
        if preco_revisado is not None:
            origem_preco.update(preco_aprovado=float(preco_revisado), justificativa=item.get("justificativa"))
        _linha(origem, (id_, item["descricao"], item.get("origens"), origem_preco, item.get("origem_correcao")))
        linhas[id_] = n
        grupos[chave].append(n)
        totais.append(parcial)
    if subtotal:
        ws[f"K{subtotal[-1]}"] = f"=SUM(K{subtotal[-1]+1}:K{ws.max_row})"
    total_row = _linha(ws, (None, None, None, None, "TOTAL GERAL"))
    for linha, anterior in zip(subtotal, [None, *subtotal]):
        ws[f"N{linha}"] = f"=K{linha}" + (f"+N{anterior}" if anterior else "")
    ws.column_dimensions["N"].hidden = True
    ws[f"K{total_row}"] = f"=N{subtotal[-1]}" if subtotal else "=0"
    _faixa(ws, total_row)
    return linhas, grupos, total_row, sum((p or 0 for p in totais), Decimal(0)), all(p is not None for p in totais)


def _abc(wb, linhas):
    ws = _aba(wb, "ABC", ("Serviço ID", "Descrição", "Parcial", "% acumulado"), (24, 56, 16, 18))
    fim = 1 + len(linhas)
    for i, n in enumerate(linhas.values(), 2):
        ws[f"F{i}"] = f"='Orçamento'!A{n}"
        ws[f"G{i}"] = f"='Orçamento'!E{n}"
        ws[f"H{i}"] = f"=SUM('Orçamento'!K{n})"
        ws[f"I{i}"] = f'=COUNTIF(H$2:H${fim},">"&H{i})+COUNTIF(H$2:H{i},H{i})'
    for col in "FGHI":
        ws.column_dimensions[col].hidden = True
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:D{fim+1}"
    for i in range(2, fim + 1):
        pos = f"MATCH(ROW()-1,I$2:I${fim},0)"
        for col, formula in zip("ABCD", (f"=INDEX(F$2:F${fim},{pos})", f"=INDEX(G$2:G${fim},{pos})",
                                        f"=INDEX(H$2:H${fim},{pos})", f"=IFERROR(SUM(C$2:C{i})/SUM(C$2:C${fim}),0)")):
            ws[f"{col}{i}"] = formula
        ws[f"D{i}"].number_format = "0.00%"
    _linha(ws, ("TOTAL", None, f"=SUM(C2:C{fim})" if linhas else "=0"), formulas=(3,))
    _faixa(ws, fim + 1)


def _cronograma(wb, grupos, prazo):
    ws = _aba(wb, "Cronograma", ("Cronograma proposto (premissa)",), (33, 28, 14), repetir="1:2")
    prazo = _numero(prazo)
    meses = int(prazo.to_integral_value(rounding=ROUND_CEILING)) if prazo else 0
    if meses > 240:
        raise ValueError("Prazo superior à capacidade do cronograma civil (240 meses).")
    _linha(ws, ("Bloco", "Disciplina", *[f"Mês {i}" for i in range(1, meses+1)]))
    _faixa(ws, 2)
    for i, (grupo, ns) in enumerate(grupos.items(), 3):
        total = f"SUM('Orçamento'!K{ns[0]}:K{ns[-1]})"
        formulas = [f"=ROUNDDOWN({total}/{meses},2)"] * max(0, meses-1)
        if meses:
            formulas.append(f"={total}-SUM(C{i}:{get_column_letter(meses+1)}{i})" if formulas else f"={total}")
        _linha(ws, (*grupo, *formulas), formulas=range(3, meses+3))
    if not meses:
        _linha(ws, ("Informe o prazo em Dados da obra.",))


def _auditoria(wb, levantamento, decisoes, alertas, data_base):
    orig = wb["ORIGEM"] if "ORIGEM" in wb else _aba(wb, "ORIGEM", ("ID", "Destino", "Origem"), (25, 55, 55))
    for excluida in levantamento.get("excluidas", []):
        _linha(orig, (excluida["id"], excluida["motivo"], excluida.get("origem")))
    for fonte, mes in sorted(data_base.items()):
        _linha(orig, (fonte, "Competência", mes))
    ws = _aba(wb, "DIVERGÊNCIAS", ("Linhas", "Localização", "Quantidades", "Escolha", "Motivo"), (26, 25, 48, 42, 44))
    for d in levantamento.get("divergencias", []):
        _linha(ws, [d.get(k) for k in ("linhas", "localizacao", "valores", "escolhido", "motivo")])
    ws = _aba(wb, "AVISOS", ("Aviso", "Origem"), (75, 54))
    for a in alertas:
        _linha(ws, (a,))
    for a in levantamento.get("avisos", []):
        if isinstance(a, dict):
            _linha(ws, (a.get("mensagem") or a.get("motivo"), a.get("origens") or a.get("origem")))
    ws = _aba(wb, "DECISÕES", ("ID", "Serviço", "Motivo", "Decisão", "Justificativa", "Servidor", "Data", "Revisão"),
              (26, 42, 55, 14, 44, 22, 22, 12))
    for d in decisoes.values():
        _linha(ws, [d.get(k) for k in ("id", "descricao", "motivo", "decisao", "justificativa", "servidor", "quando", "rev")])


def _identificacao(wb, numero, papel, rev, lote):
    ws = wb.create_sheet(IDENTIFICACAO)
    for linha in (("Modalidade", MODALIDADE), ("Processo", str(numero)), ("Papel", papel),
                  ("Revisão", rev), ("Montagem", lote)):
        ws.append(linha)
    ws.sheet_state = "hidden"


def _ler_identificacao(wb):
    if IDENTIFICACAO not in wb.sheetnames:
        return None
    valores = [wb[IDENTIFICACAO][f"B{i}"].value for i in range(1, 6)]
    return dict(zip(("modalidade", "numero", "papel", "rev", "lote"), valores))


def planilha_civil(arquivo):
    try:
        wb = load_workbook(arquivo, read_only=True, keep_links=False)
    except (OSError, ValueError, BadZipFile, InvalidFileException):
        return False
    try:
        meta = _ler_identificacao(wb)
        return bool(meta and meta["modalidade"] == MODALIDADE)
    finally:
        wb.close()


def _checagem(arquivo, papel):
    w = load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)
    try:
        meta = _ler_identificacao(w)
        necessarias = {"Memorial"} if papel == "memoria" else set(ABAS_PDF)
        if not meta or meta["modalidade"] != MODALIDADE or meta["papel"] != papel or not necessarias <= set(w.sheetnames):
            raise ValueError("Identificação ou abas civis inválidas.")
        for aba in necessarias:
            if any(c.data_type == "e" for row in w[aba].iter_rows() for c in row):
                raise ValueError(f"Fórmula com erro na aba {aba}.")
        memoria = list(w["Memorial"].values)
        dados = {"meta": meta, "memoria": memoria}
        if papel != "memoria":
            orc = list(w["Orçamento"].values)
            abc = list(w["ABC"].values)
            cronograma = list(w["Cronograma"].values)
            total = _numero(orc[-1][10])
            parciais = [_numero(r[10]) for r in orc[2:-1] if r[0]]
            subtotal = [_numero(r[10]) for r in orc[2:-1] if r[4] == "Subtotal do grupo"]
            valores_abc = [_numero(r[2]) for r in abc[1:-1]]
            cron = [sum((_numero(v) or 0 for v in r[2:]), Decimal(0)) for r in cronograma[2:]]
            if (total is None or total != sum((p or 0 for p in parciais), Decimal(0))
                    or total != _numero(abc[-1][2]) or valores_abc != sorted((p or Decimal(0) for p in parciais), reverse=True)
                    or (len(cronograma[1]) > 2 and cronograma[1][2] and [_dinheiro(v) for v in cron] != subtotal)):
                raise ValueError("Os totais de orçamento, ABC e cronograma não fecham.")
            dados.update(total=float(total), abc=float(_numero(abc[-1][2])),
                         entradas=[(r[0], *r[2:7], r[11]) for r in orc[2:-1] if r[0]],
                         sem_preco=parciais.count(None))
        return dados
    finally:
        w.close()


def montar_edificacao(dir_rev: Path, levantamento: dict, grupos: list[dict], info: dict,
                      data_base: dict[str, str], bdi: dict) -> dict:
    """Monta, recalcula e confere os três editáveis antes de publicar resultado.json."""
    import sei_montagem as M

    dir_rev = Path(dir_rev).resolve()
    dir_rev.mkdir(parents=True, exist_ok=True)
    nome_rev = re.fullmatch(r"R(\d+)", dir_rev.name)
    rev = int(info.get("rev") or (nome_rev[1] if nome_rev else 1))
    numero = info.get("numero") or dir_rev.parent.name
    lote = assinatura([MODALIDADE, numero, rev, levantamento, grupos, info, data_base, bdi])
    itens, comps, decisoes, cotacoes, aprovadas = _preparar(levantamento, grupos, info)
    mes = info.get("mes_planilha") or max(data_base.values(), default="")
    alertas = [f"Competência da planilha: {mes}."] if mes else ["Competência da planilha indisponível."]
    for a in levantamento.get("avisos", []):
        mensagem = a if isinstance(a, str) else a.get("mensagem") or a.get("motivo")
        if mensagem:
            alertas.append(mensagem)
    for regime in REGIMES:
        dbdi = (bdi.get(regime) or {}).get("mes")
        if not dbdi:
            alertas.append(f"BDI {regime} sem demonstrativo elegível.")
        elif dbdi != mes or any(dbdi != m for m in data_base.values()):
            alertas.append(f"BDI {regime} de {MESES[int(dbdi[5:])-1]}/{dbdi[:4]} ({dbdi}); "
                           f"competências das tabelas: {', '.join(sorted(set(data_base.values())))}.")
    if not _numero(info.get("prazo")):
        alertas.append("Cronograma pendente de prazo em Dados da obra.")
    abertas = sum(c["preco"] is None for c in cotacoes.values())
    conferencia, totais, completos, arquivos = {}, {}, {}, {}
    with TemporaryDirectory(prefix=".montagem-civil-", dir=dir_rev) as tmp:
        tmp = Path(tmp)
        for papel in M.PAPEIS:
            wb = Workbook()
            wb.remove(wb.active)
            if papel == "memoria":
                _memorial(wb, levantamento, itens)
            else:
                mapa = _mapa(wb, cotacoes)
                _bdi(wb, bdi.get(papel) or {})
                linhas, por_grupo, linha_total, total, completo = _orcamento(
                    wb, itens, comps, decisoes, cotacoes, mapa, papel, info, bdi.get(papel) or {})
                wb["Orçamento"].print_area = f"B1:M{linha_total}"
                _memorial(wb, levantamento, itens)
                _abc(wb, linhas)
                _cronograma(wb, por_grupo, info.get("prazo"))
                wb._sheets = [wb[n] for n in ABAS_PDF]
                totais[papel], completos[papel] = float(total), completo
            _auditoria(wb, levantamento, decisoes, alertas, data_base)
            _identificacao(wb, numero, papel, rev, lote)
            caminho = tmp / f"{papel}.xlsx"
            wb.save(caminho)
            wb.close()
            calc = M.recalcular(caminho)
            conf = _checagem(calc, papel)
            if papel != "memoria" and conf["total"] != totais[papel]:
                raise ValueError(f"Total recalculado do {papel} diverge do total em Python.")
            conferencia[papel] = {"erros": 0, **{k: conf[k] for k in ("total", "abc", "sem_preco") if k in conf}}
            arquivos[papel] = calc
        planilhas = {p: str(dir_rev / a.name) for p, a in arquivos.items()}
        for papel, arquivo in arquivos.items():
            arquivo.replace(planilhas[papel])

    comparaveis = (bool(itens) and not abertas and all(completos.values())
                    and not any(i["bdi_tipo"] == "a decidir" for i in itens))
    vantajoso = None
    if comparaveis and len(set(totais.values())) > 1:
        vantajoso = min(totais, key=totais.get)
    for papel, aprovada in aprovadas.items():
        aprovada.update(arquivo=planilhas[papel], rev=rev)
    r = {"modalidade": MODALIDADE, "numero": str(numero), "rev": rev, "lote": lote, "obra": info.get("obra"),
         "planilhas": planilhas, "conferencia": conferencia, "coerentes": True,
         "divergencias": len(levantamento.get("divergencias", [])), "alertas": alertas,
         "decididos": list(decisoes.values()), "total_onerado": totais["onerado"],
         "total_desonerado": totais["desonerado"], "vantajoso": vantajoso, "comparaveis": comparaveis,
         "cotacoes_abertas": abertas, "cotacoes": list(cotacoes.values()), "itens": itens,
         "data_base": data_base, "mes_planilha": mes, "bdi": bdi, "aprovada": aprovadas}
    for item in itens:
        item["quant"] = float(item["quant"])
    r = json.loads(_json(r))
    N._gravar_json_atomico(dir_rev / "resultado.json", r)
    return r


def _linhas_por_id(ws, coluna=0, inicio=2):
    linhas = {}
    for row in ws.iter_rows(min_row=inicio, values_only=True):
        id_ = row[coluna]
        if id_ is None:
            continue
        if not isinstance(id_, str) or id_ in linhas:
            raise ValueError(f"ID civil inválido ou duplicado na aba {ws.title}.")
        linhas[id_] = row
    return linhas


def ler_devolucao_civil(arquivo: Path, resultado: dict) -> dict:
    """Extrai entradas editadas pelo orçamentista usando IDs da revisão publicada."""
    try:
        wb = load_workbook(arquivo, read_only=True, keep_links=True)
    except (OSError, ValueError, BadZipFile, InvalidFileException) as erro:
        raise ValueError("Não consegui abrir a planilha civil devolvida.") from erro
    try:
        meta = _ler_identificacao(wb)
        if (not meta or meta["modalidade"] != MODALIDADE
                or so_digitos(str(meta["numero"])) != so_digitos(str(resultado["numero"]))
                or meta["rev"] != resultado["rev"] or meta["lote"] != resultado["lote"]
                or meta["papel"] not in resultado["planilhas"]):
            raise ValueError("A planilha devolvida pertence a outro processo, papel ou revisão.")
        if wb._external_links:
            raise ValueError("A planilha devolvida contém vínculos externos.")
        papel = meta["papel"]
        cotacoes, itens = {}, {}
        if papel in REGIMES:
            if "Mapa" not in wb or "Orçamento" not in wb:
                raise ValueError("Faltam as abas Mapa ou Orçamento na devolução.")
            cotacoes_orig = {c["id"]: c for c in resultado["cotacoes"]}
            cotacoes_arq = _linhas_por_id(wb["Mapa"])
            itens_orig = {i["id"]: i for i in resultado["itens"]}
            itens_arq = _linhas_por_id(wb["Orçamento"], inicio=3)
            if cotacoes_orig.keys() != cotacoes_arq.keys() or itens_orig.keys() != itens_arq.keys():
                raise ValueError("Os IDs da devolução diferem dos IDs da revisão atual.")
            for id_, row in cotacoes_arq.items():
                c = cotacoes_orig[id_]
                if tuple(row[1:5]) != (c["tipo"], c["especificacao"], c["un"], ", ".join(c["regimes"])):
                    raise ValueError(f"Identificação alterada na cotação {id_}.")
                preco = _numero(row[5])
                if row[5] is not None and (preco is None or not isinstance(row[5], (int, float))):
                    raise ValueError(f"Informe um preço numérico na cotação {id_}.")
                if preco != _numero(c["preco"]):
                    cotacoes[id_] = None if preco is None else float(preco)
            for id_, row in itens_arq.items():
                i = itens_orig[id_]
                if tuple(row[4:6]) != (i["descricao"], i["un"]):
                    raise ValueError(f"Identificação alterada no serviço {id_}.")
                quant = _numero(row[6])
                tipo = row[11]
                justificativa = row[12] if len(row) > 12 else None
                if (quant is None or not isinstance(row[6], (int, float))
                        or tipo not in ("normal", "reduzido", "a decidir")):
                    raise ValueError(f"Quantidade ou tipo de BDI inválido no serviço {id_}.")
                campos = {}
                if quant != _numero(i["quant"]):
                    campos["quant"] = float(quant)
                if tipo != i["bdi_tipo"]:
                    campos["bdi_tipo"] = tipo
                if isinstance(row[7], (int, float)) and _numero(row[7]) != _numero(i["custos"][papel]):
                    cotacoes_item = [cotacoes_orig[k] for k in i.get("cotacoes", [])]
                    if (i.get("composicao_id") or any(papel in c["regimes"] for c in cotacoes_item)
                            or _numero(row[7]) is None or not isinstance(justificativa, str) or not justificativa.strip()):
                        raise ValueError(f"Preço direto inválido ou sem justificativa no serviço {id_}. Use o Mapa para cotações.")
                    campos["preco_revisado"] = float(row[7])
                if isinstance(justificativa, str) and justificativa.strip() != (i.get("justificativa") or ""):
                    campos["justificativa"] = justificativa.strip()
                if campos:
                    itens[id_] = {"base": _base_item(i), "campos": campos}
        else:
            if "Memorial" not in wb:
                raise ValueError("Falta a aba Memorial na devolução.")
            with load_workbook_context(resultado["planilhas"]["memoria"]) as original:
                if list(wb["Memorial"].values) != list(original["Memorial"].values):
                    raise ValueError("Aplique correções de quantidade na aba Orçamento de um dos regimes.")
        return {"papel": papel, "rev": meta["rev"], "lote": meta["lote"], "cotacoes": cotacoes, "itens": itens}
    finally:
        wb.close()


@contextmanager
def load_workbook_context(arquivo, *, keep_links=False):
    wb = load_workbook(arquivo, read_only=True, keep_links=keep_links)
    try:
        yield wb
    finally:
        wb.close()


def conferir_final_civil(planilhas):
    """Confere a identidade, as entradas e a aritmética dos três anexos."""
    import sei_montagem as M

    erros = []
    conferidas = {}
    with TemporaryDirectory(prefix=".conferir-civil-", dir=Path(planilhas["onerado"]).parent) as tmp:
        for papel in M.PAPEIS:
            try:
                arq = Path(tmp) / f"{papel}.xlsx"
                with load_workbook_context(planilhas[papel], keep_links=True) as wb:
                    if wb._external_links:
                        raise ValueError("A planilha tem vínculos externos.")
                copyfile(planilhas[papel], arq)
                conf = _checagem(M.recalcular(arq), papel)
                conferidas[papel] = conf
                if conf.get("sem_preco"):
                    erros.append(f"{papel}: {conf['sem_preco']} item(ns) sem preço ou BDI.")
            except (ValueError, RuntimeError, OSError, BadZipFile, InvalidFileException, IndexError) as erro:
                erros.append(f"{papel}: {erro}")
    coerentes = len(conferidas) == len(M.PAPEIS)
    if coerentes:
        a, b, c = (conferidas[p] for p in M.PAPEIS)
        coerentes = (a["entradas"] == b["entradas"] and a["memoria"] == b["memoria"] == c["memoria"]
                     and all(a["meta"][k] == b["meta"][k] == c["meta"][k] for k in ("numero", "rev", "lote")))
        if not coerentes:
            erros.append("Processo, revisão ou entradas divergentes entre os anexos civis.")
    return {"coerentes": coerentes, "erros": len(erros), "mensagens": erros}
