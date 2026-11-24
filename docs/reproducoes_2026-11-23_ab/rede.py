"""Compara verificações de rede em dados controlados e no acervo em memória."""
import copy
import json
import os
from collections import Counter
from pathlib import Path

import sei_calculos as C

arquivo = Path(C.__file__)
fonte = arquivo.read_text()
inicio = fonte.index('        if dn + 1e-9 < CRIT["dn_min"]:')
fim = fonte.index('        if t["q_proj"] is not None and t["Q_p"] is not None:', inicio)
geometria = fonte[inicio:fim]
alterado = fonte[:inicio] + fonte[fim:]
posicao = alterado.index('        dados_ok = all(')
alterado = alterado[:posicao] + geometria.replace(
    'if dn +', 'if dn is not None and dn +').replace(
    'if L >', 'if L is not None and L >').replace(
    'if a.get("dn") and', 'if dn is not None and a.get("dn") and'
) + alterado[posicao:]
variantes = {"__name__": "conferencia_em_memoria", "__file__": str(arquivo)}
exec(compile(alterado, str(arquivo), "exec"), variantes)


def rede(conferir, entradas):
    resultado, _ = conferir({"rede": copy.deepcopy(entradas)})
    return next(s for s in resultado["secoes"] if s["id"] == "rede")


def novos(antes, depois):
    chaves = lambda sec: Counter((i["ref"], i["texto"]) for i in sec["itens"] if i["status"] == "VERIFICAR")
    return chaves(depois) - chaves(antes)


trecho = {"pv_mont": "A", "pv_jus": "B", "dn": 300, "extensao": 160,
          "cota_fundo_mont": 20, "cota_fundo_jus": 20, "area_ha": 0.1}
entrada = [trecho]
antes = rede(C.conferir, entrada)
depois = rede(variantes["conferir"], entrada)
print("DN 300, L 160, I = 0:", [i["texto"] for i in antes["itens"] if i["status"] == "VERIFICAR"])
print("Esperado além do erro de declividade:", list(novos(antes, depois)))
assert len(novos(antes, depois)) == 2
resultado_atual, _ = C.conferir({"rede": entrada})
resultado_esperado, _ = variantes["conferir"]({"rede": entrada})
assert len(resultado_atual["pendencias"]) == 1
assert len(resultado_esperado["pendencias"]) == 3

raiz = Path(os.environ.get("JASEI_ACERVO", "/home/gustavo/sei_coleta"))
contagem = Counter()
ocorrencias = Counter()
for pasta, dirs, nomes in os.walk(raiz):
    dirs[:] = [d for d in dirs if d not in {".git", ".claude", ".config"} and not d.startswith("cache_")]
    if "calculos_entrada.json" not in nomes:
        continue
    entrada = json.loads((Path(pasta) / "calculos_entrada.json").read_text())
    atual, _ = C.conferir(copy.deepcopy(entrada))
    novo, _ = variantes["conferir"](copy.deepcopy(entrada))
    contagem["entradas"] += 1
    assert not any(s["id"].startswith("falha_") for s in atual["secoes"] + novo["secoes"])
    a = next((s for s in atual["secoes"] if s["id"] == "rede"), None)
    b = next((s for s in novo["secoes"] if s["id"] == "rede"), None)
    if not a:
        continue
    assert a["tabela"] == b["tabela"]
    itens_atuais = Counter(json.dumps(i, sort_keys=True) for i in a["itens"])
    itens_novos = Counter(json.dumps(i, sort_keys=True) for i in b["itens"])
    assert not (itens_atuais - itens_novos)
    assert Counter(atual["pendencias"]) <= Counter(novo["pendencias"])
    assert not novos(b, a)
    for linha in a["tabela"]:
        dn, l, declividade = (linha[chave] for chave in ("DN (mm)", "Extensão (m)", "Declividade (%)"))
        ocorrencias["trechos com DN inferior a 400 mm"] += dn is not None and dn < 400
        ocorrencias["trechos com extensão superior a 150 m"] += l is not None and l > 150
        ocorrencias["trechos com declividade nula/negativa"] += declividade is not None and declividade <= 0
    ocorrencias["VERIFICAR novos"] += sum(novos(a, b).values())
    contagem["arquivos com novas verificações"] += bool(novos(a, b))
print(dict(contagem))
print(dict(ocorrencias))
