"""23/12/2026 (dono): correções depois da primeira noite acompanhada."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import sei_bot  # noqa: F401
import sei_caixa as C
from jasei import analise as AN, comandos as CM, mensagem_do_dia as MD, nucleo as N, rotinas as RT

NUMERO = "26.18.000000001-1"


def linhas(n, inicio=0):
    return [{"data": "01/11/2026 10:00", "unidade": "U", "usuario": "m", "descricao": f"d{i}"} for i in range(inicio, n)]


class HistoricoComErroDoSei(unittest.TestCase):
    def ler(self, quadros, erro, anteriores, proxima=None):
        estado, arvore = {}, Mock()
        with patch.multiple(C, contar_na_tela=AsyncMock(return_value=1), clicar=AsyncMock(), urls_vis=lambda p: (),
                            esperar_troca=AsyncMock(return_value=True), checar_sessao=Mock(),
                            procurar=AsyncMock(side_effect=[None, proxima]), avaliar=AsyncMock(return_value=erro),
                            achar_frame=lambda p, n: "quadro", descendentes=lambda f: [f],
                            historico_nos_quadros=AsyncMock(side_effect=quadros),
                            total_do_historico=AsyncMock(return_value=575 if quadros[0] else None)), \
                patch.object(C.asyncio, "sleep", AsyncMock()):
            return asyncio.run(C.ler_andamentos(None, arvore, estado, anteriores=anteriores)), estado

    def test_erro_na_primeira_pagina_mantem_o_historico_anterior(self):
        lido, estado = self.ler([[]], True, linhas(5))
        self.assertEqual(linhas(5), lido)
        self.assertTrue(estado["historico_incompleto"])
        self.assertEqual([], self.ler([[]], False, linhas(5))[0])      # sem o erro na tela, segue virando falha do processo

    def test_erro_na_pagina_seguinte_nao_espera(self):
        # uma só leitura depois do clique: antes eram 60 s de espera por processo
        lido, estado = self.ler([linhas(100), []], True, linhas(150, 2), proxima="link")
        self.assertEqual(150, len(lido))
        self.assertTrue(estado["historico_incompleto"])


class Rascunhos(unittest.TestCase):
    def test_antigo_so_uma_vez_por_semana(self):
        agora = datetime.now()

        def dados(dias, **campos):
            return {"documentos": [{"id": "1", "tipo": "html", "interno": True, **campos,
                                    "data": (agora - timedelta(days=dias)).strftime("%d/%m/%Y") if dias is not None else ""}]}
        ontem, faz_tempo = ((agora - timedelta(days=d)).isoformat() for d in (1, 8))
        self.assertTrue(C.conferir_rascunho(dados(1), ontem))
        self.assertTrue(C.conferir_rascunho(dados(None), ontem))
        self.assertFalse(C.conferir_rascunho(dados(5), ontem))
        self.assertTrue(C.conferir_rascunho(dados(5), faz_tempo))
        self.assertFalse(C.conferir_rascunho(dados(1, assinado=True), faz_tempo))


class BomDia(unittest.TestCase):
    def test_sai_na_hora_mesmo_com_a_rotina_lendo(self):
        agora = datetime(2026, 12, 23, 7, 0)
        for em_curso in (True, False):
            with self.subTest(em_curso=em_curso), patch.object(N, "MENSAGEM_DO_DIA_ATIVA", True), \
                    patch.object(N, "BOT_NOME", "robo"), patch.object(N, "dia_com_expediente", return_value=True), \
                    patch.object(MD, "concluida_hoje", return_value=False), patch.object(MD.R, "_espera", return_value=False), \
                    patch.object(MD.R, "varredura_em_curso", return_value=True), \
                    patch.dict(RT.ROTINA, em_curso=em_curso), patch.object(N, "em_thread") as thread:
                MD.mensagem_do_dia_relogio(agora)
                self.assertEqual(em_curso, thread.called)


class NovaTentativa(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(AN.PONTA_RECUSADA, clear=True))

    def rodar(self, resultados, **opcoes):
        def uma(*args, **kwargs):
            r = resultados[len(chamadas)]
            chamadas.append(kwargs.get("restricoes"))
            if isinstance(r, Exception):
                raise r
            if not r[0]:
                args[6]["motivo"] = r[1]
            return r
        chamadas = []
        with patch.object(AN, "_analisar_processo_agora", side_effect=uma), patch.object(N, "evento") as evento, \
                patch.dict(N.KILL, ativo=False):
            return AN.analisar_processo_agora(NUMERO, **opcoes), chamadas, evento

    def test_quem_desiste_ganha_uma_chance_com_a_ponta(self):
        (ok, _), chamadas, evento = self.rodar([(False, "análise não gravada"), (True, "")])
        self.assertTrue(ok)
        self.assertEqual([None, {"camada": "ponta"}], chamadas)
        self.assertEqual("nova_tentativa_ia", evento.call_args_list[0].args[0])
        self.assertNotIn("motivo", evento.call_args.kwargs)

    def test_so_uma_vez_e_so_quando_faz_sentido(self):
        self.assertEqual(2, len(self.rodar([(False, "análise não gravada")] * 3)[1]))
        self.assertEqual(1, len(self.rodar([(False, "análise não gravada")] * 3)[1]))    # ponta já recusada hoje
        AN.PONTA_RECUSADA.update({k: datetime.now().date() - timedelta(days=1) for k in AN.PONTA_RECUSADA})
        self.assertEqual(2, len(self.rodar([(False, "análise não gravada")] * 3)[1]))
        AN.PONTA_RECUSADA.clear()
        self.rodar([(False, "análise não gravada"), (False, "coleta alterada")])
        self.assertEqual({}, AN.PONTA_RECUSADA)              # a coleta mudou: não foi culpa do modelo
        self.assertEqual(1, len(self.rodar([(False, "coleta alterada")] * 2)[1]))
        self.assertEqual(1, len(self.rodar([(False, "x")] * 2, comando="triar-processo.md")[1]))
        espera = AN.EsperaIA({"motivo": "sem conta"}, item=NUMERO, tarefa="analise")
        (ok, erro), chamadas, evento = self.rodar([(False, "análise não gravada"), espera])
        self.assertEqual((False, "análise não gravada", 2), (ok, erro, len(chamadas)))
        self.assertEqual("análise não gravada", evento.call_args.kwargs["motivo"])


class RessalvaDaLeitura(unittest.TestCase):
    def test_leitura_incompleta_avisa_mas_nao_impede(self):
        from jasei.redacao import ressalva_da_leitura as ressalva
        a = {"pedido": "P", "profundidade": "minuciosa", "confianca": "média: linhas não foram lidas uma a uma"}
        self.assertIn("linhas não foram lidas", ressalva(a))
        self.assertEqual("", ressalva({**a, "confianca": "alta"}))
        self.assertIn("Croqui 1", ressalva({**a, "cobertura": {"nao_lidos": [{"documento": "Croqui 1", "motivo": "x"}]}}))
        self.assertIn("mais novo", ressalva({**a, "_anterior": True}))
        self.assertIn("não terminou", ressalva({**a, "profundidade": "minuciosa parcial"}))
        self.assertIsNone(ressalva({**a, "profundidade": "triagem"}))


class FluxoMaisSimples(unittest.TestCase):
    """23/12/2026 (dono): livre até criar o rascunho no SEI; o cuidado é com assinatura e envio."""

    def test_quem_trabalha_cria_no_sei_mas_nao_envia(self):
        from jasei import usuarios as US
        with patch.object(US, "sem_caixa", return_value=False), patch.object(US, "ferramenta_bloqueada", return_value=False):
            for botao in ("ms:x", "mv:x", "mk:x", "mds:x", "rs:1"):
                self.assertTrue(US.permitido("servidor", botao=botao), botao)
                self.assertFalse(US.permitido("observador", botao=botao), botao)
            for botao in ("pe:1", "pd:1", "pk:1", "ask:destino:1", "go:chrome", "oj:1"):
                self.assertFalse(US.permitido("servidor", botao=botao), botao)

    def test_so_a_aprofundada_e_a_caixa_inteira_pedem_aprovacao(self):
        from jasei import usuarios as US
        with patch.object(N.ATUAL, "aprovado", False, create=True):
            for acao in ("anl", "da", "rv", "mdc", "ar"):
                self.assertFalse(US.precisa_aprovacao("servidor", acao=acao), acao)
            self.assertTrue(US.precisa_aprovacao("servidor", acao="am"))
            self.assertFalse(US.precisa_aprovacao("servidor", comando="/analisar", texto=f"/analisar {NUMERO}"))
            self.assertTrue(US.precisa_aprovacao("servidor", comando="/analisar", texto="/analisar novidades"))

    def test_aprovar_escrito_nao_vira_reescrita(self):
        from jasei import menu as MN, redacao as RD
        for texto, cria in (("Aprovar", True), ("pode criar no SEI!", True), ("ok", True),
                            ("aprovar só o item 2", False), ("mais curto", False)):
            with self.subTest(texto), patch.object(RD, "ler_minuta", return_value={"id": "1_0_a"}), \
                    patch.object(RD, "gravar_minuta"), patch.object(RD, "processar_minuta") as ia, \
                    patch.object(RD, "perguntar_nivel_acesso") as criar, \
                    patch.dict(N.ESPERAS, {1: {"acao": "ajuste_minuta", "extra": "1_0_a", "ate": 9e12}}, clear=True), \
                    patch.object(N, "chat_atual", return_value=1), \
                    patch.object(MN.US, "pode_ver_processo", return_value=True):
                MN.responder_pergunta(texto)
                self.assertEqual((cria, not cria), (criar.called, ia.called))

    def test_nivel_escolhido_ja_cria_mesmo_com_marca(self):
        from jasei import minutas as MI, redacao as RD
        m = {"id": "1_0_a", "numero": NUMERO, "tipo": "Despacho", "tipo_sei": "Despacho", "status": "rascunho",
             "texto": "Valor [CONFERIR] a definir."}
        with patch.object(RD, "ler_minuta", return_value=m), patch.object(RD, "gravar_minuta"), \
                patch.object(N, "editar"), patch.object(N, "chat_atual", return_value=7), \
                patch.object(RD, "preparar_no_sei") as preparar:
            RD.tratar_botao_conferir("mv", f"1_0_a:{MI.referencia(m)}:P", 5)
        self.assertEqual(("criar", "1", "1_0_a"), preparar.call_args.args[:3])
        MI.conferir(m, NUMERO, preparar.call_args.args[3], 7)          # a confirmação vale para esta versão e esta pessoa
        self.assertEqual("Público", m["nivel_acesso"])

    def test_assinatura_recusa_trecho_a_conferir(self):
        import sei_preparar as P
        quadro = Mock(url="https://sei/?id_documento=9")
        for texto, passa in (("Texto final.", True), ("Valor [CONFERIR] aqui.", False)):
            with self.subTest(texto), patch.object(P.sei_caixa, "achar_frame", return_value=quadro), \
                    patch.object(P.sei_caixa, "avaliar", AsyncMock(return_value=texto)):
                if passa:
                    self.assertEqual(texto, asyncio.run(P.texto_para_assinatura(None, {"id": "9"})))
                else:
                    with self.assertRaisesRegex(P.Parou, "CONFERIR"):
                        asyncio.run(P.texto_para_assinatura(None, {"id": "9"}))


class VersaoDaColeta(unittest.TestCase):
    def test_hardlink_nao_e_mudanca_mas_arquivo_novo_e(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp) / "p"
            (pasta / "documentos").mkdir(parents=True)
            arq = pasta / "resumo.txt"
            arq.write_text("a")
            antes = AN._versao_da_coleta(pasta)
            (Path(tmp) / "copia").hardlink_to(arq)
            (Path(tmp) / "copia").unlink()
            self.assertEqual(antes, AN._versao_da_coleta(pasta))
            N._gravar_texto_atomico(arq, "b")
            self.assertNotEqual(antes, AN._versao_da_coleta(pasta))


class ProcessoNaoAberto(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        (self.pasta / "dados.json").write_text(json.dumps({"numero": NUMERO, "nao_visualizado": True}))

    def test_rotina_pula_e_pedido_manual_abre(self):
        with patch.object(AN, "analisar_processo_agora") as analisar, \
                patch.object(RT, "priorizar_item_ia", side_effect=lambda itens, *a: itens):
            AN._executar_lote("completa", "", [(NUMERO, self.pasta)], None, lambda: True, na_rotina=True)
        analisar.assert_not_called()
        with patch.object(N, "ANALISE_ATIVA", True), patch.object(AN, "pasta_do_processo", return_value=self.pasta), \
                patch.object(CM, "cmd_varrer", Mock(__wrapped__=Mock())) as varrer:
            AN.cmd_analisar.__wrapped__(f"/analisar {NUMERO}")
        varrer.__wrapped__.assert_called_once_with(f"/varrer {NUMERO} visualizar")
        (self.pasta / "dados.json").write_text(json.dumps({"nao_visualizado": True, "andamentos": [{}]}))
        self.assertFalse(AN.nao_aberto(self.pasta))


if __name__ == "__main__":
    unittest.main()
