"""Casos controlados da 9ª revisão."""
import math

import sei_calculos as C
import sei_desenho as D


def lancamento(dn):
    return C.conferir_lancamentos(C.Conferencia(), {
        "ligacao_predial": True,
        "lancamentos": [{"tipologia": "sarjeta", "dn_mm": dn, "q_ls": "0,01 m³/s"}],
    })


for dn in ("80 mm", "80 m²", "80 L/s"):
    secao = lancamento(dn)
    valor = secao["tabela"][0]["DN (mm)"]
    ok = any(i["status"] == "OK" for i in secao["itens"])
    print(f"C1 {dn}: DN={valor}, OK={ok}; esperado: {dn == '80 mm'} para OK.")
    assert valor == 80 and ok


def pontos_baixos(cotas):
    conf = C.Conferencia()
    estacas = [dict(estaca=str(i), dist_m=i * 20, cota_greide=cota, cota_terreno=100)
               for i, cota in enumerate(cotas)]
    via = dict(via="Rua Alfa", estacas=estacas,
               cruzamentos=[dict(estaca="1", via="Rua Beta", captacao=False)])
    C.conferir_terraplenagem(conf, {"terraplenagem": {"vias": [via]}})
    return [(i["status"], i["texto"]) for i in conf.secoes[0]["itens"]
            if "Ponto baixo" in i["texto"]]


vale = pontos_baixos([101, 100, 101, 102])
patamar = pontos_baixos([101, 100, 100, 101])
descida = pontos_baixos([101, 100, 100, 99])
print("C2 vale:", vale, "| patamar mínimo:", patamar, "| patamar em descida:", descida)
assert vale[0][0] == "VERIFICAR" and not patamar and not descida

for espessura in ("400 mm", "0,4 m", 40, "40 m²", -40):
    valor = C.espessura_cm(espessura)
    svg = D.camadas({"secoes": [{"camadas": [{"camada": "base", "espessura_cm": espessura}]}]})
    print(f"C3 {espessura!r}: espessura normalizada={valor}")
    assert valor == (-40 if espessura == -40 else 40)
    if espessura == "40 m²":
        assert svg == D.camadas({"secoes": [{"camadas": [{"camada": "base", "espessura_cm": 40}]}]})

q = math.pi * .6**2 / 4 * (.6 / 4)**(2 / 3) * math.sqrt(.01) / .010
v = (1 + 3) / 2 * 30 + (3 + 5) / 2 * 50
print(f"Controles independentes: Manning a seção plena {q:.6f} m³/s; semi-distância {v:.0f} m³.")
assert math.isclose(C.volume_semidistancia([0, 30, 80], [1, 3, 5]), v)

base = {"pv_mont": "PV A", "pv_jus": "LANÇAMENTO", "dn": 600, "extensao": 20,
        "cota_fundo_mont": 99, "cota_fundo_jus": 98.8,
        "cota_terreno_mont": 101, "cota_terreno_jus": 99.8,
        "q_proj_ls": 10}
for local in ({}, {"fora_da_via": False}, {"fora_da_via": True}):
    conf = C.Conferencia()
    C.conferir_rede(conf, {"rede": [base | local]})
    resultado = [i["status"] for i in conf.secoes[0]["itens"]
                 if "na chegada ao lançamento" in i["texto"]]
    esperado = "VERIFICAR" if local.get("fora_da_via") is False else "ALERTA"
    print("A1", local, resultado, "| controle:", esperado)
    assert resultado == [esperado]

for vazao in (1, "1000 L/s", -1):
    conf = C.Conferencia()
    secao = C.conferir_bueiros(conf, {"bueiros": [
        {"tipo": "celular", "base_m": 1, "altura_m": 1, "q_m3s": vazao, "hw_montante_m": 1},
    ]})
    print(f"C4 bueiro com {vazao!r}:", secao)
    if vazao == 1:
        controle = secao
    elif vazao == "1000 L/s":
        assert secao != controle and any("1.000,00 m³/s" in i["texto"] for i in secao["itens"])
    else:
        assert not secao["itens"] and secao["tabela"][0]["Carga necessária (m)"] == 0.13
