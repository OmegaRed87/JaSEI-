"""Contas independentes com parâmetros sintéticos."""
from decimal import Decimal, ROUND_HALF_UP
import math

import sei_calculos as c
import sei_orcamento as o

diametro, inclinacao, n = 0.6, 0.01, 0.010
manning = math.pi * diametro**2 / 4 * (diametro / 4)**(2 / 3) * math.sqrt(inclinacao) / n
assert math.isclose(c.q_plena(diametro, n, inclinacao), manning, rel_tol=1e-10)

h, caimento = 0.15, 0.03
largura = h / caimento
area = largura * h / 2
perimetro = h + math.hypot(largura, h)
sarjeta = area * (area / perimetro)**(2 / 3) * math.sqrt(inclinacao) / 0.016
assert math.isclose(c.q_sarjeta(h, inclinacao, 3, 0.016), sarjeta, rel_tol=1e-10)

volume = (2 + 4) * 20 / 2 + (4 + 6) * 30 / 2
assert c.volume_semidistancia([0, 20, 50], [2, 4, 6]) == volume
preco = (Decimal("123.45") * (1 + Decimal("0.255"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
assert o.r2(123.45 * 1.255) == float(preco)
assert math.isclose(c.h_dner(1_000_000, 20), 25, abs_tol=0.5)
print(f"Manning {manning:.6f} m³/s; sarjeta {sarjeta*1000:.3f} L/s; semi-distância {volume:.0f} m³; BDI R$ {preco}")

import sei_tubos as tubos

# DN 600, diâmetro externo de 0,72 m. A roda isolada governa neste recobrimento.
roda = 1.2 * 75 / (0.90 * 1.20) * 0.72
assert math.isclose(tubos.carga(0.6, 0.5)["roda"], roda, rel_tol=1e-10)
assert tubos.carga(0.6, 0.5, sob_via=False)["roda"] == 0
print(f"Carga móvel ABTC {roda:.1f} kN/m")
