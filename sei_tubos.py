#!/usr/bin/env python3
# Autoria: Gustavo de Lemos Nunes — SEINFRA/GEREST, Prefeitura de Goiânia.
"""
sei_tubos.py - Classe de resistência dos tubos de concreto da rede de águas pluviais, por dois caminhos:

1. Tabela da SEINFRA (regra INTERNA, empírica): classe PA-1 a PA-3 pela profundidade do coletor, para os diâmetros
   de 600, 800, 1000, 1200 e 1500 mm (normas/internas/tabela_classe_tubos_seinfra.txt). Guia a conferência; nunca
   é fundamento de exigência.
2. Norma: a resistência de cada classe é a da ABNT NBR 8890:2020 (Tabela A.5: força mínima isenta de fissura no
   ensaio de compressão diametral; normas/biblioteca/abnt_nbr_8890_2020_tubos_concreto.txt). A NBR 8890 é norma de
   produto e não diz como achar a carga no tubo enterrado: a carga é estimada aqui pelo método de Marston–Spangler,
   com as premissas de PREMISSAS (declaradas no resultado). É uma estimativa para alertar o analista.

  python sei_tubos.py 800 1.00            classe pelos dois caminhos (DN em mm, profundidade em m)
  python sei_tubos.py 800 1.00 fora       idem, para trecho fora de via (sem carga de roda)
  python sei_tubos.py --teste
"""
import math
import re
import sys

# (classe, profundidade mínima, profundidade máxima), em m, por diâmetro em mm — planilha de conferência da SEINFRA
TABELA_SEINFRA = {
    600: (("PA1", 1.72, 2.02), ("PA2", 2.02, 3.07), ("PA3", 3.07, 5.71)),
    800: (("PA1", 1.96, 2.40), ("PA2", 2.40, 3.89), ("PA3", 3.89, 6.86)),
    1000: (("PA1", 2.21, 2.76), ("PA2", 2.76, 4.31), ("PA3", 4.31, 7.21)),
    1200: (("PA1", 2.44, 3.06), ("PA2", 3.06, 4.64), ("PA3", 4.64, 7.44)),
    1500: (("PA1", 2.81, 3.52), ("PA2", 3.52, 5.17), ("PA3", 5.17, 7.81)),
}
# NBR 8890:2020, Tabela A.5: força mínima isenta de fissura, em kN/m por metro de diâmetro nominal (DN 1000: 40, 60,
# 90 e 120 kN/m); a força mínima de ruptura é 1,5 vez a isenta de fissura
FISSURA_POR_M = {"PA1": 40.0, "PA2": 60.0, "PA3": 90.0, "PA4": 120.0}
# NBR 8890:2020, Tabela A.1: espessura mínima de parede (mm) dos tubos PA1, por DN (mm)
PAREDE_PA1 = {300: 45, 400: 45, 500: 50, 600: 60, 700: 66, 800: 72, 900: 75, 1000: 80, 1100: 90, 1200: 96, 1300: 105,
              1500: 120, 1750: 140, 2000: 160}
PREMISSAS = {"peso_solo": 18.0,          # kN/m³
             "k_mu": 0.150,              # K·μ' de Marston para solo saturado (ABTC, Tabela 1: areia e pedregulho 0,165; argila 0,130)
             "folga_vala": 0.60,         # largura da vala = diâmetro externo + 0,60 m
             "roda": 75.0,               # kN por roda (veículo de 450 kN), contato de 0,20 m × 0,50 m
             "espalhamento": 1.4,        # a carga da roda abre 35° de cada lado: lado + 1,4 × recobrimento
             "fator_equivalencia": 1.5}  # berço comum (base de 1ª classe ≈ 1,9; assentado no fundo da vala ≈ 1,1)
MARGEM = 1.10                            # a conta só pede a classe seguinte quando a carga passa 10% da resistência:
                                         # as premissas (solo, vala, berço) não são do projeto, são da conferência
TEXTO_PREMISSAS = ("solo de 18 kN/m³, vala com o diâmetro externo mais 0,60 m, roda de 75 kN sob via, berço comum "
                   "(fator de equivalência 1,5) e margem de 10%")


def norm_classe(s):
    """'PA-2', 'pa 2', 'PA2' → 'PA2'; '' se não for classe de tubo armado para água pluvial."""
    m = re.search(r"PA\s*-?\s*([1-4])", str(s or "").upper())
    return f"PA{m.group(1)}" if m else ""


def rotulo(classe):
    return f"PA-{classe[2]}" if classe else ""


def ordem(classe):
    return int(classe[2]) if classe else 0


def parede(dn):
    """Espessura da parede (m) do tubo de diâmetro dn (m): Tabela A.1 da NBR 8890 (PA1); fora dela, 10% do diâmetro."""
    mm = round(dn * 1000)
    return PAREDE_PA1[mm] / 1000 if mm in PAREDE_PA1 else dn * 0.10


def classe_seinfra(dn, prof):
    """Classe pela tabela da SEINFRA para o diâmetro dn (m) e a profundidade prof (m): (classe ou "", observação)."""
    faixas = TABELA_SEINFRA.get(round(dn * 1000))
    if not faixas:
        return "", "diâmetro fora da tabela da SEINFRA (600, 800, 1000, 1200 e 1500 mm)"
    if prof < faixas[0][1] - 1e-6:
        return "", f"profundidade menor que a mínima da tabela ({faixas[0][1]:.2f} m)".replace(".", ",")
    for classe, _, maxima in faixas:
        if prof <= maxima + 1e-6:
            return classe, ""
    return "", f"profundidade maior que a máxima da tabela ({faixas[-1][2]:.2f} m): PA-4 ou estudo próprio".replace(".", ",")


def carga(dn, recobrimento, sob_via=True):
    """Carga no tubo enterrado (kN/m), por Marston–Spangler com PREMISSAS: {"terra", "roda", "ensaio"}; "ensaio" é a
    carga que o tubo tem de resistir sem fissura na compressão diametral (soma ÷ fator de equivalência)."""
    p, h = PREMISSAS, max(recobrimento, 0.0)
    de = dn + 2 * parede(dn)
    b = de + p["folga_vala"]
    cd = (1 - math.exp(-2 * p["k_mu"] * h / b)) / (2 * p["k_mu"])
    terra = cd * p["peso_solo"] * b * b
    roda = 0.0
    if sob_via:
        impacto = 1.3 if h < 0.3 else 1.2 if h < 0.6 else 1.1 if h < 0.9 else 1.0
        # superposição das rodas (El Debs/Fiorelli 2005, Fig. 5.25); reproduz o exemplo da ABTC, Guia do Consumidor 2021, pág. 20
        comp = 0.20 + p["espalhamento"] * (h + 0.75 * de)   # no sentido do tubo, até 3/4 do De; 3 rodas a 1,50 m
        larg = 0.50 + p["espalhamento"] * h                 # transversal; 2 rodas a 2,00 m
        n_comp, comp = (3, comp + 3.0) if comp > 1.5 else (1, comp)
        n_larg, larg = (2, larg + 2.0) if larg > 2.0 else (1, larg)
        varias = impacto * n_comp * n_larg * p["roda"] / (comp * larg) * min(de, larg)
        # com pouco recobrimento a roda isolada pesa mais que o conjunto espalhado: vale a mais desfavorável das duas
        # (o guia da ABTC não traz a fórmula; só com as rodas somadas a classe baixaria em recobrimento raso)
        larg1 = 0.50 + p["espalhamento"] * h
        uma = impacto * p["roda"] / ((0.20 + p["espalhamento"] * h) * larg1) * min(de, larg1)
        roda = max(uma, varias)
    return {"terra": terra, "roda": roda, "ensaio": (terra + roda) / p["fator_equivalencia"]}


def classe_nbr(dn, recobrimento, sob_via=True):
    """Menor classe da NBR 8890 cuja força isenta de fissura cobre a carga estimada: (classe ou "", carga de ensaio em
    kN/m, força isenta de fissura da classe em kN/m). Classe "" = passa da PA-4."""
    q = carga(dn, recobrimento, sob_via)["ensaio"]
    for classe, por_m in FISSURA_POR_M.items():
        if por_m * dn * MARGEM + 1e-6 >= q:
            return classe, q, por_m * dn
    return "", q, FISSURA_POR_M["PA4"] * dn


def conferir(dn, prof_mont, prof_jus, sob_via=True, declarada=""):
    """Um trecho: classe pelos dois caminhos, no ponto que mais exige de cada um. Devolve dict com "seinfra",
    "obs_seinfra", "nbr", "carga" (kN/m), "resistencia" da classe declarada (kN/m, ou None) e "declarada"."""
    fundo = max(prof_mont, prof_jus)
    cs, obs = classe_seinfra(dn, fundo)
    raso = min(prof_mont, prof_jus)
    if not obs and TABELA_SEINFRA.get(round(dn * 1000)) and raso < TABELA_SEINFRA[round(dn * 1000)][0][1] - 1e-6:
        obs = f"na ponta mais rasa ({raso:.2f} m) a profundidade é menor que a mínima da tabela".replace(".", ",")
    pior = max((classe_nbr(dn, p - dn - parede(dn), sob_via) for p in (prof_mont, prof_jus)), key=lambda r: r[1])
    dec = norm_classe(declarada)
    return {"seinfra": cs, "obs_seinfra": obs, "nbr": pior[0], "carga": pior[1], "declarada": dec or str(declarada or "").strip(),
            "resistencia": FISSURA_POR_M[dec] * dn if dec else None}


if __name__ == "__main__":
    if "--teste" in sys.argv:
        assert classe_seinfra(0.6, 1.72)[0] == "PA1" and classe_seinfra(0.6, 2.02)[0] == "PA1"
        assert classe_seinfra(0.6, 2.03)[0] == "PA2" and classe_seinfra(1.5, 5.17)[0] == "PA2"
        assert classe_seinfra(0.6, 1.0) == ("", "profundidade menor que a mínima da tabela (1,72 m)")
        assert classe_seinfra(0.4, 2.0)[0] == "" and norm_classe("tubo pa-2") == "PA2" and norm_classe("PS1") == ""
        assert abs(FISSURA_POR_M["PA1"] * 1.0 - 40) < 1e-9 and parede(1.5) == 0.12
        assert classe_nbr(0.8, 0.12, sob_via=False)[0] == "PA1" and classe_nbr(0.8, 0.12, sob_via=True)[0] != "PA1"
        print("ok")
    elif len(sys.argv) >= 3:
        dn, prof = float(sys.argv[1]) / 1000, float(sys.argv[2].replace(",", "."))
        via = not (len(sys.argv) > 3 and sys.argv[3].lower().startswith("fora"))
        r = conferir(dn, prof, prof, via)
        print(f"Tabela da SEINFRA: {rotulo(r['seinfra']) or '—'} {r['obs_seinfra']}".strip())
        print(f"NBR 8890 + Marston ({'sob via' if via else 'fora de via'}): {rotulo(r['nbr']) or 'acima de PA-4'}; carga "
              f"de ensaio {r['carga']:.1f} kN/m. Premissas: {TEXTO_PREMISSAS}.")
    else:
        print(__doc__)
