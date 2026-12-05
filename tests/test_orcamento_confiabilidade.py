"""Confiabilidade da conferência 💰 (sei_orcamento): regime, SICRO desonerado, arredondamento, cobertura, TCU,
sentido da diferença, curva ABC, quantidade e memória. Planilhas só com valores (sem LibreOffice)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

import sei_orcamento as O
import sei_tabelas as T

CAB = ["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS", "UN", "DT (km)", "QUANT.", "PREÇO R$", "", "", "",
       "MEMÓRIA DE CÁLCULO"]


def planilha(pasta, nome, itens, bdi=0.22, reduzido=0.1898, resumo_db="DATA BASE: DNIT JULHO 2026 / SINAPI AGOSTO 2026",
             servico="SERVIÇO: PAVIMENTAÇÃO", aba_bdi=True):
    """itens: (item, tabela, cód, descrição, quant, unitário, reduzido?, memória). Parcial = quant × unit c/ BDI."""
    wb = openpyxl.Workbook()
    rs = wb.active
    rs.title = "RESUMO"
    rs["C2"], rs["C4"] = servico, resumo_db
    rs["K4"], rs["L4"], rs["K5"], rs["L5"] = "SINAPI", "AGOSTO/2026", "DNIT", "JULHO/2026"
    ws = wb.create_sheet("PAV")
    ws["J3"], ws["K3"], ws["J4"], ws["K4"] = "BDI =", bdi, "BDI REDUZIDO =", reduzido
    for c, v in enumerate(CAB, 1):
        ws.cell(7, c, v or None)
    for c, v in zip("HIJK", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"]):
        ws[f"{c}8"] = v
    r = 9
    for it, tab, cod, desc, q, unit, red, mem in itens:
        ubdi = O.r2(unit * (1 + (reduzido if red else bdi)))
        for c, v in zip("ABCDEGHIJL", [it, tab, cod, desc, "UN", q, unit, ubdi, O.r2(q * ubdi), mem]):
            ws[f"{c}{r}"] = v
        r += 1
    if aba_bdi:
        b = wb.create_sheet("BDI")
        b["A1"], b["I1"] = "BDI MÉDIO TCU ONERADO", "AGETOP DESONERADO"      # a aba BDI da GERCON traz os dois
    arq = Path(pasta) / nome
    wb.save(arq)
    return arq


def indice(onerado, desonerado, **extra):
    return {"onerado": onerado, "desonerado": desonerado, **extra}


class RegimeTests(unittest.TestCase):
    def test_regime_pelo_nome_e_nunca_pela_aba_bdi(self):
        idx = indice({"composicao": {"103689": [497.73, "", ""]}}, {"composicao": {"103689": [495.39, "", ""]}})
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, "2.05_Orcamento_Onerado_R07.xlsx",
                           [("1.1", "SINAPI REF.", "103689", "PLACA", 25, 497.73, False, "2 x 4 m")])
            res = O.conferir(arq, referencias=lambda f, m: {**idx, "_mes": m})
            self.assertEqual(res["regime"], "onerado")
            self.assertFalse([a for a in res["achados"] if a["nivel"] == "erro"], res["achados"])
            # sem regime no nome: vale a linha DATA BASE do RESUMO
            arq = planilha(tmp, "orc.xlsx", [("1.1", "SINAPI REF.", "103689", "PLACA", 25, 495.39, False, "x")],
                           resumo_db="DATA BASE: DNIT JULHO 2026 / SINAPI AGOSTO 2026 - DESONERADA")
            self.assertEqual(O.conferir(arq)["regime"], "desonerado")
            # nada no nome nem no RESUMO: atenção e confere como onerado
            arq = planilha(tmp, "orc2.xlsx", [("1.1", "SINAPI REF.", "103689", "PLACA", 25, 497.73, False, "x")])
            res = O.conferir(arq)
            self.assertEqual(res["regime"], "onerado")
            self.assertTrue(any("regime não identificado; conferido como onerado" in a["texto"] for a in res["achados"]))
        self.assertEqual(O.regime_da_planilha("x_DES.xlsx")[0], "desonerado")
        self.assertEqual(O.regime_da_planilha("c_desonerado.xlsx")[0], "desonerado")


class SicroDesoneradoTests(unittest.TestCase):
    def test_composicao_sicro_sem_arquivo_desonerado_fica_sem_referencia(self):
        # índice antigo: composição onerada copiada no desonerado (sem a marca _composicao_desonerada)
        comp = {"4805751": [62.32, "Escavação manual", "m³"]}
        idx = indice({"composicao": comp, "material": {"M0047": [85.88, "", ""]}},
                     {"composicao": comp, "material": {"M0047": [85.88, "", ""]}})
        # sem composições abertas do mês (pasta vazia): não há como calcular o desonerado, fica "sem referência"
        with tempfile.TemporaryDirectory() as tmp, patch.object(T, "ANALITICO", Path(tmp) / "analitico"):
            arq = planilha(tmp, "orc_Desonerado.xlsx", [
                ("4.1.1", "SICRO REF.", "4805751", "ESCAVAÇÃO", 100, 59.27, False, "projeto"),
                ("4.1.2", "SICRO INS.", "M0047", "CONE", 10, 85.88, False, "projeto")])
            res = O.conferir(arq, referencias=lambda f, m: {**idx, "_mes": m})
        self.assertFalse([a for a in res["achados"] if a["nivel"] == "erro"], res["achados"])
        self.assertEqual(res["comparados"], 1)                         # só o material
        self.assertIn("sem referência desonerada (SICRO)", res["cobertura"]["por_motivo"])

    def test_indexar_sicro_poe_composicao_so_no_onerado(self):
        with tempfile.TemporaryDirectory() as tmp:
            for nome, cod in (("GO 07-2026 Relatório Sintético de Composições de Custos.xlsx", "4805751"),
                              ("GO 07-2026 Relatório Sintético de Materiais.xlsx", "M0047")):
                wb = openpyxl.Workbook()
                wb.active.append(["Código", "Descrição", "Unidade", "Custo"])
                wb.active.append([cod, "x", "un", 10.0])
                wb.save(Path(tmp) / nome)
            with patch.object(T, "INDICE", Path(tmp) / "indice"):
                d = json.loads(T.indexar_sicro(tmp, "2026-07").read_text(encoding="utf-8"))
        self.assertIn("4805751", d["onerado"]["composicao"])
        self.assertNotIn("composicao", d["desonerado"])
        self.assertIn("M0047", d["desonerado"]["material"])
        self.assertFalse(d["_composicao_desonerada"])


class ItensTests(unittest.TestCase):
    def conferir(self, itens, nome="orc_Onerado.xlsx", idx=None, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, nome, itens, **kw)
            return O.conferir(arq, referencias=(lambda f, m: {**idx, "_mes": m}) if idx else None)

    def test_item_sem_codigo_e_cobertura(self):
        res = self.conferir([("1", "SINAPI REF.", "95875", "TRANSPORTE", 100, 10.0, False, "x"),
                             ("2", "COMP.", "CP 01", "SINALIZAÇÃO", 100, 10.0, False, "x"),
                             ("3", "ANP INS.", "CAP", "CAP 50/70", 100, 10.0, True, "x"),
                             ("4", "", None, "COTAÇÃO", 100, 10.0, False, "x")])
        self.assertTrue(any("item sem código de referência (cotação ou composição própria?)" in a["texto"]
                            for a in res["achados"] if a["nivel"] == "atenção"))
        cob = res["cobertura"]
        self.assertEqual(set(cob["por_motivo"]), {"composição própria", "ANP", "sem código"})
        self.assertAlmostEqual(cob["pct_sem_referencia"], (cob["total"] - 1220) / cob["total"], places=4)
        self.assertIn("Sem preço de referência para conferir", O.texto(res))

    def test_faixas_do_tcu(self):
        res = self.conferir([("1", "SINAPI REF.", "95875", "TRANSPORTE", 100, 10.0, False, "x")])
        tcu = [a["texto"] for a in res["achados"] if a["aba"] == "BDI e administração local"]
        self.assertTrue(any("BDI reduzido (diferenciado) 18,98 % acima" in t and "16,80 %" in t for t in tcu), tcu)
        self.assertFalse(any(t.startswith("BDI 22") for t in tcu), tcu)       # 22 % cabe em rodovias (19,6–24,23)
        res = self.conferir([("1.3.1", "SICRO MO.", "P9812", "ENGENHEIRO", 6, 1000.0, False, "x"),
                             ("2.1", "SINAPI REF.", "95875", "TRANSPORTE", 100, 10.0, False, "x")], bdi=0.30)
        self.assertEqual(res["tcu"]["tipo_obra"], "construção de rodovias e ferrovias")
        tcu = [a["texto"] for a in res["achados"] if a["aba"] == "BDI e administração local"]
        self.assertTrue(any(t.startswith("BDI 30,00 % acima") and "24,23 %" in t for t in tcu), tcu)

    def test_administracao_local_fora_da_faixa(self):
        wb_itens = [("1.3", "-", "-", "ADMINISTRAÇÃO", None, None, False, None)]
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, "orc_Onerado.xlsx", [("2.1", "SINAPI REF.", "95875", "TRANSPORTE", 100, 10.0, False, "x")])
            wb = openpyxl.load_workbook(arq)
            ws = wb["PAV"]
            ws["A11"], ws["D11"] = "1.3", "ADMINISTRAÇÃO LOCAL"
            ws["A12"], ws["B12"], ws["C12"], ws["D12"], ws["G12"], ws["H12"], ws["I12"], ws["J12"], ws["L12"] = \
                "1.3.1", "SICRO MO.", "P9812", "ENGENHEIRO", 6, 1000.0, 1220.0, 7320.0, "6 meses"
            wb.save(arq)
            res = O.conferir(arq)
        self.assertEqual(res["tcu"]["adm_local"], 7320.0)
        self.assertTrue(any(a["texto"].startswith("administração local") and "10,68 %" in a["texto"]
                            for a in res["achados"]), res["achados"])
        del wb_itens

    def test_administracao_local_nao_passa_para_a_aba_seguinte(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, "orc_Onerado.xlsx", [
                ("2.1", "SINAPI REF.", "95875", "TRANSPORTE", 100, 10.0, False, "x")], aba_bdi=False)
            with arq.open("rb") as f:
                wb = openpyxl.load_workbook(f)
            wb.remove(wb["RESUMO"])
            segunda = wb.copy_worksheet(wb["PAV"])
            segunda.title = "SEGUNDA"
            ws = wb["PAV"]
            ws.insert_rows(9)
            ws["A9"], ws["D9"] = "1.3", "ADMINISTRAÇÃO LOCAL"
            wb.save(arq)
            wb.close()
            res = O.conferir(arq)
        self.assertEqual(res["itens"], 2)
        self.assertEqual(res["tcu"]["adm_local"], 1220.0)

    def test_sentido_inexequibilidade_abc_e_quantidade(self):
        idx = indice({"insumo": {"10775": [1300.0, "", ""]}, "composicao": {"95875": [2.71, "", ""]}}, {})
        res = self.conferir([("1.2.1", "SINAPI INS.", "10775", "CONTAINER", 6, 872.50, True, "6 meses"),
                             ("2.1", "SINAPI REF.", "95875", "TRANSPORTE", 1573.14372, 2.80, False, "x")], idx=idx)
        erros = [a["texto"] for a in res["achados"] if a["nivel"] == "erro"]
        self.assertTrue(any("10775" in t and "32,88 % abaixo da referência" in t for t in erros), erros)
        self.assertTrue(any("95875" in t and "3,32 % acima da referência" in t for t in erros), erros)
        aten = [a["texto"] for a in res["achados"] if a["nivel"] == "atenção"]
        self.assertTrue(any("possível inexequibilidade" in t and "1.2.1" in t for t in aten), aten)
        self.assertFalse(any("possível inexequibilidade" in t and "item 2.1:" in t for t in aten), aten)
        self.assertTrue(any("quantidade 1.573,14372 com mais de 2 casas" in t for t in aten), aten)
        self.assertEqual(res["abc"][0]["item"], "1.2.1")                # 6 × 1.038,10 > 1.573 × 3,42
        self.assertTrue(all(x["erro"] for x in res["abc"]))
        self.assertIn("Curva ABC, faixa A", O.texto(res))

    def test_memoria_estimada_por_percentual(self):
        res = self.conferir([("4.1.1", "SINAPI REF.", "95875", "ESCAVAÇÃO", 10, 2.71, False,
                              "Estimado 1% do (volume de escavação da tubulação)"),
                             ("4.1.2", "SINAPI REF.", "95875", "ESCAVAÇÃO", 10, 2.71, False, "Estimado, medir")])
        aten = [a["texto"] for a in res["achados"] if a["nivel"] == "atenção"]
        self.assertTrue(any("4.1.1" in t and "quantidade estimada por percentual, sem memória" in t for t in aten), aten)
        self.assertFalse(any("4.1.2" in t and "percentual" in t for t in aten), aten)


if __name__ == "__main__":
    unittest.main()
