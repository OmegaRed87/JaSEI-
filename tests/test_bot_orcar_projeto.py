"""📐 Orçar projeto (GERCON) no robô: cartão de início, entrega das três planilhas, aprovação da planilha recebida,
projeto mandado ao robô e 📎 Juntar ao SEI (só PDFs, com confirmação e bloqueado com erro de conferência)."""
import time
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_levantamento as L
import sei_montagem as M
import sei_unidades as U

NUM = "23.18.000001744-2"
DIG = "23180000017442"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.msgs, self.arquivos, self.preparar = [], [], []
        self.ctx = [patch.object(U, "BASE", self.p), U.usar("GERCON"),
                    patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot.N, "editar", side_effect=lambda mid, t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot.N, "enviar_arquivo", side_effect=lambda c, legenda="": self.arquivos.append(Path(c))),
                    patch.object(sei_bot.N, "registrar"),
                    patch.object(sei_bot.N, "em_thread", side_effect=lambda f, *a, _entregar_tarefa=False, **k: f(*a, **k)),
                    patch.object(sei_bot.PN, "rodar_preparar",
                                 side_effect=lambda a, p, de=0, ate=1: (self.preparar.append(a), {"ok": True, "incluidos": 3})[1])]
        for c in self.ctx:
            c.__enter__()

    def tearDown(self):
        for c in reversed(self.ctx):
            c.__exit__(None, None, None)
        self.tmp.cleanup()

    def botoes(self, i=-1):
        bt = (self.msgs[i][1].get("botoes") or {}).get("inline_keyboard") or []
        return [x["callback_data"] for linha in bt for x in linha]

    def obra(self, erros=0, coerentes=True, *, rev=1, escopo=None, o_que_entra=None):
        d = M.pasta_obra(DIG) / f"R{rev}"
        d.mkdir(parents=True)
        plan = {}
        for papel in M.PAPEIS:
            plan[papel] = d / f"{papel}.xlsx"
            plan[papel].write_bytes(b"x")
        res = {"rev": rev, "obra": "AV. JOÃO LEITE", "total_onerado": 13848222.18, "total_desonerado": 13000000.0,
               "divergencias": 3, "sem_medida": 1, "alertas": ["premissa"], "nao_coube": ["PAV"],
               "conferencia": {"onerado": {"erros": erros}, "desonerado": {"erros": 0}}, "coerentes": coerentes,
               "planilhas": {k: str(v) for k, v in plan.items()}}
        (d / "resultado.json").write_text(json.dumps(res), encoding="utf-8")
        lev = L.levantamento([], escopo=escopo, o_que_entra=o_que_entra)
        (d / "levantamento.json").write_text(json.dumps(lev), encoding="utf-8")
        est = M.estado_obra(DIG)
        M.gravar_estado_obra(DIG, {**est, "rev": rev, "obra": res["obra"], "numero": NUM,
                                   "ultima": res["planilhas"]})
        return res

    def ativar_etapas(self, sugestoes=None):
        self.enterContext(patch.object(sei_bot.AN.piloto, "no_piloto", return_value=True))
        self.enterContext(patch.object(sei_bot.AN, "pasta_do_processo", return_value=None))
        self.enterContext(patch.object(sei_bot.G, "_sugestoes_por_etapas", return_value=sugestoes or {}))

    def publicar_montagem(self, _numero, _arqs, _mods, _obra, rev, *, escopo, o_que_entra, **_):
        return self.obra(rev=rev, escopo=escopo, o_que_entra=o_que_entra)


class TestNormasEdificacao(Base):
    def test_origem_recurso_lida_dos_documentos_coletados(self):
        documentos = self.p / "documentos"
        documentos.mkdir()
        dados = {"documentos": [
            {"ordem": 21, "arquivo": "021.txt", "titulo": "Termo de Compromisso"},
            {"ordem": 75, "arquivo": "075.txt", "titulo": "Convênio"},
            {"ordem": 78, "arquivo": "078.txt", "titulo": "Solicitação financeira"},
            {"ordem": 79, "arquivo": "079.txt", "titulo": "Fonte orçamentária"},
        ]}
        for n, texto in (("021", "TC PAC 2 nº 7844/2014 — FNDE"), ("075", "FNDE. TC PAC nº 7844/2014"),
                         ("078", "Fonte 101 — Tesouro Municipal"), ("079", "Fonte 220")):
            (documentos / f"{n}.txt").write_text(texto, encoding="utf-8")
        (self.p / "dados.json").write_text(json.dumps(dados), encoding="utf-8")
        with patch.object(sei_bot.G.AN, "pasta_do_processo", return_value=self.p):
            r = sei_bot.G._recursos_civis(NUM)
        self.assertEqual(r["tipo"], "misto")
        self.assertEqual({str(e["documento"]).zfill(3) for e in r["evidencias"]}, {"021", "075", "078", "079"})
        (documentos / "021.txt").write_text("Termo sem identificação do financiador", encoding="utf-8")
        (documentos / "075.txt").unlink()
        (documentos / "079.txt").unlink()
        with patch.object(sei_bot.G.AN, "pasta_do_processo", return_value=self.p):
            self.assertEqual(sei_bot.G._recursos_civis(NUM)["tipo"], "sem_uniao")
            (documentos / "078.txt").unlink()
            self.assertEqual(sei_bot.G._recursos_civis(NUM)["tipo"], "nao_identificado")

    def test_encargos_sinapi_conferem_competencia_e_uf_do_relatorio(self):
        from sei_normas_edificacao import encargos_relatorio_sinapi
        cabecalho = ("Localidade: GOIANIA - GO | Mês de Referência: 08/2026\n"
                     "Encargos sociais SEM desoneração: Horista: 107,72% Mensalista: 69,28%\n"
                     "Encargos sociais COM desoneração: Horista: 93,22% Mensalista: 57,47%")
        self.assertFalse(encargos_relatorio_sinapi(cabecalho, "2026-07"))
        self.assertFalse(encargos_relatorio_sinapi(cabecalho.replace("- GO", "- SP"), "2026-08"))
        r = encargos_relatorio_sinapi(cabecalho, "2026-08")
        self.assertEqual(r["onerado"], {"horista": 107.72, "mensalista": 69.28})
        self.assertEqual(r["desonerado"], {"horista": 93.22, "mensalista": 57.47})

    def test_edicao_mais_recente_ate_justificativa_em_decisoes(self):
        from sei_normas_edificacao import selecionar_edicoes
        solicitada, ultimas = {"SINAPI": "2026-06"}, {"SINAPI": "2026-08"}
        db, decisoes = selecionar_edicoes(solicitada, ultimas, [])
        self.assertEqual(db, ultimas)
        d, = decisoes
        db, decisoes = selecionar_edicoes(solicitada, ultimas, [
            {"id": d["id"], "decisao": "manter", "justificativa": "Limite do instrumento, cláusula 3"},
        ])
        self.assertEqual(db, solicitada)
        self.assertIn("cláusula 3", decisoes[0]["justificativa"])


class TestOrcarProjeto(Base):
    def test_cartao_inicio_lista_arquivos_e_premissas(self):
        with patch.object(sei_bot.G, "arquivos_do_projeto",
                          return_value=[Path("JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg"), Path("PLANILHA_GAP_REDE 1.xlsx")]), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path(f"{p}_R07.xls") for p in M.PAPEIS}), \
                patch.object(M, "_para_xlsx_modelo", side_effect=lambda a, p: a), \
                patch.object(M, "premissas_do_modelo", return_value=[("DT aterro sanitário (km)", 16.8)]):
            sei_bot.G.menu_orcar(DIG)
        t = self.msgs[-1][0]
        self.assertIn("REDE 1_rev 03.dwg", t)
        self.assertIn("onerado_R07.xls", t)
        self.assertIn("16,8", t)
        self.assertIn(f"op:ok:{DIG}", self.botoes())

    def test_cartao_mostra_orcamento_pronto_deixado_de_fora(self):
        def arqs(d, prontos=False):
            return [Path("2.05_Anexo V_Orcamento_Onerado_R06.xls")] if prontos else [Path("rede.dwg")]
        with patch.object(sei_bot.G, "arquivos_do_projeto", side_effect=arqs), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={}):
            sei_bot.G.menu_orcar(DIG)
        t = self.msgs[-1][0]
        self.assertIn("Orcamento_Onerado_R06.xls", t)
        self.assertIn("orçamento pronto", t.lower())

    def test_botao_sei_some_para_quem_nao_pode(self):
        self.ativar_etapas()
        with patch.object(sei_bot.G, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(sei_bot.G, "numero_do_processo", return_value=NUM), \
                patch.object(M, "montar_orcamento", side_effect=self.publicar_montagem), \
                patch.object(sei_bot.US, "permitido", return_value=False):
            sei_bot.G.orcar_projeto(DIG)
        self.assertEqual(len(self.arquivos), 3)
        self.assertNotIn(f"oj:sei:{DIG}", self.botoes())

    def test_orcar_envia_tres_planilhas_e_botao_sei(self):
        self.ativar_etapas({"itens_sugeridos": [{"descricao": "BL"}]})
        with patch.object(sei_bot.G, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(sei_bot.G, "numero_do_processo", return_value=NUM), \
                patch.object(M, "montar_orcamento", side_effect=self.publicar_montagem):
            sei_bot.G.orcar_projeto(DIG)
        self.assertEqual(sorted(a.name for a in self.arquivos), ["desonerado.xlsx", "memoria.xlsx", "onerado.xlsx"])
        t = self.msgs[-1][0]
        self.assertIn("13.848.222,18", t)
        self.assertIn("3 divergência", t)
        self.assertIn(f"oj:sei:{DIG}", self.botoes())

    def test_juntar_ao_sei_pede_confirmacao(self):
        self.obra()
        sei_bot.G.tratar_botao_orcar("oj", f"sei:{DIG}", 1)
        self.assertEqual(self.preparar, [])
        self.assertIn(f"oj:ok:{DIG}", self.botoes())
        pdfs = [self.p / n for n in M.NOMES_PDF.values()]
        for x in pdfs:
            x.write_bytes(b"%PDF")
        with patch.object(M, "conferir_final", return_value={"erros": 0, "coerentes": True}), \
                patch.object(M, "pdfs", return_value=pdfs), \
                patch.object(sei_bot.N, "verificar_sessao", return_value=0), \
                patch.object(sei_bot.N, "Painel"), patch.object(sei_bot.N.tarefa, "ocupada", return_value=False):
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
        self.assertEqual(self.preparar[0][:2], ["externo", NUM])
        novo = json.loads(Path(self.preparar[0][2]).read_text(encoding="utf-8"))
        self.assertEqual([Path(d["caminho"]).suffix for d in novo["classificacao"]], [".pdf"] * 3)
        self.assertTrue(all(d["formato"] == "nato-digital" for d in novo["classificacao"]))

    def juntar(self):
        pdfs = [self.p / n for n in M.NOMES_PDF.values()]
        for x in pdfs:
            x.write_bytes(b"%PDF")
        with patch.object(M, "conferir_final", return_value={"erros": 0, "coerentes": True}), \
                patch.object(M, "pdfs", return_value=pdfs), \
                patch.object(sei_bot.N, "verificar_sessao", return_value=0), \
                patch.object(sei_bot.N, "Painel"), patch.object(sei_bot.N.tarefa, "ocupada", return_value=False):
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
        return Path(self.preparar[-1][2])

    def test_planilha_corrigida_volta_a_ser_juntada(self):
        res = self.obra()
        sei = self.juntar()
        novo = json.loads(sei.read_text(encoding="utf-8"))
        novo["anexados"] = [d["arquivo"] for d in novo["classificacao"]]     # o SEI recebeu os três
        sei.write_text(json.dumps(novo), encoding="utf-8")
        Path(res["planilhas"]["onerado"]).write_bytes(b"corrigida")
        novo = json.loads(self.juntar().read_text(encoding="utf-8"))
        faltam = [d["arquivo"] for d in novo["classificacao"] if d["arquivo"] not in novo["anexados"]]
        self.assertEqual(len(faltam), 1)
        self.assertIn("Onerado", faltam[0])

    def test_orcar_de_novo_sem_mudanca_reenvia_a_ultima(self):
        self.ativar_etapas()
        self.obra()
        kw = dict(arquivos_do_projeto=[Path(self.p / "a.dwg")], modelos_para_orcar={p: self.p / "m.xls" for p in M.PAPEIS},
                  numero_do_processo=NUM)
        (self.p / "a.dwg").write_bytes(b"AC1027")
        (self.p / "m.xls").write_bytes(b"x")
        ctx = [patch.object(sei_bot.G, k, return_value=v) for k, v in kw.items()]
        for c in ctx:
            c.__enter__()
        try:
            with patch.object(M, "revisar", side_effect=lambda *a, **k: self.obra(
                    rev=M.estado_obra(DIG)["rev"] + 1, escopo=k["escopo"], o_que_entra=k["o_que_entra"])) as rev:
                sei_bot.G.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 1)
                n = len(self.arquivos)
                sei_bot.G.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 1)              # nada mudou: não abre R3
                self.assertEqual(len(self.arquivos), n + 3)      # reenvia as três planilhas da última revisão
                self.assertTrue(any("Reenvio as planilhas da R2" in t for t, _ in self.msgs))
                (self.p / "a.dwg").write_bytes(b"AC1027 rev 04")
                sei_bot.G.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 2)
        finally:
            for c in reversed(ctx):
                c.__exit__(None, None, None)

    def test_juntar_bloqueado_com_erro_de_conferencia(self):
        self.obra()
        with patch.object(M, "conferir_final", return_value={"erros": 2, "coerentes": True}), \
                patch.object(sei_bot.N, "verificar_sessao", return_value=0), \
                patch.object(sei_bot.N, "Painel"), patch.object(sei_bot.N.tarefa, "ocupada", return_value=False):
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
        self.assertEqual(self.preparar, [])
        self.assertTrue(any("bloque" in t.lower() for t, _ in self.msgs))

    def test_juntar_trava_a_tarefa_antes_da_conferencia(self):
        self.obra()
        vista = []
        with patch.object(M, "conferir_final",
                          side_effect=lambda p: (vista.append(sei_bot.N.tarefa.ocupada()), {"erros": 1, "coerentes": True})[1]):
            sei_bot.G.juntar_ao_sei(DIG)
        self.assertEqual(vista, [True])
        self.assertFalse(sei_bot.N.tarefa.ocupada())               # liberada no fim, mesmo bloqueada

    def test_orcar_duas_vezes_ao_mesmo_tempo(self):
        sei_bot.G.ORCANDO.add(DIG)
        try:
            with patch.object(M, "montar_orcamento") as montar, patch.object(M, "revisar") as rev:
                sei_bot.G.orcar_projeto(DIG)
            montar.assert_not_called()
            rev.assert_not_called()
            self.assertIn("já", self.msgs[-1][0].lower())
        finally:
            sei_bot.G.ORCANDO.discard(DIG)

    def test_zip_grande_e_recusado(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../fora.dwg", b"A" * 5000)
            z.writestr("rede.dwg", b"AC1027")
        msg = {"document": {"file_name": "projeto.zip", "file_id": "f1", "file_size": 10}, "caption": f"orçar {NUM}"}
        with patch.object(sei_bot.PN, "baixar_do_telegram", return_value=buf.getvalue()), \
                patch.object(sei_bot.G, "menu_orcar"), patch.object(sei_bot.G, "MAX_MEMBRO_ZIP", 1000):
            sei_bot.G.receber_projeto(msg, DIG)
        pasta = M.pasta_obra(DIG) / "projeto"
        self.assertEqual(sorted(a.name for a in pasta.iterdir()), ["rede.dwg"])
        self.assertTrue(any("fora.dwg" in t for t, _ in self.msgs))

    def test_aprovar_planilha_recebida(self):
        self.obra()
        pasta = U.raiz() / "envios" / "orcamentos" / "20261108_101500"
        pasta.mkdir(parents=True)
        (pasta / "Orcamento_Onerado_JL_editado.xlsx").write_bytes(b"x")
        sei_bot.G.tratar_botao_orcar("op", f"apr:{DIG}:onerado:20261108_101500", 1)
        est = M.estado_obra(DIG)
        self.assertEqual(est["aprovada"]["onerado"]["origem"], "telegram")
        self.assertTrue(Path(est["aprovada"]["onerado"]["arquivo"]).exists())

    def test_planilha_recebida_oferece_aprovacao(self):
        self.obra()
        bt = sei_bot.G.botoes_aprovacao("Orcamento_Desonerado_editado.xlsx", f"versão final {NUM}", "20261108_1")
        dados = [x["callback_data"] for linha in bt["inline_keyboard"] for x in linha]
        self.assertEqual(dados[0], f"op:apr:{DIG}:desonerado:20261108_1")
        self.assertIsNone(sei_bot.G.botoes_aprovacao("x.xlsx", "sem número", "1"))

    def test_projeto_mandado_ao_robo(self):
        msg = {"document": {"file_name": "REDE 1_rev 03.dwg", "file_id": "f1", "file_size": 10},
               "caption": f"orçar {NUM}"}
        self.assertEqual(sei_bot.G.projeto_para_orcar(msg), DIG)
        self.assertIsNone(sei_bot.G.projeto_para_orcar({"document": {"file_name": "a.dwg"}, "caption": "oi"}))
        with patch.object(sei_bot.PN, "baixar_do_telegram", return_value=b"AC1027"), \
                patch.object(sei_bot.G, "menu_orcar"):
            sei_bot.G.receber_projeto(msg, DIG)
        self.assertTrue((M.pasta_obra(DIG) / "projeto" / "REDE 1_rev 03.dwg").exists())


class TestDecisoesOrcamentista(Base):
    """🧑‍💼 Decisões do orçamentista: lista, item, manter/retirar/alterar com justificativa e 🔁 Refazer."""
    def setUp(self):
        super().setUp()
        self.res = self.obra()
        self.dec = [{"id": f"RECUPERAÇÃO:espessura_tipo_{k}", "descricao": f"Espessura do CBUQ, Pav-Rec Tipo {k}",
                     "unidade": "m", "valor": 0.035, "origem": "premissa declarada — espessura da planilha-modelo",
                     "rs": 1000.0 * k, "decisao": "a decidir", "novo_valor": None} for k in range(1, 11)]
        self.res["decididos"] = self.dec
        (M.pasta_obra(DIG) / "R1" / "resultado.json").write_text(json.dumps(self.res), encoding="utf-8")
        self.chat = sei_bot.N.chat_atual()
        sei_bot.N.ESPERAS.pop(self.chat, None)

    def tearDown(self):
        sei_bot.N.ESPERAS.pop(self.chat, None)
        super().tearDown()

    def decisoes(self):
        return M.estado_obra(DIG).get("decisoes") or []

    def test_botao_no_cartao_com_itens_a_decidir_sem_total(self):
        sei_bot.G._enviar_orcamento(NUM, self.res, {}, DIG)
        bt = [x for linha in self.msgs[-1][1]["botoes"]["inline_keyboard"] for x in linha]
        dec = next(x for x in bt if x["callback_data"] == f"od:lst:{DIG}:1")
        self.assertIn("10 itens", dec["text"])
        self.assertIn("10 a decidir", dec["text"])
        self.assertNotIn("R$", dec["text"])                        # a soma contaria duas vezes as mesmas linhas
        self.assertIn("10 a decidir", self.msgs[-1][0])
        self.assertNotIn("mesma obra", self.msgs[-1][0])

    def test_lista_ordenada_e_paginada(self):
        sei_bot.G.tratar_botao_orcar("od", f"lst:{DIG}:1", 1)
        bt = [x for linha in self.msgs[-1][1]["botoes"]["inline_keyboard"] for x in linha]
        itens = [x for x in bt if x["callback_data"].startswith("od:it:")]
        self.assertEqual(len(itens), 8)
        self.assertIn("R$ 10.000,00", itens[0]["text"])            # maior R$ primeiro
        self.assertIn("R$ 3.000,00", itens[-1]["text"])
        self.assertIn(f"od:lst:{DIG}:2", [x["callback_data"] for x in bt])
        sei_bot.G.tratar_botao_orcar("od", f"lst:{DIG}:2", 1)
        self.assertEqual(len([c for c in self.botoes() if c.startswith("od:it:")]), 2)

    def test_callback_cabe_em_64_bytes_com_id_acentuado(self):
        sei_bot.G.tratar_botao_orcar("od", f"it:{DIG}:1:0", 1)
        self.assertIn("Tipo 10", self.msgs[-1][0])
        for c in self.botoes():
            self.assertLessEqual(len(c.encode()), 64, c)
            self.assertNotIn("RECUPERA", c)

    def test_manter_grava_na_hora(self):
        with patch.object(sei_bot.US, "nome_de", return_value="Maria"):
            sei_bot.G.tratar_botao_orcar("od", f"m:{DIG}:1:0", 1)
        d = self.decisoes()
        self.assertEqual([(x["id"], x["decisao"], x["servidor"], x["rev"], x["valor_robo"]) for x in d],
                         [("RECUPERAÇÃO:espessura_tipo_10", "manter", "Maria", 1, 0.035)])
        self.assertIn("mantido", self.msgs[-1][0])

    def test_retirar_sem_justificativa_recusa(self):
        sei_bot.G.tratar_botao_orcar("od", f"r:{DIG}:1:2", 1)
        self.assertEqual(sei_bot.N.ESPERAS[self.chat]["acao"], "orc_decisao")
        self.assertTrue(sei_bot.MN.responder_pergunta("   "))
        self.assertEqual(self.decisoes(), [])
        self.assertIn("falta a justificativa", self.msgs[-1][0])
        self.assertIn(self.chat, sei_bot.N.ESPERAS)                   # pode mandar de novo
        sei_bot.MN.responder_pergunta("o projeto revisado não tem a hachura")
        self.assertEqual([(x["id"], x["decisao"]) for x in self.decisoes()], [("RECUPERAÇÃO:espessura_tipo_8", "retirar")])

    def test_alterar_com_valor_e_justificativa_grava(self):
        sei_bot.G.tratar_botao_orcar("od", f"a:{DIG}:1:0", 1)
        sei_bot.MN.responder_pergunta("0,05")
        self.assertEqual(self.decisoes(), [])
        self.assertIn("justificativa", self.msgs[-1][0])
        sei_bot.MN.responder_pergunta("abc; nota 3")
        self.assertIn("não é um número", self.msgs[-1][0])
        sei_bot.MN.responder_pergunta("0,05; nota 3 da prancha 2")
        d = self.decisoes()[0]
        self.assertEqual((d["decisao"], d["novo_valor"], d["justificativa"]), ("alterar", "0,05", "nota 3 da prancha 2"))

    def test_espera_vencida_nao_grava(self):
        sei_bot.G.tratar_botao_orcar("od", f"r:{DIG}:1:0", 1)
        sei_bot.N.ESPERAS[self.chat]["ate"] = time.time() - 60
        self.assertTrue(sei_bot.MN.responder_pergunta("motivo"))
        self.assertNotIn(self.chat, sei_bot.N.ESPERAS)
        self.assertEqual(self.msgs[-1][0], "⏳ O tempo para responder expirou. Toque de novo no botão para recomeçar.")
        self.assertEqual(self.decisoes(), [])

    def test_lista_de_revisao_anterior_nao_grava(self):
        sei_bot.G.tratar_botao_orcar("od", f"m:{DIG}:0:0", 1)        # botão da R0: a revisão mudou
        self.assertEqual(self.decisoes(), [])
        self.assertIn("revisão anterior", self.msgs[-1][0])

    def test_refazer_chama_a_revisao_com_as_decisoes_e_respeita_a_trava(self):
        sei_bot.G.tratar_botao_orcar("od", f"m:{DIG}:1:0", 1)
        self.ativar_etapas()
        vistas = []

        def revisar(*_, escopo, o_que_entra, **__):
            vistas.append(self.decisoes())
            return self.obra(rev=2, escopo=escopo, o_que_entra=o_que_entra)

        with patch.object(sei_bot.G, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(M, "revisar", side_effect=revisar) as rev:
            sei_bot.G.ORCANDO.add(DIG)
            try:
                sei_bot.G.tratar_botao_orcar("od", f"gen:{DIG}", 1)
            finally:
                sei_bot.G.ORCANDO.discard(DIG)
            rev.assert_not_called()                                 # segundo toque com a revisão em andamento
            sei_bot.G.tratar_botao_orcar("od", f"gen:{DIG}", 1)
        self.assertEqual(rev.call_count, 1)
        self.assertEqual(vistas[0][0]["decisao"], "manter")         # revisar() lê as decisões gravadas

    def test_decisao_durante_revisao_nao_grava(self):
        sei_bot.G.ORCANDO.add(DIG)
        try:
            sei_bot.G.tratar_botao_orcar("od", f"m:{DIG}:1:0", 1)
        finally:
            sei_bot.G.ORCANDO.discard(DIG)
        self.assertEqual(self.decisoes(), [])
        self.assertIn("refazendo", self.msgs[-1][0])

    def test_item_que_mudou_mais_de_2_porcento_volta_a_decidir(self):
        est = M.estado_obra(DIG)
        est["decisoes"] = [{"id": "RECUPERAÇÃO:espessura_tipo_10", "decisao": "retirar", "justificativa": "x",
                            "valor_robo": 0.05, "quando": "2026-11-09", "rev": 1}]
        M.gravar_estado_obra(DIG, est)
        sei_bot.G.tratar_botao_orcar("od", f"lst:{DIG}:1", 1)
        self.assertIn("voltou a decidir", self.msgs[-1][0])
        sei_bot.G.tratar_botao_orcar("od", f"it:{DIG}:1:0", 1)
        self.assertIn("mudou mais de 2 %", self.msgs[-1][0])

    def test_sem_permissao_ve_a_lista_mas_nao_decide(self):
        with patch.object(sei_bot.US, "nivel_de", return_value="observador"):
            self.assertTrue(sei_bot.US.permitido("observador", botao=f"od:lst:{DIG}:1"))
            self.assertTrue(sei_bot.US.permitido("observador", botao=f"od:it:{DIG}:1:0"))
            for c in ("m", "r", "a", "j"):
                self.assertFalse(sei_bot.US.permitido("observador", botao=f"od:{c}:{DIG}:1:0"))
            self.assertFalse(sei_bot.US.permitido("observador", botao=f"od:gen:{DIG}"))
            sei_bot.G.tratar_botao_orcar("od", f"it:{DIG}:1:0", 1)
            self.assertEqual([c for c in self.botoes() if c.startswith(("od:m", "od:r", "od:a"))], [])
            self.assertIn(f"od:lst:{DIG}:1", self.botoes())
            sei_bot.G.tratar_botao_orcar("od", f"lst:{DIG}:1", 1)
            self.assertNotIn(f"od:gen:{DIG}", self.botoes())


class TestEscopo(Base):
    """Task 12: o 📐 Orçar projeto usa demanda.escopo da análise do processo; o formulário vale mais."""
    def orcar(self, analise=None, info=None):
        self.ativar_etapas()
        if info:
            M.gravar_estado_obra(DIG, {"info": info})
        pasta = self.p / "proc"
        pasta.mkdir(exist_ok=True)
        if analise is not None:
            (pasta / "analise.json").write_text(json.dumps(analise), encoding="utf-8")
        with patch.object(sei_bot.G, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(sei_bot.G, "numero_do_processo", return_value=NUM), \
                patch.object(sei_bot.AN, "pasta_do_processo", return_value=pasta), \
                patch.object(M, "montar_orcamento", side_effect=self.publicar_montagem) as montar:
            sei_bot.G.orcar_projeto(DIG)
        return montar.call_args.kwargs, self.msgs[-1][0]

    def test_escopo_da_analise(self):
        dem = {"peca": "orçamento de remanescente", "escopo": "remanescente", "o_que_entra": "o não executado",
               "fonte": "ETP 123 (\"remanescente de obra iniciada\")"}
        kw, t = self.orcar({"demanda": dem})
        self.assertEqual((kw["escopo"], kw["o_que_entra"]), ("remanescente", "o não executado"))
        self.assertTrue(t.startswith("🎯 Escopo: remanescente"), t)
        self.assertIn("ETP 123", t.split("\n")[0])

    def test_formulario_vale_mais(self):
        kw, t = self.orcar({"demanda": {"escopo": "remanescente", "fonte": "x"}}, info={"escopo": "tudo"})
        self.assertEqual(kw["escopo"], "tudo")
        self.assertIn("informado no formulário", t.split("\n")[0])

    def test_sem_escopo_e_premissa(self):
        kw, t = self.orcar()
        self.assertIsNone(kw["escopo"])
        self.assertIn("O processo não diz se é obra nova ou remanescente: considerei obra nova, orçando tudo o "
                      "que o projeto traz", t.split("\n")[0])

    def test_formulario_le_escopo(self):
        self.assertEqual(M.ler_info("escopo: Remanescente")[0], {"escopo": "remanescente"})
        self.assertEqual(M.ler_info("escopo: tudo")[0], {"escopo": "tudo"})
        self.assertTrue(M.ler_info("escopo: metade")[1])


class TestEscopoRobusto(Base):
    """Rodada 1 da task 12: demanda malformada não derruba o 📐; assinatura muda com o escopo; 'não se aplica'."""
    def escopo(self, conteudo):
        pasta = self.p / "proc"
        pasta.mkdir(exist_ok=True)
        (pasta / "analise.json").write_text(conteudo, encoding="utf-8")
        with patch.object(sei_bot.AN, "pasta_do_processo", return_value=pasta), \
                patch.object(sei_bot.G, "numero_do_processo", return_value=NUM):
            return sei_bot.G.escopo_do_orcamento(DIG, {})

    def test_demanda_malformada_vira_premissa(self):
        for c in (json.dumps({"demanda": "remanescente"}), json.dumps({"demanda": {"escopo": "xyz"}}),
                  json.dumps({"demanda": {"escopo": ["tudo"]}}), "{corrompido", json.dumps([1, 2])):
            esc_, _, frase = self.escopo(c)
            self.assertIsNone(esc_, c)
            self.assertIn("(premissa)", frase, c)

    def test_nao_se_aplica_tem_frase_propria(self):
        esc_, _, frase = self.escopo(json.dumps({"demanda": {"escopo": "não se aplica", "fonte": "x"}}))
        self.assertIsNone(esc_)
        self.assertIn("A análise do processo marcou que o escopo não se aplica a este pedido; considerei obra nova, "
                      "orçando tudo o que o projeto traz", frase)

    def test_assinatura_muda_com_o_escopo(self):
        a = self.p / "a.dwg"
        a.write_bytes(b"x")
        base = sei_bot.G._assinatura_orcamento([a], {}, None)
        self.assertNotEqual(base, sei_bot.G._assinatura_orcamento([a], {}, "remanescente"))
        self.assertNotEqual(sei_bot.G._assinatura_orcamento([a], {}, "tudo"),
                            sei_bot.G._assinatura_orcamento([a], {}, "remanescente"))


class TestOrcarRetomadaCivil(Base):
    def processo_civil(self, documento=True):
        pasta = self.p / "coleta"
        (pasta / "documentos").mkdir(parents=True)
        (pasta / "dados.json").write_text(json.dumps({"numero": NUM, "documentos": [
            {"arquivo": "034.txt", "titulo": "Levantamento de remanescentes GERSOE"}] if documento else []}))
        (pasta / "analise.json").write_text(json.dumps({
            "classificacao": "Orçamento: elaboração a partir de projeto",
            "demanda": {"escopo": "remanescente", "peca": "Conclusão de edificação"}}))
        if documento:
            (pasta / "documentos" / "034.txt").write_text("A concluir 2 unidades")
        self.enterContext(patch.object(sei_bot.G.AN, "pasta_do_processo", return_value=pasta))
        return pasta

    def test_menu_civil_sem_dwg_e_sem_tres_modelos_de_infra(self):
        self.processo_civil()
        with patch.object(M, "montar_orcamento") as infra, \
             patch.object(sei_bot.G, "_orcar_civil_por_etapas") as civil, \
             patch.object(sei_bot.G.AN.piloto, "no_piloto", return_value=False):
            sei_bot.G.menu_orcar(DIG)
            self.assertIn(f"op:ok:{DIG}", self.botoes())
            sei_bot.G._orcar_projeto(DIG)
            civil.assert_called_once()
            infra.assert_not_called()

    def test_civil_sem_levantamento_legivel(self):
        self.processo_civil(documento=False)
        sei_bot.G._orcar_projeto(DIG)
        self.assertIn("falta o levantamento do que resta executar", self.msgs[-1][0])

    def test_retomada_com_drenagem_do_patio_aceita_levantamento_para_orcamento(self):
        pasta = self.processo_civil()
        (pasta / "analise.json").write_text(json.dumps({
            "classificacao": "Orçamento de projeto", "objeto": "Conclusão de CMEI",
            "demanda": {"escopo": "remanescente", "o_que_entra": "inclui drenagem do pátio"},
        }))
        (pasta / "dados.json").write_text(json.dumps({"documentos": [
            {"arquivo": "034.txt", "titulo": "Levantamento de remanescentes para orçamento"},
        ]}))
        with patch.object(sei_bot.G.AN, "acesso_processo_avulso", return_value=True):
            self.assertEqual(sei_bot.G._fontes_civis(DIG, NUM, {}), [pasta / "documentos" / "034.txt"])

    def test_civil_piloto_desligado_nao_chama_ia_e_registra_espera(self):
        from jasei.ia import etapas, piloto
        import sei_levantamento_edificacao as LE

        self.processo_civil()
        with patch.object(sei_bot.G, "_insumos_civis", return_value=(self.p / "cat.sqlite", {"SINAPI": "2026-08"}, {}, {})), \
             patch.object(sei_bot.G, "_modelos_civis", return_value=[]), \
             patch.object(sei_bot.N, "BASE", Path(__file__).resolve().parents[1]), \
             patch.object(sei_bot.G.AN, "acesso_processo_avulso", return_value=True), \
             patch.object(LE.piloto, "no_piloto", return_value=False), \
             patch.object(piloto, "chamada", side_effect=AssertionError("chamou piloto.chamada com piloto desligado")):
            sei_bot.G._orcar_projeto(DIG)
        manifesto = etapas.ler(NUM, "levantamento_edificacao")
        self.assertIsNotNone(manifesto, self.msgs)
        self.assertEqual(manifesto["sem_avanco"], 0)
        self.assertEqual(manifesto["etapa"], "em_andamento")
        self.assertTrue(manifesto["ultima_tentativa"])
        self.assertIn("orcamento", manifesto["motivo"])
        self.assertIn("aguardando IA", self.msgs[-1][0])

    def test_pavimentacao_de_acesso_a_escola_segue_fluxo_de_infraestrutura(self):
        pasta = self.p / "coleta_infra"
        pasta.mkdir(parents=True)
        (pasta / "analise.json").write_text(json.dumps({
            "classificacao": "Orçamento: elaboração a partir de projeto",
            "objeto": "Conclusão da pavimentação de acesso à escola",
            "demanda": {"escopo": "remanescente", "peca": "Conclusão da pavimentação de acesso à escola"},
        }), encoding="utf-8")
        with patch.object(sei_bot.G.AN, "pasta_do_processo", return_value=pasta), \
             patch.object(sei_bot.G, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
             patch.object(sei_bot.G, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
             patch.object(sei_bot.G, "numero_do_processo", return_value=NUM), \
             patch.object(sei_bot.G, "_orcar_civil_por_etapas") as civil, \
             patch.object(M, "estado_obra", return_value={}), \
             patch.object(M, "montar_orcamento", return_value=self.obra()) as infra, \
             patch.object(sei_bot.G, "sugestoes_do_claude", return_value={}), \
             patch.object(sei_bot.G.AN.piloto, "no_piloto", return_value=False):
            self.assertIsNone(sei_bot.G._fontes_civis(DIG, NUM, {}))
            sei_bot.G.menu_orcar(DIG)
            self.assertIn("Orçar projeto", self.msgs[-1][0])
            sei_bot.G._orcar_projeto(DIG)
            civil.assert_not_called()
            infra.assert_called_once()

    def test_insumos_civis_usa_modalidade_bdi_do_modelo_ou_dados_da_obra(self):
        from decimal import Decimal
        import sqlite3
        from openpyxl import Workbook
        import sei_catalogo_edificacao as CE
        import sei_composicoes
        import sei_goinfra_comp
        import sei_normas_edificacao as NE

        raiz_bdi = self.p / "40_Tabelas Atuais" / "11-BDI CIVIL" / "07. JULHO-26"
        for regime, pasta_reg, pu, gl in (
            ("onerado", "BDI ONERADO", 1.2319, 1.25),
            ("desonerado", "BDI DESONERADO", 1.27, 1.29),
        ):
            d = raiz_bdi / pasta_reg
            d.mkdir(parents=True)
            wb = Workbook()
            for aba, fator in ((wb.active, pu), (wb.create_sheet(), gl)):
                aba.title = f"BDI {regime.capitalize()} " + ("P.U." if fator == pu else "GLOBAL")
                aba["F26"], aba["H26"] = f"BDI {regime.upper()}", fator
                aba["N26"], aba["P26"] = f"BDI REDUZIDO {regime.upper()}", 1.1865
            wb.save(d / "BDI.xlsx")
            wb.close()

        modelo_global = self.p / "modelo_global.xlsx"
        wb_m = Workbook()
        wb_m.active.title = "BDI"
        wb_m.active.append(["Modalidade", "GLOBAL"])
        wb_m.save(modelo_global)
        wb_m.close()

        cat = self.p / "cat.sqlite"
        with sqlite3.connect(cat) as con:
            con.execute("CREATE TABLE metadados(chave TEXT PRIMARY KEY, valor TEXT)")
            con.executemany("INSERT INTO metadados VALUES (?, ?)", (
                ("edicoes", json.dumps({"SINAPI": "2026-08"})),
                ("assinatura", "abc"),
                ("pendencias", "{}"),
            ))

        with patch.object(Path, "home", return_value=self.p), \
             patch.object(CE, "_selecionar_edicoes", return_value={"SINAPI": "2026-08"}), \
             patch.object(CE, "preparar_catalogo", return_value=cat), \
             patch.object(sei_composicoes, "garantir"), \
             patch.object(sei_goinfra_comp, "garantir"), \
             patch.object(NE, "ler_encargos_sinapi", return_value={}):
            _, _, taxas_modelo, _ = sei_bot.G._insumos_civis([modelo_global], {})
            self.assertEqual(taxas_modelo["onerado"]["modalidade"], "GLOBAL")
            self.assertEqual(taxas_modelo["onerado"]["normal"], Decimal("0.25"))
            _, _, taxas_info, _ = sei_bot.G._insumos_civis([modelo_global], {"modalidade_bdi": "P.U."})
            self.assertEqual(taxas_info["onerado"]["modalidade"], "P.U.")
            self.assertEqual(taxas_info["onerado"]["normal"], Decimal("0.2319"))
        info_lida, erros = M.ler_info("modalidade bdi: GLOBAL\nobra: Teste", civil=True)
        self.assertEqual(erros, [])
        self.assertEqual(info_lida["modalidade_bdi"], "GLOBAL")

    def test_decisao_devolucao_e_juntada_respeitam_revisao(self):
        from tests.test_planilha_edificacao import TestPlanilhaEdificacao
        from openpyxl import load_workbook
        import sei_orcamento
        import sei_planilha_edificacao as C
        from sei_planilha_edificacao import IDENTIFICACAO, servicos_de_apoio

        totais = {}
        escrever_orcamento = C._orcamento

        def escrever(wb, itens, comps, decisoes, cotacoes, mapa, regime, info, taxas):
            dados = escrever_orcamento(wb, itens, comps, decisoes, cotacoes, mapa, regime, info, taxas)
            totais[regime] = float(dados[3])
            return dados

        self.enterContext(patch.object(C, "_orcamento", side_effect=escrever))
        self.enterContext(patch.object(M, "recalcular", side_effect=lambda arquivo: arquivo))
        self.enterContext(patch.object(C, "_checagem", side_effect=lambda _, papel: {"total": totais.get(papel)}))

        teste = TestPlanilhaEdificacao()
        teste.setUp()
        self.addCleanup(teste.doCleanups)
        teste.pasta = M.pasta_obra(DIG)
        teste.info.update(origem_recurso={"tipo": "sem_uniao"},
                          equipe=[{"descricao": "Engenheiro", "horas_por_mes": 40, "pessoas": 1}],
                          canteiro=[{"descricao": "Contêiner", "unidades": 1}])
        apoios, _ = servicos_de_apoio(teste.info)
        teste.grupo["itens"].extend({**apoio, "bdi_tipo": "normal", "custos": dict.fromkeys(teste.bdi, 10)}
                                    for apoio in apoios)
        teste.grupo["decididos"] = [{"id": "d1", "servico_id": "s1", "servico": teste.item, "motivo": "Conferir"}]
        r = teste.montar()
        M.gravar_estado_obra(DIG, {"rev": 1, "numero": NUM, "modalidade": r["modalidade"], "ultima": r["planilhas"]})
        self.assertTrue(sei_bot.G.gravar_decisao(DIG, {"id": "d1"}, 0, "manter"))
        self.assertFalse(M.estado_obra(DIG).get("decisoes"))
        devolvida = self.p / "devolvida.xlsx"
        w = load_workbook(r["planilhas"]["onerado"])
        w["_Identificação"]["B2"] = "outro processo"
        w.save(devolvida)
        with self.assertRaises(ValueError):
            M.marcar_aprovada(DIG, devolvida, "onerado", "teste")
        w[IDENTIFICACAO]["B2"] = NUM
        w[IDENTIFICACAO]["B4"] = 0
        w.save(devolvida)
        with self.assertRaises(ValueError):
            M.marcar_aprovada(DIG, devolvida, "onerado", "teste")
        w[IDENTIFICACAO]["B4"] = 1
        w["Orçamento"]["G4"] = 3
        w["Orçamento"]["M4"] = "Medição revisada"
        w.save(devolvida)
        w.close()
        M.marcar_aprovada(DIG, devolvida, "onerado", "teste")
        est = M.estado_obra(DIG)
        self.assertEqual(est["rev"], 1)
        decisoes = [{"id": "art-orcamento", "decisao": "manter", "justificativa": "ART no documento 41"}]
        r = teste.montar(2, devolucoes=est["devolucoes"], decisoes=decisoes)
        self.assertEqual(r["itens"][0]["quant"], 3)
        self.assertIn("Medição revisada", r["itens"][0]["justificativa"])
        est = {**est, "rev": 2, "ultima": r["planilhas"], "aprovada": r["aprovada"], "info": teste.info,
               "decisoes": decisoes}
        est["civil_aplicado"] = sei_bot.G._assinatura_dados_civis(est)
        M.gravar_estado_obra(DIG, est)
        with patch.object(sei_bot.G, "juntar_ao_sei") as juntar:
            sei_bot.G.tratar_botao_orcar("oj", f"sei:{DIG}", 1)
            juntar.assert_not_called()
            self.assertIn(f"oj:ok:{DIG}:2", self.botoes())
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}:1", 1)
            juntar.assert_not_called()
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}:2", 1)
            juntar.assert_called_once_with(DIG, "2")

        def exportar(arquivo, destino):
            self.assertIn("R2", destino.parts)
            with arquivo.open("rb") as f:
                wb = load_workbook(f, read_only=True)
                self.assertNotIn(IDENTIFICACAO, wb.sheetnames)
                self.assertNotIn("DECISÕES", wb.sheetnames)
                if "Orçamento" in wb:
                    self.assertEqual(wb["Orçamento"]["G4"].value, 3)
                wb.close()
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(b"%PDF-simulado")
            return destino

        with patch.object(sei_bot.G.SC, "sessao_para_tarefa", return_value=0), \
             patch.object(sei_bot.N, "Painel"), patch.object(sei_orcamento, "exportar_pdf", side_effect=exportar), \
             patch.object(M, "conferir_final", return_value={"erros": 0, "coerentes": True}) as conferir:
            sei_bot.G.tratar_botao_orcar("oj", f"ok:{DIG}:2", 1)
        conferir.assert_called_once_with({papel: Path(nome) for papel, nome in r["planilhas"].items()})
        self.assertEqual(len(self.preparar), 1, self.msgs)
        anexos = json.loads(Path(self.preparar[0][-1]).read_text())["classificacao"]
        self.assertEqual([Path(a["caminho"]).name for a in anexos], list(M.NOMES_PDF.values()))
        self.assertTrue(all(a["nome_arvore"].endswith("R02") for a in anexos))


if __name__ == "__main__":
    unittest.main()
