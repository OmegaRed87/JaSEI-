"""Monta os contextos locais, usando um processo fictício e sem abrir sessão."""
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_unidades
from jasei import analise

raiz = analise.N.BASE
manual = (raiz / "CLAUDE.md").read_text()
regras = raiz / ".claude/regras"
imagens = (regras / "desenhos_e_imagens.md").read_text()
pranchas = (regras / "pranchas.md").read_text()
calculos = (raiz / ".claude/commands/conferir-calculos.md").read_text()
arquivos = [raiz / "CLAUDE.md", *sorted((raiz / "unidades").glob("*/perfil.md")),
            raiz / "unidades/_modelo_perfil.md", *sorted((raiz / ".claude").glob("*/*.md"))]
referencias = 0
for arquivo in arquivos:
    for destino in re.findall(r"\.claude/(?:commands|regras|roteiros)/[\w-]+\.md",
                              arquivo.read_text()):
        assert (raiz / destino).is_file(), (arquivo, destino)
        referencias += 1

with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
    pasta = Path(tmp)
    (pasta / "analise_anterior.json").write_text(json.dumps({
        "profundidade": "triagem", "pedido": "Aprovação de projeto de drenagem"
    }))
    (pasta / "para_analise.txt").write_text(
        "ANÁLISE INCREMENTAL\n" + "\n".join(f"{n:03d} [DESENHO] Prancha com quadro de PVs"
                                            for n in range(1, 10)))
    for perfil in sorted((raiz / "unidades").glob("*/perfil.md")):
        unidade = perfil.parent.name
        with sei_unidades.usar(unidade):
            flag, caminho = analise.argumentos_perfil_claude()
            assert flag == "--append-system-prompt-file"
            assert Path(caminho).samefile(perfil)
            contexto = manual + Path(caminho).read_text()
            assert ".claude/regras/desenhos_e_imagens.md" in contexto
            for comando in ("atualizar-analise.md", "analisar-processo.md"):
                texto = analise.instrucao_de(comando, "Processo fictício", pasta)
                assert 'grave também `<processo>/calculos_entrada.json`' in texto
                assert "coleta limitada da análise completa" in texto
                assert "inclusive calculos_entrada.json quando exigido" in texto
            for protegido in ("CLAUDE.md", "caixa/**/dados.json", "unidades/*/perfil.md"):
                assert f"Edit(//{str(raiz).lstrip('/')}/{protegido})" in analise.regras_da_pasta(unidade)
            print(f"{unidade}: perfil ativo, saídas da rápida e da completa, proteções locais.")

linhas = imagens.splitlines()
assert "as folhas e quadros necessários" in linhas[2]
assert "não entram nesse limite" in linhas[2]
assert "Os recortes contam nos limites da triagem e da completa." in linhas[5]
assert "abra só as pranchas e os quadros que contêm dados de cálculo necessários" in calculos
print(f"{referencias} referências com destino em {len(arquivos)} arquivos.")

# Dois quadros, cada um dividido em quatro quadrantes, sem leitura suficiente na vista geral.
recortes = [f"{documento:03d}_img_p1_q{q}.png" for documento in (1, 2) for q in range(1, 5)]
obtido_pela_regra_dos_recortes = recortes[:6]
esperado_pela_excecao_dos_quadros = recortes
assert len(obtido_pela_regra_dos_recortes) == 6
assert len(esperado_pela_excecao_dos_quadros) == 8
print("Sem a ampliação a 8 do documento digitalizado/manuscrito:")
print("Pelo limite explícito dos recortes:", obtido_pela_regra_dos_recortes)
print("Pela exceção dos quadros:", esperado_pela_excecao_dos_quadros)
