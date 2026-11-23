"""Reproduções C1 a C3, com entradas sintéticas."""
import sei_calculos as C
import sei_desenho as D



estacas = [dict(estaca=str(k), dist_m=20*k, cota_terreno=100, cota_greide=100.85) for k in range(2)]
via = dict(via="Rua Alfa", estacas=estacas, espessura_pavimento_cm="0,40 m")
entrada = {"terraplenagem": {"vias": [via]}}
desenho = D.desenho_automatico("Greide da Rua Alfa", entrada)
svg = D.greide(desenho)
controle = D.greide(dict(desenho, espessura_cm=40))
barras = lambda conteudo: conteudo.count('stroke-width="5"')
print("C1 barras de aterro:", barras(svg), "| esperado:", barras(controle), "| aterro independente:", 100.85 - .40 - 100)
assert barras(svg) == 2 and barras(controle) == 0
camadas = D.camadas({"secoes": [{"camadas": [{"camada": "base", "espessura_cm": "400 mm"}]}]})
assert "400,0 cm" in camadas or "400.0 cm" in camadas

lanc = dict(tipologia="sarjeta", dn_mm=100, q_ls="0,03 m³")
conf = C.Conferencia()
sec = C.conferir_lancamentos(conf, {"ligacao_predial": True, "lancamentos": [lanc]})
print("C2 vazão exibida:", sec["tabela"][0]["Q (L/s)"], "| esperado:", "vazão ausente (volume sem duração)")
assert sec["tabela"][0]["Q (L/s)"] == .03
assert any(it["status"] == "OK" for it in sec["itens"])

est = [dict(estaca=str(k), dist_m=20*k, cota_terreno=100) for k in range(3)]
est[0]["cota_greide"], est[1]["cota_greide"] = 100.2, 100
via = dict(via="Rua Alfa", estacas=est, cruzamentos=[dict(estaca="1", via="Rua Beta", captacao=True)])
def aprova_ponto_baixo():
    conf = C.Conferencia()
    C.conferir_terraplenagem(conf, {"terraplenagem": {"vias": [via]}})
    return any(it["status"] == "OK" and "Ponto baixo" in str(it) for it in conf.secoes[0]["itens"])

assert aprova_ponto_baixo()
est[2]["cota_greide"] = 99.8
assert not aprova_ponto_baixo()
est[2]["cota_greide"] = 100.2
assert aprova_ponto_baixo()
print("C3 cruzamento no meio: OK com greide de jusante omitido | esperado: ponto baixo inconclusivo")
