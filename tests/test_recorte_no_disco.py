import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_bot  # noqa: F401
from jasei import analise as AN


class LinkOuCopia(unittest.TestCase):
    def test_link_nao_duplica_o_arquivo(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a.pdf", Path(d) / "b.pdf"
            a.write_bytes(b"x" * 10)
            AN._link_ou_copia(a, b)
            self.assertEqual(b.read_bytes(), a.read_bytes())
            self.assertEqual(os.stat(a).st_ino, os.stat(b).st_ino)


if __name__ == "__main__":
    unittest.main()
