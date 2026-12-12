import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from jasei import antigravity as AG, contas_claude as CC, nucleo as N, rotinas as RT, usuarios as US, uso_noite as UN


class UsoNoiteTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.log = self.base / "eventos.jsonl"
        self.registro = {"perfis": [{"id": "conta1"}, {"id": "conta2"}], "uso": {}}
        self.enterContext(patch.object(N, "BASE", self.base))
        self.enterContext(patch.object(N, "PASTA_LOGS", self.base))
        self.enterContext(patch.object(N, "ROTINA_HORA", "20:00"))
        self.enterContext(patch.object(N, "ROTINA_FIM", "08:00"))
        self.enterContext(patch.dict(RT.ROTINA, em_curso=False, ultima=""))
        self.enterContext(patch.dict(RT.FUNDO, atual=""))
        self.enterContext(patch.object(N, "api", side_effect=AssertionError("Telegram")))
        self.enterContext(patch.object(CC, "ler", return_value=self.registro))
        self.enterContext(patch.object(CC, "identidade", return_value={"email": "<login>"}))
        self.enterContext(patch.object(AG, "identidade", return_value={"email": "<login>"}))
        self.enterContext(patch.object(US, "ler_usuarios", return_value={"usuarios": {
            "10": {"nome": "Ana"}, "20": {"nome": "Bruno"}}}))
        # 2026-12-06.8 (dono): o fechamento nunca mede o arquivo real nos testes.
        self.enterContext(patch.object(AG, "AREAS", self.base / "arquivo" / "agy_areas"))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=1))
        self.agora = datetime(2026, 12, 6, 8, 5)

    def gravar(self, *eventos):
        self.log.write_text("\n".join(json.dumps(e) for e in eventos), encoding="utf-8")

    def test_sabado_sem_rotina_contas_e_uma_entrega_apos_reinicio(self):
        self.gravar(
            dict(t="2026-12-05T19:30:00", tipo="conta_claude", etapa="usar", para="conta1"),
            dict(t="2026-12-05T07:59:00", tipo="cota", conta="conta1", sessao=0.10, semana=0.12,
                 sessao_reinicia="2026-12-06T03:00:00", semana_reinicia="2026-12-12T17:00:00"),
            dict(t="2026-12-05T23:39:59", tipo="cota", etapa="consumo", conta="conta1",
                 chamada="minuciosa", consumo=0.5),
            dict(t="2026-12-05T23:40:00", tipo="minuciosa_fundo", processo="26.18.000000001-1",
                 resultado="ok", tk_lido=3_500_000, tk_entrada=200, consumo=0.5, segundos=180),
            dict(t="2026-12-05T23:44:00", tipo="minuciosa_continua", processo="26.18.000000002-2",
                 resultado="parcial", tk_lido=400_000, consumo=0.1, segundos=80),
            dict(t="2026-12-05T23:45:00", tipo="cota", conta="conta1", sessao=0.68, semana=0.19,
                 sessao_reinicia="2026-12-06T03:00:00"),
            dict(t="2026-12-05T23:45:00", tipo="conta_claude", etapa="troca_auto", de="conta1", para="conta2",
                 motivo="teto da janela"),
            dict(t="2026-12-05T23:46:00", tipo="claude_reservado", conta="conta1", motivo="teto da janela"),
            dict(t="2026-12-06T04:30:00", tipo="cota", conta="conta1", sessao=0.12,
                 sessao_reinicia="2026-12-06T08:00:00"),
            dict(t="2026-12-06T05:00:00", tipo="claude", conta="conta2", comando="Analise", chamada="analise",
                 processo="GERCON:26.18.000000003-3", unidade="GERCON", codigo=0, consumo=0.4, segundos=32),
            dict(t="2026-12-06T05:00:00", tipo="analise_noite", conta="conta2", unidade="GERCON",
                 processo="26.18.000000003-3", resultado="ok", analise="completa"),
            dict(t="2026-12-06T05:10:00", tipo="chamada_ia", conta="agy2", unidade="GERCON",
                 processo="26.18.000000004-4", comando="analisar-minucioso.md", resultado="erro",
                 motivo="comando negado", segundos=75),
            dict(t="2026-12-06T05:10:01", tipo="minuciosa_fundo", motor="gemini", unidade="GERCON",
                 processo="26.18.000000004-4", resultado="erro", segundos=76),
        )
        RT.uso_noite_relogio(self.agora)
        n = self.enviar.call_count
        RT.uso_noite_relogio(self.agora)
        self.assertEqual(self.enviar.call_count, n)            # uma entrega só (pode vir em partes)
        texto = "\n".join(c.args[0] for c in self.enviar.call_args_list)
        for trecho in ("Uso de IA · 05/12 08:00 → 06/12 08:00", "</b> · &lt;login&gt;", "3,9 mi lidos do cache",
                       "US$ 0,60", "Semana · 🟢 ▰▱▱▱▱ 12 % → 19 % · saldo até 100 %: 81 % · vira 12/12 17:00",
                       "22:00–03:00 · pico 🟢 ▰▰▰▰▱ 68 % · parou no teto às 23:45", "03:00–08:00 · pico 🟢 ▰▱▱▱▱ 12 %",
                       "Gemini 2", "❌ · <code>26.18.000000004-4</code>",
                       "1 min 16 s · comando negado", "✅ 2 · 🟡 1 parcial · ❌ 1 erro"):
            self.assertIn(trecho, texto)
        self.assertNotIn("parou no teto às 23:46", texto)
        self.assertIn("Já SEI! · coleta e máquina", texto)
        self.assertLess(texto.index("26.18.000000001-1"), texto.index("<b>Claude · Conta 2</b>"))
        self.assertEqual(self.enviar.call_args.kwargs["chat"], N.CHAT_ID)
        self.assertEqual(RT._ler_estado_uso_noite("envio")["noite"], "2026-12-05")

    def test_rotacao_do_proprio_registro_mede_descarte(self):
        antiga = '{"tipo": "teste", "texto": "ação"}'
        mantida = '{"tipo": "teste", "texto": "mantida"}'
        self.log.write_text(f"{antiga}\n{mantida}\n", encoding="utf-8")
        with patch.dict(os.environ, SEI_EVENTOS_REAIS="1"):
            N._anexar_log(self.log, '{"tipo": "nova"}', 1, 1, 0o644)
        eventos = [json.loads(linha) for linha in self.log.read_text().splitlines()]
        self.assertEqual(eventos[0], json.loads(mantida))
        self.assertEqual(eventos[1]["tipo"], "nova")
        limpeza = eventos[2]
        self.assertEqual((limpeza["tipo"], limpeza["motivo"], limpeza["itens"]),
                         ("limpeza", "Rotação de eventos", 1))
        self.assertEqual(limpeza["bytes"], len((antiga + "\n").encode("utf-8")))

    def test_sem_uso_entrega_so_sistema(self):
        self.gravar(dict(t="2026-12-06T05:30:00", tipo="cota", conta="conta2", sessao=0.03))
        RT.uso_noite_relogio(self.agora)
        self.enviar.assert_called_once()
        self.assertIn("sem varredura no período", self.enviar.call_args.args[0])
        self.assertNotIn("Uso de IA", self.enviar.call_args.args[0])

    def test_rotina_e_analise_de_fundo_resultam_em_um_resumo(self):
        RT._arq_uso_noite("resumo").parent.mkdir()
        N._gravar_json_atomico(RT._arq_uso_noite("resumo"),
                              {"noite": "2026-12-05", "inicio": "2026-12-05T22:00:00",
                               "fim": "2026-12-06T04:00:00", "resumo": dict(saidas=2, problemas=0, fila=5)})
        self.gravar(dict(t="2026-12-06T07:00:00", tipo="minuciosa_fundo", processo="26.18.000000001-1",
                         resultado="ok", conta="conta1"))
        RT.uso_noite_relogio(self.agora)
        RT.uso_noite_relogio(self.agora)
        self.enviar.assert_called_once()
        mensagem = self.enviar.call_args.args[0]
        self.assertIn("Resumo da rotina da noite", mensagem)
        self.assertIn("Uso de IA · 05/12 08:00 → 06/12 08:00", mensagem)
        self.assertIn("<code>26.18.000000001-1</code>", mensagem)
        self.assertIsNotNone(self.enviar.call_args.kwargs["botoes"])

    def test_reenvia_apenas_partes_pendentes(self):
        self.gravar(*(dict(t="2026-12-06T05:00:00", tipo="minuciosa_fundo",
                           processo=f"26.18.{i:09d}-1", resultado="ok", conta="conta1")
                      for i in range(75)))
        self.enviar.side_effect = [1, None]
        RT.uso_noite_relogio(self.agora)
        primeira, pendente = [c.args[0] for c in self.enviar.call_args_list]
        self.assertNotEqual(primeira, pendente)
        self.enviar.reset_mock(side_effect=True)
        RT.uso_noite_relogio(self.agora)
        self.assertEqual(self.enviar.call_args_list[0].args[0], pendente)
        self.assertNotIn(primeira, [c.args[0] for c in self.enviar.call_args_list])


    def test_dia_inteiro_e_semana_com_autoria_e_consumo_sem_duplicar(self):
        with patch.object(N, "ROTINA_FIM", "06:00"):
            self.gravar(
                dict(t="2026-12-05T05:59:59", tipo="pergunta", chat=10, consumo=99),
                dict(t="2026-12-05T06:00:00", tipo="pergunta", conta="conta1", chat=10, consumo=0.10,
                     tk_entrada=100, tk_gravado=200, tk_lido=300, tk_saida=400),
                dict(t="2026-12-05T06:00:01", tipo="cota", etapa="consumo", conta="conta1",
                     chamada="pergunta", consumo=0.10),
                dict(t="2026-12-05T15:00:00", tipo="chamada_ia", finalidade="pergunta", conta="conta1",
                     chat=20, consumo=0.20, tk_entrada=1000),
                dict(t="2026-12-05T16:00:00", tipo="claude", chamada="dom", chat=0, conta="conta1",
                     consumo=0.30, tk_entrada=1000),
                dict(t="2026-12-05T17:00:00", tipo="claude", finalidade="redacao", conta="conta2",
                     chat=10, consumo=0.40, tk_entrada=1000, modelo="Sonnet"),
                dict(t="2026-12-06T02:00:00", tipo="minuciosa_fundo", conta="conta2", chat=0,
                     processo="26.18.000000001-1", resultado="ok", consumo=0.50, tk_entrada=1000),
                dict(t="2026-12-06T06:00:00", tipo="chamada_ia", finalidade="pensar", conta="conta2",
                     chat=20, consumo=0.05, tk_entrada=50),
            )
            domingo = datetime(2026, 12, 6, 6)
            RT.uso_noite_relogio(domingo)
            RT.uso_noite_relogio(domingo.replace(hour=8))
            self.enviar.assert_called_once()
            texto = self.enviar.call_args.args[0]
            for trecho in ("05/12 06:00 → 06/12 06:00", "<b>US$ 1,50</b> · <b>5,0 mil tokens</b> · <b>5</b> chamadas",
                           "Pergunte · 2", "Diário Oficial · 1", "Redação de documentos · 1",
                           "Ana · 2", "Bruno · 1", "automático · 2", "200 gravados no cache"):
                self.assertIn(trecho, texto)
            self.assertNotIn("Pensar junto", texto)
            self.enviar.reset_mock()
            segunda = datetime(2026, 12, 7, 7)
            RT.uso_noite_relogio(segunda)
            self.enviar.assert_called_once()
            self.assertNotIn("semana 30/11", self.enviar.call_args.args[0])
            RT.uso_noite_relogio(segunda.replace(hour=8))
            chamadas = self.enviar.call_count
            self.assertGreater(chamadas, 1)
            RT.uso_noite_relogio(segunda.replace(hour=9))
            self.assertEqual(self.enviar.call_count, chamadas)
            semanal = "\n".join(c.args[0] for c in self.enviar.call_args_list[1:])
            self.assertIn("Já SEI! · coleta e máquina", semanal)
            for trecho in ("semana 30/11 → 07/12", "<b>US$ 100,55</b> · <b>5,0 mil tokens</b> · <b>7</b> chamadas",
                           "Por modelo", "Por dia", "05/12 · 1 análise · 5 chamadas · US$ 1,50 · 1 análise concluída",
                           "Processos com maior custo registrado", "26.18.000000001-1"):
                self.assertIn(trecho, semanal)

    def test_semana_sem_uso_entrega_os_dois_periodos_do_sistema(self):
        RT.uso_noite_relogio(datetime(2026, 12, 7, 8))
        self.assertEqual(self.enviar.call_count, 2)
        self.assertIn("30/11 08:00 → 07/12 08:00", self.enviar.call_args.args[0])


    # 2026-12-06.8 (dono): limites sem leitura e prioridade visual das análises.
    def test_indicadores_de_limite(self):
        for pct, indicador in ((0, "🟢 ▱▱▱▱▱"), (1, "🟢 ▰▱▱▱▱"), (69, "🟢 ▰▰▰▰▱"),
                               (70, "🟡 ▰▰▰▰▱"), (90, "🔴 ▰▰▰▰▰"), (100, "🔴 ▰▰▰▰▰")):
            with self.subTest(pct=pct):
                self.assertIn(f"{indicador} {pct} %", UN._medida("Semana", "semana", {}, {"semana_pct": pct / 100}))
        self.assertEqual(UN._medida("Semana", "semana", {}, {}), "Semana · ❔ sem leitura de limite")

    def test_analises_priorizam_erros_e_parciais_na_conta(self):
        eventos = [dict(t=f"2026-12-06T0{i}:00:00", tipo="chamada_ia", conta="agy2", resultado=resultado,
                        comando="analisar-minucioso.md", processo=f"26.18.00000000{i}-0")
                   for i, resultado in enumerate(("ok", "parcial", "erro"))]
        relatorio = "\n".join(UN.blocos(datetime(2026, 12, 5, 6), datetime(2026, 12, 6, 6),
                                         eventos, self.registro, {}))
        self.assertIn("Gemini 2 · ❔ sem leitura de limite", relatorio)
        lista = relatorio.split("Análises da conta (3)\n")[1].splitlines()
        self.assertEqual([linha.split(" · ")[0] for linha in lista], ["❌", "🟡", "✅"])

    def test_pausas_de_conta_dizem_quais_e_ate_quando(self):
        # 12/12 (dono): a pausa não manda mais mensagem; o resumo diz qual conta e até quando
        eventos = [dict(t="2026-12-06T01:00:00", tipo="ia_pausa", conta="agy2", motivo="semana 84% ≥ 80%",
                        ate="2026-12-07T04:24:45"),
                   dict(t="2026-12-06T02:00:00", tipo="ia_pausa", conta="agy2", etapa="fim")]
        relatorio = "\n".join(UN.blocos(datetime(2026, 12, 5, 6), datetime(2026, 12, 6, 6),
                                         eventos, self.registro, {}))
        self.assertIn("⏸️ Pausas de conta ao atingir a margem: 1 · Gemini 2 até 07/12 04:24", relatorio)
