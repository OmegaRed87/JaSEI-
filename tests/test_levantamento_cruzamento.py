"""Cruzamento robô × projetista (sei_levantamento): tolerância de 2 % ou 1 unidade, trechos só no desenho,
quadro-resumo herdado e geometria fora do recuo típico."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sei_levantamento as L
from tests.test_levantamento_quadros import planilha_gap


def trecho(de, para, comp, secao=0.6, tipo="simples", linha=11):
    return {"rede": "1", "de": de, "para": para, "comp": comp, "secao": secao, "tipo": tipo,
            "origem": f"GAP.xlsx, aba Planilha de Cálculo, linha {linha}"}


def casado(rot, med, secao=0.6, tipo="simples"):
    return {"comp_rotulo": rot, "comp_medido": med, "secao": secao, "tipo": tipo, "texto": f"{rot}m",
            "origem": "DWG GAP.dwg, camada GAP"}


class TestCruzamento(unittest.TestCase):
    def test_dentro_da_tolerancia(self):
        self.assertFalse(L.diverge(72.57, 72.60))
        self.assertTrue(L.diverge(100, 103))
        d = L.cruzar_gap([trecho("PV 1", "PV 2", 100)], {"casados": [casado(103, None)], "pv": 0}, None)
        self.assertEqual(len(d), 1)
        self.assertEqual(d[0]["dif_pct"], 3.0)
        self.assertEqual(d[0]["tipo"], "comprimento")

    def test_contagem(self):
        self.assertFalse(L.diverge(13, 14, contagem=True))
        self.assertTrue(L.diverge(13, 15, contagem=True))

    def test_so_no_desenho(self):
        d = L.cruzar_gap([trecho("PV 1", "PV 2", 72.57)],
                         {"casados": [casado(72.57, None), casado(55.77, None, 0.9)], "pv": 0}, None)
        self.assertEqual([x["tipo"] for x in d], ["só no desenho"])
        self.assertEqual(d[0]["robo"], 55.77)

    def test_so_no_quadro(self):
        d = L.cruzar_gap([trecho("PV 1", "PV 2", 72.57), trecho("PV 2", "PV 3", 101.13, 0.8)],
                         {"casados": [casado(72.57, None)], "pv": 0}, None)
        self.assertEqual([x["tipo"] for x in d], ["só no quadro"])

    def test_secao_diferente(self):
        d = L.cruzar_gap([trecho("PV 1", "PV 2", 72.57, 0.6)], {"casados": [casado(72.57, None, 0.8)], "pv": 0}, None)
        self.assertEqual([x["tipo"] for x in d], ["seção"])

    def test_resumo_herdado(self):
        d = L.cruzar_gap([trecho("PV 1", "PV 2", 157.76)], None, {0.6: 919.30, "_logradouros": ["Rua BD-08"]})
        self.assertEqual([x["tipo"] for x in d], ["resumo"])
        self.assertIn("Rua BD-08", d[0]["onde"])

    def test_geometria_fora_do_recuo(self):
        cas = [casado(72.57, 67.02), casado(101.13, 95.58), casado(55.77, 50.28), casado(39.71, 9.69)]
        quadro = [trecho("a", "b", 72.57), trecho("b", "c", 101.13), trecho("c", "d", 55.77), trecho("d", "e", 39.71)]
        d = L.cruzar_gap(quadro, {"casados": cas, "pv": 0}, None)
        self.assertEqual([(x["tipo"], x["projetista"]) for x in d], [("geometria — conferir", 39.71)])

    def test_rotulo_so_diametro_confere_contagem(self):
        self.assertEqual([(r["comp"], r["secao"]) for r in L.rotulos_de_texto("Ø600mm")], [(None, 0.6)])
        self.assertEqual([(r["secao"], r["tipo"]) for r in L.rotulos_de_texto("2XØ1200mm")], [(1.2, "dupla")])
        quadro = [trecho("a", "b", 126.2), trecho("b", "c", 74.34), trecho("c", "d", 80.33, 0.8)]
        cas = [casado(None, 120.0), casado(None, 70.0), casado(None, 75.0, 0.8), casado(None, 60.0, 0.8),
               casado(None, 50.0, 0.8)]
        d = L.cruzar_gap(quadro, {"casados": cas, "pv": 0}, None)
        self.assertEqual([(x["tipo"], x["robo"], x["projetista"]) for x in d], [("contagem — conferir", 3, 1)])
        self.assertIn("Ø0,80", d[0]["item"])

    def test_levantamento_classifica_arquivos(self):
        with tempfile.TemporaryDirectory() as tmp:
            gap = planilha_gap(tmp)
            dwg = Path(tmp) / "JOAO LEITE_GAP_PB_REDE 1_rev 03.dwg"
            dwg.write_bytes(b"AC1027")
            med = {"gap": {"casados": [casado(72.57, None), casado(101.13, None, 0.8)], "pv": 0}, "pav": {"areas": []}}
            with mock.patch.object(L, "medir_dwg", return_value=med):
                lev = L.levantamento([gap, dwg])
        self.assertEqual(len(lev["gap"]["trechos"]), 2)
        self.assertEqual(lev["divergencias"], [])
        self.assertEqual({a["tipo"] for a in lev["arquivos"]}, {"quadro GAP", "DWG"})
        self.assertEqual(lev["sem_medida"], [])

    def test_so_a_revisao_mais_nova_de_cada_arquivo(self):
        with tempfile.TemporaryDirectory() as tmp:
            novo = planilha_gap(tmp)                                  # GAP_REDE 1_rev 03.xlsx
            velho = Path(tmp) / "GAP_REDE 1_rev 02.xlsx"
            velho.write_bytes(novo.read_bytes())
            lev = L.levantamento([velho, novo])
        self.assertEqual(len(lev["gap"]["trechos"]), 2)
        self.assertEqual(lev["descartados"], ["GAP_REDE 1_rev 02.xlsx"])
        self.assertEqual(L.revisao_do_desenho("JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg"), "03")

    def test_rede_sem_desenho_avisa(self):
        with tempfile.TemporaryDirectory() as tmp:
            lev = L.levantamento([planilha_gap(tmp)])
        self.assertEqual(len(lev["sem_medida"]), 1)
        self.assertIn("rede 1", lev["sem_medida"][0])


if __name__ == "__main__":
    unittest.main()
