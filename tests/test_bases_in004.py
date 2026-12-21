"""Seleção de serviços pelo art. 15 da IN SEMAD 004/2026."""
import unittest
from unittest.mock import patch
from copy import deepcopy

import sei_montagem as M
from sei_normas_edificacao import ordem

MES = "2026-08"
REGIMES = ("onerado", "desonerado")
MESES = dict.fromkeys(("SINAPI", "SICRO", "GOINFRA_INFRA", "GOINFRA_CIVIS"), MES)


def indice(fonte, mes):
    categoria = "servico" if fonte.startswith("GOINFRA") else "composicao"
    cod = {"SICRO": "0123456", "SINAPI": "123", "GOINFRA_INFRA": "77", "GOINFRA_CIVIS": "000456"}[fonte]
    dados = {r: {categoria: {cod: [110, "Piso de concreto", "m2", 100 - i]}} for i, r in enumerate(REGIMES)}
    if fonte == "SICRO":
        dados["_composicao_desonerada"] = True
    return dados


class Bases(unittest.TestCase):
    def validar(self, grupo, origem="uniao", busca=indice, civil=False, **campos):
        entrada = {"descricao": "Piso de concreto", "un": "m²", **campos}
        with patch("sei_tabelas.indice", side_effect=busca), patch("sei_catalogo_edificacao._carregar_indice", side_effect=busca):
            import sei_bot
            r = sei_bot.G._validar_sugestoes_orcamento(M, {"itens_sugeridos": [entrada]}, MESES,
                    modalidade="retomada_edificacao" if civil else None, grupo=grupo, origem_recurso={"tipo": origem})
        return r["itens_sugeridos"][0]

    def test_por_ramo_ate_mediana(self):
        for ramo, base in (("PAV", "SICRO"), ("GAP", "SINAPI"), ("civil", "SINAPI")):
            with self.subTest(ramo=ramo):
                item = self.validar(ramo, civil=ramo=="civil")
                self.assertEqual(item["fonte_validada"], base)
                self.assertEqual((item["preco_onerado"], item["preco_desonerado"]), (100, 99))
                self.assertIn("descrição integral", item["consultas_bases"][0])

    def test_goinfra_somente_sem_uniao(self):
        def locais(fonte, mes):
            return indice(fonte, mes) if fonte.startswith("GOINFRA") else {}
        for civil in (True, False):
            for origem in ("uniao", "misto", "nao_confirmado"):
                self.assertIsNone(self.validar("GAP", origem, locais, civil)["cod"])
            item = self.validar("GAP", "sem_uniao", locais, civil)
            self.assertEqual(item["fonte_validada"], "GOINFRA_CIVIS" if civil else "GOINFRA_INFRA")
            self.assertEqual(len(item["consultas_bases"]), 2)
            self.assertIn("adequação", item["aviso_normativo"])
        self.assertIn("substituição", ordem({"tipo":"sem_uniao"})["I"])

    def test_civil_codigo_explicito_com_uniao(self):
        item = self.validar("civil", civil=True, tabela="GOINFRA", cod="000456", preco_tabela=200)
        self.assertIsNone(item["cod"])
        self.assertTrue(item["bloqueio_normativo"])
        self.assertNotIn("preco_tabela", item)

    def test_ambiguidades_nao_recebem_preco(self):
        def ambiguo(fonte, mes):
            dados = indice(fonte, mes)
            dados["onerado"]["composicao"]["888"] = [45, "Piso de concreto", "m2"]
            return dados
        for item in (self.validar("indefinido"), self.validar("GAP", busca=ambiguo),
                     self.validar("GAP", un="kg"), self.validar("GAP", descricao="Piso")):
            self.assertIsNone(item["cod"])
            self.assertNotIn("preco_tabela", item)

    def test_revalidar_apos_mudar_origem(self):
        def locais(fonte, mes):
            return indice(fonte, mes) if fonte.startswith("GOINFRA") else {}
        item = self.validar("PAV", "sem_uniao", locais)
        novo = self.validar("PAV", "uniao", locais, **deepcopy(item))
        self.assertIsNone(novo["cod"])
        self.assertNotIn("preco_onerado", novo)
