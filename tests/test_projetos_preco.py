"""sei_projetos_preco: leitura das fontes (planilhas sintéticas), índice, busca e pesquisa de preços."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_projetos_preco as P
import sei_tabelas as T

REAL = T.PASTA_UNIDADE


def salvar(wb, pasta, nome):
    arq = Path(pasta) / nome
    arq.parent.mkdir(parents=True, exist_ok=True)
    wb.save(arq)
    return arq


def sudecap(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "2026.07 - TABELA PV"
    ws["C3"] = "Onerada  SEM BDI"
    ws.append([])
    ws.append([])
    ws.append(["CÓDIGO", "ORIGEM", "DESCRICAO", "UND", "VALOR", "PREÇO DE VENDA", "FATOR MULTIPLICADOR"])
    ws.append(["62.03", "SUDECAP", "PROJETOS RODOVIARIOS"])
    ws.append(["62.03.01", "SUDECAP", "PROJETO GEOMETRICO EXCLUSIVE PAPEL VEGETAL", "KM", 8274.09, 10548.61, 0.27])
    ws.append(["62.05.14", "SUDECAP", "EQUIPE TOPOGRÁFICA P/ APOIO A PROJETOS", "DIA", 1453.01, None, None])
    ws.append(["62.99.01", "SUDECAP", "ITEM COM ERRO", "UN", "#REF!", "#REF!", None])
    return salvar(wb, pasta, "sud.xlsx")


def dermg(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Relatório"
    for _ in range(38):
        ws.append([])
    ws.append(["CÓDIGO", None, "DESCRIÇÃO DO SERVIÇO", None, None, None, "UNIDADE", "CUSTO UNITÁRIO"])
    ws.append(["ED-50701", None, "CAPINA MANUAL", None, None, None, "m2", 1.66])
    ws.append(["CO-27369", None, "LEVANTAMENTO PLANIALTIMÉTRICO E CADASTRAL - TERRENO MAIOR QUE 50.001 M2", None, None,
               None, "m2", 0.38])
    ws.append(["CO-99999", None, "ITEM ZERADO", None, None, None, "m2", 0])
    return salvar(wb, pasta, "der.xlsx")


def unidade_r0(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "CIVIL"
    ws.append(["PESQUISA"])
    ws.append([])
    ws.append([])
    ws.append(["GRUPO", "ESPECIALIDADE", "ITEM", "SERVIÇOS", "UNID", "QUANT", "VALORES R$"])
    ws.append([None, None, None, None, None, None, "MÉDIA", "CEHOP 2024", "DER ES 2024", "TOTAL R$", "OBSERVAÇÕES"])
    ws.append(["GRUPO 1", "Arquitetura", None, "Projeto executivo de Arquitetura de Escola/CMEIs", "m²", None,
               25.3, 23, 27.6, 0])
    ws.append([None, None, None, "Item sem número", "m²", None, "#DIV/0!"])
    ws.append([None, None, None, "Item em branco", "m²", None, None])
    c = wb.create_sheet("COMPOSIÇÃO")
    c.append(["***COMPOSIÇÕES***"])
    c.append(["REF", "CP 01", "PROJETO EXECUTIVO DE ARQUITETURA - PRÉDIOS PÚBLICOS", "M2", "P.UNIT.", "BDI",
              "PREÇO UNIT. C/BDI", "INCIDÊNCIA", None, "TOTAL", 28.5])
    c.append(["G", 20204, "ENGENHEIRO", "h", 100, 0.425, 142.5, 0.2, 1, 28.5])
    return salvar(wb, pasta, "r0.xlsx")


def unidade_r1(pasta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Planilha"
    ws.append(["PROJETO DE INFRAESTRUTURA"])
    ws.append(["Item", "Tabela", "Código", "DESCRIÇÃO", "UNID.", "QNT.", "Preço (R$)", "Preço Total"])
    ws.append([None, None, None, None, None, None, 2024])
    ws.append([147, "Orse – mai/24", 12264, "TERRAPLENAGEM E GEOMÉTRICO DE VIAS, ÁREAS DE 1.777,79 ATÉ 14.000M²", "m²",
               0, 0.9, 0])
    ws.append([None, None, None, "DRENAGEM PLUVIAL - ÁREAS DE 2.666,68 ATÉ 10.000M²"])
    ws.append([157, "Orse – mai/24", 12272, None, "m²", 0, 0.6, 0])
    ws.append([158, "Orse – mai/24", 12273, "SEM PREÇO", "m²", 0, 0, 0])
    return salvar(wb, pasta, "r1.xlsx")


class Leitura(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def test_sudecap(self):
        self.arq_sud = sudecap(self.tmp)
        itens, alertas = P.ler_sudecap(self.arq_sud)
        por = {i["codigo"]: i for i in itens}
        g = por["62.03.01"]
        self.assertEqual((g["unidade"], g["preco"], g["sem_bdi"], g["com_bdi"]), ("KM", 10548.61, 8274.09, True))
        self.assertEqual(g["data_base"], "2026-07")
        self.assertIn("Belo Horizonte", g["observacao"])
        t = por["62.05.14"]  # sem preço de venda: só o custo, sem BDI
        self.assertEqual((t["preco"], t["com_bdi"]), (1453.01, False))
        self.assertNotIn("62.99.01", por)
        self.assertNotIn("62.03", por)
        self.assertTrue(any("#REF!" in a and "62.99.01" in a for a in alertas))
        # custo zero, negativo ou texto: alerta com o local, não some em silêncio
        wb = openpyxl.load_workbook(self.arq_sud)
        ws = wb.active
        ws.append(["62.99.02", "SUDECAP", "CUSTO ZERO", "UN", 0, None, None])
        ws.append(["62.99.03", "SUDECAP", "CUSTO NEGATIVO", "UN", -5, None, None])
        ws.append(["62.99.04", "SUDECAP", "CUSTO TEXTO", "UN", "a", None, None])
        wb.save(self.arq_sud)
        _, al = P.ler_sudecap(self.arq_sud)
        for cod in ("62.99.02", "62.99.03", "62.99.04"):
            self.assertTrue(any(cod in a and "linha" in a for a in al), cod)

    def test_dermg_so_consultoria(self):
        itens, alertas = P.ler_dermg(dermg(self.tmp))
        self.assertEqual([i["codigo"] for i in itens], ["CO-27369"])
        self.assertEqual((itens[0]["preco"], itens[0]["com_bdi"], itens[0]["unidade"]), (0.38, False, "m2"))
        self.assertTrue(any("CO-99999" in a for a in alertas))
        wb = openpyxl.load_workbook(Path(self.tmp) / "der.xlsx")
        wb.active.append(["CO-88888", None, "CUSTO TEXTO", None, None, None, "m2", "a"])
        wb.save(Path(self.tmp) / "der.xlsx")
        _, al = P.ler_dermg(Path(self.tmp) / "der.xlsx")
        self.assertTrue(any("CO-88888" in a and "linha" in a for a in al))

    def test_unidade_r0(self):
        itens, alertas = P.ler_unidade_r0(unidade_r0(self.tmp))
        civil = [i for i in itens if i["fonte"] == "UNIDADE_R0_CIVIL"]
        self.assertEqual(len(civil), 1)
        self.assertEqual((civil[0]["preco"], civil[0]["com_bdi"], civil[0]["rascunho"]), (25.3, None, True))
        self.assertIn("CEHOP 2024 23", civil[0]["observacao"])
        comp = [i for i in itens if i["fonte"] == "UNIDADE_R0_COMPOSICAO"]
        self.assertEqual(len(comp), 1)
        self.assertEqual((comp[0]["preco"], comp[0]["com_bdi"], comp[0]["sem_bdi"]), (28.5, True, 20.0))
        self.assertTrue(any("#DIV/0!" in a for a in alertas))

    def test_unidade_r1(self):
        itens, alertas = P.ler_unidade_r1(unidade_r1(self.tmp))
        por = {i["codigo"]: i for i in itens}
        self.assertEqual(set(por), {"12264", "12272"})
        self.assertEqual(por["12264"]["preco"], 0.9)
        self.assertIn("ATÉ 10.000M²", por["12272"]["descricao"])  # descrição quebrada em duas linhas
        self.assertIn("Orse", por["12264"]["observacao"])
        self.assertTrue(por["12264"]["rascunho"])
        self.assertTrue(any("sem preço" in a for a in alertas))


class Indice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pasta = Path(self.tmp) / "unidade"
        sud, der = sudecap(self.pasta / "7-DIVERSAS/SUDECAP/2026-07"), dermg(self.pasta / "7-DIVERSAS/DERMG")
        self.sud, self.der = sud, der
        self.patches = [mock.patch.object(T, "PASTA_UNIDADE", self.pasta),
                        mock.patch.object(T, "ANALITICO", Path(self.tmp) / "analitico"),
                        mock.patch.object(T, "INDICE", Path(self.tmp) / "indice"),
                        mock.patch.object(P, "_xlsx_de", lambda caminho, pasta: self.sud),
                        mock.patch.object(P, "_arq", lambda fonte: {"SUDECAP_CONSULTORIA": self.sud,
                                                                      "DERMG": self.der}.get(fonte))]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        T.INDICE.mkdir(parents=True)
        (T.INDICE / "GOINFRA_PROJETOS_2026-08.json").write_text(
            '{"onerado": {"servico": {"45831": [61441.38, "PROJETO DE ENGENHARIA - RELEVO PLANO", "Km"]}},'
            ' "_bdi": {"onerado": 0.4499}}', encoding="utf-8")

    def test_indexar_e_buscar(self):
        dados = P.indexar()
        self.assertTrue((T.ANALITICO / "PROJETOS.json").exists())
        fontes = {i["fonte"] for i in dados["itens"]}
        self.assertEqual(fontes, {"GOINFRA_PROJETOS", "SUDECAP_CONSULTORIA", "DERMG"})
        # fontes ausentes: avisadas, sem derrubar
        self.assertTrue(any("UNIDADE_R0" in a for a in dados["avisos"]))
        g = [i for i in dados["itens"] if i["fonte"] == "GOINFRA_PROJETOS"][0]
        self.assertTrue(g["com_bdi"])
        self.assertAlmostEqual(g["sem_bdi"], 42377.0, delta=1)
        r = P.buscar("projeto geometrico")
        self.assertEqual([i["codigo"] for i in r], ["62.03.01"])
        self.assertEqual([i["codigo"] for i in P.buscar("planialtimetrico", "m²")], ["CO-27369"])
        self.assertEqual(P.buscar("planialtimetrico", "km"), [])
        self.assertEqual(P.buscar("projeto", None)[0]["fonte"], "GOINFRA_PROJETOS")  # ordem das fontes

    def test_valor_ambiguo_preco_ou_custo(self):
        P.indexar()
        for valor in (10548.61, 8274.09):  # tanto o preço de venda quanto o custo casam com o índice
            r = P.pesquisa([{"servico": "G", "unidade": "km", "quantidade": 1,
                             "precos": {"SUDECAP_CONSULTORIA": ("62.03.01", valor)}}])
            self.assertEqual(r["linhas"][0]["precos"][0]["sem_bdi"], 8274.09, valor)
        r = P.pesquisa([{"servico": "G", "unidade": "km", "quantidade": 1,
                         "precos": {"SUDECAP_CONSULTORIA": ("62.03.01", 9999.0)}}])
        self.assertEqual(r["linhas"][0]["n"], 0)
        self.assertTrue(any("não confere" in a for a in r["alertas"]))

    def test_unidade_diferente_fica_fora(self):
        P.indexar()
        r = P.pesquisa([{"servico": "G", "unidade": "m²", "quantidade": 1,
                         "precos": {"SUDECAP_CONSULTORIA": ("62.03.01", 10548.61), "DERMG": ("CO-27369", 0.38)}}])
        l = r["linhas"][0]
        self.assertEqual(l["n"], 1)
        self.assertTrue(any("unidade" in a and "62.03.01" in a for a in r["alertas"]))

    def test_sem_indice(self):
        self.assertEqual(P.buscar("projeto"), [])

    def test_pesquisa_com_indice(self):
        P.indexar()
        r = P.pesquisa([{"servico": "Levantamento", "unidade": "m2", "quantidade": 1000,
                         "precos": {"DERMG": ("CO-27369", 0.38)}}])
        l = r["linhas"][0]
        self.assertEqual(l["adotado"], 0.38)
        self.assertIn("Minas Gerais", " ".join(l["sinais"]))

    def test_pesquisa_converte_bdi(self):
        P.indexar()
        r = P.pesquisa([{"servico": "Geométrico", "unidade": "km", "quantidade": 2,
                         "precos": {"SUDECAP_CONSULTORIA": ("62.03.01", 10548.61),
                                    "GOINFRA_PROJETOS": ("45831", 61441.38)}}])
        l = r["linhas"][0]
        self.assertEqual(sorted(round(p["sem_bdi"]) for p in l["precos"]), [8274, 42376])


class Pesquisa(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.m = mock.patch.object(P, "carregar", return_value={"itens": []})
        self.m.start()
        self.addCleanup(self.m.stop)

    def linha(self, precos, q=10):
        return P.pesquisa([{"servico": "S", "unidade": "m²", "quantidade": q, "precos": precos}])

    def test_tres_ou_mais_usa_media(self):
        r = self.linha({"A": ("1", 10.0, 10.0), "B": ("2", 11.0, 11.0), "C": ("3", 15.0, 15.0)})
        l = r["linhas"][0]
        self.assertEqual((l["media"], l["mediana"], l["menor"], l["adotado"], l["criterio"]),
                         (12.0, 11.0, 10.0, 12.0, "média"))
        self.assertEqual(r["total"], 120.0)
        self.assertTrue(any("excessivamente elevado" in a for a in r["alertas"]))

    def test_cv_de_25_usa_media(self):
        l = self.linha({"A": ("1", 75, 75), "B": ("2", 100, 100), "C": ("3", 125, 125)})["linhas"][0]
        self.assertEqual((l["desvio_padrao"], l["cv"], l["criterio"]), (25, 25, "média"))

    def test_indicios_sem_exclusao_e_limites_estritos(self):
        for valor, esperado in ((130, None), (130.01, "excessivamente elevado"),
                                (75, None), (74.99, "inexequível")):
            with self.subTest(valor=valor):
                r = self.linha({"A": ("1", valor, valor), "B": ("2", 100, 100), "C": ("3", 100, 100)})
                l = r["linhas"][0]
                p = l["precos"][0]
                self.assertEqual(l["n"], 3)
                self.assertTrue(p["na_media"])
                self.assertEqual(p["media_demais"], 100)
                self.assertAlmostEqual(p["afastamento"], valor - 100)
                if esperado:
                    self.assertIn(esperado, p["indicio"])
                    self.assertIn(p["indicio"], " ".join(l["sinais"]))
                    self.assertTrue(any(esperado in a and "vedada a exclusão só pelo percentual" in a
                                        for a in r["alertas"]))
                else:
                    self.assertIsNone(p["indicio"])
                    self.assertFalse(any("art. 21, II" in a for a in r["alertas"]))

    def test_preco_unico_sem_cv(self):
        r = self.linha({"A": ("1", 10, 10)})
        l = r["linhas"][0]
        self.assertEqual(l["adotado"], 10)
        self.assertIsNone(l["cv"])
        self.assertIsNone(l["desvio_padrao"])
        self.assertIsNone(l["precos"][0]["afastamento"])
        self.assertIn("art. 22, § 2º", " ".join(r["alertas"]))

    def test_menos_de_tres_alerta(self):
        r = self.linha({"A": ("1", 2.0, 2.0), "B": ("2", 4.0, 4.0)})
        self.assertTrue(any("menos de três referências" in a for a in r["alertas"]))
        self.assertEqual(r["linhas"][0]["adotado"], 2.0)
        self.assertEqual(r["linhas"][0]["criterio"], "menor preço")

    def test_sem_bdi_conhecido_fica_fora_da_media(self):
        r = self.linha({"A": ("1", 2.0, 2.0), "B": ("2", 4.0, 4.0), "C": ("3", 6.0, 6.0),
                        "UNIDADE_R0_CIVIL": ("x", 99.0)})
        l = r["linhas"][0]
        self.assertEqual(l["media"], 4.0)
        self.assertTrue(any("sem informação de BDI" in a for a in r["alertas"]))
        self.assertTrue(any("rascunho" in s for s in l["sinais"]))

    def test_preco_invalido_e_sem_preco(self):
        r = self.linha({"A": ("1", -3.0, -3.0)})
        self.assertIsNone(r["linhas"][0]["adotado"])
        self.assertEqual(r["total"], 0.0)
        self.assertTrue(any("sem preço" in a for a in r["alertas"]))

    def test_sem_bdi_informado_invalido(self):
        for ruim in (0.0, -2.0, "abc", float("nan"), True):
            r = self.linha({"A": ("1", 2.0, 2.0), "B": ("2", 4.0, 4.0), "C": ("3", 6.0, ruim)})
            self.assertEqual(r["linhas"][0]["n"], 2, ruim)
            self.assertTrue(any("sem_bdi" in a or "BDI" in a for a in r["alertas"]), ruim)

    def test_valor_booleano_ou_nan(self):
        for ruim in (True, float("nan"), float("inf")):
            r = self.linha({"A": ("1", ruim, 2.0)})
            self.assertEqual(r["linhas"][0]["n"], 0, ruim)
            self.assertTrue(any("inválido" in a for a in r["alertas"]), ruim)

    def test_dispersao_heterogenea_usa_mediana(self):
        # 2, 2, 20: coeficiente de variação bem acima de 25 % -> mediana (IN 004/2026-SEMAD, art. 22, II)
        r = self.linha({"A": ("1", 2.0, 2.0), "B": ("2", 2.0, 2.0), "C": ("3", 20.0, 20.0)})
        l = r["linhas"][0]
        self.assertEqual((l["adotado"], l["criterio"]), (2.0, "mediana"))
        self.assertTrue(any("heterogêneos" in a and "art. 22" in a for a in r["alertas"]))

    def test_dispersao_homogenea_usa_media(self):
        r = self.linha({"A": ("1", 10.0, 10.0), "B": ("2", 11.0, 11.0), "C": ("3", 12.0, 12.0)})
        self.assertEqual(r["linhas"][0]["criterio"], "média")

    def test_planilha_e_texto(self):
        r = self.linha({"A": ("1", 2.0, 2.0), "SUDECAP_CONSULTORIA": ("2", 4.0, 4.0), "C": ("3", 6.0, 6.0)})
        arq = P.planilha(r, Path(self.tmp) / "p.xlsx")
        wb = openpyxl.load_workbook(arq, data_only=True)
        self.addCleanup(wb.close)
        self.assertEqual(wb.sheetnames, ["FORMACAO", "EXCLUSAO", "ALERTAS"])
        ws = wb["FORMACAO"]
        self.assertEqual(ws["A1"].value, "PLANILHA DE FORMAÇÃO DE PREÇO REFERENCIAL")
        ex = list(wb["EXCLUSAO"].values)
        self.assertAlmostEqual(ex[3][8], -60)
        self.assertIn("inexequível", ex[3][9])
        self.assertEqual(ex[4][9], "sem indício")
        valores = [[c.value for c in row] for row in ws.iter_rows()]
        achatado = " ".join(str(v) for row in valores for v in row if v is not None)
        for esperado in ("SUDECAP Consultoria", "ADOTADO", "mediana", "Belo Horizonte", "IN 004/2026-SEMAD"):
            self.assertIn(esperado, achatado)
        self.assertNotIn("CGM 01/2018", achatado)
        cab = next(row for row in valores if row and row[0] == "ITEM")
        total = next(row for row in valores if row[1] == "TOTAL (sem BDI)")
        self.assertEqual(total[cab.index("TOTAL R$")], 40.0)  # 4,00 (média... adotado) x 10
        self.assertEqual(valores[4][cab.index("TOTAL R$")], 40.0)
        self.assertIn("IN 004/2026-SEMAD", P.texto(r))
        self.assertIn("4,00", P.texto(r))


class Real(unittest.TestCase):
    @unittest.skipUnless((REAL / P.ARQ["SUDECAP_CONSULTORIA"]).exists(), "sem arquivo da SUDECAP")
    def test_sudecap(self):
        with tempfile.TemporaryDirectory() as tmp:
            xlsx = P._xlsx_de(REAL / P.ARQ["SUDECAP_CONSULTORIA"], Path(tmp))
            self.assertIsNotNone(xlsx)
            itens, _ = P.ler_sudecap(xlsx)
        g = [i for i in itens if i["codigo"] == "62.03.01"][0]
        self.assertEqual((g["sem_bdi"], round(g["preco"], 2)), (8274.09, 10548.61))

    @unittest.skipUnless((REAL / P.ARQ["DERMG"]).exists(), "sem arquivo do DER-MG")
    def test_dermg(self):
        itens, _ = P.ler_dermg(REAL / P.ARQ["DERMG"])
        self.assertEqual([i["preco"] for i in itens if i["codigo"] == "CO-27369"], [0.38])

    @unittest.skipUnless((REAL / P.ARQ["UNIDADE_R0"]).exists(), "sem arquivo da unidade R0")
    def test_r0(self):
        itens, _ = P.ler_unidade_r0(REAL / P.ARQ["UNIDADE_R0"])
        self.assertTrue(any(i["preco"] == 25.3 and "CMEI" in i["descricao"] for i in itens))


if __name__ == "__main__":
    unittest.main()
