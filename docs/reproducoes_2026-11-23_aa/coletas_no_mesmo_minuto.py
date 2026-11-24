"""Exercita as funções locais de cópia e novidades, sem carregar o coletor."""
import ast
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace

fonte = Path("repo/sei_caixa.py")
arvore = ast.parse(fonte.read_text())
nomes = {"extra_mais_recente", "copiar_extras", "novidades_da_analise", "data_da_analise", "chaves_andamentos"}
constantes = {"EXTRAS_DA_ANALISE", "IGNORAR_ANDAMENTO"}
codigo = ast.Module(body=[
    no for no in arvore.body
    if (isinstance(no, ast.FunctionDef) and no.name in nomes)
    or (isinstance(no, ast.Assign) and ast.unparse(no.targets[0]) in constantes)
], type_ignores=[])

with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    pasta = raiz / "caixa/2026-11-23/processo_ficticio"
    pasta.mkdir(parents=True)
    analise = {"analisado_em": "2026-11-23 10:00", "pendencias": ["Falta ART."]}
    (pasta / "analise.json").write_text(json.dumps(analise))
    docs = [{"id": "1"}, {"id": "2"}, {"id": "3"}]
    # Análise publicada às 10:00:05 com o doc 1. Às 10:00:45 a coleta vê
    # o doc 2 (ART) e atualiza dados.json, sem publicar nova análise.
    dados = {"coletado_em": "2026-11-23T10:00", "documentos": docs[:2], "andamentos": []}
    (pasta / "dados.json").write_text(json.dumps(dados))
    escopo = dict(json=json, re=re, shutil=shutil, datetime=datetime, sei_unidades=SimpleNamespace(raiz=lambda: raiz))
    exec(compile(codigo, str(fonte), "exec"), escopo)
    # A próxima coleta é posterior e vê o doc 3 (encaminhamento).
    base = escopo["copiar_extras"](pasta, pasta, (("analise.json", "analise_anterior.json"),))
    assert base == pasta / "analise.json"
    obtido = escopo["novidades_da_analise"](base, [], docs)["ids_novos"]
    assert obtido == ["3"]
    print("Mesmo minuto:", obtido, "esperado: incluir o doc 2 com a ART.")
    dados["coletado_em"] = "2026-11-23T10:01"
    (pasta / "dados.json").write_text(json.dumps(dados))
    controle = escopo["novidades_da_analise"](base, [], docs)["ids_novos"]
    assert controle == ["1", "2", "3"]
    print("Controle com minuto posterior: inclui todos os documentos por precaução.")
