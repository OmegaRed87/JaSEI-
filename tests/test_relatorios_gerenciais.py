import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).parents[1]

import sei_resumo

_spec = importlib.util.spec_from_file_location("sei_relatorio", BASE / "sei_relatorio.py")
sei_relatorio = importlib.util.module_from_spec(_spec)
sys.modules["sei_relatorio"] = sei_relatorio
_spec.loader.exec_module(sei_relatorio)

_spec = importlib.util.spec_from_file_location("sei_relatorio_diario", BASE / "sei_relatorio_diario.py")
sei_relatorio_diario = importlib.util.module_from_spec(_spec)
sys.modules["sei_relatorio_diario"] = sei_relatorio_diario
_spec.loader.exec_module(sei_relatorio_diario)


class RelatoriosGerenciaisTests(unittest.TestCase):
    def test_resumo_separa_respostas_com_ressalva_do_total_corretas(self):
        d = {
            "chegadas": [], "saidas": [{"fonte_saida": "historico"}] * 4,
            "fim_v": {"de": 10}, "ini_v": {"de": 10},
            "respostas": {"correta": 2, "ressalvas": 1, "incorreta": 1, "nao_revisada": 0},
            "totais": {}, "nomes": {}, "dias": [], "aviso_coleta": "", "por_servidor": {},
        }
        texto = sei_relatorio_diario.frase_resumo(d)
        self.assertIn("1 correta, com ressalva", texto)
        self.assertIn("2 plenamente corretas", texto)

    def test_saida_inferida_eh_separada_no_resumo(self):
        d = {
            "chegadas": [], "saidas": [{"fonte_saida": "lista"}],
            "fim_v": {"de": 10}, "ini_v": {"de": 10},
            "respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0},
            "totais": {}, "nomes": {}, "dias": [], "aviso_coleta": "", "por_servidor": {},
        }
        texto = sei_relatorio_diario.frase_resumo(d)
        self.assertIn("inferida", texto)
        self.assertNotIn("1 saída confirmada", texto)

    def test_desempenho_rotula_eventos_sem_sugerir_ranking(self):
        with mock.patch.object(sei_resumo, "eventos_da_unidade", return_value=([], {})), \
             mock.patch.object(sei_resumo, "processos_na_caixa", return_value=[]):
            texto, _ = sei_resumo.desempenho_mensagem(30)
        self.assertIn("Movimentações registradas no SEI", texto)
        self.assertIn("não é ranking de produtividade", texto)

    def test_situacao_gerencial_explica_sinais_sem_pontuar_pessoas(self):
        situacao, alertas = sei_relatorio.situacao_gerencial(
            parcial=True, sem_responsavel=3, antigos=2, prazo_urgente=1
        )
        self.assertEqual("crítica", situacao)
        self.assertIn("3 sem responsável", " ".join(alertas))
        self.assertIn("coleta parcial", " ".join(alertas))
        self.assertNotIn("servidor", " ".join(alertas))

    def test_contexto_de_respostas_informa_denominador(self):
        texto = sei_relatorio.contexto_respostas({
            "correta": 2, "ressalvas": 1, "incorreta": 1, "nao_revisada": 0,
        }, 4)
        self.assertIn("2 plenamente corretas de 4 saídas", texto)
        self.assertIn("1 correta com ressalva", texto)

    def test_respostas_sem_revisao_nao_deixam_frase_vazia(self):
        d = {
            "chegadas": [], "saidas": [{"fonte_saida": "historico"}],
            "fim_v": {"de": 1}, "ini_v": {"de": 1},
            "respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 1},
            "totais": {}, "nomes": {}, "dias": [], "aviso_coleta": "", "por_servidor": {},
        }
        texto = sei_relatorio_diario.frase_resumo(d)
        self.assertIn("1 ainda sem conferência", texto)
        self.assertNotIn(": .", texto)

    def test_alerta_diario_considera_chegada_sem_responsavel(self):
        d = {
            "chegadas": [{"atribuido": ""}], "saidas": [],
            "fim_v": {"de": 1}, "ini_v": {"de": 1}, "respostas": {},
            "totais": {}, "nomes": {}, "dias": [], "aviso_coleta": "", "por_servidor": {},
        }
        texto = sei_relatorio_diario.frase_resumo(d)
        self.assertIn("1 sem responsável", texto)

    def test_modelo_pdf_usa_paleta_institucional_e_nao_aazul(self):
        modelo = (BASE / "modelos" / "relatorio_gerest.tex").read_text()
        self.assertIn(r"\definecolor{institucionalverde}", modelo)
        self.assertIn(r"\definecolor{institucionalamarelo}", modelo)
        self.assertNotIn("{destaque}{HTML}{1F5FA8}", modelo)

    def test_relatorio_semanal_usa_paleta_institucional(self):
        fonte = (BASE / "sei_relatorio.py").read_text()
        self.assertIn(r"\definecolor{institucionalverde}", fonte)
        self.assertIn(r"\definecolor{institucionalamarelo}", fonte)
        self.assertNotIn(r"\\definecolor{serie1}{HTML}{2A78D6}", fonte)


if __name__ == "__main__":
    unittest.main()
