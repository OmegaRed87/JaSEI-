import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sei_bot
import sei_unidades as U

US, N = sei_bot.US, sei_bot.N


class AcessoRestritoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        usuarios = {"usuarios": {
            "111": {"nome": "Ana", "nivel": "servidor"},
            "222": {"nome": "Bia", "nivel": "servidor", "lotacao": "GERCON"},
            "333": {"nome": "Caio", "nivel": "servidor", "lotacao": "GEREST"},
            "444": {"nome": "Dani", "nivel": "diretor", "lotacao": "DIRPPO"},
        }, "recusados": [], "convites": {}}
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps(usuarios), encoding="utf-8")
        self.patches = [patch.object(U, "BASE", self.base), patch.object(US, "ARQ_USUARIOS", arq),
                        patch.object(N, "CHAT_ID", 999)]
        self.chat_antes, self.nomes_antes = getattr(N.ATUAL, "chat", None), dict(N.NOMES)
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        N.ATUAL.chat = self.chat_antes                 # tratar_botao mexe no chat atual
        N.NOMES.clear()
        N.NOMES.update(self.nomes_antes)
        self.tmp.cleanup()

    def proc(self, restrito, unidades=None, sem_andamentos=False):
        pasta = self.base / "proc"
        pasta.mkdir(exist_ok=True)
        if unidades and not sem_andamentos:
            (pasta / "andamentos.txt").write_text("".join(
                f"14/09/2026 16:48 | {u} | m1 | texto\n" for u in unidades), encoding="utf-8")
        reg = {"acesso_restrito": "Restrito"} if restrito else {}
        mod = MagicMock()
        mod.carregar.return_value = (pasta, reg, {}, "")
        return patch.object(N, "modulo_resumo", return_value=mod)

    def test_publico_qualquer_chat(self):
        with self.proc(False):
            self.assertTrue(US.pode_ver_processo(111, "26180000036710"))

    def test_restrito_com_tramitacao_na_caixa(self):
        with self.proc(True, ["SEINFRA/GERCON"]):
            self.assertTrue(US.pode_ver_processo(222, "26180000036710"))

    def test_restrito_so_em_outra_unidade(self):
        with self.proc(True, ["SEINFRA/GAB"]):
            self.assertFalse(US.pode_ver_processo(333, "26180000036710"))

    def test_restrito_sem_andamentos(self):
        with self.proc(True, ["SEINFRA/GERCON"], sem_andamentos=True):
            self.assertFalse(US.pode_ver_processo(222, "26180000036710"))

    def test_diretor_pelas_gerencias(self):
        with self.proc(True, ["SEINFRA/GEREST"]):
            self.assertTrue(US.pode_ver_processo(444, "26180000036710"))

    def test_admin_sempre(self):
        with self.proc(True, ["SEINFRA/GAB"]):
            self.assertTrue(US.pode_ver_processo(999, "26180000036710"))

    def test_nao_coletado_passa(self):
        mod = MagicMock()
        mod.carregar.return_value = (None, {}, {}, "")
        with patch.object(N, "modulo_resumo", return_value=mod):
            self.assertTrue(US.pode_ver_processo(111, "26180000036710"))

    def test_erro_de_leitura_nega_restrito(self):
        with self.proc(True, ["SEINFRA/GERCON"]), patch.object(Path, "read_text", side_effect=OSError):
            self.assertFalse(US.pode_ver_processo(222, "26180000036710"))

    def test_botao_negado_nao_chama_analise(self):
        cq = {"id": "1", "data": "anl:26180000036710", "message": {"chat": {"id": 333}, "message_id": 5}}
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "api"), patch.object(N, "enviar") as env, \
                patch.object(sei_bot.RO, "AN") as an:
            sei_bot.RO.tratar_botao(cq)
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        an.assert_not_called()

    def test_cartao_negado(self):
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333):
            sei_bot.CM.enviar_cartao("26180000036710")
        env.assert_called_once_with(US.NEGADO_RESTRITO)
