"""Monta as instruções por unidade sem executar nenhum comando externo."""
from pathlib import Path
from unittest.mock import patch

import sei_unidades
from jasei import analise as an

BASE = Path(__file__).resolve().parents[1] / "repo"
NUMERO = "26.18.000000001-1"

manual = (BASE / "CLAUDE.md").read_text()
assert '"Sem andamento" não se reanalisa' in manual.splitlines()[41]

quantidade = 0
for unidade in ("GEREST", "GERCON", "GERAAM", "DIRPPO"):
    with sei_unidades.usar(unidade), patch.object(an.N, "BASE", BASE), patch.object(
            an.N, "modulo_resumo"
    ), patch.object(an, "pasta_do_processo", return_value=None):
        args = an.argumentos_perfil_claude()
        assert args[0] == "--append-system-prompt-file"
        perfil = Path(args[1])
        assert perfil.parent.name == unidade and perfil.read_text().strip()
        for comando in ("analisar-processo.md", "atualizar-analise.md",
                        "analisar-minucioso.md", "redigir-documento.md"):
            instrucao = an.instrucao_de(comando, NUMERO)
            assert NUMERO in instrucao
            if comando == "analisar-processo.md":
                assert 'mesmo que esteja "sem mudança"' in instrucao.splitlines()[0]
            quantidade += 1

assert quantidade == 16
print("16 combinações de perfil e comando. Nas 4 completas, a ordem de analisar sem mudança conflita com CLAUDE.md:42.")
