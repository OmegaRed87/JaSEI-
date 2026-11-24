"""Exercita os dois callbacks com coleta, mensagens e executor simulados."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jasei import analise, sei_chrome

numero = "26.18.000000001-1"
digitos = "26180000000011"
with TemporaryDirectory() as tmp, ExitStack() as pilha:
    pasta = Path(tmp)
    (pasta / "dados.json").write_text('{"documentos": []}')
    n = analise.N
    dados = SimpleNamespace(formatar_numero=lambda _: numero)
    tarefa = MagicMock()
    tarefa.ocupada.return_value = False
    tarefa.ocupar.return_value = True

    def simular(objeto, nome, *args, **kwargs):
        return pilha.enter_context(patch.object(objeto, nome, *args, **kwargs))

    simular(n, "modulo_resumo", return_value=dados)
    simular(n, "tarefa", tarefa)
    simular(n, "Painel")
    simular(n, "em_thread", side_effect=lambda alvo: alvo())
    simular(n, "PLANO_APOS_ANALISE", False)
    mensagens = simular(n, "enviar")
    simular(n, "b", side_effect=lambda texto, chave: (texto, chave))
    simular(sei_chrome.CM, "_filtrar", side_effect=lambda linhas: linhas)
    simular(sei_chrome.RD, "ler_minuta", return_value={"tipo": "Despacho"})
    coleta = simular(sei_chrome, "coletar_processo", return_value=1)
    simular(analise, "achar_claude", return_value="simulado")
    simular(analise, "pasta_do_processo", return_value=pasta)
    releitura = simular(analise, "reler_antes_de_analisar")
    executor = simular(analise, "analisar_processo_agora", return_value=(True, ""))
    resumo = simular(sei_chrome.CM, "enviar_resumo")

    sei_chrome.depois_de_criar(digitos, "minuta-ficticia")
    botoes = mensagens.call_args.kwargs["botoes"]
    assert ("🧠 Análise rápida", f"ar:{digitos}") in [b for linha in botoes for b in linha]
    sei_chrome.analise_rapida(digitos)
    coleta.assert_called_once()
    releitura.assert_not_called()
    executor.assert_called_once()
    resumo.assert_called_once_with(numero)
    assert (pasta / "dados.json").read_text() == '{"documentos": []}'
    print("Coleta falhou; rápida foi oferecida, executou sem releitura e enviou resumo.")
