"""2026-11-11 (Task 11): legenda do projeto que separa rede e boca de lobo "a ser executada", "existente" e "executada
em outro contrato". Só o que é a executar entra no orçamento; o resto é somado à parte e relatado. Desenhos sintéticos
no formato de sei_dwg (sem dwgread), no padrão de test_levantamento_ramais."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sei_dwg
import sei_levantamento as L
from tests.test_levantamento_quadros import planilha_gap
from tests.test_levantamento_ramais import CAM, R, caixa, ent, linha, pv

TRES = (("Rede existente", 7), ("Rede executada em outro contrato", 6), ("Rede a ser executada", 1),
        ("Boca de lobo existente", 7), ("Boca de lobo executada em outro contrato", 6),
        ("Boca de lobo a ser executada", 1))


def legenda(itens, x=500.0, y=-200.0, esp="folha"):
    """Quadro "LEGENDAS:" como o da João Leite: texto h 1,5 e, 2 m à esquerda, a amostra (linha para rede, retângulo
    para boca de lobo) na cor da classe."""
    out = [dict(ent("TEXT", "GAP COMPLEMENTO", 7, p=(x - 20, y + 4), h=1.95, rot=0, txt="LEGENDAS:"), esp=esp)]
    for k, (txt, cor) in enumerate(itens):
        yk = y - 4 * k
        out.append(dict(ent("TEXT", "GAP COMPLEMENTO", 7, p=(x, yk), h=1.5, rot=0, txt=txt), esp=esp))
        if txt.lower().startswith("boca"):
            amostra = ent("PLINE", "GAP", cor, pts=[(x - 8.4, yk - 0.6), (x - 2.2, yk - 0.6), (x - 2.2, yk + 2.1),
                                                    (x - 8.4, yk + 2.1)], fechada=True)
        else:
            amostra = linha([(x - 9.7, yk + 0.7), (x - 2.1, yk + 0.7)], cor)
        out.append(dict(amostra, esp=esp))
    return out


def desenho(leg=TRES, extra=()):
    """PV 1 (0,0) → PV 2 (100,0) a executar (vermelho); PV 2 → PV 3 (200,0) executado em outro contrato (magenta);
    PV 3 → EX (300,0) a executar. Ramais: PV 1 vermelho (BL vermelha), PV 3 magenta (BL magenta), EX vermelho
    (BL avulsa) e EX branco (existente)."""
    ents = pv("1", (0, 0)) + pv("2", (100, 0)) + pv("3", (200, 0), 6) + pv("EX", (300, 0), 7)
    ents += [linha([(R, 0), (100 - R, 0)]), linha([(100 + R, 0), (200 - R, 0)], 6), linha([(200 + R, 0), (300 - R, 0)]),
             caixa(-3, 15), linha([(0, R), (0, 15)]),
             caixa(197, 15, 6), linha([(200, R), (200, 15)], 6),
             caixa(297, 15), linha([(300, R), (300, 15)]),
             caixa(297, -16, 7), linha([(300, -R), (300, -15)], 7)]
    return {"ents": ents + legenda(leg) + list(extra), "blocos": {}, "unid": 6, "folhas": [], "aviso": ""}


NOTAS = [{"de": "PV 1", "para": "PV 2", "comp": 100.0, "bl": 1, "secao": 0.6, "tipo": "simples", "origem": "q l. 10"},
         {"de": "PV 2", "para": "PV 3", "comp": 100.0, "bl": 3, "secao": 0.8, "tipo": "simples", "origem": "q l. 11"},
         {"de": "PV 3", "para": "EXIS.", "comp": 100.0, "bl": 1, "secao": 0.8, "tipo": "simples", "origem": "q l. 12"}]


def levantar(des):
    rede = L.medir_rede(des, CAM, "GAP REDE 2.dwg")
    return L.levantar_ramais([("2", rede)], {"2": NOTAS}, [], [], [])


def classes(ramais):
    return sorted((i["pv"], i["cor"], i["classe"]) for i in ramais["itens"] if i["tipo"] == "PV-BL")


class LerLegenda(unittest.TestCase):
    def test_texto_cor_classe_e_copias_contam_uma_vez(self):
        des = desenho()
        des["ents"] += legenda(TRES, x=900.0)                  # a mesma legenda em outra prancha
        leg = L.ler_legenda(des, "GAP REDE 2.dwg")
        self.assertEqual(sorted((x["tipo"], x["cor"], x["classe"]) for x in leg),
                         [("bl", 1, "a_executar"), ("bl", 6, "executada"), ("bl", 7, "existente"),
                          ("rede", 1, "a_executar"), ("rede", 6, "executada"), ("rede", 7, "existente")])
        x = next(x for x in leg if x["cor"] == 6 and x["tipo"] == "rede")
        self.assertEqual(x["texto"], "Rede executada em outro contrato")

    def test_material_nao_muda_a_classe(self):
        leg = L.ler_legenda({"ents": legenda([("Rede a ser executada em concreto", 1),
                                              ("Rede a ser executada em Pead/Rib Loc", 4)])}, "R1.dwg")
        self.assertEqual(sorted((x["cor"], x["classe"]) for x in leg), [(1, "a_executar"), (4, "a_executar")])

    def test_so_vale_texto_no_bloco_do_titulo_e_da_drenagem(self):
        leg = legenda([("Rede a ser executada", 1), ("Rede de esgoto existente", 4), ("Rede de água existente", 3)])
        solto = [ent("TEXT", "GAP", 7, p=(52, 3), h=1.5, rot=0, txt="REDE EXISTENTE Ø 0,60"),
                 linha([(40, 3.7), (50, 3.7)], 7)]               # anotação ao lado de tubo, sem título
        lidos = L.ler_legenda({"ents": leg + solto}, "R.dwg")
        self.assertEqual([(x["cor"], x["classe"]) for x in lidos], [(1, "a_executar")])

    def test_mtext_com_ponto_no_topo(self):
        out = [dict(ent("TEXT", "GAP", 7, p=(480, -196), h=1.95, rot=0, txt="LEGENDAS:"), esp="folha")]
        for k, (txt, cor) in enumerate((("Rede existente", 7), ("Rede executada em outro contrato", 6),
                                        ("Rede a ser executada", 1))):
            y = -200 - 3 * k                                    # 2 alturas entre as linhas; ponto no topo do texto
            out.append(dict(ent("TEXT", "GAP", 7, p=(500, y), h=1.5, rot=0, txt=txt, ancora=1), esp="folha"))
            out.append(dict(linha([(490, y - 0.75), (497.9, y - 0.75)], cor), esp="folha"))
        lidos = L.ler_legenda({"ents": out}, "R.dwg")
        self.assertEqual(sorted((x["cor"], x["classe"]) for x in lidos),
                         [(1, "a_executar"), (6, "executada"), (7, "existente")])

    def test_amostra_pela_camada_vem_com_a_cor_da_camada(self):
        import ezdxf
        doc = ezdxf.new()
        doc.layers.add("GAP", color=7)
        msp = doc.modelspace()
        msp.add_text("LEGENDA", height=1.95, dxfattribs={"layer": "GAP", "insert": (0, 4)})
        for k, (txt, cor) in enumerate((("Rede existente", 256), ("Rede a ser executada", 1))):
            msp.add_text(txt, height=1.5, dxfattribs={"layer": "GAP", "insert": (10, -4 * k)})
            msp.add_line((0, -4 * k + 0.7), (8, -4 * k + 0.7), dxfattribs={"layer": "GAP", "color": cor})
        msp.add_mtext("Rede a ser executada", dxfattribs={"layer": "GAP", "insert": (10, -8 + 1.5), "char_height": 1.5,
                                                          "attachment_point": 1})
        with tempfile.TemporaryDirectory() as tmp:
            doc.saveas(Path(tmp) / "a.dxf")
            des = sei_dwg.do_dxf(Path(tmp) / "a.dxf")
        self.assertEqual(sorted((x["cor"], x["classe"]) for x in L.ler_legenda(des, "a.dxf")),
                         [(1, "a_executar"), (7, "existente")])
        self.assertEqual(next(e for e in des["ents"] if e.get("ancora"))["ancora"], 1)   # MTEXT: ponto no topo


class Classificacao(unittest.TestCase):
    def test_tres_classes_tronco_ramais_e_relato(self):
        rede, ramais, _, premissas, avisos, _ = levantar(desenho())
        cl = {(t["de"], t["para"]): t["classe"] for t in rede["trechos"]}
        self.assertEqual(cl, {("PV 1", "PV 2"): "a_executar", ("PV 2", "PV 3"): "executada",
                              ("PV 3", "EXIS."): "a_executar"})
        self.assertEqual(classes(ramais), [("1", 1, "projeto"), ("3", 6, "executada"), ("EX", 1, "bl_avulsa"),
                                           ("EX", 7, "existente")])
        self.assertEqual((ramais["executada"]["n"], ramais["existente"]["n"]), (1, 1))
        fora = rede["fora_do_orcamento"]
        self.assertEqual([(t["de"], t["comp"], t["secao"], t["bl"]) for t in fora["trechos"]], [("PV 2", 100.0, 0.8, 3)])
        self.assertIn("legenda do projeto: Rede executada em outro contrato", fora["trechos"][0]["origem"])
        self.assertEqual(rede["bocas_de_lobo"]["executada"], 1)
        txt = " ".join(avisos)
        self.assertIn("ficou fora do orçamento", txt)
        self.assertIn("100,00 m", txt)
        self.assertIn("Ø 0,80", txt)
        self.assertEqual(next(p for p in premissas if p["id"] == "calcada_bl")["n"], 2)   # só as BL a executar

    def test_trechos_a_executar_tira_do_quadro_o_executado(self):
        rede, *_ = levantar(desenho())
        ts = L.trechos_a_executar(NOTAS, "2", rede)
        self.assertEqual([(t["de"], t["comp"]) for t in ts], [("PV 1", 100.0), ("PV 2", 0), ("PV 3", 100.0)])
        self.assertEqual(L.trechos_a_executar(NOTAS, "1", rede), NOTAS)    # outra rede: nada muda

    def test_poco_de_ligacao_fica_e_pv_existente_nao_conta(self):
        rede, *_ = levantar(desenho())
        ts = {t["de"]: t for t in L.trechos_a_executar(NOTAS, "2", rede)}
        # PV 2 (vermelho, recebe PV 1–PV 2 a executar) com saída executada: fica só o PV, sem tubo nem BL
        self.assertEqual((ts["PV 2"]["comp"], ts["PV 2"]["bl"], ts["PV 2"].get("pv_ligacao")), (0, 0, True))
        self.assertIn("poço de ligação à rede executada", ts["PV 2"]["origem"])
        # PV 3 (magenta) com saída a executar: o tubo entra, o PV não
        self.assertTrue(ts["PV 3"].get("pv_existente"))
        self.assertEqual(ts["PV 3"]["comp"], 100.0)
        self.assertFalse(ts["PV 1"].get("pv_existente") or ts["PV 1"].get("pv_ligacao"))

    def test_pv_que_so_recebe_executado_sai_junto(self):
        notas = NOTAS[:1] + [dict(NOTAS[1], de="PV 2", para="PV 3")]
        des = desenho()
        for e in des["ents"]:                                 # PV 1–PV 2 também executado; PV 1 e PV 2 magenta
            if e["t"] == "CIRCLE" and e["c"] in ((0, 0), (100, 0)) or e["t"] == "PLINE" and e.get("pts") == [(R, 0),
                                                                                                    (100 - R, 0)]:
                e["cor"] = 6
        rede = L.medir_rede(des, CAM, "GAP REDE 2.dwg")
        r, *_ = L.levantar_ramais([("2", rede)], {"2": notas}, [], [], [])
        self.assertEqual(L.trechos_a_executar(notas, "2", r), [])

    def test_legenda_so_com_duas_classes(self):
        leg = [x for x in TRES if "executada em outro" not in x[0]]
        rede, ramais, _, _, avisos, _ = levantar(desenho(leg))
        self.assertEqual({t["classe"] for t in rede["trechos"]}, {"a_executar", None})
        self.assertEqual(rede["fora_do_orcamento"]["trechos"], [])
        self.assertIn(("3", 6, "projeto"), classes(ramais))           # cor 6 fora da legenda: regra antiga
        self.assertTrue(any("cor 6" in a and "não está na legenda" in a for a in avisos), avisos)

    def test_sem_legenda_regra_antiga_com_alerta(self):
        des = desenho(())
        des["ents"] = [e for e in des["ents"] if e.get("txt") != "LEGENDAS:"]
        rede, ramais, _, _, avisos, _ = levantar(des)
        self.assertEqual({t["classe"] for t in rede["trechos"]}, {None})
        self.assertEqual(classes(ramais), [("1", 1, "projeto"), ("3", 6, "projeto"), ("EX", 1, "bl_avulsa"),
                                           ("EX", 7, "fora")])
        self.assertEqual(avisos, [])                           # obra nova (escopo não dito): sem legenda é o normal
        rede = L.medir_rede(des, CAM, "GAP REDE 2.dwg")
        avisos = L.levantar_ramais([("2", rede)], {"2": NOTAS}, [], [], [], escopo="parcial", o_que_entra="x")[4]
        self.assertTrue(any("não traz legenda" in a for a in avisos), avisos)   # pedido parcial: avisa

    def test_titulo_sem_amostra_legivel_avisa_que_nao_leu(self):
        des = desenho()
        des["ents"] = [e for e in des["ents"] if not (e.get("esp") == "folha" and e["t"] == "PLINE")]
        _, _, _, _, avisos, _ = levantar(des)
        self.assertTrue(any("não foi possível ler a legenda" in a for a in avisos), avisos)

    def test_cor_em_duas_classes_diz_que_a_legenda_se_contradiz(self):
        des = desenho(extra=legenda([("Rede existente", 6)], x=900.0))
        rede, _, _, _, avisos, _ = levantar(des)
        self.assertNotIn("executada", {t["classe"] for t in rede["trechos"]})
        self.assertTrue(any("cor 6" in a and "duas classes" in a for a in avisos), avisos)
        self.assertFalse(any("cor 6" in a and "não está na legenda" in a for a in avisos), avisos)

    def test_cor_fora_da_legenda_fica_na_regra_antiga(self):
        extra = [caixa(297, 30, 5), linha([(300 + R, 1), (300, 30)], 5)]
        _, ramais, _, _, avisos, _ = levantar(desenho(extra=extra))
        self.assertIn(("EX", 5, "fora"), classes(ramais))
        self.assertTrue(any("cor 5" in a and "não está na legenda" in a for a in avisos), avisos)


def sem_legenda():
    des = desenho(())
    des["ents"] = [e for e in des["ents"] if e.get("txt") != "LEGENDAS:"]
    return des


class Escopo(unittest.TestCase):
    """Task 12: o escopo do pedido (demanda.escopo) muda os avisos, não o que a legenda tira do orçamento."""
    def rodar(self, des, escopo=None, o_que_entra=None):
        rede = L.medir_rede(des, CAM, "GAP REDE 2.dwg")
        return L.levantar_ramais([("2", rede)], {"2": NOTAS}, [], [], [], escopo=escopo, o_que_entra=o_que_entra)

    def test_obra_nova_sem_legenda_nenhum_aviso_de_legenda(self):
        for escopo in (None, "tudo"):
            avisos = self.rodar(sem_legenda(), escopo)[4]
            self.assertFalse([a for a in avisos if "legenda" in a.lower() or "executad" in a], (escopo, avisos))

    def test_obra_nova_com_executado_contradiz_em_primeiro_lugar(self):
        rede, _, _, _, avisos, _ = self.rodar(desenho(), "tudo")
        self.assertTrue(avisos[0].startswith("O processo pede obra nova, mas o projeto marca 100,00 m de rede"),
                        avisos[0])
        self.assertIn("deixei fora. Confirme se é remanescente.", avisos[0])
        ts = {t["de"]: t for t in L.trechos_a_executar(NOTAS, "2", rede, decidir_executado=True)}
        self.assertEqual((ts["PV 2"]["comp"], ts["PV 2"]["comp_projeto"], ts["PV 2"]["fora_legenda"]), (0, 100.0, True))
        self.assertIn("decidir", ts["PV 2"]["origem"])
        avisos = self.rodar(desenho())[4]                       # sem escopo: a mesma contradição, em primeiro
        self.assertIn("Confirme se é remanescente", avisos[0])

    def test_remanescente(self):
        avisos = self.rodar(desenho(), "remanescente")[4]
        self.assertFalse(any("obra nova" in a or "não separa" in a for a in avisos), avisos)
        self.assertTrue(any("ficou fora do orçamento" in a for a in avisos))
        avisos = self.rodar(sem_legenda(), "remanescente")[4]
        self.assertEqual(avisos[0], "O processo pede só o remanescente, mas o projeto não separa o que já foi "
                                    "executado: orcei tudo. Peça o levantamento do que foi executado.")
        leg = [x for x in TRES if "executada em outro" not in x[0]]   # legenda sem "executada": também não separa
        self.assertTrue(self.rodar(desenho(leg), "remanescente")[4][0].startswith("O processo pede só o remanescente"))

    def test_parcial_e_a_confirmar(self):
        avisos = self.rodar(sem_legenda(), "parcial", "a rede 2")[4]
        self.assertEqual(avisos[0], "O pedido é só de a rede 2: o robô mediu o projeto inteiro; retire nas decisões o "
                                    "que não entra.")
        avisos = self.rodar(desenho(), "a confirmar")[4]
        self.assertIn("não fechou o escopo", avisos[0])
        self.assertIn("100,00 m de rede", avisos[0])

    def test_aviso_diz_o_que_incluir_devolve(self):
        avisos = self.rodar(desenho(), "tudo")[4]
        self.assertIn("devolve o tubo, os poços de visita e as bocas de lobo desses trechos; os 1 ramal(is) "
                      "(", avisos[0])
        self.assertIn("não voltam: lance-os nos itens de ramal", avisos[0])
        rede = self.rodar(desenho(), "tudo")[0]
        t = {x["de"]: x for x in L.trechos_a_executar(NOTAS, "2", rede, decidir_executado=True)}["PV 2"]
        self.assertEqual(t["bl_projeto"], 3)

    def test_so_ramal_executado_sem_tronco(self):
        des = desenho()
        for e in des["ents"]:                                   # tronco PV 2–3 e o PV 3 vermelhos: só o ramal é magenta
            if e["t"] == "PLINE" and e.get("pts") == [(100 + R, 0), (200 - R, 0)] or e["t"] == "CIRCLE" and e["c"] == (200, 0):
                e["cor"] = 1
        avisos = self.rodar(des, "tudo")[4]
        self.assertTrue(avisos[0].startswith("O processo pede obra nova, mas o projeto marca 1 ramal(is)"), avisos[0])
        self.assertNotIn("0,00 m", avisos[0])
        self.assertIn("não há item de decisão para incluir", avisos[0])

    def test_a_confirmar_sem_executado_e_parcial_com_executado(self):
        avisos = self.rodar(sem_legenda(), "a confirmar")[4]
        self.assertEqual(avisos[0], "A análise do processo não fechou o escopo (obra nova ou remanescente) e o "
                                    "projeto não separa o que já foi executado: orcei tudo. Confirme o escopo.")
        rede, _, _, _, avisos, _ = self.rodar(desenho(), "parcial", "a rede 2")
        self.assertTrue(avisos[0].startswith("O pedido é só de a rede 2"), avisos[0])
        self.assertTrue(any("ficou fora do orçamento" in a for a in avisos[1:]))
        self.assertEqual([t["de"] for t in L.trechos_a_executar(NOTAS, "2", rede)], ["PV 1", "PV 2", "PV 3"])

    def test_rede_existente_nao_contradiz(self):
        des = desenho()
        for e in des["ents"]:
            if e["t"] == "PLINE" and e.get("pts") == [(100 + R, 0), (200 - R, 0)] or e["t"] == "CIRCLE" and e["c"] == (200, 0):
                e["cor"] = 7
        for e in list(des["ents"]):                             # tira o ramal e a BL magentas do PV 3
            if e.get("cor") == 6 and e.get("esp") == "modelo":
                des["ents"].remove(e)
        rede, _, _, _, avisos, _ = self.rodar(des, "tudo")
        self.assertIn("existente", {t["classe"] for t in rede["trechos"]})
        self.assertFalse(any("obra nova" in a for a in avisos), avisos)
        ts = L.trechos_a_executar(NOTAS, "2", rede, decidir_executado=True)  # existente: fora, sem item de decisão
        self.assertEqual([(t["de"], t["comp"], bool(t.get("fora_legenda"))) for t in ts],
                         [("PV 1", 100.0, False), ("PV 2", 0, False), ("PV 3", 100.0, False)])


class PeloLevantamento(unittest.TestCase):
    def test_quadro_da_revisao_nova_e_classificado_e_o_executado_sai(self):
        """Quadro XLS rev 03 (PV 1–2, PV 2–3) e quadro do PDF REV04 com PV 3–EXIS. a mais; no desenho, PV 2–3 e
        PV 3–EX são executados. A legenda tem de ser aplicada ao quadro da revisão nova."""
        des = desenho()
        for e in des["ents"]:
            if e["t"] == "PLINE" and e.get("pts") == [(200 + R, 0), (300 - R, 0)]:
                e["cor"] = 6
            if e["t"] == "CIRCLE" and e["c"] == (100, 0):
                e["cor"] = 6                                    # PV 2 desenhado como executado
        novo = [dict(t, origem=f"PDF REV04 (pág. 2), quadro {t['de']}") for t in NOTAS]
        with tempfile.TemporaryDirectory() as tmp:
            quadro = planilha_gap(tmp)                          # GAP_REDE 1_rev 03.xlsx
            dwg, pdf = Path(tmp) / "GAP_REDE 1_rev 03.dwg", Path(tmp) / "Projeto Básico de GAP_REV04.pdf"
            dwg.write_bytes(b"AC1027")
            pdf.write_bytes(b"%PDF")
            med = {"gap": {"casados": [], "pv": 0}, "pav": {"areas": []}, "arquivo": dwg.name,
                   "rede": L.medir_rede(des, CAM, dwg.name), "pav_rec": None, "restauracao": None}
            with mock.patch.object(L, "medir_dwg", return_value=med), \
                    mock.patch.object(L, "medir_pdf", return_value={"rotulos": []}), \
                    mock.patch.object(L, "ler_quadros_pdf", return_value=[novo]):
                lev = L.levantamento([quadro, dwg, pdf], escopo="remanescente")
        self.assertEqual([(t["de"], t["para"]) for t in lev["rede"]["trechos"]],
                         [("PV 1", "PV 2"), ("PV 2", "PV 3"), ("PV 3", "EXIS.")])
        # PV 2 recebe PV 1–2 (a executar): fica como poço de ligação; PV 3 só recebe executado: sai
        self.assertEqual([(t["de"], t["comp"]) for t in lev["gap"]["trechos"]], [("PV 1", 100.0), ("PV 2", 0)])
        self.assertEqual(sorted(t["de"] for t in lev["rede"]["fora_do_orcamento"]["trechos"]), ["PV 2", "PV 3"])


if __name__ == "__main__":
    unittest.main()
