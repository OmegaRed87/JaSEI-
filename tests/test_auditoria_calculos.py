"""Auditoria T16 em sei_calculos: rampa exata, tipo de camada, unidades, milhar, diverge, guardas."""
import unittest

import sei_calculos as C


def sec_de(chave, dados, **extra):
    res, conf = C.conferir({chave: dados, **extra})
    return conf.secoes[0]


def stat(sec, status):
    return [i for i in sec["itens"] if i["status"] == status]


def vias_ns(dh, esp=20):
    est = [{"estaca": "0", "dist_m": 0, "cota_greide": 100.0, "cota_terreno": 99.8},
           {"estaca": "1", "dist_m": 20, "cota_greide": 100.0 + dh, "cota_terreno": 99.8 + dh}]
    return {"vias": [{"via": "R", "estacas": est, **({"espessura_pavimento_cm": esp} if esp is not None else {})}]}


class TestAuditoria(unittest.TestCase):
    def test_rampa_9_exata_nao_reprova(self):
        s = sec_de("terraplenagem", vias_ns(1.8))          # 1,8/20 = 9 % (ponto flutuante)
        self.assertFalse([i for i in stat(s, "VERIFICAR") if "Rampa" in i["texto"]])
        s = sec_de("terraplenagem", vias_ns(1.9))
        self.assertTrue([i for i in stat(s, "VERIFICAR") if "Rampa" in i["texto"]])

    def test_sem_espessura_nao_testa_corte_aterro(self):
        s = sec_de("terraplenagem", vias_ns(0.5, esp=None))
        self.assertTrue([i for i in stat(s, "ALERTA") if "não verificado" in i["texto"] and "espessura" in i["texto"]])
        self.assertFalse([i for i in stat(s, "VERIFICAR") if "50 cm" in i["texto"]])

    def test_reforco_do_subleito(self):
        self.assertEqual(C._tipo_camada({"camada": "Reforço do subleito"}), "REF")
        self.assertEqual(C._tipo_camada({"camada": "sub-base"}), "S")

    def test_unidades(self):
        self.assertEqual(C.num_unidade("0,25%"), (0.25, "%"))
        self.assertEqual(C.num_unidade("400 mm"), (400.0, "mm"))
        rede = {"rede": [{"pv_mont": "A", "pv_jus": "B", "extensao": 50, "cota_fundo_mont": 10, "cota_fundo_jus": 9.5,
                          "dn": "0,4 m", "declividade": "0,25%", "hd_proj": "0,8"}]}
        res, conf = C.conferir(rede)       # 0,25% = 0,0025 m/m: i_proj não pode virar 25 %
        self.assertFalse([i for i in conf.secoes[0]["itens"] if "i declarada" in i["texto"] and "25" in i["texto"]])

    def test_diverge_zero(self):
        self.assertTrue(C.diverge(5, 0))
        self.assertFalse(C.diverge(0, 0))
        self.assertFalse(C.diverge(None, 0))

    def test_num_n(self):
        for t in ("5X10^6", "5·10^6", "5 x 10E6", "5×10⁶"):
            self.assertEqual(C.num_n(t), 5e6, t)
        self.assertEqual(C.num_n("1.0E+05"), 1e5)

    def test_num_formatos(self):
        self.assertEqual(C.num("−3,5"), -3.5)
        self.assertEqual(C.num("1.000.000"), 1e6)
        self.assertEqual(C.num("1.250"), 1250.0)
        self.assertEqual(C.num("1,250.50"), 1250.5)
        self.assertEqual(C.num("1.250,50"), 1250.5)
        self.assertEqual(C.num("0.125"), 0.125)
        self.assertEqual(C.num("3,5 m²"), 3.5)
        self.assertEqual(C.num("12 m3"), 12.0)

    def test_guardas_nao_derrubam(self):
        res, conf = C.conferir({
            "sarjetas": [{"pv_mont": "A", "pv_jus": "B", "area_ha": 0.3, "declividade_pct": -1}],
            "reservatorio": {"area_ha": 0, "c_pos": 0.8, "tc_min": 10},
            "hut": {"area_km2": 0, "talvegue_km": 1, "desnivel_m": 10, "CN": 0},
            "terraplenagem": vias_ns(0.5)})
        ids = [s["id"] for s in conf.secoes]
        self.assertEqual(ids, ["sarjetas", "reservatorio", "hut", "terraplenagem"])
        self.assertFalse([i for s in conf.secoes for i in s["itens"] if "falhou" in i["texto"]])

    def test_secao_que_falha_vira_item(self):
        res, conf = C.conferir({"sarjetas": [None], "terraplenagem": vias_ns(0.5)})
        self.assertIn("falhou", res["pendencias"][0])
        self.assertIn("terraplenagem", [s["id"] for s in conf.secoes])


if __name__ == "__main__":
    unittest.main()
