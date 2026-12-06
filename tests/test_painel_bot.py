import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_painel_acesso as A


class PainelBotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        arq = base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {
            "111": {"nome": "Ana", "nivel": "servidor"},
            "222": {"nome": "Obs", "nivel": "observador"}}, "recusados": [], "convites": {}}), encoding="utf-8")
        self.env = []
        ps = [patch.object(A, "PASTA", base / "painel"), patch.object(A, "ARQ_ACESSOS", base / "acessos.jsonl"),
              patch.object(sei_bot.US, "ARQ_USUARIOS", arq), patch.object(sei_bot.N, "CHAT_ID", 999),
              patch.object(sei_bot.N, "api"),
              patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.env.append((t, k))),
              patch.object(sei_bot.N, "editar", side_effect=lambda m, t, **k: self.env.append((t, k)))]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(sei_bot.N.ESPERAS.clear)
        sei_bot.N.ATUAL.chat = 999

    def textos(self):
        return "\n".join(t for t, _ in self.env)

    def test_botao_e_comando_so_admin(self):
        self.assertTrue(any(b.startswith("pg:") for b in sei_bot.US.BOTOES_ADMIN))
        self.assertFalse(sei_bot.US.permitido("servidor", botao="pg:acessos"))
        self.assertFalse(sei_bot.US.permitido("servidor", comando="/painel"))
        self.assertTrue(sei_bot.US.permitido("admin", botao="pg:acessos"))

    def test_pn_da_minuta_segue_livre_para_servidor(self):
        self.assertTrue(sei_bot.US.permitido("servidor", botao="pn:abc123:seguir"))

    def test_botao_forjado_recusado(self):
        with patch.object(sei_bot.US, "avisar_bloqueio") as av, patch.object(A, "criar_convite") as cc:
            sei_bot.RO.tratar_botao({"id": "1", "data": "pg:novo:prefeito",
                                     "message": {"chat": {"id": 222}, "message_id": 5}})
        av.assert_called_once()
        cc.assert_not_called()

    def test_tela_sem_endereco(self):
        with patch.object(A, "ENDERECO_PUBLICO", ""):
            sei_bot.US.cmd_painel()
        self.assertIn("ainda não foi publicado", self.textos())

    def test_novo_pergunta_nome_e_cria_convite(self):
        with patch.object(A, "ENDERECO_PUBLICO", "https://x.ts.net"):
            sei_bot.US.tratar_botao_painel("novo:prefeito", 5)
            esp = sei_bot.N.ESPERAS.get(999)
            self.assertEqual(esp["acao"], "painel_nome")
            self.assertEqual(esp["extra"], "prefeito")
            self.assertTrue(sei_bot.MN.responder_pergunta("João <b>"))
        txt = self.textos()
        self.assertIn("https://x.ts.net/painel/convite?t=", txt)
        self.assertIn("7 dias", txt)
        self.assertEqual(len(A.convites()), 1)
        self.assertEqual(A.convites()[0]["nome"], "João <b>")
        self.assertNotIn("João <b>", txt)   # escapado

    def test_tela_nao_lista_convite_vencido(self):
        from datetime import datetime, timedelta
        A.criar_convite("Velho", "prefeito", dias=1, agora=datetime.now() - timedelta(days=3))
        A.criar_convite("Novo", "secretario")
        sei_bot.US.cmd_painel()
        self.assertNotIn("Velho", self.textos())
        self.assertIn("Novo", self.textos())

    def test_convite_sem_endereco_mostra_so_o_caminho(self):
        with patch.object(A, "ENDERECO_PUBLICO", ""):
            sei_bot.US.criar_convite_painel("secretario", "Maria")
        self.assertIn("/painel/convite?t=", self.textos())
        self.assertIn("depois da publicação", self.textos())

    def test_revogar_so_depois_de_confirmar(self):
        ident = A.criar_convite("Zé", "prefeito")["id"]
        sei_bot.US.tratar_botao_painel(f"rev:{ident}", 5)
        self.assertFalse(A.convites()[0]["revogado"])
        confirmar, voltar = self.env[-1][1]["botoes"]["inline_keyboard"][0]
        self.assertEqual(voltar["callback_data"], "pg:acessos")
        self.assertLessEqual(len(confirmar["callback_data"].encode()), 64)
        sei_bot.US.tratar_botao_painel(confirmar["callback_data"][3:], 5)
        self.assertTrue(A.convites()[0]["revogado"])
        self.assertTrue(self.env[-1][0].startswith("✖️ Convite de Zé revogado."))

    def test_cancelar_novo_convite_volta_ao_painel(self):
        sei_bot.US.tratar_botao_painel("novo:prefeito", 5)
        cancelar = self.env[-1][1]["botoes"]["inline_keyboard"][0][0]
        sei_bot.US.tratar_botao_painel(cancelar["callback_data"][3:], 5)
        self.assertNotIn(999, sei_bot.N.ESPERAS)
        self.assertIn("Painel do gestor", self.env[-1][0])
        self.assertEqual(A.convites(), [])

    def test_acessos_ultimos_10_defensivo(self):
        sei_bot.US.tratar_botao_painel("acessos", 5)   # arquivo ausente
        arq = A.ARQ_ACESSOS
        linhas = [json.dumps({"t": f"2026-11-16T10:{i:02d}:00", "quem": "<i>x</i>", "acao": "entrou", "unidade": "GEREST"})
                  for i in range(12)]
        arq.write_text("\n".join(linhas[:5] + ["lixo{"] + linhas[5:]) + "\n", encoding="utf-8")
        self.env.clear()
        sei_bot.US.tratar_botao_painel("acessos", 5)
        txt = self.textos()
        self.assertEqual(txt.count("&lt;i&gt;x"), 10)
        self.assertIn("10:11", txt)
        self.assertNotIn("10:01", txt)


    def botoes_de(self, menu):
        return [b["callback_data"] for l in sei_bot.MN.MENUS[menu][1] for b in l]

    def test_botao_painel_nas_telas(self):
        self.assertIn("pg:meu", self.botoes_de("ajuda"))
        self.assertIn("pg:acessos", self.botoes_de("sistema"))
        with patch.object(A, "ENDERECO_PUBLICO", ""):
            sei_bot.US.cmd_painel()
        self.assertIn("pg:meu", json.dumps(self.env[-1][1]["botoes"]))

    def test_pg_meu_liberado_e_o_resto_so_admin(self):
        P = sei_bot.US.permitido
        for nivel in ("admin", "diretor", "gerente", "servidor", "observador", "completo", "consulta"):
            self.assertTrue(P(nivel, botao="pg:meu"), nivel)
        self.assertFalse(P("observador", botao="pg:novo:prefeito"))
        self.assertFalse(P("servidor", botao="pg:acessos"))
        self.assertFalse(P("observador", botao="pg:rev:abc"))
        self.assertFalse(P("", botao="pg:meu"))

    def test_pg_meu_envia_link(self):
        sei_bot.US.ler_usuarios()
        d = json.loads(sei_bot.US.ARQ_USUARIOS.read_text())
        d["usuarios"]["222"]["matricula"] = "m222"
        d["usuarios"]["222"]["lotacao"] = "GEREST"   # sem lotação o usuário não tem caixa (2026-11-20)
        sei_bot.US.ARQ_USUARIOS.write_text(json.dumps(d))
        sei_bot.N.ATUAL.chat = 222
        self.addCleanup(setattr, sei_bot.N.ATUAL, "chat", 999)
        with patch.object(A, "ENDERECO_PUBLICO", "https://x.ts.net/"), patch.object(A, "ARQ_USUARIOS", sei_bot.US.ARQ_USUARIOS), \
                patch.object(A, "ARQ_TELEGRAM", Path(self.tmp.name) / "nao.json"):
            sei_bot.RO.tratar_botao({"id": "1", "data": "pg:meu", "message": {"chat": {"id": 222}, "message_id": 5}})
        txt, k = self.env[-1]
        self.assertIn("📊 <b>Painel do Já SEI!</b>", txt)
        self.assertNotIn("entrar?t=", txt)                        # o link vai no botão, não no texto (agy U9)
        self.assertIn("https://x.ts.net/painel/entrar?t=", k["botoes"]["inline_keyboard"][0][0]["url"])
        self.assertIn("vale por 5 min e só uma vez", txt)
        self.assertIn("Não encaminhe", txt)
        self.assertIs(k["previa"], False)

    def test_pg_meu_sem_matricula_limite_e_sem_endereco(self):
        with patch.object(A, "ENDERECO_PUBLICO", "https://x.ts.net"):
            sei_bot.US.tratar_botao_painel("meu", 5)   # chat 999 sem cadastro
            self.assertIn("Sua matrícula não está no cadastro do Já SEI! Peça ao administrador para incluí-la.", self.textos())
            with patch.object(A, "criar_link_direto", return_value={"situacao": "limite", "token": None}):
                sei_bot.US.tratar_botao_painel("meu", 5)
            self.assertIn("Você pediu muitos links nesta hora. Tente de novo mais tarde.", self.textos())
        with patch.object(A, "ENDERECO_PUBLICO", ""):
            sei_bot.US.tratar_botao_painel("meu", 5)
        self.assertIn("O painel ainda não foi publicado.", self.textos())


if __name__ == "__main__":
    unittest.main()
