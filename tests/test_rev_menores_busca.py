"""Correções menores: gravação atômica com nome único, ant_parcial, procurar por número curto, analise_de tolerante."""
import json
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import sei_busca


class GravarConcorrente(unittest.TestCase):
    def test_threads_no_mesmo_arquivo(self):
        with tempfile.TemporaryDirectory() as t:
            arq = Path(t) / "indice.json"
            textos = [json.dumps({"i": i, "x": "a" * 200000}) for i in range(8)]
            erros = []
            barreira = threading.Barrier(8)

            def f(txt):
                barreira.wait()
                try:
                    for _ in range(20):
                        sei_busca._gravar(arq, txt)
                except Exception as e:  # noqa: BLE001
                    erros.append(e)
            ths = [threading.Thread(target=f, args=(x,)) for x in textos]
            [th.start() for th in ths]
            [th.join() for th in ths]
            self.assertEqual(erros, [])
            self.assertIn(arq.read_text(encoding="utf-8"), textos)
            json.loads(arq.read_text(encoding="utf-8"))


class AntParcial(unittest.TestCase):
    def test_anterior_comeca_antes_da_cobertura(self):
        import sei_relatorio_periodo as P
        S = mock.MagicMock()
        S.inicio_da_cobertura.return_value = date(2026, 10, 5)
        S.ler_tudo.return_value = ([], [], [], {})
        S.serie_da_caixa.return_value = []
        S.situacao_gerencial.return_value = ("estável", [])
        S.metricas.return_value = type("M", (dict,), {"__missing__": lambda self, k: []})()
        with mock.patch.object(P, "S", S), mock.patch.object(P, "R", mock.MagicMock()):
            d = P.dados(date(2026, 11, 1), date(2026, 11, 30), "mensal")
        self.assertTrue(d["ant_parcial"])


class ProcurarCurto(unittest.TestCase):
    def test_numero_curto_cai_nas_palavras(self):
        import sei_docs
        lst = {"pasta": "/nada", "documentos": [
            {"ordem": 7, "numsei": "1", "nome": "Despacho 466", "arquivo_txt": "x.txt"}]}
        with mock.patch.object(sei_docs, "listar", return_value=lst):
            r = sei_docs.procurar("1", "466")
        self.assertEqual([d["nome"] for d in r["achados"]], ["Despacho 466"])


class AnaliseIlegivel(unittest.TestCase):
    def test_json_truncado(self):
        import sei_planilha
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "proc"
            p.mkdir()
            (p / "analise.json").write_text('{"a": ', encoding="utf-8")
            self.assertEqual(sei_planilha.analise_de(p, "2026-11-01", "novo"), ({}, "sem análise"))


if __name__ == "__main__":
    unittest.main()
