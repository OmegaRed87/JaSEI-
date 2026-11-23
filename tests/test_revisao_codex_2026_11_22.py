"""Furos apontados na revisão técnica de 22/11/2026 (commit c38981e): reservatório sem saída comprovada,
recobrimento na ponta do lançamento, área duplicada em ramais que voltam a se unir, Hn sem CBR do reforço,
estacas em ordem decrescente e planilha .xlsx sem os resultados das fórmulas gravados."""
import tempfile
import unittest
from pathlib import Path

import sei_calculos as C


def secao(ent, ident):
    _, conf = C.conferir(ent)
    return next(s for s in conf.secoes if s["id"] == ident)


class TestReservatorioSemSaida(unittest.TestCase):
    def test_sem_orificio_nem_vazao_nao_marca_ok(self):
        sec = secao({"reservatorio": {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1, "volume_proj": 99999}},
                    "reservatorio")
        saida = [i for i in sec["itens"] if i["ref"] == "Vazão de saída"]
        self.assertEqual([i["status"] for i in saida], ["ALERTA"])
        self.assertIn("não verificada", saida[0]["texto"])
        self.assertIsNone(sec["tabela"][0]["Q saída (m³/s)"])
        self.assertIn("estimado", next(i for i in sec["itens"] if i["ref"] == "Volume")["texto"])

    def test_cd_nao_declarado_diferenca_vira_alerta(self):
        base = {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1, "d_orificio": "300 mm",
                "profundidade_util": 2, "qs_proj": 0.5}
        st = lambda r: [i["status"] for i in secao({"reservatorio": r}, "reservatorio")["itens"]
                        if "não confere" in i["texto"]]
        self.assertEqual(st(base), ["ALERTA"])
        self.assertEqual(st({**base, "cd_orificio": 0.62}), ["VERIFICAR"])


class TestRede(unittest.TestCase):
    def trecho(self, m, j, **kw):
        t = {"pv_mont": m, "pv_jus": j, "extensao": 50, "dn": 600, "cota_fundo_mont": 100, "cota_fundo_jus": 99.5,
             "cota_terreno_mont": 102, "cota_terreno_jus": 101.5, "area_ha": 0}
        t.update(kw)
        return t

    def test_ramais_que_voltam_a_se_unir_nao_dobram_a_area(self):
        rede = [self.trecho("PV1", "PV2", area_ha=1),
                self.trecho("PV2", "PV3", cota_fundo_mont=99.4, cota_fundo_jus=98.9),
                self.trecho("PV2", "PV4", cota_fundo_mont=99.4, cota_fundo_jus=98.9),
                self.trecho("PV3", "PV5", cota_fundo_mont=98.8, cota_fundo_jus=98.3),
                self.trecho("PV4", "PV5", cota_fundo_mont=98.8, cota_fundo_jus=98.3),
                self.trecho("PV5", "PV6", cota_fundo_mont=98.2, cota_fundo_jus=97.7)]
        sec = secao({"rede": rede}, "rede")
        tab = {x["Trecho"]: x for x in sec["tabela"]}
        self.assertAlmostEqual(tab["PV5→PV6"]["Σ Área (ha)"], 1.0)
        self.assertTrue(any("se divide" in i["texto"] for i in sec["itens"]))

    def test_recobrimento_raso_no_lancamento_aparece_na_tabela(self):
        rede = [self.trecho("PV1", "LANÇAMENTO", area_ha=1, cota_terreno_jus=99.5 + 0.34 + 0.6 + 0.07)]
        sec = secao({"rede": rede}, "rede")
        self.assertLess(sec["tabela"][0]["Recobrimento (m)"], 1.0)
        self.assertTrue(any(i["status"] == "ALERTA" and "lançamento" in i["texto"] for i in sec["itens"]))
        sec = secao({"rede": [{**rede[0], "fora_da_via": False}]}, "rede")
        self.assertTrue(any(i["status"] == "VERIFICAR" and "lançamento" in i["texto"] for i in sec["itens"]))


class TestPavimentoHn(unittest.TestCase):
    def test_reforco_sem_cbr_avisa_hn(self):
        v = {"via": "Rua A", "classe": "local com passagem", "N": 1e5, "cbr_subleito": 10, "inclinacao_transversal_pct": 3,
             "camadas": [{"camada": "revestimento", "material": "TSD", "espessura_cm": 2.5},
                         {"camada": "base", "material": "brita graduada", "espessura_cm": 20},
                         {"camada": "reforço do subleito", "material": "cascalho", "espessura_cm": 20}]}
        sec = secao({"pavimento": [v]}, "pavimento")
        self.assertTrue(any(i["ref"].endswith("Hn") and i["status"] == "ALERTA" for i in sec["itens"]))


class TestTerraplenagemOrdem(unittest.TestCase):
    def test_estacas_decrescentes_dao_o_mesmo_volume(self):
        est = [{"estaca": "1", "dist_m": 20, "area_corte_m2": 3, "area_aterro_m2": 0},
               {"estaca": "0", "dist_m": 0, "area_corte_m2": 3, "area_aterro_m2": 0}]
        sec = secao({"terraplenagem": {"vias": [{"via": "Rua A", "estacas": est}]}}, "terraplenagem")
        self.assertAlmostEqual(sec["tabela"][0]["Corte semi-distância (m³)"], 60)


class TestXlsxSemCache(unittest.TestCase):
    def test_formulas_sem_resultado_gravado_sao_recalculadas(self):
        import openpyxl
        import sei_orcamento as O
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "p.xlsx"
            wb = openpyxl.Workbook()
            ws = wb.active
            ws["A1"], ws["A2"], ws["A3"] = 2, 3, "=A1*A2"
            wb.save(arq)
            wv, aviso = O.recalcular_se_preciso(arq, openpyxl.load_workbook(arq),
                                                openpyxl.load_workbook(arq, data_only=True), tmp)
            self.assertEqual(wv.active["A3"].value, 6)
            self.assertIn("recalculad", aviso)


if __name__ == "__main__":
    unittest.main()
