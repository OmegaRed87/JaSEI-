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


def trecho(**kw):
    t = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50, "cota_terreno_mont": 800, "cota_terreno_jus": 799.5,
         "cota_fundo_mont": 798.0, "cota_fundo_jus": 797.5, "dn": 400, "area_ha": 0.5}
    t.update(kw)
    return t


def rede(*trechos, **par):
    return {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10, **par}, "rede": list(trechos)}


class TestRede(unittest.TestCase):
    def test_02_recobrimento_uma_parede_e_tolerancia(self):
        # 1,45 m de profundidade − 0,40 × 1,1 = 1,01 m (antes: 1,45 − 0,48 = 0,97 → VERIFICAR)
        sec = secao(rede(trecho(cota_fundo_mont=798.55, cota_fundo_jus=798.05)), "rede")
        self.assertFalse(com(sec, "VERIFICAR", "Recobrimento"))
        sec = secao(rede(trecho(cota_fundo_mont=798.575, cota_fundo_jus=798.075)), "rede")   # 0,985 m
        self.assertFalse(com(sec, "VERIFICAR", "Recobrimento"))
        self.assertTrue(com(sec, "ALERTA", "Recobrimento", "2 cm"))
        sec = secao(rede(trecho(cota_fundo_mont=798.7, cota_fundo_jus=798.2)), "rede")       # 0,85 m (parede 45 mm)
        self.assertTrue(com(sec, "VERIFICAR", "Recobrimento estimado de 0,85 m", "poço de visita PV1",
                            "terreno 800,00", "fundo 798,70", "parede, estimada", "1,00 m sobre o pavimento",
                            "confirme se o trecho fica sob a via"))

    def test_03_recobrimento_fora_da_via(self):
        raso = dict(cota_fundo_mont=798.7, cota_fundo_jus=798.2)
        for kw in ({"pv_jus": "E.L. 1"}, {"pv_mont": "CAIXA 2"}, {"fora_da_via": True},
                   {"fonte": "Prancha 3, planilha da rede de lançamento"},
                   {"pv_jus": "RES"}, {"pv_mont": "V02"}, {"pv_jus": "Reservatório 1"}, {"pv_jus": "R2-RES"},
                   {"pv_mont": "R1-V01"}):   # 2026-11-12.1
            sec = secao(rede(trecho(**raso, **kw)), "rede")
            self.assertFalse(com(sec, "VERIFICAR", "Recobrimento"), kw)
            self.assertTrue(com(sec, "ALERTA", "Recobrimento", "proteção do tubo"), kw)
        sec = secao(rede(trecho(**raso, fonte="Tabela dos poços de visita (SEI 1)")), "rede")
        self.assertTrue(com(sec, "VERIFICAR", "Recobrimento", "Documento: Tabela dos poços de visita (SEI 1)."))

    def test_03b_recobrimento_diz_a_extensao_e_orienta(self):
        # 2026-11-12.1: 0,86 m de recobrimento a montante e 2,60 m a jusante: só o começo do trecho fica abaixo de 1,00 m
        sec = secao(rede(trecho(cota_fundo_mont=798.7, cota_fundo_jus=796.46, extensao=13.57)), "rede")
        self.assertTrue(com(sec, "VERIFICAR", "Recobrimento estimado de 0,85 m", "Só 1,1 m do trecho, junto a PV1",
                            "confirme se o trecho fica sob a via", "chegada a reservatório"))
        self.assertFalse(C.fora_da_via({"pv_mont": "PV3", "pv_jus": "PV4", "descricao": "Residencial Boa Vista"}))

    def test_04_n_retrocalculado(self):
        def caso(n_real, hd=0.75):
            q = C.q_plena(0.6, n_real, 0.01) * C.q_rel(hd) * 1000      # L/s com 1 % de declividade
            t = trecho(dn=600, area_ha=0, cota_fundo_jus=797.5, cota_fundo_mont=798.0, q_proj_ls=q, hd_proj=hd)
            return secao(rede(t), "rede")
        sec = caso(0.015)
        self.assertFalse(com(sec, "VERIFICAR", "h/D"))
        self.assertTrue(com(sec, "ALERTA", "não declara", "retrocalculado", "0,0150", "dentro da faixa"))
        self.assertEqual(sec["tabela"][0]["n"], 0.015)
        sec = caso(0.022)
        self.assertTrue(com(sec, "ALERTA", "fora da faixa", "0,0220"))
        self.assertEqual(sec["tabela"][0]["n"], 0.013)

    def test_05_soma_das_vazoes_parciais_e_tc_da_cabeceira(self):
        a = trecho(pv_mont="A", pv_jus="C", extensao=140, cota_fundo_mont=798.0, cota_fundo_jus=797.75, area_ha=1.0,
                   cota_terreno_mont=800, cota_terreno_jus=800, tc_proj=5)
        b = dict(a, pv_mont="B")
        c = trecho(pv_mont="C", pv_jus="D", extensao=140, cota_fundo_mont=797.75, cota_fundo_jus=797.05, area_ha=0.5,
                   dn=600, cota_terreno_mont=800, cota_terreno_jus=800)
        tab = {x["Trecho"]: x for x in secao(rede(a, b, c), "rede")["tabela"]}
        self.assertEqual(tab["A→C"]["tc montante (min)"], 5)           # tc declarado na cabeceira, não o tc inicial
        qa, qc = tab["A→C"]["Q parâmetros do projeto (L/s)"], tab["C→D"]["Q parâmetros do projeto (L/s)"]
        soma = 2 * qa + qc * 0.5 / 2.5
        sec = secao(rede(dict(a, q_proj_ls=qa), dict(b, q_proj_ls=qa), dict(c, q_proj_ls=soma)), "rede")
        self.assertFalse(com(sec, "VERIFICAR", "C→D", "não confere"))
        self.assertTrue(com(sec, "ALERTA", "C→D", "soma das vazões parciais", "a favor da segurança"))
        sec = secao(rede(dict(a, q_proj_ls=qa), dict(b, q_proj_ls=qa), dict(c, q_proj_ls=soma * 1.2)), "rede")
        self.assertTrue(com(sec, "VERIFICAR", "C→D", "não confere"))

    def test_07_unidades_orificio_e_declividade(self):
        def qs(d):
            r = {"area_ha": 2, "c_pos": 0.7, "tc_min": 10, "kc": 1.3, "d_orificio": d, "profundidade_util": 1.5}
            return secao({"reservatorio": r}, "reservatorio")["tabela"][0]["Q saída (m³/s)"]
        self.assertAlmostEqual(qs("30 cm"), qs("0,3 m"))
        self.assertAlmostEqual(qs("300 mm"), qs(0.3))
        self.assertAlmostEqual(qs(300), qs(0.3))
        for decl in ("1,0", 1.0, "1%", "0,01 m/m"):         # cotas dão 1 %
            sec = secao(rede(trecho(declividade=decl)), "rede")
            self.assertFalse(com(sec, "VERIFICAR", "Declividade declarada"), decl)
        sec = secao(rede(trecho(declividade="0,2")), "rede")  # 0,2 % ≠ 1 % (antes lia 0,2 m/m = 20 %)
        self.assertTrue(com(sec, "VERIFICAR", "Declividade declarada de 0,20%"))

    def test_08_tc_inicial(self):
        sec = secao(rede(trecho(), tc_inicial=12), "rede")
        self.assertFalse(com(sec, "VERIFICAR", "tc inicial"))
        self.assertTrue(com(sec, "ALERTA", "tc inicial", "percurso na sarjeta"))
        self.assertEqual(sec["tabela"][0]["tc montante (min)"], 12)
        sec = secao(rede(trecho(), tc_inicial=4), "rede")
        self.assertTrue(com(sec, "VERIFICAR", "tc inicial", "5 min"))
        self.assertEqual(sec["tabela"][0]["tc montante (min)"], 5)


def sarjeta(**kw):
    s = {"pv_mont": "PV1", "pv_jus": "PV2", "lado": "D", "area_ha": 0.3, "declividade_pct": 2.0, "tc": 10}
    s.update(kw)
    return s


class TestSarjetas(unittest.TestCase):
    def test_tempo_de_concentracao_nao_positivo(self):
        for tc in (0, -9.79):
            with self.subTest(tc=tc):
                sec = secao({"sarjetas": [sarjeta(tc=tc)]}, "sarjetas")
                self.assertTrue(com(sec, "ALERTA", "Tempo de concentração", "não verificado"))
                self.assertFalse(sec["tabela"])

    def test_06_sarjeta(self):
        cap15 = secao({"sarjetas": [sarjeta()]}, "sarjetas")["tabela"][0]["Capac. admissível (L/s)"]
        sec = secao({"sarjetas": [sarjeta(lamina=0.10)]}, "sarjetas")       # a lâmina declarada não reduz a capacidade
        self.assertEqual(sec["tabela"][0]["Capac. admissível (L/s)"], cap15)
        sec = secao({"sarjetas": [sarjeta(lamina="17 cm")]}, "sarjetas")
        self.assertTrue(com(sec, "VERIFICAR", "17 cm", "15 cm"))
        sec = secao({"sarjetas": [sarjeta(declividade_pct=0.4)]}, "sarjetas")
        self.assertTrue(com(sec, "VERIFICAR", "0,5%", "4.2.3") or [i for i in sec["itens"] if i["base"].endswith("4.2.3")])
        grande = sarjeta(area_ha=3.0)                                        # Q bem acima da capacidade
        sec = secao({"sarjetas": [dict(grande, n_bl=0)]}, "sarjetas")    # sem n_bl é ALERTA (dado ausente)
        self.assertTrue(com(sec, "VERIFICAR", "não há boca de lobo"))
        sec = secao({"sarjetas": [dict(grande, n_bl=1, cap_bl_ls=50)]}, "sarjetas")
        self.assertFalse(com(sec, "VERIFICAR", "boca de lobo"))
        self.assertTrue(com(sec, "ALERTA", "50%", "Recomenda-se"))


class TestFaixasHidrologicas(unittest.TestCase):
    def test_hut_recusa_cn_acima_de_100(self):
        sec = secao({"hut": {"area_km2": 1, "tc_min": 20, "CN": 101}}, "hut")
        self.assertTrue(com(sec, "ALERTA", "CN", "não verificada"))
        self.assertFalse(sec["tabela"])

    def test_reservatorio_recusa_talude_negativo(self):
        sec = secao({"reservatorio": {"area_ha": 20, "c_pos": 0.6, "tc_min": 15,
                                     "talude_z": -1}}, "reservatorio")
        self.assertTrue(com(sec, "ALERTA", "Talude", "não verificado"))
        self.assertFalse(sec["tabela"])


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
