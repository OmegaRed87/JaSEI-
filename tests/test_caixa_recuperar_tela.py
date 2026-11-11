"""Coletor: sair de uma tela do SEI sem o menu "Controle de Processos".

Em 11/11/2026, à 01:40, a aba do SEI ficou numa tela sem o menu (a internet estava normal e a sessão, válida).
Recarregar e voltar não resolveram, a varredura completa parou no processo 199 de 401, e a aba só saiu de lá
quando o login automático a levou à página inicial do SEI. A recuperação agora insiste e usa esse mesmo caminho.
"""
import asyncio
import unittest
from unittest.mock import patch

import sei_caixa


class AbaFalsa:
    """Aba presa numa tela de erro: recarregar e voltar não mudam nada; a página inicial leva a `destino`."""

    def __init__(self, destino="https://sei.goiania.go.gov.br/sei/controlador.php?acao=procedimento_controlar"):
        self.url, self.destino, self.passos = "https://sei.goiania.go.gov.br/sei/erro", destino, []

    async def reload(self, **k):
        self.passos.append("recarregar")

    async def go_back(self, **k):
        self.passos.append("voltar")

    async def goto(self, url, **k):
        self.passos.append(("ir", url))
        self.url = self.destino


def _recuperar(aba, minutos=5):
    async def voltar_controle(page, estado):
        if "procedimento_controlar" not in page.url:
            raise RuntimeError("Não achei o link 'Controle de Processos' no topo do SEI.")

    async def sem_espera(_):
        pass

    with patch.object(sei_caixa, "voltar_controle", voltar_controle), \
         patch.object(sei_caixa, "rede_ok", lambda *a, **k: True), \
         patch.object(sei_caixa, "RECUPERAR_TELA_MIN", minutos), \
         patch.object(sei_caixa.asyncio, "sleep", sem_espera):
        asyncio.run(sei_caixa.recuperar_conexao(aba, {"alerta": None}))


class RecuperarTelaTests(unittest.TestCase):
    def test_tela_presa_sai_pela_pagina_inicial(self):
        aba = AbaFalsa()
        _recuperar(aba)
        self.assertEqual(aba.passos, ["recarregar", "voltar", "recarregar", "voltar", ("ir", sei_caixa.URL_INICIAL)])
        self.assertEqual(sei_caixa.URL_INICIAL, "https://sei.goiania.go.gov.br")   # endereço fixo, sem parâmetros

    def test_pagina_inicial_na_tela_de_login_e_sessao_perdida(self):
        aba = AbaFalsa(destino="https://sei.goiania.go.gov.br/sip/login.php?sigla_sistema=SEI")
        with self.assertRaises(sei_caixa.SessaoPerdida):
            _recuperar(aba)

    def test_sem_saida_interrompe_depois_do_prazo(self):
        aba = AbaFalsa(destino="https://sei.goiania.go.gov.br/sei/erro")
        with self.assertRaises(sei_caixa.SemConexao):
            _recuperar(aba, minutos=0)


if __name__ == "__main__":
    unittest.main()
