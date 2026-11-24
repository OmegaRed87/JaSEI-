"""Contas de referência com dados sintéticos, sem serviços externos."""
from math import isclose, pi, sqrt

import sei_calculos as c
from jasei import cota_claude as q
from datetime import datetime
from unittest.mock import patch

# Seção circular cheia: A = πD²/4, R = D/4.
diametro = 0.4
manning = (pi * diametro**2 / 4) * (diametro / 4)**(2 / 3) * sqrt(0.012) / 0.013
assert isclose(c.q_plena(diametro, 0.013, 0.012), manning)
# Três seções em 20 m e 30 m, com 2, 4 e 0 m².
assert c.volume_semidistancia([0, 20, 50], [2, 4, 0]) == 20 * 3 + 30 * 2
# Orifício circular com 0,45 m de carga acima de seu centro.
area = pi * 0.30**2 / 4
assert isclose(c.bueiro_orificio(area, 0.45), 0.63 * area * sqrt(2 * 9.81 * 0.45))
print(f'Manning = {manning * 1000:.3f} L/s. Semi-distância = 120 m³. Orifício = {0.63 * area * sqrt(2 * 9.81 * 0.45):.3f} m³/s.')

agora = datetime(2026, 11, 23, 14)
cota = {'inicio': '2026-11-23T12:00:00', 'fim': '2026-11-23T17:00:00'}
for fracao, periodo, esperado in [(0.70, 'diurna', False), (0.70, 'noturna', True), (0.90, 'noturna', False)]:
    with patch.object(q, 'periodo_atual', return_value=periodo), patch.object(q, 'fracao_janela', return_value=fracao):
        assert (q.teto_janela_batido(agora, cota) is None) == esperado
print('Teto: 70% bloqueia no dia e não bloqueia na rotina noturna. A rotina noturna bloqueia a 90%.')
