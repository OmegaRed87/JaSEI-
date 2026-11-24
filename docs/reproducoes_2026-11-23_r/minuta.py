"""Cria outra minuta do mesmo processo durante uma redação descartada."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import redacao as rd

digitos = "00180000000001"
with (
    TemporaryDirectory() as tmp,
    patch.object(rd, "pasta_minutas", return_value=Path(tmp)),
    patch.object(rd.AN, "pasta_do_processo", return_value=Path(tmp)),
    patch.object(rd.AN, "achar_claude", return_value="simulado"),
    patch.object(rd.AN, "instrucao_de", return_value="instrução fictícia"),
    patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
    patch.object(rd.N, "Painel"),
    patch.object(rd.N, "editar"),
    patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
    patch.object(rd.N, "em_thread", side_effect=lambda f: f()),
    patch.object(rd, "pedir_orientacao") as orientar,
    patch.object(rd.PN, "ler_modelos", return_value=[{"id": "nota", "nome": "Nota Técnica", "arquivo": "nota.md"}]),
):
    rd.gerar_peca(digitos, 0)
    antiga = orientar.call_args.args[0]["id"]

    def terminar_antiga(*args, vigente):
        rd.tratar_botao_minuta("mx", antiga, 42)
        rd.gerar_peca(digitos, 0)
        nova = orientar.call_args.args[0]["id"]
        assert nova == antiga and rd.ler_minuta(nova) is not None
        return 1, "falha simulada da redação antiga"

    with patch.object(rd.AN, "rodar_claude", side_effect=terminar_antiga):
        rd.processar_minuta(antiga, "Redação")
    assert rd.ler_minuta(orientar.call_args.args[0]["id"]) is None
    print("Descarte antigo → minuta nova criada com ID igual → saída da redação antiga apaga a nova.")
