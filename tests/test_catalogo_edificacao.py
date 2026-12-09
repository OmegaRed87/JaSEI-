import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import openpyxl

import sei_tabelas as T
import sei_tabelas_unidade as U
from sei_catalogo_edificacao import buscar_servico, preparar_catalogo
from sei_montagem import validar_sugestoes
from jasei.unidades.gercon import _precos_por_regime


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "catalogo_edificacao"
EDICOES = {"SINAPI": "2026-08", "GOINFRA_CIVIS": "2026-06", "ORSE": "2026-08"}
REGIMES = ("onerado", "desonerado")


def recorte(nome, caminho):
    """Remonta só as células copiadas. Pares [valor, fórmula] preservam o cache do Excel."""
    amostra = json.loads((FIXTURES / nome).read_text(encoding="utf-8"))
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    caches = {}
    for i, (aba, celulas) in enumerate(amostra.items(), 1):
        ws = wb.create_sheet(aba)
        caches[f"xl/worksheets/sheet{i}.xml"] = {}
        for celula, dado in celulas.items():
            if isinstance(dado, list):
                valor, formula = dado
                caches[f"xl/worksheets/sheet{i}.xml"][celula] = valor
                ws[celula] = formula
            else:
                ws[celula] = dado
    original = BytesIO()
    wb.save(original)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(original) as entrada, ZipFile(caminho, "w") as saida:
        for nome in entrada.namelist():
            xml = entrada.read(nome)
            if caches.get(nome):
                raiz = ElementTree.fromstring(xml)
                for celula in raiz.iter(ns + "c"):
                    valor = caches[nome].get(celula.get("r"))
                    if valor is not None:
                        celula.set("t", "str" if isinstance(valor, str) else "n")
                        celula.find(ns + "v").text = str(valor)
                xml = ElementTree.tostring(raiz)
            saida.writestr(nome, xml)
    return caminho


class TestCatalogoEdificacao(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        for variavel, caminho in (
            ("INDICE", self.raiz / "indice"),
            ("PASTA_UNIDADE", self.raiz / "unidade"),
            ("BIBLIOTECA", self.raiz / "biblioteca"),
        ):
            self.enterContext(patch.object(T, variavel, caminho))
        self.enterContext(patch.object(U, "MOTIVO", {}))
        self.catalogo = self.raiz / "catalogo.sqlite"
        self.pasta_orse = T.PASTA_UNIDADE / "7-DIVERSAS" / "ORSE SINAPI OUTROS"
        texto = (FIXTURES / "barravento-066.txt").read_text(encoding="utf-8")
        codigo, desc, un, custo = re.search(r"1\.2 G (\d+) (CONSUMO DE ESGOTO) (\w+) [\d,]+ ([\d,]+)", texto).groups()
        self.esgoto = {"codigo": codigo, "descricao": desc, "un": un}
        self.preco_esgoto = float(custo.replace(",", "."))

    def orse(self, mes="08"):
        nome = next(FIXTURES.glob(f"SINAPI ORSE {mes}-*.json")).name
        return recorte(nome, self.pasta_orse / Path(nome).with_suffix(".xlsx"))

    def modelos(self):
        return [recorte(f"{nome}.json", self.raiz / f"{nome}.xlsx") for nome in
                ("pec-r05-lote-01", "pec-r05-lote-02", "jardim-petropolis-r12")]

    def indice(self, fonte, categoria, codigo, descricao, un, mes=None):
        mes = mes or EDICOES[fonte]
        dados = T.indice(fonte, mes) or {"_origem": f"amostra de {fonte}"}
        for regime, preco in zip(REGIMES, (self.preco_esgoto, 8.25)):
            dados.setdefault(regime, {}).setdefault(categoria, {})[codigo] = [preco, descricao, un]
        T._gravar_indice(fonte, mes, dados)

    def test_orse_le_aba_e_competencia_da_propria_tabela(self):
        agosto = self.orse()
        abril = self.orse("05")
        self.assertEqual(U.edicoes("ORSE"), ["2026-04", "2026-08"])
        dados = U.garantir("ORSE", "2026-08")
        publicados = dados["_publicado"]["composicao"]
        self.assertEqual(set(publicados), {"258"})
        un, preco = publicados["258"][2], publicados["258"][0]
        self.assertEqual(("258", un, Decimal(str(preco))), ("258", "m", Decimal("27.29")))
        self.assertEqual(Path(dados["_origem"]).name, agosto.name)
        self.assertEqual(Path(U.garantir("ORSE", "2026-04")["_origem"]).name, abril.name)
        self.assertIsNone(U.garantir("ORSE", "2026-05"))

    def test_orse_regime_sem_evidencia(self):
        arquivo = self.orse()
        preparar_catalogo(self.catalogo, [], {"ORSE": "2026-08"})
        servico = {"descricao": 'Barra chata de ferro 2" x 1/4" (2,53 kg/m)', "un": "M"}
        resultado = buscar_servico(self.catalogo, servico)
        ref = resultado["oficial"]
        self.assertIsNone(ref["precos"]["onerado"])
        self.assertIsNone(ref["precos"]["desonerado"])
        self.assertIn("regime", resultado["motivo"])
        publicado = ref["publicado"]
        self.assertEqual(Decimal(str(publicado["custo"])), Decimal("27.29"))
        self.assertEqual((Path(publicado["arquivo"]).name, publicado["aba"], publicado["linha"]),
                         (arquivo.name, "ORSE", 3))
        with closing(openpyxl.load_workbook(arquivo)) as wb:
            wb["ORSE"]["A1"] = "Regime: onerado"
            wb.save(arquivo)
        preparar_catalogo(self.catalogo, [], {"ORSE": "2026-08"})
        ref = buscar_servico(self.catalogo, servico)["oficial"]
        self.assertEqual(ref["precos"], {"onerado": 27.29, "desonerado": None})
        sug = {"itens_sugeridos": [{"tabela": "ORSE", "cod": "258", "un": "m"}]}
        it = _precos_por_regime(validar_sugestoes(sug, EDICOES), EDICOES)["itens_sugeridos"][0]
        self.assertEqual((it["fonte_validada"], it["preco_onerado"], it["preco_desonerado"]), ("ORSE", 27.29, None))
        sem_edicao = {"itens_sugeridos": [{"tabela": "ORSE", "cod": "258", "un": "m"}]}
        self.assertEqual(validar_sugestoes(sem_edicao, {})["itens_sugeridos"][0]["mes_validado"], "2026-08")

    def test_banco_importa_blocos_de_composicao_e_isola_codigos_locais(self):
        modelos = self.modelos()
        self.indice("SINAPI", "composicao", "88315", "SERRALHEIRO COM ENCARGOS COMPLEMENTARES", "H")
        self.indice("SINAPI", "composicao", "88316", "SERVENTE COM ENCARGOS COMPLEMENTARES", "H")
        amostra = json.loads((FIXTURES / "pec-r05-lote-02.json").read_text(encoding="utf-8"))["Composições"]
        self.indice("SINAPI", "insumo", "12759", amostra["C13"][0], "M2")
        servicos = [("LIGAÇÃO PROVISÓRIA LUZ E FORÇA - PD. GOINFRA", "un"),
                    (amostra["C10"], "un"),
                    ("CADASTRO TÉCNICO DA OBRA EXECUTADA PARA PAVIMENTAÇÃO", "m")]
        preparar_catalogo(self.catalogo, modelos, EDICOES)
        refs = [buscar_servico(self.catalogo, {"descricao": desc, "un": un})["propria"] for desc, un in servicos]
        self.assertEqual({r["proveniencia"]["modelo"] for r in refs}, {"PEC R05", "Jardim Petrópolis R12"})
        pec, buena, jardim = refs
        # O código local nº 1 é C01 na PEC e CP 1 no Jardim. Também se repete entre lotes da PEC.
        self.assertEqual([r["codigo"] for r in refs], ["C01", "C01", "CP 1"])
        self.assertNotEqual(pec["id"], jardim["id"])
        self.assertNotEqual(pec["id"], buena["id"])
        self.assertEqual(buena["proveniencia"]["lote"], "02")
        self.assertEqual(jardim["usos"][0]["aba"], "PAV I")
        alvenaria = "ALVENARIA EM BLOCO MACIÇO DE CONCRETO 10 X 15 X 30CM - E=15CM"
        apoio = buscar_servico(self.catalogo, {"descricao": alvenaria, "un": "m2"})["propria"]
        chamine = buscar_servico(self.catalogo, {
            "descricao": "CHAMINÉ PARA POÇO DE VISITA, EXCLUSIVE TAMPÃO E ANEL (AC/BC) - PADRÃO SEINFRA", "un": "m",
        })["propria"]
        self.assertEqual(apoio["codigo"], "APOIO 7")
        self.assertEqual(chamine["componentes"][0]["composicao_id"], apoio["id"])
        self.assertIsNone(chamine["precos"]["onerado"])
        with closing(sqlite3.connect(self.catalogo)) as banco:
            uso = banco.execute("SELECT dados FROM usos_modelo WHERE codigo='100978'").fetchone()
        self.assertEqual(json.loads(uso[0])["proveniencia"]["linha"], 17)
        originais = [(str(amostra[f"B{i}"]), round(amostra[f"E{i}"][0] if isinstance(amostra[f"E{i}"], list)
                                                      else amostra[f"E{i}"], 8)) for i in range(11, 14)]
        componentes = lambda r: [(c["codigo"], round(float(c["consumo"]), 8)) for c in r["componentes"]]
        self.assertEqual(componentes(buena), originais)
        self.assertEqual(buena["componentes"][2]["formula_consumo"], "=0.9*0.4*2")
        self.assertEqual(buena["precos"], {"onerado": 21.83, "desonerado": 18.32})
        preparar_catalogo(self.catalogo, modelos, EDICOES)
        reimportada = buscar_servico(self.catalogo, {"descricao": amostra["C10"], "un": "un"})["propria"]
        self.assertEqual(componentes(reimportada), componentes(buena))
        self.assertEqual(reimportada["id"], buena["id"])

    def test_busca_prioriza_oficial_adequado(self):
        modelos = self.modelos()
        descricao = "PLACA DE AÇO INOXIDÁVEL PROTEÇÃO PORTA (90 X 40 CM)"
        escolhas = []
        for primeiro in range(4):
            with self.subTest(primeiro=primeiro):
                for i, (fonte, cat) in enumerate(zip(EDICOES, ("composicao", "servico", "composicao"))):
                    cod = str(i + 1)
                    if fonte == "GOINFRA_CIVIS":
                        cod = cod.zfill(6)
                    self.indice(fonte, cat, cod, descricao if i >= primeiro else
                                descricao.replace("90 X 40", "90 X 50"), "un")
                preparar_catalogo(self.catalogo, modelos, EDICOES)
                res = buscar_servico(self.catalogo, {"descricao": descricao.lower(), "un": "UND"})
                escolhas.append(res["oficial"]["fonte"] if res["oficial"] else res["propria"]["fonte"])
        self.assertEqual(escolhas, ["SINAPI", "GOINFRA_CIVIS", "ORSE", "propria"])
        for desc in (descricao.replace("INOXIDÁVEL", "GALVANIZADO"), "INSTALAÇÃO DE " + descricao):
            res = buscar_servico(self.catalogo, {"descricao": desc, "un": "un"})
            self.assertIsNone(res["oficial"])
            self.assertIsNone(res["propria"])
            self.assertTrue(res["candidatos"])

    def test_codigo_homonimo_edicao_categoria_e_unidade(self):
        cod, desc, un = (self.esgoto[k] for k in ("codigo", "descricao", "un"))
        amostra = (FIXTURES / "goinfra-civil-junho-2026.txt").read_text(encoding="utf-8").splitlines()
        codigo, descricao, unidade, _material, _mao_de_obra, total = re.split(r"\s{2,}", amostra[-1].strip())
        wb = openpyxl.Workbook()
        wb.active.append([amostra[0]])
        wb.active.append(["Código Auxiliar", "Serviço", "Unidade", "Total"])
        wb.active.append([int(codigo), descricao, unidade, float(total.replace(",", "."))])
        pasta = T.PASTA_UNIDADE / "3-GOINFRA_CIVIL" / "GO_CIV_2026_06" / "ONERADA"
        pasta.mkdir(parents=True)
        arquivo = pasta / "GOINFRA_CIVIL_2026_06_ONE_SER.xlsx"
        wb.save(arquivo)
        self.indice("SINAPI", "composicao", cod, "Outro serviço", un)
        self.indice("SINAPI", "insumo", cod, desc, un)
        self.indice("GOINFRA_CIVIS", "servico", cod, desc, un, "2026-07")
        preparar_catalogo(self.catalogo, [], EDICOES)
        servico = dict(self.esgoto, fonte="GOINFRA_CIVIS", mes="2026-06")
        self.assertEqual(buscar_servico(self.catalogo, servico)["oficial"]["codigo"], "021399")
        self.assertIsNone(buscar_servico(self.catalogo, dict(servico, mes="2026-07"))["oficial"])
        self.assertIsNone(buscar_servico(self.catalogo, dict(servico, un="m²"))["oficial"])
        ambiguo = buscar_servico(self.catalogo, dict(servico, fonte="SINAPI", mes="2026-08"))
        self.assertIsNone(ambiguo["oficial"])
        self.assertIn("categoria", ambiguo["motivo"])
        sug = {"itens_sugeridos": [
            {"tabela": "GOINFRA_CIVIS", "categoria": "servico", "cod": "21399", "un": "M³"},
            {"tabela": "GOINFRA_CIVIS", "cod": cod, "mes": "2026-07", "un": un},
            {"tabela": "GOINFRA_CIVIS", "cod": cod, "un": "kg"},
            {"tabela": "SINAPI", "cod": cod, "un": un},
            {"tabela": "GOINFRA_CIVIS", "cod": "258", "un": "m"},
            {"tabela": "SINAPI INS.", "categoria": "composicao", "cod": cod, "un": un},
        ]}
        self.indice("ORSE", "composicao", "258", desc, "m")
        itens = _precos_por_regime(validar_sugestoes(sug, EDICOES), EDICOES)["itens_sugeridos"]
        self.assertEqual((itens[0]["fonte_validada"], itens[0]["cod"]), ("GOINFRA_CIVIS", cod))
        self.assertEqual(itens[0]["preco_onerado"], self.preco_esgoto)
        self.assertIsNone(itens[1]["cod"])
        self.assertIsNone(itens[2]["cod"])
        self.assertIn("categoria", itens[3]["situacao"])
        self.assertIsNone(itens[4]["cod"])
        self.assertIn("categoria", itens[5]["situacao"])
        wb.active["D3"] = 10.25
        wb.save(arquivo)
        wb.close()
        preparar_catalogo(self.catalogo, [], EDICOES)
        self.assertEqual(buscar_servico(self.catalogo, servico)["oficial"]["precos"]["onerado"], 10.25)

    def test_consulta_indexada_e_invalida_fonte_alterada(self):
        codigo, descricao, un = (self.esgoto[k] for k in ("codigo", "descricao", "un"))
        self.indice("GOINFRA_CIVIS", "servico", codigo, descricao, un)
        preparar_catalogo(self.catalogo, [], {})
        def assinatura():
            with closing(sqlite3.connect(self.catalogo)) as banco:
                return banco.execute("SELECT valor FROM metadados WHERE chave = 'assinatura'").fetchone()[0]
        assinatura_antiga = assinatura()
        with patch.object(T, "indice", wraps=T.indice) as ler:
            preparar_catalogo(self.catalogo, [], {})
            for _ in range(2):
                self.assertEqual(buscar_servico(self.catalogo, self.esgoto)["oficial"]["mes"], "2026-06")
            self.assertEqual(ler.call_count, 0)
        self.preco_esgoto += 1
        self.indice("GOINFRA_CIVIS", "servico", codigo, descricao, un)
        preparar_catalogo(self.catalogo, [], {})
        self.assertNotEqual(assinatura(), assinatura_antiga)
        self.assertEqual(buscar_servico(self.catalogo, self.esgoto)["oficial"]["precos"]["onerado"], self.preco_esgoto)
        preparar_catalogo(self.catalogo, [], {"GOINFRA_CIVIS": "2025-01"})
        self.assertIsNone(buscar_servico(self.catalogo, self.esgoto)["oficial"])
