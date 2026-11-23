"""Reproduções da 11ª rodada. Execute com PYTHONPATH=./repo e HOME temporário."""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import analise, cota_claude as cota, nucleo


def teto_com_consumo_posterior():
    agora = datetime(2026, 11, 23, 14)
    inicio = datetime(2026, 11, 23, 12)
    estado = {
        "inicio": inicio.isoformat(),
        "fim": "2026-11-23T17:00",
        "obs_janela": [100.0],
        "leituras_janela": [
            {"em": "2026-11-23T13:50", "pct": 0.69, "fim": "2026-11-23T17:00", "uso_robo": 69.0}
        ],
        "uso": [["2026-11-23T13:00:00", 69.0, "analise"], ["2026-11-23T13:55:00", 2.0, "analise"]],
    }
    with patch.object(cota, "ler_cota", return_value=estado), patch.object(cota, "pausa_semanal", return_value=None):
        fracao = cota.fracao_janela((inicio, datetime(2026, 11, 23, 17)), estado)
        permitido = cota.cota_permite(agora)
    print(f"B1: fração estimada pelo robô {fracao:.0%}; permissão {permitido}; esperado bloqueio até 17h")
    assert abs(fracao - 0.71) < 1e-9 and permitido == (True, "")


def publicacao_durante_atualizacao():
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        arq = pasta / "analise.json"
        nova = {"profundidade": "minuciosa", "pendencias": ["nova publicação"]}
        arq.write_text(json.dumps({"profundidade": "completa", "pendencias": ["análise anterior"]}))
        (pasta / "conferencia_calculos.json").write_text(json.dumps({"pendencias": ["🧮 cálculo"]}))
        gravar = nucleo._gravar_json_atomico

        def intercalar(destino, conteudo, **kwargs):
            gravar(destino, nova, **kwargs)
            gravar(destino, conteudo, **kwargs)

        with patch.object(analise, "pasta_do_processo", return_value=pasta), patch.object(
            nucleo, "_gravar_json_atomico", side_effect=intercalar
        ):
            analise.aplicar_calculos("26.18.000000001-4")
        final = json.loads(arq.read_text())
        print(f"B2: obtido {final}; esperado preservar a minuciosa e a pendência dela")
        assert final["profundidade"] == "completa" and "nova publicação" not in final["pendencias"]


if __name__ == "__main__":
    teto_com_consumo_posterior()
    publicacao_durante_atualizacao()
