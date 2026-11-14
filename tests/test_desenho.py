"""2026-11-12.11: desenho de apoio das justificativas (perfil dos trechos da rede)."""
import unittest
import xml.etree.ElementTree as ET

import sei_desenho as D

T36 = {"de": "PV3", "para": "PV6", "extensao": 20.0, "dn": 0.60, "greide_mont": 818.053, "greide_jus": 817.350,
       "fundo_mont": 816.153, "fundo_jus": 815.450}
T67 = {"de": "PV6", "para": "PV7", "extensao": 26.64, "dn": 600, "greide_mont": 817.350, "greide_jus": 818.153,
       "fundo_mont": 815.550, "fundo_jus": 815.403}


class PerfilTests(unittest.TestCase):
    def test_saida_acima_da_chegada_e_destacada(self):
        f = D.figura({"tipo": "perfil", "trechos": [T36, T67], "legenda": "PV6 <b>"})
        for parte in ("saída 0,10 m acima da chegada", "815,450", "815,550", "greide 817,350", "PV3→PV6 · 20,00 m",
                      "DN 0,60 · 3,51%", "DN 0,60 · 0,55%", "PV6 &lt;b&gt;", "escala vertical ampliada"):
            self.assertIn(parte, f)
        for parte in ("chegada: 815,450", "saída: 815,550", "água parada", "cerca de 2,8 m de tubo"):
            self.assertIn(parte, f)                                   # o detalhe do fundo do poço vem junto
        for svg in f.split("</svg>")[:-1]:
            ET.fromstring(svg[svg.index("<svg"):] + "</svg>")         # cada desenho é XML bem formado

    def test_degrau_so_fica_em_destaque_acima_de_dois_metros(self):
        baixo = dict(T67, fundo_mont=813.0, fundo_jus=812.9)          # degrau de 2,45 m no PV6
        f = D.figura({"trechos": [T36, baixo]})
        self.assertIn("degrau de 2,45 m", f)
        self.assertIn('font-weight="bold" font-family="DejaVu Sans, sans-serif">degrau de 2,45 m', f)
        pequeno = dict(T67, fundo_mont=815.0, fundo_jus=814.9)        # 0,45 m: aparece, sem destaque
        self.assertIn('font-weight="normal" font-family="DejaVu Sans, sans-serif">degrau de 0,45 m', D.figura({"trechos": [T36, pequeno]}))

    def test_recobrimento_menor_que_um_metro_e_anotado(self):
        raso = dict(T36, fundo_mont=817.0, fundo_jus=816.3)           # 1,05 m de profundidade com DN 0,60
        f = D.figura({"trechos": [raso]})
        self.assertIn("recobrimento 0,39 m", f)
        self.assertNotIn("recobrimento", D.figura({"trechos": [T36]}))   # 1,90 m de profundidade: nada a anotar
        self.assertIn("tubo aflora", D.figura({"trechos": [dict(T36, fundo_jus=817.2)]}))

    def test_dados_ruins_nao_geram_desenho(self):
        for d in (None, {}, {"trechos": []}, {"trechos": [{"de": "A", "para": "B"}]}, {"tipo": "foto", "trechos": [T36]},
                  {"trechos": [dict(T36, extensao=0)]}, {"trechos": [dict(T36, fundo_jus="abc")]}):
            self.assertEqual("", D.figura(d), d)

    def test_nome_do_poco_vai_escapado(self):
        f = D.figura({"trechos": [dict(T36, de="<script>")]})
        self.assertNotIn("<script>", f)
        self.assertIn("&lt;script&gt;", f)




class DesenhoDaRede(unittest.TestCase):
    """2026-11-13: o robô desenha o perfil das justificativas de cotas a partir da planilha (sem depender do modelo)."""
    REDE = [{"pv_mont": "PV-01", "pv_jus": "PV-02", "extensao": "23,24", "dn": 600, "cota_terreno_mont": "785,966",
             "cota_terreno_jus": "783,400", "cota_fundo_mont": "784,216", "cota_fundo_jus": "781,900", "fonte": "planilha"},
            {"pv_mont": "PV-02", "pv_jus": "PV EXIST.", "extensao": "9,0", "dn": 600, "cota_terreno_mont": "783,400",
             "cota_terreno_jus": "783,0", "cota_fundo_mont": "781,900", "cota_fundo_jus": "781,10"},
            {"pv_mont": "PV INT", "pv_jus": "PV-01", "extensao": "4,80", "dn": 600, "cota_terreno_mont": "788,240",
             "cota_terreno_jus": "785,966", "cota_fundo_mont": "784,260", "cota_fundo_jus": "784,216"}]

    def test_recobrimento_do_pv2_gera_perfil_em_volta(self):
        import sei_desenho
        d = sei_desenho.desenho_da_rede("Recobrimento no PV 2 abaixo de 1,00 m", self.REDE)
        self.assertEqual([t["de"] for t in d["trechos"]] + [d["trechos"][-1]["para"]], ["PV INT", "PV-01", "PV-02", "PV EXIST."])
        self.assertIn("<svg", sei_desenho.figura(d))

    def test_sem_cotas_ou_sem_pv_conhecido_nao_desenha(self):
        import sei_desenho
        self.assertIsNone(sei_desenho.desenho_da_rede("Apresentar a ART do PV-02", self.REDE))
        self.assertIsNone(sei_desenho.desenho_da_rede("Cota de fundo do PV 99", self.REDE))


class DesenhosDeTerraplenagemEPavimentacao(unittest.TestCase):
    """2026-11-13: perfil de terraplenagem, rampas e K, e seção do pavimento, a partir dos dados de cálculo."""
    ENTRADA = {"terraplenagem": {"vias": [
        {"via": "Rua RPE-1", "espessura_pavimento_cm": 35, "estacas": [
            {"estaca": "0+0", "dist_m": 0, "cota_terreno": 743.14, "cota_greide": 743.14},
            {"estaca": "1+0", "dist_m": 20, "cota_terreno": 741.721, "cota_greide": 743.037},
            {"estaca": "2+0", "dist_m": 40, "cota_terreno": 742.5, "cota_greide": 742.9}]},
        {"via": "Rua RPE-26", "rampas_pct": [4.01, 10.2, 3.0],
         "curvas_verticais": [{"pi": "PIV 1+11,659", "L_m": 36.367, "i1_pct": -4.01, "i2_pct": -10.2}]},
        {"via": "Rua RPE-2", "rampas_pct": [3.6, 9.64]}]},
        "pavimento": [{"via": "Vias locais", "cbr_base": 40, "camadas": [{"camada": "revestimento", "espessura_cm": 3},
                                                                         {"camada": "base", "espessura_cm": 15}]}]}

    def test_corte_e_aterro_viram_perfil_da_via_citada(self):
        import sei_desenho as S
        d = S.desenho_automatico("Aterro de 1,31 m no subleito da Rua RPE-1", self.ENTRADA)
        self.assertEqual((d["tipo"], d["via"]), ("greide", "Rua RPE-1"))
        svg = S.figura(d)
        self.assertIn("aterro 0,97 m", svg)            # 743,037 − 0,35 − 741,721
        self.assertNotIn("0+0</text>" * 2, svg)

    def test_rampa_e_k_sem_estacas_e_via_certa(self):
        import sei_desenho as S
        d = S.desenho_automatico("Rampa de 10,20% e K de 5,9 na Rua RPE-26", self.ENTRADA)
        self.assertEqual((d["tipo"], d["via"]), ("rampas", "Rua RPE-26"))     # RPE-2 não casa dentro de RPE-26
        self.assertAlmostEqual(d["curvas"][0]["K"], 36.367 / 6.19, places=3)
        self.assertIn("10,20%", S.figura(d))

    def test_camadas_e_nada_quando_nao_cabe(self):
        import sei_desenho as S
        d = S.desenho_automatico("Revestimento de 3 cm abaixo do mínimo", self.ENTRADA)
        self.assertEqual(d["tipo"], "camadas")
        self.assertIn("CBR 40%", S.figura(d))
        self.assertIsNone(S.desenho_automatico("Apresentar a ART", self.ENTRADA))


if __name__ == "__main__":
    unittest.main()
