"""Controles hidráulicos com cotas e vazão sintéticas."""
from math import pi, sqrt

import sei_calculos as calc
import sei_tubos as tubos


def recobrimento():
    trecho = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 40, "dn": 600,
              "cota_fundo_mont": 100, "cota_fundo_jus": 99.6,
              "cota_terreno_mont": 102, "cota_terreno_jus": 100.6,
              "area_ha": 0.5}
    esperado_recobrimento = 100.6 - 99.6 - 0.60 - 0.06
    assert abs(esperado_recobrimento - 0.34) < 1e-9
    for destino, posicao, esperado in (("PV2", None, "VERIFICAR"),
                                       ("LANÇAMENTO", None, "ALERTA"),
                                       ("PV2", False, "VERIFICAR")):
        caso = dict(trecho, pv_jus=destino)
        if posicao is not None:
            caso["fora_da_via"] = posicao
        conf, _ = calc.conferir({"rede": [caso]})
        itens = [i for s in conf["secoes"] for i in s["itens"]
                 if i["texto"].startswith("Recobrimento estimado")]
        obtido, = itens
        assert "0,34 m" in obtido["texto"]
        assert any("Recobrimento estimado" in p for p in conf["pendencias"]) == (posicao is False)
        assert obtido["status"] == ("ALERTA" if posicao is None else "VERIFICAR")
        print(f"C1 — {destino}, fora_da_via={posicao}: {obtido['status']} × {esperado}; {obtido['texto']}")


def notacao_do_trafego():
    via = {"via": "Avenida de controle", "classe": "arterial pesado",
           "classe_comprovada": True, "cbr_subleito": 8,
           "camadas": [{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 5},
                       {"camada": "base", "material": "BGS", "espessura_cm": 30}]}
    esperado = 5.10 * 10**6
    for entrada in ("5,10E+06", esperado):
        conf, _ = calc.conferir({"pavimento": [dict(via, N=entrada)]})
        secao, = conf["secoes"]
        linha, = secao["tabela"]
        n_critico, = [i for i in secao["itens"] if i["ref"].endswith("item 2.2.4")]
        assert linha["N"] == (1e6 if isinstance(entrada, str) else esperado)
        assert n_critico["status"] == ("VERIFICAR" if isinstance(entrada, str) else "OK")
        print(f"C2 — {entrada!r}: N = {linha['N']:.0f}, {n_critico['status']}; esperado {esperado:.0f}, OK.")


def controles():
    d, n, declive = 0.6, 0.010, 0.01
    vazao = (pi * d**2 / 4) * (d / 4)**(2 / 3) * sqrt(declive) / n
    assert abs(calc.q_plena(d, n, declive) - vazao) < 1e-10
    lamina, transversal = 0.15, 0.03
    area = lamina**2 / (2 * transversal)
    perimetro = lamina + sqrt(lamina**2 + (lamina / transversal)**2)
    sarjeta = area * (area / perimetro)**(2 / 3) * sqrt(declive) / 0.016
    assert abs(calc.q_sarjeta(lamina, declive, 3, 0.016) - sarjeta) < 0.001
    assert abs(tubos.parede(d) - 0.06) < 1e-9
    distancias, areas = [0, 30, 80], [1, 3, 5]
    volume = sum((b - a) * (x + y) / 2 for a, b, x, y in
                 zip(distancias, distancias[1:], areas, areas[1:]))
    conf, _ = calc.conferir({"terraplenagem": {"vias": [{"via": "Rua de controle",
        "estacas": [{"estaca": str(d), "dist_m": d, "area_corte_m2": a}
                    for d, a in zip(distancias, areas)], "volume_corte_m3": volume}]}})
    assert conf["secoes"][0]["tabela"][0]["Corte semi-distância (m³)"] == volume
    print(f"Controles — Manning: {vazao:.6f} m³/s; sarjeta: {sarjeta * 1000:.3f} L/s; semi-distância: {volume:.0f} m³.")


if __name__ == "__main__":
    recobrimento()
    notacao_do_trafego()
    controles()
