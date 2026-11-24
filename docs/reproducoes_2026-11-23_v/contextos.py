"""Monta instruções sem chamar Claude, coleta, navegador ou mensagens."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_unidades as U
from jasei import analise as A

raiz = A.N.BASE
manual = (raiz / "CLAUDE.md").read_text()
incremental = (raiz / ".claude/regras/incremental.md").read_text()
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    (pasta / "analise_anterior.json").write_text(
        '{"pedido":"Revisar projeto sintético", "profundidade":"completa"}')
    (pasta / "para_analise.txt").write_text(
        "ANÁLISE INCREMENTAL\nDocumento antigo já lido.\nNovo memorial de cálculo.")
    with patch.object(A, "aviso_injecao", return_value=""):
        for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
            with U.usar(unidade):
                flag, perfil = A.argumentos_perfil_claude()
                assert flag == "--append-system-prompt-file"
                assert Path(perfil).parent.name == unidade
                assert Path(perfil).read_text().strip()
                completa = A.instrucao_de("analisar-processo.md", "Processo fictício", pasta)
                assert "leia o processo inteiro antes de qualquer conclusão" in completa
                assert 'não refaça tudo: siga `.claude/regras/incremental.md`' in manual
                assert "leia só os andamentos e documentos novos" in incremental
                atualizacao = A.instrucao_de("atualizar-analise.md", "Processo fictício", pasta)
                situacao = "aguardando reapresentação"
                assert f"não verificável | {situacao}" in manual
                assert f'"situacao": "{situacao}"' in atualizacao
                regras = A.regras_da_pasta(unidade)
                for caminho in ("CLAUDE.md", "caixa/**/dados.json", "unidades/*/perfil.md"):
                    assert f"Edit(//{str(raiz).lstrip('/')}/{caminho})" in regras
                print(f"{unidade}: conflito de leitura na completa; estado da rápida e deny Edit conferidos")

with U.usar("GERCON"):
    _, perfil = A.argumentos_perfil_claude()
    guia = raiz / "modelos/gercon/guias/guia_despacho.md"
    comando = A.instrucao_de("redigir-documento.md", "Processo fictício, despacho")
    assert "guia_despacho.md" in Path(perfil).read_text()
    assert "via obrigatória para fora da pasta" in comando
    assert "para fora da SEINFRA o processo sai pela SUPOSI (ou SECGER)" in guia.read_text()
    print("GERCON: comando obriga SUPOSI; guia de despacho também permite SECGER.")
