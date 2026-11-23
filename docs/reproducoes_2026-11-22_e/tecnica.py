"""Entradas sintéticas e contas independentes para a conferência técnica."""
import math
import unittest

import sei_calculos as C


def secao(**entrada):
    resultado, _ = C.conferir(entrada)
    chave = next(iter(entrada))
    return next(s for s in resultado["secoes"] if s["id"] == chave)


class Tecnica(unittest.TestCase):
    def test_c1_recobrimento_com_uma_cota(self):
        trecho = dict(pv_mont="PV1", pv_jus="PV2", extensao=40,
                      cota_fundo_mont=100, cota_fundo_jus=99, cota_terreno_mont=101,
                      dn=600, area_ha=0.1, fora_da_via=False)
        parcial = secao(rede=[trecho])
        completo = secao(rede=[dict(trecho, cota_terreno_jus=102)])
        avisos = lambda s: [i["status"] for i in s["itens"] if "Recobrimento estimado" in i["texto"]]
        print(f"C1 montante=0,34 m; jusante ausente → {avisos(parcial)}; com jusante profundo → {avisos(completo)}; esperado=VERIFICAR em ambos")
        self.assertIsNone(parcial["tabela"][0]["Recobrimento (m)"])
        self.assertEqual(completo["tabela"][0]["Recobrimento (m)"], .34)
        self.assertEqual(avisos(parcial), [])
        self.assertEqual(avisos(completo), ["VERIFICAR"])

    def test_c2_espessura_substituicao(self):
        via = dict(via="Via sintética", cbr_subleito=1.5, cbr_substituicao=10)
        metros = secao(pavimento=[dict(via, espessura_substituicao_cm="1,00 m")])
        centimetros = secao(pavimento=[dict(via, espessura_substituicao_cm=100)])
        dner = lambda s: [i["texto"] for i in s["itens"] if "substituir pelo menos" in i["texto"]]
        print(f"C2 1,00 m → {dner(metros)}; 100 cm → {dner(centimetros)}; esperado=sem aviso em ambos")
        self.assertEqual(len(dner(metros)), 1)
        self.assertFalse(dner(centimetros))

    def test_c3_sarjeta_capacidade_bl(self):
        dados = dict(pv_mont="PV1", pv_jus="PV2", via="RUA", area_ha=8,
                     declividade_pct=2, tc=10, decl_transv_pct=3, n_bl=2)
        litros = secao(sarjetas=[dict(dados, cap_bl_ls=60)])
        metros = secao(sarjetas=[dict(dados, cap_bl_ls="0,06 m³/s")])
        celula = "Capac. BL (L/s)"
        print(f"C3 capacidade por BL: 60 L/s → {litros['tabela'][0][celula]}; "
              f"0,06 m³/s → {metros['tabela'][0][celula]}; esperado=60/60")
        for resultado, capacidade in ((litros, 60), (metros, 0.06)):
            linha = resultado["tabela"][0]
            escape = next(i["texto"] for i in resultado["itens"] if "Vazão que passa pelas" in i["texto"])
            esperado_na_saida = linha["Q (L/s)"] - 2 * capacidade
            numero = float(escape.split(": ", 1)[1].split(" L/s", 1)[0].replace(".", "").replace(",", "."))
            self.assertEqual(linha[celula], capacidade)
            self.assertAlmostEqual(numero, esperado_na_saida, delta=0.1)
            print(f"  escape reportado={numero:.1f} L/s para capacidade interpretada de {capacidade:g} L/s por BL")

    def test_c4_canal_vazao_negativa(self):
        dados = dict(base_m=2, altura_m=1, talude_z=0, n=.02, declividade=1)
        # Canal retangular com lâmina de 0,5 m, área de 1 m² e perímetro molhado de 3 m.
        q = (1 / 3) ** (2 / 3) * math.sqrt(.01) / .02
        controle = secao(canais=[dict(dados, q_m3s=q)])
        self.assertEqual(controle["tabela"][0]["Lâmina Manning (m)"], .50)
        invalido = secao(canais=[dict(dados, q_m3s=-.5)])
        linha = invalido["tabela"][0]
        print(f"C4 Q=-0,5 m³/s → lâmina={linha['Lâmina Manning (m)']}, V={linha['V (m/s)']:.3g}, avisos={len(invalido['itens'])}; esperado=diagnóstico e sem resultado hidráulico")
        self.assertLess(linha["V (m/s)"], -1e12)
        self.assertFalse(invalido["itens"])


if __name__ == "__main__":
    unittest.main()
