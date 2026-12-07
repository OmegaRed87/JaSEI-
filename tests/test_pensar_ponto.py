import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY, patch

import jasei.pensar_ponto as PZ


D = "25180000030750"


class ConferenciaNoturna(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.raiz = Path(temporaria.name)
        self.pasta = self.raiz / "processos" / D
        self.pasta.mkdir(parents=True)
        self.analise = self.pasta / "analise.json"
        self.analise.write_bytes(b'{"preservar":true}')
        self.fila = self.raiz / PZ.PM.ARQ_A_CONFERIR
        self.fila.parent.mkdir(parents=True)
        self.pontos = [{"chat": 125, "ponto": "Competência do SCC", "fala": "Qual é a unidade?",
                        "pareceres": [{"nome": "Neon", "motivo": "Opinião do Neon"}]}]
        self.fila.write_text(json.dumps({D: {"pontos": self.pontos, "noites_sem_rodar": 0}}))
        self.conferido = self.fila.with_name(f"{D}_conferido.json")
        self.mock(PZ.CM, "unidades_coletadas", return_value=["DIRPPO"])
        self.mock(PZ.sei_unidades, "raiz", return_value=self.raiz)
        self.pasta_do_processo = self.mock(PZ.AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(PZ.AN, "pasta_consulta", return_value=self.raiz / "consulta")
        self.mock(PZ.AN, "achar_claude", return_value="claude-falso")
        self.mock(PZ.PJ, "_regra_competencias", return_value="Regra de competências de teste")
        self.base = self.mock(PZ.PG, "_base_pronta", return_value=(self.raiz / "consulta", {}, {}, set()))
        self.mock(PZ.PG, "negacoes_leitura", return_value=["Write"])
        self.rodar = self.mock(PZ.PG, "rodar_leitura", return_value={
            "resposta": 'Resultado\n```json\n{"procede":"sim","motivo":"art. 17, XVI",'
                        '"correcao_proposta":"Corrigir a unidade"}\n```', "codigo": 0,
            "bruto": "", "custo": None,
        })
        self.slot = self.mock(PZ.AN, "escolher_slot_avulso", return_value="conta1")
        self.mock(PZ.CC, "ativo", return_value="conta1")
        self.cota = self.mock(PZ.Q, "cota_permite", return_value=(True, ""))
        self.mock(PZ.Q, "custo_previsto", side_effect=lambda tipo: 1 if tipo == "minuciosa" else 0)
        self.mock(PZ.Q, "registrar_uso_claude")
        self.mock(PZ.N, "registrar")
        self.mock(PZ.N, "tarefa_interrompida", return_value=False)
        self.enviar = self.mock(PZ.N, "enviar")

    def mock(self, objeto, nome, **opcoes):
        remendo = patch.object(objeto, nome, **opcoes)
        self.addCleanup(remendo.stop)
        return remendo.start()

    def ler_fila(self):
        return json.loads(self.fila.read_text())

    def test_conferencia_grava_conferido_e_nao_toca_analise(self):
        antes = self.analise.read_bytes()
        self.assertEqual(PZ.conferir_pontos_da_noite(), 1)
        self.assertEqual(self.analise.read_bytes(), antes)
        dados = json.loads(self.conferido.read_text())
        self.assertEqual(dados["pontos"], self.pontos)
        self.assertEqual(dados["procede"], "sim")
        self.assertEqual(self.ler_fila(), {})
        self.slot.assert_called_once_with(previsto=1)
        self.assertEqual(self.rodar.call_args.kwargs["previsto"], 1)
        self.rodar.assert_called_once()
        cmd = self.rodar.call_args.args[0]
        self.assertIsNone(self.rodar.call_args.kwargs["msg"])
        self.assertEqual(cmd[cmd.index("--tools") + 1], "Read,Grep,Glob")
        self.assertIn("--no-session-persistence", cmd)
        self.assertIn("Regra de competências de teste", cmd[2])
        self.assertIn("Opinião do Neon", cmd[2])
        self.assertIn("Conferência Noturna", cmd[2])
        self.base.assert_called_once_with(PZ.N.CHAT_ID, self.raiz / "consulta",
                                         selecionar=(D, "DIRPPO", set()), incluir_analises=False)
        self.enviar.assert_not_called()

    def test_conferencia_preserva_pontos_que_chegam_durante_a_execucao(self):
        outro = "25180000030831"
        novo = {"chat": 126, "ponto": "Outro ponto"}
        conclusao = {"procede": "sim", "motivo": "motivo", "correcao_proposta": ""}

        def conferir(*args):
            PZ.PM._gravar_ponto(D, novo)
            PZ.PM._gravar_ponto(outro, novo)
            return conclusao

        with patch.object(PZ, "_conferir", side_effect=conferir):
            self.assertEqual(PZ.conferir_pontos_da_noite(), 1)
        self.assertEqual(self.ler_fila(), {
            numero: {"pontos": [novo], "noites_sem_rodar": 0} for numero in (D, outro)
        })
        self.assertEqual(json.loads(self.conferido.read_text())["pontos"], self.pontos)

    def test_sem_cota_conta_noite_e_avisa_na_terceira(self):
        self.slot.return_value = None
        for noite in range(1, 5):
            self.assertEqual(PZ.conferir_pontos_da_noite(), 0)
            self.assertEqual(self.ler_fila()[D]["noites_sem_rodar"], noite)
            self.assertEqual(self.enviar.call_count, 0 if noite < 3 else 2)
        self.enviar.assert_any_call(ANY, chat=125)
        self.enviar.assert_any_call(ANY, chat=PZ.N.CHAT_ID)
        self.rodar.assert_not_called()

    def test_json_invalido_mantem_na_fila(self):
        self.rodar.return_value["resposta"] = "Não consegui conferir. {\"procede\": true}"
        self.assertEqual(PZ.conferir_pontos_da_noite(), 0)
        self.assertIn(D, self.ler_fila())
        self.assertFalse(self.conferido.exists())

    def test_processo_ausente_sai_da_fila_sem_cota(self):
        self.pasta_do_processo.return_value = None
        self.assertEqual(PZ.conferir_pontos_da_noite(), 0)
        self.assertEqual(self.ler_fila(), {})
        self.cota.assert_not_called()
        self.rodar.assert_not_called()
        self.enviar.assert_called_once_with(ANY, chat=125)
