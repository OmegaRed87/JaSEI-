"""Confere os cálculos reais em memória e imprime apenas totais."""
import json
import os
from collections import Counter
from pathlib import Path

from sei_calculos import CRIT, conferir, vazao_m3s

raiz = Path("/home/gustavo/sei_coleta")
vistos = set()
secoes = Counter()
falhas = Counter()
saidas = Counter()
correcao_reservatorio = Counter()
for pasta, dirs, nomes in os.walk(raiz):
    dirs[:] = [d for d in dirs if not d.startswith(".")]
    if "calculos_entrada.json" not in nomes:
        continue
    arquivo = Path(pasta, "calculos_entrada.json").resolve()
    if arquivo in vistos:
        continue
    vistos.add(arquivo)
    try:
        entrada = json.loads(arquivo.read_text(encoding="utf-8"))
        resultado, _ = conferir(entrada)
    except (ValueError, OSError, AttributeError) as exc:
        falhas[type(exc).__name__] += 1
        continue
    for secao in resultado["secoes"]:
        chave = secao["id"]
        secoes[chave] += 1
        if chave == "reservatorio":
            if secao["tabela"]:
                linha = secao["tabela"][0]
                declarada = vazao_m3s(entrada["reservatorio"].get("qs_proj"))
                limite = linha["Q pré (m³/s)"]
                saida = linha["Q saída (m³/s)"]
                if declarada is not None and saida is not None and saida <= limite * (1 + CRIT["tol"]) < declarada:
                    vazao = next(i for i in secao["itens"] if i["ref"] == "Vazão de saída")
                    correcao_reservatorio[vazao["status"]] += 1
            for item in secao["itens"]:
                if item["ref"] == "Vazão de saída":
                    saidas[item["status"]] += 1
print("Entradas:", len(vistos), "| falhas de entrada:", dict(falhas))
print("Seções:", dict(secoes))
print("Itens de vazão de saída:", dict(saidas))
print("Declarada acima do limite com descarga estimada abaixo:", dict(correcao_reservatorio))
