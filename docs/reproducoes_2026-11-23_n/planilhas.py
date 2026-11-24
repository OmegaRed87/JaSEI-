"""Usa o catálogo real em leitura e converte cópias de três modelos em /tmp."""
from collections import Counter
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import sei_bdi
import sei_orcamento
import sei_tabelas

sei_tabelas.PASTA_UNIDADE = Path("/home/gustavo/40_Tabelas Atuais")
for tipo in ("civil", "infra"):
    edicoes = sei_bdi._edicoes(tipo)
    arquivos = [a for _, arqs in edicoes.values() for a in arqs]
    quadros = alertas = 0
    for arq in arquivos:
        dados, erros = sei_bdi._ler(arq)
        quadros += len(dados)
        alertas += len(erros)
    print(tipo, len(edicoes), len(arquivos), quadros, alertas, flush=True)

modelos = Path("/home/gustavo/sei_coleta/modelos/gercon/orcamento")
situacoes = Counter()
for arq in sorted(modelos.glob("*.xls")):
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        copia = pasta / "modelo.xls"
        shutil.copyfile(arq, copia)
        try:
            sei_orcamento.para_xlsx(copia, pasta)
        except (OSError, RuntimeError):
            situacoes["sem conversão"] += 1
        else:
            situacoes["convertido"] += 1
print("XLS:", dict(situacoes), flush=True)
