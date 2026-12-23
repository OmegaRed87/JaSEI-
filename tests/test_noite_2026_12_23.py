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
        self.assertEqual(1, len(self.rodar([(False, "coleta alterada")] * 2)[1]))
        self.assertEqual(1, len(self.rodar([(False, "x")] * 2, comando="triar-processo.md")[1]))
        espera = AN.EsperaIA({"motivo": "sem conta"}, item=NUMERO, tarefa="analise")
        (ok, erro), chamadas, evento = self.rodar([(False, "análise não gravada"), espera])
        self.assertEqual((False, "análise não gravada", 2), (ok, erro, len(chamadas)))
        self.assertEqual("análise não gravada", evento.call_args.kwargs["motivo"])


class RessalvaDaLeitura(unittest.TestCase):
    def test_libera_so_o_que_refazer_nao_resolve(self):
        from jasei.redacao import ressalva_da_leitura as ressalva
        cheia = {"documentos_total": 2, "documentos_lidos": 2, "documentos_conferidos": ["a", "b"],
                 "pranchas_total": 0, "pranchas_conferidas": 0, "nao_lidos": []}
        a = {"pedido": "P", "profundidade": "minuciosa", "confianca": "média: linhas não foram lidas uma a uma", "cobertura": cheia}
        self.assertIn("linhas não foram lidas", ressalva(a))
        self.assertEqual("", ressalva({**a, "confianca": "alta"}))
        fotos = {**cheia, "documentos_lidos": 1, "nao_lidos": [{"documento": "Croqui 1", "motivo": "indisponível: sem imagem"}]}
        self.assertIn("Croqui 1", ressalva({**a, "cobertura": fotos}))
        for campos in ({"cobertura": {**fotos, "nao_lidos": [{"documento": "b", "motivo": "não deu tempo"}]}},
                       {"cobertura": {**fotos, "documentos_conferidos": ["a"]}}, {"cobertura": {}},
                       {"cobertura": {**cheia, "pranchas_total": 3}},
                       {"profundidade": "minuciosa parcial"}, {"profundidade": "triagem"}, {"_anterior": True}):
            with self.subTest(campos=campos):
                self.assertIsNone(ressalva({**a, **campos}))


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
