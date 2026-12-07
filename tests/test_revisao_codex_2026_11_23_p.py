import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_calculos
from jasei import processo_novo as pn, redacao as rd


class TestRevisaoCodex20261123P(unittest.TestCase):
    def test_a1_lista_oficial_absoluta(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            (pasta / "analise.json").touch()
            minuta = {}
            with (
                patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False))),
                patch.object(rd.N, "modulo_resumo"),
                patch.object(rd.N, "enviar"),
                patch.object(rd.AN, "pasta_do_processo", return_value=pasta),
                patch.object(rd, "nova_minuta", return_value=minuta),
                patch.object(rd, "gravar_minuta"),
                patch.object(rd, "arq_revisao", return_value=None),
                patch.object(rd, "pedir_orientacao"),
                patch.object(rd.PN, "ler_modelos", return_value=[]),
            ):
                rd.responder_automatico("1")
        self.assertEqual(Path(minuta["tipos_sei"]), rd.ARQ_TIPOS_DOCUMENTO.resolve())
        comando = Path(__file__).resolve().parents[1] / ".claude/commands/redigir-documento.md"
        self.assertIn('no caminho indicado em "tipos_sei"', comando.read_text())

    def test_b1_preserva_minuta_apos_falha(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "1_1.json"
            anterior = {"id": "1_1", "numero": "00.00.000000001-0", "texto": "Texto vigente"}
            arq.write_text(json.dumps(anterior))
            painel, entregar = Mock(), Mock()

            def falhar(*args, **kwargs):
                arq.write_text(json.dumps({**anterior, "texto": "Trecho incompleto"}))
                return 1, "falha simulada"

            with (
                patch.object(rd, "pasta_minutas", return_value=arq.parent),
                patch.object(rd.AN, "achar_claude", return_value="simulado"),
                patch.object(rd.AN, "instrucao_de", return_value="instrução simulada"),
                patch.object(rd.AN, "rodar_claude", side_effect=falhar),
                patch.object(rd.N, "Painel", return_value=painel),
                patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
                patch.object(rd.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
                patch.object(rd.Q, "explicar_claude", return_value="Falha simulada"),
            ):
                rd.processar_minuta("1_1", "Ajustar minuta", entregar)
            self.assertEqual(json.loads(arq.read_text()), anterior)
            entregar.assert_not_called()
            painel.concluir.assert_called_once_with("Falha simulada", "⚠️")

    def test_b2_preserva_classificacao_apos_falha(self):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            arq = raiz / "1_1" / "novo.json"
            arq.parent.mkdir()
            arquivo = {"arquivo": "planta.pdf", "caminho": "planta.pdf"}
            anterior = {"id": "1_1", "arquivos": [arquivo],
                        "classificacao": [{**arquivo, "tipo_sei": "Planta"}]}
            arq.write_text(json.dumps(anterior))
            painel = Mock()

            def falhar(*args, **kwargs):
                candidato, = arq.parent.glob("*/novo.json")
                candidato.write_text(json.dumps({**anterior, "classificacao": [{**arquivo, "tipo_sei": "Ofício"}]}))
                return 1, "falha simulada"

            with (
                patch.object(pn, "PASTA_NOVOS", raiz),
                patch.object(pn.N, "BASE", raiz),
                patch.object(pn.N, "Painel", return_value=painel),
                patch.object(pn.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
                patch.object(pn.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
                patch.object(pn, "mostrar_novo"),
                patch.object(pn.AN, "instrucao_de", return_value="instrução simulada"),
                patch.object(pn.AN, "escolher_slot_avulso", return_value="conta1"),
                patch.object(pn.AN.CC, "ativo", return_value="conta1"),
                patch.object(pn.AN, "achar_claude", return_value="simulado"),
                patch.object(pn.AN, "rodar_claude", side_effect=falhar),
                patch.object(pn.Q, "explicar_claude", return_value="Falha simulada"),
            ):
                pn.classificar_novo("1_1")
            self.assertEqual(json.loads(arq.read_text()), anterior)
            painel.concluir.assert_called_once_with("Falha simulada", "⚠️")

    def test_c1_saida_total_declarada_acima_do_limite(self):
        reservatorio = {"area_ha": 26.41, "c_pos": 0.6, "tc_min": 10.1, "T": 10, "kc": 1.25,
                        "qs_proj": 2.95, "d_orificio": 0.6, "cd_orificio": 0.62,
                        "profundidade_util": 1.1, "n_orificios": 1}
        resultado, _ = sei_calculos.conferir({"reservatorio": reservatorio})
        itens = [i for i in resultado["secoes"][0]["itens"] if i["ref"] == "Vazão de saída"]
        self.assertEqual([i["status"] for i in itens], ["VERIFICAR", "VERIFICAR"])
        self.assertIn("2.950,0", itens[0]["texto"])
        self.assertIn("694,5", itens[0]["texto"])
