"""Montagem do orçamento na planilha-modelo da GERCON a partir do levantamento (sei_levantamento).

A planilha-modelo é uma "máquina": as abas de itens puxam a quantidade das abas de levantamento por fórmula.
O robô só preenche as células de entrada (sem fórmula) da 'L. GAP ', insere/apaga linhas sem quebrar as
fórmulas, e acrescenta as abas ORIGEM e DIVERGÊNCIAS. Onde há fórmula no modelo, não escreve."""
import ast
import hashlib
import operator
from collections import Counter
from contextlib import ExitStack, closing
from copy import deepcopy
import re
import unicodedata
from pathlib import Path

import openpyxl
import openpyxl.drawing.image
import openpyxl.reader.drawings
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.cell.cell import MergedCell
from openpyxl.formula.tokenizer import Tokenizer
from openpyxl.formula.translate import Translator

from sei_levantamento import achar_colunas, diverge, norm_rotulo, numero
from sei_levantamento import revisao_do_desenho as L_revisao_do_desenho
from sei_normas_edificacao import (
    MODALIDADES_TABULARES, AVISO_UNIAO, DECISAO_REFERENCIA_MAPA, PARAMETROS, avaliar_cotacao, aviso_bdi, classificar_grupo_infra,
    divergencia_normativa,
    ORIGENS_INFORMADAS, VERSAO_REGRAS_MONTAGEM, confirmar_recurso, escrever_mapa, normalizar_fonte_infra,
    documentos_matriz, ordem, preco_tabela, rascunho_jpr, reais_br, selecionar_edicoes, titulos_mapa, verba,
)

ENTRADAS_GAP = {"trecho": ("trecho",), "comp": ("comp.",), "secao": ("secao",), "tipo": ("tipo (simples",),
                "classe": ("classificacao tubo",), "prof_mont": ("prof. pv mont",), "prof_jus": ("prof. pv jus",),
                "largura": ("largura fundo vala",), "dext": ("diam. externo",), "vol_esc": ("volume escavacao",)}
N_TUBOS = {"simples": 1, "dupla": 2, "tripla": 3}
VALA_DIRETRIZ = ("Diretrizes de Projeto de Microdrenagem (SEINFRA/GEREST, dez/2023), item 5.3, e Diretrizes de "
                 "Execução 2010, itens 9.1 e 17.3-I: fundo da vala = 1,5 × diâmetro externo (Dext = 1,2 × Ø), talude "
                 "3:1 (V:H); seção St = 1,5·Dext·h + h²/3")
TITULOS_EXTRAS = ("ORIGEM", "DIVERGÊNCIAS", "AVISOS", "DECISÕES", "NOTAS PAV")  # abas do robô: não vão para o PDF
PREMISSA = "premissa declarada — "


class _ImagemBruta(openpyxl.drawing.image.Image):
    """Logotipo EMF/WMF do modelo: o openpyxl o descartaria ao abrir; aqui ele volta ao arquivo byte a byte."""

    def __init__(self, img):
        super().__init__(img)
        self._bruto = img.getvalue() if hasattr(img, "getvalue") else None
        if self.format == "wmf" and self._bruto:
            if self._bruto[40:44] == b" EMF":   # o Pillow chama EMF de "WMF"; WMF de verdade continua descartado
                self.format = "emf"

    def _data(self):
        return self._bruto if self.format == "emf" else super()._data()


openpyxl.reader.drawings.Image = _ImagemBruta


def aba(wb, nome):
    alvo = norm_rotulo(nome)
    return next((ws for ws in wb.worksheets if norm_rotulo(ws.title) == alvo), None)


def formula(v):
    return isinstance(v, str) and v.startswith("=")


# ---------------------------------------------------------------- deslocar referências ao inserir/apagar linhas
RE_CEL = re.compile(r"^(\$?[A-Z]{0,3})(\$?)(\d+)$")       # célula ou linha inteira; nome definido não casa


def _nova_linha(r, fim, delta, papel):
    """papel: "ini", "fim" ou "cel". Inserir delta>0 linhas depois de fim; apagar -delta linhas que terminam em fim.
    Célula apagada devolve None (vira #REF!, como no Excel)."""
    if delta > 0:
        return r + delta if r > fim or (papel == "fim" and r == fim) else r
    k = -delta
    z0 = fim - k + 1
    if r > fim:
        return r - k
    if r >= z0:
        return {"fim": z0 - 1, "ini": z0}.get(papel)
    return r


def _desloca_ref(ref, fim, delta):
    partes = ref.split(":")
    papeis = ("ini", "fim") if len(partes) == 2 else ("cel",)
    novas = []
    for p, papel in zip(partes, papeis):
        m = RE_CEL.match(p)
        if not m:
            if papel == "cel":
                return ref                                # nome definido, coluna inteira etc.
            novas.append((p, None))
            continue
        novas.append((m, _nova_linha(int(m[3]), fim, delta, papel)))
    if any(isinstance(m, re.Match) and r is None for m, r in novas):
        return "#REF!"
    if len(novas) == 2 and all(isinstance(m, re.Match) for m, _ in novas) and novas[0][1] > novas[1][1]:
        return "#REF!"                                    # intervalo todo dentro das linhas apagadas
    return ":".join(m if isinstance(m, str) else f"{m[1]}{m[2]}{r}" for m, r in novas)


def _desloca_formula(f, aba_alvo, aba_da_celula, fim, delta):
    tok = Tokenizer(f)
    mudou = False
    for t in tok.items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        v = t.value
        if "!" in v:
            pref, ref = v.rsplit("!", 1)
            if pref.startswith("[") or re.match(r"^'?\[", pref):
                continue                                  # vínculo externo (outra pasta de trabalho)
            folha = pref.strip("'").replace("''", "'")
        else:
            pref, ref, folha = None, v, aba_da_celula
        if folha != aba_alvo:
            continue
        novo = _desloca_ref(ref, fim, delta)
        if novo != ref:
            t.value = novo if novo == "#REF!" else f"{pref}!{novo}" if pref is not None else novo
            mudou = True
    return ("=" + "".join(t.value for t in tok.items)) if mudou else f


def ajustar_linhas(wb, ws, fim, delta, modelo=None, escritas=None):
    """Insere (delta>0) linhas depois de fim, copiando fórmulas e estilo da linha modelo (padrão: fim), ou apaga as
    -delta últimas linhas até fim. Corrige as referências de todas as abas à aba ws e as células já anotadas em
    escritas (aba ORIGEM). Devolve a nova última linha."""
    modelo = modelo or fim
    if not delta:
        return fim
    for e in list(escritas or ()):                      # o que já foi escrito abaixo de fim desce/sobe junto
        if formula(e["valor"]):                         # fórmula escrita pelo robô: as referências também mudam
            e["valor"] = _desloca_formula(e["valor"], ws.title, e["aba"], fim, delta)
        m = RE_CEL.match(e["celula"]) if e["aba"] == ws.title else None
        if m:
            r = _nova_linha(int(m[3]), fim, delta, "cel")
            if r is None:
                escritas.remove(e)
            else:
                e["celula"] = f"{m[1]}{r}"
    if delta > 0:
        ws.insert_rows(fim + 1, delta)
    else:
        ws.delete_rows(fim + delta + 1, -delta)
    for mr in list(ws.merged_cells.ranges):
        if mr.min_row > fim:
            mr.shift(0, delta)
    if ws.print_area:                                   # Anexo VIII em PDF: a área de impressão acompanha as linhas
        areas = [_desloca_ref(a.rsplit("!", 1)[-1], fim, delta) for a in str(ws.print_area).split(",")]
        ws.print_area = ",".join(a for a in areas if a != "#REF!")
    for nome in list(wb.defined_names.values()) + [d for w in wb.worksheets for d in w.defined_names.values()]:
        if nome.attr_text and "!" in nome.attr_text:    # nomes definidos que apontam para a aba
            nome.attr_text = _desloca_formula("=" + nome.attr_text, ws.title, None, fim, delta)[1:]
    dims = {k: (d.height, d.hidden) for k, d in ws.row_dimensions.items()}      # altura/oculta das linhas
    for k in [k for k in dims if k > fim + min(delta, 0)]:
        ws.row_dimensions[k].height, ws.row_dimensions[k].hidden = None, False
    for k, (h, ocul) in dims.items():
        if k > fim:
            ws.row_dimensions[k + delta].height, ws.row_dimensions[k + delta].hidden = h, ocul
    if delta > 0 and modelo in dims:
        for k in range(fim + 1, fim + delta + 1):
            ws.row_dimensions[k].height, ws.row_dimensions[k].hidden = dims[modelo]
    # 2026-11-09.5: o modelo R07 usa formatação condicional e quebras de página; validações de dados ele não tem (0 em
    # todas as abas), por isso data_validations não são deslocadas
    cfs = [(cf.sqref, cf.rules) for cf in ws.conditional_formatting]
    ws.conditional_formatting = ConditionalFormattingList()
    for sqref, regras in cfs:                           # intervalo que atravessa fim cresce/encolhe; apagado some
        novos = [n for n in (_desloca_ref(str(r), fim, delta) for r in sqref.ranges) if n != "#REF!"]
        for regra in regras if novos else ():
            regra.formula = [_desloca_formula("=" + f, ws.title, ws.title, fim, delta)[1:] for f in regra.formula]
            ws.conditional_formatting.add(" ".join(novos), regra)
    for b in list(ws.row_breaks.brk):
        b.id = _nova_linha(b.id, fim, delta, "cel")
        if b.id is None:
            ws.row_breaks.brk.remove(b)
    for w in wb.worksheets:
        for row in w.iter_rows():
            for c in row:
                if formula(c.value) and not (w is ws and delta > 0 and fim < c.row <= fim + delta):
                    c.value = _desloca_formula(c.value, ws.title, w.title, fim, delta)
    if delta > 0:
        for k in range(fim + 1, fim + delta + 1):
            for c in ws[modelo]:
                n = ws.cell(k, c.column)
                n.value = Translator(c.value, origin=c.coordinate).translate_formula(n.coordinate) \
                    if formula(c.value) else c.value
                if c.has_style:
                    n._style = c._style
    return fim + delta


# ---------------------------------------------------------------- blocos de rede na 'L. GAP '
def blocos_gap(ws, linha_cab):
    """[{"titulo", "linhas": [r...]}]: linhas de trecho (coluna A = PV/BL/CX) por título "REDE nn", até TOTAIS."""
    blocos, atual = [], None
    for r in range(linha_cab + 1, ws.max_row + 1):
        a = norm_rotulo(ws.cell(r, 1).value)
        if a.startswith("totais"):
            break
        if a.startswith("rede"):
            atual = {"titulo": str(ws.cell(r, 1).value).strip(), "linhas": [], "outras": []}
            blocos.append(atual)
        elif a in ("pv", "bl", "cx"):
            if atual is None:
                atual = {"titulo": "(sem título)", "linhas": [], "outras": []}
                blocos.append(atual)
            atual["linhas"].append(r)
        elif a and atual is not None and ws.cell(r, 6).value not in (None, ""):
            atual["outras"].append(r)                   # ex.: RAMAL C/ CORTE — não vem do quadro de trechos
    return [b for b in blocos if b["linhas"]]


def _par(a, b, d, e):
    return f"{norm_rotulo(f'{a or ''} {b or ''}')}|{norm_rotulo(f'{d or ''} {e or ''}')}"


def _grupos(trechos):
    g = {}
    for t in trechos:
        arq = t.get("origem", "").split(",")[0]
        g.setdefault((t.get("rede", ""), arq), []).append(t)
    return list(g.values())


def _casar_blocos(grupos, blocos, ws, c_comp):
    """Rede do projeto → bloco do modelo pelo conteúdo (comprimentos iguais); sem semelhança, pela ordem."""
    comps = [{ws.cell(r, c_comp).value for r in b["linhas"] if isinstance(ws.cell(r, c_comp).value, (int, float))
              and ws.cell(r, c_comp).value} for b in blocos]
    pvs = [{_par(*(ws.cell(r, c).value for c in (1, 2, 4, 5))) for r in b["linhas"]} for b in blocos]

    def nota(g, j):                                     # mesmo comprimento ou mesmo par de PV (de–para)
        return sum(any(not diverge(t["comp"], c) for c in comps[j]) or
                   _par(*_divide(t["de"]), *_divide(t["para"])) in pvs[j] for t in g)
    pares = sorted(((nota(g, j), i, j) for i, g in enumerate(grupos) for j in range(len(blocos))), reverse=True)
    usado_g, usado_b, casa = set(), set(), {}
    for score, i, j in pares:
        if score and i not in usado_g and j not in usado_b:
            casa[i] = j
            usado_g.add(i)
            usado_b.add(j)
    livres = [j for j in range(len(blocos)) if j not in usado_b]
    for i in range(len(grupos)):
        if i not in casa and livres:
            casa[i] = livres.pop(0)
    return casa


def _divide(pv):
    s = str(pv or "").strip()
    return (s.rsplit(" ", 1) + [""])[:2] if " " in s else [s, ""]


def _classe(t):
    m = norm_rotulo(t.get("material"))
    return "POLIETILENO" if "pead" in m or "poliet" in m else (t.get("classe") or None)


def _escrever(ws, r, col, valor, origem, res, nome_col, item=None, forcar=False):
    """item: id do item decidido pelo robô (aba DECISÕES); forcar: troca a fórmula do modelo (recomposição =ROUND(l*F))."""
    c = ws.cell(r, col)
    if isinstance(c, MergedCell):
        res["alertas"].append(f"{ws.title.strip()}!{c.coordinate}: célula mesclada em \"{nome_col}\"; "
                              f"valor do projeto ({valor}) não escrito")
        return
    if formula(c.value) and not _ARITMETICA.match(c.value) and not forcar:   # soma digitada (=18.57+…) é valor
        res["alertas"].append(f"{ws.title.strip()}!{c.coordinate}: o modelo tem fórmula em \"{nome_col}\"; "
                              f"valor do projeto ({valor}) não escrito")
        return
    c.value = valor
    res["escritas"].append({"aba": ws.title, "celula": c.coordinate, "valor": valor, "origem": origem, "item": item})


CAMPOS_TRECHO = ("comp", "secao", "tipo", "prof_mont", "prof_jus")


def _mantido(ws, r, col, motivo, res, item=None):
    """Valor da planilha-modelo que fica como premissa declarada (motivo): vai à ORIGEM e, com item, à DECISÕES."""
    c = ws.cell(r, col)
    if c.value not in (None, ""):                       # inclui a soma digitada "=18.57+3.51+…" dos ramais
        res["escritas"].append({"aba": ws.title, "celula": c.coordinate, "valor": c.value, "origem": motivo,
                                "item": item})


def _item(res, id_, descricao, unidade, valor=None):
    """Item decidido pelo robô (calculado ou premissa): o orçamentista mantém, retira ou altera (aba DECISÕES).
    valor: quantidade do item quando não é a soma das células (ex.: área da recomposição, em m²). Unidade "m" de
    profundidade/largura/espessura (id com prof_, vala_, base_, espessura_): as células valem cada uma, não somam."""
    res["_itens"].setdefault(id_, {"id": id_, "descricao": descricao, "unidade": unidade, "valor": valor,
                                   "igual": any(k in id_ for k in ("prof_", "vala_", "base_", "espessura_"))})


def _largura_info(info):
    """Largura de vala dada no bot: "largura vala: 1,20" (m) → 1.2; "vala: 1,5 x Dext" → ("dext", 1.5)."""
    info = info or {}
    if isinstance(info.get("largura_vala"), (int, float)):
        return info["largura_vala"]
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)\s*[x*×]\s*d\s*ext", norm_rotulo(info.get("vala")))
    return ("dext", float(m[1].replace(",", "."))) if m else None


def _ramal(ws, r):
    return norm_rotulo(ws.cell(r, 1).value).startswith("ramal")


def _sob_pavimento(lev, t):
    """Subrede do trecho do quadro (rede.trechos casado pela linha do quadro na origem) → subrede ou None."""
    rede = lev.get("rede") or {}
    o = (t.get("origem") or "").split(" — ")[0]          # linha zerada pela legenda: origem do quadro + " — …"
    rt = next((x for x in rede.get("trechos") or [] if o and x.get("origem", "").split("quadro: ")[-1] == o), None)
    return next((s for s in rede.get("subredes") or [] if rt and s["grupo"] == rt["grupo"] and t.get("de") in s["pvs"]),
                None)


def _largura_corte(lev):
    """Largura do corte do projetista por diâmetro ({0.6: (1.08, origem)}), da nota de recomposição."""
    return {x["tubo"]: (x["largura_corte"], x["origem"]) for x in (lev.get("pav") or {}).get("trechos") or []
            if x.get("tubo") and x.get("largura_corte")}


def _cols_vala(ws):
    """Colunas da recomposição (Área da Vala, Altura da Base) da 'L. GAP ', acima do cabeçalho dos trechos."""
    return achar_colunas(ws, {"area_vala": ("area da vala",), "base": ("altura da base",)})[1]


def _recompor(ws, r, larg, origem, res, item, cv, base, cols):
    """Recomposição da vala na linha r: área = largura × comprimento (fórmula na coluna Área da Vala) e a base.
    larg None: a largura de fundo de vala da própria linha (premissa declarada)."""
    f = ws.cell(r, cols["comp"]).coordinate
    o = ws.cell(r, cols["largura"]).coordinate if "largura" in cols else None
    _escrever(ws, r, cv["area_vala"], f"=ROUND({larg}*{f},2)" if larg else f"=ROUND({o}*{f},2)",
              origem, res, "área da vala", item=item, forcar=True)
    if "base" not in cv:
        return
    if isinstance(ws.cell(r, cv["base"]).value, (int, float)):
        _mantido(ws, r, cv["base"], base[1], res, item="L. GAP:base_recomposicao")
    elif base[0] is not None:
        _escrever(ws, r, cv["base"], base[0], base[1], res, "altura da base", item="L. GAP:base_recomposicao")


def _base_modelo(ws, cv, linhas):
    """Espessura da base da recomposição da planilha-modelo (primeira linha que a tem) → (valor, texto)."""
    v = next((ws.cell(r, cv["base"]).value for r in linhas if "base" in cv
              and isinstance(ws.cell(r, cv["base"]).value, (int, float))), None)
    padrao = ("; igual a base 19 cm + sub-base 16 cm do padrão SEINFRA 2022 de reconstrução do pavimento sobre a vala "
              "(SEINFRA-PADRÃO-RECUP_PAV-2022.dwg: e=19cm, e=16cm)") if v == 0.35 else ""
    return v, (f"{PREMISSA}espessura da base da recomposição da planilha-modelo"
               + (f" ({_br(v)} m)" if v is not None else "") + "; o projeto não traz a seção da recomposição" + padrao)


def _vala_diretriz(ws, r, cols, t):
    """(largura de fundo, escavação) da diretriz para o trecho simples da linha r, em fórmulas: fundo =ROUND(1,5×Dext)
    e escavação = média das seções St = 1,5·Dext·h + h²/3 nas duas pontas × comprimento. None se não cabe: rede dupla
    ou tripla, coluna ausente, largura com fórmula do modelo, escavação que não é largura × comprimento."""
    if N_TUBOS.get(t.get("tipo"), 1) != 1 or not {"dext", "prof_mont", "prof_jus", "largura", "vol_esc", "comp"} <= set(cols):
        return None
    c = {k: f"{ws.cell(r, cols[k]).column_letter}{r}" for k in cols}
    larg = f"=ROUND(1.5*{c['dext']},2)"
    o, p = ws.cell(r, cols["largura"]).value, ws.cell(r, cols["vol_esc"]).value
    tem = lambda k: re.search(rf"(?<![A-Z$]){ws.cell(r, cols[k]).column_letter}\$?{r}(?!\d)", str(p))
    if formula(o) and o != larg or not (formula(p) and tem("largura") and tem("comp")):
        return None
    m, j = c["prof_mont"], c["prof_jus"]
    return larg, f"=ROUND((({m}+{j})/2*{c['largura']}+({m}^2+{j}^2)/6)*{c['comp']},2)"


def _cols_pv(ws, linha_cab):
    """Colunas da 'L. GAP ' que contam o PV da linha (do título "POÇOS DE VISITA" até antes de "ESCORAMENTO":
    PVs, acréscimo e chaminé, como no R07). [] se o modelo não tiver os títulos."""
    acha = lambda chave: min((c.column for row in ws.iter_rows(max_row=linha_cab) for c in row
                              if norm_rotulo(c.value).startswith(chave)), default=None)
    ini, fim = acha("pocos de visita"), acha("escoramento")
    return list(range(ini, fim)) if ini and fim and fim > ini else []


def _pv_existente(ws, r, t, cols_pv, res, item=None):
    """Linha de trecho cujo PV de montante não é orçado (desenhado como existente/executado, ou trecho executado
    posto para decisão): zera as colunas que contam o PV (a fórmula do modelo contaria 1 PV por linha). Com item, a
    escrita guarda o valor do modelo em "original" (a decisão "alterar" o devolve)."""
    if not cols_pv:
        res["alertas"].append(f"L. GAP: o {t['de']} está desenhado como existente/executado, mas o robô não achou "
                              "as colunas de PV do modelo para tirá-lo da conta — conferir o nº de PV")
        return
    for c in cols_pv:
        v = ws.cell(r, c).value
        if formula(v) or isinstance(v, (int, float)):
            _escrever(ws, r, c, 0, f"PV existente/executado no desenho (legenda do projeto): a linha do trecho "
                      f"{t['de']}–{t['para']} conta só o tubo" if not item else
                      f"PV do trecho {t['de']}–{t['para']}, que o projeto marca como executado em outro contrato: "
                      "fora do orçamento até a decisão", res, "PV", item=item, forcar=True)
            if item and res["escritas"] and res["escritas"][-1]["aba"] == ws.title \
                    and res["escritas"][-1]["celula"] == ws.cell(r, c).coordinate:
                # 2026-12-22 (auditoria): preserva a fórmula original do PV se a base já veio zerada da revisão anterior.
                chave = f"{t.get('rede', '')}|{t.get('de')}|{t.get('para')}|{ws.cell(r, c).column_letter}"
                cel = ws.cell(r, c).coordinate
                guardado = (res.get("_originais_pv") or {}).get(chave)
                if v == 0 and guardado:
                    orig = guardado["valor"] if isinstance(guardado, dict) else guardado
                    orig_cel = guardado.get("celula") if isinstance(guardado, dict) else None
                    if formula(orig) and orig_cel and orig_cel != cel:
                        orig = Translator(orig, origin=orig_cel).translate_formula(cel)
                else:
                    orig = v
                    if v != 0:
                        res.setdefault("_originais_pv", {})[chave] = {"valor": v, "celula": cel}
                res["escritas"][-1]["original"] = orig


EXECUTADO = "L. GAP:executado_outro_contrato"


def _executado_para_decidir(ws, r, t, cols, cols_pv, res, lev):
    """Trecho que o projeto marca como executado em outro contrato num pedido de obra nova (fora_legenda): a linha
    fica zerada e vai ao item de decisão; "alterar" devolve tubo, PV e as BL do quadro desses trechos (calçadas e
    coluna B.L); os ramais executados não voltam e a descrição diz isso (task 12)."""
    rx = ((lev.get("ramais") or {}).get("executada") or {})
    ram = (f"; os {rx['n']} {'ramais' if rx['n'] > 1 else 'ramal'} ({_br(rx.get('m') or 0)} m) não voltam: lance-os "
           "nos itens de ramal" if rx.get("n") else "")
    _item(res, EXECUTADO, "Rede que o projeto marca como executada em outro contrato (fora do orçamento; o processo "
          "pede obra nova ou não fechou o escopo). Manter deixa fora; alterar para o comprimento total devolve o "
          f"tubo, os poços de visita e as bocas de lobo desses trechos (coluna B.L do quadro e calçadas){ram}. "
          "O tubo volta na proporção do comprimento digitado; as bocas de lobo desses trechos voltam todas, "
          "qualquer que seja o valor: para incluir só parte, ajuste as bocas de lobo à mão", "m", valor=0)
    res["_itens"][EXECUTADO]["valor"] = round(res["_itens"][EXECUTADO]["valor"] + (t.get("comp_projeto") or 0), 2)
    e = next((e for e in reversed(res["escritas"]) if e["aba"] == ws.title
              and e["celula"] == ws.cell(r, cols["comp"]).coordinate), None)
    if e:
        e.update(item=EXECUTADO, original=t.get("comp_projeto") or 0)
    if t.get("pv_fora"):
        _pv_existente(ws, r, t, cols_pv, res, item=EXECUTADO)


def _preencher_gap(wb, lev, res, anterior=None, info=None):
    ws = aba(wb, "L. GAP")
    trechos = (lev.get("gap") or {}).get("trechos") or []
    if not ws:
        if trechos:
            res["nao_coube"].append("Quadro da GAP sem aba 'L. GAP' na planilha-modelo")
        return
    linha, cols = achar_colunas(ws, ENTRADAS_GAP)
    blocos = blocos_gap(ws, linha)
    if not trechos:
        # Sem quadro hidráulico, os trechos inteiros de uma obra anterior não são medições do novo projeto.
        for bloco in blocos:
            for r in bloco["linhas"]:
                campo = ws.cell(r, cols["comp"])
                if campo.value in (None, "", 0):
                    continue
                if (info or {}).get("_previa_automatica"):
                    from sei_levantamento import LevantamentoInfraIncompleto
                    raise LevantamentoInfraIncompleto(
                        "O modelo tem rede de drenagem sem medição neste projeto. Envie o quadro de drenagem "
                        "ou, para orçar só pavimentação, o quadro consolidado de serviços.")
                item = f"L. GAP:rede_sem_quadro_{r}"
                _item(res, item, f"{bloco['titulo']} · {campo.coordinate} · comprimento sem quadro de drenagem", "m")
                _mantido(ws, r, cols["comp"], HERDADO, res, item=item)
        return
    grupos = _grupos(trechos)
    casa = _casar_blocos(grupos, blocos, ws, cols["comp"])
    for i, g in enumerate(grupos):
        if i not in casa:
            res["nao_coube"].append(f"Rede {g[0].get('rede')} ({g[0]['origem'].split(',')[0]}, {len(g)} trechos): "
                                    "sem bloco livre na 'L. GAP' do modelo — lançar à mão")
    sem_rede = [j for j in range(len(blocos)) if j not in casa.values()]
    tarefas = [(blocos[j]["linhas"][0], "rede", grupos[i], blocos[j]) for i, j in casa.items()]
    tarefas += [(blocos[j]["linhas"][0], "zerar", None, blocos[j]) for j in sem_rede]
    premissa, medidas = set(), []
    larg_info = _largura_info(info)
    cv, lc, area_rec = _cols_vala(ws), _largura_corte(lev), 0.0
    base = _base_modelo(ws, cv, [r for b in blocos for r in b["linhas"]])
    cols_pv = _cols_pv(ws, linha)
    for inicio, acao, g, b in sorted(tarefas, key=lambda x: -x[0]):     # de baixo para cima: linhas não se movem
        if acao == "zerar":
            for r in b["linhas"] + [r for r in b.get("outras", []) if not _ramal(ws, r)]:
                _escrever(ws, r, cols["comp"], 0, "bloco do modelo sem rede no projeto", res, "comp")
            res["alertas"].append(f"Bloco \"{b['titulo']}\" da planilha-modelo sem rede correspondente no projeto: "
                                  "comprimentos zerados")
            continue
        fim0, delta = b["linhas"][-1], len(g) - len(b["linhas"])
        ajustar_linhas(wb, ws, fim0, delta, modelo=inicio, escritas=res["escritas"])
        for r0 in b.get("outras", []):                  # ramais: _preencher_ramais; outras linhas: premissa
            r = r0 + delta if r0 > fim0 else r0
            if not _ramal(ws, r):
                nome = str(ws.cell(r, 1).value).strip()
                _item(res, f"L. GAP:{nome}", f"Linha \"{nome}\" da L. GAP (não vem do quadro do projetista)", "m")
                _mantido(ws, r, cols["comp"], f"{PREMISSA}comprimento da planilha-modelo; o quadro do projetista não "
                         "traz esta linha", res, item=f"L. GAP:{nome}")
        for k, t in enumerate(g):
            r = inicio + k
            o = t["origem"]
            de, para = _divide(t["de"]), _divide(t["para"])
            ant = (anterior or {}).get((t.get("rede", ""), t.get("de"), t.get("para")))
            mesmo_pv = _par(*(ws.cell(r, c).value for c in (1, 2, 4, 5))) == _par(*de, *para)
            mesmo = ant and all(ant.get(c) == t.get(c) for c in CAMPOS_TRECHO) and mesmo_pv
            c0 = cols["trecho"]
            for dc, v in ((0, de[0]), (1, de[1]), (2, "-"), (3, para[0]), (4, para[1] or None)):
                _escrever(ws, r, c0 + dc, v, o, res, "trecho")
            larg, vd = t.get("largura"), None
            if larg is None and isinstance(larg_info, (int, float)):
                larg = larg_info
            elif larg is None and larg_info and "dext" in cols:     # 1,5 × Dext (× nº de tubos), como as notas da L. GAP
                larg = f"=ROUND({larg_info[1]}*{ws.cell(r, cols['dext']).column_letter}{r}" \
                       f"*{N_TUBOS.get(t.get('tipo'), 1)},2)"
            elif larg is None:
                vd = _vala_diretriz(ws, r, cols, t)
            for chave, v in (("comp", t.get("comp")), ("secao", t.get("secao")), ("tipo", t.get("tipo")),
                             ("classe", _classe(t)), ("prof_mont", t.get("prof_mont")),
                             ("prof_jus", t.get("prof_jus")),
                             ("largura", (vd[0], VALA_DIRETRIZ) if vd else
                              larg if larg is None or t.get("largura") is not None else (larg, ORIGEM_BOT))):
                if isinstance(v, tuple):
                    v, o = v[0], f"{v[1]} (largura de vala)"
                else:
                    o = t["origem"]
                if chave not in cols:
                    continue
                if v is None:
                    if not formula(ws.cell(r, cols[chave]).value):
                        premissa.add(chave)
                        if chave == "largura" and N_TUBOS.get(t.get("tipo"), 1) > 1:
                            _item(res, "L. GAP:vala_tronco_multipla", "Largura de fundo de vala das redes duplas e "
                                  "triplas (planilha-modelo; as Diretrizes não dão regra para mais de um tubo)", "m")
                            _mantido(ws, r, cols[chave], f"{PREMISSA}largura de fundo de vala da planilha-modelo; as "
                                     "Diretrizes (1,5 × diâmetro externo) não tratam de rede dupla ou tripla", res,
                                     item="L. GAP:vala_tronco_multipla")
                        elif chave == "largura":
                            _item(res, "L. GAP:vala_tronco", "Largura de fundo de vala da rede (planilha-modelo; "
                                  "o projetista usa 1,5 × diâmetro externo)", "m")
                            _mantido(ws, r, cols[chave], f"{PREMISSA}largura de fundo de vala da planilha-modelo; o "
                                     "quadro do projetista não traz a largura", res, item="L. GAP:vala_tronco")
                    continue
                atual = ws.cell(r, cols[chave]).value
                if mesmo and atual not in (None, "") and not formula(atual) and atual != v:
                    res["alertas"].append(f"{ws.title.strip()}!{ws.cell(r, cols[chave]).coordinate}: mantida a edição "
                                          f"do orçamentista ({atual}; o projeto diz {v}, sem mudança nesta revisão)")
                    continue
                if vd and chave == "largura":
                    _item(res, "L. GAP:vala_tronco", "Largura de fundo de vala da rede (Diretrizes: 1,5 × diâmetro "
                          "externo; a escavação leva o talude 3:1). Decidir \"alterar\" põe um valor único de fundo "
                          "em todos os trechos e mantém o talude", "m")
                _escrever(ws, r, cols[chave], v, o, res, chave, item="L. GAP:vala_tronco" if vd and chave == "largura"
                          else None, forcar=bool(vd) and chave == "largura")
            if vd:                                      # a fórmula do modelo é de parede vertical: entra o talude
                _escrever(ws, r, cols["vol_esc"], vd[1], "volume pelo método das seções médias (escolha do robô, "
                          "igual ao quadro do projetista); seção pela diretriz: fundo 1,5 × Dext e talude 3:1 — "
                          f"{VALA_DIRETRIZ} (fórmula do modelo, de parede vertical, trocada)", res,
                          "volume de escavação", forcar=True)
            if t.get("pv_existente"):
                _pv_existente(ws, r, t, cols_pv, res)
            if t.get("fora_legenda"):
                _executado_para_decidir(ws, r, t, cols, cols_pv, res, lev)
            if "largura" in cols:
                medidas.append((t, _largura_numero(ws.cell(r, cols["largura"]).value, t), bool(vd)))
            sub = _sob_pavimento(lev, t) if "area_vala" in cv else None
            if sub and not sub["sob_pavimento"]:
                _escrever(ws, r, cv["area_vala"], 0, f"sem recomposição de pavimento: {sub['motivo']} (rede "
                          f"{sub['grupo']}, {sub['pvs'][0]} a {sub['pvs'][-1]})", res, "área da vala", forcar=True)
            elif sub:
                w, ow = lc.get(t.get("secao"), (None, None))
                _item(res, "L. GAP:recomposicao_tronco", "Recomposição do pavimento sobre a vala da rede (largura do "
                      "corte × comprimento, só na rede sob pavimento existente)", "m²")
                txt = (f"largura do corte do projetista ({_br(w)} m para Ø {_br(t['secao'])} m), {ow}" if w else
                       f"{PREMISSA}largura de fundo de vala da planilha; o projetista não dá a largura do corte para "
                       f"Ø {_br(t.get('secao') or 0)} m")
                _recompor(ws, r, w, f"{txt}; sob pavimento existente: {sub['motivo']}", res,
                          "L. GAP:recomposicao_tronco", cv, base, cols)
                area_rec += (w or (medidas[-1][1] if medidas else None) or 0) * (t.get("comp") or 0)
    if "L. GAP:recomposicao_tronco" in res["_itens"]:
        res["_itens"]["L. GAP:recomposicao_tronco"]["valor"] = round(area_rec, 2)
    fundos = [L for _, L, tal in medidas if tal and L is not None]
    if fundos and "L. GAP:vala_tronco" in res["_itens"]:  # células com fórmula: o valor do item é a média dos fundos
        res["_itens"]["L. GAP:vala_tronco"]["valor"] = round(sum(fundos) / len(fundos), 3)
    _premissa_x_projetista(ws, cols, medidas, lev, res)
    for chave in sorted(premissa):
        res["alertas"].append(f"L. GAP, coluna \"{chave}\": o projeto não informa; ficou o valor da planilha-modelo "
                              "(premissa do modelo — conferir)")


RAMAIS = (("ramal c/ corte", "RAMAL C/ CORTE", "L. GAP:ramal_c",
           "Ramais das bocas de lobo do projeto, com corte do pavimento"),
          ("ramal s/ corte", "RAMAL S/ CORTE", "L. GAP:ramal_s",
           "Ramais das bocas de lobo do projeto, sem corte do pavimento"),
          ("ramal c/ corte (bl avulsas)", "RAMAL C/ CORTE (BL AVULSAS)", "L. GAP:ramal_bl_avulsa",
           "Ramais de bocas de lobo novas ligadas a PV existente (BL avulsas)"),
          ("ramal s/ corte (bl avulsas)", "RAMAL S/ CORTE (BL AVULSAS)", "L. GAP:ramal_bl_avulsa",
           "Ramais de bocas de lobo novas ligadas a PV existente (BL avulsas)"),
          ("ramal c/ corte (premissa pv ausente)", "RAMAL C/ CORTE (PREMISSA PV AUSENTE)", "L. GAP:ramal_pv_ausente",
           "Ramais das bocas de lobo de PV que não está desenhado (estimativa)"))


def _grupo_ramal(i):
    """Linha da L. GAP de um ramal de ramais.itens (só "projeto" e "bl_avulsa" vão à planilha; "fora", "existente" e
    "executada" nunca)."""
    if i["classe"] not in ("projeto", "bl_avulsa"):
        return None
    if i.get("premissa"):                               # PV ausente: com corte, o lado conservador
        return "ramal c/ corte (premissa pv ausente)"
    lado = "s/" if i.get("corte") is False else "c/"
    return f"ramal {lado} corte" + (" (bl avulsas)" if i["classe"] == "bl_avulsa" else "")


def _soma(vals):
    """Soma digitada como o orçamentista faz (=18.57+3.51+…); uma parcela: o número; nenhuma: 0."""
    vals = [f"{v:.2f}".rstrip("0").rstrip(".") for v in vals]
    return 0 if not vals else float(vals[0]) if len(vals) == 1 else "=" + "+".join(vals)


RAMAL_DIRETRIZ = {0.4: (0.90, 0.72), 0.6: (1.62, 1.21)}   # Ø: escavação e reaterro (m³/m), Execução 2010, 17.3-II


def _vala_ramal(ws, r, cols):
    """(fórmula da largura, largura com a profundidade do modelo, origem) da linha de ramal r: largura = escavação da
    diretriz ÷ profundidade média, para largura × profundidade × comprimento dar o volume da diretriz qualquer que
    seja a profundidade. None: Ø fora da diretriz, coluna ausente, largura ou escavação com outra fórmula do modelo."""
    if not {"secao", "prof_mont", "prof_jus", "largura", "vol_esc", "comp"} <= set(cols):
        return None
    d = numero(ws.cell(r, cols["secao"]).value)
    esc, reat = RAMAL_DIRETRIZ.get(round(d, 2) if d else None, (None, None))
    m, j = (ws.cell(r, cols[k]) for k in ("prof_mont", "prof_jus"))
    f = f"=IF({m.coordinate}+{j.coordinate}>0,{esc}*2/({m.coordinate}+{j.coordinate}),0)"
    o, p = ws.cell(r, cols["largura"]).value, str(ws.cell(r, cols["vol_esc"]).value)
    tem = lambda k: re.search(rf"(?<![A-Z$]){ws.cell(r, cols[k]).column_letter}\$?{r}(?!\d)", p)
    if not esc or formula(o) and o != f or not (formula(p) and tem("largura") and tem("comp")) \
            or m.value in (None, "") or j.value in (None, ""):
        return None
    h = (m.value + j.value) / 2 if all(isinstance(c.value, (int, float)) for c in (m, j)) else None
    return f, round(esc / h, 3) if h else None, (
        f"Diretrizes de Execução 2010, item 17.3-II: ramal Ø {_br(d)} m → {_br(esc)} m³/m de escavação e {_br(reat)} "
        f"m³/m de reaterro; largura = {_br(esc)} ÷ profundidade média do ramal, para a escavação da planilha dar "
        f"{_br(esc)} m³/m (o reaterro da planilha = escavação − tubo − base da recomposição)")


def _preencher_ramais(wb, lev, res):
    """Ramais na 'L. GAP ' (linhas achadas pelo rótulo): comprimento em soma de parcelas a partir de ramais.itens;
    BL avulsas e premissa de PV ausente em linhas próprias (inseridas copiando a linha de ramal do modelo);
    profundidade e largura de fundo de vala do modelo como premissa; recomposição com a largura do projetista."""
    ws = aba(wb, "L. GAP")
    if not ws:
        return
    linha, cols = achar_colunas(ws, ENTRADAS_GAP)
    cv = _cols_vala(ws)

    def rotulos():
        out = {}
        for r in range(linha + 1, ws.max_row + 1):
            n = norm_rotulo(ws.cell(r, 1).value)
            if n.startswith("totais"):
                break
            if n.startswith("ramal"):
                out[n] = r
        return out
    rot = rotulos()
    ram = lev.get("ramais") or {}
    itens = ram.get("itens") or []
    if not itens:                                       # o levantamento não trouxe ramais: fica o modelo, declarado
        for n, r in rot.items():
            _item(res, f"L. GAP:{n}", f"Linha \"{ws.cell(r, 1).value}\" da L. GAP (o projeto não trouxe ramais "
                  "medidos)", "m")
            _mantido(ws, r, cols["comp"], f"{PREMISSA}comprimento de ramais da planilha-modelo; o levantamento do "
                     "projeto não achou ramais", res, item=f"L. GAP:{n}")
        return
    if "ramal c/ corte" not in rot:
        res["nao_coube"].append("Ramais do projeto: a 'L. GAP' do modelo não tem a linha \"RAMAL C/ CORTE\" — lançar "
                                "à mão")
        return
    grupos = {}
    for i in itens:
        g = _grupo_ramal(i)
        if g:
            grupos.setdefault(g, []).append(i)
    for n, rotulo, _, _ in RAMAIS:                      # linhas próprias que faltam no modelo: copiar a de ramal
        if n in rot or not grupos.get(n):
            continue
        fim = max(rot.values())
        ajustar_linhas(wb, ws, fim, 1, modelo=rot.get("ramal s/ corte" if "s/" in n else "ramal c/ corte",
                                                     rot["ramal c/ corte"]),
                       escritas=res["escritas"])
        ws.cell(fim + 1, 1).value = rotulo
        res["escritas"].append({"aba": ws.title, "celula": ws.cell(fim + 1, 1).coordinate, "valor": rotulo,
                                "origem": "linha de ramal inserida pelo robô (cópia da linha de ramal do modelo)"})
        rot = rotulos()
    larg = ram.get("largura_recomposicao") or {}
    prem = {p["id"]: p for p in lev.get("premissas") or []}
    base = _base_modelo(ws, cv, list(rot.values()))
    area = 0.0
    for n, rotulo, id_, desc in RAMAIS:
        r = rot.get(n)
        if not r:
            continue
        g = grupos.get(n) or []
        m = round(sum(i["comp"] for i in g), 2)
        if id_ == "L. GAP:ramal_pv_ausente" and g:
            desc = f"Ramais das bocas de lobo de {g[0]['pv']} (rede {g[0]['grupo']}), que não estão desenhados"
        _item(res, id_, desc, "m")
        arqs = sorted({i["origem"].split(",")[0] for i in g if not i.get("premissa")})
        origem = (g[0]["origem"] + "; com corte por ser o lado conservador" if g and all(i.get("premissa") for i in g)
                  else f"{len(g)} ramais ({_br(m)} m), parcelas na ordem do levantamento; {'; '.join(arqs)}" if g
                  else "nenhum ramal deste grupo no projeto")
        _escrever(ws, r, cols["comp"], _soma(i["comp"] for i in g), origem, res, "comp", item=id_)
        if larg.get("tubo") and "secao" in cols:
            _escrever(ws, r, cols["secao"], larg["tubo"], larg.get("origem"), res, "secao")
        for k in ("prof_mont", "prof_jus"):
            if k in cols:
                _item(res, "L. GAP:prof_ramal", "Profundidade dos ramais (o projeto não informa)", "m")
                _mantido(ws, r, cols[k], (prem.get("profundidade_ramal") or {}).get("texto")
                         or f"{PREMISSA}profundidade do ramal da planilha-modelo", res, item="L. GAP:prof_ramal")
        vr = _vala_ramal(ws, r, cols)
        if vr:
            _item(res, "L. GAP:vala_ramal", "Largura de vala dos ramais (Diretrizes de Execução 2010, item 17.3-II: "
                  "escavação fixa por metro conforme o diâmetro)", "m", valor=vr[1])
            _escrever(ws, r, cols["largura"], vr[0], vr[2], res, "largura", item="L. GAP:vala_ramal",
                      forcar=formula(ws.cell(r, cols["largura"]).value))
        elif "largura" in cols:
            _item(res, "L. GAP:vala_ramal", "Largura de fundo de vala dos ramais (planilha-modelo)", "m")
            _mantido(ws, r, cols["largura"], f"{PREMISSA}largura de fundo de vala do ramal da planilha-modelo (o "
                     "projeto não informa a da escavação)", res, item="L. GAP:vala_ramal")
        if "c/ corte" in n and "area_vala" in cv:
            w = larg.get("valor")
            _item(res, "L. GAP:recomposicao_ramal", "Recomposição do pavimento sobre a vala dos ramais com corte "
                  "(largura do corte × comprimento)", "m²")
            txt = (f"largura do corte do projetista ({_br(w)} m), {larg.get('origem')}" if w else
                   (prem.get("largura_recomposicao_ramal") or {}).get("texto")
                   or f"{PREMISSA}largura de fundo de vala do ramal da planilha (o projetista não dá a do corte)")
            _recompor(ws, r, w, txt, res, "L. GAP:recomposicao_ramal", cv, base, cols)
            area += (w or (vr and vr[1]) or _largura_numero(ws.cell(r, cols["largura"]).value, {}) or 0) * m
        elif "area_vala" in cv and formula(ws.cell(r, cv["area_vala"]).value):   # linha copiada da com corte
            _escrever(ws, r, cv["area_vala"], 0, "ramal sem corte: sem recomposição de pavimento", res, "área da vala",
                      forcar=True)
    if "L. GAP:recomposicao_ramal" in res["_itens"]:
        res["_itens"]["L. GAP:recomposicao_ramal"]["valor"] = round(area, 2)


def _br(v, casas=2):
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _largura_numero(v, t):
    """Largura de fundo de vala em metros: número, ou fórmula "k × Dext" (=1.5*J35, =ROUND(1.5*J7*3,2), ou o IF
    simples/tripla do modelo) avaliada com Dext = 1,2 × Ø, como a coluna J da L. GAP. Outra fórmula: None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = re.search(r"(\d+(?:\.\d+)?)\*\$?J\$?\d+", str(v or "")) if formula(v) else None
    if not m or not t.get("secao"):
        return None
    return float(m[1]) * 1.2 * t["secao"] * N_TUBOS.get(t.get("tipo"), 1)


def _div_res(item, planilha, projetista, onde, tipo):
    dif = None if planilha is None or projetista is None else round(planilha - projetista, 2)
    pct = None if dif is None or not projetista else round(dif / projetista * 100, 1)
    return {"item": item, "robo": planilha, "projetista": projetista, "dif": dif, "dif_pct": pct, "onde": onde,
            "tipo": tipo}


def _premissa_x_projetista(ws, cols, medidas, lev, res):
    """Volumes de vala da planilha-modelo (largura de fundo da L. GAP, premissa do modelo) × os do projetista (colunas
    VOLUME DE ESCAVAÇÃO, VOLUME DE REATERRO e ESCORAMENTO do quadro; nota de recomposição de valas). Não troca a
    premissa: lança na DIVERGÊNCIAS e avisa o impacto (a decisão é do orçamentista)."""
    import math
    c_esc = next((c.column for row in ws.iter_rows(max_row=10) for c in row
                  if norm_rotulo(c.value).startswith("escoramento")), None)
    lim = next((float(m[1]) for r in range(1, ws.max_row + 1) for f in [ws.cell(r, c_esc).value if c_esc else None]
                if formula(f) for m in [re.search(r">=?\s*(\d+(?:\.\d+)?)", f)] if m), None)
    pm, pj = (lambda t: t.get("prof_mont") or 0), (lambda t: t.get("prof_jus") or 0)
    ok = [(t, L, (pm(t) + pj(t)) / 2, t.get("comp") or 0, (pm(t) ** 2 + pj(t) ** 2) / 6 if tal else 0)
          for t, L, tal in medidas if L is not None]       # último: o acréscimo do talude 3:1 na seção (m²)
    res["_vala"] = {"larg": sorted({round(L, 2) for _, L, _, _, _ in ok}), "lim": lim}
    tubo = lambda t: math.pi * (1.2 * (t.get("secao") or 0) / 2) ** 2 * N_TUBOS.get(t.get("tipo"), 1)
    contas = [("Volume de escavação de vala (m³)", "vol_esc", lambda t, L, H, F, X: (H * L + X) * F),
              ("Volume de reaterro de vala (m³; escavação − tubo)", "vol_reat",
               lambda t, L, H, F, X: (H * L + X - tubo(t)) * F),
              ("Escoramento de vala (m²)", "escoramento",
               lambda t, L, H, F, X: 2 * F * H if lim is not None and H >= lim else 0)]
    linhas = []
    for nome, k, conta in contas:
        sel = [x for x in ok if x[0].get(k) is not None]
        if not sel:
            continue
        a, b = round(sum(conta(*x) for x in sel), 2), round(sum(x[0][k] for x in sel), 2)
        linhas.append((nome, a, b, f"L. GAP (largura de fundo de vala) × quadro do projetista, coluna "
                                   f"{ {'vol_esc': 'VOLUME DE ESCAVAÇÃO', 'vol_reat': 'VOLUME DE REATERRO'}.get(k, 'ESCORAMENTO')} "
                                   f"({len(sel)} trechos)"))
    notas = list({t["origem"].split(", ", 1)[-1]: t for t in (lev.get("pav") or {}).get("trechos") or []
                  if t.get("recomposicao")}.values())
    if notas and ok and not _largura_corte(lev):       # com a largura do corte, a recomposição já é a do projetista
        linhas.append(("Área de recomposição de vala (m²; largura × comprimento)",
                       round(sum(L * F for _, L, _, F, _ in ok), 2), round(sum(t.get("area") or 0 for t in notas), 2),
                       f"L. GAP (largura × comprimento) × nota de recomposição do projetista ({len(notas)} linhas, "
                       f"{notas[0]['origem'].split(',')[0]})"))
    difs = []
    for nome, a, b, onde in linhas:
        if diverge(a, b):
            res["divergencias"].append(_div_res(f"premissa × projetista: {nome}", a, b, onde, "premissa × projetista"))
            difs.append(f"{nome.split(' (')[0].lower()} {_br(a)} × {_br(b)} ({(a - b) / b * 100:+.0f} %)" if b else
                        f"{nome.split(' (')[0].lower()} {_br(a)} × {_br(b)}")
    if difs:
        larg = ", ".join(_br(x) for x in res["_vala"]["larg"]) or "?"
        if any(x[4] for x in ok):                       # a vala já é a das Diretrizes (onde a diretriz cabe)
            res["alertas"].append(f"Premissa × projetista na L. GAP: com a vala das Diretrizes (fundo 1,5 × diâmetro "
                                  f"externo, talude 3:1) e, nas redes duplas e triplas, a largura da planilha-modelo "
                                  f"(fundo {larg} m), a planilha dá {'; '.join(difs)} em relação ao quadro do "
                                  "projetista. Conferir o quadro do projetista; para outra largura, decida o item na "
                                  "aba DECISÕES ou informe \"largura vala: <m>\" no formulário ✏️ e gere de novo.")
            return
        res["alertas"].append(f"Premissa × projetista na L. GAP: com a largura de fundo de vala da planilha ({larg} m) "
                              f"a planilha dá {'; '.join(difs)} em relação ao projetista, que usa 1,5 × diâmetro "
                              "externo (as notas da própria L. GAP dizem o mesmo). Isso muda escavação, reaterro, "
                              "bota-fora, escoramento e recomposição. A premissa não foi trocada: para usar a do "
                              "projetista, informe \"vala: 1,5 x Dext\" (ou \"largura vala: <m>\") no formulário "
                              "✏️ e gere de novo.")


def _conta(v):
    """Valor de número digitado ou de soma digitada (=37+6); outra coisa: None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if formula(v) and _ARITMETICA.fullmatch(v) and "," not in v:
        try:
            return _avaliar_conta(ast.parse(v[1:].strip(), mode="eval").body)
        except (SyntaxError, ArithmeticError, ValueError, RecursionError):
            return None
    return None


_OPERADORES_CONTA = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                     ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
                     ast.UAdd: operator.pos, ast.USub: operator.neg}


def _avaliar_conta(no):
    if isinstance(no, ast.Constant) and type(no.value) in (int, float):
        return no.value
    if isinstance(no, (ast.BinOp, ast.UnaryOp)):
        op = _OPERADORES_CONTA.get(type(no.op))
        if op and isinstance(no, ast.BinOp):
            return op(_avaliar_conta(no.left), _avaliar_conta(no.right))
        if op:
            return op(_avaliar_conta(no.operand))
    raise ValueError("expressão não aritmética")


def _bocas_de_lobo(wb, lev, res):
    """Bocas de lobo do RESUMO (premissa do modelo) × soma da coluna B.L do quadro do projetista."""
    inc = res.get("_incluir_executado")                 # incluído o executado: conta as BL do quadro dele
    bl = [t.get("bl_projeto") if inc and t.get("fora_legenda") else t.get("bl")
          for t in (lev.get("gap") or {}).get("trechos") or [] if t.get("bl") is not None]
    cel = _quadro_resumo(aba(wb, "RESUMO"), "boca de lobo", {t: t for t in ("simples", "dupla", "tripla")})
    vals = [_conta(c.value) for c in cel.values() if _conta(c.value) is not None]
    if not bl or not vals:
        return
    bot = {(e["aba"], e["celula"]) for e in res["escritas"] if e["origem"] == ORIGEM_BOT}
    for c in cel.values():
        if (c.parent.title, c.coordinate) not in bot:
            _item(res, "RESUMO:bocas_de_lobo", "Bocas de lobo (simples, dupla e tripla) da planilha-modelo", "un")
            _mantido(c.parent, c.row, c.column, f"{PREMISSA}bocas de lobo da planilha-modelo (o quadro do projetista "
                     f"soma {_br(sum(bl), 0)} na coluna B.L, sem dizer o tipo)", res, item="RESUMO:bocas_de_lobo")
    a, b = sum(vals), sum(bl)
    if diverge(a, b, contagem=True):
        onde = "RESUMO " + "/".join(c.coordinate for c in cel.values()) + " × quadro do projetista, coluna B.L " \
               f"({len(bl)} trechos)"
        res["divergencias"].append(_div_res("premissa × projetista: bocas de lobo (un)", a, b, onde,
                                            "premissa × projetista"))
        fora = ((lev.get("rede") or {}).get("fora_do_orcamento") or {}).get("bl_quadro")
        res["alertas"].append(f"Bocas de lobo: o RESUMO da planilha-modelo tem {_br(a, 0)} (simples, dupla e tripla); "
                              f"a coluna B.L do quadro do projetista soma {_br(b, 0)}"
                              + (f" nos trechos a executar ({_br(fora, 0)} BL de trechos que a legenda do projeto "
                                 "marca como já executados ficaram fora)" if fora else "")
                              + ". O valor não foi trocado: informe "
                              "\"bl simples/bl dupla/bl tripla\" no formulário ✏️ se for o caso.")


# ---------------------------------------------------------------- 'L. PAV ' e 'L. REC.'
def _linhas_dados(ws, linha, col):
    out = []
    for r in range(linha + 1, ws.max_row + 1):
        a = norm_rotulo(ws.cell(r, 1).value)
        if a.startswith("totais"):
            break
        if a or isinstance(ws.cell(r, col).value, (int, float)):
            out.append(r)
    return out


def _lado(nome):
    m = re.search(r"\b(ld|le)\b", re.sub(r"[^\w]", " ", norm_rotulo(nome)))
    return m[1] if m else None


def _preencher_pav(wb, lev, res):
    ws = aba(wb, "L. PAV")
    pav = lev.get("pav") or {}
    eixos = pav.get("eixos") or []
    if not ws:
        if eixos:
            res["nao_coube"].append("Eixos de pavimentação no projeto sem aba 'L. PAV' na planilha-modelo")
        return
    linha, cols = achar_colunas(ws, {"local": ("rua",), "est": ("estaqueamento",), "trafego": ("trafego",)})
    if not linha or "est" not in cols:
        res["alertas"].append("L. PAV: cabeçalho (RUA/ESTAQUEAMENTO) não achado na planilha-modelo — não preenchida")
        return
    linhas = _linhas_dados(ws, linha, cols["est"] + 2)
    nomes = {r: ws.cell(r, cols.get("local", 1)).value for r in linhas}
    casa = {}
    for x in eixos:                                     # pelo lado (LD/LE); sem lado, pela ordem
        r = next((r for r in linhas if r not in casa.values() and _lado(nomes[r]) and _lado(nomes[r]) == _lado(x["nome"])),
                 None)
        if r:
            casa[x["nome"]] = r
    if not casa and len(eixos) == len(linhas):
        casa = {x["nome"]: r for x, r in zip(eixos, linhas)}
    for x in eixos:
        r = casa.get(x["nome"])
        if not r:
            res["nao_coube"].append(f"Eixo \"{x['nome']}\" ({x['final'] - x['inicio']:.2f} m, {x['origem']}): "
                                    "sem linha correspondente na 'L. PAV' — lançar à mão")
            continue
        c, fim = cols["est"], round(x["final"], 2)
        for dc, v in ((0, int(x["inicio"] // 20)), (2, int(fim // 20)), (4, round(fim - 20 * int(fim // 20), 2))):
            _escrever(ws, r, c + dc, v, x["origem"], res, "estaca")
        if x["inicio"] % 20:
            res["alertas"].append(f"L. PAV linha {r}: o eixo começa fora de estaca inteira ({x['inicio']:.2f} m) — "
                                  "conferir a fórmula do comprimento")
        if pav.get("trafego") and "trafego" in cols:
            _escrever(ws, r, cols["trafego"], pav["trafego"], f"{x['origem'].split(',')[0]}, nota TRÁFEGO", res,
                      "tráfego")
    for r in linhas:
        if r in casa.values():
            continue
        id_ = f"L. PAV:{str(nomes[r]).strip()}"
        _item(res, id_, f"Pavimentação: linha \"{str(nomes[r]).strip()}\" da L. PAV (sem eixo no projeto)", "m")
        for dc in (0, 2, 4):
            _mantido(ws, r, cols["est"] + dc, f"{PREMISSA}estacas da planilha-modelo; o projeto não traz eixo para "
                     "esta linha", res, item=id_)
    for row in ws.iter_rows(min_row=linha + 1):           # quantitativo do projetista digitado no modelo: só compara
        if not any(norm_rotulo(c.value).startswith("quant. conforme projeto") for c in row):
            continue
        for c in row:
            if isinstance(c.value, (int, float)):
                _mantido(ws, c.row, c.column, f"{PREMISSA}quantitativo digitado na planilha-modelo (linha de "
                         "comparação \"QUANT. CONFORME PROJETO\"; conferir com o projeto)", res)


def _preencher_rec(wb, lev, res):
    """'L. REC.': um segmento por solução a partir de recuperacao.restauracao (comprimento = placas × 20 m, largura
    média, solução sugerida) e as espessuras das notas do desenho na tabela de soluções; segmentos do modelo que
    sobram saem. Sem restauração no projeto, os segmentos do modelo ficam como premissa declarada."""
    ws = aba(wb, "L. REC.")
    if not ws:
        return
    linha, cols = achar_colunas(ws, {"sol": ("solucao",), "lado": ("lado",), "km": ("km inicial",),
                                     "kmf": ("km final",), "comp": ("comp",), "larg": ("largura media",)})
    if not linha or "comp" not in cols:
        return
    linhas = [r for r in _linhas_dados(ws, linha, cols["comp"]) if _conta(ws.cell(r, cols["comp"]).value) is not None]
    rest = (lev.get("recuperacao") or {}).get("restauracao") or {}
    segs = sorted((c for c in rest.get("cores") or [] if c.get("solucao_sugerida")),
                  key=lambda c: c["solucao_sugerida"])
    if not segs or not linhas or "sol" not in cols:
        for k, r in enumerate(linhas):
            _item(res, f"L. REC.:segmento_{k + 1}", f"Restauração da pista: segmento {k + 1} da planilha-modelo "
                  f"(\"{ws.cell(r, 1).value}\", solução {ws.cell(r, cols.get('sol', 2)).value})", "m")
            _mantido(ws, r, cols["comp"], f"{PREMISSA}segmento da planilha-modelo; o projeto não traz a "
                     "restauração da pista", res, item=f"L. REC.:segmento_{k + 1}")
        if segs and not linhas:
            res["nao_coube"].append("Restauração da pista do projeto: a 'L. REC.' do modelo não tem segmentos")
        return
    for c in rest.get("cores") or []:
        if not c.get("solucao_sugerida"):
            res["alertas"].append(f"L. REC.: placas de cor {c['cor']} ({_br(c['area'])} m²) sem solução sugerida — "
                                  "lançar à mão")
    # shortcut: supõe os segmentos do modelo em linhas seguidas (como na GERCON); trocar se surgir modelo com
    # linha em branco ou subtotal no meio dos segmentos
    ajustar_linhas(wb, ws, linhas[-1], -(len(linhas) - 1), escritas=res["escritas"])  # fica o 1º segmento do modelo
    ajustar_linhas(wb, ws, linhas[0], len(segs) - 1, modelo=linhas[0], escritas=res["escritas"])
    sug = next((p["texto"] for p in lev.get("premissas") or [] if p["id"] == "cor_solucao"),
               "sugestão do robô — não há legenda cor → solução no desenho")
    for k, c in enumerate(segs):
        r, n = linhas[0] + k, c["solucao_sugerida"]
        id_ = f"L. REC.:sol_{n}"
        _item(res, id_, f"Restauração da pista, solução {n}: placas de cor {c['cor']} no desenho ({c['placas']} "
              f"placas, {_br(c['area'])} m²) — a ligação cor → solução é sugestão do robô", "m")
        o = f"{c['origem']}; {c['placas']} placas × 20 m"
        for col, v, oo in ((1, f"Solução {n}", o), (cols["sol"], int(n) if str(n).isdigit() else n, f"{sug} (cor {c['cor']})"),
                           (cols.get("lado"), None, o), (cols.get("km"), None, o), (cols.get("kmf"), None, o),
                           (cols.get("larg"), c["largura_media"], f"{o}; largura média = área {_br(c['area'])} m² ÷ "
                                                                  f"{_br(c['comprimento'], 0)} m")):
            if col:
                _escrever(ws, r, col, v, oo, res, "segmento")
        _escrever(ws, r, cols["comp"], c["comprimento"], o, res, "comp", item=id_)
    _espessuras_rec(ws, rest, linhas[0], res)


def _espessuras_rec(ws, rest, r_seg, res):
    """Tabela "SOL. | e fresagem | e sub base | e CBUQ" do alto da 'L. REC.' com as espessuras das notas do desenho."""
    cab = _rotulo(ws, "sol.")
    if not cab:
        return
    col = {}
    for c in range(cab.column + 1, cab.column + 8):
        t = norm_rotulo(ws.cell(cab.row, c).value).replace(" ", "")
        for k, pref in (("fresagem", "efresagem"), ("base", "esubbase"), ("cbuq", "ecbuq")):
            if t.startswith(pref):
                col.setdefault(k, c)
    seg = " ".join(str(c.value) for c in ws[r_seg] if formula(c.value))
    for n, e in sorted((rest.get("solucoes") or {}).items()):
        r = next((k for k in range(cab.row + 1, cab.row + 8) if str(ws.cell(k, cab.column).value).strip() == str(n)),
                 None)
        if not r:
            res["nao_coube"].append(f"L. REC.: solução {n} do desenho sem linha na tabela de espessuras — lançar à mão")
            continue
        o = f"{rest.get('arquivo')}, nota SOLUÇÃO {n}"
        vals = {"fresagem": e.get("fresagem") or 0, "base": round((e.get("sub-base") or 0) + (e.get("base") or 0), 3),
                "cbuq": e.get("cbuq") or 0}
        for k, c in col.items():
            _escrever(ws, r, c, vals[k], o, res, f"espessura {k}")
        if vals["fresagem"] and "fresagem" in col and f"${ws.cell(r, col['fresagem']).column_letter}${r}" not in seg:
            res["alertas"].append(f"L. REC.: a solução {n} pede fresagem de {_br(vals['fresagem'] * 100, 0)} cm "
                                  "(nota do desenho), mas as fórmulas da planilha só contam fresagem em outra solução "
                                  "— conferir o item de fresagem")
        rem = e.get("remoção")
        if rem and abs(rem - vals["base"] - vals["cbuq"]) > 0.005:
            res["alertas"].append(f"L. REC.: a solução {n} remove {_br(rem * 100, 0)} cm (nota do desenho), mas "
                                  f"base + CBUQ somam {_br((vals['base'] + vals['cbuq']) * 100, 0)} cm — conferir")


CAPA_DIRETRIZ = 0.03                                    # m de CBUQ na recomposição sobre a vala
CAPA_ORIGEM = ("padrão SEINFRA 2022 de reconstrução do pavimento sobre a vala, fonte dos 3 cm (X-DIRETRIZES/…/"
               "02-DESENHOS BASICOS - PAV/SEINFRA-PADRÃO-RECUP_PAV-2022.dwg: \"REVESTIMENTO ASFÁLTICO TIPO CBUQ\" "
               "e=3cm); Diretrizes de Execução 2010, item 5: espessura mínima de 3,00 cm de CBUQ do pavimento novo")


def _preencher_recuperacao(wb, lev, res):
    """Aba 'RECUPERAÇÃO' (fresagem e CBUQ sobre as valas): área por Tipo das hachuras Pav-Rec do projeto; a
    espessura por Tipo o projeto não liga à hachura: a da linha correspondente do modelo, premissa declarada.
    As parcelas digitadas do modelo que sobram ficam zeradas. Calçadas das BL: área por BL do modelo × BL do quadro."""
    ws = aba(wb, "RECUPERAÇÃO")
    hdr = _rotulo(ws, "area de fresagem")
    if not hdr:
        return
    ce = (_rotulo(ws, "espessura") or ws.cell(1, hdr.column + 2)).column
    tot = next((r for r in range(hdr.row + 1, ws.max_row + 1)
                if norm_rotulo(ws.cell(r, hdr.column).value).startswith("total")), None)
    rows = [r for r in range(hdr.row + 1, tot or hdr.row + 1)
            if ws.cell(r, hdr.column).value not in (None, "") and _conta(ws.cell(r, hdr.column + 1).value) is not None]
    pr = (lev.get("recuperacao") or {}).get("pav_rec") or {}
    tipos = sorted((pr.get("tipos") or {}).items())
    if not tipos:
        for r in rows:
            nome = str(ws.cell(r, hdr.column).value).strip()
            _item(res, f"RECUPERAÇÃO:{nome}", f"Fresagem e CBUQ sobre as valas: \"{nome}\" da planilha-modelo", "m²")
            _mantido(ws, r, hdr.column + 1, f"{PREMISSA}área digitada na planilha-modelo; o projeto não traz hachura "
                     "de recomposição (Pav-Rec)", res, item=f"RECUPERAÇÃO:{nome}")
    for k, (n, t) in enumerate(tipos):
        if k >= len(rows):
            res["nao_coube"].append(f"Pav-Rec Tipo {n} ({_br(t['area'])} m²): a aba RECUPERAÇÃO do modelo não tem "
                                    "linha livre — lançar à mão")
            continue
        r = rows[k]
        o = f"{pr.get('origem')}; {pr.get('copia')}; camada {t['camada']}, {t['hachuras']} hachuras"
        _escrever(ws, r, hdr.column, f"Pav-Rec Tipo {n}", o, res, "rótulo")
        _item(res, f"RECUPERAÇÃO:tipo_{n}", f"Fresagem e CBUQ sobre as valas: área da hachura Pav-Rec Tipo {n}", "m²")
        _escrever(ws, r, hdr.column + 1, t["area"], o, res, "área", item=f"RECUPERAÇÃO:tipo_{n}")
        _item(res, f"RECUPERAÇÃO:espessura_tipo_{n}", f"Espessura do CBUQ sobre as valas, Pav-Rec Tipo {n} (projeto; "
              "sem ela, a das Diretrizes)", "m")
        e, oe = (t["espessura"], t.get("origem_espessura") or o) if t.get("espessura") else \
            (CAPA_DIRETRIZ, f"{CAPA_ORIGEM}; o projeto não diz a espessura do Tipo {n} da hachura Pav-Rec (a linha "
                            f"{k + 1} da planilha-modelo tinha {ws.cell(r, ce).value})")
        _escrever(ws, r, ce, e, oe, res, "espessura", item=f"RECUPERAÇÃO:espessura_tipo_{n}")
    for r in rows[len(tipos):] if tipos else ():
        _escrever(ws, r, hdr.column + 1, 0, "parcela digitada da planilha-modelo sem hachura correspondente no "
                  "projeto (saiu)", res, "área")
    _calcada_bl(wb, ws, lev, res)


def _calcada_bl(wb, ws, lev, res):
    t = _rotulo(ws, "recuperacao das calcadas")
    r = next((k for k in range(t.row + 1, t.row + 5) if _conta(ws.cell(k, t.column + 1).value) is not None),
             None) if t else None
    if not r:
        return
    c = ws.cell(r, t.column + 1)
    n = next((p.get("n") for p in lev.get("premissas") or [] if p["id"] == "calcada_bl"), None) \
        or round(sum(x.get("bl") or 0 for x in (lev.get("gap") or {}).get("trechos") or []))
    if res.get("_incluir_executado"):                   # decisão de incluir o executado: as BL desses trechos voltam
        n += round(sum(x.get("bl_projeto") or 0 for x in (lev.get("gap") or {}).get("trechos") or []
                       if x.get("fora_legenda")))
    m = re.match(r"^=([\d.]+)/([\d.]+)\*[\d.]+$", str(c.value))   # revisão: a conta do robô já está na célula
    area, bl = (float(m[1]), float(m[2])) if m else (_conta(c.value), sum(
        v for v in (_conta(x.value) for x in _quadro_resumo(aba(wb, "RESUMO"), "boca de lobo",
                                                            {k: k for k in ("simples", "dupla", "tripla")}).values())
        if v is not None))
    _item(res, "RECUPERAÇÃO:calcada_bl", "Recuperação das calçadas abertas pelas bocas de lobo (estimativa)", "m²")
    if not n or not bl:
        _mantido(ws, r, t.column + 1, f"{PREMISSA}área da planilha-modelo; sem contagem de bocas de lobo para "
                 "estimar", res, item="RECUPERAÇÃO:calcada_bl")
        return
    _escrever(ws, r, t.column + 1, f"={area:g}/{bl:g}*{n:g}", f"{PREMISSA}{n:g} BL do quadro × área por BL da "
              f"planilha-modelo ({_br(area)} m² ÷ {bl:g} BL = {_br(area / bl)} m²); o desenho não tem hachura de "
              "calçada de boca de lobo", res, "calçada", item="RECUPERAÇÃO:calcada_bl")


# ---------------------------------------------------------------- RESUMO, texto herdado e abas novas
TIPOS_LOGRADOURO = ("av ", "avenida ", "rua ", "r ", "alameda ", "al ", "rodovia ", "praca ", "travessa ")


def _nucleo(txt):
    n = re.sub(r"[^\w ]", " ", norm_rotulo(txt))
    n = re.sub(r"\s+", " ", n).strip()
    for p in TIPOS_LOGRADOURO:
        if n.startswith(p):
            return n[len(p):]
    return n


def _local(wb):
    rs = aba(wb, "RESUMO")
    return next((c for row in (rs.iter_rows() if rs else []) for c in row
                 if isinstance(c.value, str) and norm_rotulo(c.value).startswith("local:")), None)


def _obra_e_herdado(wb, obra, res):
    alvo = _local(wb)
    if not alvo:
        res["alertas"].append("RESUMO sem a linha \"LOCAL:\": nome da obra não trocado")
        return
    antigo = alvo.value.split(":", 1)[1].split(" - ")[0].strip()
    alvo.value = f"LOCAL: {obra}"
    res["escritas"].append({"aba": alvo.parent.title, "celula": alvo.coordinate, "valor": alvo.value,
                            "origem": "obra informada"})
    nucleo = _nucleo(antigo)
    if not nucleo or nucleo in _nucleo(obra):
        return
    achados = [f"aba '{ws.title}' (nome)" for ws in wb.worksheets if nucleo in _nucleo(ws.title)]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and not formula(c.value) and c is not alvo and nucleo in _nucleo(c.value):
                    achados.append(f"{ws.title.strip()}!{c.coordinate}")
    if achados:
        res["alertas"].append(f"Texto herdado da obra da planilha-modelo ({antigo}) em: " + ", ".join(achados[:15])
                              + (f" e mais {len(achados) - 15}" if len(achados) > 15 else ""))


GRUPOS_AVISO = ("Revisão do projeto", "Premissa × projetista", "Composição × premissa",
                "Quantidades herdadas da planilha-modelo", "Memória de cálculo", "Premissas e informações da obra",
                "Conformidade legal (Lei 14.133 / IN 004)", "Planilha-modelo e preenchimento", "Não lançado (lançar à mão)")


def _grupo_aviso(t):
    n = norm_rotulo(t)
    for chave, g in (("revisao do projeto", 0), ("premissa projetista", 1), ("bocas de lobo", 1), ("composicao de escoramento", 2),
                     ("herdadas", 3), ("memoria de calculo", 4), ("premissas da planilha", 5), ("informad", 5),
                     ("data-base", 5), ("recurso", 6), ("art ", 6), ("verba", 6), ("edicao", 6), ("so pelo iss", 6),
                     ("cotacao", 6), ("mediana", 6), ("fora da ordem", 6), ("enquadramento", 6), ("matriz de riscos", 6),
                     ("bdi", 5)):
        if chave in n:
            return GRUPOS_AVISO[g]
    return GRUPOS_AVISO[7]


def _abas_novas(wb, lev, res):
    for t in TITULOS_EXTRAS:
        if t in wb.sheetnames:
            del wb[t]
    notas = (lev.get("pav") or {}).get("trechos") or []
    if notas:
        pav = wb.create_sheet("NOTAS PAV")
        pav.append(["Serviço", "Local", "Início", "Fim", "Comprimento (m)", "Largura (m)",
                    "Área informada (m²)", "Compr. × largura (m²)", "Diferença (m²)", "Origem"])
        for n, nota in enumerate(notas, 2):
            pav.append(["Recomposição" if nota.get("recomposicao") else "Pista",
                        *(nota.get(k) for k in ("local", "inicio", "fim", "comp")),
                        nota.get("largura_corte" if nota.get("recomposicao") else "largura"), nota.get("area"),
                        f'=IF(COUNT(E{n}:F{n})=2,ROUND(E{n}*F{n},2),"")',
                        f'=IF(COUNT(G{n}:H{n})=2,ROUND(H{n}-G{n},2),"")', nota.get("origem")])
            for c in (1, 2, 3, 4, 10):
                if isinstance(pav.cell(n, c).value, str):
                    pav.cell(n, c).data_type = "s"
        pav.freeze_panes = "C2"
        pav.auto_filter.ref = pav.dimensions
        for col, largura in zip("ABCDEFGHIJ", (19, 36, 22, 22, 22, 18, 24, 26, 21, 74)):
            pav.column_dimensions[col].width = largura
        for celula in pav[1]:
            celula.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
            celula.fill = openpyxl.styles.PatternFill("solid", fgColor="145462")
    o = wb.create_sheet("ORIGEM")
    o.append(["Aba", "Célula", "Valor", "Origem"])
    for e in res["escritas"]:
        o.append([e["aba"].strip(), e["celula"], e["valor"], e["origem"]])
    for s in lev.get("sem_medida") or []:
        o.append(["—", "—", "—", s])
    for t in ((lev.get("rede") or {}).get("fora_do_orcamento") or {}).get("trechos") or []:
        dados = [f"rede {t['grupo']}" if t.get("grupo") else "", f"Ø {_br(t['secao'])} m" if t.get("secao") else "",
                 f"{_br(t.get('bl') or 0, 0)} BL no quadro", "o PV ficou como poço de ligação" if t.get("pv_ligacao")
                 else ""]
        o.append(["—", "—", t["comp"], f"fora do orçamento — trecho {t['de']}–{t['para']} "
                  f"({', '.join(x for x in dados if x)}): {t['origem']}"])
    d = wb.create_sheet("DIVERGÊNCIAS")
    d.append(["Item", "Robô", "Projetista", "Diferença", "Dif. %", "Onde olhar", "Tipo"])
    divs = (lev.get("divergencias") or []) + (res.get("divergencias") or [])
    linha = lambda x: [x["item"], x.get("robo"), x.get("projetista"), x.get("dif"), x.get("dif_pct"), x.get("onde"),
                       x.get("tipo")]
    for x in sorted((x for x in divs if not x.get("informativo")), key=lambda x: x.get("tipo") != "revisão"):
        d.append(linha(x))
    info = [x for x in divs if x.get("informativo")]
    if info:                                            # rótulos de desenhos de outras disciplinas: não pesam
        d.append([])
        d.append(["Informativo (rótulos de desenhos sem quadro correspondente; não alteram o orçamento)"])
        for x in info:
            d.append(linha(x))
    a = wb.create_sheet("AVISOS")
    a.append(["Grupo", "Aviso", "Valor (R$)"])
    avisos = [(_grupo_aviso(t), t, res.get("valores", {}).get(t)) for t in res["alertas"]]
    avisos += [("Não lançado (lançar à mão)", t, None) for t in res["nao_coube"]]
    for g in dict.fromkeys(x[0] for x in sorted(avisos, key=lambda x: GRUPOS_AVISO.index(x[0]))):
        for x in avisos:
            if x[0] == g:
                a.append(list(x))
    x = wb.create_sheet("DECISÕES")
    x.append(["Item", "Id", "Células", "Valor do robô", "Unidade", "R$ das linhas que dependem do item (teto)",
              "Decisão", "Novo valor", "Justificativa", "Servidor", "Data", "Revisão", "Origem"])
    for it in res.get("decididos") or []:
        refs = [f"'{a}'!{c}" for a, c in it["parciais"]]
        # shortcut: SUM aceita até 255 argumentos; em grupos de 200
        rs = "=" + "+".join(f"SUM({','.join(refs[k:k + 200])})" for k in range(0, len(refs), 200)) if refs else 0
        x.append([it["descricao"], it["id"], ", ".join(it["celulas"]), it["valor"], it["unidade"], rs, it["decisao"],
                  it.get("novo_valor"), it.get("justificativa"), it.get("servidor"), _data_br(it.get("quando")),
                  it.get("rev"), it["origem"]])
    for ws in (o, x):                                   # valor "=…" é texto, não fórmula (menos o R$ da DECISÕES)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.data_type == "f" and not (ws is x and c.column == 6):
                    c.data_type = "s"
    for ws, larg in ((o, (14, 10, 16, 90)), (d, (60, 12, 12, 12, 10, 80, 22)), (a, (34, 140, 16)),
                     (x, (70, 28, 30, 14, 8, 18, 12, 12, 50, 20, 12, 8, 90))):
        for i, w in enumerate(larg):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i + 1)].width = w


# ---------------------------------------------------------------- informações da obra dadas no bot
INFO_CHAVES = {"obra": "obra", "prazo": "prazo", "local": "dt_local", "aterro": "dt_aterro",
               "aterro sanitario": "dt_aterro", "brita": "dt_brita", "cascalho": "dt_cascalho", "cbuq": "dt_cbuq",
               "bl simples": "bl_simples", "bl dupla": "bl_dupla", "bl tripla": "bl_tripla", "laudos": "laudos",
               "trafego": "trafego", "estudo de trafego": "trafego", "eiv": "eiv", "data-base": "data_base",
               "data base": "data_base", "bdi": "bdi", "largura vala": "largura_vala", "largura de vala": "largura_vala",
               "largura_vala": "largura_vala", "vala": "vala", "escopo": "escopo"}
INFO_TEXTO = ("obra", "data_base", "vala", "escopo")   # vala: "1,5 x Dext"; escopo: tudo ou remanescente
INFO_SIM_NAO = {"laudos": ("laudo",), "trafego": ("trafego",), "eiv": ("vizinhanca",)}   # seção das PRELIMINARES
ORIGEM_BOT = "informado no bot"
_ARITMETICA = re.compile(r"^=[\d.,+\-*/() ]+$")         # soma digitada (=37+6): pode ser trocada


def ler_dados_civis(texto):
    """Cada linha de equipe ou canteiro acrescenta um recurso à relação informada."""
    info, erros = {}, []
    for linha in texto.splitlines():
        chave, sep, valor = linha.partition(":")
        chave = norm_rotulo(chave)
        if chave not in ("equipe", "canteiro") or not sep:
            continue
        recursos = info.setdefault(chave, [])
        if not valor.strip():
            continue
        partes = [v.strip() for v in valor.split("|")]
        n = 3 if chave == "equipe" else 2
        medidas = [numero(v) for v in partes[1:]]
        if len(partes) != n or not partes[0] or any(v is None or not 0 < v < float("inf") for v in medidas):
            erros.append(f"{chave}: informe descrição | " +
                         ("horas por mês | pessoas" if chave == "equipe" else "unidades por mês"))
            continue
        recurso = {"descricao": partes[0]}
        recurso.update(zip(("horas_por_mes", "pessoas") if chave == "equipe" else ("unidades",), medidas))
        if any(r["descricao"] == recurso["descricao"] for r in recursos):
            erros.append(f"{chave}: recurso repetido ({recurso['descricao']})")
        else:
            recursos.append(recurso)
    return info, erros


def _normalizar_modalidade_bdi(valor):
    limpo = re.sub(r"[.\s_-]", "", norm_rotulo(valor))
    if limpo in ("pu", "epu", "precounitario", "empreitadaporprecounitario"):
        return "P.U."
    if limpo in ("global", "epg", "precoglobal", "empreitadaporprecoglobal"):
        return "GLOBAL"
    return None


def ler_info(texto, *, civil=False, quadro_infra=False):
    """Linhas "chave: valor" da resposta do formulário → ({chave: valor}, [erros]). Valor vazio = usar o modelo."""
    from sei_levantamento import numero
    info, erros = ler_dados_civis(str(texto or "")) if civil else ({}, [])
    for linha in str(texto or "").splitlines():
        if ":" not in linha:
            continue
        k, v = (x.strip() for x in linha.split(":", 1))
        chave = INFO_CHAVES.get(norm_rotulo(k))
        if civil and norm_rotulo(k) in ("equipe", "canteiro"):
            continue
        if (civil or quadro_infra) and norm_rotulo(k) == "levantamento":
            if not v or v in ("-", "—"):
                info["levantamento"] = None
            elif norm_rotulo(v) == "quadro":
                info["levantamento"] = "quadro"
            else:
                erros.append("Informe quadro apenas para a medição consolidada ou deixe o levantamento em branco")
            continue
        if quadro_infra and norm_rotulo(k) in ("bdi onerado", "bdi desonerado", "fonte bdi", "data bdi"):
            campo = norm_rotulo(k).replace(" ", "_")
            if not v or v in ("-", "—"):
                info[campo] = None
            elif campo == "fonte_bdi":
                info[campo] = v
            elif campo == "data_bdi":
                if re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", v):
                    info[campo] = v
                else:
                    erros.append("Informe a data do BDI como AAAA-MM")
            else:
                valores = [x.strip().removesuffix("%").strip() for x in v.split("|")]
                if (len(valores) == 2 and all(re.fullmatch(r"\d{1,2}(?:[.,]\d{1,4})?", x) for x in valores)
                        and float(valores[1].replace(",", ".")) <= float(valores[0].replace(",", "."))):
                    info[campo] = [x.replace(",", ".") for x in valores]
                else:
                    erros.append(f"{k} exige os percentuais normal | reduzido, nessa ordem")
            continue
        if civil and norm_rotulo(k) == "intervencao":
            from sei_escopo_civil import TIPOS
            tipos = {norm_rotulo(tipo): tipo for tipo in TIPOS}
            if not v or v in ("-", "—"):
                info["intervencao"] = None
            elif norm_rotulo(v) in tipos:
                info["intervencao"] = tipos[norm_rotulo(v)]
            else:
                erros.append("Intervenção inválida. Use " + ", ".join(TIPOS))
            continue
        if civil and norm_rotulo(k) in ("modalidade bdi", "modalidade_bdi", "bdi modalidade", "modalidade"):
            if not v or v in ("-", "—"):
                info["modalidade_bdi"] = None
            elif (modo := _normalizar_modalidade_bdi(v)):
                info["modalidade_bdi"] = modo
            else:
                erros.append(f"{k}: informe P.U. ou GLOBAL")
            continue
        if norm_rotulo(k) in ("origem do recurso", "recurso"):
            valor = norm_rotulo(v)
            if not valor or v in ("-", "—"):
                info["recurso_informado"] = None
            elif valor in ORIGENS_INFORMADAS:
                info["recurso_informado"] = valor
            else:
                erros.append(f"{k}: informe municipal, união ou misto")
            # Municipal afrouxa as regras: só vale com esta marca, que só o formulário grava.
            info["municipal_pelo_formulario"] = info.get("recurso_informado") == "municipal"
            continue
        if norm_rotulo(k) in ("data do edital", "data da autorizacao"):
            from sei_normas_edificacao import data_iso
            data = data_iso(v)
            if v and not data:
                erros.append(f"{k}: informe a data como DD/MM/AAAA ou AAAA-MM-DD")
            else:
                info["data_edital"] = data.isoformat() if data else None
            continue
        if not chave:
            erros.append(f"campo desconhecido: {k}")
        elif not v or v in ("-", "—"):
            info[chave] = None
        elif chave == "escopo" and norm_rotulo(v) not in ("tudo", "remanescente"):
            erros.append(f"escopo: \"{v}\" — use tudo (obra nova) ou remanescente")
        elif chave == "escopo":
            info[chave] = norm_rotulo(v)
        elif chave in INFO_TEXTO:
            info[chave] = v
        elif chave in INFO_SIM_NAO:
            info[chave] = not norm_rotulo(v).startswith(("n", "0"))
        elif numero(v) is None:
            erros.append(f"{k}: \"{v}\" não é número")
        else:
            info[chave] = numero(v)
    return info, erros


def _rotulo(ws, pref):
    return next((c for row in (ws.iter_rows() if ws else []) for c in row if norm_rotulo(c.value).startswith(pref)),
                None)


def _por(c, valor, origem, res):
    if formula(c.value) and not _ARITMETICA.match(c.value):
        res["alertas"].append(f"{c.parent.title.strip()}!{c.coordinate}: fórmula no modelo; valor informado "
                              f"({valor}) não escrito")
        return
    if isinstance(c, MergedCell) or (c.value not in (None, "") and not formula(c.value)
                                     and (isinstance(c.value, bool) or not isinstance(c.value, (int, float)))):
        res["alertas"].append(f"{c.parent.title.strip()}!{c.coordinate}: a célula tem \"{c.value}\" (não é número); "
                              f"valor informado ({valor}) não escrito — layout do modelo mudou?")
        return
    c.value = valor
    res["escritas"].append({"aba": c.parent.title, "celula": c.coordinate, "valor": valor, "origem": origem})


def _quadro_resumo(rs, titulo, chaves):
    """Células de valor de um quadro do RESUMO (rótulo e valor ao lado, abaixo do título) → {chave: célula}."""
    t = _rotulo(rs, titulo)
    out = {}
    for r in range(t.row + 1, t.row + 8) if t else ():
        rot = norm_rotulo(rs.cell(r, t.column).value)
        if not rot:
            break
        k = next((k for k, pref in chaves.items() if rot.startswith(pref)), None)
        if k:
            out[k] = rs.cell(r, t.column + 1)
    return out


def _data_base_confere(db, texto_modelo):
    """Compara por fonte (SINAPI agosto ≠ SICRO agosto) com o parser de mês do sei_orcamento; sem fonte, o mês
    tem de aparecer em alguma fonte do modelo; texto que não vira mês: compara o texto."""
    import sei_orcamento as so
    dm, tm = so.declarados_do_texto(db), so.declarados_do_texto(texto_modelo)
    if dm:
        return all(tm.get(f) == ms for f, ms in dm.items())
    m = so.mes_declarado(db)
    if m:
        return any(m in ms for ms in tm.values()) or m == so.mes_declarado(texto_modelo)
    return norm_rotulo(db) in norm_rotulo(texto_modelo)


def _aplicar_info(wb, info, res, bdi_modelo=None):
    info = {k: v for k, v in (info or {}).items() if v is not None}
    rs = aba(wb, "RESUMO")
    alvos = {}
    d = _rotulo(rs, "duracao (mes)")
    if d:
        alvos["prazo"] = ("prazo (meses)", rs.cell(d.row + 1, d.column + 1))
    for k, c in _quadro_resumo(rs, "distancias de transporte", {"dt_local": "local", "dt_aterro": "aterro",
                               "dt_brita": "brita", "dt_cascalho": "cascalho", "dt_cbuq": "cbuq"}).items():
        alvos[k] = (f"DT {k[3:]} (km)", c)
    for k, c in _quadro_resumo(rs, "boca de lobo", {f"bl_{t}": t for t in ("simples", "dupla", "tripla")}).items():
        alvos[k] = (f"boca de lobo {k[3:]} (un)", c)
    premissas = []
    for k, (nome, c) in alvos.items():
        if k in info:
            _por(c, info[k], ORIGEM_BOT, res)
        else:
            premissas.append(f"{nome} = {c.value}")
    for k in set(info) & {"prazo", "dt_local", "dt_aterro", "dt_brita", "dt_cascalho", "dt_cbuq", "bl_simples",
                          "bl_dupla", "bl_tripla"} - set(alvos):
        res["alertas"].append(f"Informado no Já SEI! \"{k}\" = {info[k]}, mas o RESUMO do modelo não tem esse quadro")
    pre = aba(wb, "PRELIMINARES")
    if pre:
        linha, cols = achar_colunas(pre, {"item": ("item",), "desc": ("discriminacao",), "quant": ("quant",)})
    orig_prelim = res.setdefault("_originais_prelim", {})
    for k, termos in INFO_SIM_NAO.items():
        if k not in info:
            if pre:
                premissas.append(f"{k}: como no modelo")
            continue
        sec = next((r for r in range(linha + 1, pre.max_row + 1)
                    if str(pre.cell(r, cols["item"]).value or "").strip().count(".") == 1
                    and any(t in norm_rotulo(pre.cell(r, cols["desc"]).value) for t in termos)),
                   None) if pre and len(cols) == 3 else None
        if not sec:
            res["alertas"].append(f"Informado no Já SEI! \"{k}\", mas a seção não foi achada nas PRELIMINARES")
            continue
        num = str(pre.cell(sec, cols["item"]).value).strip() + "."
        linhas_sec = []
        for r in range(sec + 1, pre.max_row + 1):
            item = str(pre.cell(r, cols["item"]).value or "").strip()
            if item and not item.startswith(num):
                break
            if item:
                linhas_sec.append((item, pre.cell(r, cols["quant"])))
        if info[k]:
            # 2026-12-22 (auditoria): ao voltar para "sim", restaura só o que ainda está zerado (não sobrescreve edição).
            guardados = orig_prelim.pop(k, None) or {}
            zeradas = []
            for item, c in linhas_sec:
                if item in guardados and c.value == 0:
                    _por(c, guardados[item], f"restaurado do modelo ({ORIGEM_BOT})", res)
                elif c.value == 0 and item not in guardados:
                    zeradas.append(item)
            if not guardados and linhas_sec and len(zeradas) == len(linhas_sec):
                res["alertas"].append(f"Informado no Já SEI! \"{k}: sim\", mas os itens da seção "
                                      f"({', '.join(zeradas)}) estão zerados sem quantidade anterior salva — conferir")
            continue
        salvos = dict(orig_prelim.get(k) or {})
        for item, c in linhas_sec:
            antes = c.value
            _por(c, 0, f"não se aplica ({ORIGEM_BOT})", res)
            if c.value == 0 and antes not in (None, "", 0):
                salvos[item] = antes
        if salvos:
            orig_prelim[k] = salvos
    db = info.get("data_base")
    texto_db = _rotulo(rs, "data base")
    if db and not _data_base_confere(db, texto_db.value if texto_db else ""):
        # shortcut: só avisa; trocar as tabelas de preço exige o modelo na data-base nova (sei_tabelas)
        res["alertas"].append(f"Data-base informada ({db}) ≠ planilha-modelo ({texto_db.value if texto_db else '?'}): "
                              "os preços continuam os do modelo — atualizar as tabelas antes de enviar")
    if "bdi" in info:
        modelo = f"{bdi_modelo * 100:.2f}%" if isinstance(bdi_modelo, (int, float)) else "não lido"
        if not (isinstance(bdi_modelo, (int, float)) and abs(bdi_modelo * 100 - info["bdi"]) < 0.01):
            res["alertas"].append(f"BDI informado {info['bdi']:.2f}% ≠ modelo ({modelo}): ajustar a aba BDI")
    if premissas:
        res["alertas"].append("Premissas da planilha-modelo (não informadas no Já SEI!): " + "; ".join(premissas))


def _bdi_resumo(xlsx):
    rs = aba(openpyxl.load_workbook(xlsx, data_only=True), "RESUMO")
    c = _rotulo(rs, "bdi =")
    v = rs.cell(c.row, c.column + 1).value if c else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _do_resultado(xlsx, chave):
    """Valor guardado no resultado.json da pasta da revisão (a planilha do robô, salva pelo openpyxl, não tem
    valores calculados; o resultado.json guarda BDI e premissas lidos da cópia recalculada)."""
    try:
        return json.loads((Path(xlsx).parent / "resultado.json").read_text(encoding="utf-8")).get(chave)
    except (OSError, ValueError):
        return None


def _mapa_do_robo(ws):
    return tuple(c.value for c in ws[1][:len(titulos_mapa())]) == titulos_mapa()


def _mapa_infra(wb):
    for ws in wb.worksheets:
        if ws.title.startswith("Mapa") and _mapa_do_robo(ws):
            return ws, {row[0]: row for row in ws.iter_rows(min_row=2, values_only=True) if row[0]}
    return None, {}


def _identidade_cotacao_infra(tipo, especificacao, un, regimes, referencia):
    from sei_catalogo_edificacao import unidade_civil

    # Símbolos e caixa podem distinguir especificações (por exemplo, ≤/≥ e mPa/MPa).
    texto = " ".join(unicodedata.normalize("NFC", str(especificacao or "")).split())
    return tipo, texto, unidade_civil(un), tuple(sorted(regimes)), referencia


def _abas_normativas(wb):
    return {t: layout for t, layout in _abas_de_servico(wb).items() if not norm_rotulo(t).startswith("mapa")}


def _anotar_normas_infra(wb, modelo, res, lev, info, decisoes, *, linhas=None, vinculos=None, origens=None):
    mapa_anterior, devolvidas = _mapa_infra(wb)
    serv = _abas_normativas(wb)
    decisao_referencia = mapa_anterior is not None and (
        mapa_anterior.cell(row=1, column=len(titulos_mapa()) + 2).value == DECISAO_REFERENCIA_MAPA)
    reutilizadas = _aplicar_normas_infra(
        wb, modelo, serv, res, info, decisoes, devolvidas=devolvidas, decisao_referencia=decisao_referencia,
        linhas=linhas, vinculos=vinculos, origens=origens)
    _abas_novas(wb, lev, res)
    nome_mapa = mapa_anterior.title if mapa_anterior is not None else "Mapa"
    if mapa_anterior is not None:
        arquivadas = [row for id_, row in devolvidas.items() if id_ not in reutilizadas]
        if arquivadas:
            titulo = "Histórico de cotações"
            if titulo not in wb.sheetnames:
                wb.create_sheet(titulo)
            historico = wb[titulo]
            colunas = [c.value for c in mapa_anterior[1]]
            for coluna, nome in enumerate(colunas, 1):
                if nome is not None:
                    historico.cell(1, coluna, nome)
            for row in arquivadas:
                historico.append(row)
        del wb[nome_mapa]
    elif nome_mapa in wb.sheetnames:
        nome_mapa = "Mapa de cotações"
        sufixo = 2
        while nome_mapa in wb.sheetnames:
            nome_mapa = f"Mapa de cotações {sufixo}"
            sufixo += 1
    escrever_mapa(wb, res["cotacoes"], titulo=nome_mapa)


def preencher(modelo, lev, saida, obra, regime, anterior=None, info=None, decisoes=None,
              originais_pv=None, originais_prelim=None):
    """Preenche a planilha-modelo (xlsx) com o levantamento e grava em saida. regime: "onerado" | "desonerado" |
    "memoria" (só informativo: o modelo de cada regime já traz suas tabelas). decisoes: decisões do orçamentista
    sobre os itens decididos pelo robô (docs/superpowers/specs/2026-11-09-decisoes-contrato.md)."""
    wb = openpyxl.load_workbook(modelo, keep_links=True)
    validar_decisoes(decisoes)
    res = {"saida": Path(saida), "escritas": [], "alertas": list(lev.get("avisos") or []), "nao_coube": [],
           "regime": regime, "divergencias": [], "valores": {}, "_itens": {},
           "_originais_pv": dict(originais_pv or {}),
           "_originais_prelim": {k: dict(v) for k, v in (originais_prelim or {}).items()},
           "_incluir_executado": any(d.get("id") == EXECUTADO and d.get("decisao") == "alterar"
                                     and (numero(d.get("novo_valor")) or 0) > 0 for d in decisoes or [])}
    _preencher_gap(wb, lev, res, anterior, info)
    _preencher_ramais(wb, lev, res)
    _preencher_pav(wb, lev, res)
    _preencher_rec(wb, lev, res)
    _preencher_recuperacao(wb, lev, res)
    notas = [t for t in (lev.get("pav") or {}).get("trechos") or []
             if not (t.get("recomposicao") and t.get("largura_corte"))]   # com a largura do corte: já usada
    for rec, nome, onde in ((True, "recomposição de valas", "conferir com o item de recomposição do orçamento"),
                            (False, "pavimentação (pista)", "conferir a aba NOTAS PAV antes de lançar na L. PAV")):
        ns = list({t["origem"].split(", ", 1)[-1]: t for t in notas    # mesma aba/linha em 2 arquivos: 1 vez
                   if bool(t.get("recomposicao")) == rec}.values())
        if ns:   # shortcut: notas só listadas; lançar quando houver um 2º modelo de nota para generalizar
            area = sum(t.get("area") or 0 for t in ns)
            res["nao_coube"].append(f"Nota de {nome} do projetista ({len(ns)} linhas, área {area:,.2f} m²): {onde}")
    _obra_e_herdado(wb, obra, res)
    bdi = None
    if (info or {}).get("bdi") is not None:
        bdi = _bdi_resumo(modelo)
        if bdi is None:                                   # salvo pelo openpyxl (revisão): sem valores em cache
            bdi = _do_resultado(modelo, "bdi")
    _aplicar_info(wb, info, res, bdi)
    _bocas_de_lobo(wb, lev, res)
    for x in lev.get("divergencias") or []:             # quadro de revisão anterior: a mensagem do bot também avisa
        if x.get("tipo") == "revisão" and ("não foi lido" in x["item"] or
                                          "total da rede" in x["item"] and x.get("robo") != x.get("projetista")):
            res["alertas"].append(f"Revisão do projeto — {x['item'][9:]}"
                                  + (f": {_br(x['projetista'])} m → {_br(x['robo'])} m" if x.get("robo") else "")
                                  + " (detalhe por trecho na aba DIVERGÊNCIAS).")
    serv = _abas_de_servico(wb)
    cache = _valores_modelo(modelo, serv)
    _herdados(wb, serv, cache, res)
    _composicao_escoramento(wb, serv, cache, res)
    _memoria_incoerente(wb, serv, cache, res)
    _aplicar_decisoes(wb, res, decisoes)
    if res["_incluir_executado"] and EXECUTADO not in res["_decisoes"]:
        res["alertas"].append("Decisão de incluir a rede executada em outro contrato não foi aplicada ao tubo e aos "
                              "poços (o item mudou); as calçadas e a soma da coluna B.L já contaram as bocas de "
                              "lobo desses trechos — decida o item de novo")
    res["decididos"] = _decididos(wb, res, serv)
    if (info or {}).get("_normas_apos_recalculo") and regime != "memoria":
        res["_normas"] = (info, decisoes)
    else:
        _anotar_normas_infra(wb, modelo, res, lev, info, decisoes)
    Path(saida).parent.mkdir(parents=True, exist_ok=True)
    wb.save(saida)
    return res


def _edicoes_infra(modelo, info, alertas):
    """Lê as competências declaradas na planilha-modelo e combina com as informadas."""
    import sei_orcamento
    solicitadas = {}
    try:
        wf = openpyxl.load_workbook(modelo)
        wv = openpyxl.load_workbook(modelo, data_only=True)
        try:
            dec, texto_db, _, texto_resumo = sei_orcamento.ler_data_base(wv, wf)
        finally:
            wf.close()
            wv.close()
        for f, ms in sei_orcamento.declarados_do_texto(texto_resumo or texto_db or "").items():
            dec.setdefault(f, set()).update(ms)
        solicitadas = {f: min(ms) for f, ms in dec.items() if ms}
        for f, meses in dec.items():
            if len(meses) > 1:
                alertas.append(f"{f}: competências conflitantes na planilha ({', '.join(sorted(meses))}).")
    except Exception:
        solicitadas = {}
    informadas = sei_orcamento.declarados_do_texto(info.get("data_base") or "")
    for fonte, meses in informadas.items():
        if len(meses) == 1:
            solicitadas.setdefault(fonte, next(iter(meses)))
    solicitadas.update({k: v for k, v in (info.get("edicoes") or {}).items() if v})
    return solicitadas


def _ultimas_edicoes_infra(info):
    if info.get("ultimas_edicoes") is not None:
        return dict(info["ultimas_edicoes"])
    try:
        import sei_orcamento
        _, ultimas = sei_orcamento.referencias_padrao()
        return {k: v for k, v in (ultimas or {}).items() if v}
    except Exception:
        return {}


def _ler_bdi_planilha(arq, regime):
    """Lê o cabeçalho do RESUMO e os quadros do regime na aba BDI."""
    from sei_orcamento import bdis

    with closing(openpyxl.load_workbook(arq, data_only=True, keep_links=False)) as wb:
        rs = aba(wb, "RESUMO")
        normal, reduzido = bdis(rs) if rs is not None else (None, None)
        taxas = {}
        if rs is not None:
            for row in rs.iter_rows(max_row=8, values_only=True):
                for j, valor in enumerate(row):
                    rotulo = norm_rotulo(valor).rstrip(" =:")
                    if rotulo not in {"bdi", "bdi reduzido", "bdi diferenciado"}:
                        continue
                    primeiro = next((v for v in row[j + 1:] if v is not None), None)
                    if (valor := _num(primeiro)) is not None:
                        taxas.setdefault("normal" if rotulo == "bdi" else "reduzido", valor)
        normal, reduzido = taxas.get("normal", normal), taxas.get("reduzido", reduzido)
        ws = aba(wb, "BDI")
        parametros = []
        if ws is not None:
            linhas = list(ws.values)
            quadros = {}
            for i, row in enumerate(linhas):
                for j, valor in enumerate(row):
                    rot = norm_rotulo(valor)
                    if re.search(r"\b(?:des)?onerad[oa]\b", rot) and re.search(r"\bbdi\b|\biss\b|\bagetop\b", rot):
                        quadros.setdefault(j, (i, rot))
            colunas = sorted(quadros)
            por_regime = rf"\b{regime[:-1]}[oa]\b"
            for n, inicio in enumerate(colunas or [0]):
                i, rot = quadros.get(inicio, (-1, regime))
                if not re.search(por_regime, rot):
                    continue
                fim = colunas[n + 1] if n + 1 < len(colunas) else ws.max_column
                faixa = "reduzido" if "reduz" in rot or any(
                    re.search(por_regime, quadros[c][1]) for c in colunas[:n]) else "normal"
                adotado = next((pos for row in linhas[i + 1:i + 6]
                                for pos in range(inicio, min(fim, len(row)))
                                if norm_rotulo(row[pos]).startswith(("adotado", "adotada"))), None)
                for row in linhas[i + 1:]:
                    if adotado is not None:
                        presentes = [v for v in row[inicio:adotado] if v is not None]
                        nome = next((v for v in reversed(presentes) if isinstance(v, str)), None)
                        v = _num(row[adotado])
                        if v is not None and nome and not norm_rotulo(nome).startswith(("total", "bdi")):
                            parametros.append([nome, v, faixa])
                        continue
                    for pos in range(inicio, min(fim - 1, len(row) - 1)):
                        nome = row[pos]
                        v = _num(row[pos + 1])
                        if v is not None and isinstance(nome, str) and not any(
                                k in norm_rotulo(nome) for k in ("componente", "descricao", "total", "bdi")):
                            parametros.append([nome, v, faixa])
                            break
        return {"normal": normal, "reduzido": reduzido, "parametros": parametros}


def _bdi_regimes_modelos(modelos):
    regimes = {}
    for regime in ("onerado", "desonerado"):
        arq = modelos.get(regime)
        if not arq:
            continue
        dados = _ler_bdi_planilha(arq, regime)
        if dados:
            regimes[regime] = dados
    return regimes


def _decisao_normativa(id_, descricao, motivo, *, tipo_normativo=None, celulas=(), valor=None, unidade="", gravadas=None):
    aceita = (gravadas or {}).get(id_) or {}
    if aceita.get("decisao") != "manter" or not (aceita.get("justificativa") or "").strip():
        aceita = {}
    dec = aceita.get("decisao") or "a decidir"
    return {
        "id": id_, "descricao": descricao, "unidade": unidade, "valor": valor,
        "origem": motivo, "motivo": motivo, "celulas": list(celulas), "parciais": [],
        "_quant": [], "_cels": [], "rs": None, "decisao": dec,
        "novo_valor": aceita.get("novo_valor"), "justificativa": aceita.get("justificativa"),
        "servidor": aceita.get("servidor"), "quando": aceita.get("quando"), "rev": aceita.get("rev"),
        **({"tipo_normativo": tipo_normativo} if tipo_normativo else {}),
        **({"id_decisao_legada": aceita["id"]} if aceita.get("id") and aceita["id"] != id_ else {}),
    }


def _linhas_normativas(wb, modelo, serv, *, historico=False):
    linhas = {t: [] for t in serv}
    with closing(openpyxl.load_workbook(modelo, read_only=True, data_only=True)) as valores:
        for t, (lin, cols) in serv.items():
            ws = wb[t]
            linhas_cache = valores[t].iter_rows(min_row=lin + 2, max_row=ws.max_row, values_only=True)
            for r, linha_cache in enumerate(linhas_cache, lin + 2):
                nao_lidos = set()

                def campo(k):
                    col = cols.get(k)
                    if col is None:
                        return None
                    v = ws.cell(r, col).value
                    if formula(v):
                        conta = _conta(v)
                        valor = conta if conta is not None else linha_cache[col - 1] if col <= len(linha_cache) else None
                        if valor is None:
                            nao_lidos.add(k)
                        return valor
                    return v

                item_num = str(campo("item") or "").strip()
                desc_txt = str(campo("descricao") or "").strip()
                un = str(campo("un") or "").strip()
                tabela = str(campo("tabela") or "").strip()
                cod = str(campo("codigo") or "").strip()
                quant = numero(campo("quant"))
                # Um parcial positivo também comprova quantidade positiva quando o cache
                # da quantidade não está disponível (por exemplo, vínculo externo).
                parcial = numero(campo("parcial"))
                if (norm_rotulo(desc_txt).startswith(("subtotal", "total geral"))
                        or un in ("-", "–", "—") or (
                        quant is not None and quant <= 0 or not historico and quant is None and (parcial or 0) <= 0)):
                    continue
                if historico and nao_lidos.intersection({"item", "descricao", "un", "tabela", "codigo"}):
                    raise ValueError(f"Identidade de serviço sem valor registrado em {t}, linha {r}")
                if not desc_txt:
                    continue
                celula_item = ws.cell(r, cols.get("item", cols["descricao"])).coordinate
                linhas[t].append((r, item_num or r, desc_txt, un, tabela, cod, campo("unit"), f"{t}!{celula_item}"))
    return linhas


def _identidade_decisao_servico(descricao, un):
    _, texto, unidade, _, _ = _identidade_cotacao_infra("servico", descricao, un, (), ())
    return texto, unidade


def _vinculos_decisoes_normativas(regimes):
    linhas_decisao = []
    mesmas_especificacoes = set()
    for regime, abas in regimes.items():
        contagem = Counter()
        for titulo, linhas in abas.items():
            for _, item, desc, un, tabela, cod, _, endereco in linhas:
                chave = f"{titulo.strip()}:{item}"
                identidade = _identidade_decisao_servico(desc, un)
                contagem[chave, identidade] += 1
                # a base ("SEINFRA base SINAPI" × "base GOINFRA") também separa: decisão de uma base não vale na outra
                campos = (*identidade, normalizar_fonte_infra(tabela, cod), " ".join(str(tabela or "").upper().split()), cod)
                linhas_decisao.append((regime, endereco, chave, identidade, campos))
        mesmas_especificacoes.update(par for par, n in contagem.items() if n > 1)
    ids, servicos = {}, {}
    for regime, endereco, chave, identidade, campos in linhas_decisao:
        if (chave, identidade) in mesmas_especificacoes:
            campos = (*campos, regime, endereco)
        sufixo = "@" + hashlib.sha256(json.dumps(campos, ensure_ascii=False).encode()).hexdigest()[:24]
        ids[regime, endereco] = chave + sufixo
        servicos.setdefault(chave, {}).setdefault(sufixo, []).append(f"{endereco} ({regime})")
    return ids, servicos


_ID_DECISAO_SERVICO = re.compile(r"(norma:(?:verba|mediana|fonte|adequacao|ramo):)(.+?)(@[0-9a-f]{24})?$")


def _vinculos_revisao_legada(dir_rev):
    """Usa os arquivos publicados da revisão em que a decisão foi registrada."""
    try:
        resultado = json.loads((dir_rev / "resultado.json").read_text(encoding="utf-8"))
        if not isinstance(resultado, dict) or resultado.get("rev") != int(dir_rev.name[1:]):
            return set(), {}
        planilhas = {papel: dir_rev / f"{papel}.xlsx" for papel in PAPEIS}
        hashes = resultado.get("hashes_planilhas")
        if not hashes or hashes_planilhas(planilhas) != hashes:
            return set(), {}
        linhas = {}
        for papel in ("onerado", "desonerado"):
            with closing(openpyxl.load_workbook(planilhas[papel], keep_links=False)) as wb:
                linhas[papel] = _linhas_normativas(wb, planilhas[papel], _abas_normativas(wb), historico=True)
        rotulos = {}
        for regime, abas in linhas.items():
            for titulo, servicos in abas.items():
                grupo = titulo.strip()
                for _, item, desc, _, _, _, _, endereco in servicos:
                    rotulo = f"{grupo} item {item}"
                    rotulos.setdefault(f"{grupo}:{item}", set()).update({
                        (rotulo, desc[:60]), (f"{rotulo} ({endereco}, {regime})", desc[:60]),
                    })
        ids = set()
        decisoes = resultado.get("decididos")
        for d in decisoes if isinstance(decisoes, list) else []:
            if not isinstance(d, dict) or not isinstance(d.get("id"), str):
                continue
            item = _ID_DECISAO_SERVICO.fullmatch(d["id"])
            if not item or item[3]:
                continue
            com_descr = item[1] in {"norma:verba:", "norma:fonte:", "norma:adequacao:"}
            if any(d.get("descricao") == (f"{rotulo} — {desc}" if com_descr else rotulo)
                   for rotulo, desc in rotulos.get(item[2], ())):
                ids.add(d["id"])
        return ids, _vinculos_decisoes_normativas(linhas)[1]
    except (OSError, ValueError, KeyError, SyntaxError, zipfile.BadZipFile, openpyxl.utils.exceptions.InvalidFileException):
        return set(), {}


def _origens_decisoes_legadas(base_dir, rev, decisoes):
    revisoes, origens = {}, {}
    for d in decisoes or []:
        id_ = d.get("id") or ""
        item = _ID_DECISAO_SERVICO.fullmatch(id_)
        anterior = d.get("rev")
        if not item or item[3] or type(anterior) is not int or not 0 < anterior < rev:
            continue
        if anterior not in revisoes:
            revisoes[anterior] = _vinculos_revisao_legada(base_dir.parent / f"R{anterior}")
        ids, servicos = revisoes[anterior]
        vinculos = servicos.get(item[2], {})
        if id_ in ids and len(vinculos) == 1:
            origens[id_] = next(iter(vinculos))
    return origens


def _aplicar_normas_infra(wb, modelo, serv, res, info, decisoes, *, devolvidas=None, decisao_referencia=False,
                         linhas=None, vinculos=None, origens=None):
    """Aplica parâmetros legais (Lei 14.133 e IN 004/2026) à infraestrutura sem alterar os números."""
    info = info or {}
    origem = confirmar_recurso(info.get("origem_recurso"), info)
    gravadas = {d["id"]: d for d in (decisoes or []) if d.get("id")}
    solicitadas = _edicoes_infra(modelo, info, res["alertas"])
    ultimas = _ultimas_edicoes_infra(info)
    verificaveis = {f: m for f, m in solicitadas.items() if f in ultimas}
    edicoes, decs_edicao = selecionar_edicoes(verificaveis, ultimas, decisoes or [])
    edicoes.update({f: m for f, m in solicitadas.items() if f not in ultimas})
    for d_ed in decs_edicao:
        reg = _decisao_normativa(d_ed["id"], d_ed["descricao"], d_ed["motivo"], gravadas=gravadas)
        if d_ed.get("decisao") == "manter" and d_ed.get("justificativa"):
            reg.update(decisao="manter", justificativa=d_ed["justificativa"])
        res["decididos"].append(reg)
        if reg["decisao"] != "manter" or not reg["justificativa"]:
            res["alertas"].append(f"{d_ed['descricao']}: {d_ed['motivo']}")

    bdi_regimes = info.get("bdi_regimes") or {}
    for aviso in aviso_bdi(bdi_regimes):
        if aviso not in res["alertas"]:
            res["alertas"].append(aviso)

    especiais = [
        ("art-orcamento", "Responsabilidade técnica",
         "Providenciar ART do orçamento assinada pelo responsável técnico (art. 19, § 6º).",
         "ART do orçamento pendente de juntada e assinatura (IN 004/2026-SEMAD, art. 19, § 6º)."),
    ]
    if origem.get("aviso"):
        res["alertas"].append(origem["aviso"])
    if origem.get("tipo") == "misto":
        especiais.append(("recurso-misto", "Recurso misto",
                          "Conferir o instrumento de transferência e avaliar a separação das parcelas financiadas.",
                          "Recurso misto: aplicada a ordem da União em toda a obra. Avalie em Decisões a separação das parcelas."))
    matrizes = documentos_matriz(origem)
    if matrizes:
        especiais.append(("matriz-riscos", "Matriz de riscos",
                          f"Conferir a matriz de riscos dos documentos {matrizes}.",
                          f"Matriz de riscos identificada nos documentos {matrizes}: conferir necessidade de alocação de riscos (art. 29)."))
        if (gravadas.get("matriz-riscos") or {}).get("documentos_matriz") != matrizes:
            gravadas.pop("matriz-riscos", None)
    for id_, desc, mot, alerta in especiais:
        decisao = _decisao_normativa(id_, desc, mot, gravadas=gravadas)
        if id_ == "matriz-riscos":
            decisao["documentos_matriz"] = matrizes
        res["decididos"].append(decisao)
        res["alertas"].append(alerta)

    from sei_catalogo_edificacao import localizar_servico
    from sei_normas_edificacao import bases_de_servico

    indices_pesquisa = {}
    competencias = {**ultimas, **solicitadas}
    if competencias.get("GOINFRA"):
        competencias.setdefault("GOINFRA_INFRA", competencias["GOINFRA"])
    classificacao_grupos = {t.strip(): classificar_grupo_infra(t) for t in serv}
    grupos_obra = {classificacao_grupos[t.strip()] for t in serv
                   if not re.search(r"\b(?:prel\w*|administrac\w*|canteiro)\b", norm_rotulo(t))}
    divergencias_normativas = []
    explicitas = {c["id"]: deepcopy(c) for c in (info.get("cotacoes") or []) if isinstance(c, dict) and c.get("id")}
    cotacoes = dict(explicitas)
    linhas_cotacao = {}
    cotacoes_legadas_ambiguas = set()
    referencias_servicos = {}
    fontes_usadas = set()
    indices = {}
    if linhas is None:
        linhas = _linhas_normativas(wb, modelo, serv)
    if vinculos is None:
        vinculos = _vinculos_decisoes_normativas({res["regime"]: linhas})
    ids_servicos, servicos = vinculos
    res["itens_normativos_repetidos"] = sorted(chave for chave, por_id in servicos.items() if len(por_id) > 1)
    historico = []
    for id_, decisao in list(gravadas.items()):
        item = _ID_DECISAO_SERVICO.fullmatch(id_)
        if not item:
            continue
        prefixo, chave, sufixo = item.groups()
        alternativas = servicos.get(chave, {})
        confirmado = sufixo or (origens or {}).get(id_)
        if confirmado in alternativas:
            gravadas.setdefault(prefixo + chave + confirmado, decisao)
            continue
        historico.append(decisao)
        if alternativas:
            enderecos = sorted({endereco for locais in alternativas.values() for endereco in locais})
            revisao = f" da R{decisao['rev']}" if decisao.get("rev") else ""
            res["alertas"].append(f"{id_}: a confirmar o vínculo da justificativa anterior{revisao} com "
                                  f"{', '.join(enderecos)}. Confira e decida por serviço em Decisões.")
    res["decisoes_normativas_historicas"] = historico
    for t, (_, cols) in serv.items():
        grupo_nome = t.strip()
        ramo = classificacao_grupos[grupo_nome]
        if grupos_obra == {"transportes"} and re.search(
                r"\b(?:prel\w*|administrac\w*|canteiro)\b", norm_rotulo(t)):
            ramo = "transportes"
        classificacao_grupos[grupo_nome] = ramo
        if ramo == "duvida":
            mot = ("Grupo sem enquadramento inequívoco entre infraestrutura de transportes (SICRO) e demais obras/serviços (SINAPI). "
                   "Confirme em Decisões (IN 004, art. 15, I).")
            res["decididos"].append(_decisao_normativa(f"norma:grupo:{grupo_nome}",
                                                       f"Enquadramento do grupo {grupo_nome} (parâmetro I)", mot, gravadas=gravadas))
            res["alertas"].append(f"Grupo {grupo_nome}: {mot}")
        ws = wb[t]
        for r, item_num, desc_txt, un, tabela, cod, unit, endereco in linhas[t]:
            fonte = normalizar_fonte_infra(tabela, cod)
            item_decisao = ids_servicos[res["regime"], endereco]
            rotulo = f"{grupo_nome} item {item_num}"
            rotulo_decisao = f"{rotulo} ({endereco}, {res['regime']})"
            if verba({"un": un, "descricao": desc_txt}):
                cel_v = ws.cell(r, cols["un"] if "un" in cols else cols["descricao"]).coordinate
                mot_v = "Verba vedada. Uso excepcional exige composição de custos ou orçamento estimado e decisão (IN 004, art. 19, §§ 1º e 2º)."
                res["decididos"].append(_decisao_normativa(f"norma:verba:{item_decisao}",
                                                           f"{rotulo_decisao} — {desc_txt[:60]}", mot_v,
                                                           celulas=[f"{grupo_nome}!{cel_v}"], gravadas=gravadas))
                res["alertas"].append(f"{rotulo}: unidade 'verba' vedada em regra (IN 004, art. 19, §§ 1º e 2º).")
            if fonte:
                fontes_usadas.add((fonte, solicitadas.get(fonte, ""), ""))
            if fonte in ("SINAPI", "SICRO") and solicitadas.get(fonte) and unit is not None:
                from sei_orcamento import oficial_do_item
                from sei_tabelas import indice
                if fonte not in indices:
                    indices[fonte] = indice(fonte, solicitadas[fonte])
                tab = "SINAPI INS." if tabela.upper() == "I-S" else tabela
                oficial = oficial_do_item(indices, tab, cod, res["regime"])
                if oficial and len(oficial[0]) > 3:
                    mediana = _num(oficial[0][3])
                    unitario = numero(unit)
                    if mediana is not None and unitario is not None and unitario > mediana:
                        motivo = f"Preço unitário {unitario} supera a mediana publicada de {mediana} (IN 004, art. 23, § 1º)."
                        res["alertas"].append(f"{rotulo}: {motivo}")
                        res["decididos"].append(_decisao_normativa(
                            f"norma:mediana:{item_decisao}", rotulo_decisao, motivo, gravadas=gravadas))
            motivo_cotacao = None
            consultas_locais = []
            ramo_c = ramo if ramo != "duvida" else "infraestrutura"
            if divergencia_normativa({"fonte": fonte, "tabela": tabela, "codigo": cod}, origem):
                cel_f = ws.cell(r, cols["tabela"] if "tabela" in cols else cols["descricao"]).coordinate
                dec_div = _decisao_normativa(f"norma:fonte:{item_decisao}",
                                             f"{rotulo_decisao} — {desc_txt[:60]}", AVISO_UNIAO,
                                             tipo_normativo="fonte_fora_da_ordem",
                                             celulas=[f"{grupo_nome}!{cel_f}"], gravadas=gravadas)
                res["decididos"].append(dec_div)
                divergencias_normativas.append(dec_div)
                res["alertas"].append(f"{rotulo} ({fonte} {cod}): {AVISO_UNIAO}")
                motivo_cotacao = f"Fonte fora da ordem: {fonte} {cod}".strip()
                consultas_locais = [f"{ordem(origem, ramo=ramo_c)['I']}. {AVISO_UNIAO}"]
            elif (origem.get("tipo") == "sem_uniao" and fonte
                  and fonte not in {"SICRO", "SINAPI", "GOINFRA", "ANP", "COMPOSICAO_PROPRIA"}):
                res["decididos"].append(_decisao_normativa(
                    f"norma:adequacao:{item_decisao}", f"{rotulo_decisao} — {desc_txt[:60]}",
                    f"Justifique a adequação de {fonte} ao objeto e a prioridade das fontes anteriores, conforme os arts. 15 e 16 da IN 004.",
                    tipo_normativo="adequacao_fonte", gravadas=gravadas))
            elif (not fonte or (cod in ("", "-") and fonte not in ("COMPOSICAO_PROPRIA", "ANP"))):
                motivo_cotacao = "Item sem código na tabela"

            referencia = [fonte, cod, solicitadas.get(fonte, "")]
            if explicitas:
                identidade = _identidade_cotacao_infra("servico", desc_txt, un, [res["regime"]], referencia)
                for vinculo in (rotulo, f"{grupo_nome} {item_num or r}", endereco):
                    chave = norm_rotulo(vinculo)
                    referencias_servicos[chave] = identidade if chave not in referencias_servicos else None
            cot = None
            if motivo_cotacao:
                cot = {"tipo": "servico", "especificacao": desc_txt, "un": un or "un", "regimes": [res["regime"]],
                       "servicos": [rotulo], "ramo": ramo_c, "origem": motivo_cotacao}
                if not verba({"un": un, "descricao": desc_txt}):
                    ref, consultas = localizar_servico(
                        {"descricao": desc_txt, "un": un}, bases_de_servico(ramo, origem),
                        competencias, indices_pesquisa)
                    consultas_locais.extend(consultas)
                    if ref:
                        valor = ref["precos"].get(res["regime"])
                        cot["referencia_candidata"] = ref
                        preco = f"R$ {valor:.4f}".replace(".", ",") if valor else "sem preço no regime"
                        aviso = (f"{rotulo_decisao} · conferir {ref['fonte']} {ref['codigo']} "
                                 f"({ref['mes']}, {preco}) antes de cotar. Não incluído no total automaticamente.")
                        consultas_locais.append(aviso)
                        res["alertas"].append(aviso)
                if consultas_locais:
                    cot["consultas_locais"] = consultas_locais
            cot_id = f"cot-{grupo_nome}-{item_num or r}"
            linhas_cotacao.setdefault(cot_id, []).append((endereco, cot, referencia))

            esperado = {"transportes": "SICRO", "demais": "SINAPI"}.get(ramo)
            if esperado and fonte in {"SICRO", "SINAPI"} and fonte != esperado:
                motivo = f"{fonte} no item. Justifique a ausência ou inadequação de {esperado} (parâmetro I)."
                res["alertas"].append(f"{rotulo}: {motivo}")
                res["decididos"].append(_decisao_normativa(
                    f"norma:ramo:{item_decisao}", rotulo_decisao, motivo,
                    tipo_normativo="adequacao_fonte", gravadas=gravadas))

    for base, linhas in linhas_cotacao.items():
        if len(linhas) == 1:
            _, cot, referencia = linhas[0]
            if base not in cotacoes and cot is not None:
                cotacoes[base] = dict(cot, id=base)
            if base in cotacoes:
                atual = cotacoes[base]
                atual.setdefault("referencia_item", json.dumps(referencia, ensure_ascii=False))
            continue
        if base in (devolvidas or {}):
            cotacoes_legadas_ambiguas.add(base)
            enderecos = ", ".join(endereco for endereco, _, _ in linhas)
            res["alertas"].append(f"{base}: a confirmar o vínculo da pesquisa anterior com {enderecos}. "
                                  "Confira o Histórico de cotações e preencha a pesquisa por serviço no Mapa.")
        for endereco, cot, referencia in linhas:
            if cot is None:
                continue
            id_ = f"{base}@{endereco}"
            while id_ in linhas_cotacao or id_ in cotacoes:
                id_ += "@"
            cot["servicos"] = [f"{cot['servicos'][0]} ({endereco})"]
            cotacoes[id_] = dict(cot, id=id_, referencia_item=json.dumps(referencia, ensure_ascii=False))

    from sei_planilha_edificacao import _pesquisa_devolvida

    reutilizadas = set()
    coluna_servicos = titulos_mapa().index("Serviços")
    for c in cotacoes.values():
        c.setdefault("regimes", ["onerado", "desonerado"])
        row = (devolvidas or {}).get(c["id"]) if c["id"] not in cotacoes_legadas_ambiguas else None
        ref_anterior = row[len(titulos_mapa())] if row and len(row) > len(titulos_mapa()) else None
        faltam, mudaram = [], []
        explicita = c["id"] in explicitas
        servicos = c.get("servicos") or []
        vinculos_anteriores = set(servicos)
        if explicita:
            vinculos = {s: referencias_servicos.get(norm_rotulo(s)) for s in servicos}
            faltam = [s for s, identidade in vinculos.items() if identidade is None]
            c["referencia_item"] = json.dumps(
                [c.get("referencia_item"), c.get("referencia"), vinculos],
                ensure_ascii=False, sort_keys=True, default=str)
            if row:
                try:
                    _, _, anteriores = json.loads(ref_anterior)
                except (TypeError, ValueError):
                    anteriores = {}
                if not isinstance(anteriores, dict):
                    anteriores = {}
                vinculos_anteriores = anteriores.keys()
                atuais = json.loads(c["referencia_item"])[2]
                mudaram = [s for s in vinculos_anteriores | atuais.keys()
                           if s not in faltam and (s not in anteriores or s not in atuais
                                                   or anteriores[s] != atuais[s])]
        if row:
            celula = str(row[coluna_servicos] or "").strip()
            if celula != ", ".join(servicos):
                devolvidos = {s.strip() for s in celula.split(", ") if s.strip()}
                if explicita:
                    faltam.extend(s for s in sorted(devolvidos - vinculos_anteriores)
                                  if s not in faltam and referencias_servicos.get(norm_rotulo(s)) is None)
                mudaram = set(mudaram) | (devolvidos ^ vinculos_anteriores)
            mudaram = sorted(set(mudaram) - set(faltam))
        if ref_anterior is not None and not faltam and not mudaram:
            identidade_anterior = _identidade_cotacao_infra(
                *row[1:4], str(row[4] or "").split(", "), ref_anterior)
            identidade = _identidade_cotacao_infra(
                c["tipo"], c["especificacao"], c["un"], c["regimes"], c.get("referencia_item"))
            if identidade_anterior == identidade:
                c.update(_pesquisa_devolvida(row, c["id"], referencia_infra=True, decisao_referencia=decisao_referencia))
                reutilizadas.add(c["id"])
        if explicita and (faltam or row and c["id"] not in reutilizadas):
            # Não copie ao novo Mapa a pesquisa da configuração quando o vínculo falhou.
            c.update(_pesquisa_devolvida((), c["id"]))
        c.setdefault("servicos", [])
        c.setdefault("pesquisa", dict.fromkeys(PARAMETROS))
        ramo_c = c.get("ramo") or "infraestrutura"
        c.update(avaliar_cotacao(c, info.get("data_edital"), ramo=ramo_c if ramo_c != "duvida" else "infraestrutura"))
        if faltam or mudaram:
            avisos = [f"Confira o vínculo {s}: serviço não identificado." for s in faltam]
            avisos.extend(f"Confira o vínculo {s}: serviço diferente da revisão anterior." for s in mudaram)
            c.update(preco=None, metodo=None, situacao="pesquisa pendente", alertas=[*avisos, *c["alertas"]])
            res["alertas"].extend(f'{c["id"]}: {aviso}' for aviso in avisos)
    res["classificacao_grupos"] = classificacao_grupos
    res["divergencias_normativas"] = divergencias_normativas
    res["cotacoes"] = cotacoes
    res["edicoes"] = solicitadas
    res["edicoes_efetivas"] = edicoes
    res["fontes_usadas"] = sorted(fontes_usadas)
    res["origem_recurso"] = origem
    res["bdi_regimes"] = bdi_regimes
    return reutilizadas


# ---------------------------------------------------------------- o que o projeto não mede: herdado, composição, memória
HERDADO = f"{PREMISSA}quantidade herdada da planilha-modelo (não medida no projeto)"


def _abas_de_servico(wb):
    """{título: (linha do cabeçalho, colunas)} das abas de itens (ITEM/DISCRIMINAÇÃO/QUANT./preços)."""
    import sei_orcamento
    out = {}
    for ws in wb.worksheets:
        if ws.title in TITULOS_EXTRAS or norm_rotulo(ws.title).startswith(("l.", "resumo", "composic", "bdi")):
            continue
        lin, cols = sei_orcamento.achar_cabecalho(ws)
        if lin:
            cols = dict(cols)
            cols.setdefault("memoria", cols.get("total", cols["parcial"] + 1) + 1)   # MEMÓRIA: coluna L na GERCON
            out[ws.title] = (lin, cols)
    return out


def _valores_modelo(modelo, serv):
    """Valores calculados guardados na planilha-modelo (descrição e preço parcial de cada linha das abas de itens).
    O modelo convertido pelo LibreOffice os tem; a planilha salva pelo openpyxl (revisão) não: fica vazio."""
    out = {t: {} for t in serv}
    try:
        wb = openpyxl.load_workbook(modelo, read_only=True, data_only=True)
    except Exception:                                   # noqa: BLE001 — sem cache, os avisos saem sem R$
        return out
    try:
        for t, (lin, cols) in serv.items():
            if t not in wb.sheetnames:
                continue
            for r, row in enumerate(wb[t].iter_rows(min_row=lin + 1, values_only=True), lin + 1):
                pega = lambda k: row[cols[k] - 1] if k in cols and cols[k] - 1 < len(row) else None
                if pega("descricao") is not None or pega("parcial") is not None:
                    out[t][r] = (pega("descricao"), pega("parcial"))
    finally:
        if hasattr(wb, "close"):
            wb.close()
    return out


def _refs(f, aba_da_celula):
    """(aba, linha, coluna) das referências de uma fórmula; vínculo externo fica de fora."""
    from openpyxl.utils.cell import range_boundaries
    out = []
    for t in Tokenizer(f).items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        pref, ref = t.value.rsplit("!", 1) if "!" in t.value else (None, t.value)
        if pref and (pref.startswith("[") or re.match(r"^'?\[", pref)):
            continue
        try:
            c1, r1, c2, r2 = range_boundaries(ref.replace("$", ""))
        except (ValueError, TypeError):
            continue
        if None in (c1, r1, c2, r2) or (r2 - r1 + 1) * (c2 - c1 + 1) > 400:
            continue
        folha = pref.strip("'").replace("''", "'") if pref else aba_da_celula
        out += [(folha, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
    return out


def _digitado(v):
    """Número digitado ou conta sem referência a célula (=18.57+3.51, =ROUND((504+979.2)/1.1,2))."""
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return True
    return formula(v) and not any(t.type == "OPERAND" and t.subtype == "RANGE" for t in Tokenizer(v).items)


def _herdados(wb, serv, cache, res):
    """Quantidades das abas de itens que não vêm das abas L. (digitadas na planilha-modelo, ou de abas de apoio como
    a RECUPERAÇÃO): cada célula digitada vai à ORIGEM como herdada, e um aviso soma o R$ desses itens."""
    itens, parte, apoio, total, sem_preco = [], [], set(), 0.0, False
    feitas = {e["aba"] for e in res["escritas"] if e.get("item")}   # aba de apoio já preenchida pelo robô (RECUPERAÇÃO)
    for t, (lin, cols) in serv.items():
        if norm_rotulo(t).startswith("prelim"):         # administração local e prazo: premissas do formulário
            continue
        ws, herd = wb[t], {}
        for _ in range(2):                              # 2 passes: item que usa outro item herdado (=G77)
            for r in range(lin + 1, ws.max_row + 1):
                q = ws.cell(r, cols["quant"])
                if r in herd or not ws.cell(r, cols["item"]).value or q.value in (None, ""):
                    continue
                if _digitado(q.value):
                    herd[r] = q
                elif formula(q.value):
                    refs = _refs(q.value, t)
                    fora = {f for f, _, _ in refs if f != t and f in wb.sheetnames and f not in feitas
                            and not norm_rotulo(f).startswith(("l.", "resumo", "composic", "bdi", "dt "))}
                    if fora or any(f == t and rr in herd for f, rr, _ in refs):
                        medido = any(norm_rotulo(f).startswith("l.") or f in feitas for f, _, _ in refs)
                        herd[r] = "parte" if medido else None    # parte medida (L.) e parte herdada: não soma R$
                        apoio |= fora
        for r, q in sorted(herd.items()):
            if q == "parte":
                parte.append(f"{t.strip()} {str(ws.cell(r, cols['item']).value).strip()}")
                continue
            num = str(ws.cell(r, cols['item']).value).strip()
            desc, p = cache.get(t, {}).get(r) or (None, None)
            if q is not None:
                _item(res, f"{t.strip()}:item {num}", f"{t.strip()} item {num}" + (f" — {desc}" if desc else "")
                      + ": quantidade da planilha-modelo, não medida no projeto", "")
                res["escritas"].append({"aba": t, "celula": q.coordinate, "valor": q.value, "origem": HERDADO,
                                        "item": f"{t.strip()}:item {num}"})
            sem_preco = sem_preco or not isinstance(p, (int, float))
            total += p if isinstance(p, (int, float)) else 0
            itens.append(f"{t.strip()} {str(ws.cell(r, cols['item']).value).strip()}")
    for f in sorted(apoio):
        for row in wb[f].iter_rows():
            for c in row:
                if _digitado(c.value):
                    res["escritas"].append({"aba": f, "celula": c.coordinate, "valor": c.value,
                                            "origem": f"{HERDADO}; alimenta itens das abas de serviço"})
    if itens:
        rs = None if sem_preco and not total else round(total, 2)
        txt = (f"Quantidades herdadas da planilha-modelo, não medidas no projeto ({len(itens)} itens: "
               + ", ".join(itens) + (f"; abas de apoio: {', '.join(f.strip() for f in sorted(apoio))}" if apoio else "")
               + ") — " + (f"R$ {_br(rs)} no {res['regime']}" if rs is not None else "valor em R$ não lido do modelo")
               + (f"; em parte (somam medida e herdado, fora do R$): {', '.join(parte)}" if parte else "")
               + ". Conferir cada uma com o projeto (aba ORIGEM).")
        res["alertas"].append(txt)
        res["valores"][txt] = rs


def _composicao_escoramento(wb, serv, cache, res):
    """Composição de escoramento cuja descrição limita largura/profundidade (SINAPI 101578: "profundidade 1,5 a 3,0 m,
    largura menor que 1,5 m") × a vala da L. GAP (largura de fundo e profundidade a partir da qual escora)."""
    v = res.get("_vala") or {}
    if not v.get("larg"):
        return
    num = lambda x: float(x.replace(",", "."))
    for t, (lin, cols) in serv.items():
        for r, (desc, parcial) in (cache.get(t) or {}).items():
            d = norm_rotulo(desc)
            if "escoramento" not in d:
                continue
            lm = re.search(r"largura (?:menor|inferior) (?:que|a) (\d+(?:[.,]\d+)?)", d)
            pr = re.search(r"profundidade (?:de )?(\d+(?:[.,]\d+)?) ?m? (?:a|ate) (\d+(?:[.,]\d+)?)", d)
            prob = []
            if lm and max(v["larg"]) >= num(lm[1]):
                prob.append(f"vala de {_br(max(v['larg']))} m de largura, e a composição é para largura menor que "
                            f"{lm[1]} m")
            if pr and v.get("lim") is not None and v["lim"] < num(pr[1]):
                prob.append(f"a L. GAP escora a partir de {_br(v['lim'])} m de profundidade, e a composição vale de "
                            f"{pr[1]} a {pr[2]} m")
            if not prob:
                continue
            item = str(wb[t].cell(r, cols["item"]).value or "").strip()
            cod = str(wb[t].cell(r, cols["codigo"]).value or "").strip() if "codigo" in cols else ""
            res["divergencias"].append(_div_res(f"composição × premissa: item {item} ({cod}) — " + "; ".join(prob),
                                                None, None, f"{t.strip()} linha {r}; L. GAP (largura e escoramento)",
                                                "composição × premissa"))
            txt = (f"Composição de escoramento incompatível com a largura/profundidade da premissa: {t.strip()} item "
                   f"{item} ({cod}) — " + "; ".join(prob) + ". Trocar a composição ou a premissa de vala.")
            res["alertas"].append(txt)
            res["valores"][txt] = parcial if isinstance(parcial, (int, float)) else None


def _precedentes(wb, aba_, f, prof=4, limite=400):
    """Constantes numéricas de que uma fórmula depende (até prof níveis): [(aba, célula, valor)]."""
    out, vistos, fila = [], set(), [(aba_, f, prof)]
    while fila and len(vistos) < limite:
        a, f, p = fila.pop()
        for folha, r, c in _refs(f, a):
            if (folha, r, c) in vistos or folha not in wb.sheetnames:
                continue
            vistos.add((folha, r, c))
            v = wb[folha].cell(r, c).value
            if formula(v) and p > 1:
                fila.append((folha, v, p - 1))
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                out.append((folha, wb[folha].cell(r, c).coordinate, v))
    return out


# ---------------------------------------------------------------- itens decididos pelo robô e decisões do orçamentista
DECISOES = ("manter", "retirar", "alterar")
_ROUND = re.compile(r"^=ROUND\((.+)\*(\$?[A-Z]+\$?\d+),2\)$")   # recomposição: =ROUND(largura*F7,2)


def validar_decisoes(decisoes):
    """Retirar e alterar só com justificativa; alterar com novo valor numérico. Erro claro, nada é gravado."""
    for d in decisoes or []:
        id_, dec = d.get("id"), d.get("decisao")
        if dec not in DECISOES:
            raise ValueError(f"Decisão do item {id_}: \"{dec}\" — use manter, retirar ou alterar")
        if dec != "manter" and not str(d.get("justificativa") or "").strip():
            raise ValueError(f"Decisão do item {id_}: para {dec} é preciso escrever a justificativa")
        if dec == "alterar" and numero(d.get("novo_valor")) is None:
            raise ValueError(f"Decisão do item {id_}: o novo valor (\"{d.get('novo_valor')}\") não é número")


def _data_br(quando):
    try:
        return date.fromisoformat(str(quando)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return str(quando or "")


def frase_decisao(d):
    """"Decisão do orçamentista em dd/mm/aaaa: retirado — <justificativa>" (ORIGEM, memória de cálculo)."""
    acao = {"manter": "mantido", "retirar": "retirado"}.get(d["decisao"]) or f"alterado para {d.get('novo_valor')}"
    return f"Decisão do orçamentista em {_data_br(d.get('quando'))}: {acao} — {str(d.get('justificativa') or '').strip()}"


def _valor_item(res, id_):
    """Quantidade do item calculada pelo robô: a dada no _item, ou a soma das células (média, nas que valem cada uma)."""
    it = res["_itens"][id_]
    if it["valor"] is not None:
        return it["valor"]
    vs = [v for v in (_conta(e["valor"]) for e in res["escritas"] if e.get("item") == id_) if v is not None]
    if not vs:
        return None
    return round(sum(vs) / len(vs) if it["igual"] else sum(vs), 4 if it["igual"] else 2)


def _aplicar_decisoes(wb, res, decisoes):
    """Retirar = 0 nas células de entrada do item (fórmulas intactas); alterar = valor novo (célula única ou que vale
    cada uma: o valor; várias que somam: proporcional; recomposição: a largura na fórmula). Decisão cujo valor do robô
    mudou mais de 2 % desde que foi tomada volta a "a decidir" com aviso."""
    res["_robo"] = {i: (_valor_item(res, i), next(e["origem"] for e in res["escritas"] if e.get("item") == i))
                    for i in res["_itens"] if any(e.get("item") == i for e in res["escritas"])}
    res["_decisoes"] = {}
    for d in decisoes or []:
        id_ = d.get("id")
        if ((id_ or "").startswith(("norma:", "edicao-"))
                or id_ in {"origem-recurso", "art-orcamento", "recurso-misto", "matriz-riscos"}):
            continue
        if id_ not in res["_robo"]:
            res["alertas"].append(f"Decisão do orçamentista sobre \"{id_}\": o item não existe nesta revisão — não "
                                  "aplicada")
            continue
        v, it = res["_robo"][id_][0], res["_itens"][id_]
        ant = d.get("valor_robo")
        if isinstance(ant, (int, float)) and isinstance(v, (int, float)) and diverge(ant, v):
            res["alertas"].append(f"Decisão do orçamentista: \"{it['descricao']}\" mudou de {_br(ant)} para {_br(v)} "
                                  f"{it['unidade']} nesta revisão (mais de 2 %); a decisão anterior ({d['decisao']}) "
                                  "não foi aplicada — decidir de novo")
            continue
        res["_decisoes"][id_] = d
        if d["decisao"] == "manter":
            continue
        es = [e for e in res["escritas"] if e.get("item") == id_]
        novo = numero(d.get("novo_valor"))
        k = novo / v if d["decisao"] == "alterar" and v else None
        for j, e in enumerate(es):
            c = wb[e["aba"]][e["celula"]]
            m = _ROUND.match(str(c.value))
            if d["decisao"] == "retirar":
                nv = 0
            elif "original" in e:                       # linha zerada pelo robô: volta o do projeto/modelo
                o = e["original"]
                nv = (o if novo else 0) if isinstance(o, str) else round(o * novo / v, 2) if v else 0
            elif it["igual"]:                           # largura/profundidade/espessura: o valor em cada célula
                nv = novo
            elif m and k is not None:
                a = float(m[1]) * k if re.fullmatch(r"[\d.]+", m[1]) else None
                nv = f"=ROUND({a:.4g}*{m[2]},2)" if a is not None else f"=ROUND({k:.4g}*{m[1]}*{m[2]},2)"
            elif len(es) == 1:
                nv = novo
            elif k is not None:
                nv = round((_conta(c.value) or 0) * k, 2)
            else:                                       # robô deu 0: o valor novo vai para a primeira célula
                nv = novo if j == 0 else 0
            c.value = nv
            e["origem"] = f"{e['origem']}; valor do robô: {e['valor']}; {frase_decisao(d)}"
            e["valor"] = nv


def _alcance(wb, aba_, cel, limite=3000):
    """Células de que a célula depende, ela inclusive, por todas as abas: {(aba, coordenada)}."""
    vistos, fila = {(aba_, cel)}, [(aba_, wb[aba_][cel].value)]
    while fila and len(vistos) < limite:
        a, f = fila.pop()
        if not formula(f):
            continue
        for folha, r, c in _refs(f, a):
            if folha not in wb.sheetnames:
                continue
            k = (folha, wb[folha].cell(r, c).coordinate)
            if k not in vistos:
                vistos.add(k)
                fila.append((folha, wb[folha].cell(r, c).value))
    return vistos


def _ordem_cel(k):
    from openpyxl.utils.cell import coordinate_from_string
    col, r = coordinate_from_string(k[1])
    return k[0], r, len(col), col


RE_DECISAO = re.compile(r"\n?Decisão do orçamentista em .*", re.S)


def _decididos(wb, res, serv):
    """Lista dos itens decididos pelo robô, com as linhas de serviço que dependem das suas células (o R$ sai do
    recálculo, em _resultado) e a decisão do orçamentista; a frase da decisão vai à memória de cálculo dessas linhas."""
    from openpyxl.utils import get_column_letter
    alc = {}
    for t, (lin, cols) in serv.items():
        ws = wb[t]
        for r in range(lin + 1, ws.max_row + 1):
            q = ws.cell(r, cols["quant"])
            if ws.cell(r, cols["item"]).value and q.value not in (None, ""):
                alc[(t, r)] = _alcance(wb, t, q.coordinate)
    out, frases = [], {}
    for id_, (valor, origem) in res.get("_robo", {}).items():
        it, d = res["_itens"][id_], res["_decisoes"].get(id_) or {}
        cels = {(e["aba"], e["celula"]) for e in res["escritas"] if e.get("item") == id_}
        linhas = sorted(k for k, s in alc.items() if s & cels)
        if d.get("decisao") in ("retirar", "alterar"):
            for k in linhas:
                frases.setdefault(k, []).append(frase_decisao(d))
        out.append({"id": id_, "descricao": it["descricao"], "unidade": it["unidade"], "valor": valor,
                    "origem": origem, "celulas": [f"{a.strip()}!{c}" for a, c in sorted(cels, key=_ordem_cel)],
                    "parciais": [(t, f"{get_column_letter(serv[t][1]['parcial'])}{r}") for t, r in linhas],
                    "_quant": [(t, f"{get_column_letter(serv[t][1]['quant'])}{r}") for t, r in linhas],
                    "_cels": sorted(cels),
                    "rs": None, "decisao": d.get("decisao") or "a decidir",
                    **{k: d.get(k) for k in ("novo_valor", "justificativa", "servidor", "quando", "rev")}})
    for t, (lin, cols) in serv.items():                 # memória: tira a frase antiga, põe a da decisão de agora
        ws = wb[t]
        for r in range(lin + 1, ws.max_row + 1):
            c = ws.cell(r, cols["memoria"])
            if isinstance(c.value, str) and not formula(c.value) and "Decisão do orçamentista em" in c.value:
                c.value = RE_DECISAO.sub("", c.value)
            if (t, r) in frases and not formula(c.value):
                c.value = "\n".join(([c.value] if c.value else []) + frases[(t, r)])
    return out


def _titulo_coluna(ws, coord):
    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
    col, r = coordinate_from_string(coord)
    for k in range(r - 1, max(r - 7, 0), -1):
        v = ws.cell(k, column_index_from_string(col)).value
        if isinstance(v, str) and not formula(v):
            return norm_rotulo(v)
    return ""


def _memoria_incoerente(wb, serv, cache, res):
    """Texto fixo da MEMÓRIA DE CÁLCULO × a planilha: espessura citada ≠ espessura usada na conta, aço CA-xx da
    memória ≠ o da descrição, divisor na fórmula que a memória não explica. Só avisa; o texto não é reescrito."""
    num = lambda x: float(x.replace(",", "."))
    for t, (lin, cols) in serv.items():
        ws = wb[t]
        for r in range(lin + 1, ws.max_row + 1):
            mem, q = ws.cell(r, cols["memoria"]).value, ws.cell(r, cols["quant"]).value
            item = str(ws.cell(r, cols["item"]).value or "").strip()
            if not item or not isinstance(mem, str) or formula(mem) or q in (None, ""):
                continue
            m, onde, achados = norm_rotulo(mem), f"{t.strip()} item {item}", []
            citadas = {num(x) for x in re.findall(r"espessura[^0-9]{0,30}?(\d+[.,]\d+)\s*m\b", m)}
            if citadas and formula(q):
                usadas = [(a, c, v) for a, c, v in _precedentes(wb, t, q) if "espessura" in _titulo_coluna(wb[a], c)]
                vals = sorted({v for _, _, v in usadas})
                if vals and not citadas & set(vals):
                    achados.append(f"memória cita {', '.join(_br(x) + ' m' for x in sorted(citadas))}, planilha usa "
                                   f"{', '.join(_br(x) + ' m' for x in vals)} ("
                                   + ", ".join(f"{a.strip()}!{c}" for a, c, _ in usadas[:4]) + ")")
            desc = norm_rotulo((cache.get(t, {}).get(r) or (None,))[0])
            aco_m, aco_d = set(re.findall(r"ca-?\s?(\d{2})", m)), set(re.findall(r"ca-?\s?(\d{2})", desc))
            if aco_m and aco_d and not aco_m & aco_d:
                achados.append(f"memória cita aço CA-{'/'.join(sorted(aco_m))}, o item é CA-{'/'.join(sorted(aco_d))}")
            for k in re.findall(r"/\s*(\d+(?:\.\d+)?)", str(q)) if formula(q) else ():
                if k not in ("1", "100", "1000") and k not in m and k.replace(".", ",") not in m:
                    achados.append(f"a fórmula divide por {k.replace('.', ',')} e a memória não explica")
            for a in achados:
                res["alertas"].append(f"Memória de cálculo {onde}: {a} — conferir o texto (não foi reescrito).")


# ---------------------------------------------------------------- os três arquivos, recálculo, conferência e PDF
import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import zipfile  # noqa: E402
from datetime import date, datetime  # noqa: E402
from urllib.parse import quote, unquote  # noqa: E402

import sei_tabelas_unidade  # noqa: E402
from sei_arquivo import gravar_atomico, rodar_em_grupo  # noqa: E402


PAPEIS = ("onerado", "desonerado", "memoria")
NOMES_PDF = {"onerado": "Anexo V Orçamento Onerado.pdf", "desonerado": "Anexo V Orçamento Desonerado.pdf",
             "memoria": "Anexo VIII Memória de Cálculo.pdf"}


def pasta_obra(dig):
    import sei_unidades
    return sei_unidades.raiz() / "minutas" / "orcamento" / dig


def _rev_do_nome(nome):
    """Revisão no nome do arquivo (R07, REV04, Rev.05), pela mesma regra do levantamento: "Rua R7" não é revisão."""
    return int(L_revisao_do_desenho(nome) or -1)


def papel_do_nome(nome):
    if Path(nome).suffix.lower() not in (".xls", ".xlsx", ".xlsm"):   # DWG/PDF "des"/"memorial" é projeto
        return None
    n = norm_rotulo(nome)
    return ("memoria" if "anexo viii" in n or "memorial" in n or "memoria de calculo" in n else
            "desonerado" if "desonerad" in n or re.search(r"\bdes\b", n) else
            "onerado" if "orcamento" in n or "onerad" in n else None)


def modelos_da_obra(pasta):
    """Onerado, desonerado e memória da revisão mais alta numa pasta (recursivo), pelos nomes usados na GERCON."""
    achados = {}
    for a in Path(pasta).rglob("*"):
        if a.suffix.lower() not in (".xls", ".xlsx") or a.name.startswith("~$") or "obsolet" in str(a).lower():
            continue
        papel = papel_do_nome(a.name)
        chave = lambda x: (_rev_do_nome(x.name), x.stat().st_mtime)     # mesma revisão: a modificada por último
        if papel and (papel not in achados or chave(a) > chave(achados[papel])):
            achados[papel] = a
    return achados


def copia_com_tabelas_locais(xlsx, destino):
    """Cópia do xlsx com os vínculos '.../40_Tabelas Atuais/<resto>' apontando para o arquivo na biblioteca do robô
    ou, se lá não houver, na pasta da unidade (sei_tabelas_unidade.achar), para o recálculo de conferência no Pi.
    Vínculo sem tabela local (ou que sai da pasta, como '..'): fica o valor guardado no arquivo (alerta)."""
    alertas = []
    destino = Path(destino)
    with zipfile.ZipFile(xlsx) as zi, zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            dado = zi.read(i.filename)
            if re.match(r"xl/externalLinks/_rels/externalLink\d+\.xml\.rels$", i.filename):
                txt = dado.decode("utf-8")
                m = re.search(r'Target="([^"]+)"', txt)
                alvo = unquote(m[1]) if m else ""
                if "40_Tabelas Atuais/" in alvo:
                    resto = alvo.split("40_Tabelas Atuais/", 1)[1]
                    local = sei_tabelas_unidade.achar(resto)     # vínculo de terceiros: recusa '..' e absoluto
                    if local and local.is_file():                  # achar("") devolve a própria pasta
                        txt = txt.replace(m[0], f'Target="{quote("file://" + str(local), safe=":/")}"')
                        dado = txt.encode("utf-8")
                    else:
                        alertas.append(f"Sem tabela local para {resto}: na conferência vale o valor guardado no arquivo")
            zo.writestr(i, dado)
    return destino, alertas


def recalcular(xlsx):
    """Recalcula pelo LibreOffice (as fórmulas gravadas pelo openpyxl ficam sem valor) e devolve o xlsx com os
    valores calculados, numa pasta temporária ao lado."""
    xlsx = Path(xlsx)
    saida = Path(tempfile.mkdtemp(prefix="recalc_", dir=xlsx.parent))
    from sei_conversao_orcamento import converter_xlsx
    return converter_xlsx(xlsx, saida, executar=rodar_em_grupo, timeout=1800)


def total_geral(xlsx):
    """Valor da linha "TOTAL GERAL" do RESUMO (valor calculado)."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    rs = aba(wb, "RESUMO")
    for row in (rs.iter_rows() if rs else []):
        for c in row:
            if isinstance(c.value, str) and norm_rotulo(c.value).startswith("total geral"):
                for k in range(c.column + 1, c.column + 12):
                    v = rs.cell(c.row, k).value
                    if isinstance(v, (int, float)):
                        return float(v)
    return None


def _coerentes(res, saidas):
    """Cada célula de entrada escrita no onerado tem o mesmo valor no desonerado e na memória (arquivos gravados)."""
    alvo = [(e["aba"], e["celula"], e["valor"]) for e in res["onerado"]["escritas"]
            if not str(e.get("origem")).startswith(HERDADO)]      # herdado: cada modelo tem o seu
    for papel in ("desonerado", "memoria"):
        wb = openpyxl.load_workbook(saidas[papel])
        for nome, cel, v in alvo:
            if nome not in wb.sheetnames or wb[nome][cel].value != v:
                return False
    return True


def hashes_planilhas(planilhas):
    hashes = {}
    for papel in PAPEIS:
        with Path(planilhas[papel]).open("rb") as arq:
            hashes[papel] = hashlib.file_digest(arq, "sha256").hexdigest()
    return hashes


def assinatura_dados_infra(info, decisoes):
    dados = json.dumps([info or {}, decisoes or []], sort_keys=True)
    return hashlib.sha256(dados.encode()).hexdigest()


def resumo_medicao(lev, decisoes):
    rede = lev.get("rede") or {}
    ramais = (lev.get("ramais") or {}).get("executada") or {}
    excluidos = [t for t in (rede.get("fora_do_orcamento") or {}).get("trechos") or []
                 if t.get("classe") == "executada"]
    herdadas = sum(d.get("decisao") == "a decidir" and str(d.get("origem")).startswith(HERDADO)
                   for d in decisoes)
    return {"trechos_executados": len(excluidos),
            "metros_executados": round(sum(t.get("comp") or 0 for t in excluidos), 2),
            "ramais_executados": ramais.get("n", 0), "metros_ramais": ramais.get("m", 0),
            "bocas_executadas": (rede.get("bocas_de_lobo") or {}).get("executada") or 0,
            "herdadas_a_confirmar": herdadas, "erros_leitura": len(lev.get("erros") or [])}


def impedimentos_juntada(r):
    """Condições verificáveis antes de gerar a confirmação. Os três arquivos passam ainda pela conferência final."""
    motivos = []
    if r.get("modalidade") and "itens" in r:
        from sei_planilha_edificacao import decisao_impede_juntada
        ids = {item["id"] for item in r["itens"]}
        pendentes = sum(decisao_impede_juntada(d, ids) for d in r.get("decididos") or [])
    else:
        pendentes = sum(d.get("decisao") == "a decidir" for d in r.get("decididos") or [])
    if pendentes:
        motivos.append(f"{pendentes} item(ns) em Decisões")
    if r.get("cotacoes_abertas"):
        motivos.append(f"{r['cotacoes_abertas']} cotação(ões) sem preço")
    if r.get("comparaveis") is False:
        motivos.append("valores parciais ou sem base para comparar os regimes")
    if not r.get("coerentes", True) or any(c.get("erros") for c in (r.get("conferencia") or {}).values()):
        motivos.append("inconsistência na conferência das planilhas")
    if r.get("escopo_infra") in ("parcial", "a confirmar"):
        motivos.append("recorte da infraestrutura ainda não aplicado ao levantamento")
    if r.get("medicao"):
        if r["medicao"].get("erros_leitura"):
            motivos.append("arquivo de projeto com erro de leitura")
        if r.get("nao_coube"):
            motivos.append("quantitativos fora da capacidade do modelo")
        if any(not (r.get(f"total_{papel}") or 0) > 0 for papel in ("onerado", "desonerado")):
            motivos.append("total não apurado nos dois regimes")
    return motivos


def _resultado(dig, rev, obra, lev, res, saidas, base_dir, extra=None):
    import sei_orcamento
    out = {"rev": rev, "obra": obra, "feito_em": date.today().isoformat(), "arquivos": lev.get("arquivos", []),
           "divergencias": sum(1 for x in (lev.get("divergencias") or []) + (res["onerado"].get("divergencias") or [])
                               if not x.get("informativo")),
           "sem_medida": len(lev.get("sem_medida") or []),
           "alertas": [], "nao_coube": [], "conferencia": {}, "coerentes": _coerentes(res, saidas),
           "planilhas": {p: str(s) for p, s in saidas.items()}}
    decisoes_resultado = {}
    valores_grupos = {}
    bdi_recalculado = {}
    with ExitStack() as recursos:
        calculadas, planilhas, linhas = {}, {}, {}
        for papel in ("onerado", "desonerado"):
            tmp = recursos.enter_context(tempfile.TemporaryDirectory(dir=base_dir))
            copia, al = copia_com_tabelas_locais(saidas[papel], Path(tmp) / f"{papel}.xlsx")
            out["alertas"] += [f"[{papel}] {a}" for a in al]
            calc = calculadas[papel] = recalcular(copia)
            if "_normas" in res[papel]:
                wb = planilhas[papel] = recursos.enter_context(closing(openpyxl.load_workbook(saidas[papel], keep_links=True)))
                linhas[papel] = _linhas_normativas(wb, calc, _abas_normativas(wb))

        vinculos = _vinculos_decisoes_normativas(linhas)
        _, decisoes = res["onerado"].get("_normas", (None, None))
        origens = _origens_decisoes_legadas(base_dir, rev, decisoes)
        for papel, calc in calculadas.items():
            dados = res[papel]
            out[f"total_{papel}"] = total_geral(calc)
            if "_normas" in dados:
                info, gravadas = dados.pop("_normas")
                bdi_recalculado[papel] = _ler_bdi_planilha(calc, papel)
                wb = planilhas[papel]
                _anotar_normas_infra(wb, calc, dados, lev, info, gravadas, linhas=linhas[papel],
                                     vinculos=vinculos, origens=origens)
                wb.save(saidas[papel])
            for d in dados.get("decididos") or []:
                exclusiva_herdada = (papel == "desonerado" and d["id"] not in decisoes_resultado
                                     and str(d.get("origem") or "").startswith(HERDADO))
                if papel == "desonerado" and not (
                        d["id"].startswith(("norma:", "edicao-")) or d.get("tipo_normativo")
                        or d["id"] in decisoes_resultado or exclusiva_herdada):
                    continue
                item = {
                    **{k: v for k, v in d.items() if not k.startswith("_")},
                    "parciais": [f"{a.strip()}!{c}" for a, c in d["parciais"]],
                }
                if exclusiva_herdada:
                    # 2026-12-22 (auditoria): herdada exclusiva do desonerado também precisa de decisão.
                    item["regime"] = "desonerado"
                    if "desonerado" not in str(item.get("descricao") or "").lower():
                        item["descricao"] = f"{item['descricao']} (desonerado)"
                decisoes_resultado.setdefault(d["id"], item)
            _rs_decididos(calc, dados.get("decididos") or [], list(decisoes_resultado.values()),
                          "rs" if papel == "onerado" else "rs_desonerado")
            if papel == "onerado":
                out["bdi"], out["premissas"] = _bdi_resumo(calc), premissas_do_modelo(calc)
                out["nao_coube"] = dados["nao_coube"]
            conf = sei_orcamento.conferir(calc)
            valores_grupos[papel] = {nome.strip(): total for nome, total in (conf.get("totais_abas") or {}).items()}
            out["conferencia"][papel] = {"erros": sum(1 for a in conf.get("achados", []) if a.get("nivel") == "erro"),
                                         "achados": conf.get("achados", [])[:40]}
            anteriores = set(res["onerado"]["alertas"]) if papel == "desonerado" else set()
            out["alertas"] += [f"[{papel}] {a}" for a in dados["alertas"] if a not in anteriores]
    out["decididos"] = list(decisoes_resultado.values())
    out["medicao"] = resumo_medicao(lev, out["decididos"])
    out.update(extra or {})
    r_one = res.get("onerado") or {}
    origem = r_one.get("origem_recurso") or confirmar_recurso(None, {})
    r_des = res["desonerado"]
    out["itens_normativos_repetidos"] = r_one.get("itens_normativos_repetidos", [])
    out["decisoes_normativas_historicas"] = list({d["id"]: d for dados in (r_one, r_des)
                                                  for d in dados.get("decisoes_normativas_historicas", [])}.values())
    classificacao = {**(r_des.get("classificacao_grupos") or {}), **(r_one.get("classificacao_grupos") or {})}
    ramos = set(classificacao.values()) - {"duvida"}
    ramo_obra = next(iter(ramos)) if len(ramos) == 1 else "infraestrutura"
    edicoes_por_regime = {"onerado": r_one.get("edicoes") or {}, "desonerado": r_des.get("edicoes") or {}}
    edicoes_raw = {**edicoes_por_regime["desonerado"], **edicoes_por_regime["onerado"]}
    efetivas = {**(r_des.get("edicoes_efetivas") or {}), **(r_one.get("edicoes_efetivas") or {})}
    acesso = datetime.now().astimezone().isoformat(timespec="minutes")
    edicoes = {f: {"competencia": m, "data_base": m, "acesso": acesso, "situacao": "consultada"}
               for f, m in edicoes_raw.items()}
    cotacoes = []
    for c in (r_one.get("cotacoes") or {}).values():
        cotacoes.append(c)
    for c in (r_des.get("cotacoes") or {}).values():
        c1 = (r_one.get("cotacoes") or {}).get(c["id"])
        if c1 and all(c.get(k) == c1.get(k) for k in set(c) | set(c1) if k != "regimes"):
            c1["regimes"] = list(dict.fromkeys(c1["regimes"] + c["regimes"]))
        else:
            cotacoes.append(c)
    bdi_regimes = deepcopy(r_one.get("bdi_regimes") or {})
    for papel, valores in bdi_recalculado.items():
        taxas = bdi_regimes.setdefault(papel, {})
        taxas.update({k: v for k, v in valores.items() if v is not None and v != []})
    for aviso in aviso_bdi(bdi_regimes):
        if aviso not in r_one["alertas"] and "onerado" in bdi_recalculado:
            out["alertas"].append(f"[onerado] {aviso}")
            for papel in bdi_recalculado:
                with closing(openpyxl.load_workbook(saidas[papel], keep_links=True)) as wb:
                    wb["AVISOS"].append([_grupo_aviso(aviso), aviso, None])
                    wb.save(saidas[papel])
    bdi_linhas = []
    for regime in ("onerado", "desonerado"):
        dados = bdi_regimes.get(regime) or {}
        taxas = [f"{k} {v:.2%}" for k in ("normal", "reduzido") if isinstance((v := dados.get(k)), (int, float))]
        bdi_linhas.append(f"- {regime}: BDI {', '.join(taxas) or 'na aba BDI'}. Conferir composição e encargos na planilha.")
    linhas_grupos = [
        f"- {grupo} — onerado {reais_br(valores_grupos['onerado'].get(grupo))}, "
        f"desonerado {reais_br(valores_grupos['desonerado'].get(grupo))}. Parâmetro I = {'SICRO' if r_g == 'transportes' else 'SINAPI' if r_g == 'demais' else 'a decidir em Decisões'} ({r_g})"
        for grupo, r_g in classificacao.items()
    ]
    out.update({
        "numero": (extra or {}).get("numero") or dig,
        "versao_regras": VERSAO_REGRAS_MONTAGEM,
        "origem_recurso": origem,
        "ordem_parametros": ordem(origem, ramo=ramo_obra),
        "classificacao_grupos": classificacao,
        "divergencias_normativas": list({d["id"]: d for dados in (r_des, r_one)
                                         for d in dados.get("divergencias_normativas") or []}.values()),
        "cotacoes": cotacoes,
        "cotacoes_abertas": sum(c.get("preco") is None for c in cotacoes),
        "edicoes": edicoes,
        "edicoes_por_regime": edicoes_por_regime,
        "edicoes_efetivas": efetivas,
        "mes_planilha": max(edicoes_raw.values(), default=""),
        "data_edital": (extra or {}).get("data_edital"),
    })
    jpr = base_dir / "justificativa_preco_referencial.md"
    info_jpr = {"data_edital": out.get("data_edital")}
    texto_jpr = rascunho_jpr(
        out,
        obra_padrao="Obra de infraestrutura urbana (drenagem/pavimentação).",
        titulo_grupos="Enquadramento dos grupos (parâmetro I)",
        linhas_grupos=linhas_grupos or ["- Sem grupos de serviço identificados nas abas."],
        fontes_usadas=set(r_one.get("fontes_usadas") or ()) | set(r_des.get("fontes_usadas") or ()),
        bdi_linhas=bdi_linhas,
        encargos_linhas=[],
        metodo_texto="Referências oficiais na ordem aplicável: SICRO para infraestrutura de transportes e SINAPI "
                     "para demais obras e serviços, limitados à mediana publicada (art. 23, § 1º). "
                     "Nas cotações subsidiárias documentadas, o método segue o art. 22 da IN 004.",
        decisoes=out["decididos"],
        cotacoes=cotacoes,
        info=info_jpr,
        extra_iii=[f"- {f}: competência {mes} declarada no regime {regime}."
                   for regime, declaradas in edicoes_por_regime.items() for f, mes in declaradas.items()
                   if mes != edicoes_raw[f]]
        + [f"- {f}: competência {mes} para sugestões de novas referências." for f, mes in efetivas.items()
           if f in edicoes_raw and mes != edicoes_raw[f]],
    )
    gravar_atomico(jpr, texto_jpr)
    out["justificativa_preco_referencial"] = str(jpr)
    out["hashes_planilhas"] = hashes_planilhas(saidas)
    originais_pv = {p: res[p]["_originais_pv"] for p in PAPEIS if res[p].get("_originais_pv")}
    if originais_pv:
        out["originais_pv"] = originais_pv
    originais_prelim = {p: res[p]["_originais_prelim"] for p in PAPEIS if res[p].get("_originais_prelim")}
    if originais_prelim:
        out["originais_prelim"] = originais_prelim
    # 2026-12-05.9 (dono): publica o JSON inteiro de uma vez.
    gravar_atomico(base_dir / "resultado.json", json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return out


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _parte(wf, wv, a, cel, cels, memo, prof=0):
    """Fração do valor da célula que vem das células do item, pelos valores recalculados: soma (+, −, SUM, ROUND)
    reparte pelo valor de cada parcela; outra conta (produto, IF) depende por inteiro da parcela que depende do item.
    # shortcut: linearização (o efeito de zerar o item, sem recalcular a planilha); trocar por um recálculo por item
    # se a diferença importar"""
    k = (a, cel)
    if k in cels:
        return 1.0
    if k in memo or prof > 15:
        return memo.get(k, 0.0)
    memo[k] = 0.0
    f = wf[a][cel].value
    if not formula(f):
        return 0.0
    toks = Tokenizer(f).items
    soma = all(t.value in "+-" for t in toks if t.type == "OPERATOR-INFIX") and \
        all(t.value.upper() in ("SUM(", "ROUND(", "") for t in toks if t.type == "FUNC" and t.subtype == "OPEN")
    pares = []
    for fo, r, c in _refs(f, a):
        if fo in wf.sheetnames:
            cc = wf[fo].cell(r, c).coordinate
            v = _num(wv[fo][cc].value)
            pares.append((_parte(wf, wv, fo, cc, cels, memo, prof + 1),
                          abs(v if v is not None else _conta(wf[fo][cc].value) or 0)))
    tot = sum(v for _, v in pares)
    memo[k] = sum(p * v for p, v in pares) / tot if soma and tot else max((p for p, _ in pares), default=0.0)
    return memo[k]


def _rs_decididos(calc, decididos, saida, chave):
    """R$ de cada item decidido, pelos valores recalculados: chave = a parte do item nas parciais das linhas de
    serviço que dependem dele (_parte); chave + "_linhas" = a soma inteira dessas parciais (teto)."""
    wv, wf = openpyxl.load_workbook(calc, data_only=True), openpyxl.load_workbook(calc)
    por_id = {x["id"]: x for x in decididos}             # cada regime com as linhas do seu arquivo
    for o in saida:
        x = por_id.get(o["id"]) or {"parciais": [], "_quant": [], "_cels": []}
        cels, memo, parte, linhas, ok = set(map(tuple, x["_cels"])), {}, 0.0, 0.0, False
        for (a, c), (_, q) in zip(x["parciais"], x["_quant"]):
            v = _num(wv[a][c].value) if a in wv.sheetnames else None
            if v is None:
                continue
            ok, linhas = True, linhas + v
            parte += v * _parte(wf, wv, a, q, cels, memo)
        o[chave] = round(parte, 2) if ok or not x["parciais"] else None
        o[chave + "_linhas"] = round(linhas, 2) if ok or not x["parciais"] else None


def _para_xlsx_modelo(arq, pasta):
    import sei_orcamento
    return Path(sei_orcamento.para_xlsx(arq, pasta)) if Path(arq).suffix.lower() != ".xlsx" else Path(arq)


def _converter_modelos(modelos, diretorio):
    convertidos = {}
    for papel in PAPEIS:
        pasta = Path(diretorio) / papel
        pasta.mkdir()
        convertidos[papel] = _para_xlsx_modelo(modelos[papel], pasta)
    return convertidos


def montar_orcamento(numero, arquivos, modelos, obra, rev, lev=None, decisoes=None, escopo=None, o_que_entra=None,
                     origem_recurso=None, *, publicar_estado=True):
    """escopo/o_que_entra: demanda.escopo da análise do processo ou do formulário (sei_levantamento.levantamento)."""
    import sei_levantamento
    dig = re.sub(r"\D", "", numero)
    base_dir = pasta_obra(dig) / f"R{rev}"
    lev = lev or sei_levantamento.levantamento(arquivos, escopo=escopo, o_que_entra=o_que_entra)
    sei_levantamento.validar_escopo_infra(lev, escopo)
    base_dir.mkdir(parents=True, exist_ok=True)
    est0 = estado_obra(dig)
    info, aprovada0 = dict(est0.get("info") or {}), est0.get("aprovada")   # info: formulário "Informações da obra" do bot
    # Os três arquivos precisam refletir os mesmos dados e decisões.
    decisoes = est0.get("decisoes") if decisoes is None else decisoes
    # 2026-12-22 (auditoria): assinatura antes de acrescentar flag interna, para reaproveitar prévia concluída.
    infra_aplicado = assinatura_dados_infra(info, decisoes)
    if not publicar_estado:
        info["_previa_automatica"] = True
    if origem_recurso is not None:
        info["origem_recurso"] = origem_recurso
    # 2026-12-05.9 (dono): publica o JSON inteiro de uma vez.
    gravar_atomico(base_dir / "levantamento.json", json.dumps(lev, ensure_ascii=False, indent=1, default=str))
    res, saidas = {}, {}
    with tempfile.TemporaryDirectory(dir=base_dir) as tmp:
        caminhos_tmp = _converter_modelos(modelos, tmp)
        bdi_regimes = _bdi_regimes_modelos(caminhos_tmp)
        if bdi_regimes and "bdi_regimes" not in info:
            info["bdi_regimes"] = bdi_regimes
        info["_normas_apos_recalculo"] = True
        for papel in PAPEIS:
            saidas[papel] = base_dir / f"{papel}.xlsx"
            res[papel] = preencher(caminhos_tmp[papel], lev, saidas[papel], obra, papel, info=info,
                                   decisoes=decisoes)
    out = _resultado(dig, rev, obra, lev, res, saidas, base_dir,
                     {"numero": numero, "modelos": {p: str(m) for p, m in modelos.items()},
                      "data_edital": info.get("data_edital"), "infra_aplicado": infra_aplicado,
                      "escopo_infra": escopo, "o_que_entra": o_que_entra})
    est = estado_obra(dig)
    est.update(rev=rev, obra=obra, numero=numero, ultima={p: str(s) for p, s in saidas.items()})
    if est.get("aprovada") == aprovada0:                  # a base aprovada já foi consumida por esta rodada;
        est.pop("aprovada", None)                         # a aprovada durante a montagem fica
    if publicar_estado:
        gravar_estado_obra(dig, est)
    return out


def _fill_de(d):
    if not d.get("t"):
        return PatternFill()
    cor = Color(rgb=d["rgb"]) if d.get("rgb") else Color(theme=d["theme"], tint=d.get("tint") or 0) \
        if d.get("theme") is not None else None
    return PatternFill(d["t"], fgColor=cor) if cor else PatternFill()


def pdfs(dir_rev, planilhas=None):
    """PDFs dos Anexos V (onerado, desonerado) e VIII (memória) das planilhas indicadas (padrão: as da revisão)."""
    import sei_orcamento
    from sei_planilha_edificacao import IDENTIFICACAO, _ler_identificacao, MODALIDADES_TABULARES
    from sei_impressao_orcamento import formatar

    dir_rev = Path(dir_rev)
    planilhas = planilhas or {p: dir_rev / f"{p}.xlsx" for p in PAPEIS}
    try:
        pintadas = json.loads((dir_rev / "resultado.json").read_text(encoding="utf-8")).get("pintadas") or {}
    except (OSError, ValueError):
        pintadas = {}
    saida = []
    with tempfile.TemporaryDirectory(dir=dir_rev) as tmp:
        for p in PAPEIS:            # o anexo oficial sai sem as abas do robô e sem o amarelo da revisão
            origem = _para_xlsx_modelo(planilhas[p], tmp)
            wb = openpyxl.load_workbook(origem, keep_links=True)
            meta = _ler_identificacao(wb)
            if meta and meta["modalidade"] in MODALIDADES_TABULARES and meta["papel"] == p:
                descricoes = {}
                if "ABC" in wb.sheetnames:
                    valores = openpyxl.load_workbook(origem, read_only=True, data_only=True, keep_links=False)
                    try:
                        descricoes = {i: valor for i, (valor,) in enumerate(valores["ABC"].iter_rows(
                            min_row=2, min_col=2, max_col=2, values_only=True), 2)}
                    finally:
                        valores.close()
                formatar(wb, meta, copia_pdf=True, descricoes_abc=descricoes)
            if IDENTIFICACAO not in wb.sheetnames:
                for nome in list(wb.sheetnames):
                    if nome.startswith("Mapa") and _mapa_do_robo(wb[nome]):
                        del wb[nome]
            for nome in TITULOS_EXTRAS + ("COMPARATIVO", IDENTIFICACAO, "Histórico de cotações",
                                         "Triagem SINAPI", "Escopo"):
                if nome in wb.sheetnames:
                    del wb[nome]
            for aba_, cel, *f0 in pintadas.get(p, []):
                if aba_ in wb.sheetnames:
                    wb[aba_][cel].fill = _fill_de(f0[0]) if f0 and f0[0] else PatternFill()
            limpa = Path(tmp) / f"{Path(NOMES_PDF[p]).stem}.xlsx"
            wb.save(limpa)
            wb.close()
            saida.append(sei_orcamento.exportar_pdf(limpa, dir_rev / "pdf" / NOMES_PDF[p]))
    return saida


# ---------------------------------------------------------------- revisões do projeto e versão aprovada
from openpyxl.styles import Color, PatternFill  # noqa: E402

AMARELO = PatternFill("solid", fgColor="FFFF00")


def estado_obra(dig):
    arq = pasta_obra(dig) / "estado.json"
    try:
        txt = arq.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        return json.loads(txt)
    except ValueError:                      # devolver {} faria a próxima gravação apagar decisões, info e aprovada
        shutil.copy(arq, arq.with_name("estado.json.corrompido"))
        raise ValueError(f"o estado do orçamento ({arq}) está corrompido; guardei uma cópia em "
                         "estado.json.corrompido. Corrija ou apague o arquivo antes de continuar") from None


def gravar_estado_obra(dig, est):
    pasta = pasta_obra(dig)
    pasta.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=pasta, prefix="estado.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(est, ensure_ascii=False, indent=1))
        Path(tmp).replace(pasta / "estado.json")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def marcar_aprovada(dig, arquivo, papel, origem):
    """Guarda uma cópia da planilha aprovada pelo orçamentista (papel: onerado | desonerado | memoria)."""
    if papel not in PAPEIS:
        raise ValueError(papel)
    est = estado_obra(dig)
    if est.get("modalidade") in MODALIDADES_TABULARES:
        from sei_planilha_edificacao import ler_devolucao_civil

        r = json.loads((pasta_obra(dig) / f"R{est['rev']}" / "resultado.json").read_text(encoding="utf-8"))
        if r["rev"] != est["rev"] or r["numero"] != est["numero"]:
            raise ValueError("A revisão civil publicada diverge do estado da obra.")
        dev = ler_devolucao_civil(Path(arquivo), r)
        if dev["papel"] != papel:
            raise ValueError("O papel escolhido difere do papel da planilha devolvida.")
        dev["origem"] = origem
        devolucoes = est.setdefault("devolucoes", [])
        if not any({k: v for k, v in d.items() if k != "quando"} == dev for d in devolucoes):
            dev["quando"] = datetime.now().isoformat(timespec="seconds")
            devolucoes.append(dev)
            gravar_estado_obra(dig, est)
        return
    destino = pasta_obra(dig) / "aprovada" / f"{papel}{Path(arquivo).suffix.lower()}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(arquivo, destino)
    est = estado_obra(dig)
    est.setdefault("aprovada", {})[papel] = {"arquivo": str(destino), "em": date.today().isoformat(), "origem": origem}
    gravar_estado_obra(dig, est)


def _chave(t):
    return (t.get("rede", ""), t.get("de"), t.get("para"))


def comparar(lev_ant, lev_novo):
    ant = {_chave(t): t for t in (lev_ant.get("gap") or {}).get("trechos") or []}
    novo = {_chave(t): t for t in (lev_novo.get("gap") or {}).get("trechos") or []}
    nome = lambda t: f"Trecho {t['de']}–{t['para']}"
    out = {"entram": [{"item": nome(t), "depois": t["comp"]} for k, t in novo.items() if k not in ant],
           "saem": [{"item": nome(t), "antes": t["comp"]} for k, t in ant.items() if k not in novo],
           "mudam": []}
    for k, t in novo.items():
        if k in ant and (ant[k]["comp"] != t["comp"] or ant[k].get("secao") != t.get("secao")):
            a, d = ant[k]["comp"], t["comp"]
            out["mudam"].append({"item": nome(t), "antes": a, "depois": d,
                                 "dif_pct": round((d - a) / a * 100, 1) if a else None,
                                 "secao": [ant[k].get("secao"), t.get("secao")]})
    pa = sum(x.get("area") or 0 for x in (lev_ant.get("pav") or {}).get("trechos") or [])
    pn = sum(x.get("area") or 0 for x in (lev_novo.get("pav") or {}).get("trechos") or [])
    if round(pa, 2) != round(pn, 2):
        out["mudam"].append({"item": "Área da nota de pavimentação", "antes": round(pa, 2), "depois": round(pn, 2),
                             "dif_pct": round((pn - pa) / pa * 100, 1) if pa else None})
    return out


revisao_do_desenho = L_revisao_do_desenho


def _comparativo(arq, comp, base_valores, escritas):
    wb = openpyxl.load_workbook(arq, keep_links=True)
    pintadas = []
    for e in escritas:
        if base_valores.get((e["aba"], e["celula"])) != e["valor"] and e["aba"] in wb.sheetnames:
            f0 = wb[e["aba"]][e["celula"]].fill
            wb[e["aba"]][e["celula"]].fill = AMARELO
            cor = f0.fgColor
            pintadas.append([e["aba"], e["celula"], {"t": f0.patternType, "rgb": cor.rgb if cor.type == "rgb" else None,
                                                     "theme": cor.theme if cor.type == "theme" else None,
                                                     "tint": cor.tint}])    # fill original, restaurado no PDF
    if "COMPARATIVO" in wb.sheetnames:
        del wb["COMPARATIVO"]
    ws = wb.create_sheet("COMPARATIVO")
    ws.append(["Situação", "Item", "Antes", "Depois", "Dif. %"])
    for x in comp["entram"]:
        ws.append(["entra", x["item"], None, x["depois"], None])
    for x in comp["saem"]:
        ws.append(["sai", x["item"], x["antes"], None, None])
    for x in comp["mudam"]:
        ws.append(["muda", x["item"], x["antes"], x["depois"], x["dif_pct"]])
    ws.column_dimensions["B"].width = 50
    wb.save(arq)
    return pintadas


def revisar(numero, arquivos, obra=None, lev=None, decisoes=None, escopo=None, o_que_entra=None,
            origem_recurso=None, *, publicar_estado=True):
    """Revisão nova do projeto: novo levantamento sobre a versão aprovada (ou a última do robô). As decisões do
    orçamentista (padrão: estado_obra[dig]["decisoes"]) valem de novo pelo id do item."""
    import sei_levantamento
    dig = re.sub(r"\D", "", numero)
    est = estado_obra(dig)
    rev = int(est.get("rev") or 0) + 1
    obra = obra or est.get("obra") or ""
    base = {p: (est.get("aprovada", {}).get(p) or {}).get("arquivo") or (est.get("ultima") or {}).get(p)
            for p in PAPEIS}
    if not all(base.values()):
        raise RuntimeError("revisão sem planilha anterior: rode o orçamento inicial")
    lev = lev or sei_levantamento.levantamento(arquivos, escopo=escopo, o_que_entra=o_que_entra)
    sei_levantamento.validar_escopo_infra(lev, escopo)
    try:
        lev_ant = json.loads((pasta_obra(dig) / f"R{rev - 1}" / "levantamento.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lev_ant = {}
    try:
        res_ant = json.loads((pasta_obra(dig) / f"R{rev - 1}" / "resultado.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        res_ant = {}
    comp = comparar(lev_ant, lev)
    base_dir = pasta_obra(dig) / f"R{rev}"
    base_dir.mkdir(parents=True, exist_ok=True)
    # 2026-12-05.9 (dono): publica o JSON inteiro de uma vez.
    gravar_atomico(base_dir / "levantamento.json", json.dumps(lev, ensure_ascii=False, indent=1, default=str))
    info = dict(est.get("info") or {})
    decisoes = est.get("decisoes") if decisoes is None else decisoes
    infra_aplicado = assinatura_dados_infra(info, decisoes)
    if origem_recurso is not None:
        info["origem_recurso"] = origem_recurso
    res, saidas, pintadas = {}, {}, {}
    with tempfile.TemporaryDirectory(dir=base_dir) as tmp:
        caminhos_tmp = _converter_modelos(base, tmp)
        bdi_regimes = _bdi_regimes_modelos(caminhos_tmp)
        if bdi_regimes and "bdi_regimes" not in info:
            info["bdi_regimes"] = bdi_regimes
        info["_normas_apos_recalculo"] = True
        for papel in PAPEIS:
            modelo = caminhos_tmp[papel]
            wb0 = openpyxl.load_workbook(modelo)
            saidas[papel] = base_dir / f"{papel}.xlsx"
            ant = {_chave(t): t for t in (lev_ant.get("gap") or {}).get("trechos") or []}
            res[papel] = preencher(modelo, lev, saidas[papel], obra, papel, anterior=ant,
                                    info=info,
                                    decisoes=decisoes,
                                    originais_pv=(res_ant.get("originais_pv") or {}).get(papel),
                                    originais_prelim=(res_ant.get("originais_prelim") or {}).get(papel))
            valores = {(e["aba"], e["celula"]): wb0[e["aba"]][e["celula"]].value
                       for e in res[papel]["escritas"] if e["aba"] in wb0.sheetnames}
            pintadas[papel] = _comparativo(saidas[papel], comp, valores, res[papel]["escritas"])
    out = _resultado(dig, rev, obra, lev, res, saidas, base_dir,
                     {"numero": numero, "comparativo": comp, "base": base, "pintadas": pintadas,
                      "data_edital": info.get("data_edital"), "infra_aplicado": infra_aplicado,
                      "escopo_infra": escopo, "o_que_entra": o_que_entra})
    aprovada0 = est.get("aprovada")
    est = estado_obra(dig)                                # relida: info/decisões/aprovada gravadas durante a revisão
    est.update(rev=rev, obra=obra, numero=numero, ultima={p: str(s) for p, s in saidas.items()})
    if est.get("aprovada") == aprovada0:                  # a base aprovada já foi consumida: _versao_final usa a última
        est.pop("aprovada", None)
    if publicar_estado:
        gravar_estado_obra(dig, est)
    return out


# ---------------------------------------------------------------- sugestões do Claude (itens e códigos fora do modelo)
ROT_ITENS = {"item": ("item",), "tabela": ("tabela",), "cod": ("cod",), "desc": ("discriminacao",),
             "memoria": ("memoria",)}
FONTES_INDICE = {"SINAPI": ("SINAPI",), "SICRO": ("SICRO",), "DNIT": ("SICRO",),
                 "GOINFRA": ("GOINFRA_INFRA", "GOINFRA_CIVIS", "GOINFRA_PROJETOS"), "AGETOP": ("GOINFRA_INFRA",)}


def _itens_do_modelo(xlsx):
    wb = openpyxl.load_workbook(xlsx)
    out = []
    for ws in wb.worksheets:
        if ws.title in TITULOS_EXTRAS or norm_rotulo(ws.title).startswith(("l.", "resumo", "composic", "bdi")):
            continue
        linha, cols = achar_colunas(ws, ROT_ITENS, max_linhas=15)
        if not {"item", "tabela", "cod"} <= set(cols):
            continue
        c_mem = cols.get("memoria") or 12                 # MEMÓRIA DE CÁLCULO: coluna L nas planilhas da GERCON
        for r in range(linha + 1, ws.max_row + 1):
            cod, tab = ws.cell(r, cols["cod"]).value, ws.cell(r, cols["tabela"]).value
            if cod in (None, "", "-") or tab in (None, "", "-"):
                continue
            mem = ws.cell(r, c_mem).value
            out.append({"aba": ws.title.strip(), "item": str(ws.cell(r, cols["item"]).value or "").strip(),
                        "tabela": str(tab).strip(), "cod": str(cod).strip(),
                        "memoria": mem if isinstance(mem, str) and not formula(mem) else None})
    return out


def pedir_sugestoes(dir_rev, data_base):
    """Grava sugestoes_pedido.json para o comando orcar-projeto.md e devolve o caminho do sugestoes.json que o
    Claude deve gravar. data_base = {"SINAPI": "2026-09", "SICRO": "2026-07", ...}."""
    import sei_tabelas
    dir_rev = Path(dir_rev)
    ler = lambda n: json.loads((dir_rev / n).read_text(encoding="utf-8")) if (dir_rev / n).exists() else {}
    res = ler("resultado.json")
    origem = res.get("origem_recurso")
    origem_para_indices = origem or {}
    indices = [str(sei_tabelas.INDICE / f"{nome}_{mes}.json") for f, mes in data_base.items()
               for nome in FONTES_INDICE.get(f.upper(), (f.upper(),))
               if not divergencia_normativa({"fonte": nome}, origem_para_indices)
               and ((sei_tabelas.INDICE / f"{nome}_{mes}.json").exists() or nome == f.upper())]
    pedido = {"levantamento": str(dir_rev / "levantamento.json"), "levantamento_dados": ler("levantamento.json"),
              "itens_do_modelo": _itens_do_modelo(dir_rev / "onerado.xlsx"),
              "nao_coube": res.get("nao_coube", []),
              "decididos_pelo_robo": res.get("decididos", []), "data_base": data_base, "indices": indices}
    if origem:
        pedido["origem_recurso"] = origem
        pedido["ordem_parametros"] = res.get("ordem_parametros") or ordem(origem, ramo="infraestrutura")
    if res.get("classificacao_grupos"):
        pedido["classificacao_grupos"] = res["classificacao_grupos"]
    # 2026-12-05.9 (dono): publica o JSON inteiro de uma vez.
    gravar_atomico(dir_rev / "sugestoes_pedido.json", json.dumps(pedido, ensure_ascii=False, indent=1, default=str))
    return dir_rev / "sugestoes.json"


def validar_sugestoes(sug, data_base, *, modalidade=None, origem_recurso=None, grupo=None):
    """Código sugerido só fica se existir no índice da data-base; senão vira "sem código — cotação ou composição
    própria". Acrescenta o preço e a descrição da tabela para conferência."""
    import sei_tabelas
    from sei_catalogo_edificacao import localizar_servico, referencia_sugerida
    from sei_normas_edificacao import bases_de_servico

    civil = modalidade == "retomada_edificacao"
    meses = {nome: mes for f, mes in data_base.items() for nome in FONTES_INDICE.get(f.upper(), (f.upper(),))}
    indices_civis = {}
    for it in sug.get("itens_sugeridos") or []:
        if it.pop("codigo_por_equivalencia", False):
            it.update(cod=None, tabela="")
            it.pop("categoria", None)
        it.pop("consultas_bases", None)
        tabela = norm_rotulo(it.get("tabela")).upper()
        tab = tabela.split(" ")[0]
        it.pop("aviso_normativo", None)
        ramo = classificar_grupo_infra(grupo or "")
        if ramo == "duvida":
            ramo = classificar_grupo_infra(it.get("grupo") or it.get("aba") or "")
        fonte_sugerida = normalizar_fonte_infra(tabela)
        esperado = {"transportes": "SICRO", "demais": "SINAPI"}.get(ramo)
        if modalidade != "retomada_edificacao" and esperado and fonte_sugerida in {"SICRO", "SINAPI"} and fonte_sugerida != esperado:
            it["aviso_normativo"] = f"Justifique a ausência ou inadequação de {esperado} (parâmetro I)."
        for campo in ("fonte_validada", "mes_validado", "categoria_validada", "preco_tabela", "descricao_tabela",
                      "un_tabela", "preco_onerado", "preco_desonerado", "bloqueio_normativo", "verba_proibida"):
            it.pop(campo, None)
        cod = str(it.get("cod") or it.get("cod_sugerido") or "").strip()
        if civil:
            ramo = "edificacao"
        if verba(it):
            it.update(cod=None, verba_proibida=True,
                      situacao="verba vedada (IN 004, art. 19, §§ 1º e 2º) — especifique unidade mensurável ou composição")
            continue
        if not cod and not tabela and not it.get("fonte") and not it.get("categoria"):
            bases = bases_de_servico(ramo, origem_recurso)
            ref, consultas = localizar_servico(it, bases, meses, indices_civis, civil=civil)
            if consultas:
                it["consultas_bases"] = consultas
            if not ref:
                motivo = consultas[-1] if consultas else "confira o grupo e a unidade do serviço"
                it.update(cod=None, situacao=f"sem código — {motivo}")
                continue
            it.update(cod=ref["codigo"], tabela=ref["fonte"], codigo_por_equivalencia=True,
                      categoria=ref["categoria"], fonte_validada=ref["fonte"], mes_validado=ref["mes"],
                      categoria_validada=ref["categoria"], descricao_tabela=ref["descricao"],
                      un_tabela=ref["un"], preco_tabela=next(p for p in ref["precos"].values() if p),
                      situacao=consultas[-1])
            if ref["fonte"].startswith("GOINFRA"):
                it["aviso_normativo"] = "Registre a adequação da GOINFRA ao objeto (IN 004, art. 16)."
            continue
        if civil:
            if origem_recurso and divergencia_normativa({"fonte": it.get("fonte") or tabela}, origem_recurso):
                it.update(cod=None, cod_sugerido=cod or None, bloqueio_normativo=True, situacao=AVISO_UNIAO)
                continue
            if not cod:
                situacao = it.get("situacao")
                it.update(cod=None, situacao=situacao if isinstance(situacao, str) and situacao else "sem código")
                continue
            ref, motivo = referencia_sugerida(it, data_base, indices_civis)
            if ref:
                preco = next((p for p in ref["precos"].values() if p is not None), None)
                it.update(cod=ref["codigo"], fonte_validada=ref["fonte"], mes_validado=ref["mes"],
                          categoria_validada=ref["categoria"], preco_tabela=preco,
                          descricao_tabela=ref["descricao"], un_tabela=ref["un"],
                          situacao=motivo or f"código conferido em {ref['fonte']} {ref['mes']}")
            else:
                it.update(cod=None, situacao=f"{motivo} (sugerido {cod})")
            continue
        if origem_recurso and tab and divergencia_normativa({"fonte": tab, "tabela": tabela, "codigo": cod}, origem_recurso):
            it.update(cod=None, cod_sugerido=cod or None, bloqueio_normativo=True, situacao=AVISO_UNIAO)
            continue
        fonte_busca = normalizar_fonte_infra(tabela, cod)
        if fonte_busca == "SICRO" and cod.isdigit():
            cod = cod.zfill(7)                      # a tabela do SICRO guarda o zero à esquerda
        nomes = [n for n in FONTES_INDICE.get(tab, FONTES_INDICE.get(fonte_busca, tuple(meses))) if n in meses]
        achados = []
        for fonte in nomes if cod else ():
            if (fonte, meses[fonte]) not in indices_civis:
                indices_civis[fonte, meses[fonte]] = sei_tabelas.indice(fonte, meses[fonte]) or {}
            idx = indices_civis[fonte, meses[fonte]]
            categoria = None
            if fonte == "SINAPI" and fonte_busca == "SINAPI":
                if "INS" in tabela or tab == "I-S":
                    categoria = "insumo"
                elif "REF" in tabela:
                    categoria = "composicao"
            elif fonte.startswith("GOINFRA") and tab == "I-G":
                categoria = "material"
            achados = [(tipo, cat[cod]) for regime in ("onerado", "desonerado")
                       for tipo, cat in (idx.get(regime) or {}).items()
                       if (categoria is None or tipo == categoria) and isinstance(cat, dict) and cod in cat]
            if achados:
                break
        if achados:
            if origem_recurso and divergencia_normativa({"fonte": fonte, "tabela": tabela, "codigo": cod}, origem_recurso):
                it.update(cod=None, cod_sugerido=cod or None, bloqueio_normativo=True, situacao=AVISO_UNIAO)
                continue
            it.pop("cod_sugerido", None)
            it.update(cod=cod, fonte_validada=fonte, mes_validado=meses[fonte])
            if fonte == "SINAPI" and len({tipo for tipo, _ in achados}) > 1:
                it.update(categoria_validada=None, situacao="código SINAPI ambíguo: informe insumo ou composição")
                continue
            categoria, registro = achados[0]
            preco, descricao, unidade = registro[:3]
            if len(registro) > 3 and _num(registro[3]) is not None:
                teto = preco_tabela({"fonte": fonte, "precos": {"valor": preco}, "mediana": {"valor": registro[3]}}, "valor")
                preco = float(teto) if teto is not None else preco
            it.update(categoria_validada=categoria, preco_tabela=preco, descricao_tabela=descricao, un_tabela=unidade,
                      situacao=f"código conferido em {fonte} {meses[fonte]}")
        else:
            it.update(cod=None, situacao="sem código na tabela da data-base — cotação ou composição própria"
                      + (f" (sugerido {cod}, não existe)" if cod else ""))
    return sug


# ---------------------------------------------------------------- apoio ao robô (cartão de início, 📎 SEI)
def premissas_do_modelo(xlsx):
    """O que não vem do desenho, lido do RESUMO da planilha-modelo: distâncias de transporte e bocas de lobo
    (quadros "DISTÂNCIAS DE TRANSPORTE" e "BOCA DE LOBO" das planilhas da GERCON)."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    rs = aba(wb, "RESUMO")
    out = []
    for row in (rs.iter_rows() if rs else []):
        for c in row:
            t = norm_rotulo(c.value)
            if not (t.startswith("distancias de transporte") or t.startswith("boca de lobo")):
                continue
            dt = t.startswith("dist")
            for r in range(c.row + 1, c.row + 8):
                rot, v = rs.cell(r, c.column).value, rs.cell(r, c.column + 1).value
                if not isinstance(rot, str) or not rot.strip():
                    break
                if isinstance(v, (int, float)) and norm_rotulo(rot) != "local":
                    nome = rot.strip().lower()
                    out.append((f"DT {nome} (km)" if dt else f"Boca de lobo {nome} (un)", v))
    return out or [tuple(x) for x in _do_resultado(xlsx, "premissas") or []]   # revisão: valores do R anterior


def _entradas(xlsx):
    wb = openpyxl.load_workbook(xlsx)
    return {(ws.title, c.coordinate): c.value for ws in wb.worksheets if norm_rotulo(ws.title).startswith("l.")
            for row in ws.iter_rows() for c in row if c.value is not None and not formula(c.value)}


ERROS_EXCEL = ("#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NULL!", "#NUM!")


def _area_impressao(ws):
    """Células da área de impressão da aba (vazia = a aba não sai no PDF)."""
    from openpyxl.utils.cell import range_boundaries
    for faixa in str(ws.print_area or "").split(","):
        faixa = faixa.rsplit("!", 1)[-1].replace("$", "").strip()
        if not faixa:
            continue
        c1, r1, c2, r2 = range_boundaries(faixa)
        yield from ((r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))


def _vinculos(xlsx):
    """Destinos dos vínculos externos (tabelas de preço e outras planilhas) gravados no xlsx."""
    with zipfile.ZipFile(xlsx) as z:
        return [unquote(m) for n in z.namelist() if re.match(r"xl/externalLinks/_rels/externalLink\d+\.xml\.rels$", n)
                for m in re.findall(r'Target="([^"]+)"', z.read(n).decode("utf-8", "replace"))]


def _meses_tabela(alvos):
    """{fonte: {AAAA_MM}} dos vínculos com '40_Tabelas Atuais/<fonte>/...'."""
    out = {}
    for a in alvos:
        if "40_Tabelas Atuais/" in a:
            fonte, resto = (a.split("40_Tabelas Atuais/", 1)[1].split("/", 1) + [""])[:2]
            for m in re.findall(r"(20\d\d)_(\d\d)", resto)[:1]:
                out.setdefault(fonte, set()).add("_".join(m))
    return out


def _texto_data_base(xlsx):
    c = _rotulo(aba(openpyxl.load_workbook(xlsx, data_only=True), "RESUMO"), "data base")
    return str(c.value) if c else ""


def _conferir_memoria(x_mem, calc_mem, x_one, calc_one):
    """Anexo VIII: nenhum erro (#REF!, #NAME?, #VALUE!…) na área de impressão, nem na fórmula nem no valor
    recalculado; data-base e vínculos de tabela iguais aos do Anexo V onerado; sem vínculo com planilha de outro
    processo. Devolve as mensagens de erro."""
    import sei_orcamento
    msgs = []
    wf, wv = openpyxl.load_workbook(x_mem), openpyxl.load_workbook(calc_mem, data_only=True)
    for ws in wf.worksheets:
        if ws.title in TITULOS_EXTRAS or ws.sheet_state != "visible":
            continue
        ruins = [ws.cell(r, c).coordinate for r, c in _area_impressao(ws)
                 if any(e in str(ws.cell(r, c).value or "") for e in ERROS_EXCEL)
                 or ws.title in wv.sheetnames and str(wv[ws.title].cell(r, c).value or "") in ERROS_EXCEL]
        if ruins:
            msgs.append(f"Anexo VIII, aba {ws.title.strip()}: {len(ruins)} células com erro (#REF! ou parecido) na "
                        f"área de impressão ({', '.join(ruins[:6])}{'…' if len(ruins) > 6 else ''})")
    db_m, db_o = _texto_data_base(calc_mem), _texto_data_base(calc_one)
    dm, do = sei_orcamento.declarados_do_texto(db_m), sei_orcamento.declarados_do_texto(db_o)
    if dm != do or (not dm and not do and sei_orcamento._sem_acento(db_m) != sei_orcamento._sem_acento(db_o)):
        msgs.append(f"Anexo VIII com data-base diferente do Anexo V: memória \"{db_m.strip()}\", orçamento "
                    f"\"{db_o.strip()}\"")
    v_m, v_o = _vinculos(x_mem), _vinculos(x_one)
    mm, mo = _meses_tabela(v_m), _meses_tabela(v_o)
    for fonte in sorted(set(mm) & set(mo)):
        if mm[fonte] != mo[fonte]:
            msgs.append(f"Anexo VIII vinculado a {fonte} {', '.join(sorted(mm[fonte]))}; o Anexo V usa "
                        f"{', '.join(sorted(mo[fonte]))}")
    for a in v_m:
        if "40_Tabelas Atuais/" not in a and a not in v_o:
            msgs.append(f"Anexo VIII vinculado a planilha de fora das tabelas (outro processo?): {Path(a).name}")
    return msgs


def conferir_final(planilhas):
    """Conferência da versão que vai ao SEI (as planilhas aprovadas): erros da conferência no onerado e no
    desonerado recalculados, a memória (Anexo VIII) sem #REF! e na data-base do Anexo V, e as entradas das abas de
    levantamento iguais nos três arquivos. "mensagens" explica cada erro da memória."""
    import sei_orcamento
    from sei_planilha_edificacao import conferir_final_civil, planilha_civil

    if planilha_civil(planilhas["onerado"]):
        return conferir_final_civil(planilhas)
    erros, msgs = 0, []
    with tempfile.TemporaryDirectory(dir=Path(planilhas["onerado"]).parent) as tmp:
        x, calc = {}, {}
        for papel in PAPEIS:
            x[papel] = _para_xlsx_modelo(planilhas[papel], tmp)
            copia, _ = copia_com_tabelas_locais(x[papel], Path(tmp) / f"c_{papel}.xlsx")
            calc[papel] = recalcular(copia)
            if papel != "memoria":
                conf = sei_orcamento.conferir(calc[papel])
                erros += sum(1 for a in conf.get("achados", []) if a.get("nivel") == "erro")
        msgs = _conferir_memoria(x["memoria"], calc["memoria"], x["onerado"], calc["onerado"])
        ent = [_entradas(x[p]) for p in PAPEIS]
    return {"erros": erros + len(msgs), "coerentes": ent[0] == ent[1] == ent[2], "mensagens": msgs}
