import sys
import types
import unittest

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa

U = "SEINFRA/GEREST"


def a(data, desc, unidade=U):
    return {"data": data, "unidade": unidade, "usuario": "m1526723", "descricao": desc}


class NotaAndamentoTests(unittest.TestCase):
    def test_processo_dobrado_vira_nota_da_saida(self):
        ands = [a("01/07/2026 14:49", "Conclusão do processo na unidade"),
                a("01/07/2026 14:49", "Processo dobrado, continuará sua tramitação pelo processo relacionado "
                                      "26.18.000001902-6."),
                a("01/07/2026 10:00", "Assinado Documento 11638599 (Despacho 466) por m1526723"),
                a("30/06/2026 09:00", "Processo recebido na unidade")]
        s = sei_caixa.detectar_saida(ands, U)
        self.assertEqual(s["acao"], "Concluído (fechado) na unidade")
        self.assertEqual(s["nota"], "Processo dobrado, continuará sua tramitação pelo processo relacionado "
                                    "26.18.000001902-6.")

    def test_andamentos_rotineiros_e_de_outra_unidade_nao_sao_nota(self):
        ands = [a("01/07/2026 14:49", "Processo remetido pela unidade SEINFRA/GEREST", "SEINFRA/DIRPPO"),
                a("01/07/2026 14:48", "Bloco 22743 disponibilizado para SEINFRA/DIRPPO"),
                a("01/07/2026 14:47", "Gerado documento público 11680355 (Despacho)"),
                a("01/07/2026 14:46", "Nota de outra unidade", "SEINFRA/DIRPPO")]
        self.assertEqual(sei_caixa.detectar_saida(ands, U)["nota"], "")

    def test_sem_saida_usa_andamento_mais_recente(self):
        ands = [a("02/07/2026 08:00", "Aguardando manifestação da AMMA, processo devolvido por e-mail"),
                a("01/07/2026 08:00", "Nota antiga, fora da janela")]
        self.assertEqual(sei_caixa.notas_andamento(ands, U),
                         "Aguardando manifestação da AMMA, processo devolvido por e-mail")


if __name__ == "__main__":
    unittest.main()
