"""📦 Fase 3: pacote de instrução e pré-parecer da GERCON."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class PacoteTests(unittest.TestCase):
    def test_modelos_dos_pacotes_existem(self):
        with U.usar("GERCON"):
            ids = {m["id"] for m in sei_bot.PN.ler_modelos()}
        for chave, (_, pecas) in sei_bot.G.PACOTES.items():
            for p in pecas:
                if p.get("modelo"):
                    self.assertIn(p["modelo"], ids, f"{chave}: {p['modelo']}")

    def test_pacote_redige_em_sequencia_e_termina_no_pre_parecer(self):
        redigidas, preparecer = [], []
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)), U.usar("GERCON"), \
                patch.object(sei_bot.N, "enviar"), patch.object(sei_bot.RD, "mostrar_minuta"), \
                patch.object(sei_bot.N, "registrar"), \
                patch.object(sei_bot.PN, "PASTA_MODELOS", Path(__file__).resolve().parents[1] / "modelos"), \
                patch.object(sei_bot.N, "em_thread", side_effect=lambda f, *a, _entregar_tarefa=False, **k: f(*a, **k)), \
                patch.object(sei_bot.G, "pre_parecer", side_effect=lambda d, m="": preparecer.append((d, m))), \
                patch.object(sei_bot.RD, "processar_minuta",
                             side_effect=lambda mid, t, depois=None: (redigidas.append(sei_bot.RD.ler_minuta(mid)),
                                                                     depois(mid))):
            sei_bot.G.iniciar_pacote("26180000015000", "obra", "valor R$ 1.000.000,00")
            pac = sei_bot.G.ler_pacote("26180000015000")
        n = len(sei_bot.G.PACOTES["obra"][1])
        self.assertEqual(len(redigidas), n)
        self.assertEqual(len(pac["feitos"]), n)
        self.assertTrue(pac.get("concluido_em"))
        self.assertEqual(preparecer, [("26180000015000", "obra")])
        self.assertIn("R$ 1.000.000,00", redigidas[0]["pedido_usuario"])
        self.assertIn(redigidas[0]["id"], redigidas[1]["pedido_usuario"])      # a 2ª lê a 1ª
        self.assertTrue(redigidas[0].get("modelo"))

    def test_falha_na_redacao_mantem_a_peca_na_fila(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(U, "BASE", Path(tmp)), U.usar("GERCON"), \
                patch.object(sei_bot.N, "enviar"), patch.object(sei_bot.N, "registrar"), \
                patch.object(sei_bot.RD, "processar_minuta"):                   # não chama depois = falhou
            sei_bot.G.iniciar_pacote("26180000015000", "emergencial")
            pac = sei_bot.G.ler_pacote("26180000015000")
        self.assertEqual(len(pac["fila"]), len(sei_bot.G.PACOTES["emergencial"][1]))
        self.assertEqual(pac["feitos"], [])
        self.assertTrue(pac.get("em_redacao"))

    def test_texto_do_pre_parecer(self):
        r = {"modalidade": "obra comum", "itens": [
            {"exigencia": "Índices econômicos", "situacao": "falta", "quem_cobra": "SEMAD/GERELA",
             "fundamento": "Lei 14.133/2021, art. 69, § 5º", "providencia": "definir LG, LC e SG"},
            {"exigencia": "Licença ambiental vigente", "situacao": "ok"}],
             "valores": [{"peca": "DFD", "valor": "R$ 1,00"}, {"peca": "ETP", "valor": "R$ 2,00"}]}
        t = sei_bot.G.texto_pre_parecer("26.18.000001500-0", r)
        self.assertIn("Falta: 1", t)
        self.assertIn("Valores diferentes", t)
        self.assertIn("art. 69", t)


if __name__ == "__main__":
    unittest.main()
