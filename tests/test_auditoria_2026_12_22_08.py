"""Regressões do levantamento e da conferência de cálculos."""
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

import ezdxf
import openpyxl
import pymupdf

import sei_calculos as C
import sei_desenho as D
import sei_dwg
import sei_levantamento as L
from tests.test_calculos_pavimento import via
from tests.test_levantamento_legenda import NOTAS, legenda
from tests.test_levantamento_quadros import planilha_gap
from tests.test_levantamento_ramais import CAM, linha, pv, quad


def itens(chave, dados):
    _, conf = C.conferir({chave: dados})
    return next(s["itens"] for s in conf.secoes if s["id"] == chave)


RES = dict(area_ha=3, c_pos=0.7, kc=1.1, T=20, qs_proj=0, tc_min=15)


class TestAuditoria08(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.p = Path(pasta.name)

    def planilha(self, **entrada):
        _, conf = C.conferir(entrada)
        arq = self.p / "conferencia.xlsx"
        C.gravar_xlsx(conf, arq, entrada)
        return openpyxl.load_workbook(arq)

    def test_01_pares_homonimos(self):
        ents = legenda([("Rede executada em outro contrato", 6), ("Rede a executar", 1)])
        notas = []
        for y, comp, cor in [(0, 50, 6), (100, 80, 1)]:
            ents += pv("1", (0, y)) + pv("2", (comp, y)) + [linha([(0, y), (comp, y)], cor)]
            notas.append(dict(NOTAS[0], comp=comp, origem=f"linha {len(notas)}"))
        rede = L.medir_rede({"ents": ents}, CAM, "GAP.dwg")
        for ordem in (notas, notas[::-1]):
            r = L.levantar_ramais([("", rede)], {"": ordem}, [], [], [])[0]
            ts = L.trechos_a_executar(ordem, "", r)
            self.assertEqual(sorted((t["comp"], bool(t.get("pv_ligacao"))) for t in ts), [(0, True), (80, False)])

    def test_02_revisao_em_duas_paginas(self):
        arq = self.p / "GAP_REV04.pdf"
        with pymupdf.open() as pdf:
            for inicio in (1, 3):
                pg = pdf.new_page(width=950, height=500)
                for j in range(2):
                    n = inicio + j
                    pg.insert_text((15, 40 + j * 16), f"PV {n} - PV {n+1} Rua A 100,000 100,000 PEAD 50 "
                                   "99 99 1,5 1,5 2 3 4 5 6 7 0,60 1 2 3 0 PA1")
            pdf.save(arq)
        notas = [dict(NOTAS[0], de=f"PV {i}", para=f"PV {i+1}") for i in range(1, 5)]
        g = dict(quadro=("GAP_REV03.xlsx", 3), notas=notas)
        paginas = [(arq.name, 4, q) for q in L.ler_quadros_pdf(arq)]
        div = L._revisao_dos_quadros({"": g}, paginas, [(arq.name, 4)])
        self.assertEqual([t["comp"] for t in g["notas"]], [50] * 4)
        self.assertFalse(any("saiu" in d["item"] for d in div))
        g["notas"] = notas
        div = L._revisao_dos_quadros({"": g}, paginas[::-1], [(arq.name, 4)])
        self.assertIs(g["notas"], notas)
        self.assertIn("continuidade", div[0]["item"])

    def test_03_area_em_metros_quadrados(self):
        arq = self.p / "PAV.dxf"
        for unidade, k in [(6, 1), (4, 1000), (5, 100)]:
            doc = ezdxf.new(units=unidade)
            doc.modelspace().add_line((0, 0), (10 * k, 0), dxfattribs={"layer": "GAP"})
            h = doc.modelspace().add_hatch(dxfattribs={"layer": "Pav-Rec Tipo 1"})
            h.paths.add_polyline_path(quad(0, 0, 10 * k, 5 * k), is_closed=True)
            doc.saveas(arq)
            med = L.medir_dwg(arq)
            hs = med["pav_rec"]["hachuras"]
            self.assertEqual((hs[0]["area"], sei_dwg.area_poligono(hs[0]["aneis"][0])), (50, 50))
            self.assertEqual(med["gap"]["redes_medidas"][0]["comp"], 10)
        doc = ezdxf.new(units=4)
        doc.modelspace().add_line((680000, 8150000), (680100, 8150050))
        doc.saveas(arq)
        doc.modelspace().add_line((680000, 8150000), (680010, 8150000), dxfattribs={"layer": "GAP"})
        for unidade in (1, 2, 4):                # UTM em metros com a unidade errada no arquivo, como no acervo
            doc.units = unidade
            doc.saveas(arq)
            self.assertEqual(L.medir_dwg(arq)["gap"]["redes_medidas"][0]["comp"], 10)
        self.assertEqual([L._secao_linha(SimpleNamespace(cell=lambda r, c, v=v: SimpleNamespace(value=v if c == 1 else None)), 1, 1)[0]
                          for v in ("Ø 0,60", "BSTC 0,80", "PEAD 600", "PA1", "CA-PA2")], [0.6, 0.8, 0.6, None, None])

    def test_04_classe_vizinha(self):
        arq = planilha_gap(self.p)
        wb = openpyxl.load_workbook(arq)
        ws = wb["Planilha de Cálculo"]
        ws.move_range("AC7:AC12", cols=-6)
        ws.move_range("X11:X12", cols=-2)
        wb.save(arq)
        t = L.ler_notas_gap(arq)[0]
        self.assertEqual((t["secao"], t["classe"]), (0.6, "PA1"))

    def test_05_aguas_pluviais(self):
        ents = legenda([("Rede de águas pluviais executada em outro contrato", 6), ("Rede de água existente", 4)])
        leg = L.ler_legenda({"ents": ents}, "GAP.dwg")
        self.assertEqual([(t["cor"], t["classe"]) for t in leg], [(6, "executada")])

    def test_06_fim_da_nota(self):
        for fim, esperado in [("PV 9", ""), ("PV-2", "nota")]:
            nota = dict(inicio="PV 1", fim=fim, comp=100, origem="nota")
            self.assertEqual(L._nota_cobre(NOTAS[:1], [nota]), esperado)

    def test_07_titulo_literal(self):
        c = self.planilha(pranchas=[dict(titulo="=1+1")])["Pranchas"]["C3"]
        self.assertEqual((c.value, c.data_type), ("=1+1", "s"))

    def test_08_unidade_do_vertedouro(self):
        r = dict(RES, vertedouro_largura=1, vertedouro_carga=1, vertedouro_cd=1.71)
        for q, esperado in [(1.71, []), ("1,71 m³/s", []), ("1710 L/s", []), ("1710 kg", ["ALERTA"])]:
            registro = itens("reservatorio", dict(r, q_vertedouro_proj=q))
            self.assertEqual([i["status"] for i in registro if i["ref"] == "Vertedouro"], esperado, q)

    def test_09_total_com_rua_sem_corte(self):
        for area, total, esperado in [(0, 900, True), (0, 100, False), (None, 900, False)]:
            vias = [dict(via="A", volume_corte_m3=100),
                    dict(via="B", estacas=[dict(dist_m=d, area_corte_m2=area) for d in (0, 20)])]
            registro = itens("terraplenagem", dict(vias=vias, total_corte_m3=total))
            self.assertEqual(any("Total de corte" in i["texto"] and i["status"] == "VERIFICAR"
                                 for i in registro), esperado)

    def test_10_colunas_da_segunda_via(self):
        a, b = {"via": "A"}, via(via="B", cbr_dimensionamento=10)
        for ordem in ([a, b], [b, a]):
            cab, *linhas = self.planilha(pavimento=ordem)["Pavimento"].values
            valores = dict(zip(cab, linhas[ordem.index(b)]))
            self.assertEqual([valores.get(k) for k in ("H20 exigido (cm)", "Hm exigido (cm)")], [22.6, 33.7])

    def test_11_diametro_do_perfil(self):
        for dn in ("60 cm", "600 mm", 0.6):
            t = dict(pv_mont="PV1", pv_jus="PV2", extensao=40, dn=dn, cota_terreno_mont=801.3,
                     cota_terreno_jus=800.8, cota_fundo_mont=800, cota_fundo_jus=799.5, fora_da_via=False)
            svg = D.figura(D.desenho_automatico("Recobrimento no PV1 e PV2", dict(rede=[t])))
            self.assertIn("DN 0,60", svg)
            self.assertIn("recobrimento 0,64 m", svg)

    def test_12_janela_sem_carimbo(self):
        doc = ezdxf.new(units=6)
        doc.modelspace().add_line((0, 0), (100, 100))
        doc.layouts.active_layout().add_viewport(center=(120, 100), size=(200, 100),
                                                 view_center_point=(50, 50), view_height=120)
        arq = self.p / "planta.dxf"
        doc.saveas(arq)
        sei_dwg.ler_um(arq, self.p / "inv", arq.name)
        self.assertIn("Layout1: imagem p1", (self.p / "inv.txt").read_text())

    def test_13_intervalo_de_chuva(self):
        for tc in (1440, 1440.1, 1441):
            registro = itens("reservatorio", dict(RES, tc_min=tc, volume_proj=1))
            volume = [i["status"] for i in registro if i["ref"] == "Volume"]
            self.assertEqual(volume, ["VERIFICAR"] if tc == 1440 else [])
            if tc > 1440:
                self.assertTrue(any(i["status"] == "ALERTA" and "1.440" in i["texto"] for i in registro))

    def test_14_bacia_de_enrocamento(self):
        for tipo in ("bacia de enrocamento", "bacia em enrocamento", "bacia de enroc.", "tapete de enrocamento"):
            i = itens("dissipadores", [dict(tipo=tipo, v_ms=4, lamina_m=0.05)])[0]
            self.assertEqual(i["status"], "OK" if tipo.startswith("tapete") else "ALERTA", tipo)
