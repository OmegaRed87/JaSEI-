"""Preenchimento da planilha-modelo da GERCON (sei_montagem.preencher): só as células de entrada das abas de
levantamento, linhas inseridas/apagadas sem quebrar fórmulas, abas ORIGEM e DIVERGÊNCIAS, texto herdado.
A pasta sintética imita a 'L. GAP ' e o RESUMO da João Leite R07."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_montagem as M

CAB = {"A": "Trecho", "F": "Comp. (m)", "G": "Seção                             (Ø m)",
       "H": "Tipo (simples ou dupla)", "I": "Classificação Tubo", "J": "Diam. Externo (m)",
       "L": "Prof. PV Mont             (m)", "M": "Prof. PV Jus             (m)", "N": "Prof. Galeria      H (m)",
       "O": "Largura fundo Vala (m)", "P": "Volume                 Escavação (m³)"}


def linha_trecho(ws, r, a, b, comp, prof_formula=False):
    for c, v in zip("ABCDE", ["PV", a, "-", "PV", b]):
        ws[f"{c}{r}"] = v
    ws[f"F{r}"], ws[f"G{r}"], ws[f"H{r}"], ws[f"I{r}"] = comp, 0.6, "simples", "PA1"
    ws[f"J{r}"] = f"=+G{r}*1.2"
    ws[f"L{r}"], ws[f"M{r}"] = ("=RESUMO!A1+0", "=RESUMO!A1+0") if prof_formula else (1.8, 1.8)
    ws[f"N{r}"] = f"=(L{r}+M{r})/2"
    ws[f"O{r}"] = 2.8
    ws[f"P{r}"] = f"=ROUND(N{r}*O{r}*F{r},2)"


def modelo(pasta, prof_formula=False, dois_blocos=False, ultima_especial=False, ramal=False, sem_comp=False):
    wb = openpyxl.Workbook()
    rs = wb.active
    rs.title = "RESUMO"
    rs["K19"] = "LOCAL: AV. JOÃO LEITE - SETOR SANTA GENOVEVA - GOIÂNIA"
    ws = wb.create_sheet("L. GAP ")
    ws["A1"] = "=RESUMO!K19"
    for c, v in CAB.items():
        ws[f"{c}4"] = v
    ws["A6"] = "REDE 01"
    for i, (a, b, comp) in enumerate([("1", "2", 126.2), ("2", "3", 74.34), ("3", "4", 74.39)]):
        linha_trecho(ws, 7 + i, a, b, comp, prof_formula)
    fim = 9
    if ultima_especial:                                   # última linha tripla: largura por fórmula (R07 linha 36)
        ws["O9"] = '=+IF(H9="simples",(1.5*J9),(1.5*J9*3))'
    if ramal:
        ws["A10"], ws["F10"], ws["G10"], ws["H10"], ws["O10"] = "RAMAL C/ CORTE", 50.0, 0.4, "Simples", 2.8
        ws["P10"] = "=ROUND(O10*F10,2)"
        fim = 10
    if dois_blocos:
        ws["A10"] = "REDE 02"
        for i, (a, b, comp) in enumerate([("1", "2", 72.57), ("2", "3", 101.13)]):
            linha_trecho(ws, 11 + i, a, b, comp)
        fim = 12
    if sem_comp:
        for r in range(7, fim + 1):
            if isinstance(ws[f"F{r}"].value, (int, float)):
                ws[f"F{r}"] = 0
    tot = fim + 1
    ws[f"A{tot}"] = "TOTAIS"
    ws[f"F{tot}"] = f"=SUM(F7:F{fim})"
    ws[f"P{tot}"] = f"=SUM(P6:P{fim})"
    g = wb.create_sheet("GAP ")
    g["C3"] = "=RESUMO!$K$19"
    g["G12"] = f"=ROUND(('L. GAP '!P{tot})*0.01,2)"
    g["G13"] = f"=ROUND('L. GAP '!F{tot}*1,2)"
    p = wb.create_sheet("PAV JOÃO LEITE ")
    p["D2"] = "PAVIMENTAÇÃO AV. JOÃO LEITE"
    arq = Path(pasta) / "modelo.xlsx"
    wb.save(arq)
    return arq


def lev(trechos, rede="1", divergencias=None):
    ts = [{"rede": rede, "de": f"PV {a}", "para": f"PV {b}", "comp": c, "secao": 0.6, "tipo": "simples",
           "classe": "PA1", "material": "PEAD", "prof_mont": 1.0, "prof_jus": 1.25,
           "origem": f"GAP_REDE {rede}.xlsx, aba Planilha de Cálculo, linha {11 + i}"}
          for i, (a, b, c) in enumerate(trechos)]
    return {"gap": {"trechos": ts}, "pav": {"trechos": [], "areas": []},
            "divergencias": divergencias or [], "sem_medida": [], "arquivos": []}


TRES = [("1", "2", 72.57), ("2", "3", 101.13), ("3", "4", 55.77)]


class TestPreencher(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, trechos, **kw):
        r = M.preencher(modelo(self.p, **{k: v for k, v in kw.items()
                                          if k in ("prof_formula", "dois_blocos", "ultima_especial", "ramal", "sem_comp")}),
                        kw.get("lev") or lev(trechos), self.p / "saida.xlsx", obra="RUA X - SETOR Y", regime="onerado")
        return r, openpyxl.load_workbook(r["saida"])

    def test_preenche_entradas(self):
        r, wb = self.rodar(TRES)
        ws = wb["L. GAP "]
        self.assertEqual([ws[f"F{k}"].value for k in (7, 8, 9)], [72.57, 101.13, 55.77])
        self.assertEqual((ws["A7"].value, ws["B7"].value, ws["D7"].value, ws["E7"].value), ("PV", "1", "PV", "2"))
        self.assertEqual(ws["I7"].value, "POLIETILENO")
        self.assertEqual((ws["L7"].value, ws["M7"].value), (1.0, 1.25))
        self.assertEqual(ws["J7"].value, "=+G7*1.2")
        self.assertEqual(ws["O7"].value, "=ROUND(1.5*J7,2)")         # largura das Diretrizes (1,5 × Dext)

    def test_mais_trechos_que_o_modelo(self):
        r, wb = self.rodar(TRES + [("4", "5", 10.0), ("5", "6", 20.0)])
        ws = wb["L. GAP "]
        self.assertEqual(ws["F11"].value, 20.0)
        self.assertEqual(ws["J11"].value, "=+G11*1.2")
        self.assertEqual(ws["A12"].value, "TOTAIS")
        self.assertEqual(ws["F12"].value, "=SUM(F7:F11)")
        self.assertEqual(wb["GAP "]["G12"].value, "=ROUND(('L. GAP '!P12)*0.01,2)")
        self.assertEqual(wb["GAP "]["G13"].value, "=ROUND('L. GAP '!F12*1,2)")

    def test_menos_trechos(self):
        r, wb = self.rodar(TRES[:2])
        ws = wb["L. GAP "]
        self.assertEqual(ws["A9"].value, "TOTAIS")
        self.assertEqual(ws["F9"].value, "=SUM(F7:F8)")
        self.assertEqual(wb["GAP "]["G12"].value, "=ROUND(('L. GAP '!P9)*0.01,2)")

    def test_nao_escreve_sobre_formula(self):
        r, wb = self.rodar(TRES, prof_formula=True)
        self.assertEqual(wb["L. GAP "]["L7"].value, "=RESUMO!A1+0")
        self.assertTrue(any("fórmula" in a for a in r["alertas"]))

    def test_aba_com_espaco_no_nome(self):
        wb = openpyxl.load_workbook(modelo(self.p))
        self.assertEqual(M.aba(wb, "L. GAP").title, "L. GAP ")
        self.assertIsNone(M.aba(wb, "L. XYZ"))

    def test_texto_herdado(self):
        r, wb = self.rodar(TRES)
        self.assertEqual(wb["RESUMO"]["K19"].value, "LOCAL: RUA X - SETOR Y")
        self.assertTrue(any("JOÃO LEITE" in a and "PAV JOÃO LEITE" in a for a in r["alertas"]))

    def test_abas_origem_divergencias(self):
        div = [{"item": "Trecho PV 1–PV 2", "robo": 72.6, "projetista": 72.57, "dif": 0.03, "dif_pct": 0.04,
                "onde": "DWG", "tipo": "comprimento"}]
        r, wb = self.rodar(None, lev=lev(TRES, divergencias=div))
        o, d = wb["ORIGEM"], wb["DIVERGÊNCIAS"]
        self.assertGreaterEqual(o.max_row - 1, 3 * 6)                 # 3 trechos × (A,B,D,E,F,G,H,I,L,M) ao menos
        self.assertTrue(any("linha 11" in str(c.value) for c in o["D"]))
        self.assertEqual(d.max_row, 2)
        self.assertEqual(d["A2"].value, "Trecho PV 1–PV 2")

    def test_rede_casada_pelo_conteudo(self):
        # quadro "Rede 1" com os trechos do bloco REDE 02 do modelo (como na João Leite)
        r, wb = self.rodar(None, dois_blocos=True, lev=lev([("1", "2", 72.57), ("2", "3", 101.13)], rede="1"))
        ws = wb["L. GAP "]
        self.assertEqual([ws["F11"].value, ws["F12"].value], [72.57, 101.13])
        self.assertEqual([ws[f"F{k}"].value for k in (7, 8, 9)], [0, 0, 0])   # REDE 01 do modelo: sem origem
        self.assertEqual(ws["J7"].value, "=+G7*1.2")
        self.assertTrue(any("REDE 01" in a and "zerad" in a for a in r["alertas"]))

    def test_bloco_casado_pelos_pvs_sem_comprimento(self):
        # teste cego da João Leite: comprimentos do modelo zerados, só os nomes dos PVs dizem qual é o bloco
        trechos = [("1", "2", 72.57), ("2", "3", 101.13)]
        r, wb = self.rodar(None, dois_blocos=True, sem_comp=True, lev=lev(trechos))
        self.assertEqual([wb["L. GAP "]["F11"].value, wb["L. GAP "]["F12"].value], [72.57, 101.13])

    def test_linhas_novas_copiam_a_primeira_linha_do_bloco(self):
        r, wb = self.rodar(TRES + [("4", "5", 10.0), ("5", "6", 20.0)], ultima_especial=True)
        ws = wb["L. GAP "]
        self.assertEqual([ws[f"O{k}"].value for k in (10, 11)], ["=ROUND(1.5*J10,2)", "=ROUND(1.5*J11,2)"])
        self.assertEqual(ws["P11"].value, "=ROUND(((L11+M11)/2*O11+(L11^2+M11^2)/6)*F11,2)")   # talude 3:1

    def test_ramais_sem_levantamento_ficam_como_premissa(self):
        # 2026-11-09: o robô não zera sozinho; sem ramais no levantamento, o do modelo fica declarado e vai a DECISÕES
        r, wb = self.rodar(TRES, ramal=True)
        self.assertEqual(wb["L. GAP "]["F10"].value, 50.0)
        e = next(e for e in r["escritas"] if e["celula"] == "F10")
        self.assertTrue(e["origem"].startswith("premissa declarada —"))
        self.assertIn("L. GAP:ramal c/ corte", [x["id"] for x in r["decididos"]])

    def test_area_de_impressao_acompanha_as_linhas(self):
        m = modelo(self.p)
        wb = openpyxl.load_workbook(m)
        wb["L. GAP "].print_area = "A1:P10"
        wb.save(m)
        r = M.preencher(m, lev(TRES + [("4", "5", 10.0), ("5", "6", 20.0)]), self.p / "s.xlsx", "RUA X", "onerado")
        self.assertIn("$P$12", openpyxl.load_workbook(r["saida"])["L. GAP "].print_area)


if __name__ == "__main__":
    unittest.main()


class TrabalhandoAgoraTests(unittest.TestCase):
    """10/12/2026: RH e fora da matéria não entram; sem andamento, o mais urgente."""

    def test_rh_fora_e_prioridade(self):
        import sei_planilha as SP
        self.assertTrue(SP.fora_do_trabalho({"Pedido (em poucas palavras)": "Reprogramação de férias de servidor"}))
        self.assertTrue(SP.fora_do_trabalho({"Classificação": "Não é competência da unidade (encaminhar)"}))
        self.assertFalse(SP.fora_do_trabalho({"Pedido (em poucas palavras)": "Orçamento da obra do CMEI"}))
        self.assertLess(SP.ordem_prioridade({"Prioridade": "alta — prazo"}), SP.ordem_prioridade({"Prioridade": "baixa"}))


class ComDistribuicaoTests(unittest.TestCase):
    """11/12/2026: troca gravada pelo robô depois da coleta vale sobre o responsável antigo."""

    def test_troca_mais_nova_que_a_coleta_vence(self):
        import tempfile, json
        from pathlib import Path
        from unittest.mock import patch
        import sei_planilha as SP
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "r.json"
            arq.write_text(json.dumps({"atribuicao_aplicada": {"valor": "m2", "em": "2026-12-11T06:40:00"}}))
            with patch("sei_resumo.arquivo_distribuicao", return_value=arq):
                novo = SP.com_distribuicao({"numero": "1", "coletado_em": "2026-12-11T02:00:00", "atribuido_a": "m1"})
                velho = SP.com_distribuicao({"numero": "1", "coletado_em": "2026-12-11T08:00:00", "atribuido_a": "m1"})
        self.assertEqual(novo["atribuido_a"], "m2")
        self.assertEqual(velho["atribuido_a"], "m1")


class JudicialTests(unittest.TestCase):
    """11/12/2026: aba Judiciais; menção de passagem ao MP no pedido não basta."""

    def test_deteccao_e_orgao(self):
        import sei_planilha as SP
        mp = SP.info_judicial({}, {"pedido": "Interessado: a 7ª Promotoria de Justiça de Goiânia pede informações. Chefia: informar.",
                                   "prazo_externo": {"prazo": "2026-12-20"}})
        self.assertEqual(mp["orgao"], "7ª Promotoria de Justiça de Goiânia")
        self.assertEqual(f"{mp['prazo']:%d/%m/%Y}", "20/12/2026")
        self.assertIsNotNone(SP.info_judicial({"tipo": "Cumprimento de Decisão Judicial"}, {}))
        self.assertIsNone(SP.info_judicial({}, {"pedido": "Chefia: orçar a obra que o Ministério Público acompanha."}))


class PedidoSemResumoTests(unittest.TestCase):
    """11/12/2026: sem pedido curto, a coluna Pedido mostra tipo e especificação do SEI (só fora do modo restrito)."""

    def test_fallback_no_codigo(self):
        import inspect, sei_planilha as SP
        fonte = inspect.getsource(SP.main)
        self.assertIn('l["Pedido (em poucas palavras)"] or l.get("_assunto", "")', fonte)
        self.assertLess(fonte.index('l["_assunto"] = ""'), fonte.index('or l.get("_assunto", "")'))
