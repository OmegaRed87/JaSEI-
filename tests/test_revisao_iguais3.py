"""Regressões da terceira revisão. SEI, Claude e Telegram simulados."""
import importlib
import json
import threading
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import test_revisao_agy_iguais as fixtures

N, RT, CM, AN, SC, U = fixtures.N, fixtures.RT, fixtures.CM, fixtures.AN, fixtures.SC, fixtures.U
NOITE, NUMERO = fixtures.NOITE, fixtures.NUMERO


class RevisaoIguais3(TestCase):
    setUp = fixtures.RevisaoAgyIguais.setUp
    unidades_reais = staticmethod(CM.unidades_coletadas)

    def test_8_recarga_de_outros_modulos_e_adiada_durante_rotina_e_recuperacao(self):
        for nome in ("sei_relacionados", "sei_relatorio_conferencia", "sei_calculos", "sei_dwg"):
            with self.subTest(nome=nome):
                modulo = SimpleNamespace(__name__=nome, __file__=__file__)
                with (patch.dict(N._MODULO_LIDO_EM, clear=True),
                      patch.dict(RT.ROTINA, em_curso=True, recuperacao_em_curso=""),
                      patch.object(importlib, "reload", return_value=modulo) as recarregar):
                    for sigla in ("DIRPPO", "GERCON"):
                        with U.usar(sigla):
                            self.assertIs(N._recarregar(modulo), modulo)
                    RT.ROTINA.update(em_curso=False, recuperacao_em_curso=f"noite {NOITE}")
                    self.assertIs(N._recarregar(modulo), modulo)
                    recarregar.assert_not_called()
                    RT.ROTINA["recuperacao_em_curso"] = ""
                    for sigla in ("DIRPPO", "GERCON"):
                        with U.usar(sigla):
                            self.assertIs(N._recarregar(modulo), modulo)
                    recarregar.assert_called_once_with(modulo)

    def test_9_parar_e_kill_encerram_rotina_em_saidas_e_profundas(self):
        for etapa in ("saidas", "profundas"):
            for kill in (False, True):
                with (self.subTest(etapa=etapa, kill=kill), patch.dict(RT.ROTINA, em_curso=True, ultima="noite teste"),
                      patch.dict(N.KILL, ativo=False), patch.dict(RT.MINUC), patch.dict(RT.FUNDO),
                      patch.dict(CM.D.DOM), patch.dict(RT.RETOMADA, msg=None), patch.dict(RT.RECUPERACAO, msg=None),
                      patch.object(CM, "gravar_kill"), patch.object(CM, "matar_filhos"),
                      patch.object(CM, "pausar_fundo"), patch.object(RT, "resolver_queda"),
                      patch.object(N, "verificar_sessao") as sessao, patch.object(RT.G, "atualizar_tabelas_precos") as tabelas):
                    N.enviar.reset_mock()

                    def interromper():
                        if kill:
                            CM.finalizar_tudo()
                        else:
                            CM.cmd_parar("")

                    def revisar(*args, **kwargs):
                        if etapa == "saidas":
                            interromper()
                        return 0, [], False

                    def aprofundar(_painel):
                        interromper()
                        return 0, 0

                    with (patch.object(AN, "revisar_saidas", side_effect=revisar),
                          patch.object(RT, "aprofundar_ate_o_fim", side_effect=aprofundar) as profunda):
                        RT.rotina_continuar()
                    self.assertEqual(profunda.call_count, int(etapa == "profundas"))
                    self.assertEqual(RT.ROTINA["etapa"], "fim" if kill else "interrompida")
                    self.assertEqual(RT.ROTINA["parou_em"], etapa)
                    self.assertFalse(N.tarefa.ocupada())
                    sessao.assert_not_called()
                    tabelas.assert_not_called()
                    self.assertFalse(any("Resumo da rotina" in c.args[0] for c in N.enviar.call_args_list))

    def test_9_parada_durante_ping_impede_atualizacao_de_tabelas(self):
        N.tarefa.ocupar("rotina da noite")
        limpeza = {"bytes": 0, "categorias": {}, "erros": []}
        modulo = Mock(limpar=Mock(return_value=limpeza), diagnosticar=Mock(return_value=[]), texto=Mock(return_value=""))

        def ping():
            N.tarefa.interromper()
            return 0

        with (patch.object(N, "_recarregar", return_value=modulo),
              patch.object(N, "verificar_sessao", side_effect=ping),
              patch.object(RT.G, "atualizar_tabelas_precos") as tabelas):
            RT.manutencao_da_rotina()
        tabelas.assert_not_called()

    def test_10_parar_durante_espera_cancela_inicio_da_varredura(self):
        N.tarefa.ocupar("tarefa anterior")
        with (patch.dict(RT.ROTINA, em_curso=True), patch.dict(RT.RECUPERACAO),
              patch.object(CM, "varredura_rodando", return_value=False), patch.object(CM, "pausar_fundo"),
              patch.object(RT, "resolver_queda"), patch.object(RT, "analisar_caixas_na_rotina") as iniciar):
            def parar_e_liberar(_):
                CM.cmd_parar("")
                N.tarefa.liberar()

            with patch.object(RT.time, "sleep", side_effect=parar_e_liberar):
                RT.varrer_na_rotina()
            iniciar.assert_not_called()
            self.assertFalse(RT.ROTINA["em_curso"])

    def test_10_parar_ou_kill_na_triagem_impede_cartoes_e_planilha(self):
        for kill in (False, True):
            with (self.subTest(kill=kill), patch.dict(N.KILL, ativo=False), patch.dict(RT.ROTINA, em_curso=False),
                  patch.object(N, "ANALISE_ATIVA", True), patch.object(N, "TRIAGEM_NA_LEVE", True),
                  patch.object(AN, "precisa_analisar", return_value=True), patch.object(AN, "guardar_para_a_noite"),
                  patch.object(AN, "cartoes_da_leve") as cartoes, patch.object(CM, "gerar_planilha_silenciosa") as planilha):
                def triagem(*args):
                    if kill:
                        N.KILL["ativo"] = True
                    else:
                        N.tarefa.interromper()
                    return [], [NUMERO]

                def rodar(_nome, _cmd, fim, *, ao_ler, **kwargs):
                    ao_ler("LEVE: " + json.dumps({"novos": [NUMERO]}))
                    fim(0, [])

                with (patch.object(AN, "triagem_inicial", side_effect=triagem),
                      patch.object(N, "rodar_em_segundo_plano", side_effect=rodar)):
                    RT.conferencia_leve("09:00")
                cartoes.assert_not_called()
                planilha.assert_not_called()

    def test_11_sondas_sao_serializadas_entre_si_sem_ocupar_a_trava_do_modelo(self):
        iniciou, libera, segundo = threading.Event(), threading.Event(), threading.Event()
        chamadas = []

        def rodar(*_args, **kwargs):
            chamadas.append(kwargs["env"])
            if len(chamadas) == 1:
                iniciou.set()
                self.assertTrue(libera.wait(2))
            else:
                segundo.set()
            return Mock(returncode=0, stdout="")

        with (N.vez_do_claude(lambda: False), patch.object(AN, "achar_claude", return_value="claude"),
              patch.object(N.subprocess, "run", side_effect=rodar)):
            a = threading.Thread(target=RT.Q.ler_uso_pelo_claude_code, args=({"A": "1"},), daemon=True)
            b = threading.Thread(target=RT.Q.ler_uso_pelo_claude_code, args=({"B": "1"},), daemon=True)
            a.start()
            self.assertTrue(iniciou.wait(2))
            b.start()
            try:
                self.assertFalse(segundo.wait(0.05))
            finally:
                libera.set()
                a.join(2)
                b.join(2)
        self.assertEqual(chamadas, [{"A": "1"}, {"B": "1"}])

    def test_12_espera_de_memoria_continua_ignora_vaga_velha_e_responde_a_parada(self):
        N.tarefa.parar = True
        for kill in (False, True):
            with (self.subTest(kill=kill), patch.dict(N.KILL, ativo=False),
                  patch.dict(RT.MINUC, ativa=True, parar=False, proc=None)):
                def interromper(_):
                    if kill:
                        N.KILL["ativo"] = True
                    else:
                        RT.parar_minuciosa()

                with patch.object(AN.time, "sleep", side_effect=interromper) as dormir:
                    self.assertFalse(AN.aguardar_memoria({"retomar_em": AN.time.time() + 30},
                                                        parar=lambda: RT.MINUC["parar"]))
                dormir.assert_called_once_with(1)

    def test_12_continua_nao_repete_processo_se_espera_de_memoria_cancelar(self):
        with (patch.dict(RT.MINUC, ativa=False),
              patch.object(RT, "gravar_execucao"), patch.object(RT, "_painel_minuc"),
              patch.object(RT, "candidatos_minuciosa", return_value=[("DIRPPO", NUMERO)]),
              patch.object(RT, "minuciosa_de_fundo", return_value="erro") as analisar,
              patch.object(AN, "corte_de_memoria", return_value={"retomar_em": 0}),
              patch.object(AN, "aguardar_memoria", return_value=False) as aguardar):
            RT.minuciosa_continua()
        analisar.assert_called_once_with(NUMERO, origem="continua")
        self.assertTrue(callable(aguardar.call_args.kwargs["parar"]))

    def test_13_codigo_um_avisa_preserva_fila_local_e_le_as_outras_na_ordem_real(self):
        with (patch.object(CM, "unidades_coletadas", self.unidades_reais),
              patch.object(CM, "destinatarios_da_unidade", return_value=[1]),
              patch.object(CM, "coletar_unidade", side_effect=[(1, None)] + [(0, None)] * 3) as ler,
              patch.object(CM, "analisar_novos_da_unidade") as analisar):
            self.assertTrue(CM.rotina_outras_unidades(completa=True, noite=NOITE))
        ordem = ["DIRPPO", "GEREST", "GERCON", "GERAAM"]
        self.assertEqual([c.args[0] for c in ler.call_args_list], ordem)
        self.assertEqual([(c.args[0], c.kwargs["so_fila"]) for c in analisar.call_args_list],
                         list(zip(ordem, [True, False, False, False])))
        self.assertIn("DIRPPO falhou", N.enviar.call_args.args[0])
        with U.usar("DIRPPO"):
            self.assertIsNone(RT.completa_registrada(NOITE))

    def test_13_falha_dos_relacionados_nao_repete_novidades(self):
        with (U.usar("DIRPPO"), patch.object(N, "ANALISE_ATIVA", False),
              patch.object(CM, "gerar_planilha_silenciosa"),
              patch.object(CM, "enviar_novidades", return_value=True) as novas,
              patch.object(CM.R, "avisar_relacionados_novos", side_effect=[False, True]) as relacionados):
            RT.marcar_completa(NOITE)
            for sucesso in (False, True):
                CM.analisar_novos_da_unidade("DIRPPO", notificar=True, noite=NOITE, dia_notificacao=str(NOITE))
                self.assertEqual(RT.completa_notificada(NOITE), sucesso)
        novas.assert_called_once_with(dia=str(NOITE))
        self.assertEqual(relacionados.call_count, 2)

    def test_13_parada_entre_avisos_impede_relacionados_e_itens_seguintes(self):
        N.tarefa.ocupar("análise")
        with (patch.object(N, "modulo_resumo", return_value=Mock(novidades_mensagens=Mock(return_value=["primeira", "segunda"]))),
              patch.object(CM, "prefixo_aviso", return_value=""),
              patch.object(N, "enviar", side_effect=lambda *_a, **_kw: (N.tarefa.interromper(), 1)[1]) as envia,
              patch.object(CM.time, "sleep")):
            self.assertFalse(CM.enviar_novidades())
        envia.assert_called_once_with("primeira", html=True)
        with (patch.object(CM, "enviar_novidades") as novas, patch.object(CM.R, "avisar_relacionados_novos") as rel,
              patch.object(CM, "gerar_planilha_silenciosa") as planilha):
            CM.analisar_novos_da_unidade("DIRPPO", notificar=True, noite=NOITE)
        novas.assert_not_called()
        rel.assert_not_called()
        planilha.assert_not_called()

    def test_14_fila_da_leve_impoe_prazo_da_noite_so_na_execucao_noturna(self):
        fim = datetime(2026, 11, 30, 6)
        fila = {NUMERO: "2026-11-29T17:00:00"}

        def analisar(numero, painel):
            self.assertEqual(N.tarefa_atual().prazo_claude, None if diurna else fim.timestamp())
            return True, ""

        for diurna in (False, True):
            with (
                self.subTest(diurna=diurna),
                patch.object(AN, 'fim_da_noite', return_value=fim),
                patch.object(AN, 'ler_fila_da_noite', return_value=fila.copy()),
                patch.object(AN, '_classificar_fila_da_noite', return_value=({NUMERO: 0}, [])),
                patch.object(AN, 'pasta_em_caixa', return_value=self.base),
                patch.object(AN.piloto, 'consultar', return_value={'ok': True}),
                patch.object(AN, 'analisar_processo_agora', side_effect=analisar) as executar,
            ):
                AN.analisar_fila_da_noite(recuperacao_diurna=diurna)
            executar.assert_called_once()
            self.assertIsNone(N.tarefa.prazo_claude)

    def test_14_recuperacao_grava_execucao_antes_da_primeira_leitura(self):
        arq = self.base / "estado" / "_execucao.json"

        def recuperar(**kwargs):
            self.assertEqual(json.loads(arq.read_text())["recuperacao"], f"noite {NOITE}")
            return True

        with (patch.dict(RT.RECUPERACAO, escolhido=False, msg=None, noite=NOITE), patch.dict(RT.ROTINA),
              patch.object(RT, "ARQ_EXECUCAO", arq), patch.object(CM, "varredura_rodando", return_value=False),
              patch.object(RT, "datetime", wraps=datetime) as relogio,
              patch.object(CM, "rotina_outras_unidades", side_effect=recuperar) as rodar):
            relogio.now.return_value = datetime(2026, 11, 30, 9)
            RT.escolher_recuperacao("agora")
        rodar.assert_called_once()
