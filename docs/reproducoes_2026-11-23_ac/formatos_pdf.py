"""Conta anexos PDF de desenho com mais de oito folhas, sem emitir identificadores."""
import json
from collections import Counter
from pathlib import Path

import fitz

raiz = Path("/home/gustavo/sei_coleta")
anexos = (raiz / "cache_anexos").resolve()
contagem = Counter()
vistos = set()
for arquivo in (raiz / "caixa").rglob("dados.json"):
    dados = json.loads(arquivo.read_text())
    for doc in dados.get("documentos", []):
        if not doc.get("desenho"):
            continue
        original = doc.get("original") or doc.get("previa")
        if not original or not original.lower().endswith(".pdf"):
            continue
        caminho = (raiz / original).resolve()
        if not caminho.is_relative_to(anexos) or caminho in vistos or not caminho.is_file():
            continue
        vistos.add(caminho)
        try:
            with fitz.open(caminho) as pdf:
                contagem["PDFs locais lidos"] += 1
                contagem["PDFs com mais de 8 folhas"] += len(pdf) > 8
                contagem["PDFs com folha > A3 depois da primeira"] += any(
                    max(pdf[i].rect.width, pdf[i].rect.height) > 1190
                    for i in range(1, len(pdf))
                )
        except (OSError, ValueError, RuntimeError):
            contagem["PDFs ilegíveis"] += 1
print(dict(contagem))
