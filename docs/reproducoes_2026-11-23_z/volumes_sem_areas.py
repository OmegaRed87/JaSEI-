"""Controle de volume declarado sem áreas e aplicação ao acervo sem identificar processos."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import sei_calculos as C

estacas = [{"estaca": "0", "dist_m": 0, "cota_terreno": 100, "cota_greide": 100.2},
           {"estaca": "1", "dist_m": 20, "cota_terreno": 101, "cota_greide": 101.2}]
via = {"via": "Via fictícia", "estacas": estacas, "volume_corte_m3": 60,
       "volume_aterro_m3": 0, "espessura_pavimento_cm": 20, "rampas_pct": [5]}

def terraplenagem(entrada):
    resultado, _ = C.conferir(entrada)
    return next(s for s in resultado["secoes"] if s["id"] == "terraplenagem")

sem_areas = terraplenagem({"terraplenagem": {"vias": [via]}})
linha, = sem_areas["tabela"]
assert linha["Corte declarado (m³)"] == 60
assert linha["Corte semi-distância (m³)"] is None
assert not any("volume" in i["texto"].lower() for i in sem_areas["itens"])
# Controle independente: integra a área entre as estacas por trapézio.
for estaca, area in zip(estacas, (2, 4)):
    estaca.update(area_corte_m2=area, area_aterro_m2=0)
com_areas = terraplenagem({"terraplenagem": {"vias": [via]}})
assert com_areas["tabela"][0]["Corte semi-distância (m³)"] == 20 * (2 + 4) / 2
print("Sem áreas: 60 m³ declarados, cálculo vazio, nenhum diagnóstico de volume.")
print("Com áreas 2 e 4 m² a 20 m: 60 m³ conferidos.")

contagem = Counter()
assinaturas = set()
for p in Path("/home/gustavo/sei_coleta").rglob("calculos_entrada.json"):
    if any(d.startswith("cache_") or d in {".git", ".claude", ".config"} for d in p.parts):
        continue
    dados = p.read_bytes()
    entrada = json.loads(dados)
    if not entrada.get("terraplenagem"):
        continue
    resultado = terraplenagem(entrada)
    mudou = False
    for via, linha in zip(entrada["terraplenagem"]["vias"], resultado["tabela"]):
        est = [e for e in via.get("estacas", []) if C.num(e.get("dist_m")) is not None]
        if linha["Estacas"] < 2:
            continue
        for lado in ("corte", "aterro"):
            titulo = lado.capitalize()
            if (linha[f"{titulo} declarado (m³)"] is not None
                    and linha[f"{titulo} semi-distância (m³)"] is None
                    and not any(i["ref"] == linha["Via"] and "Seções conflitantes" in i["texto"]
                                for i in resultado["itens"])
                    and any(C.num(e.get(f"area_{lado}_m2")) is None for e in est)):
                contagem[lado] += 1
                if linha[f"{titulo} declarado (m³)"] > 0:
                    contagem[f"{lado} positivo"] += 1
                mudou = True
    if mudou:
        contagem["entradas que ganhariam aviso"] += 1
        assinaturas.add(sha256(dados).digest())
contagem["conteúdos distintos entre essas entradas"] = len(assinaturas)
print(dict(contagem))
