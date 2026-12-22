import fcntl
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import sei_bot
import test_gabarito
import test_teste_cego_barravento
from ferramentas import gabarito as G, lotacao_migrar as M, orcamento_gercon as cli
from jasei import orcamento_automatico as A, rotinas as RT, usuarios as US
from scripts import teste_cego_barravento as B
from tests.dados_analise import cartao


class Auditoria14(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(TemporaryDirectory()))

    def cenario(self, classe):
        caso = classe()
        self.addCleanup(caso.doCleanups)
        caso.setUp()
        return caso

    def test_01_migracao_trava_cadastro_e_poupa_gravacao_sem_mudanca(self):
        arq = self.raiz / "usuarios.json"
        arq.write_text('{"usuarios": {"1": {"nivel": "servidor", "lotacao": "GERCON"}}}')

        def conferir(linhas):
            with arq.with_suffix(".lock").open("a") as outra, self.assertRaises(BlockingIOError):
                fcntl.flock(outra, fcntl.LOCK_EX | fcntl.LOCK_NB)

        with patch.object(US, "ARQ_USUARIOS", arq), patch.object(M, "tabela", conferir), \
                patch.object(US, "gravar_usuarios") as gravar, patch("builtins.print"):
            M.main(["--gravar"])
            gravar.assert_not_called()

    def test_02_recarga_com_pedido_posterior_ao_retrato(self):
        estado = self.raiz / "estado"
        estado.mkdir()
        retrato = dict(em=(datetime.now() - timedelta(seconds=5)).isoformat(), tarefa="", rotina="",
                       continua=False, recuperacao="")
        G._gravar_json(estado / "_execucao.json", retrato)
        fila = Mock()
        fila.atividade_servico.return_value = ({}, False)
        with patch.object(cli, "_estado_systemd", return_value=("active", os.getpid())), \
                patch.object(cli, "_systemctl", side_effect=RuntimeError) as ctl, \
                patch.object(cli.time, "sleep", side_effect=lambda _: RT._reservar_manutencao(estado)), \
                patch.object(sei_bot.N.tarefa, "_nome", "assinatura"), self.assertRaisesRegex(RuntimeError, "ocupado"):
            cli.ativar(self.raiz, fila, recarregar=True)
        self.assertNotIn(call("restart"), ctl.call_args_list)

    def test_03_origem_restrita_depois_do_congelamento(self):
        c = self.cenario(test_gabarito.RodarMockTests)
        caso, gold = G._carregar_casos(c.saida)[0]
        origem = Path(gold["origem_pasta"]) / "dados.json"
        dados = G._ler_json(origem)
        restrito = dict(numero=gold["numero"], acesso_restrito=True, unidade="OUTRA")
        G._gravar_json(origem, restrito)
        with self.assertRaises(ValueError):
            G.preparar_area_isolada(caso, gold, c.saida, c.repo)
        G._gravar_json(origem, dados)
        G._gravar_json(caso / "processo" / "dados.json", restrito)
        G._gravar_json(c.saida / "resultados" / "agy" / caso.name / "analise.json", cartao())
        with patch.object(G.subprocess, "run", side_effect=AssertionError("chamou o juiz")), self.assertRaises(ValueError):
            G.avaliar(juiz=True, saida=c.saida, codex_bin="simulado")

    def test_04_retomada_revalida_coleta(self):
        c = self.cenario(test_teste_cego_barravento.TesteCegoBarravento)
        arq = c.autos()
        B.preparar_recorte(c.processo, c.destino)
        G._gravar_json(arq, dict(G._ler_json(arq), acesso_restrito=True))
        with self.assertRaises(ValueError):
            B.preparar_recorte(c.processo, c.destino)

    def test_05_analise_trocada_invalida_entrega(self):
        analise = cartao()
        meta = {"analise_sha256": G._versao_referencia(analise)}
        self.assertTrue(G._entrega_valida({}, analise, meta))
        self.assertFalse(G._entrega_valida({}, dict(analise, pedido="Outro"), meta))

    def test_06_passagem_local_ocupada(self):
        with (self.raiz / "_ciclo.lock").open("a") as trava, patch.object(A, "pasta_fila", return_value=self.raiz), \
                patch.object(A, "habilitado", return_value=True), patch.dict(os.environ), \
                patch.object(cli.sys, "argv", ["orcamento", "--uma-vez-local"]), \
                patch.object(cli, "diagnostico", return_value={"elegiveis_por_estado": {}}), \
                patch("jasei.comandos.carregar_kill"), patch("builtins.print"):
            fcntl.flock(trava, fcntl.LOCK_EX)
            self.assertNotEqual(cli.main(), 0)

    def test_07_destino_rejeitado_ou_ambiguo(self):
        destino = G.extrair_competencia_destino_gold
        self.assertEqual(destino(["NÃO PROCEDE: encaminhar para GERCON.\ndestino: GERAAM"])["destino"], "GERAAM")
        self.assertIsNone(destino(["destino: GERCON", "destino: GERAAM"])["destino"])
        self.assertEqual(destino(["Não encaminhar à GERCON, destino: GERAAM"])["destino"], "GERAAM")

    def test_08_normas_alteram_versao_da_entrada(self):
        c = self.cenario(test_gabarito.RodarMockTests)
        norma = c.repo / "normas" / "regimento.txt"
        norma.parent.mkdir(exist_ok=True)
        versoes = []
        with patch.object(G.subprocess, "run", return_value=Mock(returncode=1, stdout="", stderr="")), \
                patch("jasei.antigravity.comando", return_value=["simulado"]):
            for texto in ("antes", "agora"):
                norma.write_text(texto)
                G.rodar("agy", limite=1, saida=c.saida, repo_base=c.repo, meminfo_path=c.mem_ok)
                versoes.append(G._ler_json(next(c.saida.rglob("meta.json")))["versao_entrada"])
        self.assertNotEqual(*versoes)
