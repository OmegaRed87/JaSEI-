import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_unidades as U

US = sei_bot.US


class FerramentasCaixaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        arq = Path(self.tmp.name) / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {}, "recusados": [], "convites": {}}), encoding="utf-8")
        self.patches = [patch.object(U, "BASE", Path(self.tmp.name)), patch.object(US, "ARQ_USUARIOS", arq),
                        patch.object(sei_bot.N, "CHAT_ID", 999)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def ok(self, sigla, botao, nivel="servidor"):
        with U.usar(sigla):
            return US.permitido(nivel, botao=botao)

    def test_gercon(self):
        self.assertFalse(self.ok("GERCON", "cc:26180000036710"))
        self.assertTrue(self.ok("GERCON", "op:ini:26180000036710"))
        self.assertTrue(self.ok("GERCON", "lp:26180000036710"))
        self.assertFalse(self.ok("GERCON", "mdc:26180000036710"))

    def test_ctr(self):
        self.assertFalse(self.ok("GERCON", "ctr:1"))
        self.assertTrue(self.ok("GEREST", "ctr:1"))

    def test_gerest(self):
        self.assertTrue(self.ok("GEREST", "cc:26180000036710"))
        self.assertFalse(self.ok("GEREST", "op:ok:26180000036710"))
        self.assertFalse(self.ok("GEREST", "mdc:26180000036710"))

    def test_geraam_e_dirppo(self):
        self.assertTrue(self.ok("GERAAM", "mdc:26180000036710"))
        for b in ("cc:1", "op:ini:1", "mdc:1"):
            self.assertFalse(self.ok("DIRPPO", b))
        for s in ("GEREST", "GERCON", "GERAAM", "DIRPPO"):
            self.assertTrue(self.ok(s, "anl:1"))

    def test_admin_tambem(self):
        self.assertFalse(self.ok("GEREST", "op:ini:1", "admin"))
        self.assertTrue(self.ok("GERCON", "op:ini:1", "admin"))

    def test_tem_ferramenta(self):
        self.assertTrue(US.tem_ferramenta("orcamento", "GERCON"))
        self.assertFalse(US.tem_ferramenta("orcamento", "XXXX"))

    def test_mais_acoes(self):
        import jasei.comandos as C

        def rotulos(sigla):
            with U.usar(sigla), patch.object(US, "nivel_de", return_value="admin"), \
                    patch.object(sei_bot.N, "chat_atual", return_value="1"):
                tec = C.botoes_mais_acoes("26180000036710", True, "", False)
            return [b["text"] for l in tec["inline_keyboard"] for b in l]
        self.assertNotIn("🧮 Conferir cálculos", rotulos("GERCON"))
        self.assertIn("📐 Orçar projeto", rotulos("GERCON"))
        self.assertNotIn("📐 Orçar projeto", rotulos("GEREST"))
        self.assertIn("📏 Conferir medição", rotulos("GERAAM"))
        self.assertNotIn("📏 Conferir medição", rotulos("GEREST"))

    def test_aviso_outra_caixa(self):
        with U.usar("GEREST"), patch.object(sei_bot.N, "enviar") as env, \
                patch.object(sei_bot.N, "chat_atual", return_value="999"):
            US.avisar_bloqueio("op:ini:1")
        self.assertIn("outra caixa", env.call_args[0][0])


class MedicaoTests(unittest.TestCase):
    def setUp(self):    # o roteador grava o chat atendido na thread; sem isto o chat 999 vaza para os testes seguintes
        self.addCleanup(setattr, sei_bot.N.ATUAL, "chat", getattr(sei_bot.N.ATUAL, "chat", None))

    def test_mostrar_medicao(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "medicao.json").write_text(json.dumps({"resumo": "Um item diverge.", "itens": [
                {"item": "Item 3.1 escavação", "situacao": "diverge",
                 "observacao": "acumulado 120 m³ > contratado 100 m³"}], "pendencias": []}), encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(sei_bot.N, "enviar") as env:
                sei_bot.AN.mostrar_medicao("26180000036710")
        txt = env.call_args[0][0]
        self.assertIn("Um item diverge.", txt)
        self.assertIn("❌ Item 3.1 escavação", txt)

    def test_roteador_mdc(self):
        with patch.object(sei_bot.AN, "conferir_medicao") as cm, patch.object(sei_bot.N, "api"), \
                patch.object(US, "nivel_de", return_value="admin"), patch.object(US, "permitido", return_value=True), \
                patch.object(US, "pode_ver_processo", return_value=True), \
                patch.object(US, "precisa_aprovacao", return_value=False), \
                patch.object(sei_bot.RT, "avisar_rotina_em_curso"):
            sei_bot.RO.tratar_botao({"id": "1", "data": "mdc:26180000036710", "from": {"id": 999},
                                     "message": {"chat": {"id": 999}, "message_id": 1}})
        cm.assert_called_once_with("26180000036710")
