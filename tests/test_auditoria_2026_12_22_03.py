import json
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_ia_f5_minuciosa as f5
from sei_bot import AN, CM, DC, FP, GS, N, RT, SC, US
from jasei import avisos_norma as AV, mensagem_do_dia as MD, uso_noite as UN


class Auditoria03(unittest.TestCase):
    def mock(self, obj, nome, **opcoes):
        return self.enterContext(patch.object(obj, nome, **opcoes))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mock(N, "BASE", new=self.base)
        self.mock(N, "ATUAL", new=threading.local())
        N.ATUAL.chat = N.CHAT_ID
        self.mock(N, "tarefa", new=N.Tarefa())
        self.mock(N, "analise_da_fila", new=N.Tarefa())
        self.mock(N, "Painel")
        self.mock(N, "evento")
        self.mock(N, "api", return_value={"ok": True})
        self.enviar = self.mock(N, "enviar", return_value=1)
        self.editar = self.mock(N, "editar")
        self.enterContext(patch.dict(RT.ROTINA, clear=True, ultima=f"noite {AN.data_da_noite()}",
                                     em_curso=True, etapa="profundas", repescar=["caixas"]))

    def repescagem(self, analisar):
        self.mock(RT, "REPESCAR_NOS_TESTES", new=True)
        self.mock(RT, "REPESCAGEM_MIN", new=0)
        self.mock(AN, "dentro_da_rotina", return_value=True)
        self.mock(CM, "unidades_coletadas", return_value=["GEREST"])
        self.mock(CM, "analisar_novos_da_unidade", side_effect=analisar)
        self.assertTrue(N.tarefa.ocupar("rotina da noite"))
        N.tarefa.grupo = "rotina"

    def test_01_pedido_durante_repescagem(self):
        iniciou = threading.Event()
        self.repescagem(lambda *a, **k: FP.ceder(N.tarefa_atual(), lambda: False))
        self.mock(FP, "_gravar")
        self.mock(FP, "_avisar")
        FP.pedir("teste", iniciou.set)
        rotina = threading.Thread(target=RT._repescar_sem_ia, daemon=True)
        rotina.start()
        try:
            self.assertTrue(iniciou.wait(1))
            rotina.join(1)
            self.assertFalse(rotina.is_alive())
        finally:
            N.tarefa.liberar()
            rotina.join(1)

    def test_02_vaga_livre_apos_repescagem(self):
        def analisar(*args, **kwargs):
            N.tarefa_atual().nome = "análise de " + f5.NUMERO
        self.repescagem(analisar)
        RT._repescar_sem_ia()
        N.tarefa.liberar()
        self.assertTrue(FP._livre())

    def test_03_correcao_antes_de_publicar(self):
        caso = f5.MinuciosaF5()
        self.addCleanup(caso.doCleanups)
        caso.setUp()

        def rodada(area, pendentes, *args):
            for chave in pendentes:
                caso.item(area, pendentes, chave)
            caso.publicar(area)
            N._gravar_json_atomico(caso.pasta / "correcao.json", [{"texto": "120 m²"}])
            return 0, "ok"

        caso.ofertas.append(f5.CLAUDE)
        caso.proximas.append(rodada)
        self.assertFalse(caso.analisar()[0])
        self.assertEqual(caso.ler(caso.pasta / "analise.json"), caso.vigente)
        retomada = RT.EtapasMinuciosa(f5.NUMERO, caso.pasta)
        self.assertFalse(retomada.parcial().get("completa"))
        self.assertFalse(retomada.faltam())

    def botao(self, prefixo, nome=None):
        linhas = self.editar.call_args.kwargs["botoes"]["inline_keyboard"]
        dado = next(b["callback_data"] for linha in linhas for b in linha
                    if b["callback_data"].startswith(prefixo) and (not nome or b["text"] == nome))
        self.assertLessEqual(len(dado.encode()), 64)
        return dado.split(":", 1)[1]

    def test_04_etapa_de_outra_caixa(self):
        r = self.mock(N, "modulo_resumo").return_value
        r.carregar.return_value = (True, {}, {}, None)
        r.ETAPAS = {"novo": "Novo"}
        self.mock(N, "identificacao_processo")
        alterar = self.mock(GS, "alterar_gestao")
        with GS.sei_unidades.usar("GEREST"):
            GS.menu_gestao("123", 1)
            dado = self.botao("ge:")
        with GS.sei_unidades.usar("GERCON"):
            GS.tratar_botao_gestao("ge", dado, 1)
            GS.tratar_botao_gestao("ge", "123:novo", 1)
        alterar.assert_not_called()
        self.assertIn("de novo", self.enviar.call_args.args[0])

    def test_05_falha_no_resumo_da_retomada(self):
        self.mock(CM, "unidades_coletadas", return_value=[])
        self.mock(RT.PZ, "conferir_pontos_da_noite")
        self.mock(RT, "manutencao_da_rotina")
        self.mock(RT, "_arq_uso_noite", side_effect=OSError("resumo"))
        with self.assertRaisesRegex(OSError, "resumo"):
            RT.rotina_continuar(True, pular_profundas=True, pular_triagens_antigas=True)
        for estado in (RT.ROTINA, json.loads((self.base / "estado/_rotina.json").read_text())):
            self.assertFalse(estado["em_curso"])
            self.assertEqual((estado["etapa"], estado["parou_em"]), ("interrompida", "pontos"))

    def test_06_repescar_na_mesma_noite(self):
        RT.gravar_rotina(repescar=["caixas"])
        salvo = RT.ler_interrupcao()[1]

        def analisar(*args, **kwargs):
            RT.gravar_rotina(etapa="profundas")
            self.assertEqual(RT.ler_interrupcao()[1]["repescar"], ["caixas"])

        self.repescagem(analisar)
        RT._repescar_sem_ia()
        self.assertEqual(RT.ler_interrupcao()[1]["repescar"], [])
        for noite, esperado in ((salvo["ultima"], ["caixas"]), ("noite 2000-01-01", [])):
            RT.ROTINA.clear()
            RT._restaurar_esperas_ia(dict(salvo, ultima=noite))
            self.assertEqual(RT.ROTINA.get("repescar", []), esperado)

    def test_07_documento_exato_unico(self):
        N._gravar_json_atomico(self.base / "dados.json", {"andamentos": [1]})
        self.mock(AN, "pasta_do_processo", return_value=self.base)
        self.mock(US, "pode_ver_processo", return_value=True)
        self.mock(CM, "enviar_cartao")
        self.mock(SC, "restricoes_do_processo", return_value=[])
        self.mock(SC, "perguntar_analise_achado")
        self.mock(DC, "cmd_docs")
        abrir = self.mock(DC, "cmd_documento")
        docs = [dict(numsei=n, via="pdf", ordem=i) for i, n in enumerate(("11234567", "1234567"), 1)]
        self.mock(DC, "sei_docs", return_value={"achados": docs})
        SC.mostrar_achado("123", {"numero_sei": "1234567"})
        docs.append(docs[1])
        SC.mostrar_achado("123", {"numero_sei": "1234567"})
        abrir.assert_called_once_with("123", 2)

    def test_08_responsavel_reordenado(self):
        self.mock(N, "identificacao_processo")
        self.mock(GS, "menu_gestao")
        alterar = self.mock(GS, "alterar_gestao")
        nomes = ["Bruno", "Carlos"]
        self.mock(GS, "responsaveis_possiveis", return_value=nomes)
        GS.tratar_botao_gestao("gr", "123:" + GS.sei_unidades.ativa(), 1)
        dado = self.botao("gu:", "Carlos")
        nomes.insert(0, "Ana")
        GS.tratar_botao_gestao("gu", dado, 1)
        GS.tratar_botao_gestao("gu", "123:1", 1)
        alterar.assert_called_once_with("123", "responsavel", "Carlos")

    def test_09_carrossel(self):
        comum = dict(t="2026-12-22T01:00:00", processo=f5.NUMERO, unidade="GEREST", analise="aprofundada")
        eventos = [dict(comum, tipo="claude", conta="conta1", chamada="minuciosa", finalidade="analise"),
                   dict(comum, tipo="analise_processo", conta="conta1"),
                   dict(comum, tipo="minuciosa_fundo", motor="carrossel", resultado="ok")]
        analises, gastos = UN._agrupar(eventos, "conta2")
        self.assertEqual(([a["conta"] for a in analises], {k: len(v) for k, v in gastos.items()}),
                         (["conta1"], {"conta1": 1}))

    def test_10_bom_dia_parcial(self):
        agora = datetime(2026, 11, 30, 7)
        self.mock(MD.PZ, "relatorio_da_manha")
        self.mock(US, "ler_usuarios", return_value={"usuarios": {}})
        self.mock(MD, "montar", return_value=["um", "dois"])
        liberar = self.mock(N, "enviar_adiadas")
        self.enviar.side_effect = [1, None, 0]
        MD.enviar_mensagens(agora)
        self.assertFalse(MD.concluida_hoje(agora))
        liberar.assert_not_called()
        MD.enviar_mensagens(agora)
        self.assertTrue(MD.concluida_hoje(agora))
        liberar.assert_called_once()

    def test_10_pessoa_que_bloqueou_nao_segura_os_outros(self):
        self.mock(MD.PZ, "relatorio_da_manha")
        self.mock(US, "ler_usuarios", return_value={"usuarios": {}})
        self.mock(MD, "montar", return_value=["um"])
        self.mock(N, "enviar_adiadas")
        self.enviar.side_effect = None
        self.enviar.return_value = None
        MD.enviar_mensagens(datetime(2026, 11, 30, 7, 5))
        self.assertFalse(MD.concluida_hoje(datetime(2026, 11, 30, 7, 5)))
        MD.enviar_mensagens(datetime(2026, 11, 30, 7, 10))
        self.assertTrue(MD.concluida_hoje(datetime(2026, 11, 30, 7, 10)))

    def test_estado_do_robo_estragado_recomeca(self):
        arq = N.BASE / "estado" / "_rotina.json"
        arq.parent.mkdir(parents=True, exist_ok=True)
        arq.write_text("{")
        RT.ROTINA.pop("_carregado", None)
        RT.gravar_rotina(etapa="varredura")
        self.assertEqual(RT.ler_interrupcao()[1]["etapa"], "varredura")
        self.assertEqual(arq.with_name("_rotina.json.corrompido").read_text(), "{")
        arq.write_text("{")                      # já carregado: a memória regrava por cima
        RT.gravar_rotina(etapa="profundas")
        self.assertEqual(RT.ler_interrupcao()[1]["etapa"], "profundas")

    def test_11_pdf_indisponivel(self):
        self.mock(US, "unidades_do_chat", return_value=["GEREST"])
        pdf = self.base / "ato.pdf"
        AV.adicionar("ato", ["GEREST"], "Segue o PDF", [pdf])
        self.assertEqual(AV.enviar_para(101), 0)
        self.enviar.assert_not_called()
        pdf.touch()
        N.api.side_effect = [{"ok": False}, {"ok": True}]
        self.assertEqual(AV.enviar_para(101), 0)
        self.assertEqual(AV.enviar_para(101), 1)
        self.enviar.assert_called_once()

    def test_12_ping_ocupado(self):
        self.enterContext(patch.dict(SC.SESSAO))
        self.mock(SC, "datetime").now.return_value = datetime(2026, 12, 22, 11)
        self.mock(SC, "recuperar_sessao", return_value=2)
        self.mock(SC.time, "sleep", side_effect=[None] * 5 + [StopIteration])
        self.mock(N, "verificar_sessao", side_effect=[2, 2, 2, 6, 0])
        avisos = []
        self.enviar.side_effect = lambda *a, **k: avisos.append(SC.SESSAO["codigo"])
        with self.assertRaises(StopIteration):
            SC.laco_sessao()
        self.assertEqual(avisos, [2, 0])

    def test_13_ano_incompleto(self):
        for ano in ("2", "202", "20275", ""):
            with self.assertRaises(ValueError):
                GS.interpretar_prazo(f"10/01/{ano} resposta")
        for ano in ("27", "2027"):
            self.assertEqual(GS.interpretar_prazo("10/01/" + ano)[0].year, 2027)

    def test_p8_trava_ate_reabrir(self):
        (self.base / "abrir_chrome_sei.sh").touch()
        estados = []

        def reabrir(*args, **kwargs):
            estados.append(SC.chrome_em_uso() and kwargs.get("close_fds") is True)
            return SimpleNamespace(returncode=0, stdout="ok")

        self.mock(SC.subprocess, "run", side_effect=reabrir)
        self.mock(SC, "tem_credencial", return_value=True)
        self.mock(SC, "entrar_no_sei", side_effect=lambda **k: estados.append(SC.chrome_em_uso()))
        SC.trocar_modo_chrome("oculto")
        self.assertEqual(estados, [True, False])
        estados.clear()
        self.mock(SC.time, "sleep")
        self.mock(SC, "chrome_na_porta", side_effect=[False, True])
        SC.trocar_modo_chrome("visivel")
        self.assertEqual(estados, [True, True, False])
