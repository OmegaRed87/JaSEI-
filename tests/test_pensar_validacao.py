import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import jasei.pensar_ponto as PZ
from jasei import menu as M, rotinas as R, usuarios as US


D = "25180000030750"
NUMERO = "25.18.000003075-0"


class ValidacaoDoPonto(unittest.TestCase):
    def _ao_servidor(self):
        """Última mensagem ao servidor (depois dela vem a confirmação ao administrador, 2026-12-01.7)."""
        return [c for c in self.enviar.call_args_list if c.kwargs.get("chat") == 125][-1]

    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.base = Path(temporaria.name)
        self.pasta = self.base / "caixa" / "2026-12-01" / NUMERO
        self.pasta.mkdir(parents=True)
        self.correcao = self.pasta / "correcao.json"
        self.aprendizados = self.base / "aprendizados.md"
        self.aprendizados.write_text("Aprendizado anterior\n")
        self.conferido = self.base / "estado" / "pensar" / f"{D}_conferido.json"
        self.conferido.parent.mkdir(parents=True)
        self.registro = {"procede": "sim", "motivo": "Art. 17", "correcao_proposta": "Corrigir a unidade",
                         "em": datetime.now().astimezone().isoformat(),
                         "pontos": [{"chat": 125, "nome": "Ana", "fala": "Qual é a unidade?",
                                     "resposta": "A análise errou a unidade.",
                                     "pareceres": [{"nome": "Neon", "procede": "sim", "motivo": "Parecer"}],
                                     "placar": "1 procede"}]}
        self.gravar()
        self.mock(PZ.N, "CHAT_ID", 999)
        self.mock(PZ.N, "chat_atual", return_value=999)
        self.mock(PZ.N, "ESPERAS", {})
        self.mock(PZ.N, "registrar")
        self.mock(PZ.N, "com_assunto", side_effect=lambda texto, *args, **kwargs: texto)
        self.mock(PZ.N, "identificacao_processo", return_value=NUMERO)
        self.enviar = self.mock(PZ.N, "enviar", return_value=42)
        self.mock(PZ.CM, "unidades_coletadas", return_value=["GEREST", "DIRPPO"])
        self.mock(PZ.sei_unidades, "raiz", side_effect=lambda: (
            self.base if PZ.sei_unidades.ativa() == "DIRPPO" else self.base / "outra"))
        self.contexto = PZ.sei_unidades.usar("DIRPPO")
        self.contexto.__enter__()
        self.addCleanup(self.contexto.__exit__, None, None, None)
        self.mock(PZ.AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(PZ.AN, "ARQ_APRENDIZADOS", self.aprendizados)
        self.mock(US, "unidades_do_chat", return_value=["DIRPPO"])
        self.mock(US, "pode_ver_processo", return_value=True)
        self.mock(US, "nivel_de", return_value="servidor")

    def mock(self, objeto, nome, *args, **opcoes):
        remendo = patch.object(objeto, nome, *args, **opcoes)
        self.addCleanup(remendo.stop)
        return remendo.start()

    def gravar(self):
        self.conferido.write_text(json.dumps(self.registro))

    def test_salvar_correcao_so_no_processo_sem_mensagem(self):
        self.assertTrue(PZ.AN.salvar_correcao_do_processo(D, " Corrigir ", "Ana"))
        itens = json.loads(self.correcao.read_text())
        self.assertEqual(itens, [{"texto": "Corrigir", "por": "Ana", "em": itens[0]["em"]}])
        self.assertEqual(self.aprendizados.read_text(), "Aprendizado anterior\n")
        self.enviar.assert_not_called()

    def test_confirmar_grava_so_no_processo_e_entra_na_fila(self):
        analise = self.pasta / "analise.json"
        analise.write_text("{}")
        os.utime(analise, (1, 1))
        PZ.validar("s", D, None)
        PZ.validar("s", D, None)
        self.assertEqual(R.correcoes_pendentes(), {D})
        self.assertEqual(analise.read_text(), "{}")
        self.assertEqual(self.aprendizados.read_text(), "Aprendizado anterior\n")
        self.assertEqual(len(json.loads(self.correcao.read_text())), 1)
        self.assertEqual([c.kwargs["chat"] for c in self.enviar.call_args_list if c.kwargs.get("chat") == 125], [125])
        self.assertIn("validado_em", json.loads(self.conferido.read_text()))

    def test_confirmar_improcedente_so_responde(self):
        self.registro.update(procede="não", correcao_proposta="")
        self.gravar()
        PZ.validar("s", D, None)
        self.assertFalse(self.correcao.exists())
        self.assertIn("não procede", self._ao_servidor().args[0])

    def test_repetir_validacao_reenvia_so_resposta_que_falhou(self):
        self.registro["pontos"].append({**self.registro["pontos"][0], "chat": 126})
        self.gravar()
        self.enviar.side_effect = [42, None, 42, 42, 42]
        PZ.validar("s", D, None)
        PZ.validar("s", D, None)
        self.assertEqual(len(json.loads(self.correcao.read_text())), 1)
        self.assertEqual([c.kwargs["chat"] for c in self.enviar.call_args_list if c.kwargs.get("chat")],
                         [125, 126, 126])
        self.assertNotIn("resposta_pendente", json.loads(self.conferido.read_text()))

    def test_rejeitar_pede_motivo_e_nao_grava_correcao(self):
        PZ.validar("n", D, None)
        self.assertEqual(PZ.N.ESPERAS[999]["acao"], "motivo_ponto")
        self.assertEqual(PZ.N.ESPERAS[999]["unidade"], "DIRPPO")
        self.assertTrue(M.responder_pergunta("O SCC é da GERPFC."))
        self.assertFalse(self.correcao.exists())
        self.assertEqual(self._ao_servidor().kwargs["chat"], 125)
        self.assertIn("O SCC é da GERPFC.", self._ao_servidor().args[0])

    def _testar_ajuste(self, muda):
        PZ.validar("a", D, None)
        self.assertEqual(PZ.N.ESPERAS[999]["acao"], "ajuste_ponto")
        self.assertEqual(PZ.N.ESPERAS[999]["unidade"], "DIRPPO")
        self.assertTrue(M.responder_pergunta("A unidade correta é a GERPFC."))
        botoes = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0]
        self.assertEqual(len(botoes), 2)
        self.assertFalse(self.correcao.exists())
        self.assertFalse(any(c.kwargs.get("chat") == 125 for c in self.enviar.call_args_list))
        PZ.tratar_botao(botoes[0 if muda else 1]["callback_data"][4:], 42)
        self.assertEqual(self.correcao.exists(), muda)
        self.assertEqual(self._ao_servidor().kwargs["chat"], 125)
        self.assertIn("A unidade correta é a GERPFC.", self._ao_servidor().args[0])

    def test_ajustar_e_mudar_analise(self):
        self._testar_ajuste(True)

    def test_ajustar_sem_mudar_analise(self):
        self._testar_ajuste(False)

    def test_relatorio_so_para_admin_em_todas_as_caixas_sem_reenvio(self):
        with PZ.sei_unidades.usar("GEREST"):
            self.assertEqual(PZ.relatorio_da_manha(), 1)
            self.assertEqual(PZ.relatorio_da_manha(), 0)
        self.assertTrue(all(c.kwargs["chat"] == 999 for c in self.enviar.call_args_list))
        texto = " ".join(c.args[0] for c in self.enviar.call_args_list)
        for trecho in (NUMERO, "Ana", "Qual é a unidade?", "A análise errou a unidade.",
                       "Neon", "1 procede", "Art. 17", "Corrigir a unidade"):
            self.assertIn(trecho, texto)
        botoes = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0]
        self.assertEqual([b["callback_data"] for b in botoes], [f"pjv:{a}:{D}" for a in "san"])
        self.assertIn("enviado_em", json.loads(self.conferido.read_text()))
        with PZ.sei_unidades.usar("GEREST"):
            PZ.tratar_botao(f"s:{D}", 42)
        self.assertTrue(self.correcao.exists())

    def test_lembrete_unico_apos_3_dias(self):
        self.registro["em"] = (datetime.now().astimezone() - timedelta(days=3)).isoformat()
        self.registro["enviado_em"] = self.registro["em"]
        self.gravar()
        for _ in range(2):
            self.assertEqual(PZ.relatorio_da_manha(), 0)
        self.enviar.assert_called_once()
        self.assertEqual(self.enviar.call_args.kwargs["chat"], 999)
        self.assertTrue(json.loads(self.conferido.read_text())["lembrado"])

    def test_pjv_negado_para_servidor(self):
        self.assertFalse(US.permitido("servidor", botao=f"pjv:s:{D}"))
        with patch.object(PZ.N, "chat_atual", return_value=125):
            PZ.validar("s", D, None)
        self.assertFalse(self.correcao.exists())
