"""Regressões de 19/12. Provedores e caixas locais são fictícios."""
import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import sei_resumo
import sei_unidades
from dados_analise import cartao
from jasei import analise as AN, antigravity as AG, nucleo as N, relatorio_sistema as RS, rotinas as RT
from jasei.validacao_analise import ajustar_lacunas, validar_analise
from test_ia_f4_fluxos import BaseF4, NUMERO, RECUSA, oferta


OUTRO = "26.18.000000002-2"
INICIO = "2026-12-01T00:00:00"
MOTORES = (("conta1", "claude"), ("codex", "codex"), ("agy", "gemini"))


class Publicacao(BaseF4):
    def setUp(self):
        super().setUp()
        self.mock(sei_unidades, "BASE", new=self.base)
        self.enterContext(sei_unidades.usar("GEREST"))
        self.pastas = {NUMERO: self.pasta, OUTRO: self.base / OUTRO}
        self.mock(AN, "pasta_do_processo", side_effect=self.pastas.get)
        self.mock(AN, "achar_claude", return_value="simulado")
        self.mock(AN, "preparar_contexto_relacionados")
        self.mock(AN, "aplicar_calculos")
        self.mock(AN, "carimbar_modelo")
        self.mock(AN.piloto, "_ler_depois")
        self.consultar = self.mock(AN.piloto, "consultar", return_value=oferta())
        self.mock(N, "Painel", return_value=Mock())
        self.mock(RT, "evento_falha_item_noite")
        self.mock(RT, "adiar_fila_sem_ia")
        self.coleta = {"numero": NUMERO, "em_caixa": True, "documentos": [{"id": 7, "versao_texto": "v1"}]}
        self.gravar("dados.json", self.coleta)
        self.gravar("documentos/001.txt", "texto original")
        self.estado = sei_resumo._arquivo_estado_processo(NUMERO)

    def simular(self, motor, arquivo, durante=None):
        conta, fabricante = motor
        self.decidir.side_effect = lambda *a, **kw: dict(oferta(conta, fabricante), resultado="erro")

        def gravar(pasta):
            self.assertNotEqual(pasta, self.pasta)
            if arquivo is not None:
                texto = arquivo if isinstance(arquivo, str) else json.dumps(arquivo)
                (pasta / "analise.json").write_text(texto, encoding="utf-8")
            if durante:
                durante()

        def claude(prompt, *args, **kwargs):
            destino = AN.CLAUDE_PEDIDO.valor["pasta_saida"]
            self.assertIn(str(destino), prompt)
            gravar(destino)
            return 0, "ok"

        def ag(numero, *args, **kwargs):
            area = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.base)))
            destino = area / AG._nome(numero)
            destino.mkdir()
            gravar(destino)
            return 0, "ok", area

        self.mock(AN, "instrucao_de", return_value="Faça a análise.")
        self.mock(AN, "rodar_claude", side_effect=claude)
        self.mock(AG, "rodar", side_effect=ag)

    def fila(self, numeros=(NUMERO,)):
        AN._gravar_fila_noite(dict.fromkeys(numeros, INICIO))

    def executar(self):
        AN.PONTA_RECUSADA.clear()                 # cada simulação é um dia novo
        return AN.analisar_fila_da_noite(tarefa_ocupada=True, recuperacao_diurna=True)

    def test_mesmos_motores_preservam_analise_e_fila_quando_a_entrega_falha(self):
        anterior = cartao(profundidade="triagem")
        analise = self.gravar("analise.json", anterior)
        entrada = self.gravar("calculos_entrada.json", {"anterior": True})
        self.fila()
        for motor in MOTORES:
            for resposta in (None, "{", {"pedido": "Simulado"}, cartao(profundidade="triagem"),
                             cartao(profundidade="minuciosa parcial"), cartao(numero=OUTRO),
                             cartao(unidade="DIRPPO"), cartao(pendencias=[None]), cartao(resposta={})):
                with self.subTest(motor=motor, resposta=resposta):
                    antes = len(self.historico)
                    self.simular(motor, resposta)
                    self.executar()
                    self.assertEqual(len(self.historico), antes + 2)   # 23/12/2026: a que falha é tentada mais uma vez
                    self.assertEqual(self.historico[-1]["resultado"], "erro")
                    self.assertEqual(json.loads(analise.read_text()), anterior)
                    self.assertEqual(json.loads(entrada.read_text()), {"anterior": True})
                    self.assertEqual(AN.ler_fila_da_noite(), {NUMERO: INICIO})
                    AN.carimbar_modelo.assert_not_called()

    def test_publicacao_valida_carimba_versoes_em_todos_os_motores(self):
        for motor in MOTORES:
            with self.subTest(motor=motor):
                self.gravar("analise.json", cartao(profundidade="triagem"))
                self.fila()
                self.simular(motor, cartao())
                self.executar()
                self.assertEqual(self.historico[-1]["resultado"], "ok")
                atual = AN._ler_analise_da_pasta(self.pasta)
                self.assertEqual(atual["unidade"], "GEREST")
                self.assertEqual(atual["versoes_texto"], {"7": "v1"})
                self.assertEqual(atual["motor"], motor[0])
                self.assertEqual(AN.ler_fila_da_noite(), {})

    def test_triagem_so_satisfaz_a_tarefa_de_triagem(self):
        for motor in MOTORES:
            with self.subTest(motor=motor):
                self.simular(motor, cartao(profundidade="triagem"))
                self.assertEqual(AN.analisar_processo_agora(NUMERO, comando="triar-processo.md"), (True, ""))
                self.assertFalse(AN._fila_noite_validada(NUMERO, INICIO))
                (self.pasta / "analise.json").unlink()

    def test_rejeita_coleta_alterada_no_meio_da_chamada(self):
        anterior = cartao(profundidade="triagem")
        analise = self.gravar("analise.json", anterior)
        for motor in MOTORES:
            with self.subTest(motor=motor):
                self.simular(motor, cartao(), durante=lambda: self.gravar("documentos/001.txt", "nova versão"))
                self.assertFalse(AN.analisar_processo_agora(NUMERO)[0])
                self.assertEqual(json.loads(analise.read_text()), anterior)

    def test_sucesso_sem_cartao_suficiente_nao_remove_inscricao(self):
        self.fila()
        for entrega in (None, cartao(profundidade="triagem"), cartao(versoes_texto={"7": "antiga"}),
                        cartao(_anterior=True),
                        cartao(pendencias=None), cartao(profundidade="minuciosa parcial")):
            def publicar(*_):
                if entrega:
                    self.gravar("analise.json", entrega)
                return True, ""

            with self.subTest(entrega=entrega), patch.object(AN, "analisar_processo_agora", side_effect=publicar):
                self.executar()
                self.assertEqual(AN.ler_fila_da_noite(), {NUMERO: INICIO})

    def test_lacuna_de_leitura_conclui_a_inscricao(self):
        # 21/12/2026 (dono): só um documento novo reabre a análise concluída com lacuna.
        self.fila()

        def publicar(*_):
            self.gravar("analise.json", cartao(confianca="baixa — documento não foi lido"))
            return True, ""

        with patch.object(AN, "analisar_processo_agora", side_effect=publicar):
            self.executar()
        self.assertEqual(AN.ler_fila_da_noite(), {})

    def test_reinscricao_durante_execucao_preserva_a_nova_movimentacao(self):
        self.fila()
        self.simular(MOTORES[0], cartao(), durante=lambda: AN.guardar_para_a_noite([NUMERO, OUTRO]))
        self.executar()
        fila = AN.ler_fila_da_noite()
        self.assertEqual(set(fila), {NUMERO, OUTRO})
        self.assertNotEqual(fila[NUMERO], INICIO)
        self.assertFalse((self.pasta / "analise.json").exists())

    def test_saida_entre_consulta_e_reserva_suspende_e_retorno_reaproveita_inscricao(self):
        self.fila()
        self.simular(MOTORES[0], cartao())

        def conferir(*a, **kw):
            N._gravar_json_atomico(self.estado, {"em_caixa": False})
            return oferta()

        self.consultar.side_effect = conferir
        self.executar()
        self.decidir.assert_not_called()
        self.assertEqual(AN.ler_fila_da_noite(), {NUMERO: INICIO})
        self.assertEqual(AN.pendentes_da_noite(), {})
        self.executar()
        self.consultar.assert_called_once()
        N._gravar_json_atomico(self.estado, {"em_caixa": True})
        self.assertEqual(AN.pendentes_da_noite(), {NUMERO: INICIO})
        self.consultar.side_effect = None
        self.executar()
        self.decidir.assert_called_once()
        self.assertEqual(AN.ler_fila_da_noite(), {})

    def test_saida_durante_preparacao_do_contexto_nao_reserva_analise(self):
        self.simular(MOTORES[1], cartao())
        AN.preparar_contexto_relacionados.side_effect = lambda *a, **k: N._gravar_json_atomico(
            self.estado, {"em_caixa": False})
        self.assertFalse(AN.analisar_processo_agora(NUMERO)[0])
        self.decidir.assert_not_called()
        AG.rodar.assert_not_called()

    def test_nao_visualizado_nao_impede_pedido_explicito(self):
        self.simular(MOTORES[0], cartao())
        self.gravar("dados.json", {"numero": NUMERO, "nao_visualizado": True})
        self.assertTrue(AN.analisar_processo_agora(NUMERO, manual=True)[0])

    def test_saida_confirmada_nao_impede_pedido_explicito(self):
        self.simular(MOTORES[0], cartao())
        N._gravar_json_atomico(self.estado, {"em_caixa": False})
        self.assertTrue(AN.analisar_processo_agora(NUMERO, manual=True)[0])

    def test_prechecagem_considera_porte_e_classe_da_analise_anterior(self):
        self.fila((NUMERO, OUTRO))
        self.gravar("analise.json", {"marcador_aplicado": "teste"})
        self.gravar("analise_anterior.json", cartao(classificacao="Diligência de órgão de controle"))
        outra = self.pastas[OUTRO]
        N._gravar_json_atomico(outra / "dados.json", {"numero": OUTRO})
        self.assertEqual(AN.camada_por_processo("analise", self.pasta), "ponta")
        self.assertEqual(AN.chave_fila_processo(NUMERO)[0], 0)
        self.consultar.side_effect = lambda *a, restricoes=None, **kw: (
            oferta() if restricoes == {"camada": "ponta"} else RECUSA)
        self.simular(MOTORES[1], cartao())
        self.executar()
        self.assertEqual(AN.ler_fila_da_noite(), {OUTRO: INICIO})
        self.assertEqual(self.decidir.call_args.kwargs["restricoes"], {"camada": "ponta"})
        self.consultar.reset_mock()
        self.consultar.side_effect = None
        self.consultar.return_value = RECUSA
        itens = [("GEREST", OUTRO), ("GEREST", OUTRO), ("GEREST", NUMERO)]
        with patch.object(AN, "porte_ia", side_effect=lambda p: {"arquivos": 1 if p == outra else 85}):
            self.assertIsInstance(AN.checar_cota_fila("fila", itens), AN.EsperaIA)
        self.assertEqual([c.kwargs["tamanho"]["arquivos"] for c in self.consultar.call_args_list], [1, 85])

    def test_resumo_separa_ativos_e_saidas_sem_somar_filas_duplicadas(self):
        self.fila()
        N._gravar_json_atomico(self.estado, {"em_caixa": False})
        N._gravar_json_atomico(self.pastas[OUTRO] / "dados.json", {"numero": OUTRO})
        N._gravar_json_atomico(AN.arq_triagens_antigas(), {"processos": {NUMERO: INICIO, OUTRO: INICIO}})
        detalhe = RS._medir_filas(self.base)
        self.assertEqual(detalhe, dict(total=2, ativos=1, suspensos=1, atendidos=0, incertos=0))
        fim = datetime(2026, 12, 19)
        fotos = {fim.isoformat(): {"fila": 2, "fila_detalhe": detalhe, "usado": 2, "livre": 4,
                                   "pastas": {}, "gravados": {}}}
        texto = str(RS.blocos(fim - timedelta(days=1), fim, self.base / "logs", fotos))
        self.assertIn("1 ativo", texto)
        self.assertIn("1 suspenso", texto)

    def test_contrato_legado_e_cobertura(self):
        antigo = cartao()
        antigo.pop("resposta")
        self.assertEqual(validar_analise(antigo, legado=True), antigo)
        for item in (cartao(cobertura={}), cartao(cobertura={"documentos_lidos": "todos"}), antigo):
            with self.assertRaises(ValueError):
                validar_analise(item)
        with self.assertRaises(ValueError):
            validar_analise(cartao(profundidade="minuciosa"), tarefa="minuciosa")

    def test_lacuna_identificada_fora_do_formato_e_aceita_e_a_escondida_nao(self):
        def cob(lidos, itens):
            return cartao(cobertura=dict(documentos_total=3, documentos_lidos=lidos, pranchas_total=0,
                                         pranchas_conferidas=0, nao_lidos=itens))
        a = validar_analise(ajustar_lacunas(cob(1, ["Memorial 1", {"documento": "Planta 2"}])))
        self.assertEqual(a["cobertura"]["nao_lidos"], [{"documento": "Memorial 1", "motivo": "motivo não informado"},
                                                       {"documento": "Planta 2", "motivo": "motivo não informado"}])
        for itens in ([], ["Memorial 1"], ["Memorial 1", ""], ["Memorial 1", {"motivo": "não abriu"}], ["Memorial 1", 7]):
            with self.assertRaisesRegex(ValueError, "2 por ler"):
                validar_analise(ajustar_lacunas(cob(1, itens)))
        for vazio in (None, {}, {"cobertura": None}, {"cobertura": {"nao_lidos": "x"}}):
            self.assertEqual(ajustar_lacunas(vazio), vazio)

    def test_roteiro_de_revisao_tem_um_unico_destino(self):
        raiz = Path(AN.__file__).resolve().parents[1]
        with (patch.object(N, "BASE", raiz), patch.object(AN, "aviso_roteiro", return_value=""),
              patch.object(AN, "aviso_injecao", return_value="")):
            instrucao = AN.instrucao_de("revisar-processo.md", NUMERO, self.pasta, recorte=True)
        self.assertNotIn("Grave `revisao.json` na pasta do processo", instrucao)
        self.assertIn("Grave `revisao.json` na raiz da área de trabalho", instrucao)
        self.assertIn("remessa_chave", instrucao)
