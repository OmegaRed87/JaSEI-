import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class BotTravasTests(unittest.TestCase):
    def test_espera_executa_na_unidade_gravada(self):
        vistas = []
        with U.usar("GERCON"):
            sei_bot.N.ESPERAS[4242] = {"acao": "prazo", "extra": "1", "ate": time.time() + 60}
        self.addCleanup(sei_bot.N.ESPERAS.pop, 4242, None)
        self.assertEqual(sei_bot.N.ESPERAS[4242]["unidade"], "GERCON")
        with patch.object(sei_bot.N, "chat_atual", return_value=4242), \
                patch.object(sei_bot.US, "unidades_do_chat", return_value=["GERCON", "GEREST"]), \
                patch.object(sei_bot.N, "enviar") as enviar, \
                patch.object(sei_bot.MN, "_responder_pergunta", side_effect=lambda t: vistas.append(U.ativa()) or True):
            with U.usar("GEREST"):
                self.assertTrue(sei_bot.MN.responder_pergunta("15 dias"))
        self.assertEqual(vistas, ["GERCON"])
        enviar.assert_not_called()

    def test_espera_recusa_unidade_revogada_sem_enviar_ao_telegram(self):
        with U.usar("GERCON"):
            sei_bot.N.ESPERAS[4242] = {"acao": "prazo", "extra": "1", "ate": time.time() + 60}
        self.addCleanup(sei_bot.N.ESPERAS.pop, 4242, None)
        with patch.object(sei_bot.N, "chat_atual", return_value=4242), \
                patch.object(sei_bot.US, "unidades_do_chat", return_value=["GEREST"]), \
                patch.object(sei_bot.N, "enviar") as enviar, \
                patch.object(sei_bot.MN, "_responder_pergunta") as responder:
            self.assertTrue(sei_bot.MN.responder_pergunta("15 dias"))
        responder.assert_not_called()
        self.assertNotIn(4242, sei_bot.N.ESPERAS)
        self.assertIn("O acesso à caixa desta ação mudou", enviar.call_args.args[0])

    def test_usuarios_duas_threads_nao_perdem_atualizacao(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "usuarios.json"
            arq.write_text(json.dumps({"usuarios": {"111": {"nome": "Ana", "nivel": "analista"}}}), encoding="utf-8")
            ler = sei_bot.US.ler_usuarios

            def lento():                      # alarga a janela ler→gravar para o teste ser determinístico
                r = ler()
                time.sleep(0.15)
                return r
            with patch.object(sei_bot.US, "ARQ_USUARIOS", arq), patch.object(sei_bot.US, "ler_usuarios", lento), \
                    patch.object(sei_bot.US, "cmd_usuarios"), patch.object(sei_bot.N, "enviar"), \
                    patch.object(sei_bot.N, "editar"):
                ts = [threading.Thread(target=sei_bot.US.tratar_botao_admin, args=a, daemon=True)
                      for a in (("uy", "111:GERCON", 1), ("uz", "111:ok", 1))]
                [t.start() for t in ts]
                for t in ts:
                    t.join(timeout=3)
                    self.assertFalse(t.is_alive())
                u = ler()["usuarios"]["111"]
        self.assertTrue(u.get("suspenso"))
        self.assertIn("GERCON", u["unidades"])

    def test_segundo_rodar_em_segundo_plano_recebe_ocupado(self):
        avisos = []
        try:
            with patch.object(sei_bot.N, "em_thread"), patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: avisos.append(t)):
                sei_bot.N.rodar_em_segundo_plano("varredura da caixa", ["true"], lambda *a: None)
                nome = sei_bot.N.tarefa.nome
                sei_bot.N.rodar_em_segundo_plano("outra", ["true"], lambda *a: None)
            self.assertIn("varredura da caixa", nome)
            self.assertEqual(sei_bot.N.tarefa.nome, nome)
            self.assertTrue(avisos and "Estou fazendo outra tarefa" in avisos[0])
        finally:
            sei_bot.N.tarefa.liberar()

    def test_nome_da_tarefa_traz_a_caixa(self):
        try:
            with U.usar("GERCON"):
                sei_bot.N.tarefa.nome = "varredura da caixa"
            self.assertEqual(sei_bot.N.tarefa.nome, "[GERCON] varredura da caixa")
        finally:
            sei_bot.N.tarefa.nome = ""

    def test_ocupar_so_uma_thread_ganha(self):
        t, ganhos = sei_bot.N.Tarefa(), []
        ts = [threading.Thread(target=lambda n=n: ganhos.append(t.ocupar(f"t{n}")), daemon=True) for n in range(8)]
        [x.start() for x in ts]
        for x in ts:
            x.join(timeout=3)
            self.assertFalse(x.is_alive())
        self.assertEqual(sum(ganhos), 1)
        self.assertTrue(t.ocupada())

    def test_arquivos_de_troca_por_unidade(self):
        with tempfile.TemporaryDirectory() as d, patch.object(U, "BASE", Path(d)):
            with U.usar("GERCON"):
                esperado = Path(d) / "unidades" / "GERCON" / "envios"
                self.assertEqual(U.raiz() / "envios", esperado)
                self.assertTrue(esperado.is_dir())
            self.assertEqual(U.raiz("GEREST") / "envios", Path(d) / "envios")


if __name__ == "__main__":
    unittest.main()
