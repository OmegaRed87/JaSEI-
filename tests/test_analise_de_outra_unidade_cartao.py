"""2026-11-20.5: a análise que partiu de outra unidade leva a marca "de_outra_unidade" e o cartão a mostra."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import jasei.analise as AN
import sei_resumo as R

MARCA = {"unidade": "DIRPPO", "analisado_em": "2026-11-18 10:30", "profundidade": "completa"}


class OutraUnidadeTests(unittest.TestCase):
    def carimbar(self, anterior, atual):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d)
            if anterior is not None:
                (pasta / "analise_anterior.json").write_text(json.dumps(anterior), encoding="utf-8")
            arq = pasta / "analise.json"
            arq.write_text(json.dumps(atual), encoding="utf-8")
            with patch.object(AN.sei_unidades, "ativa", return_value="GERCON"), \
                    patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias"):
                AN.carimbar_arquivo(arq)
            return json.loads(arq.read_text(encoding="utf-8"))

    def test_carimbo_leva_a_marca_e_a_unidade(self):
        a = self.carimbar({"unidade": "DIRPPO", "de_outra_unidade": MARCA}, {"unidade": "DIRPPO", "resumo": "x"})
        self.assertEqual(MARCA, a["de_outra_unidade"])
        self.assertEqual("GERCON", a["unidade"])

    def test_carimbo_sem_anterior_nao_muda(self):
        a = self.carimbar(None, {"resumo": "x"})
        self.assertNotIn("de_outra_unidade", a)
        self.assertEqual("GERCON", a["unidade"])

    def test_cartao_mostra_origem(self):
        reg = {"numero": "26.18.000000001-1", "em_caixa": True, "documentos": []}
        for marca, esperado in ((MARCA, True), (None, False)):
            a = {"resumo": "x", **({"de_outra_unidade": marca} if marca else {})}
            with patch.object(R, "carregar", return_value=(Path("/tmp/x"), reg, a, "")):
                texto = R.cartao_processo("26.18.000000001-1")["texto"]
            self.assertEqual(esperado, "📎 Partiu da análise da DIRPPO de 18/11" in texto)


if __name__ == "__main__":
    unittest.main()
