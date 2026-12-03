"""2026-11-12.9: editar o conteúdo de documento sem assinatura por trocas exatas (sei_preparar.aplicar_trocas)."""
import unittest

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


class PadroesSeinfraTests(unittest.TestCase):
    def test_acha_padrao_pelo_nome_e_arquivos_existem(self):
        textos = ["Despacho 7849 (12265695)", "Projeto Modelo de Brochura SEINFRA 11-24 (12306903)"]
        self.assertEqual(P.numero_do_padrao_na_arvore(textos, "Modelo de Brochura SEINFRA 11-24"), "12306903")
        self.assertEqual(P.numero_do_padrao_na_arvore(textos, "Padrão dos Poços de Visita"), "")
        self.assertEqual(P.MARCA_PADRAO.findall("ver ({PADRAO:brochura}) e ({PADRAO:pv})"), ["brochura", "pv"])
        for caminho, _ in P.PADROES_SEINFRA.values():
            self.assertTrue(caminho.exists(), caminho)


if __name__ == "__main__":
    unittest.main()
