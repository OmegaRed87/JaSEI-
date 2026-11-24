"""Exercita a medição manual com um JSON novo que contém apenas o início do resumo."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jasei import analise

NUMERO = "26.18.000000001-1"
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "medicao.json"
    anterior = {"resumo": "Medição anterior", "itens": [{"item": "Escavação", "situacao": "diverge",
                                                       "observacao": "Excede o saldo", "onde": "Boletim"}],
                "pendencias": []}
    arq.write_text(json.dumps(anterior))

    def rodar(*args, **kwargs):
        arq.write_text('{"resumo": "Leitura do boletim iniciada"}')
        return 0, "execução simulada"

    tarefa = Mock()
    tarefa.ocupada.return_value = False
    tarefa.parar = False
    painel = Mock()
    resumo = SimpleNamespace(formatar_numero=lambda _: NUMERO)
    with (
        patch.object(analise, "achar_claude", return_value="simulado"),
        patch.object(analise, "pasta_do_processo", return_value=pasta),
        patch.object(analise, "instrucao_de", return_value="instrução simulada"),
        patch.object(analise, "rodar_claude", side_effect=rodar),
        patch.object(analise.N, "modulo_resumo", return_value=resumo),
        patch.object(analise.N, "tarefa", tarefa),
        patch.object(analise.N, "Painel", return_value=painel),
        patch.object(analise.N, "em_thread", side_effect=lambda alvo: alvo()),
        patch.object(analise.N, "enviar") as envio,
        patch.object(analise.N, "PLANO_APOS_ANALISE", False),
        patch.object(analise.N, "KILL", {"ativo": False}),
    ):
        analise.conferir_medicao("2618000000011", refazer=True)
        assert painel.concluir.call_args.args[0].startswith("Concluído.")
        assert "Leitura do boletim iniciada" in envio.call_args.args[0]
        assert "Excede o saldo" not in envio.call_args.args[0]
        assert json.loads(arq.read_text()) == {"resumo": "Leitura do boletim iniciada"}
print("JSON novo só com resumo: conclui e substitui a conferência anterior. Esperado: preservar a anterior e informar saída incompleta.")

# O contexto pertence à instrução. O identificador da trava e das consultas é o número.
from contextlib import contextmanager

with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "revisao.json"
    arq.write_text('{"conclusao": "Revisão anterior"}')
    consultas = []
    travas = []

    def pasta_do_processo(numero):
        consultas.append(numero)
        assert numero == NUMERO
        return pasta

    @contextmanager
    def trava(numero):
        travas.append(numero)
        yield

    def rodar(*args, **kwargs):
        assert travas == [NUMERO]
        assert isinstance(kwargs["vigente"], analise.RT.SaidaVigente)
        arq.write_text('{"conclusao": "Rascunho interrompido"}')
        return 1, "execução simulada"

    with (
        patch.object(analise, "achar_claude", return_value="simulado"),
        patch.object(analise, "pasta_do_processo", side_effect=pasta_do_processo),
        patch.object(analise.RT, "trava_processo", side_effect=trava),
        patch.object(analise, "instrucao_de", return_value="instrução simulada") as instrucao,
        patch.object(analise, "rodar_claude", side_effect=rodar),
        patch.object(analise, "mostrar_revisao") as mostrar,
        patch.object(analise.N, "modulo_resumo", return_value=resumo),
        patch.object(analise.N, "tarefa", tarefa),
        patch.object(analise.N, "Painel", return_value=painel),
        patch.object(analise.N, "em_thread", side_effect=lambda alvo: alvo()),
        patch.object(analise.N, "enviar") as envio,
        patch.object(analise.N, "KILL", {"ativo": False}),
    ):
        analise.revisao_processual("2618000000011", contexto="saida")
        instrucao.assert_called_once_with("revisar-processo.md", f"{NUMERO} saida", pasta)
        mostrar.assert_not_called()
    assert json.loads(arq.read_text()) == {"conclusao": "Revisão anterior"}
    assert consultas == [NUMERO, NUMERO]
print("Revisão manual interrompida: trava e pasta recebem o número, a instrução recebe o contexto e a revisão vigente é restaurada.")
