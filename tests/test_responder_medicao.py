import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sei_bot  # noqa: F401
from jasei import analise as AN, redacao as RD

APTA = {"situacao": "PENDENTE DE SANEAMENTO", "encaminhamento": "x",
        **{c: [] for c in ("valores", "cronologia", "signatarios", "certidoes", "art19", "pecas_contrato", "achados")}}
VALIDA = {"itens": [{"item": "1.1", "situacao": "confere"}], "resumo": "r", "pendencias": []}


class ResponderMedicao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pasta = Path(self.tmp.name) / "caixa" / "2026-12-08" / "26_18_000003840-3"
        self.pasta.mkdir(parents=True)
        (self.pasta / "analise.json").write_text("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def test_resposta_automatica_de_medicao_vai_ao_modelo(self):
        with patch.object(AN, "pasta_do_processo", return_value=self.pasta), \
             patch.object(AN, "e_medicao", return_value=True), \
             patch.object(RD.sei_unidades, "ativa", return_value="GERAAM"), \
             patch.object(AN, "responder_medicao") as rm, patch.object(RD, "nova_minuta") as nm:
            RD.responder_automatico("26180000038403", 5)
        rm.assert_called_once_with("26180000038403", 5)
        nm.assert_not_called()

    def test_com_conferencia_guardada_monta_a_minuta(self):
        (self.pasta / "medicao.json").write_text(json.dumps(APTA))
        with patch.object(AN, "pasta_do_processo", return_value=self.pasta), \
             patch.object(AN, "minuta_da_medicao") as mm, patch.object(AN, "conferir_medicao") as cm:
            AN.responder_medicao("26180000038403", 7)
        mm.assert_called_once()
        self.assertEqual(mm.call_args[0][1], 7)
        cm.assert_not_called()

    def test_sem_conferencia_confere_e_segue(self):
        def conferir(digitos, refazer, depois):
            (self.pasta / "medicao.json").write_text(json.dumps(APTA))
            depois()
        with patch.object(AN, "pasta_do_processo", return_value=self.pasta), patch.object(AN.N, "enviar"), \
             patch.object(AN, "minuta_da_medicao") as mm, patch.object(AN, "conferir_medicao", side_effect=conferir):
            AN.responder_medicao("26180000038403")
        mm.assert_called_once()

    def test_conferencia_no_pool_leva_medicoes_e_mapa(self):
        medicoes = Path(self.tmp.name) / "medicoes"
        medicoes.mkdir()
        (self.pasta.parent.parent / "_mapa.tsv").write_text("x")
        arq = self.pasta / "medicao.json"
        with patch.object(AN, "entradas_processo_avulso", return_value=[]), \
             patch.object(AN.sei_unidades, "raiz", return_value=Path(self.tmp.name)), \
             patch.object(AN.N, "tarefa", AN.N.Tarefa()), patch.dict(AN.N.KILL, ativo=False), \
             patch.object(AN, "arquivo_medicoes", return_value=medicoes), \
             patch.object(AN, "instrucao_de", return_value="instr"), \
             patch.object(AN, "metadados_ia_avulsa", return_value={"conta_ia": "codex2"}), \
             patch.object(AN, "executar_arquivos_avulsos", return_value={"medicao.json": json.dumps(VALIDA)}) as ex, \
             AN.piloto.decisao_simulada(conta="codex2", modelo="sol"), AN.RT.trava_processo("26.18.000003840-3"):
            self.assertEqual(AN._executar_saida_avulsa("26.18.000003840-3", "conferir-medicao.md", arq, None), (0, ""))
            self.assertFalse(arq.exists())
            self.assertEqual(AN.medicoes_anteriores("26.18.000003840-3", arq, None), "")
        ex.assert_called_once()
        destinos = [str(d) for _, d in ex.call_args[0][3]]
        self.assertIn("medicoes", destinos)
        self.assertIn("caixa/_mapa.tsv", destinos)
        self.assertEqual(json.loads(arq.read_text())["conta_ia"], "codex2")


if __name__ == "__main__":
    unittest.main()
