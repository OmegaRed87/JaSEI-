"""Casos sintéticos de cálculo, CAD e orçamento."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import ezdxf
import openpyxl
import sei_bdi as B
import sei_calculos as C
import sei_dwg as D
import sei_orcamento as O
from unittest.mock import patch


def avisos():
    entrada = {
        "bueiros": [{"id": "B1", "dn": 1000, "linhas": 2, "q_m3s": 20}],
        "canais": [{"id": "C1", "q_m3s": 1, "base_m": 1, "altura_m": 0.1,
                    "n": 0.02, "declividade": "1%"}],
    }
    result, _ = C.conferir(entrada)
    capacidade = 2 * 0.63 * math.pi / 4 * math.sqrt(2 * 9.81 * 2)
    capacidade_canal = 0.1 * (0.1 / 1.2) ** (2 / 3) * math.sqrt(0.01) / 0.02
    assert capacidade < 20 and capacidade_canal < 1
    assert all(any(f"🧮 {id_}:" in p for p in result["pendencias"]) for id_ in ("B1", "C1"))
    print(f"C1 | B1 e C1 em pendencias | capacidade {capacidade:.3f} e {capacidade_canal:.3f} m³/s; esperado: avisos internos")


def reservatorio():
    entrada = {"reservatorio": {"area_ha": 20, "c_pos": 0.6, "tc_min": 15,
                                "kc": 1.1, "volume_proj": 11000}}
    incerto, _ = C.conferir(entrada)
    entrada["reservatorio"]["qs_proj"] = 0.05
    conhecido, _ = C.conferir(entrada)
    trecho = lambda saida: next(i for i in saida["secoes"][0]["itens"] if i["ref"] == "Volume")
    a, b = trecho(incerto), trecho(conhecido)
    assert a["status"] == "OK" and b["status"] == "VERIFICAR"
    def intensidade(minutos):
        return 60 * 64.3044 * 20 ** 0.1471 / (minutos + 24.8) ** 0.974711

    qi = 0.15 * intensidade(15) * 20 / 360
    def maximo(saida):
        return max(0.6 * intensidade(d) * 20 / 360 * d * 60 - saida * (d + 15) * 30
                   for d in range(15, 1441))

    assert round(maximo(qi), 1) == 6421.4
    assert round(maximo(0.05), 1) == 12627.2
    print("C2 |", a["texto"], "| com 0,05 m³/s:", b["texto"], "| esperado sem saída: inconclusivo")


def cad(raiz):
    arquivo = raiz / "contorno.dxf"
    doc = ezdxf.new()
    doc.units = 6
    doc.modelspace().add_lwpolyline([(0, 0, 1), (4, 0, 0), (4, 2, 0), (0, 2, 0)],
                                   format="xyb", close=True)
    doc.saveas(arquivo)
    des = D.do_dxf(arquivo)
    e = next(e for e in des["ents"] if e["t"] == "PLINE")
    assert math.isclose(D.comprimento(e), 8 + 2 * math.pi)
    resumo = D.resumir(des, arquivo.name)
    linha = next(l for l in resumo.splitlines() if "polígono(s), soma" in l)
    assert D.fmt_num(8) in linha
    print(f"C3 | {linha} | esperado: {8 + 2 * math.pi:.4f} m²")


def orcamento(raiz):
    arq = raiz / "orcamento.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Serviços"
    ws.append(["BDI =", 0.2])
    for c, v in zip("ABCDEFGK", ("ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO", "UN", "QUANT.", "",
                                 "MEMÓRIA DE CÁLCULO")):
        ws[f"{c}7"] = v
    for c, v in zip("GHIJ", ("UNIT.", "UNIT. C/ BDI", "PARCIAL", "TOTAL")):
        ws[f"{c}8"] = v
    for col, valor in zip("ABCDEFGHIJK", ("1.1", "SINAPI", "100", "Serviço sintético", "m", 2, 100,
                                          None, 240, None, "2 m")):
        ws[f"{col}9"] = valor
    wb.save(arq)
    primeira = O.conferir(arq)
    ws["H9"] = 120
    wb.save(arq)
    segunda = O.conferir(arq)
    assert not primeira["itens"] and segunda["itens"] == 1, (primeira.keys(), segunda.keys())
    assert not any(a["celula"] == "H9" for a in primeira["achados"]), primeira["achados"]
    assert segunda["lista"][0]["parcial"] == 240
    print("C4 | H9 em branco: 0 itens | H9 = 120: 1 item | esperado: sinalizar H9 no primeiro caso")


def bdi(raiz):
    pasta = raiz / B.PASTAS["infra"]
    pasta.mkdir()
    arquivo = pasta / "BDI_TCU_MEDIO_2026_11.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ONERADA"
    for coluna, rotulo, fator in ((1, "BDI RESÍDUO OBRA", 1.91), (5, "BDI OBRA", None),
                                  (9, "BDI RESÍDUO REDUZIDO", 1.81), (13, "BDI REDUZIDO", None)):
        ws.cell(1, coluna, rotulo)
        ws.cell(1, coluna + 2, fator)
    wb.save(arquivo)
    with patch.object(B.sei_tabelas, "PASTA_UNIDADE", raiz):
        dado = B.bdi_da_unidade("infra", "2026-11")
        assert dado["onerado"] == {"obra": [0.91], "reduzido": [0.81]}
        assert not dado["_alertas"]
        assert not B.conferir_bdi({(0.91, 0.81)}, "onerado", "infra", "2026-11")
        print("C5 | 91% e 81% residuais aceitos como oficiais | esperado: quadro incompleto")


avisos()
reservatorio()
with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    cad(raiz)
    orcamento(raiz)
    bdi(raiz)
