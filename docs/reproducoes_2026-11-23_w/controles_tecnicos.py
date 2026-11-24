"""Controles aritméticos para a conferência técnica, sem sistemas externos."""
import math

import sei_calculos as C
import sei_tubos as T

d = [0, 20, 45]
a = [2, 4, 1]
volume = 20 * (2 + 4) / 2 + 25 * (4 + 1) / 2
assert math.isclose(C.volume_semidistancia(d, a), volume)

dn, rec = 0.6, 1.25
p = T.PREMISSAS
vala = dn + 2 * T.parede(dn) + p["folga_vala"]
# Integração numérica da distribuição de tensão de Marston ao longo da altura.
passos = 5000
dh = rec / passos
terra = p["peso_solo"] * vala * sum(
    math.exp(-2 * p["k_mu"] * (i + 0.5) * dh / vala) * dh for i in range(passos)
)
carga = T.carga(dn, rec, sob_via=False)
assert math.isclose(carga["terra"], terra, rel_tol=1e-8)
assert carga["roda"] == 0
assert T.carga(dn, rec, sob_via=True)["ensaio"] > carga["ensaio"]

sarjeta = 394.507
assert math.isclose(C.q_sarjeta(0.13, 0.02, 3.0, 0.016) * 1000, sarjeta, abs_tol=0.05)
print(f"Semi-distância: {volume} m³; carga de terra: {terra:.4f} kN/m; sarjeta: {sarjeta} L/s.")

reservatorio = {"area_ha": 20, "c_pos": 0.60, "tc_min": 15, "kc": 1.1, "T": 20,
               "d_orificio": 0.30, "cd_orificio": 0.62, "profundidade_util": 2,
               "volume_proj": 10000}
saida = 0.62 * math.pi * 0.15**2 * math.sqrt(2 * 9.81 * 1.85)
r, _ = C.conferir({"reservatorio": reservatorio})
sec = next(s for s in r["secoes"] if s["id"] == "reservatorio")
assert sec["tabela"][0]["Q saída (m³/s)"] == round(saida, 4)
r, _ = C.conferir({"reservatorio": {**reservatorio, "d_orificio": None}})
sec = next(s for s in r["secoes"] if s["id"] == "reservatorio")
assert sec["tabela"][0]["Q saída (m³/s)"] is None
assert any(i["ref"] == "Volume" and i["status"] == "ALERTA" for i in sec["itens"])
print(f"Descarga pelo orifício: {saida:.4f} m³/s; sem diâmetro: volume inconclusivo.")

roda_rasa = 1.2 * 75 * 0.72 / (0.90 * 1.20)
assert math.isclose(T.carga(0.6, 0.5)["roda"], roda_rasa)
assert math.isclose(T.carga(0.6, 2.25)["roda"], 8.07, rel_tol=0.02)
print(f"ABTC: {roda_rasa:.1f} kN/m no controle raso e tolerância de 2% no exemplo.")

for cbr, espessura, deve_cobrar in ((1.9, "0,99 m", True),
                                    (1.9, "1,00 m", False),
                                    (2.0, "0,99 m", False)):
    resultado, _ = C.conferir({"pavimento": [{
        "via": "Via fictícia", "cbr_subleito": cbr, "cbr_substituicao": 8,
        "espessura_substituicao_cm": espessura,
    }]})
    pavimento = next(s for s in resultado["secoes"] if s["id"] == "pavimento")
    cobrou = any("DNER 667, item 8" in i["ref"] and i["status"] == "VERIFICAR"
                 for i in pavimento["itens"])
    assert cobrou is deve_cobrar
print("DNER 667: com CBR < 2%, 99 cm gera VERIFICAR e 100 cm atende ao mínimo.")
