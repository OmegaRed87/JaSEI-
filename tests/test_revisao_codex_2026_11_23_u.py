"""Regressões da 26ª revisão do Já SEI!."""
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import sei_montagem as M
import sei_orcamento as O
import sei_resumo as R
import sei_tabelas as T
from jasei.unidades import gercon as G


class TestRevisaoCodex20261123U(unittest.TestCase):
    def test_a1_aguardando_reapresentacao(self):
        raiz = Path(__file__).resolve().parents[1]
        situacao = "aguardando reapresentação"
        manual = (raiz / "CLAUDE.md").read_text(encoding="utf-8")
        esquema = next(linha for linha in manual.splitlines() if '"atendimento_anteriores": [{' in linha)
        comando = (raiz / ".claude/commands/atualizar-analise.md").read_text(encoding="utf-8")
        self.assertIn(situacao, esquema)
        self.assertIn(f'"situacao": "{situacao}"', comando)
        resumo = R.linhas_atendimento({"atendimento_anteriores": [{"item": "Apresentar memória",
                                                                   "situacao": situacao}]})
        self.assertIn("⏳ Apresentar memória", resumo)

    def test_b1_precos_sinapi_da_categoria_validada(self):
        indice = {
            "onerado": {"insumo": {"42": [12.34, "Material", "UN"], "43": [20, "Material", "UN"]},
                        "composicao": {"43": [99, "Serviço", "UN"]}},
            "desonerado": {"insumo": {"42": [11.11, "Material", "UN"], "43": [19, "Material", "UN"]},
                           "composicao": {"43": [98, "Serviço", "UN"]}},
        }
        with tempfile.TemporaryDirectory() as pasta:
            alvo = Path(pasta) / "sugestoes.json"

            def responder(*_, **opcoes):
                itens = [{"cod": cod, "tabela": tabela, "descricao": descricao}
                         for cod, tabela, descricao in (("42", "SINAPI", "Material único"),
                                                         ("43", "SINAPI", "Ambíguo"),
                                                         ("43", "SINAPI INS.", "Insumo explícito"),
                                                         ("43", "SINAPI REF.", "Composição explícita"))]
                return {"itens_sugeridos": itens}

            with (patch.object(M, "pedir_sugestoes", return_value=alvo),
                  patch.object(T, "indice", return_value=indice),
                  patch.object(O, "referencias_padrao", return_value=(lambda *_: indice, None)),
                  patch.object(G.N, "Painel"),
                  patch.object(G.AN, "admitir_ia", return_value=nullcontext({"conta": "agy"})),
                  patch.object(G.AN, "metadados_ia_avulsa", return_value={}),
                  patch.object(G, "_sugestoes_orcamento", side_effect=responder)):
                sugestoes = G.sugestoes_do_claude(Path(pasta), {"SINAPI": "2026-09"})
                cartao = G.texto_orcamento("Processo fictício", {"rev": 1}, sugestoes)
            self.assertEqual(json.loads(alvo.read_text(encoding="utf-8")), sugestoes)

        unico, ambiguo, insumo, composicao = sugestoes["itens_sugeridos"]
        self.assertEqual((unico["preco_onerado"], unico["preco_desonerado"]), (12.34, 11.11))
        self.assertEqual((unico["fonte_validada"], unico["categoria_validada"]), ("SINAPI", "insumo"))
        self.assertIn("onerado R$ 12,34 · desonerado R$ 11,11", cartao)
        self.assertIn("ambíguo", ambiguo["situacao"])
        self.assertIsNone(ambiguo.get("preco_tabela"))
        self.assertIsNone(ambiguo["preco_onerado"])
        self.assertIsNone(ambiguo["preco_desonerado"])
        self.assertEqual((insumo["preco_onerado"], insumo["preco_desonerado"]), (20, 19))
        self.assertEqual((composicao["preco_onerado"], composicao["preco_desonerado"]), (99, 98))
