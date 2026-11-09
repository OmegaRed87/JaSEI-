"""📐 Cartão do orçamento montado: todos os alertas agrupados, data-base e preços por regime das sugestões."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_orcamento as O
import sei_tabelas
from tests.test_orcamento_confiabilidade import planilha

ALERTAS = ([f"[onerado] Sem tabela local para T{i}.xlsx: na conferência vale o valor guardado no arquivo"
            for i in range(12)] +
           [f"[onerado] L. GAP!F{i}: o modelo tem fórmula em \"comp\"; valor do projeto (0) não escrito"
            for i in range(30, 44)] +
           ["[onerado] L. PAV linha 19: \"QUANT. CONFORME PROJETO\" era de outra obra — apagado (lançar o quantitativo "
            "do projetista)",
            "[onerado] L. REC.: 9 segmentos da planilha-modelo eram de outra obra — comprimentos zerados (lançar "
            "segmentos e soluções do projeto)",
            "[onerado] Premissas da planilha-modelo (não informadas no Já SEI!): prazo (meses) = 6"])


def resultado(pasta):
    return {"rev": 1, "obra": "Av. X", "total_onerado": 1.0, "total_desonerado": 1.0, "alertas": ALERTAS,
            "nao_coube": [], "planilhas": {"onerado": str(Path(pasta) / "onerado.xlsx")},
            "conferencia": {"onerado": {"erros": 1, "achados": [
                {"nivel": "info", "aba": "cobertura", "celula": "",
                 "texto": "R$ 5.481.755,22 (42,30 % do valor dos itens) sem preço de referência para conferir"},
                {"nivel": "erro", "aba": "GAP ", "celula": "J76", "texto": "item 4.6.7: parcial R$ 6.964,85 ≠ x"},
                *[{"nivel": "atenção", "aba": "REC", "celula": f"G{i}", "texto": f"item 3.{i}: quantidade 0.0"}
                  for i in range(1, 21)]]}}}


class AlertasTests(unittest.TestCase):
    def test_todos_os_alertas_agrupados_e_arquivo_com_a_lista(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = resultado(tmp)
            t = sei_bot.texto_orcamento("26.18.000000001-1", r)
            # o erro e as linhas zeradas/apagadas vêm antes das 14 células "não escrito" de mesmo peso
            for trecho in ("💰 <b>Preço e conta</b>", "📐 <b>Quantidade</b>", "parcial R$ 6.964,85",
                           "L. REC.: 9 segmentos", "QUANT. CONFORME PROJETO", "REC: 20 itens com quantidade zerada",
                           "42,30 %", "… e mais"):
                self.assertIn(trecho, t)
            self.assertEqual(t.count("Sem tabela local"), 0)            # 12 tabelas viram uma linha
            self.assertLess(len(t), 4000)
            enviados = []
            with patch.object(sei_bot, "enviar"), \
                    patch.object(sei_bot, "enviar_arquivo", side_effect=lambda a, leg="": enviados.append(a)):
                sei_bot._enviar_orcamento("26.18.000000001-1", r, {}, "2618000000011")
            texto = enviados[0].read_text(encoding="utf-8")
            self.assertEqual(texto.count("não escrito"), 14)
            self.assertIn("⚠️ Premissa (1)", texto)


class DataBaseTests(unittest.TestCase):
    def test_sugestoes_na_data_base_da_planilha(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, "onerado.xlsx", [("1", "SINAPI REF.", "95875", "T", 1, 1.0, False, "x")])
            with patch.object(sei_tabelas, "meses_no_indice", return_value=["2026-08", "2026-09"]):
                db = sei_bot.data_base_atual(arq)
        self.assertEqual(db["SINAPI"], "2026-08")                    # não a 2026-09 mais nova do índice
        self.assertEqual(db["SICRO"], "2026-07")
        self.assertEqual(db["GOINFRA_INFRA"], "2026-09")            # a planilha não declara GOINFRA

    def test_preco_desonerado_sem_referencia(self):
        idx = {"onerado": {"composicao": {"4805751": [62.32, "", ""]}},
               "desonerado": {"composicao": {"4805751": [62.32, "", ""]}}}          # índice antigo
        pedidos = []

        def ref(f, m):
            pedidos.append((f, m))
            return {**idx, "_mes": m}
        sug = {"itens_sugeridos": [{"descricao": "Escavação", "tabela": "SICRO REF.", "cod": "4805751",
                                    "situacao": "código conferido em SICRO 2026-07"}]}
        with patch.object(O, "referencias_padrao", return_value=(ref, None)):
            it = sei_bot._precos_por_regime(sug, {"SICRO": "2026-07"})["itens_sugeridos"][0]
        self.assertEqual(pedidos, [("SICRO", "2026-07")])
        self.assertEqual(it["preco_onerado"], 62.32)
        self.assertIsNone(it["preco_desonerado"])
        self.assertIn("sem referência desonerada", it["situacao"])
        self.assertIn("desonerado sem referência", sei_bot.texto_orcamento("x", {"rev": 1}, sug))


if __name__ == "__main__":
    unittest.main()
