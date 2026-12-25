"""24/12/2026 (dono): a barra de progresso fica fixada enquanto roda, e só a mais recente."""
import gc
import io
import itertools
import tempfile
import unittest
import urllib.error
import weakref
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import nucleo as N, roteador as RO

CHAT = 111


class ProgressoFixado(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (base / "estado").mkdir()
        self.fixada, ids = [], itertools.count(1)

        def api(metodo, dados=None, **_):
            if metodo == "pinChatMessage":
                self.fixada.append(dados["message_id"])
            elif metodo == "unpinChatMessage":
                self.fixada.remove(dados["message_id"])
            return {"ok": True, "result": {}}

        for nome, opcoes in (("BASE", {"new": base}), ("PAINEIS", {"new": weakref.WeakValueDictionary()}),
                             ("chat_atual", {"return_value": CHAT}), ("editar", {"side_effect": lambda m, *a, **k: m}),
                             ("enviar", {"side_effect": lambda *a, **k: next(ids)})):
            self.enterContext(patch.object(N, nome, **opcoes))
        self.api = self.enterContext(patch.object(N, "api", side_effect=api))

    def painel(self, titulo):
        p = N.Painel(titulo)
        p.atualizar(0.1)
        return p

    def test_fixa_uma_vez_sem_som_e_solta_no_fim(self):
        p = self.painel("Varredura")
        p.atualizar(0.5, forcar=True)
        self.assertEqual([1], self.fixada)
        self.assertEqual(1, self.api.call_count)
        self.assertEqual("true", self.api.call_args.args[1]["disable_notification"])
        p.concluir("Pronto.")
        self.assertEqual([], self.fixada)

    def test_so_a_mais_recente_e_a_que_continua_volta(self):
        longa = self.painel("Varredura")
        curta = self.painel("Análise")
        self.assertEqual([2], self.fixada)
        curta.concluir("Pronto.")
        self.assertEqual([1], self.fixada)
        longa.concluir("Pronto.")
        self.assertEqual([], self.fixada)

    def test_quem_parou_sem_avisar_e_solto_na_conferencia(self):
        p = self.painel("Varredura")
        del p
        gc.collect()
        N.conferir_fixadas()
        self.assertEqual([], self.fixada)
        self.assertEqual({}, N._ler_fixadas())

    def test_falha_do_telegram_nao_para_a_tarefa(self):
        p = self.painel("Varredura")
        self.api.side_effect = OSError("sem conexão")
        p.concluir("Pronto.")
        self.assertEqual({str(CHAT): 1}, N._ler_fixadas())          # tenta soltar de novo na conferência
        self.api.side_effect = urllib.error.HTTPError("", 400, "message not found", {}, io.BytesIO())
        N.conferir_fixadas()
        self.assertEqual({}, N._ler_fixadas())

    def test_aviso_de_fixada_do_robo_e_apagado_e_nao_vira_pedido(self):
        with patch.object(RO, "tratar") as tratar:
            RO.atender_update({"message": {"message_id": 9, "chat": {"id": CHAT}, "from": {"is_bot": True},
                                           "pinned_message": {"message_id": 1}}})
        tratar.assert_not_called()
        self.assertEqual("deleteMessage", self.api.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
