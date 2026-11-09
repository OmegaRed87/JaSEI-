"""2026-11-09.6: tabela de atributos de bloco e contagem de blocos por camada no resumo do DWG."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_dwg


def ins(bloco, cam, atr, p=(10.0, 20.0)):
    return {"t": "INSERT", "cam": cam, "esp": "modelo", "bloco": bloco, "p": p,
            "atr": [(t, v, (0, 0), 1.0, 0.0) for t, v in atr]}


def desenho(ents):
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}


class TabelaAtributos(unittest.TestCase):
    def test_tabela_ordenada_por_nome(self):
        ents = [ins("COTAS_PV", "PV", [("COTA", c), ("NOME_PV", n)], (i, 2 * i))
                for i, (n, c) in enumerate([("PV10", "5.1"), ("PV2", "6.2"), ("PV1", "7.3")])]
        t = sei_dwg.resumir(desenho(ents), "x.dwg")
        self.assertIn("TABELA DE ATRIBUTOS COTAS_PV (camada PV)", t)
        linhas = t.split("\n")
        i = linhas.index("COTA | NOME_PV | X / Y")
        self.assertEqual(linhas[i + 1:i + 4], ["7.3 | PV1 | 2,00 / 4,00", "6.2 | PV2 | 1,00 / 2,00", "5.1 | PV10 | 0,00 / 0,00"])

    def test_uma_tag_mantem_formato_antigo(self):
        t = sei_dwg.resumir(desenho([ins("B", "L", [("N", "1")]), ins("B", "L", [("N", "2")])]), "x.dwg")
        self.assertNotIn("TABELA DE ATRIBUTOS", t)
        self.assertIn("- B (camada L): 2 — N=1; N=2", t)

    def test_contagem_por_camada(self):
        t = sei_dwg.resumir(desenho([ins("1", "Boca de Lobo", []), ins("1", "Boca de Lobo", []), ins("1", "Outra", [])]), "x.dwg")
        self.assertIn("- 1 (camada Boca de Lobo): 2", t)
        self.assertIn("- 1 (camada Outra): 1", t)

    def test_tabela_sobrevive_ao_corte(self):
        ents = [ins("PV", "PV", [("NOME_PV", f"PV{i}"), ("COTA", str(i))]) for i in range(5)]
        ents += [{"t": "TEXT", "cam": "T", "esp": "modelo", "txt": "texto solto %d " % i + "x" * 100, "p": (0, 0), "h": 1, "rot": 0}
                 for i in range(400)]
        t = sei_dwg.resumir(desenho(ents), "x.dwg")
        self.assertLessEqual(len(t), sei_dwg.MAX_CHARS + 100)
        pass
        self.assertIn("PV4", t.split("TEXTOS DO DESENHO")[0])
        self.assertIn("resumo cortado", t)

    def test_limite_de_linhas_por_tabela(self):
        ents = [ins("PV", "PV", [("NOME_PV", f"PV{i}"), ("COTA", str(i))]) for i in range(310)]
        self.assertIn("... e mais 110", sei_dwg.resumir(desenho(ents), "x.dwg"))


if __name__ == "__main__":
    unittest.main()
