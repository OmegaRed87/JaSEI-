#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""Conferência dos cálculos de drenagem de um processo (rede de galerias, sarjetas e bocas de lobo,
reservatório de detenção e hidrograma unitário triangular), pelas normas de Goiânia.

O Claude Code tira os dados dos PDFs do processo (memorial, planilhas, tabelas do projeto) e grava
<pasta do processo>/calculos_entrada.json. Este script refaz as contas e grava, na mesma pasta:
  conferencia_calculos.json   apontamentos (o robô leva à revisão das pendências)
  conferencia_calculos.xlsx   planilha da conferência, trecho a trecho, para o analista

Base: Lei Municipal nº 9.511/2014 (art. 15), Diretrizes de Microdrenagem (2010) e Portaria SEINFRA
nº 043/2021 (HUT). Onde a norma é omissa, bibliografia citada no próprio apontamento. O Apêndice 9
(tipologias de lançamento) é regra INTERNA: gera só aviso ao analista, nunca fundamento.

Uso:  python sei_calculos.py <pasta do processo>      (ou o caminho do calculos_entrada.json)
      python sei_calculos.py --teste                   (confere as contas com valores conhecidos)
"""
import json
import math
import sys
from datetime import datetime
from pathlib import Path

VERSAO = "2026-10-21.1"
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


def num(v, padrao=None):
    """Número de um campo do JSON (aceita "1,25", "1.250,5", "125 mm" → 125)."""
    if v is None or v == "":
        return padrao
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace(" ", "")
    for suf in ("mm", "cm", "m³/s", "m3/s", "l/s", "L/s", "m/s", "ha", "km²", "km2", "km", "m", "%", "min"):
        if t.lower().endswith(suf.lower()):
            t = t[: -len(suf)]
            break
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".")
    else:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return padrao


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


def item(sec, ref, status, texto, base="", tipo="norma"):
    """status: OK, VERIFICAR (erro ou desconformidade), ALERTA (atenção do analista), INTERNO (Apêndice 9)."""
    sec["itens"].append({"ref": ref, "status": status, "texto": texto, "base": base, "tipo": tipo})


def diverge(declarado, calculado, tol=CRIT["tol"]):
    if declarado is None or calculado is None or calculado == 0:
        return False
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
             "mat": str(t.get("material") or "CONCRETO").upper().strip(), "dn": num(t.get("dn")),
             "linhas": int(num(t.get("linhas"), 1) or 1), "A": num(t.get("area_ha"), 0.0) or 0.0,
             "c": num(t.get("c")), "n_proj": num(t.get("n")), "q_proj": num(t.get("q_proj_ls")),
             "v_proj": num(t.get("v_proj")), "hd_proj": num(t.get("hd_proj")), "i_proj": num(t.get("declividade")),
             "tc_proj": num(t.get("tc_proj")), "A_acum": num(t.get("area_acum_ha")), "fonte": t.get("fonte", "")}
        if r["dn"] and r["dn"] > 5:                 # veio em mm
            r["dn"] /= 1000
        if r["hd_proj"] and r["hd_proj"] > 1.5:     # veio em %
            r["hd_proj"] /= 100
        if r["i_proj"] is not None and r["i_proj"] > 0.3:   # veio em %
            r["i_proj"] /= 100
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
                    item(sec, ref, "VERIFICAR", f"Vazão que passa pelas {int(nbl)} boca(s) de lobo: {fmt(passa, 1)} L/s, acima "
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
        item(sec, "volume", "VERIFICAR", f"Volume do projeto {fmt(vd, 1)} m³ menor que o necessário para soltar só a vazão "
             f"de pré-desenvolvimento ({fmt(v_lei, 1)} m³; chuva crítica de {td_lei} min).",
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
    ws.append(["Conferência dos cálculos de drenagem", f"versão {VERSAO}", datetime.now().strftime("%d/%m/%Y %H:%M")])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(["Processo", entrada.get("processo", "")])
    ws.append(["Base", f"{LEI}; {DIR}; {PORT}. O Apêndice 9 é regra interna: só aviso ao analista."])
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
                  ("Vazão que passa pelas BL", "≤ 50% da capacidade de uma BL", f"{DIR}, 4.9.4 I")):
        p.append(list(linha))
    for col, larg in zip("ABC", (46, 40, 40)):
        p.column_dimensions[col].width = larg
    wb.save(arq)
    return True


def conferir(entrada):
    conf = Conferencia()
    if entrada.get("rede"):
        conferir_rede(conf, entrada)
    if entrada.get("sarjetas"):
        conferir_sarjetas(conf, entrada)
    conferir_reservatorio(conf, entrada)
    conferir_hut(conf, entrada)
    conferir_lancamentos(conf, entrada)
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
