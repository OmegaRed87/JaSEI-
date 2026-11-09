"""Auditoria 2 de sei_calculos (T32): um teste por defeito confirmado pelos revisores."""
import re
import unittest
from pathlib import Path

import sei_calculos as C

RAIZ = Path(__file__).resolve().parent.parent


def secao(ent, ident):
    res, conf = C.conferir(ent)
    return next(s for s in conf.secoes if s["id"] == ident)


def com(sec, status, *trechos):
    return [i for i in sec["itens"] if i["status"] == status and all(t in i["ref"] + " " + i["texto"] for t in trechos)]


def via(**kw):
    v = {"via": "Rua A", "classe": "local com passagem", "N": 1e5, "cbr_subleito": 8, "cbr_sub_base": 40,
         "cbr_base": 60, "camadas": [{"camada": "revestimento", "material": "CBUQ", "espessura_cm": 3},
                                     {"camada": "base", "material": "BGS", "espessura_cm": 15},
                                     {"camada": "sub-base", "material": "cascalho", "espessura_cm": 20}]}
    v.update(kw)
    return v


class TestPavimento(unittest.TestCase):
    def test_01_0_8_h20_com_sub_base_cbr_40(self):
        sec = secao({"pavimento": [via()]}, "pavimento")        # 3·2 + 15 = 21 cm ≥ 0,8 × H20
        self.assertFalse(com(sec, "VERIFICAR", "H20"))
        self.assertFalse(com(sec, "ALERTA", "H20"))
        self.assertTrue(com(sec, "OK", "0,8 × H20 (sub-base CBR ≥ 40, N ≤ 10⁶)"))
        self.assertAlmostEqual(sec["tabela"][0]["H20 exigido (cm)"], 0.8 * C.h_dner(1e5, 20), delta=0.1)
        sec = secao({"pavimento": [via(cbr_sub_base=30)]}, "pavimento")   # sem o redutor, 21 < H20
        self.assertTrue(com(sec, "VERIFICAR", "H20") or com(sec, "ALERTA", "H20"))
        sec = secao({"pavimento": [via(N=2e6, classe="coletora")]}, "pavimento")   # N > 10⁶: sem redutor
        self.assertFalse([i for i in sec["itens"] if "0,8 × H20" in i["texto"]])

    def test_09_abaco_tabelado(self):
        # DNER 667, item 9: Exemplo 1 (N = 10³) e Exemplo 2 (N = 10⁶)
        self.assertAlmostEqual(C.h_dner(1e3, 20), 18, delta=0.6)
        self.assertAlmostEqual(C.h_dner(1e3, 9), 25.5, delta=1.0)
        self.assertAlmostEqual(C.h_dner(1e3, 3), 43, delta=0.6)
        self.assertAlmostEqual(C.h_dner(1e6, 20), 25, delta=0.6)
        self.assertAlmostEqual(C.h_dner(1e6, 12), 34, delta=0.6)
        self.assertAlmostEqual(C.h_dner(7e6, 12), 38, delta=0.6)
        self.assertLess(C.h_dner(1e5, 9), C.h_dner(1e5, 8))           # monotônico no CBR
        self.assertEqual(C.h_dner(1e6, 40), C.h_dner(1e6, 20))

    def test_10_tabela_7_recomendada_e_arterial(self):
        sec = secao({"pavimento": [via(classe="arterial", N=2e6, cbr_sub_base=20)]}, "pavimento")
        self.assertFalse(com(sec, "VERIFICAR", "Tabela 7"))
        self.assertTrue(com(sec, "ALERTA", "Tabela 7", "recomendado"))
        self.assertTrue(com(sec, "ALERTA", "2.2.4", "pequeno porte", "canteiro central", "5,0×10⁶"))
        sec = secao({"pavimento": [via(classe="arterial", N=6e6, cbr_sub_base=20)]}, "pavimento")
        self.assertFalse(com(sec, "ALERTA", "pequeno porte"))

    def test_12_largura_da_base(self):
        v = via(extensao_m=100, largura_m=7, volume_base_m3=126, volume_sub_base_m3=180, area_revestimento_m2=700)
        sec = secao({"pavimento": [v]}, "pavimento")            # base 100 × 7 × 0,15 = 105 < 126
        self.assertTrue(com(sec, "ALERTA", "3.2", "base", "sarjeta"))
        self.assertFalse(com(sec, "VERIFICAR", "3.2"))
        sec = secao({"pavimento": [dict(v, largura_base_m=8.4)]}, "pavimento")   # 100 × 8,4 × 0,15 = 126
        self.assertFalse(com(sec, "VERIFICAR", "3.2", "de base"))
        self.assertTrue(com(sec, "VERIFICAR", "3.2", "sub-base", "168"))     # 100 × 8,4 × 0,20 = 168 ≠ 180


def ns(greides, terrenos, dist, **kw):
    est = [{"estaca": str(i), "dist_m": d, "cota_greide": g, "cota_terreno": t, "area_corte_m2": 0,
            "area_aterro_m2": 0} for i, (g, t, d) in enumerate(zip(greides, terrenos, dist))]
    return {"vias": [{"via": "Rua A", "estacas": est, "rampas_pct": [1], "cruzamentos": [{"estaca": "0"}], **kw}]}


class TestTerraplenagem(unittest.TestCase):
    def test_11_volume_zero_rampa_curta_e_texto(self):
        sec = secao({"terraplenagem": ns([800, 800.2], [800, 800.2], [0, 20], espessura_pavimento_cm=0)},
                    "terraplenagem")
        self.assertFalse(com(sec, "VERIFICAR", "não encontrado"))     # áreas de corte e aterro todas 0
        sec = secao({"terraplenagem": ns([800, 800.6, 801], [800, 800.6, 801], [0, 3, 23],
                                         espessura_pavimento_cm=0)}, "terraplenagem")
        self.assertFalse(com(sec, "VERIFICAR", "Rampa"))              # 0,6 m em 3 m não é rampa de 20 %
        sec = secao({"terraplenagem": ns([800, 800], [800.30, 800], [0, 20], espessura_pavimento_cm=38)},
                    "terraplenagem")
        self.assertTrue(com(sec, "VERIFICAR", "Estaca 0: corte de 0,68 m no subleito (terreno 800,30; subleito "
                            "799,62 = greide 800,00 − pavimento 0,38)"))


class TestNotaIDF(unittest.TestCase):
    def test_13_nota_da_equacao_1(self):
        txt = (RAIZ / "normas" / "lei_9511_2014_drenagem.txt").read_text(encoding="utf-8")
        nota = next(l for l in txt.splitlines() if l.startswith("[Nota do robô") and "B1" in l)
        self.assertIn("não é texto da lei", nota)
        self.assertIn("(T^(α + β / T^γ))^δ", nota)
        self.assertNotIn("(T^α + β / T^γ)^δ", nota)
        # a forma da nota é a que o código usa e é contínua com a Equação 2 em T = 8
        self.assertAlmostEqual(C.intensidade(8, 10, eq=1), C.intensidade(8, 10, eq=2), delta=0.1)


if __name__ == "__main__":
    unittest.main()
