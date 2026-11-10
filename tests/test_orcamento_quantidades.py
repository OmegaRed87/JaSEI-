"""Quantidades e rastreabilidade do orçamento a partir do projeto (📐), um teste por defeito da auditoria de
09/11/2026: revisão do quadro, premissa de vala × projetista, escoramento, ramais, herdados, ORIGEM, Anexo VIII,
memória fixa, ruído da DIVERGÊNCIAS, bocas de lobo e aba AVISOS."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_levantamento as L
import sei_montagem as M
from tests.test_levantamento_quadros import planilha_gap
from tests.test_montagem_planilha import TRES, lev, modelo

JL = Path("/home/gustavo/GERCON/23.18.000001744-2_Av. João Leite")
REV04 = JL / "2.2_Anexo II_Projeto Básico de GAP_Av. João Leite_REV04.pdf"
QUADROS03 = sorted((JL / "Projetos" / "DRENAGEM").glob("JOÃO LEITE_PLANILHA_GAP_REDE *_rev 03.xlsx"))


def aba_servico(wb, nome="GAP ", itens=()):
    """Aba de itens no layout da GERCON: ITEM | TABELA | CÓD. | DISCRIMINAÇÃO | UN | QUANT. | UNIT. | UNIT. C/ BDI |
    PARCIAL | TOTAL | MEMÓRIA. itens = [(item, cod, desc, quant, parcial, memoria)] a partir da linha 9."""
    ws = wb.create_sheet(nome)
    for c, v in zip("ABCDEFK", ("ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO", "UN", "QUANT.", "MEMÓRIA DE CÁLCULO")):
        ws[f"{c}7"] = v
    for c, v in zip("GHIJ", ("UNIT.", "UNIT. C/ BDI", "PARCIAL", "TOTAL")):
        ws[f"{c}8"] = v
    for k, (item, cod, desc, q, parcial, mem) in enumerate(itens, 9):
        ws[f"A{k}"], ws[f"B{k}"], ws[f"C{k}"], ws[f"D{k}"], ws[f"F{k}"] = item, "SINAPI", cod, desc, q
        ws[f"I{k}"], ws[f"K{k}"] = parcial, mem
    return ws


class TestDefeitos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def preencher(self, lv, arq=None, info=None, obra="RUA X - SETOR Y"):
        r = M.preencher(arq or modelo(self.p), lv, self.p / "saida.xlsx", obra=obra, regime="onerado", info=info)
        return r, openpyxl.load_workbook(r["saida"])

    # 1. quadro de revisão anterior à do projeto
    def test_1_revisao_do_quadro_troca_pelo_pdf_e_lanca_divergencia(self):
        quadro = planilha_gap(self.p)                                     # GAP_REDE 1_rev 03.xlsx: PV1-2, PV2-3
        pdf = self.p / "Projeto Básico de GAP_REV04.pdf"
        pdf.write_bytes(b"%PDF")
        novo = [{"de": "PV 1", "para": "PV 2", "comp": 70.0, "secao": 0.6, "tipo": "simples", "bl": 3,
                 "origem": "PDF x (pág. 2), quadro"},
                {"de": "PV 2", "para": "PV 2.1", "comp": 50.0, "secao": 0.8, "tipo": "simples", "bl": 1,
                 "origem": "PDF x (pág. 2), quadro"}]
        with mock.patch.object(L, "medir_pdf", return_value={"rotulos": []}), \
                mock.patch.object(L, "ler_quadros_pdf", return_value=[novo]):
            lv = L.levantamento([quadro, pdf])
        self.assertEqual([t["comp"] for t in lv["gap"]["trechos"]], [70.0, 50.0])
        self.assertEqual(lv["gap"]["trechos"][0]["rede"], "1")
        rev = [d for d in lv["divergencias"] if d["tipo"] == "revisão"]
        self.assertIn("revisão: quadro rev 03 × projeto REV04", rev[0]["item"])
        self.assertTrue(any("PV 2–PV 3" in d["item"] and "saiu" in d["item"] for d in rev))
        self.assertTrue(any("PV 2–PV 2.1" in d["item"] and "entrou" in d["item"] for d in rev))
        with mock.patch.object(L, "medir_pdf", return_value={"rotulos": []}), \
                mock.patch.object(L, "ler_quadros_pdf", return_value=[]):     # PDF sem quadro legível: só avisa
            lv = L.levantamento([quadro, pdf])
        self.assertEqual(len(lv["gap"]["trechos"]), 2)
        self.assertIn("não foi lido", [d for d in lv["divergencias"] if d["tipo"] == "revisão"][0]["item"])
        self.assertEqual(L.revisao_do_desenho("Projeto_Estrutural_Galeria_Rev(02).dwg"), "02")

    @unittest.skipUnless(REV04.exists() and len(QUADROS03) == 2, "projeto da João Leite fora desta máquina")
    def test_1_joao_leite_rev04(self):
        q = L.ler_quadros_pdf(REV04)
        concreto = next(x for x in q if x[0]["material"] == "CONCRETO")
        self.assertEqual((len(concreto), round(sum(t["comp"] for t in concreto), 2)), (22, 1728.0))
        self.assertIn(("PV 4.1", "EXIS."), [(t["de"], t["para"]) for t in concreto])
        self.assertEqual((concreto[-1]["de"], concreto[-1]["para"]), ("PV 22", "EXIS."))
        lv = L.levantamento(QUADROS03 + [REV04])
        self.assertAlmostEqual(sum(t["comp"] for t in lv["gap"]["trechos"] if t["material"] == "CONCRETO"), 1728.0)
        itens = [d["item"] for d in lv["divergencias"] if d["tipo"] == "revisão"]
        self.assertTrue(any("quadro rev 03 × projeto REV04 — total Ø0,60" in i for i in itens))
        self.assertTrue(any("PV 23–PV 24" in i and "saiu" in i for i in itens))

    # 2. largura de vala e volumes do projetista
    def test_2_premissa_de_vala_x_projetista(self):
        lv = lev(TRES)
        for t in lv["gap"]["trechos"]:                                    # H = 1,125 m; 1,5 × Dext = 1,08 m
            t.update(vol_esc=round(t["comp"] * 1.125 * 1.08, 2), vol_reat=1.0, escoramento=0)
        r, wb = self.preencher(lv)
        d = [x for x in r["divergencias"] if x["tipo"] == "premissa × projetista"]
        esc = next(x for x in d if "Volume de escavação" in x["item"])
        self.assertAlmostEqual(esc["robo"], round(229.47 * 1.125 * 2.8, 2), places=1)
        self.assertAlmostEqual(esc["dif_pct"], round((2.8 / 1.08 - 1) * 100, 1), places=0)
        self.assertEqual(wb["L. GAP "]["O7"].value, 2.8)                   # a premissa não é trocada sozinha
        self.assertTrue(any("vala: 1,5 x Dext" in a for a in r["alertas"]))
        self.assertIn("premissa × projetista", [row[6] for row in wb["DIVERGÊNCIAS"].iter_rows(values_only=True)])
        info, erros = M.ler_info("vala: 1,5 x Dext\nlargura vala: \n")
        self.assertEqual((info["vala"], erros), ("1,5 x Dext", []))
        r, wb = self.preencher(lv, info=info)
        self.assertEqual(wb["L. GAP "]["O7"].value, "=ROUND(1.5*J7*1,2)")
        self.assertFalse(any(x["tipo"] == "premissa × projetista" and "Volume de escavação" in x["item"]
                             for x in r["divergencias"]))
        r, wb = self.preencher(lv, info=M.ler_info("largura vala: 1,20")[0])
        self.assertEqual(wb["L. GAP "]["O8"].value, 1.2)

    # 3. composição de escoramento × largura/profundidade da premissa
    def test_3_escoramento_incompativel(self):
        wb = openpyxl.Workbook()
        desc = "ESCORAMENTO DE VALA, TIPO PONTALETEAMENTO, COM PROFUNDIDADE DE 1,5 M A 3,0 M, LARGURA MENOR QUE 1,5 M"
        aba_servico(wb, itens=[("4.4.5", "101578", desc, "=1", 318629.0, "Área de escoramento")])
        serv = M._abas_de_servico(wb)
        res = {"alertas": [], "divergencias": [], "valores": {}, "_vala": {"larg": [2.8], "lim": 1.3}}
        M._composicao_escoramento(wb, serv, {"GAP ": {9: (desc, 318629.0)}}, res)
        self.assertEqual(res["divergencias"][0]["tipo"], "composição × premissa")
        self.assertIn("incompatível com a largura/profundidade da premissa", res["alertas"][0])
        self.assertIn("101578", res["alertas"][0])
        self.assertIn("escora a partir de 1,30 m", res["alertas"][0])
        self.assertEqual(res["valores"][res["alertas"][0]], 318629.0)

    # 4. a soma digitada do modelo é valor, não fórmula: é trocada pela soma dos ramais do projeto (2026-11-09: antes,
    # zerada; agora o robô calcula os ramais)
    def test_4_ramal_com_soma_digitada_trocada_pelos_ramais_do_projeto(self):
        arq = modelo(self.p, ramal=True)
        wb = openpyxl.load_workbook(arq)
        wb["L. GAP "]["F10"] = "=18.57+3.51+19.72"
        wb.save(arq)
        lv = lev(TRES)
        lv["ramais"] = {"itens": [{"grupo": "1", "pv": "2", "tipo": "PV-BL", "classe": "projeto", "comp": c,
                                   "corte": True, "premissa": False, "origem": "DWG REDE 1.dwg"} for c in (12.5, 7.25)]}
        r, wb = self.preencher(lv, arq)
        self.assertEqual(wb["L. GAP "]["F10"].value, "=12.5+7.25")
        self.assertFalse(any("fórmula" in a for a in r["alertas"]))

    # 5. quantidades digitadas fora das abas L. (herdadas da planilha-modelo)
    def test_5_quantidades_herdadas_na_origem_e_aviso_em_reais(self):
        arq = modelo(self.p)
        wb = openpyxl.load_workbook(arq)
        del wb["GAP "]
        aba_servico(wb, itens=[("4.3.16", "1", "CANALETA", 436.74, 63689.79, "levantamento"),
                               ("4.3.26", "2", "AÇO CA-50", "=ROUND((504+979.2)/1.1,2)", 20859.13, "aço"),
                               ("4.6.1", "3", "FRESAGEM", "='RECUPERAÇÃO '!E8", 41044.12, "fresagem"),
                               ("4.6.9", "4", "TRANSPORTE", "=ROUND(F11,2)", 1000.0, "transporte"),
                               ("4.1.1", "5", "ESCAVAÇÃO", "=ROUND('L. GAP '!P10*0.01,2)", 500.0, "1 %"),
                               ("4.1.2", "6", "ESCAVAÇÃO 2", "=ROUND('L. GAP '!P10+F9,2)", 700.0, "vala + canaleta")])
        rec = wb.create_sheet("RECUPERAÇÃO ")
        rec["C8"], rec["D8"], rec["E8"] = "=1851.12+908.93", 0.035, "=C8*D8"
        wb.save(arq)
        r, wb = self.preencher(lev(TRES), arq)
        orig = {(row[0], row[1]): row[3] for row in wb["ORIGEM"].iter_rows(min_row=2, values_only=True)}
        self.assertTrue(orig[("GAP", "F9")].startswith(M.HERDADO))
        self.assertTrue(orig[("GAP", "F10")].startswith(M.HERDADO))
        self.assertTrue(orig[("RECUPERAÇÃO", "C8")].startswith(M.HERDADO))
        self.assertTrue(orig[("RECUPERAÇÃO", "D8")].startswith(M.HERDADO))
        self.assertNotIn(("GAP", "F13"), orig)                           # vem da L. GAP: não é herdado
        aviso = next(a for a in r["alertas"] if "herdadas" in a)
        self.assertIn("R$ 126.593,04", aviso)                            # 63689,79 + 20859,13 + 41044,12 + 1000
        self.assertIn("GAP 4.6.9", aviso)
        self.assertIn("em parte (somam medida e herdado, fora do R$): GAP 4.1.2", aviso)

    # 6. ORIGEM aponta a célula certa depois de inserir linhas no bloco de cima
    def test_6_origem_bate_com_a_celula(self):
        lv = lev(TRES + [("4", "5", 10.0), ("5", "6", 20.0)])
        lv["gap"]["trechos"] += lev([("1", "2", 72.57), ("2", "3", 101.13)], rede="2")["gap"]["trechos"]
        saidas, res = {}, {}
        for papel in M.PAPEIS:
            res[papel] = M.preencher(modelo(self.p, dois_blocos=True), lv, self.p / f"{papel}.xlsx",
                                     obra="RUA X - SETOR Y", regime=papel)
            saidas[papel] = res[papel]["saida"]
        wb = openpyxl.load_workbook(saidas["onerado"])
        ruins = [(a, c, v) for a, c, v, _ in wb["ORIGEM"].iter_rows(min_row=2, values_only=True)
                 if a == "L. GAP" and wb["L. GAP "][c].value != v]
        self.assertEqual(ruins, [])
        self.assertEqual(wb["L. GAP "]["F13"].value, 72.57)                 # rede 2 desceu 2 linhas
        self.assertTrue(M._coerentes(res, saidas))

    # 7. Anexo VIII com #REF! ou data-base diferente bloqueia
    def test_7_conferir_final_confere_a_memoria(self):
        plan = {}
        for papel in M.PAPEIS:
            plan[papel] = self.p / f"{papel}.xlsx"
            shutil.copy(modelo(self.p), plan[papel])
            wb = openpyxl.load_workbook(plan[papel])
            wb["RESUMO"]["B5"] = "DATA BASE: DNIT JULHO 2026 / SINAPI AGOSTO 2026 - ONERADA"
            wb.save(plan[papel])
        wb = openpyxl.load_workbook(plan["memoria"])
        wb["RESUMO"]["B5"] = "DATA BASE: DNIT ABRIL 2026 / SINAPI JULHO 2026 - ONERADA"
        wb["RESUMO"]["F9"] = "=#REF!"
        wb["RESUMO"].print_area = "B1:G40"
        wb.save(plan["memoria"])
        with mock.patch.object(M, "recalcular", side_effect=lambda x: x), \
                mock.patch("sei_orcamento.conferir", return_value={"achados": []}):
            r = M.conferir_final(plan)
        self.assertEqual(r["erros"], 2)
        self.assertIn("F9", r["mensagens"][0])
        self.assertIn("data-base diferente", r["mensagens"][1])

    # 8. memória fixa que não bate com a conta
    def test_8_memoria_cita_outro_numero(self):
        wb = openpyxl.Workbook()
        pav = wb.create_sheet("L. PAV ")
        pav["P14"], pav["P16"], pav["Z16"], pav["AA16"], pav["AA18"] = "Espessura CBUQ (m)", 0.05, 100, "=Z16*P16", \
            "=SUM(AA16:AA16)"
        aba_servico(wb, "PAV JOÃO LEITE ", [
            ("2.5.3", "1", "CBUQ", "=ROUND('L. PAV '!AA18*2.4,2)", 10.0,
             "Área de revestimento * espessura do CBUQ 0,03 m * 2,4t/m³"),
            ("4.3.26", "2", "ARMAÇÃO AÇO CA-50", "=ROUND((504+979.2)/1.1,2)", 10.0,
             "Peso de aço CA-60 nos pilares")])
        serv = M._abas_de_servico(wb)
        res = {"alertas": []}
        M._memoria_incoerente(wb, serv, {"PAV JOÃO LEITE ": {10: ("ARMAÇÃO AÇO CA-50", 10.0)}}, res)
        txt = " | ".join(res["alertas"])
        self.assertIn("memória cita 0,03 m, planilha usa 0,05 m (L. PAV!P16)", txt)
        self.assertIn("aço CA-60, o item é CA-50", txt)
        self.assertIn("divide por 1,1", txt)

    # 9. contagem por rótulo de DWG de outra disciplina vai para o bloco informativo
    def test_9_ruido_de_rotulos_fica_informativo(self):
        quadro = [{"rede": "1", "de": "PV 1", "para": "PV 2", "comp": 100.0, "secao": 0.6, "tipo": "simples",
                   "origem": "GAP.xlsx, linha 11"}]
        rot = lambda dren: {"comp_rotulo": None, "comp_medido": None, "secao": 0.6, "tipo": "simples",
                            "texto": "Ø600mm", "origem": "DWG PAV.dwg", "drenagem": dren}
        d = L.cruzar_gap(quadro, {"casados": [rot(False)] * 178}, None)
        self.assertTrue(d and all(x.get("informativo") for x in d))
        d = L.cruzar_gap([], {"casados": [dict(rot(True), comp_rotulo=72.57)]}, None)
        self.assertTrue(all(x.get("informativo") for x in d))
        d = L.cruzar_gap(quadro, {"casados": [rot(True)] * 5}, None)
        self.assertFalse(d[0].get("informativo"))
        self.assertFalse(L._drenagem("Projeto_Estrutural_Galeria_João_Leite_Rev(02).dwg", {"redes_medidas": [1]}))
        self.assertTrue(L._drenagem("JOÃO LEITE_GAP_PB_REDE 2_rev 03.dwg"))
        r, wb = self.preencher(lev(TRES, divergencias=[dict(L._div("Nº de trechos Ø0,60", 178, 0, "DWG PAV",
                                                                     "contagem — conferir"), informativo=True)]))
        linhas = [row[0] for row in wb["DIVERGÊNCIAS"].iter_rows(values_only=True)]
        self.assertTrue(linhas[2].startswith("Informativo"))                 # depois de uma linha em branco
        self.assertEqual(linhas[3], "Nº de trechos Ø0,60")

    # 10. bocas de lobo do RESUMO × coluna B.L do projetista
    def test_10_bocas_de_lobo(self):
        arq = modelo(self.p)
        wb = openpyxl.load_workbook(arq)
        rs = wb["RESUMO"]
        rs["N10"], rs["N11"], rs["O11"], rs["N12"], rs["O12"] = "BOCA DE LOBO (UN)", "SIMPLES", 16, "DUPLA", "=37+6"
        wb.save(arq)
        lv = lev(TRES)
        for t, bl in zip(lv["gap"]["trechos"], (10, 10, 9)):
            t["bl"] = bl
        r, wb = self.preencher(lv, arq)
        bl = next(x for x in r["divergencias"] if "bocas de lobo" in x["item"])
        self.assertEqual((bl["robo"], bl["projetista"]), (59, 29))
        self.assertEqual(wb["RESUMO"]["O11"].value, 16)                  # não troca sozinho

    # 11. aba AVISOS com os alertas agrupados, fora do PDF
    def test_11_aba_avisos(self):
        r, wb = self.preencher(lev(TRES))
        self.assertIn("AVISOS", wb.sheetnames)
        linhas = list(wb["AVISOS"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(linhas), len(r["alertas"]) + len(r["nao_coube"]))
        self.assertTrue(all(g in M.GRUPOS_AVISO for g, _, _ in linhas))
        self.assertIn("AVISOS", M.TITULOS_EXTRAS)


if __name__ == "__main__":
    unittest.main()
