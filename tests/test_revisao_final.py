"""Correções da revisão final da fase 1 (multiunidade)."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import sei_bot
import sei_busca
import sei_caixa
import sei_planilha
import sei_unidades as U


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {
            "222": {"nome": "Chefe", "nivel": "gerente", "unidades": ["GERCON", "GEREST"]},
        }, "recusados": [], "convites": {}}), encoding="utf-8")
        self.enviados = []
        self.patches = [patch.object(U, "BASE", self.base), patch.object(sei_bot.N, "BASE", self.base),
                        patch.object(sei_bot.US, "ARQ_USUARIOS", arq), patch.object(sei_bot.N, "CHAT_ID", 999),
                        patch.object(sei_bot.N, "enviar",
                                     side_effect=lambda t, chat=None, **k: self.enviados.append((chat, t, k)))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class RevisaoFinalTests(Base):
    # C1
    def test_planilha_le_dias_da_caixa_sem_erro(self):
        (self.base / "caixa" / "2026-11-05").mkdir(parents=True)
        pasta = self.base / "caixa" / "2026-11-06" / "proc"
        pasta.mkdir(parents=True)
        self.assertEqual(sei_planilha.analise_de(pasta, "2026-11-06", "sem andamento"), ({}, "sem análise"))

    # I1
    def test_indice_de_busca_por_unidade(self):
        with U.usar("GERCON"):
            self.assertEqual(sei_busca.pasta_indice(), U.raiz("GERCON") / "indice_busca")
        self.assertEqual(sei_busca.pasta_indice(), self.base / "indice_busca")

    # I2
    def test_coleta_de_outra_unidade_volta_para_a_gerest(self):
        troca = AsyncMock(return_value=True)
        with patch.object(sei_caixa, "trocar_unidade", troca):
            asyncio.run(sei_caixa.voltar_para_padrao(object(), "GERCON"))
            troca.assert_awaited_once_with(unittest.mock.ANY, "SEINFRA/GEREST")
            troca.reset_mock()
            asyncio.run(sei_caixa.voltar_para_padrao(object(), "GEREST"))
            troca.assert_not_awaited()

    # I3
    def test_coleta_recebe_o_modo_explicito(self):
        with patch.object(sei_bot.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="")) as rodar, \
                patch.object(sei_bot.N, "rodar_em_segundo_plano") as rodar_completa:
            sei_bot.CM.coletar_unidade("GERCON", completa=True)
            sei_bot.CM.coletar_unidade("GERCON", leve=True)
        completa, leve = rodar_completa.call_args.args[1], rodar.call_args.args[0]
        self.assertIn("--completa", completa)
        self.assertNotIn("--leve", completa)
        self.assertIn("--leve", leve)

    def test_analise_pos_varredura_inclui_a_fila_do_dia(self):
        with patch.object(sei_bot.AN, "_analisar_caixa_em_lotes") as lote, \
             patch.object(sei_bot.N, "ANALISE_ATIVA", True), \
             patch.object(sei_bot.N, "ANALISAR_APOS_VARREDURA", True), \
             patch.dict(sei_bot.RT.ROTINA, clear=True), \
             patch.object(sei_bot.CM, "enviar_novidades"), patch.object(sei_bot.R, "avisar_relacionados_novos"), \
             patch.object(sei_bot.CM, "gerar_planilha_silenciosa"), \
             patch.object(sei_bot.AN, "analisar_fila_da_noite") as fila:
            sei_bot.CM.analisar_novos_da_unidade("GERCON", notificar=True)
        lote.assert_called_once_with(manter_tarefa=True, progresso=set())
        progresso = lote.call_args.kwargs["progresso"]
        fila.assert_called_once_with(tarefa_ocupada=True, recuperacao_diurna=False, progresso=progresso)
        self.assertIs(fila.call_args.kwargs["progresso"], progresso)

    # I4
    def test_trabalhar_como_passa_a_caixa_para_a_unidade(self):
        with patch.object(sei_bot.N, "chat_atual", return_value=222), patch.object(sei_bot.CM, "enviar_cartao"):
            sei_bot.MN.trabalhar_como("GERCON", "26180000014008")
        self.assertEqual(sei_bot.US.unidade_ativa_de(222), "GERCON")

    # I5
    def test_gerest_nao_edita_as_outras_unidades(self):
        regras = sei_bot.AN.regras_da_pasta("GEREST")
        self.assertIn(f"Edit(//{str(self.base).lstrip('/')}/unidades/**)", regras)

    def test_unidade_nao_edita_a_gerest_nem_as_outras(self):
        regras = sei_bot.AN.regras_da_pasta("GERCON")
        b = str(self.base).lstrip("/")
        for alvo in ("caixa/**", "estado/**", "minutas/**", "relatorios/**", "unidades/GERAAM/**",
                     "unidades/DIRPPO/**", "unidades/*.json", "unidades/*/perfil.md"):
            self.assertIn(f"Edit(//{b}/{alvo})", regras, alvo)

    # I6
    def test_pergunte_usa_a_caixa_da_unidade(self):
        with U.usar("GERCON"):
            pasta = sei_bot.AN.pasta_consulta()
        self.assertEqual(pasta, U.raiz("GERCON") / "consulta")
        self.assertFalse((pasta / "caixa").exists())
        self.assertEqual(sei_bot.AN.pasta_consulta(), sei_bot.AN.PASTA_CONSULTA)

    # M3
    def test_codigo_7_explica_sem_acesso(self):
        with U.usar("GERCON"):
            texto, _ = sei_bot.SC.explicar_coleta(7, ["SEM ACESSO: SEINFRA/GERCON"])
        self.assertIn("GERCON", texto)
        self.assertIn("acesso", texto)

    # M5
    def test_sem_acesso_vira_uma_mensagem_so(self):
        with patch.object(sei_bot.CM, "coletar_unidade", return_value=(7, None)), \
             patch.object(sei_bot.CM, "analisar_novos_da_unidade"):
            sei_bot.CM.rotina_outras_unidades(completa=True)
            sei_bot.CM.rotina_outras_unidades(completa=True)
        avisos = [t for c, t, k in self.enviados if "Sem acesso" in t]
        self.assertEqual(len(avisos), 1)
        for s in ("DIRPPO", "GEREST", "GERCON", "GERAAM"):
            self.assertIn(s, avisos[0])


if __name__ == "__main__":
    unittest.main()
