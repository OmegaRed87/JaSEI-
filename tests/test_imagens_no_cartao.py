"""25/12/2026 (dono): imagens de coletas superadas saem do disco principal."""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import sei_manutencao as M

P, AGORA = "26_18_000000001-0", datetime(2026, 12, 25, 12)


class ImagensNoCartaoTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(M, "BASE", self.base))
        self.enterContext(patch.object(M, "CARTAO_LIVRE_MIN", 0))
        self.cartao = Path(self.enterContext(tempfile.TemporaryDirectory())) / "caixa_antiga"
        self.cartao.mkdir()
        (self.base / "caixa_antiga").symlink_to(self.cartao)
        (self.base / "estado").mkdir()

    def coleta(self, dia, conteudo, *, publicada=True, vigente=False):
        pasta = self.base / "caixa" / dia / P
        (pasta / "documentos").mkdir(parents=True)
        img = pasta / "documentos" / "003_img_p1.png"
        img.write_bytes(conteudo)
        (pasta / "documentos" / "003.txt").write_text("texto")
        if publicada:
            (pasta / "dados.json").write_text("{}")
        if vigente:
            (self.base / "estado" / f"{P}.json").write_text(json.dumps({"em_caixa": True, "pasta": str(pasta)}))
        return img

    def guardada(self, dia):
        return self.cartao / "GEREST" / dia / P / "documentos" / "003_img_p1.png"

    def test_igual_vira_ligacao_e_diferente_vai_para_o_cartao(self):
        nova = self.coleta("2026-12-24", b"nova", vigente=True)
        igual = self.coleta("2026-12-20", b"nova")
        velha, velhissima = self.coleta("2026-12-19", b"velha"), self.coleta("2026-12-18", b"velha")
        antes = nova.stat().st_ino
        r = M.guardar_imagens(agora=AGORA)
        self.assertEqual([], r["erros"])
        self.assertEqual(antes, nova.stat().st_ino)
        self.assertEqual(antes, igual.stat().st_ino)
        self.assertFalse(velha.exists() or velhissima.exists())
        self.assertEqual(b"velha", self.guardada("2026-12-19").read_bytes())
        self.assertEqual(self.guardada("2026-12-19").stat().st_ino, self.guardada("2026-12-18").stat().st_ino)
        self.assertTrue(velha.with_name("003.txt").exists())
        self.assertEqual({}, M.guardar_imagens(agora=AGORA)["categorias"])        # a segunda passagem não refaz nada

    def test_nao_toca_na_vigente_nem_na_recente_nem_sem_substituta(self):
        fotos = [self.coleta("2026-12-25", b"a", publicada=False), self.coleta("2026-12-24", b"b"),
                 self.coleta("2026-12-20", b"c", vigente=True)]
        M.guardar_imagens(agora=AGORA)
        self.assertEqual([b"a", b"b", b"c"], [f.read_bytes() for f in fotos])
        self.assertEqual([], list(self.cartao.rglob("*.png")))

    def test_coleta_nova_interrompida_nao_substitui(self):
        self.coleta("2026-12-24", b"x", publicada=False)
        velha = self.coleta("2026-12-10", b"y")
        M.guardar_imagens(agora=AGORA)
        self.assertTrue(velha.exists())

    def test_estado_ilegivel_protege_o_processo(self):
        self.coleta("2026-12-24", b"x")
        velha = self.coleta("2026-12-10", b"y")
        (self.base / "estado" / f"{P}.json").write_text("{quebrado")
        M.guardar_imagens(agora=AGORA)
        self.assertTrue(velha.exists())

    def test_sem_cartao_ou_com_copia_ruim_a_imagem_fica(self):
        self.coleta("2026-12-24", b"x", vigente=True)
        velha = self.coleta("2026-12-10", b"y")
        with patch.object(M.shutil, "copy2", side_effect=lambda o, d: Path(d).write_bytes(b"z")):
            self.assertEqual(1, len(M.guardar_imagens(agora=AGORA)["erros"]))
        self.assertTrue(velha.exists())
        self.assertEqual([], [p for p in self.cartao.rglob("*") if p.is_file()])
        os.unlink(self.base / "caixa_antiga")
        M.guardar_imagens(agora=AGORA)
        self.assertTrue(velha.exists())

    def test_sobra_de_interrupcao_nao_estraga_outra_imagem(self):
        self.coleta("2026-12-24", b"x", vigente=True)
        self.coleta("2026-12-10", b"y")
        outra = self.guardada("2026-12-09")
        for d in (outra, self.guardada("2026-12-10")):
            d.parent.mkdir(parents=True)
        outra.write_bytes(b"outra")
        os.link(outra, self.guardada("2026-12-10").with_name(".003_img_p1.png.tmp"))
        self.assertEqual([], M.guardar_imagens(agora=AGORA)["erros"])
        self.assertEqual((b"outra", b"y"), (outra.read_bytes(), self.guardada("2026-12-10").read_bytes()))

    def test_imagem_trocada_no_meio_da_comparacao_nao_apaga_a_antiga(self):
        nova = self.coleta("2026-12-24", b"igual", vigente=True)
        velha = self.coleta("2026-12-10", b"igual")
        real = os.link

        def trocar(origem, destino):
            nova.unlink()
            nova.write_bytes(b"outro")
            real(origem, destino)
        with patch.object(M.os, "link", side_effect=trocar):
            self.assertEqual(1, len(M.guardar_imagens(agora=AGORA)["erros"]))
        self.assertEqual(b"igual", velha.read_bytes())

    def test_versao_diferente_ja_no_cartao_nao_e_substituida(self):
        self.coleta("2026-12-24", b"x", vigente=True)
        velha, no_cartao = self.coleta("2026-12-10", b"y"), self.guardada("2026-12-10")
        no_cartao.parent.mkdir(parents=True)
        no_cartao.write_bytes(b"z")
        self.assertEqual(1, len(M.guardar_imagens(agora=AGORA)["erros"]))
        self.assertEqual((b"y", b"z"), (velha.read_bytes(), no_cartao.read_bytes()))

    def test_atalho_para_dentro_do_robo_e_recusado(self):
        velha = self.coleta("2026-11-10", b"y")
        (self.base / "caixa_antiga").unlink()
        (self.base / "caixa_antiga").symlink_to(self.base)
        M.guardar_imagens(agora=AGORA)
        self.assertTrue(velha.exists())

    def test_para_no_tempo_maximo_e_continua_na_proxima(self):
        self.coleta("2026-12-24", b"x", vigente=True)
        velha = self.coleta("2026-12-10", b"y")
        with patch.object(M, "IMAGENS_LIMITE_S", 0):
            self.assertEqual({}, M.guardar_imagens(agora=AGORA)["categorias"])
        self.assertTrue(velha.exists())
        M.guardar_imagens(agora=AGORA)
        self.assertFalse(velha.exists())

    def test_prazo_no_cartao(self):
        for dia in ("2026-11-10", "2026-12-10"):
            self.guardada(dia).parent.mkdir(parents=True)
            self.guardada(dia).write_bytes(b"x")
        M.guardar_imagens(simular=True, agora=AGORA)
        self.assertTrue(self.guardada("2026-11-10").exists())
        M.guardar_imagens(agora=AGORA)
        self.assertFalse(self.guardada("2026-11-10").exists())
        self.assertTrue(self.guardada("2026-12-10").exists())


if __name__ == "__main__":
    unittest.main()
