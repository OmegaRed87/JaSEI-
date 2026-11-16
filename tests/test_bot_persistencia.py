import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


class BotPersistenciaTests(unittest.TestCase):
    def test_observer_keeps_box_navigation_buttons(self):
        with patch.object(sei_bot.N, "chat_atual", return_value=42), \
             patch.object(sei_bot.US, "nivel_de", return_value="observador"), \
             patch.object(sei_bot.US, "permitido", side_effect=lambda nivel, botao: not botao.startswith("go:admin")):
            result = sei_bot.CM._filtrar([[{"callback_data": "cx:1:"}, {"callback_data": "go:admin"}]])
        self.assertEqual([[{"callback_data": "cx:1:"}]], result["inline_keyboard"])

    def test_atomic_json_write_preserves_old_file_when_replace_fails(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            path.write_text('{"old": true}', encoding="utf-8")
            with patch("sei_bot.os.replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    sei_bot.N._gravar_json_atomico(path, {"new": True})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"old": True})

    def test_approval_write_uses_atomic_writer(self):
        with patch.object(sei_bot.N, "_gravar_json_atomico") as writer, \
             patch.object(sei_bot.US, "ler_aprovacoes", return_value={}):
            with patch.object(sei_bot.N, "evento"), patch.object(sei_bot.US, "ler_usuarios", return_value={"usuarios": {}}), \
                 patch.object(sei_bot.N, "enviar"), patch.object(sei_bot.US, "descrever_acao", return_value="analisar"):
                sei_bot.US.pedir_aprovacao(123, botao="anl:1")
        writer.assert_called_once()

    def test_meeting_write_uses_atomic_writer(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "reuniao.json"
            with patch.object(sei_bot.GS, "ARQ_REUNIAO", lambda: target), patch.object(sei_bot.N, "_gravar_json_atomico") as writer:
                sei_bot.GS.gravar_reuniao(sei_bot.datetime.now())
        writer.assert_called_once()

    def test_atomic_json_write_removes_temporary_file_after_replace_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            with patch("sei_bot.os.replace", side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    sei_bot.N._gravar_json_atomico(path, {"new": True})
            self.assertEqual(list(path.parent.glob(f".{path.name}-*.tmp")), [])

    def test_atomic_json_write_uses_private_mode_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "state.json"
            sei_bot.N._gravar_json_atomico(path, {"private": True})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
