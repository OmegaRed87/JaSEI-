"""Revisão 2: bacias PWD e WES pelo Quadro 4.1 (Henriques, ISEL): Fr < 2, V < 2 m/s e 0,45 < D < 1,85 m."""
import unittest

import sei_calculos as C


def status(ent):
    _, conf = C.conferir({"dissipadores": [ent]})
    return [i["status"] for i in next(s for s in conf.secoes if s["id"] == "dissipadores")["itens"]]


class TestPwdWes(unittest.TestCase):
    def test_dentro_da_faixa(self):
        for tipo in ("bacia tipo PWD", "bacia tipo WES"):
            self.assertEqual(status({"id": "S1", "tipo": tipo, "v_ms": 1.5, "lamina_m": 0.5, "dn": 600}), ["OK"])

    def test_velocidade_acima_de_2(self):
        for tipo in ("bacia tipo PWD", "bacia tipo WES"):
            self.assertEqual(status({"id": "S1", "tipo": tipo, "v_ms": 3, "lamina_m": 1.0, "dn": 1000}), ["ALERTA"])

    def test_diametro_fora_de_045_a_185(self):
        for dn in (300, 2000):
            self.assertEqual(status({"id": "S1", "tipo": "bacia tipo PWD", "v_ms": 1.5, "lamina_m": 0.5, "dn": dn}),
                             ["ALERTA"])


if __name__ == "__main__":
    unittest.main()
