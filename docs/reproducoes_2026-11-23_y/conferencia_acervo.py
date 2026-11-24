"""Controles técnicos e leitura de acervo, sem emitir nomes ou conteúdo dos processos."""
from collections import Counter
import json
from math import pi
from os import walk
from pathlib import Path

import sei_bdi
import sei_calculos
import sei_tabelas

raiz = Path("/home/gustavo/sei_coleta")
contagem = Counter()
for pasta, dirs, arquivos in walk(raiz):
    dirs[:] = [d for d in dirs if d not in {".git", ".claude", ".config"}
               and not d.startswith("cache_")]
    if "calculos_entrada.json" not in arquivos:
        continue
    contagem["entradas"] += 1
    entrada = json.loads((Path(pasta) / "calculos_entrada.json").read_text())
    resultado, _ = sei_calculos.conferir(entrada)
    for secao in resultado["secoes"]:
        contagem["falhas de seção"] += secao["id"].startswith("falha_")
        contagem["alertas de vazão desconhecida"] += sum(
            "Falta base para calcular a vazão" in i["texto"] for i in secao["itens"]
        )
print(dict(contagem), flush=True)

trecho = {"pv_mont": "A", "pv_jus": "B", "dn": 400, "extensao": 10,
          "cota_fundo_mont": 20, "cota_fundo_jus": 19.9, "n": 0.013}
esperado = pi * 0.4**2 / 4 * (0.4 / 4)**(2 / 3) * 0.01**0.5 / 0.013 * 1000
for extra, q_esperado in (({}, None), ({"q_proj_ls": 0}, 0)):
    res, _ = sei_calculos.conferir({"rede": [trecho | extra]})
    rede = next(s for s in res["secoes"] if s["id"] == "rede")
    linha, = rede["tabela"]
    assert linha["Q plena (L/s)"] == round(esperado, 1)
    assert linha["Q norma (L/s)"] == q_esperado
print(f"Manning independente: {esperado:.3f} L/s; Q desconhecida e zero confirmado.", flush=True)

sei_tabelas.PASTA_UNIDADE = Path("/home/gustavo/40_Tabelas Atuais")
planilhas = {arq for tipo in sei_bdi.PASTAS
            for _, arqs in sei_bdi._edicoes(tipo).values() for arq in arqs}
quadros = avisos = 0
for arq in sorted(planilhas):
    lidos, alertas = sei_bdi._ler(arq)
    quadros += len(lidos)
    avisos += len(alertas)
print(f"BDI: {len(planilhas)} arquivos, {quadros} quadros, {avisos} alertas.", flush=True)

modelos = sorted((raiz / "modelos/gercon/orcamento").glob("*.xls"))
assinatura = bytes.fromhex("d0cf11e0a1b11ae1")
def xls_binario(arq):
    with arq.open("rb") as entrada:
        return entrada.read(8) == assinatura
print(f"Modelos XLS: {len(modelos)}, binários OLE: {sum(map(xls_binario, modelos))}.")
