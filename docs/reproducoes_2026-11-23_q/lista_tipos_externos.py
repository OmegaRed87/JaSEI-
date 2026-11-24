"""Mostra a resolução do caminho pedido pelo comando, sem executar o Claude."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_unidades
from jasei import analise as an, processo_novo as pn

instalacao = Path("/home/gustavo/sei_coleta")
relativo = Path("estado/_tipos_externo.json")
with TemporaryDirectory() as tmp:
    base = Path(tmp)
    with (
        patch.object(sei_unidades, "BASE", base),
        patch.object(an.N, "BASE", base),
        patch.object(pn, "PASTA_NOVOS", base / "novos"),
    ):
        # Os comandos são da versão revisada. Os demais arquivos são fictícios.
        (base / ".claude").symlink_to(Path(__file__).resolve().parents[1] / "repo/.claude")
        novo = pn.caminho_novo("20261124_001")
        novo.parent.mkdir(parents=True)
        novo.write_text("{}")
        argumento = str(novo.relative_to(base))
        for sigla in ("GEREST", "GERCON", "GERAAM", "DIRPPO"):
            with sei_unidades.usar(sigla):
                instrucao = an.instrucao_de("classificar-anexos.md", argumento)
                assert str(relativo) in instrucao and argumento in instrucao
                opcao, perfil = an.argumentos_perfil_claude()
                assert opcao == "--append-system-prompt-file"
                assert Path(perfil).parent.name == sigla
                cwd = an.N.cwd_claude()
                lista = (instalacao / cwd.relative_to(base) / relativo).is_file()
                arquivo = (cwd / argumento).is_file()
                print(sigla, "| lista oficial:", lista, "| novo.json:", arquivo)
                assert lista == arquivo == (sigla == "GEREST")
