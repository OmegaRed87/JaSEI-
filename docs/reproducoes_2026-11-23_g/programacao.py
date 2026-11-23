"""Demonstra a mistura de versões de conferência sob a trava."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

from jasei import analise, rotinas

numero = "26.18.000000001-4"
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "analise.json"
    cache = pasta / "conferencia_calculos.json"
    arq.write_text(json.dumps({"profundidade": "completa", "pendencias": []}))
    cache.write_text(json.dumps({"pendencias": ["🧮 antiga"]}))

    tentou_travar = Event()
    trava_original = rotinas.trava_processo

    def sinalizar_trava(n):
        tentou_travar.set()
        return trava_original(n)

    with patch.object(analise, "pasta_do_processo", return_value=pasta), \
            patch.object(rotinas, "trava_processo", side_effect=sinalizar_trava):
        with trava_original(numero):
            consulta = Thread(target=analise.aplicar_calculos, args=(numero,), daemon=True)
            consulta.start()
            assert tentou_travar.wait(5)
            arq.write_text(json.dumps({"profundidade": "minuciosa", "pendencias": ["nova análise"]}))
            cache.write_text(json.dumps({"pendencias": ["🧮 nova"]}))
            analise.aplicar_calculos(numero, processo_travado=True)
            assert json.loads(arq.read_text())["pendencias"] == ["nova análise", "🧮 nova"]
        consulta.join(5)
        assert not consulta.is_alive()

    final = json.loads(arq.read_text())
    print("Obtido:", final["profundidade"], final["pendencias"])
    print("Esperado: minuciosa ['nova análise', '🧮 nova']")
