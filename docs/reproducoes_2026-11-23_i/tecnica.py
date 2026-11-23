"""Recobrimento por localização e comparação agregada no acervo em modo leitura."""
import argparse
from collections import Counter
import inspect
import json
from pathlib import Path

import sei_calculos as sc

ORIGINAL = 'else (t.get("sem_area") or fora_da_via(t))'
AJUSTADO = 'else fora_da_via(t)'
codigo = inspect.getsource(sc.conferir_rede)
assert codigo.count(ORIGINAL) == 1
namespace = vars(sc).copy()
exec(compile(codigo.replace(ORIGINAL, AJUSTADO), "<comparação>", "exec"), namespace)


def conferir(entrada, ajustado=False):
    original = sc.conferir_rede
    try:
        if ajustado:
            sc.conferir_rede = namespace["conferir_rede"]
        return sc.conferir(entrada)[0]
    finally:
        sc.conferir_rede = original


def recobrimentos(resultado):
    return [i for s in resultado["secoes"] for i in s["itens"]
            if i["texto"].startswith("Recobrimento estimado")]


def cargas(resultado):
    return [linha["Carga estimada (kN/m)"] for s in resultado["secoes"]
            for linha in s.get("tabela", []) if "Carga estimada (kN/m)" in linha]


def real(raiz):
    totais = Counter()
    mudancas = Counter()
    for path in sorted(raiz.rglob("calculos_entrada.json")):
        try:
            entrada = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            totais["ilegíveis"] += 1
            continue
        atual = conferir(entrada)
        novo = conferir(entrada, ajustado=True)
        totais["entradas"] += 1
        totais["trechos"] += len(entrada.get("rede") or [])
        totais["falhas de seção"] += sum(
            s["titulo"].startswith("Conferência — ") for s in atual["secoes"]
        )
        if entrada.get("pranchas"):
            totais["entradas com pranchas"] += 1
        if atual["secoes"] != novo["secoes"]:
            totais["entradas alteradas"] += 1
            mudancas["pendências a mais"] += len(novo["pendencias"]) - len(atual["pendencias"])
            mudancas["entradas com pendências alteradas"] += atual["pendencias"] != novo["pendencias"]
            mudancas["entradas alteradas fora da caixa"] += path.relative_to(raiz).parts[0] != "caixa"
            antes_textos = Counter((i["status"], i["texto"]) for i in recobrimentos(atual))
            depois_textos = Counter((i["status"], i["texto"]) for i in recobrimentos(novo))
            for (status, _), n in (depois_textos - antes_textos).items():
                mudancas[f"linhas novas de recobrimento {status}"] += n
            pares = list(zip(cargas(atual), cargas(novo), strict=True))
            n_cargas = sum(a != b for a, b in pares)
            mudancas["cargas estimadas alteradas"] += n_cargas
            mudancas["entradas com cargas alteradas"] += bool(n_cargas)
            antes = Counter(i["status"] for i in recobrimentos(atual))
            depois = Counter(i["status"] for i in recobrimentos(novo))
            mudancas["novos VERIFICAR de recobrimento"] += depois["VERIFICAR"] - antes["VERIFICAR"]
    print(dict(totais), dict(mudancas))


def sintetico():
    trecho = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50,
              "cota_terreno_mont": 102, "cota_terreno_jus": 101,
              "cota_fundo_mont": 100.2, "cota_fundo_jus": 100,
              "dn": 600, "q_proj_ls": 100}
    esperado = 101 - 100 - 0.6 - 0.06
    assert abs(esperado - 0.34) < 1e-9
    for alteracao, antes, depois in [
        ({}, "ALERTA", "VERIFICAR"),
        ({"fora_da_via": False}, "VERIFICAR", "VERIFICAR"),
        ({"fora_da_via": True}, "ALERTA", "ALERTA"),
        ({"pv_jus": "PVEL"}, "ALERTA", "ALERTA"),
    ]:
        entrada = {"rede": [trecho | alteracao]}
        resultado = conferir(entrada)
        resultado_ajustado = conferir(entrada, ajustado=True)
        atual = recobrimentos(resultado)
        ajustado = recobrimentos(resultado_ajustado)
        assert atual[0]["status"] == antes, atual
        assert ajustado[0]["status"] == depois, ajustado
        if not alteracao:
            assert cargas(resultado)[0] < cargas(resultado_ajustado)[0]
            print("Carga estimada (kN/m):", cargas(resultado)[0], "→", cargas(resultado_ajustado)[0])
        print(alteracao, f"recobrimento {esperado:.2f} m", antes, "→", depois)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--acervo", type=Path)
    args = parser.parse_args()
    if args.acervo:
        real(args.acervo)
    sintetico()
