"""Simula as instruções de Responder automático nas quatro unidades."""
from pathlib import Path
from unittest.mock import patch
from jasei import analise as an
from jasei import redacao as rd
import sei_unidades


def main():
    producao = Path("/home/gustavo/sei_coleta")
    caminho = rd.ARQ_TIPOS_DOCUMENTO.relative_to(an.N.BASE)
    instrucao = an.instrucao_de("redigir-documento.md", "26.18.000000001-1 minutas/1_1.json")
    assert f"lista oficial do SEI em {caminho}" in instrucao
    for sigla in ("GEREST", "GERCON", "GERAAM", "DIRPPO"):
        with sei_unidades.usar(sigla), patch.object(an, "achar_claude", return_value="simulado"):
            linha = an.comando_claude(instrucao)
            perfil = Path(linha[linha.index("--append-system-prompt-file") + 1])
            assert perfil.parent.name == sigla
            cwd = producao / an.N.cwd_claude().relative_to(an.N.BASE)
            tem_lista = (cwd / caminho).is_file()
            print(sigla, "caminho relativo resolve:", tem_lista)
            assert tem_lista == (sigla == "GEREST")
    assert (producao / caminho).is_file()
    print("Esperado: a instrução referencia a lista global em todos os perfis.")


if __name__ == "__main__":
    main()
