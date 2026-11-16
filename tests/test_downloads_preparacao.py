import unittest
from unittest.mock import patch

import sei_bot


class DownloadsPreparacaoTests(unittest.TestCase):
    def test_preparation_is_blocked_while_download_is_pending(self):
        nid = "download-test"
        with sei_bot.PN.DOWNLOADS_TRAVA:
            sei_bot.PN.DOWNLOADS_PENDENTES[nid] = {"file-1"}
        try:
            with patch.object(sei_bot.N, "enviar") as enviar:
                sei_bot.PN.novo_terminei(nid)
            enviar.assert_called_once()
            self.assertIn("ainda estou baixando", enviar.call_args.args[0].lower())
        finally:
            with sei_bot.PN.DOWNLOADS_TRAVA:
                sei_bot.PN.DOWNLOADS_PENDENTES.pop(nid, None)

    def test_failed_download_clears_pending_state(self):
        nid = "download-failure"
        with sei_bot.PN.DOWNLOADS_TRAVA:
            sei_bot.PN.DOWNLOADS_PENDENTES[nid] = {"file-1"}
        try:
            with patch.object(sei_bot.N, "api", side_effect=OSError("network")), \
                 patch.object(sei_bot.N, "enviar"):
                sei_bot.PN.baixar_anexo(nid, "file-1", "arquivo.pdf")
            with sei_bot.PN.DOWNLOADS_TRAVA:
                self.assertNotIn(nid, sei_bot.PN.DOWNLOADS_PENDENTES)
        finally:
            with sei_bot.PN.DOWNLOADS_TRAVA:
                sei_bot.PN.DOWNLOADS_PENDENTES.pop(nid, None)

    def test_preparation_rechecks_downloads_before_transition(self):
        nid = "download-race"
        n = {"id": nid, "etapa": "arquivos", "arquivos": [{"arquivo": "a.pdf", "caminho": "/tmp/a.pdf"}],
             "anexados": [], "origem": "anexar"}
        def ler_com_download(_nid):
            with sei_bot.PN.DOWNLOADS_TRAVA:
                sei_bot.PN.DOWNLOADS_PENDENTES[nid] = {"file-1"}
            return n
        try:
            with patch.object(sei_bot.PN, "ler_novo", side_effect=ler_com_download), \
                 patch.object(sei_bot.PN, "sincronizar_pasta", return_value=n), \
                 patch.object(sei_bot.PN, "gravar_novo"), \
                 patch.object(sei_bot.N, "enviar") as enviar, \
                 patch.object(sei_bot.PN, "classificar_novo") as classificar:
                sei_bot.PN.novo_terminei(nid)
            self.assertTrue(enviar.called)
            classificar.assert_not_called()
        finally:
            with sei_bot.PN.DOWNLOADS_TRAVA:
                sei_bot.PN.DOWNLOADS_PENDENTES.pop(nid, None)


if __name__ == "__main__":
    unittest.main()
