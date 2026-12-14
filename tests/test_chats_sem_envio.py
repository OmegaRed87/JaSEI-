import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import jasei.nucleo as N


class ChatsSemEnvioTests(unittest.TestCase):
    def test_pausa_descarta_envio_e_libera_quando_a_pessoa_escreve(self):
        with TemporaryDirectory() as tmp, patch.object(N, "BASE", Path(tmp)):
            (Path(tmp) / "estado").mkdir()
            N.arq_chats_sem_envio().write_text(json.dumps(["510339568"]))
            self.assertTrue(N._sem_envio("sendMessage", {"chat_id": 510339568}))
            self.assertFalse(N._sem_envio("sendMessage", {"chat_id": 1}))
            self.assertFalse(N._sem_envio("getChat", {"chat_id": 510339568}))
            N.liberar_envio(510339568)
            self.assertFalse(N._sem_envio("sendMessage", {"chat_id": 510339568}))
            N.liberar_envio(1)              # sem pausa: nada muda


if __name__ == "__main__":
    unittest.main()
