"""Controles de aritmética do orçamento e das cotas no desenho."""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tempfile import TemporaryDirectory

import openpyxl

import sei_desenho
import sei_orcamento

centavos = Decimal("0.01")
unitario = Decimal("7.35")
bdi = Decimal("0.22")
quantidade = Decimal("12.5")
com_bdi = (unitario * (1 + bdi)).quantize(centavos, rounding=ROUND_HALF_UP)
parcial = (quantidade * com_bdi).quantize(centavos, rounding=ROUND_HALF_UP)
with TemporaryDirectory() as tmp:
    arq = Path(tmp) / "orcamento_onerado.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "RESUMO"
    ws = wb.create_sheet("PAV")
    ws["J3"], ws["K3"] = "BDI =", float(bdi)
    for col, v in enumerate(["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS",
                             "UN", "DT (km)", "QUANT.", "PREÇO R$"], 1):
        ws.cell(7, col, v)
    for col, v in zip("HIJK", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"]):
        ws[f"{col}8"] = v
    for col, v in zip("ABCDEGHIJL", ["1.1", "COMPOSIÇÃO", "1", "Serviço fictício",
                                    "UN", float(quantidade), float(unitario), float(com_bdi),
                                    float(parcial), "Fonte fictícia"]):
        ws[f"{col}9"] = v
    wb.save(arq)
    resultado = sei_orcamento.conferir(arq, referencias=lambda *_: {})
    assert resultado["itens"] == 1
    assert Decimal(str(resultado["lista"][0]["parcial"])) == parcial
    assert not any("quantidade × unitário" in a["texto"] for a in resultado["achados"])
    ws["J9"] = float(parcial) - 1
    wb.save(arq)
    errado = sei_orcamento.conferir(arq, referencias=lambda *_: {})
    assert any("quantidade × unitário" in a["texto"] for a in errado["achados"])
print(f"Orçamento: R$ {com_bdi} com BDI; parcial de R$ {parcial}; erro de R$ 1 detectado.")

montante, jusante, comprimento = Decimal("95.20"), Decimal("94.84"), Decimal("24")
declividade = (montante - jusante) / comprimento * 100
desenho = sei_desenho.figura({"trechos": [
    {"de": "A", "para": "B", "extensao": float(comprimento), "dn": 600,
     "greide_mont": 97, "greide_jus": 96.7, "fundo_mont": float(montante), "fundo_jus": float(jusante)}
]})
assert f"DN 0,60 · {declividade:.2f}%".replace(".", ",") in desenho
print(f"Desenho: declividade independente de {declividade:.2f}%.")
