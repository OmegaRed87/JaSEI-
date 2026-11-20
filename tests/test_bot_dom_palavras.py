"""📌 Palavras-chave do Diário Oficial: a lista é de cada usuário (dom_palavras_gravar grava no cadastro dele), então
todo nível tem de conseguir abrir, incluir e retirar as suas.

Até 11/11/2026 os botões "dmp:" estavam entre os do administrador: a tela do Diário Oficial mostrava "Suas
palavras-chave" a todos, mas o botão 📌 Palavras-chave (e o 📌 Virar palavra-chave da pesquisa) só aparecia para ele.
"""
import unittest
from unittest.mock import patch

import sei_bot


class PalavrasDoDiarioTests(unittest.TestCase):
    def test_todo_nivel_mexe_nas_proprias_palavras_chave(self):
        for nivel in list(sei_bot.US.NIVEIS) + ["admin"]:
            for botao in ("dmp:lista", "dmp:nova", "dmp:rm:1", "dmp:add:abc"):
                self.assertTrue(sei_bot.US.permitido(nivel, botao=botao), (nivel, botao))

    def test_botao_aparece_na_tela_de_quem_nao_e_administrador(self):
        with patch.object(sei_bot.US, "nivel_de", return_value="servidor"), \
                patch.object(sei_bot.US, "sem_caixa", return_value=False), \
                patch.object(sei_bot.N, "chat_atual", return_value=111):
            t = sei_bot.CM._filtrar([[sei_bot.N.b("📌 Palavras-chave", "dmp:lista")],
                                  [sei_bot.N.b("🔒 Administração", "aj:admin")]])
        self.assertEqual([x["callback_data"] for l in t["inline_keyboard"] for x in l], ["dmp:lista"])

    def test_lista_global_de_palavras_monitoradas_continua_do_administrador(self):
        self.assertFalse(sei_bot.US.permitido("servidor", comando="/palavras", texto="/palavras + obra"))
        self.assertTrue(sei_bot.US.permitido("servidor", comando="/palavras", texto="/palavras"))

    def test_nome_completo_entra_na_lista_de_cada_um(self):
        D = sei_bot.D
        self.assertEqual(D.com_nome({"nome": "Ana  Maria Souza"}, ["GEREST"]), ["GEREST", "Ana Maria Souza"])
        self.assertEqual(D.com_nome({"nome": "ana maria souza"}, ["Ana Maria Souza"]), ["Ana Maria Souza"])
        self.assertEqual(D.com_nome({"nome": "Ana"}, ["GEREST"]), ["GEREST"])
        self.assertEqual(D.com_nome({}, []), [])


if __name__ == "__main__":
    unittest.main()
