"""📐 Orçar projeto (GERCON) no robô: cartão de início, entrega das três planilhas, aprovação da planilha recebida,
projeto mandado ao robô e 📎 Juntar ao SEI (só PDFs, com confirmação e bloqueado com erro de conferência)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot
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
                    patch.object(sei_bot, "enviar", side_effect=lambda t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot, "editar", side_effect=lambda mid, t, **k: self.msgs.append((t, k))),
                    patch.object(sei_bot, "enviar_arquivo", side_effect=lambda c, legenda="": self.arquivos.append(Path(c))),
                    patch.object(sei_bot, "registrar"),
                    patch.object(sei_bot, "em_thread", side_effect=lambda f, *a, **k: f(*a, **k)),
                    patch.object(sei_bot, "rodar_preparar",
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

    def obra(self, erros=0, coerentes=True):
        d = M.pasta_obra(DIG) / "R1"
        d.mkdir(parents=True)
        plan = {}
        for papel in M.PAPEIS:
            plan[papel] = d / f"{papel}.xlsx"
            plan[papel].write_bytes(b"x")
        res = {"rev": 1, "obra": "AV. JOÃO LEITE", "total_onerado": 13848222.18, "total_desonerado": 13000000.0,
               "divergencias": 3, "sem_medida": 1, "alertas": ["premissa"], "nao_coube": ["PAV"],
               "conferencia": {"onerado": {"erros": erros}, "desonerado": {"erros": 0}}, "coerentes": coerentes,
               "planilhas": {k: str(v) for k, v in plan.items()}}
        (d / "resultado.json").write_text(json.dumps(res), encoding="utf-8")
        M.gravar_estado_obra(DIG, {"rev": 1, "obra": "AV. JOÃO LEITE", "numero": NUM,
                                   "ultima": {k: str(v) for k, v in plan.items()}})
        return res


class TestOrcarProjeto(Base):
    def test_cartao_inicio_lista_arquivos_e_premissas(self):
        with patch.object(sei_bot, "arquivos_do_projeto",
                          return_value=[Path("JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg"), Path("PLANILHA_GAP_REDE 1.xlsx")]), \
                patch.object(sei_bot, "modelos_para_orcar", return_value={p: Path(f"{p}_R07.xls") for p in M.PAPEIS}), \
                patch.object(M, "_para_xlsx_modelo", side_effect=lambda a, p: a), \
                patch.object(M, "premissas_do_modelo", return_value=[("DT aterro sanitário (km)", 16.8)]):
            sei_bot.menu_orcar(DIG)
        t = self.msgs[-1][0]
        self.assertIn("REDE 1_rev 03.dwg", t)
        self.assertIn("onerado_R07.xls", t)
        self.assertIn("16,8", t)
        self.assertIn(f"op:ok:{DIG}", self.botoes())

    def test_cartao_mostra_orcamento_pronto_deixado_de_fora(self):
        def arqs(d, prontos=False):
            return [Path("2.05_Anexo V_Orcamento_Onerado_R06.xls")] if prontos else [Path("rede.dwg")]
        with patch.object(sei_bot, "arquivos_do_projeto", side_effect=arqs), \
                patch.object(sei_bot, "modelos_para_orcar", return_value={}):
            sei_bot.menu_orcar(DIG)
        t = self.msgs[-1][0]
        self.assertIn("Orcamento_Onerado_R06.xls", t)
        self.assertIn("orçamento pronto", t.lower())

    def test_botao_sei_some_para_quem_nao_pode(self):
        res = self.obra()
        with patch.object(sei_bot, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(sei_bot, "numero_do_processo", return_value=NUM), \
                patch.object(M, "montar_orcamento", return_value=res), patch.object(M, "estado_obra", return_value={}), \
                patch.object(sei_bot, "sugestoes_do_claude", return_value={}), \
                patch.object(sei_bot, "permitido", return_value=False):
            sei_bot.orcar_projeto(DIG)
        self.assertNotIn(f"oj:sei:{DIG}", self.botoes())

    def test_orcar_envia_tres_planilhas_e_botao_sei(self):
        res = self.obra()
        with patch.object(sei_bot, "arquivos_do_projeto", return_value=[Path("a.dwg")]), \
                patch.object(sei_bot, "modelos_para_orcar", return_value={p: Path("m.xls") for p in M.PAPEIS}), \
                patch.object(sei_bot, "numero_do_processo", return_value=NUM), \
                patch.object(M, "estado_obra", return_value={}), \
                patch.object(M, "montar_orcamento", return_value=res), \
                patch.object(sei_bot, "sugestoes_do_claude", return_value={"itens_sugeridos": [{"descricao": "BL"}]}):
            sei_bot.orcar_projeto(DIG)
        self.assertEqual(sorted(a.name for a in self.arquivos), ["desonerado.xlsx", "memoria.xlsx", "onerado.xlsx"])
        t = self.msgs[-1][0]
        self.assertIn("13.848.222,18", t)
        self.assertIn("3 divergência", t)
        self.assertIn(f"oj:sei:{DIG}", self.botoes())

    def test_juntar_ao_sei_pede_confirmacao(self):
        self.obra()
        sei_bot.tratar_botao_orcar("oj", f"sei:{DIG}", 1)
        self.assertEqual(self.preparar, [])
        self.assertIn(f"oj:ok:{DIG}", self.botoes())
        pdfs = [self.p / n for n in M.NOMES_PDF.values()]
        for x in pdfs:
            x.write_bytes(b"%PDF")
        with patch.object(M, "conferir_final", return_value={"erros": 0, "coerentes": True}), \
                patch.object(M, "pdfs", return_value=pdfs), \
                patch.object(sei_bot, "verificar_sessao", return_value=0), \
                patch.object(sei_bot, "Painel"), patch.object(sei_bot.tarefa, "ocupada", return_value=False):
            sei_bot.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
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
                patch.object(sei_bot, "verificar_sessao", return_value=0), \
                patch.object(sei_bot, "Painel"), patch.object(sei_bot.tarefa, "ocupada", return_value=False):
            sei_bot.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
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
        res = self.obra()
        kw = dict(arquivos_do_projeto=[Path(self.p / "a.dwg")], modelos_para_orcar={p: self.p / "m.xls" for p in M.PAPEIS},
                  numero_do_processo=NUM, sugestoes_do_claude={})
        (self.p / "a.dwg").write_bytes(b"AC1027")
        (self.p / "m.xls").write_bytes(b"x")
        ctx = [patch.object(sei_bot, k, return_value=v) for k, v in kw.items()]
        for c in ctx:
            c.__enter__()
        try:
            with patch.object(M, "revisar", return_value={**res, "rev": 2}) as rev:
                sei_bot.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 1)
                n = len(self.arquivos)
                sei_bot.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 1)              # nada mudou: não abre R3
                self.assertEqual(len(self.arquivos), n + 3)      # reenvia as três planilhas da última revisão
                self.assertTrue(any("nada mudou" in t.lower() for t, _ in self.msgs))
                (self.p / "a.dwg").write_bytes(b"AC1027 rev 04")
                sei_bot.orcar_projeto(DIG)
                self.assertEqual(rev.call_count, 2)
        finally:
            for c in reversed(ctx):
                c.__exit__(None, None, None)

    def test_juntar_bloqueado_com_erro_de_conferencia(self):
        self.obra()
        with patch.object(M, "conferir_final", return_value={"erros": 2, "coerentes": True}), \
                patch.object(sei_bot, "verificar_sessao", return_value=0), \
                patch.object(sei_bot, "Painel"), patch.object(sei_bot.tarefa, "ocupada", return_value=False):
            sei_bot.tratar_botao_orcar("oj", f"ok:{DIG}", 1)
        self.assertEqual(self.preparar, [])
        self.assertTrue(any("bloque" in t.lower() for t, _ in self.msgs))

    def test_juntar_trava_a_tarefa_antes_da_conferencia(self):
        self.obra()
        vista = []
        with patch.object(M, "conferir_final",
                          side_effect=lambda p: (vista.append(sei_bot.tarefa.ocupada()), {"erros": 1, "coerentes": True})[1]):
            sei_bot.juntar_ao_sei(DIG)
        self.assertEqual(vista, [True])
        self.assertFalse(sei_bot.tarefa.ocupada())               # liberada no fim, mesmo bloqueada

    def test_orcar_duas_vezes_ao_mesmo_tempo(self):
        sei_bot.ORCANDO.add(DIG)
        try:
            with patch.object(M, "montar_orcamento") as montar, patch.object(M, "revisar") as rev:
                sei_bot.orcar_projeto(DIG)
            montar.assert_not_called()
            rev.assert_not_called()
            self.assertIn("já", self.msgs[-1][0].lower())
        finally:
            sei_bot.ORCANDO.discard(DIG)

    def test_zip_grande_e_recusado(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../fora.dwg", b"A" * 5000)
            z.writestr("rede.dwg", b"AC1027")
        msg = {"document": {"file_name": "projeto.zip", "file_id": "f1", "file_size": 10}, "caption": f"orçar {NUM}"}
        with patch.object(sei_bot, "baixar_do_telegram", return_value=buf.getvalue()), \
                patch.object(sei_bot, "menu_orcar"), patch.object(sei_bot, "MAX_MEMBRO_ZIP", 1000):
            sei_bot.receber_projeto(msg, DIG)
        pasta = M.pasta_obra(DIG) / "projeto"
        self.assertEqual(sorted(a.name for a in pasta.iterdir()), ["rede.dwg"])
        self.assertTrue(any("fora.dwg" in t for t, _ in self.msgs))

    def test_aprovar_planilha_recebida(self):
        self.obra()
        pasta = U.raiz() / "envios" / "orcamentos" / "20261108_101500"
        pasta.mkdir(parents=True)
        (pasta / "Orcamento_Onerado_JL_editado.xlsx").write_bytes(b"x")
        sei_bot.tratar_botao_orcar("op", f"apr:{DIG}:onerado:20261108_101500", 1)
        est = M.estado_obra(DIG)
        self.assertEqual(est["aprovada"]["onerado"]["origem"], "telegram")
        self.assertTrue(Path(est["aprovada"]["onerado"]["arquivo"]).exists())

    def test_planilha_recebida_oferece_aprovacao(self):
        self.obra()
        bt = sei_bot.botoes_aprovacao("Orcamento_Desonerado_editado.xlsx", f"versão final {NUM}", "20261108_1")
        dados = [x["callback_data"] for linha in bt["inline_keyboard"] for x in linha]
        self.assertEqual(dados[0], f"op:apr:{DIG}:desonerado:20261108_1")
        self.assertIsNone(sei_bot.botoes_aprovacao("x.xlsx", "sem número", "1"))

    def test_projeto_mandado_ao_robo(self):
        msg = {"document": {"file_name": "REDE 1_rev 03.dwg", "file_id": "f1", "file_size": 10},
               "caption": f"orçar {NUM}"}
        self.assertEqual(sei_bot.projeto_para_orcar(msg), DIG)
        self.assertIsNone(sei_bot.projeto_para_orcar({"document": {"file_name": "a.dwg"}, "caption": "oi"}))
        with patch.object(sei_bot, "baixar_do_telegram", return_value=b"AC1027"), \
                patch.object(sei_bot, "menu_orcar"):
            sei_bot.receber_projeto(msg, DIG)
        self.assertTrue((M.pasta_obra(DIG) / "projeto" / "REDE 1_rev 03.dwg").exists())


if __name__ == "__main__":
    unittest.main()
