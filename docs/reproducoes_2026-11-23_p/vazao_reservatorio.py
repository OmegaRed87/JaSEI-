"""Recálculo independente do limite pré-ocupação e do orifício de fundo."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path

import sei_calculos


def resultado(reservatorio):
    res, _ = sei_calculos.conferir({"reservatorio": reservatorio})
    return res["secoes"][0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reais", action="store_true")
    args = parser.parse_args()
    entrada = {"area_ha": 26.41, "c_pos": 0.6, "tc_min": 10.1, "T": 10, "kc": 1.25,
               "qs_proj": 2.95, "d_orificio": 0.6, "cd_orificio": 0.62, "profundidade_util": 1.1,
               "n_orificios": 1}
    intensidade = 60 * 64.3044 * 10 ** 0.1471 / (10.1 + 24.8) ** 0.974711
    limite = 0.15 * intensidade * 26.41 / 360
    orificio = 0.62 * math.pi * 0.6**2 / 4 * math.sqrt(2 * 9.81 * (1.1 - 0.3))
    print(f"Conta independente (m³/s): limite {limite:.4f}, orifício {orificio:.4f}, declarado 2,9500")
    itens = [i for i in resultado(entrada)["itens"] if i["ref"] == "Vazão de saída"]
    for i in itens:
        print(i["status"], i["texto"])
    assert orificio < limite < 2.95 / 1.05 and [i["status"] for i in itens] == ["OK", "VERIFICAR"]
    print("Esperado: indicar que a declarada excede o limite e que a saída tem dados divergentes.")

    if args.reais:
        base = Path("/home/gustavo/sei_coleta")
        raizes = [base / "caixa", *base.glob("unidades/*/caixa")]
        arquivos = {p.resolve() for raiz in raizes if raiz.is_dir()
                    for lote in raiz.iterdir() if lote.is_dir()
                    for p in lote.glob("*/calculos_entrada.json")}
        impacto = Counter()
        for arquivo in sorted(arquivos):
            ent = json.loads(arquivo.read_text())
            res, _ = sei_calculos.conferir(ent)
            secao = next((s for s in res["secoes"] if s["id"] == "reservatorio"), None)
            if not secao or not secao["tabela"]:
                continue
            linha = secao["tabela"][0]
            vazao = sei_calculos.vazao_m3s(ent["reservatorio"].get("qs_proj"))
            ok = any(i["ref"] == "Vazão de saída" and i["status"] == "OK" for i in secao["itens"])
            if ok and vazao is not None and vazao > 1.05 * linha["Q pré (m³/s)"]:
                impacto[vazao, linha["Q saída (m³/s)"], linha["Q pré (m³/s)"]] += 1
        print("Arquivos reais recalculados em memória:", len(arquivos))
        print("Impacto por (declarada, calculada, limite), em m³/s:", dict(impacto))


if __name__ == "__main__":
    main()
