import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_resumo
import sei_unidades as U

PROC = "26_18_000001400-8"


def fazer_processo(raiz, classe):
    pasta = raiz / "caixa" / "2026-11-06" / PROC
    pasta.mkdir(parents=True)
    (pasta.parent / "_indice.tsv").write_text("x", encoding="utf-8")
    (pasta / "dados.json").write_text(json.dumps({"numero": "26.18.000001400-8", "em_caixa": True}), encoding="utf-8")
    (pasta / "analise.json").write_text(json.dumps({"classificacao": classe}), encoding="utf-8")
    (raiz / "estado").mkdir(parents=True, exist_ok=True)
    (raiz / "estado" / f"{PROC}.json").write_text(json.dumps({"numero": "26.18.000001400-8", "pasta": str(pasta),
                                                               "classe": classe}), encoding="utf-8")
    return pasta


class DadosPorUnidadeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_resumo, "BASE", self.base)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_caixa_pagina_le_a_caixa_da_unidade_ativa(self):
        pasta = fazer_processo(U.raiz("GERCON"), "Orçamento: análise/aprovação")
        with U.usar("GERCON"):
            self.assertEqual(sei_resumo.pastas_da_caixa(), [pasta])
            self.assertEqual(sei_resumo.caixa_dir(), U.raiz("GERCON") / "caixa")
        with U.usar("GEREST"):
            self.assertEqual(sei_resumo.pastas_da_caixa(), [])

    def test_gerest_continua_lendo_caixa_da_base(self):
        pasta = fazer_processo(self.base, "Outros")
        self.assertEqual(sei_resumo.pastas_da_caixa(), [pasta])
        self.assertEqual(sei_resumo.CAIXA, self.base / "caixa")
        self.assertEqual(sei_resumo.ARQ_PRAZOS, self.base / "estado" / "_prazos.json")

    def test_mesmo_processo_em_duas_unidades_nao_colide(self):
        fazer_processo(self.base, "Outros")
        fazer_processo(U.raiz("GERCON"), "Orçamento: análise/aprovação")
        with U.usar("GERCON"):
            self.assertEqual(sei_resumo.estado_do_processo("26.18.000001400-8")["classe"], "Orçamento: análise/aprovação")
            self.assertEqual(sei_resumo.ARQ_GESTAO, U.raiz("GERCON") / "estado" / "_gestao.json")
        with U.usar("GEREST"):
            self.assertEqual(sei_resumo.estado_do_processo("26.18.000001400-8")["classe"], "Outros")


if __name__ == "__main__":
    unittest.main()
