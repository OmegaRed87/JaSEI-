"""Análises ao mesmo tempo que a principal, na rotina da noite, e nome das contas nas telas (24/12/2026, dono)."""
import fcntl
import json
import os
import signal
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import sei_bot  # noqa: F401
import sei_tokens
import sei_unidades
from jasei import analise as AN, contas_claude as CC, nucleo as N, rotinas as RT
from jasei.ia import catalogo, piloto

A, B, C = "26.18.000000001-1", "26.18.000000002-2", "26.18.000000003-3"


class AnalisesExtrasTests(unittest.TestCase):
    def trocar(self, alvo, nome, *args, **kwargs):
        return self.enterContext(patch.object(alvo, nome, *args, **kwargs))

    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.trocar(N, "BASE", base)
        self.trocar(sei_unidades, "BASE", base)
        self.enterContext(sei_unidades.usar("GEREST"))
        self.trocar(N, "tarefa", N.Tarefa())
        self.trocar(N, "analise_da_fila", N.Tarefa())
        self.trocar(N, "analise_de_fundo", N.Tarefa())
        self.trocar(N, "analises_extras", (N.Tarefa(), N.Tarefa()))
        self.trocar(N, "ANALISES_EXTRAS_DIA", 1)
        self.trocar(RT.CM, "fundo_pausado_ate", return_value=0)
        self.trocar(N, "TRAVA_CLAUDE", threading.Lock())
        self.trocar(N, "ANALISE_ATIVA", True)
        self.trocar(N, "KILL", {"ativo": False})
        self.trocar(N, "evento")
        self.rotina = self.trocar(RT, "ROTINA", {"em_curso": True})
        self.trocar(RT, "MINUC", {"ativa": False})
        self.trocar(RT, "_EXTRAS_ADIADAS", {})
        self.trocar(RT, "_EXTRAS", {"fechadas": False, "feitas": 0})
        self.trocar(RT, "_memoria_livre_mb", return_value=5000)
        self.trocar(RT, "candidatos_minuciosa", return_value=[("GEREST", A), ("GERCON", B), ("GERCON", C)])
        self.trocar(RT, "_candidato_profunda_ainda_pendente", return_value=True)
        self.varrendo = self.trocar(RT.CM, "varredura_rodando", return_value=False)
        self.trocar(AN, "ler_fila_da_noite", return_value={})
        self.saidas = self.trocar(AN, "fila_revisoes_saida", return_value=[])
        self.antigas = {}
        self.trocar(AN, "ler_triagens_antigas", side_effect=lambda: dict(self.antigas))
        self.trocar(AN, "triagens_antigas_pendentes", side_effect=lambda: list(self.antigas.items()))
        self.trocar(AN, "_fila_noite_validada", return_value=False)
        self.trocar(AN, "retirar_triagem_antiga", side_effect=lambda n, q: self.antigas.pop(n, None) is not None)
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST"])
        self.trocar(AN, "pasta_em_caixa", return_value=True)
        self.trocar(AN, "dentro_da_rotina", return_value=True)
        self.trocar(AN, "fim_da_noite", return_value=datetime.now() + timedelta(hours=5))
        self.analisar = self.trocar(AN, "analisar_processo_agora", return_value=(True, ""))

    def test_manutencao_e_retrato_com_as_vagas_novas(self):
        self.rotina["em_curso"] = False
        estado = N.BASE / "estado"
        estado.mkdir()
        caminho = estado / "_manutencao.lock"
        caminho.write_text(f"{os.getpid()} teste")
        pedido, minuta = N.pedidos_extras[0], N.minutas_extras[0]
        try:
            with caminho.open() as arq:
                fcntl.flock(arq, fcntl.LOCK_EX)
                for vaga, campo in ((pedido, "pedidos"), (minuta, "minutas")):
                    vaga._nome = "em andamento"
                    RT.gravar_execucao()
                    self.assertTrue(json.loads(RT.arq_execucao().read_text())[campo])
                    RT._reservar_manutencao(estado)
                    self.assertEqual(json.loads((estado / "_manutencao.json").read_text()),
                                     {"senha": "teste", "livre": False})
                    vaga.liberar()
        finally:
            pedido.liberar()
            minuta.liberar()

    def test_reinicio_espera_minuta_entre_chamadas_e_aceita_retrato_antigo(self):
        from ferramentas import reiniciar

        retrato = N.BASE / "execucao.json"
        estados = [{"minutas": True}, {"minutas": True}, {}, {}, {}]
        vistos = []

        def dormir(_):
            estado = estados[len(vistos)]
            vistos.append(estado)
            retrato.write_text(json.dumps({"pedidos": False, "chamadas_ia": 0, **estado}))
            os.utime(retrato, ns=(len(vistos), len(vistos)))

        self.assertTrue(reiniciar.esperar(retrato, 10, dormir=dormir, agora=lambda: len(vistos)))
        self.assertEqual(vistos, estados)

    def test_situacao_e_parar_incluem_as_vagas_novas(self):
        self.rotina["em_curso"] = False
        vagas = (*N.pedidos_extras, *N.minutas_extras)
        for i, vaga in enumerate(vagas):
            vaga._nome = f"trabalho {i}"
            vaga.proc = Mock()
            self.addCleanup(vaga.liberar)
        with (patch.object(RT.CM, "pausar_fundo"), patch.object(RT, "parar_recuperacao"),
              patch.object(RT, "parar_rotina"), patch.object(RT, "interromper_fundo"),
              patch.object(N, "enviar")):
            self.assertEqual({detalhe for _, detalhe, _ in RT.CM.trabalhos_ativos().values()},
                             {vaga.nome for vaga in vagas})
            RT.CM.cmd_parar("")
        for vaga in vagas:
            self.assertTrue(vaga.parar)
            vaga.proc.send_signal.assert_called_once_with(signal.SIGINT)

    def test_de_dia_deixa_uma_vaga_para_as_pessoas(self):
        self.rotina["em_curso"] = False
        primeira, segunda = N.analises_extras
        self.assertFalse(RT.analise_extra(segunda))
        self.analisar.assert_not_called()
        self.assertTrue(RT.analise_extra(primeira))
        self.assertEqual(0, RT._EXTRAS["feitas"])
        with patch.object(RT.CM, "fundo_pausado_ate", return_value=datetime.now().timestamp() + 60):
            self.assertFalse(RT.analise_extra(primeira))

    def sem_detalhada(self):
        self.antigas.update({A: "q1", B: "q2"})
        self.trocar(RT, "candidatos_minuciosa", return_value=[])
        return N.analises_extras[0]

    def test_geral_antiga_so_depois_das_detalhadas_e_pelo_fim_da_fila(self):
        self.antigas.update({A: "q1", B: "q2"})
        vaga = N.analises_extras[0]
        self.assertTrue(RT.analise_extra(vaga))
        self.assertEqual("analisar-minucioso.md", self.analisar.call_args.kwargs["comando"])
        vaga = self.sem_detalhada()
        marcas = []

        def analisar(*_, **__):
            marcas.append((N.ATUAL.fila_da_noite, AN.PROFUNDA_AUTO.ativa))
            return True, ""
        self.analisar.side_effect = analisar
        self.assertTrue(RT.analise_extra(vaga))
        self.assertEqual((B,), self.analisar.call_args.args)
        self.assertEqual("analisar-processo.md", self.analisar.call_args.kwargs["comando"])
        self.assertEqual([(True, False)], marcas)
        self.assertFalse(getattr(N.ATUAL, "fila_da_noite", False))
        self.assertEqual({A: "q1"}, self.antigas)
        self.assertNotIn(("GEREST", B), RT._EXTRAS_ADIADAS)     # a detalhada dele pode vir em seguida

    def test_saida_pelo_fim_so_na_rotina_e_sem_repetir_na_principal(self):
        vaga = self.sem_detalhada()
        self.antigas.clear()
        self.trocar(RT, "gravar_rotina", side_effect=self.rotina.update)
        self.trocar(N, "Painel")
        self.trocar(AN.FP, "ceder", return_value=True)
        self.trocar(AN, "pasta_do_processo", return_value=N.BASE)
        self.trocar(N.modulo_resumo(), "revisao_cartao", return_value={"cobertura": 30})
        avisar = self.trocar(AN, "tela_saidas_atencao", return_value=5)
        N._gravar_json_atomico(N.BASE / "dados.json", {})
        for numero in (A, B):
            arq = N.BASE / numero
            N._gravar_json_atomico(arq, {"numero": numero, "pasta": str(N.BASE), "em_caixa": False,
                                         "saida": {"data": "hoje"}})
            self.saidas.return_value.append(("hoje", numero, "saida", "", arq))

        def executar(numero, *args, **kwargs):
            self.assertTrue(RT.trava_processo(numero).locked())
            return 0, ""
        rodar = self.trocar(AN, "_executar_saida_avulsa", side_effect=executar)
        self.rotina.update(em_curso=False, ultima="hoje")
        self.assertFalse(RT.analise_extra(vaga))
        self.saidas.assert_not_called()
        self.rotina.update(em_curso=True)
        self.assertTrue(RT.analise_extra(vaga))
        self.assertEqual(0, RT._EXTRAS["feitas"])
        self.assertNotIn("saidas_feitas", self.rotina)
        self.assertEqual((2, 2), RT._revisar_saidas_da_noite("hoje", retomar=True))
        self.assertEqual("hoje", self.rotina["saidas_feitas"])
        self.assertEqual([B, A], [c.args[0] for c in rodar.call_args_list])
        avisar.assert_called_once_with(msg_id=None)              # uma mensagem para a caixa, com as duas saídas
        self.assertEqual({A, B}, {i[0] for i in AN.ler_json(AN._arq_saidas_atencao())["itens"]})
        RT._avisar_saidas_das_caixas()
        avisar.assert_called_once()                              # sem saída nova, não repete
        with patch.object(AN, "avisar_saidas_da_noite", side_effect=RuntimeError):
            RT._avisar_saidas_das_caixas()                       # falha no aviso não derruba a rotina

    def test_lista_de_saidas_por_paginas_da_pior_para_a_melhor(self):
        self.rotina["ultima"] = "noite 2026-12-24"
        AN.guardar_saida_com_atencao(("velha", 1, 1))
        self.rotina["ultima"] = "noite 2026-12-25"
        for n in range(10):
            AN.guardar_saida_com_atencao((f"26.18.00000000{n}-0", 50 + n, 70))
        AN.guardar_saida_com_atencao(("26.18.000000009-0", 10, 20))      # revisada de novo: vale a última nota
        with patch.object(N, "enviar", return_value=None) as enviar, patch.object(N, "editar", return_value=77) as editar, \
                patch.object(N, "identificacao_processo", side_effect=str):
            AN.avisar_saidas_da_noite()                          # o Telegram recusou: tenta de novo na próxima vez
            enviar.reset_mock()
            enviar.return_value = 77
            AN.avisar_saidas_da_noite()
            AN.avisar_saidas_da_noite()
            AN.guardar_saida_com_atencao(("26.18.000000010-0", 99, 99))
            AN.avisar_saidas_da_noite()                          # saída nova: a mesma mensagem, atualizada
            self.assertEqual(77, editar.call_args.args[0])
            self.assertIn("11 saídas", editar.call_args.args[1])
            AN.tela_saidas_atencao(1, 55)
        enviar.assert_called_once()
        texto, teclado = enviar.call_args.args[0], str(enviar.call_args.kwargs["botoes"])
        self.assertIn("10 saídas na última rotina", texto)
        self.assertNotIn("velha", texto)
        self.assertLess(texto.index("26.18.000000009-0\n🔴 Conformidade: 10 %"), texto.index("26.18.000000000-0"))
        self.assertIn("rsa:GEREST:1", teclado)
        self.assertNotIn("Anterior", teclado)
        self.assertIn("Página 2 de 2", editar.call_args.args[1])
        self.assertLess(len(texto), 4000)

    def test_revisao_da_lista_abre_na_caixa_dela(self):
        from jasei import roteador as RO, usuarios as US
        caixas = []
        with (patch.object(AN, "mostrar_revisao", side_effect=lambda d: caixas.append((d, sei_unidades.ativa()))),
              patch.object(US, "nivel_de", return_value="admin"), patch.object(RT, "avisar_rotina_em_curso"),
              patch.object(RO.PJ, "sair"), patch.object(N, "api"), patch.object(N, "registrar")):
            for dado in ("rr:26180000000011:DIRPPO", "rr:26180000000011", "rr:26180000000011:XYZ"):
                RO.tratar_botao({"id": "1", "data": dado, "message": {"message_id": 5, "chat": {"id": N.CHAT_ID}}})
        self.assertEqual(["DIRPPO", "GEREST", "GEREST"], [u for _, u in caixas])
        self.assertEqual({"26180000000011"}, {d for d, _ in caixas})

    def test_pagina_da_lista_so_para_o_administrador(self):
        from jasei import usuarios as US
        self.assertFalse(US.permitido("gerente", botao="rsa:DIRPPO:1"))
        self.assertTrue(US.permitido("admin", botao="rsa:DIRPPO:1"))

    def test_processo_que_volta_durante_a_revisao_nao_fica_marcado(self):
        import sei_caixa
        arq = N.BASE / "estado" / f"{sei_caixa.slug(A)}.json"
        estado = {"numero": A, "pasta": str(N.BASE), "em_caixa": False, "saida": {"data": "hoje"}}
        N._gravar_json_atomico(N.BASE / "dados.json", {})
        N._gravar_json_atomico(arq, estado)
        self.trocar(AN, "pasta_do_processo", return_value=N.BASE)
        saida = ("hoje", A, "saida", "", arq)

        def volta(*_, **__):
            N._gravar_json_atomico(arq, {**estado, "em_caixa": True, "saida": None})
            return 0, ""
        with patch.object(AN, "_executar_saida_avulsa", side_effect=volta):
            self.assertEqual((False, None, None), AN.revisar_uma_saida(saida))
        self.assertFalse(AN.ler_json(arq).get("saida_revisada"))
        N._gravar_json_atomico(arq, {**estado, "saida_revisada": "2026-12-01T10:00"})
        self.assertIsNone(sei_caixa.voltou_campos(A)["saida_revisada"])

    def test_limite_da_caixa_conta_a_principal_em_curso_e_a_extra(self):
        vaga = self.sem_detalhada()
        self.antigas.clear()
        self.trocar(RT, "gravar_rotina", side_effect=self.rotina.update)
        self.trocar(N, "ROTINA_REVISOES_SAIDA", 2)
        self.trocar(N, "Painel")
        self.trocar(AN.FP, "ceder", return_value=True)
        self.saidas.return_value = [("hoje", n, "saida", "", N.BASE / n) for n in (A, B, C)]

        def revisar(saida, painel=None):
            if saida[1] == A:
                self.assertTrue(RT.analise_extra(vaga))
                self.assertFalse(RT.analise_extra(vaga))
            return True, None, None
        rodar = self.trocar(AN, "revisar_uma_saida", side_effect=revisar)
        self.assertEqual(RT._revisar_saidas_da_noite("hoje", retomar=True), (2, 0))
        self.assertEqual([c.args[0][1] for c in rodar.call_args_list], [A, C])
        self.assertEqual(self.rotina["saidas_feitas"], "hoje")

    def test_extra_confere_remessa_ja_revisada(self):
        vaga = self.sem_detalhada()
        self.antigas.clear()
        arq = N.BASE / A
        arq.write_text('{"remessas_revisadas":["hoje|DESTINO"]}')
        self.saidas.return_value = [("hoje", A, "saida", "hoje|DESTINO", arq)]
        rodar = self.trocar(AN, "_executar_saida_avulsa")
        self.assertTrue(RT.analise_extra(vaga))
        rodar.assert_not_called()

    def test_remessa_que_sumiu_da_coleta_nao_e_revisada(self):
        vaga = self.sem_detalhada()
        self.antigas.clear()
        arq = N.BASE / A
        N._gravar_json_atomico(arq, {"numero": A, "pasta": str(N.BASE), "em_caixa": True})
        N._gravar_json_atomico(N.BASE / "dados.json", {"remessas_mantido_aberto": []})
        self.saidas.return_value = [("hoje", A, "saida", "hoje|DESTINO", arq)]
        self.trocar(AN, "pasta_do_processo", return_value=N.BASE)
        rodar = self.trocar(AN, "_executar_saida_avulsa")
        RT.analise_extra(vaga)
        rodar.assert_not_called()
        self.assertNotIn("revisoes_validas", self.rotina)

    def test_desenho_em_preparo_passa_a_vez_para_as_gerais(self):
        self.antigas.update({A: "q1"})
        with AN.PREPARO_PARALELO:
            self.assertEqual(("GEREST", A, "q1"), RT._alvo_extra())
            self.assertEqual(("GERCON", B, None), RT._alvo_extra())   # sem geral, fica a detalhada
            self.rotina["em_curso"] = False
            self.assertEqual(("GERCON", C, None), RT._alvo_extra())

    def test_motivo_do_erro_e_da_espera_sem_mensagem(self):
        enviar = self.trocar(N, "enviar")
        vaga = N.analises_extras[0]
        self.analisar.return_value = False, "Documento inválido"
        self.assertFalse(RT.analise_extra(vaga))
        N.evento.assert_any_call("erro", onde="rotina_item", etapa="profundas", processo=A, erro="Documento inválido")
        self.analisar.side_effect = AN.EsperaIA({"motivo": "Sem conta disponível"})
        self.assertFalse(RT.analise_extra(vaga))
        self.assertEqual(N.evento.call_args.args, ("analise_extra",))
        self.assertEqual(N.evento.call_args.kwargs["motivo"], "Sem conta disponível")
        enviar.assert_not_called()

    def test_geral_que_falha_fica_na_fila_e_nao_se_repete(self):
        vaga = self.sem_detalhada()
        self.analisar.return_value = (False, "falhou")
        self.assertFalse(RT.analise_extra(vaga))
        self.assertFalse(RT.analise_extra(vaga))
        self.assertFalse(RT.analise_extra(vaga))
        self.assertEqual([B, A], [c.args[0] for c in self.analisar.call_args_list])
        self.assertEqual({A: "q1", B: "q2"}, self.antigas)

    def test_geral_nao_roda_de_dia_nem_na_caixa_em_varredura_nem_ja_feita(self):
        vaga = self.sem_detalhada()
        self.rotina["em_curso"] = False
        self.assertFalse(RT.analise_extra(vaga))
        self.rotina["em_curso"] = True
        N.tarefa.ocupar("[GEREST] varredura completa da caixa")
        self.varrendo.return_value = True
        self.assertFalse(RT.analise_extra(vaga))
        self.varrendo.return_value = False
        with patch.object(AN, "_fila_noite_validada", return_value=True):
            self.assertTrue(RT.analise_extra(vaga))             # a principal fez antes: passa ao próximo
        self.analisar.assert_not_called()
        self.assertNotIn(("GEREST", B), RT._EXTRAS_ADIADAS)

    def test_caixa_sem_geral_nao_e_relida_a_cada_minuto(self):
        vaga = self.sem_detalhada()
        self.antigas.clear()
        for _ in range(3):
            self.assertFalse(RT.analise_extra(vaga))
        self.assertEqual(1, AN.triagens_antigas_pendentes.call_count)

    def test_baixa_da_fila_antes_de_soltar_a_vaga(self):
        vaga = self.sem_detalhada()
        ocupada = []

        def retirar(numero, _):
            ocupada.append(vaga.ocupada())
            return self.antigas.pop(numero, None) is not None
        with patch.object(AN, "retirar_triagem_antiga", side_effect=retirar):
            self.assertTrue(RT.analise_extra(vaga))
        self.assertEqual([True], ocupada)
        self.assertFalse(vaga.ocupada())

    def test_total_de_cinco_ao_mesmo_tempo(self):
        self.assertEqual(4, N.ANALISES_EXTRAS)                  # e a principal, à noite

    def test_fundo_que_veio_do_dia_conta_entre_as_cinco(self):
        N.analise_de_fundo.ocupar("análise de fundo")
        self.assertTrue(RT._pode_extra(N.analises_extras[0]))
        self.assertFalse(RT._pode_extra(N.analises_extras[-1]))

    def test_desenho_nao_baixado_fica_para_quem_abre_o_sei(self):
        import sei_dwg
        lido = dict(total=1, lidos=[], sem_arquivo=["x"], falhas=[], pendentes_tempo=[], incertos=[])
        self.trocar(N, "_recarregar", side_effect=lambda modulo: modulo)
        self.trocar(sei_dwg, "preparar", return_value=lido)
        with self.assertRaises(AN.EsperaIA) as recusa:
            AN.preparar_cad(N.BASE, A, so_local=True)
        self.assertTrue(recusa.exception.falta_arquivo)
        self.assertIn("1 DWG/DXF", AN.preparar_cad(N.BASE, A))

    def test_pedido_solta_a_espera_do_preparo(self):
        vaga = N.analises_extras[0]
        vaga.ocupar(f"análise de {A}")
        with N.usar_tarefa(vaga), AN.PREPARO_PARALELO:
            vaga.interromper(local=True)
            with self.assertRaises(InterruptedError), AN._vez_do_preparo():
                pass
        self.assertFalse(AN.PREPARO_PARALELO.locked())

    def test_triagem_do_fundo_nao_retoma_a_rotina(self):
        fundo = N.analise_de_fundo
        fundo.ocupar("análise de 1 processo sem análise")
        with (N.usar_tarefa(fundo), patch.object(AN, "_analisar_caixa_em_lotes", return_value=None),
              patch.object(AN, "analisar_fila_da_noite") as fila, patch.object(N, "em_thread") as thread):
            AN.analisar_caixa_em_lotes(lotes_max=1)
        fila.assert_not_called()
        thread.assert_not_called()
        self.assertFalse(fundo.ocupada())

    def test_analise_de_fundo_nao_poe_o_pedido_na_fila(self):
        with patch.object(N, "analise_de_fundo", N.Tarefa()) as fundo:
            fundo.ocupar("análise de fundo")
            with N.usar_tarefa(fundo), N.vez_do_claude(lambda: False, aguardar=False) as vez:
                self.assertTrue(vez)
                self.assertTrue(N.FP._livre())
                N.tarefa.parar = True                           # a pessoa parou o próprio pedido
                N.tarefa._nome = "pedido"
                self.assertFalse(N.tarefa_interrompida())

    def test_pedido_do_mesmo_processo_passa_a_frente(self):
        fundo, extra = N.analise_de_fundo, N.analises_extras[0]
        extra.ocupar(f"análise de {A}")
        fundo.ocupar("análise aprofundada automática")
        with patch.dict(RT.FUNDO, chave=("GEREST", AN.so_digitos(B))):
            N.FP._abrir_caminho((AN.so_digitos(C),))
            self.assertFalse(extra.parar or fundo.parar)
            N.FP._abrir_caminho((AN.so_digitos(A),))
            self.assertTrue(extra.parar)
            self.assertFalse(fundo.parar)
            N.FP._abrir_caminho((AN.so_digitos(B),))
            self.assertTrue(fundo.parar)

    def test_pula_a_caixa_em_varredura_e_nao_repete_processo(self):
        N.tarefa._nome = "[GEREST] varredura completa da caixa"
        self.varrendo.return_value = True
        self.assertEqual([("GERCON", B, None), ("GERCON", C, None), None], [RT._alvo_extra() for _ in range(3)])

    def test_nome_velho_da_varredura_nao_bloqueia_a_caixa(self):
        N.tarefa._nome = "[GEREST] varredura completa da caixa"
        self.assertEqual(("GEREST", A, None), RT._alvo_extra())

    def test_pula_o_que_esta_na_fila_da_noite(self):
        with patch.object(AN, "ler_fila_da_noite", return_value={A: "x", B: "x"}):
            self.assertEqual(("GERCON", C, None), RT._alvo_extra())

    def test_so_roda_na_rotina_com_memoria_e_libera_a_vaga(self):
        vaga = N.analises_extras[0]
        with patch.object(RT, "_memoria_livre_mb", return_value=1999):
            self.assertFalse(RT.analise_extra(vaga))
        self.analisar.assert_not_called()

        def analisar(numero, **kwargs):
            self.assertIs(vaga, N.tarefa_atual())
            self.assertIn(("GEREST", AN.so_digitos(A)), RT._em_curso_profundas())
            self.assertTrue(AN.PROFUNDA_AUTO.ativa)
            return True, ""
        self.analisar.side_effect = analisar
        self.assertTrue(RT.analise_extra(vaga))
        self.assertFalse(vaga.ocupada())
        self.assertFalse(AN.PROFUNDA_AUTO.ativa)
        self.assertFalse(RT.trava_processo(A).locked())

    def test_erro_na_analise_libera_tudo(self):
        self.analisar.side_effect = RuntimeError("falhou")
        with self.assertRaises(RuntimeError):
            RT.analise_extra(N.analises_extras[0])
        self.assertFalse(N.analises_extras[0].ocupada())
        self.assertFalse(RT.trava_processo(A).locked())

    def test_parar_a_rotina_para_a_extra(self):
        vaga = N.analises_extras[0]

        def analisar(numero, **kwargs):
            RT.ROTINA["inicio"] = "x"
            with patch.object(RT, "gravar_rotina"):
                RT.parar_rotina(inicio="x")
            self.assertTrue(N.tarefa_interrompida())
            return False, "Análise interrompida."
        self.analisar.side_effect = analisar
        self.assertFalse(RT.analise_extra(vaga))

    def test_parar_sem_inicio_tambem_para_a_extra(self):
        vaga = N.analises_extras[0]
        vaga.ocupar("análise")
        vaga.grupo = "rotina"
        with patch.object(RT, "gravar_rotina"):
            RT.parar_rotina()
        self.assertTrue(vaga.parar)

    def test_fim_da_rotina_espera_a_extra_e_nao_comeca_outra(self):
        vaga = N.analises_extras[0]
        vaga.ocupar("análise")
        soltar = threading.Timer(0.2, vaga.liberar)
        soltar.start()
        self.addCleanup(soltar.join)
        with patch.object(RT.time, "sleep", side_effect=lambda s: soltar.join()):
            RT._EXTRAS["feitas"] = 2
            self.assertEqual(2, RT.aguardar_analises_extras())
        self.assertFalse(vaga.ocupada())
        self.assertFalse(RT.analise_extra(vaga))
        self.analisar.assert_not_called()

    def test_falta_de_arquivo_nao_volta_na_mesma_noite(self):
        self.analisar.side_effect = AN.EsperaIA({"motivo": "Há folhas sem imagem.", "falta_arquivo": True}, item=A, tarefa="minuciosa")
        self.assertFalse(RT.analise_extra(N.analises_extras[0]))
        self.assertGreater(RT._EXTRAS_ADIADAS["GEREST", A], datetime.now().timestamp() + 3600)

    def test_a_vez_da_extra_nao_espera_a_principal(self):
        extra1, extra2 = N.analises_extras
        with N.vez_do_claude(lambda: False, aguardar=False) as principal:
            self.assertTrue(principal)
            with N.usar_tarefa(extra1), N.vez_do_claude(lambda: False, aguardar=False) as uma:
                self.assertTrue(uma)
                with N.usar_tarefa(extra2), N.vez_do_claude(lambda: False, aguardar=False) as outra:
                    self.assertTrue(outra)
            with N.vez_do_claude(lambda: False, aguardar=False) as repetida:
                self.assertFalse(repetida)

    def test_reinicio_acaba_a_minuta_e_o_pedido_que_ja_comecaram(self):
        minuta, pedido = N.minutas_extras[0], N.pedidos_extras[0]
        for vaga in (minuta, pedido):
            vaga._nome = "em andamento"
            self.addCleanup(vaga.liberar)
        with patch.object(N, "reinicio_pedido", return_value=True):
            for vaga in (minuta, pedido):
                with N.usar_tarefa(vaga), N.vez_do_claude(lambda: False, aguardar=False) as livre:
                    self.assertTrue(livre)
            with N.usar_tarefa(N.analises_extras[0]), N.vez_do_claude(lambda: False, aguardar=False) as livre:
                self.assertFalse(livre)

    def test_extra_nao_divide_conta_nem_usa_gemini(self):
        cfg = catalogo.PADRAO
        ofertas = [("conta1", "opus"), ("conta2", "opus"), ("agy", "hydrogen")]
        cfg = {**cfg, "contas": {"conta1": {"fabricante": "claude"}, "conta2": {"fabricante": "claude"},
                                 "agy": {"fabricante": "gemini"}},
               "modelos": {"opus": {"id_cli": "opus"}, "hydrogen": {"id_cli": "hydrogen"}}}
        self.trocar(catalogo, "camadas_da_tarefa", return_value=["ponta"])
        self.trocar(catalogo, "_ofertas_da_camada", return_value=ofertas)
        self.trocar(piloto.cotas, "chave_grupo", side_effect=lambda cfg, conta, modelo: ("x", conta, None))
        self.trocar(piloto, "_POR_IDENT", {"i": {"conta": "conta1"}})

        def contas(grupo=None):
            return [c for c, _, _ in piloto._ofertas_candidatas(cfg, "minuciosa", {}, None, datetime.now(), grupo,
                                                                {"conta1", "conta2", "agy"})]
        self.assertEqual(["conta1", "conta2", "agy"], contas())
        for vaga in (N.analises_extras[0], N.minutas_extras[0]):
            with N.usar_tarefa(vaga):
                self.assertEqual(["conta2"], contas())
                self.assertEqual([], contas(("x", "conta1", None)))
        with N.usar_tarefa(N.pedidos_extras[0]), patch.dict(piloto._POR_IDENT, g={"conta": "agy"}):
            self.assertEqual(["conta1", "conta2"], contas())

    def test_pedido_da_pessoa_vai_para_outra_conta_e_so_divide_sem_opcao(self):
        self.trocar(piloto, "_POR_IDENT", {"i": {"conta": "conta1", "chave_cota": ("claude", "conta1", None),
                                                 "previsto": {"janela": 0.0, "semana": 0.0}}})
        self.trocar(piloto, "contas_com_login", return_value={"conta1", "conta2"})
        self.trocar(piloto, "leituras_com_login", return_value={})
        self.trocar(piloto, "_precisa_renovar", return_value=False)
        self.trocar(piloto, "_ofertas_candidatas", return_value=[
            ("conta1", "opus", ("claude", "conta1", None)), ("conta2", "opus", ("claude", "conta2", None))])
        cabe, vistas = {"conta2"}, []

        def escolher(tarefa, *, ofertas, **_):
            vistas.append({conta for conta, _ in ofertas})
            return {"ok": bool(vistas[-1] & cabe), "motivo": "", "conta": "conta2", "modelo": "opus"}
        self.trocar(piloto.seletor, "escolher", side_effect=escolher)
        self.assertTrue(piloto.consultar("analise", interativo=True)["ok"])
        self.assertEqual([{"conta2"}], vistas)
        cabe.clear()
        self.assertFalse(piloto.consultar("analise", interativo=True)["ok"])
        self.assertEqual([{"conta2"}, {"conta1", "conta2"}], vistas[1:])


class RotuloAutomaticoTests(unittest.TestCase):
    def test_analise_paralela_nao_aparece_como_pedido(self):
        from jasei import cota_claude as Q
        with patch.dict(RT.ROTINA, em_curso=False), patch.object(Q.US, "nome_de", return_value="administrador"):
            self.assertEqual("PEDIDO DE ADMINISTRADOR", Q._contexto_chamada("minuciosa", N.CHAT_ID))
            for vaga in (N.analises_extras[0], N.minutas_extras[0]):
                with N.usar_tarefa(vaga):
                    self.assertEqual("AUTOMÁTICA", Q._contexto_chamada("redacao", N.CHAT_ID))
            with N.usar_tarefa(N.pedidos_extras[0]), patch.dict(RT.ROTINA, em_curso=True):
                self.assertEqual("PEDIDO DE ADMINISTRADOR", Q._contexto_chamada("redacao", N.CHAT_ID))


class NomeDasContasTests(unittest.TestCase):
    def test_nome_e_ordem_por_familia(self):
        ids = ["agy2", "codex3", "conta10", "codex", "conta2", "agy", "conta1"]
        self.assertEqual(["Claude 1", "Claude 2", "Claude 10", "Codex 1", "Codex 3", "Gemini 1", "Gemini 2"],
                         [CC.nome(c) for c in sorted(ids, key=sei_tokens.ordem_conta)])

    def test_pasta_da_transcricao(self):
        self.assertEqual("Claude 5", sei_tokens.conta_da_pasta("/x/.claude-conta5/projects"))
        self.assertEqual("Claude 1", sei_tokens.conta_da_pasta("/x/.claude/projects"))


if __name__ == "__main__":
    unittest.main()
