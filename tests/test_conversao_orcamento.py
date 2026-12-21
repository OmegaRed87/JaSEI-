"""O conversor de orçamento precisa funcionar sem um servidor de escritório em execução."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from openpyxl import Workbook, load_workbook

import sei_conversao_orcamento as calc
import sei_montagem as M


class TestConversao(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix='orçamento com espaços ')
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.arq = self.pasta / 'orçamento #1.xlsx'
        self.destino = self.pasta / 'destino'
        self.destino.mkdir()
        wb = Workbook()
        wb.active['A1'] = 4
        wb.active['A2'] = '=A1*5'
        wb.save(self.arq)
        wb.close()

    def test_sem_resultado_anterior_nao_e_reutilizado(self):
        original = self.arq.read_bytes()
        anterior = self.destino / self.arq.name
        anterior.write_bytes(original)
        with self.assertRaisesRegex(RuntimeError, "saída 0"):
            calc.converter_xlsx(self.arq, self.destino, executar=Mock(return_value=Mock(returncode=0)))
        self.assertEqual(anterior.read_bytes(), original)
        self.assertEqual(list(self.destino.iterdir()), [anterior])

    def test_recusa_mesmo_destino(self):
        with self.assertRaises(ValueError):
            calc.converter_xlsx(self.arq, self.pasta)

    def test_pdf_incompleto_nao_substitui_anterior(self):
        destino = self.destino / "emitido.pdf"
        destino.write_bytes(b"anterior")

        def exportar(cmd, **opcoes):
            gerado = Path(cmd[cmd.index("--outdir") + 1]) / self.arq.with_suffix(".pdf").name
            gerado.write_bytes(b"%PDF-1.7\n")
            return Mock(returncode=0)

        with self.assertRaises(RuntimeError):
            calc.exportar_pdf(self.arq, destino, executar=exportar)
        self.assertEqual(destino.read_bytes(), b"anterior")

    def test_exporta_pdf_local_com_outro_nome(self):
        if not calc._biblioteca():
            self.skipTest("LibreOfficeKit não instalado")
        import sei_orcamento
        destino = self.destino / "outra pasta" / "Orçamento R01.pdf"
        self.assertEqual(sei_orcamento.exportar_pdf(self.arq, destino), destino)
        self.assertTrue(calc._validar(destino))
        self.assertEqual(list(destino.parent.iterdir()), [destino])

    def test_nao_aceita_zip_corrompido(self):
        def quebrado(cmd, **opcoes):
            (Path(cmd[cmd.index('--outdir')+1]) / self.arq.name).write_bytes(b'PK')
            return Mock(returncode=0)
        with self.assertRaises(RuntimeError):
            calc.converter_xlsx(self.arq, self.destino, executar=quebrado)
        self.assertFalse(list(self.destino.iterdir()))

    def test_kit_com_perfil_proprio_e_formula_real(self):
        if not calc._biblioteca():
            self.skipTest('LibreOfficeKit não instalado')
        comandos = []
        def executar(cmd, **opcoes):
            from sei_arquivo import rodar_em_grupo
            comandos.append(cmd)
            if 'soffice' in cmd:
                return Mock(returncode=1)
            return rodar_em_grupo(cmd, **opcoes)
        with patch.object(M, "rodar_em_grupo", side_effect=executar):
            saida = M.recalcular(self.arq)
        self.assertEqual(len(comandos), 2)
        self.assertEqual(load_workbook(saida, data_only=True).active['A2'].value, 20)
        self.assertEqual(load_workbook(saida).active['A2'].data_type, 'f')
        self.assertFalse(load_workbook(self.arq, data_only=True).active['A2'].value)
        self.assertEqual(list(saida.parent.iterdir()), [saida])
