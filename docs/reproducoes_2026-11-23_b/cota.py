"""Limiares da janela com relógio e histórico controlados, sem chamadas externas."""
from datetime import datetime, timedelta
from unittest.mock import patch

from jasei import cota_claude as q

for hora, teto in ((14, 0.70), (2, 0.90)):
    agora = datetime(2026, 11, 23, hora)
    fim = agora + timedelta(hours=1)
    for pct in (teto - 0.01, teto):
        c = {"inicio": (fim - timedelta(hours=5)).isoformat(), "fim": fim.isoformat(),
             "leituras_janela": [{"em": agora.isoformat(), "pct": pct, "fim": fim.isoformat()}]}
        with patch.object(q.N, "evento"):
            pode, motivo = q.permite_janela(agora, c)
        assert pode == (pct < teto)
        print(f"{hora:02d} h, leitura {pct:.0%}: {'permitida' if pode else motivo}")
