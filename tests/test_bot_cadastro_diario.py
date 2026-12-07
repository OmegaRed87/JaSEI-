"""Cadastro de quem entra (17/11/2026): pelo convite pede o nome completo; no fim pergunta se quer a leitura do
Diário Oficial e, se sim, que outras palavras monitorar. O nome completo entra sozinho na lista."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


class CadastroDiarioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "estado").mkdir()
        arq = base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {}, "recusados": [], "convites": {}}), encoding="utf-8")
        self.enviados = []
        self.patches = [patch.object(U, "BASE", base), patch.object(sei_bot.N, "BASE", base),
                        patch.object(sei_bot.US, "ARQ_USUARIOS", arq), patch.object(sei_bot.N, "CHAT_ID", 999),
                        patch.object(sei_bot.N, "chat_atual", return_value=555),
                        patch.object(sei_bot.N, "editar"), patch.object(sei_bot.MN, "teclado_fixo", return_value=None),
                        patch.object(sei_bot.N, "enviar",
                                     side_effect=lambda t, chat=None, **k: self.enviados.append((chat, t, k))),
                        patch.object(sei_bot.N, "em_thread", side_effect=lambda f, *a, **k: self.threads.append((f, a)))]
        self.threads = []
        for p in self.patches:
            p.start()
        sei_bot.N.ESPERAS.pop(555, None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        sei_bot.N.ESPERAS.pop(555, None)
        self.tmp.cleanup()

    def u(self):
        return sei_bot.US.ler_usuarios()["usuarios"]["555"]

    def test_acesso_liberado_escapa_primeiro_nome(self):
        sei_bot.US.conceder(555, "servidor", "<b>Zé")
        _, texto, opcoes = self.enviados[0]
        self.assertIn("Acesso liberado, &lt;b&gt;Zé</b>", texto)
        self.assertTrue(opcoes["html"])
        self.assertEqual(self.u()["nome"], "<b>Zé")

    def test_convite_ate_as_palavras_monitoradas(self):
        sei_bot.US.conceder(555, "servidor", "Zé", por="convite")
        self.assertEqual(sei_bot.N.ESPERAS[555]["acao"], "cad_nome")
        for resposta in ("José da Silva", "SEINFRA/GEREST", "SEINFRA", "m1526723"):
            self.assertTrue(sei_bot.MN.responder_pergunta(resposta), resposta)
        self.assertEqual(self.u()["nome"], "José da Silva")
        botoes = [b["callback_data"] for c, t, k in self.enviados for l in (k.get("botoes") or {}).get("inline_keyboard", [])
                  for b in l]
        self.assertIn("dm:cad:s", botoes)
        sei_bot.D.tratar_botao_dom("dm", "cad:s", 1)
        self.assertTrue(self.u()["dom_auto"])
        self.assertNotIn("dom_pendente", self.u())
        sei_bot.MN.responder_pergunta("Corredor T-7; Residencial Olivier")
        pal = sei_bot.D.dom_palavras_de(555)
        for p in ("José da Silva", "Corredor T-7", "Residencial Olivier"):
            self.assertIn(p, pal)
        self.assertEqual([(f.__name__, a) for f, a in self.threads], [("boas_vindas", (555,))])   # vídeo + figurinha

    def test_pedido_aprovado_so_pergunta_o_diario_e_nao_quer(self):
        sei_bot.US.conceder(555, "servidor", "Ana Maria Souza", por="aprovado por você", gerencia="GEREST",
                            matricula="m1", orgao="SEINFRA")
        self.assertNotIn(555, sei_bot.N.ESPERAS)
        self.assertNotIn("nome_pendente", self.u())
        sei_bot.D.tratar_botao_dom("dm", "cad:n", 1)
        self.assertFalse(self.u()["dom_auto"])
        self.assertNotIn(555, sei_bot.N.ESPERAS)
        self.assertEqual([(f.__name__, a) for f, a in self.threads], [("boas_vindas", (555,))])

    def test_boas_vindas_manda_video_e_figurinha(self):
        import jasei.midia as MI
        with patch.object(MI, "enviar_video") as v, patch.object(MI, "enviar_figurinha") as f:
            MI.boas_vindas(555)
        self.assertEqual([c.args for c in v.call_args_list], [(555,), (555, "funcoes")])   # institucional + tutorial
        f.assert_called_once_with(555)

    def test_video_funcoes_tem_file_id_proprio(self):
        import jasei.midia as MI
        enviados = []
        with patch.object(MI, "_ler_cache", return_value={"video": "FID_INST", "video_funcoes": "FID_FUNC"}), \
                patch.object(MI.N, "api", side_effect=lambda m, d, **k: enviados.append(d) or {"ok": True}):
            self.assertTrue(MI.enviar_video(555, "funcoes"))
            self.assertTrue(MI.enviar_video(555))
        self.assertEqual([d["video"] for d in enviados], ["FID_FUNC", "FID_INST"])
        self.assertIn("funções", enviados[0]["caption"])
        self.assertIn("Conheça o Já SEI!", enviados[1]["caption"])
        self.assertTrue(all(len(d["caption"]) <= 1024 for d in enviados))   # limite de legenda do Telegram

    def test_ajuda_tem_botao_do_video_das_funcoes(self):
        import jasei.midia as MI
        from jasei import menu as MN
        dados = [b["callback_data"] for linha in MN.MENUS["ajuda"][1] for b in linha]
        self.assertIn("aj:video_funcoes", dados)
        with patch.object(MI, "enviar_video", return_value=True) as v, patch.object(MI.N, "chat_atual", return_value=555):
            MI.botao_video("funcoes")
        v.assert_called_once_with(555, "funcoes")

    def test_nome_retirado_nao_volta(self):
        sei_bot.US.conceder(555, "servidor", "Ana Maria Souza", por="aprovado por você", gerencia="GEREST",
                            matricula="m1", orgao="SEINFRA")
        pal = sei_bot.D.dom_palavras_de(555)
        sei_bot.D.dom_palavras("rm", str(pal.index("Ana Maria Souza") + 1), quieto=True)
        self.assertNotIn("Ana Maria Souza", sei_bot.D.dom_palavras_de(555))
        sei_bot.D.dom_palavras("add", "ana maria souza", quieto=True)
        self.assertIn("ana maria souza", sei_bot.D.dom_palavras_de(555))
        self.assertFalse(self.u()["dom_nome_fora"])


if __name__ == "__main__":
    unittest.main()
