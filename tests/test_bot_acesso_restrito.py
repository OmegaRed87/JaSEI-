from contextlib import nullcontext
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, MagicMock, patch

import sei_bot
import sei_unidades as U

US, N = sei_bot.US, sei_bot.N


class AcessoRestritoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / "estado").mkdir()
        usuarios = {"usuarios": {
            "111": {"nome": "Ana", "nivel": "servidor"},
            "222": {"nome": "Bia", "nivel": "servidor", "lotacao": "GERCON"},
            "333": {"nome": "Caio", "nivel": "servidor", "lotacao": "GEREST"},
            "444": {"nome": "Dani", "nivel": "diretor", "lotacao": "DIRPPO"},
        }, "recusados": [], "convites": {}}
        arq = self.base / "usuarios.json"
        arq.write_text(json.dumps(usuarios), encoding="utf-8")
        self.patches = [patch.object(U, "BASE", self.base), patch.object(US, "ARQ_USUARIOS", arq),
                        patch.object(N, "CHAT_ID", 999)]
        self.chat_antes, self.nomes_antes = getattr(N.ATUAL, "chat", None), dict(N.NOMES)
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        N.ATUAL.chat = self.chat_antes                 # tratar_botao mexe no chat atual
        N.NOMES.clear()
        N.NOMES.update(self.nomes_antes)
        self.tmp.cleanup()

    def proc(self, restrito, unidades=None, sem_andamentos=False, *, numero="26180000036710",
             unidade=None, em_caixa=None):
        pasta = self.base / "caixa" / "2026-11-25" / numero
        pasta.mkdir(parents=True, exist_ok=True)
        andamentos = pasta / "andamentos.txt"
        andamentos.unlink(missing_ok=True)
        if unidades and not sem_andamentos:
            andamentos.write_text("".join(
                f"14/09/2026 16:48 | {u} | m1 | texto\n" for u in unidades), encoding="utf-8")
        reg = {"numero": numero, "acesso_restrito": "Restrito" if restrito else "", "andamentos": []}
        if unidade:
            reg.update(unidade=unidade, em_caixa=em_caixa)
        (pasta / "dados.json").write_text(json.dumps(reg), encoding="utf-8")
        return nullcontext()

    def test_publico_qualquer_chat(self):
        with self.proc(False):
            self.assertTrue(US.pode_ver_processo(111, "26180000036710"))

    def test_restrito_com_tramitacao_na_caixa(self):
        with self.proc(True, ["SEINFRA/GERCON"]):
            self.assertTrue(US.pode_ver_processo(222, "26180000036710"))

    def test_restrito_so_em_outra_unidade(self):
        with self.proc(True, ["SEINFRA/GAB"]):
            self.assertFalse(US.pode_ver_processo(333, "26180000036710"))

    def test_restrito_na_propria_caixa_sem_historico(self):
        """Teste com os dados reais (20/11/2026): 2 restritos na caixa da GEREST com "[Histórico não lido]" sumiam
        para a própria GEREST. Quem tem a caixa onde o processo está agora vê; saído da caixa, volta a valer o trâmite."""
        for em_caixa, chat, esperado in ((True, 222, True), (True, 333, False), (False, 222, False)):
            with self.proc(True, unidade="SEINFRA/GERCON", em_caixa=em_caixa):
                self.assertEqual(esperado, US.pode_ver_processo(chat, "26180000036710"), (em_caixa, chat))

    def test_restrito_sem_andamentos(self):
        with self.proc(True, ["SEINFRA/GERCON"], sem_andamentos=True):
            self.assertFalse(US.pode_ver_processo(222, "26180000036710"))

    def test_diretor_pelas_gerencias(self):
        with self.proc(True, ["SEINFRA/GEREST"]):
            self.assertTrue(US.pode_ver_processo(444, "26180000036710"))

    def test_admin_sempre(self):
        with self.proc(True, ["SEINFRA/GAB"]):
            self.assertTrue(US.pode_ver_processo(999, "26180000036710"))

    def test_nao_coletado_passa(self):
        mod = MagicMock()
        mod.carregar.return_value = (None, {}, {}, "")
        with patch.object(N, "modulo_resumo", return_value=mod):
            self.assertTrue(US.pode_ver_processo(111, "26180000036710"))

    def test_erro_de_leitura_nega_restrito(self):
        with self.proc(True, ["SEINFRA/GERCON"]), patch.object(Path, "read_text", side_effect=OSError):
            self.assertFalse(US.pode_ver_processo(222, "26180000036710"))

    def test_botao_negado_nao_chama_analise(self):
        cq = {"id": "1", "data": "anl:26180000036710", "message": {"chat": {"id": 333}, "message_id": 5}}
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "api"), patch.object(N, "enviar") as env, \
                patch.object(sei_bot.RO, "AN") as an:
            sei_bot.RO.tratar_botao(cq)
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        an.assert_not_called()

    def test_cartao_negado(self):
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333):
            sei_bot.CM.enviar_cartao("26180000036710")
        env.assert_called_once_with(US.NEGADO_RESTRITO)

    def msg(self, chat, texto):
        return {"chat": {"id": chat, "type": "private"}, "text": texto, "from": {"first_name": "X"}, "message_id": 1}

    def digitado(self, chat, texto, alvo, nome):
        with self.proc(True, ["SEINFRA/GERCON"]), patch.object(N, "enviar") as env, \
                patch.object(sei_bot.RO, alvo) as h, patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.MN, "garantir_teclado"), patch.object(N, "registrar"):
            sei_bot.RO.tratar(self.msg(chat, texto))
        return env, getattr(h, nome)

    def test_comandos_digitados_negados(self):
        n = "26180000036710"
        for texto, alvo, nome in [(f"/docs {n}", "DC", "cmd_docs"), (f"/d_{n}_1", "DC", "cmd_doc"),
                                  (f"/conferencia {n}", "CM", "enviar_relatorio_conferencia"),
                                  ("/docs 26.18.000003671-0", "DC", "cmd_docs")]:
            env, h = self.digitado(333, texto, alvo, nome)
            env.assert_called_once_with(US.NEGADO_RESTRITO)
            h.assert_not_called()

    def test_comandos_digitados_permitidos(self):
        env, h = self.digitado(222, "/docs 26180000036710", "DC", "cmd_docs")
        h.assert_called()
        self.assertNotIn(call(US.NEGADO_RESTRITO), env.call_args_list)   # m9: compara a chamada inteira

    def test_numero_com_espacos_passa_pelo_portao(self):
        """agy A1 (25/11/2026): "/conferencia 2618 0000 0367 10" fugia do portão e chegava ao relatório."""
        env, h = self.digitado(333, "/conferencia 2618 0000 0367 10", "CM", "enviar_relatorio_conferencia")
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        h.assert_not_called()

    def test_botao_com_numero_pontuado_negado(self):
        """agy A1: callback_data com o número formatado (ctr:26.18.000003671-0) também passa pelo portão."""
        cq = {"id": "1", "data": "ctr:26.18.000003671-0", "message": {"chat": {"id": 333}, "message_id": 5},
              "from": {"first_name": "X"}}
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "api"), patch.object(N, "enviar") as env, \
                patch.object(sei_bot.RO, "CM") as cm:
            sei_bot.RO.tratar_botao(cq)
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        cm.assert_not_called()

    def test_assunto_de_restrito_nao_vaza(self):
        """agy A2: com_assunto completava o número de processo restrito com classificação e especificação."""
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "assunto_do_processo", return_value="SEGREDO"):
            self.assertNotIn("SEGREDO", N.com_assunto("veja 26.18.000003671-0", chat=333))
            self.assertIn("SEGREDO", N.com_assunto("veja 26.18.000003671-0", chat=999))   # administrador
        with self.proc(True, ["SEINFRA/GERCON"]), patch.object(N, "assunto_do_processo", return_value="SEGREDO"):
            self.assertIn("SEGREDO", N.com_assunto("veja 26.18.000003671-0", chat=222))   # tramitou na caixa dela

    def test_atalho_com_sublinhado_passa_pelo_portao(self):
        """agy A20: /analisar_26_18_000003671_0 era expandido só depois do portão e da aprovação."""
        env, h = self.digitado(333, "/analisar_26_18_000003671_0", "AN", "cmd_analisar")
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        h.assert_not_called()

    def test_atalho_de_analise_respeita_o_nivel(self):
        """agy A20: observador mandava /analisar_pendentes_20 e a análise rodava sem permissão."""
        with patch.object(US, "nivel_de", return_value="observador"), patch.object(US, "avisar_bloqueio") as bloq, \
                patch.object(sei_bot.RO, "AN") as an, patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.MN, "garantir_teclado"), patch.object(N, "registrar"), patch.object(N, "enviar"):
            sei_bot.RO.tratar(self.msg(111, "/analisar_pendentes_20"))
        bloq.assert_called_once()
        an.cmd_analisar.assert_not_called()

    def test_legenda_de_arquivo_passa_pelo_portao(self):
        """m7: o número na legenda de um arquivo (orçar projeto) também é conferido."""
        self.addCleanup(setattr, sei_bot.N.ATUAL, "chat", getattr(sei_bot.N.ATUAL, "chat", None))   # o roteador grava o chat na thread
        m = {"chat": {"id": 333, "type": "private"}, "caption": "orçar 26.18.000003671-0", "message_id": 1,
             "document": {"file_name": "projeto.pdf"}, "from": {"first_name": "X"}}
        with self.proc(True, ["SEINFRA/GERCON"]), patch.object(N, "enviar") as env, \
                patch.object(sei_bot.G, "projeto_para_orcar") as orcar, patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.MN, "garantir_teclado"), patch.object(N, "registrar"):
            sei_bot.RO.tratar(m)
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        orcar.assert_not_called()

    def test_documento_sei_so_mostra_permitidos(self):
        achados = [{"digitos": "26180000036710", "ordem": 1, "numero": "a", "nome": "n"},
                   {"digitos": "26180000099990", "ordem": 2, "numero": "b", "nome": "n"}]
        mod = MagicMock()
        mod.achar_documento_sei.return_value = achados
        self.proc(False)
        self.proc(True, numero="26180000099990")
        with patch.object(N, "modulo_resumo", return_value=mod), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333), patch.object(sei_bot.SC.DC, "cmd_documento") as cd:
            sei_bot.SC.abrir_documento_sei("11655647")
        cd.assert_called_once_with("26180000036710", 1, None)
        env.assert_not_called()

    def test_carregar_com_erro_nega(self):
        self.proc(True)
        (self.base / "caixa" / "2026-11-25" / "26180000036710" / "dados.json").write_text("{", encoding="utf-8")
        self.assertFalse(US.pode_ver_processo(111, "26180000036710"))


class AcessoRestritoBuscaPerguntaTests(unittest.TestCase):
    """Revisão final C2 (🔎 Procurar no SEI) e I1 (💬 Pergunte ao Já SEI!)."""
    setUp, tearDown, proc = AcessoRestritoTests.setUp, AcessoRestritoTests.tearDown, AcessoRestritoTests.proc

    def test_mostrar_achado_negado_para_tudo(self):
        SC = sei_bot.SC
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333), patch.object(SC.DC, "cmd_documento") as cd, \
                patch.object(SC.DC, "cmd_docs") as cds, patch.object(SC.CM, "enviar_cartao") as ec, \
                patch.object(SC, "perguntar_analise_achado") as pa:
            SC.mostrar_achado("26180000036710", {"numero_sei": "11655647", "nome": "Despacho 1"})
        env.assert_called_once_with(US.NEGADO_RESTRITO)
        for m in (cd, cds, ec, pa):
            m.assert_not_called()

    def test_busca_no_sei_encerra_barra_se_nao_conseguir_vaga(self):
        SC = sei_bot.SC
        painel = MagicMock()
        with (patch.object(N, "tarefa") as tarefa, patch.object(N, "Painel", return_value=painel),
              patch.object(SC, "sessao_para_tarefa", return_value=0), patch.object(N, "em_thread") as iniciar,
              patch.object(N, "msg_ocupado", return_value="⏳ Estou fazendo outra tarefa.")):
            tarefa.ocupada.return_value = False
            tarefa.ocupar.return_value = False
            SC.procurar_no_sei("11655647", documento=True)
        self.assertTrue(painel.atualizar.call_args.kwargs["forcar"])
        painel.concluir.assert_called_once_with("⏳ Estou fazendo outra tarefa.", "⏳")
        iniciar.assert_not_called()

    def test_busca_no_sei_restrito_nao_diz_o_documento(self):
        SC = sei_bot.SC
        painel = MagicMock()
        achou = {"ok": True, "achou": True, "processo": "26.18.000003671-0",
                 "documento": {"numero_sei": "11655647", "nome": "Despacho Secreto"}}
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333), patch.object(N, "tarefa") as t, \
                patch.object(N, "Painel", return_value=painel), patch.object(N, "em_thread", lambda f, *a, _entregar_tarefa=False: f(*a)), \
                patch.object(SC, "sessao_para_tarefa", return_value=0), \
                patch.object(SC.PN, "rodar_preparar", return_value=achou), \
                patch.object(SC, "coletar_processo", return_value=0), patch.object(SC.DC, "cmd_docs") as cds, \
                patch.object(SC.DC, "cmd_documento") as cd:
            t.ocupada.return_value = False
            SC.procurar_no_sei("11655647", documento=True)
        env.assert_not_called()
        cds.assert_not_called()
        cd.assert_not_called()
        self.assertIn("restrito", painel.concluir.call_args[0][0])
        self.assertNotIn("Despacho Secreto", painel.concluir.call_args[0][0])

    def test_busca_no_sei_sem_coleta_nao_mostra_documento_nem_processo_descoberto(self):
        SC = sei_bot.SC
        painel = MagicMock()
        achou = {"ok": True, "achou": True, "processo": "26.18.000003671-0",
                 "documento": {"nome": "Documento sem acesso confirmado"}}
        with (patch.object(N, "chat_atual", return_value=333), patch.object(N, "tarefa") as tarefa,
              patch.object(N, "Painel", return_value=painel), patch.object(N, "em_thread", lambda f, *a, _entregar_tarefa=False: f(*a)),
              patch.object(SC, "sessao_para_tarefa", return_value=0), patch.object(SC.PN, "rodar_preparar", return_value=achou),
              patch.object(SC, "coletar_processo", return_value=1), patch.object(SC, "mostrar_achado") as mostrar):
            tarefa.ocupada.return_value = False
            SC.procurar_no_sei("11655647", documento=True)
        self.assertNotIn(achou["processo"], str(painel.mock_calls))
        self.assertNotIn(achou["documento"]["nome"], str(painel.mock_calls))
        mostrar.assert_not_called()

    def test_cmd_docs_e_documento_negam_sozinhos(self):
        DC = sei_bot.DC
        with self.proc(True, ["SEINFRA/GAB"]), patch.object(N, "enviar") as env, \
                patch.object(N, "chat_atual", return_value=333), patch.object(DC, "sei_docs") as sd:
            DC.cmd_docs("/docs 26180000036710")
            DC.cmd_documento("26180000036710", 1)
        self.assertEqual(env.call_args_list, [((US.NEGADO_RESTRITO,),)] * 2)
        sd.assert_not_called()

    def test_indices_filtrados_tiram_so_os_ocultos(self):
        """Opção A do dono (20/11/2026): quem tem restrito escondido lê índices sem as linhas dele."""
        PG = sei_bot.PG
        caixa = self.base / "caixa"
        (caixa / "2026-11-20").mkdir(parents=True)
        (caixa / "_mapa.tsv").write_text("Processo\tEsp\n26.18.000000001-0\tlivre\n26.18.000000002-0\tsegredo\n",
                                         encoding="utf-8")
        (caixa / "2026-11-20" / "_novidades.txt").write_text("26_18_000000002-0 novo\n26_18_000000001-0 novo\n",
                                                            encoding="utf-8")
        dest = self.base / "indices-filtrados"
        with patch.object(sei_bot.PG.sei_unidades, "raiz", return_value=self.base):
            PG.indices_filtrados({"26_18_000000002-0"}, dest)
        mapa = (dest / "_mapa.tsv").read_text(encoding="utf-8")
        nov = (dest / "2026-11-20" / "_novidades.txt").read_text(encoding="utf-8")
        self.assertIn("Processo", mapa)
        self.assertIn("000000001-0", mapa + nov)
        self.assertNotIn("000000002-0", mapa + nov)


class BuscaPorPalavrasRestritoTests(unittest.TestCase):
    def test_busca_tira_restrito_alheio_e_do_total(self):
        """m8: /buscar por palavras não lista nem conta processo restrito que a pessoa não vê."""
        import sei_busca
        import sei_resumo
        res = [{"numero": n, "pasta": "/nao/existe", "onde": ["texto"], "trecho": ""}
               for n in ("26.18.000000001-0", "26.18.000000002-0")]
        with patch.object(sei_busca, "buscar", return_value={"termos": ["drenagem"], "total": 2, "resultados": res}), \
                patch.object(sei_resumo, "ler_json", return_value={}), \
                patch.object(sei_resumo, "analise_de", return_value=({}, "")), \
                patch.object(sei_resumo, "valores_das_colunas", return_value={"Dias na unidade": ""}):
            msgs = sei_resumo.busca_mensagens("drenagem", pode_ver=lambda n: not n.endswith("2-0"))
        texto = " ".join(msgs)
        self.assertIn("000000001-0", texto)
        self.assertNotIn("000000002-0", texto)
        self.assertIn("<b>1</b> processo ", texto)
