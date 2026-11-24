"""Controle independente de Hm com as grandezas do caso observado no acervo."""
from math import log, log10
import sei_calculos

entrada = {
    "pavimento": [{
        "via": "Via de teste",
        "N": "1,1 x 10^6",
        "cbr_subleito": 10,
        "cbr_substituicao": 11,
        "espessura_substituicao_cm": 15,
        "camadas": [
            {"camada": "revestimento", "material": "CBUQ faixa C", "espessura_cm": 5},
            {"camada": "base", "material": "BGS", "espessura_cm": 17},
            {"camada": "sub-base", "material": "BGS", "espessura_cm": 15},
        ],
    }]
}


def hm():
    resultado, _ = sei_calculos.conferir(entrada)
    return next(i for i in resultado['secoes'][0]['itens'] if i['ref'].endswith('Hm'))


t = (log10(1_100_000) - 3) / 6
h10 = 23.5 + t * (54 - 23.5)
h12 = 21.5 + t * (47 - 21.5)
h11 = h10 + log(11 / 10) / log(12 / 10) * (h12 - h10)
assert 5 * 2 + 17 + 15 == 42
assert hm()['status'] == 'OK' and f'{h10:.1f}'.replace('.', ',') in hm()['texto']
print(f"Sem CBR adotado → {hm()['status']} com CBR original. Esperado: Hm inconclusivo.")
print(f"Controle do ábaco: Hm(10%) = {h10:.2f} cm, Hm(11%) = {h11:.2f} cm; estrutura = 42 cm equivalentes.")
entrada['pavimento'][0]['cbr_dimensionamento'] = 11
assert hm()['status'] == 'OK' and f'{h11:.1f}'.replace('.', ',') in hm()['texto']
print("CBR 11% explicitamente adotado → OK, com a espessura exigida correspondente.")
