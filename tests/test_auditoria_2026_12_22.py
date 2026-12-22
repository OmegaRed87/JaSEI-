"""2026-12-22: unidade escrita nos cálculos, revisão de preços sem zerar item e limite do painel por prefixo IPv6."""
import unittest
from email.message import Message

import sei_calculos as C
import sei_desenho as D
import sei_orcamento as O
import sei_painel as P


class TestUnidades(unittest.TestCase):
    def test_converte_para_a_unidade_do_campo(self):
        for chave, escrito, esperado in (
                ("area_ha", "17576,84 m²", 1.757684), ("area_ha", "50.000 m2", 5), ("area_ha", "0,02 km²", 2),
                ("area_km2", "250 ha", 2.5), ("largura_m", "50 cm", 0.5), ("base_m", "1250 mm", 1.25),
                ("extensao", "1,2 km", 1200), ("cota_fundo_mont", "79960 cm", 799.6), ("talvegue_km", "2100 m", 2.1),
                ("H_declarado_cm", "0,38 m", 38), ("area_corte_m2", "0,01 ha", 100), ("dn_mm", "0,3 m", 300)):
            self.assertAlmostEqual(C.num(C.nas_unidades({chave: escrito})[chave]), esperado, msg=(chave, escrito))

    def test_nao_mexe_no_que_ja_esta_certo(self):
        ent = {"area_ha": "3,2 ha", "extensao": 48.5, "declividade_m_m": "0,5%", "volume_proj": "22.811,00 m3",
               "via": "Rua 5 m", "tc_min": "12 min", "dn": "0,60 m", "q_m3s": "1655,45 L/s", "lamina": "13 cm"}
        self.assertEqual(C.nas_unidades(ent), ent)

    def test_unidade_de_outra_grandeza_vira_nao_informado(self):
        self.assertIsNone(C.nas_unidades({"area_ha": "200 m"})["area_ha"])

    def test_metros_nao_reinterpreta_o_convertido(self):          # 6 sem unidade seria lido como 6 mm
        self.assertEqual(C.metros(C.nas_unidades({"base_m": "600 cm"})["base_m"]), 6)

    def test_rede_em_m2_da_a_mesma_conta_que_em_ha(self):
        def tabela(area):
            t = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50, "cota_terreno_mont": 800, "cota_terreno_jus": 799,
                 "cota_fundo_mont": 798.5, "cota_fundo_jus": 797.9, "dn": 400, "area_ha": area}
            return C.conferir({"rede": [t]})[1].secoes[0]["tabela"]
        self.assertEqual(tabela("12000 m²"), tabela(1.2))

    def test_desenho_usa_a_mesma_conversao(self):
        d = D.desenho_automatico("Aterro no subleito da Rua Alfa", {"terraplenagem": {"vias": [
            {"via": "Rua Alfa", "estacas": [{"dist_m": "0,02 km"}, {"dist_m": 40}]}]}})
        self.assertEqual(C.num(d["estacas"][0]["dist_m"]), 20)


class TestRevisao(unittest.TestCase):
    def simular(self, quant, preco):
        it = {"aba": "A", "item": "1", "tabela": "SINAPI REF.", "codigo": "1", "descricao": "", "un": "", "dt": None,
              "quant": quant, "unit": 12.0, "fator": 1.0, "parcial": 120.0, "usa_dt": False}
        return O.simular_revisao({"regime": "onerado", "lista": [it]},
                                 {"SINAPI": {"onerado": {"composicao": {"1": [preco, "", ""]}}, "_mes": "2026-11"}})

    def test_sem_quantidade_ou_preco_mantem_o_parcial(self):
        for quant, preco in ((None, 15.0), (0, 15.0), (10, 0), (10, None)):
            r = self.simular(quant, preco)
            self.assertEqual((r["total_novo"], r["atualizados"], r["mantidos"]), (120.0, 0, 1), (quant, preco))
            self.assertEqual(r["itens"][0]["fonte_nova"], "não atualizado")

    def test_item_completo_continua_atualizado(self):
        r = self.simular(10, 15.0)
        self.assertEqual((r["total_novo"], r["atualizados"]), (150.0, 1))


class TestLimitePainel(unittest.TestCase):
    def ip(self, xff):
        h = object.__new__(P.Atendente)
        h.client_address, h.headers = ("127.0.0.1", 0), Message()
        h.headers["X-Forwarded-For"] = xff
        return h._ip()

    def test_ipv6_do_mesmo_prefixo_conta_junto(self):
        self.assertEqual(self.ip("2001:db8:1:2::1"), self.ip("2001:db8:1:2:abcd::9"))
        self.assertNotEqual(self.ip("2001:db8:1:2::1"), self.ip("2001:db8:1:3::1"))

    def test_ipv4_continua_inteiro(self):
        self.assertEqual(self.ip("192.0.2.5"), "192.0.2.5")
        self.assertEqual(self.ip("::ffff:192.0.2.5"), "192.0.2.5")


if __name__ == "__main__":
    unittest.main()
