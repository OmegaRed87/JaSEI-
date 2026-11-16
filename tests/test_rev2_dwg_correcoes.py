"""Revisão 2 do sei_dwg: linha que cruza a borda da janela aparece; folha sem viewport com desenho ganha imagem;
hachura do papel não entra na área do modelo; leitor morto por sinal tenta de novo até 2 vezes."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

import sei_dwg

L = lambda a, b, esp="modelo": {"t": "LINE", "cam": "GAP", "cor": 1, "esp": esp, "p1": a, "p2": b}
T = lambda s, p, esp: {"t": "TEXT", "cam": "0", "cor": 7, "esp": esp, "txt": s, "p": p, "h": 5.0, "rot": 0.0}


def des_de(ents, folhas=()):
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": list(folhas), "folha_ativa": "01" if folhas else "", "aviso": ""}


def escuros(png):
    pm = pymupdf.Pixmap(str(png))
    s = pm.samples
    return sum(1 for i in range(0, len(s), pm.n) if s[i] < 250)


class LinhaNaBordaTests(unittest.TestCase):
    def px(self, linha, janela=(0, 0, 100, 100)):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "x.png"
            sei_dwg.desenhar_um(des_de([linha]), "modelo", janela, arq)
            return escuros(arq)

    def test_linha_que_atravessa_a_janela_aparece(self):
        dentro = self.px(L((20, 50), (80, 50)))
        self.assertGreater(self.px(L((-100, 50), (200, 50))), dentro)    # a janela toda, de borda a borda
        self.assertGreater(self.px(L((20, 50), (200, 50))), dentro * 0.9)

    def test_ponta_muito_distante_nao_estoura(self):
        self.assertGreater(self.px(L((50, 50), (1e15, 50))), 1000)
        self.assertEqual(self.px(L((-100, 200), (200, 200))), 0)          # fora da janela: nada

    def test_recortar(self):
        self.assertEqual(sei_dwg.recortar((-10, 5), (20, 5), (0, 0, 10, 10)), ((0, 5), (10, 5)))
        self.assertIsNone(sei_dwg.recortar((-10, 50), (20, 50), (0, 0, 10, 10)))


class FolhaSemViewportTests(unittest.TestCase):
    def test_folha_desenhada_no_papel_ganha_imagem(self):
        vp = {"t": "VPORT", "cam": "0", "cor": 7, "esp": "folha", "c": (400.0, 300.0), "w": 600.0, "h": 400.0,
              "vctr": (50.0, 50.0), "vsize": 100.0, "alvo": (0.0, 0.0), "giro": 0.0}
        moldura = lambda esp: [L((0, 0), (841, 0), esp), L((841, 0), (841, 594), esp),
                               L((841, 594), (0, 594), esp), L((0, 594), (0, 0), esp)]
        ents = [vp] + moldura("folha") + [L((0, 0), (100, 100))]
        ents += moldura("folha:02") + [T("QUADRO DE QUANTIDADES", (100, 500), "folha:02")]
        ents += [T("SÓ UMA NOTA", (10, 10), "folha:03")]                    # folha sem desenho: sem imagem
        with tempfile.TemporaryDirectory() as tmp:
            rot = [r for _, r in sei_dwg.desenhar(des_de(ents, ["01", "02", "03"]), Path(tmp) / "d")]
        self.assertIn("folha:02 inteira", rot)
        self.assertFalse(any("folha:03" in r for r in rot))
        texto = sei_dwg.resumir(des_de(ents, ["01", "02", "03"]), "x.dwg")
        self.assertNotIn("todas as outras com viewport têm imagem", texto)


class HachuraDoPapelTests(unittest.TestCase):
    def test_amostra_da_legenda_nao_soma_no_modelo(self):
        def H(x0, y0, w, h, esp):
            a = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
            return {"t": "HATCH", "cam": "PAV-REVEST", "cor": 7, "esp": esp, "area": w * h, "pts": a, "aneis": [a],
                    "padrao": "AR-CONC"}
        pl = {"t": "PLINE", "cam": "LOTE", "cor": 7, "esp": "folha", "fechada": True,
              "pts": [(0, 0), (10, 0), (10, 10), (0, 10)]}
        des = des_de([H(685000, 8150000, 100, 10, "modelo"), H(700, 50, 20, 10, "folha"),
                      H(700, 50, 20, 10, "folha:02"), pl], ["01", "02"])
        linhas = [l for l in sei_dwg.resumir(des, "x.dwg").splitlines() if l.startswith("- PAV-REVEST (hachura")]
        self.assertEqual(len(linhas), 1)
        self.assertIn("1 polígono(s), soma 1.000,00", linhas[0])
        self.assertNotIn("LOTE: 100", sei_dwg.resumir(des, "x.dwg"))                 # PLINE fechada do papel


class FalsoPopen:
    codigo = -9

    def __init__(self, *a, **k):
        self.pid, self.returncode = 0, None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def communicate(self, timeout=None):
        self.returncode = self.codigo
        return "", ""


class MorteDoLeitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "docs").mkdir()
        (self.d / "f.dwg").write_bytes(b"AC1032" + b"x" * 100)
        self.r = patch.object(sei_dwg, "CACHE", self.d / "cache")
        self.r.start()

    def tearDown(self):
        self.r.stop()
        self.tmp.cleanup()

    def ler(self):
        with patch.object(sei_dwg.subprocess, "Popen", FalsoPopen):
            return sei_dwg.processar({"id": "7", "ordem": 1, "nome": "x.dwg"}, str(self.d / "f.dwg"), self.d / "docs", 600)

    def test_duas_novas_tentativas_e_depois_erro_definitivo(self):
        for _ in range(2):
            r = self.ler()
            self.assertIn("será tentada de novo", r["erro"])
            self.assertFalse((self.d / "cache" / "7" / "chave.txt").exists())
        r = self.ler()
        self.assertNotIn("será tentada de novo", r["erro"])
        self.assertTrue((self.d / "cache" / "7" / "chave.txt").exists())

    def test_leitura_boa_zera_o_contador(self):
        self.ler()

        class Bom(FalsoPopen):
            codigo = 0

            def communicate(self, timeout=None):
                (sei_dwg.CACHE / "7" / "dwg.txt").write_text("ok")
                return super().communicate(timeout)
        with patch.object(sei_dwg.subprocess, "Popen", Bom):
            sei_dwg.processar({"id": "7", "ordem": 1, "nome": "x.dwg"}, str(self.d / "f.dwg"), self.d / "docs", 600)
        self.assertFalse((self.d / "cache" / "7" / "mortes.txt").exists())
        (self.d / "cache" / "7" / "chave.txt").unlink()                  # nova versão do arquivo: lê de novo
        for _ in range(2):
            self.assertIn("será tentada de novo", self.ler()["erro"])


if __name__ == "__main__":
    unittest.main()
