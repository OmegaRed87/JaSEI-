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


if __name__ == "__main__":
    unittest.main()
