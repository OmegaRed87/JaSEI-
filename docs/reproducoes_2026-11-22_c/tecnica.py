"""Entradas sintéticas. Nenhum LibreOffice ou serviço é executado."""
import math
import os
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ezdxf
import openpyxl
import sei_calculos as C
import sei_desenho as S
import sei_dwg as D
import sei_manutencao as M
import sei_orcamento as O

def secao(chave, entrada):
    return next(s for s in C.conferir({chave: entrada})[1].secoes if s["id"] == chave)

def trecho(mont, jus, **dados):
    return dict(pv_mont=mont, pv_jus=jus, extensao=40, dn=600,
                cota_fundo_mont=10, cota_fundo_jus=9, cota_terreno_mont=12,
                cota_terreno_jus=11) | dados

s = secao("rede", [trecho("A", "C", q_proj_ls="0,125 m³/s"),
                    trecho("B", "C", q_proj_ls="75 L/s"), trecho("C", "D", q_proj_ls=175)])
assert s["tabela"][-1]["Q norma (L/s)"] == 125 + 75
assert any("diferença de 25,0" in i["texto"] for i in s["itens"])
for fora, esperado in ((False, "VERIFICAR"), (True, "ALERTA")):
    s = secao("rede", [trecho("A", "LANÇAMENTO", cota_terreno_mont=11,
                              cota_terreno_jus=10, fora_da_via=fora)])
    assert [i["status"] for i in s["itens"] if "recobrimento estimado" in i["texto"].lower()] == [esperado]

r = dict(area_ha=3, c_pos=.65, tc_min=12, kc=1.2, d_orificio="200 mm", profundidade_util=1.5)
q = round(.62 * math.pi * .1**2 * math.sqrt(2 * 9.81 * 1.4), 4)
s = secao("reservatorio", r | {"cd_orificio": " "})
assert s["tabela"][0]["Q saída (m³/s)"] == q
s = secao("reservatorio", r | {"n_orificios": 1.5, "qs_proj": -.2})
assert s["tabela"][0]["Q saída (m³/s)"] is None
resultado, _ = C.conferir({"reservatorio": dict(area_ha=3, c_pos=.65, tc_min=-100, kc=1.2)})
falha = next(s for s in resultado["secoes"] if s["id"] == "falha_reservatório")
print("C1 tc negativo:", falha["itens"][0]["texto"], "| esperado alerta de entrada inválida")
s = secao("dissipadores", [{"tipo": "bacia SAF", "q_m3s": -.5, "v_ms": 6, "lamina_m": .15}])
assert s["tabela"][0]["Froude"] == round(6 / math.sqrt(9.81 * .15), 2)
print("C2 dissipador, Q=-0,5:", [(i["status"], i["texto"]) for i in s["itens"]])
assert any(i["status"] == "OK" for i in s["itens"])
for N, material, esperado in ((9e5, "CBUQ", "OK"), (3e6, "TSD", "ALERTA")):
    s = secao("pavimento", [{"N": N, "camadas": [{"camada": "revestimento", "material": material, "espessura_cm": 6}]}])
    assert [i["status"] for i in s["itens"] if "Tabela 7" in i["ref"]] == [esperado]
estacas = [dict(estaca=str(d), dist_m=d, area_corte_m2=a, cota_terreno=100, cota_greide=99 + d / 200)
           for d, a in ((0, 1), (30, 3), (30, 3), (80, 5))]
assert S.greide({"estacas": estacas}) == S.greide({"estacas": estacas[::-1]})
for esperado, ultima in ((260, estacas[2]), (None, estacas[2] | {"area_corte_m2": 4})):
    entradas = [estacas[0], estacas[1], ultima, estacas[-1]]
    for ordem in (entradas, entradas[::-1]):
        s = secao("terraplenagem", {"vias": [{"estacas": ordem}]})
        assert s["tabela"][0]["Corte semi-distância (m³)"] == esperado

with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "arco.dxf"
    doc = ezdxf.new()
    m = doc.modelspace()
    m.add_lwpolyline([(0, 0, -1), (4, 0, 0)], format="xyb")
    p = m.add_polyline2d([(0, 0), (4, 0)])
    p.vertices[0].dxf.bulge = -1
    m.add_arc(center=(0, 0), radius=2, start_angle=300, end_angle=30)
    doc.saveas(arq)
    leve, classica, arco = D.do_dxf(arq)["ents"]
    leve, arco = D.comprimento(leve), D.comprimento(arco)
    assert math.isclose(leve, 2 * math.pi) and math.isclose(arco, math.pi)
    try:
        obtido = D.comprimento(classica)
    except TypeError as erro:
        obtido = type(erro).__name__
    print("C3 POLYLINE:", classica["pts"], obtido, "| esperado", 2 * math.pi)
    assert obtido == "TypeError"
    arq = pasta / "dwg.json"
    for dados in ('{"OBJECTS":[{"entity":"LINE"}]', '{"OBJECTS":[{"entity":"LINE"}'):
        arq.write_text(dados)
        try:
            D.ler_json_grande(arq)
        except RuntimeError as erro:
            assert "truncado" in str(erro)
        else:
            raise AssertionError("JSON incompleto aceito")
    arq.write_text('{"OBJECTS":[{"entity":"LINE"}]}')
    assert D.ler_json_grande(arq) == ({}, [{"entity": "LINE"}])

    original = pasta / "original.xlsx"
    wf, wv, recalculado = (openpyxl.Workbook() for _ in range(3))
    wf.active["A1"], wf.active["B1"] = "=6*7", "=3*5"
    wv.active["A1"] = 42
    recalculado.active["A1"], recalculado.active["B1"] = "#REF!", 15
    (pasta / "recalculada").mkdir()
    recalculado.save(pasta / "recalculada" / original.name)
    with patch.object(O.subprocess, "run"):
        saida, aviso = O.recalcular_se_preciso(original, wf, wv, pasta)
    assert [saida.active[c].value for c in ("A1", "B1")] == [42, 15]
    wv.create_sheet("Preços")["A2"] = "DATA BASE: SINAPI - JULHO/2026"
    wv.create_sheet("Detalhe")["A2"] = "DATA BASE: SINAPI - AGOSTO/2026"
    assert O.ler_data_base(wv)[0] == {"SINAPI": {"2026-07", "2026-08"}}

    agora = datetime(2026, 11, 22, 12)
    estado = pasta / "estado"
    estado.mkdir()
    (estado / "processo.json").write_text('{"em_caixa":false,"saida":{"data":"2025-01-01"}}')
    outro = pasta / "unidades/GERCON/estado"
    outro.mkdir(parents=True)
    (outro / "processo.json").write_text('{"em_caixa":')
    pdf = pasta / "cache_pdf/processo.pdf"
    anexo = pasta / "cache_anexos/12345.pdf"
    for arquivo in (pdf, anexo):
        arquivo.parent.mkdir()
        arquivo.touch()
        antigo = (agora - timedelta(days=365)).timestamp()
        os.utime(arquivo, (antigo, antigo))
    with patch.object(M, "BASE", pasta):
        candidatos = {caminho for _, caminho in M.candidatos_limpeza(agora)}
    assert pdf not in candidatos
    print("C4 cache compartilhado com estado ilegível:", anexo in candidatos, "| esperado preservar até leitura")
    assert anexo in candidatos

def lancamento(vazao):
    entrada = {"ligacao_predial": True, "lancamentos": [
        {"tipologia": "sarjeta", "dn_mm": 100, "q_ls": vazao, "v_ms": 1,
         "declividade": .01, "extensao": 8, "cota_tampa": 10, "cota_fundo": 9}]}
    return C.conferir(entrada)[0]

litros, metros = lancamento(30), lancamento("0,03 m³/s")
print("C5 lançamento:", [(s["tabela"][0]["Q (L/s)"], s["itens"][0]["status"])
                           for s in (litros["secoes"][0], metros["secoes"][0])])
assert litros["secoes"][0]["tabela"][0]["Q (L/s)"] == 30
assert metros["secoes"][0]["tabela"][0]["Q (L/s)"] == .03
assert litros["secoes"][0]["itens"][0]["status"] == "INTERNO"
assert metros["secoes"][0]["itens"][0]["status"] == "OK"
assert litros["pendencias"] == metros["pendencias"] == []
print("Controles técnicos concluídos.")
