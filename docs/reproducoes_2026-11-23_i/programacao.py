"""Reproduções locais dos dois defeitos de entrega. Interfaces externas simuladas."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook

from jasei import analise as an
import sei_calculos

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, dados):
    arq = pasta / nome
    arq.write_text(json.dumps(dados), encoding="utf-8")
    return arq


def completa_interrompida(pasta):
    vigente = {"profundidade": "completa", "pendencias": []}
    analise = gravar(pasta, "analise.json", vigente)

    def interromper(*args, **kwargs):
        gravar(pasta, "calculos_entrada.json", {"pavimento": [{"via": "Via sintética", "cbr_subleito": 1}]})
        return -9, "interrupção simulada"

    with (patch.object(an, "pasta_do_processo", return_value=pasta),
          patch.object(an, "achar_claude", return_value="simulado"),
          patch.object(an, "instrucao_de", return_value="simulada"),
          patch.object(an, "rodar_claude", side_effect=interromper),
          patch.object(an, "carimbar_modelo"),
          patch.object(an.N, "tarefa", SimpleNamespace(nome=""))):
        retorno = an.analisar_processo_agora(NUMERO)
    publicada = json.loads(analise.read_text())
    assert retorno == (True, "")
    assert any("🧮" in p and "Via sintética" in p for p in publicada["pendencias"])
    print("Completa interrompida:", retorno, "e pendências da tentativa",
          "| esperado: falha e análise anterior intacta")


def avulsa_com_cache_limitado(pasta):
    gravar(pasta, "analise.json", {"profundidade": "completa",
                                  "confianca": "Ainda falta a conferência integral das pranchas."})
    folha = {"documento": "Projeto (SEI 123)", "folha": "1/2", "resultado": "confere"}
    entrada = gravar(pasta, "calculos_entrada.json", {"pranchas": [folha]})
    sei_calculos.rodar(entrada)
    with (patch.object(an, "pasta_do_processo", return_value=pasta),
          patch.object(an.N, "modulo_resumo", return_value=SimpleNamespace(formatar_numero=lambda _: NUMERO)),
          patch.object(an.N, "enviar") as enviar,
          patch.object(an.N, "enviar_arquivo") as planilha,
          patch.object(an.CM, "_filtrar", side_effect=lambda x: x),
          patch.object(an, "tarefa_claude") as extrair):
        an.conferir_calculos(NUMERO)
        extrair.assert_not_called()
        assert "1 de 1 folhas conferidas" in enviar.call_args.args[0]
        wb = load_workbook(planilha.call_args.args[0], read_only=True)
        try:
            linhas = list(wb["Pranchas"].values)
        finally:
            wb.close()
        assert linhas[0][:4] == ("Folhas registradas", 1, "Conferidas", 1)
        assert not any("2/2" in linha for linha in linhas)
        an.conferir_calculos(NUMERO, refazer=True)
        assert extrair.call_args.args[3] == "conferir-calculos.md"
    print("Avulsa:", "1 de 1, sem extração", "| esperado: extrair e contabilizar as duas folhas")


if __name__ == "__main__":
    for caso in (completa_interrompida, avulsa_com_cache_limitado):
        with TemporaryDirectory() as tmp:
            caso(Path(tmp))
