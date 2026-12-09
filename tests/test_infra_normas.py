"""Testes TDD das regras legais (Lei 14.133 e IN SEMAD 004/2026) aplicadas à infraestrutura (seção 12)."""
from decimal import Decimal
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M
import sei_normas_edificacao as NE
from tests.test_montagem_decisoes import lev_completo, modelo as modelo_completo


class TestNormasInfraBase(unittest.TestCase):
    def test_ordem_por_ramo_e_origem(self):
        self.assertTrue(NE.ordem({"tipo": "uniao"}, ramo="transportes")["I"].startswith("SICRO até a mediana"))
        self.assertNotIn("GOINFRA", NE.ordem({"tipo": "uniao"}, ramo="transportes")["I"])
        self.assertIn("GOINFRA", NE.ordem({"tipo": "sem_uniao"}, ramo="transportes")["I"])
        self.assertTrue(NE.ordem({"tipo": "uniao"}, ramo="demais")["I"].startswith("SINAPI até a mediana"))
        self.assertIn("GOINFRA", NE.ordem({"tipo": "sem_uniao"}, ramo="demais")["I"])
        self.assertIn("SICRO", NE.ordem({"tipo": "uniao"}, ramo="infraestrutura")["I"])
        self.assertIn("SINAPI", NE.ordem({"tipo": "uniao"}, ramo="infraestrutura")["I"])
        self.assertIn("DNIT", NE.ordem({"tipo": "uniao"}, ramo="transportes")["III"])
        # Edificação civil preservada sem alteração.
        self.assertEqual(NE.ordem({"tipo": "uniao"})["I"], "SINAPI até a mediana")
        self.assertIn("INCC", NE.ordem({"tipo": "uniao"})["III"])

    def test_divergencia_normativa_infra_goinfra_seinfra(self):
        for tipo in ("uniao", "misto", "nao_identificado"):
            origem = {"tipo": tipo}
            self.assertTrue(NE.divergencia_normativa({"fonte": "GOINFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "GOINFRA_INFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "AGETOP"}, origem))
            self.assertTrue(NE.divergencia_normativa({"fonte": "SEINFRA"}, origem))
            self.assertTrue(NE.divergencia_normativa({"tabela": "C", "codigo": "20-005"}, origem))
            self.assertFalse(NE.divergencia_normativa({"tabela": "C", "codigo": "C01"}, origem))
            self.assertFalse(NE.divergencia_normativa({"fonte": "SICRO"}, origem))
            self.assertFalse(NE.divergencia_normativa({"fonte": "SINAPI"}, origem))
        for ref in ({"fonte": "GOINFRA"}, {"fonte": "SEINFRA"}, {"tabela": "C", "codigo": "20-005"}):
            self.assertFalse(NE.divergencia_normativa(ref, {"tipo": "sem_uniao"}))

    def test_preco_tabela_limita_sicro_e_sinapi_a_mediana(self):
        self.assertEqual(
            NE.preco_tabela({"fonte": "SICRO", "precos": {"onerado": 120}, "mediana": {"onerado": 100}}, "onerado"),
            Decimal("100"),
        )
        self.assertEqual(
            NE.preco_tabela({"fonte": "SINAPI", "precos": {"onerado": 120}, "mediana": {"onerado": 100}}, "onerado"),
            Decimal("100"),
        )

    def test_classificacao_grupo_e_normalizacao_fonte(self):
        self.assertEqual(NE.classificar_grupo_infra("PAVIMENTAÇÃO"), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("L. REC."), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("SINALIZAÇÃO VIÁRIA"), "transportes")
        self.assertEqual(NE.classificar_grupo_infra("GAP "), "demais")
        self.assertEqual(NE.classificar_grupo_infra("DRENAGEM PLUVIAL"), "demais")
        self.assertEqual(NE.classificar_grupo_infra("PRELIMINARES"), "demais")
        self.assertEqual(NE.classificar_grupo_infra("SERVIÇOS DIVERSOS"), "duvida")
        self.assertEqual(NE.normalizar_fonte_infra("DNIT REF."), "SICRO")
        self.assertEqual(NE.normalizar_fonte_infra("AGETOP"), "GOINFRA")
        self.assertEqual(NE.normalizar_fonte_infra("C", "20-005"), "SEINFRA")
        self.assertEqual(NE.normalizar_fonte_infra("C", "C01"), "COMPOSICAO_PROPRIA")

    def test_avaliar_cotacao_transportes_usa_dnit_e_edificacao_mantem_incc(self):
        cot = {
            "pesquisa": {"I": "Sem SICRO", "II": "Sem II"},
            "composicao": "1 m2",
            "justificativa_tecnica": "Serviço específico",
            "complementar": {
                "parametro": "III",
                "preco": 50.0,
                "data": "2026-06-01",
                "acesso": "2026-11-01 10:00",
                "documento": "Contrato 10/2026",
                "indice": "DNIT",
                "periodo": "06/2026 a 11/2026",
                "memoria": "50 * 1,02",
            },
        }
        r_transp = NE.avaliar_cotacao(cot, "2026-12-09", ramo="transportes")
        self.assertEqual(r_transp["preco"], 50.0)
        self.assertEqual(r_transp["alertas"], [])
        r_edif = NE.avaliar_cotacao(cot, "2026-12-09")
        self.assertIsNone(r_edif["preco"])

    def test_aviso_bdi_infra_diferenca_so_iss(self):
        bdi = {
            "onerado": {"normal": 0.22, "parametros": [("Administração Central", 0.04, "normal"), ("ISS", 0.02, "normal")]},
            "desonerado": {"normal": 0.24, "parametros": [("Administração Central", 0.04, "normal"), ("ISS", 0.04, "normal")]},
        }
        avisos = list(NE.aviso_bdi(bdi))
        self.assertEqual(len(avisos), 1)
        self.assertIn("só pelo ISS", avisos[0])


def _modelo_infra_normas(pasta, nome="modelo.xlsx", *, bdi_iss=0.02, tabela_gap="SINAPI REF.",
                         cod_gap="95875", tabela_pav="SICRO REF.", cod_pav="4805751",
                         aba_extra=None, linha_extra=None):
    arq = modelo_completo(pasta)
    wb = openpyxl.load_workbook(arq)
    rs = wb["RESUMO"]
    rs["K20"] = "DATA BASE: DNIT AGOSTO 2026 / SINAPI AGOSTO 2026 - ONERADA"
    rs["F3"], rs["G3"] = "BDI =", 0.22 if bdi_iss == 0.02 else 0.24
    g = wb["GAP "]
    for r in range(10, 16):
        g[f"B{r}"] = tabela_gap
        g[f"C{r}"] = cod_gap
        g[f"E{r}"] = "m"
        g[f"H{r}"] = 10.0
        g[f"I{r}"] = 12.2
    p = wb.create_sheet("PAV ")
    for c, v in zip("ABCDEFGH", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "DT (km)", "QUANT.",
                                 "PREÇO (R$)"]):
        p[f"{c}7"] = v
    p["H8"], p["I8"], p["J8"], p["K8"], p["L7"] = "UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL", "MEMÓRIA"
    p["A10"], p["B10"], p["C10"], p["D10"], p["E10"] = "1.1", tabela_pav, cod_pav, "CBUQ", "t"
    p["G10"], p["H10"], p["I10"], p["J10"], p["L10"] = "='L. REC.'!F17", 200.0, 244.0, 48800.0, "Da L. REC."
    bdi_ws = wb.create_sheet("BDI")
    bdi_ws.append(["Componente", "Percentual"])
    bdi_ws.append(["Administração Central", 0.04])
    bdi_ws.append(["Lucro", 0.06])
    bdi_ws.append(["ISS", bdi_iss])
    if aba_extra:
        ex = wb.create_sheet(aba_extra)
        for c, v in zip("ABCDEFGH", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "DT (km)", "QUANT.",
                                     "PREÇO (R$)"]):
            ex[f"{c}7"] = v
        ex["H8"], ex["I8"], ex["J8"], ex["K8"], ex["L7"] = "UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL", "MEMÓRIA"
        if linha_extra:
            for col, val in linha_extra.items():
                ex[f"{col}10"] = val
    destino = Path(pasta) / nome
    wb.save(destino)
    wb.close()
    return destino


class TestMontagemInfraNormas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(M, "pasta_obra", lambda dig: self.p / "obra" / dig),
            mock.patch.object(M, "recalcular", side_effect=lambda x: x),
            mock.patch.object(M, "total_geral", return_value=50000.0),
            mock.patch("sei_orcamento.conferir", return_value={"achados": []}),
        ]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in reversed(self.patches):
            pt.stop()
        self.tmp.cleanup()

    def _mods(self, **kw):
        mods = {}
        for papel in M.PAPEIS:
            d = self.p / papel
            d.mkdir(exist_ok=True)
            iss = 0.02 if papel == "onerado" else kw.pop("iss_desonerado", 0.02)
            mods[papel] = _modelo_infra_normas(d, bdi_iss=iss, **kw)
        return mods

    def test_regra_maxima_municipal_fontes_na_ordem_nao_muda_numeros(self):
        mods = self._mods()
        lv = lev_completo()
        base_saida = self.p / "base.xlsx"
        M.preencher(mods["onerado"], lv, base_saida, "RUA X", "onerado")
        wb_base = openpyxl.load_workbook(base_saida)

        M.gravar_estado_obra("23180000017442", {
            "info": {
                "origem_recurso": {"tipo": "sem_uniao", "evidencias": [{"tipo": "sem_uniao", "documento": "078", "trecho": "Fonte 101"}]},
                "ultimas_edicoes": {"SINAPI": "2026-08", "SICRO": "2026-08"},
            }
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lv)
        wb_novo = openpyxl.load_workbook(r["planilhas"]["onerado"])
        for aba_nome in ("L. GAP ", "L. REC.", "RECUPERAÇÃO ", "GAP ", "PAV "):
            self.assertEqual(list(wb_novo[aba_nome].values), list(wb_base[aba_nome].values), aba_nome)
        self.assertIn("Mapa", wb_novo.sheetnames)
        self.assertEqual(r["classificacao_grupos"]["GAP"], "demais")
        self.assertEqual(r["classificacao_grupos"]["PAV"], "transportes")
        self.assertEqual(r["divergencias_normativas"], [])
        self.assertTrue(any(d["id"] == "art-orcamento" for d in r["decididos"]))
        self.assertFalse(any(d["id"].startswith("edicao-") for d in r["decididos"]))
        jpr = Path(r["justificativa_preco_referencial"])
        self.assertTrue(jpr.is_file())
        txt = jpr.read_text(encoding="utf-8")
        for trecho in ("sem uniao", "Fonte 101", "SICRO", "SINAPI", "Declaração de compatibilidade"):
            self.assertIn(trecho, txt)

        vistos = []
        with mock.patch("sei_orcamento.exportar_pdf",
                        side_effect=lambda x, s: vistos.append(openpyxl.load_workbook(x).sheetnames) or Path(s)):
            M.pdfs(Path(r["planilhas"]["onerado"]).parent, r["planilhas"])
        self.assertTrue(vistos and all("Mapa" not in n and "DECISÕES" not in n for n in vistos))

    def test_uniao_misto_nao_identificado_bloqueiam_goinfra_e_seinfra(self):
        for tipo in ("uniao", "misto", "nao_identificado"):
            with self.subTest(tipo=tipo):
                mods = self._mods(tabela_gap="GOINFRA REF.", cod_gap="41811", tabela_pav="C", cod_pav="20-005")
                M.gravar_estado_obra("23180000017442", {
                    "info": {"origem_recurso": {"tipo": tipo, "matriz_riscos": ["099"]}},
                })
                r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
                divs = r["divergencias_normativas"]
                self.assertGreaterEqual(len(divs), 2)
                self.assertTrue(all(NE.AVISO_UNIAO in d["motivo"] for d in divs))
                ids = {d["id"] for d in r["decididos"]}
                self.assertIn("matriz-riscos", ids)
                if tipo == "nao_identificado":
                    self.assertIn("origem-recurso", ids)
                if tipo == "misto":
                    self.assertIn("recurso-misto", ids)
                self.assertGreaterEqual(r["cotacoes_abertas"], 2)

    def test_grupo_duvidoso_e_verba_proibida_vao_para_decisoes(self):
        mods = self._mods(aba_extra="SERVIÇOS DIVERSOS",
                          linha_extra={"A": "9.1", "B": "SINAPI", "C": "99", "D": "Verba para apoio", "E": "vb", "G": 1, "H": 100, "I": 122, "J": 122})
        M.gravar_estado_obra("23180000017442", {"info": {"origem_recurso": {"tipo": "sem_uniao"}}})
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        self.assertEqual(r["classificacao_grupos"]["SERVIÇOS DIVERSOS"], "duvida")
        self.assertTrue(any("SERVIÇOS DIVERSOS" in d["descricao"] for d in r["decididos"]))
        self.assertTrue(any("verba" in (d.get("motivo") or d.get("origem") or "").lower() for d in r["decididos"]))
        self.assertTrue(any("verba" in a.lower() for a in r["alertas"]))

    def test_edicao_antiga_gera_decisao_e_aceita_justificativa(self):
        mods = self._mods()
        M.gravar_estado_obra("23180000017442", {
            "info": {
                "origem_recurso": {"tipo": "sem_uniao"},
                "ultimas_edicoes": {"SINAPI": "2026-10", "SICRO": "2026-08"},
            }
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        ed_dec = [d for d in r["decididos"] if d["id"].startswith("edicao-SINAPI-")]
        self.assertEqual(len(ed_dec), 1)
        self.assertEqual(ed_dec[0]["decisao"], "a decidir")
        self.assertTrue(any("2026-10" in a and "SINAPI" in a for a in r["alertas"]))

        r2 = M.montar_orcamento(
            "23.18.000001744-2", [], mods, "RUA X", 2, lev=lev_completo(),
            decisoes=[{"id": ed_dec[0]["id"], "decisao": "manter", "justificativa": "Cláusula do convênio"}],
        )
        ed_dec2 = next(d for d in r2["decididos"] if d["id"] == ed_dec[0]["id"])
        self.assertEqual(ed_dec2["decisao"], "manter")
        self.assertIn("Cláusula do convênio", ed_dec2["justificativa"])

    def test_bdi_diferente_so_pelo_iss_gera_aviso(self):
        mods = self._mods()
        # No desonerado, muda só o ISS na aba BDI
        wb = openpyxl.load_workbook(mods["desonerado"])
        wb["RESUMO"]["G3"] = 0.24
        wb["BDI"]["B4"] = 0.04
        wb.save(mods["desonerado"])
        wb.close()
        M.gravar_estado_obra("23180000017442", {"info": {"origem_recurso": {"tipo": "sem_uniao"}}})
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        self.assertTrue(any("só pelo ISS" in a for a in r["alertas"]), r["alertas"])

    def test_mapa_cotacoes_tres_fornecedores_6_meses_e_mediana(self):
        mods = self._mods(tabela_gap="", cod_gap="")
        cotacao = {
            "id": "cot-tubo", "tipo": "servico", "especificacao": "Tubo especial", "un": "m",
            "regimes": ["onerado", "desonerado"], "servicos": ["GAP 4.1"], "ramo": "demais",
            "pesquisa": dict.fromkeys(("I", "II", "III", "IV"), "Sem referência"),
            "composicao": "1 m de tubo", "justificativa_tecnica": "Diâmetro especial",
            "fornecedores": [
                {"fornecedor": "A", "justificativa": "Atende", "documento": "d1", "data": "2026-10-01",
                 "preco": 10, "decisao_preco": "manter", "analise_preco": "ok"},
                {"fornecedor": "B", "justificativa": "Atende", "documento": "d2", "data": "2026-10-02",
                 "preco": 11, "decisao_preco": "manter", "analise_preco": "ok"},
                {"fornecedor": "C", "justificativa": "Atende", "documento": "d3", "data": "2026-10-03",
                 "preco": 30, "decisao_preco": "manter", "analise_preco": "ok"},
            ],
        }
        M.gravar_estado_obra("23180000017442", {
            "info": {"origem_recurso": {"tipo": "sem_uniao"}, "data_edital": "2026-12-09", "cotacoes": [cotacao]},
        })
        r = M.montar_orcamento("23.18.000001744-2", [], mods, "RUA X", 1, lev=lev_completo())
        cot = next(c for c in r["cotacoes"] if c["id"] == "cot-tubo")
        self.assertEqual(cot["preco"], 11.0)
        self.assertIn("Mediana", cot["metodo"])
        wb = openpyxl.load_workbook(r["planilhas"]["onerado"])
        cab = next(wb["Mapa"].values)
        self.assertIn("Fornecedor 3", cab)
        self.assertIn("Justificativa da escolha 1", cab)

    def test_pedir_e_validar_sugestoes_respeitam_origem_e_verba(self):
        d = self.p / "R1"
        d.mkdir()
        _modelo_infra_normas(d, nome="onerado.xlsx")
        (d / "levantamento.json").write_text(json.dumps({"gap": {"trechos": []}}), encoding="utf-8")
        (d / "resultado.json").write_text(json.dumps({
            "nao_coube": [], "origem_recurso": {"tipo": "uniao"},
            "classificacao_grupos": {"GAP": "demais", "PAV": "transportes"},
        }), encoding="utf-8")
        with mock.patch("sei_tabelas.INDICE", self.p):
            for arq in ("SINAPI_2026-08.json", "GOINFRA_INFRA_2026-08.json"):
                (self.p / arq).write_text("{}", encoding="utf-8")
            M.pedir_sugestoes(d, {"SINAPI": "2026-08", "GOINFRA": "2026-08"})
        ped = json.loads((d / "sugestoes_pedido.json").read_text(encoding="utf-8"))
        self.assertEqual(ped["origem_recurso"]["tipo"], "uniao")
        self.assertIn("ordem_parametros", ped)
        self.assertTrue(any("SINAPI_2026-08" in i for i in ped["indices"]))
        self.assertFalse(any("GOINFRA" in i for i in ped["indices"]))

        sug = {"itens_sugeridos": [
            {"descricao": "Sarjeta", "un": "m", "quant": 10, "tabela": "GOINFRA", "cod": "41811"},
            {"descricao": "Limpeza", "un": "vb", "quant": 1, "tabela": "", "cod": ""},
        ]}
        idx_go = {"onerado": {"servico": {"41811": [25.0, "Sarjeta", "m"]}}}
        with mock.patch("sei_tabelas.indice", side_effect=lambda f, m: idx_go if "GOINFRA" in f else {}):
            res = M.validar_sugestoes(sug, {"GOINFRA": "2026-08"}, origem_recurso={"tipo": "uniao"})
        self.assertIsNone(res["itens_sugeridos"][0]["cod"])
        self.assertTrue(res["itens_sugeridos"][0]["bloqueio_normativo"])
        self.assertIn("recurso da União", res["itens_sugeridos"][0]["situacao"])
        self.assertTrue(res["itens_sugeridos"][1]["verba_proibida"])


class TestGerconInfraNormas(unittest.TestCase):
    def setUp(self):
        import sei_bot
        import sei_unidades as U
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.msgs, self.arquivos = [], []
        self.ctx = [
            mock.patch.object(U, "BASE", self.p),
            U.usar("GERCON"),
            mock.patch.object(sei_bot.N, "enviar", side_effect=lambda t, **k: self.msgs.append((t, k))),
            mock.patch.object(sei_bot.N, "editar", side_effect=lambda mid, t, **k: self.msgs.append((t, k))),
            mock.patch.object(sei_bot.N, "enviar_arquivo", side_effect=lambda c, legenda="": self.arquivos.append(Path(c))),
            mock.patch.object(sei_bot.N, "registrar"),
        ]
        for c in self.ctx:
            c.__enter__()

    def tearDown(self):
        for c in reversed(self.ctx):
            c.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_orcar_infra_identifica_recurso_envia_jpr_e_lembra_reajuste(self):
        import sei_bot
        G = sei_bot.G
        pasta = self.p / "coleta"
        (pasta / "documentos").mkdir(parents=True)
        (pasta / "documentos" / "021.txt").write_text("TC PAC 2 nº 7844/2014 — FNDE", encoding="utf-8")
        (pasta / "dados.json").write_text(json.dumps({
            "documentos": [{"ordem": 21, "arquivo": "021.txt", "titulo": "Termo de Compromisso"}]
        }), encoding="utf-8")
        jpr = self.p / "justificativa_preco_referencial.md"
        jpr.write_text("# JPR", encoding="utf-8")
        plan = {p: self.p / f"{p}.xlsx" for p in M.PAPEIS}
        for arq in plan.values():
            arq.write_bytes(b"x")
        res = {
            "rev": 1, "obra": "AV. TESTE", "total_onerado": 1000.0, "total_desonerado": 950.0,
            "divergencias": 0, "sem_medida": 0, "alertas": [], "nao_coube": [],
            "conferencia": {"onerado": {"erros": 0}, "desonerado": {"erros": 0}},
            "coerentes": True, "planilhas": {k: str(v) for k, v in plan.items()},
            "classificacao_grupos": {"PAV": "transportes"},
            "edicoes": {"SICRO": {"data_base": "2026-08"}},
            "justificativa_preco_referencial": str(jpr),
            "divergencias_normativas": [{"id": "norma:fonte:PAV:1", "motivo": NE.AVISO_UNIAO}],
            "cotacoes_abertas": 1,
        }
        capt = {}

        def fake_montar(numero, arqs, mods, obra, rev, **kw):
            capt.update(kw)
            return res

        with mock.patch.object(G.AN, "pasta_do_processo", return_value=pasta), \
             mock.patch.object(G.AN, "acesso_processo_avulso", return_value=True), \
             mock.patch.object(G.AN.piloto, "no_piloto", return_value=False), \
             mock.patch.object(G, "arquivos_do_projeto", return_value=[self.p / "a.dwg"]), \
             mock.patch.object(G, "modelos_para_orcar", return_value={p: self.p / "m.xls" for p in M.PAPEIS}), \
             mock.patch.object(G, "numero_do_processo", return_value="23.18.000001744-2"), \
             mock.patch.object(G, "_sugestoes_pendentes", return_value={}), \
             mock.patch.object(M, "montar_orcamento", side_effect=fake_montar):
            G._orcar_projeto("23180000017442")

        self.assertEqual(capt["origem_recurso"]["tipo"], "uniao")
        self.assertIn("justificativa_preco_referencial.md", [a.name for a in self.arquivos])
        cartao = self.msgs[-1][0]
        self.assertIn("índice de reajuste", cartao)
        self.assertIn("2026-08", cartao)
        self.assertIn("DNIT", cartao)

    def test_validar_sugestoes_orcamento_bloqueia_goinfra_com_uniao(self):
        import sei_bot
        G = sei_bot.G
        idx_go = {"onerado": {"servico": {"41811": [25.0, "Sarjeta", "m"]}}}
        sug = {"itens_sugeridos": [
            {"descricao": "Sarjeta", "un": "m", "quant": 10, "tabela": "GOINFRA", "cod": "41811"},
        ]}
        with mock.patch("sei_tabelas.indice", side_effect=lambda f, m: idx_go if "GOINFRA" in f else {}):
            v = G._validar_sugestoes_orcamento(
                M, sug, {"GOINFRA": "2026-08"}, origem_recurso={"tipo": "uniao"})
        it, = v["itens_sugeridos"]
        self.assertIsNone(it["cod"])
        self.assertTrue(it["bloqueio_normativo"])
        self.assertIn("recurso da União", it["situacao"])

    def test_comando_orcar_projeto_traz_regras_secao_12(self):
        cmd = (Path(__file__).resolve().parents[1] / ".claude" / "commands" / "orcar-projeto.md").read_text(encoding="utf-8")
        for trecho in ("SICRO", "SINAPI", "GOINFRA", "SEINFRA", "verba", "União"):
            self.assertIn(trecho, cmd)


if __name__ == "__main__":
    unittest.main()
