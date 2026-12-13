"""Testes TDD das regras legais (Lei 14.133 e IN SEMAD 004/2026) aplicadas à infraestrutura (seção 12)."""
from copy import deepcopy
from contextlib import closing
from decimal import Decimal
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M
import sei_normas_edificacao as NE
from tests.test_montagem_decisoes import lev_completo, modelo as modelo_completo


class TestNormasInfraBase(unittest.TestCase):
    def _assert_precaucao_federal(self, documentos, trechos):
        origem = NE.identificar_recurso(documentos)
        self.assertEqual(origem["tipo"], "nao_confirmado")
        self.assertEqual(origem["aviso"], "Origem do recurso não confirmada: apliquei as regras federais por precaução. "
                         "Informe a origem em ✏️ Dados da obra para mudar.")
        self.assertTrue(NE.divergencia_normativa({"fonte": "GOINFRA"}, origem))
        self.assertEqual(NE.ordem(origem, ramo="transportes")["I"], "SICRO até a mediana")
        self.assertEqual({e["documento"]: e["trecho"] for e in origem["evidencias"]}, trechos)

    def test_r5_1_financiamento_nominal_dentro_da_consulta(self):
        trechos = {"21": "Os preços da obra com financiamento da União foram consultados no SINAPI",
                   "78": "Fonte nº 101"}
        self._assert_precaucao_federal(trechos.items(), trechos)

    def test_r5_2_negacao_com_oracao_intercalada(self):
        trechos = {"21": "A obra não foi, segundo o ofício, financiada pela União"}
        self._assert_precaucao_federal(trechos.items(), trechos)

    def test_r5_3_negativa_de_repasse_ou_de_disponibilidade(self):
        for texto in ("Não haverá repasse federal para a obra", "A obra não contará com recursos da União"):
            with self.subTest(texto=texto):
                self._assert_precaucao_federal([("21", texto)], {"21": texto})

    def test_r5_4_integralmente_antes_do_verbo(self):
        trechos = {"21": "A obra será integralmente financiada com recursos municipais",
                   "75": "Fonte nº 220", "78": "Fonte nº 101"}
        self._assert_precaucao_federal(trechos.items(), trechos)

    def test_r5_8_fonte_explicita_em_citacao_legal(self):
        trechos = {"21": "A Fonte nº 220 está autorizada para esta obra pelo art. 2 da lei municipal",
                   "78": "Fonte nº 101"}
        self._assert_precaucao_federal(trechos.items(), trechos)

    def test_municipal_sem_marca_do_formulario_nao_vale(self):
        # Astra orc_r7: estado gravado pelo botão antigo (sem o formulário) aplica as regras federais.
        origem = NE.confirmar_recurso({"tipo": "nao_confirmado"}, {"recurso_informado": "municipal"})
        self.assertEqual(origem["tipo"], "nao_confirmado")
        self.assertNotIn("confirmado_no_formulario", origem)
        pelo_form = NE.confirmar_recurso({"tipo": "nao_confirmado"},
                                         {"recurso_informado": "municipal", "municipal_pelo_formulario": True})
        self.assertEqual(pelo_form["tipo"], "sem_uniao")

    def test_r5_so_o_formulario_autoriza_regras_municipais(self):
        documentos = [("78", "Fonte nº 101")]
        self._assert_precaucao_federal(documentos, dict(documentos))
        for legado in (None, {"tipo": "a_confirmar"}, {"tipo": "sem_uniao", "confirmado_no_bot": True},
                       {"tipo": "nao_identificado"}):
            with self.subTest(legado=legado):
                self.assertEqual(NE.confirmar_recurso(legado, {})["tipo"], "nao_confirmado")
        for texto, tipo in (("Fonte nº 220", "uniao"), ("Fonte nº 220 e Fonte nº 101", "misto")):
            with self.subTest(tipo=tipo):
                origem = NE.identificar_recurso([("21", texto)])
                self.assertEqual(origem["tipo"], tipo)
                self.assertEqual(origem["aviso"], NE.AVISO_ORIGEM_NAO_CONFIRMADA)
        manual = NE.confirmar_recurso(NE.identificar_recurso(documentos), {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True})
        self.assertEqual(manual["tipo"], "sem_uniao")
        self.assertNotIn("aviso", manual)
        self.assertIn("GOINFRA", NE.ordem(manual)["I"])

    def test_custeio_ambiguo_ou_conflitante_preserva_os_trechos(self):
        custeio = "Os preços foram consultados no SINAPI e a obra será paga com recursos da União"
        r = NE.identificar_recurso([("21", custeio), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"] for e in r["evidencias"]}, {"21", "78"})
        for texto in (custeio, "A obra será paga com recursos da União e os preços foram consultados no SINAPI",
                      "Preços consultados no SINAPI para a obra que será paga com recursos da União"):
            with self.subTest(texto=texto):
                self.assertEqual(NE.identificar_recurso([("21", texto)])["tipo"], "uniao")
        consulta = "A Caixa Econômica Federal forneceu os preços unitários"
        r = NE.identificar_recurso([("21", consulta), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual(r["consultas_preco"][0]["trecho"], consulta)
        r = NE.identificar_recurso([("21", "O custeio será definido posteriormente"), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual(NE.identificar_recurso([])["tipo"], "nao_confirmado")
        self.assertEqual(NE.identificar_recurso([("21", "Financiamento indefinido")])["tipo"], "nao_confirmado")
        self.assertEqual(NE.identificar_recurso([("21", "A obra pode ser paga com recursos da União")])["tipo"],
                         "nao_confirmado")
        self.assertEqual(NE.identificar_recurso([("21", "Pagamento com recursos municipais e da União")])["tipo"],
                         "misto")

    def test_referencia_antiga_com_texto_livre_pede_decisao_explicita(self):
        ref = {"parametro": "III", "documento": "Contrato 10", "preco": 80, "data": "2026-01-01",
               "acesso": "2026-12-01", "memoria": "O preço permaneceu estável até junho e subiu 12% em julho"}
        cotacao = {"pesquisa": dict.fromkeys(("I", "II"), "Ausência registrada"), "complementar": ref}
        r = NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")
        self.assertIsNone(r["preco"])
        self.assertEqual(r["situacao"], "pesquisa pendente")
        self.assertTrue(any("manter" in aviso and "Mapa" in aviso for aviso in r["alertas"]))
        ref.update(decisao_atualizacao="manter", memoria="Preço vigente comprovado no aditivo.")
        self.assertEqual(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"], 80)

    def test_consulta_e_custeio_em_ordens_e_linhas_distintas(self):
        casos = (
            ("Consultamos a Caixa Econômica Federal para obter os preços unitários", "nao_confirmado"),
            ("Consultamos a Caixa Econômica Federal\npara obter os preços unitários", "nao_confirmado"),
            ("Os preços foram consultados no SINAPI e o pagamento será feito com recursos da União", "nao_confirmado"),
            ("Os preços foram consultados no SINAPI e o pagamento será feito\ncom recursos da União", "nao_confirmado"),
            ("Os preços foram consultados no SINAPI\nO pagamento será feito com recursos da União", "nao_confirmado"),
        )
        for texto, esperado in casos:
            with self.subTest(texto=texto):
                r = NE.identificar_recurso([("1", texto), ("2", "Fonte nº 101")])
                self.assertEqual(r["tipo"], esperado)
                self.assertFalse(r["instrumentos"])
        regra = "Em contratações com recursos da União e recursos municipais, observar a norma."
        self.assertEqual(NE.identificar_recurso([("1", regra)])["tipo"], "nao_confirmado")

    def test_referencia_similar_mantida_com_periodo_e_justificativa(self):
        ref = {"parametro": "III", "documento": "Contrato 10", "preco": 80, "data": "2026-01-01",
               "acesso": "2026-12-01", "periodo": "jan–dez/2026"}
        cotacao = {"pesquisa": dict.fromkeys(("I", "II"), "Ausência registrada"), "complementar": ref}
        for memoria in ("Sem atualização: série constante.", "A série permaneceu constante no período."):
            with self.subTest(memoria=memoria):
                ref["memoria"] = memoria
                self.assertIsNone(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"])
        for sem_justificativa in ("R$ 80", "A série não permaneceu constante no período."):
            ref["memoria"] = sem_justificativa
            self.assertIsNone(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"])
        ref.update(decisao_atualizacao="manter", memoria="A composição publicada segue vigente na data da pesquisa.")
        self.assertEqual(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"], 80)
        ref["memoria"] = ""
        self.assertIsNone(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"])

    def test_origem_explica_fonte_numerada_repasse_e_citacao_legal(self):
        casos = [
            ("Fonte nº 101 e Fonte nº 220", "misto"),
            ("Solicitação de dotação com recursos próprios do Tesouro Municipal", "nao_confirmado"),
            ("Contrato de Repasse 912345/2025 via Transferegov. Contrapartida municipal", "misto"),
            ("Novo PAC — Ministério das Cidades / Caixa Econômica Federal", "uniao"),
            ("Fonte: Tribunal de Contas da União. Nas contratações que não envolvam recursos da União", "nao_confirmado"),
            ("Nos termos do art. 23 da Lei 14.133, os recursos da União seguem ordem própria", "nao_confirmado"),
        ]
        for texto, esperado in casos:
            with self.subTest(texto=texto):
                self.assertEqual(NE.identificar_recurso([("1", texto)])["tipo"], esperado)
        info, erros = M.ler_info("origem do recurso: união")
        self.assertFalse(erros)
        self.assertEqual(NE.confirmar_recurso({"tipo": "sem_uniao"}, info)["tipo"], "uniao")

    def test_financiamento_distingue_consulta_regra_e_custeio(self):
        casos = [
            ([("1", "Os preços foram consultados na Caixa Econômica Federal")], "nao_confirmado"),
            ([("1", "Em contratações com recursos da União, observar o regulamento federal")], "nao_confirmado"),
            ([("1", "O pagamento será feito com recursos da União, nos termos do art. 23")], "uniao"),
            ([("1", "Os preços foram consultados na Caixa Econômica Federal; o pagamento será "
                    "feito com recursos próprios do Tesouro Municipal.")], "nao_confirmado"),
            ([("1", "O pagamento será feito com recursos da União, nos termos do art. 23"),
              ("2", "Fonte nº 101")], "nao_confirmado"),
        ]
        for documentos, esperado in casos:
            with self.subTest(documentos=documentos):
                self.assertEqual(NE.identificar_recurso(documentos)["tipo"], esperado)

    def test_consulta_e_custeio_na_mesma_frase_sao_evidencias_distintas(self):
        r = NE.identificar_recurso([
            ("21", "Os preços foram consultados no SINAPI para a obra financiada com recursos da União"),
            ("78", "Fonte nº 101"),
        ])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"]: e["trecho"] for e in r["evidencias"]}, {
            "21": "obra financiada com recursos da União", "78": "Fonte nº 101",
        })
        self.assertEqual(r["consultas_preco"][0]["trecho"], "Os preços foram consultados no SINAPI")
        r = NE.identificar_recurso([
            ("21", "A obra financiada com recursos da União tem preços consultados no SINAPI"),
            ("78", "Fonte nº 101"),
        ])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual(r["consultas_preco"][0]["trecho"], "preços consultados no SINAPI")

    def test_negativa_de_financiamento_nao_atribui_recursos_a_uniao(self):
        for texto in ("A obra não será financiada pela União", "A obra não é custeada com recursos da União",
                      "A obra não será paga pelo Governo Federal"):
            with self.subTest(texto=texto):
                r = NE.identificar_recurso([("21", texto)])
                self.assertEqual(r["tipo"], "nao_confirmado")
                self.assertEqual([e["tipo"] for e in r["evidencias"]], ["indicio_local"])
                self.assertEqual(NE.identificar_recurso([("21", texto), ("75", "Fonte nº 220")])["tipo"],
                                 "nao_confirmado")
        parcial = NE.identificar_recurso([("21", "A obra não será financiada exclusivamente pela União")])
        self.assertEqual(parcial["tipo"], "nao_confirmado")

    def test_custeio_antes_de_consulta_com_verbo_no_passado(self):
        r = NE.identificar_recurso([
            ("21", "A obra financiada pela União teve os preços consultados no SINAPI"),
            ("78", "Fonte nº 101"),
        ])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"]: e["trecho"] for e in r["evidencias"]}, {
            "21": "A obra financiada pela União", "78": "Fonte nº 101",
        })
        self.assertEqual(r["consultas_preco"][0]["trecho"], "os preços consultados no SINAPI")
        trecho = "Na obra financiada pela União, a equipe consultou os preços no SINAPI"
        r = NE.identificar_recurso([("21", trecho), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"] for e in r["evidencias"]}, {"21", "78"})
        self.assertIn("financiada pela União", r["evidencias"][0]["trecho"])
        self.assertEqual(NE.identificar_recurso([("21", trecho)])["tipo"], "uniao")

    def test_negacao_com_por_recursos_ou_auxiliares_coordenados(self):
        for texto in ("A obra não será financiada por recursos da União",
                      "A obra não foi nem será financiada pela União"):
            with self.subTest(texto=texto):
                r = NE.identificar_recurso([("21", texto)])
                self.assertEqual(r["tipo"], "nao_confirmado")
                self.assertEqual(r["evidencias"], [{"documento": "21", "trecho": texto, "tipo": "indicio_local"}])
                r = NE.identificar_recurso([("21", texto), ("75", "Fonte nº 220")])
                self.assertEqual(r["tipo"], "nao_confirmado")
                self.assertEqual({e["documento"] for e in r["evidencias"]}, {"21", "75"})
        trecho = "A obra não foi, ao que consta, financiada pela União"
        r = NE.identificar_recurso([("21", trecho), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertIn({"documento": "21", "trecho": trecho, "tipo": "a_confirmar"}, r["evidencias"])

    def test_custeio_integral_municipal_conflita_com_as_duas_fontes(self):
        trecho = "A obra será custeada integralmente com recursos municipais"
        self.assertEqual(NE.identificar_recurso([("21", trecho)])["tipo"], "nao_confirmado")
        r = NE.identificar_recurso([("21", trecho), ("75", "Fonte nº 220"), ("78", "Fonte nº 101")])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"] for e in r["evidencias"]}, {"21", "75", "78"})

    def test_exclusividade_municipal_conflita_com_as_duas_fontes(self):
        fontes = [("75", "Fonte nº 220"), ("78", "Fonte nº 101")]
        r = NE.identificar_recurso([("21", "A obra será custeada exclusivamente com recursos municipais"), *fontes])
        self.assertEqual(r["tipo"], "nao_confirmado")
        self.assertEqual({e["documento"] for e in r["evidencias"]}, {"21", "75", "78"})
        misto = NE.identificar_recurso([("21", "A obra será custeada com recursos municipais e da União"), *fontes])
        self.assertEqual(misto["tipo"], "misto")
        misto = NE.identificar_recurso([("21", "Os recursos municipais serão aplicados apenas na obra"), *fontes])
        self.assertEqual(misto["tipo"], "misto")

    def test_referencia_similar_com_periodo_exige_atualizacao_ou_justificativa(self):
        ref = {"parametro": "III", "documento": "Contrato 10", "preco": 80,
               "data": "2026-01-01", "acesso": "2026-12-01"}
        cotacao = {"pesquisa": dict.fromkeys(("I", "II"), "Ausência registrada"), "complementar": ref}
        r = NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")
        self.assertIsNone(r["preco"])
        self.assertEqual(r["situacao"], "pesquisa pendente")
        ref["memoria"] = "R$ 80"
        self.assertIsNone(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"])
        ref["memoria"] = "Sem atualização: a série manteve o mesmo valor no período."
        self.assertIsNone(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"])
        del ref["memoria"]
        ref["data"] = "2026-12-02"
        ref["acesso"] = "2026-12-09"
        self.assertEqual(NE.avaliar_cotacao(cotacao, "2026-12-09", ramo="transportes")["preco"], 80)

    def test_fontes_e_unidade_normalizadas(self):
        origem = {"tipo": "uniao"}
        for tabela in ("I-G", "SUDECAP", "SEINFRA/CE", "SANEAGO"):
            self.assertTrue(NE.divergencia_normativa({"fonte": tabela}, origem))
        self.assertFalse(NE.divergencia_normativa({"fonte": "I-S"}, origem))
        self.assertTrue(NE.verba({"un": "VB.", "descricao": "Mobilização"}))
        self.assertTrue(NE.verba({"descricao": "Mobilização (VB)"}))
        self.assertFalse(NE.verba({"un": "m", "descricao": "Serviço pago com verba federal"}))
        self.assertEqual(NE.classificar_grupo_infra("Terraplanagem"), "transportes")

    def test_referencia_similar_e_indice_dnit_especifico(self):
        ref = {"documento": "Contrato 10", "preco": 80, "data": "2026-11-01", "acesso": "2026-11-01"}
        pesquisa = dict.fromkeys(("I", "II"), "Ausência registrada")
        self.assertEqual(NE._referencia_complementar(ref, "III", pesquisa, None, ramo="transportes"), (80, []))
        ref.update(indice="Índice DNIT - Pavimentação", periodo="11/2026", memoria="R$ 80")
        self.assertEqual(NE._referencia_complementar(ref, "III", pesquisa, None, ramo="transportes"), (80, []))

    def test_ordem_por_ramo_e_origem(self):
        self.assertTrue(NE.ordem({"tipo": "uniao"}, ramo="transportes")["I"].startswith("SICRO até a mediana"))
        self.assertNotIn("GOINFRA", NE.ordem({"tipo": "uniao"}, ramo="transportes")["I"])
        self.assertIn("GOINFRA", NE.ordem({"tipo": "sem_uniao"}, ramo="transportes")["I"])
        self.assertTrue(NE.ordem({"tipo": "uniao"}, ramo="demais")["I"].startswith("SINAPI até a mediana"))
        self.assertIn("GOINFRA", NE.ordem({"tipo": "sem_uniao"}, ramo="demais")["I"])
        self.assertIn("SICRO", NE.ordem({"tipo": "uniao"}, ramo="infraestrutura")["I"])
        self.assertIn("SINAPI", NE.ordem({"tipo": "uniao"}, ramo="infraestrutura")["I"])
        self.assertIn("DNIT", NE.ordem({"tipo": "uniao"}, ramo="transportes")["III"])
        # Edificação civil preservada sem alteração.
        self.assertEqual(NE.ordem({"tipo": "uniao"})["I"], "SINAPI até a mediana")
        self.assertIn("INCC", NE.ordem({"tipo": "uniao"})["III"])

    def test_divergencia_normativa_infra_goinfra_seinfra(self):
        for tipo in ("uniao", "misto", "nao_confirmado"):
            origem = {"tipo": tipo}
            self.assertTrue(NE.divergencia_normativa({"fonte": "GOINFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "GOINFRA_INFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "AGETOP"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "SEINFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"tabela": "C", "codigo": "20-005"}, origem))
            self.assertFalse(NE.divergencia_normativa({"tabela": "C", "codigo": "C01"}, origem))
            self.assertFalse(NE.divergencia_normativa({"fonte": "SICRO"}, origem))
            self.assertFalse(NE.divergencia_normativa({"fonte": "SINAPI"}, origem))
        for ref in ({"fonte": "GOINFRA"}, {"fonte": "SEINFRA"}, {"tabela": "C", "codigo": "20-005"}):
            self.assertFalse(NE.divergencia_normativa(ref, {"tipo": "sem_uniao"}))

    def test_preco_tabela_limita_sicro_e_sinapi_a_mediana(self):
        self.assertEqual(
            NE.preco_tabela({"fonte": "SICRO", "precos": {"onerado": 120}, "mediana": {"onerado": 100}}, "onerado"),
            Decimal("100"),
        )
        self.assertEqual(
            NE.preco_tabela({"fonte": "SINAPI", "precos": {"onerado": 120}, "mediana": {"onerado": 100}}, "onerado"),
            Decimal("100"),
        )

    def test_classificacao_grupo_e_normalizacao_fonte(self):
        self.assertEqual(NE.classificar_grupo_infra("PAVIMENTAÇÃO"), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("L. REC."), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("SINALIZAÇÃO VIÁRIA"), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("GAP "), "demais")
        self.assertEqual(NE.classificar_grupo_infra("DRENAGEM PLUVIAL"), "demais")
        self.assertEqual(NE.classificar_grupo_infra("PRELIMINARES"), "demais")
        self.assertEqual(NE.classificar_grupo_infra("SERVIÇOS DIVERSOS"), "duvida")
        self.assertEqual(NE.normalizar_fonte_infra("DNIT REF."), "SICRO")
        self.assertEqual(NE.normalizar_fonte_infra("AGETOP"), "GOINFRA")
        self.assertEqual(NE.normalizar_fonte_infra("C", "20-005"), "SEINFRA")
        self.assertEqual(NE.normalizar_fonte_infra("C", "C01"), "COMPOSICAO_PROPRIA")

    def test_avaliar_cotacao_transportes_usa_dnit_e_edificacao_mantem_incc(self):
        cot = {
            "pesquisa": {"I": "Sem SICRO", "II": "Sem II"},
            "composicao": "1 m2",
            "justificativa_tecnica": "Serviço específico",
            "complementar": {
                "parametro": "III",
                "preco": 50.0,
                "data": "2026-06-01",
                "acesso": "2026-11-01 10:00",
                "documento": "Contrato 10/2026",
                "indice": "DNIT",
                "periodo": "06/2026 a 11/2026",
                "memoria": "50 * 1,02",
            },
        }
        r_transp = NE.avaliar_cotacao(cot, "2026-12-09", ramo="transportes")
        self.assertEqual(r_transp["preco"], 50.0)
        self.assertEqual(r_transp["alertas"], [])
        r_edif = NE.avaliar_cotacao(cot, "2026-12-09")
        self.assertIsNone(r_edif["preco"])

    def test_aviso_bdi_infra_diferenca_so_iss(self):
        bdi = {
            "onerado": {"normal": 0.22, "parametros": [("Administração Central", 0.04, "normal"), ("ISS", 0.02, "normal")]},
            "desonerado": {"normal": 0.24, "parametros": [("Administração Central", 0.04, "normal"), ("ISS", 0.04, "normal")]},
        }
        avisos = list(NE.aviso_bdi(bdi))
        self.assertEqual(len(avisos), 1)
        self.assertIn("só pelo ISS", avisos[0])


def _modelo_infra_normas(pasta, nome="modelo.xlsx", *, bdi_iss=0.02, tabela_gap="SINAPI REF.",
                         cod_gap="95875", tabela_pav="SICRO REF.", cod_pav="4805751",
                         aba_extra=None, linha_extra=None):
    arq = modelo_completo(pasta)
    wb = openpyxl.load_workbook(arq)
    rs = wb["RESUMO"]
    rs["K20"] = "DATA BASE: DNIT AGOSTO 2026 / SINAPI AGOSTO 2026 - ONERADA"
    rs["F3"], rs["G3"] = "BDI =", 0.22 if bdi_iss == 0.02 else 0.24
    g = wb["GAP "]
    for r in range(10, 16):
        g[f"B{r}"] = tabela_gap
        g[f"C{r}"] = cod_gap
        g[f"E{r}"] = "m"
        g[f"H{r}"] = 10.0
        g[f"I{r}"] = 12.2
    p = wb.create_sheet("PAV ")
    for c, v in zip("ABCDEFGH", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "DT (km)", "QUANT.",
                                 "PREÇO (R$)"]):
        p[f"{c}7"] = v
    p["H8"], p["I8"], p["J8"], p["K8"], p["L7"] = "UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL", "MEMÓRIA"
    p["A10"], p["B10"], p["C10"], p["D10"], p["E10"] = "1.1", tabela_pav, cod_pav, "CBUQ", "t"
    p["G10"], p["H10"], p["I10"], p["J10"], p["L10"] = "='L. REC.'!F17", 200.0, 244.0, 48800.0, "Da L. REC."
    bdi_ws = wb.create_sheet("BDI")
    bdi_ws.append(["Componente", "Percentual"])
    bdi_ws.append(["Administração Central", 0.04])
    bdi_ws.append(["Lucro", 0.06])
    bdi_ws.append(["ISS", bdi_iss])
    if aba_extra:
        ex = wb.create_sheet(aba_extra)
        for c, v in zip("ABCDEFGH", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "DT (km)", "QUANT.",
                                     "PREÇO (R$)"]):
            ex[f"{c}7"] = v
        ex["H8"], ex["I8"], ex["J8"], ex["K8"], ex["L7"] = "UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL", "MEMÓRIA"
        if linha_extra:
            for col, val in linha_extra.items():
                ex[f"{col}10"] = val
    destino = Path(pasta) / nome
    wb.save(destino)
    wb.close()
    return destino


class TestMontagemInfraNormas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(M, "pasta_obra", lambda dig: self.p / "obra" / dig),
            mock.patch.object(M, "recalcular", side_effect=lambda x: x),
            mock.patch.object(M, "total_geral", return_value=50000.0),
            mock.patch("sei_orcamento.conferir", return_value={"achados": []}),
        ]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in reversed(self.patches):
            pt.stop()
        self.tmp.cleanup()

    def _mods(self, **kw):
        mods = {}
        for papel in M.PAPEIS:
            d = self.p / papel
            d.mkdir(exist_ok=True)
            iss = 0.02 if papel == "onerado" else kw.pop("iss_desonerado", 0.02)
            mods[papel] = _modelo_infra_normas(d, bdi_iss=iss, **kw)
        return mods

    def test_conversao_separa_modelos_homonimos(self):
        entradas = {papel: self.p / papel / "Orcamento.xls" for papel in M.PAPEIS}

        def converter(origem, pasta):
            saida = pasta / "Orcamento.xlsx"
            saida.write_text(origem.parent.name)
            return saida

        with mock.patch.object(M, "_para_xlsx_modelo", side_effect=converter):
            convertidos = M._converter_modelos(entradas, self.p)
        for papel, arquivo in convertidos.items():
            self.assertEqual(arquivo.read_text(), papel)

    def test_bdi_dos_quadros_laterais_usa_as_taxas_adotadas(self):
        planilhas = {}
        for regime, bdi in (("onerado", 0.22), ("desonerado", 0.24)):
            with closing(openpyxl.Workbook()) as wb:
                wb.active.title = "RESUMO"
                wb.active.append(["BDI =", bdi])
                ws = wb.create_sheet("BDI")
                ws.append([None, "BDI Onerado", None, None, None, "BDI Desonerado"])
                ws.append([None, "Parcela", "Médio", "Adotado", None, "Parcela", "Médio", "Adotado"])
                ws.append([None, "Administração Central", 0.04, 0.04, None, "Administração Central", 0.04, 0.04])
                ws.append([None, "ISS", 0.03, 0.02, None, "ISS", 0.03, 0.04])
                planilhas[regime] = self.p / f"{regime}.xlsx"
                wb.save(planilhas[regime])
        dados = M._bdi_regimes_modelos(planilhas)
        self.assertEqual(len(list(NE.aviso_bdi(dados))), 1)

    def test_edicao_conflitante_e_decisao_antiga_sem_motivo(self):
        mods = self._mods()
        with closing(openpyxl.load_workbook(mods["onerado"])) as wb:
            wb["GAP "]["K2"] = "DATA BASE: SINAPI JUNHO/2026"
            wb["RESUMO"]["K3"] = "DATA BASE: SINAPI AGOSTO/2026"
            wb.save(mods["onerado"])
        dados = {"ultimas_edicoes": {"SINAPI": "2026-10"}}
        id_ = "edicao-SINAPI-2026-06-2026-10"
        r = M.preencher(mods["onerado"], lev_completo(), self.p / "R1.xlsx", "Rua", "onerado",
                        info=dados, decisoes=[{"id": id_, "decisao": "manter"}])
        self.assertTrue(any("competências conflitantes" in a for a in r["alertas"]))
        self.assertFalse(any("o item não existe" in a and id_ in a for a in r["alertas"]))
        self.assertEqual(next(d for d in r["decididos"] if d["id"] == id_)["decisao"], "a decidir")
        self.assertEqual(r["edicoes_efetivas"]["SINAPI"], "2026-10")

    def test_mapa_preserva_modelo_devolucao_e_ignora_quantidade_zero(self):
        mods = self._mods(aba_extra="DRENAGEM",
                          linha_extra={"A": "9.1", "D": "Item ativo", "E": "m", "G": 2})
        with closing(openpyxl.load_workbook(mods["onerado"])) as wb:
            wb.create_sheet("Mapa")["F2"] = 45
            ws = wb["DRENAGEM"]
            ws["H10"] = "=Mapa!F2"
            ws["A11"], ws["D11"], ws["E11"], ws["G11"] = "9.2", "Item zero", "m", "=2-2"
            ws["A12"], ws["D12"], ws["E12"] = "9.3", "Subtotal", "-"
            wb.save(mods["onerado"])
        alvo = self.p / "r1.xlsx"
        dados = {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}
        r = M.preencher(mods["onerado"], lev_completo(), alvo, "Rua", "onerado", info=dados)
        self.assertIn("cot-DRENAGEM-9.1", r["cotacoes"])
        self.assertNotIn("cot-DRENAGEM-9.2", r["cotacoes"])
        self.assertNotIn("cot-DRENAGEM-9.3", r["cotacoes"])
        with closing(openpyxl.load_workbook(alvo)) as wb:
            ws = wb["Mapa de cotações"]
            linha = next(c.row for c in ws["A"] if c.value == "cot-DRENAGEM-9.1")
            ws.cell(linha, NE.titulos_mapa().index("Fornecedor 1") + 1, "Fornecedor aprovado")
            self.assertEqual(wb["Mapa"]["F2"].value, 45)
            self.assertEqual(wb["DRENAGEM"]["H10"].value, "=Mapa!F2")
            wb.save(alvo)
        r2 = M.preencher(alvo, lev_completo(), self.p / "r2.xlsx", "Rua", "onerado", info=dados)
        self.assertEqual(r2["cotacoes"]["cot-DRENAGEM-9.1"]["fornecedores"][0]["fornecedor"], "Fornecedor aprovado")

    def test_devolucao_de_tubo_com_operador_oposto_reabre_cotacao(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo para pressão ≤ 10 bar", "E": "m", "G": 2,
        })["onerado"]
        info = {"origem_recurso": {"tipo": "uniao"}}
        r1, r2 = self.p / "r1.xlsx", self.p / "r2.xlsx"
        M.preencher(modelo, lev_completo(), r1, "Rua", "onerado", info=info)
        with closing(openpyxl.load_workbook(r1)) as wb:
            ws = wb["Mapa"]
            linha = next(c.row for c in ws["A"] if c.value == "cot-DRENAGEM-9.1")
            ws.cell(linha, NE.titulos_mapa().index("Fornecedor 1") + 1, "Proposta para pressão baixa")
            wb["DRENAGEM"]["D10"] = "Tubo para pressão ≥ 10 bar"
            wb.save(r1)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        self.assertFalse(r["cotacoes"]["cot-DRENAGEM-9.1"].get("fornecedores"))

    def test_itens_repetidos_tem_cotacoes_distintas_e_reabrem_pesquisa_legada(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        info = {"data_edital": "2026-12-01"}
        antiga, nova, devolvida, revisada = (self.p / f"{n}.xlsx" for n in ("antiga", "nova", "devolvida", "revisada"))
        r1 = M.preencher(modelo, lev_completo(), antiga, "Rua", "onerado", info=info)
        pesquisa = {
            "pesquisa": dict.fromkeys(NE.PARAMETROS, "Consulta documentada"),
            "composicao": "1 m", "justificativa_tecnica": "Tubo de 300 mm",
            "fornecedores": [{"fornecedor": f"Proposta {i}", "preco": 80, "data": "2026-10-01",
                              "documento": f"Proposta {i}", "justificativa": "Fornecedor local"} for i in range(3)],
        }
        r1["cotacoes"]["cot-DRENAGEM-9.1"].update(pesquisa)
        with closing(openpyxl.load_workbook(antiga)) as wb:
            del wb["Mapa"]
            NE.escrever_mapa(wb, r1["cotacoes"])
            ws = wb["DRENAGEM"]
            ws["A11"], ws["D11"], ws["E11"], ws["G11"] = "9.1", "Caixa de inspeção", "un", 1
            wb.save(antiga)
            del wb["Mapa"]
            wb.save(modelo)
        for entrada, saida in ((modelo, nova), (antiga, devolvida)):
            with self.subTest(entrada=entrada.name):
                r = M.preencher(entrada, lev_completo(), saida, "Rua", "onerado", info=info)
                cotacoes = {c["especificacao"]: c for c in r["cotacoes"].values()
                            if c["id"].startswith("cot-DRENAGEM-")}
                self.assertEqual(set(cotacoes), {"Tubo DN 300", "Caixa de inspeção"})
                self.assertNotEqual(cotacoes["Tubo DN 300"]["servicos"], cotacoes["Caixa de inspeção"]["servicos"])
                for c in cotacoes.values():
                    self.assertIsNone(c["preco"])
                    self.assertEqual(c["situacao"], "pesquisa pendente")
                if entrada == antiga:
                    self.assertTrue(any("a confirmar" in aviso and "DRENAGEM!A10" in aviso and "DRENAGEM!A11" in aviso
                                        for aviso in r["alertas"]))
        cotacoes["Tubo DN 300"].update(pesquisa)
        with closing(openpyxl.load_workbook(devolvida)) as wb:
            self.assertTrue(any("Proposta 0" in row for row in wb["Histórico de cotações"].values))
            del wb["Mapa"]
            NE.escrever_mapa(wb, r["cotacoes"])
            wb.save(devolvida)
        r = M.preencher(devolvida, lev_completo(), revisada, "Rua", "onerado", info=info)
        self.assertEqual(r["cotacoes"][cotacoes["Tubo DN 300"]["id"]]["preco"], 80)
        self.assertIsNone(r["cotacoes"][cotacoes["Caixa de inspeção"]["id"]]["preco"])

    def test_itens_repetidos_exigem_decisoes_de_fonte_individuais(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        with closing(openpyxl.load_workbook(modelo)) as wb:
            for col, valor in {"A": "9.1", "B": "I-G", "C": "301", "D": "Caixa de inspeção", "E": "un", "G": 1}.items():
                wb["DRENAGEM"][f"{col}11"] = valor
            wb.save(modelo)
        legada = {"id": "norma:fonte:DRENAGEM:9.1", "decisao": "manter", "justificativa": "Vistoria do tubo"}
        info = {"origem_recurso": {"tipo": "uniao"}}
        saida = self.p / "revisao.xlsx"
        r = M.preencher(modelo, lev_completo(), saida, "Rua", "onerado", info=info, decisoes=[legada])
        decisoes = r["divergencias_normativas"]
        self.assertEqual(len({d["id"] for d in decisoes}), 2)
        self.assertTrue(all(d["decisao"] == "a decidir" and not d["justificativa"] for d in decisoes))
        self.assertTrue(any("a confirmar" in a and "DRENAGEM!A10" in a and "DRENAGEM!A11" in a for a in r["alertas"]))
        self.assertEqual(r["decisoes_normativas_historicas"], [legada])

        tubo = next(d for d in decisoes if "Tubo" in d["descricao"])
        r = M.preencher(modelo, lev_completo(), saida, "Rua", "onerado",
                        info=info, decisoes=[legada, {**legada, "id": tubo["id"]}])
        tubo, caixa = r["divergencias_normativas"]
        self.assertEqual((tubo["decisao"], tubo["justificativa"]), ("manter", "Vistoria do tubo"))
        self.assertEqual((caixa["decisao"], caixa["justificativa"]), ("a decidir", None))

    def test_resultado_preserva_decisoes_dos_dois_servicos_e_a_legada_no_historico(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })
        with closing(openpyxl.load_workbook(mods["onerado"])) as wb:
            for col, valor in {"A": "9.1", "B": "I-G", "C": "301", "D": "Caixa de inspeção", "E": "un", "G": 1}.items():
                wb["DRENAGEM"][f"{col}11"] = valor
            wb.save(mods["onerado"])
        with closing(openpyxl.load_workbook(mods["desonerado"])) as wb:
            for col, valor in {"C": "301", "D": "Caixa de inspeção", "E": "un", "G": 1}.items():
                wb["DRENAGEM"][f"{col}10"] = valor
            wb.save(mods["desonerado"])
        legada = {"id": "norma:fonte:DRENAGEM:9.1", "decisao": "manter", "justificativa": "Vistoria do tubo"}
        args = {"lev": lev_completo(), "decisoes": [legada], "origem_recurso": {"tipo": "uniao"}}
        numero = "23.18.000001744-2"
        r = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        decisoes = [d for d in r["decididos"] if d["id"].startswith(legada["id"])]
        self.assertEqual(len(decisoes), 2)
        self.assertTrue(all(d["decisao"] == "a decidir" for d in decisoes))
        self.assertEqual(r["decisoes_normativas_historicas"], [legada])
        caixa_id = next(d["id"] for d in decisoes if "Caixa" in d["descricao"])
        with closing(openpyxl.load_workbook(r["planilhas"]["desonerado"])) as wb:
            caixa = next(row for row in wb["DECISÕES"].values if row[1] == caixa_id)
            self.assertEqual(caixa[6], "a decidir")

        # A justificativa antiga continua sem vínculo depois de retirar a linha do tubo.
        finais = {**mods, "onerado": mods["desonerado"]}
        r = M.montar_orcamento(numero, [], finais, "Rua", 2, **args)
        caixa, = [d for d in r["decididos"] if d["id"].startswith(legada["id"])]
        self.assertEqual((caixa["id"], caixa["decisao"]), (caixa_id, "a decidir"))

    def test_decisao_de_fonte_de_item_unico_nao_passa_ao_servico_substituto(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })
        numero = "23.18.000001744-2"
        args = {"lev": lev_completo(), "origem_recurso": {"tipo": "uniao"}}
        r1 = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        tubo, = r1["divergencias_normativas"]
        decisao = {"id": tubo["id"], "rev": 1, "decisao": "manter", "justificativa": "Vistoria do tubo"}
        r2 = M.montar_orcamento(numero, [], mods, "Rua", 2, decisoes=[decisao], **args)
        self.assertEqual(r2["divergencias_normativas"][0]["justificativa"], decisao["justificativa"])
        for modelo in mods.values():
            with closing(openpyxl.load_workbook(modelo)) as wb:
                wb["DRENAGEM"]["D10"], wb["DRENAGEM"]["E10"] = "Caixa de inspeção", "un"
                wb.save(modelo)
        r3 = M.montar_orcamento(numero, [], mods, "Rua", 3, decisoes=[decisao], **args)
        caixa, = r3["divergencias_normativas"]
        self.assertNotEqual(caixa["id"], tubo["id"])
        self.assertEqual((caixa["decisao"], caixa["justificativa"]), ("a decidir", None))

    def test_mesma_descricao_com_codigos_distintos_entre_regimes_tem_decisoes_proprias(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo de concreto", "E": "m", "G": 2,
        })
        numero = "23.18.000001744-2"
        args = {"lev": lev_completo(), "origem_recurso": {"tipo": "uniao"}}
        r1 = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        tubo, = r1["divergencias_normativas"]
        decisao = {"id": tubo["id"], "rev": 1, "decisao": "manter", "justificativa": "Código 300 vistoriado"}
        with closing(openpyxl.load_workbook(mods["desonerado"])) as wb:
            wb["DRENAGEM"]["C10"] = "600"
            wb.save(mods["desonerado"])
        r2 = M.montar_orcamento(numero, [], mods, "Rua", 2, decisoes=[decisao], **args)
        self.assertEqual(len(r2["divergencias_normativas"]), 2)
        for papel, esperado in (("onerado", "manter"), ("desonerado", "a decidir")):
            with closing(openpyxl.load_workbook(r2["planilhas"][papel])) as wb:
                linha, = [row for row in wb["DECISÕES"].values if str(row[1]).startswith("norma:fonte:DRENAGEM:9.1")]
                self.assertEqual(linha[6], esperado)
                self.assertIn(papel, linha[0])
                self.assertIn("DRENAGEM!A10", linha[0])

    def test_troca_da_base_de_precos_reabre_decisao_de_fonte(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "SEINFRA base SINAPI", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })
        numero = "23.18.000001744-2"
        args = {"lev": lev_completo(), "origem_recurso": {"tipo": "uniao"}}
        r1 = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        anterior, = r1["divergencias_normativas"]
        decisao = {"id": anterior["id"], "rev": 1, "decisao": "manter", "justificativa": "Preço da base SINAPI"}
        for modelo in mods.values():
            with closing(openpyxl.load_workbook(modelo)) as wb:
                wb["DRENAGEM"]["B10"] = "SEINFRA base GOINFRA"
                wb.save(modelo)
        r2 = M.montar_orcamento(numero, [], mods, "Rua", 2, decisoes=[decisao], **args)
        atual, = r2["divergencias_normativas"]
        self.assertNotEqual(atual["id"], anterior["id"])
        self.assertEqual((atual["decisao"], atual["justificativa"]), ("a decidir", None))
        self.assertEqual(r2["decisoes_normativas_historicas"], [decisao])

    def test_decisao_legada_so_reaplica_com_identidade_da_revisao_de_origem(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo de concreto", "E": "m", "G": 2,
        })
        numero = "23.18.000001744-2"
        args = {"lev": lev_completo(), "origem_recurso": {"tipo": "uniao"}}
        r1 = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        legada = {"id": "norma:fonte:DRENAGEM:9.1", "rev": 1, "decisao": "manter",
                  "justificativa": "Código 300 vistoriado"}
        publicado = Path(r1["planilhas"]["onerado"]).with_name("resultado.json")
        for item in r1["decididos"]:
            if item["id"] == r1["divergencias_normativas"][0]["id"]:
                item["id"] = legada["id"]
        publicado.write_text(json.dumps(r1), encoding="utf-8")
        r2 = M.montar_orcamento(numero, [], mods, "Rua", 2, decisoes=[legada], **args)
        self.assertEqual(r2["divergencias_normativas"][0]["justificativa"], legada["justificativa"])
        for papel in ("onerado", "desonerado"):
            with closing(openpyxl.load_workbook(mods[papel])) as wb:
                wb["DRENAGEM"]["C10"] = "600"
                wb.save(mods[papel])
        r3 = M.montar_orcamento(numero, [], mods, "Rua", 3, decisoes=[legada], **args)
        item, = r3["divergencias_normativas"]
        self.assertEqual((item["decisao"], item["justificativa"]), ("a decidir", None))
        self.assertEqual(r3["decisoes_normativas_historicas"], [legada])
        self.assertTrue(any("a confirmar" in a and "DRENAGEM!A10 (onerado)" in a
                            and "DRENAGEM!A10 (desonerado)" in a for a in r3["alertas"]))

    def test_decisao_legada_reabre_com_hashes_ausentes_invalidos_ou_descricao_contraditoria(self):
        mods = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Caixa de inspeção", "E": "un", "G": 2,
        })
        numero = "23.18.000001744-2"
        args = {"lev": lev_completo(), "origem_recurso": {"tipo": "uniao"}}
        r1 = M.montar_orcamento(numero, [], mods, "Rua", 1, **args)
        legada = {"id": "norma:fonte:DRENAGEM:9.1", "rev": 1, "decisao": "manter",
                  "justificativa": "Vistoria do tubo"}
        publicado = Path(r1["planilhas"]["onerado"]).with_name("resultado.json")
        caixa, = r1["divergencias_normativas"]
        decisoes = [d for d in r1["decididos"] if d["id"] != caixa["id"]]
        for rev, (caso, hashes, descricao) in enumerate((
                ("ausentes", None, "Tubo DN 300"),
                ("ausentes com descrição igual", None, "Caixa de inspeção"),
                ("inválidos", {**r1["hashes_planilhas"], "onerado": "0" * 64}, "Caixa de inspeção"),
                ("íntegros com contradição", r1["hashes_planilhas"], "Tubo DN 300"),
        ), start=2):
            with self.subTest(hashes=caso):
                registro = {**r1, "decididos": [*decisoes, {**legada, "descricao": f"DRENAGEM item 9.1 — {descricao}"}]}
                if hashes is None:
                    del registro["hashes_planilhas"]
                else:
                    registro["hashes_planilhas"] = hashes
                publicado.write_text(json.dumps(registro), encoding="utf-8")
                resultado = M.montar_orcamento(numero, [], mods, "Rua", rev, decisoes=[legada], **args)
                atual, = resultado["divergencias_normativas"]
                self.assertEqual((atual["decisao"], atual["justificativa"]), ("a decidir", None))
                self.assertEqual(resultado["decisoes_normativas_historicas"], [legada])
                self.assertTrue(any("a confirmar" in a and "DRENAGEM!A10 (onerado)" in a
                                    and "DRENAGEM!A10 (desonerado)" in a for a in resultado["alertas"]))

    def test_montagem_e_revisao_publicam_assinatura_dos_dados_efetivamente_usados(self):
        mods = self._mods()
        numero, dig = "23.18.000001744-2", "23180000017442"
        iniciais = {"info": {"largura_vala": 1.20}, "decisoes": []}
        novos = {"info": {"largura_vala": 2.40}, "decisoes": [
            {"id": "art-orcamento", "decisao": "manter", "justificativa": "ART apresentada"},
        ]}
        M.gravar_estado_obra(dig, iniciais)
        preencher = M.preencher
        usados = []

        def mudar_apos_primeira_planilha(*args, **kwargs):
            usados.append((kwargs["info"]["largura_vala"], kwargs["decisoes"]))
            if len(usados) == 1:
                M.gravar_estado_obra(dig, {**M.estado_obra(dig), **novos})
            return preencher(*args, **kwargs)

        with mock.patch.object(M, "preencher", side_effect=mudar_apos_primeira_planilha):
            montagem = M.montar_orcamento(numero, [], mods, "Rua", 1, lev=lev_completo())
        revisao = M.revisar(numero, [], lev=lev_completo())
        self.assertEqual(usados, [(1.20, [])] * len(M.PAPEIS))
        for resultado, dados in ((montagem, iniciais), (revisao, novos)):
            publicado = Path(resultado["planilhas"]["onerado"]).with_name("resultado.json")
            self.assertEqual(json.loads(publicado.read_text())["infra_aplicado"], M.assinatura_dados_infra(**dados))

    def test_devolucao_preserva_edicao_de_cotacao_com_id_explicito(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        cot = {"id": "cot-tubo", "tipo": "servico", "especificacao": "Tubo DN 300", "un": "m",
               "servicos": ["DRENAGEM item 9.1"], "referencia": {"codigo": "300"}}
        info = {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "cotacoes": [cot]}
        r1, r2 = self.p / "r1.xlsx", self.p / "r2.xlsx"
        M.preencher(modelo, lev_completo(), r1, "Rua", "onerado", info=info)
        with closing(openpyxl.load_workbook(r1)) as wb:
            ws = wb["Mapa"]
            linha = next(c.row for c in ws["A"] if c.value == "cot-tubo")
            ws.cell(linha, NE.titulos_mapa().index("Fornecedor 1") + 1, "Fornecedor revisado")
            wb.save(r1)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        self.assertEqual(r["cotacoes"]["cot-tubo"].get("fornecedores"), [{"fornecedor": "Fornecedor revisado"}])
        for alteracao in ({"referencia": {"codigo": "600"}}, {"servicos": ["DRENAGEM item 9.2"]}):
            with self.subTest(alteracao=alteracao):
                dados = {**info, "cotacoes": [{**cot, **alteracao}]}
                r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=dados)
                self.assertFalse(r["cotacoes"]["cot-tubo"].get("fornecedores"))
        with closing(openpyxl.load_workbook(r1)) as wb:
            wb["DRENAGEM"]["D10"] = "Tubo DN 600"
            wb.save(r1)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        self.assertFalse(r["cotacoes"]["cot-tubo"].get("fornecedores"))

    def test_cotacao_explicita_reabre_com_um_vinculo_nao_resolvido(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        cot = {"id": "cot-tubo", "tipo": "servico", "especificacao": "Tubo", "un": "m",
               "servicos": ["DRENAGEM item 9.1", "DRENAGEM!A3"],
               "fornecedores": [{"fornecedor": "Fornecedor da configuração"}]}
        info = {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "cotacoes": [cot]}
        r1, r2 = self.p / "r1.xlsx", self.p / "r2.xlsx"
        M.preencher(modelo, lev_completo(), r1, "Rua", "onerado", info=info)
        with closing(openpyxl.load_workbook(r1)) as wb:
            ws = wb["Mapa"]
            linha = next(c.row for c in ws["A"] if c.value == "cot-tubo")
            ws.cell(linha, NE.titulos_mapa().index("Fornecedor 1") + 1, "Fornecedor anterior")
            wb.save(r1)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        atual = r["cotacoes"]["cot-tubo"]
        self.assertFalse(atual.get("fornecedores"))
        self.assertIsNone(atual["preco"])
        self.assertTrue(any("DRENAGEM!A3" in aviso for aviso in atual["alertas"]))

    def test_mapa_reabre_cotacao_explicita_quando_editam_servicos(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "B": "I-G", "C": "300", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        vinculo = "DRENAGEM item 9.1"
        cot = {"id": "cot-tubo", "tipo": "servico", "especificacao": "Tubo", "un": "m",
               "servicos": [vinculo], "pesquisa": dict.fromkeys(("I", "II"), "Ausência registrada"),
               "complementar": {"parametro": "III", "documento": "Contrato 10", "preco": 80,
                                "data": "2026-12-01", "acesso": "2026-12-09"}}
        info = {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "cotacoes": [cot]}
        r1, devolvida, r2 = (self.p / f"{nome}.xlsx" for nome in ("r1", "devolvida", "r2"))
        r = M.preencher(modelo, lev_completo(), r1, "Rua", "onerado", info=info)
        self.assertEqual(r["cotacoes"]["cot-tubo"]["preco"], 80)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        self.assertEqual(r["cotacoes"]["cot-tubo"]["preco"], 80)
        for servicos, vinculo_editado in ((f"{vinculo}, DRENAGEM!A99", "DRENAGEM!A99"),
                                          (f"{vinculo}, DRENAGEM!A10", "DRENAGEM!A10"),
                                          (None, vinculo)):
            with self.subTest(servicos=servicos), closing(openpyxl.load_workbook(r1)) as wb:
                ws = wb["Mapa"]
                linha = next(c.row for c in ws["A"] if c.value == "cot-tubo")
                ws.cell(linha, NE.titulos_mapa().index("Serviços") + 1).value = servicos
                wb.save(devolvida)
                r = M.preencher(devolvida, lev_completo(), r2, "Rua", "onerado", info=info)
                atual = r["cotacoes"]["cot-tubo"]
                self.assertIsNone(atual["preco"])
                self.assertEqual(atual["situacao"], "pesquisa pendente")
                self.assertTrue(any(vinculo_editado in aviso for aviso in atual["alertas"]))
                with closing(openpyxl.load_workbook(r2)) as revisao:
                    self.assertIn("Histórico de cotações", revisao.sheetnames)

    def test_mapa_reabre_pesquisa_automatica_quando_editam_servicos(self):
        modelo = self._mods(aba_extra="DRENAGEM", linha_extra={
            "A": "9.1", "D": "Tubo DN 300", "E": "m", "G": 2,
        })["onerado"]
        info = {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}
        id_ = "cot-DRENAGEM-9.1"
        r1, devolvida, r2 = (self.p / f"{nome}.xlsx" for nome in ("r1", "devolvida", "r2"))
        r = M.preencher(modelo, lev_completo(), r1, "Rua", "onerado", info=info)
        r["cotacoes"][id_].update(
            pesquisa=dict.fromkeys(("I", "II"), "Ausência registrada"),
            complementar={"parametro": "III", "documento": "Contrato 10", "preco": 80,
                          "data": "2026-12-01", "acesso": "2026-12-09"})
        with closing(openpyxl.load_workbook(r1)) as wb:
            del wb["Mapa"]
            NE.escrever_mapa(wb, r["cotacoes"])
            wb.save(r1)
            ws = wb["Mapa"]
            linha = next(c.row for c in ws["A"] if c.value == id_)
            coluna = NE.titulos_mapa().index("Serviços") + 1
            ws.cell(linha, coluna).value = "DRENAGEM!A99"
            wb.save(devolvida)
        r = M.preencher(r1, lev_completo(), r2, "Rua", "onerado", info=info)
        self.assertEqual(r["cotacoes"][id_]["preco"], 80)
        r = M.preencher(devolvida, lev_completo(), r2, "Rua", "onerado", info=info)
        atual = r["cotacoes"][id_]
        self.assertIsNone(atual["preco"])
        self.assertEqual(atual["situacao"], "pesquisa pendente")
        self.assertTrue(any("DRENAGEM!A99" in aviso for aviso in atual["alertas"]))
        with closing(openpyxl.load_workbook(r2)) as revisao:
            self.assertIn("Histórico de cotações", revisao.sheetnames)

    def test_mapa_devolve_quatro_fornecedores_e_referencia(self):
        from sei_planilha_edificacao import _pesquisa_devolvida

        fornecedores = [{"fornecedor": f"Fornecedor {i}", "preco": 100 + i} for i in range(4)]
        cot = {"tipo": "servico", "especificacao": "Tubo", "un": "m", "referencia_item": "DN 300",
               "fornecedores": fornecedores, "complementar": {"decisao_atualizacao": "manter"}}
        with closing(openpyxl.Workbook()) as wb:
            NE.escrever_mapa(wb, {"cot-tubo": cot})
            cabecalho, row = list(wb["Mapa"].values)
        self.assertEqual(row[cabecalho.index(NE.REFERENCIA_MAPA_INFRA)], "DN 300")
        self.assertIn("Fornecedor 4", cabecalho)
        editados = _pesquisa_devolvida(row, "cot-tubo", referencia_infra=True, decisao_referencia=True)
        self.assertEqual(editados["fornecedores"], fornecedores)
        self.assertEqual(editados["complementar"]["decisao_atualizacao"], "manter")

    def test_mapa_nao_reutiliza_cotacao_quando_muda_identidade(self):
        mods = self._mods(aba_extra="DRENAGEM",
                          linha_extra={"A": "9.1", "B": "I-G", "C": "300",
                                       "D": "Tubo DN 300", "E": "m", "G": 2})
        info = {"origem_recurso": {"tipo": "uniao"}, "data_edital": "2026-12-01"}
        id_ = "cot-DRENAGEM-9.1"
        alvo = self.p / "r1.xlsx"
        r1 = M.preencher(mods["onerado"], lev_completo(), alvo, "Rua", "onerado", info=info)
        cotacao = r1["cotacoes"][id_]
        cotacao.update(pesquisa=dict.fromkeys(NE.PARAMETROS, "Consulta documentada"),
                       composicao="1 m", justificativa_tecnica="Tubo de 300 mm",
                       fornecedores=[{"fornecedor": f"Fornecedor {i}", "preco": 100 + i,
                                      "data": "2026-10-01", "documento": f"Proposta {i}",
                                      "justificativa": "Fornecedor local"} for i in range(3)])
        for coluna, novo, regime in (("D", "Tubo DN 600", "onerado"), ("C", "600", "onerado"),
                                      ("E", "un", "onerado"), ("D", "Tubo DN 300", "desonerado")):
            with self.subTest(coluna=coluna, regime=regime), closing(openpyxl.load_workbook(alvo)) as wb:
                del wb["Mapa"]
                NE.escrever_mapa(wb, r1["cotacoes"])
                wb["DRENAGEM"][f"{coluna}10"] = novo
                devolvida = self.p / "devolvida.xlsx"
                wb.save(devolvida)
                saida = self.p / "r2.xlsx"
                r2 = M.preencher(devolvida, lev_completo(), saida, "Rua", regime, info=info)
                atual = r2["cotacoes"][id_]
                self.assertFalse(atual.get("fornecedores"))
                self.assertIsNone(atual["preco"])
                self.assertIsNone(atual.get("justificativa_tecnica"))
                with closing(openpyxl.load_workbook(saida)) as revisada:
                    historico = list(revisada["Histórico de cotações"].values)
                    self.assertTrue(any("Fornecedor 0" in row and "Tubo DN 300" in row for row in historico))

    def test_jpr_e_resultado_incluem_fonte_exclusiva_do_desonerado(self):
        mods = self._mods()
        with closing(openpyxl.load_workbook(mods["desonerado"])) as wb:
            wb["PAV "]["B10"], wb["PAV "]["C10"], wb["PAV "]["G10"] = "I-G", "123", 10
            wb.save(mods["desonerado"])
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "Rua", 1, lev=lev_completo(),
                              origem_recurso={"tipo": "uniao"})
        self.assertIn("norma:fonte:PAV:1.1", {d["id"].split("@", 1)[0] for d in r["divergencias_normativas"]})
        self.assertEqual(next(c for c in r["cotacoes"] if c["id"] == "cot-PAV-1.1")["regimes"], ["desonerado"])
        jpr = Path(r["justificativa_preco_referencial"]).read_text()
        self.assertIn("PAV item 1.1", jpr)
        self.assertIn("Regimes: desonerado", jpr)

    def test_regra_maxima_municipal_fontes_na_ordem_nao_muda_numeros(self):
        mods = self._mods()
        lv = lev_completo()
        base_saida = self.p / "base.xlsx"
        M.preencher(mods["onerado"], lv, base_saida, "RUA X", "onerado")
        wb_base = openpyxl.load_workbook(base_saida)

        M.gravar_estado_obra("23180000017442", {
            "info": {
                "recurso_informado": "municipal", "municipal_pelo_formulario": True,
                "origem_recurso": {"evidencias": [{"tipo": "indicio_local", "documento": "078", "trecho": "Fonte 101"}]},
                "ultimas_edicoes": {"SINAPI": "2026-08", "SICRO": "2026-08"},
            }
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lv)
        wb_novo = openpyxl.load_workbook(r["planilhas"]["onerado"])
        for aba_nome in ("L. GAP ", "L. REC.", "RECUPERAÇÃO ", "GAP ", "PAV "):
            self.assertEqual(list(wb_novo[aba_nome].values), list(wb_base[aba_nome].values), aba_nome)
        self.assertIn("Mapa", wb_novo.sheetnames)
        self.assertEqual(r["classificacao_grupos"]["GAP"], "demais")
        self.assertEqual(r["classificacao_grupos"]["PAV"], "transportes")
        self.assertEqual(r["divergencias_normativas"], [])
        self.assertTrue(any(d["id"] == "art-orcamento" for d in r["decididos"]))
        self.assertFalse(any(d["id"].startswith("edicao-") for d in r["decididos"]))
        jpr = Path(r["justificativa_preco_referencial"])
        self.assertTrue(jpr.is_file())
        txt = jpr.read_text(encoding="utf-8")
        for trecho in ("sem uniao", "Fonte 101", "SICRO", "SINAPI", "Declaração de compatibilidade"):
            self.assertIn(trecho, txt)

        vistos = []
        with mock.patch("sei_orcamento.exportar_pdf",
                        side_effect=lambda x, s: vistos.append(openpyxl.load_workbook(x).sheetnames) or Path(s)):
            M.pdfs(Path(r["planilhas"]["onerado"]).parent, r["planilhas"])
        self.assertTrue(vistos and all("Mapa" not in n and "DECISÕES" not in n for n in vistos))

    def test_uniao_misto_nao_confirmado_bloqueiam_goinfra_e_seinfra(self):
        for tipo in ("uniao", "misto", "nao_confirmado"):
            with self.subTest(tipo=tipo):
                mods = self._mods(tabela_gap="GOINFRA REF.", cod_gap="41811", tabela_pav="C", cod_pav="20-005")
                M.gravar_estado_obra("23180000017442", {
                    "info": {"origem_recurso": {"tipo": tipo, "matriz_riscos": ["099"]}},
                })
                r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
                divs = r["divergencias_normativas"]
                self.assertGreaterEqual(len(divs), 2)
                self.assertTrue(all(NE.AVISO_UNIAO in d["motivo"] for d in divs))
                ids = {d["id"] for d in r["decididos"]}
                self.assertIn("matriz-riscos", ids)
                if tipo == "nao_confirmado":
                    self.assertNotIn("origem-recurso", ids)
                    self.assertIn(f"[onerado] {NE.AVISO_ORIGEM_NAO_CONFIRMADA}", r["alertas"])
                    self.assertIn(NE.AVISO_ORIGEM_NAO_CONFIRMADA,
                                  Path(r["justificativa_preco_referencial"]).read_text(encoding="utf-8"))
                if tipo == "misto":
                    self.assertIn("recurso-misto", ids)
                self.assertGreaterEqual(r["cotacoes_abertas"], 2)

    def test_grupo_duvidoso_e_verba_proibida_vao_para_decisoes(self):
        mods = self._mods(aba_extra="SERVIÇOS DIVERSOS",
                          linha_extra={"A": "9.1", "B": "SINAPI", "C": "99", "D": "Verba para apoio", "E": "vb", "G": 1, "H": 100, "I": 122, "J": 122})
        M.gravar_estado_obra("23180000017442", {"info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}})
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        self.assertEqual(r["classificacao_grupos"]["SERVIÇOS DIVERSOS"], "duvida")
        self.assertTrue(any("SERVIÇOS DIVERSOS" in d["descricao"] for d in r["decididos"]))
        self.assertTrue(any("verba" in (d.get("motivo") or d.get("origem") or "").lower() for d in r["decididos"]))
        self.assertTrue(any("verba" in a.lower() for a in r["alertas"]))

    def test_edicao_antiga_gera_decisao_e_aceita_justificativa(self):
        mods = self._mods()
        M.gravar_estado_obra("23180000017442", {
            "info": {
                "recurso_informado": "municipal", "municipal_pelo_formulario": True,
                "ultimas_edicoes": {"SINAPI": "2026-10", "SICRO": "2026-08"},
            }
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        ed_dec = [d for d in r["decididos"] if d["id"].startswith("edicao-SINAPI-")]
        self.assertEqual(len(ed_dec), 1)
        self.assertEqual(ed_dec[0]["decisao"], "a decidir")
        self.assertTrue(any("2026-10" in a and "SINAPI" in a for a in r["alertas"]))

        r2 = M.montar_orcamento(
            "23.18.000001744-2", [], mods, "RUA X", 2, lev=lev_completo(),
            decisoes=[{"id": ed_dec[0]["id"], "decisao": "manter", "justificativa": "Cláusula do convênio"}],
        )
        ed_dec2 = next(d for d in r2["decididos"] if d["id"] == ed_dec[0]["id"])
        self.assertEqual(ed_dec2["decisao"], "manter")
        self.assertIn("Cláusula do convênio", ed_dec2["justificativa"])

    def test_bdi_diferente_so_pelo_iss_gera_aviso(self):
        mods = self._mods()
        # No desonerado, muda só o ISS na aba BDI
        wb = openpyxl.load_workbook(mods["desonerado"])
        wb["RESUMO"]["G3"] = 0.24
        wb["BDI"]["B4"] = 0.04
        wb.save(mods["desonerado"])
        wb.close()
        M.gravar_estado_obra("23180000017442", {"info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "municipal_pelo_formulario": True}})
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        self.assertTrue(any("só pelo ISS" in a for a in r["alertas"]), r["alertas"])

    def test_mapa_cotacoes_tres_fornecedores_6_meses_e_mediana(self):
        mods = self._mods(tabela_gap="", cod_gap="")
        cotacao = {
            "id": "cot-tubo", "tipo": "servico", "especificacao": "Tubo especial", "un": "m",
            "regimes": ["onerado", "desonerado"], "servicos": ["GAP 4.1"], "ramo": "demais",
            "pesquisa": dict.fromkeys(("I", "II", "III", "IV"), "Sem referência"),
            "composicao": "1 m de tubo", "justificativa_tecnica": "Diâmetro especial",
            "fornecedores": [
                {"fornecedor": "A", "justificativa": "Atende", "documento": "d1", "data": "2026-10-01",
                 "preco": 10, "decisao_preco": "manter", "analise_preco": "ok"},
                {"fornecedor": "B", "justificativa": "Atende", "documento": "d2", "data": "2026-10-02",
                 "preco": 11, "decisao_preco": "manter", "analise_preco": "ok"},
                {"fornecedor": "C", "justificativa": "Atende", "documento": "d3", "data": "2026-10-03",
                 "preco": 30, "decisao_preco": "manter", "analise_preco": "ok"},
            ],
        }
        M.gravar_estado_obra("23180000017442", {
            "info": {"recurso_informado": "municipal", "municipal_pelo_formulario": True, "data_edital": "2026-12-09", "cotacoes": [cotacao]},
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        cot = next(c for c in r["cotacoes"] if c["id"] == "cot-tubo")
        self.assertEqual(cot["preco"], 11.0)
        self.assertIn("Mediana", cot["metodo"])
        wb = openpyxl.load_workbook(r["planilhas"]["onerado"])
        cab = next(wb["Mapa"].values)
        self.assertIn("Fornecedor 3", cab)
        self.assertIn("Justificativa da escolha 1", cab)

    def test_pedir_e_validar_sugestoes_respeitam_origem_e_verba(self):
        d = self.p / "R1"
        d.mkdir()
        _modelo_infra_normas(d, nome="onerado.xlsx")
        (d / "levantamento.json").write_text(json.dumps({"gap": {"trechos": []}}), encoding="utf-8")
        (d / "resultado.json").write_text(json.dumps({
            "nao_coube": [], "origem_recurso": {"tipo": "uniao"},
            "classificacao_grupos": {"GAP": "demais", "PAV": "transportes"},
        }), encoding="utf-8")
        with mock.patch("sei_tabelas.INDICE", self.p):
            for arq in ("SINAPI_2026-08.json", "GOINFRA_INFRA_2026-08.json"):
                (self.p / arq).write_text("{}", encoding="utf-8")
            M.pedir_sugestoes(d, {"SINAPI": "2026-08", "GOINFRA": "2026-08"})
        ped = json.loads((d / "sugestoes_pedido.json").read_text(encoding="utf-8"))
        self.assertEqual(ped["origem_recurso"]["tipo"], "uniao")
        self.assertIn("ordem_parametros", ped)
        self.assertTrue(any("SINAPI_2026-08" in i for i in ped["indices"]))
        self.assertFalse(any("GOINFRA" in i for i in ped["indices"]))

        sug = {"itens_sugeridos": [
            {"descricao": "Sarjeta", "un": "m", "quant": 10, "tabela": "GOINFRA", "cod": "41811"},
            {"descricao": "Limpeza", "un": "vb", "quant": 1, "tabela": "", "cod": ""},
        ]}
        idx_go = {"onerado": {"servico": {"41811": [25.0, "Sarjeta", "m"]}}}
        with mock.patch("sei_tabelas.indice", side_effect=lambda f, m: idx_go if "GOINFRA" in f else {}):
            res = M.validar_sugestoes(sug, {"GOINFRA": "2026-08"}, origem_recurso={"tipo": "uniao"})
        self.assertIsNone(res["itens_sugeridos"][0]["cod"])
        self.assertTrue(res["itens_sugeridos"][0]["bloqueio_normativo"])
        self.assertIn("recurso da União", res["itens_sugeridos"][0]["situacao"])
        self.assertTrue(res["itens_sugeridos"][1]["verba_proibida"])


class TestGerconInfraNormas(unittest.TestCase):
    def setUp(self):
        import sei_bot
        import sei_unidades as U
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.msgs, self.arquivos = [], []
        self.ctx = [
            mock.patch.object(U, "BASE", self.p),
            U.usar("GERCON"),
            mock.patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.msgs.append((t, k))),
            mock.patch.object(sei_bot.N, "editar", side_effect=lambda mid, t, **k: self.msgs.append((t, k))),
            mock.patch.object(sei_bot.N, "enviar_arquivo", side_effect=lambda c, legenda="": self.arquivos.append(Path(c))),
            mock.patch.object(sei_bot.N, "registrar"),
        ]
        for c in self.ctx:
            c.__enter__()

    def tearDown(self):
        for c in reversed(self.ctx):
            c.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_orcar_infra_identifica_recurso_envia_jpr_e_lembra_reajuste(self):
        import sei_bot
        G = sei_bot.G
        pasta = self.p / "coleta"
        (pasta / "documentos").mkdir(parents=True)
        (pasta / "documentos" / "021.txt").write_text("TC PAC 2 nº 7844/2014 — FNDE", encoding="utf-8")
        (pasta / "dados.json").write_text(json.dumps({
            "documentos": [{"ordem": 21, "arquivo": "021.txt", "titulo": "Termo de Compromisso"}]
        }), encoding="utf-8")
        jpr = self.p / "justificativa_preco_referencial.md"
        jpr.write_text("# JPR", encoding="utf-8")
        plan = {p: self.p / f"{p}.xlsx" for p in M.PAPEIS}
        for arq in plan.values():
            arq.write_bytes(b"x")
        res = {
            "rev": 1, "obra": "AV. TESTE", "total_onerado": 1000.0, "total_desonerado": 950.0,
            "divergencias": 0, "sem_medida": 0, "alertas": [], "nao_coube": [],
            "conferencia": {"onerado": {"erros": 0}, "desonerado": {"erros": 0}},
            "coerentes": True, "planilhas": {k: str(v) for k, v in plan.items()},
            "classificacao_grupos": {"PAV": "transportes"},
            "edicoes": {"SICRO": {"data_base": "2026-08"}},
            "justificativa_preco_referencial": str(jpr),
            "divergencias_normativas": [{"id": "norma:fonte:PAV:1", "motivo": NE.AVISO_UNIAO}],
            "cotacoes_abertas": 1,
        }
        capt = {}

        def fake_montar(numero, arqs, mods, obra, rev, **kw):
            capt.update(kw)
            digitos = "23180000017442"
            revisao = M.pasta_obra(digitos) / f"R{rev}"
            revisao.mkdir(parents=True, exist_ok=True)
            (revisao / "resultado.json").write_text(json.dumps(res), encoding="utf-8")
            M.gravar_estado_obra(digitos, {"rev": rev})
            return res

        with mock.patch.object(G.AN, "pasta_do_processo", return_value=pasta), \
             mock.patch.object(G.AN, "acesso_processo_avulso", return_value=True), \
             mock.patch.object(G, "arquivos_do_projeto", return_value=[self.p / "a.dwg"]), \
             mock.patch.object(G, "modelos_para_orcar", return_value={p: self.p / "m.xls" for p in M.PAPEIS}), \
             mock.patch.object(G, "numero_do_processo", return_value="23.18.000001744-2"), \
             mock.patch.object(G, "_sugestoes_por_etapas", return_value={}), \
             mock.patch.object(G, "_ler_levantamento_orcamento", return_value={"arquivos": []}), \
             mock.patch.object(M, "montar_orcamento", side_effect=fake_montar) as montar:
            digitos = "23180000017442"
            G._orcar_projeto(digitos)
            self.assertIn(jpr, self.arquivos)
            self.arquivos.clear()
            G._orcar_projeto(digitos)
            montar.assert_called_once()

        self.assertEqual(capt["origem_recurso"]["tipo"], "uniao")
        self.assertIn("justificativa_preco_referencial.md", [a.name for a in self.arquivos])
        cartao = self.msgs[-1][0]
        self.assertIn("índice de reajuste", cartao)
        self.assertIn("2026-08", cartao)
        self.assertIn("DNIT", cartao)

    def test_sugestoes_respeitam_mediana_em_cada_regime_e_cache_de_bloqueio(self):
        import sei_bot
        G = sei_bot.G
        db = {"SINAPI": "2026-08"}
        idx = {"onerado": {"composicao": {"1": [110, "Piso", "m2", 100]}},
               "desonerado": {"composicao": {"1": [120, "Piso", "m2", 105]}}}
        sug = {"itens_sugeridos": [
            {"descricao": "Piso", "un": "m2", "tabela": "SINAPI", "cod": "1", "grupo": "PAV"},
            {"descricao": "Escavação", "un": "m3", "tabela": "C", "cod": "20-005"},
            {"descricao": "Apoio", "un": "VB.", "tabela": "SINAPI", "cod": "1", "preco_tabela": 110},
        ]}
        origem = {"tipo": "uniao"}
        with mock.patch("sei_tabelas.indice", return_value=idx):
            v = G._validar_sugestoes_orcamento(M, sug, db, origem_recurso=origem)
            self.assertEqual(G._revalidar_sugestoes_salvas(M, deepcopy(v), db, origem_recurso=origem), v)
        piso, bloqueada, verba = v["itens_sugeridos"]
        self.assertEqual((piso["preco_onerado"], piso["preco_desonerado"]), (100, 105))
        self.assertIn("SICRO", piso["aviso_normativo"])
        self.assertTrue(bloqueada["bloqueio_normativo"])
        self.assertTrue(verba["verba_proibida"])
        self.assertNotIn("preco_tabela", verba)

    def test_despacho_altera_origem_e_assinatura_e_formulario_tem_prioridade(self):
        import sei_bot
        G = sei_bot.G
        pasta = self.p / "coleta"
        (pasta / "documentos").mkdir(parents=True)
        (pasta / "documentos" / "041.txt").write_text("Fonte nº 101", encoding="utf-8")
        (pasta / "dados.json").write_text(json.dumps({
            "documentos": [{"ordem": 41, "arquivo": "041.txt", "titulo": "Despacho de orçamento"}]
        }))
        with mock.patch.object(G.AN, "pasta_do_processo", return_value=pasta):
            origem = G._recursos_processo("23.18.000001744-2")
        self.assertEqual(origem["tipo"], "nao_confirmado")
        self.assertNotEqual(G._assinatura_orcamento([], {}), G._assinatura_orcamento([], {"_origem_recurso": origem}))
        self.assertEqual(NE.confirmar_recurso(origem, {"recurso_informado": "misto"})["tipo"], "misto")
        self.assertIn("origem do recurso", G.FORM_INFO_OBRA)
        self.assertIn("origem do recurso", G.FORM_INFO_CIVIL)

    def test_decisao_normativa_exige_motivo_e_dado_civil_muda_assinatura(self):
        import sei_bot
        G = sei_bot.G
        item = {"id": "norma:adequacao:PAV:1", "tipo_normativo": "adequacao_fonte"}
        self.assertTrue(G._exige_motivo_tecnico(item))
        self.assertIn("use Manter", G.gravar_decisao("1", item, 1, "retirar", justificativa="Teste"))
        self.assertIn("use Manter", G.gravar_decisao("1", item, 1, "manter"))
        self.assertFalse(G.gravar_decisao("1", item, 1, "manter", justificativa="Justificativa técnica"))
        edicao = {"id": "edicao-SINAPI-2026-07-2026-08"}
        M.gravar_estado_obra("2", {"modalidade": "retomada_edificacao", "rev": 1})
        with mock.patch.object(G, "_decididos", return_value=(1, [edicao])):
            self.assertIn("use Manter", G.gravar_decisao("2", edicao, 1, "manter"))
            self.assertFalse(G.gravar_decisao("2", edicao, 1, "manter", justificativa="Justificativa técnica"))
        self.assertNotEqual(G._assinatura_dados_civis({"info": {"prazo": 3}}),
                            G._assinatura_dados_civis({"info": {"prazo": 4}}))

    def test_validar_sugestoes_orcamento_bloqueia_goinfra_com_uniao(self):
        import sei_bot
        G = sei_bot.G
        idx_go = {"onerado": {"servico": {"41811": [25.0, "Sarjeta", "m"]}}}
        sug = {"itens_sugeridos": [
            {"descricao": "Sarjeta", "un": "m", "quant": 10, "tabela": "GOINFRA", "cod": "41811"},
        ]}
        with mock.patch("sei_tabelas.indice", side_effect=lambda f, m: idx_go if "GOINFRA" in f else {}):
            v = G._validar_sugestoes_orcamento(
                M, sug, {"GOINFRA": "2026-08"}, origem_recurso={"tipo": "uniao"})
        it, = v["itens_sugeridos"]
        self.assertIsNone(it["cod"])
        self.assertTrue(it["bloqueio_normativo"])
        self.assertIn("recurso da União", it["situacao"])

    def test_comando_orcar_projeto_traz_regras_secao_12(self):
        cmd = (Path(__file__).resolve().parents[1] / ".claude" / "commands" / "orcar-projeto.md").read_text(encoding="utf-8")
        for trecho in ("SICRO", "SINAPI", "GOINFRA", "SEINFRA", "verba", "União"):
            self.assertIn(trecho, cmd)


if __name__ == "__main__":
    unittest.main()
