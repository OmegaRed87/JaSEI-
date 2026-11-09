import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sei_afastamentos as A
import sei_dom
import sei_tabelas


class AfastamentosTests(unittest.TestCase):
    def test_manual_preservado_quando_leitura_falha(self):
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "_afastamentos.json"
            with patch.object(A, "ARQ", arq):
                A.gravar_estado({"processos": {"26.1": {"numero": "26.1", "manual": {"servidor": "Ana"}},
                                               "26.2": {"numero": "26.2", "manual": {}}}, "avisos": []})
                with patch.object(A.R, "pastas_da_caixa", return_value=[Path("x")]), \
                     patch.object(A, "ler_processo", side_effect=ValueError("json meio gravado")):
                    A.atualizar()
                procs = A.ler_estado()["processos"]
        self.assertEqual({"servidor": "Ana"}, procs["26.1"]["manual"])
        self.assertNotIn("26.2", procs)

    def test_retorno_e_dias_uteis_respeitam_feriado(self):
        self.assertEqual(date(2026, 5, 4), A.retorno({"fim": date(2026, 4, 30)}))     # 1/5 sexta, feriado
        self.assertEqual(0, A.dias_uteis(date(2026, 4, 21), date(2026, 4, 21)))      # Tiradentes


class DomTests(unittest.TestCase):
    def test_29_fev_nao_levanta(self):
        self.assertIsNone(sei_dom.data_do_texto("29/02", hoje=date(2026, 1, 10)))


class TabelasTests(unittest.TestCase):
    def test_recusa_zip_que_descompacta_demais(self):
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "a.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("a.txt", "x")
            falso = SimpleNamespace(file_size=3 * 1024 ** 3)
            with patch.object(zipfile.ZipFile, "infolist", return_value=[falso]):
                with self.assertRaises(IOError):
                    sei_tabelas.extrair(str(z), str(Path(d) / "saida"))
            self.assertEqual([], list((Path(d) / "saida").iterdir()))

    def test_nome_vindo_do_site_vira_basename(self):
        destinos = []
        dados = {"infra": [(1, None, "2026-01", "http://x/..%2F..%2Fa.zip")]}
        with patch.object(sei_tabelas, "descobrir_goinfra", return_value=dados), \
             patch.object(sei_tabelas, "baixar", side_effect=lambda u, dest: destinos.append(dest) or {}):
            sei_tabelas.baixar_goinfra("/tmp/raiz")
        self.assertEqual("/tmp/raiz/goinfra/infra/T1/a.zip", destinos[0])


if __name__ == "__main__":
    unittest.main()
