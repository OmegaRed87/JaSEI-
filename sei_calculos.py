#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Conferência dos cálculos de um processo de projeto pelas normas de Goiânia: drenagem (rede de galerias,
sarjetas e bocas de lobo, reservatório de detenção e hidrograma unitário triangular), pavimentação
(tráfego mínimo por classe, CBR, camadas e inequações do DNER 667) e terraplenagem (rampas, cortes e
aterros no subleito, curvas verticais e volumes pela semi-distância).

O Claude Code tira os dados dos PDFs do processo (memorial, planilhas, tabelas do projeto) e grava
<pasta do processo>/calculos_entrada.json. Este script refaz as contas e grava, na mesma pasta:
  conferencia_calculos.json   apontamentos (vão para a revisão das pendências)
  conferencia_calculos.xlsx   planilha da conferência, trecho a trecho, para o analista

Base: Lei Municipal nº 9.511/2014 (art. 15), Diretrizes de Microdrenagem (2010), Portaria SEINFRA
nº 043/2021 (HUT), Diretrizes de Pavimentação (2010) e, no método que ela recomenda, DNER 667. Onde a norma é omissa, bibliografia citada no próprio apontamento. O Apêndice 9
(tipologias de lançamento) é regra INTERNA: gera só aviso ao analista, nunca fundamento.

Chaves aceitas além do formato de .claude/commands/conferir-calculos.md:
  rede[].fora_da_via    true quando o trecho não fica sob o pavimento (lançamento, área verde, faixa de servidão):
                        recobrimento abaixo de 1,00 m vira aviso sobre a proteção do tubo, não desconformidade
                        (o mínimo do item 4.9, V, é medido sobre o pavimento). Nomes de PV, descrição ou fonte com
                        E.L, LANÇ, DISSIP, ESCADA, CAIXA, POÇO (não "poço de visita"), E.E ou EXIS têm o mesmo efeito,
                        e também o trecho que chega ao reservatório ou sai dele (PV chamado RES, RESERVATÓRIO, BACIA,
                        V01, V02…).
  rede[].descricao      texto livre do trecho (entra no teste acima)
  rede[].declividade    sempre em % (sem unidade); "m/m" escrito no campo fica como está
  pavimento[].largura_base_m   largura da base e da sub-base (passam sob a sarjeta e o meio-fio); sem ela, a
                        quantidade declarada maior que extensão × largura × espessura é só aviso

Uso:  python sei_calculos.py <pasta do processo>      (ou o caminho do calculos_entrada.json)
      python sei_calculos.py --teste                   (confere as contas com valores conhecidos)
"""
from sei_arquivo import gravar_atomico
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

# 2026-11-09.1: auditoria T16 (rampa 9% exata, Reforço do subleito, unidades por sufixo, milhar, diverge 0, guardas e try por seção)
# 2026-11-09.2: auditoria T32 (ábaco tabelado, 0,8×H20, recobrimento com uma parede e fora da via, n retrocalculado, soma das parciais, sarjeta 15 cm, unidades, tc inicial, textos)
# 2026-12-22.1: unidade escrita diferente da do campo é convertida ("17576,84 m²" em area_ha virava 17.576 ha)
VERSAO = "2026-12-22.1"
G = 9.81

# ------------------------------------------------------------------ parâmetros normativos de Goiânia
IDF_GOIANIA = {"b": 0.974711, "c": 24.8, "B1": 56.7928, "B2": 64.3044}   # Diretrizes 4.9.2.2
IDF_ALFA, IDF_BETA, IDF_GAMA, IDF_DELTA = 0.1471, 0.22, 0.09, 0.6274

LEI = "Lei Municipal nº 9.511/2014 (Controle de Águas Pluviais e Drenagem Urbana)"
DIR = "Diretrizes Básicas de Elaboração de Projetos de Microdrenagem (2010)"
PORT = "Portaria SEINFRA nº 043/2021 (HUT para OAC e OAE)"
AP9 = "Apêndice 9 – Tipologias de lançamento (regra interna da GEREST)"
TAB_TUBOS = "Tabela de classe dos tubos por profundidade (regra interna da SEINFRA)"
NBR_TUBOS = "ABNT NBR 8890:2020, Tabela A.5"


def plural_trechos(n):
    return f"{n} trecho" + ("s" if n != 1 else "")

TR_NORMA = {"galeria": 2, "bueiro": 10, "ponte": 25, "canal": 10, "vertedouro": 10}   # Lei art. 15, I
C_NOVO, C_MACROZONA = 0.50, 0.70                                                       # Lei art. 15, II
CN_NOVO, CN_MACROZONA = 86, 90                                                         # Portaria 043 art. 2º
CRIT = {
    "tc0_min": 5.0, "tc0_max": 10.0,                 # Diretrizes 4.9 VI
    "v_min": 0.75, "v_max_concreto": 5.0, "v_max_pvc": 7.5, "v_max_sarjeta": 3.0,   # Diretrizes 4.9 III
    "hd_max": 0.82,                                  # Diretrizes 4.9.5 III
    "recobrimento": 1.0,                             # Diretrizes 4.9 V
    "dn_min": 0.40,                                  # Diretrizes 4.4.2 (ramais; a rede não pode ser menor)
    "dist_pv": 150.0,                                # Diretrizes 4.5.4
    "degrau_pv": 2.0,                                # Diretrizes 4.5.2
    "prof_max": 5.0,                                 # Diretrizes 4.9.5 IV (alerta)
    "lamina_sarjeta": 0.15, "decl_transv": 3.0,      # Diretrizes 4.9.3 III e 4.2
    "passa_bl": 0.50,                                # Diretrizes 4.9.4 I
    "tol": 0.05,                                     # tolerância projeto × conferência
}
N_MANNING = {"CONCRETO": (0.013, 0.015), "PVC": (0.009, 0.009), "PEAD": (0.010, 0.010),
             "CELULAR": (0.014, 0.017)}              # Diretrizes 4.9 IV (PEAD: fabricantes; a diretriz é omissa)
N_SARJETA = 0.016                                    # Diretrizes 4.9 IV e (asfalto pouco áspero)


def num_unidade(v, padrao=None, *, manter_unidade=False):
    """(valor, unidade vista) de um campo do JSON: "1,25", "1.250,5", "1,250.50", "1.000.000", "125 mm", "0,25%",
    "−3" (U+2212). Por padrão, preserva unidades de comprimento, porcentagem e vazão.
    Com manter_unidade, preserva todo sufixo reconhecido, inclusive área e volume."""
    if v is None or v == "":
        return padrao, ""
    if isinstance(v, (int, float)):
        return float(v), ""
    t = str(v).strip().replace(" ", "").replace("\u2212", "-")
    un = ""
    for suf in ("mm", "cm", "m³/s", "m3/s", "l/s", "L/s", "m/s", "ha", "km²", "km2", "km", "m²", "m³", "m2", "m3",
                "m", "%", "min"):
        if t.lower().endswith(suf.lower()):
            t = t[: -len(suf)]
            un = suf if manter_unidade or suf in ("mm", "cm", "m", "%", "m³/s", "m3/s", "l/s", "L/s") else ""
            break
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):               # 1.250,5 (BR)
            t = t.replace(".", "").replace(",", ".")
        else:                                          # 1,250.50 (EUA)
            t = t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif t.count(".") > 1 or re.fullmatch(r"[+-]?[1-9]\d{0,2}\.\d{3}", t):   # 1.000.000 e 1.250 = milhar
        t = t.replace(".", "")
    try:
        return float(t), un
    except ValueError:
        return padrao, ""


def num(v, padrao=None):
    """Número de um campo do JSON (aceita "1,25", "1.250,5", "125 mm" → 125)."""
    return num_unidade(v, padrao)[0]


# Fator de cada unidade para a unidade base da grandeza.
_UNIDADES = {"mm": ("m", 0.001), "cm": ("m", 0.01), "m": ("m", 1), "km": ("m", 1000),
             "m2": ("m2", 1), "ha": ("m2", 1e4), "km2": ("m2", 1e6), "m3": ("m3", 1)}
_CAMPOS_M = {"extensao", "profundidade_util", "comprimento_proj", "vertedouro_largura", "vertedouro_carga"}


def _unidade_do_campo(chave):
    if chave in _CAMPOS_M or chave.startswith(("cota_", "largura_")):
        return "m"
    fim = chave.rsplit("_", 1)[-1] if "_" in chave and not chave.endswith("_m_m") else ""
    return fim if fim in _UNIDADES else "m3" if chave == "volume_proj" else None


def nas_unidades(dado, chave=""):
    """Cópia da entrada com cada medida na unidade do campo: "17576,84 m²" em area_ha → "1,757684 ha", "50 cm" em
    largura_m → "0,5 m". Unidade de outra grandeza ("200 m" em area_ha) vira None, como dado não informado."""
    if isinstance(dado, dict):
        return {k: nas_unidades(v, str(k)) for k, v in dado.items()}
    if isinstance(dado, list):
        return [nas_unidades(v, chave) for v in dado]
    destino = _unidade_do_campo(chave) if isinstance(dado, str) else None
    if not destino:
        return dado
    v, un = num_unidade(dado, manter_unidade=True)
    un = un.lower().replace("²", "2").replace("³", "3")
    if v is None or un in ("", destino):
        return dado
    if un not in _UNIDADES or _UNIDADES[un][0] != _UNIDADES[destino][0]:
        return None
    # Vírgula decimal: "1.250 m" seria lido como milhar.
    return f"{v * _UNIDADES[un][1] / _UNIDADES[destino][1]:.12g} {destino}".replace(".", ",")


def espessura_cm(v):
    e, unidade = num_unidade(v, manter_unidade=True)
    if isinstance(v, bool) or e is None or unidade not in ("", "mm", "cm", "m"):
        return None
    e *= {"m": 100, "mm": 0.1}.get(unidade, 1)
    return e if math.isfinite(e) and e > 0 else None


def vazao_ls(v):
    q, un = num_unidade(v, manter_unidade=True)
    if q is None or un not in ("", "l/s", "L/s", "m³/s", "m3/s"):
        return None
    return q * 1000 if un in ("m³/s", "m3/s") else q


def vazao_m3s(v):
    q, un = num_unidade(v, manter_unidade=True)
    if isinstance(v, bool) or q is None or un not in ("", "l/s", "L/s", "m³/s", "m3/s"):
        return None
    return q / 1000 if un in ("l/s", "L/s") else q


def fmt(x, casas=2):
    if x is None:
        return "—"
    if isinstance(x, str):
        return x
    s = f"{x:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


# ------------------------------------------------------------------ chuva
def equacao_norma(T):
    """Lei 9.511/2014, art. 15, IV: Equação 1 para 1 ≤ T ≤ 8 anos; Equação 2 para 8 < T ≤ 100."""
    return 1 if T <= 8 else 2


def intensidade(T, t, idf=None, eq=None):
    """Intensidade (mm/h) pela IDF de Goiânia (Diretrizes 4.9.2.2; i da fórmula em mm/min)."""
    p = {**IDF_GOIANIA, **(idf or {})}
    eq = eq or equacao_norma(T)
    if eq == 1:
        i = p["B1"] * (T ** (IDF_ALFA + IDF_BETA / T ** IDF_GAMA)) ** IDF_DELTA / (t + p["c"]) ** p["b"]
    else:
        i = p["B2"] * T ** IDF_ALFA / (t + p["c"]) ** p["b"]
    return i * 60.0


# ------------------------------------------------------------------ hidráulica da seção circular
def _theta(y):            # ângulo central (rad) para a lâmina relativa y = h/D
    return 2 * math.acos(1 - 2 * y)


def area_rel(y):          # área molhada / D²
    th = _theta(y)
    return (th - math.sin(th)) / 8


def raio_rel(y):          # raio hidráulico / D
    th = _theta(y)
    return (th - math.sin(th)) / (4 * th) if th > 0 else 0.0


def q_rel(y):             # Q/Qplena para a lâmina y
    return area_rel(y) / (math.pi / 4) * (raio_rel(y) / 0.25) ** (2 / 3)


Y_QMAX = 0.938            # lâmina de vazão máxima da seção circular
QQ_MAX = q_rel(Y_QMAX)    # ≈ 1,0757


def lamina_de(qq):
    """h/D para Q/Qp (raiz no ramo ascendente). None = sobrecarga."""
    if qq <= 0:
        return 0.0
    if qq > QQ_MAX:
        return None
    lo, hi = 0.0, Y_QMAX
    for _ in range(60):
        meio = (lo + hi) / 2
        if q_rel(meio) < qq:
            lo = meio
        else:
            hi = meio
    return (lo + hi) / 2


def q_plena(dn, n, i_mm, linhas=1):
    """Manning à seção plena (m³/s)."""
    if i_mm <= 0 or dn <= 0:
        return 0.0
    return linhas * (1 / n) * (math.pi * dn ** 2 / 4) * (dn / 4) ** (2 / 3) * i_mm ** 0.5


def velocidade(dn, n, i_mm, y):
    if i_mm <= 0 or dn <= 0:
        return 0.0
    return (1 / n) * (raio_rel(y) * dn) ** (2 / 3) * i_mm ** 0.5


# ------------------------------------------------------------------ apontamentos
class Conferencia:
    def __init__(self):
        self.secoes = []
        self.pranchas = []

    def secao(self, ident, titulo):
        s = {"id": ident, "titulo": titulo, "itens": [], "tabela": []}
        self.secoes.append(s)
        return s


def item(sec, ref, status, texto, base="", tipo="norma", fonte=""):
    """status: OK, VERIFICAR (erro ou desconformidade), ALERTA (atenção do analista), INTERNO (Apêndice 9).
    fonte: documento de onde veio o dado; vai no fim do texto dos apontamentos que pedem providência."""
    if fonte and status in ("VERIFICAR", "ALERTA"):
        texto = f"{texto} Documento: {fonte}."
    sec["itens"].append({"ref": ref, "status": status, "texto": texto, "base": base, "tipo": tipo})


def diverge(declarado, calculado, tol=CRIT["tol"]):
    if declarado is None or calculado is None:
        return False
    if calculado == 0:                          # declarado ≠ 0 contra calculado 0 diverge; 0 × 0 não
        return declarado != 0
    return abs(declarado - calculado) / abs(calculado) > tol


# ------------------------------------------------------------------ parâmetros do projeto
def conferir_parametros(sec, par, estrutura="galeria"):
    """Confere os parâmetros declarados pelo projeto contra a norma. Devolve os parâmetros da norma."""
    macro = bool(par.get("macrozona_construida"))
    c_norma = C_MACROZONA if macro else C_NOVO
    t_norma = TR_NORMA.get(estrutura, 2)
    T = num(par.get("T"))
    if T is None:
        item(sec, "Período de retorno", "ALERTA", f"Período de retorno não encontrado nos documentos analisados; a "
             f"conferência usa T = {t_norma} anos.", f"{LEI}, art. 15, inciso I")
    elif T < t_norma:
        item(sec, "Período de retorno", "VERIFICAR", f"Período de retorno de {fmt(T, 0)} anos, menor que o mínimo de "
             f"{t_norma} anos para {estrutura}s.", f"{LEI}, art. 15, inciso I")
    else:
        item(sec, "Período de retorno", "OK", f"Período de retorno de {fmt(T, 0)} anos (mínimo {t_norma}).",
             f"{LEI}, art. 15, inciso I")
    C = num(par.get("C"))
    if estrutura == "galeria":
        if C is None:
            item(sec, "Coeficiente de escoamento", "ALERTA", "Coeficiente de escoamento (C) não encontrado nos "
                 f"documentos analisados; a conferência usa C = {fmt(c_norma)}.", f"{LEI}, art. 15, inciso II")
        elif C + 1e-9 < c_norma:
            item(sec, "Coeficiente de escoamento", "VERIFICAR", f"Coeficiente de escoamento (C) de {fmt(C)}, menor que "
                 f"{fmt(c_norma)} ({'Macrozona Construída' if macro else 'novos projetos urbanísticos'}).",
                 f"{LEI}, art. 15, inciso II")
        else:
            item(sec, "Coeficiente de escoamento", "OK", f"Coeficiente de escoamento {fmt(C)} (norma: {fmt(c_norma)}).",
                 f"{LEI}, art. 15, inciso II")
        if not macro and C is not None and abs(C - C_NOVO) < 1e-9:
            item(sec, "Coeficiente de escoamento", "ALERTA", "Confirme que o empreendimento não está na Macrozona "
                 "Construída (lá o coeficiente de escoamento é 0,70).", f"{LEI}, art. 15, inciso II")
    tc0 = num(par.get("tc_inicial"))
    if estrutura == "galeria":
        if tc0 is None:
            item(sec, "tc inicial", "ALERTA", "Tempo de concentração inicial (tc: tempo até a água chegar à primeira "
                 "captação) não encontrado nos documentos analisados; a conferência usa 10 min.",
                 f"{DIR}, item 4.9, inciso VI")
        elif tc0 < CRIT["tc0_min"]:
            item(sec, "tc inicial", "VERIFICAR", f"Tempo de concentração inicial de {fmt(tc0, 1)} min, abaixo do mínimo "
                 "de 5 min; a conferência usa 5 min.", f"{DIR}, item 4.9, inciso VI")
        elif tc0 > CRIT["tc0_max"]:
            item(sec, "tc inicial", "ALERTA", f"Tempo de concentração inicial de {fmt(tc0, 1)} min, acima de 10 min. "
                 "A norma admite tempo maior na entrada da galeria quando ele vem do percurso na sarjeta até a primeira "
                 "boca de lobo: confira o percurso na sarjeta. A conferência usa o valor do projeto.",
                 f"{DIR}, item 4.9, inciso VI")
    idf = par.get("idf") or {}
    for k, v in IDF_GOIANIA.items():
        d = num(idf.get(k))
        if d is not None and abs(d - v) / v > 0.001:
            item(sec, f"Equação de chuva, parâmetro {k}", "VERIFICAR", f"Parâmetro {k} da equação de chuva (curva IDF) "
                 f"igual a {fmt(d, 4)}; o de Goiânia é {fmt(v, 4)}.", f"{DIR}, item 4.9.2.2; {LEI}, art. 15, inciso IV")
    eq = num(par.get("equacao"))
    if eq and T and int(eq) != equacao_norma(T):
        item(sec, "Equação de chuva", "VERIFICAR", f"Equação {int(eq)} da chuva usada com T = {fmt(T, 0)} anos; para "
             f"esse período de retorno vale a Equação {equacao_norma(T)}.", f"{LEI}, art. 15, inciso IV")
    return {"T": max(T or 0, t_norma) if T else t_norma, "C": c_norma if C is None else max(C, c_norma),
            "tc0": 10.0 if tc0 is None else max(tc0, CRIT["tc0_min"]),
            "T_proj": T or t_norma, "C_proj": C if C is not None else c_norma, "tc0_proj": tc0 or 10.0,
            "idf_proj": {k: num(idf.get(k)) for k in IDF_GOIANIA if num(idf.get(k)) is not None},
            "eq_proj": int(eq) if eq else None}


# ------------------------------------------------------------------ rede de galerias
def ordenar_trechos(trechos):
    """Ordem de cálculo de montante para jusante (o trecho vem depois de todos os que chegam ao seu PV de montante)."""
    chegam = {}
    for k, t in enumerate(trechos):
        chegam.setdefault(t["pv_jus"], []).append(k)
    feitos, ordem, visitando = set(), [], set()

    def visitar(k):
        if k in feitos:
            return
        if k in visitando:
            raise ValueError(f"a rede tem um ciclo no PV {trechos[k]['pv_mont']}")
        visitando.add(k)
        for a in chegam.get(trechos[k]["pv_mont"], []):
            visitar(a)
        visitando.discard(k)
        feitos.add(k)
        ordem.append(k)

    for k in range(len(trechos)):
        visitar(k)
    return ordem, chegam


# trecho que chega a estrutura de lançamento, caixa, escada ou galeria existente, fora do leito da via
LANCAMENTO = ("E.L", "LANÇ", "LANC", "DISSIP", "ESCADA", "CAIXA", "POÇO", "E.E", "EXIS")


# 2026-11-12.1: quem chega ao reservatório ou sai dele (RES, RESERVATÓRIO, BACIA, V01, V02…) também está fora da via
RESERVATORIO = re.compile(r"(?:R(?:EDE)?\s?\d+\s?[-_ ]\s?)?(RES|RESERVAT.*|BACIA\b.*|V\.?\s?0?\d{1,2})\.?", re.I)   # "R2-RES" também


# nomes de destino usados nos projetos: "R2-EL", "PV EL", "PVEL", "EL1" (estrutura de lançamento), "PVBacia2"
DESTINO_NOME = re.compile(r"(?:(?<![A-Z])|(?<=PV))E\.?L\.?\d*(?![A-Z])|BACIA")


def fora_da_via(r):
    """Trecho de lançamento ou fora do pavimento: "fora_da_via": true no JSON, ou o nome dos PVs, a descrição ou a
    fonte falam de lançamento, dissipador, escada, caixa, poço (que não seja poço de visita) ou rede existente, ou
    uma das pontas é o reservatório ou a saída dele."""
    if isinstance(r.get("fora_da_via"), bool):
        return r["fora_da_via"]
    if any(RESERVATORIO.fullmatch(str(r.get(k) or "").strip()) for k in ("pv_mont", "pv_jus")):
        return True
    txt = " ".join(str(r.get(k) or "") for k in ("pv_mont", "pv_jus", "descricao")).upper()
    txt = re.sub(r"PO[ÇC]OS? DE VISITA", "", txt)
    fonte = str(r.get("fonte") or "").upper()      # na fonte, só palavras de lançamento: "caixa"/"poço" lá é ambíguo
    # a fonte costuma nomear o trecho ("Rede Saída Bacia 1, PV 1 - PV 2 Lançamento"): decisão do revisor, 15ª rodada
    return any(p in txt for p in LANCAMENTO) or any(p in fonte for p in LANCAMENTO[:5])


def _no(nome):
    """'PV3' → 'no poço de visita PV3' (a sigla por extenso); caixa, poço ou estrutura: 'em CAIXA 1'."""
    return f"no poço de visita {nome}" if re.match(r"(?i)pv(\b|\d)", nome) else f"em {nome}"


def n_retrocalculado(dn, I, q, linhas, hd=None, v=None):
    """n de Manning que reproduz a vazão declarada com a lâmina h/D (ou, sem ela, a velocidade) declarada."""
    if hd is not None and 0 < hd < 1:
        return linhas * area_rel(hd) * dn * dn * (raio_rel(hd) * dn) ** (2 / 3) * I ** 0.5 / q
    if v:
        lo, hi = 0.005, 0.05                    # a velocidade cai quando n sobe
        for _ in range(60):
            n = (lo + hi) / 2
            qp = q_plena(dn, n, I, linhas)
            if velocidade(dn, n, I, lamina_de(q / qp) or Y_QMAX) > v:
                lo = n
            else:
                hi = n
        return (lo + hi) / 2
    return None


def conferir_rede(conf, ent):
    sec = conf.secao("rede", "Rede de galerias (Método Racional e Manning)")
    par = conferir_parametros(sec, ent.get("parametros") or {}, "galeria")
    brutos = ent.get("rede") or []
    trechos = []
    for k, t in enumerate(brutos):
        r = {"pv_mont": str(t.get("pv_mont", "")).strip(), "pv_jus": str(t.get("pv_jus", "")).strip(),
             "L": num(t.get("extensao")), "ct_m": num(t.get("cota_terreno_mont")), "ct_j": num(t.get("cota_terreno_jus")),
             "cf_m": num(t.get("cota_fundo_mont")), "cf_j": num(t.get("cota_fundo_jus")),
             "mat": str(t.get("material") or "CONCRETO").upper().strip(), "dn": None,
             "linhas": int(num(t.get("linhas"), 1) or 1), "A": num(t.get("area_ha")),
             "c": num(t.get("c")), "n_proj": num(t.get("n")), "q_proj": vazao_ls(t.get("q_proj_ls")),
             "v_proj": num(t.get("v_proj")), "hd_proj": None, "i_proj": None,
             "tc_proj": num(t.get("tc_proj")), "A_acum": num(t.get("area_acum_ha")), "fonte": t.get("fonte", ""),
             "descricao": t.get("descricao", ""), "fora_da_via": t.get("fora_da_via"),
             "classe": t.get("classe_tubo") or (ent.get("parametros") or {}).get("classe_tubo") or ""}
        # unidade escrita no campo vale mais que o limiar (sem unidade: DN > 5 = mm; h/D > 1,5 = %)
        dn, un = num_unidade(t.get("dn"))
        r["dn"] = dn / 1000 if un == "mm" else dn / 100 if un == "cm" else dn / 1000 if un == "" and dn and dn > 5 else dn
        hd, un = num_unidade(t.get("hd_proj"))
        r["hd_proj"] = hd / 100 if hd is not None and (un == "%" or (un == "" and hd > 1.5)) else hd
        # declividade da rede: sempre em % (conferir-calculos.md); só "m/m" escrito no campo fica como está
        bruto = t.get("declividade")
        if isinstance(bruto, str) and "m/m" in bruto.lower():
            r["i_proj"] = num(bruto.lower().replace("m/m", ""))
        else:
            i = num(bruto)
            r["i_proj"] = i / 100 if i is not None else None
        r["ref"] = f"{r['pv_mont']}→{r['pv_jus']}"
        trechos.append(r)
    if not trechos:
        return sec
    try:
        ordem, chegam = ordenar_trechos(trechos)
    except ValueError as e:
        item(sec, "rede", "VERIFICAR", f"Não foi possível ordenar a rede de montante para jusante: {e}.")
        return sec
    n_retro, n_fora = [], []
    saem = {}
    for t in trechos:
        saem.setdefault(t["pv_mont"], []).append(t["ref"])
    for pv, refs in saem.items():
        if len(refs) > 1 and chegam.get(pv):
            item(sec, pv, "ALERTA", f"A rede se divide {_no(pv)} em {len(refs)} trechos ({', '.join(refs)}): a conferência "
                 "atribui toda a área de montante a cada um (a favor da segurança) e não a soma duas vezes onde os "
                 "ramais voltam a se unir. Confira a divisão da vazão adotada no projeto.")
    for k in ordem:
        t = trechos[k]
        ref, fo = t["ref"], t["fonte"]
        afl = [trechos[a] for a in chegam.get(t["pv_mont"], [])]
        up = set().union(*(a["up"] for a in afl))   # trechos de montante, cada um uma vez (ramais que voltam a se unir)
        afluentes_sem_vazao = [a["ref"] for a in afl if a["Q"] is None]
        sem_vazao = t["A"] is None and t["A_acum"] is None and t["q_proj"] is None and not afl
        t["A"] = t["A"] or 0.0
        a_up = sum(trechos[j]["A"] for j in up)
        if not t["A"] and t["A_acum"]:              # o projeto só trouxe a área acumulada
            t["A"] = max(0.0, t["A_acum"] - a_up)
        c_norma = max(t["c"] or par["C"], par["C"])
        c_proj = t["c"] if t["c"] is not None else par["C_proj"]
        t["ca"], t["ca_p"], t["up"] = t["A"] * c_norma, t["A"] * c_proj, up | {k}
        t["sca"] = sum(trechos[j]["ca"] for j in t["up"])
        t["sca_p"] = sum(trechos[j]["ca_p"] for j in t["up"])
        t["sA"] = t["A"] + a_up
        # cabeceira: vale o tc declarado no próprio trecho (percurso na sarjeta), se vier
        tc_cab = t["tc_proj"] if t["tc_proj"] and t["tc_proj"] >= CRIT["tc0_min"] else par["tc0"]
        t["tc"] = max([a["tc_j"] for a in afl], default=tc_cab)
        t["tc_p"] = max([a["tc_j_p"] for a in afl], default=t["tc_proj"] or par["tc0_proj"])
        t["i"] = intensidade(par["T"], t["tc"])
        t["Q"] = t["i"] * t["sca"] / 0.36 / 1000            # m³/s pela norma
        i_p = intensidade(par["T_proj"], t["tc_p"], par["idf_proj"], par["eq_proj"])
        t["Q_p"] = i_p * t["sca_p"] / 0.36 / 1000            # m³/s com os parâmetros do próprio projeto
        t["qe"] = {j: q for a in afl for j, q in a["qe"].items()}   # vazão externa por origem, sem repetir
        t["q_ext"] = sum(t["qe"].values())          # vazão externa (reservatório) que chega de montante
        if not afluentes_sem_vazao and not t["sA"] and not t["qe"] and t["q_proj"] is not None:  # 2026-11-22.4: só origina vazão sem afluência externa
            t["Q"] = t["Q_p"] = t["q_ext"] = t["q_proj"] / 1000
            t["qe"] = {k: t["q_ext"]}
            t["sem_area"] = True
            item(sec, ref, "ALERTA", f"Trecho sem área de contribuição na rede (saída de reservatório ou vazão externa): "
                 f"conferido com a vazão declarada de {fmt(t['q_proj'], 1)} L/s, que não vem do Método Racional.",
                 fonte=fo)
        else:
            t["Q"] += t["q_ext"]
            t["Q_p"] += t["q_ext"]
        if sem_vazao or afluentes_sem_vazao:
            t["Q"] = t["Q_p"] = None
            detalhe = (": " + "; ".join(f"falta a vazão do afluente {a}" for a in afluentes_sem_vazao)
                       if afluentes_sem_vazao else "")
            item(sec, ref, "ALERTA", f"Falta base para calcular a vazão do trecho{detalhe}.",
                 fonte=fo)
        passagem = not t["sA"] and bool(t["qe"]) and not t.get("sem_area")
        if passagem and t["Q_p"] is not None and t["q_proj"] is not None and diverge(t["q_proj"], t["Q_p"] * 1000):
            item(sec, ref, "VERIFICAR", f"Vazão declarada de {fmt(t['q_proj'], 1)} L/s não confere com a "
                 f"continuidade das vazões externas ({fmt(t['Q_p'] * 1000, 1)} L/s; diferença de "
                 f"{fmt(abs(t['q_proj'] - t['Q_p'] * 1000), 1)} L/s).", fonte=fo)
        L, dn = t["L"], t["dn"]
        pm, pj = (t[ct] - t[cf] if t[ct] is not None and t[cf] is not None else None
                  for ct, cf in (("ct_m", "cf_m"), ("ct_j", "cf_j")))
        if dn and pm is None and pj is None and t["cf_m"] is not None and t["cf_j"] is not None:
            item(sec, ref, "ALERTA", "Recobrimento não verificado nas duas pontas: faltam as cotas de terreno.", fonte=fo)
        if dn and (pm is not None or pj is not None):
            completo = pm is not None and pj is not None
            if not completo:
                ponta = "montante" if pm is None else "jusante"
                item(sec, ref, "ALERTA", f"Recobrimento não verificado na ponta de {ponta}: falta cota de terreno "
                     "ou de fundo. A tabela informa o recobrimento da ponta conhecida.", fonte=fo)
            # Sem evidência de trecho fora da via, a estimativa considera a roda rodoviária.
            fora = fora_da_via(t)
            t["prof"] = (pm, pj)
            if completo and "CONCRETO" in t["mat"]:              # 2026-11-12.2: classe do tubo (tabela da SEINFRA e NBR 8890)
                import sei_tubos
                ct_ = t["tubo"] = sei_tubos.conferir(dn, pm, pj, not fora, t["classe"])
                R = sei_tubos.rotulo
                if (ct_["resistencia"] is not None and ct_["seinfra"]
                        and sei_tubos.ordem(ct_["declarada"]) < sei_tubos.ordem(ct_["seinfra"])):
                    item(sec, ref, "INTERNO", f"Classe do tubo: o projeto indica {R(ct_['declarada'])} e a tabela da "
                         f"SEINFRA pede {R(ct_['seinfra'])} para {fmt(dn * 1000, 0)} mm com {fmt(max(pm, pj))} m de "
                         "profundidade.", TAB_TUBOS, "regra_interna", fonte=fo)
                if ct_["resistencia"] is not None and ct_["carga"] > ct_["resistencia"] * sei_tubos.MARGEM + 1e-6:
                    item(sec, ref, "ALERTA", f"Classe do tubo: o projeto indica {R(ct_['declarada'])}, que resiste a "
                         f"{fmt(ct_['resistencia'], 1)} kN/m sem fissura, e a carga estimada no tubo é de "
                         f"{fmt(ct_['carga'], 1)} kN/m, o que pede {R(ct_['nbr']) or 'mais que PA-4'}. Estimativa por "
                         f"Marston–Spangler com {sei_tubos.TEXTO_PREMISSAS}.", NBR_TUBOS, "bibliografia", fonte=fo)
                if ct_["declarada"] and ct_["resistencia"] is None:
                    item(sec, ref, "ALERTA", f"Classe declarada: {ct_['declarada']}. A tabela da SEINFRA e a "
                         "comparação de resistência desta rotina abrangem classes PA de concreto armado. "
                         "A classe declarada ficou sem verificação específica, inclusive para tubos de concreto simples.",
                         fonte=fo)
            import sei_tubos
            tubo = dn + sei_tubos.parede(dn)   # do fundo interno à geratriz externa: D + uma parede (NBR 8890, Tabela A.1)
            parede = f"tubo de {fmt(dn * 1000, 0)} mm e a parede, estimada em {fmt(tubo * 1000 - dn * 1000, 0)} mm"
            final = not any(x["pv_mont"] == t["pv_jus"] for x in trechos)
            pj_real = pj
            rec_j = None
            # destino identificado (lançamento, reservatório, bacia…); PV comum mais raso segue a regra geral
            destino_lancamento = (fora_da_via({"pv_jus": t["pv_jus"]})
                                  or bool(DESTINO_NOME.search(str(t["pv_jus"]).upper())))
            if final and destino_lancamento and pj is not None and (pm is None or pj <= pm):
                rec_j = pj - tubo
                if rec_j + 1e-6 < CRIT["recobrimento"]:
                    sob_via = t.get("fora_da_via") is False      # o projeto diz que o trecho fica sob a via
                    item(sec, ref, "VERIFICAR" if sob_via else "ALERTA",
                         f"Recobrimento estimado de {fmt(rec_j)} m na chegada ao lançamento ({t['pv_jus']}) (terreno {fmt(t['ct_j'], 2)}, fundo "
                         f"{fmt(t['cf_j'], 2)}: profundidade de {fmt(pj)} m, menos o {parede}), abaixo de 1,00 m. "
                         + ("O trecho fica sob a via: o mínimo de 1,00 m sobre o pavimento vale até o fim." if sob_via
                            else "Exigido 1,00 m sob o pavimento; se a ponta já estiver fora da via, confira a estrutura "
                            "de lançamento e a proteção do tubo."), f"{DIR}, itens 4.7 e 4.9, inciso V", fonte=fo)
                if pm is not None:
                    pj = pm
            mont = pm is not None and (pj is None or pm <= pj)
            pv, ct, cf, prof = (t["pv_mont"], t["ct_m"], t["cf_m"], pm) if mont else (t["pv_jus"], t["ct_j"], t["cf_j"], pj)
            rec = prof - tubo
            t["rec" if completo else "rec_parcial"] = rec if rec_j is None else min(rec, rec_j)
            cotas = f"{_no(pv)} (terreno {fmt(ct, 2)}, fundo {fmt(cf, 2)}: profundidade de {fmt(prof)} m)"
            if prof < 0:
                item(sec, ref, "VERIFICAR", f"Cota de fundo acima da cota do terreno {cotas}.", "conta das cotas",
                     "bibliografia", fonte=fo)
            elif rec + 1e-6 < CRIT["recobrimento"] and not (rec_j is not None and (not completo or pj_real == pm)):
                txt = f"Recobrimento estimado de {fmt(rec)} m {cotas}, descontados o {parede}."
                prof_outra = pj if mont else pm
                outro = prof_outra - tubo if completo else None           # 2026-11-12.1: em que extensão falta recobrimento
                if outro is not None and outro + 1e-6 >= CRIT["recobrimento"] and outro > rec and L and L > 0:
                    txt += (f" Só {fmt(L * (CRIT['recobrimento'] - rec) / (outro - rec), 1)} m do trecho, junto a {pv}, "
                            "ficam abaixo de 1,00 m.")
                if fora:
                    item(sec, ref, "ALERTA", txt + " O trecho chega a reservatório, estrutura de lançamento, caixa ou "
                         "rede existente, ou fica fora da via: o mínimo de 1,00 m é medido sobre o pavimento. Confira a "
                         "proteção do tubo ou a classe de resistência adotada.", f"{DIR}, item 4.9, inciso V", fonte=fo)
                elif t["fora_da_via"] is not False and rec + 0.02 + 1e-6 >= CRIT["recobrimento"]:
                    item(sec, ref, "ALERTA", txt + " Diferença de até 2 cm, dentro da incerteza da parede estimada. "
                         "Exigido 1,00 m sobre o pavimento; confirme se o trecho fica sob a via.",
                         f"{DIR}, item 4.9, inciso V", fonte=fo)
                else:
                    item(sec, ref, "VERIFICAR", txt + " Exigido 1,00 m sobre o pavimento; confirme se o trecho fica sob "
                         "a via: fora dela (fim de rede, chegada a reservatório, lançamento, área verde ou de "
                         "preservação) é só aviso sobre a proteção do tubo.", f"{DIR}, item 4.9, inciso V", fonte=fo)
            maior_prof = max(x for x in (pm, pj) if x is not None)
            if maior_prof > CRIT["prof_max"]:
                item(sec, ref, "ALERTA", f"Profundidade de {fmt(maior_prof)} m, acima de 5,0 m (alcance médio das "
                     "escavadeiras convencionais).", f"{DIR}, item 4.9.5, inciso IV", fonte=fo)
        dados_ok = all(t[x] is not None for x in ("L", "cf_m", "cf_j", "dn"))
        if not dados_ok:
            item(sec, ref, "ALERTA", "Extensão, cotas de fundo ou diâmetro do trecho não encontrados nos documentos "
                 "analisados: trecho não verificado.", fonte=fo)
            t.update({"I": None, "Qp": None, "hd": None, "V": None, "tc_j": t["tc"], "tc_j_p": t["tc_p"]})
            continue
        I = (t["cf_m"] - t["cf_j"]) / L if L else 0
        t["I"] = I
        nmin, nmax = N_MANNING.get(t["mat"], N_MANNING["CONCRETO"])
        faixa = f"{fmt(nmin, 3)}" + (f" a {fmt(nmax, 3)}" if nmax != nmin else "")
        n = t["n_proj"] if t["n_proj"] else nmin
        if t["n_proj"] and t["n_proj"] + 1e-9 < nmin:
            item(sec, ref, "VERIFICAR", f"Coeficiente de rugosidade n de Manning de {fmt(t['n_proj'], 3)}, menor que o "
                 f"de {t['mat'].lower()} ({faixa}); a conferência usa {fmt(nmin, 3)}.", f"{DIR}, item 4.9, inciso IV",
                 fonte=fo)
            n = nmin
        if dn + 1e-9 < CRIT["dn_min"]:
            item(sec, ref, "VERIFICAR", f"Diâmetro de {fmt(dn * 1000, 0)} mm, menor que o mínimo de 400 mm dos ramais "
                 "(a rede não deve ser menor que eles).", f"{DIR}, item 4.4.2", fonte=fo)
        if L > CRIT["dist_pv"]:
            item(sec, ref, "VERIFICAR", f"Extensão de {fmt(L, 1)} m entre poços de visita, acima do máximo de 150 m.",
                 f"{DIR}, item 4.5.4", fonte=fo)
        if I <= 0:
            t["n"] = n
            item(sec, ref, "VERIFICAR", f"Declividade nula ou negativa: cota de fundo {fmt(t['cf_m'], 3)} "
                 f"{_no(t['pv_mont'])} e {fmt(t['cf_j'], 3)} {_no(t['pv_jus'])}.",
                 "Manning (escoamento por gravidade)", "bibliografia", fonte=fo)
            t.update({"Qp": 0, "hd": None, "V": None if afluentes_sem_vazao else 0,
                      "tc_j": t["tc"], "tc_j_p": t["tc_p"]})
            continue
        nr = False
        if not t["n_proj"] and t["q_proj"] and (t["hd_proj"] is not None or t["v_proj"]):
            n_r = n_retrocalculado(dn, I, t["q_proj"] / 1000, t["linhas"], t["hd_proj"], t["v_proj"])
            if n_r and nmin * 0.97 <= n_r <= nmax * 1.03:
                n = min(max(n_r, nmin), nmax)
                nr = True
                n_retro.append(f"{ref} {fmt(n_r, 4)}")
            elif n_r:
                n_fora.append(f"{ref} {fmt(n_r, 4)} ({t['mat'].lower()}: {faixa})")
        t["n"] = n
        if t["i_proj"] is not None and abs(t["i_proj"] - I) > 0.0005 + 0.02 * I:
            item(sec, ref, "VERIFICAR", f"Declividade declarada de {fmt(t['i_proj'] * 100, 2)}%; pelas cotas de fundo "
                 f"({fmt(t['cf_m'], 3)} e {fmt(t['cf_j'], 3)}) e a extensão de {fmt(L, 2)} m, {fmt(I * 100, 2)}%.",
                 "conta: i = (cota de fundo de montante − cota de fundo de jusante) / extensão", "bibliografia",
                 fonte=fo)
        Qp = q_plena(dn, n, I, t["linhas"])
        t["Qp"] = Qp
        y = None
        t["tc_j"], t["tc_j_p"] = t["tc"], t["tc_p"]
        if t["Q"] is not None:
            qq = t["Q"] / Qp if Qp else 99
            y = lamina_de(qq)
            t["hd"] = y
            conta = (f"conta feita com Q = {fmt(t['Q'] * 1000, 1)} L/s, tc = {fmt(t['tc'], 1)} min, n = {fmt(n, 4 if nr else 3)} "
                     f"e declividade de {fmt(I * 100, 2)}% pelas cotas de fundo")
            if y is None:
                V = velocidade(dn, n, I, 1.0)
                item(sec, ref, "VERIFICAR", f"Galeria em sobrecarga: a vazão de {fmt(t['Q'] * 1000, 0)} L/s passa da "
                     f"capacidade máxima do tubo de {fmt(dn * 1000, 0)} mm ({fmt(Qp * QQ_MAX * 1000, 0)} L/s); {conta}.",
                     f"{DIR}, item 4.9.5, incisos II e III", fonte=fo)
            else:
                V = velocidade(dn, n, I, y)
                if y > CRIT["hd_max"] + 1e-6:
                    item(sec, ref, "VERIFICAR", f"Lâmina de água de {fmt(y * 100, 0)}% do diâmetro (h/D), acima do limite de "
                         f"82%; {conta}. Valor maior só com justificativa aprovada.", f"{DIR}, item 4.9.5, inciso III",
                         fonte=fo)
            t["V"] = V
            vmax = CRIT["v_max_pvc"] if t["mat"] in ("PVC", "PEAD") else CRIT["v_max_concreto"]
            if V < CRIT["v_min"] and t["Q"] > 0:
                item(sec, ref, "VERIFICAR", f"Velocidade de {fmt(V)} m/s, abaixo do mínimo de 0,75 m/s; {conta}. Valor fora "
                     "da faixa só com estudo específico justificado.", f"{DIR}, item 4.9, inciso III", fonte=fo)
            if V > vmax:
                item(sec, ref, "VERIFICAR", f"Velocidade de {fmt(V)} m/s, acima do máximo de {fmt(vmax, 1)} m/s para "
                     f"{t['mat'].lower()}; {conta}. Valor fora da faixa só com estudo específico justificado.",
                     f"{DIR}, item 4.9, inciso III", fonte=fo)
            t["tc_j"] = t["tc"] + (L / V / 60 if V > 0 else 0)
            Vp_ = velocidade(dn, n, I, lamina_de(min(t["Q_p"] / Qp, QQ_MAX))) if Qp else 0
            t["tc_j_p"] = t["tc_p"] + (L / Vp_ / 60 if Vp_ > 0 else 0)
        for a in afl:
            if a.get("cf_j") is None or t["cf_m"] is None:
                continue
            if a["cf_j"] < t["cf_m"] - 0.005:
                item(sec, ref, "VERIFICAR", f"O fundo de chegada do afluente {a['ref']} ({fmt(a['cf_j'], 3)}) fica abaixo "
                     f"do fundo de saída ({fmt(t['cf_m'], 3)}) {_no(t['pv_mont'])}.", "conta das cotas no PV",
                     "bibliografia", fonte=fo)
            if a.get("dn") and a["cf_j"] + a["dn"] < t["cf_m"] + dn - 0.005:
                item(sec, ref, "ALERTA", f"A geratriz superior do afluente {a['ref']} "
                     f"({fmt(a['cf_j'] + a['dn'], 3)}) fica abaixo da geratriz superior do trecho de saída "
                     f"({fmt(t['cf_m'] + dn, 3)}) {_no(t['pv_mont'])}: o afluente pode trabalhar afogado.",
                     "Tucci (org.), Drenagem Urbana, ABRH, 1995: concordância pela geratriz superior", "bibliografia",
                     fonte=fo)
            if a.get("dn") and dn + 1e-9 < a["dn"]:
                item(sec, ref, "VERIFICAR", f"Diâmetro de saída ({fmt(dn * 1000, 0)} mm) menor que o do afluente {a['ref']} "
                     f"({fmt(a['dn'] * 1000, 0)} mm).", "Tucci (org.), Drenagem Urbana, ABRH, 1995: diâmetros não "
                     "diminuem para jusante", "bibliografia", fonte=fo)
            degrau = a["cf_j"] - t["cf_m"]
            if degrau > CRIT["degrau_pv"]:
                item(sec, ref, "ALERTA", f"Degrau de {fmt(degrau)} m {_no(t['pv_mont'])}, acima de 2,0 m, salvo "
                     "situações específicas de projeto.", f"{DIR}, item 4.5.2", fonte=fo)
        if t["q_proj"] is not None and t["Q_p"] is not None:
            qd = t["q_proj"] / 1000
            if not passagem and diverge(qd, t["Q_p"]):
                q_afl = [a["q_proj"] for a in afl]
                q_loc = i_p * t["A"] * c_proj / 0.36 / 1000
                soma = sum(q_afl) / 1000 + q_loc if afl and None not in q_afl else None
                acum = (f"com a área acumulada de {fmt(t['sA'], 4)} ha e tc = {fmt(t['tc_p'], 1)} min "
                        f"({fmt(t['Q_p'] * 1000, 1)} L/s"
                        + (f", já somada a vazão externa de {fmt(t['q_ext'] * 1000, 1)} L/s que chega de montante"
                           if t["q_ext"] and not t.get("sem_area") else "") + ")")
                if soma and abs(qd - soma) <= 0.02 * soma and qd >= t["Q_p"]:
                    item(sec, ref, "ALERTA", f"Vazão declarada de {fmt(t['q_proj'], 1)} L/s obtida pela soma das vazões "
                         f"parciais ({' + '.join(fmt(q, 1) for q in q_afl)} L/s dos afluentes + {fmt(q_loc * 1000, 1)} "
                         f"L/s da área própria), acima da calculada {acum}: a favor da segurança.",
                         "Método Racional: Q = C·i·A / 0,36 (L/s, mm/h, ha)", "bibliografia", fonte=fo)
                else:
                    extra = "" if not diverge(t["Q_p"], t["Q"]) else f"; pelos parâmetros da norma, {fmt(t['Q'] * 1000, 1)} L/s"
                    item(sec, ref, "VERIFICAR", f"Vazão declarada de {fmt(t['q_proj'], 1)} L/s não confere com a conta "
                         f"pelos parâmetros do próprio projeto {acum}{extra}: erro de cálculo ou de área acumulada.",
                         "Método Racional: Q = C·i·A / 0,36 (L/s, mm/h, ha)", "bibliografia", fonte=fo)
            if qd + 1e-9 < t["Q"] * (1 - CRIT["tol"]) and diverge(t["Q_p"], t["Q"]):   # só quando os parâmetros diferem
                item(sec, ref, "VERIFICAR", f"Vazão declarada de {fmt(t['q_proj'], 1)} L/s, menor que a vazão pelos "
                     f"parâmetros da norma ({fmt(t['Q'] * 1000, 1)} L/s, com T = {fmt(par['T'], 0)} anos, "
                     f"C = {fmt(c_norma)} e tc = {fmt(t['tc'], 1)} min).", f"{LEI}, art. 15; {DIR}, item 4.9.2",
                     fonte=fo)
        if t["v_proj"] is not None and t.get("V") and diverge(t["v_proj"], velocidade(dn, n, I, lamina_de(
                min(t["Q_p"] / Qp, QQ_MAX)))):
            item(sec, ref, "ALERTA", f"Velocidade declarada de {fmt(t['v_proj'])} m/s difere da calculada para a vazão "
                 f"do projeto ({fmt(velocidade(dn, n, I, lamina_de(min(t['Q_p'] / Qp, QQ_MAX))))} m/s, com "
                 f"n = {fmt(n, 3)}); confira se o projeto informou a velocidade à seção plena.",
                 f"{DIR}, item 4.9.5, inciso V", fonte=fo)
        if t["hd_proj"] is not None and y is not None and Qp:
            y_p = lamina_de(t["Q_p"] / Qp)
            if y_p is not None and abs(t["hd_proj"] - y_p) > 0.05:
                item(sec, ref, "VERIFICAR", f"Lâmina declarada de {fmt(t['hd_proj'] * 100, 0)}% do diâmetro (h/D) não "
                     f"confere com a vazão do projeto ({fmt(t['Q_p'] * 1000, 1)} L/s dá {fmt(y_p * 100, 0)}%, com "
                     f"n = {fmt(n, 3)}).", "Manning, seção circular parcialmente cheia", "bibliografia", fonte=fo)
    if n_retro:
        item(sec, "Rugosidade (n)", "ALERTA", "O projeto não declara o coeficiente de rugosidade n de Manning; a "
             "conferência adotou o n retrocalculado pela vazão e pela lâmina (ou velocidade) declaradas, dentro da "
             "faixa do material: " + "; ".join(n_retro) + ".", f"{DIR}, item 4.9, inciso IV")
    if n_fora:
        item(sec, "Rugosidade (n)", "ALERTA", "O projeto não declara o coeficiente de rugosidade n de Manning, e o n "
             "retrocalculado pela vazão e pela lâmina (ou velocidade) declaradas fica fora da faixa do material: "
             + "; ".join(n_fora) + ". A conferência usou o menor n da faixa.", f"{DIR}, item 4.9, inciso IV")
    com_classe = [t for t in trechos if t.get("tubo")]
    if com_classe and not any(t["classe"] for t in trechos if "CONCRETO" in t["mat"]):   # 2026-11-12.2: projeto sem a classe
        import sei_tubos
        R = sei_tubos.rotulo

        def contagem(chave):
            por = {}
            for t in com_classe:
                por.setdefault(R(t["tubo"][chave]) or "fora", []).append(t["ref"])
            return por
        cs, cn = contagem("seinfra"), contagem("nbr")
        resumo = lambda por, fora: "; ".join([f"{c} em {plural_trechos(len(por[c]))}" for c in sorted(por) if c != "fora"]
                                             + ([f"{fora} em {plural_trechos(len(por['fora']))}"] if por.get("fora") else []))
        lista = lambda xs: ", ".join(xs[:12]) + (" e outros" if len(xs) > 12 else "")
        mais = [f"{t['ref']} ({R(t['tubo']['seinfra'])})" for t in com_classe if sei_tubos.ordem(t["tubo"]["seinfra"]) >= 2]
        acima = [f"{t['ref']} (conta {R(t['tubo']['nbr']) or 'mais que PA-4'}, tabela {R(t['tubo']['seinfra'])})"
                 for t in com_classe if t["tubo"]["seinfra"]
                 and (sei_tubos.ordem(t["tubo"]["nbr"]) or 5) > sei_tubos.ordem(t["tubo"]["seinfra"])]
        item(sec, "Classe dos tubos", "INTERNO", "O projeto não informa a classe dos tubos de concreto. Pela tabela da "
             f"SEINFRA: {resumo(cs, 'fora da tabela')}."
             + (f" Pedem PA-2 ou mais pela tabela: {lista(mais)}." if mais else "")
             + f" Pela conta com a NBR 8890: {resumo(cn, 'mais que PA-4')}."
             + (f" A conta pede classe acima da tabela em: {lista(acima)}." if acima else "")
             + f" A conta é uma estimativa por Marston–Spangler com {sei_tubos.TEXTO_PREMISSAS}; fora de via, sem a "
             "roda.", TAB_TUBOS, "regra_interna")
    for t in (trechos[k] for k in ordem):
        sec["tabela"].append({
            "Trecho": t["ref"], "Extensão (m)": t["L"], "DN (mm)": t["dn"] and round(t["dn"] * 1000),
            "Material": t["mat"], "n": t.get("n") and round(t["n"], 4), "Declividade (%)": t.get("I") and round(t["I"] * 100, 3),
            "Área local (ha)": t["A"], "Σ Área (ha)": round(t["sA"], 4), "tc montante (min)": round(t["tc"], 2),
            "i (mm/h)": round(t["i"], 2), "Q norma (L/s)": round(t["Q"] * 1000, 1) if t["Q"] is not None else None,
            "Q parâmetros do projeto (L/s)": round(t["Q_p"] * 1000, 1) if t["Q_p"] is not None else None,
            "Q declarada (L/s)": t["q_proj"],
            "Q plena (L/s)": t.get("Qp") and round(t["Qp"] * 1000, 1),
            "h/D (%)": "SOBRECARGA" if t.get("Qp") and t["Q"] is not None and t.get("hd") is None else (t.get("hd") is not None and round(t["hd"] * 100, 1) or None),
            "V (m/s)": t.get("V") and round(t["V"], 2), "V declarada (m/s)": t["v_proj"],
            "Recobrimento (m)": round(t["rec"], 2) if t.get("rec") is not None else None,
            "Recobrimento parcial (m)": round(t["rec_parcial"], 2) if t.get("rec_parcial") is not None else None,
            "Classe do projeto": (t["tubo"]["declarada"] if t.get("tubo") else t["classe"]) or None,
            "Classe (tabela SEINFRA)": t.get("tubo") and (t["tubo"]["seinfra"] or t["tubo"]["obs_seinfra"]) or None,
            "Classe (NBR 8890, estimada)": t.get("tubo") and (t["tubo"]["nbr"] or "mais que PA4") or None,
            "Carga estimada (kN/m)": t.get("tubo") and round(t["tubo"]["carga"], 1) or None,
            "Fonte": t["fonte"]})
    return sec


# ------------------------------------------------------------------ sarjetas e bocas de lobo
def fator_reducao(decl_pct, via):
    """Fator de redução da capacidade da sarjeta (CETESB 1986, Figuras 1 e 2 das Diretrizes 4.9.3 VII).
    Aproximação linear por trechos dos gráficos (a mesma da planilha-modelo da GEREST)."""
    s = decl_pct
    if via == "AVENIDA":
        pontos = [(0.416, 0.5), (0.583, 0.8), (2, 0.8), (4, 0.456), (5, 0.344), (6, 0.264), (7, 0.212), (9, 0.138),
                  (11, 0.094), (14, 0.062)]
    else:
        pontos = [(0.54, 0.5), (0.73, 0.577), (0.73, 0.8), (2.167, 0.8), (6, 0.394), (8, 0.274), (10, 0.2), (14, 0.14)]
    if s < pontos[0][0] or s > pontos[-1][0]:
        return None
    for (x0, y0), (x1, y1) in zip(pontos, pontos[1:]):
        if x0 <= s <= x1:
            return y0 if x1 == x0 else y0 + (s - x0) * (y1 - y0) / (x1 - x0)
    return None


def q_sarjeta(h, decl_long, decl_transv_pct=3.0, n=N_SARJETA):
    """Manning na sarjeta triangular com guia (Diretrizes 4.9.3 VI: Q = 10,288·h^(8/3)·I^0,5/n para 3%)."""
    z = 100 / decl_transv_pct
    A = z * h * h / 2
    P = h * math.sqrt(1 + z * z) + h
    return A / n * (A / P) ** (2 / 3) * decl_long ** 0.5


def conferir_sarjetas(conf, ent):
    sec = conf.secao("sarjetas", "Sarjetas e bocas de lobo")
    par = ent.get("parametros") or {}
    T = max(num(par.get("T"), 2) or 2, TR_NORMA["galeria"])
    C = max(num(par.get("C"), 0) or 0, C_MACROZONA if par.get("macrozona_construida") else C_NOVO)
    for s in ent.get("sarjetas") or []:
        ref = f"Sarjeta {s.get('pv_mont', '')}→{s.get('pv_jus', '')} {s.get('lado', '')}".strip()
        fo = s.get("fonte", "")
        A = num(s.get("area_ha"))
        decl = num(s.get("declividade_pct"))
        via = str(s.get("via") or "RUA").upper()
        if A is None or decl is None:
            item(sec, ref, "ALERTA", "Área de contribuição ou declividade da sarjeta não encontradas nos documentos "
                 "analisados: trecho não verificado.", fonte=fo)
            continue
        if A <= 0 or decl <= 0:
            item(sec, ref, "ALERTA", "Área ou declividade da sarjeta com valor inválido (zero ou negativo): trecho não "
                 "verificado.", fonte=fo)
            continue
        if decl + 1e-9 < 0.5:
            item(sec, ref, "VERIFICAR", f"Declividade longitudinal da sarjeta de {fmt(decl)}%, abaixo do mínimo de 0,5%.",
                 f"{DIR}, item 4.2.3", fonte=fo)
        tc = num(s.get("tc"), 10.0)
        # 2026-12-05.8 (dono): recusa tc inválido antes de calcular a intensidade.
        if tc <= 0:
            item(sec, ref, "ALERTA", "Tempo de concentração da sarjeta inválido (zero ou negativo): trecho não "
                 "verificado.", fonte=fo)
            continue
        Q = C * intensidade(T, tc) * A / 0.36 / 1000
        conta = f"vazão de {fmt(Q * 1000, 1)} L/s com C = {fmt(C)}, T = {fmt(T, 0)} anos e tc = {fmt(tc, 1)} min"
        # a lâmina declarada só serve para o limite de 15 cm; a capacidade admissível é sempre com 15 cm (4.9.3 III)
        hl, un = num_unidade(s.get("lamina"))
        if hl is not None:
            hl = hl / 100 if un == "cm" or (un == "" and hl > 1) else hl / 1000 if un == "mm" else hl   # "13" = cm
            if hl > CRIT["lamina_sarjeta"] + 1e-6:
                item(sec, ref, "VERIFICAR", f"Lâmina de água na sarjeta de {fmt(hl * 100, 0)} cm, acima do limite de "
                     "15 cm junto ao meio-fio.", f"{DIR}, item 4.9.3, inciso III", fonte=fo)
        h = CRIT["lamina_sarjeta"]
        dt = num(s.get("decl_transv_pct"), CRIT["decl_transv"]) or CRIT["decl_transv"]
        qt = q_sarjeta(h, decl / 100, dt)
        F = fator_reducao(decl, "AVENIDA" if via.startswith("AV") else "RUA")   # "Avenida Goiás", "Av. T-63"
        if F is None:
            item(sec, ref, "ALERTA", f"Declividade de {fmt(decl)}% fora da faixa dos gráficos do fator de redução da "
                 "capacidade da sarjeta: capacidade admissível não verificada.",
                 f"{DIR}, item 4.9.3, inciso VII (CETESB, 1986)", fonte=fo)
            qadm = None
        else:
            qadm = qt * F
        # velocidade com a vazão de projeto (lâmina que escoa Q)
        lo, hi = 0.0, 0.5
        for _ in range(50):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if q_sarjeta(m, decl / 100, dt) < Q else (lo, m)
        hq = (lo + hi) / 2
        z = 100 / dt
        V = Q / (z * hq * hq / 2) if hq > 0 else 0
        if V > CRIT["v_max_sarjeta"]:
            item(sec, ref, "VERIFICAR", f"Velocidade na sarjeta de {fmt(V)} m/s, acima do máximo de 3 m/s ({conta}). "
                 "Valor maior só com estudo específico justificado.", f"{DIR}, item 4.9, inciso III", fonte=fo)
        nbl = num(s.get("n_bl"))
        cap = vazao_ls(s.get("cap_bl_ls"))
        nbl_invalido = s.get("n_bl") not in (None, "") and (
            isinstance(s["n_bl"], bool) or nbl is None or not math.isfinite(nbl) or nbl < 0 or not nbl.is_integer())
        cap_invalida = s.get("cap_bl_ls") not in (None, "") and (
            isinstance(s["cap_bl_ls"], bool) or cap is None or not math.isfinite(cap) or cap < 0)
        if nbl_invalido or cap_invalida:
            campo = "quantidade e capacidade" if nbl_invalido and cap_invalida else "quantidade" if nbl_invalido else "capacidade"
            item(sec, ref, "ALERTA", f"Dado inválido de {campo} de bocas de lobo. Escape por captação não verificado.",
                 fonte=fo)
            nbl = None if nbl_invalido else nbl
            cap = None if cap_invalida else cap
        elif qadm is not None and Q > qadm:
            adm = f"capacidade admissível da sarjeta de {fmt(qadm * 1000, 1)} L/s (lâmina de 15 cm, fator {fmt(F, 2)})"
            if nbl is None:
                item(sec, ref, "ALERTA", f"A {conta} passa da {adm}. A quantidade de bocas de lobo do trecho não foi "
                     "encontrada nos documentos analisados: confira se há boca de lobo.",
                     f"{DIR}, item 4.9.4, inciso I", fonte=fo)
            elif not nbl:
                item(sec, ref, "VERIFICAR", f"A {conta} passa da {adm}, e não há boca de lobo no trecho.",
                     f"{DIR}, item 4.9.4, inciso I", fonte=fo)
            elif cap is None:
                item(sec, ref, "ALERTA", "Capacidade de engolimento das bocas de lobo não encontrada nos documentos "
                     "analisados: ela deve ser calculada caso a caso.", f"{DIR}, item 4.9.4, inciso III", fonte=fo)
            else:
                passa = max(0.0, Q * 1000 - nbl * cap)
                if passa > CRIT["passa_bl"] * cap:
                    um = int(nbl) == 1
                    item(sec, ref, "ALERTA", f"Vazão que passa {'pela' if um else 'pelas'} {int(nbl)} "
                         f"{'boca' if um else 'bocas'} de lobo: {fmt(passa, 1)} L/s, acima de 50% da capacidade de uma "
                         f"boca de lobo ({fmt(cap, 1)} L/s), com a {conta}. Recomenda-se evitar esse escape.",
                         f"{DIR}, item 4.9.4, inciso I", fonte=fo)
        qd = vazao_ls(s.get("q_proj_ls"))
        if qd is not None and diverge(qd / 1000, Q):
            item(sec, ref, "ALERTA", f"Vazão declarada de {fmt(qd, 1)} L/s difere da conferência ({conta}).",
                 "Método Racional", "bibliografia", fonte=fo)
        sec["tabela"].append({"Trecho": ref, "Via": via, "Área (ha)": A, "Declividade (%)": decl, "tc (min)": tc,
                              "Q (L/s)": round(Q * 1000, 1), "Capac. teórica (L/s)": round(qt * 1000, 1),
                              "Fator F": F and round(F, 3), "Capac. admissível (L/s)": qadm and round(qadm * 1000, 1),
                              "V (m/s)": round(V, 2), "BL no projeto": nbl, "Capac. BL (L/s)": cap,
                              "Q declarada (L/s)": qd, "Fonte": fo})
    return sec


# ------------------------------------------------------------------ reservatório de detenção (Aron e Kibler)
def tr_por_kc(kc):
    """Lei 9.511/2014, art. 15, V, b (tabela T × Kc)."""
    return 20 if kc <= 1.2 else 10


def conferir_reservatorio(conf, ent):
    r = ent.get("reservatorio")
    if not r:
        return None
    sec = conf.secao("reservatorio", "Reservatório de detenção (Aron e Kibler)")
    fo = r.get("fonte", "")
    A = num(r.get("area_ha"))
    C = num(r.get("c_pos"))
    tc = num(r.get("tc_min"))
    tc_bruto = r.get("tc_min")
    if tc_bruto is not None and str(tc_bruto).strip() and (tc is None or not math.isfinite(tc) or tc <= 0):
        item(sec, "dados", "ALERTA", "Tempo de concentração da bacia do reservatório inválido: "
             "informe um valor finito maior que zero. Reservatório não verificado.", fonte=fo)
        return sec
    if A is None or C is None or tc is None:
        item(sec, "dados", "ALERTA", "Área, coeficiente de escoamento depois da ocupação ou tempo de concentração da "
             "bacia do reservatório não encontrados nos documentos analisados: reservatório não verificado.", fonte=fo)
        return sec
    if math.ceil(tc) > 1440:
        item(sec, "dados", "ALERTA", "Não conferi o reservatório. O tempo de concentração supera o limite "
             "de 1.440 min do cálculo. Confira o tempo informado.", fonte=fo)
        return sec
    if A <= 0:
        item(sec, "dados", "ALERTA", "Área da bacia do reservatório com valor inválido (zero ou negativo): "
             "reservatório não verificado.", fonte=fo)
        return sec
    z = num(r.get("talude_z"), 0) or 0
    # 2026-12-05.8 (dono): talude negativo invalida a conferência do reservatório.
    if z < 0:
        item(sec, "dados", "ALERTA", "Talude do reservatório com valor inválido (negativo): "
             "reservatório não verificado.", fonte=fo)
        return sec
    kc = num(r.get("kc"))
    per = num(r.get("perimetro_m"))
    if kc is None and per:
        kc = 0.28 * per / math.sqrt(A * 10000)
    T_proj = num(r.get("T"))
    if T_proj is not None and (not math.isfinite(T_proj) or T_proj <= 0):
        T_proj = None
    if kc is None:
        T = T_proj or 20
        item(sec, "Período de retorno", "ALERTA", "Índice de compacidade da bacia (Kc) não encontrado nos documentos "
             f"analisados: período de retorno não conferido; a conferência usa T = {fmt(T, 0)} anos.",
             f"{LEI}, art. 15, inciso V, alínea b", fonte=fo)
    else:
        T = tr_por_kc(kc)
        if T_proj is None:
            item(sec, "Período de retorno", "ALERTA", "Período de retorno adotado não identificado. "
                 f"A conferência usa o mínimo de {T} anos para Kc = {fmt(kc)} nas estimativas.",
                 f"{LEI}, art. 15, inciso V, alínea b", fonte=fo)
        elif T_proj + 1e-9 < T:
            item(sec, "Período de retorno", "VERIFICAR", f"Período de retorno de {fmt(T_proj, 0)} anos; com índice de "
                 f"compacidade Kc = {fmt(kc)}, a lei pede {T} anos.", f"{LEI}, art. 15, inciso V, alínea b", fonte=fo)
        else:
            item(sec, "Período de retorno", "OK", f"Kc = {fmt(kc)} → T = {T} anos" + (f" (projeto: {fmt(T_proj, 0)})"
                 if T_proj else "") + ".", f"{LEI}, art. 15, inciso V, alínea b")
        T = max(T, T_proj or 0)
    c_pre = 0.20 if tc <= 5 else 0.15
    i_tc = intensidade(T, tc)
    q_pre = c_pre * i_tc * A / 360
    q_pico = C * i_tc * A / 360
    # 2026-11-22.4: usa padrão com campo vazio e sinaliza os valores fora do domínio.
    def parametro(chave, rotulo, padrao=None, maximo=math.inf):
        bruto = r.get(chave)
        if bruto is None or (isinstance(bruto, str) and not bruto.strip()):
            return padrao, False, True
        valor = num(bruto)
        valido = valor is not None and math.isfinite(valor) and 0 < valor <= maximo
        if not valido:
            faixa = f" de até {fmt(maximo)}" if math.isfinite(maximo) else ""
            item(sec, rotulo, "ALERTA", f"Parâmetro {chave} inválido; informe um valor positivo{faixa}.", fonte=fo)
        return valor if valido else None, valido, valido

    cd, cd_informado, cd_valido = parametro("cd_orificio", "Vazão de saída", 0.62, maximo=1)
    hu, _, hu_valida = parametro("profundidade_util", "Vazão de saída")
    _, _, d_valido = parametro("d_orificio", "Vazão de saída")
    n, _, n_valido = parametro("n_orificios", "Vazão de saída", 1)
    if n_valido and n != int(n):
        item(sec, "Vazão de saída", "ALERTA", "Quantidade de orifícios inválida; informe um inteiro positivo.", fonte=fo)
        n_valido = False
    D, un = num_unidade(r.get("d_orificio"))
    qs_orif = None
    if all((cd_valido, hu_valida, d_valido, n_valido)) and D and hu:
        if un == "mm" or (un == "" and D > 5):          # sem unidade, acima de 5 é mm
            D /= 1000
        elif un == "cm":
            D /= 100
        carga = hu - D / 2
        if carga > 0:
            qs_orif = n * cd * math.pi * D * D / 4 * math.sqrt(2 * G * carga)
        else:
            item(sec, "Vazão de saída", "ALERTA", "Carga até o centro do orifício inválida; descarga de fundo não calculada.", fonte=fo)
    bruto_qs = r.get("qs_proj")
    qs_proj = vazao_m3s(bruto_qs)
    if bruto_qs is not None and str(bruto_qs).strip() and (
            qs_proj is None or not math.isfinite(qs_proj) or qs_proj < 0):
        item(sec, "Vazão de saída declarada", "ALERTA", "Vazão de saída declarada inválida; informe um valor não negativo.", fonte=fo)
        qs_proj = None
    sem_saida = qs_orif is None and qs_proj is None
    qs = qs_orif if qs_orif is not None else (qs_proj if qs_proj is not None else q_pre)
    if sem_saida:
        item(sec, "Vazão de saída", "ALERTA", "Dados insuficientes ou inválidos para a saída de fundo: descarga não verificada. "
             f"O volume abaixo usa como premissa a vazão estimada de antes da ocupação ({fmt(q_pre * 1000, 1)} L/s), "
             f"calculada com o coeficiente C = {fmt(c_pre)} definido na alínea a.",
             f"{LEI}, art. 15, inciso V, alínea a (coeficiente antes da ocupação); arts. 7º e 11", fonte=fo)
    elif qs_orif is not None and qs_proj is not None and qs_proj > q_pre * (1 + CRIT["tol"]):
        item(sec, "Vazão de saída", "VERIFICAR",
             f"Vazão de saída total declarada de {fmt(qs_proj * 1000, 1)} L/s, maior que a de antes da "
             f"ocupação ({fmt(q_pre * 1000, 1)} L/s, com C = {fmt(c_pre)}, T = {fmt(T, 0)} anos e tc = {fmt(tc, 1)} min). "
             f"A descarga estimada pelo orifício de fundo é de {fmt(qs_orif * 1000, 1)} L/s.",
             f"{LEI}, art. 15, inciso V, alínea a; arts. 7º e 11", fonte=fo)
    elif qs > q_pre * (1 + CRIT["tol"]):
        item(sec, "Vazão de saída", "VERIFICAR", f"Vazão de saída de {fmt(qs * 1000, 1)} L/s, maior que a de antes da "
             f"ocupação ({fmt(q_pre * 1000, 1)} L/s, com C = {fmt(c_pre)}, T = {fmt(T, 0)} anos e tc = {fmt(tc, 1)} min).",
             f"{LEI}, art. 15, inciso V, alínea a; arts. 7º e 11", fonte=fo)
    else:
        item(sec, "Vazão de saída", "OK", f"Vazão de saída de {fmt(qs * 1000, 1)} L/s, até a de antes da ocupação "
             f"({fmt(q_pre * 1000, 1)} L/s).", f"{LEI}, art. 15, inciso V, alínea a")
    if qs_orif is not None and qs_proj is not None and diverge(qs_proj, qs_orif):
        # Cd adotado pela conferência (o projeto não declarou): a diferença pode ser só do coeficiente
        item(sec, "Vazão de saída", "VERIFICAR" if cd_informado else "ALERTA", f"Vazão de saída declarada de {fmt(qs_proj * 1000, 1)} L/s não confere "
             f"com a descarga pelo orifício de fundo, Q = Cd·A·√(2gh) = {fmt(qs_orif * 1000, 1)} L/s (diâmetro de "
             f"{fmt(D * 1000, 1)} mm, Cd = {fmt(cd)}"
             + ("" if cd_informado else " adotado: o projeto não o declara") + f", carga de {fmt(hu - D / 2)} m até o centro do orifício).",
             "Porto, Hidráulica Básica, EESC-USP: orifício afogado/livre", "bibliografia", fonte=fo)

    def volume(qsaida):
        melhor, td_c = 0.0, tc
        td = math.ceil(tc)
        while td <= 1440:
            qe = C * intensidade(T, td) * A / 360
            v = qe * td * 60 - qsaida * (td + tc) * 60 / 2
            if v > melhor:
                melhor, td_c = v, td
            td += 1
        return melhor, td_c

    v_proj_q, td_proj = volume(qs)
    v_lei, td_lei = volume(min(qs, q_pre))
    vd = num(r.get("volume_proj"))
    referencia_tr = ""
    if T_proj is None:
        referencia_tr = (f" Estimativa para {T} anos, "
                         + ("mínimo aplicável à bacia." if kc is not None else "premissa sem Kc definido."))
    if sem_saida:
        declarado = f"Volume declarado de {fmt(vd, 1)} m³. " if vd is not None else ""
        item(sec, "Volume", "ALERTA", declarado + f"Suficiência inconclusiva sem a descarga de fundo. "
             f"Volume necessário estimado de {fmt(v_lei, 1)} m³ usando como premissa a vazão de antes da ocupação "
             f"({fmt(q_pre * 1000, 1)} L/s), com chuva crítica de {td_lei} min." + referencia_tr,
             "Aron e Kibler (1990)", "bibliografia", fonte=fo)
    elif (T_proj is not None or kc is not None) and vd is not None and vd + 1e-6 < v_lei * (1 - CRIT["tol"]):
        item(sec, "Volume", "VERIFICAR", f"Volume do reservatório de {fmt(vd, 1)} m³, menor que o necessário "
             f"({fmt(v_lei, 1)} m³) para a vazão de saída de {fmt(min(qs, q_pre) * 1000, 1)} L/s (limitada à de antes "
             f"da ocupação, {fmt(q_pre * 1000, 1)} L/s); chuva crítica de {td_lei} min." + referencia_tr,
             f"{LEI}, art. 15, inciso V; Aron e Kibler (1990), em Tucci (org.), Drenagem Urbana, ABRH, 1995", "norma",
             fonte=fo)
    elif T_proj is None:
        declarado = f"Volume declarado de {fmt(vd, 1)} m³. " if vd is not None else ""
        item(sec, "Volume", "ALERTA", declarado + "Suficiência inconclusiva sem o período de retorno de projeto. "
             f"Volume necessário estimado de {fmt(v_lei, 1)} m³, com chuva crítica de {td_lei} min." + referencia_tr,
             "Aron e Kibler (1990)", "bibliografia", fonte=fo)
    elif vd is not None:
        item(sec, "Volume", "OK", f"Volume do reservatório de {fmt(vd, 1)} m³ atende ao necessário ({fmt(v_lei, 1)} m³).",
             "Aron e Kibler (1990)", "bibliografia")
    b0, L_proj = num(r.get("largura_fundo")), num(r.get("comprimento_proj"))
    if hu and b0:
        c_nec = (v_lei - z * hu * hu * b0 - 4 / 3 * z * z * hu ** 3) / (hu * b0 + z * hu * hu)
        if L_proj is not None and L_proj + 1e-6 < c_nec * (1 - CRIT["tol"]):
            item(sec, "Geometria", "VERIFICAR", f"Comprimento de fundo de {fmt(L_proj)} m, menor que o necessário "
                 f"({fmt(c_nec)} m) para o volume de {fmt(v_lei, 1)} m³ com largura de fundo de {fmt(b0)} m, "
                 f"profundidade útil de {fmt(hu)} m e talude {fmt(z)}:1.",
                 "V = h·L·C + z·h²·(L + C) + (4/3)·z²·h³ (tronco de pirâmide)", "bibliografia", fonte=fo)
    bv, _, _ = parametro("vertedouro_largura", "Vertedouro")
    Hv, _, _ = parametro("vertedouro_carga", "Vertedouro")
    cdv, cdv_informado, _ = parametro("vertedouro_cd", "Vertedouro", 1.71)
    if bv and Hv and cdv:
        qv = cdv * bv * Hv ** 1.5
        q_afl = C * intensidade(TR_NORMA["vertedouro"], tc) * A / 360
        if qv + qs < q_afl:
            item(sec, "Vertedouro", "VERIFICAR", f"O vertedouro escoa {fmt(qv, 3)} m³/s; somado à saída de fundo, não passa "
                 f"a cheia de {TR_NORMA['vertedouro']} anos de período de retorno ({fmt(q_afl, 3)} m³/s).",
                 f"{LEI}, art. 15, inciso I", fonte=fo)
        bruto_qv = r.get("q_vertedouro_proj")
        qvd = vazao_m3s(bruto_qv)
        if bruto_qv is not None and str(bruto_qv).strip() and (qvd is None or not math.isfinite(qvd)):
            item(sec, "Vertedouro", "ALERTA", "Vazão declarada inválida. Informe a vazão em m³/s ou L/s.", fonte=fo)
        elif qvd is not None and diverge(qvd, qv):
            item(sec, "Vertedouro", "VERIFICAR" if cdv_informado else "ALERTA", f"Vazão do vertedouro declarada de {fmt(qvd, 3)} m³/s não confere com "
                 f"Q = Cd·b·H^1,5 = {fmt(qv, 3)} m³/s (largura de {fmt(bv)} m, carga de {fmt(Hv)} m, Cd = {fmt(cdv)}).",
                 "Porto, Hidráulica Básica: vertedouro de soleira espessa", "bibliografia", fonte=fo)
    sec["tabela"].append({"Área (ha)": A, "C pós": C, "tc (min)": tc, "Kc": kc and round(kc, 3), "T (anos)": T,
                          "C pré": c_pre, "Q pico pós (m³/s)": round(q_pico, 4), "Q pré (m³/s)": round(q_pre, 4),
                          "Q saída (m³/s)": None if sem_saida else round(qs, 4),
                          "V com a saída do projeto (m³)": None if sem_saida else round(v_proj_q, 1),
                          "td crítica (min)": td_proj, "V necessário pela lei (m³)": round(v_lei, 1),
                          "V do projeto (m³)": vd, "Fonte": r.get("fonte", "")})
    return sec


# ------------------------------------------------------------------ hidrograma unitário triangular (Portaria 043/2021)
def hut_vazao(A_km2, tc_min, CN, T, n_blocos, k=8, ia=0.2, arf=1.0):
    dt = tc_min / k
    S = 25400 / CN - 254
    acum = [intensidade(T, j * dt) * (j * dt) / 60 for j in range(1, n_blocos + 1)]
    inc = [acum[0]] + [acum[j] - acum[j - 1] for j in range(1, n_blocos)]
    ordem = sorted(inc, reverse=True)
    meio = (n_blocos + 1) // 2 - 1                  # blocos alternados: o maior no centro
    pos = [0.0] * n_blocos
    esq, dir_, lado = meio - 1, meio + 1, 1
    pos[meio] = ordem[0]
    for v in ordem[1:]:
        if lado > 0 and dir_ < n_blocos:
            pos[dir_], dir_ = v, dir_ + 1
        elif esq >= 0:
            pos[esq], esq = v, esq - 1
        else:
            pos[dir_], dir_ = v, dir_ + 1
        lado = -lado
    P, pe_ant, dpe = 0.0, 0.0, []
    for v in pos:
        P += v * arf
        pe = (P - ia * S) ** 2 / (P - ia * S + S) if P > ia * S else 0.0
        dpe.append((pe - pe_ant) / 10)               # cm
        pe_ant = pe
    tp = dt / 60 / 2 + 0.6 * tc_min / 60              # h
    tb = 2.67 * tp
    qp = 2.08 * A_km2 / tp                            # m³/s por cm

    def u(t_h):
        if t_h <= 0 or t_h >= tb:
            return 0.0
        return qp * (t_h / tp if t_h <= tp else (tb - t_h) / (tb - tp))
    nmax = n_blocos + int(tb * 60 / dt) + 2
    Q = [sum(dpe[j] * u((m - j) * dt / 60) for j in range(n_blocos) if m - j > 0) for m in range(1, nmax + 1)]
    vol_esc = sum(Q) * dt * 60 / (A_km2 * 1e6) * 1000
    return {"Qmax": max(Q), "P": P, "Pe": pe_ant, "dt": dt, "tp": tp, "qp": qp, "tb": tb, "vol_mm": vol_esc}


def conferir_hut(conf, ent):
    h = ent.get("hut")
    if not h:
        return None
    sec = conf.secao("hut", "Vazão de OAC/OAE (Hidrograma Unitário Triangular)")
    fo = h.get("fonte", "")
    A, L, dH = num(h.get("area_km2")), num(h.get("talvegue_km")), num(h.get("desnivel_m"))
    estrutura = "ponte" if str(h.get("estrutura", "")).lower().startswith(("pont", "oae")) else "bueiro"
    macro = bool(h.get("macrozona_construida"))
    cn_norma = CN_MACROZONA if macro else CN_NOVO
    CN = num(h.get("CN"))
    if CN is None:
        item(sec, "CN", "ALERTA", f"Número da curva de escoamento (CN) não encontrado nos documentos analisados; a "
             f"conferência usa {cn_norma}.", f"{PORT}, art. 2º", fonte=fo)
    elif abs(CN - cn_norma) > 0.5:
        item(sec, "CN", "VERIFICAR", f"Número da curva de escoamento (CN) de {fmt(CN, 0)}; a portaria fixa {cn_norma} "
             f"({'Macrozona Construída' if macro else 'novos projetos urbanísticos'}).", f"{PORT}, art. 2º", fonte=fo)
    metodo = str(h.get("metodo") or "").upper()
    if metodo and "HUT" not in metodo and "TRIANG" not in metodo:
        item(sec, "Método", "VERIFICAR", f"Vazão calculada por {h.get('metodo')}; para bueiros e pontes (OAC e OAE: obras "
             "de arte correntes e especiais) só é aceito o Hidrograma Unitário Triangular.",
             f"{PORT}, art. 1º, parágrafo único", fonte=fo)
    T_proj = num(h.get("T"))
    T = max(T_proj or 0, TR_NORMA[estrutura])
    if T_proj is not None and T_proj < TR_NORMA[estrutura]:
        item(sec, "Período de retorno", "VERIFICAR", f"Período de retorno de {fmt(T_proj, 0)} anos; para {estrutura}s o "
             f"mínimo é {TR_NORMA[estrutura]} anos.", f"{LEI}, art. 15, inciso I", fonte=fo)
    if A is None:
        item(sec, "dados", "ALERTA", "Área da bacia não encontrada nos documentos analisados: vazão do hidrograma "
             "não verificada.", fonte=fo)
        return sec
    # 2026-12-05.8 (dono): CN acima de 100 também invalida o cálculo.
    if A <= 0 or (CN is not None and not 0 < CN <= 100):
        item(sec, "dados", "ALERTA", "Área da bacia ou CN com valor inválido (área não positiva ou CN fora de "
             "0 < CN ≤ 100): vazão do hidrograma "
             "não verificada.", fonte=fo)
        return sec
    tc_k = 0.0195 * (L * 1000) ** 0.77 * (dH / (L * 1000)) ** -0.385 if L is not None and dH is not None and L > 0 and dH > 0 else None
    tc_d = num(h.get("tc_min"))
    tc = tc_k if tc_d is None else tc_d
    if tc is not None and (not math.isfinite(tc) or tc <= 0):
        item(sec, "tc", "ALERTA", "Tempo de concentração inválido: vazão do hidrograma não verificada.", fonte=fo)
        return sec
    if tc is None:
        item(sec, "tc", "ALERTA", "Tempo de concentração, ou o comprimento do talvegue e o desnível, não encontrados "
             "nos documentos analisados: vazão do hidrograma não verificada.", fonte=fo)
        return sec
    if tc_d and tc_k and diverge(tc_d, tc_k, 0.10):
        item(sec, "tc", "ALERTA", f"Tempo de concentração declarado de {fmt(tc_d, 1)} min; pela fórmula de Kirpich, com "
             f"talvegue de {fmt(L, 2)} km e desnível de {fmt(dH, 1)} m, {fmt(tc_k, 1)} min. Confira a fórmula usada.",
             "Kirpich (1940), em DNIT, Manual de Hidrologia Básica, IPR-715, 2005", "bibliografia", fonte=fo)
    n_proj = num(h.get("duracao_min"))
    k = 8
    dt = tc / k
    sens = []
    for nb in (6, 12, 18, 24, 36, 48, 72):
        r = hut_vazao(A, tc, CN or cn_norma, T, nb, k)
        sens.append((nb, nb * dt, r))
    r_ref = None
    if n_proj and math.isfinite(n_proj) and 1 <= n_proj / dt <= 1440:
        nb = round(n_proj / dt)
        # Ajusta o passo em torno de tc/8 para que os blocos cubram a duração declarada.
        r_ref = hut_vazao(A, tc, CN or cn_norma, T, nb, tc / (n_proj / nb))
    elif n_proj is not None:
        item(sec, "Vazão máxima", "ALERTA", f"Duração declarada de {fmt(n_proj, 2)} min fora da faixa calculável "
             f"com o passo de referência de {fmt(dt, 2)} min (1 a 1440 blocos). Comparação inconclusiva. "
             "As durações efetivamente calculadas estão na tabela de sensibilidade.",
             "DNIT IPR-715 (2005)", "bibliografia", fonte=fo)
    qd = vazao_m3s(h.get("q_proj"))
    qs = [x[2]["Qmax"] for x in sens]
    if qd is not None and math.isfinite(qd) and qd >= 0 and (r_ref or n_proj is None):
        if r_ref:
            if diverge(qd, r_ref["Qmax"]):
                item(sec, "Vazão máxima", "VERIFICAR", f"Vazão máxima declarada de {fmt(qd, 2)} m³/s; o hidrograma "
                     f"com chuva de {fmt(n_proj, 2)} min, T = {fmt(T, 0)} anos, CN {fmt(CN or cn_norma, 0)} e tc = "
                     f"{fmt(tc, 1)} min dá {fmt(r_ref['Qmax'], 2)} m³/s.", f"{PORT}, art. 1º; DNIT IPR-715 (2005)",
                     fonte=fo)
        elif qd < min(qs) * (1 - CRIT["tol"]):
            item(sec, "Vazão máxima", "VERIFICAR", f"Vazão máxima declarada de {fmt(qd, 2)} m³/s, menor que a do "
                 f"hidrograma em qualquer duração de chuva testada ({fmt(min(qs), 2)} a {fmt(max(qs), 2)} m³/s, com "
                 f"T = {fmt(T, 0)} anos e tc = {fmt(tc, 1)} min).", f"{PORT}, art. 1º", fonte=fo)
        else:
            item(sec, "Vazão máxima", "ALERTA", f"Duração da chuva não encontrada nos documentos analisados; o hidrograma "
                 f"dá de {fmt(min(qs), 2)} a {fmt(max(qs), 2)} m³/s conforme a duração (declarada: {fmt(qd, 2)} m³/s).",
                 "DNIT IPR-715 (2005)", "bibliografia", fonte=fo)
    if r_ref and not any(dur == n_proj for _, dur, _ in sens):
        sens.append((nb, n_proj, r_ref))
        sens.sort(key=lambda linha: linha[1])
    for nb, dur, r in sens:
        sec["tabela"].append({"Blocos": nb, "Duração (min)": round(dur, 2), "P (mm)": round(r["P"], 1),
                              "Pe (mm)": round(r["Pe"], 1), "Qmax (m³/s)": round(r["Qmax"], 3),
                              "tp (min)": round(r["tp"] * 60, 1), "qp (m³/s/cm)": round(r["qp"], 3),
                              "Volume escoado (mm)": round(r["vol_mm"], 1)})
    return sec


# ------------------------------------------------------------------ lançamentos (Apêndice 9, regra interna)
TIPOLOGIAS = {
    "sarjeta": ("Ligação à sarjeta", 100, 20),
    "boca_de_lobo": ("Ligação à boca de lobo", 300, 100),
    "galeria_com_bl": ("Ligação à galeria existente com construção de BL", 300, 100),
    "pv_caixa": ("Ligação a poço de visita ou caixa de passagem", None, None),
    "galeria_existente": ("Ligação à galeria existente", None, None),
}


def conferir_lancamentos(conf, ent):
    """Apêndice 9: regra interna da GEREST, só para ligação predial (lote ou edificação ligada à rede do Município)."""
    lst = ent.get("lancamentos") or []
    if not lst or ent.get("ligacao_predial") is not True:
        return None
    sec = conf.secao("lancamentos", "Lançamento no sistema público (Apêndice 9 – regra interna)")
    for l in lst:
        tip = str(l.get("tipologia") or "").lower()
        nome, dn_max, q_max = TIPOLOGIAS.get(tip, (tip or "tipologia não identificada", None, None))
        dn_bruto, q_bruta = l.get("dn_mm"), l.get("q_ls")
        dn, unidade_dn = num_unidade(dn_bruto, manter_unidade=True)
        q = vazao_ls(q_bruta)
        if (isinstance(dn_bruto, bool) or unidade_dn not in ("", "mm", "cm", "m")
                or dn is None or not math.isfinite(dn) or dn <= 0):
            dn = None
        q = q if not isinstance(q_bruta, bool) and q is not None and math.isfinite(q) and q >= 0 else None
        if dn is not None:
            if unidade_dn == "m" or not unidade_dn and dn < 5:
                dn *= 1000
            elif unidade_dn == "cm":
                dn *= 10
        ref = l.get("descricao") or nome
        if dn is not None and not math.isfinite(dn):
            dn = None
        if dn is None and dn_bruto is not None and str(dn_bruto).strip():
            item(sec, ref, "INTERNO", "DN não verificado: informe um diâmetro positivo e finito em mm, cm ou m.",
                 AP9, "regra_interna")
        if q is None and q_bruta is not None and str(q_bruta).strip():
            item(sec, ref, "INTERNO", "Q não verificada: informe uma vazão válida em L/s ou m³/s. Confira o valor "
                 "e a unidade do lançamento.", AP9, "regra_interna")
        if dn_max:
            if dn is not None and dn > dn_max:
                item(sec, ref, "INTERNO", f"{nome}: DN {fmt(dn, 0)} mm acima do máximo de {dn_max} mm da tipologia.", AP9,
                     "regra_interna")
            if q is not None and q > q_max:
                item(sec, ref, "INTERNO", f"{nome}: Q {fmt(q, 1)} L/s acima do máximo de {q_max} L/s da tipologia.", AP9,
                     "regra_interna")
            if dn is not None and q is not None and dn <= dn_max and q <= q_max:
                item(sec, ref, "OK", f"{nome}: dentro do lançamento máximo (DN ≤ {dn_max} mm, Q ≤ {q_max} L/s).", AP9,
                     "regra_interna")
        elif tip == "pv_caixa":
            item(sec, ref, "INTERNO", f"{nome}: precisa de estudo hidrológico e hidráulico que verifique a capacidade da "
                 "rede que recebe o lançamento.", AP9, "regra_interna")
        elif tip == "galeria_existente":
            item(sec, ref, "INTERNO", f"{nome}" + (f" (DN {fmt(dn, 0)} mm)" if dn else "") + ": avaliar a necessidade de "
                 "válvula de fluxo unidirecional para a segurança do empreendimento" + (" (tipologia para DN > 400 mm)."
                 if dn is None or dn > 400 else "; DN até 400 mm costuma ir por boca de lobo ou PV."), AP9, "regra_interna")
        else:
            item(sec, ref, "INTERNO", "Tipologia de lançamento não identificada no projeto; confira com o Apêndice 9.", AP9,
                 "regra_interna")
        faltam = [rot for valor, rot in ((dn, "DN"), (q, "Q")) if valor is None]
        faltam += [rot for chave, rot in (("v_ms", "V"), ("declividade", "declividade"),
                                         ("extensao", "extensão"), ("cota_tampa", "cota da tampa"),
                                         ("cota_fundo", "cota de fundo")) if num(l.get(chave)) is None]
        if faltam:
            item(sec, ref, "INTERNO", "O detalhe do lançamento não mostra: " + ", ".join(faltam) + " (o Apêndice 9 pede "
                 "esses dados na planta e na seção).", AP9, "regra_interna")
        v = num(l.get("v_ms"))
        if v is not None and v > CRIT["v_max_concreto"]:
            item(sec, ref, "VERIFICAR", f"Velocidade de lançamento de {fmt(v)} m/s, acima do máximo de 5 m/s.",
                 f"{DIR}, item 4.9, inciso III", fonte=l.get("fonte", ""))
        sec["tabela"].append({"Lançamento": ref, "Tipologia": nome, "DN (mm)": dn, "Q (L/s)": q, "V (m/s)": v,
                              "Declividade": l.get("declividade"), "Extensão (m)": l.get("extensao"),
                              "Fonte": l.get("fonte", "")})
    return sec


# ------------------------------------------------------------------ literatura técnica (normas/tecnica/)
# Bibliografia: entra como ALERTA ("bibliografia") para o analista, nunca como exigência; VERIFICAR só quando a regra
# é municipal (Portaria 043/2021) ou quando os números do próprio projeto mostram que a peça não passa a vazão.
DNIT_DREN = "DNIT, Manual de Drenagem de Rodovias (2006), em DNIT, curso Conceitos Básicos de Hidrologia e Drenagem, Módulo 5 (2022), tabelas 2.5 a 2.9"
QUADRO_DISS = "Henriques, Dimensionamento de obras de dissipação de energia em drenagem de vias (ISEL), Quadro 4.1"
MACRA = "Maccaferri, Macra Studio — Manual de Referência (2018), Tabelas 2 e 3 (solos: Chow, 1959)"
CD_ORIF = 0.63          # reproduz a tabela 2.6 do DNIT: Q = 0,63·A·√(2gH), H medido do fundo do bueiro
A_CRIT_CIRC = 0.60      # área molhada crítica do bueiro tubular = 0,60·D² (DNIT, tabela 2.5)


def bueiro_canal(forma, D, B=None):
    """Vazão e velocidade críticas de UMA célula funcionando como canal (DNIT, tabelas 2.5 e 2.8)."""
    if forma == "celular":
        y = 2 / 3 * D                                   # energia específica = altura da aduela
        return B * y * math.sqrt(G * y), math.sqrt(G * y)
    lo, hi = 0.01, 0.99
    for _ in range(60):
        y = (lo + hi) / 2
        lo, hi = (y, hi) if area_rel(y) < A_CRIT_CIRC else (lo, y)
    th = _theta(y)
    A, T = A_CRIT_CIRC * D * D, math.sin(th / 2) * D
    V = math.sqrt(G * A / T)
    return A * V, V


def bueiro_orificio(A, H):
    return CD_ORIF * A * math.sqrt(2 * G * H) if H > 0 else 0.0


def conferir_bueiros(conf, ent):
    lst = ent.get("bueiros") or []
    if not lst:
        return None
    sec = conf.secao("bueiros", "Capacidade hidráulica dos bueiros (OAC)")
    for b in lst:
        fo, ref = b.get("fonte", ""), b.get("descricao") or b.get("id") or "bueiro"
        forma = "celular" if str(b.get("tipo", "")).lower().startswith(("cel", "bsc", "bdc", "btc", "gal")) else "tubular"
        D = metros(b.get("altura_m") if forma == "celular" else b.get("dn"))
        B = metros(b.get("base_m"))
        q_bruta = b.get("q_m3s")
        Q = vazao_m3s(q_bruta)
        if q_bruta is not None and str(q_bruta).strip() and (Q is None or not math.isfinite(Q) or Q <= 0):
            item(sec, ref, "ALERTA", "Vazão de projeto inválida: informe um valor positivo e finito em m³/s ou L/s. "
                 "Capacidade do bueiro não verificada.", fonte=fo)
            continue
        if not D or Q is None or (forma == "celular" and not B):
            item(sec, ref, "ALERTA", "Dimensões do bueiro ou vazão de projeto não encontradas: capacidade não "
                 "verificada.", fonte=fo)
            continue
        n = max(int(num(b.get("linhas"), 1) or 1), 1)
        A = (B * D if forma == "celular" else math.pi * D * D / 4)
        q1, vc = bueiro_canal(forma, D, B)
        qc = n * q1
        Hmax = D + 1.0                                  # Portaria 043, art. 3º, § 1º: até 1 m acima da geratriz/aduela
        qo = n * bueiro_orificio(A, Hmax)
        Hnec = (Q / (n * CD_ORIF * A)) ** 2 / (2 * G)   # carga a montante (do fundo) que a vazão exige como orifício
        hw = num(b.get("hw_montante_m"))
        if Q > qo * (1 + CRIT["tol"]):
            item(sec, ref, "VERIFICAR", f"Vazão de projeto de {fmt(Q)} m³/s acima da capacidade do bueiro como orifício "
                 f"com a carga máxima permitida ({fmt(qo)} m³/s com {n} linha(s) e carga de {fmt(Hmax)} m sobre o fundo, "
                 f"1 m acima da {'aduela' if forma == 'celular' else 'geratriz superior'}); a vazão pediria "
                 f"{fmt(Hnec)} m de carga. Q = 0,63·A·√(2gH).", f"{PORT}, art. 3º, § 1º; método: {DNIT_DREN}", fonte=fo)
        if hw is not None and hw > Hmax + 0.01:
            item(sec, ref, "VERIFICAR", f"Nível de água a montante declarado de {fmt(hw)} m sobre o fundo, acima do "
                 f"limite de {fmt(Hmax)} m (1 m acima da {'aduela' if forma == 'celular' else 'geratriz superior'}).",
                 f"{PORT}, art. 3º, § 1º", fonte=fo)
        if hw is None:
            item(sec, ref, "ALERTA", "O projeto não mostra o nível de água a montante do bueiro funcionando como "
                 "orifício (a portaria pede esse estudo e a verificação de inundação das áreas marginais ocupadas).",
                 f"{PORT}, art. 3º", fonte=fo)
        if Q > qc * (1 + CRIT["tol"]) and Q <= qo * (1 + CRIT["tol"]):
            item(sec, ref, "ALERTA", f"Com {fmt(Q)} m³/s o bueiro já trabalha afogado: como canal, em regime crítico, "
                 f"passa {fmt(qc)} m³/s. O DNIT recomenda dimensionar como canal e só verificar como orifício.",
                 DNIT_DREN, "bibliografia", fonte=fo)
        vs = min(Q / (n * A), vc) if Q <= qc else Q / (n * A)
        diss = str(b.get("dissipador_saida") or "").strip()
        if vs > 4.5 and not diss:
            item(sec, ref, "ALERTA", f"Velocidade na saída da ordem de {fmt(vs)} m/s sem dissipador indicado no projeto: "
                 "tapete de enrocamento e gabião só valem até 4,5 m/s; confira a proteção da saída.",
                 QUADRO_DISS, "bibliografia", fonte=fo)
        sec["tabela"].append({"Bueiro": ref, "Tipo": forma, "Seção (m)": f"{fmt(B)} x {fmt(D)}" if forma == "celular"
                              else fmt(D), "Linhas": n, "Q projeto (m³/s)": Q, "Q canal crítico (m³/s)": round(qc, 2),
                              "Q orifício H=D+1 m (m³/s)": round(qo, 2), "Carga necessária (m)": round(Hnec, 2),
                              "Fonte": fo})
    return sec


# tipo: (palavras do nome, Fr mín, Fr máx, V máx m/s, Q máx m³/s) — Quadro 4.1 (Henriques, ISEL)
DISSIPADORES = (
    ("bacia por impacto (USBR VI)", ("impacto", "vi", "peterka"), 1.1, 10, 15, 11),
    ("bacia USBR IV", ("tipo iv", "usbr iv"), 2.5, 4.5, 15, None),
    ("bacia SAF", ("saf",), 1.7, 17, None, 11.3),
    ("bacia PWD", ("pwd",), None, 2, 2, None),
    ("bacia WES", ("wes",), None, 2, 2, None),
    ("bacia Contra Costa", ("contra costa",), None, 3, 15, None),
    ("bacia de enrocamento", ("bacia de enroc", "bacia em enroc", "bacia de enrocamento", "bacia em enrocamento"),
     None, 3, None, None),
    ("tapete de enrocamento", ("tapete", "enrocamento", "rip"), None, None, 4.5, None),
    ("proteção com gabiões", ("gabi",), None, None, 4.5, None),
    ("escada ou estrutura de queda", ("escada", "degrau", "queda"), None, 1, None, None),
)


def _tipo_diss(txt):
    t = _sem_acento(str(txt or "")).lower()
    for d in DISSIPADORES:
        if any(re.search(r"\b" + re.escape(p) + r"\b", t) for p in d[1]):
            return d
    return None


DIAM_DISS = {"bacia PWD": (0.45, 1.85), "bacia WES": (0.45, 1.85)}   # passagem circular, D em m (Quadro 4.1)


def _cabe(d, fr, v, q, dn=None):
    _, _, fmin, fmax, vmax, qmax = d
    dmin, dmax = DIAM_DISS.get(d[0], (None, None))
    return ((fr is None or ((fmin is None or fr >= fmin) and (fmax is None or fr <= fmax)))
            and (v is None or vmax is None or v <= vmax) and (q is None or qmax is None or q <= qmax)
            and (dn is None or dmin is None or dmin <= dn <= dmax))


def _dados_pendentes_diss(tipo, fr, v, q, dn):
    _, _, fmin, fmax, vmax, qmax = tipo
    return [nome for nome, valor, exigido in (
        ("número de Froude", fr, fmin is not None or fmax is not None),
        ("velocidade", v, vmax is not None), ("vazão", q, qmax is not None),
        ("diâmetro", dn, tipo[0] in DIAM_DISS)) if valor is None and exigido]


def conferir_dissipadores(conf, ent):
    lst = ent.get("dissipadores") or []
    if not lst:
        return None
    sec = conf.secao("dissipadores", "Dissipadores de energia (escolha pelo número de Froude)")
    for d in lst:
        fo, ref = d.get("fonte", ""), d.get("descricao") or d.get("id") or "dissipador"
        q, v = vazao_m3s(d.get("q_m3s")), num(d.get("v_ms"))
        y, dn = metros(d.get("lamina_m")), metros(d.get("dn"))
        invalidos = [nome for chave, nome, valor in (
            ("q_m3s", "vazão", q), ("v_ms", "velocidade", v), ("lamina_m", "lâmina", y), ("dn", "diâmetro", dn))
            if d.get(chave) is not None and str(d[chave]).strip()
            and (valor is None or not math.isfinite(valor) or valor <= 0)]
        if invalidos:
            item(sec, ref, "ALERTA", "Dados inválidos na entrada do dissipador (" + ", ".join(invalidos)
                 + "): use valores finitos maiores que zero. Faixa de aplicação não conferida.", fonte=fo)
            continue
        if v is None and q is not None and dn:
            v = q / (math.pi * dn * dn / 4)
        prof = y or dn                                  # Fr pela lâmina; sem ela, pelo diâmetro da saída (FEMA, 2010)
        fr = v / math.sqrt(G * prof) if v and prof else None
        tipo = _tipo_diss(d.get("tipo"))
        cabem, condicionais = [], []
        for x in DISSIPADORES:
            if _cabe(x, fr, v, q, dn):
                faltam = _dados_pendentes_diss(x, fr, v, q, dn)
                if faltam:
                    condicionais.append(f"{x[0]} ({', '.join(faltam)})")
                else:
                    cabem.append(x[0])
        alternativas = (". Tipos adequados: " + ", ".join(cabem) if cabem else "")
        if condicionais:
            alternativas += ". Tipos condicionais (dados pendentes): " + ", ".join(condicionais)
        if not alternativas:
            alternativas = ". Nenhum tipo do quadro atende"
        if fr is None and v is None:
            item(sec, ref, "ALERTA", "Velocidade, vazão ou lâmina na entrada do dissipador não encontradas: a escolha do "
                 "tipo não foi conferida.", fonte=fo)
        elif tipo is None:
            item(sec, ref, "ALERTA", f"Tipo de dissipador não identificado no projeto ({d.get('tipo') or 'não informado'})"
                 + (f"; com Fr = {fmt(fr)}" if fr else "") + (f" e V = {fmt(v)} m/s" if v else "")
                 + alternativas + ".",
                 QUADRO_DISS, "bibliografia", fonte=fo)
        elif not _cabe(tipo, fr, v, q, dn):
            _, _, fmin, fmax, vmax, qmax = tipo
            dmin, dmax = DIAM_DISS.get(tipo[0], (None, None))
            lim = "; ".join(x for x in ((f"Fr de {fmt(fmin, 1) if fmin else '0'} a {fmt(fmax, 1)}" if fmax else ""),
                                        (f"V até {fmt(vmax, 1)} m/s" if vmax else ""),
                                        (f"Q até {fmt(qmax, 1)} m³/s" if qmax else ""),
                                        (f"diâmetro da saída de {fmt(dmin)} a {fmt(dmax)} m" if dmin else "")) if x)
            item(sec, ref, "ALERTA", f"{tipo[0][0].upper() + tipo[0][1:]} fora da faixa de aplicação ({lim}): no projeto, "
                 + ", ".join(x for x in ((f"Fr = {fmt(fr)}" if fr else ""), (f"V = {fmt(v)} m/s" if v else ""),
                                         (f"Q = {fmt(q)} m³/s" if q else ""),
                                         (f"D = {fmt(dn)} m" if dn and dmin else "")) if x)
                 + (alternativas if cabem or condicionais else alternativas + ": estudo específico")
                 + ".", QUADRO_DISS, "bibliografia", fonte=fo)
        else:
            faltam = _dados_pendentes_diss(tipo, fr, v, q, dn)
            if faltam:
                item(sec, ref, "ALERTA", "Faixa de aplicação parcialmente conferida; sem dados para verificar "
                     + ", ".join(faltam) + ".", QUADRO_DISS, "bibliografia", fonte=fo)
            else:
                item(sec, ref, "OK", f"{tipo[0][0].upper() + tipo[0][1:]} dentro da faixa de aplicação"
                 + (f" (Fr = {fmt(fr)})" if fr else "") + ".", QUADRO_DISS, "bibliografia")
        if fr is not None and 2.5 < fr < 4.5 and (tipo is None or "IV" not in tipo[0]):
            item(sec, ref, "ALERTA", f"Fr = {fmt(fr)}: ressalto oscilante (2,5 a 4,5), que forma ondas e erode o leito a "
                 "jusante; confira a proteção a jusante e a margem oposta.", "Peterka (1984), em " + QUADRO_DISS,
                 "bibliografia", fonte=fo)
        sec["tabela"].append({"Dissipador": ref, "Tipo no projeto": d.get("tipo", ""), "Q (m³/s)": q,
                              "V (m/s)": round(v, 2) if v else None, "Lâmina/D (m)": prof,
                              "Froude": round(fr, 2) if fr else None, "Tipos adequados": ", ".join(cabem),
                              "Tipos condicionais": ", ".join(condicionais), "Fonte": fo})
    return sec


# revestimento: velocidade admissível (m/s) — Macra (Maccaferri), Tabelas 2 e 3
V_ADM_REVEST = (
    (("gabiao caixa", "gabiao"), 7.6, "gabião caixa 0,50 m"), (("colchao reno 0,30", "colchao 0,30", "reno 0.30"), 6.4,
    "colchão Reno 0,30 m"), (("colchao reno 0,23", "colchao 0,23", "reno 0.23"), 5.5, "colchão Reno 0,23 m"),
    (("colchao", "reno"), 4.2, "colchão Reno 0,17 m"), (("macmat", "geomanta"), 3.0, "geomanta (Macmat R, até 60 h)"),
    (("areia fina",), 0.76, "areia fina"), (("areia e cascalho",), 1.5, "areia e cascalho"),
    (("cascalho grosso",), 1.82, "cascalho grosso"), (("argila",), 1.52, "argila rija"),
    (("silte",), 1.67, "silte com seixo"), (("seixo", "brita"), 1.67, "seixo e brita"),
)


def _trap(b, z, y):
    A = (b + z * y) * y
    P = b + 2 * y * math.sqrt(1 + z * z)
    return A, A / P


def conferir_canais(conf, ent):
    lst = ent.get("canais") or []
    if not lst:
        return None
    sec = conf.secao("canais", "Canais abertos (lâmina, velocidade e revestimento)")
    for c in lst:
        fo, ref = c.get("fonte", ""), c.get("descricao") or c.get("id") or "canal"
        Q, b = vazao_m3s(c.get("q_m3s")), num(c.get("base_m"))
        z = num(c.get("talude_z")) if c.get("talude_z") not in (None, "") else 0
        H, nn, S = num(c.get("altura_m")), num(c.get("n")), num_i(c.get("declividade"))
        if None in (Q, b, nn, S):
            item(sec, ref, "ALERTA", "Vazão, base, n de Manning ou declividade do canal não encontrados: lâmina e "
                 "velocidade não verificadas.", fonte=fo)
            continue
        if (z is None or not all(math.isfinite(x) for x in (Q, b, z, nn, S))
                or Q < 0 or b < 0 or z < 0 or (b == 0 and z == 0) or S <= 0 or nn <= 0
                or (c.get("altura_m") not in (None, "") and (H is None or not math.isfinite(H) or H <= 0))):
            item(sec, ref, "ALERTA", "Vazão, geometria, n de Manning ou declividade do canal inválidos: lâmina e "
                 "velocidade não verificadas.", fonte=fo)
            continue
        y = V = tau = 0.0
        if Q:
            lo, hi = 0.0, max(H or 0, 1.0)
            while (lambda A_R: A_R[0] * A_R[1] ** (2 / 3) * S ** 0.5 / nn)(_trap(b, z, hi)) < Q and hi < 100:
                hi *= 2
            for _ in range(60):
                y = (lo + hi) / 2
                A, R = _trap(b, z, y)
                lo, hi = (y, hi) if A * R ** (2 / 3) * S ** 0.5 / nn < Q else (lo, y)
            A, R = _trap(b, z, y)
            V, tau = Q / A, 9810 * R * S
        if H is not None:
            if y > H:
                item(sec, ref, "VERIFICAR", f"Pela fórmula de Manning (n = {fmt(nn, 3)}, I = {fmt(S * 100, 2)}%), a "
                     f"lâmina para {fmt(Q)} m³/s é {fmt(y)} m, maior que a altura do canal ({fmt(H)} m): o canal "
                     "transborda na vazão de projeto.", f"{DIR}, item 4.9, inciso IV (Manning)", fonte=fo)
            elif num(c.get("borda_livre_m")) is not None and diverge(num(c.get("borda_livre_m")), H - y, 0.15):
                item(sec, ref, "ALERTA", f"Borda livre declarada de {fmt(num(c.get('borda_livre_m')))} m; com a lâmina "
                     f"de Manning ({fmt(y)} m) ela é {fmt(H - y)} m.", MACRA, "bibliografia", fonte=fo)
        rev = _sem_acento(str(c.get("revestimento") or "")).lower()
        adm = next(((v, nome) for chaves, v, nome in V_ADM_REVEST if any(k in rev for k in chaves)), None)
        if adm and V > adm[0]:
            item(sec, ref, "ALERTA", f"Velocidade de {fmt(V)} m/s acima da admissível para {adm[1]} "
                 f"({fmt(adm[0])} m/s): risco de erosão do revestimento.", MACRA, "bibliografia", fonte=fo)
        elif "concreto" in rev and V > CRIT["v_max_concreto"]:
            item(sec, ref, "ALERTA", f"Velocidade de {fmt(V)} m/s acima de 5 m/s, limite das Diretrizes para concreto "
                 "(fixado para tubulação; aqui por analogia).", f"{DIR}, item 4.9, inciso III", fonte=fo)
        sec["tabela"].append({"Canal": ref, "Revestimento": c.get("revestimento", ""), "Q (m³/s)": Q,
                              "Lâmina Manning (m)": round(y, 2), "Altura (m)": H, "V (m/s)": round(V, 2),
                              "Tensão de arraste (N/m²)": round(tau, 1),
                              "V admissível (m/s)": adm[0] if adm else None, "Fonte": fo})
    return sec


def num_i(v):
    """Declividade em % ("1,2%" ou 1.2) para m/m."""
    x = num(v)
    return None if x is None else x / 100


def metros(v):
    """Dimensão em m: aceita "1000 mm", "100 cm", "1,0 m" e número sem unidade (acima de 5, lido como mm)."""
    x, un = num_unidade(v)
    if x is None:
        return None
    return x / 1000 if un == "mm" or (un == "" and x > 5) else x / 100 if un == "cm" else x


def conferir_lencol(conf, ent):
    vias = [p for p in ent.get("pavimento") or [] if num(p.get("na_abaixo_subleito_m")) is not None]
    if not vias:
        return None
    sec = conf.secao("lencol", "Lençol freático e drenagem profunda")
    for p in vias:
        na, ref = num(p.get("na_abaixo_subleito_m")), p.get("via") or "via"
        if na < 1.5 and p.get("drenagem_profunda") is not True:
            item(sec, ref, "ALERTA", f"Nível de água a {fmt(na)} m abaixo do subleito, sem drenagem profunda no "
                 "projeto: o DNIT recomenda manter o lençol de 1,50 a 2,00 m abaixo do subleito (drenos longitudinais "
                 "profundos).", "DNIT, curso Conceitos Básicos de Hidrologia e Drenagem, Módulo 6 (2022)", "bibliografia",
                 fonte=p.get("fonte", ""))
        sec["tabela"].append({"Via": ref, "NA abaixo do subleito (m)": na,
                              "Drenagem profunda": p.get("drenagem_profunda"), "Fonte": p.get("fonte", "")})
    return sec


# ------------------------------------------------------------------ saída
# ------------------------------------------------------------------ pavimentação (DNER 667 + Diretrizes 2010)
PAV = "Diretrizes Básicas de Elaboração de Projetos de Pavimentação Urbana (AMOB, 2010)"
DNER = "DNER, Publicação 667 – Método de Projeto de Pavimentos Flexíveis"
N_MIN = {"expressa": (1e7, "2.2.3"), "arterial pesado": (5e6, "2.2.4"), "arterial": (1e6, "2.2.4"),
         "coletora": (1e6, "2.2.5"), "local com passagem": (1e5, "2.2.6"), "local sem passagem": (1e4, "2.2.7")}
CBR_BASE_MIN = {"local": 40, "coletora": 60, "arterial": 60, "expressa": 80}       # Diretrizes de Pavimentação 2.3 III
# (trecho do nome do material, K) — DNER 667, Tabela 6, e Quadro 1 das Diretrizes; a ordem importa
K_MATERIAL = (("pmq", 1.7), ("pmf", 1.4), ("cbuq", 2.0), ("cauq", 2.0), ("concreto betuminoso", 2.0),
              ("concreto asfaltico", 2.0), ("penetracao", 1.2), ("tsd", 1.2), ("tss", 1.2), ("tst", 1.2),
              ("tratamento superficial", 1.2), ("solo-cal", 1.2), ("solo cal", 1.2), ("brita graduada", 1.0),
              ("bgs", 1.0), ("macadame hidraulico", 1.0), ("cascalho", 1.0), ("solo-brita", 1.0), ("solo brita", 1.0),
              ("granular", 1.0), ("rachao", 1.0))


def num_n(v):
    """N como o projeto escreve: "1,0 x 10^5", "5x10⁶", "1.0E+05", "10^6" ou número."""
    if isinstance(v, (int, float)):
        return float(v)
    t = re.sub("[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^" + m.group().translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")),
               str(v or "")).replace(" ", "")
    m = re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?e[+-]?\d+", t, re.I)
    if m:
        return float(t.replace(",", "."))
    m = re.search(r"(?:(\d+(?:[.,]\d+)?)[x×*·⋅.])?10(?:\^|\*\*|E)([+-]?\d+)", t, re.I)
    if m:
        return float((m.group(1) or "1").replace(",", ".")) * 10 ** int(m.group(2))
    return num(t)


# Ábaco do DNER 667 (Fig. 2): espessura (cm) de cada reta de CBR em N = 10³ e N = 10⁹. As retas são retas em log N.
# Lidas na página-imagem normas/biblioteca/dner_667_metodo_pavimentos_flexiveis_paginas/pag_17.jpg (figura
# endireitada, ajuste das 11 retas por pixel; erro de leitura ~0,5 cm) e conferidas com os Exemplos 1 a 3 do item 9
# (N = 10³: H20 = 18, H3 = 43; N = 10⁶: H20 = 25, H12 = 34; N = 7×10⁶: H12 = 38). Substitui a regressão
# 77,67·N^0,0482·CBR^−0,598, que superestimava H em N baixo (N = 10³, CBR 3: 56 contra 43 do ábaco).
ABACO_DNER = {20: (17.75, 32.25), 15: (19.5, 40.5), 12: (21.5, 47.0), 10: (23.5, 54.0), 8: (26.5, 62.25),
              7: (28.75, 66.5), 6: (31.0, 72.75), 5: (34.25, 81.75), 4: (39.0, 91.0), 3: (43.25, 106.5),
              2: (56.5, 136.5)}


def h_dner(N, cbr):
    """Espessura total (cm, em material granular) pelo ábaco do DNER 667 (Fig. 2): interpolação em log N na reta
    de cada CBR e em log CBR entre retas vizinhas. CBR acima de 20 usa a reta 20 (o próprio método manda proteger
    a sub-base como se o CBR fosse 20); abaixo de 2, a reta 2."""
    t = (math.log10(N) - 3) / 6

    def reta(c):
        a, b = ABACO_DNER[c]
        return a + (b - a) * t
    cbr = min(max(cbr, 2), 20)
    cs = sorted(ABACO_DNER)
    if cbr in ABACO_DNER:
        return reta(cbr)
    lo = max(c for c in cs if c < cbr)
    hi = min(c for c in cs if c > cbr)
    f = math.log(cbr / lo) / math.log(hi / lo)
    return reta(lo) + (reta(hi) - reta(lo)) * f


def _sem_acento(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


def k_material(cam):
    if num(cam.get("K")):
        return num(cam.get("K"))
    m = _sem_acento(cam.get("material"))
    if "solo-cimento" in m or "solo cimento" in m:
        rc = num(cam.get("resistencia_kgf_cm2"))           # DNER 667, Tabela 6 (resistência aos 7 dias)
        return None if rc is None else 1.7 if rc > 45 else 1.4 if rc >= 28 else 1.2 if rc >= 21 else None
    return next((k for t, k in K_MATERIAL if t in m), None)


def _tipo_camada(cam):
    c = _sem_acento(cam.get("camada"))
    # "subleito" antes de "sub": regularização ou substituição do subleito não é sub-base (o reforço é)
    for t, chave in (("revest", "R"), ("reforc", "REF"), ("subleito", None), ("sub", "S"), ("base", "B")):
        if t in c:
            return chave
    return None


def _pot(x):
    """1e5 → '1,0×10⁵' (como na norma)."""
    e = int(math.floor(math.log10(x)))
    sup = str(e).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))
    return f"{fmt(x / 10 ** e, 1)}×10{sup}"


def _revest_min(N):
    for lim, esp in ((1e6, 0.0), (5e6, 5.0), (1e7, 7.5), (5e7, 10.0)):
        if N <= lim:
            return esp
    return 12.5


def conferir_pavimento(conf, ent):
    sec = conf.secao("pavimento", "Pavimentação (DNER 667 e Diretrizes de Pavimentação 2010)")
    for v in ent["pavimento"]:
        nome = v.get("via") or "via"
        fo = v.get("fonte", "")
        classe = _sem_acento(v.get("classe")).strip()
        N = num_n(v.get("N"))
        linha = {"Via": nome, "Classe": v.get("classe"), "N": N}
        if N is not None and (not math.isfinite(N) or N <= 0):
            item(sec, f"{nome}: tráfego", "ALERTA", "Tráfego de projeto (N) inválido.", fonte=fo)
            N = None
        if not any(_tipo_camada(c) and espessura_cm(c.get("espessura_cm")) is not None for c in v.get("camadas") or []):
            item(sec, f"{nome}: estrutura", "ALERTA", "Camadas do pavimento (material e espessura) não encontradas nos "
                 "documentos analisados: estrutura não verificada.", f"{PAV}, item 2.4.4, inciso II, alíneas a a c",
                 fonte=fo)
        # tráfego mínimo por classe
        if classe in N_MIN and N:
            nmin, it = N_MIN[classe]
            linha["N mínimo"] = nmin
            if N < nmin:
                item(sec, f"{nome}: item {it}", "VERIFICAR", f"Tráfego de projeto N = {_pot(N)} (número de passagens do "
                     f"eixo padrão em 10 anos), abaixo do mínimo de {_pot(nmin)} para via {v.get('classe')}.",
                     f"{PAV}, item {it}", fonte=fo)
            else:
                item(sec, f"{nome}: item {it}", "OK", f"N = {_pot(N)} ≥ {_pot(nmin)} ({v.get('classe')}).")
            if classe == "arterial" and N < 5e6:
                item(sec, f"{nome}: item 2.2.4", "ALERTA", f"Via arterial dimensionada com N = {_pot(N)}: o mínimo de "
                     "1,0×10⁶ (tráfego meio pesado) só vale para loteamento de pequeno porte. Avenida com canteiro "
                     "central ou via de ligação entre bairros pede 5,0×10⁶ (tráfego pesado); confirme o porte.",
                     f"{PAV}, item 2.2.4", fonte=fo)
        else:
            item(sec, f"{nome}: item 2.2", "ALERTA", "Classe da via ou tráfego de projeto (N) não encontrados nos "
                 "documentos analisados: tráfego mínimo não verificado.", f"{PAV}, itens 2.2.3 a 2.2.8", fonte=fo)
        if classe and not v.get("classe_comprovada"):
            item(sec, f"{nome}: item 2.2.8", "ALERTA", "Em bairros, a classificação da via deve vir comprovada por "
                 "documento da Secretaria Municipal de Planejamento e Urbanismo; confira se consta do processo.",
                 f"{PAV}, item 2.2.8")
        # suporte (CBR)
        cbr_sl, cbr_sub = num(v.get("cbr_subleito")), num(v.get("cbr_substituicao"))
        esp_sub = v.get("espessura_substituicao_cm")
        substituido = cbr_sub is not None or bool(esp_sub)
        # Sem CBR adotado, usa o menor dos dois se conhecidos, salvo a troca que leva o subleito de < 8% a ≥ 8%.
        troca_valida = cbr_sl is not None and cbr_sl < 8 and cbr_sub is not None and cbr_sub >= 8
        cbr_padrao = cbr_sl
        if troca_valida:
            cbr_padrao = cbr_sub
        elif cbr_sl is not None and cbr_sub is not None:
            cbr_padrao = min(cbr_sl, cbr_sub)
        cbr_proj = num(v.get("cbr_dimensionamento"), cbr_padrao)
        if cbr_sl is None:
            item(sec, f"{nome}: subleito", "ALERTA", "CBR (índice de suporte) do subleito original não encontrado nos "
                 "documentos analisados: a necessidade de substituição e de espessura mínima de 1,00 m não foi verificada.",
                 f"{DNER}, item 8", fonte=fo)
        elif cbr_sl >= 8:
            item(sec, f"{nome}: item 2.3, inciso III", "OK", f"CBR do subleito {fmt(cbr_sl, 1)}% (mínimo 8%).")
        if substituido and cbr_sub is not None and cbr_sub >= 8:
            item(sec, f"{nome}: item 2.3, inciso III", "OK",
                 f"Material de substituição com CBR {fmt(cbr_sub, 1)}% (mínimo 8%).")
        elif cbr_sl is not None and cbr_sl < 8:
            item(sec, f"{nome}: item 2.3, inciso III", "VERIFICAR", f"CBR (índice de suporte) do subleito de "
                 f"{fmt(cbr_sl, 1)}%, abaixo do mínimo de 8%, sem substituição por material com CBR de 8% ou mais.",
                 f"{PAV}, item 2.3, inciso III", fonte=fo)
        elif substituido:
            item(sec, f"{nome}: item 2.3, inciso III", "ALERTA" if cbr_sub is None else "VERIFICAR",
                 "CBR do material de substituição não identificado." if cbr_sub is None else
                 f"CBR do material de substituição de {fmt(cbr_sub, 1)}%, abaixo do mínimo de 8%.",
                 f"{PAV}, item 2.3, inciso III", fonte=fo)
        if cbr_sl is not None and cbr_sl < 2:
            esp, unidade = num_unidade(esp_sub, 0)
            esp_cm = esp * {"m": 100, "mm": 0.1}.get(unidade, 1)   # número sem sufixo já está em cm
            if not math.isfinite(esp_cm):
                esp_cm = 0
            if esp_cm < 100:
                item(sec, f"{nome}: DNER 667, item 8", "VERIFICAR", f"Subleito com CBR de {fmt(cbr_sl, 1)}%: "
                     "o método manda substituir pelo menos 1,00 m do material; o projeto substitui "
                     f"{fmt(esp_cm, 0)} cm.", f"{DNER}, item 8", fonte=fo)
        for chave, minimo, rot in (("cbr_sub_base", 20, "sub-base"),
                                   ("cbr_base", CBR_BASE_MIN.get(classe.split()[0] if classe else "local", 40), "base")):
            x = num(v.get(chave))
            if x is not None and x < minimo:
                item(sec, f"{nome}: item 2.3, inciso III", "VERIFICAR", f"CBR da {rot} de {fmt(x, 0)}%, abaixo do "
                     f"mínimo de {minimo}%" + (f" para via {v.get('classe')}" if rot == "base" and classe else "") + ".",
                     f"{PAV}, item 2.3, inciso III", fonte=fo)
            elif x is not None:
                item(sec, f"{nome}: item 2.3, inciso III", "OK", f"CBR da {rot} {fmt(x, 0)}% (mínimo {minimo}%).")
        # camadas
        esp, ek, falta_k = {}, {}, []                # ek: soma de espessura × K por tipo (duas camadas do mesmo tipo)
        revestimentos, esp_invalidas = [], set()
        for cam in v.get("camadas") or []:
            t, e = _tipo_camada(cam), espessura_cm(cam.get("espessura_cm"))
            if e is None and t:                      # camada não estrutural (imprimação, regularização) sem espessura
                esp_invalidas.add(t)                 # não desliga mais as inequações do DNER 667 (agy C1)
                rot = cam.get("camada") or "camada sem nome"
                item(sec, f"{nome}: estrutura", "ALERTA", f"Espessura inválida ou ausente em {rot}: informe uma "
                     "medida positiva e finita em mm, cm ou m. Inequações de espessura não verificadas.", fonte=fo)
            if not t or e is None:
                continue
            k = k_material(cam)
            if t == "R":
                revestimentos.append((_sem_acento(cam.get("material") or cam.get("camada")), e))
            esp[t], ek[t] = esp.get(t, 0) + e, ek.get(t, 0) + e * (k or 0)
            if k is None:
                falta_k.append(f"{cam.get('camada')} ({cam.get('material') or 'material não informado'})")
            if t != "R" and e < 15:
                item(sec, f"{nome}: item 2.3, inciso II", "VERIFICAR", f"Camada de {cam.get('camada')} com {fmt(e, 1)} cm; "
                     "a espessura mínima de cada camada é 15 cm (exceto o revestimento).", f"{PAV}, item 2.3, inciso II",
                     fonte=fo)
        if N and "R" in esp and "R" not in esp_invalidas:
            rmin = _revest_min(N)
            linha["Revestimento (cm)"], linha["Revestimento mínimo (cm)"] = esp["R"], rmin or "tratamento superficial"
            # 2026-11-22.4: conta apenas a espessura do tipo recomendado pela Tabela 7.
            tipo = r"\b(?:cbuq|cauq|concreto betuminoso|concreto asfaltico)\b" if rmin else (
                r"\b(?:tss|tsd|tst|tratamento superficial)\b")
            compativel = sum(e for mat, e in revestimentos if re.search(tipo, mat))
            if rmin and compativel < rmin:          # N ≤ 10⁶ pede só tratamento superficial: CBUQ também serve
                item(sec, f"{nome}: Tabela 7", "ALERTA", f"Revestimento de {fmt(esp['R'], 1)} cm; para N = {_pot(N)} o "
                     f"recomendado pelo método é " + (f"{fmt(rmin, 1)} cm de concreto betuminoso." if rmin else
                     "tratamento superficial.") + " A tabela é recomendação: "
                     "confira a justificativa do projeto.", f"{DNER}, item 7, Tabela 7", tipo="bibliografia", fonte=fo)
            else:
                item(sec, f"{nome}: Tabela 7", "OK", f"Revestimento de {fmt(esp['R'], 1)} cm (recomendado para N = "
                     f"{_pot(N)}: " + (f"{fmt(rmin, 1)} cm)." if rmin else "tratamento superficial)."))
        # inequações do DNER 667, item 8
        if falta_k:
            item(sec, f"{nome}: coeficiente K", "ALERTA", "Coeficiente estrutural (K) não identificado para "
                 + "; ".join(falta_k) + ": as inequações de espessura não foram conferidas. Informe o K ou confira no "
                 "método.", f"{DNER}, item 6, Tabela 6", fonte=fo)
        elif not esp_invalidas and N and esp and not ("R" in esp and "B" in esp):
            falta = " e ".join(n for c, n in (("R", "revestimento"), ("B", "base")) if c not in esp)
            item(sec, f"{nome}: inequações", "ALERTA", f"Nenhuma camada foi reconhecida como {falta}. Por isso as "
                 "inequações de espessura do DNER 667 não foram conferidas. Confira os nomes das camadas no memorial.",
                 f"{DNER}, item 8", fonte=fo)
        elif not esp_invalidas and N and "R" in esp and "B" in esp:
            cbr_sb = num(v.get("cbr_sub_base"))
            if N > 1e7:
                k_r, rot_h20 = 1.2, "1,2 × H20 (N > 10⁷)"
            elif cbr_sb is not None and cbr_sb >= 40 and N <= 1e6:
                k_r, rot_h20 = 0.8, "0,8 × H20 (sub-base CBR ≥ 40, N ≤ 10⁶)"
            else:
                k_r, rot_h20 = 1.0, "H20"
            h20 = k_r * h_dner(N, 20)
            s1 = ek["R"] + ek["B"]
            s2 = s1 + ek.get("S", 0)
            s3 = s2 + ek.get("REF", 0)
            cbr_ref = num(v.get("cbr_reforco"))
            linha.update({"H20 exigido (cm)": round(h20, 1), "R·KR+B·KB (cm)": round(s1, 1)})
            testes = [(rot_h20, s1, h20, "Revestimento e base (R·KR + B·KB), inequação (1)", 20)]
            if "REF" in esp and cbr_ref:
                hn = h_dner(N, cbr_ref)
                linha["Hn exigido (cm)"] = round(hn, 1)
                testes.append(("Hn", s2, hn, "Revestimento, base e sub-base (R·KR + B·KB + h20·KS), inequação (2)",
                               cbr_ref))
            elif "REF" in esp:
                item(sec, f"{nome}: Hn", "ALERTA", "CBR do reforço do subleito não encontrado nos documentos analisados: "
                     "inequação (2) do DNER 667 (camadas acima do reforço, Hn) não verificada.", f"{DNER}, item 8",
                     fonte=fo)
            hm = None
            if cbr_proj and math.isfinite(cbr_proj) and cbr_proj > 0:
                hm = h_dner(N, cbr_proj)
                linha.update({"CBR de projeto (%)": cbr_proj, "Hm exigido (cm)": round(hm, 1)})
                testes.append(("Hm", s3, hm, "Espessura total do pavimento, inequação (3)", cbr_proj))
            else:
                item(sec, f"{nome}: Hm", "ALERTA", "CBR adotado no dimensionamento não identificado: "
                     "inequação (3) do DNER 667 (espessura total, Hm) não verificada.", f"{DNER}, item 8", fonte=fo)
            for rot, tem_, exig, ineq, cbr_ in testes:
                txt = (f"{ineq}: {fmt(tem_, 1)} cm equivalentes em material granular contra {fmt(exig, 1)} cm exigidos "
                       f"({rot}, para CBR {fmt(cbr_, 0)}% e N = {_pot(N)}, pelo ábaco)")
                if tem_ < 0.95 * exig:
                    item(sec, f"{nome}: {rot}", "VERIFICAR", txt + ": a espessura não atende.", f"{DNER}, item 8",
                         fonte=fo)
                elif tem_ < exig:
                    item(sec, f"{nome}: {rot}", "ALERTA", txt + ": no limite (até 5% abaixo); confira no ábaco.",
                         f"{DNER}, item 8, Fig. 2", tipo="bibliografia", fonte=fo)
                else:
                    item(sec, f"{nome}: {rot}", "OK", txt + ".")
            hd = num(v.get("H_declarado_cm"))
            if hd and hm is not None and diverge(hd, hm, 0.10):
                item(sec, f"{nome}: espessura total", "ALERTA", f"Espessura total declarada de {fmt(hd, 1)} cm; pelo ábaco, "
                     f"com CBR {fmt(cbr_proj, 0)}% e N = {_pot(N)}, {fmt(hm, 1)} cm. Confira no gráfico.",
                     f"{DNER}, item 8, Fig. 2", tipo="bibliografia", fonte=fo)
        # seção transversal
        it_ = num(v.get("inclinacao_transversal_pct"))
        if it_ is not None:
            linha["Inclinação transversal (%)"] = it_
            if it_ < 2:
                item(sec, f"{nome}: item 2.4.4", "VERIFICAR", f"Inclinação transversal de {fmt(it_, 1)}%; o mínimo é 2% "
                     "(recomendado 3%).", f"{PAV}, item 2.4.4, inciso I", fonte=fo)
            else:
                item(sec, f"{nome}: item 2.4.4", "OK", f"Inclinação transversal de {fmt(it_, 1)}%.")
        # quantitativos das camadas por rua: extensão × largura × espessura
        ext, larg, larg_b = num(v.get("extensao_m")), num(v.get("largura_m")), num(v.get("largura_base_m"))
        if ext and larg:
            for t, chave, rot in (("REF", "volume_reforco_m3", "reforço"), ("S", "volume_sub_base_m3", "sub-base"),
                                  ("B", "volume_base_m3", "base"), ("R", "area_revestimento_m2", "revestimento")):
                if t not in esp or t in esp_invalidas:
                    continue
                lg = larg if t == "R" or not larg_b else larg_b
                calc = ext * lg * (1 if t == "R" else esp[t] / 100)
                un = "m²" if t == "R" else "m³"
                decl = num(v.get(chave))
                conta = f"{fmt(ext, 1)} m × {fmt(lg, 2)} m" + ("" if t == "R" else f" × {fmt(esp[t] / 100, 3)} m") + \
                    f" = {fmt(calc, 1)} {un}"
                linha[f"{rot.capitalize()} declarado ({un})"], linha[f"{rot.capitalize()} calculado ({un})"] = decl, round(calc, 2)
                if decl is None:
                    item(sec, f"{nome}: item 3.2", "VERIFICAR", f"Quantidade de {rot} da rua não encontrada nos documentos "
                         f"analisados (extensão × largura{'' if t == 'R' else ' × espessura'}: {conta}).",
                         f"{PAV}, item 3.2", fonte=fo)
                elif diverge(decl, calc):
                    txt = (f"Quantidade de {rot} declarada de {fmt(decl, 1)} {un}; extensão × largura"
                           f"{'' if t == 'R' else ' × espessura'}: {conta}.")
                    if t != "R" and not larg_b and decl > calc:
                        item(sec, f"{nome}: item 3.2", "ALERTA", txt + " A camada costuma passar sob a sarjeta e o "
                             "meio-fio, mais larga que a pista: confira a largura usada no projeto.",
                             f"{PAV}, itens 3.1 e 3.2", fonte=fo)
                    else:
                        item(sec, f"{nome}: item 3.2", "VERIFICAR", txt, f"{PAV}, itens 3.1 e 3.2", fonte=fo)
        linha["Fonte"] = fo
        sec["tabela"].append(linha)


# ------------------------------------------------------------------ terraplenagem (Diretrizes 2010, 2.4.3, 2.4.5 e 3.2)
def volume_semidistancia(dist, areas):
    """Método da semi-distância: cada seção vale pela metade da distância às vizinhas (= média das áreas × distância)."""
    return sum((areas[i] + areas[i + 1]) / 2 * (dist[i + 1] - dist[i]) for i in range(len(dist) - 1))


DIST_MIN_RAMPA = 5.0      # m: estacas mais próximas que isso (pontos de curva, PCV/PTV) dão rampa espúria


def conferir_terraplenagem(conf, ent):
    sec = conf.secao("terraplenagem", "Terraplenagem (greide e volumes – Diretrizes de Pavimentação 2010)")
    t = ent["terraplenagem"]
    vias = t.get("vias") or []
    sem_volume = {"corte": 0, "aterro": 0}          # ruas sem nenhuma área de corte (ou de aterro) e sem volume declarado
    volumes = {"corte": [], "aterro": []}
    for v in vias:
        nome = v.get("via") or "via"
        fo = v.get("fonte", "")
        est = sorted((e for e in v.get("estacas") or [] if num(e.get("dist_m")) is not None),
                     key=lambda e: num(e["dist_m"]))    # nota de serviço em ordem decrescente dava volume negativo
        # 2026-11-22.4: seções coincidentes só podem ser fundidas quando os dados são compatíveis.
        secoes, conflitos, posicoes = {}, {}, {}
        for e in est:
            pos = num(e["dist_m"])
            posicoes[str(e.get("estaca")).strip()] = pos
            if pos not in secoes:
                secoes[pos] = dict(e)
                continue
            for campo in ("area_corte_m2", "area_aterro_m2", "cota_terreno", "cota_greide"):
                anterior, atual = num(secoes[pos].get(campo)), num(e.get(campo))
                if anterior is None:
                    secoes[pos][campo] = atual
                elif atual is not None and not math.isclose(anterior, atual):
                    conflitos.setdefault(pos, set()).add(campo)
        for pos, campos in conflitos.items():
            item(sec, nome, "VERIFICAR", f"Seções conflitantes na distância {fmt(pos)} m: "
                 + ", ".join(sorted(campos)) + ". Volumes pela semi-distância não conferidos.", fonte=fo)
            for campo in campos:
                secoes[pos][campo] = None
        est = list(secoes.values())
        dist = list(secoes)
        linha = {"Via": nome, "Estacas": len(est)}
        if len(est) < 2:
            item(sec, f"{nome}: item 2.4.5, inciso I", "ALERTA", "Nota de serviço (estacas com cotas de terreno e de "
                 "greide) não encontrada nos documentos analisados: rampas, cortes, aterros e volumes não verificados.",
                 f"{PAV}, item 2.4.5, inciso I", fonte=fo)
        sem_cota = [str(e.get("estaca")) for e in est if num(e.get("cota_greide")) is None or num(e.get("cota_terreno")) is None]
        if sem_cota:
            item(sec, f"{nome}: item 2.4.3, inciso III", "ALERTA", "Estacas sem cota de terreno ou de greide: "
                 f"{', '.join(sem_cota[:8])}" + ("…" if len(sem_cota) > 8 else "") + "; não verificadas.",
                 f"{PAV}, item 2.4.3, inciso III, alínea g", fonte=fo)
        # coerência com a seção tipo do pavimento da mesma rua
        e_ns = espessura_cm(v.get("espessura_pavimento_cm"))
        for pv in ent.get("pavimento") or []:
            if _sem_acento(pv.get("via")).strip() != _sem_acento(nome).strip():
                continue
            espessuras = [espessura_cm(c.get("espessura_cm")) for c in pv.get("camadas") or [] if _tipo_camada(c)]
            if None in espessuras:
                continue
            soma = sum(espessuras)
            if e_ns is not None and soma and abs(soma - e_ns) > 0.5:
                item(sec, f"{nome}: coerência", "VERIFICAR", f"Espessura do pavimento usada na terraplenagem "
                     f"({fmt(e_ns, 1)} cm) diferente da seção tipo do pavimento ({fmt(soma, 1)} cm): a cota do subleito "
                     "não confere.", "coerência interna do projeto (seção tipo × nota de serviço)", "bibliografia",
                     fonte=fo)
        # rampas informadas (perfil) e rampa máxima
        decl = [num(r) for r in v.get("rampas_pct") or []]
        for cv in v.get("curvas_verticais") or []:
            decl += [num(cv.get("i1_pct")), num(cv.get("i2_pct"))]
        decl = [r for r in decl if r is not None]
        if not decl:
            item(sec, f"{nome}: item 2.4.3, inciso I", "ALERTA", "As porcentagens das rampas não estão informadas no "
                 "perfil longitudinal (todas as rampas devem ser informadas).", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        elif round(max(abs(r) for r in decl), 2) > 9.0:      # 9,00% exato não é desconformidade
            item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", f"Rampa de {fmt(max(abs(r) for r in decl), 2)}% "
                 "informada no perfil longitudinal; a rampa máxima é 9%.", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        # rampas pelas cotas de greide da nota de serviço
        piores = []
        for a, b in zip(est, est[1:]):
            ga, gb, d = num(a.get("cota_greide")), num(b.get("cota_greide")), num(b["dist_m"]) - num(a["dist_m"])
            if ga is not None and gb is not None and d >= DIST_MIN_RAMPA:
                piores.append((abs(gb - ga) / d * 100, f"{a.get('estaca')} e {b.get('estaca')}", ga, gb, d))
        if piores:
            r, onde, ga, gb, d = max(piores)
            linha["Rampa máxima (%)"] = round(r, 2)
            if round(r, 2) > 9.0:
                item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", f"Rampa de {fmt(r, 2)}% entre as estacas {onde} "
                     f"(greide {fmt(ga, 2)} e {fmt(gb, 2)} em {fmt(d, 1)} m, pela nota de serviço); a rampa máxima é 9%.",
                     f"{PAV}, item 2.4.3, inciso I", fonte=fo)
            else:
                item(sec, f"{nome}: item 2.4.3, inciso I", "OK", f"Rampa máxima de {fmt(r, 2)}% (até 9%).")
        # cortes e aterros no subleito acima de 50 cm
        desc = e_ns / 100 if e_ns is not None else None
        if desc is None and est:
            motivo = ("Espessura do pavimento inválida" if v.get("espessura_pavimento_cm") not in (None, "")
                      else "A terraplenagem não informa a espessura do pavimento")
            item(sec, f"{nome}: item 2.4.3, inciso I", "ALERTA", motivo + ": corte e aterro no subleito não verificados.",
                 f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        fora = []
        for e in est if desc is not None else []:
            g, tr = num(e.get("cota_greide")), num(e.get("cota_terreno"))
            if g is not None and tr is not None and abs(g - desc - tr) > 0.50 + 1e-6:
                sub = g - desc
                fora.append(f"Estaca {e.get('estaca')}: {'aterro' if sub > tr else 'corte'} de {fmt(abs(sub - tr), 2)} m "
                            f"no subleito (terreno {fmt(tr, 2)}; subleito {fmt(sub, 2)} = greide {fmt(g, 2)} − "
                            f"pavimento {fmt(desc, 2)})")
        if fora:
            txt = (f"Corte ou aterro no subleito acima de 50 cm em {len(fora)} {'estaca' if len(fora) == 1 else 'estacas'}. "
                   + "; ".join(fora[:8]) + ("…" if len(fora) > 8 else "") + ".")
            if v.get("justificativa"):
                item(sec, f"{nome}: item 2.4.3, inciso I", "ALERTA", txt + f" Justificativa do projeto: {v['justificativa']}; "
                     "confira as cotas de soleira.", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
            else:
                item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", txt + " O projeto não traz justificativa nem as "
                     "cotas de soleira.", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        # curvas verticais
        for cv in v.get("curvas_verticais") or []:
            L, i1, i2 = num(cv.get("L_m")), num(cv.get("i1_pct")), num(cv.get("i2_pct"))
            declarado = num(cv.get("K_declarado"))
            K = L / abs(i1 - i2) if None not in (L, i1, i2) and i1 != i2 else None
            ref = f"{nome}: item 2.4.3, inciso II ({cv.get('pi') or 'curva'})"
            if declarado is not None and (declarado < 8 or (K is not None and K < 8)):
                txt = f"Curva vertical com K declarado = {fmt(declarado, 3)}"
                if K is not None:
                    txt += f" e K recalculado (L/A) = {fmt(K, 3)}"
                item(sec, ref, "VERIFICAR", txt + "; o mínimo é 8.", f"{PAV}, item 2.4.3, inciso II", fonte=fo)
            elif K is None:
                continue
            elif K < 8:
                item(sec, ref, "VERIFICAR", f"Curva vertical com parâmetro K = L/A = {fmt(L, 1)}/{fmt(abs(i1 - i2), 2)} = "
                     f"{fmt(K, 1)}; o mínimo é 8.", f"{PAV}, item 2.4.3, inciso II", fonte=fo)
            else:
                item(sec, ref, "OK", f"K = {fmt(K, 1)} (mínimo 8).")
        # pontos baixos nos cruzamentos (2.4.3 I) — os cruzamentos vêm da nota de serviço (2.4.5 I)
        cruz = v.get("cruzamentos")
        if est and not cruz:
            item(sec, f"{nome}: item 2.4.5, inciso I", "ALERTA", "A nota de serviço não informa os cruzamentos (nome da "
                 "via e estaca): pontos baixos em cruzamento não verificados.", f"{PAV}, item 2.4.5, inciso I", fonte=fo)
        g = [num(e.get("cota_greide")) for e in est]
        for c in cruz or []:
            pos = posicoes.get(str(c.get("estaca")).strip())
            k = dist.index(pos) if pos in secoes else None
            onde = f"Ponto baixo no cruzamento com {c.get('via') or 'outra via'} (estaca {c.get('estaca')})"
            viz = []
            if k is not None and g[k] is not None and math.isfinite(g[k]):
                esq = dir_ = k
                while esq > 0 and g[esq - 1] == g[k]:
                    esq -= 1
                while dir_ + 1 < len(g) and g[dir_ + 1] == g[k]:
                    dir_ += 1
                viz = [g[j] for j in (esq - 1, dir_ + 1) if 0 <= j < len(g)]
                if esq != dir_ and len(viz) < 2:
                    viz.append(None)  # o patamar alcança uma extremidade sem cota além da borda
            if k is None or not all(x is not None and math.isfinite(x) for x in [g[k], *viz]):
                item(sec, f"{nome}: item 2.4.3, inciso I", "ALERTA",
                     onde + ": inconclusivo por falta de cota de greide válida no cruzamento, em estaca vizinha ou na borda do patamar.",
                     f"{PAV}, item 2.4.3, inciso I", fonte=fo)
                continue
            if viz and all(g[k] < x for x in viz):
                if c.get("captacao") is True:
                    item(sec, f"{nome}: item 2.4.3, inciso I", "OK", onde + " com captação pluvial.")
                elif c.get("captacao") is False:
                    item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", onde + " sem captação pluvial indicada; é "
                         "obrigatório locar uma captação (boca de lobo).", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
                else:
                    item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", onde + ": confirme a captação pluvial "
                         "existente ou projetada.", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        # volumes
        for lado in ("corte", "aterro"):
            decl = num(v.get(f"volume_{lado}_m3"))
            areas = [num(e.get(f"area_{lado}_m2")) for e in est]
            calc = volume_semidistancia(dist, areas) if not conflitos and len(est) > 1 and None not in areas else None
            linha[f"{lado.capitalize()} declarado (m³)"], linha[f"{lado.capitalize()} semi-distância (m³)"] = decl, calc and round(calc, 2)
            if decl is None and calc == 0:
                volumes[lado].append(0)
                sem_volume[lado] += 1
                continue                           # todas as seções sem área de corte (ou de aterro): nada a informar
            volumes[lado].append(decl)
            if decl is None:
                item(sec, f"{nome}: item 3.2", "VERIFICAR", f"Volume de {lado} da rua não encontrado nos documentos "
                     "analisados" + (f" (pela semi-distância: {fmt(calc, 1)} m³)" if calc else "") + ".",
                     f"{PAV}, item 3.2", fonte=fo)
            elif not conflitos and len(est) > 1 and None in areas:
                item(sec, nome, "ALERTA", f"Volume de {lado}: faltam as áreas das seções para conferir o volume declarado.",
                     fonte=fo)
            elif calc is not None and abs(decl - calc) > 0.5 and diverge(decl, calc):
                item(sec, f"{nome}: item 2.4.5, inciso II", "VERIFICAR", f"Volume de {lado} declarado de {fmt(decl, 1)} m³; "
                     f"pelas áreas das seções da nota de serviço (método da semi-distância), {fmt(calc, 1)} m³.",
                     f"{PAV}, item 2.4.5, inciso II", fonte=fo)
        linha["Fonte"] = fo
        sec["tabela"].append(linha)
    if len(vias) > 1:
        for lado in ("corte", "aterro"):
            tot = num(t.get(f"total_{lado}_m3"))
            soma = volumes[lado]
            if tot is None and sem_volume[lado] == len(vias):
                continue                           # nenhuma rua tem esse volume: nada a totalizar
            if tot is None:
                item(sec, "Todas as ruas: item 3.2", "VERIFICAR", f"Volume total de {lado} de todas as ruas não encontrado "
                     "nos documentos analisados.", f"{PAV}, item 3.2")
            elif None not in soma and diverge(tot, sum(soma), 0.01):
                item(sec, "Todas as ruas: item 3.2", "VERIFICAR", f"Total de {lado} declarado de {fmt(tot, 1)} m³; a soma das "
                     f"ruas dá {fmt(sum(soma), 1)} m³.", f"{PAV}, item 3.2")


def pendencias(conf):
    """Textos curtos dos apontamentos VERIFICAR (vão para a revisão das pendências da análise técnica)."""
    out = []
    for s in conf.secoes:
        # 2026-11-22.6: estas seções e suas falhas ficam na conferência para o analista.
        if s["id"].removeprefix("falha_") in {"bueiros", "dissipadores", "canais", "lencol", "lençol"}:
            continue
        for it in s["itens"]:
            if it["status"] == "VERIFICAR":
                out.append(f"🧮 {it['ref']}: {it['texto']}" + (f" ({it['base']})" if it["base"] else ""))
    return out


def folha_indisponivel(folha):
    return str(folha.get("resultado", "")).strip().casefold() == "não verificada"


def gravar_xlsx(conf, arq, entrada):
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return False
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resumo"
    cor = {"VERIFICAR": "F8CBAD", "ALERTA": "FFE699", "INTERNO": "BDD7EE", "OK": "C6EFCE"}
    ids = {x["id"] for x in conf.secoes}
    so_pav = bool(ids) and ids <= {"pavimento", "terraplenagem"}
    ws.append(["Conferência dos cálculos " + ("de pavimentação e terraplenagem" if so_pav else "do projeto"), f"versão {VERSAO}",
               datetime.now().strftime("%d/%m/%Y %H:%M")])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Processo", entrada.get("processo", "")])
    base = [] if so_pav else [LEI, DIR, PORT]
    if ids & {"pavimento", "terraplenagem"}:
        base += [PAV, DNER]
    ws.append(["Base", "; ".join(base) + ("" if so_pav else ". O Apêndice 9 é regra interna: só aviso ao analista.")])
    ws.append([])
    ws.append(["Seção", "Referência", "Situação", "Apontamento", "Base", "Tipo"])
    for c in ws[5]:
        c.font = Font(bold=True)
    for s in conf.secoes:
        for it in s["itens"]:
            ws.append([s["titulo"], it["ref"], it["status"], it["texto"], it["base"], it["tipo"]])
            ws.cell(ws.max_row, 3).fill = PatternFill("solid", fgColor=cor.get(it["status"], "FFFFFF"))
    for col, larg in zip("ABCDEF", (34, 22, 12, 80, 50, 14)):
        ws.column_dimensions[col].width = larg
    for row in ws.iter_rows(min_row=6):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for s in conf.secoes:
        if not s["tabela"]:
            continue
        w = wb.create_sheet(s["id"].capitalize()[:31])
        cab = list(dict.fromkeys(k for linha in s["tabela"] for k in linha))
        w.append(cab)
        for c in w[1]:
            c.font = Font(bold=True)
            c.alignment = Alignment(wrap_text=True)
        recobrimento = cab.index("Recobrimento (m)") + 1 if "Recobrimento (m)" in cab else None
        for linha in s["tabela"]:
            w.append([linha.get(k) for k in cab])
            if recobrimento is not None:
                w.cell(w.max_row, recobrimento).number_format = "0.00"
        for i in range(1, len(cab) + 1):
            w.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 14
    if conf.pranchas:
        w = wb.create_sheet("Pranchas")
        w.append(["Folhas registradas", len(conf.pranchas), "Conferidas",
                  sum(not folha_indisponivel(f) for f in conf.pranchas)])
        campos = ("documento", "folha", "titulo", "conferido", "resultado", "observacao")
        w.append(["Documento", "Folha", "Título", "Conferido", "Resultado", "Observação"])
        for folha in conf.pranchas:
            w.append([folha.get(c) for c in campos])
        for c in w[2]:
            c.font = Font(bold=True)
        for col, larg in zip("ABCDEF", (36, 12, 30, 46, 20, 55)):
            w.column_dimensions[col].width = larg
        for linha in w.iter_rows(min_row=3):
            for c in linha:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    p = wb.create_sheet("Parâmetros")
    p.append(["Parâmetro", "Valor", "Base"])
    for linha in (("IDF de Goiânia: b, c, B1, B2", "0,974711; 24,8; 56,7928; 64,3044", f"{DIR}, 4.9.2.2"),
                  ("Tráfego na carga estimada do tubo", "Roda de 75 kN sob a via ou com posição desconhecida",
                   "Premissa da estimativa de Marston–Spangler"),
                  ("Equação 1 (1 ≤ T ≤ 8) / Equação 2 (8 < T ≤ 100)", "automática pelo T", f"{LEI}, art. 15, IV"),
                  ("T galerias / bueiros / pontes / canal / vertedouro", "2 / 10 / 25 / 10 / 10 anos", f"{LEI}, art. 15, I"),
                  ("C novos projetos / Macrozona Construída", "0,50 / 0,70", f"{LEI}, art. 15, II"),
                  ("C pré-desenvolvimento (tc ≤ 5 / > 5 min)", "0,20 / 0,15", f"{LEI}, art. 15, V, a"),
                  ("T do reservatório (Kc ≤ 1,2 / > 1,2)", "20 / 10 anos", f"{LEI}, art. 15, V, b"),
                  ("CN novos / Macrozona Construída", "86 / 90", f"{PORT}, art. 2º"),
                  ("tc inicial", "5 a 10 min", f"{DIR}, 4.9 VI"),
                  ("Velocidade concreto / PVC / sarjeta", "0,75 a 5,00 / ≤ 7,5 / ≤ 3 m/s", f"{DIR}, 4.9 III"),
                  ("n concreto / PVC / celular / asfalto", "0,013–0,015 / 0,009 / 0,014–0,017 / 0,016", f"{DIR}, 4.9 IV"),
                  ("Recobrimento mínimo", "1,0 m", f"{DIR}, 4.9 V"), ("h/D máximo", "0,82", f"{DIR}, 4.9.5 III"),
                  ("DN mínimo (ramais)", "400 mm", f"{DIR}, 4.4.2"), ("Distância entre PVs", "≤ 150 m", f"{DIR}, 4.5.4"),
                  ("Lâmina teórica na sarjeta", "15 cm", f"{DIR}, 4.9.3 III"),
                  ("Vazão que passa pelas BL", "≤ 50% da capacidade de uma BL", f"{DIR}, 4.9.4 I"),
                  ("N mínimo (10 anos): expressa / arterial pesado / arterial meio pesado / coletora / local com / sem passagem",
                   "10⁷ / 5×10⁶ / 10⁶ / 10⁶ / 10⁵ / 10⁴", f"{PAV}, 2.2.3 a 2.2.7"),
                  ("CBR subleito / sub-base / base local, coletora-arterial, expressa", "≥ 8 / ≥ 20 / ≥ 40, 60, 80 %", f"{PAV}, 2.3 III"),
                  ("Espessura mínima de camada (exceto revestimento)", "15 cm", f"{PAV}, 2.3 II"),
                  ("K: CBUQ / PMQ / PMF / penetração / granular", "2,00 / 1,70 / 1,40 / 1,20 / 1,00", f"{DNER}, Tabela 6"),
                  ("Revestimento mínimo por N", "TS / 5,0 / 7,5 / 10,0 / 12,5 cm", f"{DNER}, Tabela 7"),
                  ("H (ábaco)", "retas do ábaco lidas na figura, interpoladas em log N e log CBR (margem de 5%)", f"{DNER}, item 8, Fig. 2"),
                  ("Inclinação transversal", "≥ 2% (recomendado 3%)", f"{PAV}, 2.4.4 I"),
                  ("Rampa máxima / corte-aterro no subleito / K de curva vertical", "9% / 50 cm / ≥ 8", f"{PAV}, 2.4.3"),
                  ("Volumes de terraplenagem", "método da semi-distância", f"{PAV}, 2.4.5 II"),
                  ("Ponto baixo em cruzamento", "captação pluvial obrigatória", f"{PAV}, 2.4.3 I"),
                  ("Quantidades por rua: corte, aterro, sub-base, base, revestimento", "por rua e total; camadas = "
                   "extensão × largura × espessura", f"{PAV}, 3.1 e 3.2")):
        p.append(list(linha))
    for col, larg in zip("ABC", (46, 40, 40)):
        p.column_dimensions[col].width = larg
    for aba in wb:
        for linha in aba:
            for celula in linha:
                if celula.data_type == "f":
                    celula.data_type = "s"
    wb.save(arq)
    return True


def conferir(entrada):
    entrada = nas_unidades(entrada)
    conf = Conferencia()
    pranchas = entrada.get("pranchas")
    if isinstance(pranchas, list):
        conf.pranchas = [f for f in pranchas if isinstance(f, dict)]
    for nome, fn, chave in (("rede", conferir_rede, "rede"), ("sarjetas", conferir_sarjetas, "sarjetas"),
                            ("reservatório", conferir_reservatorio, None), ("HUT", conferir_hut, None),
                            ("lançamentos", conferir_lancamentos, None), ("bueiros", conferir_bueiros, "bueiros"),
                            ("dissipadores", conferir_dissipadores, "dissipadores"), ("canais", conferir_canais, "canais"),
                            ("pavimento", conferir_pavimento, "pavimento"), ("lençol", conferir_lencol, "pavimento"),
                            ("terraplenagem", conferir_terraplenagem, "terraplenagem")):
        if chave and not entrada.get(chave):
            continue
        try:
            fn(conf, entrada)
        except Exception as e:                  # uma seção que falha não derruba as outras
            sec = conf.secao(f"falha_{nome}", f"Conferência — {nome}")
            item(sec, nome, "VERIFICAR", f"A conferência da seção {nome} falhou ({type(e).__name__}: {e}); confira os "
                 "dados dessa seção.")
    cont = {}
    for s in conf.secoes:
        for it in s["itens"]:
            cont[it["status"]] = cont.get(it["status"], 0) + 1
    return {"versao": VERSAO, "gerado_em": datetime.now().isoformat(timespec="minutes"),
            "processo": entrada.get("processo", ""), "contagem": cont, "secoes": conf.secoes,
            "pendencias": pendencias(conf), "fontes": entrada.get("fontes", []),
            "nao_encontrado": entrada.get("nao_encontrado", []), "pranchas": conf.pranchas}, conf


def rodar(caminho):
    p = Path(caminho)
    arq = p / "calculos_entrada.json" if p.is_dir() else p
    entrada = json.loads(arq.read_text(encoding="utf-8"))
    res, conf = conferir(entrada)
    gravar_atomico(arq.parent / "conferencia_calculos.json", json.dumps(res, ensure_ascii=False, indent=1))
    gravar_xlsx(conf, arq.parent / "conferencia_calculos.xlsx", entrada)
    return res


# ------------------------------------------------------------------ testes das contas
def _teste():
    erros = []

    def perto(a, b, tol, nome):
        if abs(a - b) > tol:
            erros.append(f"{nome}: {a} ≠ {b}")
    perto(intensidade(2, 10), 124.931, 0.01, "IDF eq. 1 (T=2, t=10)")            # planilha-modelo da GEREST
    perto(intensidade(50, 10), 64.3044 * 50 ** 0.1471 / 34.8 ** 0.974711 * 60, 1e-9, "IDF eq. 2")
    perto(q_plena(0.4, 0.013, 0.012) * 1000, 228.134, 0.01, "Q plena DN 400")      # planilha-modelo
    perto(lamina_de(0.912700926) * 100, 75.06, 0.1, "h/D")                          # planilha-modelo (tabela a cada 1%)
    perto(QQ_MAX, 1.0757, 0.0005, "Q/Qp máximo")
    perto(q_sarjeta(0.15, 0.01, 3.0, 1.0) / (0.15 ** (8 / 3) * 0.1), 10.288, 0.01, "sarjeta 10,288")
    perto(q_sarjeta(0.13, 0.02, 3.0, 0.016) * 1000, 394.507, 0.05, "sarjeta da planilha-modelo")
    ent = {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10},
           "rede": [{"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50, "cota_terreno_mont": 800, "cota_terreno_jus": 799,
                     "cota_fundo_mont": 798.5, "cota_fundo_jus": 797.9, "dn": 400, "area_ha": 1.2},
                    {"pv_mont": "PV3", "pv_jus": "PV2", "extensao": 40, "cota_terreno_mont": 800.2, "cota_terreno_jus": 799,
                     "cota_fundo_mont": 798.7, "cota_fundo_jus": 798.0, "dn": 400, "area_ha": 0.8},
                    {"pv_mont": "PV2", "pv_jus": "PV4", "extensao": 60, "cota_terreno_mont": 799, "cota_terreno_jus": 797.5,
                     "cota_fundo_mont": 797.8, "cota_fundo_jus": 796.6, "dn": 600, "area_ha": 1.0, "q_proj_ls": 350}]}
    res, conf = conferir(ent)
    tab = {x["Trecho"]: x for x in conf.secoes[0]["tabela"]}
    perto(tab["PV2→PV4"]["Q norma (L/s)"], 514.709, 0.2, "Q acumulada na confluência")     # planilha-modelo
    perto(tab["PV2→PV4"]["tc montante (min)"], 10.4049, 0.01, "tc na confluência")
    perto(tab["PV2→PV4"]["V (m/s)"], 3.2009, 0.01, "V parcialmente cheia")
    perto(h_dner(1e6, 8), 43.6, 1.0, "ábaco DNER 667 (N 10⁶, CBR 8)")
    perto(volume_semidistancia([0, 20, 40], [2, 4, 0]), 100, 1e-9, "semi-distância")
    r = hut_vazao(1.0, 30, 86, 10, 36)
    perto(r["vol_mm"], r["Pe"], 0.03 * r["Pe"], "HUT fecha o volume")
    print("Conferência das contas:", "OK" if not erros else "FALHOU")
    for e in erros:
        print("  -", e)
    return not erros


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--teste":
        sys.exit(0 if _teste() else 1)
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    r = rodar(sys.argv[1])
    print(json.dumps({"contagem": r["contagem"], "pendencias": len(r["pendencias"])}, ensure_ascii=False))
