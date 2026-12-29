"""29/12/2026 (dono): botões e cartões respondem logo."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_resumo as R
import sei_unidades as U
from jasei import comandos as CM
from jasei import nucleo as N
from jasei import roteador as RO


class TestCaixaRapida(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.estado, self.caixa = Path(tmp.name) / "estado", Path(tmp.name) / "caixa"
        self.estado.mkdir()
        self.caixa.mkdir()
        self.n, self.relogio = 0, 1000.0
        self.feita = threading.Event()

        def montar(indice_pronto=False):
            self.n += 1
            self.indice_pronto = indice_pronto
            if self.n > 1:
                self.feita.set()
            return [{"Processo": str(self.n)}]
        for alvo in (patch.object(R, "estado_dir", lambda: self.estado), patch.object(R, "caixa_dir", lambda: self.caixa),
                     patch.object(R, "_processos_na_caixa", montar), patch.dict(U.__dict__, {"_CACHE_CAIXA": {}, "_CAIXA_MONTANDO": set()}),
                     patch.object(R.time, "time", lambda: self.relogio)):
            alvo.start()
            self.addCleanup(alvo.stop)
        self.gravar("23.18.json", 1)

    def gravar(self, nome, marca):
        (self.estado / nome).write_text("{}")
        os.utime(self.estado / nome, ns=(marca, marca))

    def ver(self, **k):
        return R.processos_na_caixa(**k)[0]["Processo"]

    def test_arquivo_de_controle_nao_anula_a_lista(self):
        self.ver()
        self.gravar("_execucao.json", 5)
        self.gravar("_chrome_teto.json", 5)
        self.assertEqual(self.ver(), "1")

    def test_tela_mostra_a_guardada_e_monta_a_nova_depois(self):
        self.ver(rapido=True)
        self.assertTrue(self.indice_pronto)
        self.gravar("23.18.json", 9)
        self.assertEqual(self.ver(rapido=True), "1")
        self.assertTrue(self.feita.wait(5))
        for _ in range(100):
            if not U._CAIXA_MONTANDO:
                break
            threading.Event().wait(0.02)
        self.assertEqual(self.ver(rapido=True), "2")

    def test_escolha_da_pessoa_aparece_na_hora(self):
        self.ver(rapido=True)
        self.gravar("_prazos.json", 7)
        self.assertEqual(self.ver(rapido=True), "2")

    def test_lista_vencida_e_relatorio_releem_antes(self):
        self.ver()
        self.relogio += 31
        self.assertEqual(self.ver(), "2")
        self.assertFalse(self.indice_pronto)
        self.relogio += R.VALIDADE_RAPIDA + 1
        self.assertEqual(self.ver(rapido=True), "3")


class TestDigitando(unittest.TestCase):
    def test_so_avisa_quando_demora_e_para_no_fim(self):
        avisos, fim = [], threading.Event()
        u = {"message": {"chat": {"id": 7}}}
        with patch.object(N, "api", lambda m, *a, **k: avisos.append(m)), patch.object(RO.US, "nivel_de", lambda c: "admin"):
            fim.set()
            RO._digitando(u, fim)
            self.assertEqual(avisos, [])

            class Fim:
                voltas = iter((False, False, True))

                def wait(self, _):
                    return next(self.voltas)
            RO._digitando(u, Fim())
        self.assertEqual(avisos, ["sendChatAction"] * 2)


class TestPreparo(unittest.TestCase):
    def test_refaz_o_indice_noutro_processo_e_uma_vez_por_mudanca(self):
        rodadas, voltas = [], []

        def dormir(s):
            voltas.append(s)
            if len(voltas) == 3:
                raise SystemExit
        with patch.object(CM.time, "sleep", dormir), patch.object(U, "perfis", lambda: {"GERCON": {}}), \
                patch.object(N, "modulo_resumo", lambda: R), patch.object(R, "_assinatura_caixa", lambda: (("e", 1), (2, 3))), \
                patch.object(R, "processos_na_caixa", lambda rapido=False: []), patch.dict(CM.RT.ROTINA, {"em_curso": False}), \
                patch.object(CM.subprocess, "run", lambda *a, **k: rodadas.append(k["env"]["SEI_UNIDADE"])):
            self.assertRaises(SystemExit, CM.laco_caixas)
        self.assertEqual(rodadas, ["GERCON"])


if __name__ == "__main__":
    unittest.main()
