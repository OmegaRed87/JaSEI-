"""Força o intervalo entre a consulta sem pendências e a remoção da fila."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from jasei import analise

with TemporaryDirectory() as tmp:
    fila = Path(tmp) / "fila.json"
    processo_novo = "00.00.000000001-0"
    consultar = analise.pendentes_da_noite

    def consultar_e_enfileirar():
        resultado = consultar()
        assert resultado == {}
        trabalhador = Thread(target=analise.guardar_para_a_noite, args=([processo_novo],))
        trabalhador.start()
        trabalhador.join()
        assert processo_novo in analise.ler_fila_da_noite()
        return resultado

    with patch.object(analise, "arq_fila_noite", return_value=fila), \
            patch.object(analise, "pendentes_da_noite", side_effect=consultar_e_enfileirar):
        analise.analisar_fila_da_noite()
        resultado = analise.ler_fila_da_noite()
        assert resultado == {}
        print(f"Após enfileirar o processo entre a consulta e a remoção: {resultado}.")
        print(f"Esperado: a fila conserva {processo_novo}.")
