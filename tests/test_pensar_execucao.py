import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot


PG = sei_bot.PG


class ExecucaoCompartilhada(unittest.TestCase):
    def test_negacoes_bloqueiam_estado_e_aprendizados(self):
        with tempfile.TemporaryDirectory() as pasta:
            cwd = consulta = Path(pasta) / "pergunta-teste"
            with (patch.object(PG.N, "BASE", Path(pasta)),
                  patch.object(PG, "raizes_das_caixas", return_value={"GERCON": Path(pasta) / "GERCON"}),
                  patch.object(PG.CC, "ler", return_value={"perfis": []})):
                negadas = PG.negacoes_leitura(cwd, consulta)

        self.assertTrue(any("estado" in regra for regra in negadas))
        self.assertTrue(any("aprendizados.md" in regra for regra in negadas))
        self.assertIn("Write", negadas)

    def test_rodar_leitura_filtra_oculto_e_devolve_resposta(self):
        numero = "26.18.000000002-0"
        evento = json.dumps({"type": "result", "result": f"ver {numero} e fim", "total_cost_usd": 0.25})
        cmd = [sys.executable, "-c", f"print({evento!r})"]
        oferta = {"conta": "conta1", "_simulada": True}
        with (tempfile.TemporaryDirectory() as pasta,
              patch.object(PG.piloto, "validar_claude", return_value=""),
              patch.object(PG.AN, "proteger_claude"),
              patch.object(PG.AN, "ambiente_claude", return_value=None),
              patch.object(PG.AN.TOKENS, "ultimo", None, create=True),
              patch.object(PG.N.tarefa, "proc", None),
              patch.object(PG, "_suporta_parciais", return_value=False)):
            resultado = PG.rodar_leitura(cmd, Path(pasta), msg=None, cabecalho="🤔",
                                         ocultos={"26180000000020"}, acesso_ok=lambda: True, decisao_piloto=oferta)

        self.assertEqual(resultado["codigo"], 0)
        self.assertEqual(resultado["resposta"], "ver [processo não disponível] e fim")
        self.assertEqual(resultado["bruto"], "")
        self.assertEqual(resultado["custo"], 0.25)
