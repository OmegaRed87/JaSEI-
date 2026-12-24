"""2026-11-13: o relatório da conferência técnica traz uma linha por prancha do projeto."""
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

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

    def test_capa_com_assunto_e_dispositivo_sem_arquivo_interno(self):
        d = dados([])
        d["reg"] = {"tipo": "Obras", "especificacao": "Reparo & galeria"}
        disp = {"norma": "Norma de teste", "referencia": "Art. 1", "arquivo": "nome-interno.txt", "texto": "Limite"}
        d["itens"] = [{"id": "C1", "eixo": RC.EIXOS[0][1], "sit": RC.situacao({"situacao": "confere"}),
                       "item": "Limite", "disp": [disp]}]
        d["robo"] = [{"ref": "Limite", "texto": "Conferido", "disp": [disp]}]
        tex = RC.gerar_tex(d)
        self.assertIn(r"\textbf{26.18.000000001-0} - Obras - Reparo \& galeria", tex)
        self.assertIn("Art. 1", tex)
        self.assertIn("com os dados extraídos dos documentos do processo", tex)
        self.assertNotIn("nome-interno.txt", tex)
        self.assertNotIn(r"sei\_calculos", tex)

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


class DocumentoMisto(Contagem):
    """PDF com memorial e pranchas: a conta é por página (pranchas.md, item 9)."""

    def test_paginas_de_texto_em_intervalo_cobrem_o_documento(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.pasta(tmp, [
                {"documento": "Projeto de Galeria (10612842)", "folha": "HID-003 (pág. 3)", "titulo": "x", "resultado": "confere"},
                {"documento": "Projeto de Galeria (10612842)", "folha": "págs. 1–2", "titulo": "memorial (texto)", "resultado": "confere"}]
                + self.linhas("Projeto de Pavimentação (10612984)", 2))
            self.assertEqual(RC.pranchas_faltando(pasta), [])

    def test_so_as_pranchas_de_um_documento_misto_ainda_avisa(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.pasta(tmp, [
                {"documento": "Projeto de Galeria (10612842)", "folha": "HID-003 (pág. 3)", "titulo": "x", "resultado": "confere"}]
                + self.linhas("Projeto de Pavimentação (10612984)", 2))
            self.assertEqual(RC.pranchas_faltando(pasta),
                             [{"desenho": "Projeto de Galeria (10612842, 10612862)", "esperado": 3, "achado": 1}])


class PadraoNaoEPrancha(Contagem):
    def test_projeto_padrao_anexado_nao_e_cobrado(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.pasta(tmp, self.linhas("Projeto de Galeria (10612842)", 3) + self.linhas("Projeto de Pavimentação (10612984)", 2)
                               + [{"documento": "Projeto Padrão dos Poços de Visita (10940430)", "folha": "PV100",
                                   "resultado": "não verificada", "observacao": "ilegível"}])
            d = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
            d["documentos"].append({"ordem": 11, "nome": "Projeto Padrão dos Poços de Visita (10940430)", "desenho": True,
                                    "formato": "pdf", "imagens": [f"011_img_p{k}.png" for k in range(1, 17)]})
            (pasta / "dados.json").write_text(json.dumps(d), encoding="utf-8")
            self.assertEqual(RC.pranchas_faltando(pasta), [])
            self.assertEqual(RC.pranchas_a_reabrir(pasta), [])


class AlinharContagem(unittest.TestCase):
    def test_numeros_da_abertura_seguem_a_conferencia(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "analise.json"
            ct = {"calculo": [{"item": "a", "situacao": "não confere"}, {"item": "b", "situacao": "confere"}],
                  "geometria": [{"item": "c", "situacao": "Não confere"}, {"item": "d", "situacao": "atenção"}], "parametros": []}
            resp = "Conferência técnica: 26 itens conferem, 5 não conferem, 6 em atenção. Detalhe com 9 não conferem antigos."
            arq.write_text(json.dumps({"conferencia_tecnica": ct, "provavel_resposta": resp}), encoding="utf-8")
            self.assertTrue(RC.alinhar_contagem(tmp))
            self.assertEqual(json.loads(arq.read_text(encoding="utf-8"))["provavel_resposta"],
                             "Conferência técnica: 1 item confere, 2 não conferem, 1 em atenção. Detalhe com 9 não conferem antigos.")
            self.assertFalse(RC.alinhar_contagem(tmp))                 # já alinhado: não regrava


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
            with mock.patch.object(RC, "cobertura", return_value={"itens": [], "faltam": []}):
                self.assertEqual(RC.lacunas(pasta), [])
            self.assertEqual(len(RC.lacunas(pasta)), 1)          # sem a lista de conferência por item, avisa
            self.assertIn("lista de conferência por item", RC.lacunas(pasta)[0])

    def test_sem_dados_de_calculo_e_com_contagem_diferente(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(RC, "cobertura", return_value={"itens": [], "faltam": ["D02", "G01"]}):
                avisos = RC.lacunas(self.analise(tmp, "Conferência técnica: 15 itens conferem, 14 não conferem.", False))
            self.assertEqual(len(avisos), 3)
            self.assertIn("2 item(ns) da lista de conferência ficaram sem resultado: D02, G01", avisos[0])
            self.assertIn("não gravou os dados de cálculo", avisos[1])
            self.assertIn("fala em 14 itens que não conferem, e a conferência técnica tem 2", avisos[2])

    def test_item_com_problema_fora_das_pendencias_e_pagina_digitalizada_nao_vista(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            pasta = self.analise(tmp, "Conferência técnica: 2 não conferem.", True)
            d = json.loads((pasta / "dados.json").read_text(encoding="utf-8"))
            d["documentos"].append({"ordem": 9, "nome": "Licença (1)", "arquivo": "009_Licenca.txt", "formato": "pdf",
                                    "imagens": [f"009_img_p{k}.png" for k in range(1, 9)]})
            (pasta / "dados.json").write_text(json.dumps(d), encoding="utf-8")
            (pasta / "documentos" / "009_Licenca.txt").write_text(
                "Licença (1)\n====\n[PDF de 12 página(s) com pouco ou nenhum texto: digitalizado]\n", encoding="utf-8")
            a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
            a["pendencias"] = ["📐 Corrigir o C adotado (D10)"]
            a["justificativas"] = [{"item": "D10", "titulo": "C"}]
            (pasta / "analise.json").write_text(json.dumps(a), encoding="utf-8")
            itens = [("D10", "t", "não confere", ""), ("D22", "t", "atenção", "poços de infiltração"),
                     ("D11", "t", "atenção", "sem exigência: a favor da segurança"), ("D01", "t", "confere", "")]
            with mock.patch.object(RC, "cobertura", return_value={"itens": itens, "faltam": []}):
                avisos = RC.lacunas(pasta)
            self.assertEqual(len(avisos), 2)
            self.assertIn("4 de 12 páginas digitalizadas ficaram sem imagem", avisos[0])
            self.assertIn("não aparecem nas pendências: D22", avisos[1])


class Reabrir(unittest.TestCase):
    """Prancha sem leitura completa na análise anterior é listada para ser reaberta (pranchas.md, item 8)."""

    def test_ilegivel_idem_e_nao_verificada(self):
        a = {"pranchas": [
            {"documento": "P (1)", "folha": "1/5", "resultado": "confere", "observacao": ""},
            {"documento": "P (1)", "folha": "2/5", "resultado": "atenção", "observacao": "Valores ilegíveis na imagem"},
            {"documento": "P (1)", "folha": "3/5", "resultado": "atenção", "observacao": "Idem"},
            {"documento": "P (1)", "folha": "4/5", "resultado": "não confere", "observacao": "Idem à 1/5, com K = 5"},
            {"documento": "P (1)", "folha": "5/5", "resultado": "não verificada", "observacao": "arquivo não abriu"}]}
        a["pranchas"][3]["observacao"] = "K = 5 na Rua A"
        self.assertEqual(RC.pranchas_a_reabrir(".", a), ["P (1), folha 2/5", "P (1), folha 3/5", "P (1), folha 5/5"])

    def test_conferencia_tecnica_em_lista_nao_derruba_a_analise(self):
        """24/12/2026: a IA gravou uma lista no lugar do objeto, em processo sem pranchas (23.18.000001132-0)."""
        linha = {"documento": "P (1)", "folha": "1/1", "resultado": "não verificada"}
        self.assertEqual(RC.linhas_de_pranchas({"conferencia_tecnica": [{"item": "x"}], "pranchas": []}), [])
        self.assertEqual(RC.linhas_de_pranchas({"conferencia_tecnica": {"pranchas": [linha]}}), [linha])
        self.assertEqual(RC.pranchas_a_reabrir(".", {"conferencia_tecnica": [{"item": "x"}]}), [])


class Cobertura(unittest.TestCase):
    """Cada item da lista de conferência das disciplinas pedidas tem de ter resultado (regra COBERTURA DA LISTA)."""
    ROTEIRO = ("## Parte 3\n### Drenagem\n- D01 [Documentação] ART — Diretrizes 7.1\n- D02 [Conformidade técnica] C = 0,50 — Lei\n"
               "### Projeto geométrico\n- G01 [Conformidade técnica] Rampa máxima de 9% — Diretrizes 2.4.3 I\n")

    def roteiro(self, tmp):
        arq = Path(tmp) / "r.md"
        arq.write_text(self.ROTEIRO, encoding="utf-8")
        return arq

    def test_item_sem_resultado_e_apontado(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = {"disciplinas": ["drenagem", "geométrico"],
                 "lista_conferencia": {"D01": {"resultado": "confere", "obs": "ART (1)"}, "G01": {"resultado": "talvez"}}}
            c = RC.cobertura(a, self.roteiro(tmp))
            self.assertEqual([x[0] for x in c["itens"]], ["D01", "D02", "G01"])
            self.assertEqual(c["faltam"], ["D02", "G01"])       # D02 ausente; G01 com resultado fora da lista

    def test_disciplina_nao_pedida_fica_de_fora_e_nao_se_aplica_vale(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            a = {"disciplinas": ["Drenagem urbana"], "lista_conferencia": {
                "D01": {"resultado": "Não se aplica", "obs": "ligação predial"}, "D02": "não verificado"}}
            c = RC.cobertura(a, self.roteiro(tmp))
            self.assertEqual(([x[0] for x in c["itens"]], c["faltam"]), (["D01", "D02"], []))

    def test_analise_antiga_nao_e_cobrada(self):
        self.assertIsNone(RC.cobertura({"conferencia_tecnica": {}}))

    def test_roteiro_real_tem_codigo_em_todos_os_itens(self):
        lista = RC.lista_do_roteiro()
        self.assertEqual(len(lista), 70)          # 2026-11-14.7: D24 a D28 (literatura técnica)
        texto = RC.ROTEIRO.read_text(encoding="utf-8")
        self.assertNotRegex(texto[texto.index("## Parte 3"):], r"(?m)^- \[")     # item novo sem código não passa

    def test_relatorio_mostra_a_lista_e_o_que_falta(self):
        d = dados([])
        d["a"].update(disciplinas=["geométrico"], lista_conferencia={"G08": {"resultado": "não confere", "obs": "RPE-2 9,64%"}})
        tex = RC.gerar_tex(d)
        self.assertIn("Lista de conferência (1 de 17 itens com resultado; 0 não verificados)", tex)
        self.assertIn("RPE-2 9,64", tex)
        self.assertIn("Sem resultado", tex)


if __name__ == "__main__":
    unittest.main()


class FolhasDoVolumeMisto(unittest.TestCase):
    """2026-11-27.5: volume com 252 págs. e 14 pranchas cobrava 252."""

    def _png(self, arq, w, h):
        arq.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big"))

    def test_conta_so_prancha_maior_ou_pagina_sem_texto(self):
        import tempfile
        import sei_relatorio_conferencia as RC
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "documentos").mkdir()
            imgs = []
            for p in range(1, 7):
                nome = f"001_img_p{p}.png"
                self._png(pasta / "documentos" / nome, *((2000, 1413) if p in (3, 4) else (953, 1348)))
                imgs.append(nome)
            corpo = "[Desenho/prancha: 2 de 6 folha(s) maiores que A3]\n" + "".join(
                f"--- página {p} ---\ntexto\n" for p in (1, 2, 3, 4, 6))       # pág. 5 só imagem
            (pasta / "documentos" / "001.txt").write_text(corpo, encoding="utf-8")
            d = {"imagens": imgs, "arquivo": "001.txt"}
            self.assertEqual(RC._folhas_de_desenho_do_pdf(pasta, d), 3)
            (pasta / "documentos" / "001.txt").write_text("sem aviso", encoding="utf-8")
            self.assertEqual(RC._folhas_de_desenho_do_pdf(pasta, d), 6)
