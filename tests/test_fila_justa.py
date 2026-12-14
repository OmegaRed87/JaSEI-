"""Ordem das etapas e persistência do estoque de triagens antigas."""
from datetime import datetime
from unittest.mock import Mock

import sei_unidades as U
from jasei import analise as AN, comandos as CM, nucleo as N, rotinas as RT
from jasei import relatorio_sistema as RS
from test_ia_f4_fluxos import BaseF4


NOITE = "noite 2026-12-13"
UNIDADES = ["DIRPPO", "GERCON"]
INICIO = "2026-12-13T22:00:00"


class FilaJustaTests(BaseF4):
    def setUp(self):
        super().setUp()
        self.mock(U, "BASE", new=self.base)
        self.mock(N, "ANALISE_ATIVA", new=True)
        self.mock(N, "ANALISAR_APOS_VARREDURA", new=False)
        self.mock(N, "Painel", return_value=Mock())
        self.mock(AN, "dentro_da_rotina", return_value=True)
        self.cota = self.mock(AN.piloto, "consultar", return_value={"ok": True})
        self.mock(CM, "unidades_coletadas", return_value=UNIDADES)
        self.mock(CM, "gerar_planilha_silenciosa")
        self.mock(RT, "manutencao_da_rotina", return_value="")
        self.mock(RT, "_revisar_saidas_da_noite", return_value=(0, 0))
        self.mock(RT, "ler_uso_de_todas")
        self.mock(RT.FP, "ceder", return_value=True)
        self.mock(RT, "candidatos_minuciosa", return_value=[])
        self.pastas = {}
        self.passos = []
        self.mock(AN, "pasta_do_processo", side_effect=lambda n: self.pastas.get((U.ativa(), n)))
        self.mock(N.modulo_resumo(), "pastas_da_caixa", side_effect=lambda **_: [
            p for (unidade, _), p in self.pastas.items() if unidade == U.ativa()
        ])
        self.mock(RT.PZ, "conferir_pontos_da_noite", side_effect=lambda: self.passos.append("pontos"))
        self.mock(AN, "analisar_processo_agora", side_effect=self.analisar)

    def processo(self, unidade, n, *, motivo="normal", dias=10, profundidade="triagem"):
        numero = f"26.18.{n:09d}-1"
        pasta = self.base / "coletas" / unidade / numero
        self.pastas[unidade, numero] = pasta
        N._gravar_json_atomico(pasta / "dados.json", {"numero": numero, "dias_na_unidade": dias, "em_caixa": True})
        if profundidade:
            N._gravar_json_atomico(pasta / "analise.json", {"profundidade": profundidade, "pedido": "Projeto",
                                                            "prioridade_motivo": motivo})
        return numero

    def analisar(self, numero, *_a, **_kw):
        self.passos.append((U.ativa(), numero))
        pasta = self.pastas[U.ativa(), numero]
        N._gravar_json_atomico(pasta / "analise.json", {"profundidade": "completa", "pedido": "Projeto"})
        return True, ""

    def test_caixas_e_judicial_depois_profundas_e_rodizio_por_prioridade(self):
        antiga_a = self.processo("DIRPPO", 1, dias=300)
        cobranca_a = self.processo("DIRPPO", 2, motivo="cobranca", dias=1)
        antiga_b = self.processo("GERCON", 3, dias=90)
        outra_b = self.processo("GERCON", 4, dias=80)
        judicial = self.processo("GERCON", 5, motivo="mp_prazo")
        nova_a = self.processo("DIRPPO", 6, profundidade=None)
        nova_b = self.processo("GERCON", 7, profundidade=None)
        for unidade, numero in zip(UNIDADES, (nova_a, nova_b)):
            with U.usar(unidade):
                AN.guardar_para_a_noite([numero])
        RT.gravar_rotina(em_curso=True, ultima=NOITE, inicio=INICIO)

        def analisar_caixas(**_):
            for unidade in UNIDADES:
                CM.analisar_novos_da_unidade(unidade)
            return True

        self.mock(CM, "rotina_outras_unidades", side_effect=analisar_caixas)
        self.mock(RT, "aprofundar_ate_o_fim", side_effect=lambda _: (self.passos.append("profundas"), (0, 0))[1])
        RT.analisar_caixas_na_rotina()

        self.assertEqual(self.passos, [
            ("DIRPPO", nova_a), ("GERCON", judicial), ("GERCON", nova_b), "profundas",
            ("DIRPPO", cobranca_a), ("GERCON", antiga_b), ("DIRPPO", antiga_a), ("GERCON", outra_b), "pontos",
        ])
        self.assertEqual(self.cota.call_count, 3)
        self.assertEqual(RT.ROTINA["etapa"], "fim")
        concluidas = [c.kwargs["unidade"] for c in N.evento.call_args_list
                      if c.kwargs.get("etapa") == "triagem_antiga_concluida"]
        self.assertEqual(concluidas, UNIDADES * 2)
        for unidade in UNIDADES:
            with U.usar(unidade):
                self.assertFalse(AN.ler_fila_da_noite())
                self.assertFalse(AN.ler_triagens_antigas())

    def test_migracao_por_unidade_preserva_judicial_completa_e_inscricao_isolada(self):
        primeira = self.processo("DIRPPO", 1)
        segunda = self.processo("DIRPPO", 2)
        controle = self.processo("DIRPPO", 3, motivo="mp_prazo")
        completa = self.processo("DIRPPO", 4, profundidade="completa")
        isolada = self.processo("DIRPPO", 5)
        outro = self.processo("GERCON", 1)
        em = f"{INICIO}.000001"
        junto = {primeira: em, segunda: f"{INICIO}.000002", controle: em, completa: em,
                 isolada: "2026-12-13T18:50:30"}
        with U.usar("GERCON"):
            N._gravar_json_atomico(AN.arq_fila_noite(), {"processos": {outro: em}})
        with U.usar("DIRPPO"):
            N._gravar_json_atomico(AN.arq_fila_noite(), {"processos": junto})
            AN.migrar_triagens_antigas()
            self.assertEqual(AN.ler_triagens_antigas(), {n: junto[n] for n in (primeira, segunda)})
            self.assertEqual(AN.ler_fila_da_noite(), {n: junto[n] for n in (controle, completa, isolada)})
            self.assertEqual(RS._maquina(self.base)["fila"], 6)
            AN.guardar_para_a_noite([primeira, segunda])
            AN.migrar_triagens_antigas()
            self.assertTrue({primeira, segunda} <= AN.ler_fila_da_noite().keys())
            self.assertFalse(AN.ler_triagens_antigas())
        with U.usar("GERCON"):
            AN.migrar_triagens_antigas()
            self.assertEqual(AN.ler_fila_da_noite(), {outro: em})
            self.assertFalse(AN.ler_triagens_antigas())

    def test_retomada_apos_espera_de_ia_entra_nas_antigas_e_restaura_rodizio(self):
        primeira = self.processo("DIRPPO", 1)
        segunda = self.processo("GERCON", 2)
        for unidade in UNIDADES:
            with U.usar(unidade):
                AN.inscrever_triagens_antigas()
        RT.gravar_rotina(em_curso=True, etapa="triagens_antigas", ultima=NOITE, inicio=INICIO,
                         ultima_caixa_triagem_antiga="DIRPPO")
        RT.pausar_rotina_ia(AN.EsperaIA({"motivo": "Cota em espera"}, etapa="triagens_antigas"))
        salvo = AN.ler_json(self.base / "estado" / "_rotina.json")
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia(salvo)
        profundas = self.mock(RT, "aprofundar_ate_o_fim")
        self.assertTrue(RT.RETOMANDO_IA.acquire(blocking=False))
        RT._retomar_espera_ia(RT.ROTINA["espera_ia"])

        self.assertEqual(self.passos, [("GERCON", segunda), ("DIRPPO", primeira), "pontos"])
        profundas.assert_not_called()
        RT._revisar_saidas_da_noite.assert_not_called()
        self.assertEqual(RT.ROTINA["etapa"], "fim")
        self.assertIsNone(RT.ROTINA["espera_ia"])

    def test_sem_conta_uma_consulta_preserva_as_duas_filas(self):
        numeros = [self.processo(unidade, i) for i, unidade in enumerate(UNIDADES, 1)]
        for unidade in UNIDADES:
            with U.usar(unidade):
                AN.inscrever_triagens_antigas()
        RT.gravar_rotina(em_curso=True, ultima=NOITE, inicio=INICIO, etapa="triagens_antigas")
        self.cota.return_value = {"ok": False, "motivo": "Sem oferta"}
        RT.analisar_triagens_antigas()

        self.cota.assert_called_once_with("analise", interativo=False, tamanho={"arquivos": 0, "bytes": 0})
        self.assertEqual(self.passos, [])
        adiamento, = [c.kwargs for c in N.evento.call_args_list if c.args[0] == "fila_noite_adiada"]
        self.assertEqual(adiamento["etapa"], "triagens_antigas")
        for unidade, numero in zip(UNIDADES, numeros):
            with U.usar(unidade):
                self.assertIn(numero, AN.ler_triagens_antigas())
