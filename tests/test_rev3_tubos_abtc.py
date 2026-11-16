"""Carga móvel sobre tubos de concreto pelo modelo do guia da ABTC (superposição das rodas do veículo de 450 kN)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sei_tubos as T  # noqa: E402


class CargaMovelABTC(unittest.TestCase):
    def test_exemplo_do_guia_abtc_dn600(self):
        # ABTC, Guia do Consumidor 2021, pág. 20 (exemplo prático, DN 600, De = 720 mm, veículo de 450 kN)
        for h, esperado in ((2.25, 8.07), (2.50, 7.24)):
            with self.subTest(h=h):
                self.assertAlmostEqual(esperado, T.carga(0.6, h)["roda"], delta=0.02 * esperado)

    def test_recobrimento_pequeno_vale_a_roda_isolada(self):
        # 0,5 m, DN 600: a roda isolada (1,2 × 75 / (0,90 × 1,20) × 0,72 = 60,0 kN/m) pesa mais que as três rodas
        # espalhadas (34,8 kN/m): vale a mais desfavorável, e a classe não baixa em recobrimento raso
        self.assertAlmostEqual(1.2 * 75 / (0.90 * 1.20) * 0.72, T.carga(0.6, 0.5)["roda"], places=6)
        self.assertGreater(T.carga(0.6, 0.5)["roda"], 1.2 * 225 / (4.656 * 1.2) * 0.72)

    def test_sem_salto_fora_dos_degraus_do_impacto(self):
        for dn in (0.4, 0.6, 1.0):
            for i in range(2, 100):
                h = i * 0.05
                if min(abs(h - x) for x in (0.3, 0.6, 0.9)) < 0.06:   # degrau do coeficiente de impacto
                    continue
                with self.subTest(dn=dn, h=h):
                    a, b = T.carga(dn, h - 1e-6)["roda"], T.carga(dn, h + 1e-6)["roda"]
                    self.assertAlmostEqual(a, b, delta=1e-4 * a)   # contínua: só a inclinação da curva

    def test_carga_movel_nao_cresce_com_a_profundidade(self):
        for dn in (0.4, 0.6, 1.0, 1.5):
            anterior = float("inf")
            for i in range(1, 101):
                q = T.carga(dn, i * 0.05)["roda"]
                self.assertLessEqual(q, anterior + 1e-9, (dn, i * 0.05))
                anterior = q

    def test_recobrimento_grande(self):
        # 6 rodas (450 kN) em (0,20 + 1,4·(5 + 0,54) + 3,0) × (0,50 + 7,0 + 2,0), na largura De = 0,72 m
        q = T.carga(0.6, 5.0)["roda"]
        self.assertAlmostEqual(450 / (10.956 * 9.5) * 0.72, q, places=6)
        self.assertGreater(T.carga(0.6, 5.0)["terra"], 10 * q)


if __name__ == "__main__":
    unittest.main()
