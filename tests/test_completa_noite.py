"""A completa tem o mesmo relógio e os mesmos dias da rotina noturna."""
import unittest
from datetime import date, datetime
from unittest.mock import ANY, patch

import sei_bot

N, RT, AN = sei_bot.N, sei_bot.RT, sei_bot.AN


class CompletaTests(unittest.TestCase):
    @patch.multiple("jasei.nucleo", ROTINA_DIAS=(6, 0, 1, 2, 3), ROTINA_FERIADOS=False)   # calendário antigo (dom–qui)
    def test_dispara_as_22h_uma_vez_na_mesma_noite(self):
        with (patch.dict(RT.ROTINA, ultima="", em_curso=False),
              patch.dict(N.KILL, ativo=False),
              patch.object(N, "ROTINA_ATIVA", True),
              patch.object(N, "tarefa", N.Tarefa()),
              patch.object(N, "dia_com_expediente", return_value=True),
              patch.object(N, "em_thread") as disparar,
              patch.object(RT, "gravar_rotina", side_effect=lambda **dados: RT.ROTINA.update(dados)),
              patch.object(AN, "datetime", wraps=datetime) as relogio):
            for agora in (datetime(2026, 11, 27, 22),   # sexta
                          datetime(2026, 11, 28, 22),   # sábado
                          datetime(2026, 11, 29, 21, 59)):
                relogio.now.return_value = agora
                RT.noturna_relogio(agora)
            disparar.assert_not_called()
            for agora in (datetime(2026, 11, 29, 22),   # domingo
                          datetime(2026, 11, 30, 0),
                          datetime(2026, 11, 30, 1)):
                relogio.now.return_value = agora
                RT.noturna_relogio(agora)
            disparar.assert_called_once_with(RT.rotina_noturna)
            self.assertEqual(RT.ROTINA["ultima"], "noite 2026-11-29")


    def test_recuperacao_pedida_de_manha_usa_a_data_da_noite_interrompida(self):
        noite = date(2026, 11, 29)
        with (patch.dict(RT.RECUPERACAO, escolhido=False, msg=None, noite=noite),
              patch.dict(N.KILL, ativo=False),
              patch.object(N, "tarefa", N.Tarefa()),
              patch.object(N, "evento"), patch.object(N, "enviar"),
              patch.object(RT.CM, "varredura_rodando", return_value=False),
              patch.object(RT, "gravar_rotina"),
              patch.object(RT, "datetime", wraps=datetime) as relogio,
              patch.object(RT.CM, "rotina_outras_unidades") as roda):
            relogio.now.return_value = datetime(2026, 11, 30, 9)
            RT.escolher_recuperacao("agora")
        roda.assert_called_once_with(completa=True, noite=noite, recuperacao_diurna=True, prazo_espera=ANY, cancelada=ANY)
