import json
import tempfile
import unittest
import unittest.mock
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
        self.assertIn("🏗️ Orçar projeto", rotulos("GERCON"))
        self.assertNotIn("🏗️ Orçar projeto", rotulos("GEREST"))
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
        cm.assert_called_once_with("26180000036710", refazer=False)


class FerramentasPorTextoTests(unittest.TestCase):
    """Revisão final I3: /conferencia exige "projeto" e a planilha com legenda "conferir" exige "orcamento"."""
    tearDown = FerramentasCaixaTests.tearDown

    def setUp(self):
        FerramentasCaixaTests.setUp(self)
        self.addCleanup(setattr, sei_bot.N.ATUAL, "chat", getattr(sei_bot.N.ATUAL, "chat", None))

    def _mandar(self, sigla, msg):
        msg = {"chat": {"id": 999, "type": "private"}, "from": {"first_name": "X"}, "message_id": 1, **msg}
        with U.usar(sigla), patch.object(US, "unidade_ativa_de", return_value=sigla), \
                patch.object(sei_bot.N, "enviar") as env, patch.object(sei_bot.N, "em_thread") as th, \
                patch.object(sei_bot.RT, "avisar_rotina_em_curso"), patch.object(sei_bot.MN, "garantir_teclado"), \
                patch.object(sei_bot.N, "registrar"), patch.object(US, "pode_ver_processo", return_value=True):
            sei_bot.RO.tratar(msg)
        return env, th

    def test_conferencia_so_com_projeto(self):
        env, th = self._mandar("GERCON", {"text": "/conferencia 26.18.000003671-0"})
        th.assert_not_called()
        self.assertIn("outra caixa", env.call_args[0][0])
        env, th = self._mandar("GEREST", {"text": "/conferencia 26.18.000003671-0"})
        self.assertEqual(th.call_args[0][0], sei_bot.CM.enviar_relatorio_conferencia)

    def test_planilha_conferir_so_com_orcamento(self):
        doc = {"document": {"file_name": "orc.xlsx", "file_id": "f"}, "caption": "conferir"}
        env, th = self._mandar("GEREST", doc)
        th.assert_not_called()
        self.assertIn("outra caixa", env.call_args[0][0])
        env, th = self._mandar("GERCON", doc)
        self.assertEqual(th.call_args[0][0], sei_bot.G.conferir_planilha)


class MedicaoGuardadaTests(unittest.TestCase):
    setUp = MedicaoTests.setUp

    def test_medicao_guardada_nao_chama_o_claude(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "medicao.json").write_text("{}", encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(sei_bot.AN, "mostrar_medicao") as mm, patch.object(sei_bot.AN, "tarefa_claude") as tc:
                sei_bot.AN.conferir_medicao("26180000036710")
                mm.assert_called_once()
                tc.assert_not_called()
                sei_bot.AN.conferir_medicao("26180000036710", refazer=True)
                tc.assert_called_once()

    def test_medicao_vai_para_o_dia_seguinte(self):
        import sei_caixa
        self.assertIn(("medicao.json", "medicao.json"), sei_caixa.EXTRAS_DA_ANALISE)


class MedicoesAnterioresTests(unittest.TestCase):
    """2026-11-30.4: medição que não é a 1ª lê as anteriores (arquivo medicoes/ ou SEI) e fica guardada."""

    def test_busca_anteriores_confere_de_novo_e_guarda(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "medicao.json"
            arq.write_text(json.dumps({"resumo": "r", "itens": [], "pendencias": [], "contrato": "045/2025",
                                       "buscar": ["26.18.000001234-5", "26.18.000001234-5"]}), encoding="utf-8")
            painel, lidos = unittest.mock.MagicMock(), set()

            def rodar(cmd, **kw):
                lidos.update(cmd[2:])
                return unittest.mock.MagicMock(returncode=0)

            def segunda(numero, comando, arq_, painel_, *, contexto="", manual=False):
                self.assertIn("26.18.000001234-5", contexto)
                arq_.write_text(json.dumps({"resumo": "r2", "itens": [], "pendencias": [], "contrato": "045/2025",
                                            "buscar": []}), encoding="utf-8")
                return True, ""

            with patch.object(sei_bot.AN, "pasta_do_processo", side_effect=lambda n: Path(d) if n in lidos else None), \
                    patch.object(sei_bot.AN.subprocess, "run", side_effect=rodar) as run, \
                    patch.object(sei_bot.AN, "_executar_saida_avulsa", side_effect=segunda) as ex, \
                    patch.object(sei_bot.N, "verificar_sessao", return_value=0), \
                    patch.object(sei_bot.AN, "arquivo_medicoes", return_value=Path(d) / "medicoes"):
                self.assertEqual(sei_bot.AN.medicoes_anteriores("26.18.000003671-0", arq, painel), "")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args[0][0][2:], ["26.18.000001234-5"])
            ex.assert_called_once()
            guardada = json.loads((Path(d) / "medicoes" / "26180000036710.json").read_text(encoding="utf-8"))
            self.assertEqual((guardada["resumo"], guardada["processo"]), ("r2", "26.18.000003671-0"))
            self.assertNotIn("buscar", guardada)

    def test_sem_buscar_so_guarda(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "medicao.json"
            arq.write_text(json.dumps({"resumo": "r", "itens": [], "pendencias": []}), encoding="utf-8")
            with patch.object(sei_bot.AN.subprocess, "run") as run, \
                    patch.object(sei_bot.AN, "arquivo_medicoes", return_value=Path(d) / "m"):
                sei_bot.AN.medicoes_anteriores("26.18.000003671-0", arq, unittest.mock.MagicMock())
            run.assert_not_called()
            self.assertTrue((Path(d) / "m" / "26180000036710.json").exists())

    def test_cartao_mostra_total_e_orgao_de_origem(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "medicao.json").write_text(json.dumps({
                "resumo": "ok", "itens": [], "pendencias": [], "contrato": "045/2025", "orgao": "SEMAD",
                "totais": {"executado": "R$ 500,00", "a_executar": "R$ 300,00", "executado_pct": "62 %"},
                "anteriores": [{"medicao": "1ª", "onde": "medicoes/"}, {"medicao": "2ª", "onde": "não encontrada"}]}),
                encoding="utf-8")
            with patch.object(sei_bot.AN, "pasta_do_processo", return_value=Path(d)), \
                    patch.object(sei_bot.N, "enviar") as env:
                sei_bot.AN.mostrar_medicao("26180000036710")
        txt = env.call_args[0][0]
        self.assertIn("Executado R$ 500,00 (62 %) · falta R$ 300,00", txt)
        self.assertIn("Obra de SEMAD", txt)
        self.assertIn("2 medições anteriores na conta, 1 não encontrada", txt)
