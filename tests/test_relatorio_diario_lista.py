import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sei_relatorio_diario as D


def numero(n):
    return f"26.18.{n:09d}-3"


def servidor(n):
    return {"processos": set(range(n)), "saidas": 1, "gerados": ["Despacho"] * 2,
            "assinados": 1, "externos": 0}


def gerar(chegadas, saidas, *, equipe=None, termos=(), pode_ver=None):
    fim = datetime(2026, 12, 3, 20)
    dados = {"chegadas": chegadas, "saidas": saidas, "por_servidor": equipe or {}, "termos": termos,
             "dias": [fim.date()], "nomes": {}, "aviso_coleta": "", "sobrestados": [], "retomados": [],
             "totais": {}, "atribuicoes": {}, "ausentes": []}
    with patch.object(D, "janela", return_value=({}, {"corte": fim})), patch.object(D, "dados", return_value=dados):
        msgs, _, _ = D.gerar(pdf=False, pode_ver=pode_ver)
    return msgs


class ListaTests(unittest.TestCase):
    def test_repetido_sai_uma_vez(self):
        b = D.lista("T", [{"n": 1}, {"n": 1}, {"n": 2}], lambda x: f"proc {x['n']}")
        self.assertEqual(len(b), 3)
        self.assertIn("🔁 2 vezes na janela", b[1])
        self.assertNotIn("vezes", b[2])

    def test_chegada_prioridade_pedido_e_confianca(self):
        x = {"numero": numero(1), "entrada": "reabertura", "prioridade": "alta", "atribuido": "Sim",
             "pedido": "Analisar <projeto>", "confianca": "média"}
        texto = D.linha_chegada(x)
        self.assertIn("\n🔴 Prioridade alta\n📥 Reaberto", texto)
        self.assertIn("📌 <b>Do que se trata</b>\n<i>Analisar &lt;projeto&gt;</i>", texto)
        self.assertIn("🎯 Confiança da análise: 🟡🟡⚪ média", texto)
        self.assertNotIn("Prioridade", D.linha_chegada({"numero": numero(1)}))

    def test_tres_mensagens_em_ordem(self):
        chegadas = [{"numero": numero(3669), "prioridade": "alta"}, {"numero": numero(2)}]
        saidas = [{"numero": numero(3), "resposta": {"nivel": "correta"}},
                  {"numero": numero(4), "resposta": {"nivel": "ressalvas", "ponto": "<ponto>"},
                   "documento_gerest": {"documento": "Despacho <1>", "atende": "em parte", "observacao": "Revisão"}}]
        (entrada, botoes_e), (saida, botoes_s), (equipe, botoes_p) = gerar(chegadas, saidas, equipe={"ana": servidor(2)})
        self.assertTrue(entrada.startswith("📊 <b>Relatório diário"))
        self.assertIn("📥 2 entradas · 📤 2 saídas", entrada)
        self.assertIn("Chegaram (2)", entrada)
        self.assertTrue(saida.startswith("📤 <b>Saíram (2)</b>\n✅ 1 correta · ⚠️ 1 com ressalva"))
        self.assertIn("📝 Despacho &lt;1&gt; · atende: em parte", saida)
        self.assertIn("🛠️ <b>O que foi feito</b>\n<i>Revisão</i>", saida)
        self.assertIn("<i>&lt;ponto&gt;</i>", saida)
        self.assertTrue(equipe.startswith("👥 <b>Atuação da equipe</b>"))
        self.assertEqual(botoes_e["inline_keyboard"][0][0]["text"], "🔴 0003669-3")
        self.assertEqual(botoes_s["inline_keyboard"][0][0]["callback_data"], f"pc:{D.R.so_digitos(numero(4))}")
        self.assertEqual(botoes_p, {"inline_keyboard": [[{"text": "🧮 Planilha", "callback_data": "go:planilha"}]]})

    def test_botoes_respeitam_recorte_divisao_e_limite(self):
        oculto = numero(2)
        chegadas = [{"numero": numero(1)}, {"numero": oculto}]
        termos = [{"numero": numero(i), "nome": "Termo", "data_final": date(2026, 12, 3)} for i in range(3, 40)]
        cortar = D.montar_mensagens
        with patch.object(D, "montar_mensagens", side_effect=lambda blocos: cortar(blocos, limite=1600)):
            msgs = gerar(chegadas, [], termos=termos, pode_ver=lambda n: n != oculto)
        self.assertEqual(len(msgs[0][1]["inline_keyboard"][0]), 1)
        tamanhos = []
        for texto, teclado in msgs[:-1]:
            linhas = teclado["inline_keyboard"]
            self.assertTrue(all(len(linha) <= 3 for linha in linhas))
            botoes = [botao for linha in linhas for botao in linha]
            tamanhos.append(len(botoes))
            self.assertLessEqual(len(botoes), 12)
            for botao in botoes:
                self.assertRegex(botao["callback_data"], r"^pc:[0-9]+$")
                self.assertIn(D.R.formatar_numero(botao["callback_data"][3:]), texto)
            self.assertNotIn(oculto, texto)
            self.assertFalse("Chegaram" in texto and "Aprovações" in texto)
        self.assertIn(12, tamanhos)

    def test_sem_saidas_pula_a_secao(self):
        msgs = gerar([{"numero": numero(1)}], [])
        self.assertEqual(len(msgs), 2)
        self.assertIn("/planilha", msgs[-1][0])

    def test_confianca_da_saida(self):
        for nivel, confianca in (("correta", "🟢🟢🟢 alta"), ("ressalvas", "🟡🟡⚪ média"),
                                  ("incorreta", "🔴⚪⚪ baixa"), ("nao_revisada", "⚪⚪⚪ ainda não avaliada"),
                                  ("sem_registro", "⚪⚪⚪ ainda não avaliada")):
            with self.subTest(nivel=nivel):
                x = {"numero": numero(1), "resposta": {"nivel": nivel},
                     "fonte_saida": "lista" if nivel == "sem_registro" else "historico"}
                self.assertTrue(D.linha_saida(x, {}).endswith(f"🎯 Confiança na saída: {confianca}"))

    def test_barra_da_equipe_eh_proporcional(self):
        msgs = gerar([], [], equipe={"ana": servidor(20), "beto": servidor(8), "caio": servidor(1)})
        texto = msgs[-1][0]
        for barra in ("🟦🟦🟦🟦🟦 <b>20 processos</b>", "🟦🟦▫️▫️▫️ <b>8 processos</b>", "🟦▫️▫️▫️▫️ <b>1 processo</b>"):
            self.assertIn(barra, texto)
        self.assertIn("📤 1 saída · 📝 2 docs · ✍️ 1 assinatura", texto)
        self.assertNotIn("📎", texto)


if __name__ == "__main__":
    unittest.main()
