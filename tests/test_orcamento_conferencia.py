"""Conferência de planilha orçamentária (sei_orcamento) numa planilha mínima no padrão GERCON."""
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl

import sei_orcamento as O


def planilha(pasta, total_resumo="=SUM(E10)", alteracoes=None):
    """Planilha mínima com fórmulas e os respectivos resultados gravados no XLSX."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PAV I"
    ws["C2"] = "SERVIÇO: PAVIMENTAÇÃO"
    ws["J3"], ws["K3"] = "BDI =", 0.22
    ws["J4"], ws["K4"] = "BDI REDUZIDO =", 0.1898
    ws["C5"] = "DATABASE: SICRO - JULHO/2026 / SINAPI - AGOSTO/2026"
    for c, v in zip("ABCDEFGHL", ["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS", "UN", "DT (km)", "QUANT.",
                                  "PREÇO R$", "MEMÓRIA DE CÁLCULO"]):
        ws[f"{c}7"] = v
    for c, v in zip("HIJK", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"]):
        ws[f"{c}8"] = v
    # 2.1.1 certo; 2.1.2 com unitário c/ BDI digitado errado; 2.1.3 sem memória
    linhas = [("2.1.1", "COMP.", "CP 01", "TRANSPORTE", "M3XKM", 10, 2.71, "=ROUND((1+$K$3)*H9,2)", "vol × dist"),
              ("2.1.2", "COMP.", "CP 02", "ESCAVAÇÃO", "M3", 5, 8.27, 9.00, "projeto"),
              ("2.1.3", "COMP.", "CP 03", "DEMOLIÇÃO", "M3", 2, 45.58, "=ROUND((1+$K$3)*H11,2)", None)]
    for i, l in enumerate(linhas, start=9):
        for c, v in zip("ABCDEGHIL", l):
            ws[f"{c}{i}"] = v
        ws[f"J{i}"] = f"=ROUND(G{i}*I{i},2)"
    ws["K12"] = "=SUM(J9:J11)"
    r = wb.create_sheet("RESUMO")
    r["B10"], r["E10"] = "TERRAPLANAGEM E PAVIMENTAÇÃO", "='PAV I'!K12"
    r["B20"], r["E20"] = "TOTAL GERAL COM BDI", total_resumo
    valores = {
        "xl/worksheets/sheet1.xml": {"I9": 3.31, "J9": 33.10, "J10": 45, "I11": 55.61, "J11": 111.22, "K12": 189.32},
        "xl/worksheets/sheet2.xml": {"E10": 189.32, "E20": 189.32},
    }
    for celula, valor in (alteracoes or {}).items():
        ws[celula] = valor
    origem = BytesIO()
    wb.save(origem)
    destino = Path(pasta) / "orc.xlsx"
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(origem) as fonte, ZipFile(destino, "w") as saida:
        for entrada in fonte.infolist():
            dados = fonte.read(entrada)
            if entrada.filename in valores:
                xml = ET.fromstring(dados)
                for celula in xml.iter(ns + "c"):
                    if celula.find(ns + "f") is not None:
                        celula.find(ns + "v").text = str(valores[entrada.filename][celula.attrib["r"]])
                dados = ET.tostring(xml)
            saida.writestr(entrada, dados)
    return destino


class ConferenciaTests(unittest.TestCase):
    def test_acha_bdi_errado_e_item_sem_memoria(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp)
            res = O.conferir(arq)
            textos = [a["texto"] for a in res["achados"]]
            self.assertEqual(res["itens"], 3)
            self.assertTrue(any("2.1.2" in t and "BDI" in t for t in textos), textos)
            self.assertTrue(any("2.1.3" in t and "memória" in t for t in textos), textos)
            self.assertFalse(any("2.1.1" in t for t in textos), textos)
            self.assertFalse(any("total" in t for t in textos), textos)

    def test_unidade_verba_e_indicacao_na_descricao(self):
        for unidade, descricao in (("VB", "Escavação (verba)"), ("VERBA", "Escavação — verba"),
                                   ("Vb", "Escavação unidade:verba"), ("vb.", "Escavação VB.")):
            with self.subTest(unidade=unidade), tempfile.TemporaryDirectory() as tmp:
                arq = planilha(tmp, alteracoes={"E9": unidade, "D10": descricao,
                                               "D11": "Demolição com verba municipal"})
                res = O.conferir(arq)
                achados = [a for a in res["achados"] if "unidade verba" in a["texto"]]
                self.assertEqual([a["celula"] for a in achados], ["E9", "D10"])
                self.assertTrue(all(a["nivel"] == "atenção" and "art. 19, §§ 1º e 2º" in a["texto"]
                                    for a in achados))

    def test_sinapi_acima_da_referencia_cita_mediana(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, alteracoes={"B9": "SINAPI", "B10": "SINAPI"})
            indice = {"onerado": {"composicao": {"CP 01": [2, "", ""], "CP 02": [9, "", ""]}}}
            res = O.conferir(arq, referencias=lambda fonte, mes: {**indice, "_mes": mes})
            textos = [a["texto"] for a in res["achados"]]
            self.assertTrue(any("acima da referência" in t and "art. 23, § 1º" in t for t in textos))
            self.assertTrue(any("abaixo da referência" in t and "art. 23" not in t for t in textos))

    def test_resumo_diferente_da_soma_vira_erro(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, total_resumo=200.0)
            res = O.conferir(arq)
            self.assertTrue(any(a["aba"] == "RESUMO" and a["nivel"] == "erro" for a in res["achados"]))

    def test_fonte_e_mes_das_pastas_da_biblioteca(self):
        self.assertEqual(O.fonte_e_mes("../40_Tabelas Atuais/6-SINAPI/SINAPI_2026_08/SINAPI_2026_08_ONE/x.xlsx"),
                         ("SINAPI", "2026-08"))
        self.assertEqual(O.fonte_e_mes("../2-DNIT/DNIT_OBRA/DNIT_OBRA_2026_07/GO 07-2026 Relatório.xlsx"),
                         ("SICRO", "2026-07"))
        self.assertEqual(O.mes_declarado("SICRO - JULHO/2026"), "2026-07")

    def test_preco_diferente_da_tabela_oficial_do_mes_declarado(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp)
            idx = {"onerado": {"composicao": {"CP 01": [2.71, "", ""], "CP 02": [9.99, "", ""]}}}
            pedidos = []

            def referencias(fonte, mes):
                pedidos.append((fonte, mes))
                return {**idx, "_mes": mes}
            # "COMP." não é tabela oficial: nada comparado; com "SINAPI REF." compara
            res = O.conferir(arq, referencias=referencias, ultimas={"SINAPI": "2026-09"})
            self.assertEqual(res["comparados"], 0)
            self.assertIn(("SINAPI", "2026-08"), pedidos)
            self.assertTrue(any("2026-09 já publicado" in a["texto"] for a in res["achados"]))
            self.assertEqual(O.oficial_do_item({"SINAPI": {**idx, "_mes": "2026-08"}}, "SINAPI REF.", "CP 02",
                                               "onerado")[0][0], 9.99)
            self.assertIsNone(O.oficial_do_item({"SINAPI": idx}, "SINAPI REF.", "CP 02", "desonerado"))

    def test_simulacao_da_revisao_reprecifica_so_itens_oficiais(self):
        res = {"regime": "onerado", "lista": [
            {"aba": "PAV I", "item": "1", "tabela": "SINAPI REF.", "codigo": "95875", "descricao": "", "un": "M3XKM",
             "dt": 10, "quant": 2, "unit": 2.71, "fator": 1.22, "parcial": 66.20},
            {"aba": "PAV I", "item": "2", "tabela": "COMP.", "codigo": "CP 01", "descricao": "", "un": "M",
             "dt": None, "quant": 5, "unit": 1.18, "fator": 1.22, "parcial": 7.20}]}
        novos = {"SINAPI": {"onerado": {"composicao": {"95875": [2.75, "", ""]}}, "_mes": "2026-09"}}
        r = O.simular_revisao(res, novos)
        self.assertEqual((r["atualizados"], r["mantidos"]), (1, 1))
        self.assertEqual(r["itens"][0]["parcial_novo"], O.r2(20 * O.r2(2.75 * 1.22)))   # 3,355 → 3,36 (ROUND do Excel; round() do Python dava 3,35)
        self.assertEqual(r["itens"][1]["parcial_novo"], 7.20)

    def test_arredonda_como_o_excel(self):
        # 9286,46 × 0,75 = 6964,845 no Excel (→ 6964,85); no binário é 6964,844999…: dava erro falso de 1 centavo
        self.assertEqual(O.r2(9286.46 * 0.75), 6964.85)
        self.assertEqual(O.r2(2.75 * 1.22), 3.36)
        self.assertEqual(O.r2(-1.005), -1.01)

    def test_numero_em_texto_com_virgula(self):
        self.assertEqual(O.num("0,84"), 0.84)
        self.assertIsNone(O.num("CP 01"))


if __name__ == "__main__":
    unittest.main()
