"""Revisão 2 do levantamento (sei_levantamento): rua "R7" não é revisão, estacas no perfil certo, eixos de todos os
DWG de pavimentação, ciclo no quadro, caixa por perfil, coluna do comprimento deslocada, Ø em mm na nota,
PV de mesmo nome em duas redes e largura × largura do corte."""
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_levantamento as L
from tests.test_levantamento_quadros import planilha_gap


def T(s, x, y, cam="F-VT-TXT"):
    return {"t": "TEXT", "txt": s, "p": (x, y), "cam": cam, "esp": "modelo"}


def P(pts, cam):
    return {"t": "PLINE", "pts": pts, "fechada": False, "cam": cam, "esp": "modelo"}


class Revisao(unittest.TestCase):
    def test_rua_r7_nao_e_revisao(self):
        arqs = ["GAP RUA R7.dwg", "GAP RUA R8.dwg", "PLANILHA GAP RUA R7.xlsx", "PLANILHA GAP RUA R8.xlsx",
                "PAV QD R1 LT 12.dwg", "PAV QD R2 LT 12.dwg", "GAP R. R05.dwg", "GAP R. R06.dwg"]
        fica, fora = L.so_ultima_revisao(arqs)
        self.assertEqual(fora, [])
        self.assertEqual(len(fica), len(arqs))
        for n in ("GAP RUA R7.dwg", "PAV QD R1 LT 12.dwg", "GAP R. R05.dwg", "Trecho R3.dwg", "Lote R2.dwg"):
            self.assertIsNone(L.revisao_do_desenho(n), n)

    def test_revisao_no_fim_continua(self):
        for n, r in (("2.05_Anexo V_Orcamento_Desonerado_Av. João Leite_R07.xls", "07"), ("Orcamento_R03.xls", "03"),
                     ("ANP_2025_09 - R01.xlsx", "01"), ("Orçamento R07.xlsx", "07"), ("GAP RUA R7 R02.dwg", "02"),
                     ("GAP RUA R7-R3.dwg", "03"), ("JOÃO LEITE_GAP_PB_REDE 1_rev 03.dwg", "03"),
                     ("Matriz de Riscos REV. 02.xls", "02"), ("Projeto_Estrutural_Galeria_Rev(02).dwg", "02"),
                     ("Orçamento REV04.xlsx", "04"), ("Orçamento Rev.05.xlsx", "05")):
            self.assertEqual(L.revisao_do_desenho(n), r, n)
        fica, fora = L.so_ultima_revisao(["GAP RUA R7_R01.dwg", "GAP RUA R7_R02.dwg", "GAP RUA R8_R01.dwg"])
        self.assertEqual([a.name for a in fora], ["GAP RUA R7_R01.dwg"])


class EixosPerfil(unittest.TestCase):
    def test_perfis_lado_a_lado(self):
        ents = [T("PERFIL RUA A", 0, 100), T("PERFIL RUA B", 500, 100.5),
                T("PIV=EST.0+0,00", 10, 50), T("PIV=EST.10+0,00", 200, 50),
                T("PIV=EST.0+0,00", 510, 50), T("PIV=EST.30+5,00", 800, 50)]
        e = L.eixos_pav(ents, "x.dwg")
        self.assertEqual([(x["nome"], x["inicio"], x["final"]) for x in e], [("RUA A", 0, 200), ("RUA B", 0, 605)])
        self.assertFalse(any(x.get("aviso") for x in e))

    def test_escolha_ambigua_avisa(self):
        ents = [T("PERFIL RUA A", 0, 100), T("PERFIL RUA B", 400, 100), T("PIV=EST.3+0,00", 200, 50),
                T("PIV=EST.0+0,00", 10, 50)]
        e = L.eixos_pav(ents, "x.dwg")
        self.assertTrue(any("conferir" in (x.get("aviso") or "") for x in e))


class EixosVariosDwg(unittest.TestCase):
    def test_eixos_de_todos_os_dwg_de_pav(self):
        eixo = lambda n, fim, arq: {"nome": n, "inicio": 0, "final": fim, "origem": f"DWG {arq}"}
        meds = {"PAV RUA A_R01.dwg": [eixo("RUA A", 100, "a1"), eixo("RUA C", 50, "a1")],
                "PAV RUA B_R02.dwg": [eixo("RUA B", 200, "b"), eixo("RUA C", 60, "b")]}
        with tempfile.TemporaryDirectory() as tmp:
            arqs = []
            for n in meds:
                (Path(tmp) / n).write_bytes(b"AC1027")
                arqs.append(Path(tmp) / n)
            fake = lambda a: {"gap": {"casados": [], "pv": 0}, "pav": {"areas": [], "eixos": meds[Path(a).name]}}
            with mock.patch.object(L, "medir_dwg", side_effect=fake):
                lev = L.levantamento(arqs)
        e = {x["nome"]: x["final"] for x in lev["pav"]["eixos"]}
        self.assertEqual(e, {"RUA A": 100, "RUA B": 200, "RUA C": 60})      # RUA C da revisão mais nova
        self.assertTrue(any("RUA C" in a for a in lev["avisos"]))


class Ciclo(unittest.TestCase):
    def test_nota_cobre_com_ciclo_nao_trava(self):
        sub = [{"de": "PV 3", "para": "PV 4", "comp": 30.0}, {"de": "PV 4", "para": "PV 3", "comp": 30.0}]
        nota = [{"inicio": "PV 3", "fim": "PV 9", "comp": 45.0, "origem": "nota l. 7"}]

        def estoura(*_):
            raise TimeoutError
        antigo = signal.signal(signal.SIGALRM, estoura)
        signal.alarm(5)
        try:
            self.assertEqual(L._nota_cobre(sub, nota), "")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, antigo)


class CaixaPorPerfil(unittest.TestCase):
    def test_perfis_em_volta_da_planta_nao_apagam_a_planta(self):
        cam = {"rede": ["GAP"], "pv": ["PV"], "boca_lobo": ["BL"]}
        planta = [P([(100, 100), (172.57, 100)], "GAP"), T("72,57m - Ø600mm", 130, 102, "GAP-TXT")]
        perfis = [P([(-300, 0), (-50, 20)], "F-VT-GREIDE"), P([(300, 300), (600, 320)], "F-VT-GREIDE"),
                  T("72,57m - Ø600mm", -200, 10, "GAP-TXT")]           # rótulo do perfil: continua fora
        com = L.medir_gap({"ents": planta + perfis}, cam, "x.dwg")
        self.assertEqual(len(com["redes_medidas"]), 1)
        self.assertEqual(len(com["rotulos"]), 1)


class ColunaDoComprimento(unittest.TestCase):
    def test_comprimento_a_direita_do_rotulo_mesclado(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = planilha_gap(tmp)
            wb = openpyxl.load_workbook(arq)
            ws = wb["Planilha de Cálculo"]
            for r in (11, 12):                                  # COMP. em K (11), valor em L (12)
                ws.cell(r, 12, ws.cell(r, 11).value)
                ws.cell(r, 11).value = None
            wb.save(arq)
            t = L.ler_notas_gap(arq)
        self.assertEqual([x["comp"] for x in t], [72.57, 101.13])


class NotaPavUnidades(unittest.TestCase):
    def nota(self, cab, linha):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(cab)
        ws.append(linha)
        self.tmp = tempfile.TemporaryDirectory()
        arq = Path(self.tmp.name) / "nota.xlsx"
        wb.save(arq)
        r = L.ler_nota_pav(arq)
        self.tmp.cleanup()
        return r

    def test_tubo_em_mm(self):
        r = self.nota(["LOCALIZAÇÃO", "LARGURA DA PISTA (m)", "Ø TUBOS (mm)", "COMPRIMENTO DO CORTE (m)",
                       "LARGURA DO CORTE (mm)"], ["Rua A", 7, 600, 15.0, 1080])
        self.assertEqual((r[0]["tubo"], r[0]["largura_corte"]), (0.6, 1.08))

    def test_tubo_sem_unidade_grande_e_mm(self):
        r = self.nota(["LOCALIZAÇÃO", "LARGURA DA PISTA", "Ø TUBOS", "COMPRIMENTO DO CORTE", "LARGURA DO CORTE (cm)"],
                      ["Rua A", 7, 400, 15.0, 72])
        self.assertEqual((r[0]["tubo"], r[0]["largura_corte"]), (0.4, 0.72))

    def test_largura_do_corte_a_esquerda_da_pista(self):
        r = self.nota(["LOCALIZAÇÃO", "Ø TUBOS (cm)", "LARGURA DO CORTE (cm)", "COMPRIMENTO DO CORTE (m)",
                       "LARGURA DA PISTA (m)"], ["Rua A", 40, 72, 15.0, 7])
        self.assertEqual((r[0]["largura"], r[0]["largura_corte"]), (7.0, 0.72))


class PvRepetido(unittest.TestCase):
    def test_duas_redes_com_pv_de_mesmo_nome(self):
        pv = lambda n, c, k: {"nome": n, "c": c, "r": 0.6, "k": k, "projeto": True, "p": c, "cor": 1}
        rede = {"pvs": [pv("1", (0, 0), 0), pv("2", (50, 0), 1), pv("1", (0, 100), 2), pv("2", (80, 100), 3)],
                "candidatos": [([(0, 0), (50, 0)], 1), ([(0, 100), (80, 100)], 1)],
                "circ": [((0, 0), 0.6), ((50, 0), 0.6), ((0, 100), 0.6), ((80, 100), 0.6)]}
        notas = [{"de": "PV 1", "para": "PV 2", "comp": 50.0}, {"de": "PV 1", "para": "PV 2", "comp": 80.0}]
        self.assertEqual([t["dwg"] for t in L.medir_tronco(rede, notas)], [50.0, 80.0])


if __name__ == "__main__":
    unittest.main()
