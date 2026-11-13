"""2026-11-12.13: reservatório com mais de uma descarga de fundo igual (n_orificios)."""
import unittest

import sei_calculos as C

BACIA = {"area_ha": 92.31, "c_pos": 0.5, "tc_min": 11.6, "T": 10, "cd_orificio": 0.63, "d_orificio": 1.0,
         "profundidade_util": 2.5, "qs_proj": 6.27, "volume_proj": 19500.0}


def itens(ent):
    res, conf = C.conferir(ent)
    return [i for s in conf.secoes for i in s["itens"]]


class DescargasTests(unittest.TestCase):
    def test_duas_descargas_somam(self):
        uma = [i for i in itens({"reservatorio": dict(BACIA)}) if i["ref"] == "Vazão de saída"]
        duas = [i for i in itens({"reservatorio": dict(BACIA, n_orificios=2)}) if i["ref"] == "Vazão de saída"]
        self.assertTrue(any(i["status"] == "VERIFICAR" and "3.099,5 L/s" in i["texto"] for i in uma))
        self.assertTrue(all(i["status"] == "OK" for i in duas) and any("6.199,0 L/s" in i["texto"] for i in duas))


if __name__ == "__main__":
    unittest.main()
