"""Compara fórmulas com contas diretas e verifica os leitores em arquivos instalados."""
from collections import Counter
from math import isclose, pi, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import sei_bdi
import sei_calculos as c
import sei_orcamento
import sei_tabelas

diam, n, declive = 0.4, 0.013, 0.012
esperado = pi * diam**2 / 4 * (diam / 4)**(2 / 3) * sqrt(declive) / n
obtido = c.q_plena(diam, n, declive)
assert isclose(obtido, esperado)
print("Manning, DN 400:", round(obtido * 1000, 3), "L/s")
distancias, secoes = [0, 20, 50], [4, 10, 2]
esperado = 20 * (4 + 10) / 2 + 30 * (10 + 2) / 2
obtido = c.volume_semidistancia(distancias, secoes)
assert isclose(obtido, esperado)
print("Semi-distâncias:", obtido, "m³")

res, _ = c.conferir({"reservatorio": {
    "area_ha": 26.41, "c_pos": 0.6, "tc_min": 10.1, "T": 10, "kc": 1.25,
    "qs_proj": 2.95, "d_orificio": 0.6, "cd_orificio": 0.62, "profundidade_util": 1.1,
    "n_orificios": 1,
}})
chuva = 60 * 64.3044 * 10**0.1471 / (10.1 + 24.8)**0.974711
limite = 0.15 * chuva * 26.41 / 360
orificio = 0.62 * pi * 0.6**2 / 4 * sqrt(2 * 9.81 * (1.1 - 0.3))
assert orificio < limite < 2.95 / 1.05
itens = [i for i in res["secoes"][0]["itens"] if i["ref"] == "Vazão de saída"]
assert len(itens) == 2 and all(i["status"] == "VERIFICAR" for i in itens)
print(f"Reservatório: limite {limite:.4f}, orifício {orificio:.4f}, declarado 2,9500 m³/s")

sei_tabelas.PASTA_UNIDADE = Path("/home/gustavo/40_Tabelas Atuais")
for tipo in ("civil", "infra"):
    totais = Counter()
    for _, arquivos in sei_bdi._edicoes(tipo).values():
        for arquivo in arquivos:
            quadros, alertas = sei_bdi._ler(arquivo)
            totais.update(arquivos=1, quadros=len(quadros), alertas=len(alertas))
    print("BDI", tipo, dict(totais))

modelos = Path("/home/gustavo/sei_coleta/modelos/gercon/orcamento")
for indice, arquivo in enumerate(sorted(modelos.glob("*.xls")), 1):
    try:
        with TemporaryDirectory() as tmp:
            sei_orcamento.para_xlsx(arquivo, tmp)
    except (RuntimeError, OSError) as exc:
        print(f"XLS {indice}: conversão indisponível ({type(exc).__name__})")
    else:
        resultado = sei_orcamento.conferir(arquivo)
        print(f"XLS {indice}: itens={resultado['itens']}; achados={len(resultado['achados'])}")
