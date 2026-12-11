import json
import re
import sqlite3
import tempfile
import unittest
import weakref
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
import sei_catalogo_edificacao as C
from sei_catalogo_edificacao import buscar_servico, preparar_catalogo
from sei_montagem import validar_sugestoes
from jasei.unidades import gercon as G
import sei_montagem as M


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
            ("DL", self.raiz / "downloads"),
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
        if fonte == "GOINFRA_CIVIS" and categoria == "servico":
            dados["_bdi"] = dict.fromkeys(REGIMES, 0)
        T._gravar_indice(fonte, mes, dados)

    def test_sqlite_publicado_revalida_indice_ao_mudar_versao_civil(self):
        mes = "2026-08"
        consulta = {"descricao": "Serviço de teste", "un": "m"}
        dados = {"onerado": {"composicao": {"123": [10, consulta["descricao"], consulta["un"]]}}}
        with patch.object(U, "garantir_sinapi_civil", return_value=dados) as garantir:
            C.preparar_catalogo(self.catalogo, [], {"SINAPI": mes})
            self.assertEqual(C.buscar_servico(self.catalogo, consulta)["oficial"]["precos"]["onerado"], 10)
            with patch.object(U, "_VERSAO_VALIDACAO_CIVIL", U._VERSAO_VALIDACAO_CIVIL + 1):
                garantir.return_value = {}
                C.preparar_catalogo(self.catalogo, [], {"SINAPI": mes})
                C.preparar_catalogo(self.catalogo, [], {"SINAPI": mes})
            self.assertEqual(garantir.call_count, 2)
        self.assertFalse(C.buscar_servico(self.catalogo, consulta).get("oficial"))

    def test_preco_goinfra_so_desconta_bdi_declarado(self):
        dados = {"onerado": {"servico": {"021399": [123.19, "Teste", "un"]}}}
        ref = C._referencia("GOINFRA_CIVIS", "2026-06", dados, "servico", "021399")
        self.assertEqual(ref["precos"]["onerado"], 123.19)     # tabela de custos: Total = Material + MO
        dados["_bdi"] = {"onerado": 0.2319}
        ref = C._referencia("GOINFRA_CIVIS", "2026-06", dados, "servico", "021399")
        self.assertEqual(ref["precos"]["onerado"], 100)

    def test_sinapi_civil_tenta_biblioteca_quando_download_falha(self):
        mes = "2026-08"
        bases = [T.DL, T.BIBLIOTECA]
        pastas = [(base, base / "planilhas", {str(base): "versão"}) for base in bases]
        validos = {"onerado": {"composicao": {"1": [10, "Serviço", "m"]}}}
        with patch.object(U, "_pastas_sinapi_civil", return_value=pastas), patch.object(
                U, "_ler_em_segundo_plano", side_effect=[{"_falhas": ["inválido"]}, validos]) as ler:
            self.assertEqual(U.garantir_sinapi_civil(mes), validos)
            self.assertEqual(ler.call_count, 2)

    def test_cache_goinfra_legado_reindexa_quando_planilha_local_existe(self):
        mes = "2026-06"
        self.indice("GOINFRA_CIVIS", "servico", "021399", "Descrição antiga", "m3")
        pasta = T.PASTA_UNIDADE / "3-GOINFRA_CIVIL" / "GO_CIV_2026_06"
        pasta.mkdir(parents=True)
        indice_integral = {"onerado": {"servico": {"021399": [10, "Descrição integral", "m3"]}},
                           "_descricoes_integrais": True}
        with patch.object(U, "_ler_em_segundo_plano", return_value=indice_integral) as ler:
            self.assertEqual(U.garantir("GOINFRA_CIVIS", mes), indice_integral)
        ler.assert_called_once()

    def test_referencia_sinapi_civil_exige_competencia_e_regime_no_cabecalho(self):
        arquivo = self.raiz / "SINAPI_Referencia.xlsx"
        with closing(openpyxl.Workbook()) as wb:
            wb.active.title = "CCD"
            wb.active["A1"] = "Custos de composição"
            wb.save(arquivo)
            with self.assertRaisesRegex(ValueError, "competência"):
                T._ler_referencia_sinapi(arquivo, mes_civil="2026-08")
            wb.active["A1"] = "Mês de referência: 08/2026"
            wb.save(arquivo)
            with self.assertRaisesRegex(ValueError, "regime"):
                T._ler_referencia_sinapi(arquivo, mes_civil="2026-08")

    def test_fts_filtra_sinapi_antes_do_limite(self):
        descricao = "instalação de luminária LED exterior"
        for i in range(15):
            self.indice("GOINFRA_CIVIS", "servico", str(100+i).zfill(6), f"{descricao} {i}", "un")
        self.indice("SINAPI", "composicao", "999", "luminária em galpão", "un")
        preparar_catalogo(self.catalogo, [], EDICOES)
        r = buscar_servico(self.catalogo, {"descricao": descricao, "un": "un"}, fontes={"SINAPI"})
        self.assertIn("999", {ref["codigo"] for ref in r["candidatos"]})

    def test_fts_preserva_sem_fornecimento_antes_dos_dois_limites(self):
        for i in range(1, 102):
            escopo = f"com fornecimento do material, variante {i}" if i <= 100 else "sem fornecimento"
            self.indice("SINAPI", "composicao", str(i), f"Assentamento de tubo {escopo}", "m")
        preparar_catalogo(self.catalogo, [], EDICOES)

        busca = buscar_servico(self.catalogo, {"descricao": "assentamento de tubo sem fornecimento do material",
                                             "un": "m"})
        self.assertIsNone(busca["oficial"])
        self.assertEqual(len(busca["candidatos"]), 30)
        self.assertEqual(busca["candidatos"][0]["codigo"], "101")

    def test_fts_preserva_literal_da_consulta_com_sinonimos(self):
        self.indice("SINAPI", "composicao", "1", "Capina manual", "m²")
        self.indice("SINAPI", "composicao", "2", "Roçada manual", "m²")
        preparar_catalogo(self.catalogo, [], EDICOES)
        busca = buscar_servico(self.catalogo, {"descricao": "Roçada para limpeza de terreno", "un": "m²"})
        self.assertEqual([ref["codigo"] for ref in busca["candidatos"]], ["2", "1"])

    def test_fts_preserva_objeto_e_bitola_antes_do_qualificador(self):
        for i in range(1, 101):
            self.indice("SINAPI", "composicao", str(i), "Montagem de janela sem fornecimento", "un")
        self.indice("SINAPI", "composicao", "101",
                    "Instalação de válvula de retenção DN 50 com material fornecido pelo contratante", "un")
        self.indice("SINAPI", "composicao", "102",
                    "Instalação de válvula de retenção DN 40 sem fornecimento", "un")
        preparar_catalogo(self.catalogo, [], EDICOES)

        busca = buscar_servico(self.catalogo, {
            "descricao": "instalação de válvula de retenção DN 50 sem fornecimento", "un": "un",
        })
        self.assertEqual(len(busca["candidatos"]), 30)
        self.assertEqual([ref["codigo"] for ref in busca["candidatos"][:2]], ["101", "102"])

    def test_candidatos_normalizam_abreviacao_plural_e_bitola_sem_provar_equivalencia(self):
        for fonte, categoria, codigo, descricao, un in (
            ("SINAPI", "composicao", "1", "Demolição de alvenaria DN 32", "m2"),
            ("SINAPI", "composicao", "2", "Demolição de alvenarias DN 25", "m2"),
            ("SINAPI", "composicao", "3", "Demolição de alvenaria DN 25", "m3"),
            ("GOINFRA_CIVIS", "servico", "000004", "Demolição de alvenaria DN 25", "m2"),
        ):
            self.indice(fonte, categoria, codigo, descricao, un)
        preparar_catalogo(self.catalogo, [], EDICOES)
        r = buscar_servico(self.catalogo, {"descricao": "Demol. de alv. DN25", "un": "m²"})
        self.assertIsNone(r["oficial"])
        self.assertEqual([ref["codigo"] for ref in r["candidatos"]], ["2", "1", "000004", "3"])

    def test_candidato_por_descricao_historica_aproximada(self):
        self.indice("SINAPI", "composicao", "100", "Remoção de camada superficial", "m²")
        uso = {"fonte": "SINAPI", "categoria": "composicao", "codigo": "100", "un": "m²",
               "descricao": "Limpeza de vegetação com ferramentas manuais",
               "proveniencia": {"linha": 12}}
        with patch.object(C, "_modelos", return_value=[([], [uso])]):
            preparar_catalogo(self.catalogo, [], EDICOES)
        r = buscar_servico(self.catalogo, {"descricao": "Roçada veg.", "un": "m2"})
        self.assertIsNone(r["oficial"])
        self.assertEqual([ref["codigo"] for ref in r["candidatos"]], ["100"])

    def test_historico_limita_referencias_distintas(self):
        self.indice("SINAPI", "composicao", "100", "Remoção superficial", "m²")
        self.indice("SINAPI", "composicao", "101", "Tratamento de terreno", "m²")
        uso = {"fonte": "SINAPI", "categoria": "composicao", "codigo": "100", "un": "m²",
               "descricao": "Limpeza de vegetação manual", "proveniencia": {"linha": 12}}
        outro = {**uso, "codigo": "101", "descricao": "Limpeza manual de vegetação com ferramenta"}
        with patch.object(C, "_modelos", return_value=[([], [uso] * 100 + [outro])]):
            preparar_catalogo(self.catalogo, [], EDICOES)
        busca = buscar_servico(self.catalogo, {"descricao": "Roçada e limpeza de vegetação manual", "un": "m²"})
        self.assertEqual({ref["codigo"] for ref in busca["candidatos"]}, {"100", "101"})

    def test_civil_exige_unidade_e_descricao_compativeis(self):
        self.indice("GOINFRA_CIVIS", "servico", "021399", "CONSUMO DE ESGOTO", "m³")
        base = dict(tabela="GOINFRA_CIVIS", cod="021399", descricao="CONSUMO DE ESGOTO")
        for item, motivo in [(base, "unidade"), (dict(base, descricao="CONSUMO DE ÁGUA", un="m³"), "descrição")]:
            with self.subTest(item=item):
                ref, situacao = C.referencia_sugerida(item, EDICOES, {})
                self.assertIsNone(ref)
                self.assertIn(motivo, situacao)
        ref, _ = C.referencia_sugerida(dict(base, un="m³"), EDICOES, {})
        self.assertEqual(ref["codigo"], "021399")

    def test_modalidade_em_gercon_isola_orse_e_valida_sinapi_civil(self):
        self.indice("ORSE", "composicao", "258", "Barra", "m")
        self.indice("SINAPI", "composicao", "258", "Barra", "m")
        db = {"SINAPI": "2026-08"}
        base = dict(cod="258", descricao="Barra", un="kg")
        infra = G._validar_sugestoes_orcamento(M, {"itens_sugeridos": [dict(base, tabela="ORSE", un="m")]}, db)
        item_infra, = infra["itens_sugeridos"]
        self.assertEqual(item_infra["fonte_validada"], "SINAPI")
        self.assertEqual(item_infra["preco_onerado"], self.preco_esgoto)
        civil = G._validar_sugestoes_orcamento(M, {"itens_sugeridos": [dict(base, tabela="SINAPI")]},
                                               db, modalidade="retomada_edificacao")
        item, = civil["itens_sugeridos"]
        self.assertIsNone(item["cod"])
        self.assertIn("unidade", item["situacao"])

    def test_orse_nota_negativa_nao_declara_regime(self):
        arquivo = self.orse()
        with closing(openpyxl.load_workbook(arquivo)) as wb:
            wb["ORSE"]["A1"] = "Preço onerado indisponível"
            wb.save(arquivo)
        dados = U.garantir("ORSE", "2026-08")
        self.assertNotIn("onerado", dados)
        self.assertEqual(dados["_publicado"]["composicao"]["258"][0], 27.29)

    def test_goinfra_civil_rejeita_regime_conflitante_novo_e_em_cache(self):
        pasta = T.PASTA_UNIDADE / "3-GOINFRA_CIVIL" / "GO_CIV_2026_06" / "ONERADA"
        pasta.mkdir(parents=True)
        arquivo = pasta / "CIVIL_SER.xlsx"
        with closing(openpyxl.Workbook()) as wb:
            wb.active.append(["COM DESONERAÇÃO", "DATA BASE: 01/06/2026"])
            wb.active.append(["Código", "Serviço", "Unidade", "Total"])
            wb.active.append([21399, "CONSUMO DE ESGOTO", "M3", 9.43])
            wb.save(arquivo)
        for cache in (False, True):
            with self.subTest(cache=cache):
                if cache:
                    self.indice("GOINFRA_CIVIS", "servico", "021399", "CONSUMO DE ESGOTO", "M3")
                    dados = T.indice("GOINFRA_CIVIS", "2026-06")
                    dados["_alertas"] = [f"{arquivo.name}: o título diz desonerado, a pasta diz onerado; vale a pasta"]
                    T._gravar_indice("GOINFRA_CIVIS", "2026-06", dados)
                self.assertFalse(C._carregar_indice("GOINFRA_CIVIS", "2026-06"))

    def test_goinfra_civil_le_desonerada_no_titulo(self):
        pasta = T.PASTA_UNIDADE / "3-GOINFRA_CIVIL" / "GO_CIV_2026_06" / "ONERADA"
        pasta.mkdir(parents=True)
        with closing(openpyxl.Workbook()) as wb:
            wb.active.append(["TABELA DE OBRAS CIVIS - DESONERADA"])
            wb.active.append(["Código", "Serviço", "Unidade", "Total"])
            wb.active.append([21399, "CONSUMO DE ESGOTO", "M3", 9.43])
            wb.save(pasta / "CIVIL_SER.xlsx")
        self.assertFalse(C._carregar_indice("GOINFRA_CIVIS", "2026-06"))
        self.assertIn("desonerado", U.MOTIVO["GOINFRA_CIVIS", "2026-06"])

    def test_sinapi_civil_rejeita_competencia_de_planilha_e_indice_legado(self):
        pasta = T.PASTA_UNIDADE / "6-SINAPI" / "SINAPI_2024_06"
        pasta.mkdir(parents=True)
        with closing(openpyxl.Workbook()) as wb:
            wb.active.append(["DATA DE PREÇO: 05/2024", "ENCARGOS SOCIAIS SOBRE PREÇOS"])
            wb.active.append(["Código da composição", "Descrição da composição", "Unidade", "Custo total"])
            wb.active.append([123, "Teste", "M", 10])
            wb.save(pasta / "SINAPI_ONE_SINTETICO.xlsx")
        legado = U.garantir("SINAPI", "2024-06")
        self.assertIn("123", legado["onerado"]["composicao"])
        self.assertFalse(C._carregar_indice("SINAPI", "2024-06"))
        (pasta / "SINAPI_ONE_SINTETICO.xlsx").unlink()
        self.assertFalse(C._carregar_indice("SINAPI", "2024-06"))

    def test_descricao_sinapi_integral_e_pendencia_no_indice_truncado(self):
        descricao = ("FORNECIMENTO E INSTALAÇÃO DE REVESTIMENTO DE PAREDE COM MATERIAL E ESPESSURA "
                     "ESPECIFICADOS EM PROJETO, INCLUSIVE PREPARAÇÃO DA SUPERFÍCIE E FIXAÇÃO COM JUNTA "
                     "ALINHADA E ACABAMENTO POLIDO")
        parametros = {"descricao": descricao, "un": "m2"}
        sinapi = {"SINAPI": "2026-08"}
        self.indice("SINAPI", "composicao", "105000", descricao[:160], "m2")
        amostra = self.modelos()[1]
        with closing(openpyxl.load_workbook(amostra)) as wb:
            wb["Composições"]["C10"] = descricao
            wb["Composições"]["D10"] = "M2"
            wb.save(amostra)
        preparar_catalogo(self.catalogo, [amostra], sinapi)
        resultado = buscar_servico(self.catalogo, parametros)
        self.assertIsNone(resultado["propria"])
        self.assertIsNone(resultado["oficial"])
        self.assertIn("truncada", resultado["motivo"])
        pasta = T.PASTA_UNIDADE / "6-SINAPI" / "SINAPI_2026_08"
        pasta.mkdir(parents=True)
        with closing(openpyxl.Workbook()) as wb:
            ws = wb.active
            ws.title = "CCD"
            row = [None] * (T.UF_COL["composicao"] + 1)
            row[1:4] = ["105000", descricao, "M2"]
            row[T.UF_COL["composicao"]] = 10
            ws.append(["Mês de referência: 08/2026", "Com desoneração"])
            for _ in range(9):
                ws.append([])
            ws.append(row)
            wb.save(pasta / "SINAPI_REFERÊNCIA_2026_08.xlsx")
        preparar_catalogo(self.catalogo, [amostra], sinapi)
        resultado = buscar_servico(self.catalogo, parametros)
        self.assertEqual(resultado["oficial"]["descricao"], descricao)
        self.assertIsNone(resultado["propria"])

    def test_importacao_libera_cada_indice_antes_da_proxima_fonte_e_dos_modelos(self):
        class Indice(dict):
            pass

        vivos = []
        fontes = []

        def carregar(fonte, mes):
            self.assertTrue(all(ref() is None for ref in vivos))
            dados = Indice(onerado={"composicao": {"1": [10, "Serviço", "m"]}})
            vivos.append(weakref.ref(dados))
            fontes.append(fonte)
            return dados

        def modelos(_):
            self.assertEqual(fontes, list(EDICOES))
            self.assertTrue(all(ref() is None for ref in vivos))
            return iter(())

        with patch.object(C, "_carregar_indice", side_effect=carregar), patch.object(C, "_modelos", side_effect=modelos):
            preparar_catalogo(self.catalogo, [], EDICOES)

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
        item = {"tabela": "ORSE", "cod": "258", "un": "m", "descricao": servico["descricao"]}
        sug = {"itens_sugeridos": [dict(item)]}
        it = G._validar_sugestoes_orcamento(M, sug, EDICOES,
                                            modalidade="retomada_edificacao")["itens_sugeridos"][0]
        self.assertEqual((it["fonte_validada"], it["preco_onerado"], it["preco_desonerado"]), ("ORSE", 27.29, None))
        sem_edicao = {"itens_sugeridos": [item]}
        validada = validar_sugestoes(sem_edicao, {}, modalidade="retomada_edificacao")
        self.assertEqual(validada["itens_sugeridos"][0]["mes_validado"], "2026-08")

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
        reimportado = self.raiz / "catalogo-reimportado.sqlite"
        preparar_catalogo(reimportado, modelos, EDICOES)
        reimportadas = [buscar_servico(reimportado, {"descricao": desc, "un": un})["propria"]
                       for desc, un in servicos]
        self.assertEqual([r["id"] for r in reimportadas], [r["id"] for r in refs])
        self.assertEqual([r["componentes"] for r in reimportadas], [r["componentes"] for r in refs])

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
        for item in sug["itens_sugeridos"]:
            item["descricao"] = desc
        itens = G._validar_sugestoes_orcamento(M, sug, EDICOES,
                                               modalidade="retomada_edificacao")["itens_sugeridos"]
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
