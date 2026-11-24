"""Regressões da 27ª revisão do Já SEI!."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_unidades as U
from jasei import analise as A


class TestRevisaoCodex20261123V(unittest.TestCase):
    def test_a1_leitura_completa_incremental(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(A, "aviso_injecao", return_value=""):
            pasta = Path(tmp)
            (pasta / "analise_anterior.json").write_text(
                '{"pedido": "Revisar projeto fictício", "profundidade": "completa"}', encoding="utf-8")
            (pasta / "para_analise.txt").write_text(
                "ANÁLISE INCREMENTAL\nNovo memorial de cálculo.", encoding="utf-8")

            for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
                with self.subTest(unidade=unidade), U.usar(unidade):
                    comando = A.instrucao_de("analisar-processo.md", "Processo fictício", pasta)
                    self.assertNotIn("Aqui o objetivo é profundidade: leia o processo inteiro", comando)
                    self.assertIn("Sem análise anterior aproveitável, leia o processo inteiro "
                                  "antes de qualquer conclusão", comando)
                    self.assertIn("`.claude/regras/incremental.md`", comando)
                    self.assertIn("análise rápida ou completa anterior", comando)
                    self.assertIn("mesmo se o original faltar na coleta nova", comando)
                    self.assertIn("leia por inteiro os documentos novos, reabertos "
                                  "ou que ela não leu", comando)

        leitura = (A.N.BASE / ".claude/regras/leitura_completa.md").read_text(encoding="utf-8")
        self.assertIn("o documento já registrado como lido por inteiro conta como lido", leitura)
        self.assertIn("inclusive se o original faltar na coleta atual", leitura)
        self.assertIn("se a anterior foi triagem, faça a leitura integral agora", leitura)

    def test_a2_despacho_externo_pela_suposi(self):
        with U.usar("GERCON"), patch.object(A, "aviso_injecao", return_value=""):
            comando = A.instrucao_de("redigir-documento.md", "Processo fictício, despacho")
            _, arquivo_perfil = A.argumentos_perfil_claude()

        perfil = Path(arquivo_perfil).read_text(encoding="utf-8")
        guia = (A.N.BASE / "modelos/gercon/guias/guia_despacho.md").read_text(encoding="utf-8")
        self.assertIn("guia_despacho.md", perfil)
        self.assertIn("à SUPOSI com sugestão de retorno/envio", perfil)
        self.assertIn('para fora da SEINFRA o processo sai pela SUPOSI, "com sugestão de"', guia)
        self.assertNotIn("SUPOSI (ou SECGER)", guia)
        self.assertIn("vai primeiro à SUPOSI, via obrigatória para fora da pasta", comando)
        self.assertNotIn("SECGER", comando)
