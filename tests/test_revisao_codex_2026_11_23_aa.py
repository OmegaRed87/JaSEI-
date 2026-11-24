import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_calculos
from jasei import analise


class RevisaoCodex20261123AA(unittest.TestCase):
    def test_a1_rapida_autoriza_entrada_de_calculos_apos_triagem(self):
        with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
            pasta = Path(tmp)
            (pasta / "analise_anterior.json").write_text(
                '{"profundidade": "triagem", "pedido": "Aprovar projeto de drenagem"}', encoding="utf-8")
            instrucao = analise.instrucao_de("atualizar-analise.md", "Processo fictício", pasta)

        comando, _, autorizacao = instrucao.partition("Você está rodando sem terminal")
        self.assertIn("inclusive calculos_entrada.json quando exigido", autorizacao)
        self.assertIn("`<processo>/calculos_entrada.json`", comando)
        self.assertIn("coleta limitada", comando)

    def test_c1_propaga_vazao_desconhecida_e_respeita_zero_explicito(self):
        comum = {"dn": 400, "extensao": 10, "n": 0.013}
        cabeceira = comum | {"pv_mont": "A", "pv_jus": "B", "cota_fundo_mont": 20, "cota_fundo_jus": 19.9}
        demais = [
            comum | {"pv_mont": "B", "pv_jus": "C", "cota_fundo_mont": 19.9, "cota_fundo_jus": 19.8,
                     "area_ha": 0.1, "q_proj_ls": 150},
            comum | {"pv_mont": "C", "pv_jus": "D", "cota_fundo_mont": 19.8, "cota_fundo_jus": 19.7,
                     "q_proj_ls": 150},
        ]
        for base in ({}, {"area_ha": 0}, {"q_proj_ls": 0}):
            with self.subTest(base=base):
                resultado, _ = sei_calculos.conferir({"rede": [cabeceira | base, *demais]})
                self.assertEqual([s["id"] for s in resultado["secoes"]], ["rede"])
                rede, = resultado["secoes"]
                for linha, afluente in zip(rede["tabela"][1:], ("A→B", "B→C"), strict=True):
                    self.assertEqual(linha["Q declarada (L/s)"], 150)
                    self.assertEqual(linha["Q plena (L/s)"], 208.3)
                    self.assertEqual(linha["Declividade (%)"], 1)
                    for coluna in ("Q norma (L/s)", "Q parâmetros do projeto (L/s)", "h/D (%)", "V (m/s)"):
                        if base:
                            self.assertGreater(linha[coluna], 0)
                        else:
                            self.assertIsNone(linha[coluna])
                    itens = [i for i in rede["itens"] if i["ref"] == linha["Trecho"]]
                    alerta = any(i["status"] == "ALERTA" and f"falta a vazão do afluente {afluente}" in i["texto"]
                                 for i in itens)
                    self.assertEqual(alerta, not base)
                    if not base:
                        self.assertFalse(any(i["status"] == "VERIFICAR" for i in itens))
