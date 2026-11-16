"""Revisão 2: cartão × lista quando a última leitura falhou; leitura estrita de _prazos/_gestao."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_resumo as R
import sei_unidades as U

NUM, SLUG = "26.18.000000001-0", "26_18_000000001-0"


class CartaoComLeituraFalhaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.patches = [patch.object(U, "BASE", self.base), patch.object(R, "BASE", self.base)]
        for p in self.patches:
            p.start()
        self.ontem = self.base / "caixa/2026-11-13" / SLUG
        self.hoje = self.base / "caixa/2026-11-14" / SLUG
        for p in (self.ontem, self.hoje, self.base / "estado"):
            p.mkdir(parents=True, exist_ok=True)
        (self.ontem / "dados.json").write_text(json.dumps({
            "numero": NUM, "em_caixa": True, "houve_andamento": True,
            "andamentos": [{"data": "10/11/2026 10:00", "unidade": "SEINFRA/GEREST", "descricao": "x"}],
            "documentos": [{"ordem": 1, "nome": "Despacho 1 (123)", "tipo": "html"}]}))
        (self.ontem / "analise.json").write_text(json.dumps({"classificacao": "Outros", "pedido": "PEDIDO-REAL"}))

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def estado(self, **campos):
        (self.base / "estado" / f"{SLUG}.json").write_text(json.dumps({"numero": NUM, "em_caixa": True, **campos}))

    def test_leitura_com_erro_usa_a_ultima_leitura_completa(self):
        (self.hoje / "dados.json").write_text(json.dumps({"numero": NUM, "em_caixa": True,
                                                          "observacao": "Erro na coleta: Timeout"}))
        self.estado(pasta=str(self.ontem), pasta_lista=str(self.hoje), sem_coleta="erro na coleta")
        self.assertEqual(R.achar_pasta(NUM), self.ontem)
        self.assertEqual(R.pastas_da_caixa(), [self.ontem])
        self.assertIn("PEDIDO-REAL", R.cartao_processo(NUM)["texto"])

    def test_sem_leitura_completa_fica_a_pasta_mais_nova(self):
        (self.hoje / "dados.json").write_text(json.dumps({"numero": NUM, "em_caixa": True}))
        self.estado(pasta_lista=str(self.hoje))
        self.assertEqual(R.achar_pasta(NUM), self.hoje)

    def test_restrito_lido_sem_andamentos_fica_na_pasta_nova(self):
        (self.hoje / "dados.json").write_text(json.dumps({"numero": NUM, "em_caixa": True, "andamentos": [],
                                                          "acesso_restrito": True}))
        self.estado(pasta=str(self.ontem), pasta_lista=str(self.hoje))
        self.assertEqual(R.achar_pasta(NUM), self.hoje)

    def test_nao_visualizado_continua_na_pasta_da_lista(self):
        (self.hoje / "dados.json").write_text(json.dumps({"numero": NUM, "em_caixa": True, "nao_visualizado": True}))
        self.estado(pasta=str(self.ontem), pasta_lista=str(self.hoje), sem_coleta="não visualizado")
        self.assertEqual(R.achar_pasta(NUM), self.hoje)


class LerJsonEstritoTests(unittest.TestCase):
    def test_inexistente_vazio_ilegivel_erro(self):
        with tempfile.TemporaryDirectory() as t:
            arq = Path(t) / "_prazos.json"
            self.assertEqual(R.ler_json_estrito(arq), {})
            arq.write_text('{"a": 1}', encoding="utf-8")
            self.assertEqual(R.ler_json_estrito(arq), {"a": 1})
            arq.write_text('{"a": 1', encoding="utf-8")
            with self.assertRaises(ValueError) as c:
                R.ler_json_estrito(arq)
            self.assertIn("_prazos.json", str(c.exception))
            self.assertEqual(R.ler_json(arq), {})          # ler_json segue tolerante


if __name__ == "__main__":
    unittest.main()
