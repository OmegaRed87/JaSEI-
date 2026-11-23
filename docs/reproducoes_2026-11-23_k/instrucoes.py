"""Monta o contexto estático e o prompt da avulsa para as quatro unidades."""
from pathlib import Path
from unittest.mock import patch

from jasei import analise as AN
import sei_unidades

BASE = Path(AN.__file__).resolve().parents[1]
NUMERO = "26.18.000000001-1"

with (patch.object(AN, "pasta_do_processo", return_value=None),
      patch.object(AN, "aviso_roteiro", return_value=""),
      patch.object(AN, "aviso_injecao", return_value=""),
      patch.object(AN, "e_empreendimento", return_value=False)):
    for sigla in ("DIRPPO", "GERAAM", "GERCON", "GEREST"):
        with sei_unidades.usar(sigla):
            _, perfil = AN.argumentos_perfil_claude()
            assert Path(perfil) == BASE / "unidades" / sigla / "perfil.md"
            manual = (BASE / "CLAUDE.md").read_text(encoding="utf-8")
            regra = (BASE / ".claude/regras/pranchas.md").read_text(encoding="utf-8")
            prompt = AN.instrucao_de("conferir-calculos.md", NUMERO)
            assert "Grave só o que o comando pede" in manual
            assert "só leia os arquivos e grave o arquivo pedido." in prompt
            assert "registre a conferência conforme `.claude/regras/pranchas.md`" in prompt
            assert "acrescente a linha dela em `pranchas_conferidas.md`" in regra
            print(sigla, "— cláusula de gravação do robô e registro imediato presentes")
