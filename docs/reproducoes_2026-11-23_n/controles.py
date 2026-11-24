"""Controles independentes de hidráulica, pavimento, orçamento e cota."""
from datetime import datetime
from decimal import Decimal
from math import exp, isclose, log, log10, pi, sqrt
from unittest.mock import patch

from jasei import cota_claude
import sei_calculos as cal
import sei_dwg
import sei_orcamento
import sei_tubos

diametro, n, declividade = 0.4, 0.013, 0.012
manning = (pi * diametro**2 / 4) * (diametro / 4)**(2 / 3) * sqrt(declividade) / n
assert isclose(cal.q_plena(diametro, n, declividade), manning)
assert cal.volume_semidistancia([0, 20, 50], [2, 4, 0]) == 120
orificio = 0.63 * (pi * 0.30**2 / 4) * sqrt(2 * 9.81 * 0.45)
assert isclose(cal.bueiro_orificio(pi * 0.30**2 / 4, 0.45), orificio)
largura_vala = 0.6 + 2 * 0.06 + 0.6
terra = 18 * largura_vala**2 * (1 - exp(-0.3 * 1.2 / largura_vala)) / 0.3
assert isclose(sei_tubos.carga(0.6, 1.2, False)["ensaio"], terra / 1.5)
preco = Decimal("9286.46") * Decimal("0.75")
assert sei_orcamento.r2(float(preco)) == 6964.85
print(f"Manning {manning*1000:.3f} L/s, semi-distância 120 m³, orifício {orificio:.3f} m³/s.")
print(f"Ensaio sem roda {terra / 1.5:.3f} kN/m, preço arredondado R$ 6.964,85.")

t = (log10(1_100_000) - 3) / 6
h10 = 23.5 + t * (54 - 23.5)
h12 = 21.5 + t * (47 - 21.5)
h11 = h10 + log(11 / 10) / log(12 / 10) * (h12 - h10)
for original, substituicao, adotado, h in [(10, 11, None, h10), (12, 10, None, h10),
                                           (7, 10, None, h10), (10, 11, 11, h11)]:
    via = {"via": "Via sintética", "N": 1_100_000, "cbr_subleito": original,
           "cbr_substituicao": substituicao, "espessura_substituicao_cm": 15,
           "camadas": [{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 5},
                       {"camada": "base", "material": "BGS", "espessura_cm": 17},
                       {"camada": "sub-base", "material": "BGS", "espessura_cm": 15}]}
    if adotado is not None:
        via["cbr_dimensionamento"] = adotado
    r, _ = cal.conferir({"pavimento": [via]})
    hm = next(i for s in r["secoes"] for i in s["itens"] if i["ref"].endswith("Hm"))
    assert hm["status"] == "OK" and cal.fmt(h, 1) in hm["texto"]
print(f"Hm com CBR 10%: {h10:.2f} cm. CBR 11% explícito: {h11:.2f} cm.")

agora = datetime(2026, 11, 23, 14)
cota = {"inicio": "2026-11-23T12:00:00", "fim": "2026-11-23T17:00:00"}
for fracao, periodo, permitido in [(0.69, "diurna", True), (0.70, "diurna", False),
                                   (0.70, "noturna", True), (0.90, "noturna", False)]:
    with (patch.object(cota_claude, "periodo_atual", return_value=periodo),
          patch.object(cota_claude, "fracao_janela", return_value=fracao)):
        assert (cota_claude.teto_janela_batido(agora, cota) is None) == permitido
print("Teto: dia bloqueia a 70%, rotina noturna a 90%.")

# Uma polilinha de dois vértices, arco de 180° (bulge 1) e diâmetro reto.
pontos = [(0, 0), (4, 0)]
assert isclose(sei_dwg.area_poligono(pontos, [1, 0]), pi * 2**2 / 2)
assert isclose(sei_dwg.comprimento({"t": "PLINE", "pts": pontos, "bulges": [1, 0], "fechada": True}),
               pi * 2 + 4)
print(f"Controle CAD: semicírculo de raio 2, área {2*pi:.3f}, contorno {2*pi+4:.3f}.")
