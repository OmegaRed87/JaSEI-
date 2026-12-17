"""17/12/2026 (dono): a sugestão de resposta não dá como feita uma juntada que ainda está nas pendências."""
import json
import unittest
from pathlib import Path

import sei_bot  # noqa: F401
import jasei.analise as AN

CASO = Path(__file__).resolve().parent.parent / "unidades/DIRPPO/caixa/2026-12-14/23_18_000000311-5/analise.json"


class JuntadaNaoAfirmada(unittest.TestCase):
    def test_afirmada_com_pendencia_ganha_aviso_uma_vez(self):
        a = {"pendencias": ["Juntar os documentos ao processo 22.17.000004439-0; não há registro de que isso foi feito."],
             "provavel_resposta": "Despacho da DIRPPO: (1) a DIRPPO cumpre o Despacho 6062/2025 e faz a juntada.",
             "resposta": {"motivo": "Informar o cumprimento da juntada pedida."}}
        self.assertTrue(AN.avisar_juntada_nao_feita(a))
        self.assertTrue(a["provavel_resposta"].startswith(AN.AVISO_JUNTADA))
        self.assertEqual(a["alertas"], [AN.AVISO_JUNTADA])
        AN.avisar_juntada_nao_feita(a)
        self.assertEqual(a["provavel_resposta"].count(AN.AVISO_JUNTADA), 1)
        self.assertEqual(a["alertas"], [AN.AVISO_JUNTADA])

    def test_futuro_ou_sem_pendencia_nao_avisa(self):
        futuro = {"pendencias": ["Juntar os documentos ao processo X."],
                  "provavel_resposta": "Fazer a juntada ao processo X e, depois, despacho informando que a juntada será feita."}
        self.assertFalse(AN.avisar_juntada_nao_feita(futuro))
        feita = {"pendencias": ["Cobrar a GERCOA."], "provavel_resposta": "A juntada foi feita no Despacho 12."}
        self.assertFalse(AN.avisar_juntada_nao_feita(feita))

    @unittest.skipUnless(CASO.exists(), "caso real fora deste Pi")
    def test_caso_311_5(self):
        a = json.loads(CASO.read_text(encoding="utf-8"))
        self.assertTrue(AN.avisar_juntada_nao_feita(a))


if __name__ == "__main__":
    unittest.main()
