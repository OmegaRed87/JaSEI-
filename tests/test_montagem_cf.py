"""2026-11-09.5: ajustar_linhas desloca formatação condicional e quebras de página."""
import unittest

import openpyxl
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import PatternFill
from openpyxl.worksheet.pagebreak import Break

import sei_montagem as M


def planilha():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "L"
    cor = PatternFill(bgColor="FFFF0000")
    ws.conditional_formatting.add("C5:C10", CellIsRule(operator="greaterThan", formula=["1"], fill=cor))
    ws.conditional_formatting.add("C20:C25", FormulaRule(formula=["$D20>0"], fill=cor))
    ws.conditional_formatting.add("E8:E16", CellIsRule(operator="lessThan", formula=["0"], fill=cor))
    ws.row_breaks.append(Break(id=15))
    return wb, ws


def cfs(ws):
    return {str(cf.sqref): [r.formula for r in cf.rules] for cf in ws.conditional_formatting}


class TestCF(unittest.TestCase):
    def test_inserir(self):
        wb, ws = planilha()
        M.ajustar_linhas(wb, ws, 12, 3)
        c = cfs(ws)
        self.assertEqual(c["C5:C10"], [["1"]])
        self.assertEqual(c["C23:C28"], [["$D23>0"]])         # fórmula da regra acompanha
        self.assertIn("E8:E19", c)                            # atravessa fim: cresce
        self.assertEqual([b.id for b in ws.row_breaks.brk], [18])

    def test_apagar_volta(self):
        wb, ws = planilha()
        M.ajustar_linhas(wb, ws, 12, 3)
        M.ajustar_linhas(wb, ws, 15, -3)
        self.assertEqual(set(cfs(ws)), {"C5:C10", "C20:C25", "E8:E16"})
        self.assertEqual([b.id for b in ws.row_breaks.brk], [15])

    def test_apagar_remove_o_que_caiu_nas_linhas(self):
        wb, ws = planilha()
        M.ajustar_linhas(wb, ws, 25, -6)                      # apaga 20..25
        self.assertNotIn("C20:C25", cfs(ws))
        self.assertEqual([b.id for b in ws.row_breaks.brk], [15])
        wb, ws = planilha()
        M.ajustar_linhas(wb, ws, 16, -2)                      # apaga 15..16, onde está a quebra
        self.assertEqual(ws.row_breaks.brk, [])
        self.assertIn("C18:C23", cfs(ws))


if __name__ == "__main__":
    unittest.main()
