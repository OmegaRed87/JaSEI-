import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U

ADMIN_VARIAS = ["📥 Caixa", "🔄 Atualizar", "⏳ Situação", "📰 Diário", "🔎 Buscar", "💬 Pergunte ao Já SEI!",
                "📍 Caixas", "🆕 Novo", "🔒 Admin", "▶️ Minha fila"]   # 29/11: Meus/Pendências/Novidades dentro da 📥 Caixa
ANTIGOS = {"📥 Caixa": "aj:caixa", "👤 Meus": "go:meus", "🗂️ Pendências": "go:painel", "🔄 Atualizar e analisar": "aj:acoes", "⏳ Status": "go:status",
           "📰 Diário Oficial": "/dom", "📊 Desempenho": "aj:estatisticas", "📍 Trocar caixa": "sx:?",
           "🆕 Novo processo": "np:inicio", "🔒 Administração": "aj:admin", "ℹ️ Ajuda": "aj:ajuda"}


class InicioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / "estado").mkdir()
        arq = base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {
            "111": {"nome": "Ana", "nivel": "analista", "lotacao": "GEREST"},
            "333": {"nome": "Adm", "nivel": "admin", "unidades": ["GERCON", "GEREST"]},
        }, "recusados": [], "convites": {}}), encoding="utf-8")
        self.env = []
        ps = [patch.object(U, "BASE", base), patch.object(sei_bot.US, "ARQ_USUARIOS", arq),
              patch.object(sei_bot.N, "CHAT_ID", 999),
              patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.env.append((t, k))),
              patch.object(sei_bot.N, "editar", side_effect=lambda m, t, **k: self.env.append((t, k))),
              patch.object(sei_bot.MN, "contar_caixa", return_value=7),
              patch.object(sei_bot.R, "linhas_afastamentos_inicio", return_value=""),
              patch.object(sei_bot.R, "linhas_pessoal_inicio", return_value="")]
        for p in ps:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        sei_bot.MN.ESCOLHEU_CAIXA.update({111, 333, "111", "333"})

    def em(self, chat, f, *a, **k):
        with patch.object(sei_bot.N, "chat_atual", return_value=chat):
            return f(*a, **k)

    def teclado(self, chat):
        return self.em(chat, sei_bot.MN.teclado_fixo)["keyboard"]

    def test_admin_com_varias_caixas_tem_linhas_de_3(self):
        t = self.teclado(333)
        self.assertEqual([[x["text"] for x in l] for l in t],
                         [ADMIN_VARIAS[0:3], ADMIN_VARIAS[3:6], ADMIN_VARIAS[6:9], ADMIN_VARIAS[9:]])
        # 2026-12-06.1: sem lugar no teclado 3×3, a Ajuda do administrador fica em 🔒 Sistema
        self.assertIn([sei_bot.N.b("ℹ️ Ajuda", "aj:sistema:ajuda")], sei_bot.MN.MENUS["sistema"][1])
        self.em(333, sei_bot.MN.mostrar_menu, "sistema:ajuda", 55)
        linhas = self.env[-1][1]["botoes"]["inline_keyboard"]
        self.assertEqual(linhas[-1], [sei_bot.N.b("◀️ Sistema", "aj:sistema"), sei_bot.N.b("🏠 Início", "aj:inicio")])
        self.assertFalse(self.em(111, sei_bot.US.permitido, "servidor", botao="aj:sistema:ajuda"))

    def test_servidor_so_tem_os_botoes_dele_em_linhas_de_ate_3(self):
        t = self.teclado(111)
        rot = [x["text"] for l in t for x in l]
        self.assertNotIn("🆕 Novo", rot)
        self.assertNotIn("📍 Caixas", rot)
        self.assertIn("📥 Caixa", rot)
        self.assertTrue(all(0 < len(l) <= 3 for l in t))
        self.assertTrue(all(len(l) == 3 for l in t[:-1]))

    def test_rotulo_novo_e_antigo_levam_ao_mesmo_destino(self):
        for rotulo, dado in ANTIGOS.items():
            with self.subTest(rotulo=rotulo):
                alvo = sei_bot.MN.botao_do_rotulo(rotulo) or sei_bot.MN.ROTULOS_FIXOS[rotulo.lower()]
                self.assertEqual(alvo, dado)
        for rotulo in ADMIN_VARIAS:
            self.assertTrue(sei_bot.MN.botao_do_rotulo(rotulo), rotulo)

    def test_inicio_novo_manda_so_texto_e_teclado_fixo(self):
        self.em(333, sei_bot.MN.mostrar_menu, "inicio")
        texto, k = self.env[-1]
        self.assertIn("keyboard", k["botoes"])
        self.assertNotIn("inline_keyboard", k["botoes"])
        self.assertIn("Use os botões do teclado", texto)

    def test_novidade_em_processo_acompanhado_aparece_no_texto_do_inicio(self):
        # antes o aviso ia como selo "(2)" no botão 📥 Caixa embaixo da mensagem; sem os botões, vai no texto
        acomp = {"processos": {"a": {"novos": 1}, "b": {"novos": 3}, "c": {}}}
        with patch.object(sei_bot.R, "ler_acomp", return_value=acomp):
            self.em(333, sei_bot.MN.mostrar_menu, "inicio")
        self.assertIn("2 processos acompanhados com novidade", self.env[-1][0])
        with patch.object(sei_bot.R, "ler_acomp", return_value={"processos": {"c": {}}}):
            self.em(333, sei_bot.MN.mostrar_menu, "inicio")
        self.assertNotIn("com novidade", self.env[-1][0])

    def test_inicio_editado_fica_sem_botoes(self):
        self.em(111, sei_bot.MN.mostrar_menu, "inicio", 55)
        self.assertEqual(self.env[-1][1]["botoes"], {"inline_keyboard": []})

    def test_outros_menus_continuam_com_botoes(self):
        self.em(111, sei_bot.MN.mostrar_menu, "caixa")
        self.assertIn("go:caixa", [x["callback_data"] for l in self.env[-1][1]["botoes"]["inline_keyboard"] for x in l])

    def test_saudacao_usa_corpo_do_texto_e_teclado_fixo(self):
        with patch.object(sei_bot.MN, "resumo_rapido", return_value=""), \
                patch.object(sei_bot.N, "chat_atual", return_value=111):
            self.assertTrue(sei_bot.MN.conversa("oi"))
        texto, k = self.env[-1]
        self.assertIn("Você também pode mandar", texto)
        self.assertIn("keyboard", k["botoes"])


if __name__ == "__main__":
    unittest.main()
