import re
import unittest
from pathlib import Path

import sei_unidades as U

RAIZ = Path(__file__).resolve().parent.parent
ESSENCIAIS = ("Regras invioláveis", "Roteiro de cada análise", "Classificação (use exatamente um destes valores)",
              "Prioridade", "Citação de normas por extenso", "Saída por processo: `<processo>/analise.json`")


def md(sigla):
    return (RAIZ / "unidades" / sigla / "perfil.md").read_text(encoding="utf-8")


class PerfisUnidadesTests(unittest.TestCase):
    def test_dirppo_tem_regra_de_distribuicao(self):
        t = md("DIRPPO")
        self.assertIn("qual gerência responde", t)
        self.assertIn("art. 21", t)

    def test_geraam_cita_art_24(self):
        t = md("GERAAM")
        self.assertIn("art. 24", t)
        self.assertIn("SEINFRA/GERAAM", t)
        self.assertIn("medição", t.lower())

    def test_titulos_essenciais_no_manual_comum(self):
        texto = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
        titulos = re.findall(r"^## (.+)$", texto, re.M)
        for titulo in ESSENCIAIS:
            self.assertIn(titulo, titulos)

    def test_classificacoes_do_cadastro_nas_instrucoes(self):
        comum = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
        classes_comuns = comum.split("## Classificação", 1)[1].split("\n## ", 1)[0]
        for sigla, cadastro in U.perfis().items():
            classes = cadastro["classificacoes"]
            texto = comum if all(f"- {classe}\n" in classes_comuns for classe in classes) else md(sigla)
            for classe in cadastro["classificacoes"]:
                self.assertIn(f"- {classe}\n", texto, (sigla, classe))


if __name__ == "__main__":
    unittest.main()
