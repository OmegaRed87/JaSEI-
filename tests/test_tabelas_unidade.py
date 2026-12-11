"""sei_tabelas_unidade: pasta da unidade como biblioteca (achar, edicoes) e índice de datas-base antigas (garantir)."""
import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_tabelas as T
import sei_tabelas_unidade as U

REAL = Path.home() / "40_Tabelas Atuais"
PROD = Path.home() / "sei_coleta" / "tabelas" / "indice"


def planilha(arq, linhas, aba="Plan1"):
    arq = Path(arq)
    arq.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = aba
    for ln in linhas:
        ws.append(ln)
    wb.save(arq)
    return arq


def sintetico_sinapi(arq, cabecalho_encargos, itens):
    """Layout antigo da Caixa (PCI.817.01): cabeçalho na linha 5, código da composição na coluna G."""
    planilha(arq, [["PCI.817.01 - CUSTO DE COMPOSIÇÕES - SINTÉTICO"], [cabecalho_encargos],
                   ["ABRANGÊNCIA : NACIONAL   LOCALIDADE  : GOIANIA   DATA DE PREÇO   : 06/2024"], [],
                   ["DESCRICAO DA CLASSE", "SIGLA DA CLASSE", "DESCRICAO DO TIPO 1", "SIGLA DO TIPO 1",
                    "CODIGO DO AGRUPADOR", "DESCRICAO DO AGRUPADOR", "CODIGO  DA COMPOSICAO",
                    "DESCRICAO DA COMPOSICAO", "UNIDADE", "ORIGEM DE PREÇO", "CUSTO TOTAL", "VINCULO"], []]
             + [["CLASSE", "CL", "TIPO", "0045", 99, "AGR", c, d, "H", "CR", p, "CAIXA"] for c, d, p in itens])


def insumos_sinapi(arq, linha_encargos, itens):
    planilha(arq, [["        PRECOS DE INSUMOS"], [], ["MES DE COLETA: 06/2024"], ["LOCALIDADE: 4260 - GOIANIA"],
                   [linha_encargos], [],
                   ["CODIGO  ", "DESCRICAO DO INSUMO", "UNIDADE DE MEDIDA", "ORIGEM DO PRECO", "PRECO MEDIANO R$"]]
             + [[c, d, "UN    ", "CR", p] for c, d, p in itens])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bib = self.tmp / "bib"
        self.uni = self.tmp / "uni"
        self.ind = self.tmp / "indice"
        for alvo, valor in (("BIBLIOTECA", self.bib), ("PASTA_UNIDADE", self.uni), ("INDICE", self.ind)):
            p = mock.patch.object(T, alvo, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(U, "TRAVA", self.tmp / "trava")      # a trava comum pode estar ocupada por outro serviço
        p.start()
        self.addCleanup(p.stop)


class TestAchar(Base):
    def test_nfd_maiusculas_e_ordem(self):
        nfd = unicodedata.normalize("NFD", "SINAPI_2024_06_DES_SINTÉTICO.xlsx")
        arq = planilha(self.uni / "6-SINAPI" / "SINAPI_2024_06" / "SINAPI_2024_06_DES" / nfd, [["x"]])
        achado = U.achar("6-SINAPI/sinapi_2024_06/SINAPI_2024_06_DES/SINAPI_2024_06_DES_SINTÉTICO.XLSX")
        self.assertEqual(achado, arq)
        self.assertIsNone(U.achar("6-SINAPI/SINAPI_2024_06/nao_existe.xlsx"))
        na_bib = planilha(self.bib / "6-SINAPI" / "SINAPI_2024_06" / "SINAPI_2024_06_DES" / nfd, [["y"]])
        self.assertEqual(U.achar("6-SINAPI/SINAPI_2024_06/SINAPI_2024_06_DES/" + nfd), na_bib)

    def test_sem_pasta_da_unidade(self):
        with mock.patch.object(T, "PASTA_UNIDADE", self.tmp / "nao_existe"):
            self.assertIsNone(U.achar("6-SINAPI/qualquer.xlsx"))
            self.assertEqual(U.edicoes("SINAPI"), [])
            self.assertIsNone(U.garantir("SINAPI", "2024-06"))


class TestEdicoes(Base):
    def test_lista_so_edicoes_com_planilha(self):
        planilha(self.uni / "6-SINAPI" / "SINAPI_2024_06" / "SINAPI_2024_06_DES" / "a.xlsx", [["x"]])
        planilha(self.uni / "6-SINAPI" / "SINAPI_2021_09" / "x.xlsx", [["x"]])
        (self.uni / "6-SINAPI" / "SINAPI_2022_01").mkdir(parents=True)          # vazia
        (self.uni / "6-SINAPI" / "SINAPI DIVERSOS").mkdir(parents=True)
        planilha(self.uni / "2-DNIT" / "DNIT_OBRA" / "DNIT_OBRA_2025_10" / "b.xlsx", [["x"]])
        self.assertEqual(U.edicoes("SINAPI"), ["2021-09", "2024-06"])
        self.assertEqual(U.edicoes("SICRO"), ["2025-10"])
        self.assertEqual(U.edicoes("GOINFRA_CIVIS"), [])


class TestGarantir(Base):
    def test_indice_existente_nao_le_pasta(self):
        with mock.patch.object(T, "indice", return_value={"onerado": {}}), \
                mock.patch.object(U, "_ler_em_segundo_plano") as ler:
            self.assertEqual(U.garantir("SINAPI", "2024-06"), {"onerado": {}})
        ler.assert_not_called()

    def test_mes_ou_fonte_invalidos(self):
        self.assertIsNone(U.garantir("SINAPI", "06/2024"))
        self.assertIsNone(U.garantir("ORSE", "2024-06"))
        self.assertIsNone(U.garantir("SINAPI", "2024-06"))           # mês que a pasta não tem

    def test_sinapi_antigo(self):
        ed = self.uni / "6-SINAPI" / "SINAPI_2024_06"
        sintetico_sinapi(ed / "SINAPI_2024_06_DES" / "SINAPI_2024_06_DES_SINTÉTICO.xlsx",
                         "ENCARGOS SOCIAIS DESONERADOS: 81,63%(HORA)   45,28%(MÊS)",
                         [(88316, "SERVENTE COM ENCARGOS COMPLEMENTARES", 19.6), (92824, "TUBO", "#REF!")])
        insumos_sinapi(ed / "SINAPI_2024_06_DES" / "SINAPI_2024_06_DES_INSUMOS.xlsx",
                       "ENCARGOS SOCIAIS DESONERADOS (%) HORISTA  81,63  MENSALISTA  45,28",
                       [(38605, "ABERTURA", 180.45)])
        sintetico_sinapi(ed / "SINAPI_2024_06_ONE" / "SINAPI_2024_06_ONE_SINTÉTICO.xlsx",
                         "ENCARGOS SOCIAIS SOBRE PREÇOS DA MÃO-DE-OBRA: 108,84%(HORA)   67,24%(MÊS)",
                         [(88316, "SERVENTE COM ENCARGOS COMPLEMENTARES", 21.48)])
        insumos_sinapi(ed / "SINAPI_2024_06_ONE" / "SINAPI_2024_06_ONE_INSUMOS.xlsx",
                       "ENCARGOS SOCIAIS (%) HORISTA 108,84  MENSALISTA  67,24", [(38605, "ABERTURA", 190.0)])
        planilha(ed / "SINAPI_2024_06_ONE" / "~$SINAPI_2024_05_ONE_SINTÉTICO.xlsx", [["lixo"]])
        d = U.garantir("SINAPI", "2024-06")
        self.assertEqual(d["desonerado"]["composicao"]["88316"][0], 19.6)
        self.assertEqual(d["onerado"]["composicao"]["88316"], [21.48, "SERVENTE COM ENCARGOS COMPLEMENTARES", "H"])
        self.assertEqual(d["desonerado"]["insumo"]["38605"][0], 180.45)
        self.assertEqual(d["onerado"]["insumo"]["38605"][0], 190.0)
        self.assertNotIn("92824", d["desonerado"]["composicao"])
        self.assertTrue(any("K8" in a and "SINAPI_2024_06_DES_SINTÉTICO" in a for a in d["_alertas"]), d["_alertas"])
        self.assertEqual(d["_origem"], "6-SINAPI/SINAPI_2024_06")
        self.assertEqual(json.loads((self.ind / "SINAPI_2024-06.json").read_text()), d)

    def test_sinapi_2021_09_one_desonerado(self):
        """Em 2021_09 a pasta _ONE traz arquivos desonerados: nada vira onerado e fica o alerta."""
        ed = self.uni / "6-SINAPI" / "SINAPI_2021_09"
        for reg in ("DES", "ONE"):
            sintetico_sinapi(ed / f"SINAPI_2021_09_{reg}" / f"SINAPI_2021_09_{reg}_SINTETICA.xlsx",
                             "ENCARGOS SOCIAIS DESONERADOS: 85,60%(HORA)   49,18%(MÊS)", [(88316, "SERVENTE", 14.07)])
            insumos_sinapi(ed / f"SINAPI_2021_09_{reg}" / f"SINAPI_2021_09_{reg}_INSUMO.xlsx",
                           "ENCARGOS SOCIAIS (%) HORISTA  85,60  MENSALISTA  49,18", [(1342, "CHAPA", 73.49)])
        d = U._ler_edicao("SINAPI", str(self.uni), "6-SINAPI/SINAPI_2021_09", "2021-09")
        self.assertNotIn("onerado", d)
        self.assertEqual(d["desonerado"]["composicao"]["88316"][0], 14.07)
        self.assertEqual(d["desonerado"]["insumo"]["1342"][0], 73.49)
        self.assertTrue(any("ONE" in a and "desonerad" in a for a in d["_alertas"]), d["_alertas"])
        self.assertTrue(any("onerada" in a for a in d["_alertas"]), d["_alertas"])

    def test_sinapi_novo_referencia_maiusculas(self):
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for aba, col, cod, preco in (("ISD", 13, 38605, 180.0), ("CSD", 20, 88316, 22.41)):
            ws = wb.create_sheet(aba)
            for _ in range(10):
                ws.append([])
            ln = [None] * (col + 1)
            ln[1], ln[2], ln[3], ln[col] = cod, "DESC", "H", preco
            ws.append(ln)
        arq = self.uni / "6-SINAPI" / "SINAPI_2026_06" / "SINAPI_REFERÊNCIA_2026_06.xlsx"
        arq.parent.mkdir(parents=True)
        wb.save(arq)
        sintetico_sinapi(arq.parent / "SINAPI_2026_06_DES" / "SINAPI_2026_06_DES_SINTÉTICO.xlsx",
                         "ENCARGOS SOCIAIS DESONERADOS: 1,00%(HORA)", [(88316, "RECORTE DA UNIDADE", 1.0)])
        d = U.garantir("SINAPI", "2026-06")
        self.assertEqual(d["onerado"]["composicao"]["88316"][0], 22.41)
        self.assertEqual(d["onerado"]["insumo"]["38605"][0], 180.0)
        self.assertNotIn("desonerado", {k for k, v in d.items() if v})    # o recorte da unidade não entra

    def test_sicro(self):
        ed = self.uni / "2-DNIT" / "DNIT_OBRA" / "DNIT_OBRA_2025_04"
        topo = [["CGCIT", "SISTEMA DE CUSTOS REFERENCIAIS DE OBRAS", "DNIT"], ["Goiás - abril/2025"]]
        planilha(ed / "GO 04-2025 Relatório Sintético de Composições de Custos.xlsx",
                 topo + [["Código", "Descrição do Serviço", "Unidade", "Custo Unitário (R$)"],
                         [307731, "Aparelho de apoio", "dm³", 137.46], ["5502135", "ECT", "m³", "a"]])
        planilha(ed / "GO 04-2025 Relatório Sintético de Composições de Custos - Desonerado.xlsx",
                 topo + [["Código", "Descrição do Serviço", "Unidade", "Custo Unitário (R$)"],
                         [307731, "Aparelho de apoio", "dm³", 1.0]])
        planilha(ed / "GO 04-2025 Relatório Sintético de Materiais.xlsx",
                 topo + [["Código", "Descrição", "Unidade", "Preço Unitário\n(R$)"],
                         ["M0004", "Aço CA 50", "kg", 6.49]])
        planilha(ed / "DNIT_OBRA_2025_04_ONE" / "GO 04-2025 Relatório Sintético de Mão de Obra.xlsx",
                 topo + [[], ["Sem desoneração"],
                         ["Código", "Descrição", "Unidade", "Salário (R$)", "Encargos Totais", "Custo (R$)"],
                         ["P9824", "Servente", "h", 7.1, 2.0, 23.9969]])
        planilha(ed / "DNIT_OBRA_2025_04_DES" / "GO 04-2025 Relatório Sintético de Mão de Obra - com desoneração.xlsx",
                 [["Código", "Descrição", "Unidade", None, None, "Custo\n (R$)"], ["P9824", "Servente", "h", None, None,
                                                                                 22.824]])
        planilha(ed / "DNIT_OBRA_2025_04_ONE" / "GO 04-2025 Relatório Sintético de Equipamentos.xlsx",
                 [["Código", "Descrição", "Valor de Aquisição\n (R$)", "Custo Produtivo\n (R$/h)",
                   "Custo Improdutivo\n (R$/h)"], ["E9001", "Conjunto vibratório", 71749.63, 18.9551, 11.78]])
        planilha(ed / "DNIT_OBRA_2025_04_DES" / "ALGUMAS COMPOSIÇÕES" / "x Relatório Sintético de Composições.xlsx",
                 [["Código", "Descrição", "Unidade", "Custo Unitário"], [999, "não entra", "m", 1.0]])
        d = U.garantir("SICRO", "2025-04")
        self.assertEqual(d["onerado"]["composicao"], {"0307731": [137.46, "Aparelho de apoio", "dm³"]})
        self.assertNotIn("composicao", d["desonerado"])
        self.assertFalse(d["_composicao_desonerada"])
        self.assertEqual(d["onerado"]["mao_de_obra"]["P9824"][0], 23.9969)
        self.assertEqual(d["desonerado"]["mao_de_obra"]["P9824"][0], 22.824)
        self.assertEqual(d["onerado"]["equipamento"]["E9001"], [18.9551, "Conjunto vibratório", "h"])
        self.assertEqual(d["desonerado"]["material"]["M0004"][0], 6.49)
        self.assertTrue(any("Desonerado" in a for a in d["_alertas"]), d["_alertas"])
        self.assertTrue(any("D5" in a for a in d["_alertas"]), d["_alertas"])       # o "a" do 5502135

    def test_sicro_nomes_curtos(self):
        ed = self.uni / "2-DNIT" / "DNIT_OBRA" / "DNIT_OBRA_2021_10" / "DNIT_OBRA_2021_10_ONE"
        planilha(ed / "DNIT_OBRA_2021_10_ONE_SER.xlsx", [["Código", "Descrição do Serviço", "Unidade",
                                                         "Custo Unitário (R$)"], ["0307731", "Aparelho", "dm³", 99.48]])
        planilha(ed / "DNIT_OBRA_2021_10_ONE_COM.xlsx", [["Código", "x", "Unidade", "Custo Unitário (R$)"],
                                                        ["0307731", "analítico não entra", "dm³", 1.0]])
        planilha(ed / "DNIT_OBRA_2021_10_ONE_EQ.xlsx", [["Código", "Descrição", "Unid.", "Custo Produtivo (R$/h)",
                                                        "Custo Improdutivo (R$/h)"],
                                                       ["E9001", "Conjunto", "H", 14.14, 8.5]])
        d = U._ler_edicao("SICRO", str(self.uni), "2-DNIT/DNIT_OBRA/DNIT_OBRA_2021_10", "2021-10")
        self.assertEqual(d["onerado"]["composicao"]["0307731"][0], 99.48)
        self.assertEqual(d["onerado"]["equipamento"]["E9001"], [14.14, "Conjunto", "h"])

    def goinfra(self, arq, titulo, cab, linhas):
        return planilha(arq, [[titulo], [], ["Relatório"], cab] + linhas)

    def test_cache_civil_rastreado_antes_da_validacao_e_reindexado(self):
        self.enterContext(mock.patch.object(T, "DL", self.tmp / "downloads"))
        mes = "2026-06"
        for fonte in ("SINAPI_CIVIL", "GOINFRA_CIVIS"):
            with self.subTest(fonte=fonte):
                if fonte == "SINAPI_CIVIL":
                    pasta = T.DL / "sinapi" / mes / "extraido-xlsx"
                    base = T.DL
                    planilha(pasta / "SINAPI_REFERÊNCIA_2026_06.xlsx", [["Sem competência"]], "CCD")
                    garantir = lambda: U.garantir_sinapi_civil(mes)
                else:
                    pasta = self.uni / "3-GOINFRA_CIVIL" / "GO_CIV_2026_06"
                    base = self.uni
                    arquivo = pasta / "GOINFRA_CIVIL_2026_06_ONE_SER.xlsx"
                    self.goinfra(arquivo, "TABELA DE CUSTOS - T343 - JUNHO/2026 - SEM DESONERAÇÃO",
                                 ["Código Auxiliar", "Serviço", "Unidade", "Total"], [[20100, "DEMOLIÇÃO", "m2", 5.51]])
                    garantir = lambda: U.garantir(fonte, mes)
                cache = {"_entradas": U._entradas_civis(pasta, base), "_descricoes_integrais": True,
                         "onerado": {"servico": {"999": [999, "Legado", "m"]}}}
                T._gravar_indice(fonte, mes, cache)
                atual = garantir()
                rel = pasta.relative_to(base).as_posix()
                subprocesso = U._ler_em_segundo_plano(fonte, base, rel, mes)
                if fonte == "SINAPI_CIVIL":
                    self.assertIsNone(atual)
                    self.assertTrue(subprocesso["_falhas"])
                else:
                    self.assertNotEqual(atual, cache)
                    self.assertEqual(atual, subprocesso)
                    self.assertIn("020100", atual["onerado"]["servico"])
                    with mock.patch.object(U, "_ler_em_segundo_plano") as ler:
                        self.assertEqual(garantir(), atual)
                    ler.assert_not_called()

    def test_goinfra_competencia_pelo_titulo(self):
        arq = self.uni / "GOINFRA_CIVIL_2026_06_ONE_SER.xlsx"
        self.goinfra(arq, "TABELA DE CUSTOS DE OBRAS CIVIS - T343 - JUNHO/2026 - SEM DESONERAÇÃO",
                     ["Código Auxiliar", "Serviço", "Unidade", "Total"], [[20100, "DEMOLIÇÃO", "m2", 5.51]])
        meta, itens = T.ler_goinfra(arq, civil=True)
        self.assertEqual((meta["mes"], meta["regime"], meta["bdi"]), ("2026-06", "onerado", None))
        self.assertEqual(len(itens), 1)

    def test_goinfra_civil_codigo_regime_mes_pela_pasta(self):
        ed = self.uni / "3-GOINFRA_CIVIL" / "GO_CIV_2021_07"
        cab = ["Código Auxiliar", "Serviço", "Unidade", "Material", "Mão-de-obra", "Total"]
        self.goinfra(ed / "GO_CIV_2021_07_ONE" / "GOINFRA_CIVIL_2021_07_ONE_SER.xlsx",
                     "TABELA DE OBRAS CIVIS - ONERADA", cab,
                     [[20000, "SERVIÇOS PRELIMINARES", "S/U", None, None, 0],
                      [20100, "DEMOLIÇÃO", "m2", 1, 4.34, 5.34]])
        self.goinfra(ed / "GO_CIV_2021_07_DES" / "GOINFRA_CIVIL_2021_07_DES_SER.xlsx",
                     "TABELA DE OBRAS CIVIS - DESONERADA", cab, [[20100, "DEMOLIÇÃO", "m2", 1, 4.04, 5.04]])
        self.goinfra(ed / "GO_CIV_2021_07_ONE" / "GOINFRA_CIVIL_2021_07_ONE_MA.xlsx", "MATERIAIS",
                     ["Código", "Descrição", "Unidade", "Preço Unitário"], [[110, "ÁCIDO", "l", 11.3]])
        planilha(ed / "GO_CIV_2021_07_ONE" / "GOINFRA_CIVIL_2021_07_ONE_BDI.xlsx", [["Código", "BDI"], [1, 2]])
        d = U.garantir("GOINFRA_CIVIS", "2021-07")
        self.assertEqual(d["onerado"]["servico"]["020100"][0], 5.34)
        self.assertEqual(d["desonerado"]["servico"]["020100"][0], 5.04)
        self.assertEqual(d["onerado"]["servico"]["020000"], [0.0, "SERVIÇOS PRELIMINARES", "S/U"])   # I1
        self.assertEqual(d["onerado"]["material"]["110"][0], 11.3)
        self.assertNotIn("material", d["desonerado"])
        self.assertFalse(any("020000" in a for a in d["_alertas"]), d["_alertas"])

    def test_goinfra_infra_bdi_e_so_material(self):
        ed = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_04" / "ONERADA"
        self.goinfra(ed / "SERVIÇOS_T331.xlsx", "SEM DESONERAÇÃO   DATA BASE: 01/04/2026   BDI: 27,21%",
                     ["Código", "Serviço", "Unidade", "Preço unitário"], [[40001, "DESMATAMENTO", "m2", 0.66]])
        self.goinfra(ed / "COMPOSIÇÕES_T331.xlsx", "SEM DESONERAÇÃO", ["Código", "Serviço", "Unidade", "Total"],
                     [[1, "não entra", "m", 1.0]])
        d = U.garantir("GOINFRA_INFRA", "2026-04")
        self.assertEqual(d["_bdi"], {"onerado": 0.2721})
        self.assertEqual(d["onerado"]["servico"], {"40001": [0.66, "DESMATAMENTO", "m2"]})
        so_mat = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_06" / "DESONERADA" / "MATERIAL_T340.xlsx"
        self.goinfra(so_mat, "COM DESONERAÇÃO", ["Código", "Descrição", "Unidade", "Preço unitário"],
                     [[10069, "AÇO CA - 50", "Kg", 6.48]])
        casa = self.tmp / "casa_do_subprocesso"
        outro_indice = casa / "sei_coleta" / "tabelas" / "indice" / "GOINFRA_INFRA_2026-06.json"
        outro_indice.parent.mkdir(parents=True)
        sentinela = {"desonerado": {"material": {"00000": [99, "Outra instalação", "Kg"]}}}
        outro_indice.write_text(json.dumps(sentinela), encoding="utf-8")
        with mock.patch.dict(os.environ, HOME=str(casa)):
            d = U.garantir("GOINFRA_INFRA", "2026-06")
        self.assertEqual(d["desonerado"], {"material": {"10069": [6.48, "AÇO CA - 50", "Kg"]}})
        self.assertEqual(d, T.indice("GOINFRA_INFRA", "2026-06"))
        self.assertEqual(sentinela, json.loads(outro_indice.read_text(encoding="utf-8")))

    def test_goinfra_projetos_sem_regime_vale_para_os_dois(self):
        ed = self.uni / "5-GOINFRA_PROJETOS" / "GOINFRA_PRJ_2026_06"
        self.goinfra(ed / "MÃO_DE_OBRA_T339.xlsx", "MÃO DE OBRA", ["Código", "Descrição", "Unidade", "Custo unitário"],
                     [[20210, "BIÓLOGO JÚNIOR", "h", 42.21]])
        d = U.garantir("GOINFRA_PROJETOS", "2026-06")
        self.assertEqual(d["onerado"]["mao_de_obra"]["20210"][0], 42.21)
        self.assertEqual(d["desonerado"]["mao_de_obra"]["20210"][0], 42.21)


class TestRodada1(Base):
    """Achados da revisão 1 (I1–I7, M1, M2, M5): um teste por achado."""

    def goinfra(self, arq, titulo, cab, linhas):
        return planilha(arq, [[titulo], [], ["Relatório"], cab] + linhas)

    def test_i1_preco_zero_entra_e_negativo_e_texto_alertam(self):
        ed = self.uni / "2-DNIT" / "DNIT_OBRA" / "DNIT_OBRA_2026_07"
        planilha(ed / "GO 07-2026 Relatório Sintético de Composições de Custos.xlsx",
                 [["Código", "Descrição do Serviço", "Unidade", "Custo Unitário (R$)"],
                  [6416078, "Usinagem", "t", 0], [1, "negativo", "t", -2.0], [2, "erro", "t", "#REF!"]])
        d = U._ler_edicao("SICRO", str(self.uni), "2-DNIT/DNIT_OBRA/DNIT_OBRA_2026_07", "2026-07")
        self.assertEqual(d["onerado"]["composicao"], {"6416078": [0.0, "Usinagem", "t"]})
        self.assertTrue(any("2 item(ns)" in a and "D3" in a and "D4" in a for a in d["_alertas"]), d["_alertas"])

    def test_i2_achar_recusa_absoluto(self):
        planilha(self.uni / "x.xlsx", [["x"]])
        self.assertIsNone(U.achar(str(self.uni / "x.xlsx")))
        self.assertIsNone(U.achar("/etc/hostname"))

    def test_i2_achar_recusa_ponto_ponto(self):
        planilha(self.tmp / "segredo.xlsx", [["x"]])
        (self.uni / "6-SINAPI").mkdir(parents=True)
        self.assertIsNone(U.achar("../segredo.xlsx"))
        self.assertIsNone(U.achar("6-SINAPI/../../segredo.xlsx"))

    def test_i2_achar_recusa_link_para_fora(self):
        planilha(self.tmp / "segredo.xlsx", [["x"]])
        (self.uni / "6-SINAPI").mkdir(parents=True)
        (self.uni / "6-SINAPI" / "atalho.xlsx").symlink_to(self.tmp / "segredo.xlsx")
        self.assertIsNone(U.achar("6-SINAPI/atalho.xlsx"))

    def test_i3_tempo_esgotado_nao_derruba(self):
        ed = self.uni / "6-SINAPI" / "SINAPI_2024_06"
        sintetico_sinapi(ed / "SINAPI_2024_06_DES" / "SINAPI_2024_06_DES_SINTÉTICO.xlsx",
                         "ENCARGOS SOCIAIS DESONERADOS: 81,63%(HORA)", [(88316, "SERVENTE", 19.6)])
        with mock.patch.object(U, "LIMITE", 0.05):
            r = U._ler_em_segundo_plano("SINAPI", self.uni, "6-SINAPI/SINAPI_2024_06", "2024-06")
            self.assertIsNone(U.garantir("SINAPI", "2024-06"))
        self.assertEqual(r["_falhas"], ["Não foi possível ler 6-SINAPI/SINAPI_2024_06 a tempo"])
        self.assertIn("a tempo", U.MOTIVO[("SINAPI", "2024-06")])
        self.assertFalse((self.ind / "SINAPI_2024-06.json").exists())

    def test_i3_m5_falha_do_processo_sem_texto_tecnico(self):
        with mock.patch.object(U.sys, "executable", "/bin/false"):
            r = U._ler_em_segundo_plano("SINAPI", self.uni, "6-SINAPI/SINAPI_2024_06", "2024-06")
        self.assertEqual(r["_falhas"], ["Não foi possível ler 6-SINAPI/SINAPI_2024_06"])

    def test_i3_soffice_ausente_ou_lento_e_nao_converteu(self):
        arq = self.uni / "x.xls"
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_bytes(b"xls")
        for erro in (FileNotFoundError("soffice"), U.subprocess.TimeoutExpired("soffice", 1)):
            with mock.patch.object(U, "rodar_em_grupo", side_effect=erro):
                self.assertEqual(U._converter([arq], self.tmp), {arq: None})

    def test_i4_falha_de_arquivo_nao_grava_indice(self):
        (self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_04").mkdir(parents=True)
        parcial = {"onerado": {"material": {"1": [1.0, "x", "un"]}}, "_alertas": [],
                   "_falhas": ["4-GOINFRA_INFRA/GO_INF_2026_04/ONERADA/SERVIÇOS_T331.xls: o programa de planilhas "
                               "não converteu o arquivo"]}
        with mock.patch.object(U, "_ler_em_segundo_plano", return_value=parcial):
            self.assertIsNone(U.garantir("GOINFRA_INFRA", "2026-04"))
        self.assertFalse((self.ind / "GOINFRA_INFRA_2026-04.json").exists())
        self.assertIn("SERVIÇOS_T331", U.MOTIVO[("GOINFRA_INFRA", "2026-04")])

    def test_i4_conversao_que_falha_vira_falha(self):
        ed = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_04" / "ONERADA"
        ed.mkdir(parents=True)
        (ed / "SERVIÇOS_T331.xls").write_bytes(b"xls")
        with mock.patch.object(U, "rodar_em_grupo"):                  # o LibreOffice "roda" e não gera nada
            d = U._ler_edicao("GOINFRA_INFRA", str(self.uni), "4-GOINFRA_INFRA/GO_INF_2026_04", "2026-04")
        self.assertTrue(any("SERVIÇOS_T331" in f for f in d["_falhas"]), d)

    def test_i5_pdf_e_copia_fora_e_duplicado_fica_um(self):
        ed = self.uni / "3-GOINFRA_CIVIL" / "GO_CIV_2023_01" / "ONERADA"
        cab = ["Código Auxiliar", "Serviço", "Unidade", "Total"]
        self.goinfra(ed / "GOINFRA_CIVIL_2023_01_ONE_SER.xlsx", "T", cab, [[20100, "DEMOLIÇÃO", "m2", 5.34]])
        self.goinfra(ed / "Cópia de GOINFRA_CIVIL_2023_01_ONE_SER.xlsx", "T", cab, [[20100, "CÓPIA", "m2", 9.0]])
        self.goinfra(ed / "PDF" / "Custo_Referencial_de_Serviços.xlsx", "T", cab, [[20100, "", "m2", 9.0]])
        self.goinfra(ed / "SERVIÇOS_T300.xlsx", "T", cab, [[20100, "OUTRO", "m2", 7.0]])
        d = U._ler_edicao("GOINFRA_CIVIS", str(self.uni), "3-GOINFRA_CIVIL/GO_CIV_2023_01", "2023-01")
        self.assertEqual(d["onerado"]["servico"]["020100"], [7.0, "OUTRO", "m2"])     # nome oficial ganha do _SER
        self.assertTrue(any("SERVIÇOS_T300" in a and "GOINFRA_CIVIL_2023_01_ONE_SER" in a for a in d["_alertas"]),
                        d["_alertas"])
        self.assertFalse(any("Cópia" in a or "PDF" in a for a in d["_alertas"]), d["_alertas"])

    def test_i5_xls_ganha_do_xlsx(self):
        ed = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_04" / "ONERADA"
        cab = ["Código", "Serviço", "Unidade", "Preço unitário"]
        self.goinfra(ed / "SERVIÇOS_T331.xlsx", "T", cab, [[40001, "XLSX", "m2", 1.0]])
        (ed / "SERVIÇOS_T331.xls").write_bytes(b"xls")

        def soffice(args, **kw):                                      # converte o .xls numa planilha válida
            for c in args[7:]:
                self.goinfra(Path(c).with_suffix(".xlsx"), "T", cab, [[40001, "XLS", "m2", 2.0]])
        with mock.patch.object(U, "rodar_em_grupo", side_effect=soffice):
            d = U._ler_edicao("GOINFRA_INFRA", str(self.uni), "4-GOINFRA_INFRA/GO_INF_2026_04", "2026-04")
        self.assertEqual(d["onerado"]["servico"]["40001"], [2.0, "XLS", "m2"])

    def test_i6_goinfra_avisa_celula_com_erro(self):
        ed = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2026_04" / "ONERADA"
        self.goinfra(ed / "SERVIÇOS_T331.xlsx", "SEM DESONERAÇÃO", ["Código", "Serviço", "Unidade", "Preço unitário"],
                     [[40001, "OK", "m2", 0.66], [40002, "ERRO", "m2", "#REF!"], [40003, "A", "m2", "a"],
                      ["Código", "Serviço", "Unidade", "Preço unitário"], [40004, "NEG", "m2", -1]])
        d = U._ler_edicao("GOINFRA_INFRA", str(self.uni), "4-GOINFRA_INFRA/GO_INF_2026_04", "2026-04")
        self.assertEqual(set(d["onerado"]["servico"]), {"40001"})
        self.assertTrue(any("3 item(ns)" in a and "D6" in a for a in d["_alertas"]), d["_alertas"])

    def test_i7_sinapi_custo_na_coluna_j(self):
        """2021: sem ORIGEM DE PREÇO, o CUSTO TOTAL está na J (em 2023+ está na K)."""
        arq = self.uni / "6-SINAPI" / "SINAPI_2021_09" / "SINAPI_2021_09_DES" / "SINAPI_2021_09_DES_SINTETICA.xlsx"
        planilha(arq, [["PCI.817.01"], ["ENCARGOS SOCIAIS DESONERADOS: 85,60%(HORA)"], [], [],
                       ["DESCRICAO DA CLASSE", "SIGLA DA CLASSE", "DESCRICAO DO TIPO 1", "SIGLA DO TIPO 1",
                        "CODIGO DO AGRUPADOR", "DESCRICAO DO AGRUPADOR", "CODIGO  DA COMPOSICAO",
                        "DESCRICAO DA COMPOSICAO", "UNIDADE", "CUSTO TOTAL", "VINCULO"], [],
                       ["C", "CL", "T", 45, 97141, "AGR", 88316, "SERVENTE", "H", 14.07, 99.0]])
        d = U._ler_edicao("SINAPI", str(self.uni), "6-SINAPI/SINAPI_2021_09", "2021-09")
        self.assertEqual(d["desonerado"]["composicao"]["88316"], [14.07, "SERVENTE", "H"])

    def test_i7_referencia_em_arquivos(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "CSD"
        for _ in range(10):
            ws.append([])
        ln = [None] * 21
        ln[1], ln[2], ln[3], ln[20] = 88316, "SERVENTE", "H", 20.64
        ws.append(ln)
        arq = self.uni / "6-SINAPI" / "SINAPI_2025_06" / "Arquivos" / "SINAPI_Referência_2025_06.xlsx"
        arq.parent.mkdir(parents=True)
        wb.save(arq)
        d = U._ler_edicao("SINAPI", str(self.uni), "6-SINAPI/SINAPI_2025_06", "2025-06")
        self.assertEqual(d["onerado"]["composicao"]["88316"][0], 20.64)

    def test_m1_insumo_vale_o_cabecalho_declarado(self):
        """O insumo diz DESONERADOS; o % horista igual ao do sintético onerado não muda isso."""
        ed = self.uni / "6-SINAPI" / "SINAPI_2024_06"
        sintetico_sinapi(ed / "SINAPI_2024_06_ONE" / "SINAPI_2024_06_ONE_SINTÉTICO.xlsx",
                         "ENCARGOS SOCIAIS SOBRE PREÇOS DA MÃO-DE-OBRA: 81,63%(HORA)", [(88316, "SERVENTE", 21.48)])
        insumos_sinapi(ed / "SINAPI_2024_06_DES" / "SINAPI_2024_06_DES_INSUMOS.xlsx",
                       "ENCARGOS SOCIAIS DESONERADOS (%) HORISTA  81,63", [(38605, "ABERTURA", 180.45)])
        d = U._ler_edicao("SINAPI", str(self.uni), "6-SINAPI/SINAPI_2024_06", "2024-06")
        self.assertEqual(d["desonerado"]["insumo"]["38605"][0], 180.45)
        self.assertNotIn("insumo", d["onerado"])

    def test_m2_mes_do_arquivo_diferente(self):
        ed = self.uni / "6-SINAPI" / "SINAPI_2024_08"
        sintetico_sinapi(ed / "SINAPI_2024_08_DES" / "SINAPI_2024_08_DES_SINTÉTICO.xlsx",     # topo diz 06/2024
                         "ENCARGOS SOCIAIS DESONERADOS: 81,63%(HORA)", [(88316, "SERVENTE", 19.6)])
        d = U._ler_edicao("SINAPI", str(self.uni), "6-SINAPI/SINAPI_2024_08", "2024-08")
        self.assertTrue(any("06/2024" in a and "08/2024" in a for a in d["_alertas"]), d["_alertas"])
        g = self.uni / "4-GOINFRA_INFRA" / "GO_INF_2022_11" / "ONERADA" / "SERVIÇOS_T300.xlsx"
        self.goinfra(g, "SEM DESONERAÇÃO   DATA BASE: 01/09/2022", ["Código", "Serviço", "Unidade", "Preço unitário"],
                     [[40001, "X", "m2", 1.0]])
        d = U._ler_edicao("GOINFRA_INFRA", str(self.uni), "4-GOINFRA_INFRA/GO_INF_2022_11", "2022-11")
        self.assertTrue(any("09/2022" in a and "11/2022" in a for a in d["_alertas"]), d["_alertas"])


def _sem_biblioteca():
    """Conferência real: só a pasta da unidade, índice em pasta temporária (nada grava em tabelas/)."""
    tmp = Path(tempfile.mkdtemp())
    return mock.patch.multiple(T, BIBLIOTECA=tmp / "bib", INDICE=tmp / "indice", PASTA_UNIDADE=REAL)


@unittest.skipUnless((REAL / "6-SINAPI").exists() and os.environ.get("CONFERIR_REAL"),
                     "pasta da unidade ausente ou CONFERIR_REAL não ligado")
class TestConferenciaReal(unittest.TestCase):
    """Lenta (conversões do LibreOffice no Pi): rode só quando quiser conferir contra a pasta da unidade."""

    def test_sinapi_2024_06(self):
        with _sem_biblioteca():
            c = U.garantir("SINAPI", "2024-06")["desonerado"]["composicao"]
        self.assertEqual((c["88316"][0], c["88309"][0], c["92824"][0]), (19.60, 27.24, 53.34))

    def test_sinapi_2021_09(self):
        with _sem_biblioteca():
            d = U.garantir("SINAPI", "2021-09")
        self.assertEqual(d["desonerado"]["composicao"]["88316"][0], 14.07)
        self.assertNotIn("onerado", d)

    def test_goinfra_infra_2026_04(self):
        with _sem_biblioteca():
            d = U.garantir("GOINFRA_INFRA", "2026-04")
        # 541 serviços na T331, 13 deles a R$ 0,00 publicados (ligantes e mobilização): entram, como no robô
        self.assertEqual(len(d["onerado"]["servico"]), 541)
        self.assertEqual(d["onerado"]["servico"]["40525"][0], 0.0)
        self.assertEqual(d["_bdi"]["onerado"], 0.2721)

    def test_goinfra_civis_2026_06(self):
        with _sem_biblioteca():
            d = U.garantir("GOINFRA_CIVIS", "2026-06")
        self.assertIn("020100", d["onerado"]["servico"])
        self.assertEqual(len(d["onerado"]["servico"]), 2030)        # inclui as 66 linhas de grupo a 0,00

    def test_sicro_2025_10(self):
        with _sem_biblioteca():
            d = U.garantir("SICRO", "2025-10")
        self.assertIn("0307731", d["onerado"]["composicao"])
        self.assertTrue(all(len(k) == 7 for k in d["onerado"]["composicao"]))

    @unittest.skipUnless((PROD / "SINAPI_2026-08.json").exists(), "índice de produção ausente")
    def test_sinapi_2026_08_igual_ao_robo(self):
        with _sem_biblioteca():
            d = U.garantir("SINAPI", "2026-08")
        prod = json.loads((PROD / "SINAPI_2026-08.json").read_text(encoding="utf-8"))
        dif = [(r, t, k) for r in prod for t in prod[r] for k, v in prod[r][t].items()
               if k in d[r][t] and d[r][t][k][0] != v[0]]
        self.assertEqual(dif, [])


if __name__ == "__main__":
    unittest.main()
