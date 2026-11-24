"""Reproduz três resultados da fila de saídas com arquivos e respostas sintéticos."""
from pathlib import Path
import json
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jasei import analise
import sei_resumo

NUMERO = "26.18.000000001-1"


def executar(status=None, codigo=0):
    with tempfile.TemporaryDirectory() as temporario:
        raiz = Path(temporario)
        pasta = raiz / "coleta"
        pasta.mkdir()
        (pasta / "dados.json").write_text("{}")
        estado = raiz / "estado"
        estado.mkdir()
        marcador = estado / "processo.json"
        marcador.write_text(json.dumps({"numero": NUMERO, "pasta": str(pasta),
                                        "em_caixa": False, "saida": {"data": "23/11/2026"}}))
        revisao = pasta / "revisao.json"

        def rodar(*args):
            if status:
                revisao.write_text(json.dumps({"contexto": "saida",
                                               "itens": [{"item": "Anexo", "status": status}]}))
            return codigo, "execução simulada"

        def cartao(*args):
            conformidade, cobertura, _ = sei_resumo.notas_revisao(json.loads(revisao.read_text()))
            return {"conformidade": conformidade, "cobertura": cobertura}

        resumo = SimpleNamespace(data_flex=lambda _: None, revisao_cartao=cartao)
        tarefa = SimpleNamespace(parar=False)
        with (
            patch.object(analise.sei_unidades, "raiz", return_value=raiz),
            patch.object(analise.N, "tarefa", tarefa),
            patch.object(analise.N, "modulo_resumo", return_value=resumo),
            patch.object(analise.N, "enviar") as envio,
            patch.object(analise, "pasta_do_processo", return_value=pasta),
            patch.object(analise, "instrucao_de", return_value="instrução simulada"),
            patch.object(analise, "rodar_claude", side_effect=rodar),
        ):
            resultado = analise.revisar_saidas(painel=Mock())
            fila = len(analise.fila_revisoes_saida())
        return resultado, fila, revisao.exists(), envio.call_count


assert executar() == ((0, []), 0, False, 0)
print("Código 0 sem arquivo: zero verificadas e fila vazia. Esperado: um processo na fila.")
assert executar("conforme", 1) == ((1, []), 0, True, 0)
print("Código 1 com rascunho: uma verificada e fila vazia. Esperado: zero verificadas, rascunho removido e fila mantida.")
assert executar("conforme") == ((1, []), 0, True, 0)
assert executar("nao_conforme") == ((1, []), 0, True, 0)
assert executar("nao_verificavel") == ((1, []), 0, True, 0)
print("Conformidade 0% ou cobertura 0%: zero pontos de atenção. Esperado: um aviso em cada caso.")
