"""2026-11-14: prévia de desenho com menos folhas que o documento é baixada de novo; ausência sem recortes é reaberta."""
import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fitz
import sei_caixa, sei_relatorio_conferencia as conf


def _pdf(arq, n):
    doc = fitz.open()
    for _ in range(n):
        doc.new_page()
    doc.save(str(arq))


class PreviasCortadas(unittest.TestCase):
    def test_previa_cortada(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "documentos").mkdir()
            (t / "documentos" / "018_a.txt").write_text("".join(f"--- página {i} ---\nx\n" for i in range(1, 35)))
            _pdf(t / "curta.pdf", 8)
            _pdf(t / "inteira.pdf", 34)
            reg = {"documentos": [
                {"id": "1", "desenho": True, "arquivo": "018_a.txt", "previa": str(t / "curta.pdf")},
                {"id": "2", "desenho": True, "arquivo": "018_a.txt", "previa": str(t / "inteira.pdf")},
                {"id": "3", "desenho": False, "arquivo": "018_a.txt", "previa": str(t / "curta.pdf")}]}
            self.assertEqual(sei_caixa.previas_cortadas(reg, t), ["1"])

    def test_ausencia_sem_recortes_reabre(self):
        a = {"pranchas": [
            {"documento": "DWG 1", "folha": "1/1", "resultado": "atenção", "observacao": "Recortes por quadrante não abertos."},
            {"documento": "DWG 2", "folha": "1/1", "resultado": "atenção", "observacao": "Não identifiquei traçado de duplicação."},
            {"documento": "PDF 3", "folha": "1/1", "resultado": "confere", "observacao": "Rede e PVs conferem."}]}
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "analise.json").write_text(json.dumps(a))
            self.assertEqual([x.split(",")[0] for x in conf.pranchas_a_reabrir(t)], ["DWG 1", "DWG 2"])


if __name__ == "__main__":
    unittest.main()
