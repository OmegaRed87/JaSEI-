import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from jasei import contas_claude as CC, pensar as PJ


CHAT = 125
DIGITOS = "26180000000010"
UNIDADE = "GERCON"
AGORA = datetime(2026, 12, 1, 14)


class PensarCota(unittest.TestCase):
    def setUp(self):
        relogio = self.enterContext(patch.object(PJ, "datetime", wraps=datetime))
        relogio.now.return_value = AGORA
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.caminho = self.raiz / "estado/pensar/_pendentes.json"
        self.enterContext(PJ.sei_unidades.usar(UNIDADE))
        self.enterContext(patch.object(PJ.sei_unidades, "raiz", return_value=self.raiz))
        self.enterContext(patch.object(PJ.sei_unidades, "perfis", return_value={UNIDADE: {}}))
        self.enterContext(patch.dict(PJ.N.ESPERAS, {CHAT: dict(
            acao="pensar", extra=DIGITOS, unidade=UNIDADE, ate=PJ.time.time() + 60)}, clear=True))
        self.enterContext(patch.dict(PJ.RODANDO, clear=True))
        self.enterContext(patch.dict(PJ.BUFFER, clear=True))
        self.enterContext(patch.dict(PJ.N.KILL, ativo=False))
        self.enterContext(patch.dict(vars(PJ.N.ATUAL), chat=CHAT))
        self.enterContext(patch.object(PJ.US, "nivel_de", return_value="servidor"))
        self.enterContext(patch.object(PJ.US, "unidades_do_chat", return_value=[UNIDADE]))
        self.acesso = self.enterContext(patch.object(PJ.US, "pode_ver_processo", return_value=True))
        self.cota = self.enterContext(patch.object(PJ.AN, "escolher_slot_avulso", return_value="conta1"))
        self.enterContext(patch.object(PJ.Q, "custo_previsto", return_value=1))
        self.enterContext(patch.object(PJ.Q, "pausa_semanal", return_value=False))
        self.enviar = self.enterContext(patch.object(PJ.N, "enviar"))
        self.ocupada = self.enterContext(patch.object(PJ.N.tarefa, "ocupada", return_value=False))
        self.ocupar = self.enterContext(patch.object(PJ.N.tarefa, "ocupar", return_value=True))
        self.enterContext(patch.object(PJ.N.tarefa, "liberar"))
        self.enterContext(patch.object(PJ.AN, "achar_claude", return_value="claude-falso"))
        self.enterContext(patch.object(PJ.AN, "pasta_do_processo", return_value=self.raiz))
        self.responder = self.enterContext(patch.object(PJ, "_responder_turno"))
        self.enterContext(patch.multiple(PJ.FP, pendentes=[], reserva=None, worker=None))
        self.enterContext(patch.object(PJ.FP, "_gravar"))
        self.enterContext(patch.object(PJ.FP, "_livre", return_value=True))

    def pendente(self, quando=AGORA):
        PJ.N._gravar_json_atomico(self.caminho, [
            dict(chat=CHAT, digitos=DIGITOS, unidade=UNIDADE, texto="primeira", em=quando.isoformat())
        ])

    def ler(self):
        return json.loads(self.caminho.read_text())

    def test_horario_a_noite_e_amanha_7h(self):
        self.assertEqual(PJ.horario_de_volta(AGORA.replace(hour=23)), "amanhã às 7h")
        self.assertEqual(PJ.horario_de_volta(AGORA.replace(hour=3)), "às 7h")

    def test_horario_de_dia_e_a_virada_mais_proxima_entre_contas(self):
        uso = {str(i): {"sessao_reinicia": f"2026-12-01T{hora}:00"}
               for i, hora in enumerate(("15:40", "14:10", "13:50"))}
        with patch.object(CC, "ler", return_value={"uso": {**uso, "agy": {"sessao_reinicia": "2026-12-01T14:01:00"}},
                                                       "perfis": [{"id": pid} for pid in uso]}):
            self.assertEqual(PJ.horario_de_volta(AGORA), "às 14:10")

    def test_pendente_nao_roda_de_madrugada(self):
        agora = AGORA.replace(hour=3)
        self.pendente(agora)
        PJ._retomar_pendentes(agora)
        self.responder.assert_not_called()
        self.assertEqual(len(self.ler()), 1)
        PJ._retomar_pendentes(agora.replace(hour=7))
        self.responder.assert_called_once()
        self.assertEqual(self.ler(), [])

    def test_retomada_barra_quem_perdeu_acesso(self):
        self.pendente()
        PJ.acrescentar(CHAT, DIGITOS, "pessoa", "antes", set())
        self.acesso.return_value = False
        PJ._retomar_pendentes(AGORA)
        self.responder.assert_not_called()
        self.enviar.assert_not_called()
        self.assertFalse(PJ.arquivo(CHAT, DIGITOS).exists())
        self.assertEqual(self.ler(), [])

    def test_pendente_de_25h_expira_com_aviso(self):
        self.pendente(AGORA - timedelta(hours=25))
        PJ._retomar_pendentes(AGORA)
        self.responder.assert_not_called()
        self.assertIn("expirou", self.enviar.call_args.args[0])
        self.assertEqual(self.ler(), [])

    def test_sem_cota_junta_mensagens_e_retoma_quando_liberar(self):
        self.cota.return_value = None
        with patch.object(PJ.Q, "horario_para_tentar", return_value=AGORA.replace(hour=15, minute=45)):
            PJ.turno(CHAT, DIGITOS, "primeira")
            PJ.turno(CHAT, DIGITOS, "segunda")
        self.assertEqual([p["texto"] for p in self.ler()], ["primeira\nsegunda"])
        self.assertEqual(self.enviar.call_args_list[0].args[0],
                         "⏳ Sem IA disponível agora.\n⏳ Atingimos o limite de uso das IAs. Tente novamente às <b>15:45</b>.")
        agora = datetime.fromisoformat(self.ler()[0]["em"]).replace(hour=14)
        PJ._retomar_pendentes(agora)
        self.responder.assert_not_called()
        self.cota.return_value = "conta1"
        PJ._retomar_pendentes(agora)
        self.assertEqual(self.responder.call_args.args[2], "primeira\nsegunda")
        self.assertEqual(self.ler(), [])

    def test_tarefa_ocupada_guarda_e_retoma_quando_liberar(self):
        self.ocupar.return_value = False
        PJ.turno(CHAT, DIGITOS, "primeira")
        self.assertEqual(self.ler()[0]["texto"], "primeira")
        self.assertEqual(self.enviar.call_args.args[0],
                         "⏳ O robô está terminando outra tarefa. Sua mensagem ficou guardada e eu respondo assim que ele terminar.")
        agora = datetime.fromisoformat(self.ler()[0]["em"]).replace(hour=14)
        self.ocupada.return_value = True
        PJ._retomar_pendentes(agora)
        self.responder.assert_not_called()
        self.ocupar.return_value = True
        self.ocupada.return_value = False
        PJ._retomar_pendentes(agora)
        self.responder.assert_called_once()
        self.assertEqual(self.ler(), [])

    def test_retomada_usa_fila_e_seguranca_por_chat(self):
        self.pendente()
        PJ.RODANDO[CHAT] = True
        PJ._retomar_pendentes(AGORA)
        self.responder.assert_not_called()
        self.assertEqual(len(self.ler()), 1)
        PJ.RODANDO.clear()
        with patch.object(PJ.FP, "_livre", return_value=False), patch.object(PJ.FP.threading, "Thread"):
            PJ._retomar_pendentes(AGORA)
            PJ._retomar_pendentes(AGORA)
            self.assertEqual(len(PJ.FP.pendentes), 1)
            self.assertTrue(PJ.RODANDO[CHAT])
        self.responder.side_effect = lambda *args, **kwargs: self.assertTrue(PJ.RODANDO[CHAT])
        PJ.FP._trabalhar()
        self.responder.assert_called_once()
        self.assertNotIn(CHAT, PJ.RODANDO)
        self.assertEqual(self.ler(), [])

    def test_retomada_reconfere_cota_antes_do_proximo_pendente(self):
        PJ.guardar_pendente(CHAT + 1, DIGITOS, "mais recente")
        PJ.guardar_pendente(CHAT, DIGITOS, "mais antiga")
        pendentes = self.ler()
        pendentes[1]["em"] = (AGORA - timedelta(minutes=1)).isoformat()
        PJ.N._gravar_json_atomico(self.caminho, pendentes)
        self.responder.side_effect = lambda *args, **kwargs: setattr(self.cota, "return_value", None)
        PJ._retomar_pendentes(AGORA)
        self.responder.assert_called_once()
        self.assertEqual(self.responder.call_args.args[:3], (CHAT, DIGITOS, "mais antiga"))
        self.assertEqual(self.ler(), pendentes[:1])
