"""Regressões do lote 04 da auditoria de 22/12/2026."""
import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import openpyxl
import pymupdf
import sei_bot
import sei_caixa
import sei_montagem as M
import sei_orcamento
import sei_portal
import sei_preparar
import sei_resumo as R
import sei_unidades as U
from tests import test_bot_orcar_projeto as obra, test_juntada_relacionar as rel
from jasei import anexos, distribuicao as D, juntada as J, nucleo as N, resolucao, resolucao_bot, usuarios as US
from jasei.unidades import gercon as G, gerest as E

A, B, DIG = obra.NUM, rel.DESTINO, obra.DIG


class Orcamento(obra.Base):
    def test_01_tres_pdfs_aceitos_pelo_executor(self):
        self.obra(pronta_para_juntada=True)
        G.tratar_botao_orcar("oj", f"sei:{DIG}", 1)
        ok = next(b for b in self.botoes() if b.startswith("oj:ok:"))
        pdfs = [self.p / n for n in M.NOMES_PDF.values()]
        for pdf in pdfs:
            pdf.write_bytes(b"%PDF")
        with patch.object(M, "pdfs", return_value=pdfs), patch.object(N, "Painel"), \
                patch.object(G.SC, "sessao_para_tarefa", return_value=0), \
                patch.object(M, "conferir_final", return_value=dict(erros=0, coerentes=True)):
            G.tratar_botao_orcar("oj", ok[3:], 1)
        arq = Path(self.preparar[0][2])
        novo = json.loads(arq.read_text())
        anexos.conferir_envio(novo, U.ativa())

        async def incluir(page, estado, numero, doc, tipos, registrar):
            registrar()
            return dict(ok=True, numero_sei=str(100000 + len(novo.get("anexados", []))))

        with patch.object(sei_preparar, "incluir_externo", incluir):
            r = asyncio.run(sei_preparar.incluir_externos(None, {}, A, novo, arq))
        self.assertEqual(r["incluidos"], 3, r)
        self.assertEqual([d["nivel"] for d in novo["classificacao"]], ["Público"] * 3)

    def test_02_rebaixamento_durante_formulario(self):
        M.gravar_estado_obra(DIG, dict(numero=A, info=dict(escopo="remanescente")))
        with patch.object(N, "chat_atual", return_value=11), patch.object(US, "nivel_de", return_value="observador"), \
                patch.object(US, "sem_caixa", return_value=False), patch.object(M, "gravar_estado_obra") as gravar:
            G.gravar_info_obra(DIG, "escopo: tudo")
            gravar.assert_not_called()

    def test_04_segunda_orientacao_preserva_pacote(self):
        with patch.object(US, "nivel_de", return_value="servidor"), patch.object(US, "sem_caixa", return_value=False), \
                patch.object(G.RD, "processar_minuta") as redigir, patch.object(N, "chat_atual", return_value=11) as chat:
            G.iniciar_pacote(DIG, "obra", "valor 100")
            inicial = G.ler_pacote(DIG)
            chat.return_value = 22
            G.iniciar_pacote(DIG, "emergencial", "valor 200")
            self.assertEqual(G.ler_pacote(DIG), inicial)
            redigir.assert_called_once()
            G.menu_pacote(DIG)
            cancelar = next(b for b in self.botoes() if b.startswith("lx:"))
            self.assertLessEqual(len(cancelar.encode()), 64)
            G.tratar_botao_licitacao("lx", DIG, 1)
            self.assertEqual(G.ler_pacote(DIG), inicial)
            G.tratar_botao_licitacao("lx", cancelar[3:], 1)
            self.assertTrue(G.ler_pacote(DIG)["cancelado_em"])

    def test_09_comparativo_falhou_repete_uma_vez(self):
        pasta = U.raiz() / "envios/orcamentos/20261220_100000"
        pasta.mkdir(parents=True)
        item = dict(aba="PAV", item="1", tabela="SINAPI REF.", codigo="95875", descricao="Teste",
                    un="m", dt=None, quant=10, unit=2.71, fator=1.22, parcial=33.1)
        (pasta / "conferencia.json").write_text(json.dumps(dict(arquivo="orc.xlsx", regime="onerado",
            declarados={"SINAPI": ["2026-08"]}, lista=[item])))

        def ref(f, m):
            return dict(onerado=dict(composicao={"95875": [2.75, "", ""]}), _mes=m)

        with patch.object(sei_orcamento, "referencias_padrao", return_value=(ref, {"SINAPI": "2026-09"})), \
                patch.dict(G.RT.ROTINA, em_curso=True), patch.object(N, "enviar", return_value=0), \
                patch.object(N, "enviar_arquivo", side_effect=[False, True]) as enviar:
            self.assertEqual([G.reavaliar_planilhas() for _ in range(3)], [0, 1, 0])
            self.assertEqual(enviar.call_count, 2)


class Caixa(unittest.TestCase):
    def setUp(self):
        self.p = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(U, "BASE", self.p))
        self.enterContext(U.usar("GERCON"))
        U.estado("resolucao").mkdir(parents=True)
        self.envio = self.enterContext(patch.object(N, "enviar"))

    def test_03_sem_referencia_no_xlsx_e_pdf(self):
        pasta = U.raiz() / "caixa" / DIG
        pasta.mkdir(parents=True)
        (pasta / "dados.json").write_text(json.dumps(dict(numero=A, unidade=U.perfis()["GERCON"]["sei"],
                                                          especificacao="Relacionado a " + B)))
        U.estado(A.replace(".", "_") + ".json").write_text(json.dumps(dict(numero=A, pasta=str(pasta))))
        sei_caixa.gravar_ordem_conferida([dict(numero=A)])
        textos = []

        def receber(arq, legenda):
            if arq.suffix == ".xlsx":
                wb = openpyxl.load_workbook(arq)
                textos.append(wb["Processos"]["C2"].value)
                wb.close()
            else:
                with pymupdf.open(arq) as doc:
                    textos.append(" ".join(p.get_text() for p in doc))

        with patch.object(US, "pode_ver_demandas", return_value=True), patch.object(N, "enviar_arquivo", receber), \
                patch.object(US, "filtro_exportacao", return_value=lambda n: n != B):
            resolucao_bot.gerar(7)
        self.assertEqual(len(textos), 2)
        for texto in textos:
            self.assertIn("Relacionado", texto)
            self.assertNotIn(B, texto)
        with patch.object(US, "pode_ver_demandas", return_value=True), patch.object(N, "enviar_arquivo") as enviar, \
                patch.object(US, "filtro_exportacao", side_effect=[None, None, lambda n: n != B]):
            resolucao_bot.gerar(7)
            enviar.assert_called_once()
            self.assertEqual(enviar.call_args.args[0].suffix, ".xlsx")

    def test_05_aviso_so_depois_de_aceito(self):
        self.enterContext(patch.object(sei_portal, "PASTA", self.p / "portal"))
        pasta = sei_portal.PASTA / "fila/20261220-abcdabcd"
        pasta.mkdir(parents=True)
        sei_portal._gravar(pasta, dict(estado="aguardando_analista", arquivos={"anexo": {}},
                          requerimento=dict(reaprovacao=True, nome="Teste", empreendimento="Teste", processo=A)))
        self.envio.side_effect = [None, 0]
        for esperado in (False, True, True):
            E.portal_relogio(datetime.now())
            self.assertEqual(bool(sei_portal.ler_pedido(pasta).get("avisado")), esperado)

    def test_06_atribuicoes_empatadas(self):
        equipe = {m: dict(usa_sei=True, nome=m) for m in ("m1", "m2")}
        hist = [dict(usuario="m3", unidade="SEINFRA/GEREST", data="20/12/2026 10:15",
                     descricao="Processo atribuído para " + m) for m in ("m2", "m1")]
        p = D.Processo(A, self.p, "", (), "", "", False, True, atribuicoes=D._atribuicoes(dict(andamentos=hist)))
        self.assertEqual(D.destinos(equipe, {}, p, unidade="GEREST"), ["m2"])
        self.assertEqual(D._alvo_do_exemplo(p, "GEREST", {"m3"}), "m2")

    def test_07_duas_conferencias_no_mesmo_segundo(self):
        with patch.object(sei_caixa, "datetime") as relogio:
            relogio.now.side_effect = [datetime(2026, 12, 20, 9, 0, 1, us) for us in (1, 2)]
            sei_caixa.gravar_ordem_conferida([dict(numero=A), dict(numero=B)])
            sei_caixa.gravar_ordem_conferida([dict(numero=B)])
        rodada = resolucao.levantar(U.raiz(), "GERCON", 7)
        self.assertEqual(dict(rodada.resumo())[resolucao.INCERTO], 1)
        self.assertEqual(len(list(U.estado("resolucao").glob("*.json"))), 2)
        arq = sei_caixa.arq_ordem_conferida()
        arq.write_text("{")
        sei_caixa.gravar_ordem_conferida([dict(numero=B)])
        self.assertEqual(json.loads(arq.read_text())["ordem"][0]["numero"], B)   # não fica ilegível para sempre


class Juntada(rel.Base):
    def setUp(self):
        super().setUp()
        self.gravar({**self.juntada, "documentos": ["1030510"]})
        self.enterContext(patch.object(US, "pode_juntar", return_value=True))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(N, "identificacao_processo", return_value="processo"))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.relacionar = self.enterContext(patch.object(J, "_relacionar", return_value=dict(ok=True, tipo_destino="Obra")))
        self.enterContext(patch.object(J, "_minuta_da_juntada", return_value=None))
        self.s = dict(J.proposta(rel.ORIGEM)[0], selecionados=["1030510"])

    def test_08_retomar_apos_falha_da_distribuicao(self):
        arq = R.arquivo_distribuicao(rel.ORIGEM)
        original = N._gravar_json_atomico

        def gravar(p, *args, **kw):
            if p == arq:
                raise OSError("interrupção")
            original(p, *args, **kw)

        with patch.object(G.RD, "nova_minuta", return_value={"id": "m"}), patch.object(G.RD, "iniciar_redacao") as redigir:
            with patch.object(N, "_gravar_json_atomico", side_effect=gravar):
                J.executar(self.s, Mock())
            redigir.assert_not_called()
            J.executar(self.s, Mock())
            self.relacionar.assert_called_once()
            redigir.assert_called_once()
        self.assertEqual(R.ler_json(arq).get("juntada_aplicada", {}).get("valor", {}).get("destino"), B)
        self.assertIn("Relacionado", J.linha_do_cartao(rel.ORIGEM, {}))

    def test_p10_acesso_a_ambos_nas_tres_etapas(self):
        chat = N.chat_atual()
        with patch.object(N, "em_thread") as thread, patch.object(N, "Painel"), patch.object(G.RD, "nova_minuta"):
            for negado in (rel.ORIGEM, B):
                self.acesso.side_effect = lambda c, n: n != negado
                J._abrir(rel.ORIGEM, chat)
                self.assertNotIn("botoes", self.enviar.call_args.kwargs)
                self.acesso.side_effect = None
                J._abrir(rel.ORIGEM, chat)
                botao = self.enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]["callback_data"]
                self.acesso.side_effect = lambda c, n: n != negado
                J.tratar_botao(botao[4:])
                thread.assert_not_called()
                J._executar(self.s, Mock())
                self.relacionar.assert_not_called()
