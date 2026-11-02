import unittest
from unittest.mock import patch

import sei_bot


class DownloadsPreparacaoTests(unittest.TestCase):
    def test_preparation_is_blocked_while_download_is_pending(self):
        nid = "download-test"
        with sei_bot.DOWNLOADS_TRAVA:
            sei_bot.DOWNLOADS_PENDENTES[nid] = {"file-1"}
        try:
            with patch.object(sei_bot, "enviar") as enviar:
                sei_bot.novo_terminei(nid)
            enviar.assert_called_once()
            self.assertIn("aguarde", enviar.call_args.args[0].lower())
        finally:
            with sei_bot.DOWNLOADS_TRAVA:
                sei_bot.DOWNLOADS_PENDENTES.pop(nid, None)


if __name__ == "__main__":
    unittest.main()
