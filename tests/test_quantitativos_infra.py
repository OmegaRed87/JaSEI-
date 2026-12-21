"""Quadro consolidado de serviços, seleção da base e critérios para liberar a juntada."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

import sei_levantamento as L
import sei_levantamento_edificacao as LE
import sei_montagem as M
import sei_modelo_quantitativos as modelo
import sei_quantitativos_infra as Q
import sei_tabelas as T

MES = "2026-06"
CAB = "Item;Lote;Disciplina;Código;Tabela;Descrição do serviço;Trecho;Unid.;Projeto;Executado;Saldo"
LINHA = "1;A;Pavimentação;101;SICRO;Pintura de ligação;Rua A;m²;1.000,00;420;580"


class TestMedicao(unittest.TestCase):
    def quadro(self, *linhas, saldo=True):
        pagina = dict(arquivo="servicos.csv", documento="1", pagina=1, texto=LE._numerar([CAB, *linhas]))
        lidas = LE._tabela_residual(pagina, saldo=saldo)
        LE._aplicar_escopo(lidas, {"saldo": saldo})
        return LE.conciliar_linhas(lidas)

    def test_codigo_unidade_e_saldo(self):
        servico, = self.quadro(LINHA)["servicos"]
        self.assertEqual(servico["quant"], 580)
        self.assertEqual(servico["referencia_informada"], {"codigo": "101", "fonte": "SICRO"})
        self.assertEqual(servico["localizacao"], "Rua A")
        self.assertEqual(self.quadro(LINHA, saldo=False)["servicos"][0]["quant"], 1000)

    def test_validacao_saldo_e_duplicidade(self):
        for valor in ("100", "-1", "580,05", "outro"):
            with self.subTest(valor=valor):
                r = self.quadro(LINHA.replace("580", valor))
                self.assertFalse(r["servicos"])
                self.assertTrue(r["pendencias"])
        self.assertFalse(self.quadro(LINHA, LINHA.replace("101", "102"))["servicos"])
        self.assertFalse(self.quadro(LINHA, LINHA.replace("Pavimentação", "Drenagem"))["servicos"])
        self.assertEqual(len(self.quadro(LINHA, LINHA)["servicos"]), 1)

    def test_nao_aceita_preco_da_planilha(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "tabela.csv"
            arq.write_text(CAB + "\n" + LINHA)
            self.assertTrue(Q.quadro(arq))
            arq.write_text(CAB + ";Preço unitário\n" + LINHA + ";100")
            self.assertFalse(Q.quadro(arq))
            arq.write_text("Trecho;Extensão;Seção;PV\n1;10;1;3")
            self.assertFalse(Q.quadro(arq))

    def test_reconhece_xls_antigo_e_reexamina_se_alterado(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "antigo.xls"
            arq.write_bytes(b"arquivo")
            convertido = arq.with_suffix(".xlsx")
            wb = Workbook()
            wb.active.append(CAB.split(";"))
            wb.active.append(LINHA.split(";"))
            wb.save(convertido)
            wb.close()
            with patch("sei_orcamento.para_xlsx", return_value=convertido) as converter:
                self.assertTrue(Q.quadro(arq))
                self.assertTrue(Q.quadro(arq))
                self.assertEqual(converter.call_count, 1)
                arq.write_bytes(b"outra planilha")
                converter.side_effect = RuntimeError("falha do Calc")
                self.assertFalse(Q.quadro(arq))
                self.assertEqual(converter.call_count, 2)

    def test_recorte_parcial_so_no_grupo_solicitado(self):
        a = {"demanda": {"escopo": "parcial", "o_que_entra": "somente grupo Drenagem"}}
        self.assertEqual(Q.escopo(a, {"escopo": "tudo"})["grupo"], "Drenagem")
        a["demanda"]["o_que_entra"] = "todos exceto Drenagem"
        with self.assertRaises(L.LevantamentoInfraIncompleto):
            Q.escopo(a, {})
        with self.assertRaises(L.LevantamentoInfraIncompleto):
            Q.escopo({"demanda": {"escopo": "remanescente"}}, {"escopo": "tudo"})

    def test_modelos_em_branco_nao_geram_medicoes(self):
        with TemporaryDirectory() as tmp:
            for infra in (False, True):
                with self.subTest(infra=infra):
                    arq = modelo.modelo_quantitativos(Path(tmp) / modelo.nome_modelo(infra), infra=infra)
                    self.assertTrue(Q.quadro(arq))
                    wb = load_workbook(arq)
                    self.assertEqual(wb.active.max_row, 1)
                    self.assertEqual(len(wb.active.data_validations.dataValidation), 2)
                    wb.active.append([1, "A", "Drenagem" if infra else "Pintura", "001", "SINAPI",
                                      "Serviço de teste", "Setor A", "m²", 40, 25, 15])
                    wb.save(arq)
                    wb.close()
                    n, aba, texto = next(LE._paginas_planilha(arq))
                    p = dict(documento="1", pagina=n, aba=aba, arquivo=arq.name, texto=texto)
                    for saldo, quantidade in ((True, 15), (False, 40)):
                        lidas = LE._tabela_residual(p, saldo=saldo)
                        LE._aplicar_escopo(lidas, {"saldo": saldo})
                        medicao, = LE.conciliar_linhas(lidas)["servicos"]
                        self.assertEqual(medicao["quant"], quantidade)
                        self.assertEqual(medicao["referencia_informada"]["codigo"], "001")

    def test_milhar_digitado_e_fracao_numerica_de_tres_casas(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "quantitativos.xlsx"
            wb = Workbook()
            wb.active.append(["Bloco", "Grupo", "Descrição", "Local", "Un", "Quant."])
            for n, v in enumerate((1.234, "1.234", "1.234,56", 0.005, 12.345, 0.000001), 1):
                wb.active.append(["A", "Piso", "Concreto", f"Ambiente {n}", "m³", v])
            wb.save(arq)
            wb.close()
            paginas = LE._ler_fontes([arq], Path(tmp))
            linhas = LE._tabela_residual(paginas[0], saldo=False)
            LE._aplicar_escopo(linhas, {"saldo": False})
            lev = LE.conciliar_linhas(linhas)
            self.assertFalse(lev["pendencias"])
            self.assertEqual([s["quant"] for s in lev["servicos"]],
                             list(map(Decimal, ["1.234", "1234", "1234.56", "0.005", "12.345", "0.000001"])))

    def test_mesmo_prefixo_numerico_nao_perde_lote(self):
        with TemporaryDirectory() as tmp:
            arquivos = [Path(tmp) / "001_A.csv", Path(tmp) / "001_B.csv"]
            for nome, arq in zip(("A", "B"), arquivos):
                arq.write_text(CAB + "\n" + LINHA.replace(";A;", f";{nome};"))
            paginas = LE._ler_fontes(arquivos, Path(tmp))
            self.assertEqual(len(paginas), 2)
            linhas = [linha for p in paginas for linha in LE._tabela_residual(p)]
            servicos = LE.conciliar_linhas(linhas)["servicos"]
            self.assertEqual({s["bloco"] for s in servicos}, {"A", "B"})
            self.assertEqual(len({s["linhas"][0] for s in servicos}), 2)

    def test_legenda_sem_quantidade_nao_comprova_saldo(self):
        lev = {"gap": {"trechos": [{"comp": 42}]}, "rede": {"legenda": [{"classe": "executada"}]}}
        with self.assertRaisesRegex(L.LevantamentoInfraIncompleto, "medições"):
            L.validar_escopo_infra(lev, "remanescente")
        lev["rede"]["fora_do_orcamento"] = {"trechos": [{"classe": "existente", "comp": 20}]}
        with self.assertRaises(L.LevantamentoInfraIncompleto):
            L.validar_escopo_infra(lev, "remanescente")
        lev["rede"]["fora_do_orcamento"]["trechos"].append({"classe": "executada", "comp": 25})
        L.validar_escopo_infra(lev, "remanescente")
        resumo = M.resumo_medicao(lev, [{"decisao": "a decidir", "origem": M.HERDADO}])
        self.assertEqual(resumo["metros_executados"], 25)
        self.assertEqual(resumo["herdadas_a_confirmar"], 1)


class TestPrecificacao(unittest.TestCase):
    def setUp(self):
        self.indices = {
            "SICRO": {"onerado": {"composicao": {"101": [9, "Pintura de ligação", "m2", 8]}},
                      "desonerado": {"composicao": {"101": [9, "Pintura de ligação", "m2"]}}},
            "SINAPI": {"onerado": {"composicao": {"002": [13, "Caixa de drenagem. AF_01/2022", "un"]}},
                       "desonerado": {"composicao": {"002": [12, "Caixa de drenagem. AF_01/2022", "un"]}}},
            "GOINFRA_INFRA": {"_bdi": {"onerado": 0.2, "desonerado": 0.2},
                              "onerado": {"servico": {"G3": [120, "Revestimento da via", "m2"]}},
                              "desonerado": {"servico": {"G3": [108, "Revestimento da via", "m2"]}}},
        }
        self.enterContext(patch.object(T, "indice", side_effect=lambda f, m: self.indices.get(f)))
        self.enterContext(patch.object(T, "meses_no_indice", return_value=[MES]))
        self.enterContext(patch.object(Q, "ler_encargos_sinapi", return_value={}))
        self.enterContext(patch.object(T, "PASTA_UNIDADE", Path(self.enterContext(TemporaryDirectory()))))
        self.pav = dict(id="1", grupo="Pavimentação", un="m²", descricao="Pintura de ligação", quant=20,
                        referencia_informada={"fonte": "SICRO", "codigo": "101"})
        self.gap = dict(id="2", grupo="Drenagem", un="un", descricao="Caixa de drenagem", quant=6,
                        referencia_informada={"fonte": "SINAPI", "codigo": "002"})
        self.info = {"origem_recurso": {"tipo": "nao_confirmado"}}

    def test_bases_mistas_mediana_e_desonerado_ausente(self):
        grupos, db, bdi, insumos = Q.orcar([self.pav, self.gap], self.info)
        self.assertEqual(set(db), {"SICRO", "SINAPI"})
        self.assertFalse(bdi)
        self.assertEqual(len(insumos["pendencias_edicao"]), 2)
        pav, gap = grupos[0]["itens"]
        self.assertEqual(pav["custos"], {"onerado": 8, "desonerado": None})
        self.assertEqual(gap["custos"], {"onerado": 13, "desonerado": 12})
        self.assertEqual(grupos[0]["cotacoes"][0]["regimes"], ["desonerado"])

    def test_divergencia_nunca_recebe_preco(self):
        for erro in ({"grupo": "Pavimentação"}, {"un": "m"}, {"descricao": "Outra caixa de drenagem"},
                     {"referencia_informada": {"fonte": "SINAPI", "codigo": "003"}},
                     {"referencia_informada": {}}, {"referencia_informada": {"fonte": "ORSE", "codigo": "002"}}):
            with self.subTest(erro=erro):
                grupos, *_ = Q.orcar([{**self.gap, **erro}], self.info)
                self.assertEqual(grupos[0]["itens"][0]["custos"], dict.fromkeys(("onerado", "desonerado")))
                self.assertTrue(grupos[0]["decididos"][0]["exige_confirmacao"])
                self.assertEqual(len(grupos[0]["cotacoes"]), 1)

    def test_base_estadual_exige_confirmacao_e_nao_duplica_bdi(self):
        item = dict(self.pav, descricao="Revestimento da via", referencia_informada={"fonte": "GOINFRA", "codigo": "G3"})
        grupos, *_ = Q.orcar([item], self.info)
        self.assertIsNone(grupos[0]["itens"][0]["custos"]["onerado"])
        self.info["origem_recurso"]["tipo"] = "sem_uniao"
        grupos, *_ = Q.orcar([item], self.info)
        self.assertEqual(grupos[0]["itens"][0]["custos"], {"onerado": 100, "desonerado": 90})
        self.assertTrue(grupos[0]["decididos"][0]["exige_confirmacao"])
        self.indices["SICRO"]["onerado"]["composicao"]["101"][1] = item["descricao"]
        grupos, *_ = Q.orcar([item], self.info)
        self.assertIsNone(grupos[0]["itens"][0]["custos"]["onerado"])

    def test_bdi_informado_exige_fonte_e_competencia_compativel(self):
        dados, erros = M.ler_info("bdi onerado: 22,5% | 18%\ndata bdi: 2026-07\nfonte bdi: quadro da obra",
                                  civil=True, quadro_infra=True)
        self.assertFalse(erros)
        with self.assertRaises(L.LevantamentoInfraIncompleto):
            Q.orcar([self.gap], {**self.info, **dados})
        dados["data_bdi"] = MES
        taxas = Q.orcar([self.gap], {**self.info, **dados})[2]
        self.assertEqual(taxas["onerado"]["normal"], Decimal("0.225"))
        self.assertEqual(taxas["onerado"]["reduzido"], Decimal("0.18"))
        dados.pop("fonte_bdi")
        with self.assertRaises(L.LevantamentoInfraIncompleto):
            Q.orcar([self.gap], {**self.info, **dados})
        self.assertTrue(M.ler_info("bdi onerado: 15 | 20", civil=True, quadro_infra=True)[1])

    def test_bdi_salvo_invalido_fica_pendente(self):
        for taxas in ("12", ["10"], ["NaN", "0"], ["", "5"], ["99", "Infinity"], [], False):
            dados = {"data_bdi": MES, "fonte_bdi": "quadro", "bdi_onerado": taxas}
            with self.subTest(taxas=taxas), self.assertRaises(L.LevantamentoInfraIncompleto):
                Q._bdi_informado(dados, "onerado", MES)

    def test_bdi_ambiguo_ou_com_erro_nao_e_aplicado(self):
        wb = Workbook()
        ws = wb.active
        arquivo = T.PASTA_UNIDADE / "BDI_TCU_MEDIO_2026_06.xlsx"
        ws["B19"], ws["F19"] = "BDI ONERADO", "BDI REDUZIDO ONERADO"
        ws["D19"], ws["H19"] = 1.22, 1.18
        wb.save(arquivo)
        self.assertEqual(Q.ler_bdi(arquivo.parent, MES, "onerado")["normal"], Decimal("0.22"))
        self.assertIsNone(Q.ler_bdi(arquivo.parent, "2026-05", "onerado"))
        ws["A14"] = "#REF!"
        wb.save(arquivo)
        self.assertIsNone(Q.ler_bdi(arquivo.parent, MES, "onerado"))
        ws["A14"] = None
        ws["B19"] = ws["F19"].value
        wb.save(arquivo)
        self.assertIsNone(Q.ler_bdi(arquivo.parent, MES, "onerado"))
        wb.close()
