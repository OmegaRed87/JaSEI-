import unittest

from jasei.pergunta_rapida import FiltroParcial, so_normas


class TestSoNormas(unittest.TestCase):
    def test_perguntas_normativas(self):
        perguntas = (
            "Faça um resumo do código de edificações de Goiânia",
            "Quem tem obrigação de fazer PRADs?",
            "Existe algum afastamento para que eu possa terminar meus estudos?",
            "Que é responsável pelo licenciamento ambiental",
            "O que diz o art. 23 do regimento da SEINFRA?",
            "Qual a largura mínima de calçada?",
            "O que estabelece a Lei Municipal nº 123?",
            "Explique o DECRETO sobre acessibilidade.",
            "O que prevê o manual para a pavimentação?",
            "Qual a inclinação prevista no código de obras?",
            "Quais são os requisitos para aprovar um loteamento em Goiânia?",
            "Qual a altura máxima prevista?",
        )
        for pergunta in perguntas:
            with self.subTest(pergunta=pergunta):
                self.assertIs(so_normas(pergunta), True)

    def test_perguntas_para_o_caminho_completo(self):
        perguntas = (
            "Existe quantos processos de MP na caixa da gerest?",
            "Como está o 26.18.000003671-0?",
            "Quais processos estão parados há mais de 30 dias?",
            "Tem algum pedido do Ministério Público?",
            "Qual o prazo do processo do loteamento Jardim Planalto?",
            "m1042009",
            "liste os processos da GERCON",
            "O que a lei diz sobre este processo?",
            "Qual o decreto aplicável ao SEI nº 456?",
            "Qual norma se aplica a /p_123?",
            "Quais normas tratam do prazo vencido?",
            "Qual lei se aplica ao loteamento Jardim Planalto?",
            "O decreto trata da medição?",
            "O que o manual diz sobre o orçamento do João?",
            "Qual norma se aplica ao contrato nº 42?",
            "Qual norma se aplica à licitação n.º 22?",
            "O regimento diz algo sobre o pedido da SEMAD?",
            "Qual o decreto do MP?",
            "Qual norma se aplica aos meus pedidos?",
            "Qual a regra para o documento atribuído à GERAAM?",
            "Qual o regimento da DIRPPO?",
            "O que diz a lei sobre a situação do pedido?",
            "Qual lei orienta a tramitação?",
            "Qual a norma para o requerente?",
            "Tem alguma novidade?",
            "",
        )
        for pergunta in perguntas:
            with self.subTest(pergunta=pergunta):
                self.assertIs(so_normas(pergunta), False)


class TestFiltroParcial(unittest.TestCase):
    OCULTO = "25180000012345"
    MASCARA = "[processo não disponível]"

    def test_oculto_dividido_em_deltas(self):
        for deltas in (
            ("25.18.000", "001234-5"),
            ("25.18.", "000001234-", "5"),
            ("25", ".18.", "000", "001234-", "5"),
            ("25", ".", "18", ".", "000001234-5"),
        ):
            with self.subTest(deltas=deltas):
                filtro = FiltroParcial({self.OCULTO})
                filtro.adicionar("Veja ")
                for delta in deltas:
                    filtro.adicionar(delta)
                    self.assertEqual(filtro.seguro(), "Veja ")
                self.assertEqual(filtro.final(), f"Veja {self.MASCARA}")
                filtro.adicionar(" para detalhes.")
                esperado = f"Veja {self.MASCARA} para detalhes."
                self.assertEqual(filtro.seguro(), esperado)
                self.assertEqual(filtro.seguro(), esperado)
                self.assertEqual(filtro.final(), esperado)

    def test_oculto_com_e_sem_pontuacao(self):
        filtro = FiltroParcial({self.OCULTO})
        filtro.adicionar(f"SEI 25.18.000001234-5 ou {self.OCULTO} e 25_18/000001234_5.")
        self.assertEqual(
            filtro.final(), f"SEI {self.MASCARA} ou {self.MASCARA} e {self.MASCARA}."
        )

    def test_numero_visivel(self):
        filtro = FiltroParcial({self.OCULTO})
        texto = "Veja 25.18.000001234-6 ou 25180000012346 para detalhes."
        filtro.adicionar(texto)
        self.assertEqual(filtro.seguro(), texto)
        self.assertEqual(filtro.final(), texto)

    def test_texto_sem_numeros(self):
        filtro = FiltroParcial({self.OCULTO})
        texto = "Consulte o regimento.\n"
        filtro.adicionar(texto)
        self.assertEqual(filtro.seguro(), texto)
        self.assertEqual(filtro.final(), texto)

    def test_cauda_visivel(self):
        filtro = FiltroParcial({self.OCULTO})
        filtro.adicionar("Veja 26.18.")
        self.assertEqual(filtro.seguro(), "Veja ")
        filtro.adicionar("000003671-0")
        self.assertEqual(filtro.seguro(), "Veja ")
        filtro.adicionar(" para detalhes.")
        self.assertEqual(filtro.seguro(), "Veja 26.18.000003671-0 para detalhes.")

    def test_quebra_de_linha_e_fragmentos(self):
        filtro = FiltroParcial({self.OCULTO})
        filtro.adicionar("Veja 25.18.000\n")
        self.assertEqual(filtro.seguro(), "Veja ")
        filtro.adicionar("001234-5\n42 ou 25.18.0000 e 0001234-5.")
        prefixo = f"Veja {self.MASCARA}\n42 ou {self.MASCARA} e "
        self.assertEqual(filtro.seguro(), prefixo)
        self.assertEqual(filtro.final(), f"{prefixo}{self.MASCARA}.")

    def test_sem_ocultos(self):
        filtro = FiltroParcial(set())
        filtro.adicionar("Veja 25.18.")
        self.assertEqual(filtro.seguro(), "Veja ")
        self.assertEqual(filtro.final(), "Veja 25.18.")
