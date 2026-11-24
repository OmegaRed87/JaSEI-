"""Compara a versão publicada com uma prova de correção em memória."""
from collections import Counter
from math import pi
from pathlib import Path
import json

import sei_calculos as sc

fonte = Path(sc.__file__)
texto = fonte.read_text()
alvo = '        t["A"] = t["A"] or 0.0'
assert texto.count(alvo) == 1
texto = texto.replace(alvo, '''        afluencia_desconhecida = t["A_acum"] is None and any(a["Q"] is None for a in afl)
        sem_vazao = sem_vazao or afluencia_desconhecida
''' + alvo)
texto = texto.replace('if passagem and t["q_proj"] is not None and diverge',
                      'if passagem and t["Q_p"] is not None and t["q_proj"] is not None and diverge')
texto = texto.replace('        if t["q_proj"] is not None:\n            qd =',
                      '        if t["q_proj"] is not None and t["Q_p"] is not None:\n            qd =')
ambiente = {"__name__": "controle_em_memoria", "__file__": str(fonte)}
exec(compile(texto, str(fonte), "exec"), ambiente)


def rodar(funcao, entrada):
    saida, _ = funcao(entrada)
    assert not any(s["id"].startswith("falha_") for s in saida["secoes"])
    return saida


def rede(saida):
    return next(s for s in saida["secoes"] if s["id"] == "rede")


comum = {"dn": 400, "extensao": 10, "n": 0.013}
entrada = {"rede": [
    comum | {"pv_mont": "A", "pv_jus": "B", "cota_fundo_mont": 20, "cota_fundo_jus": 19.9},
    comum | {"pv_mont": "B", "pv_jus": "C", "cota_fundo_mont": 19.9, "cota_fundo_jus": 19.8,
             "area_ha": 0.1, "q_proj_ls": 150},
]}
real = rede(rodar(sc.conferir, entrada))
controle = rede(rodar(ambiente["conferir"], entrada))
chuva = 60 * 56.7928 * 2 ** ((0.1471 + 0.22 / 2 ** 0.09) * 0.6274) / (10 + 24.8) ** 0.974711
parcela_local = 0.5 * chuva * 0.1 / 0.36
capacidade = (pi * 0.4**2 / 4) * (0.4 / 4) ** (2 / 3) * 0.01**0.5 / 0.013 * 1000
assert real["tabela"][1]["Q norma (L/s)"] == round(parcela_local, 1)
assert controle["tabela"][1]["Q norma (L/s)"] is None
assert controle["tabela"][1]["Q declarada (L/s)"] == 150
assert controle["tabela"][1]["Q plena (L/s)"] == real["tabela"][1]["Q plena (L/s)"] == round(capacidade, 1)
assert any(i["ref"] == "B→C" and i["status"] == "VERIFICAR" and "não confere com a conta" in i["texto"]
           for i in real["itens"])
assert any(i["ref"] == "B→C" and i["status"] == "ALERTA" and "Falta base" in i["texto"]
           for i in controle["itens"])
print("Sintético B→C, Q norma / declarada / plena:",
      [[s["tabela"][1][k] for k in ("Q norma (L/s)", "Q declarada (L/s)", "Q plena (L/s)")]
       for s in (real, controle)])
entrada["rede"][0]["area_ha"] = 0
assert rede(rodar(sc.conferir, entrada)) == rede(rodar(ambiente["conferir"], entrada))
print("Controle com contribuição de montante explicitamente zero: saída igual.")

totais = Counter()
for caminho in Path("/home/gustavo/sei_coleta").joinpath("caixa").rglob("calculos_entrada.json"):
    entrada = json.loads(caminho.read_text())
    atual = rodar(sc.conferir, entrada)
    novo = rodar(ambiente["conferir"], entrada)
    totais["entradas"] += 1
    if atual["secoes"] == novo["secoes"]:
        continue
    totais["arquivos alterados"] += 1
    antes, depois = rede(atual), rede(novo)
    assert [s for s in atual["secoes"] if s["id"] != "rede"] == [
        s for s in novo["secoes"] if s["id"] != "rede"]
    for a, b in zip(antes["tabela"], depois["tabela"], strict=True):
        if a == b:
            continue
        assert b["Q norma (L/s)"] is None and b["Q plena (L/s)"] == a["Q plena (L/s)"]
        assert b["Q declarada (L/s)"] == a["Q declarada (L/s)"]
        assert b["Q parâmetros do projeto (L/s)"] is None and b["V (m/s)"] is None
        assert any(i["ref"] == a["Trecho"] and i["status"] == "ALERTA" and "Falta base" in i["texto"]
                   for i in depois["itens"])
        totais["trechos alterados"] += 1
        removidos = [i for i in antes["itens"] if i["ref"] == a["Trecho"] and i not in depois["itens"]]
        totais["VERIFICAR retirados"] += sum(i["status"] == "VERIFICAR" for i in removidos)
        print("Real: Q norma / recalculada com parâmetros do projeto / declarada / plena / V:",
              *(a[k] for k in ("Q norma (L/s)", "Q parâmetros do projeto (L/s)",
                               "Q declarada (L/s)", "Q plena (L/s)", "V (m/s)")))
print(dict(totais))
