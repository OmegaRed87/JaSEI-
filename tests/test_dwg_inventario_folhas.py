"""Inventário e imagens de folhas de CAD, sem arquivos reais."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ezdxf

import sei_dwg


def desenho():
    ents = []
    for esp in ("modelo", "folha:03", "folha:01", "folha"):
        ents.append({"t": "PLINE", "cam": "0", "esp": esp, "cor": 7, "fechada": True,
                     "pts": [(0, 0), (50, 0), (60, 25), (50, 50), (0, 50)]})
    return {"ents": ents, "blocos": {}, "unid": 6, "folhas": ["01", "02", "03", "04"],
            "folha_ativa": "02", "aviso": ""}


class InventarioFolhasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.orig = self.pasta / "prancha-01.dwg"
        self.orig.write_bytes(b"AC1032")

    def test_texto_antes_das_imagens_e_atualizado_apos_cada_tentativa(self):
        base = self.pasta / "001_dwg"
        txt = base.with_suffix(".txt")
        chamadas = []

        def renderizar(des, esp, janela, imagem):
            chamadas.append(esp)
            texto = txt.read_text()
            self.assertTrue(texto.startswith("FOLHAS NO ARQUIVO (layouts): 4 — 01, 02, 03, 04."))
            self.assertIn("Entidades: 1 no modelo", texto)
            if esp == "folha":
                self.assertIn("- 02: pendente\n", texto)
                self.assertEqual(texto.count(": pendente\n"), 4)
            if esp == "folha:01":
                self.assertIn("- 02: imagem p1", texto)
                imagem.write_bytes(b"png incompleto")
                raise RuntimeError("erro simulado")
            if esp == "folha:03":
                self.assertIn("- 01: falhou (erro simulado)", texto)
            imagem.write_bytes(b"png simulado")
            return 0

        with patch.object(sei_dwg, "do_json", return_value=desenho()), \
                patch.object(sei_dwg, "desenhar_um", side_effect=renderizar):
            sei_dwg.ler_um(self.orig, base, self.orig.name)
        self.assertEqual(chamadas, ["folha", "folha:01", "folha:03", "modelo"])
        texto = txt.read_text()
        self.assertIn("- 03: imagem p3", texto)
        self.assertIn("- 04: só texto (sem desenho para imagem", texto)
        self.assertFalse((self.pasta / "001_dwg_p2.png").exists())

    def test_timeout_publica_resumo_parcial_e_repete_na_proxima_profunda(self):
        cache = self.pasta / "cache"
        doc = {"ordem": 1, "id": "7", "nome": self.orig.name, "formato": "dwg", "original": str(self.orig)}
        (self.pasta / "dados.json").write_text(json.dumps({"documentos": [doc]}))
        indice = self.pasta / "documentos" / "_cad.txt"
        txt = indice.with_name("001_dwg.txt")

        def simular_subprocesso(timeout=None):
            if timeout is None:
                return "", ""
            base = cache / "7" / "dwg"

            def interromper(des, esp, janela, imagem):
                if esp != "folha":
                    raise KeyboardInterrupt
                imagem.write_bytes(b"png simulado")
                return 0

            with patch.object(sei_dwg, "desenhar_um", side_effect=interromper):
                with self.assertRaises(KeyboardInterrupt):
                    sei_dwg.ler_um(self.orig, base, self.orig.name)
            raise subprocess.TimeoutExpired("leitor", timeout)

        with patch.object(sei_dwg, "CACHE", cache), patch.object(sei_dwg, "BASE", self.pasta), \
                patch.object(sei_dwg, "do_json", return_value=desenho()), \
                patch.object(sei_dwg, "disponivel", return_value=True), patch.object(sei_dwg.os, "killpg"), \
                patch.object(sei_dwg.subprocess, "Popen") as popen:
            popen.return_value.__enter__.return_value.communicate.side_effect = simular_subprocesso
            for limite in (sei_dwg.TIMEOUT_LER + 60, 90):
                resultado = sei_dwg.preparar(self.pasta, limite_total=limite)
                self.assertEqual(resultado["lidos"], [f"001 {self.orig.name}"])
                self.assertEqual(resultado["falhas"], [])
                self.assertIn("lido em parte: 4 folhas no arquivo, imagens de 1 — 01, 02, 03, 04", indice.read_text())
                self.assertIn("- 02: imagem p1", txt.read_text())
                self.assertIn("- 01: pendente (tempo)", txt.read_text())
                self.assertIn("- 03: pendente (tempo)", txt.read_text())
                self.assertTrue(txt.with_name("001_dwg_p1.png").exists())
                self.assertFalse((cache / "7" / "chave.txt").exists())
        self.assertEqual(popen.call_count, 2)

    def test_dwg_inclui_layouts_vazios_na_ordem_das_abas(self):
        layouts = [
            {"object": "LAYOUT", "handle": [0, 1, n], "tab_order": n, "layout_name": nome}
            for n, nome in [(3, "03"), (0, "Model"), (2, "02"), (1, "01")]
        ]

        def converter(cmd, **kwargs):
            Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps({"OBJECTS": layouts}) + " " * 1000)

        with patch.object(sei_dwg, "dwgread", return_value="dwgread"), \
                patch.object(sei_dwg.subprocess, "run", side_effect=converter):
            des = sei_dwg.do_json(self.orig)
        self.assertEqual(des["folhas"], ["01", "02", "03"])
        self.assertEqual(des["ents"], [])

    def test_dxf_inclui_layouts_vazios_na_ordem_das_abas(self):
        doc = ezdxf.new()
        doc.layouts.get("Layout1").dxf.taborder = 3
        doc.layouts.new("02").dxf.taborder = 2
        doc.layouts.new("01").dxf.taborder = 1
        arq = self.pasta / "a.dxf"
        doc.saveas(arq)
        des = sei_dwg.do_dxf(arq)
        self.assertEqual(des["folhas"], ["01", "02", "Layout1"])
        self.assertEqual(des["ents"], [])
