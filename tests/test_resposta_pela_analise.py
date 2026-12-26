import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_bot  # noqa: F401
from jasei import analise as AN, redacao as RD

MODELOS = [{"id": "termo", "nome": "Termo de aprovação de projeto", "tipo_sei": "Termo", "arquivo": "termo.txt"}]


class RespostaPelaAnalise(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name)
        self.minutas = []

    def tearDown(self):
        self.tmp.cleanup()

    def responder(self, resposta, unidade="GEREST", ponta=False):
        (self.pasta / "analise.json").write_text(json.dumps({"resposta": resposta} if resposta is not None else {}))
        tipos = self.pasta / "tipos.json"
        tipos.write_text(json.dumps({"tipos": ["Despacho", "Ofício", "Termo"]}))
        with patch.object(AN, "pasta_do_processo", return_value=self.pasta), \
             patch.object(RD, "ARQ_TIPOS_DOCUMENTO", tipos), \
             patch.object(AN, "e_medicao", return_value=ponta), \
             patch.object(AN, "responder_medicao") as med, \
             patch.object(RD.sei_unidades, "ativa", return_value=unidade), \
             patch.object(RD.PN, "ler_modelos", return_value=MODELOS), \
             patch.object(RD, "nova_minuta", side_effect=lambda d, t, mo: {"id": "x", "tipo": t, "tipo_sei": t}), \
             patch.object(RD, "gravar_minuta", side_effect=self.minutas.append), \
             patch.object(RD, "arq_revisao", return_value=None), \
             patch.object(RD, "pedir_orientacao") as po, \
             patch.object(RD.N, "enviar") as env, patch.object(RD.N, "editar"):
            RD.responder_automatico("26180000012345")
        return med, po, env

    def test_modelo_da_unidade(self):
        _, po, _ = self.responder({"modelo_id": "termo", "tipo_sei": "Termo", "destinatario": "GERAAP", "motivo": "ok"})
        m = self.minutas[-1]
        self.assertEqual((m["modelo_id"], m["tipo_sei"]), ("termo", "Termo"))
        self.assertTrue(m["automatica"])
        self.assertNotIn("escolher_tipo", m)
        self.assertEqual(m["resposta_da_analise"]["destinatario"], "GERAAP")
        self.assertEqual(m["destinatario"], "GERAAP")
        po.assert_called_once()

    def test_tipo_do_sei_sem_modelo(self):
        self.responder({"modelo_id": "", "tipo_sei": "Ofício", "motivo": "responder ao MP"})
        m = self.minutas[-1]
        self.assertEqual(m["tipo_sei"], "Ofício")
        self.assertNotIn("modelo", m)
        self.assertNotIn("escolher_tipo", m)

    def test_tipo_fora_da_lista_do_sei_volta_a_ia(self):
        self.responder({"modelo_id": "", "tipo_sei": "Ofício <b>x</b>", "motivo": "m"})
        self.assertTrue(self.minutas[-1]["escolher_tipo"])

    def test_medicao_que_nao_pede_documento_respeita_a_analise(self):
        med, po, _ = self.responder({"modelo_id": "", "tipo_sei": "", "motivo": "aguardando assinatura"},
                                    unidade="GERAAM", ponta=True)
        med.assert_not_called()
        po.assert_not_called()

    def test_medicao_sem_campo_vai_ao_modelo(self):
        med, _, _ = self.responder(None, unidade="GERAAM", ponta=True)
        med.assert_called_once()

    def test_pedido_do_gemini_codex_tem_o_campo(self):
        from jasei import antigravity as AG
        with patch.object(AN, "instrucao_resposta", return_value="REGRA-RESPOSTA"):
            texto = AG._instrucao_resposta("triar-processo.md")
            self.assertTrue(texto.startswith("REGRA-RESPOSTA"))
            self.assertIn('"detalhada"', texto)                      # 26/12: a geral decide se pede a detalhada
            self.assertEqual(AG._instrucao_resposta("analisar-documento.md"), "")

    def test_nada_a_produzir_avisa_e_nao_redige(self):
        _, po, _ = self.responder({"modelo_id": "", "tipo_sei": "", "motivo": "aguardando assinatura"})
        self.assertEqual(self.minutas, [])
        po.assert_not_called()

    def test_sem_campo_a_ia_escolhe_como_antes(self):
        self.responder(None)
        self.assertTrue(self.minutas[-1]["escolher_tipo"])

    def test_medicao_da_geraam(self):
        med, _, _ = self.responder({"modelo_id": AN.MODELO_MEDICAO, "tipo_sei": "Despacho"}, unidade="GERAAM")
        med.assert_called_once()
        self.assertEqual(self.minutas, [])

    def test_instrucao_pede_o_campo_com_os_modelos(self):
        with patch.object(AN.PN, "ler_modelos", return_value=MODELOS), \
             patch.object(AN.sei_unidades, "ativa", return_value="GERAAM"):
            texto = AN.instrucao_resposta()
        self.assertIn('"resposta"', texto)
        self.assertIn("termo = Termo de aprovação de projeto (Termo)", texto)
        self.assertIn(AN.MODELO_MEDICAO, texto)


if __name__ == "__main__":
    unittest.main()
