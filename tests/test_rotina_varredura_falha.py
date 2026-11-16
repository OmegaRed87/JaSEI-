"""Rotina da noite: varredura que termina com erro dispara UMA continuação, não duas.

Em 11/11/2026 o SEI parou de responder à 01:40. A varredura completa caiu (código 3), a segunda tentativa caiu
com código 1, e o fim da varredura disparou ao mesmo tempo a análise da caixa e o rotina_continuar. As duas usam
a mesma `tarefa`: uma zerou o processo do Claude da outra ("'NoneType' object has no attribute 'communicate'")
e a rotina terminou sem as análises aprofundadas. A análise da caixa já chama o rotina_continuar quando acaba.
"""
import time
import unittest
from unittest.mock import patch

import sei_bot


class PainelFalso:
    def __init__(self, *a, **k):
        pass

    def atualizar(self, *a, **k):
        pass

    def concluir(self, *a, **k):
        pass


def _fim_da_varredura(codigo, ultimas, rotina, login=None, entrou_ha_s=None):
    """Roda o `fim` do /varrer com esse código e devolve as funções disparadas em segundo plano.
    login: True/False = resultado do entrar_no_sei; None = sem credencial guardada."""
    guardado, disparadas = {}, []

    def em_thread(funcao, *args, **kwargs):
        disparadas.append(args[0] if funcao is sei_bot.RT.depois_da_tarefa else funcao)

    with patch.object(sei_bot.N, "rodar_em_segundo_plano", lambda nome, cmd, fim, **k: guardado.update(fim=fim)), \
         patch.object(sei_bot.N, "Painel", PainelFalso), \
         patch.object(sei_bot.N, "em_thread", em_thread), \
         patch.object(sei_bot.CM, "gerar_planilha_silenciosa", lambda *a, **k: None), \
         patch.object(sei_bot.SC, "avisar_erro_admin", lambda *a, **k: None), \
         patch.object(sei_bot.AN, "dentro_da_rotina", lambda *a, **k: True), \
         patch.object(sei_bot.N, "ENTRAR_SOZINHO", True), \
         patch.object(sei_bot.SC, "tem_credencial", lambda: login is not None), \
         patch.object(sei_bot.SC, "entrar_no_sei", lambda **k: bool(login)), \
         patch.object(sei_bot.N, "enviar", lambda *a, **k: None), \
         patch.dict(sei_bot.CM.ENTROU_E_REPETIU, {"em": 0.0 if entrou_ha_s is None else time.time() - entrou_ha_s}), \
         patch.dict(sei_bot.RT.ROTINA, rotina, clear=True):
        sei_bot.N.tarefa.parar = False
        sei_bot.CM.cmd_varrer("/varrer sem limite")
        guardado["fim"](codigo, ultimas)
    return disparadas


class VarreduraComErroNaRotinaTests(unittest.TestCase):
    def test_segunda_tentativa_com_erro_dispara_so_a_analise(self):
        disparadas = _fim_da_varredura(1, ["RuntimeError: Não achei o link 'Controle de Processos' no topo do SEI."],
                                       {"em_curso": True, "varredura_repetida": True})
        self.assertEqual(disparadas, [sei_bot.AN.analisar_caixa_em_lotes])

    def test_sem_sessao_com_login_refeito_dispara_so_a_nova_varredura(self):
        """Antes, a análise e a nova varredura começavam juntas na mesma tarefa."""
        disparadas = _fim_da_varredura(3, ["SEM_SESSAO: nenhuma aba do SEI logada."],
                                       {"em_curso": True, "varredura_repetida": True}, login=True)
        self.assertEqual(disparadas, [sei_bot.CM.cmd_varrer])

    def test_sem_sessao_e_login_falhou_segue_com_a_analise(self):
        for login in (False, None):
            disparadas = _fim_da_varredura(3, ["SEM_SESSAO: nenhuma aba do SEI logada."],
                                           {"em_curso": True, "varredura_repetida": True}, login=login)
            self.assertEqual(disparadas, [sei_bot.AN.analisar_caixa_em_lotes])

    def test_login_refeito_ha_pouco_nao_repete_sem_fim(self):
        """SEI que aceita o login e derruba a varredura: a segunda queda em menos de 30 min não entra de novo."""
        for ultimas in (["SEM_SESSAO: nenhuma aba do SEI logada."], ["PARADO: O SEI voltou para a tela de login."]):
            codigo = 3 if "SEM_SESSAO" in ultimas[0] else 2
            disparadas = _fim_da_varredura(codigo, ultimas, {"em_curso": True, "varredura_repetida": True},
                                           login=True, entrou_ha_s=60)
            self.assertEqual(disparadas, [sei_bot.AN.analisar_caixa_em_lotes])

    def test_login_caiu_no_meio_dispara_so_a_nova_varredura(self):
        disparadas = _fim_da_varredura(2, ["PARADO: O SEI voltou para a tela de login."],
                                       {"em_curso": True, "varredura_repetida": True}, login=True)
        self.assertEqual(disparadas, [sei_bot.CM.cmd_varrer])

    def test_fora_da_rotina_erro_nao_dispara_nada(self):
        self.assertEqual(_fim_da_varredura(1, ["erro"], {"em_curso": False}), [])


if __name__ == "__main__":
    unittest.main()
