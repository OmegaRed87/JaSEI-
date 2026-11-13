"""2026-11-13: o relatório da conferência técnica traz uma linha por prancha do projeto."""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_relatorio_conferencia as RC


def dados(pranchas):
    ct = {"resumo": "r", "principais": [], "calculo": [], "geometria": [], "parametros": [], "pranchas": pranchas}
    return {"numero": "26.18.000000001-0", "pasta": Path("."), "a": {"conferencia_tecnica": ct}, "ct": ct, "reg": {},
            "itens": [], "robo": [], "robo_contagem": {}, "gerado": datetime(2026, 11, 13)}


class Pranchas(unittest.TestCase):
    def test_uma_linha_por_prancha_e_contagem(self):
        tex = RC.gerar_tex(dados([
            {"documento": "Projeto de Pavimentação (10612984)", "folha": "16/25", "titulo": "Perfil longitudinal",
             "conferido": "rampas e curvas verticais", "resultado": "confere", "observacao": ""},
            {"documento": "Projeto de Pavimentação (10612984)", "folha": "17/25", "titulo": "Perfil longitudinal",
             "conferido": "", "resultado": "não verificada", "observacao": "imagem ilegível"},
            {"documento": "Projeto de Pavimentação (10612984)", "folha": "18/25", "titulo": "Seção-tipo",
             "conferido": "camadas", "resultado": "Não confere", "observacao": "G3: base com 12 cm"}]))
        self.assertIn("Pranchas conferidas (2 de 3)", tex)
        for trecho in ("16/\\allowbreak{}25", "Seção-tipo", "Não verificada", "imagem ilegível", "G3: base com 12 cm", "1 prancha(s) não verificada(s)"):
            self.assertIn(trecho, tex)

    def test_aspas_no_texto_nao_ficam_cruas(self):
        """Aspas retas antes de "}" abortavam o pdflatex (relatório do 26.18.000001902-6 em 13/11)."""
        tex = RC.gerar_tex(dados([{"documento": "P (1)", "folha": "12/25", "titulo": "Perfil", "resultado": "atenção",
                                   "observacao": 'o carimbo diz "06/26"'}]))
        self.assertIn(r"\textquotedbl{}06/\allowbreak{}26\textquotedbl{}", tex)

    def test_pranchas_na_raiz_da_analise(self):
        """Orçamento e outros serviços gravam "pranchas" na raiz do analise.json (.claude/regras/pranchas.md)."""
        d = dados([])
        d["a"]["pranchas"] = [{"documento": "Projeto (1)", "folha": "1/2", "titulo": "Planta", "resultado": "confere"}]
        self.assertIn("Pranchas conferidas (1 de 1)", RC.gerar_tex(d))

    def test_analise_antiga_sem_pranchas_nao_ganha_secao(self):
        self.assertNotIn("Pranchas conferidas", RC.gerar_tex(dados([])))


class Contagem(unittest.TestCase):
    """O robô confere se há uma linha por prancha de cada desenho (.claude/regras/pranchas.md, item 6)."""

    def pasta(self, tmp, pranchas):
        import json
        pasta = Path(tmp)
        (pasta / "documentos").mkdir()
        docs = [{"ordem": 3, "nome": "Projeto de Galeria (10612842)", "desenho": True, "formato": "pdf",
                 "imagens": ["003_img_p1.png", "003_img_p2.png", "003_img_p3.png", "003_img_q1.png"]},
                {"ordem": 4, "nome": "Projeto de Galeria (10612862)", "desenho": True, "formato": "dwg"},
                {"ordem": 5, "nome": "Memorial (10612948)", "formato": "pdf", "imagens": ["005_img_p1.png"]},
                {"ordem": 7, "nome": "Projeto de Pavimentação (10612984)", "desenho": True, "formato": "dwg"}]
        (pasta / "dados.json").write_text(json.dumps({"documentos": docs}), encoding="utf-8")
        (pasta / "documentos" / "004_dwg.txt").write_text(
            "ARQUIVO\nImagens: p1 folha 01 (prancha ativa) inteira; p2 modelo, visão geral; p3 folha:02 inteira, com o "
            "modelo nas viewports; p4 folha:03 inteira; p5 a p8 folha:02, quadrantes NO, SO, NE, SE.\n", encoding="utf-8")
        (pasta / "documentos" / "007_dwg.txt").write_text(
            "ARQUIVO\nImagens: p1 folha 01 (prancha ativa) inteira; p2 folha:02 inteira.\n", encoding="utf-8")
        (pasta / "analise.json").write_text(json.dumps({"pranchas": pranchas}), encoding="utf-8")
        return pasta

    def linhas(self, doc, n):
        return [{"documento": doc, "folha": f"{k}/{n}", "titulo": "x", "resultado": "confere"} for k in range(1, n + 1)]

    def test_completo_nao_avisa(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:     # PDF e DWG de mesmo nome contam uma vez: 3 + 2 linhas bastam
            pasta = self.pasta(tmp, self.linhas("Projeto de Galeria (10612842)", 3)
                               + self.linhas("Projeto de Pavimentação, DWG (10612984)", 2))
            self.assertEqual(RC.pranchas_faltando(pasta), [])

    def test_prancha_sem_linha_e_apontada(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.pasta(tmp, self.linhas("Projeto de Galeria (10612842)", 2))
            self.assertEqual(RC.pranchas_faltando(pasta),
                             [{"desenho": "Projeto de Galeria (10612842, 10612862)", "esperado": 3, "achado": 2},
                              {"desenho": "Projeto de Pavimentação (10612984)", "esperado": 2, "achado": 0}])


class Lacunas(Contagem):
    """Aviso do robô depois da análise aprofundada: o que ficou incompleto ou incoerente."""

    def analise(self, tmp, texto, com_calculo):
        import json
        pasta = self.pasta(tmp, self.linhas("Projeto de Galeria (10612842)", 3)
                           + self.linhas("Projeto de Pavimentação (10612984)", 2))
        a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
        a["provavel_resposta"] = texto
        a["conferencia_tecnica"] = {"calculo": [{"item": "a", "situacao": "não confere"}, {"item": "b", "situacao": "confere"}],
                                    "geometria": [{"item": "c", "situacao": "Não confere"}], "parametros": []}
        (pasta / "analise.json").write_text(json.dumps(a), encoding="utf-8")
        if com_calculo:
            (pasta / "calculos_entrada.json").write_text("{}")
        return pasta

    def test_analise_completa_e_coerente_nao_avisa(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.analise(tmp, "Conferência técnica: 1 item confere, 2 não conferem.", True)
            self.assertEqual(RC.lacunas(pasta), [])

    def test_sem_dados_de_calculo_e_com_contagem_diferente(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            avisos = RC.lacunas(self.analise(tmp, "Conferência técnica: 15 itens conferem, 14 não conferem.", False))
            self.assertEqual(len(avisos), 2)
            self.assertIn("não gravou os dados de cálculo", avisos[0])
            self.assertIn("fala em 14 itens que não conferem, e a conferência técnica tem 2", avisos[1])


if __name__ == "__main__":
    unittest.main()
