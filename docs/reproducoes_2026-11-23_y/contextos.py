"""Confere a base da rápida e o contrato de profundidade no contexto recebido."""
import ast
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from jasei import analise
import sei_unidades

raiz = analise.N.BASE
raiz_absoluta = str(raiz).lstrip("/")
manual = (raiz / "CLAUDE.md").read_text()
regras = raiz / ".claude/regras"
incremental = (regras / "incremental.md").read_text()
leitura = (regras / "leitura_completa.md").read_text()

# Carrega somente duas funções de filesystem de sei_caixa.py e a chamada que
# copia a análise na atualização com andamento. Sem importar a coleta.
arquivo_coleta = raiz / "sei_caixa.py"
arvore = ast.parse(arquivo_coleta.read_text())
funcoes = [no for no in arvore.body if isinstance(no, ast.FunctionDef)
           and no.name in {"copiar_extras", "extra_mais_recente"}]
constante = next(no for no in arvore.body if isinstance(no, ast.Assign)
                 and any(isinstance(alvo, ast.Name) and alvo.id == "EXTRAS_DA_ANALISE"
                         for alvo in no.targets))
chamada = next(no for no in ast.walk(arvore) if isinstance(no, ast.Expr)
               and isinstance(no.value, ast.Call) and isinstance(no.value.func, ast.Name)
               and no.value.func.id == "copiar_extras"
               and "analise_anterior.json" in ast.unparse(no))
programa = compile(ast.Module(body=[constante, *funcoes, chamada], type_ignores=[]),
                   str(arquivo_coleta), "exec")
anterior = {
    "profundidade": "completa",
    "pedido": "O despacho 001 delimita a análise à rede pluvial.",
    "pendencias": ["Falta a memória de cálculo do trecho A–B."],
    "confianca": "Despacho 001 lido por inteiro; relatório 002 não abriu.",
}
with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
    base = Path(tmp)
    coleta_ant = base / "caixa/2026-11-22/26_18_000000001_1"
    coleta_atual = base / "caixa/2026-11-23/26_18_000000001_1"
    coleta_ant.mkdir(parents=True)
    (coleta_ant / "analise.json").write_text(json.dumps(anterior, ensure_ascii=False))
    exec(programa, {"shutil": shutil, "sei_unidades": SimpleNamespace(raiz=lambda: base),
                    "pasta_ant": coleta_ant, "pasta_proc": coleta_atual})
    (coleta_atual / "para_analise.txt").write_text(
        "ANÁLISE INCREMENTAL\n001 Despacho: original indisponível na coleta atual\n"
        "002 Relatório: reaberto\n003 Despacho da unidade: novo\n"
    )
    (coleta_atual / "dados.json").write_text('{"andamentos":[]}')
    docs = coleta_atual / "documentos"
    docs.mkdir()
    (docs / "002_relatorio.txt").write_text("Relatório de levantamentos sem a memória de cálculo.")
    (docs / "003_despacho.txt").write_text("Encaminhe-se para assinatura.")
    assert not (coleta_atual / "analise.json").exists()
    preservada = json.loads((coleta_atual / "analise_anterior.json").read_text())
    assert preservada == anterior
    for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
        with sei_unidades.usar(unidade):
            flag, perfil = analise.argumentos_perfil_claude()
            assert flag == "--append-system-prompt-file"
            assert Path(perfil).parent.name == unidade
            contexto = manual + "\n" + Path(perfil).read_text()
            rapida = analise.instrucao_de("atualizar-analise.md", "Processo fictício", coleta_atual)
            completa = analise.instrucao_de("analisar-processo.md", "Processo fictício", coleta_atual)
            assert "Leia o `analise.json` atual" in rapida
            assert "se a pasta da coleta só tiver `analise_anterior.json`, parta dele" in rapida
            assert "Se não houver `analise.json` nem `analise_anterior.json`, faça uma análise padrão curta" in rapida
            assert "parta dela" in incremental
            assert ".claude/regras/incremental.md" in contexto
            assert "mantenha a conferência anterior mesmo se o original faltar" in completa
            assert "mesmo se o original faltar na coleta atual" in incremental
            assert "inclusive se o original faltar na coleta atual" in leitura
            assert "Documento que a anterior disse não ter lido é lido agora por inteiro" in rapida
            assert "ou disse que não leu algum documento, a leitura completa é agora" not in incremental
            for caminho in ("CLAUDE.md", "caixa/**/dados.json", "unidades/*/perfil.md"):
                assert f"Edit(//{raiz_absoluta}/{caminho})" in analise.regras_da_pasta(unidade)
            assert "A incremental mantém a profundidade da anterior" in incremental
            assert "retire qualquer `cobertura` herdada de uma minuciosa" in incremental
            assert "O campo `cobertura` é obrigatório na minuciosa" in contexto
            assert "Se a anterior foi triagem, a leitura completa do processo é agora" in incremental
            assert '"triagem": só em lote grande' in contexto
            print(f"{unidade}: a rápida parte da análise anterior. "
                  "O contexto manda herdar a profundidade e, com documento novo, descartar a cobertura.")
    print("Esperado: manter a delimitação registrada pelo despacho 001 e a pendência A–B, "
          "ler o 002 e o 003 e publicar em analise.json.")

# Referências literais a instruções (sem exemplos, globs ou arquivos da coleta).
import re

arquivos = [raiz / "CLAUDE.md", *sorted((raiz / "unidades").glob("*/perfil.md")),
            raiz / "unidades/_modelo_perfil.md",
            *sorted((raiz / ".claude").glob("*/*.md"))]
referencias = 0
for arquivo in arquivos:
    for rel in re.findall(r"\.claude/(?:commands|regras|roteiros)/[\w-]+\.md",
                          arquivo.read_text()):
        assert (raiz / rel).is_file(), (arquivo, rel)
        referencias += 1
print(f"{referencias} referências literais às instruções, em {len(arquivos)} arquivos, com destino presente.")

from sei_resumo import ROTULO_PROFUNDIDADE, profundidade_de

# Caso separado: a anterior conferiu os dois documentos da coleta antiga.
minuciosa_anterior = {
    "pedido": anterior["pedido"],
    "profundidade": "minuciosa",
    "confianca": "Os dois documentos foram lidos por inteiro.",
    "cobertura": {"documentos_total": 2, "documentos_lidos": 2, "nao_lidos": [],
                  "pranchas_total": 0, "pranchas_conferidas": 0},
}
# Simula a saída que segue literalmente as duas ordens da regra incremental.
publicada = {**minuciosa_anterior, "situacao": "Despacho 003 aguardando assinatura."}
del publicada["cobertura"]
obtido = ROTULO_PROFUNDIDADE[profundidade_de(publicada)]
esperado = ROTULO_PROFUNDIDADE[profundidade_de({**publicada, "profundidade": "completa"})]
assert "cobertura" not in publicada and obtido != esperado
print(f"Publicada sem a cobertura da coleta atual: {obtido}. "
      f"Se a leitura executada foi completa: {esperado}.")
