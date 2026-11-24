"""Exercita o fluxo de redação com executor e painel locais."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import redacao as rd


def main():
    with TemporaryDirectory() as tmp:
        arq = Path(tmp) / "1_1.json"
        anterior = {"id": "1_1", "numero": "26.18.000000001-1", "texto": "Texto vigente",
                    "status": "rascunho", "versoes": [], "modo": "ajustar"}
        arq.write_text(json.dumps(anterior))
        painel, entregar = Mock(), Mock()

        def falhar(*args, **kwargs):
            arq.write_text(json.dumps({**anterior, "texto": "Trecho da tentativa incompleta"}))
            return 1, "executor interrompido após gravar"

        with (
            patch.object(rd, "pasta_minutas", return_value=arq.parent),
            patch.object(rd.AN, "achar_claude", return_value="simulado"),
            patch.object(rd.AN, "rodar_claude", side_effect=falhar),
            patch.object(rd.AN, "modelo_para", return_value="simulado"),
            patch.object(rd.N, "Painel", return_value=painel),
            patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False))),
            patch.object(rd.N, "em_thread", side_effect=lambda f: f()),
        ):
            rd.processar_minuta("1_1", "Ajustar minuta", entregar)

        atual = json.loads(arq.read_text())
        print("Obtido:", painel.concluir.call_args.args[0], atual["texto"], "entregas =", entregar.call_count)
        print("Esperado: falha reportada, Texto vigente preservado, entregas = 0")
        assert atual["texto"] == "Trecho da tentativa incompleta" and entregar.call_count == 1


if __name__ == "__main__":
    main()
