"""Composições abertas do SINAPI e do SICRO: índice analítico, abertura com preços e SICRO desonerado."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

import sei_composicoes as C
import sei_tabelas

REAL_SINAPI = sei_tabelas.DL / "sinapi" / "2026-08" / "extraido-xlsx" / "SINAPI_Referência_2026_08.xlsx"
REAL_SICRO = sei_tabelas.DL / "sicro" / "obras" / "2026-07" / "extraido" / \
    "GO 07-2026 Relatório Analítico de Composições de Custos.xlsx"


def _sinapi(destino):
    """Aba Analítico no leiaute real (cabeçalho na linha 10)."""
    wb = openpyxl.Workbook()
    wb.active.title = "Menu"
    ws = wb.create_sheet("Analítico")
    for _ in range(9):
        ws.append(["SINAPI"])
    ws.append(["Grupo", "Código da\nComposição", "Tipo Item", "Código do\nItem", "Descrição", "Unidade",
               "Coeficiente", "Situação"])
    g = "Drenagem"
    ws.append([g, 92824, None, None, "ASSENTAMENTO DE TUBO 600 MM", "M", None, "COM CUSTO"])
    ws.append([g, 92824, "COMPOSICAO", 88316, "SERVENTE", "H", 0.7368, "COM CUSTO"])
    ws.append([g, 92824, "COMPOSICAO", 5631, "ESCAVADEIRA CHP", "CHP", 0.0824, "COM CUSTO"])
    ws.append([g, 103328, None, None, "ALVENARIA", "M2", None, "COM CUSTO"])
    ws.append([g, 103328, "INSUMO", 7271, "BLOCO CERAMICO", "UN", 27.0638, "COM PREÇO"])
    ws.append([g, 103328, "INSUMO", 37395, "PINO DE ACO", "CENTO", 0.009668, "SEM PREÇO"])
    ws.append([g, 107320, None, None, "ARGAMASSA", "M3", None, "SEM CUSTO"])
    ws.append([g, 107320, "COMPOSICAO", 102953, "BETONEIRA CHP", "CHP", 0.5, "SEM CUSTO"])
    ws.append([g, 107320, "INSUMO", 7271, "BLOCO CERAMICO", "UN", 2, "COM PREÇO"])
    wb.save(destino)


def _indice_sinapi(pasta):
    d = {"desonerado": {"composicao": {"88316": [22.41, "SERVENTE", "H"], "5631": [216.75, "ESCAVADEIRA", "CHP"],
                                       "92824": [34.38, "ASSENTAMENTO", "M"], "103328": [5.0, "ALVENARIA", "M2"],
                                       "102953": [0.0, "BETONEIRA", "CHP"], "107320": [0.0, "ARGAMASSA", "M3"]},
                        "insumo": {"7271": [1.2, "BLOCO", "UN"]}}}
    (pasta / "SINAPI_2026-08.json").write_text(json.dumps(d), encoding="utf-8")


def _bloco(ws, cod, desc, prod, un, fic, a=(), b=(), c=(), d=(), e=(), f=(), total=None, pct_c=None):
    """Um bloco do Relatório Analítico do SICRO, com as colunas do arquivo real (A..I)."""
    ws.append(["SISTEMA DE CUSTOS REFERENCIAIS DE OBRAS - SICRO", None, None, "Goiás", None, None, "FIC", fic])
    ws.append(["Custo Unitário de Referência", None, None, "Julho/2026", None, None, "Produção da equipe ", prod,
               un])
    ws.append([cod, desc, None, None, None, None, None, "Valores em reais (R$)"])
    ws.append(["A - EQUIPAMENTOS", None, "Quantidade", "Utilização", None, "Custo Horário", None, None, "Custo"])
    ws.append([None, None, None, "Operativa", "Improdutiva", "Produtivo", "Improdutivo", None, "Horário Total"])
    for cod_e, q, op, im in a:
        ws.append([cod_e, "equip", q, op, im, 1, 1, None, 1])
    ws.append([None, None, None, None, None, None, "Custo horário total de equipamentos", None, 0])
    ws.append(["B - MÃO DE OBRA", None, "Quantidade", "Unidade", None, "Custo Horário", "Custo Horário Total"])
    for cod_p, q in b:
        ws.append([cod_p, "mão de obra", q, "h", None, 1, None, None, 1])
    ws.append([None, None, "Custo unitário de execução", None, None, None, None, None, 0])
    ws.append([None, None, None, None, None, None, "Custo do FIC", None, 0])
    ws.append(["C - MATERIAL", None, "Quantidade", "Unidade", None, "Preço Unitário", "Custo Unitário"])
    for cod_m, q, p in c:
        ws.append([cod_m, "material", q, "m", None, p, None, None, 1])
    if pct_c:
        ws.append([None, None, None, None, None, None, pct_c, None, 1])
    ws.append(["D - ATIVIDADES AUXILIARES", None, "Quantidade", "Unidade", None, "Custo Unitário"])
    for cod_d, q in d:
        ws.append([cod_d, "auxiliar", q, "m³", None, 1, None, None, 1])
    ws.append([None, None, None, None, None, None, "Subtotal", None, 0])
    ws.append(["E - TEMPO FIXO", None, "Código", "Quantidade", "Unidade", None, "Custo Unitário"])
    for cod_i, cod_c, q in e:
        ws.append([cod_i, "item - caminhão", cod_c, q, "t", None, 1, None, 1])
    ws.append(["F - MOMENTO DE TRANSPORTE", None, "Quantidade", "Unidade", "DMT", None, None, "FIT", "Custo Unitário"])
    ws.append([None, None, None, None, "LN", "RP", "P"])
    for cod_i, q in f:
        ws.append([cod_i, "item - caminhão", q, "tkm", 5914359, 5914374, 5914389])
    ws.append([None, None, None, None, "Custo unitário direto total", None, None, None, total])
    ws.append(["Obs."])


def _sicro(pasta):
    """Analítico + sintéticos de equipamentos (onerado e com desoneração) + índice de preços do mês."""
    wb = openpyxl.Workbook()
    ws = wb.active
    # 5502135 com os números reais de 07/2026 (onerado 6,26; desonerado 6,22 no gabarito da unidade)
    _bloco(ws, "5502135", "Escavação, carga e transporte 1ª cat.", 230.19, "m³", 0.13652,
           a=[("E9667", 3, 0.91, 0.09), ("E9515", 1, 1, 0)], b=[("P9824", 1)], total=6.26)
    # composição com material, auxiliar, tempo fixo e transporte (este não entra no custo)
    _bloco(ws, 9000001, "Tubo de teste", 10, "m", 0.1, b=[("P9824", 2)], c=[("M0001", 1, 100), ("M0002", 2, "-")],
           d=[("5502135", 0.5)], e=[("M0001", "5914655", 0.2)], f=[("M0001", 0.35)], total=113.4)
    _bloco(ws, "5914655", "Carga e descarga", 1, "t", 0, b=[("P9824", 1)], total=24.0)
    _bloco(ws, "9000003", "Usa o tubo", 1, "m", 0, d=[("9000001", 1)], total=113.21)
    _bloco(ws, "0903803", "Posto de combustível", 1, "un", "-", c=[("M0001", 2, 100)],
           pct_c="Instalações hidráulicas, hidro-sanitárias, pluviais, elétricas e telefônicas (10.00%)",
           total=220)
    wb.save(pasta / "GO 07-2026 Relatório Analítico de Composições de Custos.xlsx")
    for nome, eq in (("GO 07-2026 Relatório Sintético de Equipamentos.xlsx",
                      {"E9667": (352.5047, 98.7694), "E9515": (362.1829, 165.6582)}),
                     ("GO 07-2026 Relatório Sintético de Equipamentos - com desoneração.xlsx",
                      {"E9667": (350.6221, 96.8868), "E9515": (359.4176, 162.8929)})):
        w = openpyxl.Workbook()
        s = w.active
        s.append(["Código", "Descrição", "Valor de Aquisição", "Depreciação", "Oportunidade", "Seguros",
                  "Manutenção", "Operação", "Mão de Obra", "Custo Produtivo\n (R$/h)",
                  "Custo Improdutivo\n (R$/h)"])
        for k, (p, i) in eq.items():
            s.append([k, "equip", 1, 0, 0, 0, 0, 0, 0, p, i])
        w.save(pasta / nome)


def _indice_sicro(pasta):
    mat = {"M0001": [100.0, "Tubo", "m"]}                          # M0002 ("-" no SICRO) fica fora do índice
    d = {"onerado": {"composicao": {"5502135": [6.26, "Escavação", "m³"], "9000001": [113.4, "Tubo", "m"],
                                    "5914655": [24.0, "Carga", "t"]},
                     "mao_de_obra": {"P9824": [23.9969, "Servente", "h"]},
                     "equipamento": {"E9667": [352.5047, "x", ""], "E9515": [362.1829, "x", ""]}, "material": mat},
         "desonerado": {"mao_de_obra": {"P9824": [22.824, "Servente", "h"]},
                        "equipamento": {"E9667": [350.6221, "x", ""], "E9515": [359.4176, "x", ""]}, "material": mat},
         "_composicao_desonerada": False}
    (pasta / "SICRO_2026-07.json").write_text(json.dumps(d), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for p in ("indice", "analitico", "dl", "unidade"):
            (self.tmp / p).mkdir()
        for nome, valor in (("INDICE", "indice"), ("ANALITICO", "analitico"), ("DL", "dl"),
                            ("PASTA_UNIDADE", "unidade")):
            m = mock.patch.object(sei_tabelas, nome, self.tmp / valor)
            m.start()
            self.addCleanup(m.stop)
        m = mock.patch.object(C, "TRAVA", str(self.tmp / "trava.lock"))   # não espera a trava real do Pi
        m.start()
        self.addCleanup(m.stop)


class TestSinapi(Base):
    def setUp(self):
        super().setUp()
        self.xlsx = self.tmp / "SINAPI_Referência_2026_08.xlsx"
        _sinapi(self.xlsx)
        _indice_sinapi(self.tmp / "indice")

    def test_indexar(self):
        arq = C.indexar_sinapi(self.xlsx, "2026-08")
        self.assertEqual(arq, self.tmp / "analitico" / "SINAPI_2026-08.json")
        d = json.loads(arq.read_text(encoding="utf-8"))
        self.assertEqual(d["92824"]["u"], "M")
        self.assertEqual(d["92824"]["itens"], [["C", "88316", 0.7368], ["C", "5631", 0.0824]])
        self.assertEqual(d["103328"]["itens"][1], ["I", "37395", 0.009668])
        self.assertEqual(d["_itens"]["37395"], ["PINO DE ACO", "CENTO"])

    def test_abrir_e_sem_preco(self):
        C.indexar_sinapi(self.xlsx, "2026-08")
        c = C.abrir("SINAPI", "2026-08", "92824", "desonerado")
        self.assertEqual([i["parcial"] for i in c["itens"]], [16.5117, 17.8602])
        self.assertEqual(c["total"], 34.37)
        self.assertEqual(c["oficial"], 34.38)
        a = C.abrir("SINAPI", "2026-08", "103328", "desonerado")
        self.assertIsNone(a["itens"][1]["preco"])
        self.assertIsNone(a["total"])
        self.assertTrue(any("37395" in x for x in a["alertas"]))
        self.assertIsNone(C.abrir("SINAPI", "2026-08", "999", "desonerado"))
        self.assertIn("37395", C.texto(a))

    def test_garantir_pelo_download_e_sem_arquivo(self):
        ana, alertas = C.garantir("SINAPI", "2026-08")
        self.assertIsNone(ana)
        self.assertIn("não encontrada", alertas[0])
        pasta = self.tmp / "dl" / "sinapi" / "2026-08" / "extraido-xlsx"
        pasta.mkdir(parents=True)
        self.xlsx.rename(pasta / self.xlsx.name)
        self.assertIn("92824", C.garantir("SINAPI", "2026-08")[0])

    def test_garantir_pela_pasta_da_unidade(self):
        pasta = self.tmp / "unidade" / "6-SINAPI" / "SINAPI_2026_08" / "Arquivos"
        pasta.mkdir(parents=True)
        self.xlsx.rename(pasta / "SINAPI_REFERÊNCIA_2026_08.xlsx")
        self.assertIn("103328", C.garantir("SINAPI", "2026-08")[0])

    def test_comparar(self):
        C.indexar_sinapi(self.xlsx, "2026-08")
        r = C.comparar([("88316", 0.8), ("9999", 1)], "SINAPI", "2026-08", "92824")
        self.assertEqual(r["a_mais"], [("9999", 1)])
        self.assertEqual(r["a_menos"], [("5631", 0.0824)])
        self.assertEqual(r["diferentes"], [("88316", 0.8, 0.7368)])
        self.assertEqual(C.comparar([("88316", 0.7368), ("5631", 0.0824)], "SINAPI", "2026-08", "92824"),
                         {"a_mais": [], "a_menos": [], "diferentes": [], "alertas": []})

    def test_comparar_codigo_numerico_da_planilha(self):            # [Menor] 88316.0 não vira "a mais" e "a menos"
        C.indexar_sinapi(self.xlsx, "2026-08")
        r = C.comparar([(88316.0, 0.7368), (5631, 0.0824)], "SINAPI", "2026-08", 92824)
        self.assertEqual((r["a_mais"], r["a_menos"], r["diferentes"]), ([], [], []))

    def test_preco_zero_e_sem_preco_em_go(self):                    # [Crítico] auxiliar com preço 0 no índice
        C.indexar_sinapi(self.xlsx, "2026-08")
        c = C.abrir("SINAPI", "2026-08", "107320", "desonerado")
        self.assertIsNone(c["itens"][0]["preco"])
        self.assertIsNone(c["itens"][0]["parcial"])
        self.assertEqual(c["itens"][1]["parcial"], 2.4)
        self.assertIsNone(c["total"])
        self.assertIsNone(c["oficial"])                               # oficial 0,00 também é "sem preço"
        self.assertTrue(any("102953" in x for x in c["alertas"]))
        self.assertTrue(any("107320" in x for x in c["alertas"]))

    def test_consulta_so_le_o_indice(self):                         # [Importante] não indexa no processo do bot
        pasta = self.tmp / "dl" / "sinapi" / "2026-08" / "extraido-xlsx"
        pasta.mkdir(parents=True)
        self.xlsx.rename(pasta / self.xlsx.name)
        c = C.abrir("SINAPI", "2026-08", "92824", "desonerado")
        self.assertIsNone(c["total"])
        self.assertEqual(c["alertas"], [C.SEM_INDICE])
        self.assertEqual(C.comparar([("88316", 1)], "SINAPI", "2026-08", "92824")["alertas"], [C.SEM_INDICE])
        self.assertFalse((self.tmp / "analitico" / "SINAPI_2026-08.json").exists())

    def test_falha_de_indexacao_vira_alerta(self):
        pasta = self.tmp / "dl" / "sinapi" / "2026-08"
        pasta.mkdir(parents=True)
        (pasta / "SINAPI_Referência_2026_08.xlsx").write_bytes(b"isto nao e xlsx")
        ana, alertas = C.garantir("SINAPI", "2026-08")
        self.assertIsNone(ana)
        self.assertIn("SINAPI_Referência_2026_08.xlsx", alertas[0])

    def test_sem_tabela_de_precos_um_alerta_so(self):               # [Menor]
        C.indexar_sinapi(self.xlsx, "2026-08")
        (self.tmp / "indice" / "SINAPI_2026-08.json").unlink()
        a = C.abrir("SINAPI", "2026-08", "103328", "desonerado")
        self.assertIsNone(a["total"])
        self.assertEqual(len(a["alertas"]), 1)
        self.assertIn("tabela de preços", a["alertas"][0])

    def test_indice_lido_uma_vez_e_relido_se_mudar(self):           # [Importante] cache por arquivo
        arq = C.indexar_sinapi(self.xlsx, "2026-08")
        with mock.patch.object(C.json, "loads", wraps=json.loads) as lido:
            for _ in range(5):
                C.abrir("SINAPI", "2026-08", "92824", "desonerado")
            self.assertLessEqual(lido.call_count, 2)                  # analítico + preços, uma vez cada
            d = json.loads(arq.read_text(encoding="utf-8"))
            d["92824"]["u"] = "UN"
            arq.write_text(json.dumps(d), encoding="utf-8")
            import os
            os.utime(arq, ns=(arq.stat().st_atime_ns, arq.stat().st_mtime_ns + 10 ** 9))
            self.assertEqual(C.abrir("SINAPI", "2026-08", "92824", "desonerado")["unidade"], "UN")

    def test_texto_de_outra_origem_com_producao(self):              # [Importante] GOINFRA: sem custo_fic
        c = {"codigo": "X1", "descricao": "Serviço GOINFRA", "unidade": "m", "producao": 2.0, "total": 3.0,
             "oficial": None, "alertas": [], "itens": [{"tipo": "I", "codigo": "I1", "descricao": "insumo",
                                                        "unidade": "kg", "coeficiente": 1, "preco": 3.0,
                                                        "parcial": 3.0}]}
        self.assertIn("I1", C.texto(c))
        self.assertNotIn("FIC", C.texto(c))
        self.assertIn("Total", C.texto({**c, "itens": []}))


class TestSicro(Base):
    def setUp(self):
        super().setUp()
        self.pasta = self.tmp / "dl" / "sicro" / "obras" / "2026-07" / "extraido"
        self.pasta.mkdir(parents=True)
        _sicro(self.pasta)
        _indice_sicro(self.tmp / "indice")
        self.xlsx = self.pasta / "GO 07-2026 Relatório Analítico de Composições de Custos.xlsx"

    def test_indexar(self):
        d = json.loads(C.indexar_sicro(self.xlsx, "2026-07").read_text(encoding="utf-8"))
        e = d["5502135"]
        self.assertEqual((e["p"], e["u"], e["fic"], e["total"]), (230.19, "m³", 0.13652, 6.26))
        self.assertEqual(e["A"], [["E9667", 3, 0.91, 0.09], ["E9515", 1, 1, 0]])
        t = d["9000001"]                                           # código numérico volta com 7 dígitos
        self.assertEqual(t["D"], [["5502135", 0.5]])
        self.assertEqual(t["C"], [["M0001", 1, 100], ["M0002", 2, None]])
        self.assertEqual(t["E"], [["M0001", "5914655", 0.2]])
        self.assertEqual(t["F"], [["M0001", 0.35, "5914359", "5914374", "5914389"]])
        self.assertEqual(d["_equipamentos"]["desonerado"]["E9667"], [350.6221, 96.8868])

    def test_teste_no_caminho_da_instalacao_preserva_as_fontes(self):
        pasta = self.tmp / "maquina-teste" / "dados"
        pasta.mkdir(parents=True)
        _sicro(pasta)
        self.assertEqual(C._equipamentos(pasta)["desonerado"]["E9667"], [350.6221, 96.8868])

    def test_onerado_recalculado_fecha_com_oficial(self):
        C.indexar_sicro(self.xlsx, "2026-07")
        c = C.abrir("SICRO", "2026-07", "5502135", "onerado")
        self.assertEqual((c["total"], c["oficial"]), (6.26, 6.26))
        self.assertEqual(c["custo_fic"], 0.2882)
        # 9000001: execução 2×23,9969/10 = 4,7994; FIC 0,1×47,9938/10 = 0,4799; material 100 + 0;
        # auxiliar 0,5×6,26 = 3,13; subtotal 108,4093; tempo fixo 0,2×24,00 = 4,8 → 113,21 (transporte fora)
        t = C.abrir("SICRO", "2026-07", "9000001", "onerado")
        self.assertEqual(t["total"], 113.21)
        self.assertTrue(any("M0002" in x for x in t["alertas"]))      # sem preço no SICRO: soma zero e avisa
        self.assertEqual(C.abrir("SICRO", "2026-07", "0903803", "onerado")["total"], 220.0)   # +10 % na seção C
        u = C.abrir("SICRO", "2026-07", "9000003", "onerado")                          # o aviso sobe para quem usa
        self.assertEqual(u["total"], 113.21)
        self.assertTrue(any("9000001" in x and "soma zero" in x for x in u["alertas"]))

    def test_material_com_preco_no_dnit_mas_fora_do_indice_nao_fecha(self):
        C.indexar_sicro(self.xlsx, "2026-07")
        precos = json.loads((self.tmp / "indice" / "SICRO_2026-07.json").read_text(encoding="utf-8"))
        del precos["onerado"]["material"]["M0001"]
        (self.tmp / "indice" / "SICRO_2026-07.json").write_text(json.dumps(precos), encoding="utf-8")
        t = C.abrir("SICRO", "2026-07", "9000001", "onerado")
        self.assertIsNone(t["total"])
        self.assertTrue(any("M0001" in x for x in t["alertas"]))

    def test_desonerado(self):
        C.indexar_sicro(self.xlsx, "2026-07")
        self.assertEqual(C.sicro_desonerado("2026-07", "5502135")[0], 6.22)
        c = C.abrir("SICRO", "2026-07", "5502135", "desonerado")
        self.assertEqual(c["total"], 6.22)
        self.assertIsNone(c["oficial"])                              # o DNIT não publica o desonerado
        self.assertIn("calculad", " ".join(c["alertas"]))
        # 9000001 desonerado: 4,5648 + FIC 0,4565 + 100 + 0,5×6,22 = 3,11 + 0,2×22,82 = 4,564 → 112,70
        self.assertEqual(C.sicro_desonerado("2026-07", "9000001")[0], 112.7)
        self.assertIsNone(C.sicro_desonerado("2026-07", "123")[0])

    def test_desonerado_leva_os_alertas(self):                      # [Importante] ligante dentro da auxiliar
        C.indexar_sicro(self.xlsx, "2026-07")
        v, alertas = C.sicro_desonerado("2026-07", "9000003")
        self.assertIsNotNone(v)
        self.assertTrue(any("9000001" in x and "soma zero" in x for x in alertas))
        self.assertTrue(any("calculado pelo robô" in x for x in alertas))
        self.assertEqual(C.sicro_desonerado("2026-08", "9000003"), (None, [C.SEM_INDICE]))

    def test_ciclo_e_auxiliar_ausente(self):                        # [Menor] alerta diz o motivo, não trava
        C.indexar_sicro(self.xlsx, "2026-07")
        arq = self.tmp / "analitico" / "SICRO_2026-07.json"
        d = json.loads(arq.read_text(encoding="utf-8"))
        base = {"d": "x", "u": "m", "p": 1, "fic": 0, "A": [], "B": [], "C": [], "E": [], "F": []}
        d["8000001"] = {**base, "D": [["8000002", 1]]}
        d["8000002"] = {**base, "D": [["8000001", 1]]}
        d["8000003"] = {**base, "D": [["7777777", 1]]}
        arq.write_text(json.dumps(d), encoding="utf-8")
        c = C.abrir("SICRO", "2026-07", "8000001", "onerado")
        self.assertIsNone(c["total"])
        self.assertTrue(any("8000002" in x and "circular" in x for x in c["alertas"]))
        a = C.abrir("SICRO", "2026-07", "8000003", "onerado")
        self.assertTrue(any("7777777" in x and "não está no analítico" in x for x in a["alertas"]))

    def test_tempo_fixo_mostra_a_composicao(self):                  # [Menor] código e nome da mesma coisa
        C.indexar_sicro(self.xlsx, "2026-07")
        e = [i for i in C.abrir("SICRO", "2026-07", "9000001", "onerado")["itens"] if i["tipo"] == "E"][0]
        self.assertEqual(e["codigo"], "5914655")
        self.assertTrue(e["descricao"].startswith("Carga e descarga"))
        self.assertIn("M0001", e["descricao"])

    def test_sem_equipamento_desonerado_devolve_none(self):
        (self.pasta / "GO 07-2026 Relatório Sintético de Equipamentos - com desoneração.xlsx").unlink()
        C.indexar_sicro(self.xlsx, "2026-07")
        self.assertIsNone(C.sicro_desonerado("2026-07", "5502135")[0])
        self.assertEqual(C.sicro_desonerado("2026-07", "5914655")[0], 22.82)   # sem equipamento, fecha

    def test_garantir_e_texto(self):
        ana, _ = C.garantir("SICRO", "2026-07")
        self.assertIn("5502135", ana)
        txt = C.texto(C.abrir("SICRO", "2026-07", "9000001", "onerado"))
        self.assertIn("FIC (fator de influência de chuvas)", txt)
        self.assertIn("MOMENTO DE TRANSPORTE", txt.upper())
        self.assertIn("113,21", txt)

    def test_comparar(self):
        C.indexar_sicro(self.xlsx, "2026-07")
        r = C.comparar([("E9667", 3), ("E9515", 2)], "SICRO", "2026-07", "5502135")
        self.assertEqual(r["a_menos"], [("P9824", 1)])
        self.assertEqual(r["diferentes"], [("E9515", 2, 1)])


class TestReais(unittest.TestCase):
    """Conferência contra os arquivos reais do robô (só leitura; o índice vai para pasta temporária)."""

    @unittest.skipUnless(REAL_SINAPI.exists(), "sem o SINAPI 2026-08 baixado")
    def test_sinapi_92824(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sei_tabelas, "ANALITICO", Path(t)):
            self.assertIsNotNone(C.garantir("SINAPI", "2026-08")[0])     # indexa sob a trava comum do Pi
            c = C.abrir("SINAPI", "2026-08", "92824", "desonerado")
            self.assertEqual((c["total"], c["oficial"]), (60.03, 60.01))
            a = C.abrir("SINAPI", "2026-08", "103328", "desonerado")
            self.assertTrue(any("37395" in x for x in a["alertas"]))


if __name__ == "__main__":
    unittest.main()
