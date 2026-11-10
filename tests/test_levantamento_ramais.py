"""2026-11-09.10: tronco de centro a centro, PV do projeto pelo COTAS_PV, ramais em três grupos, BL↔BL, PV ausente,
com × sem corte, largura da recomposição, restauração por cor de placa, Pav-Rec da cópia sobre a rede e a linha da
nota sem logradouro. Desenhos sintéticos no formato de sei_dwg (sem dwgread)."""
import tempfile
import unittest
from pathlib import Path

import sei_dwg
import sei_levantamento as L

CAM = L.camadas_cad()
R = 2.77


def ent(t, cam="GAP", cor=1, **kw):
    return {"t": t, "cam": cam, "esp": "modelo", "cor": cor, **kw}


def linha(pts, cor=1, cam="GAP"):
    return ent("PLINE", cam, cor, pts=pts, fechada=False)


def caixa(x, y, cor=1):                                 # BL 6 × 1 m
    return ent("PLINE", "GAP", cor, pts=[(x, y), (x + 6, y), (x + 6, y + 1), (x, y + 1)], fechada=True)


def pv(nome, c, cor=1):
    """Círculo do PV, rótulo COTAS_PV 20 m acima e linha de chamada até o círculo."""
    rot = (c[0] + 20, c[1] - 20)
    return [ent("CIRCLE", "GAP", cor, c=c, r=R),
            ent("INSERT", "Cotas GAP", 7, bloco="COTAS_PV", p=rot, sx=1, sy=1, rot=0, atr=[("NOME_PV", nome, rot, 2, 0)]),
            linha([rot, (c[0] + 1, c[1] - 1)], 7, "Cotas GAP")]


def quad(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def hach(cam, aneis, cor=3, padrao="_SOLID"):
    return ent("HATCH", cam, cor, aneis=aneis, area=sei_dwg.area_hachura(aneis), pts=aneis[0], padrao=padrao)


def rede_basica(extra=()):
    """PV 1 (0,0) → PV 2 (100,0) → EX (200,0): tronco desenhado de borda a borda; ramal do PV 1 (12,23 m) até a BL
    em (−3, 15) e BL↔BL de 4 m até a BL em (7, 15); ramal vermelho no EX (avulsa) e azul no EX (fora)."""
    ents = pv("1", (0, 0)) + pv("2", (100, 0)) + pv("EX", (200, 0), 7)
    ents += [linha([(R, 0), (100 - R, 0)]), linha([(100 + R, 0), (200 - R, 0)]),
             caixa(-3, 15), linha([(0, R), (0, 15)]), caixa(7, 15), linha([(3, 15.5), (7, 15.5)]),
             caixa(197, 15), linha([(200, R), (200, 15)]),
             caixa(197, -16), linha([(200, -R), (200, -15)], cor=5)]
    return {"ents": ents + list(extra), "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}


NOTAS = [{"de": "PV 1", "para": "PV 2", "comp": 100.0, "bl": 2, "origem": "quadro l. 10"},
         {"de": "PV 2", "para": "EXIS.", "comp": 100.0, "bl": 0, "origem": "quadro l. 11"},
         {"de": "PV 3", "para": "EXIS.", "comp": 50.0, "bl": 4, "origem": "quadro l. 12"}]


def levantar(des=None, notas=NOTAS, pav_recs=(), nota=(), rest=()):
    rede = L.medir_rede(des or rede_basica(), CAM, "GAP REDE 1.dwg")
    return L.levantar_ramais([("1", rede)], {"1": notas}, list(pav_recs), list(nota), list(rest))


class TroncoEPV(unittest.TestCase):
    def test_tronco_de_centro_a_centro_e_ate_o_existente(self):
        rede, *_ = levantar()
        self.assertEqual([t["dwg"] for t in rede["trechos"]], [100.0, 100.0, None])

    def test_pv_do_quadro_ausente_vira_aviso_e_premissa(self):
        _, ramais, _, premissas, avisos, _ = levantar()
        self.assertIn("PV 3 do quadro não estão desenhados", avisos[0])
        p = next(p for p in premissas if p["id"] == "ramais_pv_ausente:1")
        self.assertEqual((p["n"], p["valor"]), (4, round(4 * (15 - R), 2)))       # nº de BL × média, nunca zero
        self.assertIn("premissa declarada", p["texto"])

    def test_divergencia_de_tronco_acima_de_2_por_cento(self):
        notas = [dict(NOTAS[0], comp=90.0)] + NOTAS[1:]
        *_, divs = levantar(notas=notas)
        self.assertEqual([(d["robo"], d["projetista"]) for d in divs], [(100.0, 90.0)])


class Ramais(unittest.TestCase):
    def test_tres_grupos_e_bl_bl(self):
        _, ramais, *_ = levantar()
        it = [(i["classe"], i["tipo"], i["comp"]) for i in ramais["itens"] if not i["premissa"]]
        self.assertIn(("projeto", "PV-BL", round(15 - R, 2)), it)
        self.assertIn(("projeto", "BL-BL", 4.0), it)
        self.assertIn(("bl_avulsa", "PV-BL", round(15 - R, 2)), it)    # cor do projeto em PV existente
        self.assertIn(("fora", "PV-BL", round(15 - R, 2)), it)         # azul: só informativo
        self.assertEqual(ramais["projeto"]["n"], 3)                     # 2 medidos + a premissa do PV 3

    def test_sem_rotulo_de_pv_nao_mede(self):
        des = rede_basica()
        des["ents"] = [e for e in des["ents"] if e["t"] != "INSERT"]
        self.assertIsNone(L.medir_rede(des, CAM, "x.dwg"))


class Corte(unittest.TestCase):
    def test_rede_sob_pav_rec_todos_com_corte(self):
        pr = {"arquivo": "PAV.dwg", "rotulos": [], "hachuras": [{"aneis": [quad(40, -5, 20, 10)], "area": 200.0,
                                                                  "camada": "Pav-Rec. Tipo 1", "tipo": "1"}]}
        rede, ramais, *_ = levantar(pav_recs=[pr])
        self.assertTrue(rede["subredes"][0]["sob_pavimento"])
        proj = [i for i in ramais["itens"] if i["classe"] == "projeto" and not i["premissa"]]
        self.assertTrue(all(i["corte"] for i in proj))
        self.assertIn("rede sob pavimento existente", proj[0]["motivo_corte"])

    def test_cruzar_asfalto_e_com_corte(self):
        des = rede_basica([linha([(-10, 8), (2, 8)], cor=7, cam="ASFALTO")])        # cruza só o ramal do PV 1
        _, ramais, *_ = levantar(des)
        c = {(i["tipo"], i["classe"]): i["corte"] for i in ramais["itens"] if not i["premissa"]}
        self.assertEqual((c[("PV-BL", "projeto")], c[("BL-BL", "projeto")]), (True, False))
        self.assertEqual(ramais["projeto"]["com_corte"]["n"], 1)

    def test_trecho_na_nota_de_recomposicao(self):
        nota = [{"inicio": "PV-1 Rua A", "fim": "PV-2 Rua A", "comp": 100.2, "origem": "nota l. 31"}]
        rede, *_ = levantar(nota=nota)
        self.assertIn("nota de recomposição (nota l. 31)", rede["subredes"][0]["motivo"])


class Recomposicao(unittest.TestCase):
    def test_largura_do_projetista(self):
        nota = [{"inicio": "BL Rua A", "fim": "PV-1", "comp": 12.0, "tubo": 0.4, "largura_corte": 0.72, "origem": "nota l. 4"}]
        _, ramais, *_ = levantar(nota=nota)
        self.assertEqual((ramais["largura_recomposicao"]["valor"], ramais["largura_recomposicao"]["premissa"]), (0.72, False))

    def test_sem_nota_e_premissa(self):
        _, ramais, _, premissas, *_ = levantar()
        self.assertTrue(ramais["largura_recomposicao"]["premissa"])
        self.assertIn("largura_recomposicao_ramal", [p["id"] for p in premissas])
        self.assertIn("calcada_bl", [p["id"] for p in premissas])          # calçada da BL: sem fonte no DWG


class Restauracao(unittest.TestCase):
    def des(self):
        ents = [hach("0", [quad(i * 20, 0, 20, 9)], cor=32) for i in range(5)]
        ents += [hach("0", [quad(i * 20, 20, 20, 9)], cor=212) for i in range(10)]
        ents += [hach("0", [quad(0, 40, 10, 2)], cor=212, padrao="ANSI31")]            # não é placa
        tx = lambda s, p: ent("TEXT", "0", 7, txt=s, p=p, h=1, rot=0)
        ents += [tx("FRESAGEM DE 3 CM NAS ÁREAS DE SOLUÇÃO 2", (0, 100)),
                 tx("RECAPEMENTO 3CM CBUQ NAS ÁREAS DE SOLUÇÃO 2", (0, 95)),
                 tx("SEÇÃO TIPO DO PAVIMENTO PARA AS SOLUÇÃO 1", (0, 80)),
                 tx("EXECUÇÃO DE SUB-BASE (20CM) E BASE (15CM) EM BGS", (0, 70)),
                 tx("EXECUÇÃO DE CBUQ FAIXA C 5CM NAS ÁREAS DE SOLUÇÃO1", (0, 65))]
        return {"ents": ents, "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}

    def test_placas_por_cor_e_espessuras_das_notas(self):
        r = L.medir_restauracao(self.des(), "REST.dwg")
        self.assertEqual([(c["cor"], c["area"], c["placas"], c["comprimento"], c["largura_media"]) for c in r["cores"]],
                         [(212, 1800.0, 10, 200, 9.0), (32, 900.0, 5, 100, 9.0)])
        self.assertEqual(r["solucoes"], {"2": {"fresagem": 0.03, "cbuq": 0.03},
                                         "1": {"sub-base": 0.2, "base": 0.15, "cbuq": 0.05}})

    def test_cor_solucao_e_sugestao(self):
        *_, rec, premissas, _, _ = levantar(rest=[L.medir_restauracao(self.des(), "REST.dwg")])
        self.assertEqual([(c["cor"], c["solucao_sugerida"]) for c in rec["restauracao"]["cores"]], [(212, "2"), (32, "1")])
        self.assertTrue(rec["restauracao"]["sugestao"])
        self.assertIn("sugestão do robô", next(p["texto"] for p in premissas if p["id"] == "cor_solucao"))


class PavRec(unittest.TestCase):
    def test_copia_sobre_a_rede_e_uniao(self):
        rot = lambda nome, p: ent("INSERT", "Cotas GAP", 7, bloco="COTAS_PV", p=p, sx=1, sy=1, rot=0,
                                  atr=[("NOME_PV", nome, p, 2, 0)])
        cam = "SEINFRA_Hach Pav-Rec. Tipo 1"
        ents = [rot("1", (20, -20)), rot("2", (120, -20)),                          # mesma posição da drenagem
                hach(cam, [quad(40, -5, 20, 10)]), hach(cam, [quad(40, -5, 20, 10)]),   # empilhadas: contam uma vez
                hach(cam, [quad(50, -5, 20, 10), quad(100, 50, 2, 2)]),
                rot("1", (23020, -20)), rot("2", (23120, -20)), hach(cam, [quad(23040, -5, 20, 10)])]   # pranchas
        pr = L.medir_pav_rec({"ents": ents}, CAM, "PAV.dwg")
        *_, rec, _, _, _ = levantar(pav_recs=[pr])
        self.assertAlmostEqual(rec["pav_rec"]["uniao"], 304.0, delta=1.5)
        self.assertEqual(rec["pav_rec"]["tipos"]["1"]["hachuras"], 3)
        self.assertIn("1 hachura(s) da outra cópia", rec["pav_rec"]["copia"])


class NotaPav(unittest.TestCase):
    def test_linha_sem_logradouro_conta(self):
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "NOTA"
        ws.append(["LOCALIZAÇÃO", None, None, None, None, None, None, "TRECHO"])
        ws.append([None, "LARGURA DA PISTA (m)", "Ø TUBOS (cm)", "COMPRIMENTO DO CORTE (m)", "LARGURA DO CORTE (cm)",
                   "Área (m²)", "ABAULAMENTO", "INICIO", "FIM"])
        ws.append(["Av. São Francisco", "7 (Duplicada)", 40, 15.04, 72, 10.83, "SIMPLES", "BL", "PV-12"])
        ws.append([None, None, 40, 18.81, 72, 13.54, "SIMPLES", "BL", "PV-12"])        # célula mesclada acima
        with tempfile.TemporaryDirectory() as tmp:
            wb.save(Path(tmp) / "nota.xlsx")
            r = L.ler_nota_pav(Path(tmp) / "nota.xlsx")
        self.assertEqual([(x["local"], x["largura"], x["comp"], x["tubo"], x["largura_corte"]) for x in r],
                         [("Av. São Francisco", 7.0, 15.04, 0.4, 0.72), ("Av. São Francisco", 7.0, 18.81, 0.4, 0.72)])


if __name__ == "__main__":
    unittest.main()
