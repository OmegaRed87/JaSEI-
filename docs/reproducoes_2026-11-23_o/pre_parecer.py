"""Executa o fluxo de pré-parecer com a resposta do subprocesso simulada."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jasei.unidades import gercon

DIGITOS = "2618000000011"
with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    arq = raiz / "minutas" / "licitacao" / f"{DIGITOS}_preparecer.json"
    arq.parent.mkdir(parents=True)
    anterior = {"itens": [{"exigencia": "Análise de riscos ausente", "situacao": "falta"}]}
    arq.write_text(json.dumps(anterior))

    def rodar(*args):
        rascunho = json.loads(arq.read_text())
        rascunho["itens"] = [{"exigencia": "Primeiro documento localizado", "situacao": "ok"}]
        arq.write_text(json.dumps(rascunho))
        return 1, "execução interrompida simulada"

    tarefa = Mock()
    tarefa.ocupada.return_value = False
    painel = Mock()
    resumo = SimpleNamespace(formatar_numero=lambda _: "26.18.000000001-1")
    with (
        patch.object(gercon.sei_unidades, "raiz", return_value=raiz),
        patch.object(gercon, "ler_pacote", return_value=None),
        patch.object(gercon.AN, "achar_claude", return_value="simulado"),
        patch.object(gercon.AN, "instrucao_de", return_value="instrução simulada"),
        patch.object(gercon.AN, "rodar_claude", side_effect=rodar),
        patch.object(gercon.N, "Painel", return_value=painel),
        patch.object(gercon.N, "tarefa", tarefa),
        patch.object(gercon.N, "modulo_resumo", return_value=resumo),
        patch.object(gercon.N, "em_thread", side_effect=lambda alvo: alvo()),
        patch.object(gercon.N, "enviar") as envio,
    ):
        gercon.pre_parecer(DIGITOS)
    assert painel.concluir.call_args.args[0].startswith("Pré-parecer pronto")
    mensagem = envio.call_args.args[0]
    assert "falta 0" in mensagem and "ok 1" in mensagem
    assert "Primeiro documento localizado" in arq.read_text()
    assert "Análise de riscos ausente" not in arq.read_text()

print("Código 1 com rascunho: rotina publica falta 0 e substitui pré-parecer vigente.")
print("Esperado: informar interrupção e preservar o pré-parecer vigente.")
