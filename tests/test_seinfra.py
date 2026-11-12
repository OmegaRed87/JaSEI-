"""Tabela própria da SEINFRA (obras civis): leitura das abas, índice analítico, preço e composição aberta."""
import datetime
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_seinfra
import sei_tabelas

HOJE = datetime.date(2026, 11, 11)
SERIAL = lambda d: (d - datetime.date(1899, 12, 30)).days  # noqa: E731


def _planilha(destino, deslocamento=0.0):
    """Planilha pequena com as abas e o leiaute da tabela real. deslocamento soma-se aos preços (variantes)."""
    wb = openpyxl.Workbook()
    wb.active.title = "CAPA"
    serv = wb.create_sheet("Tabela de Custos Seinfra")
    for _ in range(7):
        serv.append([])
    serv.append(["Ord.", "Código", "Descrição dos Serviços", "Un.", "Preço"])          # linha 8
    serv.append([])
    serv.append(["10-000", None, "SERVIÇOS PRELIMINARES"])                              # linha 10: grupo
    serv.append([1, "10-010", "DEMOLIÇÃO DE BANCO DE CONCRETO ARMADO", "M³", 95.51 + deslocamento])
    serv.append([2, "10-015", "DEMOLIÇÃO DE GRADIL", "M²", 1.09])
    serv.append([3, "20-005", "ALVENARIA DE BLOCO DE VIDRO", "M2", 1789.66 + deslocamento])
    serv.append([4, "40-157", "ITEM COM ERRO", "UN", "#DIV/0!"])
    serv.append([5, "36-010", "ITEM NEGATIVO", "UN", -20.54])
    serv.append([6, "ADM-1", "ADMINISTRAÇÃO LOCAL", "MÊS", 16314.93])
    ins = wb.create_sheet("Tabela de Insumos Cotados")
    for _ in range(7):
        ins.append([])
    ins.append(["Ord.", "Código", "Descrição", "Un.", "Preço"])
    ins.append([])
    ins.append(["INSUMOS"])
    ins.append([1, "A001", "BALANÇO 3 LUGARES", "UN", 1300.96])
    ins.append([2, "A004", "BLOCO DE VIDRO", "UN", 38.78])
    mapa = wb.create_sheet("Mapa de Cotação")
    mapa.append([]); mapa.append(["MAPA DE COTAÇÃO"]); mapa.append([])
    mapa.append(["IDENTIFICAÇÃO DOS FORNECEDORES", None, "Fornecedor", "Fornecedor A", "Fornecedor B", "Fornecedor C",
                 "Fornecedor D", "Fornecedor E", "Fornecedor F", "Preço Adotado - Média"])            # linha 4
    mapa.append([None, None, "Razão Social:", "F1", "F2", "F3", "F4", "F5"])
    mapa.append([None, None, "CNPJ:"])
    mapa.append([None, None, "Nome do Contato:"])
    mapa.append([None, None, "Data do Contato:", SERIAL(datetime.date(2025, 11, 20)),
                 SERIAL(datetime.date(2025, 11, 21)), SERIAL(datetime.date(2022, 5, 1)),
                 SERIAL(datetime.date(2025, 11, 22)), SERIAL(datetime.date(2025, 11, 23))])
    mapa.append([None, None, "Telefone:"])
    mapa.append(["Descrição", None, "Unidade", "Valor unit."])
    mapa.append(["A001", "BALANÇO 3 LUGARES", "UN", 938.40, 985.32, 1610.10, 1672.00, 1298.99, None, 1300.96])
    mapa.append(["IDENTIFICAÇÃO DOS FORNECEDORES", None, "Fornecedor", "Fornecedor A", "Fornecedor B", None, None, None,
                 None, "Preço Adotado - Menor Preço"])
    mapa.append([None, None, "Razão Social:", "G1", "G2"])
    d20 = SERIAL(datetime.date(2025, 11, 20))
    mapa.append([None, None, "Data do Contato:", d20, d20])
    mapa.append(["A004", "BLOCO DE VIDRO", "UN", 38.78, 40.0, None, None, None, None, 38.78])
    comp = wb.create_sheet("Composições Arquitetura")
    comp.append([])
    comp.append(["20-005", None, "ALVENARIA DE BLOCO DE VIDRO", "M2", "CONS.", "P. PARCIAL", "P. TOTAL",
                 1789.66 + deslocamento,
                 "Memorial:      Considera   bloco de vidro."])
    comp.append(["P", "A004", "BLOCO DE VIDRO TIPO CAPELA", "UN", 43.29, 38.78, 1678.79])
    comp.append(["S", 88309, "PEDREIRO COM ENCARGOS", "H", 1.7237, 32.15, 55.42])
    comp.append(["S", 1379, "CIMENTO CP II-32", "KG", 12.636, 0.74, 9.35])
    comp.append(["SUBTÍTULO SEM COEFICIENTE"])
    comp.append(["CUSTO TOTAL DO SERVIÇO", None, None, None, None, None, 1743.56])
    comp.append(["30-060", None, "CALCULADA POR MÓDULO", "UN", "CONS.", None, None, 100.0, "Memorial: x"])
    comp.append(["S", 1, "INSUMO", "UN", 2, 10, 20])
    comp.append(["CUSTO TOTAL DO SERVIÇO", None, None, None, None, None, 20])
    comp.append(["20-010", None, "COM ORIGEM ESTRANHA", "UN", "CONS.", None, None, 20.5, "Memorial: y"])
    comp.append(["S", 1, "INSUMO", "UN", 2, 10, 20])
    comp.append(["I", 5, "TACHAO", "UN", 1, 0.5, 0.5])
    comp.append(["S", 9, "COEFICIENTE COM ERRO", "UN", "#REF!", 1, 1])
    comp.append(["CUSTO TOTAL DO SERVIÇO", None, None, None, None, None, 20.5])
    comp.append(["20-020", None, "FECHA CERTO", "UN", "CONS.", None, None, 10.0, "Memorial: z"])
    comp.append(["S", 1, "INSUMO", "UN", 1, 10, 10])
    comp.append(["CUSTO TOTAL DO SERVIÇO", None, None, None, None, None, 10])
    wb.save(destino)


class LeituraDasAbas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.xlsx = Path(cls.tmp.name) / "Tabela_Seinfra_CIVIL_2025_12_SINAPI_ONE.xlsx"
        _planilha(cls.xlsx)
        cls.d, cls.alertas, cls.base = sei_seinfra._ler(cls.xlsx, "SINAPI/onerado", 2025, 12)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_servico(self):
        s = self.d["servico"]
        self.assertEqual(s["10-010"], [95.51, "DEMOLIÇÃO DE BANCO DE CONCRETO ARMADO", "M³"])
        self.assertEqual(s["ADM-1"][0], 16314.93)
        self.assertNotIn("10-000", s)

    def test_erro_e_preco_negativo_viram_alerta_nunca_valor(self):
        self.assertNotIn("40-157", self.d["servico"])
        self.assertNotIn("36-010", self.d["servico"])
        txt = "\n".join(self.alertas)
        self.assertIn("| 40-157 |", txt)
        self.assertIn("#DIV/0!", txt)
        self.assertIn("| 36-010 |", txt)
        self.assertIn("linha 14", txt)  # local do erro

    def test_insumo(self):
        self.assertEqual(self.d["insumo"]["A001"], [1300.96, "BALANÇO 3 LUGARES", "UN"])

    def test_composicao(self):
        c = self.d["composicao"]["20-005"]
        self.assertEqual(c["total"], 1789.66)
        self.assertEqual(c["itens"][0][:5], ["P", "A004", 43.29, 38.78, 1678.79])
        self.assertEqual(c["itens"][1][:2], ["S", "88309"])  # código numérico vira texto
        self.assertEqual(len(c["itens"]), 3)
        self.assertEqual(c["memorial"], "Considera bloco de vidro.")

    def test_soma_dos_parciais_diferente_do_total(self):
        txt = "\n".join(self.alertas)
        self.assertIn("| 30-060 |", txt)
        self.assertIn("20-005 |", txt)  # 1743,56 de parciais contra 1789,66 de total
        self.assertEqual(self.d["composicao"]["30-060"]["total"], 100.0)

    def test_composicao_que_fecha_nao_gera_alerta(self):
        self.assertFalse([a for a in self.alertas if "| 20-020 |" in a])

    def test_origem_desconhecida_entra_com_alerta_e_coeficiente_com_erro_fica_de_fora(self):
        itens = self.d["composicao"]["20-010"]["itens"]
        self.assertEqual([i[:2] for i in itens], [["S", "1"], ["I", "5"]])
        txt = "\n".join(a for a in self.alertas if "| 20-010 |" in a)
        self.assertIn("origem 'I' não reconhecida", txt)
        self.assertIn("coeficiente inválido (#REF!)", txt)
        self.assertNotIn("soma dos parciais", txt)

    def test_cotacao(self):
        c = self.d["cotacao"]["A001"]
        self.assertEqual(c["precos"], [938.4, 985.32, 1610.1, 1672.0, 1298.99])
        self.assertEqual(c["adotado"], 1300.96)
        self.assertEqual(c["criterio"], "média")
        self.assertEqual(c["fornecedores"], 5)
        self.assertEqual(c["datas"][2], "2022-05-01")
        c4 = self.d["cotacao"]["A004"]
        self.assertEqual(c4["criterio"], "menor preço")
        self.assertEqual(c4["fornecedores"], 2)

    def test_alertas_de_cotacao(self):
        txt = "\n".join(self.alertas)
        self.assertIn("| A004 |", txt)  # só 2 preços
        self.assertIn("| A001 |", txt)  # cotação de 2022, mais de 180 dias antes da edição


class EdicoesEIndice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = Path(self.tmp.name)
        self.unidade, self.analitico = r / "unidade", r / "analitico"
        civil = self.unidade / "9- SEINFRA" / "SEINFRA_CIVIL"
        for ed, base, reg, desl in [("2024_07", "SINAPI", "ONE", -5), ("2024_07", "GOINFRA", "ONE", -9),
                                    ("2025_12", "SINAPI", "ONE", 0),
                                    ("2025_12", "GOINFRA", "ONE", -50), ("2025_12", "SINAPI", "DES", -2),
                                    ("2027_01", "SINAPI", "ONE", 999)]:
            pasta = civil / f"SEINFRA_{ed}" / f"SEINFRA_{base}_{ed}_{reg}"
            pasta.mkdir(parents=True)
            nome = base.capitalize() if ed == "2024_07" else base   # o nome real de 2024-07 é "Goinfra"
            _planilha(pasta / f"Tabela_Seinfra_CIVIL_{ed}_{nome}_{reg}.xlsx", desl)
        (civil / "SEINFRA_2025_12" / "SEINFRA_SINAPI_2025_12_ONE" /
         "Tabela_Seinfra_CIVIL_2025_12_SINAPI_ONE - Serviços Arquitetura.xlsx").write_bytes(b"x")
        (civil / "SEINFRA_2025_12" / "SEINFRA_SINAPI_2025_12_ONE" / "~$Tabela_Seinfra_CIVIL_2025_12_SINAPI_ONE.xlsx"
         ).write_bytes(b"x")
        self.patches = [mock.patch.object(sei_tabelas, "PASTA_UNIDADE", self.unidade),
                        mock.patch.object(sei_tabelas, "ANALITICO", self.analitico)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_edicoes_nao_inclui_mes_futuro_nem_copias(self):
        self.assertEqual(sei_seinfra.edicoes(HOJE), ["2024-07", "2025-12"])
        self.assertEqual(sei_seinfra.edicoes(datetime.date(2027, 1, 5)), ["2024-07", "2025-12", "2027-01"])

    def test_sem_pasta(self):
        with mock.patch.object(sei_tabelas, "PASTA_UNIDADE", Path(self.tmp.name) / "nao-existe"):
            self.assertEqual(sei_seinfra.edicoes(HOJE), [])
            self.assertIsNone(sei_seinfra.garantir("2026-11", HOJE))
            self.assertEqual(sei_seinfra.preco("10-010", "2026-11", "onerado", hoje=HOJE), [])

    def test_garantir_escolhe_edicao_mais_nova_ate_o_mes(self):
        ind = sei_seinfra.garantir("2026-11", HOJE)
        self.assertEqual(ind["_edicao"], "2025-12")
        self.assertTrue((self.analitico / "SEINFRA_2025-12.json").exists())
        self.assertEqual(sorted(k for k in ind if "/" in k), ["GOINFRA/onerado", "SINAPI/desonerado", "SINAPI/onerado"])
        self.assertEqual(sei_seinfra.garantir("2025-01", HOJE)["_edicao"], "2024-07")
        self.assertIn("GOINFRA/onerado", sei_seinfra.garantir("2025-01", HOJE))   # arquivo "..._Goinfra_ONE.xlsx"
        self.assertEqual(sei_seinfra.garantir("2027-06", HOJE)["_edicao"], "2025-12")   # 2027-01 é rascunho futuro
        self.assertIsNone(sei_seinfra.garantir("2024-01", HOJE))   # antes da primeira edição
        self.assertTrue(ind["_alertas"])

    def test_preco(self):
        p = sei_seinfra.preco("10-010", "2026-11", "onerado", "SINAPI", hoje=HOJE)
        self.assertEqual(p, (95.51, "SINAPI/onerado", "2025-12"))
        # sem base: sempre lista, uma tupla por base que tem o código
        duas = sei_seinfra.preco("10-010", "2026-11", "onerado", hoje=HOJE)
        self.assertEqual(sorted(x[0] for x in duas), [45.51, 95.51])
        iguais = sei_seinfra.preco("10-015", "2026-11", "onerado", hoje=HOJE)
        self.assertEqual(iguais, [(1.09, "SINAPI/onerado", "2025-12"), (1.09, "GOINFRA/onerado", "2025-12")])
        self.assertEqual(sei_seinfra.preco("A001", "2026-11", "onerado", "SINAPI", hoje=HOJE)[0], 1300.96)
        self.assertEqual(sei_seinfra.preco("99-999", "2026-11", "onerado", hoje=HOJE), [])
        self.assertIsNone(sei_seinfra.preco("99-999", "2026-11", "onerado", "SINAPI", hoje=HOJE))
        self.assertEqual(sei_seinfra.preco("40-157", "2026-11", "onerado", hoje=HOJE), [])   # tinha erro

    def test_arquivo_ilegivel_vira_alerta_sem_derrubar_as_outras_variantes(self):
        ruim = next((self.unidade / "9- SEINFRA" / "SEINFRA_CIVIL" / "SEINFRA_2025_12").glob("*GOINFRA*/*.xlsx"))
        ruim.write_bytes(b"PK\x03\x04truncado")
        ind = sei_seinfra.garantir("2026-11", HOJE)
        self.assertIn("SINAPI/onerado", ind)
        self.assertNotIn("GOINFRA/onerado", ind)
        self.assertTrue(any("GOINFRA/onerado" in a and "não pôde ser lido" in a for a in ind["_alertas"]))
        self.assertFalse((self.analitico / "SEINFRA_2025-12.json").exists())   # índice incompleto não é gravado
        self.assertEqual(sei_seinfra.preco("10-010", "2026-11", "onerado", hoje=HOJE)[0][1], "SINAPI/onerado")

    def test_abrir_exige_base(self):
        with self.assertRaises(ValueError):
            sei_seinfra.abrir("20-005", "2026-11", "onerado", None, hoje=HOJE)

    def test_abrir_mesmo_formato_do_sei_composicoes(self):
        c = sei_seinfra.abrir("20-005", "2026-11", "onerado", "SINAPI", hoje=HOJE)
        self.assertEqual({"codigo", "descricao", "unidade", "itens", "total", "oficial", "alertas"} - set(c), set())
        self.assertEqual(c["codigo"], "20-005")
        self.assertEqual(c["unidade"], "M2")
        self.assertEqual(c["oficial"], 1789.66)
        self.assertEqual(c["total"], 1789.66)
        i = c["itens"][0]
        self.assertEqual((i["tipo"], i["codigo"], i["coeficiente"], i["preco"], i["parcial"]),
                         ("I", "A004", 43.29, 38.78, 1678.79))
        self.assertEqual(i["descricao"], "BLOCO DE VIDRO TIPO CAPELA")
        self.assertTrue(c["memorial"])
        self.assertTrue(any("soma" in a for a in c["alertas"]))
        self.assertEqual(sei_seinfra.abrir("20-020", "2026-11", "onerado", "SINAPI", hoje=HOJE)["alertas"], [])
        self.assertIsNone(sei_seinfra.abrir("99-999", "2026-11", "onerado", "SINAPI", hoje=HOJE))


@unittest.skipUnless(sei_tabelas.PASTA_UNIDADE.joinpath("9- SEINFRA").exists(), "pasta da unidade ausente")
class ConferenciaReal(unittest.TestCase):
    """Leva alguns minutos na primeira vez (lê o arquivo de 42 MB); depois usa o índice gravado."""

    def test_valores_conferidos(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sei_tabelas, "ANALITICO", Path(t)):
            r = sei_seinfra.preco("10-010", "2025-12", "onerado", "SINAPI", hoje=HOJE)
            self.assertEqual(r[0], 95.51)
            self.assertEqual(sei_seinfra.preco("10-015", "2025-12", "onerado", "SINAPI", hoje=HOJE)[0], 1.09)
            self.assertEqual(sei_seinfra.preco("A001", "2025-12", "onerado", "SINAPI", hoje=HOJE)[0], 1300.96)
            c = sei_seinfra.abrir("20-005", "2025-12", "onerado", "SINAPI", hoje=HOJE)
            self.assertEqual(c["total"], 1789.66)
            self.assertIn(["A004", 43.29, 38.78], [[i["codigo"], i["coeficiente"], i["preco"]] for i in c["itens"]])


@unittest.skipUnless(sei_tabelas.PASTA_UNIDADE.joinpath("9- SEINFRA/SEINFRA_CIVIL/SEINFRA_2024_07").exists(),
                     "edição 2024-07 ausente")
class ConferenciaReal2024(unittest.TestCase):
    def test_as_quatro_variantes_aparecem(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sei_tabelas, "ANALITICO", Path(t)):
            ind = sei_seinfra.garantir("2025-06", HOJE)
            self.assertEqual(ind["_edicao"], "2024-07")
            self.assertEqual(sorted(k for k in ind if "/" in k), ["GOINFRA/desonerado", "GOINFRA/onerado",
                                                                    "SINAPI/desonerado", "SINAPI/onerado"])
            for k in (k for k in ind if "/" in k):
                print(k, {c: len(x) for c, x in ind[k].items()})
            self.assertEqual(len(sei_seinfra.preco("10-010", "2025-06", "onerado", hoje=HOJE)), 2)


if __name__ == "__main__":
    unittest.main()
