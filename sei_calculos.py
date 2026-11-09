#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Conferência dos cálculos de um processo de projeto pelas normas de Goiânia: drenagem (rede de galerias,
sarjetas e bocas de lobo, reservatório de detenção e hidrograma unitário triangular), pavimentação
(tráfego mínimo por classe, CBR, camadas e inequações do DNER 667) e terraplenagem (rampas, cortes e
aterros no subleito, curvas verticais e volumes pela semi-distância).

O Claude Code tira os dados dos PDFs do processo (memorial, planilhas, tabelas do projeto) e grava
<pasta do processo>/calculos_entrada.json. Este script refaz as contas e grava, na mesma pasta:
  conferencia_calculos.json   apontamentos (o robô leva à revisão das pendências)
  conferencia_calculos.xlsx   planilha da conferência, trecho a trecho, para o analista

Base: Lei Municipal nº 9.511/2014 (art. 15), Diretrizes de Microdrenagem (2010), Portaria SEINFRA
nº 043/2021 (HUT), Diretrizes de Pavimentação (2010) e, no método que ela recomenda, DNER 667. Onde a norma é omissa, bibliografia citada no próprio apontamento. O Apêndice 9
(tipologias de lançamento) é regra INTERNA: gera só aviso ao analista, nunca fundamento.

Uso:  python sei_calculos.py <pasta do processo>      (ou o caminho do calculos_entrada.json)
      python sei_calculos.py --teste                   (confere as contas com valores conhecidos)
"""
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path

# 2026-11-09.1: auditoria T16 (rampa 9% exata, Reforço do subleito, unidades por sufixo, milhar, diverge 0, guardas e try por seção)
VERSAO = "2026-11-09.1"
G = 9.81

# ------------------------------------------------------------------ parâmetros normativos de Goiânia
IDF_GOIANIA = {"b": 0.974711, "c": 24.8, "B1": 56.7928, "B2": 64.3044}   # Diretrizes 4.9.2.2
IDF_ALFA, IDF_BETA, IDF_GAMA, IDF_DELTA = 0.1471, 0.22, 0.09, 0.6274

LEI = "Lei Municipal nº 9.511/2014 (Controle de Águas Pluviais e Drenagem Urbana)"
DIR = "Diretrizes Básicas de Elaboração de Projetos de Microdrenagem (2010)"
PORT = "Portaria SEINFRA nº 043/2021 (HUT para OAC e OAE)"
AP9 = "Apêndice 9 – Tipologias de lançamento (regra interna da GEREST)"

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
FATOR_DN_EXTERNO = 1.2                               # parede do tubo de concreto (NBR 8890), aproximado


def num_unidade(v, padrao=None):
    """(valor, unidade vista) de um campo do JSON: "1,25", "1.250,5", "1,250.50", "1.000.000", "125 mm", "0,25%",
    "−3" (U+2212). A unidade é "%", "mm", "cm", "m" ou "" (sem unidade; m² e m³ contam como "")."""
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
            un = suf if suf in ("mm", "cm", "m", "%") else ""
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
    """Manning a seção plena (m³/s)."""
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
        item(sec, "TR", "ALERTA", f"O projeto não informa o período de retorno; a conferência usa T = {t_norma} anos.",
             f"{LEI}, art. 15, I")
    elif T < t_norma:
        item(sec, "TR", "VERIFICAR", f"Período de retorno de {fmt(T, 0)} anos, menor que o mínimo de {t_norma} anos "
             f"para {estrutura}s.", f"{LEI}, art. 15, I")
    else:
        item(sec, "TR", "OK", f"Período de retorno de {fmt(T, 0)} anos (mínimo {t_norma}).", f"{LEI}, art. 15, I")
    C = num(par.get("C"))
    if estrutura == "galeria":
        if C is None:
            item(sec, "C", "ALERTA", f"O projeto não informa o coeficiente de escoamento; a conferência usa C = "
                 f"{fmt(c_norma)}.", f"{LEI}, art. 15, II")
        elif C + 1e-9 < c_norma:
            item(sec, "C", "VERIFICAR", f"Coeficiente de escoamento {fmt(C)} menor que {fmt(c_norma)} "
                 f"({'Macrozona Construída' if macro else 'novos projetos urbanísticos'}).", f"{LEI}, art. 15, II")
        else:
            item(sec, "C", "OK", f"Coeficiente de escoamento {fmt(C)} (norma: {fmt(c_norma)}).", f"{LEI}, art. 15, II")
        if not macro and C is not None and abs(C - C_NOVO) < 1e-9:
            item(sec, "C", "ALERTA", "Confirme que o empreendimento não está na Macrozona Construída (lá o C é 0,70).",
                 f"{LEI}, art. 15, II")
    tc0 = num(par.get("tc_inicial"))
    if estrutura == "galeria":
        if tc0 is None:
            item(sec, "tc inicial", "ALERTA", "O projeto não informa o tempo de concentração inicial; a conferência "
                 "usa 10 min.", f"{DIR}, item 4.9, VI")
        elif not CRIT["tc0_min"] <= tc0 <= CRIT["tc0_max"]:
            item(sec, "tc inicial", "VERIFICAR", f"Tempo de concentração inicial de {fmt(tc0, 1)} min, fora da faixa de "
                 "5 a 10 min.", f"{DIR}, item 4.9, VI")
    idf = par.get("idf") or {}
    for k, v in IDF_GOIANIA.items():
        d = num(idf.get(k))
        if d is not None and abs(d - v) / v > 0.001:
            item(sec, f"IDF {k}", "VERIFICAR", f"Parâmetro {k} da equação de chuva = {d}; o de Goiânia é {v}.",
                 f"{DIR}, item 4.9.2.2; {LEI}, art. 15, IV")
    eq = num(par.get("equacao"))
    if eq and T and int(eq) != equacao_norma(T):
        item(sec, "IDF", "VERIFICAR", f"Equação {int(eq)} usada com T = {fmt(T, 0)} anos; para esse período vale a "
             f"Equação {equacao_norma(T)}.", f"{LEI}, art. 15, IV")
    return {"T": max(T or 0, t_norma) if T else t_norma, "C": c_norma if C is None else max(C, c_norma),
            "tc0": tc0 if tc0 and CRIT["tc0_min"] <= tc0 <= CRIT["tc0_max"] else 10.0,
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
             "linhas": int(num(t.get("linhas"), 1) or 1), "A": num(t.get("area_ha"), 0.0) or 0.0,
             "c": num(t.get("c")), "n_proj": num(t.get("n")), "q_proj": num(t.get("q_proj_ls")),
             "v_proj": num(t.get("v_proj")), "hd_proj": None, "i_proj": None,
             "tc_proj": num(t.get("tc_proj")), "A_acum": num(t.get("area_acum_ha")), "fonte": t.get("fonte", "")}
        # unidade escrita no campo vale mais que o limiar (sem unidade: DN > 5 = mm; h/D > 1,5 e i > 0,3 = %)
        dn, un = num_unidade(t.get("dn"))
        r["dn"] = dn / 1000 if un == "mm" else dn / 100 if un == "cm" else dn / 1000 if un == "" and dn and dn > 5 else dn
        hd, un = num_unidade(t.get("hd_proj"))
        r["hd_proj"] = hd / 100 if hd is not None and (un == "%" or (un == "" and hd > 1.5)) else hd
        i, un = num_unidade(t.get("declividade"))
        r["i_proj"] = i / 100 if i is not None and (un == "%" or (un == "" and i > 0.3)) else i
        r["ref"] = f"{r['pv_mont']}→{r['pv_jus']}"
        trechos.append(r)
    if not trechos:
        return sec
    try:
        ordem, chegam = ordenar_trechos(trechos)
    except ValueError as e:
        item(sec, "rede", "VERIFICAR", f"Não foi possível ordenar a rede: {e}.")
        return sec
    for k in ordem:
        t = trechos[k]
        ref = t["ref"]
        afl = [trechos[a] for a in chegam.get(t["pv_mont"], [])]
        if not t["A"] and t["A_acum"]:              # o projeto só trouxe a área acumulada
            t["A"] = max(0.0, t["A_acum"] - sum(a["sA"] for a in afl))
        c_norma = max(t["c"] or par["C"], par["C"])
        c_proj = t["c"] if t["c"] is not None else par["C_proj"]
        t["sca"] = t["A"] * c_norma + sum(a["sca"] for a in afl)
        t["sca_p"] = t["A"] * c_proj + sum(a["sca_p"] for a in afl)
        t["sA"] = t["A"] + sum(a["sA"] for a in afl)
        t["tc"] = max([a["tc_j"] for a in afl], default=par["tc0"])
        t["tc_p"] = max([a["tc_j_p"] for a in afl], default=par["tc0_proj"])
        t["i"] = intensidade(par["T"], t["tc"])
        t["Q"] = t["i"] * t["sca"] / 0.36 / 1000            # m³/s pela norma
        i_p = intensidade(par["T_proj"], t["tc_p"], par["idf_proj"], par["eq_proj"])
        t["Q_p"] = i_p * t["sca_p"] / 0.36 / 1000            # m³/s com os parâmetros do próprio projeto
        if not t["sA"] and t["q_proj"]:      # sem área na rede (saída de reservatório): vale a vazão declarada (21/10/2026)
            t["Q"] = t["Q_p"] = t["q_proj"] / 1000
            t["sem_area"] = True
            item(sec, ref, "ALERTA", f"Trecho sem área de contribuição na rede (saída de reservatório ou vazão externa): "
                 f"conferido com a vazão declarada ({fmt(t['q_proj'], 1)} L/s), que não vem do Método Racional.")
        dados_ok = all(t[x] is not None for x in ("L", "cf_m", "cf_j", "dn"))
        if not dados_ok:
            item(sec, ref, "ALERTA", "Faltam dados do trecho (extensão, cotas de fundo ou DN) no processo; trecho não "
                 "verificado.")
            t.update({"I": None, "Qp": None, "hd": None, "V": None, "tc_j": t["tc"], "tc_j_p": t["tc_p"]})
            continue
        L, dn = t["L"], t["dn"]
        I = (t["cf_m"] - t["cf_j"]) / L if L else 0
        t["I"] = I
        nmin, nmax = N_MANNING.get(t["mat"], N_MANNING["CONCRETO"])
        n = t["n_proj"] if t["n_proj"] else nmin
        if t["n_proj"] and t["n_proj"] + 1e-9 < nmin:
            item(sec, ref, "VERIFICAR", f"n de Manning {fmt(t['n_proj'], 3)} menor que o de {t['mat'].lower()} "
                 f"({fmt(nmin, 3)}" + (f" a {fmt(nmax, 3)})" if nmax != nmin else ")") + ".", f"{DIR}, item 4.9, IV")
            n = nmin
        t["n"] = n
        if I <= 0:
            item(sec, ref, "VERIFICAR", f"Declividade nula ou negativa (fundo {fmt(t['cf_m'], 3)} → {fmt(t['cf_j'], 3)}).",
                 "Manning (escoamento por gravidade)", "bibliografia")
            t.update({"Qp": 0, "hd": None, "V": 0, "tc_j": t["tc"], "tc_j_p": t["tc_p"]})
            continue
        if t["i_proj"] is not None and abs(t["i_proj"] - I) > 0.0005 + 0.02 * I:
            item(sec, ref, "VERIFICAR", f"Declividade declarada {fmt(t['i_proj'] * 100, 2)}% não confere com as cotas de "
                 f"fundo e a extensão ({fmt(I * 100, 2)}%).", "conta: i = (CF montante − CF jusante) / L", "bibliografia")
        Qp = q_plena(dn, n, I, t["linhas"])
        t["Qp"] = Qp
        qq = t["Q"] / Qp if Qp else 99
        y = lamina_de(qq)
        t["hd"] = y
        if y is None:
            V = velocidade(dn, n, I, 1.0)
            item(sec, ref, "VERIFICAR", f"Galeria em SOBRECARGA: Q = {fmt(t['Q'] * 1000, 0)} L/s maior que a capacidade "
                 f"máxima ({fmt(Qp * QQ_MAX * 1000, 0)} L/s).", f"{DIR}, item 4.9.5, II e III")
        else:
            V = velocidade(dn, n, I, y)
            if y > CRIT["hd_max"] + 1e-6:
                item(sec, ref, "VERIFICAR", f"Lâmina h/D = {fmt(y * 100, 0)}%, acima de 82%.", f"{DIR}, item 4.9.5, III")
        t["V"] = V
        vmax = CRIT["v_max_pvc"] if t["mat"] in ("PVC", "PEAD") else CRIT["v_max_concreto"]
        if V < CRIT["v_min"] and t["Q"] > 0:
            item(sec, ref, "VERIFICAR", f"Velocidade {fmt(V)} m/s abaixo de 0,75 m/s.", f"{DIR}, item 4.9, III")
        if V > vmax:
            item(sec, ref, "VERIFICAR", f"Velocidade {fmt(V)} m/s acima de {fmt(vmax, 1)} m/s.", f"{DIR}, item 4.9, III")
        t["tc_j"] = t["tc"] + (L / V / 60 if V > 0 else 0)
        Vp_ = velocidade(dn, n, I, lamina_de(min(t["Q_p"] / Qp, QQ_MAX)) or Y_QMAX) if Qp else 0
        t["tc_j_p"] = t["tc_p"] + (L / Vp_ / 60 if Vp_ > 0 else 0)
        if dn + 1e-9 < CRIT["dn_min"]:
            item(sec, ref, "VERIFICAR", f"DN {fmt(dn * 1000, 0)} mm menor que 400 mm.", f"{DIR}, item 4.4.2")
        if L > CRIT["dist_pv"]:
            item(sec, ref, "VERIFICAR", f"Extensão de {fmt(L, 1)} m entre PVs, acima de 150 m.", f"{DIR}, item 4.5.4")
        if t["ct_m"] is not None and t["ct_j"] is not None:
            pm, pj = t["ct_m"] - t["cf_m"], t["ct_j"] - t["cf_j"]
            t["prof"] = (pm, pj)
            final = not any(x["pv_mont"] == t["pv_jus"] for x in trechos)
            if final and pj < pm:            # chega ao lançamento: a saída pode ser rasa; avisa, não reprova (21/10/2026)
                rec_j = pj - dn * FATOR_DN_EXTERNO
                if rec_j + 1e-6 < CRIT["recobrimento"]:
                    item(sec, ref, "ALERTA", f"Na chegada ao lançamento ({t['pv_jus']}), profundidade de {fmt(pj)} m "
                         f"(recobrimento {fmt(rec_j)} m): confira a estrutura de lançamento e a proteção do tubo.",
                         f"{DIR}, itens 4.7 e 4.9, V")
                pj = pm
            rec = min(pm, pj) - dn * FATOR_DN_EXTERNO
            t["rec"] = rec
            if min(pm, pj) < 0:
                item(sec, ref, "VERIFICAR", "Cota de fundo acima da cota do terreno.", "conta das cotas", "bibliografia")
            elif rec + 1e-6 < CRIT["recobrimento"] and t.get("sem_area"):   # sai do fundo do reservatório
                item(sec, ref, "ALERTA", f"Saída de reservatório com recobrimento de {fmt(rec)} m (profundidade "
                     f"{fmt(min(pm, pj))} m): fora do leito da via a regra de 1,00 m não se aplica direto; confira a "
                     "proteção do tubo.", f"{DIR}, item 4.9, V")
            elif rec + 1e-6 < CRIT["recobrimento"]:
                item(sec, ref, "VERIFICAR", f"Recobrimento de {fmt(rec)} m, menor que 1,00 m (profundidade {fmt(min(pm, pj))} m "
                     f"menos o tubo de {fmt(dn * 1000, 0)} mm com a parede).", f"{DIR}, item 4.9, V")
            if max(pm, pj) > CRIT["prof_max"]:
                item(sec, ref, "ALERTA", f"Profundidade de {fmt(max(pm, pj))} m, acima de 5,0 m (alcance das escavadeiras "
                     "convencionais).", f"{DIR}, item 4.9.5, IV")
        for a in afl:
            if a.get("cf_j") is None or t["cf_m"] is None:
                continue
            if a["cf_j"] < t["cf_m"] - 0.005:
                item(sec, ref, "VERIFICAR", f"O afluente {a['ref']} chega ao PV {t['pv_mont']} com fundo ({fmt(a['cf_j'], 3)}) "
                     f"abaixo do fundo de saída ({fmt(t['cf_m'], 3)}).", "conta das cotas no PV", "bibliografia")
            if a.get("dn") and a["cf_j"] + a["dn"] < t["cf_m"] + dn - 0.005:
                item(sec, ref, "ALERTA", f"Geratriz superior do afluente {a['ref']} abaixo da geratriz do trecho de saída "
                     "(o afluente pode trabalhar afogado).",
                     "Tucci (org.), Drenagem Urbana, ABRH, 1995: concordância pela geratriz superior", "bibliografia")
            if a.get("dn") and dn + 1e-9 < a["dn"]:
                item(sec, ref, "VERIFICAR", f"DN de saída ({fmt(dn * 1000, 0)} mm) menor que o do afluente {a['ref']} "
                     f"({fmt(a['dn'] * 1000, 0)} mm).", "Tucci (org.), Drenagem Urbana, ABRH, 1995: diâmetros não "
                     "diminuem para jusante", "bibliografia")
            degrau = a["cf_j"] - t["cf_m"]
            if degrau > CRIT["degrau_pv"]:
                item(sec, ref, "ALERTA", f"Degrau de {fmt(degrau)} m no PV {t['pv_mont']}, acima de 2,0 m.", f"{DIR}, item 4.5.2")
        if t["q_proj"] is not None:
            qd = t["q_proj"] / 1000
            if diverge(qd, t["Q_p"]):
                extra = "" if not diverge(t["Q_p"], t["Q"]) else f"; pela norma: {fmt(t['Q'] * 1000, 1)} L/s"
                item(sec, ref, "VERIFICAR", f"Q declarada {fmt(t['q_proj'], 1)} L/s não confere com a conta pelos próprios "
                     f"parâmetros do projeto ({fmt(t['Q_p'] * 1000, 1)} L/s{extra}): erro de cálculo ou de área acumulada.",
                     "Método Racional: Q = C·i·A / 0,36 (L/s, mm/h, ha)", "bibliografia")
            if qd + 1e-9 < t["Q"] * (1 - CRIT["tol"]) and diverge(t["Q_p"], t["Q"]):   # só quando os parâmetros diferem
                item(sec, ref, "VERIFICAR", f"Q declarada {fmt(t['q_proj'], 1)} L/s menor que a vazão pela norma "
                     f"({fmt(t['Q'] * 1000, 1)} L/s).", f"{LEI}, art. 15; {DIR}, item 4.9.2")
        if t["v_proj"] is not None and t.get("V") and diverge(t["v_proj"], velocidade(dn, n, I, lamina_de(
                min(t["Q_p"] / Qp, QQ_MAX)) or Y_QMAX)):
            item(sec, ref, "ALERTA", f"Velocidade declarada {fmt(t['v_proj'])} m/s difere da calculada para a vazão do "
                 "projeto; confira se é a velocidade a seção plena.", f"{DIR}, item 4.9.5, V")
        if t["hd_proj"] is not None and y is not None and Qp:
            y_p = lamina_de(t["Q_p"] / Qp)
            if y_p is not None and abs(t["hd_proj"] - y_p) > 0.05:
                item(sec, ref, "VERIFICAR", f"h/D declarado {fmt(t['hd_proj'] * 100, 0)}% não confere com a vazão do projeto "
                     f"({fmt(y_p * 100, 0)}%).", "Manning, seção circular parcialmente cheia", "bibliografia")
    for t in (trechos[k] for k in ordem):
        sec["tabela"].append({
            "Trecho": t["ref"], "Extensão (m)": t["L"], "DN (mm)": t["dn"] and round(t["dn"] * 1000),
            "Material": t["mat"], "n": t.get("n"), "Declividade (%)": t.get("I") and round(t["I"] * 100, 3),
            "Área local (ha)": t["A"], "Σ Área (ha)": round(t["sA"], 4), "tc montante (min)": round(t["tc"], 2),
            "i (mm/h)": round(t["i"], 2), "Q norma (L/s)": round(t["Q"] * 1000, 1),
            "Q parâmetros do projeto (L/s)": round(t["Q_p"] * 1000, 1), "Q declarada (L/s)": t["q_proj"],
            "Q plena (L/s)": t.get("Qp") and round(t["Qp"] * 1000, 1),
            "h/D (%)": "SOBRECARGA" if t.get("Qp") and t.get("hd") is None else (t.get("hd") is not None and round(t["hd"] * 100, 1) or None),
            "V (m/s)": t.get("V") and round(t["V"], 2), "V declarada (m/s)": t["v_proj"],
            "Recobrimento (m)": t.get("rec") is not None and round(t["rec"], 2) or None,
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
        ref = f"{s.get('pv_mont', '')}→{s.get('pv_jus', '')} {s.get('lado', '')}".strip()
        A = num(s.get("area_ha"))
        decl = num(s.get("declividade_pct"))
        via = str(s.get("via") or "RUA").upper()
        if A is None or decl is None:
            item(sec, ref, "ALERTA", "Faltam a área de contribuição ou a declividade da sarjeta; trecho não verificado.")
            continue
        if A <= 0 or decl <= 0:
            item(sec, ref, "ALERTA", "Área ou declividade da sarjeta com valor inválido (zero ou negativo); trecho não "
                 "verificado.")
            continue
        tc = num(s.get("tc"), 10.0)
        Q = C * intensidade(T, tc) * A / 0.36 / 1000
        h = num(s.get("lamina"), CRIT["lamina_sarjeta"]) or CRIT["lamina_sarjeta"]
        if h > CRIT["lamina_sarjeta"] + 1e-6:
            item(sec, ref, "VERIFICAR", f"Lâmina teórica de {fmt(h * 100, 0)} cm, acima de 15 cm.", f"{DIR}, item 4.9.3, III")
            h = CRIT["lamina_sarjeta"]
        dt = num(s.get("decl_transv_pct"), CRIT["decl_transv"]) or CRIT["decl_transv"]
        qt = q_sarjeta(h, decl / 100, dt)
        F = fator_reducao(decl, via)
        if F is None:
            item(sec, ref, "ALERTA", f"Declividade de {fmt(decl)}% fora da faixa dos gráficos do fator de redução; confira "
                 "à parte.", f"{DIR}, item 4.9.3, VII (CETESB, 1986)")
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
            item(sec, ref, "VERIFICAR", f"Velocidade na sarjeta {fmt(V)} m/s, acima de 3 m/s.", f"{DIR}, item 4.9, III")
        nbl = num(s.get("n_bl"))
        cap = num(s.get("cap_bl_ls"))
        if qadm is not None and Q > qadm:
            if not nbl:
                item(sec, ref, "VERIFICAR", f"Q de {fmt(Q * 1000, 1)} L/s maior que a capacidade admissível da sarjeta "
                     f"({fmt(qadm * 1000, 1)} L/s) e não há boca de lobo no trecho.", f"{DIR}, item 4.9.4, I")
            elif cap is None:
                item(sec, ref, "ALERTA", "O projeto não informa a capacidade de engolimento das bocas de lobo: ela deve "
                     "ser calculada caso a caso.", f"{DIR}, item 4.9.4, III")
            else:
                passa = max(0.0, Q * 1000 - nbl * cap)
                if passa > CRIT["passa_bl"] * cap:
                    item(sec, ref, "VERIFICAR", f"Vazão que passa {'pela' if int(nbl) == 1 else 'pelas'} {int(nbl)} {'boca' if int(nbl) == 1 else 'bocas'} de lobo: {fmt(passa, 1)} L/s, acima "
                         f"de 50% da capacidade de uma boca de lobo ({fmt(cap, 1)} L/s).", f"{DIR}, item 4.9.4, I")
        qd = num(s.get("q_proj_ls"))
        if qd is not None and diverge(qd / 1000, Q):
            item(sec, ref, "ALERTA", f"Q declarada {fmt(qd, 1)} L/s difere da conferência ({fmt(Q * 1000, 1)} L/s).",
                 "Método Racional", "bibliografia")
        sec["tabela"].append({"Trecho": ref, "Via": via, "Área (ha)": A, "Declividade (%)": decl, "tc (min)": tc,
                              "Q (L/s)": round(Q * 1000, 1), "Capac. teórica (L/s)": round(qt * 1000, 1),
                              "Fator F": F and round(F, 3), "Capac. admissível (L/s)": qadm and round(qadm * 1000, 1),
                              "V (m/s)": round(V, 2), "BL no projeto": nbl, "Capac. BL (L/s)": cap,
                              "Q declarada (L/s)": qd, "Fonte": s.get("fonte", "")})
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
    A = num(r.get("area_ha"))
    C = num(r.get("c_pos"))
    tc = num(r.get("tc_min"))
    if A is None or C is None or tc is None:
        item(sec, "dados", "ALERTA", "Faltam a área, o C pós-ocupação ou o tc da bacia do reservatório; não verificado.")
        return sec
    if A <= 0:
        item(sec, "dados", "ALERTA", "Área da bacia do reservatório com valor inválido (zero ou negativo); não verificado.")
        return sec
    kc = num(r.get("kc"))
    per = num(r.get("perimetro_m"))
    if kc is None and per:
        kc = 0.28 * per / math.sqrt(A * 10000)
    T_proj = num(r.get("T"))
    if kc is None:
        T = T_proj or 20
        item(sec, "TR", "ALERTA", "Sem o índice de compacidade (Kc) da bacia, não dá para conferir o período de retorno.",
             f"{LEI}, art. 15, V, b")
    else:
        T = tr_por_kc(kc)
        if T_proj is not None and T_proj + 1e-9 < T:
            item(sec, "TR", "VERIFICAR", f"T = {fmt(T_proj, 0)} anos; com Kc = {fmt(kc)} a lei pede {T} anos.",
                 f"{LEI}, art. 15, V, b")
        else:
            item(sec, "TR", "OK", f"Kc = {fmt(kc)} → T = {T} anos" + (f" (projeto: {fmt(T_proj, 0)})" if T_proj else "") + ".",
                 f"{LEI}, art. 15, V, b")
        T = max(T, T_proj or 0)
    c_pre = 0.20 if tc <= 5 else 0.15
    i_tc = intensidade(T, tc)
    q_pre = c_pre * i_tc * A / 360
    q_pico = C * i_tc * A / 360
    cd, D, hu = num(r.get("cd_orificio"), 0.62), num(r.get("d_orificio")), num(r.get("profundidade_util"))
    qs_orif = None
    if D and hu:
        if D > 5:
            D /= 1000
        carga = hu - D / 2
        qs_orif = cd * math.pi * D * D / 4 * math.sqrt(2 * G * carga) if carga > 0 else 0
    qs_proj = num(r.get("qs_proj"))
    qs = qs_orif if qs_orif is not None else (qs_proj if qs_proj is not None else q_pre)
    if qs > q_pre * (1 + CRIT["tol"]):
        item(sec, "vazão de saída", "VERIFICAR", f"Vazão de saída {fmt(qs, 3)} m³/s maior que a de pré-desenvolvimento "
             f"({fmt(q_pre, 3)} m³/s, C = {fmt(c_pre)}).", f"{LEI}, art. 15, V, a; arts. 7º e 11")
    else:
        item(sec, "vazão de saída", "OK", f"Vazão de saída {fmt(qs, 3)} m³/s ≤ pré-desenvolvimento ({fmt(q_pre, 3)} m³/s).",
             f"{LEI}, art. 15, V, a")
    if qs_orif is not None and qs_proj is not None and diverge(qs_proj, qs_orif):
        item(sec, "vazão de saída", "VERIFICAR", f"Qsaída declarada {fmt(qs_proj, 3)} m³/s não confere com a descarga de "
             f"fundo Q = Cd·A·√(2gh) ({fmt(qs_orif, 3)} m³/s, h ao centro do orifício).", "Porto, Hidráulica Básica, "
             "EESC-USP: orifício afogado/livre", "bibliografia")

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
    if vd is not None and vd + 1e-6 < v_lei * (1 - CRIT["tol"]):
        item(sec, "volume", "VERIFICAR", f"Volume do projeto {fmt(vd, 1)} m³ menor que o necessário para a vazão de saída "
             f"adotada (q_s = {fmt(min(qs, q_pre) * 1000, 1)} L/s, ≤ Q_pré = {fmt(q_pre * 1000, 1)} L/s): "
             f"{fmt(v_lei, 1)} m³; chuva crítica de {td_lei} min.",
             f"{LEI}, art. 15, V; Aron e Kibler (1990), em Tucci (org.), Drenagem Urbana, ABRH, 1995", "norma")
    elif vd is not None:
        item(sec, "volume", "OK", f"Volume do projeto {fmt(vd, 1)} m³ ≥ necessário ({fmt(v_lei, 1)} m³).",
             "Aron e Kibler (1990)", "bibliografia")
    z = num(r.get("talude_z"), 0) or 0
    b0, L_proj = num(r.get("largura_fundo")), num(r.get("comprimento_proj"))
    if hu and b0:
        c_nec = (v_lei - z * hu * hu * b0 - 4 / 3 * z * z * hu ** 3) / (hu * b0 + z * hu * hu)
        if L_proj is not None and L_proj + 1e-6 < c_nec * (1 - CRIT["tol"]):
            item(sec, "geometria", "VERIFICAR", f"Comprimento de fundo {fmt(L_proj)} m menor que o necessário ({fmt(c_nec)} m) "
                 "para o volume.", "V = h·L·C + z·h²·(L + C) + (4/3)·z²·h³ (tronco de pirâmide)", "bibliografia")
    bv, Hv, cdv = num(r.get("vertedouro_largura")), num(r.get("vertedouro_carga")), num(r.get("vertedouro_cd"), 1.71)
    if bv and Hv:
        qv = cdv * bv * Hv ** 1.5
        q_afl = C * intensidade(TR_NORMA["vertedouro"], tc) * A / 360
        if qv + qs < q_afl:
            item(sec, "vertedouro", "VERIFICAR", f"Vertedouro escoa {fmt(qv, 3)} m³/s; com a saída de fundo não passa a cheia "
                 f"de T = {TR_NORMA['vertedouro']} anos ({fmt(q_afl, 3)} m³/s).", f"{LEI}, art. 15, I (vertedouro)")
        qvd = num(r.get("q_vertedouro_proj"))
        if qvd is not None and diverge(qvd, qv):
            item(sec, "vertedouro", "VERIFICAR", f"Q do vertedouro declarada {fmt(qvd, 3)} m³/s não confere com Q = Cd·b·H^1,5 "
                 f"({fmt(qv, 3)} m³/s).", "Porto, Hidráulica Básica: vertedouro de soleira espessa", "bibliografia")
    sec["tabela"].append({"Área (ha)": A, "C pós": C, "tc (min)": tc, "Kc": kc and round(kc, 3), "T (anos)": T,
                          "C pré": c_pre, "Q pico pós (m³/s)": round(q_pico, 4), "Q pré (m³/s)": round(q_pre, 4),
                          "Q saída (m³/s)": round(qs, 4), "V com a saída do projeto (m³)": round(v_proj_q, 1),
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
    A, L, dH = num(h.get("area_km2")), num(h.get("talvegue_km")), num(h.get("desnivel_m"))
    estrutura = "ponte" if str(h.get("estrutura", "")).lower().startswith(("pont", "oae")) else "bueiro"
    macro = bool(h.get("macrozona_construida"))
    cn_norma = CN_MACROZONA if macro else CN_NOVO
    CN = num(h.get("CN"))
    if CN is None:
        item(sec, "CN", "ALERTA", f"O projeto não informa o CN; a conferência usa {cn_norma}.", f"{PORT}, art. 2º")
    elif abs(CN - cn_norma) > 0.5:
        item(sec, "CN", "VERIFICAR", f"CN = {fmt(CN, 0)}; a portaria fixa {cn_norma} "
             f"({'Macrozona Construída' if macro else 'novos projetos urbanísticos'}).", f"{PORT}, art. 2º")
    metodo = str(h.get("metodo") or "").upper()
    if metodo and "HUT" not in metodo and "TRIANG" not in metodo:
        item(sec, "método", "VERIFICAR", f"Vazão calculada por {h.get('metodo')}; para OAC e OAE só é aceito o HUT.",
             f"{PORT}, art. 1º, parágrafo único")
    T_proj = num(h.get("T"))
    T = max(T_proj or 0, TR_NORMA[estrutura])
    if T_proj is not None and T_proj < TR_NORMA[estrutura]:
        item(sec, "TR", "VERIFICAR", f"T = {fmt(T_proj, 0)} anos; para {estrutura}s o mínimo é {TR_NORMA[estrutura]}.",
             f"{LEI}, art. 15, I")
    if A is None:
        item(sec, "dados", "ALERTA", "Falta a área da bacia; HUT não verificado.")
        return sec
    if A <= 0 or (CN is not None and CN <= 0):
        item(sec, "dados", "ALERTA", "Área da bacia ou CN com valor inválido (zero ou negativo); HUT não verificado.")
        return sec
    tc_k = 0.0195 * (L * 1000) ** 0.77 * (dH / (L * 1000)) ** -0.385 if L and dH else None
    tc_d = num(h.get("tc_min"))
    tc = tc_d or tc_k
    if tc is None:
        item(sec, "tc", "ALERTA", "Faltam o tc ou o talvegue e o desnível; HUT não verificado.")
        return sec
    if tc_d and tc_k and diverge(tc_d, tc_k, 0.10):
        item(sec, "tc", "ALERTA", f"tc declarado {fmt(tc_d, 1)} min; Kirpich dá {fmt(tc_k, 1)} min. Confira a fórmula usada.",
             "Kirpich (1940), em DNIT, Manual de Hidrologia Básica, IPR-715, 2005", "bibliografia")
    n_proj = num(h.get("duracao_min"))
    k = 8
    dt = tc / k
    sens = []
    for nb in (6, 12, 18, 24, 36, 48, 72):
        r = hut_vazao(A, tc, CN or cn_norma, T, nb, k)
        sens.append((nb, nb * dt, r))
    r_ref = None
    if n_proj:
        nb = max(1, min(144, round(n_proj / dt)))
        r_ref = hut_vazao(A, tc, CN or cn_norma, T, nb, k)
    qd = num(h.get("q_proj"))
    qs = [x[2]["Qmax"] for x in sens]
    if qd is not None:
        if r_ref:
            if diverge(qd, r_ref["Qmax"]):
                item(sec, "Qmax", "VERIFICAR", f"Qmax declarada {fmt(qd, 2)} m³/s; o HUT com a chuva de {fmt(n_proj, 0)} min "
                     f"dá {fmt(r_ref['Qmax'], 2)} m³/s.", f"{PORT}, art. 1º; DNIT IPR-715 (2005)")
        elif qd < min(qs) * (1 - CRIT["tol"]):
            item(sec, "Qmax", "VERIFICAR", f"Qmax declarada {fmt(qd, 2)} m³/s menor que o HUT em qualquer duração de chuva "
                 f"testada ({fmt(min(qs), 2)} a {fmt(max(qs), 2)} m³/s).", f"{PORT}, art. 1º")
        else:
            item(sec, "Qmax", "ALERTA", f"O projeto não informa a duração da chuva; o HUT dá de {fmt(min(qs), 2)} a "
                 f"{fmt(max(qs), 2)} m³/s conforme a duração (declarada: {fmt(qd, 2)}).", "DNIT IPR-715 (2005)", "bibliografia")
    for nb, dur, r in sens:
        sec["tabela"].append({"Blocos": nb, "Duração (min)": round(dur, 1), "P (mm)": round(r["P"], 1),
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
        dn, q = num(l.get("dn_mm")), num(l.get("q_ls"))
        if dn is not None and dn < 5:
            dn *= 1000
        ref = l.get("descricao") or nome
        if dn_max:
            if dn is not None and dn > dn_max:
                item(sec, ref, "INTERNO", f"{nome}: DN {fmt(dn, 0)} mm acima do máximo de {dn_max} mm da tipologia.", AP9,
                     "regra_interna")
            if q is not None and q > q_max:
                item(sec, ref, "INTERNO", f"{nome}: Q {fmt(q, 1)} L/s acima do máximo de {q_max} L/s da tipologia.", AP9,
                     "regra_interna")
            if (dn is None or dn <= dn_max) and (q is None or q <= q_max):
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
        faltam = [rot for chave, rot in (("dn_mm", "DN"), ("q_ls", "Q"), ("v_ms", "V"), ("declividade", "declividade"),
                                         ("extensao", "extensão"), ("cota_tampa", "cota da tampa"),
                                         ("cota_fundo", "cota de fundo")) if num(l.get(chave)) is None]
        if faltam:
            item(sec, ref, "INTERNO", "O detalhe do lançamento não mostra: " + ", ".join(faltam) + " (o Apêndice 9 pede "
                 "esses dados na planta e na seção).", AP9, "regra_interna")
        v = num(l.get("v_ms"))
        if v is not None and v > CRIT["v_max_concreto"]:
            item(sec, ref, "VERIFICAR", f"Velocidade de lançamento {fmt(v)} m/s acima de 5 m/s.", f"{DIR}, item 4.9, III")
        sec["tabela"].append({"Lançamento": ref, "Tipologia": nome, "DN (mm)": dn, "Q (L/s)": q, "V (m/s)": v,
                              "Declividade": l.get("declividade"), "Extensão (m)": l.get("extensao"),
                              "Fonte": l.get("fonte", "")})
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
    m = re.search(r"(?:(\d+(?:[.,]\d+)?)[x×*·⋅.])?10(?:\^|\*\*|E\+?(?=-?\d))(-?\d+)", t, re.I)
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
    for t, chave in (("revest", "R"), ("reforc", "REF"), ("sub", "S"), ("base", "B")):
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
        if not any(_tipo_camada(c) and num(c.get("espessura_cm")) is not None for c in v.get("camadas") or []):
            item(sec, f"{nome}: estrutura", "ALERTA", "Camadas do pavimento (material e espessura) não encontradas nos "
                 "documentos analisados: estrutura não verificada.", f"{PAV}, item 2.4.4, inciso II, alíneas a a c",
                 fonte=fo)
        if num(v.get("cbr_subleito")) is None:
            item(sec, f"{nome}: subleito", "ALERTA", "CBR (índice de suporte) de projeto do subleito não encontrado nos "
                 "documentos analisados: suporte e espessura total do pavimento não verificados.",
                 f"{PAV}, item 2.3, inciso III", fonte=fo)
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
        cbr_proj = cbr_sl
        if cbr_sl is not None and cbr_sl >= 8:
            item(sec, f"{nome}: item 2.3, inciso III", "OK", f"CBR do subleito {fmt(cbr_sl, 1)}% (mínimo 8%).")
        if cbr_sl is not None and cbr_sl < 8:
            if cbr_sub is not None and cbr_sub >= 8:
                cbr_proj = cbr_sub
                item(sec, f"{nome}: item 2.3, inciso III", "OK", f"Subleito com CBR {fmt(cbr_sl, 1)}% substituído por "
                     f"material com CBR {fmt(cbr_sub, 1)}%.")
            else:
                item(sec, f"{nome}: item 2.3, inciso III", "VERIFICAR", f"CBR (índice de suporte) do subleito de "
                     f"{fmt(cbr_sl, 1)}%, abaixo do mínimo de 8%, sem substituição por material com CBR de 8% ou mais.",
                     f"{PAV}, item 2.3, inciso III", fonte=fo)
            if cbr_sl < 2 and num(v.get("espessura_substituicao_cm"), 0) < 100:
                item(sec, f"{nome}: subleito com CBR abaixo de 2%", "VERIFICAR", f"Subleito com CBR de {fmt(cbr_sl, 1)}%: "
                     "o método manda substituir pelo menos 1,00 m do material; o projeto substitui "
                     f"{fmt(num(v.get('espessura_substituicao_cm'), 0) or 0, 0)} cm.", f"{DNER}, item 8", fonte=fo)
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
        esp, kk, falta_k = {}, {}, []
        for cam in v.get("camadas") or []:
            t, e = _tipo_camada(cam), num(cam.get("espessura_cm"))
            if not t or e is None:
                continue
            esp[t], kk[t] = esp.get(t, 0) + e, k_material(cam)
            if kk[t] is None:
                falta_k.append(f"{cam.get('camada')} ({cam.get('material') or 'material não informado'})")
            if t != "R" and e < 15:
                item(sec, f"{nome}: item 2.3, inciso II", "VERIFICAR", f"Camada de {cam.get('camada')} com {fmt(e, 1)} cm; "
                     "a espessura mínima de cada camada é 15 cm (exceto o revestimento).", f"{PAV}, item 2.3, inciso II",
                     fonte=fo)
        if N and "R" in esp:
            rmin = _revest_min(N)
            linha["Revestimento (cm)"], linha["Revestimento mínimo (cm)"] = esp["R"], rmin or "tratamento superficial"
            if esp["R"] < rmin:
                item(sec, f"{nome}: Tabela 7", "ALERTA", f"Revestimento de {fmt(esp['R'], 1)} cm; para N = {_pot(N)} o "
                     f"recomendado pelo método é {fmt(rmin, 1)} cm de concreto betuminoso. A tabela é recomendação: "
                     "confira a justificativa do projeto.", f"{DNER}, item 7, Tabela 7", tipo="bibliografia", fonte=fo)
            else:
                item(sec, f"{nome}: Tabela 7", "OK", f"Revestimento de {fmt(esp['R'], 1)} cm (recomendado para N = "
                     f"{_pot(N)}: " + (f"{fmt(rmin, 1)} cm)." if rmin else "tratamento superficial)."))
        # inequações do DNER 667, item 8
        if falta_k:
            item(sec, f"{nome}: coeficiente K", "ALERTA", "Coeficiente estrutural (K) não identificado para "
                 + "; ".join(falta_k) + ": as inequações de espessura não foram conferidas. Informe o K ou confira no "
                 "método.", f"{DNER}, item 6, Tabela 6", fonte=fo)
        elif N and cbr_proj and "R" in esp and "B" in esp:
            cbr_sb = num(v.get("cbr_sub_base"))
            if N > 1e7:
                k_r, rot_h20 = 1.2, "1,2 × H20 (N > 10⁷)"
            elif cbr_sb is not None and cbr_sb >= 40 and N <= 1e6:
                k_r, rot_h20 = 0.8, "0,8 × H20 (sub-base CBR ≥ 40, N ≤ 10⁶)"
            else:
                k_r, rot_h20 = 1.0, "H20"
            h20, hm = k_r * h_dner(N, 20), h_dner(N, cbr_proj)
            s1 = esp["R"] * kk["R"] + esp["B"] * kk["B"]
            s2 = s1 + esp.get("S", 0) * kk.get("S", 1)
            s3 = s2 + esp.get("REF", 0) * kk.get("REF", 1)
            cbr_ref = num(v.get("cbr_reforco"))
            linha.update({"CBR de projeto (%)": cbr_proj, "H20 exigido (cm)": round(h20, 1), "R·KR+B·KB (cm)": round(s1, 1),
                          "Hm exigido (cm)": round(hm, 1)})
            testes = [(rot_h20, s1, h20, "Revestimento e base (R·KR + B·KB), inequação (1)", 20)]
            if "REF" in esp and cbr_ref:
                hn = h_dner(N, cbr_ref)
                linha["Hn exigido (cm)"] = round(hn, 1)
                testes.append(("Hn", s2, hn, "Revestimento, base e sub-base (R·KR + B·KB + h20·KS), inequação (2)",
                               cbr_ref))
            testes.append(("Hm", s3, hm, "Espessura total do pavimento, inequação (3)", cbr_proj))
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
            if hd and diverge(hd, hm, 0.10):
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
                if t not in esp:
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
    for v in vias:
        nome = v.get("via") or "via"
        fo = v.get("fonte", "")
        est = [e for e in v.get("estacas") or [] if num(e.get("dist_m")) is not None]
        dist = [num(e["dist_m"]) for e in est]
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
        e_ns = num(v.get("espessura_pavimento_cm"))
        for pv in ent.get("pavimento") or []:
            if _sem_acento(pv.get("via")).strip() != _sem_acento(nome).strip():
                continue
            soma = sum(num(c.get("espessura_cm"), 0) or 0 for c in pv.get("camadas") or [] if _tipo_camada(c))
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
            item(sec, f"{nome}: item 2.4.3, inciso I", "ALERTA", "A terraplenagem não informa a espessura do pavimento: "
                 "corte e aterro no subleito não verificados.", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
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
            if L is None or i1 is None or i2 is None or i1 == i2:
                continue
            K = L / abs(i1 - i2)
            ref = f"{nome}: item 2.4.3, inciso II ({cv.get('pi') or 'curva'})"
            if K < 8:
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
            k = next((i for i, e in enumerate(est) if str(e.get("estaca")).strip() == str(c.get("estaca")).strip()), None)
            if k is None or g[k] is None:
                continue
            viz = [g[j] for j in (k - 1, k + 1) if 0 <= j < len(g) and g[j] is not None]
            if viz and all(g[k] < x for x in viz):
                onde = f"Ponto baixo no cruzamento com {c.get('via') or 'outra via'} (estaca {c.get('estaca')})"
                if c.get("captacao"):
                    item(sec, f"{nome}: item 2.4.3, inciso I", "OK", onde + " com captação pluvial.")
                else:
                    item(sec, f"{nome}: item 2.4.3, inciso I", "VERIFICAR", onde + " sem captação pluvial indicada; é "
                         "obrigatório locar uma captação (boca de lobo).", f"{PAV}, item 2.4.3, inciso I", fonte=fo)
        # volumes
        for lado in ("corte", "aterro"):
            decl = num(v.get(f"volume_{lado}_m3"))
            areas = [num(e.get(f"area_{lado}_m2")) for e in est]
            calc = volume_semidistancia(dist, areas) if len(est) > 1 and None not in areas else None
            linha[f"{lado.capitalize()} declarado (m³)"], linha[f"{lado.capitalize()} semi-distância (m³)"] = decl, calc and round(calc, 2)
            if decl is None and calc == 0:
                continue                           # todas as seções sem área de corte (ou de aterro): nada a informar
            if decl is None:
                item(sec, f"{nome}: item 3.2", "VERIFICAR", f"Volume de {lado} da rua não encontrado nos documentos "
                     "analisados" + (f" (pela semi-distância: {fmt(calc, 1)} m³)" if calc else "") + ".",
                     f"{PAV}, item 3.2", fonte=fo)
            elif calc is not None and abs(decl - calc) > 0.5 and diverge(decl, calc):
                item(sec, f"{nome}: item 2.4.5, inciso II", "VERIFICAR", f"Volume de {lado} declarado de {fmt(decl, 1)} m³; "
                     f"pelas áreas das seções da nota de serviço (método da semi-distância), {fmt(calc, 1)} m³.",
                     f"{PAV}, item 2.4.5, inciso II", fonte=fo)
        linha["Fonte"] = fo
        sec["tabela"].append(linha)
    if len(vias) > 1:
        for lado in ("corte", "aterro"):
            tot = num(t.get(f"total_{lado}_m3"))
            soma = [num(v.get(f"volume_{lado}_m3")) for v in vias]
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
        for it in s["itens"]:
            if it["status"] == "VERIFICAR":
                out.append(f"🧮 {it['ref']}: {it['texto']}" + (f" ({it['base']})" if it["base"] else ""))
    return out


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
        cab = list(s["tabela"][0].keys())
        w.append(cab)
        for c in w[1]:
            c.font = Font(bold=True)
            c.alignment = Alignment(wrap_text=True)
        for linha in s["tabela"]:
            w.append([linha.get(k) for k in cab])
        for i in range(1, len(cab) + 1):
            w.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 14
    p = wb.create_sheet("Parâmetros")
    p.append(["Parâmetro", "Valor", "Base"])
    for linha in (("IDF de Goiânia: b, c, B1, B2", "0,974711; 24,8; 56,7928; 64,3044", f"{DIR}, 4.9.2.2"),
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
    wb.save(arq)
    return True


def conferir(entrada):
    conf = Conferencia()
    for nome, fn, chave in (("rede", conferir_rede, "rede"), ("sarjetas", conferir_sarjetas, "sarjetas"),
                            ("reservatório", conferir_reservatorio, None), ("HUT", conferir_hut, None),
                            ("lançamentos", conferir_lancamentos, None), ("pavimento", conferir_pavimento, "pavimento"),
                            ("terraplenagem", conferir_terraplenagem, "terraplenagem")):
        if chave and not entrada.get(chave):
            continue
        try:
            fn(conf, entrada)
        except Exception as e:                  # uma seção que falha não derruba as outras
            sec = conf.secao(f"falha_{nome}", f"Conferência — {nome}")
            item(sec, nome, "VERIFICAR", f"conferência da seção {nome} falhou: {type(e).__name__}: {e}")
    cont = {}
    for s in conf.secoes:
        for it in s["itens"]:
            cont[it["status"]] = cont.get(it["status"], 0) + 1
    return {"versao": VERSAO, "gerado_em": datetime.now().isoformat(timespec="minutes"),
            "processo": entrada.get("processo", ""), "contagem": cont, "secoes": conf.secoes,
            "pendencias": pendencias(conf), "fontes": entrada.get("fontes", []),
            "nao_encontrado": entrada.get("nao_encontrado", [])}, conf


def rodar(caminho):
    p = Path(caminho)
    arq = p / "calculos_entrada.json" if p.is_dir() else p
    entrada = json.loads(arq.read_text(encoding="utf-8"))
    res, conf = conferir(entrada)
    (arq.parent / "conferencia_calculos.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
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
