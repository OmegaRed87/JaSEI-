"""17/11/2026: teto da aba do SEI (memória ou CPU parada) reinicia a aba; sem estouro, nada."""
import unittest

import sei_chrome_teto as T


class DecidirTests(unittest.TestCase):
    def test_memoria_acima_do_teto_reinicia_na_hora(self):
        self.assertIn(7, T.decidir({7: {"mb": T.TETO_MB + 1, "cpu": 0}}, {}))

    def test_cpu_alta_so_depois_de_checagens_seguidas(self):
        seguidas = {}
        alto = {7: {"mb": 100, "cpu": T.TETO_CPU + 10}}
        self.assertEqual({}, T.decidir(alto, seguidas))
        self.assertIn(7, T.decidir(alto, seguidas))

    def test_cpu_baixa_zera_a_contagem(self):
        seguidas = {}
        T.decidir({7: {"mb": 100, "cpu": 99}}, seguidas)
        T.decidir({7: {"mb": 100, "cpu": 1}}, seguidas)
        self.assertEqual({}, T.decidir({7: {"mb": 100, "cpu": 99}}, seguidas))

    def test_aba_normal_nao_reinicia(self):
        self.assertEqual({}, T.decidir({7: {"mb": 180, "cpu": 3}}, {}))

    def test_acha_so_renderers_do_chrome_da_9222(self):
        procs = {
            10: (1, "chromium --remote-debugging-port=9222"),
            11: (10, "chromium --type=zygote"),
            12: (11, "chromium --type=renderer"),
            13: (11, "chromium --type=renderer --top-chrome-webui"),
            20: (1, "chromium --remote-debugging-pipe"),          # Chromium do WhatsApp: não é do SEI
            21: (20, "chromium --type=renderer"),
        }
        self.assertEqual([12], T.renderers_do_sei(procs))


class RecarregarTests(unittest.TestCase):
    def test_nao_recarrega_o_editor(self):
        """20/11/2026: o Page.reload no editor travou a aba e pendurou o robô por 10 h."""
        import json
        from unittest.mock import MagicMock, patch
        abas = [{"type": "page", "url": "https://sei.goiania.go.gov.br/controlador.php?acao=procedimento_controlar",
                 "webSocketDebuggerUrl": "ws://principal"},
                {"type": "page", "url": "https://sei.goiania.go.gov.br/sei/controlador.php?acao=editor_montar&x=1",
                 "webSocketDebuggerUrl": "ws://editor"}]
        resp = MagicMock()
        resp.read.return_value = json.dumps(abas).encode()
        with patch.object(T.urllib.request, "urlopen", return_value=resp), \
                patch.object(T.subprocess, "run", return_value=MagicMock(returncode=0)) as run:
            self.assertEqual(1, T.recarregar_abas_do_sei(), T.__file__)
        self.assertEqual(["ws://principal"], [c.args[0][-1] for c in run.call_args_list])


if __name__ == "__main__":
    unittest.main()
