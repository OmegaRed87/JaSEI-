"""Orçamento completo (sei_montagem.preencher): ramais em soma de parcelas a partir de ramais.itens, BL avulsas e
premissa de PV ausente em linhas próprias, recomposição com a largura do projetista, L. REC. por solução, Pav-Rec na
RECUPERAÇÃO, calçadas das BL, itens decididos pelo robô (R$) e decisões do orçamentista (aba DECISÕES).
Layout imita a João Leite R07 em miniatura."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M
from tests.test_montagem_planilha import CAB, TRES, lev, linha_trecho

JL = "AV. JOÃO LEITE - SETOR SANTA GENOVEVA - GOIÂNIA"


def modelo(pasta):
    wb = openpyxl.Workbook()
    rs = wb.active
    rs.title = "RESUMO"
    rs["K19"] = f"LOCAL: {JL}"
    rs["N10"], rs["N11"], rs["O11"], rs["N12"], rs["O12"] = "BOCA DE LOBO (UN)", "SIMPLES", 10, "DUPLA", "=5+5"
    g = wb.create_sheet("L. GAP ")
    for c, v in CAB.items():
        g[f"{c}4"] = v
    g["R2"], g["S2"], g["T2"] = "Área da Vala (m2)", "Altura da Base (m)", "Volume da Base (m3)"
    g["A6"] = "REDE 01"
    for i, (a, b, comp) in enumerate([("1", "2", 126.2), ("2", "3", 74.34), ("3", "4", 74.39)]):
        linha_trecho(g, 7 + i, a, b, comp)
    for r, rot, f in ((10, "RAMAL C/ CORTE", "=10+20"), (11, "RAMAL S/ CORTE", "=5")):
        g[f"A{r}"], g[f"F{r}"], g[f"G{r}"], g[f"H{r}"], g[f"I{r}"] = rot, f, 0.4, "Simples", "PA1"
        g[f"J{r}"], g[f"L{r}"], g[f"M{r}"], g[f"N{r}"], g[f"O{r}"] = f"=+G{r}*1.2", 1.25, 1.25, f"=(L{r}+M{r})/2", 2.8
        g[f"P{r}"] = f"=ROUND(N{r}*O{r}*F{r},2)"
    for r in (7, 8, 9, 10):
        g[f"R{r}"], g[f"S{r}"] = f"=ROUND(O{r}*F{r},2)", 0.35
    for r in range(7, 12):
        g[f"T{r}"] = f"=ROUND(R{r}*S{r},2)"
    g["A12"], g["F12"], g["P12"], g["R12"], g["T12"] = ("TOTAIS", "=SUM(F7:F11)", "=SUM(P6:P11)", "=SUM(R6:R11)",
                                                        "=SUM(T6:T11)")
    r = wb.create_sheet("L. REC.")
    r["B3"], r["C3"], r["D3"], r["E3"] = "SOL.", "e fresagem", "e sub base recuperação", "eCBUQ"
    for k, (c, d, e) in enumerate([(0, 0.35, 0.05), (0.03, 0, 0.03), (0, 0.15, 0.05)]):
        r[f"B{4 + k}"], r[f"C{4 + k}"], r[f"D{4 + k}"], r[f"E{4 + k}"] = k + 1, c, d, e
    for c, v in {"A13": "AV. JOÃO LEITE", "B13": "SOLUÇÃO", "C13": "LADO", "D13": "KM INICIAL", "E13": "KM FINAL",
                 "F13": "COMP. (m)", "G13": "Largura Média L (m)", "T13": "V. FRESAGEM"}.items():
        r[c] = v
    for k, (sol, a, b) in enumerate([(1, 0, 380), (3, 380, 480), (2, 480, 860)]):
        row = 15 + k
        for c, v in zip("ABCDEFG", [f"Segmento 0{k + 1}", sol, "dir.", a, b, b - a, 9]):
            r[f"{c}{row}"] = v
        r[f"H{row}"] = f"=ROUND(F{row}*G{row},2)"
        r[f"T{row}"] = f'=IF(B{row}=2,ROUND(H{row}*$C$5,2),"")'
    r["A18"], r["F18"], r["T18"] = "TOTAIS", "=ROUND(SUM(F15:F17),2)", "=ROUND(SUM(T15:T17),2)"
    x = wb.create_sheet("RECUPERAÇÃO ")
    x["B6"], x["D7"] = "ÁREA DE FRESAGEM M²", "ESPESSURA M"
    for row, (rot, area, e) in zip((8, 9), [("Área Verde", "=100+200", 0.035), ("Área Azul", "=50", 0.05)]):
        x[f"B{row}"], x[f"C{row}"], x[f"D{row}"], x[f"E{row}"] = rot, area, e, f"=C{row}*D{row}"
    x["B10"], x["C10"], x["E10"] = "TOTAL", "=SUM(C8:C9)", "=SUM(E8:E9)"
    x["B12"], x["B14"], x["C14"] = "RECUPERAÇÃO DAS CALÇADAS PROVENIENTES DAS ABERTURAS DAS BOCAS DE LOBO", \
        "Área Amarela (M²)", 40
    s = wb.create_sheet("GAP ")
    for c, v in zip("ABCDEFGH", ["ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO DOS SERVIÇOS", "UND.", "DT (km)", "QUANT.",
                                 "PREÇO (R$)"]):
        s[f"{c}7"] = v
    s["H8"], s["I8"], s["J8"], s["K8"], s["L7"] = "UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL", "MEMÓRIA"
    for row, (item, q, parcial) in enumerate([("4.1", "='L. GAP '!F12", 1000), ("4.2", "='L. GAP '!R12", 200),
                                              ("4.3", "='RECUPERAÇÃO '!E10", 30), ("4.4", "='RECUPERAÇÃO '!C14*0.05", 4),
                                              ("4.5", 7, 14), ("4.6", "='L. REC.'!F18", 500)], 10):
        s[f"A{row}"], s[f"D{row}"], s[f"G{row}"], s[f"J{row}"] = item, f"Serviço {item}", q, parcial
        s[f"L{row}"] = f"Memória do item {item}"
    arq = Path(pasta) / "modelo.xlsx"
    wb.save(arq)
    return arq


def ramal(classe, comp, corte, premissa=False, pv="2"):
    return {"grupo": "1", "subrede": "", "pv": pv, "tipo": "premissa" if premissa else "PV-BL", "classe": classe,
            "comp": comp, "cor": 1, "corte": corte, "motivo_corte": "", "premissa": premissa,
            "origem": ("premissa declarada — 2 BL do quadro × comprimento médio dos ramais da rede" if premissa
                       else f"DWG GAP_REDE 1.dwg, camada da rede, PV-BL cor 1 em X 1 / Y {comp}")}


def lev_completo(bl_c=9.0, largura=0.72, corte_proj=1.08):
    lv = lev(TRES)
    q = "GAP_REDE 1.xlsx, aba Planilha de Cálculo, linha"
    lv["rede"] = {"trechos": [{"grupo": "1", "de": f"PV {a}", "para": f"PV {b}", "quadro": c, "dwg": c,
                               "origem": f"DWG GAP_REDE 1.dwg, eixo; quadro: {q} {11 + i}"}
                              for i, (a, b, c) in enumerate(TRES)],
                  "subredes": [{"grupo": "1", "pvs": ["PV 1", "PV 2"], "sob_pavimento": True,
                                "motivo": "trecho PV 1–PV 2 dentro da hachura Pav-Rec"},
                               {"grupo": "1", "pvs": ["PV 3", "PV 4"], "sob_pavimento": False,
                                "motivo": "nenhum trecho ou ramal sob hachura Pav-Rec"}]}
    lv["pav"]["trechos"] = [{"tubo": 0.6, "largura_corte": corte_proj, "recomposicao": True, "area": 10.0,
                             "origem": "PAV_QUANTITATIVO.xlsx, aba NOTA, linha 4"}] if corte_proj else []
    lv["ramais"] = {"itens": [ramal("projeto", 12.5, True), ramal("projeto", 7.25, True), ramal("projeto", 3.1, False),
                              ramal("bl_avulsa", bl_c, True, pv="EX"), ramal("bl_avulsa", 4.0, False, pv="EX"),
                              ramal("projeto", 30.0, None, premissa=True, pv="PV 9"), ramal("fora", 99.0, False)],
                    "largura_recomposicao": {"valor": largura, "tubo": 0.4, "premissa": not largura,
                                             "origem": "PAV_QUANTITATIVO.xlsx, aba NOTA, linha 4"}}
    lv["recuperacao"] = {
        "restauracao": {"arquivo": "REST.dwg", "sugestao": True,
                        "cores": [{"cor": 212, "camada": "0", "area": 1800.0, "placas": 10, "comprimento": 200,
                                   "largura_media": 9.0, "solucao_sugerida": "2", "origem": "DWG REST.dwg, cor 212"},
                                  {"cor": 32, "camada": "0", "area": 900.0, "placas": 5, "comprimento": 100,
                                   "largura_media": 9.0, "solucao_sugerida": "1", "origem": "DWG REST.dwg, cor 32"}],
                        "solucoes": {"1": {"sub-base": 0.2, "base": 0.15, "cbuq": 0.05},
                                     "2": {"fresagem": 0.03, "cbuq": 0.03}}},
        "pav_rec": {"tipos": {"1": {"area": 500.0, "hachuras": 3, "camada": "SEINFRA_Hach Pav-Rec. Tipo 1"}},
                    "uniao": 500.0, "copia": "cópia sobre a rede", "origem": "DWG PAV.dwg, hachuras Pav-Rec"}}
    lv["premissas"] = [
        {"id": "profundidade_ramal", "texto": "premissa declarada — o projeto não informa: usar a do modelo"},
        {"id": "calcada_bl", "valor": None, "n": 30, "texto": "premissa declarada — 30 BL"},
        {"id": "cor_solucao", "valor": {"212": "2", "32": "1"}, "texto": "sugestão do robô — sem legenda"}]
    return lv


class TestOrcamentoCompleto(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, lv=None, obra="RUA X", decisoes=None, base=None, saida="s.xlsx"):
        r = M.preencher(base or modelo(self.p), lv or lev_completo(), self.p / saida, obra=obra, regime="onerado",
                        decisoes=decisoes)
        return r, openpyxl.load_workbook(r["saida"])

    def linha(self, ws, rotulo):
        return next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == rotulo)

    def origem(self, r, aba, cel):
        return next((e["origem"] for e in r["escritas"] if e["aba"].strip() == aba and e["celula"] == cel), "")

    def item(self, r, id_):
        return next(x for x in r["decididos"] if x["id"] == id_)

    def test_ramais_em_soma_de_parcelas(self):
        r, wb = self.rodar()
        g = wb["L. GAP "]
        self.assertEqual(g["F10"].value, "=12.5+7.25")
        self.assertEqual(g["F11"].value, 3.1)
        self.assertIn("GAP_REDE 1.dwg", self.origem(r, "L. GAP", "F10"))
        self.assertEqual(self.item(r, "L. GAP:ramal_c")["valor"], 19.75)

    def test_bl_avulsa_em_linha_e_item_proprios(self):
        r, wb = self.rodar()
        g = wb["L. GAP "]
        c, s = self.linha(g, "RAMAL C/ CORTE (BL AVULSAS)"), self.linha(g, "RAMAL S/ CORTE (BL AVULSAS)")
        self.assertEqual((g[f"F{c}"].value, g[f"F{s}"].value), (9.0, 4.0))
        it = self.item(r, "L. GAP:ramal_bl_avulsa")
        self.assertEqual((it["valor"], len(it["celulas"])), (13.0, 2))
        self.assertFalse(any("99" in str(cel.value) for row in g.iter_rows() for cel in row))   # classe fora
        self.assertEqual(g[f"F{self.linha(g, 'TOTAIS')}"].value, f"=SUM(F7:F{self.linha(g, 'TOTAIS') - 1})")

    def test_legenda_executado_fica_fora_e_vai_para_origem_e_avisos(self):
        lv = lev_completo()
        for t in lv["gap"]["trechos"]:
            t["bl"] = 5                                         # 15 BL a executar × 20 no RESUMO: avisa
        lv["ramais"]["itens"] += [ramal("executada", 777.0, True), ramal("existente", 888.0, False)]
        lv["rede"]["fora_do_orcamento"] = {"m": 50.0, "bl_quadro": 3, "trechos": [
            {"grupo": "1", "de": "PV 4", "para": "EXIS.", "comp": 50.0, "secao": 0.6, "tipo": "simples", "bl": 3,
             "classe": "executada", "origem": "legenda do projeto: Rede executada em outro contrato (cor 6)"}]}
        r, wb = self.rodar(lv)
        g = wb["L. GAP "]
        self.assertFalse(any(n in str(cel.value) for row in g.iter_rows(min_col=6, max_col=6) for cel in row
                             for n in ("777", "888")))                    # executada e existente: fora da planilha
        o = [row for row in wb["ORIGEM"].iter_rows(values_only=True) if "legenda do projeto" in str(row[3])]
        self.assertEqual(len(o), 1)
        self.assertIn("fora do orçamento", o[0][3])
        self.assertIn("PV 4–EXIS.", o[0][3])
        self.assertEqual(o[0][2], 50.0)
        self.assertTrue(any("3 BL de trechos que a legenda do projeto marca" in a for a in r["alertas"]), r["alertas"])

    def test_pv_existente_nao_conta_e_poco_de_ligacao_fica(self):
        from tests.test_montagem_planilha import modelo as modelo_simples
        arq = modelo_simples(self.p)
        wb = openpyxl.load_workbook(arq)
        g = wb["L. GAP "]
        g["X3"], g["X4"], g["Y4"], g["Z3"] = "POÇOS DE VISITA", "PVs. p/ TUBOS (und)", "Acréscimo de PV (m)", "ESCORAMENTO"
        for r in (7, 8, 9):
            g[f"X{r}"], g[f"Y{r}"], g[f"Z{r}"] = f'=IF($G{r}=0.6,1,0)', f"=IF(L{r}>2,L{r}-2,0)", f"=F{r}*2"
        wb.save(arq)
        lv = lev(TRES)
        lv["gap"]["trechos"][1]["pv_existente"] = True
        lv["gap"]["trechos"][2].update(comp=0, bl=0, pv_ligacao=True,
                                       origem=lv["gap"]["trechos"][2]["origem"] + " — poço de ligação à rede "
                                       "executada: o trecho saiu (legenda do projeto: Rede executada); fica o PV")
        r, wb = self.rodar(lv, base=arq)
        g = wb["L. GAP "]
        self.assertEqual((g["X7"].value, g["X8"].value, g["Y8"].value, g["Z8"].value),
                         ("=IF($G7=0.6,1,0)", 0, 0, "=F8*2"))               # só as colunas de PV do trecho 2
        self.assertIn("PV existente", self.origem(r, "L. GAP", "X8"))
        self.assertEqual((g["F9"].value, g["X9"].value), (0, "=IF($G9=0.6,1,0)"))   # ligação: só o PV
        self.assertIn("poço de ligação", self.origem(r, "L. GAP", "F9"))
        r, _ = self.rodar(lv, saida="s2.xlsx")                     # modelo sem colunas de PV: avisa
        self.assertTrue(any("PV 2" in a and "não achou as colunas de PV" in a for a in r["alertas"]), r["alertas"])

    def test_executado_em_obra_nova_vira_item_para_incluir(self):
        from tests.test_montagem_planilha import modelo as modelo_simples
        arq = modelo_simples(self.p)
        wb = openpyxl.load_workbook(arq)
        g = wb["L. GAP "]
        g["X3"], g["X4"], g["Z3"] = "POÇOS DE VISITA", "PVs. p/ TUBOS (und)", "ESCORAMENTO"
        for r in (7, 8, 9):
            g[f"X{r}"] = f'=IF($G{r}=0.6,1,0)'
        wb.save(arq)
        lv = lev(TRES)
        lv["gap"]["trechos"][1].update(comp=0, bl=0, fora_legenda=True, comp_projeto=101.13, pv_fora=True,
                                       origem=lv["gap"]["trechos"][1]["origem"] + " — executada em outro contrato")
        r, wb = self.rodar(lv, base=arq)
        g = wb["L. GAP "]
        self.assertEqual((g["F8"].value, g["X8"].value), (0, 0))
        it = self.item(r, "L. GAP:executado_outro_contrato")
        self.assertEqual((it["valor"], it["decisao"]), (101.13, "a decidir"))
        d = [{"id": "L. GAP:executado_outro_contrato", "decisao": "alterar", "novo_valor": 101.13,
              "justificativa": "é obra nova: o trecho entra", "valor_robo": 101.13}]
        r, wb = self.rodar(lv, base=arq, decisoes=d, saida="s2.xlsx")
        g = wb["L. GAP "]
        self.assertEqual((g["F8"].value, g["X8"].value), (101.13, "=IF($G8=0.6,1,0)"))   # tubo e PV de volta

    def test_incluir_executado_devolve_bocas_de_lobo_e_avisa_ramais(self):
        lv = lev_completo()
        for t in lv["gap"]["trechos"]:
            t["bl"] = 5
        lv["gap"]["trechos"][1].update(comp=0, bl=0, fora_legenda=True, comp_projeto=101.13, bl_projeto=4,
                                       pv_fora=True)
        lv["ramais"]["executada"] = {"n": 3, "m": 41.5}
        r, wb = self.rodar(lv)
        it = self.item(r, "L. GAP:executado_outro_contrato")
        self.assertIn("os 3 ramais (41,50 m) não voltam: lance-os nos itens de ramal", it["descricao"])
        self.assertIn("bocas de lobo", it["descricao"])
        self.assertIn("O tubo volta na proporção do comprimento digitado; as bocas de lobo desses trechos voltam "
                      "todas, qualquer que seja o valor: para incluir só parte, ajuste as bocas de lobo à mão",
                      it["descricao"])
        self.assertEqual(wb["RECUPERAÇÃO "]["C14"].value, "=40/20*30")            # fora: as 30 BL a executar
        d = [{"id": "L. GAP:executado_outro_contrato", "decisao": "alterar", "novo_valor": 101.13,
              "justificativa": "obra nova", "valor_robo": 101.13}]
        r, wb = self.rodar(lv, decisoes=d, saida="s2.xlsx")
        self.assertEqual(wb["L. GAP "]["F8"].value, 101.13)
        self.assertEqual(wb["RECUPERAÇÃO "]["C14"].value, "=40/20*34")            # + 4 BL do trecho incluído
        self.assertTrue(any("soma 14" in a for a in r["alertas"] if a.startswith("Bocas de lobo")), r["alertas"])

    def test_linha_executada_segue_a_recomposicao_da_subrede(self):
        lv = lev_completo()
        t = lv["gap"]["trechos"][2]                                           # PV 3–4: subrede fora do pavimento
        t.update(comp=0, bl=0, fora_legenda=True, comp_projeto=55.77, bl_projeto=0, pv_fora=True,
                 origem=t["origem"] + " — rede que o projeto marca como executada em outro contrato: decidir")
        d = [{"id": "L. GAP:executado_outro_contrato", "decisao": "alterar", "novo_valor": 55.77,
              "justificativa": "obra nova", "valor_robo": 55.77}]
        r, wb = self.rodar(lv, decisoes=d)
        self.assertEqual((wb["L. GAP "]["F9"].value, wb["L. GAP "]["R9"].value), (55.77, 0))   # sem recomposição

    def test_premissa_de_pv_ausente_com_corte(self):
        r, wb = self.rodar()
        g = wb["L. GAP "]
        k = self.linha(g, "RAMAL C/ CORTE (PREMISSA PV AUSENTE)")
        self.assertEqual(g[f"F{k}"].value, 30.0)
        self.assertEqual(g[f"R{k}"].value, f"=ROUND(0.72*F{k},2)")              # com corte: tem recomposição
        self.assertTrue(self.origem(r, "L. GAP", f"F{k}").startswith("premissa declarada —"))
        self.assertIn("PV 9", self.item(r, "L. GAP:ramal_pv_ausente")["descricao"])

    def test_largura_do_projetista_e_premissa(self):
        r, wb = self.rodar()
        g = wb["L. GAP "]
        self.assertEqual((g["R7"].value, g["R8"].value, g["R9"].value), ("=ROUND(1.08*F7,2)", "=ROUND(1.08*F8,2)", 0))
        self.assertEqual(g["R10"].value, "=ROUND(0.72*F10,2)")
        self.assertIn("projetista", self.origem(r, "L. GAP", "R7"))
        r, wb = self.rodar(lev_completo(largura=None, corte_proj=None), saida="s2.xlsx")
        g = wb["L. GAP "]
        self.assertEqual((g["R7"].value, g["R10"].value), ("=ROUND(O7*F7,2)", "=ROUND(O10*F10,2)"))
        for cel in ("R7", "R10"):
            self.assertTrue(self.origem(r, "L. GAP", cel).startswith("premissa declarada —"), cel)

    def test_l_rec_um_segmento_por_solucao(self):
        r, wb = self.rodar()
        x = wb["L. REC."]
        self.assertEqual([(x[f"B{k}"].value, x[f"F{k}"].value, x[f"G{k}"].value) for k in (15, 16)],
                         [(1, 100, 9.0), (2, 200, 9.0)])
        self.assertEqual((x["A17"].value, x["F17"].value), ("TOTAIS", "=ROUND(SUM(F15:F16),2)"))
        self.assertEqual(x["T16"].value, '=IF(B16=2,ROUND(H16*$C$5,2),"")')
        self.assertEqual([x[f"{c}4"].value for c in "CDE"], [0, 0.35, 0.05])
        self.assertEqual([x[f"{c}5"].value for c in "CDE"], [0.03, 0, 0.03])
        self.assertTrue(self.origem(r, "L. REC.", "B15").startswith("sugestão do robô —"))
        self.assertIn("cor 212", self.item(r, "L. REC.:sol_2")["descricao"])

    def test_pav_rec_na_recuperacao(self):
        r, wb = self.rodar()
        x = wb["RECUPERAÇÃO "]
        self.assertEqual((x["B8"].value, x["C8"].value, x["D8"].value, x["C9"].value),
                         ("Pav-Rec Tipo 1", 500.0, 0.03, 0))                     # capa das Diretrizes: 3 cm
        self.assertIn("item 5", self.origem(r, "RECUPERAÇÃO", "D8"))
        self.assertEqual(self.item(r, "RECUPERAÇÃO:espessura_tipo_1")["valor"], 0.03)
        self.assertFalse(any("GAP 4.3" in a for a in r["alertas"] if "herdadas" in a))   # RECUPERAÇÃO não é herdada

    def test_calcada_das_bl_premissa(self):
        r, wb = self.rodar()
        self.assertEqual(wb["RECUPERAÇÃO "]["C14"].value, "=40/20*30")            # 2 m² por BL × 30 BL do quadro
        self.assertTrue(self.origem(r, "RECUPERAÇÃO", "C14").startswith("premissa declarada —"))
        self.assertEqual(self.item(r, "RECUPERAÇÃO:calcada_bl")["valor"], 60.0)

    def test_mesma_obra_nao_mantem_nem_zera(self):
        val = []
        for k, obra in enumerate((JL, "RUA X")):
            r, wb = self.rodar(obra=obra, saida=f"o{k}.xlsx")
            val.append([wb["L. GAP "][c].value for c in ("F7", "F10", "F11")] + [wb["L. REC."]["F15"].value])
        self.assertEqual(val[0], val[1])
        self.assertEqual(val[0], [72.57, "=12.5+7.25", 3.1, 100])

    def test_decididos_com_rs(self):
        r, _ = self.rodar()
        it = self.item(r, "L. GAP:ramal_c")
        self.assertEqual(sorted(it["parciais"]), [("GAP ", "J10"), ("GAP ", "J11")])   # comprimento e recomposição
        saida = [{"id": x["id"]} for x in r["decididos"]]
        M._rs_decididos(r["saida"], r["decididos"], saida, "rs")
        rs = {x["id"]: x["rs"] for x in saida}
        tetos = {x["id"]: x["rs_linhas"] for x in saida}
        self.assertEqual(tetos["L. GAP:ramal_c"], 1200)                           # linhas inteiras que dependem
        total_f = 72.57 + 101.13 + 55.77 + 19.75 + 3.1 + 9 + 4 + 30                # 4.1 = 'L. GAP '!F (soma)
        self.assertAlmostEqual(rs["L. GAP:ramal_c"], 1000 * 19.75 / total_f + 200, 1)   # parte do item
        self.assertEqual(rs["RECUPERAÇÃO:tipo_1"], 30)
        self.assertEqual(rs["GAP:item 4.5"], 14)                                  # herdado do modelo
        self.assertEqual(rs["L. REC.:sol_1"], 166.67)                             # 100 m de 300 m

    def test_parte_do_item_nas_somas(self):
        wf, wv = openpyxl.Workbook(), openpyxl.Workbook()
        for ws, vals in ((wf.active, (10, 30, "=SUM(A1:A2)", "=A3*2", "=IF(B1=1,A1,0)")),
                         (wv.active, (10, 30, 40, 80, 10))):
            ws.title = "L"
            for k, v in enumerate(vals, 1):
                ws[f"A{k}"] = v
        cels = {("L", "A1")}
        self.assertEqual(M._parte(wf, wv, "L", "A4", cels, {}), 0.25)          # soma: pela parcela; produto: inteiro
        self.assertEqual(M._parte(wf, wv, "L", "A5", cels, {}), 1.0)

    def test_retirar_zera_e_registra(self):
        d = [{"id": "L. GAP:ramal_bl_avulsa", "decisao": "retirar", "justificativa": "BL avulsas de outro contrato",
              "servidor": "Fulano", "quando": "2026-11-09T10:00", "rev": 1}]
        r, wb = self.rodar(decisoes=d)
        g = wb["L. GAP "]
        c = self.linha(g, "RAMAL C/ CORTE (BL AVULSAS)")
        self.assertEqual((g[f"F{c}"].value, g[f"F{c + 1}"].value), (0, 0))
        self.assertEqual(g[f"R{c}"].value, f"=ROUND(0.72*F{c},2)")                 # fórmula intacta
        frase = "Decisão do orçamentista em 09/11/2026: retirado — BL avulsas de outro contrato"
        self.assertIn(frase, self.origem(r, "L. GAP", f"F{c}"))
        self.assertTrue(any(frase in str(cel.value) for cel in wb["ORIGEM"]["D"]))
        self.assertIn(frase, wb["GAP "]["L10"].value)                              # memória do item que depende
        self.assertEqual(self.item(r, "L. GAP:ramal_bl_avulsa")["decisao"], "retirar")

    def test_alterar_sem_justificativa_recusa(self):
        with self.assertRaisesRegex(ValueError, "justificativa"):
            self.rodar(decisoes=[{"id": "L. GAP:prof_ramal", "decisao": "alterar", "novo_valor": 1.5}])
        r, wb = self.rodar(decisoes=[{"id": "L. GAP:prof_ramal", "decisao": "alterar", "novo_valor": "1,5",
                                      "justificativa": "sondagem", "quando": "2026-11-09"}])
        self.assertEqual((wb["L. GAP "]["L10"].value, wb["L. GAP "]["M11"].value), (1.5, 1.5))

    def test_decisao_sobrevive_a_revisao_e_volta_quando_muda(self):
        d = [{"id": "L. GAP:ramal_bl_avulsa", "decisao": "retirar", "justificativa": "outro contrato",
              "quando": "2026-11-09", "rev": 1, "valor_robo": 13.0}]
        r1, _ = self.rodar(decisoes=d)
        r2, wb = self.rodar(decisoes=d, base=r1["saida"], saida="r2.xlsx")        # revisão sobre a anterior
        g = wb["L. GAP "]
        c = self.linha(g, "RAMAL C/ CORTE (BL AVULSAS)")
        self.assertEqual(g[f"F{c}"].value, 0)
        self.assertEqual(sum(1 for r in range(1, g.max_row + 1) if g.cell(r, 1).value == "RAMAL C/ CORTE (BL AVULSAS)"), 1)
        self.assertEqual(wb["GAP "]["L10"].value.count("Decisão do orçamentista"), 1)
        r3, wb = self.rodar(lev_completo(bl_c=12.0), decisoes=d, base=r2["saida"], saida="r3.xlsx")   # 13 → 16 m
        self.assertEqual(wb["L. GAP "][f"F{c}"].value, 12.0)
        self.assertEqual(self.item(r3, "L. GAP:ramal_bl_avulsa")["decisao"], "a decidir")
        self.assertTrue(any("mais de 2 %" in a for a in r3["alertas"]))
        self.assertNotIn("Decisão do orçamentista", wb["GAP "]["L10"].value)

    def test_aba_decisoes_fora_do_pdf(self):
        r, wb = self.rodar()
        x = wb["DECISÕES"]
        self.assertEqual(x["A1"].value, "Item")
        linhas = [[c.value for c in row] for row in x.iter_rows(min_row=2)]
        self.assertTrue(all(l[6] == "a decidir" for l in linhas))
        ramal_c = next(l for l in linhas if l[1] == "L. GAP:ramal_c")
        self.assertEqual(ramal_c[5], "=SUM('GAP '!J10,'GAP '!J11)")
        d = self.p / "R1"
        d.mkdir()
        for n in M.PAPEIS:
            (d / f"{n}.xlsx").write_bytes(Path(r["saida"]).read_bytes())
        vistos = []
        with mock.patch("sei_orcamento.exportar_pdf",
                        side_effect=lambda x, s: vistos.append(openpyxl.load_workbook(x).sheetnames) or Path(s)):
            M.pdfs(d)
        self.assertTrue(vistos and all("DECISÕES" not in n and "ORIGEM" not in n for n in vistos))


if __name__ == "__main__":
    unittest.main()
