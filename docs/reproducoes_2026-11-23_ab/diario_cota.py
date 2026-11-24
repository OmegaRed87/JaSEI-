"""Exerce a entrada do Diário com leitura e lançamento simulados."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import cota_claude as Q, dom as D

agora = datetime.now().replace(hour=14, minute=0, second=0, microsecond=0)
futuro = (agora + timedelta(hours=2)).isoformat()
for caso, cota, permitido in (
    ("uso de 80% na janela", {"fim": futuro}, True),
    ("limite de 5 h esgotado", {"bloqueado_ate": futuro, "bloqueio": "janela"}, False),
    ("limite da semana esgotado", {"bloqueado_ate": futuro, "bloqueio": "semana"}, False),
    ("pausa semanal", {"semanal": "pausa"}, False),
):
    with TemporaryDirectory() as tmp, patch.object(Q, "ler_cota", return_value=cota), \
            patch.object(Q, "datetime", wraps=datetime) as relogio, \
            patch.object(Q, "fracao_janela", return_value=0.8), \
            patch.object(Q, "custo_previsto", return_value=0), \
            patch.object(Q.N, "PROTEGER_COTA", True), \
            patch.object(D.AN, "achar_claude", return_value="programa_simulado"), \
            patch.object(D.AN, "ambiente_claude", return_value={}), \
            patch.object(D.AN, "resultado_claude", return_value=("Resultado fictício", 0.01)), \
            patch.object(D.AN, "tokens_ultimos", return_value={}), \
            patch.object(D, "PASTA_DOM_CLAUDE", Path(tmp)), \
            patch.dict(D.DOM, parar=False), patch.dict(D.N.KILL, ativo=False), \
            patch.object(D.N, "evento"), patch.object(Q, "registrar_uso_claude"), \
            patch.object(D.subprocess, "Popen") as abrir:
        relogio.now.return_value = agora
        abrir.return_value = Mock(returncode=0, communicate=Mock(return_value=("{}", None)))
        if permitido:
            assert Q.cota_permite()[0] is False
        resultado, motivo = D.dom_claude("Instrução", "Texto fictício")
        assert resultado == permitido, (caso, motivo)
        assert abrir.called == permitido
        print(caso, "→", resultado)
