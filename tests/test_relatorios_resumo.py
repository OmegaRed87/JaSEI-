"""2026-12-07.4 (dono): DIRPPO com relatórios e resumo legível na legenda dos PDFs."""
import sys
import unittest
from unittest.mock import patch

sys.path.append("/usr/lib/python3/dist-packages")
import sei_bot  # noqa: F401,E402
import sei_unidades  # noqa: E402
from jasei import nucleo as N, relatorios as R  # noqa: E402


class ResumoDosRelatoriosTests(unittest.TestCase):
    def test_dirppo_recebe_relatorios_sem_chefia_cadastrada(self):
        with patch.object(sei_unidades, "perfis", return_value=["DIRPPO", "GEREST", "GERCON"]):
            self.assertEqual(list(R._caixas_de_envio(lambda: [N.CHAT_ID])), ["DIRPPO", "GEREST"])

    def test_legenda_do_periodo_tem_os_pontos_principais(self):
        r = {"nome": "novembro de 2026", "chegadas": 40, "saidas": 31, "estoque": 418, "avaliadas": 20,
             "corretas": 16, "ressalvas": 0, "problemas": 2, "sem_dados": False, "parcial": False}
        with patch.object(N, "modulo_resumo", return_value=type("M", (), {"UNIDADE": "SEINFRA/DIRPPO"})):
            txt = R.legenda_periodo("mensal", r)
        for trecho in ("Relatório mensal da SEINFRA/DIRPPO", "📥 Chegaram: 40", "📤 Saíram: 31", "📦 Na caixa: 418",
                       "16 de 20", "⚠️ Com problema: 2", "no PDF"):
            self.assertIn(trecho, txt)
        self.assertLessEqual(len(txt), 1000)

    def test_legenda_semanal_cai_na_generica_se_o_resumo_falhar(self):
        class Rel:
            def resumo_semana(self, ini, **k):
                raise ValueError("x")
        from datetime import date
        with patch.object(N, "modulo_resumo", return_value=type("M", (), {"UNIDADE": "GEREST"})), \
                patch.object(N, "evento"):
            self.assertIn("Relatório semanal", R.legenda_semanal(Rel(), date(2026, 11, 30), {}))


if __name__ == "__main__":
    unittest.main()
