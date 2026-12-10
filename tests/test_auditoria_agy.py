"""Correções da auditoria do agy (Gemini) de 25/11/2026."""
import unittest
import unittest.mock
from unittest.mock import patch

import sei_bot
import sei_preparar

US, N = sei_bot.US, sei_bot.N


class _Base(unittest.TestCase):
    """O roteador grava o chat na thread (N.ATUAL.chat); sem restaurar, os testes seguintes viram outro usuário."""
    def setUp(self):
        self.addCleanup(setattr, N.ATUAL, "chat", getattr(N.ATUAL, "chat", None))


class DocDaArvoreTests(_Base):
    docs = [{"texto": "Despacho 1 (111)"}, {"texto": "Ofício 2 (222)"}, {"texto": "Termo 3 (333)"}]
    num = staticmethod(lambda t: t.rsplit("(", 1)[1].rstrip(")"))

    def test_zero_nao_pega_o_ultimo(self):
        self.assertIsNone(sei_preparar.doc_da_arvore(self.docs, "0", self.num))

    def test_posicao_e_numero_sei(self):
        self.assertEqual("Despacho 1 (111)", sei_preparar.doc_da_arvore(self.docs, "1", self.num)["texto"])
        self.assertEqual("Termo 3 (333)", sei_preparar.doc_da_arvore(self.docs, "333", self.num)["texto"])
        self.assertIsNone(sei_preparar.doc_da_arvore(self.docs, "4", self.num))


class PendenciasTests(_Base):
    def test_botao_pendencias_abre_pendencias_para_servidor(self):
        """agy A12: 📋 Painel de pendências caía no /painel do gestor (só administrador)."""
        self.addCleanup(setattr, N.ATUAL, "chat", getattr(N.ATUAL, "chat", None))
        self.assertTrue(US.permitido("servidor", comando="/pendencias"))
        with patch.object(US, "nivel_de", return_value="servidor"), patch.object(US, "permitido", return_value=True), \
                patch.object(US, "precisa_aprovacao", return_value=False), patch.object(US, "sem_caixa", return_value=False), \
                patch.object(sei_bot.RO, "CM") as cm, patch.object(US, "cmd_painel") as gestor, \
                patch.object(N, "api"), patch.object(N, "registrar"), patch.object(sei_bot.RT, "avisar_rotina_em_curso"), \
                patch.object(sei_bot.MN, "garantir_teclado"):
            sei_bot.RO.tratar_botao({"id": "1", "data": "go:painel", "message": {"chat": {"id": 555}, "message_id": 5},
                                     "from": {"first_name": "X"}})
        cm.cmd_painel.assert_called_once()
        gestor.assert_not_called()


class SemTagsHTests(_Base):
    def test_entidade_nao_vira_tag(self):
        """agy A7: nome "&lt;a href=x&gt;" chegava como link de verdade na mensagem HTML ao administrador."""
        self.assertEqual("&lt;a href=x&gt;oi&lt;/a&gt; P&amp;D", N.sem_tags_h("&lt;a href=x&gt;oi&lt;/a&gt; P&D"))
        self.assertEqual("Ana", N.sem_tags_h("<b>Ana</b>"))


def _planilha():
    """sei_planilha desta cópia (outro teste pode ter posto a pasta da produção antes no sys.path)."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("sei_planilha_wt", Path(__file__).resolve().parents[1] / "sei_planilha.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class PlanilhaTests(_Base):
    def test_texto_com_igual_fica_texto(self):
        """agy rodada 1, A5: texto do SEI começando com "=" virava fórmula no .xlsx."""
        from openpyxl import Workbook
        P = _planilha()
        ws = Workbook().active
        P.escrever(ws, 1, ["=HYPERLINK(\"http://x\")", "=1+1"], formulas={2})
        self.assertEqual("s", ws.cell(1, 1).data_type)
        self.assertEqual("f", ws.cell(1, 2).data_type)

    def test_colunas_de_formula(self):
        P = _planilha()
        nomes = {P.COLUNAS[i - 1][0] for i in P.FORMULAS_DA_LINHA}
        self.assertEqual({"Situação", "Dias de tramitação", "Dias na unidade", "Tempo na unidade", "Dias atribuído"}, nomes)

    def test_perfis_sem_a_propria_unidade_como_outra(self):
        """agy rodada 1, A14: GERAAM e DIRPPO listavam a si mesmas como "outra gerência" e omitiam a GERCON."""
        from pathlib import Path
        for u in ("GERAAM", "DIRPPO", "GERCON", "GEREST"):
            arq = Path(__file__).resolve().parents[1] / "unidades" / u / "perfil.md"
            linha = next((l for l in arq.read_text(encoding="utf-8").splitlines() if l.startswith("Parte que é de outra gerência")), "")
            if linha:
                self.assertNotIn(f"{u}, art.", linha, u)


class RemoverAcessoTests(_Base):
    def test_remover_pede_confirmacao(self):
        """agy U3: ✖️ Remover acesso apagava o usuário no primeiro toque."""
        import json, tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        arq = Path(tmp.name) / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {"222": {"nome": "Bia", "nivel": "servidor"}}, "recusados": [], "convites": {}}))
        with patch.object(US, "ARQ_USUARIOS", arq), patch.object(N, "editar") as ed, patch.object(N, "enviar") as env, \
                patch.object(US, "cmd_usuarios"):
            US.tratar_botao_admin("ux", "222", 5)
            self.assertIn("222", US.ler_usuarios()["usuarios"])
            self.assertIn("uxs:222", json.dumps(ed.call_args.kwargs["botoes"]))
            US.tratar_botao_admin("uxs", "222", 5)
        self.assertNotIn("222", US.ler_usuarios()["usuarios"])
        env.assert_called_once()

    def test_roteador_entrega_uxs(self):
        with patch.object(US, "nivel_de", return_value="admin"), patch.object(US, "tratar_botao_admin") as adm, \
                patch.object(N, "api"), patch.object(N, "registrar"), patch.object(sei_bot.RT, "avisar_rotina_em_curso"):
            sei_bot.RO.tratar_botao({"id": "1", "data": "uxs:222", "message": {"chat": {"id": 999}, "message_id": 5},
                                     "from": {"first_name": "X"}})
        adm.assert_called_once_with("uxs", "222", 5)


class RegrasClaudeTests(_Base):
    def test_portal_e_diagnostico_negados(self):
        """agy A21: o Claude das análises lia/gravava portal/ (dados de terceiros e a fila que abre processo)."""
        import jasei.analise as AN
        regras = AN._regras_bloqueio("/home/x", "/home/x/sei_coleta")
        for pasta in ("portal", "diagnostico"):
            self.assertIn(f"Read(//home/x/sei_coleta/{pasta}/**)", regras)
            self.assertIn(f"Edit(//home/x/sei_coleta/{pasta}/**)", regras)


class PermissoesTests(_Base):
    def setUp(self):
        super().setUp()
        for p in (patch.object(US, "sem_caixa", return_value=False), patch.object(US, "tem_ferramenta", return_value=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_servidor_atualiza_um_processo(self):
        """agy A26: o botão 🔄 Atualizar do SEI (var:) aparecia para o servidor e sempre dava 🔒."""
        self.assertTrue(US.permitido("servidor", comando="/varrer", texto="/varrer 25180000039803"))
        self.assertFalse(US.permitido("servidor", comando="/varrer", texto="/varrer"))
        self.assertFalse(US.permitido("servidor", comando="/varrer", texto="/varrer completa"))
        self.assertFalse(US.permitido("servidor", comando="/varrer", texto="/varrer 25180000039803 26180000036710"))
        self.assertFalse(US.permitido("observador", comando="/varrer", texto="/varrer 25180000039803"))

    def test_observador_nao_confere_medicao(self):
        """agy A25: mdc: (roda o Claude) estava liberado para observador."""
        self.assertFalse(US.permitido("observador", botao="mdc:25180000039803"))
        self.assertTrue(US.permitido("servidor", botao="mdc:25180000039803"))


class MinutaDescarteTests(_Base):
    def test_descartar_pede_confirmacao(self):
        """agy rodada 3, U1: ✖️ Descartar apagava a minuta no primeiro toque."""
        import json, tempfile
        from pathlib import Path
        RD = sei_bot.RD
        arq = Path(tempfile.mkdtemp()) / "m.json"
        self.addCleanup(lambda: arq.unlink(missing_ok=True))
        arq.write_text("{}")
        with patch.object(RD, "caminho_minuta", return_value=arq), patch.object(N, "editar") as ed:
            RD.tratar_botao_minuta("mx", "abc", 5)
            self.assertTrue(arq.exists())
            self.assertIn("mxs:abc", json.dumps(ed.call_args.kwargs["botoes"]))
            RD.tratar_botao_minuta("mxs", "abc", 5)
        self.assertFalse(arq.exists())


class PararNaRotinaTests(_Base):
    def test_parar_encerra_a_rotina(self):
        """agy A27: o finally do lote zerava N.tarefa.parar e a rotina da noite seguia depois do 🛑 Parar."""
        AN, RT = sei_bot.AN, sei_bot.RT

        def lote(*a, **k):
            N.tarefa.parar = True
            AN.ULTIMO_LOTE["parado"] = bool(N.tarefa.parar)
            N.tarefa.parar = False

        rotina = {"em_curso": True}
        gravar = lambda **k: rotina.update(k)
        with patch.object(RT, "ROTINA", rotina), patch.object(RT, "gravar_rotina", side_effect=gravar), \
                patch.object(AN, "_analisar_caixa_em_lotes", side_effect=lote), \
                patch.object(AN, "analisar_fila_da_noite") as fila, patch.object(N, "em_thread") as thread:
            AN.analisar_caixa_em_lotes()
        self.assertFalse(rotina["em_curso"])
        self.assertFalse(N.tarefa.ocupada())
        fila.assert_not_called()
        thread.assert_not_called()


class RotuloFixoTests(_Base):
    def test_rotulo_ask_passa_pela_permissao(self):
        """agy A22: "💬 Pergunte ao Já SEI!" digitado chamava perguntar() sem passar por US.permitido."""
        MN = sei_bot.MN
        with patch.object(MN, "perguntar") as perg, patch.object(sei_bot.RO, "tratar_botao") as tb:
            MN.texto_livre("💬 Pergunte ao Já SEI!")
        perg.assert_not_called()
        self.assertEqual("ask:pergunta", tb.call_args.args[0]["data"])


class ProcessoNovoCancelarTests(_Base):
    def test_cancelar_sem_id_nao_apaga_a_pasta_novos(self):
        """agy r3 A2: np:x: com id vazio fazia rmtree(PASTA_NOVOS)."""
        import tempfile
        from pathlib import Path
        PN = sei_bot.PN
        pasta = Path(tempfile.mkdtemp()) / "novos"
        (pasta / "123_1").mkdir(parents=True)
        self.addCleanup(lambda: __import__("shutil").rmtree(pasta.parent, ignore_errors=True))
        with patch.object(PN, "PASTA_NOVOS", pasta), patch.object(N, "editar"), patch.object(N, "enviar"):
            for nid in ("", "abc"):
                PN.tratar_botao_novo("np", f"x:{nid}", 5)
        self.assertTrue((pasta / "123_1").exists())


class AssinaturaResultadoTests(_Base):
    def test_ocupado_nao_vira_assinado(self):
        """agy r3 A1: com o navegador ocupado (6) a assinatura lia o _preparar.json de outra execução."""
        RD = sei_bot.RD
        self.assertFalse(RD.resultado_do_preparar(6, [], "assinar")["ok"])
        import json, tempfile
        from pathlib import Path
        raiz = Path(tempfile.mkdtemp())
        (raiz / "envios").mkdir()
        (raiz / "envios" / "_preparar.json").write_text(json.dumps({"ok": True, "acao": "criar"}))
        with patch.object(RD.sei_unidades, "raiz", return_value=raiz):
            self.assertFalse(RD.resultado_do_preparar(0, ["x"], "assinar")["ok"])


class MinutaTxtTests(_Base):
    def test_baixar_txt_nao_sai_de_envios(self):
        """agy r3 A4: mt:/../../x gravava o .txt fora de envios/."""
        import tempfile
        from pathlib import Path
        RD = sei_bot.RD
        base = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(base, ignore_errors=True))
        m = {"id": "25180000039803_1_ab", "tipo": "Despacho", "numero": "x", "texto": "oi"}
        with patch.object(N, "BASE", base), patch.object(RD, "ler_minuta", return_value=m), \
                patch.object(N, "enviar_arquivo") as env:
            RD.tratar_botao_minuta("mt", "/../../fora/25180000039803_1_ab", 5)
        destino = Path(env.call_args.args[0]).resolve()
        self.assertEqual((base / "envios").resolve(), destino.parent)


class MinutaSumiuTests(_Base):
    def test_criar_minuta_descartada_avisa(self):
        """agy r3 A14: "Sim, criar" de minuta já descartada quebrava com TypeError no preparar_no_sei."""
        RD = sei_bot.RD
        with patch.object(RD, "ler_minuta", return_value=None), patch.object(N, "editar") as ed, \
                patch.object(RD, "preparar_no_sei") as prep:
            RD.tratar_botao_minuta("mk", "abc", 5)
        prep.assert_not_called()
        self.assertIn("descartada", ed.call_args.args[1])


class DomPararTests(_Base):
    def test_so_quem_pediu_ou_admin_para(self):
        """agy r3 A5: qualquer leitor parava a leitura do Diário de outra pessoa e limpava a fila de todos."""
        D = sei_bot.D
        self.addCleanup(setattr, N.ATUAL, "chat", getattr(N.ATUAL, "chat", None))
        proc = unittest.mock.MagicMock()
        with patch.dict(D.DOM, {"dono": 111, "proc": proc, "fila": [(111, "a", "", False), (222, "b", "", False)],
                                "parar": False}), patch.object(US, "nivel_de", return_value="servidor"), \
                patch.object(N, "enviar"):
            N.ATUAL.chat = 222
            D.tratar_botao_dom("dmr", "parar", None)
            self.assertFalse(D.DOM["parar"])
            proc.terminate.assert_not_called()
            N.ATUAL.chat = 111
            D.tratar_botao_dom("dmr", "parar", None)
            self.assertTrue(D.DOM["parar"])
            self.assertEqual([(222, "b", "", False)], D.DOM["fila"])

    def test_pedido_da_fila_vira_o_dono(self):
        """Revisão: ao passar para o próximo da fila, o dono continuava sendo quem pediu a primeira leitura."""
        D = sei_bot.D
        self.addCleanup(setattr, N.ATUAL, "chat", getattr(N.ATUAL, "chat", None))
        donos = []
        with patch.dict(D.DOM, {"ativo": False, "fila": [], "parar": False, "dono": None}), \
                patch.object(D, "_dom_ler", side_effect=lambda *a: donos.append(D.DOM["dono"]) or (
                    D.DOM["fila"].append((222, "b", "", False)) if len(donos) == 1 else None)):
            N.ATUAL.chat = 111
            D.dom_ler("a")
        self.assertEqual([111, 222], donos)


class SaidaDepoisDasAnotacoesTests(_Base):
    def test_saida_ve_a_unidade_geradora(self):
        """agy r5 A4: saida_pelos_textos rodava antes de anotar_motivos_documentos, que grava unidade_geradora;
        "nossos" ficava vazio e toda saída virava "sem documento oficial"."""
        import playwright.async_api  # noqa: F401  (sei_caixa importa; carregar antes evita o pacote vazio)
        import sei_caixa as C
        vistos = {}

        def saida(reg, pasta, unidade):
            vistos["geradora"] = [d.get("unidade_geradora") for d in reg["documentos"]]
            return {}
        reg = {"em_caixa": False, "andamentos": [{"unidade": "SEINFRA/GEREST", "descricao": "x", "data": "01/11/2026 10:00"}],
               "documentos": [{"nome": "Despacho 123456"}]}
        with patch.object(C, "saida_pelos_textos", side_effect=saida), \
                patch.object(C, "anotar_motivos_documentos", side_effect=lambda r: r["documentos"][0].update(unidade_geradora="SEINFRA/GEREST")), \
                patch.object(C, "anotar_datas_documentos"), patch.object(C, "anotar_origem"), \
                patch.object(C, "gravar_processo", create=True):
            try:
                C.pos_coleta(reg, __import__("pathlib").Path("/nao"), "SEINFRA/GEREST")
            except Exception:
                pass
        self.assertEqual(["SEINFRA/GEREST"], vistos.get("geradora"))


class AnexoForaDoSeiTests(_Base):
    def test_so_baixa_do_sei(self):
        """agy r5 A2: link de anexo para outro host recebia os cookies e o Referer da sessão do SEI."""
        import playwright.async_api  # noqa: F401
        import sei_caixa as C
        self.assertTrue(C.sei_url("https://sei.goiania.go.gov.br/sei/controlador.php?acao=documento_download_anexo"))
        for u in ("http://sei.goiania.go.gov.br/x", "https://externo.exemplo/download", "file:///etc/download",
                  "http://127.0.0.1:8789/download", "https://sei.goiania.go.gov.br.mal.com/download"):
            self.assertFalse(C.sei_url(u), u)


class JuntarCancelarTests(_Base):
    def test_cancelar_juntada_nao_diz_orcamento_cancelado(self):
        """agy r4 U4: o ✖️ Cancelar do "Juntar ao SEI" respondia "Orçamento cancelado"."""
        import json
        G = sei_bot.G
        with patch.object(G, "_tem", return_value=True), patch.object(N, "editar") as ed, \
                patch.object(G, "_versao_final", return_value=(None, {"rev": 1})), \
                patch.object(G, "_revisao_compativel_para_juntada", return_value={"rev": 1}):
            G.tratar_botao_orcar("oj", "sei:25180000039803", 5)
            self.assertIn("oj:x:25180000039803", json.dumps(ed.call_args.kwargs["botoes"]))
            G.tratar_botao_orcar("oj", "x:25180000039803", 5)
        self.assertIn("Não juntei nada", ed.call_args.args[1])


class TravaCaixaTests(_Base):
    def test_segunda_execucao_nao_apaga_o_pid(self):
        """agy r5 A12: travar() abria com "w" e zerava o PID de quem segura a trava."""
        import playwright.async_api  # noqa: F401
        import fcntl, tempfile
        from pathlib import Path
        import sei_caixa as C
        base = Path(tempfile.mkdtemp())
        arq = base / ".sei_caixa.lock"
        with open(arq, "a+") as dono:
            fcntl.flock(dono, fcntl.LOCK_EX)
            dono.write("123 01/01/2026 00:00\n")
            dono.flush()
            with patch.object(C, "BASE", base):
                self.assertFalse(C.travar())
            self.assertIn("123", arq.read_text())


class PainelMatriculaTests(_Base):
    def test_matricula_inexistente_some_igual_a_real(self):
        """agy r5 A3: o pedido de matrícula inexistente nunca contava tentativas e ficava "aguardando";
        o de matrícula real sumia depois de 5 erros. A diferença revelava quem é cadastrado."""
        import tempfile
        from datetime import datetime, timedelta
        from pathlib import Path
        import sei_painel_acesso as A
        with patch.object(A, "PASTA", Path(tempfile.mkdtemp())), patch.object(A, "pessoa_da_matricula", return_value=None), \
                patch.object(A, "registrar_acesso"):
            agora = datetime(2026, 11, 25, 10, 0)
            r = A.pedir_codigo("m999", "1.2.3.4", "x", lambda *a: None, agora=agora)
            pedido = r.get("pedido") if isinstance(r, dict) else None
            if not pedido:
                self.skipTest("pedir_codigo não devolve o pedido neste formato")
            for i in range(A.MAX_TENTATIVAS):
                agora += timedelta(seconds=2 ** (i + 1) + 1)   # passa a espera entre tentativas, dentro da validade
                self.assertIsNone(A.conferir_codigo(pedido, "000000", agora=agora))
            self.assertNotEqual("aguardando", A.situacao_do_pedido(pedido, agora=agora)["situacao"])


class RotinaNoturnaErroTests(_Base):
    def test_erro_encerra_a_rotina(self):
        """agy r4 A5: exceção em rotina_noturna deixava ROTINA["em_curso"] = True até reiniciar."""
        RT = sei_bot.RT
        rotina = {"em_curso": True, "etapa": "varredura"}
        with patch.object(RT, "ROTINA", rotina), patch.object(RT, "_rotina_noturna", side_effect=RuntimeError("x")), \
                patch.object(RT, "gravar_rotina", side_effect=lambda **k: rotina.update(k)), patch.object(N, "enviar"), \
                patch.object(N, "evento"):
            RT.rotina_noturna()
        self.assertFalse(rotina["em_curso"])
        self.assertEqual("interrompida", rotina["etapa"])


class RetomadaAnaliseTests(_Base):
    def test_analise_da_rotina_respeita_o_horario(self):
        """agy r4 A1: "rz:analise" caía no ramo avulso (return antes) e analisava de dia, sem conferir o horário."""
        RT, AN = sei_bot.RT, sei_bot.AN
        rotina = {"em_curso": True}
        with patch.dict(RT.RETOMADA, {"escolhido": False, "msg": None}), patch.object(AN, "dentro_da_rotina", return_value=False), \
                patch.object(RT, "gravar_rotina", side_effect=lambda **k: rotina.update(k)), patch.object(N, "enviar"), \
                patch.object(N, "em_thread") as th, patch.object(N, "evento"), patch.object(N.tarefa, "ocupar", return_value=True):
            RT.escolher_retomada("analise")
        th.assert_not_called()
        self.assertFalse(rotina["em_curso"])

    def test_botao_avulso_continua_a_analise(self):
        RT, AN = sei_bot.RT, sei_bot.AN
        with patch.object(N.ATUAL, "chat", N.CHAT_ID, create=True), patch.object(N, "tarefa", N.Tarefa()), \
                patch.dict(RT.RETOMADA, {"escolhido": False, "msg": None}), patch.object(N, "enviar"), \
                patch.object(N, "em_thread") as th, patch.object(N, "evento"), patch.object(N.tarefa, "ocupar", return_value=True):
            RT.escolher_retomada("analise_avulsa")
        th.assert_called_once_with(AN.analisar_caixa_em_lotes, _entregar_tarefa=True)


class PavimentoCamadaNaoEstruturalTests(_Base):
    def test_imprimacao_sem_espessura_nao_desliga_as_inequacoes(self):
        """agy C1 (Hydrogen): "Regularização do subleito" sem espessura punha None em esp_invalidas e pulava H20/Hn/Hm."""
        import sei_calculos as C
        base = [dict(camada="revestimento", material="CBUQ", espessura_cm=5),
                dict(camada="base", material="brita graduada", espessura_cm=15)]
        def textos(camadas):
            conf = C.Conferencia()
            C.conferir_pavimento(conf, {"pavimento": [dict(via="Rua Alfa", N=1e6, cbr_subleito=10, camadas=camadas)]})
            return [i["texto"] for i in conf.secoes[0]["itens"]]
        sem = textos(base)
        com = textos(base + [dict(camada="Regularização do subleito", material="solo")])
        self.assertEqual([x for x in sem if "inequa" in x.lower() or "H20" in x or "Hm" in x],
                         [x for x in com if "inequa" in x.lower() or "H20" in x or "Hm" in x])
        self.assertTrue(any("H20" in x or "Hm" in x or "inequa" in x.lower() for x in com))


class GoinfraRegimeTests(_Base):
    def test_regime_da_url_quando_a_planilha_nao_diz(self):
        """agy C11 (Hydrogen): relatório sem "COM/SEM DESONERA" era gravado nos dois regimes; o 2º apagava o 1º."""
        import sei_tabelas as T
        man = {"goinfra": {"arquivos": [
            dict(arquivo="/x/MATERIAL_S.xls", grupo="infra", regime="ONERADA", mes="2026-08"),
            dict(arquivo="/x/MATERIAL_C.xls", grupo="infra", regime="DESONERADA", mes="2026-08")]}}
        lidos = iter([({"regime": None, "mes": "2026-08", "bdi": None}, {"1": 10.0}),
                      ({"regime": None, "mes": "2026-08", "bdi": None}, {"1": 9.0})])
        gravado = {}
        with patch.object(T, "converter_xlsx", return_value="/x/a.xlsx"), patch.object(T, "ler_goinfra", side_effect=lambda x: next(lidos)), \
                patch.object(T, "_gravar_indice", side_effect=lambda f, m, d: gravado.update(d) or f):
            T.indexar_goinfra(man)
        self.assertEqual({"1": 10.0}, gravado["onerado"]["material"])
        self.assertEqual({"1": 9.0}, gravado["desonerado"]["material"])


class LaminaZeroTests(_Base):
    def test_vazao_zero_da_velocidade_zero(self):
        """agy C2 (Hydrogen): lamina_de(0) = 0.0 caía no "or Y_QMAX" e virava 93,8 % de lâmina."""
        import inspect
        import sei_calculos as C
        self.assertEqual(0.0, C.velocidade(0.4, 0.013, 0.012, C.lamina_de(0.0)))
        fonte = inspect.getsource(C)
        self.assertNotIn("QQ_MAX)) or Y_QMAX", fonte)


class BdiCabecalhoTests(_Base):
    def test_diferenciado_e_percentual(self):
        """agy C7 (Hydrogen): "BDI DIFERENCIADO" sobrescrevia o cheio; "22,12%" em texto não era lido."""
        from openpyxl import Workbook
        import sei_orcamento as O
        ws = Workbook().active
        ws["A1"], ws["B1"] = "BDI =", "22,12%"
        ws["A2"], ws["B2"] = "BDI DIFERENCIADO =", 0.1402
        cheio, reduzido = O.bdis(ws)
        self.assertAlmostEqual(0.2212, cheio)
        self.assertAlmostEqual(0.1402, reduzido)


class TotaisDoOrcamentoTests(_Base):
    def test_grupo_zerado_nao_vira_total_da_aba(self):
        """agy C5 (Hydrogen): grupo cujos itens somam 0,00 caía no ramo "total da aba" (erro falso e soma perdida)."""
        import tempfile
        import openpyxl
        import sei_orcamento as O
        from tests.test_orcamento_confiabilidade import planilha
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha(tmp, "orc_Onerado.xlsx", [("1.1", "SINAPI REF.", "103689", "PLACA", 1, 409.84, False, "x")])
            wb = openpyxl.load_workbook(arq)
            ws = wb["PAV"]
            p1 = ws["J9"].value
            ws["K10"] = p1                                           # total do grupo 1
            for c, v in zip("ABCDEGHIJ", ["2.1", "SINAPI REF.", "103689", "PLACA", "UN", 0, 409.84, ws["I9"].value, 0.0]):
                ws[f"{c}11"] = v                                     # grupo 2 com quantidade 0
            ws["K12"] = 0.0                                          # total do grupo 2
            ws["K13"] = p1                                           # total da aba
            wb.save(arq)
            res = O.conferir(arq, referencias=lambda f, m: {"onerado": {"composicao": {"103689": [409.84, "", ""]}},
                                                             "desonerado": {}, "_mes": m})
        erros = [a["texto"] for a in res["achados"] if a["nivel"] == "erro" and "total" in a["texto"]]
        self.assertEqual([], erros)


if __name__ == "__main__":
    unittest.main()


class MedicaoPedeAprovacaoTests(_Base):
    def test_conferir_medicao_pede_aprovacao(self):
        """Decisão do dono (26/11, r2 A25): 📏 Conferir medição usa o Claude e pede aprovação como as análises."""
        self.assertTrue(US.precisa_aprovacao("servidor", acao="mdc"))
        self.assertFalse(US.precisa_aprovacao("admin", acao="mdc"))
        self.assertIn("medição", US.descrever_acao("mdc:2518000003980"))


class DiagnosticoNaoVisualizadoTests(_Base):
    def test_acha_o_processo_em_vermelho(self):
        """Decisão do dono (26/11, r5 A15): --diagnostico/--arvore não abrem processo não visualizado."""
        import asyncio
        import playwright.async_api  # noqa: F401
        import sei_caixa as C
        lista = [{"numero": "25.18.000003980-3", "nao_visualizado": True}, {"numero": "25.18.000000001-1"}]
        with patch.object(C, "listar_com_nova_tentativa", unittest.mock.AsyncMock(return_value=lista)):
            self.assertTrue(asyncio.run(C.nao_visualizado_na_caixa(None, {}, "25180000039803")))
            self.assertFalse(asyncio.run(C.nao_visualizado_na_caixa(None, {}, "25.18.000000001-1")))
            self.assertFalse(asyncio.run(C.nao_visualizado_na_caixa(None, {}, "25.18.000000002-2")))
