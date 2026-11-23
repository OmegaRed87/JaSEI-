"""Comparações dimensionais e contas independentes com projetos sintéticos."""
from math import isclose, sqrt

import sei_calculos as C


def secao(chave, valor):
    res, _ = C.conferir({chave: valor})
    return next(s for s in res["secoes"] if s["id"] == chave)


canal = dict(base_m=2, altura_m=1, n=.02, declividade="1%", revestimento="concreto")
# Para y=0,50 m: A=1 m², perímetro=3 m e S=0,01.
q_manning = (1 / 3) ** (2 / 3) * sqrt(.01) / .02
q_litros = f"{q_manning * 1000:.6f} L/s"
sem_unidade = secao("canais", [canal | {"q_m3s": q_manning}])
com_unidade = secao("canais", [canal | {"q_m3s": q_litros}])
assert sem_unidade["tabela"][0]["Lâmina Manning (m)"] == .5
assert isclose(com_unidade["tabela"][0]["Q (m³/s)"], q_manning * 1000)
assert any("transborda" in i["texto"] for i in com_unidade["itens"])
print("C1 | canal:", com_unidade["tabela"][0], "| esperado Q e lâmina:", q_manning, .5)

saf = dict(tipo="bacia SAF", v_ms=6, lamina_m=.15)
fr = 6 / sqrt(9.81 * .15)
assert 1.7 < fr < 17 and 3 < 11.3
saf_num = secao("dissipadores", [saf | {"q_m3s": 3}])
saf_un = secao("dissipadores", [saf | {"q_m3s": "3000 L/s"}])
assert any(i["status"] == "OK" for i in saf_num["itens"])
assert any("fora da faixa" in i["texto"] for i in saf_un["itens"])
assert saf_un["tabela"][0]["Q (m³/s)"] == 3000
print("C1 | dissipador: Fr =", fr, saf_un["itens"][0]["texto"], "| esperado: OK, 3 m³/s")

reservatorio = dict(area_ha=20, c_pos=.60, tc_min=15, kc=1.1)
r_num = secao("reservatorio", reservatorio | {"qs_proj": .15})
r_un = secao("reservatorio", reservatorio | {"qs_proj": "150 L/s"})
assert r_un["tabela"][0]["Q saída (m³/s)"] == 150
assert r_num["tabela"][0]["Q saída (m³/s)"] == .15
assert any(i["ref"] == "Vazão de saída" and i["status"] == "OK" for i in r_num["itens"])
assert any(i["ref"] == "Vazão de saída" and i["status"] == "VERIFICAR" for i in r_un["itens"])
print("C1 | reservatório: saída e volume com L/s:",
      [r_un["tabela"][0][k] for k in ("Q saída (m³/s)", "V com a saída do projeto (m³)")],
      "| esperado:", [r_num["tabela"][0][k] for k in ("Q saída (m³/s)", "V com a saída do projeto (m³)")])

# Aron–Kibler: varredura em minutos pela IDF 2 e saída de 0,15 m³/s.
tr = r_num["tabela"][0]["T (anos)"]
assert tr > 8
v_esperado = max(
    .60 * 20 / 360 * (60 * 64.3044 * tr**.1471 / (duracao + 24.8)**.974711)
    * duracao * 60 - .15 * (duracao + 15) * 30
    for duracao in range(15, 1441)
)
assert round(v_esperado, 1) == r_num["tabela"][0]["V com a saída do projeto (m³)"]

hut = dict(area_km2=2.5, CN=86, tc_min=38, duracao_min=120, metodo="HUT")
h0 = secao("hut", hut | {"q_proj": 32.5})
h1 = secao("hut", hut | {"q_proj": "32500 L/s"})
assert h0["tabela"] == h1["tabela"]
assert any("32,50 m³/s" in i["texto"] for i in h0["itens"])
assert any("32.500,00 m³/s" in i["texto"] for i in h1["itens"])
print("C1 | HUT: vazão declarada comparada como 32500 em vez de 32,5 m³/s")
