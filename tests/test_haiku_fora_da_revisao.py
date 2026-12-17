import unittest

from jasei.ia import catalogo as C


class HaikuForaDaRevisao(unittest.TestCase):
    CFG = {
        "camadas": {"padrao": ["sonnet", "haiku"]},
        "modelos": {"sonnet": {"fabricante": "claude", "id_cli": "sonnet", "ligado": True},
                    "haiku": {"fabricante": "claude", "id_cli": "haiku", "ligado": True}},
        "contas": {"conta5": {"fabricante": "claude", "ligada": True}},
    }

    def modelos(self, tarefa):
        return [m for _, m in C._ofertas_da_camada(self.CFG, "padrao", {}, tarefa=tarefa)]

    def test_revisao_sem_haiku(self):
        self.assertEqual(self.modelos("revisao"), ["sonnet"])

    def test_outras_tarefas_mantem_haiku(self):
        self.assertEqual(self.modelos("triagem"), ["sonnet", "haiku"])
        self.assertEqual(self.modelos(None), ["sonnet", "haiku"])


if __name__ == "__main__":
    unittest.main()
