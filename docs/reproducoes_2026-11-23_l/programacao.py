"""Minuciosa parcial seguida de consulta à conferência guardada."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from jasei import analise as analise_bot, rotinas
import sei_calculos

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, dados):
    arquivo = pasta / nome
    arquivo.write_text(json.dumps(dados), encoding="utf-8")
    return arquivo


with TemporaryDirectory() as temporario:
    pasta = Path(temporario)
    gravar(pasta, "dados.json", {"documentos": [
        {"nome": "Memorial de pavimentação", "ordem": 1, "tipo": "externo", "id": "100001"},
        {"nome": "Despacho de instrução", "ordem": 2, "tipo": "interno", "id": "100002"},
    ]})
    anterior = {"abrangencia_pranchas": "integral", "pranchas": [],
                "pavimento": [{"via": "Via sintética", "cbr_subleito": 20}]}
    nova = {**anterior, "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}]}
    entrada = gravar(pasta, "calculos_entrada.json", anterior)
    guardada = sei_calculos.rodar(entrada)
    arquivo_guardado = pasta / "conferencia_calculos.json"
    mtime = arquivo_guardado.stat().st_mtime_ns
    antes = arquivo_guardado.read_bytes()
    analise = gravar(pasta, "analise.json", {"pedido": "Conferir pavimento", "profundidade": "completa"})

    def escrever(*args, **kwargs):
        gravar(pasta, entrada.name, nova)
        os.utime(entrada, ns=(mtime + 1_000_000_000, mtime + 1_000_000_000))
        # O restante da leitura ficou pendente. A extração técnica já terminou.
        gravar(pasta, analise.name, {
            "pedido": "Conferir pavimento", "profundidade": "minuciosa",
            "cobertura": {
                "documentos_total": 2, "documentos_lidos": 1,
                "pranchas_total": 0, "pranchas_conferidas": 0,
                "nao_lidos": [{"documento": "Despacho de instrução", "motivo": "Leitura ainda pendente"}],
            },
        })
        return 0, ""

    with (patch.object(analise_bot, "pasta_do_processo", return_value=pasta),
          patch.object(analise_bot, "achar_claude", return_value="simulado"),
          patch.object(analise_bot, "instrucao_de", return_value="simulada"),
          patch.object(analise_bot, "rodar_claude", side_effect=escrever),
          patch.object(analise_bot.N, "tarefa", SimpleNamespace(nome="", parar=False)),
          patch.object(rotinas, "arq_parcial", return_value=pasta / "parcial.json"),
          patch.object(analise_bot.N, "enviar") as enviar,
          patch.object(analise_bot.N, "enviar_arquivo") as enviar_arquivo,
          patch.object(analise_bot, "tarefa_claude") as nova_tarefa):
        assert analise_bot.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md",
                                                  manual=True) == (False, "parcial")
        assert json.loads(analise.read_bytes())["profundidade"] == "minuciosa parcial"
        assert analise_bot.cobertura_integral_vigente(pasta)
        analise_bot.conferir_calculos("26180000000011")
        assert not nova_tarefa.called
        assert enviar_arquivo.call_args.args[0] == pasta / "conferencia_calculos.xlsx"
        mensagem = enviar.call_args.args[0]
        assert "0 a verificar" in mensagem, mensagem
        assert "Substituir" not in mensagem

    atual, _ = sei_calculos.conferir(json.loads(entrada.read_bytes()))
    assert not guardada["pendencias"]
    assert atual["contagem"]["VERIFICAR"] == 2
    assert arquivo_guardado.read_bytes() == antes
    print("Obtido: 0 a verificar e XLSX antigo. Entrada atual: 2 a verificar (CBR de 1,5%).")
