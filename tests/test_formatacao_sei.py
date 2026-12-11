"""17/11/2026: negrito (**…**) do modelo vira <strong> no SEI, e o texto vai SEMPRE na 2ª caixa editável do documento
(a 1ª não aceita formatação). Padrão revisado pelo servidor no Termo 127/2026 (12137550)."""
import unittest
from pathlib import Path

import sei_preparar as P

BASE = Path(__file__).resolve().parent.parent


class NegritoTests(unittest.TestCase):
    def test_negrito_vira_strong(self):
        h = P.html_do_texto("**A SECRETARIA MUNICIPAL DE INFRAESTRUTURA URBANA**, por meio da DIRPPO & GEREST")
        self.assertIn("<strong>A SECRETARIA MUNICIPAL DE INFRAESTRUTURA URBANA</strong>, por meio da DIRPPO &amp; GEREST", h)
        self.assertNotIn("**", h)

    def test_varios_negritos_na_mesma_linha(self):
        h = P.html_do_texto("**TERMO DE APROVAÇÃO DE PROJETO** de Drenagem, do empreendimento **Residencial X**.")
        self.assertIn("<strong>TERMO DE APROVAÇÃO DE PROJETO</strong> de Drenagem, do empreendimento "
                      "<strong>Residencial X</strong>.", h)

    def test_linha_com_negrito_no_inicio_nao_vira_titulo(self):
        h = P.html_do_texto("**TERMO DE APROVAÇÃO DE PROJETO** de Drenagem Pluvial")
        self.assertIn("Texto_Justificado_Recuo_Primeira_Linha", h)

    def test_modelo_do_termo_tem_os_negritos_do_servidor(self):
        t = (BASE / "modelos/termo_de_aprovacao.txt").read_text(encoding="utf-8")
        for trecho in ("**A SECRETARIA MUNICIPAL DE INFRAESTRUTURA URBANA**", "**TERMO DE APROVAÇÃO DE PROJETO**",
                       "**NOME DO EMPREENDIMENTO**", "**NOME DO SOLICITANTE**", "**NOME DO ENGENHEIRO**"):
            self.assertIn(trecho, t)


class SegundaCaixaTests(unittest.TestCase):
    """Roda o JS_COLOCAR_TEXTO no node com caixas simuladas na ordem da página."""

    def colocar(self, caixas, tipo):
        import json
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("sem node")
        harness = """
const caixas = JSON.parse(process.argv[1]);
global.window = {scrollY: 0};
global.document = {createElement: () => { const d = {}; Object.defineProperty(d, 'innerHTML', {set(v) {
    d.textContent = String(v).replace(/<[^>]+>/g, '').replace(/&nbsp;/g, ' '); }}); return d; }};
global.CKEDITOR = {instances: {}};
caixas.forEach((c, k) => { CKEDITOR.instances['c' + k] = {readOnly: false, dado: c, getData() { return this.dado; },
    setData(v) { this.dado = v; }, container: {$: {getBoundingClientRect: () => ({top: 100 * k})}}}; });
const r = (""" + P.JS_COLOCAR_TEXTO + """)(['<p>CORPO</p>', process.argv[2]]);
console.log(JSON.stringify({r, caixas: Object.values(CKEDITOR.instances).map(i => i.dado)}));
"""
        out = subprocess.run(["node", "-e", harness, json.dumps(caixas), tipo], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)["caixas"]

    def test_termo_titulo_faixa_corpo_data(self):
        # Termo 127/2026 (12137550), conferido pelo servidor: o texto vai na caixa logo depois da faixa
        r = self.colocar(["<p>Termo</p>", "", "", "<p>Goiânia, 17 de novembro de 2026.</p>"], "Termo")
        self.assertEqual(["<p>Termo</p>", "", "<p>CORPO</p>", ""], r)

    def test_analise_faixa_corpo(self):
        r = self.colocar(["", "", ""], "Análise")
        self.assertEqual(["", "<p>CORPO</p>", ""], r)

    def test_analise_apaga_a_caixa_com_o_numero(self):
        # 2026-12-11 (dono): Análise 12399103 saiu com "ANÁLISE Nº 12399103/2026" repetindo o número do SEI
        r = self.colocar(["<p>ANÁLISE Nº 12399103/2026</p>", ""], "Análise")
        self.assertEqual(["", "<p>CORPO</p>"], r)

    def test_despacho_titulo_numerado(self):
        r = self.colocar(["<p>Despacho Nº 608/2026</p>", "", "", ""], "Despacho")
        self.assertEqual(["<p>Despacho Nº 608/2026</p>", "", "<p>CORPO</p>", ""], r)

    def test_uma_caixa_so(self):
        self.assertEqual(["<p>CORPO</p>"], self.colocar([""], "Ofício"))


if __name__ == "__main__":
    unittest.main()


class EmailLinkTests(unittest.TestCase):
    """2026-12-08.9 (dono): e-mail no texto do documento vira link mailto."""
    def test_email_vira_mailto(self):
        h = P.html_do_texto("ao interessado (marco@7lm.com.br e arquitetura@7lm.com.br), via SECGER")
        self.assertIn('<a href="mailto:marco@7lm.com.br" target="_blank">marco@7lm.com.br</a>', h)
        self.assertIn('<a href="mailto:arquitetura@7lm.com.br" target="_blank">arquitetura@7lm.com.br</a>', h)

    def test_email_com_numero_nao_vira_link_sei(self):
        h = P.html_do_texto("e-mail eng12345678@obra.com.br", docs={"12345678": "999"})
        self.assertNotIn("lnkSei999", h)
        self.assertIn('href="mailto:eng12345678@obra.com.br"', h)
