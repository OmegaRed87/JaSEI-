"""2026-12-22 (auditoria): regressões do lote 06 (orçamento, montagem, tabelas e preços)."""
import errno
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import openpyxl

import sei_levantamento as L
import sei_ligante
import sei_montagem as M
import sei_orcamento as O
import sei_projetos_preco as PP
import sei_seinfra as S
import sei_tabelas as T
from tests.test_ligante import _anp
from tests.test_montagem_info import com_resumo
from tests.test_montagem_planilha import TRES, lev, modelo
from tests.test_orcamento_confiabilidade import planilha
from tests.test_seinfra import _planilha


def _cache(arq, valores):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(BytesIO(arq.read_bytes())) as src, ZipFile(arq, "w") as dst:
        for nome in src.namelist():
            b = src.read(nome)
            if nome.startswith("xl/worksheets/sheet") and nome.endswith(".xml"):
                xml = ET.fromstring(b)
                for c in xml.iter(ns + "c"):
                    f = c.find(ns + "f")
                    if f is not None and f.text in valores:
                        c.find(ns + "v").text = str(valores[f.text])
                b = ET.tostring(xml)
            dst.writestr(nome, b)


def _item(f="SINAPI", cod="102953", v=100, q=1, n="1.1"):
    return (n, f, cod, "BETONEIRA", q, v, False, "medido")


class BaseLote06(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        for alvo, attr, val in (
            (T, "ANALITICO", self.p),
            (T, "INDICE", self.p),
            (T, "DL", self.p),
            (T, "PASTA_UNIDADE", self.p),
        ):
            pt = patch.object(alvo, attr, val)
            pt.start()
            self.addCleanup(pt.stop)
        pt = patch.object(M, "pasta_obra", lambda dig: self.p / "obra" / dig)
        pt.start()
        self.addCleanup(pt.stop)
        pt = patch.object(M, "recalcular", lambda x: x)
        pt.start()
        self.addCleanup(pt.stop)
        pt = patch.object(O, "rodar_em_grupo", side_effect=RuntimeError("sem LibreOffice"))
        pt.start()
        self.addCleanup(pt.stop)

    def orc(self, *rows, db="SINAPI AGOSTO 2026", nome="onerado.xlsx", bdi=0.22):
        a = planilha(self.p, nome, rows, resumo_db="DATA BASE: " + db, bdi=bdi)
        wb = openpyxl.load_workbook(a)
        for c in ("K4", "L4", "K5", "L5"):
            wb["RESUMO"][c] = None
        wb.save(a)
        return a

    def gravar_json(self, nome, dados):
        (self.p / nome).write_text(json.dumps(dados), encoding="utf-8")

    def indice(self, f, m, cod, v):
        self.gravar_json(f"{f}_{m}.json", {"onerado": {"composicao": {cod: [v, "BETONEIRA", "UN"]}}})

    def projeto(self):
        d = lev(TRES)
        d.update(descartados=[], erros=[], avisos=[], premissas=[],
                 rede={"trechos": [], "subredes": [], "legenda": []},
                 ramais={"itens": []},
                 recuperacao={"restauracao": None, "pav_rec": None})
        d["pav"].update(eixos=[], trafego=None)
        mods = {k: modelo(self.p) for k in M.PAPEIS}
        return d, mods


class TestAuditoria06(BaseLote06):
    def test_06_01_incluir_trecho_executado_recupera_pv_na_revisao(self):
        d, mods = self.projeto()
        ts = d["gap"]["trechos"]
        d["rede"]["trechos"] = [{"de": "PV 2", "para": "PV 3", "grupo": "1", "classe": "executada"}]
        d["gap"]["trechos"] = L.trechos_a_executar(ts, "1", d["rede"], True)
        wb = openpyxl.load_workbook(mods["onerado"])
        g = wb["L. GAP "]
        g["X3"], g["X4"], g["Z3"] = "POÇOS DE VISITA", "PVs. p/ TUBOS (und)", "ESCORAMENTO"
        for n in (7, 8, 9):
            g[f"X{n}"] = f"=IF($G{n}=0.6,1,0)"
        wb.save(mods["onerado"])

        r1 = M.montar_orcamento("123", [], mods, "RUA X", 1, lev=d)
        g1 = openpyxl.load_workbook(r1["planilhas"]["onerado"])["L. GAP "]
        self.assertEqual((g1["F8"].value, g1["X8"].value), (0, 0))

        est = M.estado_obra("123")
        est["decisoes"] = [{"id": M.EXECUTADO, "decisao": "alterar", "novo_valor": 101.13,
                            "valor_robo": 101.13, "justificativa": "obra nova"}]
        M.gravar_estado_obra("123", est)
        r2 = M.revisar("123", [], lev=d)
        g2 = openpyxl.load_workbook(r2["planilhas"]["onerado"])["L. GAP "]
        self.assertEqual(g2["F8"].value, 101.13)
        self.assertEqual(g2["X8"].value, "=IF($G8=0.6,1,0)")

    def test_06_02_herdada_exclusiva_do_desonerado_entra_nas_decisoes_e_impede_juntada(self):
        d, _ = self.projeto()
        mods = {}
        for k in M.PAPEIS:
            a = self.orc(_item("SICRO", "1234567", q=200 if k == "desonerado" else 50),
                         db="SICRO OUTUBRO 2026", nome=f"{k}.xlsx")
            wb = openpyxl.load_workbook(a)
            p = wb["PAV"]
            p.insert_rows(9)
            p["E10"] = "t"
            wb.create_sheet("L. PAV")["A1"] = 50
            if k != "desonerado":
                p["G10"] = "='L. PAV'!A1"
            p["K12"] = p["J10"].value
            wb["RESUMO"]["B20"] = "TOTAL GERAL"
            wb["RESUMO"]["E20"] = p["K12"].value
            gap = wb.create_sheet("L. GAP ")
            for row in openpyxl.load_workbook(modelo(self.p))["L. GAP "]:
                for c in row:
                    if c.value is not None:
                        gap[c.coordinate] = c.value
            wb.save(a)
            mods[k] = a
        M.gravar_estado_obra("123", {"decisoes": [
            {"id": i, "decisao": "manter", "justificativa": "ok"}
            for i in ("art-orcamento", "L. GAP:vala_tronco")]})
        with patch.object(M, "recalcular", lambda x: (_cache(x, {"'L. PAV'!A1": 50}), x)[1]):
            r = M.montar_orcamento("123", [], mods, "RUA X", 1, lev=d)
        ids = [x["id"] for x in r["decididos"]]
        self.assertIn("PAV:item 1.1", ids)
        self.assertTrue(any("Decisões" in m for m in M.impedimentos_juntada(r)))

    def test_06_03_resumo_detecta_duplicacao_e_aba_omitida(self):
        a = self.orc(_item(v=81967.21))
        wb = openpyxl.load_workbook(a)
        s = wb["RESUMO"]
        wb["PAV"]["K12"] = 100000
        s["E10"] = s["E11"] = "=PAV!K12"
        s["B20"] = "TOTAL GERAL"
        s["E20"] = "=SUM(E10:E11)"
        wb.save(a)
        _cache(a, {"PAV!K12": 100000, "SUM(E10:E11)": 200000})
        r = O.conferir(a)
        erros = [x["texto"] for x in r["achados"] if x["nivel"] == "erro"]
        self.assertTrue(any("repetida" in t or "dobro" in t for t in erros), erros)

        wb.copy_worksheet(wb["PAV"]).title = "DRENAGEM"
        wb["DRENAGEM"]["G9"] = 0.5
        wb["DRENAGEM"]["J9"] = wb["DRENAGEM"]["K12"] = 50000
        wb.save(a)
        _cache(a, {"PAV!K12": 100000, "SUM(E10:E11)": 200000})
        r2 = O.conferir(a)
        erros2 = [x["texto"] for x in r2["achados"] if x["nivel"] == "erro"]
        self.assertTrue(any("DRENAGEM" in t for t in erros2), erros2)

    def test_06_04_ligante_converte_ton_e_recusa_unidade_desconhecida(self):
        pasta = _anp(self.p, "2026_08")
        arq = pasta / "ANP_2026_08.xlsx"
        wb = openpyxl.load_workbook(arq)
        resultados = {}
        for un in ("T", "TON", "L"):
            wb.active["I9"] = un
            wb.active["J9"] = 3830
            wb.save(arq)
            dados, _ = sei_ligante.ler(arq)
            resultados[un] = dados
        self.assertEqual(resultados["T"]["MB 03"]["preco_kg"], 3.83)
        self.assertEqual(resultados["TON"]["MB 03"]["preco_kg"], 3.83)
        self.assertNotIn("MB 03", resultados["L"])
        self.assertTrue(any("unidade" in a.lower() for a in resultados["L"].get("_alertas", [])))

    def test_06_05_erro_de_leitura_no_estado_nao_retorna_vazio(self):
        M.gravar_estado_obra("123", {"rev": 4, "decisoes": [{"id": "A"}], "aprovada": {"onerado": {"arquivo": "a"}}})
        arq = M.pasta_obra("123") / "estado.json"
        antes = arq.read_text(encoding="utf-8")
        orig = Path.read_text

        def falha(p, *a, **k):
            if p.name == "estado.json":
                raise OSError(errno.EIO, "falha de leitura")
            return orig(p, *a, **k)

        with patch.object(Path, "read_text", falha):
            with self.assertRaises(OSError):
                M.estado_obra("123")
        self.assertEqual(arq.read_text(encoding="utf-8"), antes)

    def test_06_06_preliminares_nao_para_sim_restaura_sem_sobrescrever_edicao(self):
        d, mods = self.projeto()
        com_resumo(mods["onerado"])

        def ler(arq):
            ws = openpyxl.load_workbook(arq)["PRELIMINARES"]
            return [ws[f"H{i}"].value for i in (32, 33, 34, 38, 42)]

        self.assertEqual(ler(mods["onerado"]), [0.5, 0.5, 150, 0.5, 0.5])
        M.gravar_estado_obra("123", {"info": {"laudos": False, "trafego": False, "eiv": False}})
        r1 = M.montar_orcamento("123", [], mods, "RUA X", 1, lev=d)
        self.assertEqual(ler(r1["planilhas"]["onerado"]), [0, 0, 0, 0, 0])

        # Simula servidor digitando H32=2.0 antes de voltar para "sim".
        wb = openpyxl.load_workbook(r1["planilhas"]["onerado"])
        wb["PRELIMINARES"]["H32"] = 2.0
        wb.save(r1["planilhas"]["onerado"])

        est = M.estado_obra("123")
        est["info"] = {"laudos": True, "trafego": True, "eiv": True}
        M.gravar_estado_obra("123", est)
        r2 = M.revisar("123", [], lev=d)
        self.assertEqual(ler(r2["planilhas"]["onerado"]), [2.0, 0.5, 150, 0.5, 0.5])

    def test_06_07_datas_base_numericas_divergentes_sao_detectadas(self):
        self.assertEqual(O.declarados_do_texto("DATA BASE: SINAPI 08/2026"), {"SINAPI": {"2026-08"}})
        self.assertEqual(O.declarados_do_texto("DATA BASE: SINAPI 2026-09"), {"SINAPI": {"2026-09"}})
        arqs = {k: self.orc(_item(), db=f"SINAPI {'09' if k == 'memoria' else '08'}/2026", nome=f"{k}.xlsx")
                for k in M.PAPEIS}
        r = M.conferir_final(arqs)
        self.assertGreater(r["erros"], 0)
        self.assertTrue(any("data-base" in m.lower() for m in r["mensagens"]), r["mensagens"])

    def test_06_08_sinapi_preco_zero_vai_para_sem_referencia(self):
        self.indice("SINAPI", "2026-08", "102953", 0.0)
        ref, _ = O.referencias_padrao()
        r = O.conferir(self.orc(_item(v=120)), referencias=ref)
        self.assertEqual(r["comparados"], 0)
        self.assertAlmostEqual(r["cobertura"]["sem_referencia"], 146.4, places=2)
        self.assertFalse(any("0,00 %" in a["texto"] for a in r["achados"] if a["nivel"] == "erro"))

    def test_06_09_seinfra_com_coeficiente_invalido_fica_inconclusiva(self):
        arq = self.p / "Tabela_teste.xlsx"
        _planilha(arq)
        wb = openpyxl.load_workbook(BytesIO(arq.read_bytes()))
        s = wb["Composições Arquitetura"]
        s["H2"] = 40
        s["E3"], s["F3"], s["G3"] = 1, 30, 30
        s["E4"] = "#REF!"
        s.delete_rows(5, 2)
        # Composição auxiliar C 30-001 apontando para 20-005 incompleta.
        s["A5"], s["C5"], s["D5"], s["E5"], s["H5"] = "30-001", "AUX TESTE", "UN", "CONS.", 40
        s["A6"], s["B6"], s["C6"], s["D6"], s["E6"], s["F6"], s["G6"] = "C", "20-005", "SUB", "UN", 1, 40, 40
        wb.save(arq)
        with patch.object(S, "_ler_pesado", S._ler):
            idx = S._indexar("2025-12", {"SINAPI/onerado": arq})
        self.gravar_json("SEINFRA_2025-12.json", idx)
        self.indice("SINAPI", "2026-08", "88309", 10)
        c = S.reprecificar("20-005", {"SINAPI": "2026-08"}, "onerado", "SINAPI")
        c_pai = S.reprecificar("30-001", {"SINAPI": "2026-08"}, "onerado", "SINAPI")
        self.assertIsNone(c["total"])
        self.assertIsNone(c_pai["total"])
        ref, _ = O.referencias_padrao()
        r = O.conferir(self.orc(_item("SEINFRA", "20-005", 30)), referencias=ref)
        self.assertEqual(r["comparados"], 0)
        self.assertTrue(any("coeficiente inválido" in a["texto"] for a in r["achados"]), r["achados"])

    def test_06_10_simulacao_r1_nao_retrocede_outra_fonte(self):
        self.gravar_json("manifest.json", {"sinapi": {"mes": "2026-09"}, "sicro": {"mes": {"obras": "2026-07"}}})
        self.indice("SINAPI", "2026-09", "102953", 110)
        self.indice("SICRO", "2026-07", "1234567", 70)
        ref, ult = O.referencias_padrao()
        r = O.conferir(self.orc(_item(), _item("SICRO", "1234567", n="1.2"),
                                db="SINAPI AGOSTO 2026 / SICRO OUTUBRO 2026"), ultimas=ult)
        s = O.simular_revisao(r, O.novos_para_revisao(r, ref, ult))
        self.assertEqual(s["itens"][0]["parcial_novo"], 134.2)
        self.assertEqual(s["itens"][1]["parcial_novo"], 122.0)

    def test_06_11_curva_abc_com_total_zero_nao_quebra(self):
        r = O.conferir(self.orc(_item(), _item(q=-1, n="1.2"), bdi=0))
        self.assertEqual(r["abc"], [])
        self.assertTrue(any("curva ABC" in a["texto"] for a in r["achados"]), r["achados"])

    def test_06_12_exportacoes_gravam_texto_literal(self):
        self.gravar_json("PROJETOS.json", {"itens": [
            {"fonte": "SUDECAP_CONSULTORIA", "codigo": "62.03.01", "unidade": "km", "preco": 10, "sem_bdi": 9}]})
        pesq = PP.pesquisa([{"servico": "=1+2", "unidade": "km", "quantidade": 3,
                             "precos": {"SUDECAP_CONSULTORIA": ("62.03.01", 10, 9)}}])
        arq_p = PP.planilha(pesq, self.p / "pesq.xlsx")
        c_p = openpyxl.load_workbook(arq_p, data_only=False)["FORMACAO"]["B5"]
        self.assertEqual((c_p.value, c_p.data_type), ("=1+2", "s"))

        a = self.orc(_item())
        wb = openpyxl.load_workbook(a)
        wb["PAV"]["D9"] = "=1+2"
        wb["PAV"]["D9"].data_type = "s"
        wb.save(a)
        self.indice("SINAPI", "2026-09", "102953", 110)
        arq_r = self.p / "comp.xlsx"
        O.simular_revisao(O.conferir(a), O.novos_para_revisao(
            O.conferir(a), O.referencias_padrao()[0], {"SINAPI": "2026-09"}), saida=arq_r)
        c_r = openpyxl.load_workbook(arq_r, data_only=False)["Comparativo R+1"]["E2"]
        self.assertEqual((c_r.value, c_r.data_type), ("=1+2", "s"))

    def test_06_13_previa_automatica_nao_muda_assinatura_infra(self):
        d, mods = self.projeto()
        r = M.montar_orcamento("123", [], mods, "RUA X", 1, lev=d, publicar_estado=False)
        self.assertEqual(r["infra_aplicado"], M.assinatura_dados_infra({}, []))


if __name__ == "__main__":
    unittest.main()
