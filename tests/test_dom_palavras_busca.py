"""Palavra-chave e pesquisa no Diário Oficial: termo composto vale como expressão (sem aspas), mesmo quando o texto
do Diário quebra a linha no meio dele, e aspas digitadas não fazem parte do termo.

Em 17 edições guardadas em 11/11/2026, "Secretaria Municipal de Infraestrutura Urbana" aparecia 81 vezes e a busca de
então achava 60: as outras 21 tinham uma quebra de linha dentro da expressão.
"""
import unittest

import sei_dom as D


def edicao(*paginas):
    return {"dia": "2026-11-10", "num": 8000, "letra": "A", "paginas": list(paginas)}


class TermoCompostoTests(unittest.TestCase):
    def test_palavra_chave_composta_com_quebra_de_linha_no_meio(self):
        ed = edicao("DECRETO Nº 10\nNomeia servidor para a Gerência de Estudos\ne Projetos da Secretaria.")
        achados = D.atos_das_palavras([ed], ["Gerência de Estudos e Projetos"])
        self.assertEqual(list(achados), ["Ap1"])
        self.assertEqual(achados["Ap1"]["palavras"], ["Gerência de Estudos e Projetos"])
        self.assertIn("Gerência de Estudos e Projetos", achados["Ap1"]["trecho"])

    def test_aspas_digitadas_nao_fazem_parte_da_palavra_chave(self):
        ed = edicao("Obras do Corredor T-7 seguem em execução pela Secretaria Municipal de Infraestrutura.")
        for digitado in ('"Corredor T-7"', "“Corredor T-7”", "'Corredor T-7'", " Corredor T-7 "):
            self.assertEqual(list(D.atos_das_palavras([ed], [digitado])), ["Ap1"], digitado)
            self.assertEqual(D.sem_aspas(digitado), "Corredor T-7")
        self.assertTrue(D.palavras_nas_edicoes([ed], ['"Corredor T-7"']))

    def test_pesquisa_de_expressao_exata_com_quebra_de_linha(self):
        ed = edicao("Portaria da Secretaria Municipal de\nInfraestrutura Urbana designa fiscal de contrato.")
        achados, total = D.pesquisar('"secretaria municipal de infraestrutura urbana"', edicoes=[ed])
        self.assertEqual(total, 1)
        self.assertEqual(achados[0]["pag"], 1)

    def test_o_que_ja_funcionava_continua(self):
        ed = edicao("Aviso de licitação da GEREST.\nOutra linha qualquer, com mais de quarenta letras nela.",
                    "Página sem a palavra procurada, só texto corrido para passar do tamanho mínimo.")
        self.assertEqual(list(D.atos_das_palavras([ed], ["gerest"])), ["Ap1"])
        self.assertEqual(D.atos_das_palavras([ed], ["inexistente"]), {})
        self.assertEqual(D.atos_das_palavras([ed], ['""', "  "]), {})
        self.assertEqual(D.pesquisar("aviso licitação", edicoes=[ed])[1], 1)      # todas as palavras na mesma página
        self.assertEqual(D.pesquisar('"licitação aviso"', edicoes=[ed])[1], 0)    # expressão exata: a ordem conta


if __name__ == "__main__":
    unittest.main()
