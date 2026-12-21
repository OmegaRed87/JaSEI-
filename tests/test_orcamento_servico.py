"""A ativação explícita opera o serviço já instalado. Nenhum teste chama o systemd real."""
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from ferramentas import orcamento_gercon as cli


class TestAtivar(TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        self.estado = self.raiz / "estado"
        self.estado.mkdir()
        self.execucao = self.estado / "_execucao.json"
        self.retrato = {"em": datetime.now().isoformat(), "rotina": "", "tarefa": "",
                        "continua": False, "recuperacao": ""}
        self.execucao.write_text(json.dumps(self.retrato))
        self.fila = Mock()
        self.fila.habilitado.return_value = True
        self.fila.atividade_servico.return_value = ({}, False)
        self.ctl = self.enterContext(patch.object(cli, "_systemctl"))
        self.ctl.return_value = self.servico()
        self.enterContext(patch.object(cli.time, "sleep", side_effect=AssertionError("espera inesperada")))

    def servico(self, pid=10, estado="active"):
        return f"MainPID={pid}\nActiveState={estado}\nWorkingDirectory={self.raiz}\n"

    def test_ativacao_ja_confirmada_nao_reinicia(self):
        self.fila.atividade_servico.return_value = ({"pid": 10}, True)
        self.assertIn("já está ativa", cli.ativar(self.raiz, self.fila))
        self.ctl.assert_called_once_with("show", "--property=ActiveState,MainPID,WorkingDirectory")

    def test_aguarda_marcador_do_novo_processo(self):
        for antes, acao in ((self.servico(), "restart"), (self.servico(0, "inactive"), "start")):
            with self.subTest(acao=acao):
                self.ctl.reset_mock()
                self.ctl.side_effect = [antes, "", self.servico(11)]
                self.fila.atividade_servico.side_effect = [({}, False), ({"pid": 11}, True)]
                self.assertIn("iniciou a fila", cli.ativar(self.raiz, self.fila))
                self.assertEqual(self.ctl.call_args_list[1], call(acao))

    def test_bloqueia_em_atividade_ou_registro_antigo(self):
        antigo = (datetime.now() - timedelta(minutes=3)).isoformat()
        for campo, valor in (("em", antigo), ("em", None), ("rotina", "varredura"),
                             ("continua", True), ("tarefa", "análise"), ("recuperacao", "coleta")):
            with self.subTest(campo=campo):
                self.execucao.write_text(json.dumps({**self.retrato, campo: valor}))
                with self.assertRaises(RuntimeError):
                    cli.ativar(self.raiz, self.fila)
        self.execucao.write_text(json.dumps(self.retrato))
        (self.estado / "_fila_pedidos.json").write_text("[{}]")
        with self.assertRaises(RuntimeError):
            cli.ativar(self.raiz, self.fila)
        self.assertTrue(all(c.args[0] == "show" for c in self.ctl.call_args_list))

    def test_pausa_instalacao_divergente_e_rodada_inacabada(self):
        self.fila.habilitado.return_value = False
        with self.assertRaises(RuntimeError):
            cli.ativar(self.raiz, self.fila)
        self.ctl.assert_not_called()
        self.fila.habilitado.return_value = True
        self.fila.atividade_servico.return_value = ({"pid": 10, "em_curso": True}, False)
        with self.assertRaises(RuntimeError):
            cli.ativar(self.raiz, self.fila)
        with self.assertRaisesRegex(RuntimeError, "outra instalação"):
            cli.ativar(self.raiz / "outra", self.fila)
        self.assertTrue(all(c.args[0] == "show" for c in self.ctl.call_args_list))

    def test_registro_antigo_e_de_outro_processo_nao_confirmam_partida(self):
        for pid in (10, 99):
            with self.subTest(pid=pid), patch.object(cli.time, "monotonic", side_effect=[0, 0, 121]):
                self.ctl.side_effect = [self.servico(), "", self.servico(11)]
                self.fila.atividade_servico.side_effect = [({}, False), ({"pid": pid}, True)]
                with patch.object(cli.time, "sleep"), self.assertRaisesRegex(RuntimeError, "ainda não confirmou"):
                    cli.ativar(self.raiz, self.fila)
