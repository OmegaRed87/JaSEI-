"""2026-11-28.1 (dono): enquanto o Chrome lê uma caixa, o Claude analisa a anterior; uma análise por vez."""
import threading
import time
import unittest
from unittest.mock import patch

import sei_bot


class CaixasEmParaleloTests(unittest.TestCase):
    def test_le_a_proxima_enquanto_analisa_a_anterior(self):
        linha = []
        analise_1 = threading.Event()
        trava = threading.Lock()

        def coleta(sigla):
            linha.append(("lê", sigla))
            if sigla == "GERCON":
                self.assertTrue(analise_1.wait(2), "a análise da 1ª caixa não começou durante a leitura da 2ª")
            return 0, None

        def analisa(sigla):
            self.assertTrue(trava.acquire(blocking=False), "duas análises ao mesmo tempo")
            try:
                linha.append(("analisa", sigla))
                if sigla == "DIRPPO":
                    analise_1.set()
                    time.sleep(0.2)
            finally:
                trava.release()

        with patch.object(sei_bot.N, "CHAT_ID", 0), \
                patch.object(sei_bot.CM, "unidades_coletadas", return_value=["GEREST", "DIRPPO", "GERCON"]), \
                patch.object(sei_bot.CM, "coletar_unidade", side_effect=coleta), \
                patch.object(sei_bot.CM, "analisar_novos_da_unidade", side_effect=analisa):
            sei_bot.CM.rotina_outras_unidades()
        self.assertIn(("analisa", "GERCON"), linha)                  # voltou só depois da última análise
        self.assertLess(linha.index(("analisa", "DIRPPO")), linha.index(("analisa", "GERCON")))

    def test_gerest_analisada_enquanto_le_as_outras(self):
        linha = []
        gerest = threading.Event()

        def coleta(sigla):
            linha.append(("lê", sigla))
            self.assertTrue(gerest.wait(2), "a GEREST não foi analisada durante a leitura")
            return 0, None

        def analisa(sigla):
            linha.append(("analisa", sigla))
            if sigla == "GEREST":
                gerest.set()

        with patch.object(sei_bot.N, "CHAT_ID", 0), \
                patch.object(sei_bot.CM, "unidades_coletadas", return_value=["GEREST", "DIRPPO"]), \
                patch.object(sei_bot.CM, "coletar_unidade", side_effect=coleta), \
                patch.object(sei_bot.CM, "analisar_novos_da_unidade", side_effect=analisa):
            sei_bot.CM.rotina_outras_unidades(com_padrao=True)
        self.assertEqual(("analisa", "GEREST"), next(x for x in linha if x[0] == "analisa"))
        self.assertIn(("analisa", "DIRPPO"), linha)

    def test_analise_ocupa_a_vaga_e_kill_para_a_leitura(self):
        nomes, lidas = [], []

        def analisa(sigla):
            nomes.append(sei_bot.N.tarefa.nome)

        def coleta(sigla):
            lidas.append(sigla)
            sei_bot.N.KILL["ativo"] = True               # 🛑 durante a 1ª leitura
            return 0, None
        with patch.object(sei_bot.N, "CHAT_ID", 0), patch.dict(sei_bot.N.KILL, ativo=False), \
                patch.object(sei_bot.CM, "unidades_coletadas", return_value=["DIRPPO", "GERCON"]), \
                patch.object(sei_bot.CM, "coletar_unidade", side_effect=coleta), \
                patch.object(sei_bot.CM, "analisar_novos_da_unidade", side_effect=analisa):
            sei_bot.N.KILL["ativo"] = False
            sei_bot.CM.rotina_outras_unidades(com_padrao=True)
        self.assertEqual(["DIRPPO"], lidas)                    # não abriu a GERCON depois do 🛑
        self.assertTrue(nomes and all("análise da caixa" in n for n in nomes), nomes)
        self.assertFalse(sei_bot.N.tarefa.ocupada())

    def test_sem_acesso_nao_analisa(self):
        with patch.object(sei_bot.N, "CHAT_ID", 0), patch.object(sei_bot.N, "enviar"), \
                patch.object(sei_bot.CM, "unidades_coletadas", return_value=["GERCON"]), \
                patch.object(sei_bot.CM, "coletar_unidade", return_value=(7, None)), \
                patch.object(sei_bot.CM, "analisar_novos_da_unidade") as analisa:
            sei_bot.CM.rotina_outras_unidades()
        analisa.assert_not_called()


if __name__ == "__main__":
    unittest.main()
