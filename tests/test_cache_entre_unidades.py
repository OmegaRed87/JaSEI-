import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

playwright = types.ModuleType("playwright")
playwright_async = types.ModuleType("playwright.async_api")
playwright_async.async_playwright = object()
playwright.async_api = playwright_async
sys.modules.setdefault("playwright", playwright)
sys.modules.setdefault("playwright.async_api", playwright_async)

import sei_caixa


class CacheEntreUnidadesTests(unittest.TestCase):
    def test_gercon_liga_documentos_da_gerest_por_hardlink(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            numero = "25.18.000003980-3"
            slug = sei_caixa.slug
            docs = [{"id": "1", "texto": "Oficio 1"}, {"id": "2", "texto": "Parecer 2"}]
            textos = {"1": {"tipo": "texto", "texto": "um"}, "2": {"tipo": "texto", "texto": "dois"}}
            with patch.object(sei_caixa.sei_unidades, "BASE", base):
                pasta_g = base / "caixa" / "2026-11-01" / slug(numero)
                itens = sei_caixa.gravar_documentos(pasta_g, docs, textos)
                (pasta_g / "dados.json").write_text(json.dumps({"documentos": itens}), encoding="utf-8")
                (pasta_g / "analise.json").write_text("{}", encoding="utf-8")
                (base / "estado").mkdir()
                (base / "estado" / f"{slug(numero)}.json").write_text(
                    json.dumps({"pasta": str(pasta_g), "coletado_em": "2026-11-01T10:00"}), encoding="utf-8")
                with sei_caixa.sei_unidades.usar("GERCON"):
                    pasta_c = sei_caixa.sei_unidades.raiz() / "caixa" / "2026-11-02" / slug(numero)
                    # documento novo no INÍCIO da árvore: os números de ordem deslocam, mas o id do SEI casa
                    novos = [{"id": "3", "texto": "Despacho 3"}] + docs
                    textos["3"] = {"tipo": "texto", "texto": "tres"}
                    self.assertEqual(sei_caixa.ligar_de_outra_unidade(numero, novos, pasta_c), 2)
                    sei_caixa.gravar_documentos(pasta_c, novos, textos)
                    for antes, depois in ((f"001_{slug('Oficio 1')}.txt", f"002_{slug('Oficio 1')}.txt"),
                                          (f"002_{slug('Parecer 2')}.txt", f"003_{slug('Parecer 2')}.txt")):
                        self.assertEqual((pasta_g / "documentos" / antes).stat().st_ino,
                                         (pasta_c / "documentos" / depois).stat().st_ino)
                    self.assertEqual(len(list((pasta_c / "documentos").glob("001_*.txt"))), 1)
                    self.assertEqual((pasta_g / "documentos" / f"001_{slug('Oficio 1')}.txt").stat().st_nlink, 2)
                    self.assertFalse((pasta_c / "analise.json").exists())
                    self.assertFalse((sei_caixa.sei_unidades.raiz() / "estado" / f"{slug(numero)}.json").exists())


if __name__ == "__main__":
    unittest.main()
