"""O histórico da coleta não depende da data do índice diário."""
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jasei import varreduras as V, relatorio_sistema as RS


class Andamento(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.estado = self.base / "estado"
        self.estado.mkdir()
        self.ultima = self.estado / "_varredura.json"
        self.ultima.write_text('{"ultima_completa":"2026-12-18T06:19"}')

    def test_interrupcao_e_retomada_nao_substituem_a_data_anterior(self):
        p = V.Progresso(self.estado)
        p.iniciar_lista(353)
        for i in range(202):
            p.registrar({"numero": "000000000000"}, i < 35)
        p.encerrar("conexao")
        texto = V.resumo(self.estado)
        for trecho in ("18/12 06:19", "sem conexão", "202/353", "faltam 151", "35 retomados"):
            self.assertIn(trecho, texto)
        self.assertNotIn("000000000000", (self.estado / V.ARQUIVO).read_text())
        self.assertEqual(json.loads(self.ultima.read_text())["ultima_completa"], "2026-12-18T06:19")

    def test_lista_incompleta_nao_tem_saldo_confiavel(self):
        p = V.Progresso(self.estado)
        p.encerrar("lista")
        self.assertIn("total ainda desconhecido", V.resumo(self.estado))
        self.assertNotIn("faltam", V.resumo(self.estado))

    def test_coleta_terminada_com_erro_individual_e_retomada(self):
        p = V.Progresso(self.estado)
        p.iniciar_lista(2)
        p.registrar({}, True)
        p.registrar({"observacao":"Erro na coleta"}, False)
        self.assertIn("falta fechar a lista", V.resumo(self.estado))
        p.encerrar()
        self.assertIn("1 retomado · 1 com erro", V.resumo(self.estado))
        self.assertNotIn("falta", V.resumo(self.estado))

    def test_dados_ilegiveis_nao_inventam_data(self):
        self.ultima.write_text("[]")
        (self.estado / V.ARQUIVO).write_text('{"situacao":[]}')
        self.assertIn("sem varredura completa registrada", V.resumo(self.estado))

    def test_relatorio_separa_unidades_e_preserva_foto(self):
        outra = self.base / "unidades" / "DIRPPO" / "estado"
        outra.mkdir(parents=True)
        V.Progresso(outra).encerrar("sessao")
        with patch.object(RS, "_medir_filas", return_value=dict(total=0, ativos=0, suspensos=0, atendidos=0, incertos=0)):
            foto = {"usado": 1000, "livre": 500, "pastas": {}, "gravados": {}, **RS._maquina(self.base)}
        fim = datetime(2026, 12, 20, 6, 0)
        texto = " ".join(RS.blocos(fim - timedelta(days=1), fim, self.base, {fim.isoformat(): foto}))
        self.assertIn("GEREST · última completa em 18/12 06:19", texto)
        self.assertIn("DIRPPO · sem varredura completa registrada · sessão encerrada", texto)

    def test_erro_de_medicao_nao_derruba_coleta(self):
        with patch.object(V, "gravar_atomico", side_effect=OSError), patch("builtins.print"):
            p = V.Progresso(self.estado)
            p.iniciar_lista(1)
            p.registrar({}, False)
            p.encerrar()
