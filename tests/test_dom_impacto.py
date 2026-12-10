"""Avisos de mudança normativa na leitura automática do Diário Oficial."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz

import sei_bot
import sei_dom as dm


def edicao(letra, num, paginas, *atos):
    return {"dia": "2026-12-04", "num": num, "letra": letra, "paginas": paginas,
            "atos": [{"titulo": titulo, "pag": pag} for titulo, pag in atos]}


def gerar_pdf(caminho, paginas):
    with fitz.open() as pdf:
        for texto in paginas:
            pdf.new_page().insert_text((50, 50), texto)
        pdf.save(caminho)


class ImpactoTests(unittest.TestCase):
    def test_ler_impacto_com_cerca_e_dados_invalidos(self):
        dados = {"atos": [
            {"id": "A57", "caixas": ["GERCON", {}, "OUTRA", "GERCON"], "porque": " Muda a pesquisa de preços. "},
            {"id": "A58", "caixas": ["OUTRA"], "porque": "Muda a regra."},
            {"id": "A99", "caixas": ["GERCON"], "porque": "Muda a regra."},
            {"id": ["A58"], "caixas": ["GERCON"], "porque": "Muda a regra."},
        ]}
        resposta = "Segue o JSON\n```json\n" + json.dumps(dados) + "\n```\nFim."
        self.assertEqual(dm.ler_impacto(resposta, {"A57", "A58"}, {"GERCON"}), [
            {"id": "A57", "caixas": ["GERCON"], "porque": "Muda a pesquisa de preços.", "tipo": "norma"},
        ])
        chefia = json.dumps({"atos": [{"id": "A57", "tipo": "chefia", "caixas": ["GERCON"], "porque": "Novo gerente."}]})
        self.assertEqual(dm.ler_impacto(chefia, {"A57"}, {"GERCON"})[0]["tipo"], "chefia")
        self.assertIn("quem assume", dm.instrucao_aviso(date(2026, 12, 4), "Decreto nº 1", ["GERCON"], "chefia"))

    def test_ler_impacto_vazio(self):
        for resposta in ('{"atos": []}', '{"atos": "erro"}', 'sem JSON'):
            with self.subTest(resposta=resposta):
                self.assertEqual(dm.ler_impacto(resposta, {"A57"}, {"GERCON"}), [])

    def test_paginas_do_ato_em_duas_edicoes(self):
        a = edicao("A", 8917, [""] * 5, ("Lei 1", 2), ("Lei 2", 4), ("Lei 3", 4))
        b = edicao("B", 8918, [""] * 4, ("Portaria 1", 2), ("Portaria 2", 3))
        eds = [a, b]
        for uid, esperado in {
            "A01": (a, 2, 4), "A02": (a, 4, 4), "A03": (a, 4, 5),
            "B01": (b, 2, 3), "B02": (b, 3, 4), "B03": (None, None, None),
        }.items():
            with self.subTest(uid=uid):
                self.assertEqual(dm.paginas_do_ato(eds, uid), esperado)

    def test_pdf_e_texto_do_ato(self):
        paginas = ["Capa", "  Texto  do ato", "Fim do ato", "Outra pagina"]
        ed = edicao("A", 8917, paginas, ("Lei 1", 2), ("Lei 2", 3))
        with tempfile.TemporaryDirectory() as pasta:
            origem = Path(pasta) / "edicao.pdf"
            destino = Path(pasta) / "avisos" / "ato.pdf"
            gerar_pdf(origem, paginas)
            with patch.object(dm, "arquivo_pdf", return_value=origem):
                self.assertEqual(dm.pdf_do_ato([ed], "A01", destino), destino)
            with fitz.open(destino) as pdf:
                self.assertEqual([pag.get_text().strip() for pag in pdf], ["Texto  do ato", "Fim do ato"])
        self.assertEqual(dm.texto_do_ato([ed], "A01"), "Texto do ato\n\nFim do ato")
        self.assertEqual(dm.texto_do_ato([ed], "A01", limite=5), "Texto")


class AvisosDeImpactoTests(unittest.TestCase):
    def test_enfileira_aviso_com_pdf_e_notifica_administrador(self):
        D, N = sei_bot.D, sei_bot.N
        dia = date(2026, 12, 4)
        titulo = "Instrução Normativa SEMAD nº 4/2026"
        paginas = ["Capa", "Regras para pesquisa de precos.", "Vigencia imediata.", "Outra pagina."]
        ed = edicao("A", 8917, paginas, (titulo, 2), ("Extrato de contrato", 3))
        res = {"linhas": {"A01": (False, "Muda a pesquisa de preços."), "A02": (False, "Publica extrato.")}}
        resposta = json.dumps({"atos": [{"id": "A01", "caixas": ["GERCON"], "porque": "Afeta contratos."}]})
        aviso = ("O que é: pesquisa de preços\n• A & B\n• Art. 2º\n• Art. 3º\n• Art. 4º\n"
                 "Vigência: imediata.")
        with tempfile.TemporaryDirectory() as pasta:
            base = Path(pasta)
            origem = base / "edicao.pdf"
            gerar_pdf(origem, paginas)
            (base / "perfil.md").write_text("# Perfil\n## Contexto\nPesquisa de preços.\n## Outra seção\nOmitir.",
                                            encoding="utf-8")
            with patch.object(N, "BASE", base), patch.object(N, "enviar") as enviar, \
                    patch.object(D.sei_unidades, "perfis", return_value={"GERCON": {}}), \
                    patch.object(D.sei_unidades, "raiz", return_value=base), \
                    patch.object(dm, "arquivo_pdf", return_value=origem), \
                    patch.object(D, "dom_claude", side_effect=[(True, resposta), (True, aviso)]) as claude, \
                    patch.object(D.AV, "adicionar", return_value=True) as adicionar:
                D.dom_avisos_de_impacto(dm, dia, [ed], res)

            triagem, resumo = claude.call_args_list
            self.assertIn("GERCON: Pesquisa de preços.", triagem.args[0]())
            self.assertNotIn("Omitir", triagem.args[0]())
            self.assertEqual(triagem.args[1], f"A01 | · | {titulo} | Muda a pesquisa de preços.")
            self.assertEqual(resumo.args[1], "Regras para pesquisa de precos.\n\nVigencia imediata.")
            self.assertEqual([chamada.kwargs for chamada in (triagem, resumo)], [{"chat": 0}, {"chat": 0}])
            adicionar.assert_called_once()
            ident, caixas, texto, pdfs = adicionar.call_args.args
            self.assertEqual(ident, "dom8917-A01")
            self.assertEqual(caixas, ["GERCON"])
            self.assertIn("📢 <b>Mudança normativa que afeta a GERCON</b>", texto)
            self.assertIn("04/12/2026 (págs. 2 a 3)", texto)
            self.assertIn("A &amp; B", texto)
            self.assertEqual(adicionar.call_args.kwargs["legenda"], f"📜 {titulo} · DOM nº 8917, 04/12/2026")
            self.assertEqual(pdfs, [base / "estado" / "avisos_norma" / "dom8917_A01.pdf"])
            with fitz.open(pdfs[0]) as pdf:
                self.assertEqual(len(pdf), 2)
            enviar.assert_called_once()
            self.assertEqual(enviar.call_args.kwargs["chat"], N.CHAT_ID)
            self.assertIn(titulo, enviar.call_args.args[0])

    def test_limite_por_edicao_conta_avisos_da_leitura_anterior(self):
        D, N = sei_bot.D, sei_bot.N
        a = edicao("A", 8917, ["Texto do ato"], *((f"Lei {i}", 1) for i in range(1, 7)))
        b = edicao("B", 8918, ["Texto do ato"], ("Decreto 7", 1))
        eds = [a, b]
        ids = list(dm.unidades(eds))
        resposta = json.dumps({"atos": [{"id": uid, "caixas": ["GERCON"], "porque": "Muda a regra."}
                                       for uid in ids]})
        existentes = {"avisos": [{"id": f"dom8917-{uid}"} for uid in ids[:4]]}
        res = {"linhas": {uid: (True, "Muda a regra.") for uid in ids}}
        with tempfile.TemporaryDirectory() as pasta:
            base = Path(pasta)
            with patch.object(N, "BASE", base), patch.object(N, "enviar"), \
                    patch.object(D.sei_unidades, "perfis", return_value={"GERCON": {}}), \
                    patch.object(D.sei_unidades, "raiz", return_value=base), \
                    patch.object(dm, "pdf_do_ato", side_effect=lambda eds, uid, destino: destino), \
                    patch.object(D, "dom_claude", side_effect=[(True, resposta), (True, "Aviso"), (True, "Aviso")]), \
                    patch.object(D.AV, "ler", return_value=existentes), \
                    patch.object(D.AV, "adicionar", return_value=True) as adicionar:
                D.dom_avisos_de_impacto(dm, date(2026, 12, 4), eds, res)

        self.assertEqual([chamada.args[0] for chamada in adicionar.call_args_list], ["dom8917-A05", "dom8918-B01"])


if __name__ == "__main__":
    unittest.main()
