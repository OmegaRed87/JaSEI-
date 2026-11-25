"""Reproduz a omissão de K declarado e, opcionalmente, mede o efeito no acervo."""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path

import sei_calculos as calculos


def conferir_curvas(curvas):
    entrada = {"terraplenagem": {"vias": [{"via": "Rua de teste", "curvas_verticais": curvas}]}}
    resultado, _ = calculos.conferir(entrada)
    return [p for p in resultado["pendencias"] if "inciso II" in p]


def divergencias_de_limite(entrada):
    for via in (entrada.get("terraplenagem") or {}).get("vias", []):
        for curva in via.get("curvas_verticais", []):
            L, i1, i2 = [calculos.num(curva.get(c)) for c in ("L_m", "i1_pct", "i2_pct")]
            declarado = calculos.num(curva.get("K_declarado"))
            if None in (L, i1, i2, declarado) or i1 == i2:
                continue
            recalculado = L / abs(i1 - i2)
            if all(math.isfinite(k) and k > 0 for k in (declarado, recalculado)):
                if (declarado < 8) != (recalculado < 8):
                    yield (f"{via.get('via') or 'via'}: item 2.4.3, inciso II "
                           f"({curva.get('pi') or 'curva'})", declarado, recalculado)


def acervo(raiz):
    valores, identidades = Counter(), set()
    arquivos = afetados = 0
    for raiz_atual, _, nomes in os.walk(raiz, followlinks=False):
        if "calculos_entrada.json" not in nomes:
            continue
        arquivo = Path(raiz_atual) / "calculos_entrada.json"
        if arquivo.is_symlink():
            continue
        entrada = json.loads(arquivo.read_text(encoding="utf-8"))
        resultado, _ = calculos.conferir(entrada)
        assert not any(s["id"].startswith("falha_") for s in resultado["secoes"])
        arquivos += 1
        candidatos = list(divergencias_de_limite(entrada))
        if candidatos:
            afetados += 1
            atuais = {item["ref"]: item["status"] for secao in resultado["secoes"] for item in secao["itens"]}
            for ref, declarado, recalculado in candidatos:
                assert atuais[ref] == ("VERIFICAR" if recalculado < 8 else "OK")
                valores[declarado, round(recalculado, 4)] += 1
            identidades.add(entrada.get("processo") or Path(raiz_atual).name)
    print(f"Entradas conferidas: {arquivos}. Entradas afetadas: {afetados}.")
    print(f"Identidades de processo afetadas: {len(identidades)}. Pares (K declarado, recalculado) e frequências: {dict(valores)}.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--acervo", type=Path)
    args = cli.parse_args()
    declarado = [{"pi": "PIV teste", "K_declarado": 5.878}]
    calculavel = [{"pi": "PIV teste", "L_m": 23.512, "i1_pct": 2, "i2_pct": -2}]
    assert math.isclose(23.512 / abs(2 - (-2)), 5.878)
    observado = conferir_curvas(declarado)
    controle = conferir_curvas(calculavel)
    print("K declarado 5,878, pendências de curva obtidas:", observado)
    print("Controle com L/A = 5,878, pendências de curva obtidas:", controle)
    assert observado == []
    assert len(controle) == 1 and "mínimo é 8" in controle[0]
    contraditoria = [{"pi": "PIV controle", "K_declarado": 7.795, "L_m": 46.192,
                      "i1_pct": 2, "i2_pct": -3.33}]
    entrada = {"terraplenagem": {"vias": [{"via": "Rua de teste", "curvas_verticais": contraditoria}]}}
    saida, _ = calculos.conferir(entrada)
    curva = next(it for secao in saida["secoes"] for it in secao["itens"] if "PIV controle" in it["ref"])
    print("K do perfil 7,795 e L/A = 46,192 ÷ 5,33 =", 46.192 / 5.33, "→", curva["status"], curva["texto"])
    assert curva["status"] == "OK"
    assert not conferir_curvas(contraditoria)
    if args.acervo:
        acervo(args.acervo)
