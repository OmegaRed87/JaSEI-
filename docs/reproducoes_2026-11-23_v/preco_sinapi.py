"""Confirma a correção do cartão em índice controlado e no índice real."""
from pathlib import Path
from unittest.mock import patch

from jasei.unidades import gercon
import sei_montagem
import sei_tabelas

mes = "2026-09"
base = {"SINAPI": mes}


def obter(codigo):
    sug = {"itens_sugeridos": [{"tabela": "SINAPI", "cod": codigo}]}
    sei_montagem.validar_sugestoes(sug, base)
    gercon._precos_por_regime(sug, base)
    item, = sug["itens_sugeridos"]
    assert item["categoria_validada"] == "insumo"
    return item["preco_onerado"], item["preco_desonerado"]


indice = {
    "onerado": {"insumo": {"42": [12.34, "Material de teste", "m"]}},
    "desonerado": {"insumo": {"42": [11.11, "Material de teste", "m"]}},
}
with patch.object(sei_tabelas, "indice", return_value=indice):
    assert obter("42") == (12.34, 11.11)
    print("Controle: 12,34 e 11,11.")

real = Path("/home/gustavo/sei_coleta/tabelas/indice")
if (real / f"SINAPI_{mes}.json").is_file():
    with patch.object(sei_tabelas, "INDICE", real):
        assert obter("45333") == (178.46, 178.46)
        print("Índice real: 178,46 nos dois regimes.")
