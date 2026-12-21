"""Demanda documental e quantitativos de intervenções em edificação."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sei_levantamento_edificacao as L
from sei_escopo_civil import identificar, EscopoCivilIncompleto


class TestPedido(unittest.TestCase):
    def test_peca_generica_nao_soma_obra_nova(self):
        a = {"pedido": "Elaborar orçamento da reforma da escola",
             "demanda": {"peca": "orçamento de obra nova", "obra": "civil", "escopo": "tudo",
                         "o_que_entra": "Reforma e manutenção das instalações"}}
        self.assertEqual(identificar(a, [], None, [], {})["tipo"], "reforma e manutenção")
        a["pedido"] = "Secretaria Municipal de Infraestrutura solicita orçamento de reforma da escola"
        self.assertEqual(identificar(a, [], None, [], {})["tipo"], "reforma e manutenção")
        a["pedido"] = "Elaborar orçamento da drenagem da avenida e reforma da escola"
        with self.assertRaises(EscopoCivilIncompleto):
            identificar(a, [], None, [], {})

    def test_formulario_esclarece_sem_contrariar_o_despacho(self):
        import sei_montagem as M
        info, erros = M.ler_info("Intervenção: ampliacao", civil=True)
        self.assertFalse(erros)
        self.assertEqual(info["intervencao"], "ampliação")
        a = {"demanda": {"peca": "orçamento de obra nova", "obra": "civil", "escopo": "tudo",
                         "intervencao": "a confirmar"}}
        self.assertEqual(identificar(a, [], None, [], info)["tipo"], "ampliação")
        with self.assertRaises(EscopoCivilIncompleto):
            identificar(a, [{"titulo": "Despacho", "texto": "Solicito orçamento de reforma da escola."}],
                        None, [], info)
        self.assertTrue(M.ler_info("Intervenção: outra", civil=True)[1])

    def test_intervencoes_no_despacho(self):
        for nome, esperado in (("construção", "obra nova"), ("reforma", "reforma"),
                               ("reforma e ampliação", "reforma e ampliação"), ("manutenção", "manutenção"),
                               ("demolição", "demolição"), ("retomada da construção", "retomada")):
            with self.subTest(nome=nome):
                doc = {"titulo": "Despacho", "ordem": 22,
                       "texto": f"Solicito elaborar orçamento da {nome} da escola."}
                r = identificar({}, [doc], None, [], {})
                self.assertEqual(r["tipo"], esperado)
                self.assertEqual(r["saldo"], esperado == "retomada")
                self.assertEqual(r["fonte"], "22")

    def test_demanda_do_perfil_sem_nome_de_edificacao(self):
        r = identificar({"demanda": {"obra": "civil", "intervencao": "ampliação", "escopo": "tudo",
                                     "peca": "orçamento de intervenção civil"}}, [], None, [], {})
        self.assertEqual(r["tipo"], "ampliação")

    def test_arquivos_da_coleta(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "documentos").mkdir()
            (pasta / "documentos" / "001.txt").write_text("Solicito orçamento da reforma do CMEI, somente grupo Pintura.")
            docs = [{"titulo": "Ofício", "arquivo": "001.txt"},
                    {"titulo": "Despacho", "riscado": True, "texto": "Solicito orçamento da retomada do CMEI."}]
            r = identificar({}, docs, pasta, [], {})
            self.assertEqual(r["grupo"], "Pintura")
            self.assertEqual(r["tipo"], "reforma")

    def test_conflitos_e_outros_pedidos(self):
        for demanda in ({"escopo": "a confirmar"}, {"peca": "análise de orçamento"},
                        {"peca": "atualização de orçamento"}, {"escopo": "parcial"},
                        {"escopo": "tudo", "intervencao": "retomada"}):
            with self.subTest(demanda=demanda), self.assertRaises(EscopoCivilIncompleto):
                identificar({"objeto": "Reforma de escola", "demanda": demanda}, [], None, [], {})
        with self.assertRaises(EscopoCivilIncompleto):
            identificar({}, [{"titulo": "Despacho", "texto": f"Solicito orçamento da {t} da escola."}
                             for t in ("retomada", "reforma")], None, [], {})

    def test_avenida_nao_e_reforma_da_escola(self):
        self.assertIsNone(identificar({"objeto": "Pavimentação de acesso à escola",
                                       "demanda": {"obra": "infraestrutura"}}, [], None, [], {}))

    def test_projeto_e_saldo_em_colunas_distintas(self):
        with TemporaryDirectory() as tmp, \
                patch.object(L.sei_unidades, "estado", side_effect=lambda nome: Path(tmp) / nome), \
                patch.object(L.AN, "acesso_processo_avulso", return_value=True), \
                patch.object(L.AN, "_validar_origem_recorte"), patch.object(L, "_transcrever_pagina") as ia:
            caminho = Path(tmp) / "projeto.csv"
            caminho.write_text("Bloco;Grupo;Descrição;Localização;Unidade;Quantidade de projeto\n"
                               "B;Pintura;Tinta acrílica;Sala 1;m²;12,50\nB;Pisos;Cerâmica;Sala 1;m²;45")
            escopo = {"tipo": "reforma", "saldo": False, "grupo": "Pintura"}
            r = L.transcrever_remanescentes("25.24.000019313-3", [caminho], Path(tmp), escopo=escopo)
            self.assertEqual([i["quant"] for i in r["servicos"]], [Decimal("12.50")])
            self.assertEqual(len(r["excluidas"]), 1)
            self.assertEqual(r["servicos"][0]["origens"][0]["linha"], "2")
            caminho.write_text(caminho.read_text().replace("Quantidade de projeto", "A concluir"))
            r = L.transcrever_remanescentes("25.24.000019313-3", [caminho], Path(tmp), escopo=escopo)
            self.assertFalse(r["servicos"])
            self.assertTrue(r["pendencias"])
            ia.assert_not_called()

    def test_mesmo_quadro_duas_intervencoes(self):
        texto = ("Bloco;Grupo;Descrição;Localização;Unidade;Quantidade de projeto;Executado;A concluir\n"
                 "A;Pisos;Revestimento;Sala;M2;100;70;30")
        pagina = dict(arquivo="projeto.csv", documento="1", pagina=1, texto=L._numerar(texto.splitlines()))
        for saldo, valor in ((True, 30), (False, 100)):
            linhas = L._tabela_residual(pagina, saldo=saldo)
            L._aplicar_escopo(linhas, {"saldo": saldo})
            self.assertEqual(L.conciliar_linhas(linhas)["servicos"][0]["quant"], valor)

    def test_despachos_com_grupos_incompativeis(self):
        with self.assertRaises(EscopoCivilIncompleto):
            identificar({}, [{"titulo": "Despacho", "texto": f"Solicito orçamento da reforma da escola, somente grupo {grupo}."}
                             for grupo in ("Pisos", "Pintura")], None, [], {})

    def test_leitura_do_original_sem_txt(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "original.pdf").touch()
            doc = {"titulo": "Despacho", "original": "original.pdf", "ordem": 7}
            def ler(arquivo, estado):
                self.assertEqual(arquivo.name, "original.pdf")
                return "Solicito elaborar orçamento da manutenção predial da escola.", {}
            r = identificar({}, [doc], pasta, [], {}, leitor=ler)
            self.assertEqual(r["tipo"], "manutenção")
            self.assertEqual(r["fonte"], "7")

class TestBdiProcesso(unittest.TestCase):
    def test_regime_do_despacho_e_conflito(self):
        from jasei.unidades.gercon import _modalidade_bdi_civil
        docs = [{"titulo":"Despacho", "ordem":15, "texto":"Solicito orçamento da reforma da escola.\nRegime de execução: empreitada por preço global."}]
        escopo = identificar({}, docs, None, [], {})
        self.assertEqual(escopo["fontes_bdi"], ["15"])
        self.assertEqual(_modalidade_bdi_civil([], {"escopo_civil":escopo}), "GLOBAL")
        docs.append({"titulo":"Ofício", "ordem":16, "texto":"Regime de execução: preço unitário."})
        conflito = identificar({}, docs, None, [], {})
        self.assertIsNone(_modalidade_bdi_civil([], {"escopo_civil":conflito}))
        self.assertEqual(_modalidade_bdi_civil([], {"escopo_civil":conflito, "modalidade_bdi":"P.U."}), "P.U.")
        self.assertIsNone(_modalidade_bdi_civil([], {}))
