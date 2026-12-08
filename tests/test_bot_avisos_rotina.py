import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class AvisosRotinaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {
            "111": {"nome": "Ana", "nivel": "analista", "unidades": ["GEREST"]},
            "222": {"nome": "Chefe", "nivel": "gerente", "unidades": ["GERCON", "GEREST"]},
            "333": {"nome": "Bia", "nivel": "analista", "unidades": ["GERCON"], "suspenso": True},
        }, "recusados": [], "convites": {}}), encoding="utf-8")
        self.enviados = []
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.N, "BASE", self.base),
                        patch.object(sei_bot.US, "ARQ_USUARIOS", arq), patch.object(sei_bot.N, "CHAT_ID", 999),
                        patch.object(sei_bot.N, "enviar",
                                     side_effect=lambda t, chat=None, **k: self.enviados.append((chat, t)))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_aviso_multiunidade_tem_prefixo(self):
        self.assertEqual(sei_bot.CM.prefixo_aviso(222, "GERCON"), "💰 GERCON · ")
        self.assertEqual(sei_bot.CM.prefixo_aviso(999, "GEREST"), "📐 GEREST · ")

    def test_aviso_so_gerest_sem_prefixo(self):
        self.assertEqual(sei_bot.CM.prefixo_aviso(111, "GEREST"), "")

    def test_aviso_vai_so_para_quem_tem_a_unidade(self):
        self.assertEqual(sorted(sei_bot.CM.destinatarios_da_unidade("GERCON")), [222, 999])
        self.assertEqual(sorted(sei_bot.CM.destinatarios_da_unidade("GEREST")), [111, 222, 999])

    def test_novidades_saem_com_prefixo_da_unidade(self):
        resumo = SimpleNamespace(novidades_mensagens=lambda c: ["🆕 2 processos novos"])
        with patch.object(sei_bot.N, "modulo_resumo", return_value=resumo), patch.object(sei_bot.time, "sleep"), \
             patch.object(sei_bot.N, "chat_atual", return_value=999), U.usar("GERCON"):
            sei_bot.CM.enviar_novidades()
        self.assertEqual(self.enviados[-1][1], "💰 GERCON · 🆕 2 processos novos")

    def test_unidades_coletadas_so_com_usuario(self):
        self.assertEqual(sei_bot.CM.unidades_coletadas(), list(U.perfis()))       # o administrador tem todas
        with patch.object(sei_bot.N, "CHAT_ID", 0):
            self.assertEqual(sei_bot.CM.unidades_coletadas(), ["GEREST", "GERCON"])

    def test_rotina_coleta_cada_unidade_no_seu_contexto(self):
        vistos = []

        def coleta(sigla, **kwargs):
            vistos.append((sigla, U.ativa()))
            return 0, None
        with patch.object(sei_bot.N, "CHAT_ID", 0), patch.object(sei_bot.CM, "coletar_unidade", side_effect=coleta), \
             patch.object(sei_bot.CM, "analisar_novos_da_unidade"):
            sei_bot.CM.rotina_outras_unidades(completa=True)
        self.assertEqual(vistos, [("GEREST", "GEREST"), ("GERCON", "GERCON")])

    def test_leitura_morta_por_sinal_nao_pula_as_proximas(self):
        vistos = []

        def coleta(sigla, **kwargs):
            vistos.append(sigla)
            return (-15 if sigla == "GEREST" else 0), None
        with patch.object(sei_bot.N, "CHAT_ID", 0), patch.object(sei_bot.CM, "coletar_unidade", side_effect=coleta), \
             patch.object(sei_bot.CM, "analisar_novos_da_unidade"):
            sei_bot.CM.rotina_outras_unidades(completa=True)
        self.assertEqual(vistos, ["GEREST", "GERCON"])

    def test_unidade_sem_acesso_avisa_uma_vez(self):
        with patch.object(sei_bot.N, "CHAT_ID", 0), patch.object(sei_bot.CM, "coletar_unidade", return_value=(7, None)), \
             patch.object(sei_bot.CM, "analisar_novos_da_unidade") as analisar:
            sei_bot.CM.rotina_outras_unidades(completa=True)
            sei_bot.CM.rotina_outras_unidades(completa=True)
        avisos = [t for c, t in self.enviados if "Sem acesso" in t and "GERCON" in t]
        self.assertEqual(len(avisos), 1)
        analisar.assert_not_called()

    def test_dom_palavras_seguem_unidades_do_leitor(self):
        u = sei_bot.US.ler_usuarios()["usuarios"]
        self.assertEqual(sei_bot.D.palavras_padrao_de(u["111"]), sei_bot.D.DOM_PALAVRAS_PADRAO)
        self.assertIn("GERCON", sei_bot.D.palavras_padrao_de(u["222"]))
        self.assertIn("GEREST", sei_bot.D.palavras_padrao_de(u["222"]))


if __name__ == "__main__":
    unittest.main()
