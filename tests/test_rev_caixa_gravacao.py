"""Revisão 2026-11-14: novidades do dia não são apagadas pela 2ª varredura, manifesto do PDF ilegível não derruba a
coleta e as gravações trocam o arquivo inteiro (nunca escrevem por cima de um hardlink)."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import sei_caixa as c
import sei_unidades as u


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        for alvo in (patch.object(c, "BASE", self.tmp), patch.object(u, "BASE", self.tmp)):
            alvo.start()
            self.addCleanup(alvo.stop)
        os.environ.pop("SEI_UNIDADE", None)
        self.addCleanup(self._tmp.cleanup)


class NovidadesDoDiaTests(Base):
    def preparar(self):
        caixa = self.tmp / "caixa"
        d1 = caixa / "2026-11-13" / "p1"
        d1.mkdir(parents=True)
        (d1 / "dados.json").write_text(json.dumps({"numero": "23.18.000000001-1", "documentos": [{"id": "a", "tipo": "html"}]}))
        hoje = caixa / "2026-11-14"
        hoje.mkdir()
        r1 = {"numero": "23.18.000000001-1", "em_caixa": True,
              "documentos": [{"id": "a", "tipo": "html"}, {"id": "b", "tipo": "html"}]}
        c.gravar_novidades_do_dia(hoje, [r1], [], concluida=True)      # 00:00, primeira do dia
        return hoje, r1

    def test_segunda_varredura_do_dia_mescla(self):
        hoje, r1 = self.preparar()
        self.assertEqual(1, len(json.loads((hoje / "_novidades.json").read_text())["com_andamento"]))
        c.gravar_novidades_do_dia(hoje, [{**r1, "houve_andamento": False}], [], concluida=True)   # 12:00
        n = json.loads((hoje / "_novidades.json").read_text())
        self.assertEqual(["23.18.000000001-1"], [x["numero"] for x in n["com_andamento"]])
        self.assertIn("23.18.000000001-1", (hoje / "_novidades.txt").read_text())

    def test_interrompida_mescla_e_nao_regrava_o_indice(self):
        hoje, r1 = self.preparar()
        indice = (hoje / "_indice.tsv").read_text(encoding="utf-8")
        outro = {"numero": "23.18.000000009-9", "em_caixa": True, "documentos": []}
        c.gravar_novidades_do_dia(hoje, [outro], [], total=400, concluida=False)
        n = json.loads((hoje / "_novidades.json").read_text())
        self.assertEqual(["23.18.000000001-1"], [x["numero"] for x in n["com_andamento"]])
        self.assertEqual(["23.18.000000009-9"], [x["numero"] for x in n["novos"]])
        self.assertEqual(400, n["na_caixa"])
        self.assertEqual(indice, (hoje / "_indice.tsv").read_text(encoding="utf-8"))

    def test_segunda_mescla_sairam(self):
        hoje, r1 = self.preparar()
        s = lambda n: {"numero": n, "acao": "Enviado", "usuario": "u", "data": "01/01"}
        c.gravar_novidades_do_dia(hoje, [], [s("X")], concluida=True)
        c.gravar_novidades_do_dia(hoje, [], [s("Y")], concluida=True)
        self.assertEqual(["X", "Y"], [x["numero"] for x in json.loads((hoje / "_novidades.json").read_text())["sairam"]])


class ManifestoTests(Base):
    def test_manifesto_truncado_vale_como_sem_manifesto(self):
        (self.tmp / "cache_pdf").mkdir()
        (self.tmp / "cache_docs").mkdir()
        (self.tmp / "cache_pdf" / f"{c.slug('23.18.000001234-5')}.json").write_text('{"ids": ["1", "2"], "gerado', encoding="utf-8")
        reg = {"numero": "23.18.000001234-5", "andamentos": []}
        with patch.object(c, "ler_um_a_um", AsyncMock(return_value={"1": {"tipo": "html", "texto": "x"}})):
            _, textos = asyncio.run(c.obter_textos(None, None, reg, None, [{"id": "1", "riscado": False}], {}, usar_pdf=False))
        self.assertEqual({"1": {"tipo": "html", "texto": "x"}}, textos)


class GravarAtomicoTests(Base):
    def test_texto_e_bytes_sem_temporario(self):
        c.gravar_atomico(self.tmp / "a.txt", "olá")
        c.gravar_atomico(self.tmp / "b.pdf", b"%PDF")
        self.assertEqual("olá", (self.tmp / "a.txt").read_text(encoding="utf-8"))
        self.assertEqual(b"%PDF", (self.tmp / "b.pdf").read_bytes())
        self.assertEqual({"a.txt", "b.pdf"}, {p.name for p in self.tmp.iterdir()})

    def test_falha_no_meio_mantem_o_antigo(self):
        (self.tmp / "a.txt").write_text("antigo", encoding="utf-8")
        with patch.object(c.os, "replace", side_effect=OSError("disco cheio")):
            with self.assertRaises(OSError):
                c.gravar_atomico(self.tmp / "a.txt", "novo")
        self.assertEqual("antigo", (self.tmp / "a.txt").read_text(encoding="utf-8"))
        self.assertEqual(["a.txt"], [p.name for p in self.tmp.iterdir()])

    def ligado(self, arq):
        """arq vira hardlink de outro arquivo (outro dia ou outra unidade)."""
        arq.parent.mkdir(parents=True, exist_ok=True)
        outro = self.tmp / "outro_dia.txt"
        outro.write_text("de outro dia", encoding="utf-8")
        arq.unlink(missing_ok=True)
        os.link(outro, arq)
        return outro

    def test_ordem_conferida_nao_escreve_no_hardlink(self):
        (self.tmp / "estado").mkdir()
        outro = self.ligado(c.arq_ordem_conferida())
        c.gravar_ordem_conferida([{"numero": "1", "coluna": "Recebidos"}])
        self.assertEqual("de outro dia", outro.read_text(encoding="utf-8"))
        self.assertEqual("1", json.loads(c.arq_ordem_conferida().read_text())["ordem"][0]["numero"])

    def test_guardar_original_nao_escreve_no_hardlink(self):
        outro = self.ligado(self.tmp / "cache_anexos" / "9.pdf")
        self.assertTrue(c.guardar_original("9", b"%PDF novo", "pdf"))
        self.assertEqual("de outro dia", outro.read_text(encoding="utf-8"))
        self.assertEqual(b"%PDF novo", (self.tmp / "cache_anexos" / "9.pdf").read_bytes())

    def test_textos_do_processo_nao_escrevem_no_hardlink(self):
        pasta = self.tmp / "caixa" / "2026-11-14" / "p"
        outro = self.ligado(pasta / "resumo.txt")
        reg = {"numero": "23.18.000000001-1", "unidade": "SEINFRA/GEREST", "documentos": [], "andamentos": []}
        c.gravar_processo(pasta, reg)
        self.assertEqual("de outro dia", outro.read_text(encoding="utf-8"))
        self.assertIn("23.18.000000001-1", (pasta / "resumo.txt").read_text(encoding="utf-8"))
        self.assertEqual([], [p.name for p in pasta.iterdir() if p.name.endswith(".tmp")])


if __name__ == "__main__":
    unittest.main()
