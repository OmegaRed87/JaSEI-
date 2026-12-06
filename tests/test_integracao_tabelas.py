"""Task 9: ganchos dos módulos novos (tabelas da unidade, BDI, composições, SEINFRA, ANP) na conferência e na
atualização das tabelas. Dados sintéticos; índices sempre em pasta temporária."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_normas
import sei_orcamento as O
import sei_tabelas as T

RAIZ = Path(__file__).resolve().parent.parent


class PastaTemp(unittest.TestCase):
    """INDICE e ANALITICO em pasta temporária; pasta da unidade inexistente."""

    def test_extrair_interrompe_se_listagem_7z_falha(self):
        arquivo = "tabela.7z"
        falha = mock.Mock(returncode=2, stdout="arquivo corrompido")
        with mock.patch.object(T, "_rodar_7z", return_value=falha) as rodar, \
                mock.patch.object(T, "_checar_descompactado") as checar:
            with self.assertRaisesRegex(IOError, r"tabela\.7z: 7z l falhou: arquivo corrompido"):
                T.extrair(arquivo, self.tmp / "extraido")
        rodar.assert_called_once_with(["l", "-slt", "-ba"], arquivo, 120)
        checar.assert_not_called()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        for nome, valor in (("INDICE", self.tmp / "indice"), ("ANALITICO", self.tmp / "analitico"),
                            ("PASTA_UNIDADE", self.tmp / "unidade"), ("BIBLIOTECA", self.tmp / "biblioteca"),
                            ("DL", self.tmp / "dl")):
            p = mock.patch.object(T, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        T.INDICE.mkdir()
        self.addCleanup(self._tmp.cleanup)

    def gravar(self, nome, dados):
        (T.INDICE / f"{nome}.json").write_text(json.dumps(dados), encoding="utf-8")


class TestNorma(unittest.TestCase):
    def test_k_criterios_goinfra_registrados(self):
        arq = "criterios_orcamento_goinfra_2025_09.txt"
        self.assertTrue((RAIZ / "normas/biblioteca" / arq).exists())
        self.assertIn(arq, (RAIZ / "normas/biblioteca/_indice.txt").read_text(encoding="utf-8"))
        self.assertIn("Critérios para Orçamento de Obras Civis",
                      (RAIZ / "normas/_como_citar.txt").read_text(encoding="utf-8"))
        achou = [rel for padrao, _, rel in sei_normas.CATALOGO
                 if re.search(padrao, "conforme os Critérios para Orçamento de Obras Civis da GOINFRA", re.I)]
        self.assertEqual(achou, ["biblioteca/" + arq])


class TestIndices(PastaTemp):
    def test_h_meses_no_indice_so_o_mes(self):
        for nome in ("GOINFRA_INFRA_2026-08", "GOINFRA_PROJETOS_2026-08", "GOINFRA_INFRA_2026-06", "SICRO_2026-07"):
            self.gravar(nome, {})
        self.assertEqual(T.meses_no_indice("GOINFRA_INFRA"), ["2026-06", "2026-08"])
        self.assertEqual(T.meses_no_indice("SICRO"), ["2026-07"])

    def test_a_indice_goinfra_pula_metadados(self):
        self.gravar("GOINFRA_INFRA_2026-08", {"onerado": {"servico": {"40470": [12.0, "FRESAGEM", "m3"]}},
                                              "_bdi": {"onerado": 0.2}, "_origem": "4-GOINFRA_INFRA/GO_INF_2026_08",
                                              "_alertas": ["x"]})
        d = T.indice_goinfra("2026-08")
        self.assertEqual(d["onerado"]["servico"]["40470"][0], 12.0)

    def test_m_bdi_de_cada_ramo(self):
        """Serviço de projetos sai com o BDI de projetos; o da civil (sem BDI no índice) não é descontado."""
        self.gravar("GOINFRA_INFRA_2026-08", {"onerado": {"servico": {"40470": [120.0, "FRESAGEM", "m3"]}},
                                              "_bdi": {"onerado": 0.2}})
        self.gravar("GOINFRA_PROJETOS_2026-08", {"onerado": {"servico": {"P0101": [144.99, "PROJETO", "m2"]}},
                                                 "_bdi": {"onerado": 0.4499}})
        self.gravar("GOINFRA_CIVIS_2026-08", {"onerado": {"servico": {"020100": [50.0, "LOCAÇÃO", "m2"]}}})
        idx = {**T.indice_goinfra("2026-08"), "_mes": "2026-08"}
        ofic = {"GOINFRA": idx}
        self.assertEqual(O.oficial_do_item(ofic, "GOINFRA", "40470", "onerado")[0][0], 100.0)
        self.assertAlmostEqual(O.oficial_do_item(ofic, "GOINFRA", "P0101", "onerado")[0][0], 100.0, places=2)
        self.assertEqual(O.oficial_do_item(ofic, "GOINFRA", "020100", "onerado")[0][:3], [50.0, "LOCAÇÃO", "m2"])

    def test_i_sicro_equipamento_em_hora(self):
        pasta = self.tmp / "sicro"
        pasta.mkdir()
        wb = openpyxl.Workbook()
        wb.active.append(["Código", "Descrição", "Aquisição", "x", "x", "x", "x", "x", "x", "Produtivo"])
        wb.active.append(["E9001", "ROLO", 76453.6169, 0, 0, 0, 0, 0, 0, 150.5])
        wb.save(pasta / "GO 07-2026 Relatório Sintético de Equipamentos.xlsx")
        T.indexar_sicro(pasta, "2026-07")
        self.assertEqual(T.indice("SICRO", "2026-07")["onerado"]["equipamento"]["E9001"], [150.5, "ROLO", "h"])


class TestReferencias(PastaTemp):
    def test_a_mes_que_falta_vem_da_pasta_da_unidade(self):
        import sei_tabelas_unidade as TU
        chamadas = []

        def garantir(fonte, mes):
            chamadas.append((fonte, mes))
            if fonte == "SICRO":
                TU.MOTIVO[(fonte, mes)] = "sem edição"
                return None
            return {"onerado": {"composicao": {"1": [1.0, "x", "un"]}}}
        with mock.patch.object(TU, "garantir", side_effect=garantir), \
                mock.patch.object(T, "garantir_sinapi", return_value=None) as rede:
            ref, _ = O.referencias_padrao()
            self.assertEqual(ref("SINAPI", "2026-05")["_mes"], "2026-05")
            rede.assert_not_called()                              # a pasta da unidade tinha: não vai à Caixa
            self.assertIsNone(ref("SICRO", "2026-05"))
            self.assertIsNone(ref("SICRO", "2026-05"))           # MOTIVO: não converte de novo
            ref("GOINFRA", "2026-05")
        self.assertEqual(chamadas, [("SINAPI", "2026-05"), ("SICRO", "2026-05"), ("GOINFRA_INFRA", "2026-05"),
                                    ("GOINFRA_PROJETOS", "2026-05"), ("GOINFRA_CIVIS", "2026-05")])
        TU.MOTIVO.pop(("SICRO", "2026-05"), None)

    def test_a_motivo_de_conversao_vale_para_o_processo(self):
        """Edição que não converteu não é reconvertida na conferência seguinte; a ausente é tentada de novo."""
        import sei_tabelas_unidade as TU
        TU.MOTIVO[("SICRO", "2025-01")] = "2-DNIT/DNIT_OBRA/DNIT_OBRA_2025_01: nenhum preço aproveitável"
        TU.MOTIVO[("SICRO", "2025-02")] = "As pastas de tabelas não têm a edição 02/2025"
        self.addCleanup(TU.MOTIVO.pop, ("SICRO", "2025-01"), None)
        self.addCleanup(TU.MOTIVO.pop, ("SICRO", "2025-02"), None)
        with mock.patch.object(TU, "garantir", return_value=None) as g:
            ref, _ = O.referencias_padrao()                       # conferência nova
            ref("SICRO", "2025-01"), ref("SICRO", "2025-02")
        self.assertEqual([c.args for c in g.call_args_list], [("SICRO", "2025-02")])

    def test_a_sinapi_sem_pasta_vai_a_caixa(self):
        import sei_tabelas_unidade as TU
        with mock.patch.object(TU, "garantir", return_value=None), \
                mock.patch.object(T, "garantir_sinapi", return_value={"onerado": {}}) as rede:
            ref, _ = O.referencias_padrao()
            self.assertIsNotNone(ref("SINAPI", "2026-04"))
            rede.assert_called_once_with("2026-04")


def ind_seinfra():
    """Edição SEINFRA sintética 2025-12, variante SINAPI/onerado: 20-005 = S 88316 + G 2824 + P A001 + C 20-001."""
    comp = {"20-005": {"descricao": "ALVENARIA", "unidade": "m2", "total": 99.0, "memorial": "", "itens": [
                ["S", "88316", 0.5, 20.0, 10.0, "SERVENTE", "h"], ["G", "2824", 2, 5.0, 10.0, "TIJOLO", "un"],
                ["P", "A001", 1, 3.0, 3.0, "COTADO", "kg"], ["C", "20-001", 0.25, 40.0, 10.0, "ARGAMASSA", "m3"]]},
            "20-001": {"descricao": "ARGAMASSA", "unidade": "m3", "total": 40.0, "memorial": "", "itens": [
                ["S", "87292", 1, 40.0, 40.0, "ARGAMASSA SINAPI", "m3"]]}}
    var = {"servico": {"20-005": [33.0, "ALVENARIA", "m2"]}, "insumo": {"A001": [3.0, "COTADO", "kg"]},
           "composicao": comp, "cotacao": {}}
    return {"_edicao": "2025-12", "_alertas": [], "_database": {}, "SINAPI/onerado": var}


class TestSeinfra(PastaTemp):
    def setUp(self):
        super().setUp()
        self.gravar("SINAPI_2026-08", {"onerado": {"composicao": {"88316": [30.0, "SERVENTE", "h"],
                                                                  "87292": [60.0, "ARG", "m3"]}}})
        self.gravar("GOINFRA_CIVIS_2026-06", {"onerado": {"material": {"2824": [7.0, "TIJOLO", "un"]}}})

    def test_e_reprecificar_pela_data_base_da_planilha(self):
        import sei_seinfra
        meses = {"SINAPI": "2026-08", "GOINFRA": "2026-06"}
        T.ANALITICO.mkdir()
        (T.ANALITICO / "SEINFRA_2025-12.json").write_text(json.dumps(ind_seinfra()), encoding="utf-8")
        with mock.patch.object(sei_seinfra, "garantir", side_effect=AssertionError("a consulta não indexa")):
            r = sei_seinfra.reprecificar("20-005", meses, "onerado", "SINAPI")
            self.assertEqual([i["preco"] for i in r["itens"]], [30.0, 7.0, 3.0, 60.0])
            self.assertEqual(r["total"], 15.0 + 14.0 + 3.0 + 15.0)
            self.assertEqual(r["edicao"], "2025-12")
            sem = {"SINAPI": "2026-07", "GOINFRA": "2026-06"}            # SINAPI do mês fora do índice
            r = sei_seinfra.reprecificar("20-005", sem, "onerado", "SINAPI")
            self.assertIsNone(r["total"])
            self.assertTrue(any("88316" in a for a in r["alertas"]), r["alertas"])
            self.assertIsNone(sei_seinfra.reprecificar("99-999", meses, "onerado", "SINAPI"))

    def test_e_goinfra_preco_zero_e_indices_lidos_uma_vez(self):
        import sei_seinfra
        self.gravar("GOINFRA_CIVIS_2026-06", {"onerado": {"material": {"2824": [0.0, "TÍTULO", ""]}}})
        T.ANALITICO.mkdir()
        (T.ANALITICO / "SEINFRA_2025-12.json").write_text(json.dumps(ind_seinfra()), encoding="utf-8")
        meses = {"SINAPI": "2026-08", "GOINFRA": "2026-06"}
        with mock.patch.object(T, "indice", wraps=T.indice) as lido:
            r = sei_seinfra.reprecificar("20-005", meses, "onerado", "SINAPI")
            sei_seinfra.reprecificar("20-005", meses, "onerado", "SINAPI")
        self.assertIsNone(r["itens"][1]["preco"])                    # G a 0,00 = sem preço
        self.assertIsNone(r["total"])
        self.assertEqual(lido.call_count, 2)                          # SINAPI e GOINFRA lidos uma vez só


def planilha(pasta, linhas, nome="orc_onerado.xlsx", db="DATABASE: SINAPI - AGOSTO/2026 / SICRO - JULHO/2026",
             servico="SERVIÇO: PAVIMENTAÇÃO", bdi=0.22, red=0.1898):
    """Planilha GERCON mínima com valores gravados (sem LibreOffice). linhas: (tabela, código, descrição, un,
    quant., unitário); unitário c/ BDI e parcial calculados aqui."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "SERV"
    ws["C2"] = servico
    ws["J3"], ws["K3"] = "BDI =", bdi
    ws["J4"], ws["K4"] = "BDI REDUZIDO =", red
    ws["C5"] = db
    for c, v in zip("ABCDEFGHL", ["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS", "UN", "DT (km)", "QUANT.",
                                  "PREÇO R$", "MEMÓRIA DE CÁLCULO"]):
        ws[f"{c}7"] = v
    for c, v in zip("HIJK", ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"]):
        ws[f"{c}8"] = v
    soma = 0
    for i, (tab, cod, desc, un, q, unit) in enumerate(linhas, start=9):
        ubdi = O.r2(unit * (1 + bdi))
        parc = O.r2(q * ubdi)
        soma += parc
        for c, v in zip("ABCDEGHIJL", [f"1.{i - 8}", tab, cod, desc, un, q, unit, ubdi, parc, "memória"]):
            ws[f"{c}{i}"] = v
    ws[f"K{9 + len(linhas)}"] = round(soma, 2)
    wb.create_sheet("RESUMO")["A2"] = servico
    arq = Path(pasta) / nome
    wb.save(arq)
    return arq


class TestConferir(PastaTemp):
    def conferir(self, linhas, ofic=None, **kw):
        arq = planilha(self.tmp, linhas, **kw)
        return O.conferir(arq, referencias=lambda f, m: {**ofic[f], "_mes": m} if ofic and f in ofic else None)

    def textos(self, res, nivel=None):
        return [a["texto"] for a in res["achados"] if nivel is None or a["nivel"] == nivel]

    def test_g_fonte_fora_da_lista_e_codigo_inexistente_entram_na_cobertura(self):
        ofic = {"SINAPI": {"onerado": {"composicao": {"100": [10.0, "X", "M2"]}}}}
        res = self.conferir([("SINAPI", "100", "X", "M2", 1, 10.0), ("ORSE", "555", "Y", "M2", 2, 50.0),
                             ("SINAPI", "999", "Z", "M2", 1, 30.0), ("S", "100", "X", "M2", 1, 10.0)], ofic)
        motivos = res["cobertura"]["por_motivo"]
        self.assertEqual(motivos["tabela ORSE não está na biblioteca do robô"], O.r2(2 * O.r2(50 * 1.22)))
        self.assertEqual(motivos["código não existe na tabela SINAPI de 08/2026"], O.r2(30 * 1.22))
        self.assertEqual(res["comparados"], 2)                 # letra S = SINAPI (planilhas de obra civil)

    def test_g_anp_sem_codigo_continua_na_cobertura(self):
        res = self.conferir([("ANP", "", "CAP 50/70", "t", 10, 4400.0)], {})
        self.assertIn("ANP", res["cobertura"]["por_motivo"])

    def test_g_mais_de_um_mes_declarado(self):
        res = self.conferir([("SINAPI", "100", "X", "M2", 1, 10.0)], {},
                            db="DATABASE: SINAPI - AGOSTO/2026 / SINAPI - JULHO/2026")
        self.assertIn("mais de um mês declarado para o SINAPI (07/2026, 08/2026)", res["cobertura"]["por_motivo"])

    def test_g_sem_referencias_nada_muda(self):
        res = O.conferir(planilha(self.tmp, [("ORSE", "555", "Y", "M2", 2, 50.0)]))
        self.assertEqual(res["cobertura"]["por_motivo"], {})

    def test_c_bdi_da_unidade(self):
        import sei_bdi
        with mock.patch.object(sei_bdi, "conferir_bdi", return_value=[("atenção", "BDI da unidade difere")]) as cb:
            res = self.conferir([("COMP.", "CP 01", "X", "M2", 1, 10.0)], {})
            cb.assert_called_once_with({(0.22, 0.1898)}, "onerado", "infra", "2026-08")
            self.assertIn("BDI da unidade difere", self.textos(res))
            self.conferir([("COMP.", "CP 01", "X", "M2", 1, 10.0)], {}, servico="SERVIÇO: CONSTRUÇÃO DE CMEI")
            self.assertEqual(cb.call_args[0][2], "civil")

    def test_d_sicro_desonerado_calculado_e_informacao(self):
        import sei_composicoes
        ofic = {"SICRO": {"onerado": {"composicao": {"4011463": [250.0, "CBUQ", "t"]}}, "desonerado": {}}}
        with mock.patch.object(sei_composicoes, "sicro_desonerado",
                               return_value=(240.68, ["6416078 inclui material sem preço",
                                                      sei_composicoes.CALCULADO])):
            res = self.conferir([("SICRO REF.", "4011463", "CBUQ", "t", 10, 245.0)], ofic,
                                nome="orc_desonerado.xlsx")
        info = [t for t in self.textos(res, "info") if "4011463" in t]
        self.assertTrue(info and "calculad" in info[0] and "240,68" in info[0] and "6416078" in info[0], info)
        self.assertFalse([t for t in self.textos(res, "erro") if "4011463" in t])
        self.assertNotIn("sem referência desonerada (SICRO)", res["cobertura"]["por_motivo"])

    def test_d_sem_analitico_fica_sem_referencia(self):
        ofic = {"SICRO": {"onerado": {"composicao": {"4011463": [250.0, "CBUQ", "t"]}}, "desonerado": {}}}
        res = self.conferir([("SICRO REF.", "4011463", "CBUQ", "t", 10, 245.0)], ofic, nome="orc_desonerado.xlsx")
        self.assertIn("sem referência desonerada (SICRO)", res["cobertura"]["por_motivo"])

    def test_e_tabela_seinfra_casa_com_uma_base(self):
        import sei_seinfra
        def repr_(cod, meses, regime, base):
            return {"total": 33.33 if base == "GOINFRA" else 40.0, "alertas": [], "edicao": "2025-12"}
        with mock.patch.object(sei_seinfra, "reprecificar", side_effect=repr_) as rp:
            res = self.conferir([("C", "20-005", "ALVENARIA", "m2", 1, 33.33), ("C", "C01", "ADM", "mês", 1, 100.0)],
                                {}, db="DATABASE: SINAPI - AGOSTO/2026 / GOINFRA - JUNHO/2026")
        rp.assert_any_call("20-005", {"SINAPI": "2026-08", "GOINFRA": "2026-06"}, "onerado", "GOINFRA")
        self.assertTrue(any("20-005" in t and "GOINFRA" in t for t in self.textos(res, "info")), self.textos(res))
        self.assertIn("composição própria", res["cobertura"]["por_motivo"])
        self.assertEqual(res["comparados"], 1)

    def test_e_tabela_seinfra_sem_casar_mostra_as_duas(self):
        import sei_seinfra
        with mock.patch.object(sei_seinfra, "reprecificar",
                               side_effect=lambda c, m, r, b: {"total": 30.0 if b == "SINAPI" else None,
                                                               "alertas": ["item S 1 sem preço"],
                                                               "edicao": "2025-12"}):
            res = self.conferir([("SEINFRA", "20-005", "ALVENARIA", "m2", 1, 33.33)], {})
        t = [x for x in self.textos(res, "info") if "20-005" in x]
        self.assertTrue(t and "30,00" in t[0] and "GOINFRA" in t[0], t)

    def test_e_sem_indice_seinfra_diz_isso(self):
        res = self.conferir([("C", "20-005", "ALVENARIA", "m2", 1, 33.33)], {})
        self.assertIn("tabela SEINFRA ainda não indexada pelo robô", res["cobertura"]["por_motivo"])

    def test_f_anp_compara_com_a_planilha_da_unidade(self):
        import sei_ligante
        lig = {"MB 05": {"produto": "CAP 50/70", "descricao": "CIMENTO ASFÁLTICO", "preco_kg": 4.5,
                         "origem": "1-ANP/ANP_2026_08/x.xlsx, célula F10"}, "_edicao": "2026-08"}
        with mock.patch.object(sei_ligante, "precos", return_value=lig):
            res = self.conferir([("ANP", "MB 05", "CIMENTO ASFÁLTICO CAP 50/70", "t", 10, 4400.0),
                                 ("ANP", "MB 05", "EMULSÃO RR-1C", "kg", 10, 4.5)], {})
        t = self.textos(res)
        self.assertTrue(any("4.400,00" in x and "4.500,00" in x for x in t), t)
        self.assertTrue(any("RR-1C" in x and "CAP 50/70" in x for x in t), t)


def goinfra_comp(cod, desc):
    """Bloco de composição GOINFRA no formato do índice de sei_goinfra_comp (um item de material)."""
    return {"d": desc, "u": "m2", "l": 10, "cd": 20.0, "pr": 25.0, "bdi": 0.25, "prod": None,
            "itens": [{"s": "C", "c": "1130", "d": "CIMENTO", "u": "kg", "q": 2.0, "p": 10.0, "v": 20.0}]}


class TestDespacho(PastaTemp):
    """sei_composicoes.abrir/texto/meses com os módulos reais e índices sintéticos."""

    def setUp(self):
        super().setUp()
        T.ANALITICO.mkdir()
        meta = {"_meta": {"onerado": {"origem": "x.xls"}}}
        (T.ANALITICO / "GOINFRA_INFRA_2026-04.json").write_text(json.dumps(
            {**meta, "onerado": {"40470": goinfra_comp("40470", "FRESAGEM")}}), encoding="utf-8")
        (T.ANALITICO / "GOINFRA_CIVIL_2026-06.json").write_text(json.dumps(
            {**meta, "onerado": {"020100": goinfra_comp("020100", "LOCAÇÃO")}}), encoding="utf-8")
        (T.ANALITICO / "SEINFRA_2025-12.json").write_text(json.dumps(ind_seinfra()), encoding="utf-8")
        (T.ANALITICO / "SICRO_2026-07.json").write_text("{}", encoding="utf-8")
        (T.ANALITICO / "PROJETOS.json").write_text("{}", encoding="utf-8")

    def test_j_goinfra_pelo_ramo_do_codigo(self):
        import sei_composicoes as C
        r = C.abrir("GOINFRA", "2026-04", "40470", "onerado")
        self.assertEqual((r["descricao"], r["total"]), ("FRESAGEM", 20.0))
        self.assertIn("BDI", C.texto(r))                              # texto próprio da GOINFRA
        self.assertEqual(C.abrir("GOINFRA", "2026-06", "20100", "onerado")["descricao"], "LOCAÇÃO")  # civil
        self.assertIsNone(C.abrir("GOINFRA", "2026-06", "99999", "onerado"))

    def test_j_seinfra_com_base_e_sem_indexar(self):
        import sei_composicoes as C
        import sei_seinfra
        with mock.patch.object(sei_seinfra, "garantir", side_effect=AssertionError("a consulta não indexa")):
            r = C.abrir("SEINFRA", "2026-08", "20-005", "onerado")
            self.assertEqual(r["variante"], "SINAPI/onerado")
            self.assertTrue(any("SINAPI" in a for a in r["alertas"]), r["alertas"])
            self.assertIn("20-005", C.texto(r))
            self.assertIsNone(C.abrir("SEINFRA", "2026-08", "20-005", "onerado", base="GOINFRA"))
            vazio = C.abrir("SEINFRA", "2024-01", "20-005", "onerado")       # antes da 1ª edição indexada
            self.assertIsNone(vazio["total"])
            self.assertTrue(vazio["alertas"])

    def test_j_fonte_desconhecida_nao_cai_no_sicro(self):
        import sei_composicoes as C
        r = C.abrir("ORSE", "2026-07", "123", "onerado")
        self.assertIsNone(r["total"])
        self.assertIn("ORSE", r["alertas"][0])

    def test_j_meses(self):
        import sei_composicoes as C
        self.assertEqual(C.meses("GOINFRA"), ["2026-04", "2026-06"])
        self.assertEqual(C.meses("SEINFRA"), ["2025-12"])
        self.assertEqual(C.meses("SICRO"), ["2026-07"])
        self.assertEqual(C.meses("SINAPI"), [])


class TestNoite(PastaTemp):
    def manifest(self):
        T.DL.mkdir()
        (T.DL / "manifest.json").write_text(json.dumps({"sinapi": {"mes": "2026-09", "arquivos": []},
                                                        "sicro": {"mes": {"obras": "2026-07"}, "arquivos": []}}))

    def test_h_indice_da_unidade_e_sobrescrito_e_falha_vira_aviso(self):
        import sei_composicoes, sei_projetos_preco, sei_seinfra
        self.manifest()
        self.gravar("SINAPI_2026-09", {"onerado": {}, "_origem": "6-SINAPI/SINAPI_2026_09"})
        self.gravar("SICRO_2026-07", {"onerado": {}})
        with mock.patch.object(T, "_indexar_manifest", return_value=[]) as im, \
                mock.patch.object(sei_composicoes, "garantir", side_effect=[(None, ["planilha não encontrada"]),
                                                                           RuntimeError("quebrou")]) as cg, \
                mock.patch.object(sei_projetos_preco, "indexar", side_effect=OSError("sem disco")), \
                mock.patch.object(sei_seinfra, "garantir", return_value=None):
            r = T.processar_pendentes()
        im.assert_called_once()                       # o índice que veio da pasta da unidade não bloqueia o oficial
        self.assertEqual([c.args for c in cg.call_args_list], [("SINAPI", "2026-09"), ("SICRO", "2026-07")])
        texto = " | ".join(r["erros"])
        self.assertIn("planilha não encontrada", texto)
        self.assertIn("quebrou", texto)
        self.assertIn("sem disco", texto)

    def test_h_nada_a_fazer(self):
        import sei_composicoes, sei_projetos_preco, sei_seinfra
        self.manifest()
        self.gravar("SINAPI_2026-09", {"onerado": {}})
        self.gravar("SICRO_2026-07", {"onerado": {}})
        T.ANALITICO.mkdir()
        for n in ("SINAPI_2026-09", "SICRO_2026-07", "PROJETOS"):
            (T.ANALITICO / f"{n}.json").write_text("{}")
        with mock.patch.object(T, "_indexar_manifest") as im, mock.patch.object(sei_composicoes, "garantir") as cg, \
                mock.patch.object(sei_projetos_preco, "indexar") as pp, \
                mock.patch.object(sei_seinfra, "garantir", return_value=None):
            r = T.processar_pendentes()
        im.assert_not_called(), cg.assert_not_called(), pp.assert_not_called()
        self.assertEqual(r["erros"], [])


if __name__ == "__main__":
    unittest.main()
