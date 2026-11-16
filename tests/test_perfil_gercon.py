import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U

RAIZ = Path(__file__).resolve().parent.parent
GERCON_MD = RAIZ / "unidades" / "GERCON" / "CLAUDE.md"


class PerfilGerconTests(unittest.TestCase):
    def test_claude_md_gercon_cita_art_22_e_classificacoes(self):
        t = GERCON_MD.read_text(encoding="utf-8")
        self.assertIn("art. 22", t)
        self.assertIn("SEINFRA/GERCON", t)
        for c in U.perfis()["GERCON"]["classificacoes"]:
            self.assertIn(f"- {c}\n", t, c)

    def test_claude_md_gercon_sem_regra_orcamento_fora(self):
        t = GERCON_MD.read_text(encoding="utf-8")
        self.assertNotIn("não exija, não cite e não comente orçamento", t)
        self.assertNotIn("nunca avalie preço", t)

    def test_titulos_essenciais(self):
        titulos = re.findall(r"^## (.+)$", GERCON_MD.read_text(encoding="utf-8"), re.M)
        for t in ("Regras invioláveis", "Roteiro de cada análise", "Classificação (use exatamente um destes valores)",
                  "Prioridade", "Citação de normas por extenso", "Saída por processo: `<processo>/analise.json`"):
            self.assertIn(t, titulos)

    def test_normas_gercon_existem(self):
        self.assertIn("Art. 69.", (RAIZ / "normas" / "gercon" / "lei_14133_2021.txt").read_text(encoding="utf-8"))
        self.assertIn("lei_14133_2021.txt", (RAIZ / "normas" / "gercon" / "_como_citar.txt").read_text(encoding="utf-8"))

    def test_redigir_lista_modelos_da_unidade(self):
        with U.usar("GERCON"):
            ids = [m["id"] for m in sei_bot.PN.ler_modelos()]
        self.assertIn("projeto_basico_obra", ids)
        self.assertNotIn("at_correcoes", ids)
        with U.usar("GEREST"):
            self.assertIn("at_correcoes", [m["id"] for m in sei_bot.PN.ler_modelos()])

    def test_raiz_da_unidade_montada_para_o_claude(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "normas").mkdir()
            (base / ".claude" / "commands").mkdir(parents=True)
            with patch.object(U, "BASE", base), patch.object(sei_bot.N, "BASE", base):
                r = sei_bot.AN.montar_unidade("GERCON")
            self.assertTrue((r / "CLAUDE.md").exists())
            self.assertTrue((r / "normas").is_symlink())
            self.assertTrue((r / ".claude" / "commands").is_symlink())
            deny = json.loads((r / ".claude" / "settings.json").read_text())["permissions"]["deny"]
            self.assertIn(f"Edit(/{str(r).lstrip('/')}/CLAUDE.md)".replace("Edit(/", "Edit(//"), deny)

    def test_claude_da_unidade_le_as_normas_da_base(self):
        with U.usar("GERCON"):
            cmd = sei_bot.AN.comando_claude("Analise o processo 23.18.000001744-2 (teste)")
        self.assertIn("--add-dir", cmd)
        self.assertEqual(cmd[cmd.index("--add-dir") + 1], str(sei_bot.N.BASE))
        with U.usar("GEREST"):
            self.assertNotIn("--add-dir", sei_bot.AN.comando_claude("Analise o processo 23.18.000001744-2 (teste)"))


if __name__ == "__main__":
    unittest.main()
