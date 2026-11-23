"""2026-11-20: processo sem coleta própria aproveita a análise completa/minuciosa de outra unidade."""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import playwright.async_api  # noqa: F401  (o real, quando instalado)
except ImportError:              # sem playwright: stub mínimo para importar o sei_caixa
    playwright = types.ModuleType("playwright")
    playwright_async = types.ModuleType("playwright.async_api")
    playwright_async.async_playwright = object()
    playwright_async.TimeoutError = TimeoutError
    playwright.async_api = playwright_async
    sys.modules["playwright"] = playwright
    sys.modules["playwright.async_api"] = playwright_async

import sei_caixa as C
import sei_unidades as U

NUM = "26.18.000000001-0"
PASTA = C.slug(NUM)


class OutraUnidade(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.ativa = self.base / "unidades" / "GERCON"    # a ativa é GERCON; GEREST é a raiz (BASE)
        patches = [patch.object(U, "BASE", self.base), patch.object(U, "raiz", lambda sigla=None: self.ativa)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)
        self.proc = self.ativa / "caixa" / "2026-11-20" / PASTA

    def outra(self, raiz, dia, analise, mtime=None, estado_dia=None, **extra):
        """Cria a coleta de outra unidade; o estado aponta para estado_dia (padrão: o mesmo dia da análise)."""
        pasta = raiz / "caixa" / dia / PASTA
        pasta.mkdir(parents=True)
        if analise is not None:
            (pasta / "analise.json").write_text(analise if isinstance(analise, str) else json.dumps(analise), encoding="utf-8")
            if mtime:
                os.utime(pasta / "analise.json", (mtime, mtime))
        apontada = raiz / "caixa" / (estado_dia or dia) / PASTA
        apontada.mkdir(parents=True, exist_ok=True)
        (raiz / "estado").mkdir(exist_ok=True)
        (raiz / "estado" / f"{PASTA}.json").write_text(json.dumps(
            {"pasta": str(apontada), "chaves": ["a|b|antigo"], "ids": ["1"], **extra}), encoding="utf-8")
        return pasta

    def chama(self):
        return C.analise_de_outra_unidade(NUM, ["a|b|antigo", "c|d|novo andamento"], ["1", "2"],
                                          [{"id": "1"}, {"id": "2"}], self.proc)

    def test_copia_completa_da_outra_unidade(self):
        p = self.outra(self.base, "2026-11-10", {"profundidade": "completa", "unidade": "SEINFRA/GEREST",
                                                  "analisado_em": "2026-11-10 09:30:12"})
        (p / "correcao.json").write_text("{}")
        (p / "analises_docs").mkdir()
        (p / "analises_docs" / "x.json").write_text("{}")
        nov = self.chama()
        a = json.loads((self.proc / "analise_anterior.json").read_text())
        self.assertEqual(a["de_outra_unidade"], {"unidade": "GEREST", "analisado_em": "2026-11-10 09:30",
                                                  "profundidade": "completa"})
        self.assertTrue((self.proc / "correcao.json").exists())
        self.assertTrue((self.proc / "analises_docs" / "x.json").exists())
        self.assertEqual(nov["andamentos"], ["novo andamento"])
        self.assertEqual(nov["ids_novos"], ["2"])
        self.assertEqual(nov["desde"], "2026-11-10 09:30")

    def test_triagem_nao_e_copiada(self):
        self.outra(self.base, "2026-11-10", {"profundidade": "triagem"})
        self.assertIsNone(self.chama())
        self.assertFalse((self.proc / "analise_anterior.json").exists())

    def test_analise_propria_nao_e_trocada(self):
        self.outra(self.base, "2026-11-10", {"profundidade": "completa"})
        self.proc.mkdir(parents=True)
        (self.proc / "analise.json").write_text('{"profundidade": "minuciosa"}')
        self.assertIsNone(self.chama())
        self.assertFalse((self.proc / "analise_anterior.json").exists())

    def test_vale_a_mais_recente(self):
        self.outra(self.base, "2026-11-10", {"profundidade": "completa", "analisado_em": "2026-11-10 08:00"}, mtime=1_000_000)
        self.outra(self.base / "unidades" / "DIRPPO", "2026-11-12",
                   {"profundidade": "minuciosa", "analisado_em": "2026-11-12 08:00"}, mtime=2_000_000)
        self.chama()
        a = json.loads((self.proc / "analise_anterior.json").read_text())
        self.assertEqual(a["de_outra_unidade"]["unidade"], "DIRPPO")
        self.assertEqual(a["de_outra_unidade"]["profundidade"], "minuciosa")

    def test_acha_analise_em_pasta_de_dia_mais_nova(self):
        self.outra(self.base, "2026-11-10", {"profundidade": "triagem"}, estado_dia="2026-11-10")
        nova = self.base / "caixa" / "2026-11-15" / PASTA    # a profunda gravou na coleta mais recente
        nova.mkdir(parents=True)
        (nova / "analise.json").write_text(json.dumps({"profundidade": "completa", "analisado_em": "2026-11-15 10:00"}))
        self.chama()
        a = json.loads((self.proc / "analise_anterior.json").read_text())
        self.assertEqual(a["de_outra_unidade"]["analisado_em"], "2026-11-15 10:00")

    def test_analise_ilegivel_nao_quebra(self):
        self.outra(self.base, "2026-11-10", "{ isso nao e json")
        self.assertIsNone(self.chama())
        self.assertFalse((self.proc / "analise_anterior.json").exists())

    def test_sem_outra_unidade_nada_muda(self):
        self.assertIsNone(self.chama())
        self.assertFalse(self.proc.exists())

    def test_linha_no_para_analise(self):
        self.outra(self.base, "2026-11-10", {"profundidade": "completa", "analisado_em": "2026-11-10 09:30"})
        nov = self.chama()
        (self.proc / "documentos").mkdir(parents=True, exist_ok=True)
        reg = {"numero": NUM, "unidade": "SEINFRA/GERCON", "documentos": [], "andamentos": [], "_novidades_analise": nov}
        with patch.object(C, "gerar_imagens"), patch.object(C, "texto_resumo", return_value="r"):
            C.gravar_processo(self.proc, reg)
        linhas = (self.proc / "para_analise.txt").read_text(encoding="utf-8").split("\n")
        i = next(n for n, l in enumerate(linhas) if l.startswith("##### ANÁLISE INCREMENTAL"))
        self.assertEqual(linhas[i + 2], "A análise anterior é da GEREST, de 10/11 (completa). Reaproveite a leitura conforme a regra acima. "
                         "A análise deve atender à função desta unidade (.claude/regras/analise_de_outra_unidade.md).")


if __name__ == "__main__":
    unittest.main()
