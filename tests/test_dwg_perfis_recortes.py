"""2026-11-13: rampas e K dos perfis lidos do DWG, recortes das folhas com texto miúdo e legenda agrupada."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_dwg


def txt(t, p, h=1.0, cam="F-VT-NOTAVEL"):
    return {"t": "TEXT", "cam": cam, "cor": 7, "esp": "modelo", "txt": t, "p": p, "h": h, "rot": 0.0}


def desenho(ents):
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "folha_ativa": "01", "aviso": ""}


class Perfis(unittest.TestCase):
    DES = desenho([txt("RUA RPE - 2", (0.0, 100.0)), txt("RUA RPE - 26", (1000.0, 100.0)),
                   txt("ROTATORIA 3 X RUA RPE - 26", (990.0, 10.0)),      # rótulo de interseção não é título de perfil
                   txt("i=9,64%", (10.0, 0.0)), txt("i=-0,50%", (20.0, 0.0)), txt("k=12.5", (15.0, 5.0)),
                   txt("i=-10,20%", (1000.0, 0.0)), txt("k=5.878", (1005.0, 5.0)), txt("e=0.370", (1005.0, 6.0))])

    def test_le_todas_as_rampas_e_k_com_a_via(self):
        rampas, ks = sei_dwg.perfis(self.DES)
        self.assertEqual(sorted(rampas), [(0.5, "RUA RPE - 2"), (9.64, "RUA RPE - 2"), (10.2, "RUA RPE - 26")])
        self.assertEqual(sorted(ks), [(5.878, "RUA RPE - 26"), (12.5, "RUA RPE - 2")])

    def test_resumo_destaca_o_que_passa_do_limite(self):
        texto = "\n".join(sei_dwg.linhas_perfis(self.DES))
        self.assertIn("Rampas: 3 lidas, de 0,50% a 10,20%. Acima de 9%: RUA RPE - 26: 10,20%; RUA RPE - 2: 9,64%.", texto)
        self.assertIn("K: 2 lidos, de 5,878 a 12,500. Abaixo de 8: RUA RPE - 26: 5,878.", texto)
        self.assertIn("RUA RPE - 2: 9,64%; K 12,500", texto)
        self.assertIn("RAMPAS E CURVAS VERTICAIS", sei_dwg.resumir(self.DES, "x.dwg"))

    def test_desenho_sem_perfil_nao_ganha_secao(self):
        self.assertEqual(sei_dwg.linhas_perfis(desenho([txt("NOTA 1", (0.0, 0.0))])), [])

    def test_declividade_de_galeria_nao_e_rampa_de_via(self):
        """Na drenagem do 26.18.000001902-6 os "i=15,00%" são dos tubos: sem K nem título de via, não há seção."""
        self.assertEqual(sei_dwg.linhas_perfis(desenho([txt("i=15,00%", (0.0, 0.0)), txt("i=0,55%", (9.0, 0.0))])), [])
        self.assertEqual(sei_dwg.linhas_perfis(desenho([txt("RUA A", (0.0, 9.0)), txt("i=15,00%", (0.0, 0.0))])), [])


class Recortes(unittest.TestCase):
    def folha(self, altura_texto):
        vp = {"t": "VPORT", "cam": "0", "cor": 7, "esp": "folha:02", "c": (500.0, 0.0), "w": 800.0, "h": 500.0,
              "vctr": (400.0, 250.0), "vsize": 500.0, "alvo": (0.0, 0.0), "giro": 0.0}
        carimbo = {"t": "INSERT", "cam": "0", "cor": 7, "esp": "folha:02", "bloco": "A1", "p": (100.0, -300.0),
                   "sx": 1.0, "sy": 1.0, "rot": 0.0, "atr": []}
        textos = [txt(f"7{n:02d},50", (50.0 + 15 * (n % 40), 50.0 + 40 * (n // 40)), h=altura_texto, cam="COTAS")
                  for n in range(60)]
        des = desenho([vp, carimbo] + textos)
        with tempfile.TemporaryDirectory() as tmp:
            return [r for _, r in sei_dwg.desenhar(des, Path(tmp) / "d")]

    def test_folha_com_texto_miudo_ganha_quatro_recortes(self):
        rotulos = self.folha(1.0)                     # 1 m no modelo ≈ 2,8 px na folha inteira: ilegível
        self.assertEqual([r for r in rotulos if "quadrante" in r],
                         [f"folha:02, quadrante {q}" for q in ("NO", "SO", "NE", "SE")])
        self.assertLess(rotulos.index("folha:02 inteira, com o modelo nas viewports"), rotulos.index("folha:02, quadrante NO"))

    def test_folha_com_texto_legivel_nao_ganha_recorte(self):
        self.assertFalse(any("quadrante" in r and r.startswith("folha") for r in self.folha(4.0)))

    def test_legenda_agrupa_os_recortes(self):
        imgs = [(Path("d_p1.png"), "folha:02 inteira"), (Path("d_p2.png"), "modelo, visão geral")] + \
               [(Path(f"d_p{3 + i}.png"), f"folha:02, quadrante {q}") for i, q in enumerate(("NO", "SO", "NE", "SE"))]
        self.assertEqual(sei_dwg.legenda_imagens(imgs), ["p1 folha:02 inteira", "p2 modelo, visão geral",
                                                         "p3 a p6 folha:02, quadrantes NO, SO, NE, SE"])


if __name__ == "__main__":
    unittest.main()
