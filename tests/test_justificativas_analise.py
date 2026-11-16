"""2026-11-13: a análise aprofundada traz justificativas para o analista; o cartão e o robô as oferecem."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_bot
import sei_relatorio_conferencia as RC

JUST = [{"item": "D21", "titulo": "PV fora do padrão vigente", "exigencia": "Adequar o PV ao padrão 10940430",
         "onde": "Prancha 02/03 (11692553)", "constatado": "Anexo IV de 2010", "norma": "Diretrizes 4.5.2",
         "calculo": "", "argumento": "O padrão vigente substitui o de 2010.", "atende_se": "Detalhe igual ao padrão"}]


class Justificativas(unittest.TestCase):
    def pasta(self, tmp, just):
        p = Path(tmp) / "26_18_000002045-8"
        p.mkdir()
        (p / "analise.json").write_text(json.dumps({"pendencias": ["📐 Adequar o PV (D21)", "📐 Nota de serviço (D05)"],
                                                    "justificativas": just}), encoding="utf-8")
        return p

    def test_vem_da_analise_e_vira_arquivo(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sei_bot.AN, "pasta_do_processo",
                                                                      return_value=self.pasta(tmp, JUST)), \
                mock.patch.object(sei_bot.N, "BASE", Path(tmp)), mock.patch.object(sei_bot.RD, "html_para_pdf", lambda a: a):
            m = sei_bot.CM.justificativas_da_analise("26180000020458")
            self.assertEqual((m["id"], m["tipo"], len(m["justificativas"])), ("analise_26180000020458", "Análise aprofundada", 1))
            arq = sei_bot.RD.arquivo_justificativas(m)
            self.assertIn("PV fora do padrão vigente", arq.read_text(encoding="utf-8"))
            with mock.patch.object(sei_bot.RD, "pasta_minutas", return_value=Path(tmp) / "nada"):
                self.assertEqual(sei_bot.CM.minuta_com_justificativas("26180000020458"), "a26180000020458")

    def test_sem_justificativas_nao_oferece(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sei_bot.AN, "pasta_do_processo",
                                                                      return_value=self.pasta(tmp, [])), \
                mock.patch.object(sei_bot.RD, "pasta_minutas", return_value=Path(tmp) / "nada"):
            self.assertIsNone(sei_bot.CM.justificativas_da_analise("26180000020458"))
            self.assertEqual(sei_bot.CM.minuta_com_justificativas("26180000020458"), "")

    def test_lacuna_quando_falta_justificativa(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.pasta(tmp, JUST)
            (p / "dados.json").write_text("{}", encoding="utf-8")
            (p / "calculos_entrada.json").write_text("{}", encoding="utf-8")
            a = json.loads((p / "analise.json").read_text(encoding="utf-8"))
            a["conferencia_tecnica"] = {"calculo": [], "geometria": [], "parametros": []}
            with mock.patch.object(RC, "cobertura", return_value={"itens": [], "faltam": []}):
                avisos = RC.lacunas(p, a)
            self.assertEqual(len(avisos), 1)
            self.assertIn("Só 1 justificativa(s) para 2 pendência(s) 📐", avisos[0])


if __name__ == "__main__":
    unittest.main()
