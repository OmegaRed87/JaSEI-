import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import analise as AN, rotinas as RT


class Minuciosas(unittest.TestCase):
    def setUp(self):
        enviar = patch.object(RT.N, "enviar")
        enviar.start()
        self.addCleanup(enviar.stop)

    def test_fundo_sem_cota_no_claude_usa_gemini(self):
        casos = [((True, ""), "ok"), ((False, "parcial"), "parcial"),
                 ((False, "limite"), "limite"), ((False, "falhou"), "erro")]
        for retorno, esperado in casos:
            with (self.subTest(esperado=esperado),
                  patch.dict(RT.FUNDO, ultima=""), patch.dict(RT.N.KILL, ativo=False),
                  patch.dict(RT.ROTINA, em_curso=False), RT.N.usar_tarefa(RT.N.Tarefa()),
                  patch.object(RT, "_cota_minuciosa_de_fundo", return_value=False),
                  patch.object(AN, "gemini_no_rodizio", return_value=True),
                  patch.object(AN, "analisar_processo_agora", return_value=retorno) as analisar,
                  patch.object(AN, "aplicar_calculos") as calcular,
                  patch.object(RT.N, "vez_do_claude") as vaga,
                  patch.object(RT.N, "evento") as evento, patch.object(RT.subprocess, "Popen") as abrir):
                self.assertEqual(RT._minuciosa_de_fundo(None, "sintético", "fundo", None), esperado)
                analisar.assert_called_once_with("sintético", None, comando="analisar-minucioso.md",
                                                 processo_travado=True, so_gemini=True)
                abrir.assert_not_called()
                vaga.assert_not_called()
                calcular.assert_not_called()
                self.assertEqual(RT.FUNDO["atual"], "")
                self.assertEqual(bool(RT.FUNDO["ultima"]), esperado == "ok")
                self.assertEqual(evento.call_args.args, ("minuciosa_fundo",))
                self.assertEqual(evento.call_args.kwargs["motor"], "gemini")
                self.assertEqual(evento.call_args.kwargs["resultado"], esperado)

    def test_laco_fundo_noturno_aceita_gemini_com_claude_acima_do_teto(self):
        with (patch.object(RT.time, "sleep", side_effect=[None, StopIteration]),
              patch.dict(RT.ROTINA, em_curso=False), patch.dict(RT.MINUC, ativa=False),
              patch.dict(RT.FUNDO, atual=""), patch.dict(RT.N.KILL, ativo=False),
              patch.object(RT.N, "ANALISE_ATIVA", True), patch.object(RT.N, "tarefa", RT.N.Tarefa()),
              patch.object(AN, "achar_claude", return_value="claude"),
              patch.object(AN, "gemini_no_rodizio", return_value=True),
              patch.object(RT.CM, "fundo_pausado_ate", return_value=0), patch.object(RT.Q, "plano_atualizado"),
              patch.object(RT.Q, "fundo_permite", return_value=(False, "teto")),
              patch.object(RT.Q, "virada_permite", return_value=(False, "")),
              patch.object(RT.Q, "periodo_atual", return_value="noturna"),
              patch.object(RT.Q, "janela_atual", return_value=None),
              patch.object(RT, "candidatos_minuciosa", return_value=[("GEREST", "sintético")]),
              patch.object(RT, "minuciosa_de_fundo", return_value="reservada") as profunda):
            with self.assertRaises(StopIteration):
                RT.laco_fundo()
        profunda.assert_called_once_with("sintético", "fundo", so_gemini=True)

    def test_fundo_gemini_respeita_parada_local_e_kill(self):
        for local, esperado in [(True, "pulado"), (False, "parado")]:
            tarefa = RT.N.Tarefa()
            tarefa.nome = "teste"
            tarefa.proc = Mock()

            def analisar(*args, **kwargs):
                if local:
                    self.assertTrue(RT.interromper_fundo(local=True))
                    tarefa.proc.send_signal.assert_called_once_with(RT.signal.SIGKILL)
                else:
                    RT.N.KILL["ativo"] = True
                return False, "Análise interrompida."

            with (self.subTest(local=local), patch.dict(RT.FUNDO), patch.dict(RT.MINUC, parar=False),
                  patch.dict(RT.N.KILL, ativo=False), RT.N.usar_tarefa(tarefa),
                  patch.object(RT, "_cota_minuciosa_de_fundo", return_value=False),
                  patch.object(AN, "gemini_no_rodizio", return_value=True),
                  patch.object(AN, "analisar_processo_agora", side_effect=analisar),
                  patch.object(RT.N, "evento"), patch.object(RT.subprocess, "Popen") as abrir):
                self.assertEqual(RT._minuciosa_de_fundo(None, "sintético", "continua", None), esperado)
                abrir.assert_not_called()
                self.assertNotIn("tarefa_gemini", RT.FUNDO)

    def test_lote_noturno_respeita_escolha_e_cota(self):
        for motor, permite, individual in [("codex2", True, True), ("claude", False, True), ("claude", True, False)]:
            with (self.subTest(motor=motor, permite=permite), TemporaryDirectory() as tmp,
                  patch.object(AN.N, "AGY_MODO", "rodizio"), patch.object(AN, "escolher_motor", return_value=motor),
                  patch.object(AN, "achar_claude", return_value="claude"),
                  patch.object(AN.CC, "permite_com_troca", return_value=(permite, "")),
                  AN.N.usar_tarefa(AN.N.Tarefa()), patch.dict(AN.N.KILL, ativo=False),
                  patch.object(AN, "dentro_da_rotina", return_value=True), patch.object(AN, "fim_da_noite"),
                  patch.object(AN, "contar_sem_analise", side_effect=[2, 2, 0]), patch.object(AN.N, "Painel") as painel,
                  patch.object(AN, "_alvos_pendentes") as pendentes, patch.object(AN.CM, "gerar_planilha_silenciosa"),
                  patch.object(AN, "gemini_no_rodizio", return_value=True), patch.object(AN, "carimbar_lote"),
                  patch.object(AN, "instrucao_de", return_value="triagem"),
                  patch.object(AN, "rodar_claude", return_value=(0, "")) as claude,
                  patch.object(AN, "analisar_processo_agora", return_value=(True, "")) as analisar):
                alvos = [(n, Path(tmp) / n) for n in ("1", "2")]
                pendentes.return_value = alvos
                AN._analisar_caixa_em_lotes(pular_novidades=True, lote=2, lotes_max=1, na_rotina=True)
                if individual:
                    self.assertEqual([c.args[0] for c in analisar.call_args_list], ["1", "2"])
                    self.assertTrue(all(c.kwargs["comando"] == "triar-processo.md" for c in analisar.call_args_list))
                    claude.assert_not_called()
                else:
                    claude.assert_called_once_with("triagem", painel.return_value, lote_noite=("triagem", alvos, False))
                    analisar.assert_not_called()

    def test_lote_com_cota_esgotada_retoma_so_pendentes_ate_a_parada(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            alvos = [(numero, pasta / numero) for numero in ("1", "2", "3")]

            def limite(instrucao, painel, *, lote_noite):
                destino = alvos[0][1]
                destino.mkdir()
                (destino / "analise.json").write_text('{"pedido":"gravado"}')
                AN.registrar_lote_da_noite(lote_noite, "conta1", 0)
                return 1, "usage limit"

            with (patch.object(AN, "_lote_individual", return_value=False), patch.object(AN, "instrucao_de"),
                  patch.object(AN, "rodar_claude", side_effect=limite), patch.object(AN, "carimbar_lote"),
                  patch.object(AN.N, "evento") as evento, patch.dict(RT.ROTINA, em_curso=True),
                  patch.object(AN, "gemini_no_rodizio", return_value=True), patch.object(AN, "achar_claude", return_value=""),
                  patch.object(AN, "analisar_processo_agora", return_value=(True, "")) as analisar):
                codigo, _ = AN._executar_lote("completa", "", alvos, None, Mock(side_effect=[True, False]))
                self.assertEqual(codigo, -3)
                analisar.assert_called_once_with("2", None, comando="analisar-processo.md", so_gemini=True)
                gravado = evento.call_args_list[0]
                self.assertEqual((gravado.args[0], gravado.kwargs["conta"], gravado.kwargs["resultado"]),
                                 ("analise_noite", "conta1", "ok"))

    def test_rotina_registra_motivo_se_interrompida_ao_ceder_a_vaga(self):
        tarefa = RT.N.Tarefa()

        def ceder(tarefa, parar):
            tarefa.parar = True
            return False

        with (patch.object(RT.N, "tarefa", tarefa), patch.object(RT.N, "evento") as evento,
              patch.object(RT, "candidatos_minuciosa", return_value=[("GEREST", "sintético")]),
              patch.object(AN, "dentro_da_rotina", return_value=True), patch.object(RT.FP, "ceder", side_effect=ceder)):
            self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (0, 1))
        evento.assert_called_once_with("rotina", etapa="minuciosas_fim", feitos=0, motivo="rotina interrompida")

    def test_pedido_completo_identifica_documentos_e_paginas(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            desenho = "Projeto (7654321)"
            nomes = [f"Despacho ({1234500 + n})" for n in range(45)]
            coleta = {"documentos": [{"nome": n} for n in nomes] + [
                {"nome": desenho, "desenho": True, "imagens": ["046_img_p1.png", "046_img_p2.png"]}]}
            parcial = {"cobertura": {"documentos_conferidos": [nomes[0]],
                                    "nao_lidos": [{"documento": n, "motivo": "falta leitura"} for n in nomes[1:]]},
                       "pranchas": [{"documento": desenho, "folha": "HID-001 (pág. 1)",
                                     "resultado": "confere", "conferido": "sentido da rede"}]}
            (pasta / "dados.json").write_text(json.dumps(coleta))
            (pasta / "analise.json").write_text(json.dumps(parcial))
            (pasta / "pranchas_conferidas.md").write_text("Registro da conferência anterior")
            pedido = AN.o_que_falta_na_parcial(pasta)
            self.assertIn("Itens pendentes (46)", pedido)
            self.assertIn(f"{nomes[-1]}: falta leitura", pedido)
            self.assertIn(f"{desenho}, folha pág. 2 (046_img_p2.png)", pedido)
            self.assertNotIn("046_img_p1.png", pedido)
            self.assertIn(f"Já conferidos no analise.json (2):\n- {nomes[0]}", pedido)
            self.assertIn("HID-001 (pág. 1): sentido da rede", pedido)
            self.assertIn("Leia também pranchas_conferidas.md por inteiro", pedido)

    def test_prancha_pendente_pelo_carimbo_sem_confundir_com_pagina(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            desenho = "Projeto (7654321)"
            coleta = {"documentos": [{"nome": desenho, "desenho": True,
                                      "imagens": ["001_img_p3.png", "001_img_p7.png"]}]}
            parcial = {"cobertura": {"documentos_conferidos": [desenho]},
                       "pranchas": [{"documento": desenho, "folha": "01/02",
                                     "resultado": "confere"}]}
            (pasta / "dados.json").write_text(json.dumps(coleta))
            pendentes, conferidos = RT.itens_da_parcial(pasta, parcial)
            self.assertEqual(list(pendentes.values()), [f"{desenho}, folha 2/2: falta a linha em pranchas"])
            self.assertIn(f"{desenho}, folha 01/02: confere", conferidos.values())

    def test_avanco_exige_reducao_do_conjunto_e_esgota(self):
        with TemporaryDirectory() as tmp, patch.object(RT.N, "enviar") as aviso:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            estado = pasta / "parcial.json"
            a, b, c = ("Projeto (1234567), folha 1/3", "Projeto (1234567), folha 2/3",
                       "Projeto (1234567), folha 3/3")
            numero, ids = "sintético", ["1"]

            def rodada(itens, lidos, etapa="continuar"):
                vigente = RT.AnaliseVigente(arq)
                parcial = {"pedido": "Pedido", "profundidade": "minuciosa",
                           "cobertura": {"documentos_total": 10, "documentos_lidos": lidos,
                                         "pranchas_total": 3, "pranchas_conferidas": 0,
                                         "nao_lidos": [{"documento": n, "motivo": f"pendente na rodada {lidos}"}
                                                       for n in itens]}}
                arq.write_text(json.dumps(parcial))
                self.assertEqual(RT.resultado_minuciosa(vigente, numero, etapa, ids, 0), "parcial")
                return json.loads(estado.read_text())["sem_avanco"]

            with patch.object(RT, "arq_parcial", return_value=estado):
                self.assertEqual(rodada([a, b, c], 1, ""), 0)
                self.assertEqual(rodada([a, b, c], 2), 1)
                self.assertEqual(rodada([a, b], 2), 0)
                self.assertEqual(rodada([a, c], 3), 1)
                self.assertEqual(rodada([a, c], 4), RT.CONTINUACOES_SEM_AVANCO)
                self.assertEqual(RT.estado_parcial(numero, ids), "esgotada")
                self.assertEqual(RT.estado_parcial(numero, ids + ["2"]), "documento_novo")
                aviso.assert_called_once()

    def test_continua_adia_sem_abrir_claude_quando_nao_cabe(self):
        """Aprofundar todas segue sem os tetos do plano, mas não abre o Claude se a chamada não cabe no limite real."""
        with (TemporaryDirectory() as tmp, patch.dict(RT.MINUC), patch.dict(RT.N.KILL, ativo=False),
              patch.object(RT.CC, "arq", return_value=Path(tmp) / "contas.json"),
              patch.object(RT.Q, "custo_previsto", return_value=4),
              patch.object(RT.Q, "cota_permite", return_value=(False, "não cabe")) as cota,
              patch.object(RT.CC, "trocar_se_esgotada", return_value=None),
              patch.object(AN, "gemini_no_rodizio", return_value=False),
              patch.object(AN, "analisar_processo_agora") as analisar,
              patch.object(AN, "instrucao_de") as preparar, patch.object(RT.subprocess, "Popen") as abrir):
            self.assertEqual(RT._minuciosa_de_fundo(None, "sintético", "continua", Path(tmp)), "reservada")
            cota.assert_called_with(previsto=4, regra_manha=False, so_limite_real=True)
            self.assertEqual(RT.MINUC["situacao"], "não cabe")
            analisar.assert_not_called()
            preparar.assert_not_called()
            abrir.assert_not_called()

    def test_limite_real_conta_a_chamada_prevista(self):
        Q = RT.Q
        agora = Q.datetime(2026, 11, 30, 10, 0)
        plano = {"dados": {"sessao_pct": 0.8, "sessao_reinicia": "2026-11-30T12:00", "semana_pct": 0.3}}
        with patch.dict(Q.PLANO, plano, clear=True), patch.object(Q, "ler_cota", return_value={}), \
                patch.object(Q, "capacidade_janela", return_value=10.0), patch.object(Q, "_limite_lido", return_value=("", None)):
            pode, motivo = Q.cota_permite(agora, previsto=3, regra_manha=False, so_limite_real=True)
            self.assertFalse(pode)
            self.assertIn("não cabe", motivo)
            self.assertTrue(Q.cota_permite(agora, previsto=1, regra_manha=False, so_limite_real=True)[0])


if __name__ == "__main__":
    unittest.main()
