"""Exercita a seleção local da base incremental, sem importar a coleta."""
import ast
import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

fonte = Path("repo/sei_caixa.py")
arvore = ast.parse(fonte.read_text())
funcoes = [n for n in arvore.body if isinstance(n, ast.FunctionDef)
           and n.name in {"extra_mais_recente", "copiar_extras"}]
constante = next(n for n in arvore.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == "EXTRAS_DA_ANALISE" for t in n.targets))
chamada = next(n for n in ast.walk(arvore) if isinstance(n, ast.Expr)
               and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
               and n.value.func.id == "copiar_extras" and "analise_anterior.json" in ast.unparse(n))
programa = compile(ast.Module(body=[constante, *funcoes, chamada], type_ignores=[]), str(fonte), "exec")

with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    processo = "26_18_000000001_1"
    ontem = raiz / "caixa/2026-11-22" / processo
    hoje = raiz / "caixa/2026-11-23" / processo
    for pasta, dia, pendencias in ((ontem, 22, ["Falta ART."]), (hoje, 23, [])):
        pasta.mkdir(parents=True)
        arq = pasta / "analise.json"
        arq.write_text(json.dumps({"pedido": "Conferir documentação.", "profundidade": "completa",
                                  "analisado_em": f"2026-11-{dia}",
                                  "pendencias": pendencias}, ensure_ascii=False))
        os.utime(arq, (100 + dia, 100 + dia))

    # O estado já aponta para hoje. O novo andamento mantém a mesma pasta.
    exec(programa, {"shutil": shutil, "sei_unidades": SimpleNamespace(raiz=lambda: raiz),
                    "pasta_ant": hoje, "pasta_proc": hoje})
    obtido = json.loads((hoje / "analise_anterior.json").read_text())
    esperado = json.loads((hoje / "analise.json").read_text())
    assert obtido["pendencias"] == ["Falta ART."]
    assert esperado["pendencias"] == []
    print("Base incremental obtida:", obtido["analisado_em"], obtido["pendencias"])
    print("Base esperada:", esperado["analisado_em"], esperado["pendencias"])

    # Controle: primeira coleta do dia usa corretamente a análise de ontem.
    outra = raiz / "caixa/2026-11-24" / processo
    exec(programa, {"shutil": shutil, "sei_unidades": SimpleNamespace(raiz=lambda: raiz),
                    "pasta_ant": hoje, "pasta_proc": outra})
    assert json.loads((outra / "analise_anterior.json").read_text()) == esperado
