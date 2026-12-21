import json
from tests.dados_analise import cartao
import os
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_unidades
from jasei import processo_novo as pn, redacao as rd


class TestRevisaoCodex20261123Q(unittest.TestCase):
    def test_a1_classificacao_recebe_lista_oficial_no_recorte(self):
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
                patch.object(pn.AN, "admitir_ia", return_value=nullcontext({"conta": "conta1", "id_cli": "sonnet"})),
                patch.object(pn.AN, "executar_arquivos_avulsos",
                             side_effect=ValueError("Falha simulada")) as executor,
            ):
                with sei_unidades.usar("GERCON"):
                    pn.classificar_novo("1_1")
            _, instrucao, tarefa, entradas, saidas = executor.call_args.args
            self.assertEqual(tarefa, "triagem")
            self.assertEqual(entradas, [(lista, "_tipos_externo.json")])
            self.assertEqual(saidas, ("novo.json",))
            self.assertIn("novo.json e _tipos_externo.json no diretório atual", instrucao)
            self.assertNotIn(str(arq), instrucao)

    def test_b1_nova_pendencia_no_mesmo_minuto_abre_revisao(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            digitos = "00180000000001"
            minuto = 1_790_000_040

            def publicar(pendencia, segundo):
                arq.write_text(json.dumps(cartao(pendencias=[pendencia], profundidade="minuciosa")))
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

            def falhar(*args, **_):
                rd.tratar_botao_minuta("mxs", "1_1", 42)
                rd.N.editar.assert_called_once_with(42, "✖️ Minuta descartada.")
                self.assertFalse(arq.exists())
                raise ValueError("Falha simulada")

            with (
                patch.object(rd, "pasta_minutas", return_value=arq.parent),
                patch.object(rd.N, "chat_atual", return_value=rd.N.CHAT_ID),
                patch.object(rd, "_redigir_avulsa", side_effect=falhar),
                patch.object(rd.N, "editar"),
                patch.object(rd.N, "Painel"),
                patch.object(rd.N, "tarefa", Mock(ocupada=Mock(return_value=False), parar=False)),
                patch.object(rd.N, "em_thread", side_effect=lambda f, _entregar_tarefa=False: f()),
            ):
                rd.processar_minuta("1_1", "Ajustar minuta", entregar)
            self.assertFalse(arq.exists())
            entregar.assert_not_called()
