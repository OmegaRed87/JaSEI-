"""Exercita os leitores atuais com uma amostra local e só imprime contagens."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import sei_dwg
import sei_orcamento

raiz = Path("/home/gustavo/sei_coleta")
orcamentos = sorted((raiz / "modelos/gercon/orcamento").glob("*.xls"))
conversoes = Counter()
for modelo in orcamentos:
    with TemporaryDirectory() as tmp:
        try:
            sei_orcamento.para_xlsx(modelo, Path(tmp))
        except (OSError, RuntimeError):
            conversoes["sem XLSX"] += 1
        else:
            conversoes["convertidos"] += 1
print(f"Orçamento: {len(orcamentos)} modelos; {dict(conversoes)}.")

cad = Counter()
for formato, leitor in (("dwg", sei_dwg.do_json), ("dxf", sei_dwg.do_dxf)):
    candidatos = sorted((raiz / "cache_anexos").glob(f"*.{formato}"),
                        key=lambda p: (p.stat().st_size, p.name))
    validos = [p for p in candidatos if p.stat().st_size >= 100000 and sei_dwg.formato_de(p) == formato]
    for caminho in validos[:2]:
        try:
            leitor(caminho)
        except Exception as erro:
            cad[f"{formato} / {type(erro).__name__}"] += 1
        else:
            cad[f"{formato} / lido"] += 1
print(f"CAD: {dict(cad)}.")
