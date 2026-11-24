"""Confere os destinos de alertas nas instruções geradas, sem executar os pedidos."""
from pathlib import Path
from unittest.mock import patch

from jasei import analise

repo = Path(analise.N.BASE)
manual = (repo / "CLAUDE.md").read_text()
assert "Grave só o que o comando pede" in manual
assert "registre em `alertas`" in manual

casos = [
    ("GERCON", "pre-parecer.md", "26.18.000000001-1 minutas/licitacao/parecer.json",
     "Grave o JSON indicado no argumento"),
    ("GERAAM", "classificar-anexos.md", "novos/teste/novo.json", "Grave só o novo.json"),
]

for unidade, comando, argumento, gravacao in casos:
    with analise.sei_unidades.usar(unidade):
        perfil = (repo / "unidades" / unidade / "perfil.md").read_text()
        with patch.object(analise, "pasta_do_processo", return_value=None):
            pedido = analise.instrucao_de(comando, argumento)
        assert gravacao in pedido
        assert "só leia os arquivos e grave o arquivo pedido." in pedido
        assert unidade in perfil
        assert "alertas" not in pedido
        print(f"{unidade} / {comando}: manual exige alertas e pedido não os inclui na saída.")
