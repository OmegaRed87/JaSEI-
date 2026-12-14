import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

import sei_planilha as SP
import jasei.usuarios as US


def linha(numero, matricula, pedido, prioridade="média", dias=10):
    return {"Processo": numero, "_matricula": matricula, "Pedido (em poucas palavras)": pedido, "_assunto": "",
            "_pedido": "", "Classificação": "", "Prioridade": prioridade, "_dias": dias}


class DemandasTests(unittest.TestCase):
    def test_uma_coluna_por_servidor_com_o_servico(self):
        linhas = [linha("1", "m1", "Drenagem da Rua 1"), linha("2", "m1", "Urgente", "alta"),
                  linha("3", "m2", "Praça"), linha("4", "", "Sem dono")]
        equipe = {"m1": {"especialidade": "Drenagem"}, "m2": {}, "m3": {"especialidade": "Vaga"}}
        with TemporaryDirectory() as tmp:
            destino = Path(tmp) / "d.xlsx"
            SP.planilha_demandas(linhas, equipe, {"m1": "Ana", "m2": "Beto"}, "GEREST", datetime(2026, 12, 14), destino)
            ws = load_workbook(destino).active
            self.assertEqual([c.value for c in ws[1]], ["Ana", "Beto", "m3", "Sem responsável"])
            self.assertEqual(ws["A2"].value, "Drenagem · 2")
            self.assertEqual(ws["A3"].value, "2 · Urgente")            # alta primeiro
            self.assertEqual(ws["A4"].value, "1 · Drenagem da Rua 1")
            self.assertEqual(ws["D3"].value, "4 · Sem dono")

    def test_so_chefia_da_caixa_ve(self):
        cadastro = {"usuarios": {"5": {"nivel": "servidor"}, "6": {"nivel": "gerente"}}}
        with patch.object(US, "ler_usuarios", return_value=cadastro), \
                patch.object(US, "caixas_da_lotacao", return_value={"GEREST"}):
            self.assertFalse(US.pode_ver_demandas(5, "GEREST"))
            self.assertTrue(US.pode_ver_demandas(6, "GEREST"))
            self.assertFalse(US.pode_ver_demandas(6, "GERCON"))


if __name__ == "__main__":
    unittest.main()
