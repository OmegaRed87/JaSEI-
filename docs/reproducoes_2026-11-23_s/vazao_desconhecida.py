"""Distingue vazão desconhecida de zero e confere a capacidade geométrica."""
import argparse
import json
from collections import Counter
from math import isclose, pi, sqrt
from pathlib import Path

from sei_calculos import conferir, num, vazao_ls

def rede(entrada):
    resultado, _ = conferir(entrada)
    return next((s for s in resultado["secoes"] if s["id"] == "rede"), None)

def capacidade_ls(dn_m, declividade, manning):
    area = pi * dn_m**2 / 4
    raio = dn_m / 4
    return 1000 * area * raio**(2/3) * sqrt(declividade) / manning

teste = {"rede": [{
    "pv_mont": "PV-A", "pv_jus": "PV-B", "dn": 400, "extensao": 10,
    "cota_fundo_mont": 20, "cota_fundo_jus": 19.9, "n": 0.013,
}]}
saida = rede(teste)
linha, = saida["tabela"]
assert isclose(linha["Q plena (L/s)"], capacidade_ls(0.4, 0.01, 0.013), abs_tol=0.051)
assert linha["Q norma (L/s)"] == linha["Q parâmetros do projeto (L/s)"] == linha["V (m/s)"] == 0
assert linha["Q declarada (L/s)"] is None
assert not any("vazão" in item["texto"].lower() for item in saida["itens"])
print("Sem área e Q declarada: vazões calculadas 0,0 L/s e velocidade 0,0 m/s.")
print("A geometria fornece só Q plena de 208,3 L/s; vazões e velocidade de operação são indeterminadas.")

parser = argparse.ArgumentParser()
parser.add_argument("--acervo", type=Path, help="Pasta caixa instalada, somente leitura")
params = parser.parse_args()
if params.acervo:
    contagem = Counter()
    for arq in params.acervo.glob("*/*/calculos_entrada.json"):
        entrada = json.loads(arq.read_text(encoding="utf-8"))
        trechos = entrada.get("rede") or []
        montantes = {str(t.get("pv_jus", "")).strip() for t in trechos}
        sem_dados = [
            t for t in trechos if str(t.get("pv_mont", "")).strip() not in montantes
            and num(t.get("area_ha")) is None and num(t.get("area_acum_ha")) is None
            and vazao_ls(t.get("q_proj_ls")) is None
        ]
        if not sem_dados:
            continue
        secao = rede(entrada)
        if not secao:
            continue
        for t in sem_dados:
            ref = f"{str(t.get('pv_mont', '')).strip()}→{str(t.get('pv_jus', '')).strip()}"
            for linha in secao["tabela"]:
                if linha["Trecho"] != ref or not linha["Q plena (L/s)"] or linha["Q norma (L/s)"] != 0:
                    continue
                decl = (num(t["cota_fundo_mont"]) - num(t["cota_fundo_jus"])) / num(t["extensao"])
                assert isclose(linha["Q plena (L/s)"], capacidade_ls(linha["DN (mm)"] / 1000, decl, linha["n"]),
                               abs_tol=0.051)
                contagem[linha["Q plena (L/s)"]] += 1
    print("Cabeceiras reais sem os três campos de contribuição, por capacidade plena (L/s):", dict(contagem))
