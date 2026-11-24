"""Exercita a classificação com executor e painel locais."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import processo_novo as pn


def main():
    with TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        arq = raiz / "novos" / "1_1" / "novo.json"
        arq.parent.mkdir(parents=True)
        arquivo = {"arquivo": "planta.pdf", "caminho": "planta.pdf"}
        anterior = {"id": "1_1", "arquivos": [arquivo],
                    "classificacao": [{**arquivo, "tipo_sei": "Planta"}]}
        arq.write_text(json.dumps(anterior))
        painel = Mock()

        def falhar(*args, **kwargs):
            arq.write_text(json.dumps({**anterior, "classificacao": [{**arquivo, "tipo_sei": "Ofício"}]}))
            return 1, "executor interrompido após gravar"

        with (
            patch.object(pn, "PASTA_NOVOS", raiz / "novos"),
            patch.object(pn.N, "BASE", raiz),
            patch.object(pn.N, "Painel", return_value=painel),
            patch.object(pn.N, "tarefa", Mock(ocupada=Mock(return_value=False))),
            patch.object(pn.N, "em_thread", side_effect=lambda f: f()),
            patch.object(pn, "mostrar_novo"),
            patch.object(pn.AN, "instrucao_de", return_value="instrução simulada"),
            patch.object(pn.AN, "achar_claude", return_value="simulado"),
            patch.object(pn.AN, "rodar_claude", side_effect=falhar),
        ):
            pn.classificar_novo("1_1")

        tipo = json.loads(arq.read_text())["classificacao"][0]["tipo_sei"]
        print("Obtido:", painel.concluir.call_args.args[0], tipo)
        print("Esperado: falha reportada, Planta preservada")
        assert tipo == "Ofício"


if __name__ == "__main__":
    main()
