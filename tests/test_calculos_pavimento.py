"""🧮 Conferência automática de pavimentação (Diretrizes de Pavimentação 2010 + DNER 667) e terraplenagem
(Diretrizes 2010, 2.4.3, 2.4.5 e 3.2) em sei_calculos."""
import unittest

import sei_calculos as C


def via(**kw):
    v = {"via": "Rua A", "classe": "local com passagem", "N": 1e5, "cbr_subleito": 10, "cbr_sub_base": 30,
         "cbr_base": 60, "inclinacao_transversal_pct": 3,
         "camadas": [{"camada": "revestimento", "material": "TSD", "espessura_cm": 2.5},
                     {"camada": "base", "material": "brita graduada", "espessura_cm": 20},
                     {"camada": "sub-base", "material": "cascalho", "espessura_cm": 15}]}
    v.update(kw)
    return v


def rodar(chave, dados):
    res, conf = C.conferir({chave: dados})
    sec = conf.secoes[0]
    return sec, [i for i in sec["itens"] if i["status"] == "VERIFICAR"], [i for i in sec["itens"] if i["status"] == "ALERTA"]


def tem(itens, *trechos):
    return any(all(t in (i["ref"] + " " + i["texto"]) for t in trechos) for i in itens)


class TestPavimento(unittest.TestCase):
    def test_espessura_pelo_abaco(self):
        self.assertAlmostEqual(C.h_dner(1e6, 8), 43.6, delta=1.0)     # ábaco do DNER 667, Fig. 2
        self.assertAlmostEqual(C.h_dner(1e6, 20), 25.2, delta=1.0)

    def test_estrutura_que_atende(self):
        sec, ver, _ = rodar("pavimento", [via()])
        self.assertEqual(ver, [])
        self.assertEqual(sec["id"], "pavimento")
        self.assertEqual(sec["tabela"][0]["Via"], "Rua A")

    def test_n_abaixo_do_minimo_da_classe(self):
        _, ver, _ = rodar("pavimento", [via(classe="coletora", N=5e5)])
        self.assertTrue(tem(ver, "2.2.5"))

    def test_cbr_minimos(self):
        _, ver, _ = rodar("pavimento", [via(classe="coletora", N=2e6, cbr_base=50, cbr_sub_base=15,
                                             camadas=[{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 5},
                                                      {"camada": "base", "material": "BGS", "espessura_cm": 20},
                                                      {"camada": "sub-base", "material": "cascalho", "espessura_cm": 20}])])
        self.assertTrue(tem(ver, "2.3", "base"))
        self.assertTrue(tem(ver, "2.3", "sub-base"))

    def test_subleito_fraco_sem_substituicao(self):
        _, ver, _ = rodar("pavimento", [via(cbr_subleito=5)])
        self.assertTrue(tem(ver, "subleito", "8"))

    def test_subleito_fraco_substituido_usa_material_novo(self):
        _, ver, _ = rodar("pavimento", [via(cbr_subleito=5, cbr_substituicao=10)])
        self.assertFalse(tem(ver, "subleito"))

    def test_camada_fina(self):
        v = via()
        v["camadas"][1]["espessura_cm"] = 12
        _, ver, _ = rodar("pavimento", [v])
        self.assertTrue(tem(ver, "15 cm", "base"))

    def test_revestimento_minimo_tabela7(self):
        _, _, al = rodar("pavimento", [via(classe="arterial", N=3e6,
                                            camadas=[{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 4},
                                                     {"camada": "base", "material": "BGS", "espessura_cm": 20},
                                                     {"camada": "sub-base", "material": "cascalho", "espessura_cm": 20}])])
        self.assertTrue(tem(al, "Tabela 7", "5,0", "recomendado"))      # a Tabela 7 do DNER é recomendação

    def test_inequacao_falha_com_base_fina(self):
        # N 1e6, subleito CBR 8 → Hm ≈ 44 cm; 5·2 + 15 + 15 = 40 < 44·0,95
        _, ver, _ = rodar("pavimento", [via(classe="coletora", N=1e6, cbr_subleito=8,
                                             camadas=[{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 5},
                                                      {"camada": "base", "material": "BGS", "espessura_cm": 15},
                                                      {"camada": "sub-base", "material": "cascalho", "espessura_cm": 15}])])
        self.assertTrue(tem(ver, "Hm"))

    def test_n_alto_usa_1_2_h20(self):
        sec, _, _ = rodar("pavimento", [via(classe="expressa", N=2e7, cbr_base=80)])
        self.assertAlmostEqual(sec["tabela"][0]["H20 exigido (cm)"], 1.2 * C.h_dner(2e7, 20), delta=0.1)

    def test_material_desconhecido_vira_alerta(self):
        v = via()
        v["camadas"][1]["material"] = "material X"
        _, _, al = rodar("pavimento", [v])
        self.assertTrue(tem(al, "coeficiente"))

    def test_inclinacao_transversal(self):
        _, ver, _ = rodar("pavimento", [via(inclinacao_transversal_pct=1.5)])
        self.assertTrue(tem(ver, "2.4.4"))

    def test_h_declarado_diferente(self):
        _, _, al = rodar("pavimento", [via(H_declarado_cm=20)])
        self.assertTrue(tem(al, "ábaco"))

    def test_tabela_traz_a_fonte(self):
        sec, _, _ = rodar("pavimento", [via(fonte="Memorial (SEI 1)")])
        self.assertEqual(sec["tabela"][0]["Fonte"], "Memorial (SEI 1)")

    def test_dados_faltando_viram_alerta_de_nao_verificado(self):
        _, _, al = rodar("pavimento", [via(cbr_subleito=None, camadas=[])])
        self.assertTrue(tem(al, "não verificad"))

    def test_itens_que_conferem_saem_como_ok(self):
        sec, _, _ = rodar("pavimento", [via()])
        oks = [i for i in sec["itens"] if i["status"] == "OK"]
        self.assertTrue(tem(oks, "base"))
        self.assertTrue(tem(oks, "Tabela 7") or tem(oks, "revestimento"))

    def test_volumes_das_camadas_por_rua(self):
        # 100 m × 7 m × 0,20 m = 140 m³ de base
        _, ver, _ = rodar("pavimento", [via(extensao_m=100, largura_m=7, largura_base_m=7, volume_base_m3=200,
                                            volume_sub_base_m3=105,
                                            area_revestimento_m2=700)])
        self.assertTrue(tem(ver, "3.2", "base", "140"))
        self.assertFalse(tem(ver, "sub-base"))

    def test_volume_de_camada_nao_informado(self):
        _, ver, _ = rodar("pavimento", [via(extensao_m=100, largura_m=7)])
        self.assertTrue(tem(ver, "3.2", "base"))


class TestCoerencia(unittest.TestCase):
    def test_espessura_do_pavimento_igual_na_terraplenagem(self):
        e = estacas([800, 800])
        res, conf = C.conferir({"pavimento": [via()],     # 2,5 + 20 + 15 = 37,5 cm
                                "terraplenagem": {"vias": [{"via": "Rua A", "estacas": e, "espessura_pavimento_cm": 45,
                                                            "volume_corte_m3": 0, "volume_aterro_m3": 0}]}})
        ver = [i for s in conf.secoes for i in s["itens"] if i["status"] == "VERIFICAR"]
        self.assertTrue(tem(ver, "37,5", "45"))


def estacas(greides, terrenos=None, passo=20.0, corte=None, aterro=None):
    terrenos = terrenos or greides
    return [{"estaca": str(i), "dist_m": i * passo, "cota_terreno": t, "cota_greide": g,
             "area_corte_m2": (corte or [0] * len(greides))[i], "area_aterro_m2": (aterro or [0] * len(greides))[i]}
            for i, (g, t) in enumerate(zip(greides, terrenos))]


class TestTerraplenagem(unittest.TestCase):
    def test_volumes_semidistancia(self):
        self.assertEqual(C.volume_semidistancia([0, 20, 40], [2, 4, 0]), 20 * 3 + 20 * 2)

    def test_tudo_certo(self):
        e = estacas([800, 801, 802], corte=[2, 4, 0])
        sec, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": e, "volume_corte_m3": 100,
                                                         "volume_aterro_m3": 0}]})
        self.assertEqual(ver, [])
        self.assertEqual(sec["id"], "terraplenagem")

    def test_rampa_acima_de_9(self):
        _, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": estacas([800, 802, 804]),
                                                       "volume_corte_m3": 0, "volume_aterro_m3": 0}]})
        self.assertTrue(tem(ver, "2.4.3", "9%"))

    def test_corte_maior_que_50cm_sem_e_com_justificativa(self):
        e = estacas([800, 800, 800], [800, 800.8, 800])
        _, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": e, "volume_corte_m3": 0,
                                                       "volume_aterro_m3": 0, "espessura_pavimento_cm": 20}]})
        self.assertTrue(tem(ver, "50 cm"))
        _, ver, al = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": e, "volume_corte_m3": 0,
                                                        "volume_aterro_m3": 0, "espessura_pavimento_cm": 20, "justificativa": "soleiras"}]})
        self.assertFalse(tem(ver, "50 cm"))
        self.assertTrue(tem(al, "50 cm"))

    def test_k_da_curva_vertical(self):
        _, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": estacas([800, 800]),
                                                       "volume_corte_m3": 0, "volume_aterro_m3": 0,
                                                       "curvas_verticais": [{"pi": "PIV 1", "L_m": 30, "i1_pct": 2,
                                                                             "i2_pct": -3}]}]})
        self.assertTrue(tem(ver, "K", "6,0"))

    def test_volume_declarado_diferente(self):
        e = estacas([800, 801, 802], corte=[2, 4, 0])
        _, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": e, "volume_corte_m3": 150,
                                                       "volume_aterro_m3": 0}]})
        self.assertTrue(tem(ver, "2.4.5", "corte"))

    def test_volumes_por_rua_e_total(self):
        e = estacas([800, 800])
        _, ver, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": estacas([800, 800], corte=[1, 1])},
                                                      {"via": "Rua B", "estacas": e, "volume_corte_m3": 0,
                                                       "volume_aterro_m3": 0}]})
        self.assertTrue(tem(ver, "3.2", "Rua A"))
        self.assertTrue(tem(ver, "3.2", "total"))


    def test_rampas_nao_informadas_e_rampa_declarada_acima_de_9(self):
        base = {"via": "Rua A", "estacas": estacas([800, 801]), "volume_corte_m3": 0, "volume_aterro_m3": 0}
        _, _, al = rodar("terraplenagem", {"vias": [dict(base)]})
        self.assertTrue(tem(al, "rampas", "informad"))
        _, ver, _ = rodar("terraplenagem", {"vias": [dict(base, rampas_pct=[5, -10])]})
        self.assertTrue(tem(ver, "2.4.3", "10"))

    def test_ponto_baixo_em_cruzamento_sem_captacao(self):
        e = estacas([801, 800, 801])
        base = {"via": "Rua A", "estacas": e, "volume_corte_m3": 0, "volume_aterro_m3": 0, "rampas_pct": [5, 5]}
        _, ver, _ = rodar("terraplenagem", {"vias": [dict(base, cruzamentos=[{"estaca": "1", "via": "Rua B"}])]})
        self.assertTrue(tem(ver, "Ponto baixo", "Rua B"))
        _, ver, _ = rodar("terraplenagem", {"vias": [dict(base, cruzamentos=[{"estaca": "1", "via": "Rua B",
                                                                              "captacao": True}])]})
        self.assertFalse(tem(ver, "Ponto baixo"))

    def test_sem_nota_de_servico_vira_alerta(self):
        _, _, al = rodar("terraplenagem", {"vias": [{"via": "Rua A", "volume_corte_m3": 0, "volume_aterro_m3": 0}]})
        self.assertTrue(tem(al, "não verificad"))

    def test_tabela_traz_a_fonte(self):
        sec, _, _ = rodar("terraplenagem", {"vias": [{"via": "Rua A", "estacas": estacas([800, 800]),
                                                       "volume_corte_m3": 0, "volume_aterro_m3": 0, "fonte": "NS (SEI 2)"}]})
        self.assertEqual(sec["tabela"][0]["Fonte"], "NS (SEI 2)")


class TestLeituraDeN(unittest.TestCase):
    def test_formatos_de_n(self):
        for txt, esperado in (("1,0 x 10^5", 1e5), ("5x10⁶", 5e6), ("1.0E+05", 1e5), ("10^6", 1e6), (2e6, 2e6),
                              ("3,2 × 10^6", 3.2e6), ("N = 1,5x10^7", 1.5e7), ("100000", 1e5), ("100", 100)):
            self.assertAlmostEqual(C.num_n(txt), esperado, msg=txt)
        self.assertIsNone(C.num_n("tráfego leve"))


if __name__ == "__main__":
    unittest.main()
