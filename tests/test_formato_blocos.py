"""2026-11-26.6: mensagens em blocos (modelo do dono) — solicitante, paginação e envio longo."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_resumo as R  # noqa: E402

CASOS = {
    "Origem: SEDUC/GO. O ofício informa que a obra parou.": "SEDUC/GO",
    "Interessado: Construtora Alfa Ltda. Em 10/11/2026, a GEREST encaminhou os autos.": "Construtora Alfa Ltda",
    "Pedido original: A Prefeitura de Goiânia solicita reparo.": "Prefeitura de Goiânia",
    "Pedido original: Em 10/11/2026, a SEDUC pede vistoria.": "SEDUC",
    "Origem: Por meio do Ofício 12/2026, o Prefeito solicita análise.": "Prefeito",
    "Situação: O contrato aguarda aditivo.": "",
    "Objeto: A obra precisa de revisão estrutural.": "",
    "Interessado: Câmara Municipal (que cobra ações) solicita parecer.": "Câmara Municipal",
    "Despacho 1/2026: Processo criado pela própria GEREST em 13/08/2026": "Própria GEREST",
    "Despacho 9: Interessado: a Secretaria Extraordinária de Regularização Fundiária (SERFUN) quer regularizar":
        "Secretaria Extraordinária de Regularização Fundiária (SERFUN)",
    "X: Interessado: Ester Mary Garcêz de Mendonça, por seus advogados, requereu em 15/08": "Ester Mary Garcêz de Mendonça",
    "Memorando 13/2026 (11740396), de 08/10/2026: A GERSOE (fiscal do contrato 061/2026) pede apoio": "GERSOE",
    "Despacho 120/2026: Pedido original: em 17/05/2023 o Secretário Executivo da SEINFRA (Despacho 3/2023, 1715396) "
    "pediu que": "Secretário Executivo da SEINFRA",
    "Reparo de galeria. Anexos.": "",
}


class Solicitante(unittest.TestCase):
    def test_casos(self):
        for texto, esperado in CASOS.items():
            with self.subTest(texto=texto):
                self.assertEqual(R.solicitante_do_pedido(texto), esperado)

    def test_projeto_mostra_empreendimento(self):
        b = R.bloco_id("26.18.000003865-9", "Análise/aprovação de projeto", "Protocolo de projetos - Fazenda Santa Rita",
                       "Interessado: a Fulano Ltda quer aprovar")
        self.assertIn("\n<b>Fazenda Santa Rita</b>", b)
        self.assertNotIn("🙋", b)

    def test_outro_pedido_mostra_quem_pediu(self):
        b = R.bloco_id("26.18.000003865-9", "Manifestação técnica / informação", "Ofício 3 - Rua X",
                       "Despacho 1: Interessado: a SME/GERAMR quer a conclusão")
        self.assertIn("💬 Manifestação técnica - Ofício 3 - Rua X", b)
        self.assertTrue(b.endswith("🙋 <b>SME/GERAMR</b>"))


class Paginas(unittest.TestCase):
    def test_paginar_por_tamanho(self):
        self.assertEqual(R.paginar_por_tamanho(["x" * 100] * 20), [(0, 8), (8, 16), (16, 20)])
        self.assertEqual(R.paginar_por_tamanho(["x" * 2000] * 3), [(0, 1), (1, 2), (2, 3)])
        self.assertEqual(R.paginar_por_tamanho([]), [])


if __name__ == "__main__":
    unittest.main()


class Abreviar(unittest.TestCase):
    def test_so_abrevia_o_que_passa_da_linha(self):
        self.assertEqual(R.abreviar("Sec. curta"), "Sec. curta")
        self.assertEqual(R.abreviar("Gerência de Acompanhamento e Manutenção da Rede Física da SME"),
                         "Ger. de Acomp. e Manut. da Rede Física da SME")
        self.assertEqual(R.abreviar("Secretaria Extraordinária de Regularização Fundiária (SERFUN)"),
                         "Sec. Extraord. de Regularização Fundiária (SERFUN)")
        self.assertEqual(R.abreviar("Maria Aparecida Jardim de Oliveira - Consultoria"),
                         "Maria Aparecida Jardim de Oliveira - Consultoria")      # nome próprio não se abrevia
        self.assertEqual(R.abreviar("Construtora Horizonte Azul Empreendimentos e Participações (SPE)", sigla=True),
                         "Construtora Horizonte Azul Empreend. e Participações (SPE)")   # SPE não é órgão
        self.assertEqual(R.abreviar("SECRETARIA MUNICIPAL DE INFRAESTRUTURA E HABITAÇÃO DO MUNICÍPIO"),
                         "SEC. MUN. DE INFRAESTR. E HABITAÇÃO DO MUNICÍPIO")

    def test_especificacao_repetida(self):
        self.assertTrue(R.repete_quem("Ester Mary", "ESTER MARY / (62) 98641-0858"))
        self.assertFalse(R.repete_quem("SEINFRA", "Reforma da sede da SEINFRA"))

    def test_andamento_curto(self):
        self.assertEqual(R.andamento_breve({"descricao": "Processo recebido na unidade", "data": "26/11/2026 07:32",
                                            "unidade": "SEINFRA/GEREST"}), "Recebido na unidade · 26/11 07:32 · GEREST")
        self.assertEqual(R.andamento_breve({"descricao": "Processo atribuído para a servidora Ana"}),
                         "Atribuído a servidora Ana")
        self.assertEqual(R.andamento_breve({"descricao": "Processo nº 1 anexado"}), "Processo nº 1 anexado")


class PreviaDoLink(unittest.TestCase):
    def test_sem_previa_quando_ha_link_do_robo(self):
        from unittest.mock import patch
        import jasei.nucleo as N
        with patch.object(N, "api", return_value={"result": {"message_id": 1}}) as api, \
             patch.object(N, "com_assunto", side_effect=lambda t, *a, **k: t):
            N.enviar('<a href="https://t.me/jasei_bot?start=p_1"><b>1</b></a>', chat=1, html=True)
        self.assertIn("is_disabled", api.call_args.args[1]["link_preview_options"])


class TecladoCaixa(unittest.TestCase):
    def test_principal_enxuto_e_submenu_de_filtros(self):
        import jasei.comandos as CM
        t = CM.teclado_caixa("@alta", 3, 52, ["26.18.000003866-7"])["inline_keyboard"]
        textos = [b["text"] for linha in t for b in linha]
        self.assertIn("👁️ Analisar 3866-7", textos)
        self.assertIn("✖️ Limpar: Alta", textos)
        self.assertIn("🎛️ Filtros", textos)
        self.assertNotIn("🔴 Alta", textos)                     # filtros só no submenu
        self.assertLessEqual(len(t), 5)
        m = CM.teclado_caixa("@alta", 3, 52, menu_filtros=True)["inline_keyboard"]
        dados = [b["callback_data"] for linha in m for b in linha]
        self.assertEqual(len([d for d in dados if d.startswith("cx:1:@")]), 12)   # 13 filtros, o ativo desliga
        self.assertIn("cx:3:@alta", dados)                     # voltar à mesma página


class CaixaNoModeloDeEntrada(unittest.TestCase):
    """04/12/2026 (dono): item da caixa como a entrada do relatório das chefias; botão com o nome."""

    def test_blocos_e_nome(self):
        v = {"Processo": "26.18.000003866-7", "Classificação": "Análise/aprovação de projeto",
             "_espec": "Protocolo de projetos - Estrela D alva", "_prio": "baixa", "_conf": "média",
             "_pedido": "Interessado: a SPE Estrela pede a aprovação do projeto.", "_dias": 9}
        texto = R.linha_da_lista(v)
        blocos = texto.split("\n\n")
        self.assertIn("26.18.000003866-7", blocos[0])
        self.assertIn("🟢 Prioridade baixa", blocos[2])
        self.assertEqual(blocos[-2], "📌 <b>Do que se trata</b>\n<i>Interessado: a SPE Estrela pede a aprovação do projeto.</i>")
        self.assertEqual(blocos[-1], "🎯 Confiança da análise: 🟡🟡⚪ média")
        self.assertEqual(R.nome_botao(v["Processo"], v["Classificação"], v["_espec"], v["_pedido"]), "Estrela D alva")
        self.assertEqual(R.nome_botao("26.18.000000001-1", "Outros", "", "Interessado: Servidora Ana Lima pede férias."),
                         "Ana Lima")
