"""Suficiência do reservatório para TR mínimo e TR de projeto."""
from sei_calculos import conferir


def volume_independente(tr):
    # IDF de Goiânia para TR > 8 anos e Aron–Kibler, com Qout = 0,15 m³/s.
    return max(
        0.6 * 20 * (60 * 64.3044 * tr**0.1471 / (t + 24.8)**0.974711) / 360
        * t * 60 - 0.15 * (t + 15) * 30
        for t in range(15, 1441)
    )


dados = {"area_ha": 20, "c_pos": 0.60, "tc_min": 15, "kc": 1.1,
         "qs_proj": 0.15, "volume_proj": 12000}

for tr in (None, 20, 50):
    entrada = dict(dados)
    if tr is not None:
        entrada["T"] = tr
    resultado, _ = conferir({"reservatorio": entrada})
    itens = resultado["secoes"][0]["itens"]
    print("TR", tr, "→", [(i["ref"], i["status"]) for i in itens
                            if i["ref"] in ("Período de retorno", "Volume")])
for tr in (20, 50):
    print(f"Necessário para TR={tr}: {volume_independente(tr):.1f} m³")
print("Esperado sem TR: suficiência inconclusiva, com estimativa condicionada ao mínimo.")

print("\nMapeamento do CBR pedido pelo comando:")
for cbr in (8, 1.5):
    via = {"via": "Via sintética", "cbr_subleito": cbr, "cbr_substituicao": 8,
           "espessura_substituicao_cm": 90}
    resultado, _ = conferir({"pavimento": [via]})
    itens = resultado["secoes"][0]["itens"]
    print(f"cbr_subleito={cbr}:",
          [(i["ref"], i["status"]) for i in itens if "2.3, inciso III" in i["ref"] or "DNER 667" in i["ref"]])
