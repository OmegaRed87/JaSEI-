"""Ordem das etapas e persistência do estoque de triagens antigas."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import sei_planilha as SP
import sei_unidades as U
from jasei import analise as AN, comandos as CM, nucleo as N, rotinas as RT
from jasei import relatorio_sistema as RS
from test_ia_f4_fluxos import BaseF4
from dados_analise import cartao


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
        self.pastas = {}
        self.passos = []
        self.mock(AN, "pasta_do_processo", side_effect=lambda n: self.pastas.get((U.ativa(), n)))
        self.mock(N.modulo_resumo(), "pastas_da_caixa", side_effect=lambda **_: [
            p for (unidade, _), p in self.pastas.items() if unidade == U.ativa()
        ])
        self.mock(RT.PZ, "conferir_pontos_da_noite", side_effect=lambda: self.passos.append("pontos"))
        self.mock(AN, "analisar_processo_agora", side_effect=self.analisar)

    def processo(self, unidade, n, *, motivo="normal", dias=10, profundidade="triagem",
                 classe=""):
        numero = f"26.18.{n:09d}-1"
        pasta = U.raiz(unidade) / "caixa" / "2026-12-13" / numero
        self.pastas[unidade, numero] = pasta
        N._gravar_json_atomico(pasta / "dados.json", {"numero": numero, "dias_na_unidade": dias, "em_caixa": True})
        if profundidade:
            N._gravar_json_atomico(pasta / "analise.json", {"profundidade": profundidade, "pedido": "Projeto",
                                                            "classificacao": classe,
                                                            "prioridade_motivo": motivo})
        with U.usar(unidade):
            N._gravar_json_atomico(N.modulo_resumo()._arquivo_estado_processo(numero),
                                  {"numero": numero, "em_caixa": True, "pasta": str(pasta)})
        return numero

    def analisar(self, numero, *_a, comando=None, **_kw):
        profunda = comando == "analisar-minucioso.md"
        passo = (U.ativa(), numero)
        self.passos.append((*passo, "profunda") if profunda else passo)
        pasta = self.pastas[U.ativa(), numero]
        N._gravar_json_atomico(pasta / "analise.json", cartao(
            profundidade="minuciosa" if profunda else "completa", pedido="Projeto",
            classificacao="Análise/aprovação de projeto"))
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
        RT.analisar_caixas_na_rotina()

        self.assertEqual(self.passos, [
            ("DIRPPO", nova_a), ("GERCON", judicial), ("GERCON", nova_b),
            ("DIRPPO", nova_a, "profunda"), ("GERCON", judicial, "profunda"), ("GERCON", nova_b, "profunda"),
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

    def test_nao_visualizado_suspende_sem_apagar_e_volta_com_a_coleta(self):
        unidade = "DIRPPO"
        normal = self.processo(unidade, 1)
        antiga = self.processo(unidade, 2)
        profunda = self.processo(unidade, 3, profundidade="completa", classe="Análise/aprovação de projeto")
        self.mock(CM, "unidades_coletadas", return_value=[unidade])
        self.mock(RT, "_estoque_da_queima", return_value=(antiga,))
        self.mock(RT, "candidatos_minuciosa", return_value=[(unidade, profunda)])
        with U.usar(unidade):
            AN._gravar_fila_noite({normal: INICIO})
            N._gravar_json_atomico(AN.arq_triagens_antigas(), {"processos": {antiga: INICIO}})
            for oculto in (True, False):
                for numero in (normal, antiga, profunda):
                    pasta = self.pastas[unidade, numero]
                    N._gravar_json_atomico(pasta / "dados.json", {
                        "numero": numero, "nao_visualizado": oculto, "andamentos": [{"data": "hoje"}],
                        "documentos": [] if oculto else [{"id": "1"}]})
                self.assertEqual(AN.pendentes_da_noite(), {} if oculto else {normal: INICIO})
                self.assertEqual(AN.triagens_antigas_pendentes(), [] if oculto else [(antiga, INICIO)])
                self.assertEqual(RT._candidatos_da_unidade(), [] if oculto else [profunda])
                self.assertEqual(RT._alvo_da_queima_diurna(), None if oculto else (unidade, normal, "analisar-processo.md"))
                self.assertEqual(AN.ler_fila_da_noite(), {normal: INICIO})
                self.assertEqual(AN.ler_triagens_antigas(), {antiga: INICIO})

    def test_profundas_reais_ignoram_so_o_estoque(self):
        estoque = self.processo("DIRPPO", 1)
        solta = self.processo("DIRPPO", 2, classe="Análise/aprovação de projeto")
        corrigida = self.processo("DIRPPO", 3)
        retomada = self.processo("DIRPPO", 4)
        reapresentada = self.processo("DIRPPO", 5)
        completa = self.processo("DIRPPO", 6, profundidade="completa", classe="Análise/aprovação de projeto")
        completa_no_estoque = self.processo("DIRPPO", 7, profundidade="completa")
        # 24/12/2026 (dono): fora das classes técnicas, só o que alguém corrigiu, reapresentou ou deixou pela metade
        self.processo("DIRPPO", 8, profundidade="completa", classe="Ciência / arquivamento")
        self.processo("DIRPPO", 9, classe="Manifestação técnica / informação")
        # 26/12/2026 (dono): a decisão da análise geral vale mais que a classe, para os dois lados
        pediu = self.processo("DIRPPO", 11, profundidade="completa", classe="Outros")
        dispensou = self.processo("DIRPPO", 12, classe="Análise/aprovação de projeto")
        torta = self.processo("DIRPPO", 13, classe="Outros")
        for numero, decisao in ((pediu, {"precisa": True}), (dispensou, {"precisa": False}), (torta, {"precisa": "sim"})):
            arq = self.pastas["DIRPPO", numero] / "analise.json"
            N._gravar_json_atomico(arq, {**json.loads(arq.read_text(encoding="utf-8")), "detalhada": decisao})
        with U.usar("DIRPPO"):
            N._gravar_json_atomico(AN.arq_triagens_antigas(), {
                "processos": {estoque: INICIO, completa_no_estoque: INICIO},
            })
            for numero in (estoque, corrigida):
                pasta = self.pastas["DIRPPO", numero]
                correcao = pasta / "correcao.json"
                N._gravar_json_atomico(correcao, {"pedido": "Corrigir"})
                anterior = (pasta / "analise.json").stat().st_mtime
                os.utime(correcao, (anterior + 1, anterior + 1))
            pasta = self.pastas["DIRPPO", reapresentada]
            N._gravar_json_atomico(pasta / "dados.json", {
                "numero": reapresentada,
                "documentos": [{"id": "novo", "nome": "Projeto geométrico", "categoria": "desenho", "tipo": "pdf"}],
            })
            N._gravar_json_atomico(RT.arq_profundas(), {RT.so_digitos(reapresentada): {"ids": ["velho"]}})
        # documento novo depois da última detalhada: a decisão da geral prevalece sobre a regra do projeto novo
        for n, nome, categoria, ja, precisa in ((14, "Boletim de medição", "outro", ["velho"], True),
                                                (15, "Projeto geométrico", "desenho", ["velho"], False),
                                                (16, "Boletim de medição", "outro", ["novo"], True),
                                                (17, "Ofício do Ministério Público", "outro", None, True),
                                                (18, "Ofício do Ministério Público", "outro", None, False)):
            numero = self.processo("DIRPPO", n, profundidade="minuciosa", classe="Análise/aprovação de projeto")
            pasta = self.pastas["DIRPPO", numero]
            N._gravar_json_atomico(pasta / "dados.json", {"numero": numero, "documentos": [
                {"id": "novo", "nome": nome, "categoria": categoria, "tipo": "pdf"}]})
            a = json.loads((pasta / "analise.json").read_text(encoding="utf-8"))
            N._gravar_json_atomico(pasta / "analise.json", {**a, "detalhada": {"precisa": precisa}})
            with U.usar("DIRPPO"):
                registro = {RT.so_digitos(numero): {"ids": ja}} if ja else {}       # 17 e 18: detalhada sem registro
                N._gravar_json_atomico(RT.arq_profundas(),
                                       {**json.loads(RT.arq_profundas().read_text(encoding="utf-8")), **registro})
            with U.usar("DIRPPO"), patch.object(RT, "_minuciosa_de_fundo", return_value="ok"):
                self.assertEqual(RT._minuciosa_de_fundo_com_vaga(numero, "fundo"), "ok" if n in (14, 17) else "pulado")
            if n == 14:
                medicao_nova = numero
            elif n == 17:
                sem_registro = numero
        so_preparada = self.processo("DIRPPO", 10, profundidade="completa", classe="Outros")
        manifestos = {retomada: {"concluidos": {"doc": {}}}, so_preparada: {"concluidos": {}}}
        self.mock(AN.etapas, "ler", side_effect=lambda n, _: manifestos.get(n, {}))
        esperadas = {solta, corrigida, retomada, reapresentada, completa, pediu, medicao_nova, sem_registro}   # 13/12 dono: triagem comum aprofunda
        RT.invalidar_fila_profundas()
        self.addCleanup(RT.invalidar_fila_profundas)
        self.assertEqual({n for _, n in RT.candidatos_minuciosa()}, esperadas)
        self.assertEqual(RT.aprofundar_ate_o_fim(Mock()), (8, 8))
        self.assertEqual({n for _, n, _ in self.passos}, esperadas)
        self.assertTrue(all(c.kwargs["comando"] == "analisar-minucioso.md"
                            for c in AN.analisar_processo_agora.call_args_list))
        with U.usar("DIRPPO"):
            self.assertFalse(RT._candidato_profunda_ainda_pendente(estoque))
            self.assertFalse(RT._candidato_profunda_ainda_pendente(solta))   # já aprofundada acima

    def test_migracao_exige_20_no_segundo_sem_idade_minima(self):
        hoje = datetime.fromisoformat(INICIO) + timedelta(hours=10)
        self.mock(AN, "datetime", wraps=datetime).now.return_value = hoje
        numeros = [self.processo("DIRPPO", n) for n in range(41)]
        segundo = datetime.fromisoformat(INICIO)
        lote = {n: (segundo + timedelta(microseconds=i)).isoformat()
                for i, n in enumerate(numeros[:20])}
        abaixo_do_limite = {n: (segundo - timedelta(seconds=1, microseconds=i)).isoformat()
                            for i, n in enumerate(numeros[20:39], 1)}
        leve = dict.fromkeys(numeros[39:], hoje.isoformat())
        outro = self.processo("GERCON", 1)
        with U.usar("GERCON"):
            N._gravar_json_atomico(AN.arq_fila_noite(), {"processos": {outro: INICIO}})
        with U.usar("DIRPPO"):
            normais = {**abaixo_do_limite, **leve}
            N._gravar_json_atomico(AN.arq_fila_noite(), {"processos": {**lote, **normais}})
            AN.migrar_triagens_antigas()
            self.assertEqual(AN.ler_triagens_antigas(), lote)
            self.assertEqual(AN.ler_fila_da_noite(), normais)
            self.assertEqual(RS._maquina(self.base)["fila"], 42)
            AN.guardar_para_a_noite(numeros[:1])
            self.assertIn(numeros[0], AN.ler_fila_da_noite())
            self.assertNotIn(numeros[0], AN.ler_triagens_antigas())
        with U.usar("GERCON"):
            AN.migrar_triagens_antigas()
            self.assertEqual(AN.ler_fila_da_noite(), {outro: INICIO})
            self.assertFalse(AN.ler_triagens_antigas())

    def test_judicial_legado_e_controle_sobem_na_migracao_e_na_inscricao(self):
        numeros = [self.processo("DIRPPO", n) for n in range(21)]
        judicial, controle, completa, pela_coleta = numeros[:4]
        self.mock(AN, "datetime", wraps=datetime).now.return_value = datetime.fromisoformat(INICIO)
        legado = {"profundidade": "triagem", "classificacao": "Outros", "pedido": "Informar",
                  "prazo_externo": {"orgao": "Tribunal de Justiça"}}
        N._gravar_json_atomico(self.pastas["DIRPPO", judicial] / "analise.json", legado)
        N._gravar_json_atomico(self.pastas["DIRPPO", controle] / "analise.json", {
            "profundidade": "triagem", "classificacao": "Diligência de órgão de controle",
        })
        N._gravar_json_atomico(self.pastas["DIRPPO", completa] / "analise.json", {"profundidade": "completa"})
        N._gravar_json_atomico(self.pastas["DIRPPO", pela_coleta] / "dados.json", {
            "numero": pela_coleta, "tipo": "Cumprimento de Decisão Judicial",
        })
        em = "2026-12-13T08:00:00"
        with U.usar("DIRPPO"):
            self.assertTrue(SP.info_judicial({}, legado))
            self.assertEqual(AN.camada_por_processo("analise", self.pastas["DIRPPO", judicial]), "ponta")
            N._gravar_json_atomico(AN.arq_fila_noite(), {
                "processos": {n: em for n in numeros[:3] + numeros[4:]},
            })
            AN.migrar_triagens_antigas()
            self.assertEqual(set(AN.ler_fila_da_noite()), {judicial, controle, completa})
            self.assertEqual(set(AN.ler_triagens_antigas()), set(numeros[4:]))
            AN.arq_fila_noite().unlink()
            self.assertEqual(set(AN.inscrever_triagens_antigas()), {judicial, controle, pela_coleta})
            self.assertEqual(set(AN.ler_fila_da_noite()), {judicial, controle, pela_coleta})
            self.assertTrue({judicial, controle, pela_coleta}.isdisjoint(AN.ler_triagens_antigas()))

    def test_triagem_da_coleta_antiga_nao_reinscreve_processo_ja_analisado(self):
        # 21/12/2026: a caixa aponta a coleta de novembro e a análise completa fica na pasta recente.
        numeros = [self.processo("DIRPPO", n) for n in range(2)]
        antigas = [self.pastas["DIRPPO", n] for n in numeros]
        for numero, antiga, profundidade in zip(numeros, antigas, ("completa", "triagem")):
            N._gravar_json_atomico(antiga / "analise.json", {
                "profundidade": "triagem", "classificacao": "Diligência de órgão de controle"})
            recente = antiga.parents[1] / "2026-12-20" / numero
            N._gravar_json_atomico(recente / "dados.json", {"numero": numero, "em_caixa": True})
            N._gravar_json_atomico(recente / "analise.json", {
                "profundidade": profundidade, "classificacao": "Diligência de órgão de controle"})
            self.pastas["DIRPPO", numero] = recente
        self.mock(N.modulo_resumo(), "pastas_da_caixa", side_effect=lambda **_: antigas)
        with U.usar("DIRPPO"):
            self.assertEqual(AN.inscrever_triagens_antigas(), numeros[1:])
            self.assertEqual(set(AN.ler_fila_da_noite()), set(numeros[1:]))

    def test_falha_de_leitura_em_qualquer_fila_aborta_sem_gravar(self):
        numero = self.processo("DIRPPO", 1)
        lote = [self.processo("DIRPPO", n) for n in range(2, 22)]
        ler = Path.read_text
        with U.usar("DIRPPO"):
            origem, destino = AN.arq_fila_noite(), AN.arq_triagens_antigas()
            dados = dict.fromkeys(lote, "2020-12-01T22:00:00")
            for operacao in (AN.migrar_triagens_antigas, AN.inscrever_triagens_antigas,
                             lambda: AN.guardar_para_a_noite([numero])):
                for arquivo in (origem, destino):
                    for erro in (OSError("falha transitória"), None):
                        with self.subTest(operacao=operacao, arquivo=arquivo.name, erro=erro):
                            N._gravar_json_atomico(origem, {"processos": dados})
                            N._gravar_json_atomico(destino, {"processos": {numero: INICIO}})
                            if erro is None:
                                arquivo.write_text("{", encoding="utf-8")
                            antes = origem.read_bytes(), destino.read_bytes()

                            def ler_com_falha(caminho, *args, **kw):
                                if caminho == arquivo and erro is not None:
                                    raise erro
                                return ler(caminho, *args, **kw)

                            N.evento.reset_mock()
                            with (patch.object(Path, "read_text", ler_com_falha),
                                  patch.object(N, "_gravar_json_atomico") as gravar):
                                operacao()
                            gravar.assert_not_called()
                            self.assertEqual((origem.read_bytes(), destino.read_bytes()), antes)
                            evento, = N.evento.call_args_list
                            self.assertEqual((evento.args[0], evento.kwargs["arquivo"]), ("erro", arquivo.name))

    def test_leve_so_confirma_inscricao_gravada_na_fila_da_noite(self):
        numero = self.processo("DIRPPO", 1, profundidade=None)

        def coletar(_nome, _cmd, fim, *, ao_ler, **_):
            ao_ler("LEVE: " + json.dumps({"novos": [numero]}))
            fim(0, [])

        self.mock(N, "rodar_em_segundo_plano", side_effect=coletar)
        self.mock(AN, "precisa_analisar", return_value=True)
        self.mock(AN, "cartoes_da_leve")
        self.mock(N, "TRIAGEM_NA_LEVE", new=False)
        with U.usar("DIRPPO"):
            arquivo = AN.arq_fila_noite()
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            arquivo.write_text("{", encoding="utf-8")
            painel = N.Painel.return_value
            self.assertEqual(RT._conferencia_leve_unidade("DIRPPO", "09:00"), 0)
            texto, icone = painel.concluir.call_args.args
            self.assertIn("Não consegui confirmar a entrada de 1 processo na fila da noite", texto)
            self.assertNotIn("vai para a fila de análise da noite", texto)
            self.assertEqual(icone, "⚠️")
            self.assertEqual(arquivo.read_text(encoding="utf-8"), "{")
            N.evento.assert_any_call("erro", onde="guardar_para_a_noite", unidade="DIRPPO", pendentes=1,
                                     erro="Inscrição não confirmada pela fila da noite")
            N.evento.assert_any_call("conferencia_leve", unidade="DIRPPO", codigo=0, novos=1,
                                     subiram=0, sairam=0, para_a_noite=0, triagem=0)

            arquivo.unlink()
            with patch.object(AN, "_gravar_fila_noite", side_effect=OSError("disco cheio")):
                self.assertEqual(RT._conferencia_leve_unidade("DIRPPO", "09:00"), 0)
            self.assertIn("Não consegui confirmar a entrada", painel.concluir.call_args.args[0])
            N.evento.assert_any_call("erro", onde="guardar_para_a_noite", unidade="DIRPPO", pendentes=1,
                                     erro="OSError('disco cheio')")

            self.assertEqual(RT._conferencia_leve_unidade("DIRPPO", "09:00"), 0)
            self.assertIn("1 processo vai para a fila de análise da noite", painel.concluir.call_args.args[0])
            self.assertIn(numero, AN.ler_fila_da_noite())

    def test_retomada_apos_espera_de_ia_entra_nas_antigas_e_restaura_rodizio(self):
        primeira = self.processo("DIRPPO", 1)
        segunda = self.processo("GERCON", 2)
        for unidade in UNIDADES:
            with U.usar(unidade):
                AN.inscrever_triagens_antigas()
        RT.gravar_rotina(em_curso=True, etapa="triagens_antigas", ultima=NOITE, inicio=INICIO,
                         ultima_caixa_triagem_antiga="DIRPPO")
        agora = datetime.fromisoformat(INICIO) + timedelta(hours=2)
        relogio = self.mock(RT, "datetime", wraps=datetime)
        relogio.now.return_value = agora
        self.mock(AN, "data_da_noite", return_value=datetime.fromisoformat(INICIO).date())
        self.mock(N, "ROTINA_ATIVA", new=True)
        self.mock(CM, "varredura_rodando", return_value=False)
        self.mock(RT.FP, "tem_preferencia", return_value=False)
        self.mock(N, "em_thread", side_effect=lambda funcao, *args: funcao(*args))
        volta = agora + timedelta(minutes=10)
        self.cota.side_effect = [{"ok": False, "motivo": "Cota em espera", "espera_ate": volta}, {"ok": True}]
        profundas = self.mock(RT, "aprofundar_ate_o_fim", return_value=(2, 7))
        RT.rotina_continuar(pular_saidas=True)
        self.assertEqual(self.passos, [])
        self.assertFalse(RT.ROTINA["em_curso"])
        salvo = AN.ler_json(self.base / "estado" / "_rotina.json")
        self.assertEqual(salvo["espera_ia"]["etapa_rotina"], "triagens_antigas")
        self.assertEqual(salvo["progresso_profundas"], [2, 7])
        RT.ROTINA.clear()
        RT._restaurar_esperas_ia(salvo)
        self.assertEqual(RT._hora_espera(RT.ROTINA["espera_ia"]), volta)
        self.assertFalse(N.tarefa.ocupada())
        RT.retomar_espera_relogio(agora)
        self.assertEqual(self.passos, [])
        relogio.now.return_value = volta
        RT.retomar_espera_relogio(volta)

        self.assertEqual(self.passos, [("GERCON", segunda), ("DIRPPO", primeira), "pontos"],
                         (RT.ROTINA, N.evento.call_args_list))
        profundas.assert_called_once()
        RT._revisar_saidas_da_noite.assert_not_called()
        self.assertEqual(RT.ROTINA["etapa"], "fim")
        self.assertIsNone(RT.ROTINA["espera_ia"])
        self.assertEqual(RT._ler_estado_uso_noite("resumo")["resumo"]["fila"], 5)

    def test_espera_das_antigas_apos_o_corte_fecha_rotina_e_libera_resumo(self):
        self.processo("DIRPPO", 1)
        with U.usar("DIRPPO"):
            AN.inscrever_triagens_antigas()
        self.mock(N, "ROTINA_HORA", new="22:00")
        self.mock(N, "ROTINA_FIM", new="06:00")
        self.mock(N, "ROTINA_ATIVA", new=True)
        self.mock(CM, "varredura_rodando", return_value=False)
        self.mock(RT.FP, "tem_preferencia", return_value=False)
        self.mock(N, "em_thread", side_effect=lambda funcao, *args: funcao(*args))
        envio = self.mock(RT, "_fechar_uso", return_value=True)
        relogio = self.mock(RT, "datetime", wraps=datetime)
        corte = datetime(2026, 12, 14, 6)
        relogio.now.return_value = corte - timedelta(minutes=10)
        volta = corte + timedelta(minutes=10)
        self.cota.return_value = {"ok": False, "motivo": "Cota em espera", "espera_ate": volta}
        profundas = self.mock(RT, "aprofundar_ate_o_fim", return_value=(2, 7))
        RT.gravar_rotina(em_curso=True, ultima=NOITE, inicio=INICIO)
        RT.rotina_continuar(pular_saidas=True)
        self.assertEqual(RT._hora_espera(RT.ROTINA["espera_ia"]), volta)

        relogio.now.return_value = corte
        AN.dentro_da_rotina.return_value = False
        RT.uso_noite_relogio(corte)
        envio.assert_not_called()
        RT.retomar_espera_relogio(corte)
        RT.uso_noite_relogio(corte)

        self.assertEqual(self.passos, ["pontos"])
        profundas.assert_called_once()
        RT._revisar_saidas_da_noite.assert_not_called()
        RT.ler_uso_de_todas.assert_not_called()
        self.cota.assert_called_once()
        self.assertFalse(N.tarefa.ocupada())
        self.assertFalse(RT.ROTINA["em_curso"])
        self.assertEqual(RT.ROTINA["etapa"], "fim")
        self.assertIsNone(RT.ROTINA["espera_ia"])
        self.assertEqual(RT._ler_estado_uso_noite("resumo")["resumo"]["fila"], 6)
        envio.assert_called_once_with(corte, noite_rotina="2026-12-13")

    def test_resumo_ao_retomar_nas_antigas_conta_o_estoque_apos_o_corte(self):
        for unidade in UNIDADES:
            self.processo(unidade, 1)
            self.processo(unidade, 2)
            with U.usar(unidade):
                AN.inscrever_triagens_antigas()
        RT.gravar_rotina(em_curso=True, etapa="triagens_antigas", ultima=NOITE, inicio=INICIO)
        RT.FP.ceder.side_effect = [True, False]
        RT.rotina_continuar(pular_saidas=True, pular_profundas=True)
        estado = RT._ler_estado_uso_noite("resumo")
        self.assertEqual(estado["resumo"]["fila"], 3)
        partes = RT.montar_resumo_noite(INICIO, datetime.now(), [], {}, {}, **estado["resumo"])
        self.assertIn("Na fila para as próximas noites: 3", "\n".join(partes))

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
