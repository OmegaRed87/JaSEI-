"""Reproduções da 11ª rodada. Execute com PYTHONPATH=./repo e HOME temporário."""
from itertools import accumulate
from math import sqrt

import sei_calculos as calculos


def hidrograma_independente(duracao):
    # Bacia de 1 km², TR 10 anos, tc 20 min, CN 86, passo 2,5 min.
    passo = 2.5
    n = round(duracao / passo)
    chuva = [64.3044 * 10**0.1471 * t / (t + 24.8)**0.974711
             for t in (i * passo for i in range(n + 1))]
    incrementos = sorted((b - a for a, b in zip(chuva, chuva[1:])), reverse=True)
    blocos = [*reversed(incrementos[2::2]), incrementos[0], *incrementos[1::2]]
    s = 25400 / 86 - 254
    efetiva = [0.0]
    for total in accumulate(blocos):
        excesso = max(total - s / 5, 0)
        efetiva.append(excesso**2 / (excesso + s))
    tp = passo / 2 + 0.6 * 20
    tb = 2.67 * tp
    pico = 2.08 * 60 / tp
    resposta = [pico * max(0, min(t / tp, (tb - t) / (tb - tp)))
                for t in (i * passo for i in range(1, 1 + int(tb / passo)))]
    vazoes = [0.0] * (n + len(resposta))
    for i, (a, b) in enumerate(zip(efetiva, efetiva[1:])):
        for j, unitario in enumerate(resposta):
            vazoes[i + j] += (b - a) / 10 * unitario
    return max(vazoes)


def duracao_hut():
    dados = {"area_km2": 1, "tc_min": 20, "CN": 86, "T": 10,
             "estrutura": "bueiro", "metodo": "HUT", "duracao_min": 1440, "q_proj": 27.6}
    rel, _ = calculos.conferir({"hut": dados})
    item = next(i for i in rel["secoes"][0]["itens"] if i["ref"] == "Vazão máxima")
    completo, truncado = hidrograma_independente(1440), hidrograma_independente(360)
    erro = abs(dados["q_proj"] - completo) / completo
    print(f"C1: {item['status']} — {item['texto']}")
    print(f"Controle: chuva de 1440 min: {completo:.3f} m³/s, diferença {erro:.2%}; 360 min: {truncado:.3f} m³/s")
    assert item["status"] == "VERIFICAR" and "25,37" in item["texto"] and erro < 0.05


def tr_ausente():
    dados = {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1}
    rel, _ = calculos.conferir({"reservatorio": dados})
    item = next(i for i in rel["secoes"][0]["itens"] if i["ref"] == "Período de retorno")
    print(f"C2: sem T no projeto: {item['status']} — {item['texto']}; esperado cálculo do mínimo com TR adotado inconclusivo")
    assert item["status"] == "OK"


def dissipador():
    dados = {"tipo": "bacia SAF", "v_ms": 4, "lamina_m": 0.2}
    rel, _ = calculos.conferir({"dissipadores": [dados]})
    sec = rel["secoes"][0]
    tabela = sec["tabela"][0]
    fr = dados["v_ms"] / sqrt(9.81 * dados["lamina_m"])
    print(f"C3: Fr={fr:.2f}; Q ausente; {sec['itens'][0]['texto']}")
    print(f"'Tipos adequados': {tabela['Tipos adequados']}; esperado SAF apenas condicional a Q ≤ 11,3 m³/s")
    assert tabela["Q (m³/s)"] is None and "bacia SAF" in tabela["Tipos adequados"]


def tubo_ps2():
    trecho = {
        "pv_mont": "PV1", "pv_jus": "PV2", "extensao": 40, "dn": 600,
        "material": "concreto", "classe_tubo": "PS-2", "q_proj_ls": 100,
        "cota_fundo_mont": 100, "cota_fundo_jus": 99,
        "cota_terreno_mont": 102, "cota_terreno_jus": 101, "fora_da_via": False,
    }
    rel, _ = calculos.conferir({"rede": [trecho]})
    sec = rel["secoes"][0]
    t = sec["tabela"][0]
    aviso = next(i["texto"] for i in sec["itens"] if i["ref"] == "Classe dos tubos")
    print(f"C4: classe gravada PS-2; coluna {t['Classe do projeto']!r}; {aviso}")
    assert not t["Classe do projeto"] and aviso.startswith("O projeto não informa a classe")


if __name__ == "__main__":
    duracao_hut()
    tr_ausente()
    dissipador()
    tubo_ps2()
