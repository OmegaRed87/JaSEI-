"""Montagem dos três arquivos do orçamento (sei_montagem.montar_orcamento): escolha dos modelos da obra, cópia com
as tabelas locais, coerência entre onerado/desonerado/memória e o resultado.json. LibreOffice e a conferência
são simulados (lentos no Pi); a lógica é real."""
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl

import sei_montagem as M
from tests.test_montagem_planilha import TRES, lev, modelo

NOMES_JL = ["2.05_Anexo V_Orcamento_Onerado_Av. João Leite_R06.xls",
            "2.05_Anexo V_Orcamento_Desonerado_Av. João Leite_R06.xls",
            "2.08_Anexo VIII_Memorial de Cálculo_R06.xls",
            "2.05_Anexo V_Orcamento_Onerado_Av. João Leite_R07.xls",
            "2.05_Anexo V_Orcamento_Desonerado_Av. João Leite_R07.xls",
            "2.08_Anexo VIII_Memorial de Cálculo_R07.xls",
            "Simulação Lançamento x Sem Lançamento.xls"]


def com_vinculo(arq, alvo):
    """Acrescenta ao xlsx um externalLink apontando para alvo (como o Excel grava)."""
    tmp = arq.with_suffix(".tmp")
    with zipfile.ZipFile(arq) as zi, zipfile.ZipFile(tmp, "w") as zo:
        for i in zi.infolist():
            zo.writestr(i, zi.read(i.filename))
        zo.writestr("xl/externalLinks/externalLink1.xml", '<externalLink xmlns="http://schemas.openxmlformats.org/'
                    'spreadsheetml/2006/main"><externalBook r:id="rId1" xmlns:r="http://schemas.openxmlformats.org/'
                    'officeDocument/2006/relationships"/></externalLink>')
        zo.writestr("xl/externalLinks/_rels/externalLink1.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                    'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                    f'officeDocument/2006/relationships/externalLinkPath" Target="{alvo}" TargetMode="External"/>'
                    '</Relationships>')
    tmp.replace(arq)


def pastas(biblioteca, unidade):
    """Biblioteca do robô e pasta da unidade de teste (sei_tabelas_unidade.achar procura nas duas)."""
    import contextlib
    import sei_tabelas
    pilha = contextlib.ExitStack()
    pilha.enter_context(mock.patch.object(sei_tabelas, "BIBLIOTECA", biblioteca))
    pilha.enter_context(mock.patch.object(sei_tabelas, "PASTA_UNIDADE", unidade))
    return pilha


class TestOrcamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_modelos_da_obra(self):
        for n in NOMES_JL:
            (self.p / n).write_bytes(b"x")
        m = M.modelos_da_obra(self.p)
        self.assertEqual({k: v.name for k, v in m.items()},
                         {"onerado": NOMES_JL[3], "desonerado": NOMES_JL[4], "memoria": NOMES_JL[5]})

    def test_copia_com_tabelas_locais(self):
        arq = modelo(self.p)
        com_vinculo(arq, "../../../GER_CCV/40_Tabelas Atuais/2-DNIT/GO 07-2026 Sintético.xlsx")
        bib = self.p / "bib"
        (bib / "2-DNIT").mkdir(parents=True)
        (bib / "2-DNIT" / "GO 07-2026 Sintético.xlsx").write_bytes(b"x")
        with pastas(bib, self.p / "unidade"):
            copia, alertas = M.copia_com_tabelas_locais(arq, self.p / "copia.xlsx")
        with zipfile.ZipFile(copia) as z:
            rels = z.read("xl/externalLinks/_rels/externalLink1.xml.rels").decode()
        self.assertIn(str(bib / "2-DNIT"), rels.replace("%20", " "))
        with zipfile.ZipFile(arq) as z:                                 # o original fica com o caminho de rede
            self.assertIn("GER_CCV", z.read("xl/externalLinks/_rels/externalLink1.xml.rels").decode())
        self.assertEqual(alertas, [])

    def test_copia_sem_tabela_local_avisa(self):
        arq = modelo(self.p)
        com_vinculo(arq, "../../GER_CCV/40_Tabelas Atuais/6-SINAPI/SINAPI_2026_08_ONE_SINTÉTICO.xlsx")
        with pastas(self.p / "vazia", self.p / "unidade"):
            _, alertas = M.copia_com_tabelas_locais(arq, self.p / "copia.xlsx")
        self.assertTrue(alertas and "SINAPI_2026_08_ONE_SINTÉTICO" in alertas[0])

    def test_copia_acha_tabela_so_na_pasta_da_unidade(self):
        arq = modelo(self.p)
        com_vinculo(arq, "../../GER_CCV/40_Tabelas Atuais/2-DNIT/DNIT_OBRA/GO 05-2026 Sintético.xlsx")
        uni = self.p / "unidade" / "2-DNIT" / "DNIT_OBRA"
        uni.mkdir(parents=True)
        (uni / "GO 05-2026 Sintético.xlsx").write_bytes(b"x")
        with pastas(self.p / "bib", self.p / "unidade"):
            copia, alertas = M.copia_com_tabelas_locais(arq, self.p / "copia.xlsx")
        with zipfile.ZipFile(copia) as z:
            rels = z.read("xl/externalLinks/_rels/externalLink1.xml.rels").decode()
        self.assertIn(str(uni), rels.replace("%20", " "))
        self.assertEqual(alertas, [])

    def test_copia_nao_segue_vinculo_para_fora_da_pasta(self):
        arq = modelo(self.p)
        (self.p / "segredo.xlsx").write_bytes(b"x")
        for alvo in ("../../GER_CCV/40_Tabelas Atuais/../segredo.xlsx", "../../GER_CCV/40_Tabelas Atuais/"):
            com_vinculo(arq, alvo)
            (self.p / "bib").mkdir(exist_ok=True)
            with pastas(self.p / "bib", self.p):
                copia, alertas = M.copia_com_tabelas_locais(arq, self.p / "copia.xlsx")
            with zipfile.ZipFile(copia) as z:
                self.assertIn("GER_CCV", z.read("xl/externalLinks/_rels/externalLink1.xml.rels").decode())
            self.assertTrue(alertas and "Sem tabela local" in alertas[0], alertas)

    def montar(self, mexer=None):
        mods = {}
        for papel in ("onerado", "desonerado", "memoria"):
            d = self.p / papel
            d.mkdir()
            mods[papel] = modelo(d)
        real = M.preencher

        def preencher(modelo_, lev_, saida, obra, regime, info=None, decisoes=None):
            r = real(modelo_, lev_, saida, obra, regime, decisoes=decisoes)
            if mexer and regime == "desonerado":            # célula de entrada diferente no desonerado
                wb = openpyxl.load_workbook(saida)
                wb["L. GAP "]["F7"] = 999
                wb.save(saida)
            return r
        with mock.patch.object(M, "pasta_obra", lambda dig: self.p / "obra" / dig), \
                mock.patch("sei_levantamento.levantamento", return_value=lev(TRES)), \
                mock.patch.object(M, "recalcular", side_effect=lambda x: x), \
                mock.patch.object(M, "preencher", side_effect=preencher), \
                mock.patch.object(M, "total_geral", return_value=1234.5), \
                mock.patch("sei_orcamento.conferir", return_value={"erros": [], "avisos": []}):
            return M.montar_orcamento("23.18.000001744-2", [Path("x.dwg")], mods, "RUA X", 1)

    def test_coerencia(self):
        self.assertTrue(self.montar()["coerentes"])

    def test_coerencia_quebrada(self):
        self.assertFalse(self.montar(mexer=True)["coerentes"])

    def test_resultado_json(self):
        r = self.montar()
        d = self.p / "obra" / "23180000017442" / "R1"
        salvo = json.loads((d / "resultado.json").read_text(encoding="utf-8"))
        for k in ("rev", "obra", "arquivos", "total_onerado", "total_desonerado", "divergencias", "sem_medida",
                  "alertas", "conferencia", "coerentes"):
            self.assertIn(k, salvo)
        self.assertEqual(r["total_onerado"], 1234.5)
        for n in ("levantamento.json", "onerado.xlsx", "desonerado.xlsx", "memoria.xlsx"):
            self.assertTrue((d / n).exists(), n)

    def test_pdfs_nomes(self):
        d = self.p / "R1"
        d.mkdir()
        for n in ("onerado", "desonerado", "memoria"):
            shutil.copy(modelo(self.p), d / f"{n}.xlsx")
        with mock.patch("sei_orcamento.exportar_pdf", side_effect=lambda x, s: Path(s)):
            nomes = [p.name for p in M.pdfs(d)]
        self.assertEqual(nomes, ["Anexo V Orçamento Onerado.pdf", "Anexo V Orçamento Desonerado.pdf",
                                 "Anexo VIII Memória de Cálculo.pdf"])

    def test_pdf_sem_abas_do_robo_nem_amarelo(self):
        d = self.p / "R2"
        d.mkdir()
        for n in M.PAPEIS:
            wb = openpyxl.load_workbook(modelo(self.p))
            for aba in ("ORIGEM", "DIVERGÊNCIAS", "COMPARATIVO"):
                wb.create_sheet(aba)
            wb["L. GAP "]["F7"].fill = M.AMARELO
            wb.save(d / f"{n}.xlsx")
        (d / "resultado.json").write_text(json.dumps({"pintadas": {n: [["L. GAP ", "F7"]] for n in M.PAPEIS}}),
                                          encoding="utf-8")
        vistos = []

        def exportar(x, s):
            wb = openpyxl.load_workbook(x)
            vistos.append((wb.sheetnames, wb["L. GAP "]["F7"].fill.fgColor.rgb))
            return Path(s)
        with mock.patch("sei_orcamento.exportar_pdf", side_effect=exportar):
            M.pdfs(d)
        for nomes, cor in vistos:
            self.assertFalse({"ORIGEM", "DIVERGÊNCIAS", "COMPARATIVO"} & set(nomes))
            self.assertNotEqual((cor or "")[-6:], "FFFF00")
        self.assertEqual(len(vistos), 3)


if __name__ == "__main__":
    unittest.main()

class TestSemMedicoes(unittest.TestCase):
    def test_pavimentacao_sem_gap_nao_herda_a_rede_automaticamente(self):
        from sei_levantamento import LevantamentoInfraIncompleto
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = modelo(pasta)
            dados = lev([])
            dados["pav"] = {"eixos": [{"nome": "Via A", "inicio": 0, "final": 150, "origem": "projeto"}]}
            with self.assertRaisesRegex(LevantamentoInfraIncompleto, "rede de drenagem"):
                M.preencher(arq, dados, pasta / "auto.xlsx", "Rua", "onerado", info={"_previa_automatica": True})
            self.assertFalse((pasta / "auto.xlsx").exists())
            resultado = M.preencher(arq, dados, pasta / "manual.xlsx", "Rua", "onerado")
            herdadas = [d for d in resultado["decididos"] if d["id"].startswith("L. GAP:rede_sem_quadro_")]
            self.assertEqual(len(herdadas), 3)
            self.assertTrue(all(d["decisao"] == "a decidir" for d in herdadas))
            self.assertTrue(M.impedimentos_juntada(resultado))

    def test_nao_publica_quantidades_do_modelo(self):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.object(M, "pasta_obra", return_value=Path(pasta)):
            with self.assertRaisesRegex(ValueError, "quantitativos"):
                M.montar_orcamento("123", [], {}, "Projeto", 1, lev={"gap": {"trechos": []}, "pav": {"trechos": []}})
            self.assertFalse((Path(pasta) / "R1" / "resultado.json").exists())

class TestNotasAvenida(unittest.TestCase):
    def test_notas_preservam_area_e_nao_executam_texto(self):
        wb = openpyxl.Workbook()
        dados = lev(TRES)
        dados["pav"] = {"trechos": [dict(local="=1+2", comp=12, largura=9, recomposicao=True, largura_corte=3, area=35, origem="nota, linha 7")]}
        M._abas_novas(wb, dados, dict(escritas=[], alertas=[], nao_coube=[]))
        aba = wb["NOTAS PAV"]
        self.assertEqual(aba["B2"].data_type, "s")
        self.assertEqual(aba["F2"].value, 3)
        self.assertEqual(aba["G2"].value, 35)
        self.assertIn("E2*F2", aba["H2"].value)
        self.assertEqual(aba["J2"].value, "nota, linha 7")


class TestRecalculo(unittest.TestCase):
    def test_conversao_falha_ou_vazia_nao_publica_arquivo(self):
        with tempfile.TemporaryDirectory(prefix="teste com espaço ") as pasta:
            entrada = Path(pasta) / "orcamento.xlsx"
            entrada.touch()
            for codigo, conteudo in ((1, b"parcial"), (0, b"")):
                def converter(cmd, **kw):
                    self.assertIn("%20", cmd[4])
                    (Path(cmd[cmd.index("--outdir")+1]) / entrada.name).write_bytes(conteudo)
                    return mock.Mock(returncode=codigo)
                with mock.patch.object(M, "rodar_em_grupo", side_effect=converter):
                    with self.assertRaisesRegex(RuntimeError, f"saída {codigo}"):
                        M.recalcular(entrada)
