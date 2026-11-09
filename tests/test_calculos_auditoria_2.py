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
