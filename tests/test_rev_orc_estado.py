"""estado.json da obra: gravação atômica, JSON corrompido não é apagado pela próxima gravação, e revisar/montar
não apagam o formulário (info) nem a aprovação gravados enquanto a revisão rodava."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sei_montagem as M


def levantamento():
    return {"gap": {"trechos": [{"de": "PV 1", "para": "PV 2", "comp": 10}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        pt = mock.patch.object(M, "pasta_obra", lambda dig: self.p / dig)
        pt.start()
        self.addCleanup(pt.stop)
        self.addCleanup(self.tmp.cleanup)


class TestEstado(Base):
    def test_inexistente_vazio(self):
        self.assertEqual(M.estado_obra("9"), {})

    def test_corrompido_nao_e_apagado(self):
        M.gravar_estado_obra("1", {"rev": 3, "decisoes": [{"id": "od:x"}], "info": {"prazo": 8}})
        arq = self.p / "1" / "estado.json"
        txt = arq.read_text(encoding="utf-8")
        arq.write_text(txt[: len(txt) // 2], encoding="utf-8")          # gravação cortada por um reinício
        with self.assertRaises(ValueError) as cm:
            M.estado_obra("1")
        self.assertIn("estado.json", str(cm.exception))
        self.assertEqual((self.p / "1" / "estado.json.corrompido").read_text(encoding="utf-8"), txt[: len(txt) // 2])

    def test_gravacao_atomica(self):
        M.gravar_estado_obra("1", {"rev": 1})
        # o texto falha no meio da escrita no disco (depois de abrir o arquivo)
        with mock.patch.object(M.json, "dumps", return_value='{"rev": 2, "x": "\ud800"}'):
            with self.assertRaises(UnicodeEncodeError):
                M.gravar_estado_obra("1", {"rev": 2})
        self.assertEqual(M.estado_obra("1"), {"rev": 1})
        self.assertEqual([a.name for a in (self.p / "1").iterdir()], ["estado.json"])   # sem temporário largado


class WB:
    sheetnames = []
    worksheets = []

    def close(self):
        pass


class TestRevisaoNaoApaga(Base):
    """O usuário manda o formulário e aprova uma planilha enquanto a montagem/revisão roda."""

    def _rodar(self, f, aprovada_antes=None):
        est = {"rev": 1, "obra": "X", "ultima": {k: "/x" for k in M.PAPEIS}, "info": {"prazo": 8}}
        if aprovada_antes:
            est["aprovada"] = aprovada_antes
        M.gravar_estado_obra("2", est)

        def preencher(modelo, lev, saida, obra, papel, **kw):
            if papel == "onerado":
                e = M.estado_obra("2")
                e["info"] = {"prazo": 12}
                e["aprovada"] = {"onerado": {"arquivo": "/nova.xlsx"}}
                M.gravar_estado_obra("2", e)
            return {"escritas": [], "alertas": [], "nao_coube": []}
        with mock.patch.object(M, "preencher", preencher), \
                mock.patch.object(M, "_para_xlsx_modelo", lambda a, t: a), \
                mock.patch.object(M.openpyxl, "load_workbook", lambda *a, **k: WB()), \
                mock.patch.object(M, "_comparativo", lambda *a, **k: []), \
                mock.patch.object(M, "_resultado", lambda *a, **k: {}):
            f()
        return M.estado_obra("2")

    def test_revisar_preserva_info_e_aprovada_nova(self):
        est = self._rodar(lambda: M.revisar("2", [], lev=levantamento()))
        self.assertEqual(est["rev"], 2)
        self.assertEqual(est["info"], {"prazo": 12})
        self.assertEqual(est["aprovada"], {"onerado": {"arquivo": "/nova.xlsx"}})

    def test_revisar_consome_a_aprovada_usada(self):
        usada = {p: {"arquivo": f"/ap_{p}.xlsx"} for p in M.PAPEIS}
        with mock.patch.object(M, "preencher", lambda *a, **k: {"escritas": [], "alertas": [], "nao_coube": []}), \
                mock.patch.object(M, "_para_xlsx_modelo", lambda a, t: a), \
                mock.patch.object(M.openpyxl, "load_workbook", lambda *a, **k: WB()), \
                mock.patch.object(M, "_comparativo", lambda *a, **k: []), \
                mock.patch.object(M, "_resultado", lambda *a, **k: {}):
            M.gravar_estado_obra("3", {"rev": 1, "ultima": {k: "/x" for k in M.PAPEIS}, "aprovada": usada})
            M.revisar("3", [], lev=levantamento())
        self.assertNotIn("aprovada", M.estado_obra("3"))

    def test_montar_preserva_aprovada_nova(self):
        est = self._rodar(lambda: M.montar_orcamento("2", [], {p: "/m" for p in M.PAPEIS}, "X", 1,
                                                     lev=levantamento()))
        self.assertEqual(est["info"], {"prazo": 12})
        self.assertEqual(est["aprovada"], {"onerado": {"arquivo": "/nova.xlsx"}})


if __name__ == "__main__":
    unittest.main()
