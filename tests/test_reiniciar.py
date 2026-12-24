"""Trava para reiniciar sem cortar análise (24/12/2026, dono)."""
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
from ferramentas import reiniciar
from jasei import nucleo as N, rotinas as RT


class ReiniciarTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.base / "estado").mkdir()
        self.trava = self.base / "estado" / "_reinicio.json"
        for nome, valor in (("BASE", self.base), ("tarefa", N.Tarefa()), ("analise_da_fila", N.Tarefa()),
                            ("analise_de_fundo", N.Tarefa()), ("analises_extras", (N.Tarefa(),)),
                            ("TRAVA_CLAUDE", threading.Lock()), ("KILL", {"ativo": False}), ("CHAMADAS_IA", [])):
            self.enterContext(patch.object(N, nome, valor))

    def travar(self, segundos=60):
        self.trava.write_text(json.dumps({"ate": time.time() + segundos}))

    def vez(self, tarefa):
        with N.usar_tarefa(tarefa), N.vez_do_claude(lambda: False, aguardar=False) as livre:
            return livre, len(N.CHAMADAS_IA)

    def test_segura_as_automaticas_e_deixa_o_pedido_da_pessoa(self):
        self.assertEqual((True, 1), self.vez(N.analises_extras[0]))
        self.assertEqual([], N.CHAMADAS_IA)
        self.travar()
        for vaga in (N.analises_extras[0], N.analise_de_fundo, N.analise_da_fila):
            self.assertEqual((False, 0), self.vez(vaga))
        self.assertEqual((True, 1), self.vez(N.tarefa))
        N.tarefa.grupo = "rotina"
        self.assertEqual((False, 0), self.vez(N.tarefa))

    def test_trava_vencida_ou_estragada_nao_prende_o_robo(self):
        self.travar(-1)
        self.assertFalse(N.reinicio_pedido())
        self.trava.write_text("{")
        self.assertFalse(N.reinicio_pedido())

    def test_partida_solta_a_trava_e_retoma_sem_perguntar(self):
        self.travar()
        with patch.object(RT, "arq_execucao", return_value=self.base / "nada"):
            ex, _ = RT.ler_interrupcao()
        self.assertTrue(ex["reinicio_combinado"])
        self.assertFalse(self.trava.exists())
        rot = {"em_curso": True, "etapa": "profundas", "ultima": f"noite {RT.AN.data_da_noite()}"}
        with (patch.dict(RT.ROTINA), patch.dict(RT.RETOMADA), patch.object(RT.AN, "dentro_da_rotina", return_value=True),
              patch.object(RT, "_restaurar_esperas_ia"), patch.object(N, "enviar") as enviar,
              patch.object(RT, "escolher_retomada") as escolher):
            RT.retomar_depois_de_reiniciar(ex, rot)
            escolher.assert_called_once_with("profundas")
            enviar.assert_not_called()

    def test_rotina_estendida_retoma_depois_das_sete(self):
        agora = datetime.now()
        noite = agora.date() - timedelta(days=1)
        extensao = self.base / "estado" / "_rotina_estendida.json"
        extensao.write_text(json.dumps({"noite": noite.isoformat(), "ate": (agora + timedelta(hours=3)).isoformat()}))
        rot = {"em_curso": True, "etapa": "varredura", "ultima": f"noite {noite}"}
        with (patch.dict(RT.ROTINA, em_curso=False, espera_ia=None), patch.dict(RT.RETOMADA),
              patch.object(RT.AN, "ARQ_ROTINA_ESTENDIDA", extensao), patch.object(RT, "_restaurar_esperas_ia"),
              patch.object(N, "no_intervalo", return_value=False), patch.object(RT, "escolher_retomada") as escolher):
            RT.retomar_depois_de_reiniciar({"reinicio_combinado": True}, rot)
            escolher.assert_called_once_with("varredura")
            parada = {"em_curso": False, "etapa": "interrompida", "parou_em": "varredura", "ultima": f"noite {noite}"}
            escolher.reset_mock()
            RT.ROTINA["em_curso"] = False
            RT.retomar_depois_de_reiniciar({"reinicio_combinado": {"ate": 1}}, parada)
            escolher.assert_not_called()
            RT.retomar_depois_de_reiniciar({"reinicio_combinado": {"ate": 1, "retomar_rotina": True}}, parada)
            escolher.assert_called_once_with("varredura")

    def test_espera_todas_terminarem_e_desiste_no_prazo(self):
        retrato = self.base / "estado" / "_execucao.json"
        fila = [(2, False), (0, True), (0, False), (1, False), (0, False), (0, False), (0, False)]
        voltas = []

        def dormir(_):
            voltas.append(1)
            chamadas, pedidos = fila[len(voltas) - 1]
            retrato.write_text(json.dumps({"chamadas_ia": chamadas, "pedidos": pedidos}))
            os.utime(retrato, ns=(len(voltas), len(voltas)))
        with patch("builtins.print"):
            self.assertTrue(reiniciar.esperar(retrato, 10, dormir, lambda: 0))
            self.assertEqual(7, len(voltas))
            self.assertFalse(reiniciar.esperar(retrato, 0, dormir, lambda: 1))


if __name__ == "__main__":
    unittest.main()
