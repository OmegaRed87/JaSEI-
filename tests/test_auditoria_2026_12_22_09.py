"""Regressões do lote 09, com navegador e Telegram simulados."""
import json
import asyncio
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import sei_caixa as C
import sei_preparar as P
from sei_bot import AN, CM, N, PN, RD, SC, US

DIG = "26180000000011"
NUM = "26.18.000000001-1"
DOC = "1000001"


def campo():
    loc = Mock()
    loc.first = loc
    for nome in ("count", "is_visible", "click", "fill", "type", "select_option", "evaluate"):
        setattr(loc, nome, AsyncMock(return_value=1))
    return loc


class Auditoria09(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(RD, "pasta_minutas", return_value=self.pasta))
        self.enterContext(patch.object(N, "chat_atual", return_value=N.CHAT_ID))
        self.enterContext(patch.dict(N.ESPERAS, clear=True))
        self.enviar = self.enterContext(patch.object(N, "enviar"))
        self.enterContext(patch.object(N, "editar"))
        self.enterContext(patch.object(N, "evento"))

    def minuta(self, **extra):
        return RD.nova_minuta(DIG, "Análise Técnica", "redigir", extra={"numerada": True, **extra})

    def botao(self, prefixo):
        dado = next(b["callback_data"] for linha in self.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
                    for b in linha if b["callback_data"].startswith(prefixo))
        self.assertLessEqual(len(dado.encode()), 64)
        return dado.partition(":")[2]

    def test_01_orientacao_antiga(self):
        N.ESPERAS[N.CHAT_ID] = {"acao": "senha_assinatura"}
        with patch.object(RD, "iniciar_redacao") as iniciar:
            RD.tratar_botao_minuta("mg", DIG, 1)
        iniciar.assert_not_called()
        self.assertEqual(N.ESPERAS[N.CHAT_ID]["acao"], "senha_assinatura")

    def test_02_origem_login(self):
        aba = Mock(url="https://exemplo.invalid/login.php?site=sei.goiania.go.gov.br", bring_to_front=AsyncMock())
        aba.frames = [aba]
        aba.locator.return_value = loc = campo()
        ctx = Mock(pages=[aba], new_page=AsyncMock(return_value=aba))
        aba.goto = AsyncMock()
        with (patch("sei_credencial.ler", return_value=dict(usuario="teste", senha="teste")),
              patch("asyncio.sleep", side_effect=P.Parou), self.assertRaises(P.Parou)):
            asyncio.run(P.entrar(Mock(contexts=[ctx])))
        loc.fill.assert_not_awaited()
        aba.url = P.URL_INICIAL + "/login.php"
        loc.evaluate.return_value = "https://exemplo.invalid"
        with patch("sei_credencial.ler", return_value=dict(usuario="teste", senha="teste")), self.assertRaises(P.Parou):
            asyncio.run(P.entrar(Mock(contexts=[ctx])))
        loc.fill.assert_not_awaited()

    def test_03_revogacao(self):
        def gerar(**kw):
            (kw["diretorio"] / "Demandas por servidor teste.xlsx").touch()
            return 0

        filtros = [SimpleNamespace(visiveis=v) for v in ({DIG}, {DIG}, set())]
        with (patch.object(N, "chat_atual", return_value=33), patch.object(US, "filtro_exportacao", side_effect=filtros),
              patch.object(US, "pode_ver_demandas", side_effect=[True, False, True, True]),
              patch("sei_planilha.main", side_effect=gerar), patch.object(N, "enviar_arquivo") as enviar):
            CM.gerar_e_enviar_demandas()
            CM.gerar_e_enviar_demandas()
        enviar.assert_not_called()

    def test_04_edicao_durante_ia(self):
        m = self.minuta(numero_peca="87/2026")

        def falhar(*args):
            RD.gravar_minuta(dict(m, numero_peca="88/2026"))
            raise ValueError("resposta inválida")

        with (patch.object(RD, "_redigir_avulsa", side_effect=falhar), patch.object(N, "Painel"),
              patch.object(N, "tarefa"), patch.object(N, "em_thread", side_effect=lambda f, **kw: f())):
            RD.processar_minuta.__wrapped__(m["id"], "Revisão")
        self.assertEqual(RD.ler_minuta(m["id"])["numero_peca"], "88/2026")

    def test_05_correcao_ilegivel(self):
        arq = self.pasta / "correcao.json"
        arq.write_text("[")
        r = {"itens": [{"status": "descartada", "texto": "Planta"}]}
        with (patch.multiple(RD, ler_revisao=Mock(return_value=r), _revisao_valida=Mock(return_value=True),
                             gravar_revisao=Mock(), oferecer_peca=Mock()),
              patch.object(AN, "pasta_do_processo", return_value=self.pasta)):
            RD.fechar_revisao(DIG)
        self.assertEqual(arq.read_text(), "[")
        N.evento.assert_called()

    def test_06_editor_alterado(self):
        editor = Mock(url="editor_montar", title=AsyncMock(return_value=DOC), evaluate=AsyncMock(return_value=True),
                      goto=AsyncMock(side_effect=P.Parou))
        tela = Mock()
        tela.context.pages = [editor]
        tela.main_frame = SimpleNamespace(child_frames=[], evaluate=AsyncMock(return_value="link"))
        docs = [{"id": "55", "texto": f"Despacho ({DOC})"}]
        with (patch.multiple(P, voltar_controle=AsyncMock(), abrir_processo=AsyncMock(), abrir_documento=AsyncMock(),
                             assinantes_no_documento=AsyncMock(return_value=[]), achar_em_quadros=AsyncMock()),
              patch.object(C, "listar_documentos", AsyncMock(return_value=("1", docs))), self.assertRaises(P.Parou)):
            asyncio.run(P.editar_documento(tela, {}, NUM, DOC))
        editor.goto.assert_not_awaited()

    def test_07_nome_antigo(self):
        m = self.minuta(status="no_sei", numero_sei=DOC)
        RD.gravar_numero_peca(m["id"], "87/2026", "minuta")
        antigo = self.botao("pnm:")
        RD.gravar_numero_peca(m["id"], "88/2026", "minuta")
        atual = self.botao("pnm:")
        with patch.object(N, "rodar_em_segundo_plano") as rodar:
            PN.tratar_botao_novo("pnm", antigo, 1)
            PN.tratar_botao_novo("pnm", m["id"], 1)
            rodar.assert_not_called()
            PN.tratar_botao_novo("pnm", atual, 1)
            self.assertEqual(rodar.call_args.args[1][-1], "Técnica 88/2026")

    def test_08_sem_copia_simples(self):
        pdf = self.pasta / "teste.pdf"
        pdf.touch()
        serie, conf, outro = campo(), campo(), campo()
        serie.evaluate.return_value = ["Projeto"]
        conf.evaluate.return_value = ["Original", "Cópia autenticada"]
        mapa = {"#selSerie": serie, "#selTipoConferencia": conf}
        tela = Mock(frames=[SimpleNamespace(locator=lambda s: mapa.get(s, outro))])
        doc = dict(caminho=str(pdf), tipo_sei="Projeto", formato="digitalizado")
        with (patch.object(P, "_arvore_externos"), patch("asyncio.sleep"),
              patch.object(P, "nivel_do_externo", side_effect=P.Parou("avançou")),
              self.assertRaisesRegex(P.Parou, "Cópia Simples")):
            asyncio.run(P.incluir_externo(tela, {}, NUM, doc, ["Projeto"]))
        conf.select_option.assert_not_awaited()

    def test_09_marca_substituida(self):
        m = self.minuta(texto="Item [CONFERIR: licença].")
        RD.mostrar_conferencia(m["id"])
        antigo = self.botao("mcx:")
        m["texto"] = "Item [CONFERIR: responsável]."
        RD.gravar_minuta(m)
        RD.tratar_botao_conferir("mcx", antigo, 1)
        espera = N.ESPERAS[N.CHAT_ID]["extra"]
        RD.aplicar_conferencia(*espera.split(":"), "trocar", "licença")
        RD.tratar_botao_conferir("mcf", m["id"] + ":1", 1)
        self.assertEqual(RD.ler_minuta(m["id"])["texto"], m["texto"])

    def test_10_status_travado(self):
        with (patch.dict(N.KILL, ativo=True), patch.dict(SC.SESSAO, ts=0),
              patch.object(SC, "chrome_na_porta", return_value=False), patch.object(CM, "processos_do_robo", return_value=[]),
              patch.object(CM.Q, "linhas_tetos_por_conta", return_value=[]), patch.object(N, "verificar_sessao") as ping):
            CM.cmd_status()
        ping.assert_not_called()

    def test_11_filtro_expirado(self):
        with (patch.dict(CM.FILTROS_LONGOS, clear=True), patch.object(N, "modulo_resumo") as resumo):
            resumo.return_value.caixa_pagina.return_value = dict(texto="resultado", pagina=1, paginas=1)
            chave = CM.codificar_filtro("á" * 40)
            for i in range(150):
                CM.codificar_filtro("á" * 40 + str(i))
            self.assertLessEqual(len(CM.FILTROS_LONGOS), 128)
            CM.FILTROS_LONGOS.clear()
            CM.cmd_caixa("/caixa " + chave, msg_id=1)
            resumo.return_value.caixa_pagina.assert_not_called()
            self.assertIn("expirou", N.editar.call_args.args[1])

    def test_p4_prazo_apos_salvar(self):
        salvar = campo()
        editor = Mock(frames=[Mock()], evaluate=AsyncMock(side_effect=asyncio.TimeoutError))
        editor.frames[0].locator.return_value = salvar
        with patch("asyncio.sleep"), patch.object(C, "avaliar", wraps=C.avaliar) as avaliar:
            ok, motivo = asyncio.run(P.salvar_editor(editor))
        self.assertFalse(ok)
        self.assertIn("incerto", motivo)
        avaliar.assert_awaited_once()
        self.assertEqual(salvar.click.await_count, 2)

    def test_p7_destino_ambiguo(self):
        loc = campo()
        loc.count.return_value = 2
        loc.inner_text = AsyncMock(return_value="GERCON")
        loc.nth = Mock(return_value=loc)
        tela = Mock(frames=[Mock()])
        tela.frames[0].locator.return_value = loc
        with (patch.multiple(P, voltar_controle=AsyncMock(), abrir_processo=AsyncMock(),
                             achar_em_quadros=AsyncMock(return_value=campo())), patch("asyncio.sleep"),
              self.assertRaises(P.Parou)):
            asyncio.run(P.preparar_envio(tela, {}, NUM, "GERCON"))
        loc.click.assert_not_awaited()
        loc.count.return_value = 1
        pw = Mock()
        pw.chromium.connect_over_cdp = AsyncMock()
        with (patch.multiple(P, travar=Mock(return_value=True), RESULTADO=self.pasta / "r.json",
                             async_playwright=Mock(return_value=nullcontext(pw)), pagina_sei=AsyncMock(return_value=tela),
                             voltar_controle=AsyncMock(), abrir_processo=AsyncMock(), achar_em_quadros=AsyncMock(return_value=campo())),
              patch("asyncio.sleep"), patch.object(C, "entrar_na_unidade", return_value=0),
              patch.object(C, "voltar_para_padrao") as voltar):
            self.assertEqual(asyncio.run(P.principal(["enviar", NUM, "GERCON"])), 0)
            voltar.assert_not_awaited()
            loc.click.assert_awaited_once()

    def test_p9_nao_receber(self):
        tela = Mock()
        tela.locator.return_value = campo()
        tela.locator.return_value.press = AsyncMock(side_effect=AssertionError("abriu"))
        with patch.object(P, "voltar_controle"), patch.object(C, "nao_visualizado_na_caixa", return_value=True):
            r = asyncio.run(P.localizar_no_sei(tela, {}, NUM))
        self.assertFalse(r["ok"])
        self.assertIn("Abrir e analisar", r["mensagem"])
        tela.locator.return_value.fill.assert_not_awaited()

    def test_p13_trava_ilegivel(self):
        arq = self.pasta / "_kill.json"
        arq.write_text("{")
        with patch.dict(N.KILL, ativo=False), patch.object(CM, "ARQ_KILL", arq):
            CM.carregar_kill()
            self.assertTrue(N.KILL["ativo"])
            with patch.object(N, "_gravar_json_atomico", side_effect=OSError("disco")):
                CM.liberar_kill()
            self.assertTrue(N.KILL["ativo"])     # sem gravar, não libera
            self.assertEqual(self.enviar.call_args.kwargs["chat"], N.CHAT_ID)
            CM.liberar_kill()                    # arquivo ilegível não prende o administrador
            self.assertFalse(N.KILL["ativo"])
            self.assertFalse(json.loads(arq.read_text())["ativo"])
