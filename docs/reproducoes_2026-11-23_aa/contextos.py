"""Monta pedidos do robô em quatro unidades sem chamar Claude ou serviços."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import analise
import sei_unidades

raiz = Path(analise.__file__).resolve().parents[1]
manual = (raiz / "CLAUDE.md").read_text()
regras = raiz / ".claude/regras"
incremental = (regras / "incremental.md").read_text()
tecnica = (regras / "conferencia_tecnica.md").read_text()

with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
    pasta = Path(tmp)
    (pasta / "analise_anterior.json").write_text('{"profundidade":"triagem","pedido":"Aprovar drenagem"}')
    (pasta / "dados.json").write_text('{"andamentos":[]}')
    (pasta / "para_analise.txt").write_text(
        "ANÁLISE INCREMENTAL\n1. Pedido de aprovação de projeto de drenagem.\n"
        "2. Memorial com galeria DN 400 mm e Q de projeto de 300 L/s.\n"
        "3. Despacho novo da unidade encaminhando para revisão.\n")
    for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
        with sei_unidades.usar(unidade):
            flag, perfil = analise.argumentos_perfil_claude()
            assert flag == "--append-system-prompt-file" and Path(perfil).parent.name == unidade
            contexto = manual + "\n" + Path(perfil).read_text()
            rapida = analise.instrucao_de("atualizar-analise.md", "Processo fictício", pasta)
            completa = analise.instrucao_de("analisar-processo.md", "Processo fictício", pasta)
            assert 'depois de uma triagem, grave "completa"' in contexto
            assert 'Se a anterior foi triagem, a leitura completa do processo é agora.' in incremental
            assert 'conserve em "relacionados" os vínculos confirmados' in contexto and incremental
            assert 'ou que a análise anterior seja triagem' in rapida
            assert 'grave `<processo>/calculos_entrada.json`' in tecnica
            assert 'só leia os arquivos e grave o arquivo pedido.' in rapida
            assert 'grave também `<processo>/calculos_entrada.json`' in completa
            assert '(inclusive calculos_entrada.json quando exigido)' in completa
            for protegido in ("CLAUDE.md", ".claude/**", "caixa/**/dados.json", "unidades/*/perfil.md"):
                assert any(r.startswith("Edit(") and r.endswith(f"/{protegido})")
                           for r in analise.regras_da_pasta(unidade))
            print(unidade, "perfil correspondente; rápida após triagem e completa comparadas.")

arquivos = [raiz / "CLAUDE.md", *raiz.glob("unidades/*/perfil.md"),
            raiz / "unidades/_modelo_perfil.md", *raiz.glob(".claude/*/*.md")]
padrao = r"\.claude/(?:commands|regras|roteiros)/[\w-]+\.md"
referencias = [(a, rel) for a in arquivos for rel in re.findall(padrao, a.read_text())]
assert all((raiz / rel).is_file() for _, rel in referencias)
print(f"{len(referencias)} referências locais em {len(arquivos)} arquivos.")
