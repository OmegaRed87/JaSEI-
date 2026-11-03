import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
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

_spec = importlib.util.spec_from_file_location("sei_relatorio_periodo", BASE / "sei_relatorio_periodo.py")
sei_relatorio_periodo = importlib.util.module_from_spec(_spec)
sys.modules["sei_relatorio_periodo"] = sei_relatorio_periodo
_spec.loader.exec_module(sei_relatorio_periodo)


TEM_LATEX = all(shutil.which(p) for p in ("pdflatex", "pdfinfo", "pdftotext"))


def _fixture_semanal():
    """Semana controlada e vazia: a base para os testes de compilação do relatório semanal."""
    return {
        "ini": date(2026, 1, 5), "fim": date(2026, 1, 11), "gerado": datetime(2026, 1, 12, 9),
        "atual": {"chegadas": 0, "saidas": 0, "saldo": 0, "lead": None, "cycle": None, "espera": None,
                  "eficiencia": None, "no_prazo": None, "correta": None, "conformidade": None, "erro": None,
                  "retorno": None, "revisadas": 0, "parcial": False, "lead_p85": None,
                  "lista_chegadas": [], "lista_saidas": [],
                  "respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0}},
        "anterior": {k: None for k in ("chegadas", "saidas", "saldo", "lead", "cycle", "espera", "eficiencia",
                                       "no_prazo", "correta", "conformidade", "erro", "retorno")},
        "media": {}, "n_media": 0, "estoque_ini": 0, "estoque_fim": 0, "idade_mediana": 0,
        "acima_prazo": 0, "sem_atribuicao": 0, "capacidade": None, "demanda": 0, "semanas_estoque": None,
        "ativos": 0, "dias_fora_prox": 0, "capacidade_ajustada": 0, "proxima_semana": None, "equipe": [],
        "aprovacoes": [], "afast_semana": [], "afast_hoje": [], "afast_mod": mock.Mock(),
        "n_janela": 0, "janela_ini": date(2026, 1, 5),
        "semanas": [{"ini": date(2026, 1, 5), "chegadas": 0, "saidas": 0, "parcial": False,
                     "lead": None, "cycle": None, "sem_dados": True}],
        "controle": [], "prontos": [], "mais_antigos": [], "faixas": [("0–30", 0)],
        "situacao": "estável", "alertas_gerenciais": [], "cobertura": date(2026, 1, 1),
        "aprovacoes_antes": [], "mapa_mod": None, "caixa_coleta": date(2026, 1, 11), "caixa_n": 0,
        "por_classe": [], "serie": [(date(2026, 1, 5), 0), (date(2026, 1, 11), 0)], "rel_chegadas": [],
        "robo": {"varreduras": 0, "analises": 0, "profundas": 0, "revisoes": 0},
    }


class RelatoriosGerenciaisTests(unittest.TestCase):
    def compila_e_confere(self, tmp, nome, tex, marcador):
        """Compila o .tex na pasta temporária e confere PDF, páginas e texto. Não grava no repositório."""
        arq, pdf = Path(tmp) / f"{nome}.tex", Path(tmp) / f"{nome}.pdf"
        arq.write_text(tex, encoding="utf-8")
        r = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", arq.name], cwd=tmp,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(0, r.returncode, f"{nome}: {r.stdout[-2000:]}")
        self.assertTrue(pdf.exists())
        self.assertRegex(subprocess.check_output(["pdfinfo", str(pdf)], text=True), r"Pages:\s+[1-9]")
        self.assertIn(marcador, subprocess.check_output(["pdftotext", str(pdf), "-"], text=True))
        # a logomarca tem de estar embutida na 1ª página, não só citada no .tex
        imgs = subprocess.check_output(["pdfimages", "-list", "-f", "1", "-l", "1", str(pdf)], text=True)
        self.assertGreaterEqual(len(imgs.strip().splitlines()), 3, f"{nome}: sem logomarca na 1ª página")

    def test_marca_oficial_existe_e_entra_nos_quatro_relatorios(self):
        """A logomarca da Prefeitura vai no cabeçalho de todos os relatórios, por caminho absoluto
        (o pdflatex roda numa pasta temporária, fora do repositório)."""
        marca = BASE / "modelos" / "marca_prefeitura.png"
        self.assertTrue(marca.exists(), "a marca oficial extraída do manual deve estar versionada")
        modelo = (BASE / "modelos" / "relatorio_gerest.tex").read_text()
        self.assertIn("@@MARCA@@", modelo)          # diário, mensal e anual
        self.assertIn(r"\includegraphics", modelo)
        fonte = (BASE / "sei_relatorio.py").read_text()
        self.assertIn("MARCA", fonte)               # semanal (modelo Tufte próprio)
        self.assertIn(r"\includegraphics", fonte)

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
        self.assertNotIn(r"\definecolor{serie1}{HTML}{2A78D6}", fonte)

    @unittest.skipUnless(TEM_LATEX, "ferramentas LaTeX/PDF não instaladas")
    def test_processo_sem_assunto_nao_derruba_o_relatorio_semanal(self):
        """Processo com assunto vazio fazia a célula começar com \\newline, e o LaTeX aborta a
        compilação inteira ('There's no line here to end'): um processo derrubava o relatório."""
        semanal = _fixture_semanal()
        semanal["atual"]["lista_chegadas"] = [
            {"numero": "26.18.000001380-0", "chegada": date(2026, 1, 7), "assunto": "",
             "classe": "sem análise", "de": "SEINFRA/DIRPPO", "prioridade": "média"},
        ]
        semanal["atual"]["chegadas"] = 1
        with tempfile.TemporaryDirectory() as tmp:
            self.compila_e_confere(tmp, "semanal", sei_relatorio.gerar_tex(semanal), "Relatório semanal")

    @unittest.skipUnless(TEM_LATEX, "ferramentas LaTeX/PDF não instaladas")
    def test_modelos_periodico_e_semanal_compilam_com_dados_controlados(self):
        semanal = _fixture_semanal()
        periodico_base = {
            "ini": date(2026, 1, 1), "fim": date(2026, 1, 31), "tipo": "mensal", "gerado": datetime(2026, 2, 1, 9),
            "nome": "janeiro de 2026", "cobertura": date(2026, 1, 1), "sem_dados": False, "parcial": False,
            "ant_parcial": False, "inicio_coleta": date(2026, 1, 1), "dias_uteis": 21, "ant_periodo": (date(2025, 12, 1), date(2025, 12, 31)),
            "m": {"respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0}, "eventos": {}, "chegadas": 0, "saidas": 0, "saldo": 0,
                  "lead": None, "cycle": None, "espera": None, "no_prazo": None, "correta": None, "conformidade": None, "erro": None, "retorno": None},
            "ant": {"respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0}, "eventos": {}, "chegadas": 0, "saidas": 0, "saldo": 0,
                    "lead": None, "cycle": None, "espera": None, "no_prazo": None, "correta": None, "conformidade": None, "erro": None, "retorno": None},
            "estoque_ini": 0, "estoque_fim": 0, "situacao": "estável", "alertas_gerenciais": [], "aprovacoes": [], "afastamentos": [],
            "subs": [{"rotulo": "jan", "chegadas": 0, "saidas": 0, "parcial": False, "sem_dados": True,
                      "respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0}}],
            "serie": [(date(2026, 1, 1), 0), (date(2026, 1, 31), 0)],
            "problemas": [], "ressalvas": [], "equipe": [], "afast_mod": mock.Mock(), "nomes": {},
            "origens": [], "classes": [], "destinos": [],
        }
        anual = {**periodico_base, "tipo": "anual", "fim": date(2026, 12, 31), "nome": "2026",
                 "dias_uteis": 261, "ant_periodo": (date(2025, 1, 1), date(2025, 12, 31))}
        with tempfile.TemporaryDirectory() as tmp:
            for nome, tex, marcador in (
                ("semanal", sei_relatorio.gerar_tex(semanal), "Relatório semanal"),
                ("mensal", sei_relatorio_periodo.gerar_tex(periodico_base), "Relatório mensal"),
                ("anual", sei_relatorio_periodo.gerar_tex(anual), "Relatório anual"),
            ):
                self.compila_e_confere(tmp, nome, tex, marcador)

    @unittest.skipUnless(TEM_LATEX, "ferramentas LaTeX/PDF não instaladas")
    def test_modelo_diario_compila_com_dados_controlados(self):
        d = {
            "ini_v": {"de": 100}, "fim_v": {"de": 101}, "chegadas": [], "saidas": [],
            "respostas": {"correta": 0, "ressalvas": 0, "incorreta": 0, "nao_revisada": 0},
            "nomes": {}, "aviso_coleta": "", "totais": {}, "sobrestados": [], "retomados": [],
            "atribuicoes": {}, "por_servidor": {}, "termos": [], "ausentes": [], "dias": [date(2026, 1, 2)],
            "gerado": datetime(2026, 1, 3, 9), "fim": datetime(2026, 1, 2, 17),
            "ini": datetime(2026, 1, 2, 8),
        }
        with tempfile.TemporaryDirectory() as tmp:
            self.compila_e_confere(tmp, "diario", sei_relatorio_diario.gerar_tex(d), "Relatório diário")


if __name__ == "__main__":
    unittest.main()
