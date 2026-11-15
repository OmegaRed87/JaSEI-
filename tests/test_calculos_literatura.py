"""🧮 Conferências baseadas na literatura técnica (normas/tecnica/): bueiros (Portaria 043/2021 art. 3º + DNIT),
dissipadores pelo número de Froude (Quadro 4.1, Henriques/ISEL), canais (Manning + velocidade admissível do
revestimento, Macra/Maccaferri) e lençol freático (DNIT, Módulo 6)."""
import unittest

import sei_calculos as C


def secao(ent, ident):
    _, conf = C.conferir(ent)
    return next(s for s in conf.secoes if s["id"] == ident)


def status(sec):
    return [i["status"] for i in sec["itens"]]


class TestBueiro(unittest.TestCase):
    def test_reproduz_tabelas_do_dnit(self):
        # tabela 2.5 (tubular como canal), 2.8 (celular como canal), 2.6 (orifício, H = 1,2D)
        for D, q in ((0.6, 0.43), (1.0, 1.53), (1.2, 2.42), (1.5, 4.22)):
            self.assertAlmostEqual(C.bueiro_canal("tubular", D)[0], q, delta=0.02)
        for B, H, q in ((1, 1, 1.71), (2, 1.5, 6.26), (3, 3, 26.58)):
            self.assertAlmostEqual(C.bueiro_canal("celular", H, B)[0], q, delta=0.02)
        for D, q in ((0.6, 0.67), (1.0, 2.40), (2.0, 13.58)):
            A = 3.141592653589793 * D * D / 4
            self.assertAlmostEqual(C.bueiro_orificio(A, 1.2 * D), q, delta=0.02)

    def test_vazao_acima_do_orificio_com_carga_maxima_da_portaria(self):
        # BSTC 1,0 m: orifício com H = D + 1 = 2,0 m dá 0,63·0,785·√(2g·2) ≈ 3,10 m³/s
        s = secao({"bueiros": [{"id": "B1", "dn": "1000 mm", "q_m3s": 4.0, "hw_montante_m": 1.9}]}, "bueiros")
        self.assertIn("VERIFICAR", status(s))
        self.assertIn("Portaria", s["itens"][0]["base"])

    def test_afogado_mas_dentro_do_limite_so_alerta(self):
        s = secao({"bueiros": [{"id": "B1", "dn": 1.0, "q_m3s": 2.5, "hw_montante_m": 1.6,
                                "dissipador_saida": "bacia de impacto"}]}, "bueiros")
        self.assertNotIn("VERIFICAR", status(s))
        self.assertTrue(any(i["tipo"] == "bibliografia" and "afogado" in i["texto"] for i in s["itens"]))

    def test_nivel_declarado_acima_de_1m_da_aduela(self):
        s = secao({"bueiros": [{"id": "BSCC", "tipo": "celular", "base_m": 2, "altura_m": 2, "q_m3s": 8,
                                "hw_montante_m": 3.4}]}, "bueiros")
        self.assertIn("VERIFICAR", status(s))

    def test_sem_nivel_a_montante_avisa_estudo(self):
        s = secao({"bueiros": [{"id": "B1", "dn": 1.0, "q_m3s": 1.0}]}, "bueiros")
        self.assertTrue(any("nível de água a montante" in i["texto"] for i in s["itens"]))

    def test_dimensoes_em_cm(self):
        self.assertAlmostEqual(C.metros("100 cm"), 1.0)
        self.assertAlmostEqual(C.metros("1000"), 1.0)
        self.assertAlmostEqual(C.metros("1,2 m"), 1.2)


class TestDissipador(unittest.TestCase):
    def test_tipo_iv_fora_da_faixa(self):
        # V = 6 m/s, lâmina 0,3 m: Fr = 6/√(9,81·0,3) ≈ 3,5 → USBR IV cabe; com 0,1 m, Fr ≈ 6,1 → não cabe
        ok = secao({"dissipadores": [{"id": "L1", "tipo": "bacia tipo IV", "v_ms": 6, "lamina_m": 0.3}]}, "dissipadores")
        self.assertIn("OK", status(ok))
        fora = secao({"dissipadores": [{"id": "L1", "tipo": "bacia tipo IV", "v_ms": 6, "lamina_m": 0.1}]},
                     "dissipadores")
        self.assertIn("ALERTA", status(fora))
        self.assertNotIn("VERIFICAR", status(fora))

    def test_impacto_acima_de_11_m3s(self):
        s = secao({"dissipadores": [{"id": "L1", "tipo": "Bacia de impacto USBR VI (Peterka)", "q_m3s": 14,
                                     "v_ms": 5, "lamina_m": 0.8}]}, "dissipadores")
        self.assertTrue(any("fora da faixa" in i["texto"] for i in s["itens"]))

    def test_tipo_desconhecido_lista_os_que_cabem(self):
        s = secao({"dissipadores": [{"id": "L1", "tipo": "", "v_ms": 3, "lamina_m": 0.5}]}, "dissipadores")
        self.assertIn("tapete de enrocamento", s["itens"][0]["texto"])

    def test_froude_pelo_diametro_quando_falta_a_lamina(self):
        s = secao({"dissipadores": [{"id": "L1", "tipo": "tapete de enrocamento", "q_m3s": 0.5, "dn": 600}]},
                  "dissipadores")
        self.assertIsNotNone(s["tabela"][0]["Froude"])


class TestCanal(unittest.TestCase):
    def test_transborda(self):
        # retangular 1,0 m x 0,5 m, n 0,015, I 0,5 %: com 2 m³/s a lâmina passa de 0,5 m
        s = secao({"canais": [{"id": "C1", "q_m3s": 2, "base_m": 1, "altura_m": 0.5, "n": 0.015,
                               "declividade": "0,5%", "revestimento": "concreto"}]}, "canais")
        self.assertIn("VERIFICAR", status(s))

    def test_manning_confere_conta_a_mao(self):
        # b = 2, z = 0, n = 0,015, I = 1 %, y = 0,5: A = 1, R = 1/3, Q = 1·(1/3)^(2/3)·0,1/0,015 ≈ 3,205
        s = secao({"canais": [{"id": "C1", "q_m3s": 3.205, "base_m": 2, "altura_m": 1, "n": 0.015,
                               "declividade": 1}]}, "canais")
        self.assertAlmostEqual(s["tabela"][0]["Lâmina Manning (m)"], 0.5, delta=0.01)

    def test_velocidade_acima_do_colchao(self):
        s = secao({"canais": [{"id": "C1", "q_m3s": 10, "base_m": 2, "talude_z": 1.5, "altura_m": 2, "n": 0.025,
                               "declividade": "3%", "revestimento": "Colchão Reno 0,17 m"}]}, "canais")
        self.assertTrue(any(i["status"] == "ALERTA" and "admissível" in i["texto"] for i in s["itens"]))


class TestLencol(unittest.TestCase):
    def test_na_raso_sem_drenagem_profunda(self):
        s = secao({"pavimento": [{"via": "Rua A", "classe": "local com passagem", "N": 1e5, "cbr_subleito": 10,
                                  "na_abaixo_subleito_m": 0.8}]}, "lencol")
        self.assertIn("ALERTA", status(s))

    def test_com_drenagem_profunda_nao_alerta(self):
        s = secao({"pavimento": [{"via": "Rua A", "classe": "local com passagem", "N": 1e5, "cbr_subleito": 10,
                                  "na_abaixo_subleito_m": 0.8, "drenagem_profunda": True}]}, "lencol")
        self.assertEqual(status(s), [])


if __name__ == "__main__":
    unittest.main()
