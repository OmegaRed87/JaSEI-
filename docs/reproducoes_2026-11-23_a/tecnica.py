"""Casos controlados de recobrimento, Manning e capacidade de captação."""
import math

import sei_calculos as C


def secao(chave, linha):
    resultado, _ = C.conferir({chave: [linha]})
    return next(s for s in resultado["secoes"] if s["id"] == chave)


trecho = dict(pv_mont="PV1", pv_jus="PV2", extensao=40, cota_fundo_mont=100,
              cota_fundo_jus=99, dn=600, area_ha=.1, fora_da_via=False, n=.013)
rede = secao("rede", trecho)
print("Sem cotas de terreno:", rede["tabela"][0]["Recobrimento (m)"], rede["itens"])
assert rede["tabela"][0]["Recobrimento (m)"] is None
assert not any("recobrimento" in item["texto"].lower() for item in rede["itens"])
rede = secao("rede", dict(trecho, cota_terreno_mont=101))
assert math.isclose(rede["tabela"][0]["Recobrimento parcial (m)"], 1 - .600 - .060)
assert any(i["status"] == "VERIFICAR" and "0,34 m" in i["texto"] for i in rede["itens"])

dados = dict(pv_mont="PV1", pv_jus="PV2", area_ha=8, declividade_pct=2,
             tc=10, decl_transv_pct=3, n_bl=2)
sarjeta = secao("sarjetas", dict(dados, cap_bl_ls=-60))
linha = sarjeta["tabela"][0]
escape = next(i["texto"] for i in sarjeta["itens"] if "Vazão que passa" in i["texto"])
print("Captação negativa:", linha["Q (L/s)"], linha["Capac. BL (L/s)"], escape)
assert linha["Capac. BL (L/s)"] == -60 and "1.508,1" in escape

# Retângulo de 2 m de base e lâmina 0,5 m: A=1 m², P=3 m.
q = (1 / 3) ** (2 / 3) * math.sqrt(.01) / .02
canal = secao("canais", dict(q_m3s=q, base_m=2, altura_m=1, n=.02, declividade=1))
print("Manning independente:", round(q, 4), "m³/s;", canal["tabela"][0]["Lâmina Manning (m)"], "m")
assert canal["tabela"][0]["Lâmina Manning (m)"] == .5
