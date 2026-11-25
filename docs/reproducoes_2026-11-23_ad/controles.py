"""Controles independentes das contas e dos tetos de uso."""
from datetime import datetime, timedelta
from math import hypot, isclose, pi
from unittest.mock import patch

import sei_calculos as c
from jasei import cota_claude as q

di, n, decl = 0.6, 0.010, 0.01
a, p = pi * (di / 2) ** 2, pi * di
vazao = a * (a / p) ** (2 / 3) * decl ** 0.5 / n
assert isclose(vazao, c.q_plena(di, n, decl))
print(f"Manning, PEAD DN 600 cheio a 1%: {vazao:.6f} m³/s")

h, abertura = 0.15, 5.0
area = abertura * h / 2
perimetro = hypot(abertura, h) + h
vazao = area * (area / perimetro) ** (2 / 3) * 0.02 ** 0.5 / 0.016
assert isclose(vazao, c.q_sarjeta(h, 0.02, 3, n=0.016))
print(f"Sarjeta triangular com guia: {vazao:.6f} m³/s")

assert c.volume_semidistancia([0, 30, 80], [2, 4, 6]) == 30 * 3 + 50 * 5 == 340
print("Terraplenagem: 340 m³")

with patch.object(q.N, "evento"), patch.object(q.AN, "rotina_estendida", return_value=False):
    for hora, inferior, teto in ((14, 0.69, 0.70), (2, 0.89, 0.90)):
        agora = datetime(2026, 11, 24, hora)
        fim = (agora + timedelta(hours=1)).isoformat()
        for pct, esperado in ((inferior, True), (teto, False)):
            estado = {"fim": fim, "leituras_janela": [{"em": agora.isoformat(), "fim": fim, "pct": pct}]}
            assert q.permite_janela(agora, estado)[0] == esperado
        print(f"{hora:02d}h: {inferior:.0%} permite, {teto:.0%} bloqueia")
