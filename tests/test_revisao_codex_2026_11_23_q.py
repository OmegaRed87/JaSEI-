import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_unidades
from jasei import processo_novo as pn, redacao as rd


class TestRevisaoCodex20261123Q(unittest.TestCase):
    def test_a1_classificacao_recebe_dois_caminhos_absolutos(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            comandos = Path(__file__).resolve().parents[1] / ".claude"
            (base / ".claude").symlink_to(comandos)
            lista = base / "estado" / "_tipos_externo.json"
            lista.parent.mkdir()
            lista.write_text('{"tipos": ["Planta"]}')
            arq = base / "novos" / "1_1" / "novo.json"
            arq.parent.mkdir(parents=True)
            arq.write_text(json.dumps({"id": "1_1", "arquivos": [], "classificacao": []}))

            with (
                patch.object(sei_unidades, "BASE", base),
                patch.object(pn.N, "BASE", base),
                patch.object(pn, "PASTA_NOVOS", base / "novos"),
                patch.object(pn.N, "Painel"),
                patch.object(pn.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
                patch.object(pn.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
                patch.object(pn, "mostrar_novo"),
                patch.object(pn.AN, "escolher_slot_avulso", return_value="conta1"),
                patch.object(pn.AN.CC, "ativo", return_value="conta1"),
                patch.object(pn.AN, "achar_claude", return_value="simulado"),
                patch.object(pn.AN, "rodar_claude", return_value=(1, "falha simulada")) as executor,
                patch.object(pn.Q, "explicar_claude", return_value="Falha simulada"),
            ):
                with sei_unidades.usar("GERCON"):
                    pn.classificar_novo("1_1")
            instrucao = executor.call_args.args[0]
            self.assertIn(str(arq.parent.resolve()) + "/", instrucao)
            self.assertNotIn(str(arq), instrucao)
            self.assertIn(str(lista), instrucao)

    def test_b1_nova_pendencia_no_mesmo_minuto_abre_revisao(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            digitos = "00180000000001"
            minuto = 1_790_000_040

            def publicar(pendencia, segundo):
                arq.write_text(json.dumps({"pendencias": [pendencia], "profundidade": "minuciosa"}))
                os.utime(arq, (minuto + segundo,) * 2)

            with (
                patch.object(rd.AN, "pasta_do_processo", return_value=pasta),
                patch.object(rd.N, "enviar"),
                patch.object(rd, "mostrar_pendencia"),
                patch.object(rd, "oferecer_peca") as oferecer,
                patch.object(rd.PN, "ler_modelos", return_value=[
                    {"id": "at_correcoes"}, {"id": "at_aprovacao"},
                ]),
                patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
            ):
                publicar("Anexar documento A", 1)
                rd.produzir_analise(digitos)
                rd.marcar_pendencia(digitos, 0, "descartada")
                oferecer.reset_mock()
                publicar("Corrigir projeto B", 35)
                rd.produzir_analise(digitos)

                itens = rd.ler_revisao(digitos)["itens"]
                self.assertEqual([(i["texto"], i["status"]) for i in itens], [("Corrigir projeto B", "pendente")])
                oferecer.assert_not_called()

    def test_b2_falha_na_redacao_preserva_descarte_confirmado(self):
        with TemporaryDirectory() as tmp:
            arq = Path(tmp) / "1_1.json"
            anterior = {"id": "1_1", "numero": "00.00.000000001-0", "texto": "Texto vigente"}
            arq.write_text(json.dumps(anterior))
            entregar = Mock()

            def falhar(*args, vigente, **_):
                rd.tratar_botao_minuta("mxs", "1_1", 42)
                rd.N.editar.assert_called_once_with(42, "✖️ Minuta descartada.")
                self.assertFalse(arq.exists())
                vigente.restaurar()      # restauração feita pelo executor antes de devolver a falha
                self.assertFalse(arq.exists())
                return 1, "falha simulada"

            with (
                patch.object(rd, "pasta_minutas", return_value=arq.parent),
                patch.object(rd.AN, "achar_claude", return_value="simulado"),
                patch.object(rd.AN, "instrucao_de", return_value="instrução simulada"),
                patch.object(rd.AN, "rodar_claude", side_effect=falhar),
                patch.object(rd.N, "editar"),
                patch.object(rd.N, "Painel"),
                patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
                patch.object(rd.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
                patch.object(rd.Q, "explicar_claude", return_value="Falha simulada"),
            ):
                rd.processar_minuta("1_1", "Ajustar minuta", entregar)
            self.assertFalse(arq.exists())
            entregar.assert_not_called()
