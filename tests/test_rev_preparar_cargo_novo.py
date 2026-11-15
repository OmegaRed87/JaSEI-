"""Revisão do sei_preparar: cargo da assinatura que não existe para o robô; novo.json gravado sem risco de ficar
pela metade."""
import asyncio
import json
import pathlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_preparar


class CargoTests(unittest.TestCase):
    OPCOES = ["Analista de Obras", "Gerente de Estudos e Projetos"]

    def test_cargo_que_casa(self):
        self.assertEqual(sei_preparar.escolher_cargo(self.OPCOES, "gerente"), "Gerente de Estudos e Projetos")

    def test_sem_cargo_pedido_usa_o_primeiro(self):
        self.assertEqual(sei_preparar.escolher_cargo(self.OPCOES, ""), "Analista de Obras")
        self.assertIsNone(sei_preparar.escolher_cargo([], None))

    def test_cargo_pedido_que_nao_existe_para(self):
        with self.assertRaises(sei_preparar.Parou) as e:
            sei_preparar.escolher_cargo(self.OPCOES, "Diretor")
        self.assertIn("Diretor", str(e.exception))


class NovoJsonTests(unittest.TestCase):
    def test_queda_ao_anotar_o_anexado_nao_corrompe_o_novo_json(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "novo.json"
            arq.write_text(json.dumps({"numero": "26.18.000000001-1", "classificacao": [{"arquivo": "a.pdf"}]}),
                           encoding="utf-8")
            original = pathlib.Path.write_text

            def cai_no_meio(self, dados, *a, **k):
                if self.name == "novo.json":
                    original(self, dados[:15], *a, **k)
                    raise OSError("queda")
                return original(self, dados, *a, **k)
            novo = json.loads(arq.read_text(encoding="utf-8"))
            with patch.object(sei_preparar, "voltar_controle", AsyncMock()), \
                    patch.object(sei_preparar, "abrir_processo", AsyncMock()), \
                    patch.object(sei_preparar, "incluir_externo", AsyncMock(return_value={"arquivo": "a.pdf", "ok": True})), \
                    patch.object(pathlib.Path, "write_text", cai_no_meio):
                asyncio.run(sei_preparar.incluir_externos(None, {}, "26.18.000000001-1", novo, arq))
            self.assertEqual(json.loads(arq.read_text(encoding="utf-8"))["numero"], "26.18.000000001-1")


if __name__ == "__main__":
    unittest.main()
