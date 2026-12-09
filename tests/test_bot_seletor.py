import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U


def callbacks(botoes):
    return [x.get("callback_data") for linha in botoes["inline_keyboard"] for x in linha]


class SeletorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {
            "111": {"nome": "Ana", "nivel": "analista", "unidades": ["GEREST"]},
            "222": {"nome": "Chefe", "nivel": "gerente", "unidades": ["GERCON", "GEREST"]},
        }, "recusados": [], "convites": {}}), encoding="utf-8")
        self.enviados = []
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.US, "ARQ_USUARIOS", arq),
                        patch.object(sei_bot.N, "CHAT_ID", 999),
                        patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.enviados.append((t, k))),
                        patch.object(sei_bot.N, "editar", side_effect=lambda m, t, **k: self.enviados.append((t, k))),
                        patch.object(sei_bot.MN, "contar_caixa", return_value=7)]
        for p in self.patches:
            p.start()
        sei_bot.MN.ESCOLHEU_CAIXA.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def em(self, chat, f, *a, **k):
        with patch.object(sei_bot.N, "chat_atual", return_value=chat), \
             U.usar(sei_bot.US.unidade_ativa_de(chat)):
            return f(*a, **k)

    def test_escolhas_simultaneas_nao_se_perdem(self):
        import threading, time
        real = sei_bot.US._ler_unidades_ativas
        def lento():                       # abre a janela da corrida: ler, esperar, gravar
            d = real(); time.sleep(0.05); return d
        u = json.loads(sei_bot.US.ARQ_USUARIOS.read_text(encoding="utf-8"))
        u["usuarios"]["333"] = {"nome": "Bia", "nivel": "gerente", "unidades": ["GERCON", "GEREST"]}
        sei_bot.US.ARQ_USUARIOS.write_text(json.dumps(u), encoding="utf-8")
        with patch.object(sei_bot.US, "_ler_unidades_ativas", side_effect=lento):
            ts = [threading.Thread(target=sei_bot.US.definir_unidade_ativa, args=(c, "GERCON")) for c in (222, 333)]
            [t.start() for t in ts]; [t.join() for t in ts]
        d = sei_bot.US._ler_unidades_ativas()
        self.assertEqual((d.get("222"), d.get("333")), ("GERCON", "GERCON"))

    def test_seletor_lista_unidades_do_usuario(self):
        t = sei_bot.MN.teclado_seletor(222)
        self.assertEqual(callbacks(t), ["sx:GEREST", "sx:GERCON"])
        self.assertIn("💰 GERCON", t["inline_keyboard"][1][0]["text"])
        self.assertIn("7", t["inline_keyboard"][1][0]["text"])

    def test_inicio_multiunidade_mostra_seletor_primeiro(self):
        self.em(222, sei_bot.MN.mostrar_menu, "inicio")
        self.assertIn("sx:GERCON", callbacks(self.enviados[-1][1]["botoes"]))

    def test_escolher_unidade_abre_menu_com_marcador(self):
        self.em(222, sei_bot.MN.escolher_caixa, "GERCON", None)
        texto, k = self.enviados[-1]
        self.assertTrue(texto.startswith("📍 <b>💰 GERCON</b>"), texto[:40])
        self.assertNotIn("📍 Caixas", [x["text"] for l in k["botoes"]["keyboard"] for x in l])   # 29/11: mora no menu 📥 Caixa
        self.assertEqual(sei_bot.US.unidade_ativa_de(222), "GERCON")

    def test_teclado_fixo_tem_trocar_caixa_so_para_multiunidade(self):
        # 29/11 (dono): o 📍 Caixas saiu do teclado e mora no menu 📥 Caixa, só para quem tem mais de uma caixa
        rotulos = lambda chat: [x["text"] for l in sei_bot.MN.teclado_fixo(chat)["keyboard"] for x in l]
        self.assertNotIn("📍 Caixas", rotulos(222))
        def menu_caixa(chat):
            self.em(chat, sei_bot.MN.mostrar_menu, "caixa")
            return callbacks(self.enviados[-1][1]["botoes"])
        self.assertIn("sx:?", menu_caixa(222))
        self.assertNotIn("sx:?", menu_caixa(111))
        self.assertEqual(sei_bot.MN.botao_do_rotulo("📍 Caixas"), "sx:?")
        self.assertEqual(sei_bot.MN.ROTULOS_FIXOS["📍 trocar caixa"], "sx:?")
        self.assertEqual(sei_bot.MN.ROTULOS_FIXOS["🔁 trocar caixa"], "sx:?")   # teclado antigo

    def test_rotulo_antigo_do_teclado_vira_o_botao(self):
        with patch.object(sei_bot.RO, "tratar_botao") as tb, patch.object(sei_bot.RO, "tratar") as tr:
            self.em(111, sei_bot.MN.texto_livre, "⚙️ Varrer e analisar")
            self.assertEqual(tb.call_args[0][0]["data"], "aj:acoes")
            self.em(111, sei_bot.MN.texto_livre, "📈 Status")
            self.assertEqual(tr.call_args[0][0]["text"], "/status")

    def test_usuario_so_gerest_menu_inalterado(self):
        self.em(111, sei_bot.MN.mostrar_menu, "inicio")
        texto, k = self.enviados[-1]
        self.assertNotIn("📍", texto)
        self.assertNotIn("📍 Caixas", [x["text"] for l in sei_bot.MN.teclado_fixo(111)["keyboard"] for x in l])

    def test_cartao_de_outra_caixa_oferece_trabalhar_como(self):
        def cartao(numero, *, pode_ver=None, mostrar_modelo=True):
            achou = U.ativa() == "GEREST"
            return {"achou": achou, "digitos": "26180000014008", "texto": "cartão", "tem_analise": False}
        resumo = type("R", (), {"cartao_processo": staticmethod(cartao),
                                "achar_pasta": staticmethod(lambda n: U.ativa() == "GEREST" or None),
                                "formatar_numero": staticmethod(lambda n: n),
                                "carregar": staticmethod(lambda n: (None, {}, {}, ""))})
        sei_bot.US.definir_unidade_ativa(222, "GERCON")
        with patch.object(sei_bot.N, "modulo_resumo", return_value=resumo), \
             patch.object(sei_bot.SC, "procurar_no_sei") as procurar:
            self.em(222, sei_bot.CM.enviar_cartao, "26.18.000001400-8")
        procurar.assert_not_called()
        self.assertIn("tc:GEREST:26180000014008", callbacks(self.enviados[-1][1]["botoes"]))

    def test_tc_passa_para_a_unidade_do_cartao(self):   # revisão final: os botões do cartão seguem a unidade
        sei_bot.US.definir_unidade_ativa(222, "GERCON")
        visto = {}
        with patch.object(sei_bot.CM, "enviar_cartao", side_effect=lambda n, **k: visto.setdefault("u", U.ativa())):
            self.em(222, sei_bot.MN.trabalhar_como, "GEREST", "26180000014008")
        self.assertEqual(visto["u"], "GEREST")
        self.assertEqual(sei_bot.US.unidade_ativa_de(222), "GEREST")

    def test_caixa_mostra_marcador_para_multiunidade(self):
        resumo = type("R", (), {"caixa_pagina": staticmethod(lambda f, pg, eu=None, pode_ver=None: {"texto": "CAIXA", "pagina": 1,
                                                                                      "paginas": 1, "total": 0})})
        with patch.object(sei_bot.N, "modulo_resumo", return_value=resumo), patch.object(sei_bot.US, "quem_sou", return_value={}):
            self.em(222, sei_bot.CM.cmd_caixa, "/caixa")
            self.assertTrue(self.enviados[-1][0].startswith("📍 <b>📐 GEREST</b>"))
            self.em(111, sei_bot.CM.cmd_caixa, "/caixa")
            self.assertTrue(self.enviados[-1][0].startswith("CAIXA"))


if __name__ == "__main__":
    unittest.main()
