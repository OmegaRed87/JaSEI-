"""Rotinas automáticas com quatro caixas e subprocessos simulados."""
import json
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import sei_bot
import sei_unidades as U

N, CM, RT, AN = sei_bot.N, sei_bot.CM, sei_bot.RT, sei_bot.AN
UNIDADES = ["DIRPPO", "GEREST", "GERCON", "GERAAM"]
NUMERO = "26180000000011"


class CaixasIguaisTests(unittest.TestCase):
    def setUp(self):
        pasta = self.enterContext(tempfile.TemporaryDirectory())
        base = Path(pasta)
        (base / "estado").mkdir()
        self.enterContext(patch.object(U, "BASE", base))
        self.enterContext(patch.object(N, "BASE", base))
        self.enterContext(patch.object(CM, "unidades_coletadas", return_value=UNIDADES))
        self.enterContext(patch.object(N, "tarefa", N.Tarefa()))
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "Painel"))

    def rodar_leve(self, codigos):
        linha = []

        def abrir(cmd, *, env, **kwargs):
            sigla = cmd[-1]
            self.assertEqual(cmd[1:], ["sei_caixa.py", "--leve", "--unidade", sigla])
            self.assertEqual(sigla, env["SEI_UNIDADE"])
            self.assertEqual(sigla, U.ativa())
            linha.append(("lê", sigla))
            codigo = codigos.get(sigla, 0)
            stdout = ["LEVE: " + json.dumps({"novos": [NUMERO]})] if not codigo else []

            def esperar():
                linha.append(("terminou", sigla))
                return codigo

            return Mock(stdout=stdout, wait=esperar)

        def registrar(etapa, resultado=None):
            def chamar(*args):
                linha.append((etapa, U.ativa()))
                return resultado
            return chamar

        with (patch.object(N.subprocess, "Popen", side_effect=abrir),
              patch.object(AN, "corte_de_memoria", return_value=None),
              patch.object(N, "ANALISE_ATIVA", True),
              patch.object(N, "TRIAGEM_NA_LEVE", True),
              patch.object(AN, "precisa_analisar", return_value=True),
              patch.object(N, "identificacao_processo", side_effect=str),
              patch.object(AN, "guardar_para_a_noite", side_effect=registrar("guarda")),
              patch.object(AN, "triagem_inicial", side_effect=registrar("triagem", ([], [NUMERO]))),
              patch.object(AN, "cartoes_da_leve", side_effect=registrar("cartões")),
              patch.object(CM, "gerar_planilha_silenciosa", side_effect=registrar("planilha"))):
            RT.conferencia_leve("09:00")
        return linha

    def test_leve_trata_todas_as_caixas_antes_de_avancar(self):
        etapas = ("lê", "terminou", "guarda", "triagem", "cartões", "planilha")
        self.assertEqual(self.rodar_leve({}), [(etapa, s) for s in UNIDADES for etapa in etapas])
        self.assertFalse(N.tarefa.ocupada())

    def test_leve_pula_codigo_7_em_silencio_e_para_no_6(self):
        linha = self.rodar_leve({"DIRPPO": 7, "GERCON": 6})
        self.assertEqual([s for etapa, s in linha if etapa == "lê"], UNIDADES[:3])
        self.assertEqual([s for etapa, s in linha if etapa == "guarda"], ["GEREST"])
        N.Painel.return_value.concluir.assert_called_once()
        N.evento.assert_any_call("conferencia_leve", unidade="GERCON", codigo=6)
        N.enviar.assert_not_called()

    def test_leve_pedida_avisa_chrome_ocupado(self):
        with patch.object(N, "rodar_em_segundo_plano", side_effect=lambda nome, cmd, fim, **kw: fim(6, [])):
            RT._conferencia_leve_unidade("GERCON", "")
        self.assertIn(N.MSG_NAVEGADOR_OCUPADO, N.Painel.return_value.concluir.call_args.args[0])

    def test_noite_espera_dois_minutos_sem_avisar(self):
        with (patch.object(RT, "sei_pronto_para_rotina", side_effect=[6, 0]),
              patch.object(AN, "dentro_da_rotina", return_value=True),
              patch.object(RT.time, "sleep") as esperar):
            self.assertTrue(RT.preparar_sei_da_noite())
        self.assertEqual(esperar.call_count, 120)
        N.enviar.assert_not_called()

    def test_noite_avisa_ocupacao_so_no_fim(self):
        with (patch.object(RT, "sei_pronto_para_rotina", return_value=6),
              patch.object(AN, "dentro_da_rotina", return_value=True),
              patch.object(RT.time, "sleep")):
            self.assertFalse(RT.preparar_sei_da_noite())
        N.enviar.assert_called_once()
        self.assertIn("navegador do SEI ficou ocupado", N.enviar.call_args.args[0])

    def test_acompanhamento_ocupado_devolve_rodada_ao_relogio(self):
        r = sei_bot.R
        with (patch.object(r, "ARQ_ACOMP", N.BASE / "estado" / "acomp.json"),
              patch.object(N, "modulo_resumo") as resumo,
              patch.object(N, "rodar_em_segundo_plano", side_effect=lambda nome, cmd, fim, **kw: fim(6, [])),
              patch.object(r.time, "time", return_value=100)):
            resumo.return_value.estado_do_processo.return_value = {}
            r.gravar_acomp({"processos": {NUMERO: {"numero": NUMERO}}, "rodadas": ["anterior", "atual"]})
            r.acomp_conferir(True, ["atual"])
            dados = r.ler_acomp()
        self.assertEqual(dados["rodadas"], ["anterior"])
        self.assertEqual(dados["tentar_apos"], 220)
        self.assertNotIn("ultima_verificacao", dados)
        N.enviar.assert_not_called()

    def test_completa_repete_no_mesmo_painel_e_deixa_troca_inconclusiva_pendente(self):
        painel = N.Painel.return_value
        codigos = iter([6, 8])

        def rodar(nome, cmd, fim, **kw):
            painel.concluir.assert_not_called()
            fim(next(codigos), [])

        CM.unidades_coletadas.return_value = ["GERCON"]
        fila = Mock()
        with (patch.object(N, "rodar_em_segundo_plano", side_effect=rodar),
              patch.object(CM, "esperar_chrome_disponivel", return_value=True),
              patch.object(RT, "marcar_completa") as marcar):
            CM._ler_outras_unidades(fila, noite=datetime(2026, 12, 11).date(), recuperacao_diurna=True)
        N.Painel.assert_called_once()
        self.assertEqual(painel.icone, "⏳")
        painel.concluir.assert_called_once()
        self.assertEqual(painel.concluir.call_args.args[1], "⚠️")
        marcar.assert_not_called()
        fila.put.assert_not_called()
        N.enviar.assert_not_called()

    def test_rotina_das_22h_le_em_ordem_e_analisa_uma_por_vez(self):
        inicio = datetime(2026, 11, 29, 22)
        madrugada = datetime(2026, 11, 30, 1)
        linha = []
        primeira_analise = threading.Event()
        segunda_leitura = threading.Event()

        def coleta(cmd, *, env, **kwargs):
            sigla = U.ativa()
            self.assertEqual(cmd[1:], ["sei_caixa.py", "--unidade", sigla, "--completa", "--sem-limite"])
            self.assertEqual(env["SEI_UNIDADE"], sigla)
            self.assertEqual(env["SEI_DATA_DA_NOITE"], "2026-11-29")
            linha.append(("lê", sigla))
            def esperar():
                self.assertIs(N.tarefa.proc, proc)
                self.assertTrue(N.tarefa.chrome)
                self.assertFalse(N.tarefa.ocupar("pedido manual"))
                if sigla == "GEREST":
                    self.assertTrue(primeira_analise.wait(2))
                    segunda_leitura.set()
                linha.append(("leitura concluída", sigla))
                return 0

            proc = Mock(stdout=[], wait=esperar)
            return proc

        def analisa(sigla, *, notificar, **kwargs):
            linha.append(("analisa", sigla, U.ativa(), N.tarefa_atual() is N.analise_da_fila, notificar))
            if sigla == "DIRPPO":
                primeira_analise.set()
                linha.append(("sobreposição", segunda_leitura.wait(2)))
            linha.append(("análise concluída", sigla))

        with (patch.object(CM.subprocess, "Popen", side_effect=coleta),
              patch.object(CM, "analisar_novos_da_unidade", side_effect=analisa),
              patch.object(RT, "sei_pronto_para_rotina", return_value=0),
              patch.object(AN, "dentro_da_rotina", return_value=False),
              patch.object(CM, "varredura_rodando", return_value=False),
              patch.object(RT, "rotina_continuar", side_effect=lambda **_: linha.append(("profundas",))),
              patch.dict(RT.ROTINA, em_curso=False),
              patch.object(RT.Q, "ler_cota"), patch.object(RT.Q, "teto_semana", return_value=None),
              patch.object(RT.Q, "na_reta_final", return_value=False),
              patch.object(RT, "datetime", wraps=datetime) as relogio):
            relogio.now.return_value = inicio
            RT._rotina_noturna()
            linha.append(("retomada",))
            relogio.now.return_value = madrugada
            RT.varrer_na_rotina()
        primeira_execucao = linha[:linha.index(("retomada",))]
        self.assertEqual([item[1] for item in linha if item[0] == "lê"], UNIDADES)
        self.assertEqual([item for item in primeira_execucao if item[0] == "analisa"],
                         [("analisa", sigla, sigla, True, True) for sigla in UNIDADES])
        self.assertIn(("sobreposição", True), linha)
        for sigla in UNIDADES:
            self.assertLess(linha.index(("leitura concluída", sigla)),
                            linha.index(("analisa", sigla, sigla, True, True)))
        for anterior, seguinte in zip(UNIDADES, UNIDADES[1:]):
            self.assertLess(linha.index(("análise concluída", anterior)),
                            linha.index(("analisa", seguinte, seguinte, True, True)))
        self.assertEqual(primeira_execucao[-1], ("profundas",))
        self.assertFalse(N.tarefa.ocupada())
        mensagem = N.enviar.call_args_list[0].args[0]
        self.assertIn("Rotina da noite iniciada", mensagem)
        self.assertIn("DIRPPO → GEREST → GERCON → GERAAM", mensagem)
        self.assertNotIn("meia-noite", mensagem)

    def test_completa_repete_caixa_interrompida_sem_reler_as_concluidas(self):
        primeira = True
        with U.usar("DIRPPO"):
            RT.marcar_completa(AN.data_da_noite())

        def coleta(sigla, **kwargs):
            nonlocal primeira
            if sigla == "GEREST" and primeira:
                self.assertEqual(U.ativa(), sigla)
                primeira = False
                return 2, None
            return 0, None

        with (patch.object(CM, "coletar_unidade", side_effect=coleta) as ler,
              patch.object(CM, "analisar_novos_da_unidade") as analisar,
              patch.object(AN, "dentro_da_rotina", return_value=True),
              patch.object(N, "ENTRAR_SOZINHO", True),
              patch.object(CM.SC, "tem_credencial", return_value=True),
              patch.object(CM.SC, "entrar_no_sei", return_value=True) as login,
              patch.object(N, "verificar_sessao", return_value=0)):
            self.assertTrue(CM.rotina_outras_unidades(completa=True))
        self.assertEqual([chamada.args[0] for chamada in ler.call_args_list],
                         ["GEREST", "GEREST", "GERCON", "GERAAM"])
        self.assertEqual([chamada.args[0] for chamada in analisar.call_args_list], UNIDADES)
        login.assert_called_once_with(avisar=False, vaga_reservada=True)

    def test_fila_da_noite_analisa_o_pendente_de_todas_quando_o_sei_falha(self):
        vistos = []
        with (patch.object(CM, "coletar_unidade") as coleta,
              patch.dict(RT.ROTINA, em_curso=True),
              patch.object(CM, "varredura_rodando", return_value=False),
              patch.object(RT, "sei_pronto_para_rotina", return_value=4),
              patch.object(N, "ROTINA_SEI_TENTATIVAS", 1),
              patch.object(RT, "rotina_continuar") as continua,
              patch.object(N, "ANALISE_ATIVA", True),
              patch.object(AN, "achar_claude", return_value=True),
              patch.object(AN, "_analisar_caixa_em_lotes"),
              patch.object(AN, "contar_sem_analise", return_value=0),
              patch.object(CM, "gerar_planilha_silenciosa"),
              patch.object(AN, "analisar_fila_da_noite",
                           side_effect=lambda **kw: vistos.append((U.ativa(), kw, N.tarefa_atual().ocupada())))):
            RT.varrer_na_rotina()
        coleta.assert_not_called()
        continua.assert_called_once_with(da_fila=True)
        self.assertEqual(vistos, [(s, {"tarefa_ocupada": True, "recuperacao_diurna": False}, True) for s in UNIDADES])

    def test_kill_durante_a_leitura_impede_as_proximas_caixas(self):
        def coleta(*args, **kwargs):
            N.KILL["ativo"] = True
            return 0, None

        with (patch.object(CM, "coletar_unidade", side_effect=coleta) as ler,
              patch.object(CM, "analisar_novos_da_unidade") as analisa):
            self.assertFalse(CM.rotina_outras_unidades(completa=True))
        ler.assert_called_once_with("DIRPPO", completa=True, noite=AN.data_da_noite(), vaga_reservada=True, recuperacao_diurna=False)
        analisa.assert_not_called()

    def test_profundas_distinguem_o_mesmo_numero_em_caixas_diferentes(self):
        candidatos = []
        analisados = []

        def listar(*, com_chave=False):
            candidatos.append(U.ativa())
            return [((3,), NUMERO)] if com_chave else [NUMERO]

        def analisar(numero, *args, **kwargs):
            analisados.append((U.ativa(), numero))
            return True, ""

        esperado = [(s, NUMERO) for s in UNIDADES]
        with (patch.object(RT, "_candidatos_da_unidade", side_effect=listar),
              patch.object(AN, "dentro_da_rotina", return_value=True),
              patch.object(AN, "analisar_processo_agora", side_effect=analisar),
              patch.object(RT.CC, "rever_noite"),
              patch.object(RT.CC, "permite_com_troca", return_value=(True, "")),
              patch.object(RT.Q, "plano_atualizado"),
              patch.object(RT.Q, "janela_atual"),
              patch.object(RT.Q, "fundo_permite", return_value=(True, "")),
              patch.object(RT.Q, "contar_fundo")):
            self.assertEqual(RT.candidatos_minuciosa(), esperado)
            self.assertEqual(candidatos, UNIDADES)
            self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (4, 4))
        self.assertEqual(analisados, esperado)

    def test_fundo_confere_triagem_em_ordem_e_usa_a_unidade_do_candidato(self):
        vistas = []

        def contar():
            vistas.append(U.ativa())
            return 0

        with (patch.object(RT.time, "sleep", side_effect=[None, StopIteration]),
              patch.dict(RT.ROTINA, em_curso=False),
              patch.dict(RT.MINUC, ativa=False),
              patch.dict(RT.FUNDO, atual=""),
              patch.object(N, "ANALISE_ATIVA", True),
              patch.object(AN, "achar_claude", return_value=True),
              patch.object(AN, "contar_sem_analise", side_effect=contar),
              patch.object(CM, "fundo_pausado_ate", return_value=0),
              patch.object(RT.Q, "plano_atualizado"),
              patch.object(RT.Q, "fundo_permite", return_value=(True, "")),
              patch.object(RT.Q, "cota_permite", return_value=(True, "")),
              patch.object(RT.Q, "janela_atual", return_value=None),
              patch.object(RT, "candidatos_minuciosa", return_value=[("GERCON", NUMERO)]),
              patch.object(RT, "minuciosa_de_fundo", side_effect=lambda *_: vistas.append(U.ativa()))):
            with self.assertRaises(StopIteration):
                RT.laco_fundo()
        self.assertEqual(vistas, UNIDADES + ["GERCON"])
