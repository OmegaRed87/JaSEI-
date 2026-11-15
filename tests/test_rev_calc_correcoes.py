"""Revisão geral (2026-11-14): um teste por defeito de sei_calculos e sei_desenho achado no diagnóstico."""
import re
import unittest

import sei_calculos as C
import sei_desenho as D
import sei_tubos


def secao(ent, ident):
    res, conf = C.conferir(ent)
    return next(s for s in conf.secoes if s["id"] == ident)


def com(sec, status, *trechos):
    return [i for i in sec["itens"] if i["status"] == status and all(t in i["ref"] + " " + i["texto"] for t in trechos)]


def sarjeta(**kw):
    s = {"pv_mont": "PV1", "pv_jus": "PV2", "area_ha": 3.0, "declividade_pct": 2.0, "tc": 10}
    s.update(kw)
    return s


class TestRede(unittest.TestCase):
    def test_01_vazao_de_reservatorio_segue_para_jusante(self):
        ent = {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10}, "rede": [
            {"pv_mont": "RES", "pv_jus": "PV10", "extensao": 30, "cota_fundo_mont": 800.0, "cota_fundo_jus": 799.85,
             "cota_terreno_mont": 802, "cota_terreno_jus": 801.9, "dn": 400, "q_proj_ls": 300},
            {"pv_mont": "PV10", "pv_jus": "PV11", "extensao": 40, "cota_fundo_mont": 799.80, "cota_fundo_jus": 799.6,
             "cota_terreno_mont": 801.9, "cota_terreno_jus": 801.7, "dn": 400, "area_ha": 0.1}]}
        sec = secao(ent, "rede")
        jus = next(l for l in sec["tabela"] if l["Trecho"] == "PV10→PV11")
        self.assertGreater(jus["Q norma (L/s)"], 300)          # 300 L/s do reservatório + a área própria
        self.assertTrue(com(sec, "ALERTA", "RES→PV10", "sem área"))
        self.assertFalse(com(sec, "ALERTA", "PV10→PV11", "sem área"))
        # vazão declarada a jusante = 300 + parcial: a mensagem diz que a vazão externa já está somada
        ent["rede"][1]["q_proj_ls"] = 400
        self.assertTrue(com(secao(ent, "rede"), "VERIFICAR", "PV10→PV11", "já somada a vazão externa de 300,0 L/s"))

    def test_12_classe_dos_tubos_sem_lista_vazia(self):
        ent = {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10}, "rede": [
            {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 30, "cota_fundo_mont": 800.0, "cota_fundo_jus": 799.85,
             "cota_terreno_mont": 802, "cota_terreno_jus": 801.9, "dn": 400, "area_ha": 0.1}]}
        txt = " ".join(i["texto"] for i in secao(ent, "rede")["itens"] if i["ref"] == "Classe dos tubos")
        self.assertIn("Pela tabela da SEINFRA: fora da tabela", txt)
        self.assertNotIn(": ;", txt)

    def test_11_parede_pela_nbr_8890(self):
        ent = {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10}, "rede": [
            {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 30, "cota_fundo_mont": 800.0, "cota_fundo_jus": 799.9,
             "cota_terreno_mont": 802.63, "cota_terreno_jus": 802.6, "dn": 1500, "area_ha": 1}]}
        sec = secao(ent, "rede")
        self.assertAlmostEqual(sec["tabela"][0]["Recobrimento (m)"], 1.01, places=2)   # 2,63 − 1,50 − 0,12
        self.assertFalse(com(sec, "VERIFICAR", "ecobrimento"))


class TestSarjetas(unittest.TestCase):
    def test_02_n_bl_ausente_e_alerta(self):
        sec = secao({"sarjetas": [sarjeta()]}, "sarjetas")
        self.assertFalse(com(sec, "VERIFICAR", "boca de lobo"))
        self.assertTrue(com(sec, "ALERTA", "bocas de lobo", "não foi encontrada"))
        sec = secao({"sarjetas": [sarjeta(n_bl=0)]}, "sarjetas")
        self.assertTrue(com(sec, "VERIFICAR", "não há boca de lobo"))

    def test_03_lamina_sem_unidade_em_cm(self):
        sec = secao({"sarjetas": [sarjeta(area_ha=0.2, lamina="13", n_bl=1)]}, "sarjetas")
        self.assertFalse(com(sec, "VERIFICAR", "Lâmina"))
        sec = secao({"sarjetas": [sarjeta(area_ha=0.2, lamina="17", n_bl=1)]}, "sarjetas")
        self.assertTrue(com(sec, "VERIFICAR", "17 cm"))

    def test_04_avenida_pelo_nome(self):
        f = lambda via: secao({"sarjetas": [sarjeta(declividade_pct=5.0, via=via)]}, "sarjetas")["tabela"][0]["Fator F"]
        self.assertEqual(f("Avenida Goiás"), f("AVENIDA"))
        self.assertEqual(f("Av. T-63"), f("AVENIDA"))
        self.assertEqual(f("Rua 10"), f("RUA"))
        self.assertNotEqual(f("Rua 10"), f("AVENIDA"))


def pav(camadas, cbr=10):
    return {"pavimento": [{"via": "Rua 1", "classe": "coletora", "N": 1e6, "cbr_subleito": cbr, "camadas": camadas}]}


class TestPavimento(unittest.TestCase):
    CAM = [{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 3},
           {"camada": "revestimento", "material": "PMQ", "espessura_cm": 5},
           {"camada": "base", "material": "BGS", "espessura_cm": 15}]

    def test_05_duas_camadas_do_mesmo_tipo(self):
        a = secao(pav(self.CAM), "pavimento")["tabela"][0]["R·KR+B·KB (cm)"]
        b = secao(pav([self.CAM[1], self.CAM[0], self.CAM[2]]), "pavimento")["tabela"][0]["R·KR+B·KB (cm)"]
        self.assertEqual(a, 29.5)                            # 3×2,0 + 5×1,7 + 15×1,0
        self.assertEqual(a, b)

    def test_06_sem_revestimento_avisa(self):
        cam = [{"camada": "capa asfáltica", "material": "CBUQ", "espessura_cm": 3},
               {"camada": "base", "material": "BGS", "espessura_cm": 15}]
        sec = secao(pav(cam), "pavimento")
        self.assertTrue(com(sec, "ALERTA", "inequações", "não foram conferidas", "revestimento"))

    def test_07_subleito_nao_e_sub_base(self):
        self.assertIsNone(C._tipo_camada({"camada": "Regularização do subleito"}))
        self.assertIsNone(C._tipo_camada({"camada": "Substituição do subleito"}))
        self.assertEqual(C._tipo_camada({"camada": "Sub-base"}), "S")


class TestTerraplenagem(unittest.TestCase):
    def test_08_total_sem_aterro_nao_cobra(self):
        def via(n):
            return {"via": n, "espessura_pavimento_cm": 30, "rampas_pct": [1.0],
                    "cruzamentos": [{"estaca": "1", "via": "X"}],
                    "estacas": [{"estaca": "0", "dist_m": 0, "cota_terreno": 800.3, "cota_greide": 800.3,
                                 "area_corte_m2": 1, "area_aterro_m2": 0},
                                {"estaca": "1", "dist_m": 20, "cota_terreno": 800.5, "cota_greide": 800.5,
                                 "area_corte_m2": 1, "area_aterro_m2": 0}],
                    "volume_corte_m3": 20}
        sec = secao({"terraplenagem": {"vias": [via("Rua 1"), via("Rua 2")], "total_corte_m3": 40}}, "terraplenagem")
        self.assertFalse(com(sec, "VERIFICAR", "Todas as ruas", "aterro"))
        sec = secao({"terraplenagem": {"vias": [via("Rua 1"), via("Rua 2")]}}, "terraplenagem")
        self.assertTrue(com(sec, "VERIFICAR", "Todas as ruas", "corte"))       # corte existe: o total é cobrado


class TestDesenho(unittest.TestCase):
    REDE = [{"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 40, "dn": "400 mm", "cota_terreno_mont": 801,
             "cota_terreno_jus": 800.5, "cota_fundo_mont": "1.800,20", "cota_fundo_jus": 799.8}]

    def test_09_numeros_no_formato_do_json(self):
        d = D.desenho_da_rede("Recobrimento no PV1 abaixo de 1,00 m", self.REDE)
        self.assertIsNotNone(d)
        tr = D._trechos(d)
        self.assertEqual(tr[0]["dn"], 0.4)
        self.assertEqual(tr[0]["fundo_mont"], 1800.2)
        self.assertEqual(D._f("1.800,20"), 1800.2)
        self.assertIsNone(D._f("abc"))

    def test_10_greide_sem_espessura_sem_barras(self):
        d = {"tipo": "greide", "via": "Rua 1",
             "estacas": [{"estaca": "0", "dist_m": 0, "cota_terreno": 800, "cota_greide": 800.6},
                         {"estaca": "1", "dist_m": 20, "cota_terreno": 800, "cota_greide": 800.6}]}
        s = D.greide(d)
        self.assertTrue(s)
        self.assertNotIn("aterro 0,60 m", s)
        self.assertNotIn("pavimento de 0,0 cm", s)
        s = D.greide(dict(d, espessura_cm=10))
        self.assertNotIn('stroke-width="5"', s)               # subleito 0,50 m acima do terreno: no limite
        s = D.greide(dict(d, espessura_cm=5))                  # subleito 0,55 m acima do terreno: barra
        self.assertIn('stroke-width="5"', s)

    def test_11_parede_do_desenho_pela_nbr(self):
        dn = 1.5
        trecho = {"de": "PV1", "para": "PV2", "extensao": 30, "dn": 1500, "greide_mont": 802.63, "greide_jus": 802.6,
                  "fundo_mont": 800.0, "fundo_jus": 799.9}
        svg = D.perfil({"trechos": [trecho]})[0]
        self.assertGreater(802.63 - 800.0 - dn - sei_tubos.parede(dn), 1.0)   # 1,01 m pela Tabela A.1 (parede 120 mm)
        self.assertNotIn("recobrimento", svg)


if __name__ == "__main__":
    unittest.main()
