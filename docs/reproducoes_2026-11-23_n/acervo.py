"""Reexecuta as conferências do acervo em memória e imprime só totais."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from types import ModuleType

import sei_calculos

raiz = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/home/gustavo/sei_coleta")
total = 0
mudancas = 0
anterior = None
if len(sys.argv) > 2:
    fonte = Path(sys.argv[2])
    anterior = ModuleType("calculos_da_revisao_anterior")
    anterior.__file__ = sei_calculos.__file__
    exec(compile(fonte.read_text(encoding="utf-8"), str(fonte), "exec"), vars(anterior))
falhas = Counter()
situacoes = Counter()
hm = Counter()
for pasta, dirs, arquivos in os.walk(raiz):
    dirs[:] = [d for d in dirs if not d.startswith(".")]
    if "calculos_entrada.json" not in arquivos:
        continue
    try:
        entrada = json.loads((Path(pasta) / "calculos_entrada.json").read_text(encoding="utf-8"))
        resultado, _ = sei_calculos.conferir(entrada)
    except (OSError, ValueError, TypeError, AttributeError) as erro:
        falhas[type(erro).__name__] += 1
        continue
    total += 1
    if anterior:
        resultado_anterior, _ = anterior.conferir(entrada)
        campos = ("secoes", "pendencias", "contagem", "pranchas")
        mudancas += any(resultado[chave] != resultado_anterior[chave] for chave in campos)
    situacoes.update(resultado["contagem"])
    for secao in resultado["secoes"]:
        if secao["id"].startswith("falha_"):
            falhas[secao["id"]] += 1
        if secao["id"] == "pavimento":
            hm.update(i["status"] for i in secao["itens"] if i["ref"].endswith("Hm"))
print("Entradas:", total, "| Situações:", dict(situacoes), "| Hm:", dict(hm), "| Falhas:", dict(falhas))
if anterior:
    print("Entradas com resultado alterado:", mudancas)
