"""2026-11-12.12: classe dos tubos de concreto pela tabela da SEINFRA e pela NBR 8890 (sei_tubos e sei_calculos)."""
import unittest

import sei_calculos as C
import sei_tubos as T


def secao(ent, ident):
    res, conf = C.conferir(ent)
    return next(s for s in conf.secoes if s["id"] == ident)


def com(sec, status, *trechos):
    return [i for i in sec["itens"] if i["status"] == status and all(t in i["ref"] + " " + i["texto"] for t in trechos)]


def trecho(**kw):
    t = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50, "cota_terreno_mont": 800, "cota_terreno_jus": 799.5,
         "cota_fundo_mont": 798.0, "cota_fundo_jus": 797.5, "dn": 400, "area_ha": 0.5}
    t.update(kw)
    return t


def rede(*trechos, **par):
    return {"parametros": {"T": 2, "C": 0.5, "tc_inicial": 10, **par}, "rede": list(trechos)}


class TabelaSeinfraTests(unittest.TestCase):
    def test_faixas_da_planilha(self):
        for dn, prof, classe in ((0.6, 1.72, "PA1"), (0.6, 2.02, "PA1"), (0.6, 2.03, "PA2"), (0.8, 3.89, "PA2"),
                                 (1.0, 4.32, "PA3"), (1.2, 7.44, "PA3"), (1.5, 2.81, "PA1")):
            self.assertEqual(classe, T.classe_seinfra(dn, prof)[0], (dn, prof))

    def test_fora_da_tabela_diz_por_que(self):
        self.assertEqual(("", "profundidade menor que a mínima da tabela (1,96 m)"), T.classe_seinfra(0.8, 1.0))
        self.assertIn("maior que a máxima da tabela (5,71 m)", T.classe_seinfra(0.6, 6.0)[1])
        self.assertIn("diâmetro fora da tabela", T.classe_seinfra(0.4, 2.0)[1])


class NbrTests(unittest.TestCase):
    def test_resistencia_das_classes(self):
        # NBR 8890, Tabela A.5: 40, 60, 90 e 120 kN/m por metro de diâmetro
        self.assertEqual([32, 48, 72, 96], [round(v * 0.8) for v in T.FISSURA_POR_M.values()])
        self.assertEqual(0.072, T.parede(0.8))                       # Tabela A.1, PA1

    def test_classe_sobe_com_a_profundidade_e_com_a_roda(self):
        raso, fundo = T.classe_nbr(1.0, 1.2), T.classe_nbr(1.0, 5.0)
        self.assertLess(T.ordem(raso[0]), T.ordem(fundo[0]))
        self.assertGreater(T.carga(0.8, 0.12, True)["roda"], 5 * T.carga(0.8, 0.12, False)["terra"])
        self.assertEqual(0.0, T.carga(0.8, 0.12, False)["roda"])

    def test_conta_acompanha_a_tabela_da_seinfra(self):
        # no meio de cada faixa da tabela, a conta dá a mesma classe
        for mm, faixas in T.TABELA_SEINFRA.items():
            for classe, mn, mx in faixas:
                dn, prof = mm / 1000, (mn + mx) / 2
                self.assertEqual(classe, T.classe_nbr(dn, prof - dn - T.parede(dn))[0], (mm, classe))


class NaConferenciaTests(unittest.TestCase):
    FUNDO = dict(dn=800, cota_fundo_mont=796.9, cota_fundo_jus=796.4)        # 3,10 m de profundidade: PA-2 na tabela

    def test_projeto_sem_classe_recebe_o_resumo(self):
        sec = secao(rede(trecho(**self.FUNDO)), "rede")
        self.assertTrue(com(sec, "INTERNO", "O projeto não informa a classe dos tubos", "Pela tabela da SEINFRA: PA-2 em 1 trecho",
                            "Pedem PA-2 ou mais pela tabela: PV1→PV2 (PA-2)"))

    def test_classe_declarada_menor_que_a_necessaria(self):
        sec = secao(rede(trecho(**self.FUNDO, classe_tubo="PA-1")), "rede")
        self.assertTrue(com(sec, "INTERNO", "o projeto indica PA-1 e a tabela da SEINFRA pede PA-2", "800 mm com 3,10 m"))
        self.assertTrue(com(sec, "ALERTA", "o projeto indica PA-1, que resiste a 32,0 kN/m", "o que pede PA-2"))
        self.assertFalse(com(sec, "INTERNO", "não informa a classe"))

    def test_classe_declarada_suficiente_nao_gera_apontamento(self):
        sec = secao(rede(trecho(**self.FUNDO), classe_tubo="PA3"), "rede")       # classe única, nos parâmetros
        self.assertFalse(com(sec, "INTERNO", "Classe"))
        self.assertFalse(com(sec, "ALERTA", "Classe do tubo"))


if __name__ == "__main__":
    unittest.main()
