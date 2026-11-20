import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot

R = sei_bot.R


class MarcadorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.arq = Path(tmp.name) / "_acompanhamento.json"
        self.arq.write_text(json.dumps({"processos": {
            "25180000039803": {"numero": "25.18.000003980-3", "novos": []},
            "25180000011112": {"numero": "25.18.000001111-2", "novos": [], "nota": "Corredor T-7"},
            "25180000022224": {"numero": "25.18.000002222-4", "novos": []}}}), encoding="utf-8")
        self.env = []
        for p in (patch.object(R, "ARQ_ACOMP", self.arq),
                  patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.env.append(t))):
            p.start()
            self.addCleanup(p.stop)

    def nota(self, dig):
        return R.ler_acomp()["processos"][dig].get("nota")

    def test_poe_troca_e_apaga(self):
        R.acomp_marcar("25180000039803 Corredor T-7")
        self.assertEqual(self.nota("25180000039803"), "Corredor T-7")
        R.acomp_marcar("/marcar 25.18.000003980-3 Ponte do Anhumas")
        self.assertEqual(self.nota("25180000039803"), "Ponte do Anhumas")
        R.acomp_marcar("25180000039803 -")
        self.assertIsNone(self.nota("25180000039803"))

    def test_processo_nao_acompanhado_nao_e_criado(self):
        R.acomp_marcar("25180000099999 Teste")
        self.assertNotIn("25180000099999", R.ler_acomp()["processos"])
        self.assertIn("não está em acompanhamento", self.env[-1])

    def test_painel_agrupa_por_marcador_sem_marcador_por_ultimo(self):
        R.acomp_marcar("25180000039803 corredor t-7")       # mesmo marcador, outra caixa de letra
        R.acomp_painel()
        t = self.env[-1]
        self.assertEqual(t.count("🏷️ <b>"), 1)
        self.assertLess(t.index("000001111-2"), t.index("Sem marcador"))
        self.assertLess(t.index("000003980-3"), t.index("Sem marcador"))
        self.assertLess(t.index("Sem marcador"), t.index("000002222-4"))


if __name__ == "__main__":
    unittest.main()
