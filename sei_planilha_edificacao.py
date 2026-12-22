"""Montagem, devolução e conferência do orçamento de retomada de edificação."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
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

import sei_unidades
import sei_impressao_orcamento
from jasei import nucleo as N
from sei_catalogo_edificacao import REGIMES
from sei_normas_edificacao import (
    MODALIDADE_CIVIL, MODALIDADE_QUADRO_INFRA, MODALIDADES_TABULARES,
    DECISAO_REFERENCIA_MAPA, REFERENCIA_MAPA_INFRA, titulos_mapa,
    CAMPOS_COMPLEMENTARES, CAMPOS_FORNECEDOR, CAMPOS_MAPA, EXCECAO_COTACAO, N_FORNECEDORES, PARAMETROS,
    VERSAO_REGRAS_MONTAGEM, avaliar_cotacao, aviso_bdi, confirmar_recurso, data_iso, documentos_matriz, escrever_mapa, ordem, preco_tabela,
    rascunho_jpr, reais_br, verba,
)
from sei_texto import so_digitos

MODALIDADE = MODALIDADE_CIVIL
VERSAO_PLANILHA = 3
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
    inverso = re.search(r"(?<!\d)(0[1-9]|1[0-2])[-_. ](20\d{2})(?!\d)", nome)
    if inverso:
        return f"{inverso[2]}-{inverso[1]}"
    nomes = list(map(_normal, MESES))
    formas = {alias: i for i, mes in enumerate(nomes, 1) for alias in (mes, mes[:3])}
    mes = re.search(r"(?<![a-z])(" + "|".join(formas) + r")[. _-]+(?:20)?(\d{2})(?!\d)", _normal(nome))
    if mes:
        return f"20{mes[2]}-{formas[mes[1]]:02d}"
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
                for i, valores in enumerate(linhas[:-1], 12):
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
            if cot.get("consultas_locais"):
                atual["consultas_locais"] = list(dict.fromkeys(
                    [*atual.get("consultas_locais", []), *cot["consultas_locais"]]))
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
    relevante = item.get("fornecimento_relevante")
    if relevante is True:
        return "reduzido"
    if relevante is False:
        return "normal"
    classe = item.get("classe_bdi")
    if classe == "normal":
        return "normal"
    descricao = _normal(item["descricao"])
    instalado = bool(re.search(
        r"\b(instalac\w*|montag\w*|instalad[oa]s?|montad[oa]s?|assentad[oa]s?|assentamento)\b", descricao))
    equipamento = bool(re.match(r"fornecimento (?:de |do |da )?(?:equipamentos?|subestacao)\b", descricao))
    if equipamento and not comp and not instalado:
        return "reduzido"
    if ((equipamento and instalado)
            or (not instalado and re.search(r"\bfornecimento\b", descricao))
            or classe in ("equipamento", "material_relevante")):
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
        preco = preco_tabela(ref, regime)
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
    return sum((_dinheiro(coef * (preco or 0)) if comp.get("arredondar_parcela") else coef * (preco or 0)
                for comp, coef, preco, _, _ in partes), Decimal(0))


def _decisao_pendente(decisoes, item, tipo, motivo):
    id_ = f"{tipo}-{item['id']}"
    decisoes[id_] = {"id": id_, "servico_id": item["id"], "servico": item, "motivo": motivo}


def _ordem_alteracao(registro, empate):
    return (int(registro.get("rev") or 0), str(registro.get("quando") or ""), empate)


def _aplicar_devolucoes(info, itens, cotacoes, decisoes):
    aprovadas = {}
    quantidades = {}
    versoes = defaultdict(dict)
    ordenadas = sorted(enumerate(info.get("devolucoes", [])),
                       key=lambda x: _ordem_alteracao(x[1], (1, x[0])))
    for idx, dev in ordenadas:
        papel = dev["papel"]
        ordem_dev = _ordem_alteracao(dev, (1, idx))
        aprovadas[papel] = {"origem": dev.get("origem", "devolução")}
        for id_, pesquisa in dev["cotacoes"].items():
            if (id_ in cotacoes and isinstance(pesquisa, dict)
                    and pesquisa.get("base_pesquisa") == cotacoes[id_]["base_pesquisa"]):
                cotacoes[id_].update(pesquisa, origem=f"Devolução {papel} R{dev['rev']}")
        for id_, mudancas in dev["itens"].items():
            item = itens.get(id_)
            if not item or mudancas["base"] != _base_item(item):
                continue
            campos = mudancas["campos"]
            for k, v in campos.items():
                if k == "quant":
                    quantidades[id_] = (mudancas.get("base_quant"), v, ordem_dev, papel)
                elif k not in ("preco_revisado", "memoria_preco", "aprovacao_preco"):
                    item[k] = v
                    versoes[id_][k] = ordem_dev
            if ("preco_revisado" in campos and campos.get("memoria_preco") and campos.get("aprovacao_preco")
                    and mudancas.get("base_preco") == _base_preco(item, papel)):
                novo = _numero(campos["preco_revisado"])
                publicado = preco_tabela(item.get("referencia") or {}, papel)
                if publicado is None:
                    publicado = _numero((item.get("custos") or {}).get(papel))
                if (not item.get("bloqueio_normativo") and novo is not None and publicado is not None
                        and novo <= publicado):
                    item.setdefault("precos_revisados", {})[papel] = novo
                    item.setdefault("ajustes_preco", {})[papel] = {
                        "memoria": campos["memoria_preco"], "aprovacao": campos["aprovacao_preco"],
                        "justificativa": campos["justificativa"]}
            if campos.keys() - {"quant"}:
                item["origem_correcao"] = f"Devolução {papel} R{dev['rev']}"
    for id_, (base, valor, ordem_dev, papel) in quantidades.items():
        item = itens[id_]
        origem = f"Devolução {papel} R{ordem_dev[0]}"
        if base and base != item["base_quant"]:
            anterior = f"{valor:,}".translate(str.maketrans(",.", ".,"))
            chave = assinatura([item["base_quant"], base, valor, ordem_dev[:2]])[:16]
            _decisao_pendente(decisoes, item.copy(), f"quantidade-{chave}",
                              f"A medição mudou. Usei a nova quantidade. Para reaplicar a correção anterior "
                              f"de {anterior} {item['un']} ({origem}), escolha alterar e informe o valor.")
            continue
        item["quant"] = valor
        versoes[id_]["quant"] = ordem_dev
        if not base:
            item["aviso_quant"] = "Mantive a correção antiga sem medição de origem registrada. Confira a quantidade."
            origem += ". " + item["aviso_quant"]
        item["origem_correcao"] = origem
    return aprovadas, versoes


def _base_item(item):
    return assinatura([item[k] for k in ("id", "descricao", "un")])


def _base_preco(item, papel):
    ref = item.get("referencia") or {}
    return assinatura([_base_item(item), papel, _chave_insumo(ref), ref.get("precos"), ref.get("mediana")])


def base_do_projeto(info, escopo=None):
    escopo = escopo or info.get("escopo_civil") or {}
    recorte = {k: escopo.get(k) for k in ("tipo", "saldo", "grupo", "infraestrutura", "quadro_consolidado")}
    # Uma nova coleta pode repetir os mesmos arquivos em outra pasta diária.
    fontes = sorted((Path(f).name, h) for f, h in (info.get("fontes_civis") or {}).items())
    return assinatura([fontes, recorte])


def bases_levantamento(levantamento, info):
    """Uma posição pode passar a identificar outro serviço ao substituir o projeto."""
    base = base_do_projeto(info, levantamento.get("escopo_civil"))
    return {f"levantamento-{p['id']}": assinatura([base, p]) for p in levantamento.get("pendencias", [])
            if isinstance(p, dict) and p.get("id")}


def _preparar(levantamento, grupos, info, data_base):
    itens, comps, decisoes, cotacoes = _juntar_grupos(grupos)
    origem = info["origem_recurso"]
    especiais = list(info.get("decisoes_edicao") or [])
    especiais.append({"id": "art-orcamento", "descricao": "Responsabilidade técnica",
                      "motivo": "Providenciar ART do orçamento assinada pelo responsável técnico (art. 19, § 6º)."})
    if origem.get("tipo") == "misto":
        especiais.append({"id": "recurso-misto", "descricao": "Recurso misto",
                          "motivo": "Conferir o instrumento de transferência e avaliar a separação das parcelas financiadas."})
    if matrizes := documentos_matriz(origem):
        especiais.append({"id": "matriz-riscos", "descricao": "Matriz de riscos",
                          "motivo": f"Conferir a matriz de riscos dos documentos {matrizes}.",
                          "documentos_matriz": matrizes})
    decisoes.update({d["id"]: deepcopy(d) for d in especiais})
    impedidos = set()
    for id_, item in list(itens.items()):
        if verba(item) or not item.get("descricao") or not item.get("un"):
            motivo = ("Verba vedada. Uso excepcional exige composição de custos ou orçamento estimado e decisão."
                      if verba(item) else "Preencha descrição e unidade obrigatórias.")
            _decisao_pendente(decisoes, item, "linha", motivo)
            impedidos.add(id_)
            del itens[id_]
    apoios, faltas = servicos_de_apoio(info)
    for item in apoios:
        if item["id"] not in itens:
            itens[item["id"]] = {**item, "custos": {}}
            _decisao_pendente(decisoes, item, "preco", "Falta referência de preço para o recurso informado.")
    for falta in faltas:
        decisoes[falta["id"]] = falta
    bases = bases_levantamento(levantamento, info)
    for p in levantamento.get("pendencias", []):
        if isinstance(p, dict):
            linha = p.get("linha_transcrita") or {}
            id_ = f"levantamento-{p['id']}"
            motivo = ("Verba vedada. Uso excepcional exige composição de custos ou orçamento estimado e decisão."
                      if verba(linha) else p["motivo"])
            decisoes[id_] = {"id": id_, "descricao": linha.get("descricao") or "Linha do levantamento",
                             "motivo": motivo, "origem": _json(p.get("origem")), "base_levantamento": bases[id_]}
    for cot in cotacoes.values():
        cot["base_pesquisa"] = assinatura([cot["referencia"], cot["regimes"], origem.get("tipo"), data_base])
    escopo = base_do_projeto({}, levantamento.get("escopo_civil") or info.get("escopo_civil"))
    for item in itens.values():
        item["base_quant"] = assinatura([escopo, item.get("quant"), item.get("origem_quantidade"),
                                         item.get("origens"), item.get("parcelas")])
    aprovadas, versoes = _aplicar_devolucoes(info, itens, cotacoes, decisoes)
    for cot in cotacoes.values():
        cot.setdefault("pesquisa", dict.fromkeys(PARAMETROS))
        ramos = {itens[s].get("ramo", "edificacao") for s in cot["servicos"] if s in itens}
        ramo = next(iter(ramos)) if len(ramos) == 1 else "infraestrutura"
        cot.update(avaliar_cotacao(cot, info.get("data_edital"), ramo=ramo))
    gravadas = {d["id"]: d for d in info.get("decisoes", [])}
    for item in itens.values():
        tipo = _tipo_bdi(item, comps.get(item.get("composicao_id")))
        if tipo == "a decidir":
            _decisao_pendente(decisoes, item, "bdi", "Classifique o fornecimento na devolução (BDI normal ou reduzido).")
        item["bdi_tipo"] = tipo
        if item.get("bloqueio_normativo"):
            pesquisa = cotacoes[item["cotacoes"][0]]
            if pesquisa["preco"] is not None:
                decisao = decisoes[item["decisao_id"]]
                decisao.update(estado="substituida", decisao="manter", justificativa=pesquisa.get("metodo"),
                               origem=pesquisa.get("origem"))
    retirados = set()
    for id_, d in decisoes.items():
        item = itens.get(d.get("servico_id"))
        servico = d.get("servico") or {}
        valor = servico.get("quant")
        d.update(descricao=d.get("descricao") or servico.get("descricao") or "Levantamento",
                 origem=d.get("origem") or d["motivo"], valor=None if valor is None else float(valor),
                 unidade=servico.get("un"), decisao=d.get("decisao") or "a decidir")
        aceita = gravadas.get(id_)
        if aceita and id_ in bases and aceita.get("base_levantamento") != bases[id_]:
            aceita = None
        if aceita and (d.get("base_metodo") or aceita.get("base_metodo") or aceita.get("codigo_metodo")):
            if (d.get("base_metodo") != aceita.get("base_metodo")
                    or aceita.get("decisao") != "retirar" and (
                        not d.get("metodo_aplicado") or d["metodo_aplicado"] != aceita.get("codigo_metodo"))):
                aceita = None
        if aceita and id_ == "matriz-riscos" and aceita.get("documentos_matriz") != d["documentos_matriz"]:
            aceita = None
        if (aceita and id_ in {"art-orcamento", "matriz-riscos", "recurso-misto"}
                and aceita["decisao"] == "manter" and aceita.get("justificativa", "").strip()):
            d.update(aceita)
        if aceita and aceita["decisao"] == "retirar" and not item and not id_.startswith("apoio-"):
            d.update(aceita)
        if aceita and item:
            antes, atual = aceita.get("valor_robo"), d["valor"]
            if antes is not None and atual is not None and abs(atual - antes) > abs(antes) * .02:
                continue
            if aceita["decisao"] == "retirar":
                retirados.add(item["id"])
            elif d.get("tipo_normativo") == "adequacao_fonte":
                if aceita["decisao"] == "manter" and aceita.get("justificativa", "").strip():
                    d.update(aceita)
                continue
            elif id_.startswith("bdi-"):
                continue
            elif aceita["decisao"] == "alterar":
                ordem_dec = _ordem_alteracao(aceita, (0, 0))
                campos_item = versoes.get(item["id"], {})
                if ordem_dec >= campos_item.get("quant", (-1, "", (0, 0))):
                    item["quant"] = _numero(aceita["novo_valor"])
                    if ordem_dec >= campos_item.get("justificativa", (-1, "", (0, 0))):
                        item["justificativa"] = aceita["justificativa"]
                    item["origem_correcao"] = f"Decisão R{aceita.get('rev') or 1}"
                elif "justificativa" not in campos_item and not item.get("justificativa"):
                    item["justificativa"] = aceita["justificativa"]
            d.update(aceita)
            if aceita["decisao"] == "manter" and d.get("composicao_id"):
                d["estado"] = "confirmada"
    itens = [i for i in itens.values() if i["id"] not in retirados]
    rotulos = {}
    for item in itens:
        chave = tuple(_normal(item.get(k) or "Geral") for k in ("bloco", "grupo"))
        rotulos.setdefault(chave, tuple(item.get(k) or "Geral" for k in ("bloco", "grupo")))
    for item in itens:
        chave = tuple(_normal(item.get(k) or "Geral") for k in ("bloco", "grupo"))
        item["bloco"], item["grupo"] = rotulos[chave]
    itens.sort(key=lambda i: tuple(_normal(i.get(k)) for k in ("bloco", "grupo", "descricao", "id")))
    cotacoes = {k: v for k, v in cotacoes.items() if any(s not in retirados | impedidos for s in v["servicos"])}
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


_CAMPOS_MAPA = CAMPOS_MAPA
_CAMPOS_FORNECEDOR = CAMPOS_FORNECEDOR
_CAMPOS_COMPLEMENTARES = CAMPOS_COMPLEMENTARES
_N_FORNECEDORES = N_FORNECEDORES


def _mapa(wb, cotacoes, *, infra=False):
    return escrever_mapa(wb, cotacoes, criar_aba=_aba, escrever_linha=_linha, infra=infra)


def _pesquisa_devolvida(row, id_, *, referencia_infra=False, decisao_referencia=False):
    def ler(campos, inicio, numericos=()):
        dados = {}
        for i, k in enumerate(campos, inicio):
            v = row[i] if i < len(row) else None
            if v in ("", None):
                continue
            if k in numericos:
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not _numero(v):
                    raise ValueError(f"Informe um preço numérico positivo na cotação {id_}.")
            elif k == "data":
                data = data_iso(v)
                if not data:
                    raise ValueError(f"Data inválida na cotação {id_}.")
                v = data.isoformat()
            elif k == "acesso" and isinstance(v, datetime):
                v = v.isoformat(sep=" ", timespec="minutes")
            elif not isinstance(v, (str, int)) or isinstance(v, bool):
                raise ValueError(f"Campo {k} inválido na cotação {id_}.")
            dados[k] = v.strip() if isinstance(v, str) else str(v) if k not in numericos else v
        return dados

    inicio_mapa = 12 + len(PARAMETROS)
    inicio_complementares = inicio_mapa + len(_CAMPOS_MAPA)
    inicio_fornecedores = inicio_complementares + len(_CAMPOS_COMPLEMENTARES)
    pesquisa = {"pesquisa": dict.fromkeys(PARAMETROS) | ler(PARAMETROS, 12),
                **{k: None for k in _CAMPOS_MAPA}, **ler(_CAMPOS_MAPA, inicio_mapa),
                "complementar": ler(_CAMPOS_COMPLEMENTARES, inicio_complementares, ("preco",)),
                "fornecedores": []}
    passo = len(_CAMPOS_FORNECEDOR)
    fim_base = inicio_fornecedores + _N_FORNECEDORES * passo
    if decisao_referencia:
        pesquisa["complementar"].update(ler(("decisao_atualizacao",), fim_base + 1))
    colunas = (*range(inicio_fornecedores, fim_base, passo),
               *range(fim_base + int(referencia_infra) + int(decisao_referencia), len(row), passo))
    for coluna in colunas:
        fornecedor = ler(_CAMPOS_FORNECEDOR, coluna, ("preco",))
        if fornecedor:
            pesquisa["fornecedores"].append(fornecedor)
    return pesquisa


def _memorial(wb, levantamento, itens):
    ws = _aba(wb, "Memorial", ("Serviço ID", "Bloco", "Disciplina", "Serviço", "Ambiente", "Documento", "Página",
                              "Linha", "Operação", "Operandos", "Parcela", "Arquivo", "Desconto", "Multiplicador",
                              "Quantidade adotada", "Critério"),
              (25, 17, 20, 45, 16, 16, 9, 13, 12, 20, 12, 25, 12, 13, 16, 22))
    for item in itens:
        quant = item.get("origem_quantidade") or {}
        parcelas = _parcelas_adotadas(item)
        if item.get("memoria_conjunto"):
            componentes = item["memoria_conjunto"]
            parcelas = [p for componente in componentes for p in _parcelas_adotadas(componente)] or parcelas
        for p in parcelas or [{"origem": {}}]:
            o = p["origem"]
            _linha(ws, (item["id"], item.get("bloco"), item.get("grupo"), item["descricao"], p.get("ambiente"),
                        o.get("documento"), o.get("pagina"), o.get("linha"), p.get("operacao"), p.get("operandos"),
                        _numero(p.get("quant")), o.get("arquivo"), p.get("desconto"), p.get("multiplicador"),
                        _numero(item.get("quant")), item.get("origem_correcao") or quant.get("tipo")))
    return ws


def _parcelas_adotadas(item):
    medida = item.get("origem_quantidade") or {}
    origens = medida.get("origens") or []
    parcelas = [p for p in item.get("parcelas") or [] if not origens or p["origem"] in origens]
    return parcelas or [{"origem": o, "quant": medida.get("quant")} for o in origens or item.get("origens", [])]


def _bdi(wb, dados, encargos, regime):
    ws = _aba(wb, "BDI", ("Tipo", "Taxa", "Competência", "Arquivo", "Aba", "Célula"), (32, 12, 14, 55, 24, 14))
    for i, tipo in enumerate(("normal", "reduzido"), 2):
        _linha(ws, (tipo.capitalize(), _numero(dados.get(tipo)), dados.get("mes"), dados.get("arquivo"),
                    dados.get("aba"), (dados.get("celulas") or ["", ""])[i-2]))
        ws[f"B{i}"].number_format = "0.00%"
    for descricao, valor, celula in dados.get("parametros", []):
        _linha(ws, (descricao, valor, dados.get("mes"), dados.get("arquivo"), dados.get("aba"), celula))
    for fonte, fonte_encargos in encargos.items():
        for tipo, valor in fonte_encargos.get("percentuais", {}).get(regime, {}).items():
            n = _linha(ws, (f"Encargos {fonte} · {tipo}", _numero(valor) / 100, fonte_encargos["mes"],
                            fonte_encargos["arquivo"]))
            ws[f"B{n}"].number_format = "0.00%"
    if "SINAPI" not in encargos:
        _linha(ws, ("Encargos SINAPI", None, None, "Conferir os percentuais no relatório da edição"))
    _linha(ws, ("Outros encargos", None, None, "Consultar sistema e regime em ORIGEM e Composições."))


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
        parcela = f"E{n}*F{n}"
        if comp.get("arredondar_parcela"):
            parcela = f"ROUND({parcela},2)"
        _linha(ws, (item["id"], ref.get("codigo"), ref.get("descricao"), ref.get("un"), coef, formula,
                    f'=IF(E{n}=0,0,IF(ISNUMBER(F{n}),{parcela},""))',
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
    ws = _aba(wb, "Orçamento", (info.get("obra") or "Orçamento de edificação",),
              (24, 17, 21, 17, 56, 9, 11, 13, 10, 13, 14, 14, 28, 32, 12, 36, 36), repetir="1:2")
    _linha(ws, ("ID", "Referência", "Bloco", "Disciplina", "Descrição dos serviços", "Un.", "Qde.", "Sem BDI",
                "BDI", "Com BDI", "Parcial", "Tipo de BDI", "Justificativa", "Fonte do preço unitário", None,
                "Memória do ajuste excepcional", "Documento de aprovação do ajuste"))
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
        bloqueada = (item.get("decisao_fonte") and decisoes[item["decisao_fonte"]]["decisao"] != "manter"
                     or comp.get("confirmacao_expressa") and d.get("estado") != "confirmada"
                     and comp.get("estado") != "confirmada")
        receita = (comp.get("por_regime", {}).get(regime) or {}).get("depois")
        cot = _cotacao_do_item(item, cotacoes, regime, "servico")
        ref = item.get("referencia") or comp.get("base") or {}
        custo = _numero(item.get("custos", {}).get(regime))
        tabela = preco_tabela(ref, regime)
        if custo is not None and tabela is not None and ref.get("fonte") in ("SINAPI", "SICRO") and not comp:
            custo = min(custo, tabela)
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
            celula = f"'Composições'!G{linha}"
            sem_bdi = f'=IF(ISNUMBER({celula}),{celula},"")'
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
        origem_preco = {"referencia": ref, "cotacao": cot}
        ajuste = (item.get("ajustes_preco") or {}).get(regime) or {}
        if preco_revisado is not None and not bloqueada:
            origem_preco.update(preco_aprovado=float(preco_revisado), ajuste=ajuste)
        if bloqueada or item.get("bloqueio_normativo") and not (cot and custo is not None):
            rotulo_fonte = "Pendente de decisão"
        elif cot:
            rotulo_fonte = cotacoes[cot].get("metodo") or "Pesquisa pendente no Mapa"
        elif comp:
            rotulo_fonte = f"Composição analítica {comp['id']}"
        else:
            rotulo_fonte = " ".join(filter(None, (ref.get("fonte"), ref.get("mes")))) or "Fonte pendente"
        n = ws.max_row + 1
        _linha(ws, (id_, ref.get("codigo") or comp.get("id"), *chave, item["descricao"], item["un"], quant, sem_bdi,
                    f'=IF(L{n}="reduzido",IF(ISNUMBER(BDI!$B$3),BDI!$B$3,""),IF(ISNUMBER(BDI!$B$2),BDI!$B$2,""))',
                    f'=IF(AND(ISNUMBER(H{n}),ISNUMBER(I{n})),ROUND(H{n}*(1+I{n}),2),"")',
                    f'=IF(ISNUMBER(J{n}),ROUND(G{n}*J{n},2),"")', tipo, ajuste.get("justificativa") or item.get("justificativa"), rotulo_fonte, None,
                    ajuste.get("memoria"), ajuste.get("aprovacao")), formulas=(8, 9, 10, 11))
        ws[f"I{n}"].number_format = "0.00%"
        for col in "HJK":
            ws[f"{col}{n}"].number_format = '#,##0.00'
        _linha(origem, (id_, item["descricao"], item.get("origens"), origem_preco, item.get("origem_correcao")))
        linhas[id_] = n
        grupos[chave].append(n)
        totais.append(parcial)
    if subtotal:
        ws[f"K{subtotal[-1]}"] = f"=SUM(K{subtotal[-1]+1}:K{ws.max_row})"
    ids = set(linhas)
    if not any(p is not None for p in totais):
        rotulo_total = "TOTAL PENDENTE"
    elif None in totais or any(_pendencia_preco_ou_escopo(d, ids) for d in decisoes.values()):
        rotulo_total = "TOTAL PARCIAL"
    else:
        rotulo_total = "TOTAL GERAL"
    total_row = _linha(ws, (None, None, None, None, rotulo_total))
    for linha, anterior in zip(subtotal, [None, *subtotal]):
        ws[f"O{linha}"] = f"=K{linha}" + (f"+O{anterior}" if anterior else "")
    ws.column_dimensions["O"].hidden = True
    ws[f"K{total_row}"] = f"=O{subtotal[-1]}" if subtotal else "=0"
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
    orc = wb["Orçamento"]
    rotulo = orc.cell(orc.max_row, 5).value
    _linha(ws, ("TOTAL" if rotulo == "TOTAL GERAL" else rotulo, None,
                f"=SUM(C2:C{fim})" if linhas else "=0"), formulas=(3,))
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


def _nome_fonte(arquivo):
    return Path(str(arquivo).replace("\\", "/")).name if arquivo else None


def origem_levantamento(dados):
    """Traduz também o registro JSON das revisões anteriores para o cartão da decisão."""
    if isinstance(dados, str):
        try:
            dados = json.loads(dados)
        except ValueError:
            return dados
    if not isinstance(dados, dict):
        return ""
    partes = [f"{nome} {dados[k]}" for k, nome in (("documento", "Documento"), ("pagina", "página"),
               ("linha", "linha"), ("aba", "aba")) if dados.get(k) not in (None, "")]
    if dados.get("arquivo"):
        partes.append(_nome_fonte(dados["arquivo"]))
    return " · ".join(partes)


def _local_medicao(pendente):
    origem = pendente.get("origem") or {}
    linha = pendente.get("linha_transcrita") or {}
    return (origem.get("documento"), origem.get("pagina"), origem.get("linha"), _nome_fonte(origem.get("arquivo")),
            origem.get("aba"), linha.get("grupo"), linha.get("localizacao"))


def relatorio_medicoes(destino, pendencias):
    """Lista de conferência, sem preços e sem colunas de quantidade importáveis."""
    wb = Workbook()
    try:
        wb.remove(wb.active)
        resumo = _aba(wb, "Resumo", ("Conferência do levantamento", "Linhas"), (92, 12))
        resumo.freeze_panes = "A2"
        ws = _aba(wb, "Pendências",
                  ("Documento", "Página", "Linha", "Serviço ou trecho", "Motivo", "Grupo", "Localização",
                   "Bloco", "Unidade", "Coluna de origem", "Arquivo", "Aba", "Identificador"),
                  (17, 10, 18, 48, 52, 24, 28, 20, 11, 22, 34, 22, 31))
        fontes, grupos, motivos = Counter(), Counter(), Counter()
        for p in pendencias:
            doc, pagina, linha, arquivo, aba, grupo, local = _local_medicao(p)
            dados = p.get("linha_transcrita") or {}
            motivo = str(p.get("motivo") or "Confira a medição no projeto.")
            fonte = origem_levantamento({"documento": doc, "pagina": pagina, "arquivo": arquivo, "aba": aba})
            fontes[fonte or "Origem não informada"] += 1
            grupos[str(grupo or "").strip() or "Grupo não informado"] += 1
            motivos[motivo] += 1
            descricao = dados.get("descricao") or "Linha sem identificação"
            n = _linha(ws, (doc, pagina, linha, descricao, motivo, grupo, local, dados.get("bloco"),
                            dados.get("un"), dados.get("coluna"), arquivo, aba, p.get("id")))
            for c in ws[n]:
                c.alignment = Alignment(vertical="center", wrap_text=True)
                if n % 2 == 0:
                    c.fill = PatternFill("solid", fgColor="EAF2F8")
            ws.row_dimensions[n].height = min(360, 18 * max(3, 1 + len(motivo) // 40, 1 + len(str(descricao)) // 37))
        ws.auto_filter.ref = ws.dimensions
        ws.oddFooter.center.text = "Pendências para conferência • página &P de &N"
        for aviso in ("Cada quadro conta as mesmas linhas. Filtre a aba Pendências para conferir os detalhes.",
                      "Corrija a fonte da medição, confira o escopo e refaça o orçamento.",
                      "Use o modelo de quantitativos para enviar medições. Esta lista serve só para conferência."):
            n = _linha(resumo, (aviso,))
            resumo.merge_cells(start_row=n, start_column=1, end_row=n, end_column=2)
            resumo.cell(n, 1).alignment = Alignment(vertical="center", wrap_text=True)
            resumo.row_dimensions[n].height = 32
        for titulo, contagem in (("Documento e página ou planilha de origem", fontes),
                                 ("Grupo de serviços", grupos), ("Motivo da pendência", motivos)):
            _faixa(resumo, _linha(resumo, (titulo, "Linhas")))
            for rotulo, total in contagem.most_common():
                n = _linha(resumo, (rotulo, total))
                resumo.cell(n, 1).alignment = Alignment(vertical="center", wrap_text=True)
                resumo.row_dimensions[n].height = min(360, 18 * max(2, 1 + len(rotulo) // 76))
        _faixa(resumo, _linha(resumo, ("Total de linhas para conferência", sum(motivos.values()))), cor="226356")
        wb.save(destino)
        return destino
    finally:
        wb.close()


def _auditoria(wb, levantamento, decisoes, alertas, edicoes):
    orig = wb["ORIGEM"] if "ORIGEM" in wb else _aba(wb, "ORIGEM", ("ID", "Destino", "Origem"), (25, 55, 55))
    for excluida in levantamento.get("excluidas", []):
        _linha(orig, (excluida["id"], excluida["motivo"], excluida.get("origem")))
    for fonte, dados in sorted(edicoes.items()):
        _linha(orig, (fonte, "Edição da referência", dados))
    ws = _aba(wb, "DIVERGÊNCIAS", ("Linhas", "Localização", "Quantidades", "Escolha", "Motivo"), (26, 25, 48, 42, 44))
    for d in levantamento.get("divergencias", []):
        _linha(ws, [d.get(k) for k in ("linhas", "localizacao", "valores", "escolhido", "motivo")])
    ws = _aba(wb, "AVISOS", ("Aviso", "Origem"), (75, 54))
    for a in alertas:
        _linha(ws, (a,))
    for a in levantamento.get("avisos", []):
        if isinstance(a, dict):
            _linha(ws, (a.get("mensagem") or a.get("motivo"), a.get("origens") or a.get("origem")))
    pendencias = {f"levantamento-{p['id']}": p for p in levantamento.get("pendencias", [])
                  if isinstance(p, dict) and p.get("id")}
    ws = _aba(wb, "DECISÕES",
              ("ID", "Serviço", "Motivo", "Decisão", "Justificativa", "Servidor", "Data", "Revisão", "Serviço ID",
               "Confirmar", "Documento", "Página", "Linha", "Arquivo", "Aba", "Grupo", "Localização"),
              (34, 42, 57, 15, 44, 22, 22, 12, 24, 14, 20, 12, 15, 38, 25, 25, 32))
    ws.column_dimensions["I"].hidden = True
    for d in decisoes.values():
        pendente = pendencias.get(d["id"]) or {}
        campos = [d.get(k) for k in ("id", "descricao", "motivo", "decisao", "justificativa",
                                    "servidor", "quando", "rev", "servico_id", "exige_confirmacao")]
        campos.extend(_local_medicao(pendente))
        n = _linha(ws, campos)
        for c in ws[n]:
            c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[n].height = min(300, 18 * max(3, 1 + len(str(d.get("motivo") or "")) // 43,
                                                        1 + len(str(d.get("descricao") or "")) // 33))
    ws.auto_filter.ref = ws.dimensions

    alternativas = [(d, ref) for d in decisoes.values() for ref in d.get("alternativas_sinapi", [])]
    if alternativas:
        ws = _aba(wb, "Triagem SINAPI",
                  ("Serviço ID", "Serviço ou material do levantamento", "Insumo", "Mês", "Composição a conferir",
                   "Descrição da composição", "Unidade", "Decisão ID"), (20, 45, 15, 13, 22, 70, 12, 26))
        for d, ref in alternativas:
            n = _linha(ws, (d["servico_id"], d["descricao"], ref.get("insumo_identificado"), ref["mes"],
                            ref["codigo"], ref["descricao"], ref["un"], d["id"]))
            for cel in ws[n]:
                cel.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[n].height = 72
        ws.auto_filter.ref = ws.dimensions


def _identificacao(wb, numero, papel, rev, lote, modalidade=MODALIDADE):
    ws = wb.create_sheet(IDENTIFICACAO)
    for linha in (("Modalidade", modalidade), ("Processo", str(numero)), ("Papel", papel),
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
        return bool(meta and meta["modalidade"] in MODALIDADES_TABULARES)
    finally:
        wb.close()


def _pendencia_preco_ou_escopo(decisao, ids_itens):
    if decisao.get("decisao") != "a decidir":
        return False
    id_ = str(decisao.get("id") or "")
    servico_id = decisao.get("servico_id")
    return (bool(decisao.get("exige_confirmacao")) or bool(servico_id) and servico_id not in ids_itens
            or id_.startswith(("levantamento-", "linha-", "edicao-", "bdi-", "apoio-")))


_DECISOES_DOCUMENTAIS = {"art-orcamento", "matriz-riscos", "origem-recurso", "recurso-misto"}


def decisao_impede_juntada(decisao, ids_itens):
    if decisao.get("id") in _DECISOES_DOCUMENTAIS:
        texto = decisao.get("justificativa")
        return decisao.get("decisao") != "manter" or not isinstance(texto, str) or not texto.strip()
    return _pendencia_preco_ou_escopo(decisao, ids_itens)


def _checagem(arquivo, papel, *, exigir_documentacao=False, revisao=None):
    w = load_workbook(arquivo, read_only=True, data_only=True, keep_links=False)
    try:
        meta = _ler_identificacao(w)
        necessarias = {"Memorial"} if papel == "memoria" else set(ABAS_PDF)
        if exigir_documentacao and papel != "memoria":
            necessarias.add("DECISÕES")
        if (not meta or meta["modalidade"] not in MODALIDADES_TABULARES or meta["papel"] != papel
                or revisao is not None and meta["modalidade"] != revisao.get("modalidade", MODALIDADE)):
            raise ValueError("Identificação civil inválida.")
        faltam = necessarias - set(w.sheetnames)
        if faltam:
            raise ValueError(f"Abas civis ausentes: {', '.join(sorted(faltam))}.")
        if revisao is not None and any(meta[k] != revisao.get(k) for k in ("modalidade", "numero", "rev", "lote")):
            raise ValueError("A planilha não corresponde ao resultado da revisão civil.")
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
            if ((exigir_documentacao and not parciais) or total is None or total != sum((p or 0 for p in parciais), Decimal(0))
                    or total != _numero(abc[-1][2]) or valores_abc != sorted((p or Decimal(0) for p in parciais), reverse=True)
                    or (len(cronograma[1]) > 2 and cronograma[1][2] and [_dinheiro(v) for v in cron] != subtotal)):
                raise ValueError("Os totais de orçamento, ABC e cronograma não fecham.")
            bdi_pendente = sum(1 for r in orc[2:-1] if r[0] and r[11] not in ("normal", "reduzido"))
            ids_orc = {r[0] for r in orc[2:-1] if r[0]}
            pendencias_escopo = 0
            esperadas = {"art-orcamento"}
            if revisao is not None:
                esperadas.update(d["id"] for d in revisao["decididos"] if d.get("id") in _DECISOES_DOCUMENTAIS)
            presentes = set()
            if "DECISÕES" in w:
                for row in list(w["DECISÕES"].values)[1:]:
                    if not row or row[0] is None:
                        continue
                    dec_reg = {"id": row[0], "decisao": row[3], "servico_id": row[8] if len(row) > 8 else None}
                    dec_reg["exige_confirmacao"] = len(row) > 9 and row[9]
                    dec_reg["justificativa"] = row[4] if len(row) > 4 else None
                    if (exigir_documentacao and (decisao_impede_juntada(dec_reg, ids_orc)
                                                 or row[0] in _DECISOES_DOCUMENTAIS and row[0] in presentes)
                            or not exigir_documentacao and _pendencia_preco_ou_escopo(dec_reg, ids_orc)):
                        pendencias_escopo += 1
                    presentes.add(row[0])
            if exigir_documentacao:
                faltam = esperadas - presentes
                pendencias_escopo += len(faltam)
                dados["decisoes_ausentes"] = sorted(faltam)
            dados.update(total=float(total), abc=float(_numero(abc[-1][2])),
                         entradas=[(r[0], *r[2:7], r[11]) for r in orc[2:-1] if r[0]],
                         sem_preco=parciais.count(None), bdi_pendente=bdi_pendente,
                         pendencias_escopo=pendencias_escopo)
        return dados
    finally:
        w.close()


def _texto_jpr(r, itens, comps, decisoes, cotacoes, info):
    # Sem nenhum preço com BDI o zero da fórmula de soma não é um valor orçado.
    blocos = defaultdict(lambda: dict.fromkeys(REGIMES))
    for item in itens:
        bloco = blocos[item.get("bloco") or "Geral"]
        for regime in REGIMES:
            preco = _numero(item["custos"].get(regime))
            taxa = _numero((r["bdi"].get(regime) or {}).get(
                "reduzido" if item["bdi_tipo"] == "reduzido" else "normal"))
            if preco is not None and taxa is not None:
                valor = _dinheiro(_numero(item["quant"]) * _dinheiro(preco * (1 + taxa)))
                bloco[regime] = (bloco[regime] or Decimal(0)) + valor
    totais = {f"total_{regime}": None for regime in REGIMES
              if not any(b[regime] is not None for b in blocos.values())}
    parcial = not r["comparaveis"]
    linhas_grupos = [f"- {bloco}: " + " · ".join(
        f"{regime} {reais_br(valores[regime], parcial=parcial)}" for regime in REGIMES)
        for bloco, valores in blocos.items()]
    metodos = [f"- {d['descricao']} · {d['justificativa']}" for d in decisoes.values()
               if d.get("metodo_aplicado") and d.get("decisao") == "manter" and d.get("justificativa")]
    fontes_usadas = set()
    for item in itens:
        comp = comps.get(item.get("composicao_id")) or {}
        if not any(v is not None for v in item.get("custos", {}).values()):
            continue
        refs = [item.get("referencia") or comp.get("base") or {}]
        for dados in (comp.get("por_regime") or {}).values():
            refs.extend(_referencias_componentes(dados.get("depois", [])))
        for ref in refs:
            if ref.get("fonte"):
                fontes_usadas.add((ref["fonte"], ref.get("mes") or "", str((ref.get("proveniencia") or {}).get("origem") or "")))
    bdi_linhas = []
    for regime in REGIMES:
        dados = r["bdi"].get(regime) or {}
        taxas = [f"{k} {taxa:.2%}".replace(".", ",") for k in ("normal", "reduzido")
                 if (taxa := _numero(dados.get(k))) is not None]
        arquivo = sei_impressao_orcamento.fonte_documento(dados.get("arquivo"))
        bdi_linhas.append(f"- {regime}: BDI {', '.join(taxas) or 'pendente'} · "
                          f"{arquivo or 'demonstrativo pendente'} {dados.get('aba') or ''}. "
                          "Composição de BDI na aba BDI. Encargos nos sistemas e regimes identificados em ORIGEM "
                          "e Composições. Conferir percentuais e correspondência das condições de execução.")
    encargos_linhas = [f"- Encargos {fonte} {dados['mes']}: {dados['percentuais']}. "
                       f"Fonte: {sei_impressao_orcamento.fonte_documento(dados['arquivo'])}."
                       for fonte, dados in r["encargos"].items()]
    ajustes_jpr = [f"- Ajuste de {item['descricao']} ({regime}): {ajuste['justificativa']}. "
                   f"Memória: {ajuste['memoria']}. Aprovação: {ajuste['aprovacao']}."
                   for item in itens for regime, ajuste in (item.get("ajustes_preco") or {}).items()]
    infra = r["modalidade"] == MODALIDADE_QUADRO_INFRA
    if infra:
        for grupo, ramo in sorted(r["classificacao_grupos"].items()):
            sistema = {"transportes": "SICRO", "demais": "SINAPI"}.get(ramo, "confirmar a base")
            linhas_grupos.append(f"- {grupo} — {sistema}")
    return rascunho_jpr(
        {**r, **totais, "ajustes_jpr": ajustes_jpr},
        extra_iii=metodos,
        obra_padrao="Obra de infraestrutura." if infra else "Obra de edificação.",
        titulo_grupos="Valor por bloco",
        linhas_grupos=linhas_grupos,
        fontes_usadas=fontes_usadas,
        bdi_linhas=bdi_linhas,
        encargos_linhas=encargos_linhas,
        metodo_texto=("SICRO para transportes e SINAPI para demais grupos, limitados à mediana publicada. "
                      if infra else "Referências oficiais na ordem aplicável. SINAPI limitado à mediana publicada. ")
                     + "Nas cotações subsidiárias documentadas, o método segue o art. 22 da IN 004.",
        decisoes=decisoes.values(),
        cotacoes=cotacoes.values(),
        info=info,
    )


def _referencias_componentes(componentes):
    for comp in componentes:
        yield comp.get("referencia") or {}
        yield from _referencias_componentes(comp.get("componentes", []))


def montar_edificacao(dir_rev: Path, levantamento: dict, grupos: list[dict], info: dict,
                      data_base: dict[str, str], bdi: dict) -> dict:
    """Monta, recalcula e confere os três editáveis antes de publicar resultado.json."""
    import sei_montagem as M

    info = {**info, "origem_recurso": confirmar_recurso(info.get("origem_recurso"), info)}
    dir_rev = Path(dir_rev).resolve()
    dir_rev.mkdir(parents=True, exist_ok=True)
    nome_rev = re.fullmatch(r"R(\d+)", dir_rev.name)
    rev = int(info.get("rev") or (nome_rev[1] if nome_rev else 1))
    numero = info.get("numero") or dir_rev.parent.name
    infra = bool((info.get("escopo_civil") or {}).get("infraestrutura"))
    modalidade = MODALIDADE_QUADRO_INFRA if infra else MODALIDADE
    lote = assinatura([modalidade, numero, rev, levantamento, grupos, info, data_base, bdi])
    itens, comps, decisoes, cotacoes, aprovadas = _preparar(levantamento, grupos, info, data_base)
    mes = info.get("mes_planilha") or max(data_base.values(), default="")
    alertas = [f"Competência da planilha: {mes}."] if mes else ["Competência da planilha indisponível."]
    alertas.extend(f"{i['descricao']}. {i['aviso_quant']}" for i in itens if i.get("aviso_quant"))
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
    origem = info["origem_recurso"]
    if origem.get("tipo") == "misto":
        alertas.append("Recurso misto: aplicada a ordem da União em toda a obra. Avalie em Decisões a separação das parcelas.")
    if origem.get("aviso"):
        alertas.append(origem["aviso"])
    alertas.extend(aviso_bdi(bdi))
    for fonte, motivo in (info.get("pendencias_edicao") or {}).items():
        alertas.append(f"{fonte}: {motivo}.")
    for c in cotacoes.values():
        alertas.extend(f"{c['especificacao']}: {a}" for a in c["alertas"])
    if not _numero(info.get("prazo")):
        alertas.append("Cronograma pendente de prazo em Dados da obra.")
    abertas = sum(c["preco"] is None for c in cotacoes.values())
    acesso = datetime.now().astimezone().isoformat(timespec="minutes")
    edicoes = {f: {"competencia": m, "data_base": m, "acesso": acesso,
                  "situacao": (info.get("pendencias_edicao") or {}).get(f) or "consultada"}
               for f, m in data_base.items()}
    conferencia, totais, completos, arquivos = {}, {}, {}, {}
    with TemporaryDirectory(prefix=".montagem-civil-", dir=dir_rev) as tmp:
        tmp = Path(tmp)
        for papel in M.PAPEIS:
            wb = Workbook()
            wb.remove(wb.active)
            if papel == "memoria":
                _memorial(wb, levantamento, itens)
            else:
                mapa = _mapa(wb, cotacoes, infra=infra)
                _bdi(wb, bdi.get(papel) or {}, info.get("encargos") or {}, papel)
                linhas, por_grupo, linha_total, total, completo = _orcamento(
                    wb, itens, comps, decisoes, cotacoes, mapa, papel, info, bdi.get(papel) or {})
                wb["Orçamento"].print_area = f"B1:N{linha_total}"
                _memorial(wb, levantamento, itens)
                _abc(wb, linhas)
                _cronograma(wb, por_grupo, info.get("prazo"))
                wb._sheets = [wb[n] for n in ABAS_PDF] + ([wb["ORIGEM"]] if "ORIGEM" in wb else [])
                totais[papel], completos[papel] = float(total), completo
            if escopo := info.get("escopo_civil"):
                ws = _aba(wb, "Escopo", ("Demanda", "Identificação no processo"), (30, 110))
                ws.freeze_panes = "B2"
                for chave, valor in [
                        ("Intervenção", escopo["tipo"]),
                        ("Quantidade adotada", "Saldo a executar" if escopo["saldo"] else "Quantidade de projeto"),
                        ("Grupo", escopo.get("grupo") or "Todos os grupos da intervenção"),
                        ("Fonte", escopo["fonte"]), ("Pedido", escopo.get("pedido")),
                        ("Modalidade do BDI", ("Normal e reduzido por regime" if infra else
                                               escopo.get("modalidade_bdi") or "A confirmar em Dados da obra")),
                        ("Fonte da modalidade", ", ".join(escopo.get("fontes_bdi") or [])),
                        *(("Condição a conferir", c) for c in escopo.get("condicoes", []))]:
                    _linha(ws, (chave, valor))
                    celula = ws.cell(ws.max_row, 2)
                    celula.data_type = "s"
                    celula.alignment = Alignment(wrap_text=True, vertical="top")
                    ws.row_dimensions[ws.max_row].height = 16 * (1 + len(str(valor)) // 85)
            _auditoria(wb, levantamento, decisoes, alertas, edicoes)
            _identificacao(wb, numero, papel, rev, lote, modalidade)
            sei_impressao_orcamento.formatar(wb, _ler_identificacao(wb))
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

    ids_itens = {i["id"] for i in itens}
    comparaveis = (bool(itens) and not abertas and all(completos.values())
                    and not any(i["bdi_tipo"] == "a decidir" for i in itens)
                    and not any(_pendencia_preco_ou_escopo(d, ids_itens) for d in decisoes.values()))
    vantajoso = None
    if comparaveis and len(set(totais.values())) > 1:
        vantajoso = min(totais, key=totais.get)
    for papel, aprovada in aprovadas.items():
        aprovada.update(arquivo=planilhas[papel], rev=rev)
    jpr = dir_rev / "justificativa_preco_referencial.md"
    r = {"modalidade": modalidade, "versao_planilha": VERSAO_PLANILHA,
         "escopo_civil": info.get("escopo_civil"), "fontes_civis": info.get("fontes_civis"),
         "numero": str(numero), "rev": rev, "lote": lote, "obra": info.get("obra"),
         "planilhas": planilhas, "conferencia": conferencia, "coerentes": True,
         "divergencias": len(levantamento.get("divergencias", [])), "alertas": alertas,
         "decididos": list(decisoes.values()), "total_onerado": totais["onerado"],
         "total_desonerado": totais["desonerado"], "vantajoso": vantajoso, "comparaveis": comparaveis,
         "cotacoes_abertas": abertas, "cotacoes": list(cotacoes.values()), "itens": itens,
         "data_base": data_base, "mes_planilha": mes, "bdi": bdi, "aprovada": aprovadas,
         "versao_regras": VERSAO_REGRAS_MONTAGEM, "origem_recurso": origem, "ordem_parametros": ordem(
             origem, ramo="infraestrutura" if infra else "edificacao"), "edicoes": edicoes,
         "data_edital": info.get("data_edital"), "encargos": info.get("encargos") or {},
         "divergencias_normativas": [d for d in decisoes.values() if d.get("tipo_normativo") == "fonte_fora_da_ordem"],
         "justificativa_preco_referencial": str(jpr)}
    if infra:
        por_grupo = {}
        for item in itens:
            por_grupo.setdefault(item["grupo"], set()).add(item.get("ramo", "duvida"))
        r["classificacao_grupos"] = {grupo: next(iter(ramos)) if len(ramos) == 1 else "duvida"
                                     for grupo, ramos in por_grupo.items()}
    N._gravar_texto_atomico(jpr, _texto_jpr(r, itens, comps, decisoes, cotacoes, info))
    r["hashes_planilhas"] = M.hashes_planilhas(planilhas)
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
        if (not meta or meta["modalidade"] not in MODALIDADES_TABULARES
                or meta["modalidade"] != resultado.get("modalidade", MODALIDADE)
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
            fim = len(titulos_mapa())
            extras = next(wb["Mapa"].values, ())[fim:fim + 2]
            referencia = meta["modalidade"] == MODALIDADE_QUADRO_INFRA and extras[:1] == (REFERENCIA_MAPA_INFRA,)
            decisao = referencia and extras[1:] == (DECISAO_REFERENCIA_MAPA,)
            for id_, row in cotacoes_arq.items():
                c = cotacoes_orig[id_]
                if tuple(row[1:5]) != (c["tipo"], c["especificacao"], c["un"], ", ".join(c["regimes"])):
                    raise ValueError(f"Identificação alterada na cotação {id_}.")
                if _numero(row[5]) != _numero(c["preco"]):
                    raise ValueError(f"Preço apurado da cotação {id_} é calculado. Preencha as evidências no Mapa.")
                pesquisa = _pesquisa_devolvida(row, id_, referencia_infra=referencia, decisao_referencia=decisao)
                if any(v != c.get(k, {} if k == "complementar" else [] if k == "fornecedores" else None)
                       for k, v in pesquisa.items()):
                    cotacoes[id_] = {**pesquisa, "base_pesquisa": c.get("base_pesquisa")}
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
                    ref = i.get("referencia") or {}
                    publicado = preco_tabela(ref, papel)
                    atual = _numero(i["custos"][papel])
                    teto = min(publicado, atual) if publicado is not None and atual is not None else atual
                    if i.get("bloqueio_normativo") or teto is None:
                        raise ValueError(f"Resolva a fonte do preço do serviço {id_} em Decisões ou no Mapa.")
                    if _numero(row[7]) > teto:
                        motivo = ("não pode superar a mediana do SINAPI nem elevar o preço referencial"
                                  if ref.get("fonte") == "SINAPI" else "não pode elevar o preço referencial")
                        raise ValueError(f"O preço do serviço {id_} {motivo}.")
                    memoria, aprovacao = (row[k] if len(row) > k else None for k in (15, 16))
                    if not all(isinstance(v, str) and v.strip() for v in (memoria, aprovacao)):
                        raise ValueError(f"Informe memória e aprovação do ajuste excepcional no serviço {id_}.")
                    campos.update(preco_revisado=float(row[7]), memoria_preco=memoria.strip(),
                                  aprovacao_preco=aprovacao.strip(), justificativa=justificativa.strip())
                if isinstance(justificativa, str) and justificativa.strip() != (i.get("justificativa") or ""):
                    campos["justificativa"] = justificativa.strip()
                if campos:
                    itens[id_] = {"base": _base_item(i), "campos": campos}
                    if "quant" in campos and i.get("base_quant"):
                        itens[id_]["base_quant"] = i["base_quant"]
                    if "preco_revisado" in campos:
                        itens[id_]["base_preco"] = _base_preco(i, papel)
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

    pasta = Path(planilhas["onerado"]).parent
    try:
        revisao = json.loads((pasta / "resultado.json").read_text(encoding="utf-8"))
        if not isinstance(revisao["decididos"], list) or not all(isinstance(d, dict) for d in revisao["decididos"]):
            raise ValueError("Decisões inválidas")
    except (OSError, ValueError, KeyError, TypeError):
        return {"coerentes": False, "erros": 1, "mensagens": ["Resultado da revisão civil ausente ou inválido."]}
    erros = []
    conferidas = {}
    with TemporaryDirectory(prefix=".conferir-civil-", dir=pasta) as tmp:
        for papel in M.PAPEIS:
            try:
                arq = Path(tmp) / f"{papel}.xlsx"
                with load_workbook_context(planilhas[papel], keep_links=True) as wb:
                    if wb._external_links:
                        raise ValueError("A planilha tem vínculos externos.")
                copyfile(planilhas[papel], arq)
                conf = _checagem(M.recalcular(arq), papel, exigir_documentacao=True, revisao=revisao)
                conferidas[papel] = conf
                if conf.get("sem_preco"):
                    erros.append(f"{papel}: {conf['sem_preco']} item(ns) sem preço ou BDI.")
                if conf.get("bdi_pendente"):
                    erros.append(f"{papel}: {conf['bdi_pendente']} item(ns) com BDI a decidir.")
                if conf.get("pendencias_escopo"):
                    ausentes = conf.get("decisoes_ausentes")
                    detalhe = f" Registros ausentes: {', '.join(ausentes)}." if ausentes else ""
                    erros.append(f"{papel}: {conf['pendencias_escopo']} pendência(s) em Decisões.{detalhe}")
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
