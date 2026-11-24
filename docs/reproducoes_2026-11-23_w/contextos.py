"""Reproduz os textos entregues nos fluxos completa e rápida, sem executar Claude."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_unidades as unidades
from jasei import analise

raiz = analise.N.BASE
manual = (raiz / "CLAUDE.md").read_text()
regras = raiz / ".claude/regras"
incremental = (regras / "incremental.md").read_text()
leitura = (regras / "leitura_completa.md").read_text()

with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
    pasta = Path(tmp)
    anterior = {
        "profundidade": "completa",
        "pedido": "O despacho 001 limita o pedido à verificação da drenagem.",
        "confianca": "média: relatório 002 não abriu; despacho 001 lido por inteiro.",
        "arquivos_lidos": ["documentos/001_despacho.txt"],
    }
    for nome in ("analise.json", "analise_anterior.json"):
        (pasta / nome).write_text(json.dumps(anterior, ensure_ascii=False))
    (pasta / "para_analise.txt").write_text(
        "ANÁLISE INCREMENTAL\n"
        "001 Despacho: original indisponível na coleta atual\n"
        "002 Relatório: reaberto\n003 Memorial: novo\n"
    )
    (pasta / "documentos").mkdir()
    (pasta / "documentos/002_relatorio.txt").write_text("Relatório de levantamentos.")
    (pasta / "documentos/003_memorial.txt").write_text("Memorial complementar da drenagem.")

    for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
        with unidades.usar(unidade):
            flag, perfil = analise.argumentos_perfil_claude()
            assert flag == "--append-system-prompt-file"
            assert Path(perfil).parent.name == unidade
            contexto = manual + "\n" + Path(perfil).read_text()
            completa = analise.instrucao_de("analisar-processo.md", "Processo fictício", pasta)
            rapida = analise.instrucao_de("atualizar-analise.md", "Processo fictício", pasta)
            assert ".claude/regras/incremental.md" in contexto
            assert "reabertos ou que ela não leu" in completa
            assert "mantenha a conferência anterior mesmo se o original faltar" in completa
            assert "ou disse que não leu algum documento, a leitura completa é agora" in incremental
            assert "nenhuma conclusão pode depender do que ele diria" in leitura
            assert "inclusive se o original faltar na coleta atual" in leitura
            assert "ou diga que não leu algum documento (aí vale a leitura completa" in rapida
            for caminho in ("CLAUDE.md", "caixa/**/dados.json", "unidades/*/perfil.md"):
                assert f"Edit(//{str(raiz).lstrip('/')}/{caminho})" in analise.regras_da_pasta(unidade)
            print(f"{unidade}: 002 reaberto e 003 novo; instruções dão dois tratamentos ao 001.")
            if unidade == "GERCON":
                redacao = analise.instrucao_de("redigir-documento.md", "Processo fictício, despacho")
                guia = (raiz / "modelos/gercon/guias/guia_despacho.md").read_text()
                assert "guia_despacho.md" in contexto
                assert "à SUPOSI com sugestão de retorno/envio" in contexto
                assert "vai primeiro à SUPOSI, via obrigatória" in redacao
                assert 'o processo sai pela SUPOSI, "com sugestão de"' in guia
                assert "SUPOSI (ou SECGER)" not in guia
                print("GERCON: perfil, comando e guia encaminham o despacho externo pela SUPOSI.")
