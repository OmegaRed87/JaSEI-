"""Teste de recobrimento e comparação opcional em memória com o acervo."""
import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import sei_calculos as s

fora_original = s.fora_da_via


def sem_inferencia_pela_fonte(trecho):
    return fora_original({**trecho, "fonte": ""})


def resolver(trecho):
    return sem_inferencia_pela_fonte(trecho) if trecho.get("sem_area") else fora_original(trecho)


def secao(res):
    return next(x for x in res["secoes"] if x["id"] == "rede")


def sintetico():
    trecho = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50,
              "cota_terreno_mont": 102, "cota_terreno_jus": 101,
              "cota_fundo_mont": 100.2, "cota_fundo_jus": 100,
              "dn": 600, "q_proj_ls": 100,
              "fonte": "Memorial da rede e do lançamento, tabela de PV"}
    entrada = {"rede": [trecho]}
    rec = 101 - 100 - 0.60 - 0.06
    # Equação de Marston para a terra e carga de uma roda ABTC espalhada até a geratriz.
    b, de = 1.32, 0.72
    terra = (1 - math.exp(-0.30 * rec / b)) / 0.30 * 18 * b**2
    roda = 1.2 * 75 * de / ((0.20 + 1.4 * rec) * (0.50 + 1.4 * rec))
    carga = round((terra + roda) / 1.5, 1)
    atual, _ = s.conferir(entrada)
    with patch.object(s, "fora_da_via", resolver):
        esperado, _ = s.conferir(entrada)
    for res, status, q in ((atual, "ALERTA", 15.9), (esperado, "VERIFICAR", carga)):
        rede = secao(res)
        assert any(i["status"] == status and "Recobrimento estimado de 0,34 m" in i["texto"] for i in rede["itens"])
        assert rede["tabela"][0]["Carga estimada (kN/m)"] == q
    assert len(esperado["pendencias"]) == len(atual["pendencias"]) + 1
    print(f"Recobrimento {rec:.2f} m, posição desconhecida → ALERTA e 15,9 kN/m × VERIFICAR e {carga:.1f} kN/m.")


def acervo(caminhos):
    c = Counter()
    classes = Counter()
    for l in caminhos:
        entrada = json.loads(Path(l.rstrip("\n")).read_text())
        atual, _ = s.conferir(entrada)
        with patch.object(s, "fora_da_via", resolver):
            alternativa, _ = s.conferir(entrada)
        c["entradas"] += 1
        c["falhas de seção"] += sum(x["id"].startswith("falha_") for x in atual["secoes"])
        c["trechos"] += len(entrada.get("rede") or [])
        if atual["secoes"] != alternativa["secoes"]:
            c["entradas com mudança"] += 1
            c["pendências adicionais"] += len(alternativa["pendencias"]) - len(atual["pendencias"])
            for a, b in zip(secao(atual)["tabela"], secao(alternativa)["tabela"]):
                c["cargas alteradas"] += a.get("Carga estimada (kN/m)") != b.get("Carga estimada (kN/m)")
                ca, cb = (x.get("Classe (NBR 8890, estimada)") for x in (a, b))
                if ca != cb:
                    c["classes estimadas alteradas"] += 1
                    classes[f"{ca} → {cb}"] += 1
            for i in secao(alternativa)["itens"]:
                if i["status"] == "VERIFICAR" and "Recobrimento estimado" in i["texto"] and i not in secao(atual)["itens"]:
                    c["recobrimentos reclassificados"] += 1
    print(dict(c))
    print("Classes estimadas:", dict(classes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--acervo", action="store_true", help="lê da entrada padrão a lista de caminhos do acervo")
    args = parser.parse_args()
    sintetico()
    if args.acervo:
        acervo(sys.stdin)
