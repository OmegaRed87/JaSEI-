"""Cálculos sintéticos independentes, executados pela entrada normal da conferência."""
import math

import sei_calculos as c
import sei_tubos as tubos

def secao(entrada, nome):
    return next(s for s in c.conferir(entrada)[1].secoes if s["id"] == nome)

s = secao({"ligacao_predial": True, "lancamentos": [{"tipologia": "sarjeta"}]}, "lancamentos")
print("C1: DN e Q ausentes:", [(i["status"], i["texto"]) for i in s["itens"]],
      "× só diagnóstico de dados faltantes")
assert any(i["status"] == "OK" for i in s["itens"])

def terraplenagem(espessura):
    via = {"via": "Rua sintética", "espessura_pavimento_cm": espessura, "estacas": [
        {"estaca": str(i), "dist_m": x, "cota_terreno": 100.0, "cota_greide": 100.85,
         "area_corte_m2": 0, "area_aterro_m2": a}
        for i, (x, a) in enumerate([(0, 1), (30, 3), (80, 5)])],
        "volume_corte_m3": 0, "volume_aterro_m3": 260, "rampas_pct": [0]}
    return secao({"terraplenagem": {"vias": [via]}}, "terraplenagem")

cm, m = terraplenagem(40), terraplenagem("0,40 m")
assert cm["tabela"][0]["Aterro semi-distância (m³)"] == (1 + 3) / 2 * 30 + (3 + 5) / 2 * 50
assert not any("acima de 50 cm" in i["texto"] for i in cm["itens"])
assert any("acima de 50 cm" in i["texto"] and "0,85 m" in i["texto"] for i in m["itens"])
print("C2: 40 cm e 0,40 m → apenas este acusa aterro de 0,85 m × 100,85 − 0,40 − 100,00 = 0,45 m em ambos.")

# Manning em sarjeta triangular e tubo circular cheio.
h, slope, z = 0.15, 0.01, 1 / 0.03
area = (z * h) * h / 2
perimetro = math.hypot(z * h, h) + h
q = area / 0.016 * (area / perimetro) ** (2 / 3) * math.sqrt(slope)
assert math.isclose(c.q_sarjeta(h, slope), q)
assert math.isclose(tubos.parede(0.600), 0.06)
print("Controles: semi-distância 260 m³, sarjeta", round(q * 1000, 2), "L/s e parede DN 600 = 0,06 m.")

def cruzamento(captacao):
    cruz = {"estaca": "1", "via": "Via transversal"}
    if captacao is not None:
        cruz["captacao"] = captacao
    estacas = [{"estaca": str(i), "dist_m": 20 * i, "cota_greide": g, "cota_terreno": g,
                "area_corte_m2": 0, "area_aterro_m2": 0} for i, g in enumerate((100.2, 100, 100.2))]
    s = secao({"terraplenagem": {"vias": [{"estacas": estacas, "espessura_pavimento_cm": 20,
                                         "cruzamentos": [cruz]}]}}, "terraplenagem")
    return [(i["status"], i["texto"]) for i in s["itens"] if "Ponto baixo" in i["texto"]]

ausente, negada, presente = (cruzamento(x) for x in (None, False, True))
assert ausente == negada and ausente[0][0] == "VERIFICAR" and presente[0][0] == "OK"
print("C3: captação desconhecida e captação comprovadamente ausente:", ausente,
      "× diagnóstico inconclusivo para o primeiro caso.")
