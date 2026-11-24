"""Controles dos tetos, sem leitura de credencial ou consulta externa."""
from datetime import datetime, timedelta
from unittest.mock import patch

from jasei import cota_claude as Q

agora = datetime(2026, 11, 23, 15)
janela = {"inicio": (agora - timedelta(hours=1)).isoformat(),
          "fim": (agora + timedelta(hours=4)).isoformat()}
for periodo, teto in (("diurna", 0.70), ("geral", 0.70), ("noturna", 0.90)):
    with patch.object(Q, "periodo_atual", return_value=periodo), \
         patch.object(Q, "_ultima_leitura_janela", return_value=None), \
         patch.object(Q, "capacidade_janela", return_value=100), \
         patch.object(Q, "fracao_janela", return_value=teto - 0.01) as uso:
        assert Q.teto_janela_batido(agora, janela) is None
        assert Q.teto_janela_batido(agora, janela, previsto=2) is not None
        uso.return_value = teto
        assert Q.teto_janela_batido(agora, janela) is not None
        print(f"{periodo}: admite abaixo de {teto:.0%}, bloqueia no teto e acima pela projeção.")
