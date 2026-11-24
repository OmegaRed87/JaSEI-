"""Simula descartar uma minuta pelo botão enquanto o executor está ocupado."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import redacao as rd

with TemporaryDirectory() as tmp:
    arq = Path(tmp) / "1_1.json"
    arq.write_text(json.dumps({"id": "1_1", "numero": "26.18.000000001-1",
                               "texto": "Texto vigente", "modo": "ajustar"}))
    painel, entrega = Mock(), Mock()

    def executor(*args, **kwargs):
        rd.tratar_botao_minuta("mx", "1_1", 42)
        assert not arq.exists()
        assert rd.N.editar.call_args.args[-1] == "✖️ Minuta descartada."
        return 1, "executor interrompido"

    with (
        patch.object(rd, "pasta_minutas", return_value=arq.parent),
        patch.object(rd.AN, "achar_claude", return_value="simulado"),
        patch.object(rd.AN, "rodar_claude", side_effect=executor),
        patch.object(rd.N, "editar"),
        patch.object(rd.N, "Painel", return_value=painel),
        patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
        patch.object(rd.N, "em_thread", side_effect=lambda f: f()),
    ):
        rd.processar_minuta("1_1", "Ajustar minuta", entrega)
    print("Obtido: minuta existe após confirmação de descarte =", arq.exists())
    print("Esperado: minuta permanece descartada")
    assert arq.exists() and entrega.call_count == 0
