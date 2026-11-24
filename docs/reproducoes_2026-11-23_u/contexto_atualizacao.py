"""Cruza manual, perfil, comando compilado e bloqueios, sem iniciar Claude."""
from pathlib import Path
from unittest.mock import patch

from jasei import analise as A
import sei_unidades as U

manual = (A.N.BASE / "CLAUDE.md").read_text()
assert '"situacao": "atendido | em parte | não atendido | não verificável"' in manual
for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
    with U.usar(unidade), patch.object(A, "aviso_injecao", return_value=""):
        perfil = Path(A.argumentos_perfil_claude()[1])
        comando = A.instrucao_de("atualizar-analise.md", "Processo fictício")
        assert perfil.parent.name == unidade
        assert unidade in perfil.read_text().splitlines()[0]
        assert '"situacao": "aguardando reapresentação"' in comando
        regras = A.regras_da_pasta(unidade)
        for arquivo in ("CLAUDE.md", "caixa/**/dados.json", "unidades/*/perfil.md"):
            assert f"Edit(//{str(A.N.BASE).lstrip('/')}/{arquivo})" in regras
        print(unidade, "perfil anexado, esquema contraditório e bloqueios de edição presentes")
