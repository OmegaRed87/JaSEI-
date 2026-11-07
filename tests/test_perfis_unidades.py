import re
import unittest
from pathlib import Path

import sei_unidades as U

RAIZ = Path(__file__).resolve().parent.parent
ESSENCIAIS = ("Regras invioláveis", "Roteiro de cada análise", "Classificação (use exatamente um destes valores)",
              "Prioridade", "Citação de normas por extenso", "Saída por processo: `<processo>/analise.json`")


def md(sigla):
    return (RAIZ / "unidades" / sigla / "CLAUDE.md").read_text(encoding="utf-8")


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

    def test_titulos_essenciais_nas_unidades(self):
        for sigla in ("DIRPPO", "GERAAM", "GERCON"):
            titulos = re.findall(r"^## (.+)$", md(sigla), re.M)
            for t in ESSENCIAIS:
                self.assertIn(t, titulos, (sigla, t))

    def test_classificacoes_do_perfil_no_claude_md(self):
        for sigla in ("DIRPPO", "GERAAM", "GERCON"):
            t = md(sigla)
            for c in U.perfis()[sigla]["classificacoes"]:
                self.assertIn(f"- {c}\n", t, (sigla, c))


if __name__ == "__main__":
    unittest.main()
