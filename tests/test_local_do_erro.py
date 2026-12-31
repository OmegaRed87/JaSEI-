import unittest
from unittest.mock import patch

from jasei import rotinas as RT


class LocalDoErro(unittest.TestCase):
    def test_laco_fundo_registra_tipo_e_linha_sem_a_mensagem(self):
        with (patch.object(RT.time, "sleep", side_effect=[None, SystemExit]),
              patch.object(RT.N, "reinicio_pedido", side_effect=KeyError("texto do processo")),
              patch.object(RT.N, "evento") as evento):
            self.assertRaises(SystemExit, RT.laco_fundo)
        campos = evento.call_args.kwargs
        self.assertEqual(("laco_fundo", "falha_minuciosa"), (campos["onde"], campos["erro"]))
        self.assertRegex(campos["local"], r"^KeyError: rotinas\.py:\d+ > ")
        self.assertNotIn("texto do processo", str(campos))


if __name__ == "__main__":
    unittest.main()
