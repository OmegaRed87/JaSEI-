"""Compara em memória a mudança proposta para Hm, sem imprimir dados de identificação."""
from collections import Counter
import json
import os
from pathlib import Path
import types

import sei_calculos as atual

raiz = Path('/home/gustavo/sei_coleta')
# Carrega uma variante em memória, mantendo os mesmos módulos e arquivos do projeto.
fonte = Path(atual.__file__).read_text(encoding='utf-8')
antes = 'cbr_proj = num(v.get("cbr_dimensionamento"), cbr_sub if troca_valida else cbr_sl)'
depois = 'cbr_proj = num(v.get("cbr_dimensionamento"), None if substituido else cbr_sl)'
assert fonte.count(antes) == 1
variante = types.ModuleType('calculos_rev18')
variante.__file__ = atual.__file__
exec(compile(fonte.replace(antes, depois), atual.__file__, 'exec'), vars(variante))

total = alteradas = 0
contagem = Counter()
for pasta, dirs, arquivos in os.walk(raiz):
    dirs[:] = [d for d in dirs if not d.startswith('.')]
    if 'calculos_entrada.json' not in arquivos:
        continue
    entrada = json.loads((Path(pasta) / 'calculos_entrada.json').read_text(encoding='utf-8'))
    normal, _ = atual.conferir(entrada)
    proposta, _ = variante.conferir(entrada)
    total += 1
    contagem.update(normal['contagem'])
    if normal['secoes'] != proposta['secoes'] or normal['pendencias'] != proposta['pendencias']:
        alteradas += 1
        for resultado in (normal, proposta):
            itens = [i for s in resultado['secoes'] if s['id'] == 'pavimento'
                     for i in s['itens'] if i['ref'].endswith('Hm')]
            print('Hm:', Counter(i['status'] for i in itens), 'Pendências:', len(resultado['pendencias']))
print('Entradas:', total, 'alteradas:', alteradas, 'contagem atual:', dict(contagem))
