"""Premissas do orçamento pelas Diretrizes municipais (Task 8): vala do tronco com fundo 1,5 × Dext e talude 3:1."""
import math
import re
import tempfile
import unittest
from pathlib import Path

import openpyxl

import sei_montagem as M
from tests.test_montagem_planilha import TRES, lev, modelo


def avaliar(f, valores):
    """Valor de uma fórmula simples da L. GAP (ROUND, + - * / ^) com as células dadas."""
    expr = re.sub(r"\$?([A-Z]{1,2})\$?(\d+)", lambda m: repr(valores[m[1] + m[2]]), f[1:])
    return eval(expr.replace("^", "**").replace("ROUND", "round"), {"__builtins__": {}, "round": round})  # noqa: S307


def valor(ws, ref):
    """Valor da célula da planilha gravada, calculando as fórmulas (ROUND, IF, PI, comparação de texto sem caixa)."""
    v = ws[ref].value
    if isinstance(v, str) and v.startswith("="):
        expr = re.sub(r'"([^"]*)"', lambda m: repr(m[1].lower()), v[1:])
        expr = re.sub(r"\$?([A-Z]{1,2})\$?(\d+)", lambda m: repr(valor(ws, m[1] + m[2])), expr)
        expr = re.sub(r"(?<![<>!=])=(?!=)", "==", expr.replace("^", "**"))
        return eval(expr, {"__builtins__": {}, "ROUND": round, "PI": lambda: math.pi,  # noqa: S307
                           "IF": lambda c, a, b: a if c else b})
    return v.lower() if isinstance(v, str) else v or 0


class TestValaTronco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, lv, info=None, arq=None):
        r = M.preencher(arq or modelo(self.p), lv, self.p / "saida.xlsx", obra="RUA X - SETOR Y", regime="onerado",
                        info=info)
        return r, openpyxl.load_workbook(r["saida"])

    def test_fundo_e_talude_da_diretriz(self):
        r, wb = self.rodar(lev(TRES))
        ws = wb["L. GAP "]
        self.assertEqual(ws["O7"].value, "=ROUND(1.5*J7,2)")
        self.assertEqual(ws["P7"].value, "=ROUND(((L7+M7)/2*O7+(L7^2+M7^2)/6)*F7,2)")
        orig = {(e["celula"]): e["origem"] for e in r["escritas"]}
        self.assertIn("item 5.3", orig["O7"])
        self.assertIn("talude", orig["P7"])
        self.assertIn("método das seções médias (escolha do robô, igual ao quadro do projetista)", orig["P7"])
        ids = {d["id"]: d for d in r["decididos"]}
        self.assertIn("Diretrizes", ids["L. GAP:vala_tronco"]["descricao"])
        self.assertIn("valor único de fundo em todos os trechos e mantém o talude",
                      ids["L. GAP:vala_tronco"]["descricao"])
        self.assertEqual(ids["L. GAP:vala_tronco"]["valor"], 1.08)               # 1,5 × 1,2 × 0,60

    def test_conferencia_da_diretriz(self):
        """Ø 0,60 (Dext 0,72), H = 2,0 m: 3,49 m³/m de escavação e 3,09 m³/m de reaterro (item 5.3)."""
        o = avaliar("=ROUND(1.5*J7,2)", {"J7": 0.72})
        esc = avaliar("=ROUND(((L7+M7)/2*O7+(L7^2+M7^2)/6)*F7,2)", {"L7": 2.0, "M7": 2.0, "O7": o, "F7": 1.0})
        self.assertEqual(esc, 3.49)
        sem_round = avaliar("=((L7+M7)/2*O7+(L7^2+M7^2)/6)*F7", {"L7": 2.0, "M7": 2.0, "O7": o, "F7": 1.0})
        self.assertEqual(round(sem_round - 0.785 * 0.72 ** 2, 2), 3.09)   # reaterro = escavação − 0,785·Dext²

    def test_media_das_secoes_nas_pontas(self):
        """Profundidades diferentes nas pontas: média das seções St (como o quadro do projetista da João Leite)."""
        st = lambda h: 1.5 * 0.72 * h + h * h / 3
        esc = avaliar("=ROUND(((L7+M7)/2*O7+(L7^2+M7^2)/6)*F7,2)", {"L7": 1.0, "M7": 1.25, "O7": 1.08, "F7": 72.57})
        self.assertAlmostEqual(esc, round((st(1.0) + st(1.25)) / 2 * 72.57, 2), places=2)
        self.assertAlmostEqual(esc, 119.17, places=1)             # VOLUME DE ESCAVAÇÃO do projetista (linha 11)

    def test_rede_dupla_fica_com_o_modelo(self):
        lv = lev(TRES)
        lv["gap"]["trechos"][2]["tipo"] = "dupla"
        r, wb = self.rodar(lv)
        ws = wb["L. GAP "]
        self.assertEqual(ws["O9"].value, 2.8)
        self.assertEqual(ws["P9"].value, "=ROUND(N9*O9*F9,2)")
        ids = {d["id"] for d in r["decididos"]}
        self.assertIn("L. GAP:vala_tronco_multipla", ids)
        self.assertEqual(ws["O7"].value, "=ROUND(1.5*J7,2)")

    def test_largura_informada_vale_mais(self):
        r, wb = self.rodar(lev(TRES), info={"largura_vala": 1.2})
        ws = wb["L. GAP "]
        self.assertEqual(ws["O7"].value, 1.2)
        self.assertEqual(ws["P7"].value, "=ROUND(N7*O7*F7,2)")

    def test_revisao_sobre_a_planilha_do_robo(self):
        self.rodar(lev(TRES))
        copia = self.p / "base.xlsx"
        (self.p / "saida.xlsx").rename(copia)
        r, wb = self.rodar(lev(TRES), arq=copia)
        self.assertEqual(wb["L. GAP "]["O7"].value, "=ROUND(1.5*J7,2)")
        self.assertIn("L. GAP:vala_tronco", {d["id"] for d in r["decididos"]})

    def test_decisao_alterar_troca_so_o_fundo(self):
        r0, _ = self.rodar(lev(TRES))
        v = next(d["valor"] for d in r0["decididos"] if d["id"] == "L. GAP:vala_tronco")
        dec = [{"id": "L. GAP:vala_tronco", "decisao": "alterar", "novo_valor": 2.8, "justificativa": "solo mole",
                "valor_robo": v}]
        r = M.preencher(modelo(self.p), lev(TRES), self.p / "s2.xlsx", obra="RUA X", regime="onerado", decisoes=dec)
        ws = openpyxl.load_workbook(r["saida"])["L. GAP "]
        self.assertEqual(ws["O7"].value, 2.8)
        self.assertIn("^2", ws["P7"].value)


class TestValaRamal(unittest.TestCase):
    """Ramais: 0,90 m³/m (Ø 0,40) e 1,62 m³/m (Ø 0,60) de escavação (Diretrizes de Execução 2010, item 17.3-II)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, lv, arq=None, decisoes=None):
        from tests.test_montagem_decisoes import modelo as modelo_completo
        r = M.preencher(arq or modelo_completo(self.p), lv, self.p / "s.xlsx", obra="RUA X", regime="onerado",
                        decisoes=decisoes)
        return r, openpyxl.load_workbook(r["saida"])

    def test_largura_que_da_o_volume_da_diretriz(self):
        from tests.test_montagem_decisoes import lev_completo
        r, wb = self.rodar(lev_completo())
        g = wb["L. GAP "]
        linha = next(k for k in range(1, g.max_row + 1) if g.cell(k, 1).value == "RAMAL C/ CORTE")
        o = g[f"O{linha}"].value
        self.assertEqual(o, f"=IF(L{linha}+M{linha}>0,0.9*2/(L{linha}+M{linha}),0)")
        # colunas K e Q a V do modelo R07 da GERCON (o modelo sintético só tem até T): tubo, base e reaterro
        for k in (linha, linha + 1):
            g[f"K{k}"] = f'=IF(H{k}="simples",PI()*(J{k}/2)^2,PI()*((J{k}/2)^2)*3)'
            g[f"Q{k}"], g[f"U{k}"], g[f"V{k}"] = f"=ROUND(K{k}*F{k},2)", f"=+T{k}+Q{k}", f"=+P{k}-U{k}"
        g[f"R{linha}"], g[f"S{linha}"] = f"=ROUND(O{linha}*F{linha},2)", 0.35
        for k in (linha, linha + 1):                                      # P da planilha = 0,90 m³/m
            self.assertAlmostEqual(valor(g, f"P{k}") / valor(g, f"F{k}"), 0.90, places=2)
        self.assertEqual(g.cell(linha + 1, 1).value, "RAMAL S/ CORTE")   # sem corte: reaterro 0,72 m³/m
        self.assertAlmostEqual(valor(g, f"V{linha + 1}") / valor(g, f"F{linha + 1}"), 0.72, places=2)
        # com corte o modelo desconta também a base da recomposição (0,35 m × largura): 0,467 m³/m
        self.assertAlmostEqual(valor(g, f"V{linha}") / valor(g, f"F{linha}"), 0.467, places=2)
        it = next(x for x in r["decididos"] if x["id"] == "L. GAP:vala_ramal")
        self.assertEqual(it["valor"], 0.72)
        self.assertIn("17.3-II", it["origem"])

    def test_diametro_fora_da_diretriz_fica_com_o_modelo(self):
        from tests.test_montagem_decisoes import lev_completo
        lv = lev_completo()
        lv["ramais"]["largura_recomposicao"]["tubo"] = 0.5
        r, wb = self.rodar(lv)
        g = wb["L. GAP "]
        linha = next(k for k in range(1, g.max_row + 1) if g.cell(k, 1).value == "RAMAL C/ CORTE")
        self.assertEqual(g[f"O{linha}"].value, 2.8)
        self.assertTrue(next(x for x in r["decididos"] if x["id"] == "L. GAP:vala_ramal")["origem"]
                        .startswith(M.PREMISSA))

    def test_tabela_da_diretriz(self):
        self.assertEqual(M.RAMAL_DIRETRIZ, {0.4: (0.90, 0.72), 0.6: (1.62, 1.21)})
        for d, (esc, reat) in M.RAMAL_DIRETRIZ.items():                  # reaterro = escavação − 0,785·Dext²
            self.assertAlmostEqual(esc - 0.785 * (1.2 * d) ** 2, reat, places=2)


class TestCapaRecomposicao(unittest.TestCase):
    """CBUQ da recomposição sobre a vala: 3 cm (Execução 2010, item 5; padrão SEINFRA 2022), salvo o projeto."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def rodar(self, lv):
        from tests.test_montagem_decisoes import modelo as modelo_completo
        r = M.preencher(modelo_completo(self.p), lv, self.p / "s.xlsx", obra="RUA X", regime="onerado")
        return r, openpyxl.load_workbook(r["saida"])["RECUPERAÇÃO "]

    def test_tres_centimetros(self):
        from tests.test_montagem_decisoes import lev_completo
        r, x = self.rodar(lev_completo())
        self.assertEqual(x["D8"].value, 0.03)
        orig = next(e["origem"] for e in r["escritas"] if e["aba"].strip() == "RECUPERAÇÃO" and e["celula"] == "D8")
        self.assertTrue(orig.startswith("padrão SEINFRA 2022"), orig)    # a fonte dos 3 cm
        self.assertIn("item 5: espessura mínima de 3,00 cm de CBUQ do pavimento novo", orig)
        self.assertIn("SEINFRA-PADRÃO-RECUP_PAV-2022.dwg", orig)
        self.assertIn("0.035", orig)                                       # o valor do modelo fica registrado

    def test_espessura_do_projeto_vale_mais(self):
        from tests.test_montagem_decisoes import lev_completo
        lv = lev_completo()
        lv["recuperacao"]["pav_rec"]["tipos"]["1"].update(espessura=0.05, origem_espessura="DWG PAV.dwg, nota X")
        r, x = self.rodar(lv)
        self.assertEqual(x["D8"].value, 0.05)
        self.assertIn("nota X", next(e["origem"] for e in r["escritas"] if e["celula"] == "D8"
                                     and e["aba"].strip() == "RECUPERAÇÃO"))

    def test_base_igual_ao_padrao_2022(self):
        from tests.test_montagem_decisoes import lev_completo
        r, _ = self.rodar(lev_completo())
        orig = [e["origem"] for e in r["escritas"] if e.get("item") == "L. GAP:base_recomposicao"]
        self.assertTrue(orig and all("base 19 cm + sub-base 16 cm" in o for o in orig))


if __name__ == "__main__":
    unittest.main()
