"""2026-11-12.9: editar o conteúdo de documento sem assinatura por trocas exatas (sei_preparar.aplicar_trocas)."""
import unittest
from unittest.mock import AsyncMock, patch

import sei_preparar as P


class AplicarTrocasTests(unittest.TestCase):
    SECOES = [{"nome": "a", "html": "<p>memorial, p&aacute;g. 97 e p&aacute;g. 179</p>"},
              {"nome": "b", "html": "<p>sem página</p>"}, {"nome": "c", "html": "<p>notas (p&aacute;g. 97)</p>"}]

    def test_troca_numa_passada_e_so_as_secoes_que_mudam(self):
        novas = P.aplicar_trocas(self.SECOES, [{"de": "p&aacute;g. 97", "para": "p&aacute;g. 89", "vezes": 2},
                                               {"de": "p&aacute;g. 179", "para": "p&aacute;g. 97"}])
        self.assertEqual({"a": "<p>memorial, p&aacute;g. 89 e p&aacute;g. 97</p>",      # o 97 novo não vira 89
                          "c": "<p>notas (p&aacute;g. 89)</p>"}, novas)

    def test_contagem_diferente_nao_altera_nada(self):
        for trocas in ([{"de": "p&aacute;g. 97", "para": "x"}],                  # aparece 2 vezes, esperava 1
                       [{"de": "não existe", "para": "x"}], [],
                       [{"de": "sem", "para": "1"}, {"de": "sem", "para": "2"}]):
            with self.assertRaises(P.Parou):
                P.aplicar_trocas(self.SECOES, trocas)


class LinksNasTrocasTests(unittest.TestCase):
    def test_marca_vira_link_do_editor_e_documento_fora_da_arvore_para(self):
        t = P.links_nas_trocas([{"de": "x", "para": "ver {SEI:12306903}; 12265122 fica"}], {"12306903": "13840001"})
        self.assertIn('id="lnkSei13840001" style="text-indent:0;">12306903</a></span>', t[0]["para"])
        self.assertTrue(t[0]["para"].endswith("; 12265122 fica"))
        with self.assertRaises(P.Parou):
            P.links_nas_trocas([{"de": "x", "para": "{SEI:99999999}"}], {})

    def test_numero_e_processo_citados_sem_marca_ganham_o_link(self):
        ids = {"12306903": "1", "23.18.000004264-1": "2"}
        novas = P.links_nas_trocas([{"de": "x", "para": "Despacho (12306903), processo 23.18.000004264-1 e {SEI:23.18.000004264-1}"},
                                    {"de": "12265122", "para": "12306903"}], ids)
        self.assertEqual((novas[0]["para"].count('id="lnkSei1"'), novas[0]["para"].count('id="lnkSei2"')), (1, 2))
        self.assertEqual(novas[1]["para"], "12306903")      # o "de" pode estar dentro de um link


class CompletarLinksTests(unittest.IsolatedAsyncioTestCase):
    TEXTO = ("Fulano, matrícula nº 1560782, CEP 74075010, tel. 62998020123, citou o Despacho nº 216/2024 (3535785), "
             "o Ofício SEI nº 12306903 e 12306904, a Nota (1111111) e os processos 23.18.000004264-1 e 26.18.000003628-1.")

    def test_so_procura_o_que_o_texto_trata_como_documento_ou_processo(self):
        self.assertEqual(P.citados_sem_link(self.TEXTO, {"1111111": "9"}),
                         ["3535785", "12306903", "12306904", "23.18.000004264-1", "26.18.000003628-1"])
        self.assertEqual(P.citados_sem_link("servidor (matrícula 1560782)", {}), [])

    async def test_documento_de_outro_processo_e_processo_inteiro_ganham_marcacao(self):
        sei = {"3535785": "4074706", "23.18.000004264-1": "3720995"}
        with patch.object(P.sei_caixa, "avaliar", AsyncMock(return_value=sei)):
            docs, faltam = await P.completar_links(None, self.TEXTO, {"1111111": "9"})
        html = P.html_do_texto(self.TEXTO, docs=docs)
        for ident in ("4074706", "3720995", "9"):
            self.assertIn(f'<a class="ancora_sei" id="lnkSei{ident}"', html)
        self.assertEqual(faltam, ["12306903", "12306904", "26.18.000003628-1"])
        self.assertIn("12306903", P.aviso_sem_link(faltam))
        self.assertIn("matrícula nº 1560782,", html)

    async def test_consulta_fora_do_ar_nao_impede_o_documento(self):
        with patch.object(P.sei_caixa, "avaliar", AsyncMock(side_effect=RuntimeError("fora"))):
            self.assertEqual(await P.completar_links(None, "Despacho (3535785)", {}), ({}, ["3535785"]))


class PadroesSeinfraTests(unittest.TestCase):
    def test_acha_padrao_pelo_nome_e_arquivos_existem(self):
        textos = ["Despacho 7849 (12265695)", "Projeto Modelo de Brochura SEINFRA (12306903)"]
        self.assertEqual(P.numero_do_padrao_na_arvore(textos, "Modelo de Brochura SEINFRA"), "12306903")
        self.assertEqual(P.numero_do_padrao_na_arvore(textos, "Padrão dos Poços de Visita"), "")
        self.assertEqual(P.MARCA_PADRAO.findall("ver ({PADRAO:brochura}) e ({PADRAO:pv})"), ["brochura", "pv"])
        for caminho, _ in P.PADROES_SEINFRA.values():
            self.assertTrue(caminho.exists(), caminho)


if __name__ == "__main__":
    unittest.main()
