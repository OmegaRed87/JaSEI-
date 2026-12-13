"""Saúde das contas no carrossel, nas sondagens e no painel."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import antigravity as AG, contas_claude as CC, nucleo as N
from jasei.ia import admin, catalogo, piloto, saude

AGORA = datetime(2026, 12, 13, 10)
CONTA = "codex6"


class SaudeTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(N, "BASE", self.base))
        self.enterContext(patch.object(N, "CHAT_ID", 123))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=1))
        self.cfg = deepcopy(catalogo.PADRAO)
        self.cfg["contas"][CONTA] = {"fabricante": "codex", "capacidade": 1, "ligada": True}

    def falha(self, instante, saida="Error: unexpected status 401 Unauthorized"):
        saude.registrar_chamada({"conta": CONTA}, codigo=1, saida=saida, agora=instante)

    def test_leitura_invalida_por_duas_horas_e_reverificacao_a_cada_seis(self):
        fim = AGORA + timedelta(hours=2)
        saude.registrar_leitura_invalida(CONTA, "sem data da leitura", AGORA)
        saude.registrar_leitura_invalida(CONTA, "login revogado", fim - timedelta(seconds=1))
        self.assertEqual(saude.problemas(), {})
        saude.registrar_leitura_invalida(CONTA, "login revogado", fim)
        arq = self.base / "estado" / saude.ARQ_PROBLEMAS
        self.assertEqual(json.loads(arq.read_text()), {CONTA: {"motivo": "login revogado", "desde": AGORA.isoformat(),
                                                               "ultima_verificacao": fim.isoformat()}})
        registro = {"perfis": [], "uso": {}}
        reverificar = fim + timedelta(hours=6)
        with (patch.object(catalogo, "ler_piloto", return_value=self.cfg),
              patch.object(catalogo, "conta_ligada", return_value=True),
              patch.object(CC, "ler", return_value=registro),
              patch.object(CC, "_slots", return_value=[CONTA]),
              patch.dict(AG.CONTAS, {CONTA: {"tipo": "codex"}}),
              patch.object(AG, "eh_codex", return_value=True),
              patch.object(AG, "identidade", return_value={"email": "conta@example.com"}),
              patch.object(AG, "ler_uso", side_effect=AG.AcessoRevogado("login revogado")) as sondar,
              patch.dict(N.KILL, ativo=False)):
            CC.atualizar_uso_periodico(reverificar - timedelta(seconds=1), intervalo_min=30)
            sondar.assert_not_called()
            CC.atualizar_uso_periodico(reverificar, intervalo_min=30)
            CC.atualizar_uso_periodico(reverificar + timedelta(minutes=1), intervalo_min=30)
            sondar.assert_called_once_with(CONTA, forcar=True)
        self.assertEqual(saude.problemas()[CONTA]["ultima_verificacao"], reverificar.isoformat())
        saude.registrar_leitura_valida(CONTA, fim, reverificar + timedelta(minutes=1))
        self.assertIn(CONTA, saude.problemas())
        recuperou = reverificar + timedelta(minutes=2)
        saude.registrar_leitura_valida(CONTA, recuperou, recuperou)
        saude.registrar_leitura_valida(CONTA, recuperou, recuperou)
        self.assertEqual(saude.problemas(), {})
        self.assertEqual(self.enviar.call_count, 2)
        self.assertEqual([ch.kwargs["chat"] for ch in self.enviar.call_args_list], [123, 123])

    def test_tres_falhas_consecutivas_e_recuperacao_por_chamada(self):
        self.falha(AGORA)
        self.falha(AGORA + timedelta(minutes=1))
        self.falha(AGORA + timedelta(minutes=2), "conta bloqueada até 15:00")
        self.falha(AGORA + timedelta(minutes=3), "login expirado")
        saude.registrar_leitura_valida(CONTA, AGORA, AGORA + timedelta(minutes=4))
        self.falha(AGORA + timedelta(minutes=5))
        self.assertEqual(saude.problemas(), {})
        self.falha(AGORA + timedelta(minutes=6), "account is suspended")
        self.falha(AGORA + timedelta(minutes=7))
        self.assertEqual(saude.problemas()[CONTA]["motivo"], "conta bloqueada sem prazo")
        saude.registrar_chamada({"conta": CONTA}, codigo=0, agora=AGORA + timedelta(minutes=8))
        saude.registrar_chamada({"conta": CONTA}, codigo=0, agora=AGORA + timedelta(minutes=9))
        self.assertEqual(saude.problemas(), {})
        self.assertEqual(self.enviar.call_count, 2)

    def test_saude_exclui_oferta_antes_de_sondar_e_aparece_no_painel(self):
        for i in range(3):
            self.falha(AGORA + timedelta(minutes=i))
        restricoes = {"contas": [CONTA]}
        leitura = {"janela": 0.1, "semana": 0.2, "valida": True}
        with (patch.object(catalogo, "ler_piloto", return_value=self.cfg),
              patch.object(piloto, "contas_com_login", return_value={CONTA}),
              patch.object(piloto, "leituras_com_login", return_value={CONTA: leitura}),
              patch.object(piloto, "_renovar_sonda") as sondar):
            oferta = piloto.consultar("analise", interativo=False, agora=AGORA, restricoes=restricoes)
        self.assertFalse(oferta["ok"])
        self.assertEqual(oferta["descartes"][f"{CONTA}/terra"],
                         "conta com problema: falha de acesso/autenticação")
        sondar.assert_not_called()
        self.assertNotIn((CONTA, "terra"), catalogo.ofertas(self.cfg, "analise", {}))
        with (patch.object(admin, "_eh_admin", return_value=True),
              patch.object(catalogo, "ler_piloto", return_value=self.cfg),
              patch.object(admin, "_mostrar") as mostrar):
            admin.tela(agora=AGORA)
        self.assertIn(f"({CONTA})</b>", mostrar.call_args.args[1])
        self.assertIn("conta com problema: falha de acesso/autenticação", mostrar.call_args.args[1])

    def test_leitura_valida_interrompe_a_contagem_das_duas_horas(self):
        saude.registrar_leitura_invalida(CONTA, "identidade da conta mudou", AGORA)
        recuperou = AGORA + timedelta(hours=1)
        saude.registrar_leitura_valida(CONTA, recuperou, recuperou)
        saude.registrar_leitura_invalida(CONTA, "sem login", AGORA + timedelta(hours=2))
        self.assertEqual(saude.problemas(), {})
        self.enviar.assert_not_called()

    def test_relogio_detecta_codex_sem_login(self):
        registro = {"perfis": [], "uso": {CONTA: {"lido_em": AGORA.isoformat(),
                                                  "sessao_pct": 0.1, "semana_pct": 0.3}}}
        with (patch.object(catalogo, "ler_piloto", return_value=self.cfg),
              patch.object(catalogo, "conta_ligada", return_value=True),
              patch.object(CC, "ler", return_value=registro),
              patch.object(CC, "_slots", return_value=[CONTA]),
              patch.dict(AG.CONTAS, {CONTA: {"tipo": "codex"}}),
              patch.object(AG, "identidade", return_value={}),
              patch.object(AG, "ler_uso") as sondar,
              patch.dict(N.KILL, ativo=False)):
            CC.atualizar_uso_periodico(AGORA, intervalo_min=30)
            self.assertEqual(saude.problemas(), {})
            CC.atualizar_uso_periodico(AGORA + timedelta(hours=2), intervalo_min=30)
            self.assertEqual(saude.problemas()[CONTA]["motivo"], "sem login")
            sondar.assert_not_called()

    def test_inventario_codex_oferece_terra_para_todas_as_contas_habilitadas(self):
        contas = ("codex", "codex2", CONTA)
        inv = {"contas": {conta: {"modelos": ["gpt-6.1-terra", "gpt-6.3-astra"]} for conta in contas}}
        ofertas = catalogo.ofertas(self.cfg, "revisao", inv)
        self.assertEqual(ofertas, [(conta, "terra") for conta in contas])
