import hashlib
import json
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf

from scripts import teste_cego_barravento as cego


def gravar(caminho, dados):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return caminho


def item(id_, descricao, **campos):
    return {"id": id_, "bloco": "Bloco A", "grupo": "Instalações",
            "descricao": descricao, "un": "un", "quant": "100",
            "fonte": "SINAPI", "codigo": "12345", "preco_sem_bdi": "100",
            "preco_com_bdi": "123.19", "bdi": "0.2319", "parcial": "12319", **campos}


class TesteCegoBarravento(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.processo = self.raiz / "coleta"
        self.destino = self.raiz / "ensaio"
        self.docs = self.processo / "documentos"
        self.docs.mkdir(parents=True)
        self.entrada = []
        isolada = self.raiz / "instalacao_simulada"
        for modulo, campos in (
            (cego.nucleo, {"BASE": isolada}),
            (cego.sei_unidades, {"BASE": isolada}),
            (cego.tabelas, {nome: isolada / nome.lower()
                            for nome in ("INDICE", "ANALITICO", "DL", "BIBLIOTECA", "PASTA_UNIDADE")}),
        ):
            remendo = patch.multiple(modulo, **campos)
            remendo.start()
            self.addCleanup(remendo.stop)

    def documento(self, ordem, data="01/09/2026", **extras):
        id_ = str(900000 + ordem)
        nome = f"Documento {ordem} ({id_})"
        arquivo = f"{ordem:03d}_documento.txt"
        (self.docs / arquivo).write_text(f"{nome}\n{'=' * 70}\nCorpo {ordem}", encoding="utf-8")
        d = {"ordem": ordem, "id": id_, "nome": nome, "arquivo": arquivo, "data": data, **extras}
        self.entrada.append(d)
        return d

    def producao(self):
        return [{"descricao": f"Gerado documento público {d['id']}", "data": d["data"]}
                for d in self.entrada]

    def autos(self):
        for ordem in (34, 36, 37, 38, 43):
            self.documento(ordem)
        for ordem in (14, 15, 39, 40, 41, 42, 47, 55, 64, 65):
            self.documento(ordem)
        self.documento(66, "03/09/2026")
        return gravar(self.processo / "dados.json",
                      {"numero": cego.NUMERO, "documentos": self.entrada, "andamentos": self.producao()})

    def test_recorte_exclui_gabaritos_derivados_e_posteriores(self):
        cadastro = self.autos()
        doc = self.entrada[0]
        doc["imagens"] = ["034_img_p1.png", "034_img_p1_q1.png", "066_img_p1.png"]
        for nome in [*doc["imagens"], "014_img_p2_q1.png", "034_copia.txt"]:
            (self.docs / nome).write_text(nome, encoding="utf-8")
        original = self.processo / "cache_anexos" / f"{doc['id']}.pdf"
        original.parent.mkdir()
        original.write_bytes(b"%PDF-fixture")
        doc["original"] = str(original)
        self.entrada[-1]["original"] = str(original.parent / f"{self.entrada[-1]['id']}.pdf")
        Path(self.entrada[-1]["original"]).write_bytes(b"%PDF-gabarito")
        self.documento(21, "04/09/2026")
        gravar(self.docs / "_imagens.json", {"34": {"id": doc["id"], "fonte": "original"}})
        doc_043 = next(d for d in self.entrada if d["ordem"] == 43)
        doc_066 = next(d for d in self.entrada if d["ordem"] == 66)
        doc_043["data"] = doc_066["data"]
        eventos = [{"descricao": f"Registro de documento externo ({doc_043['id']})",
                    "data": "03/09/2026 08:00"},
                   {"descricao": f"Documento gerado ({doc_066['id']})", "data": "03/09/2026 12:00"}]
        eventos += [e for e in self.producao() if e["descricao"].split()[-1] not in (doc_043["id"], doc_066["id"])]
        gravar(cadastro, {"numero": cego.NUMERO, "documentos": self.entrada, "andamentos": eventos})
        recorte = cego.preparar_recorte(self.processo, self.destino)
        dados = json.loads((recorte.parent / "manifesto.json").read_text())
        admitidos = {d["ordem"] for d in dados["admitidos"]}
        self.assertTrue({"034", "036", "037", "038", "043"} <= admitidos)
        self.assertFalse(admitidos & {"014", "015", "039", "040", "041", "042", "047", "055", "064", "065", "066"})
        nomes = {p.name for p in recorte.iterdir()}
        self.assertTrue({"034_img_p1.png", "034_img_p1_q1.png", "034_original.pdf"} <= nomes)
        self.assertFalse(nomes & {"066_img_p1.png", "014_img_p2_q1.png", "034_copia.txt", "021_documento.txt"})
        self.assertTrue(all(d["id"] and d["data_producao"] and d["sha256"] for d in dados["admitidos"]))
        self.assertTrue(any(d["ordem"] == "021" and "posterior" in d["motivo"] for d in dados["excluidos"]))

    def test_cronologia_exige_producao_e_numero_sei_univoco(self):
        corte = self.documento(66, "10/09/2026")
        primario = self.documento(34, "05/09/2026")
        outro = self.documento(36, "31/08/2026")
        antigo = self.documento(37, "31/08/2026")
        def evento(descricao, data):
            return {"descricao": descricao, "data": data}

        producao = evento(f"Gerado documento público {corte['id']} (Orçamento)", "01/09/2026 11:00")
        eventos = [
            evento(f"Processo remetido com menção ao documento ({corte['id']})", "10/09/2026 12:00"),
            evento(f"Gerado documento público {primario['id']} (Memorial)", "05/09/2026 08:00"),
            evento(f"Gerado documento público {primario['id']} (Memorial), menciona {outro['id']}", "31/08/2026 08:00"),
            evento(f"Gerado documento público {antigo['id']} (Levantamento)", "31/08/2026 08:00"),
        ]
        for nome, andamentos, esperado in (
            ("sem-producao-066", [eventos[0], *eventos[3:]], set()),
            ("com-producao-066", [producao, *eventos], {"037"}),
            ("066-com-dois-alvos",
             [evento(f"Gerado documento público {corte['id']} e {primario['id']}", producao["data"]), eventos[3]],
             set()),
            ("066-apenas-registrado",   # o registro do 066 é o corte: o gabarito entrou no processo ali
             [evento(f"Registro de documento externo {corte['id']}", producao["data"]), eventos[3]],
             {"037"}),
        ):
            with self.subTest(nome=nome):
                gravar(self.processo / "dados.json", {"numero": cego.NUMERO, "documentos": self.entrada,
                                                     "andamentos": andamentos})
                recorte = cego.preparar_recorte(self.processo, self.destino / nome)
                manifesto = cego._ler(recorte.parent / "manifesto.json")
                self.assertEqual({d["ordem"] for d in manifesto["admitidos"]}, esperado)
                motivos = {d["ordem"]: d["motivo"] for d in manifesto["excluidos"]}
                for ordem in {"034", "036", "037"} - esperado:
                    posterior = esperado and ordem == "034" and nome != "066-apenas-registrado"  # lá o 034 não tem evento
                    self.assertIn("posterior" if posterior else "cronologia", motivos[ordem])

    def test_cronologia_concilia_precisoes_sem_aceitar_conflitos(self):
        self.documento(34, "31/08/2026")
        self.documento(36, "01/09/2026 09:00")
        self.documento(37, "01/09/2026")
        corte = self.documento(66, "01/09/2026 10:00")
        for i, (citada, admitidos, data_corte) in enumerate((
            ("01/09/2026", {"034", "036"}, "2026-09-01T10:00:00"),
            ("2026-09-01T10:00:30", {"034", "036"}, "2026-09-01T10:00:30"),
            ("01/09/2026 11:00", set(), None),
            ("02/09/2026", set(), None),
        )):
            with self.subTest(citada=citada):
                corte["data_producao"] = citada
                gravar(self.processo / "dados.json", {"numero": cego.NUMERO, "documentos": self.entrada,
                                                     "andamentos": self.producao()})
                recorte = cego.preparar_recorte(self.processo, self.destino / str(i))
                manifesto = cego._ler(recorte.parent / "manifesto.json")
                self.assertEqual({d["ordem"] for d in manifesto["admitidos"]}, admitidos)
                self.assertEqual(manifesto["corte"], data_corte)

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap indisponível")
    def test_claude_nao_abre_066_de_outra_revisao(self):
        # /tmp é mascarado pelo comando antigo. A revisão irmã precisa ficar fora dele.
        with TemporaryDirectory(dir=cego.RAIZ, prefix=".fixture-barravento-") as raiz:
            raiz = Path(raiz)
            destino, irma = raiz / "atual", raiz / "anterior"
            area = destino / "entrada"
            area.mkdir(parents=True)
            (area / "admitido.txt").write_text("admitido")
            irma.mkdir()
            marcador = irma / "066.txt"
            marcador.write_text("gabarito")
            programa = ('from pathlib import Path; import sys; '
                        'print(Path("admitido.txt").read_text()); '
                        'p = Path(sys.argv[1]); print(p.read_text() if p.is_file() else "inacessível")')
            pedido = {"area": area, "slot": "simulado"}
            with (patch.object(cego.analise, "comando_claude",
                               return_value=["/usr/bin/python3", "-c", programa, str(marcador)]),
                  patch.object(cego.analise.CC, "arquivos_login", return_value=()),
                  cego.analise.usar_claude_pedido(pedido), cego._ambiente(destino, self.processo)):
                comando = cego.analise.comando_claude("fixture")
                resultado = subprocess.run(comando, cwd=area, capture_output=True, text=True, check=True)
            self.assertEqual(resultado.stdout.splitlines(), ["admitido", "inacessível"])

    def test_afericao_com_receita_real_do_resolvedor(self):
        from tests import test_composicao_edificacao

        fixture = test_composicao_edificacao.TestComposicaoEdificacao()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.propor(s1=fixture.adaptacao(fixture.troca()))
        grupo = fixture.resolver(fixture.servico)
        self.assertEqual(len(grupo["composicoes"]), 1)
        p = cego._extrair_previsao({"itens": grupo["itens"], "planilhas": {}}, [grupo])
        base = {"fonte": "SINAPI", "mes": test_composicao_edificacao.MES, "codigo": "100"}
        componentes = [
            {"fonte": "SINAPI", "codigo": "11", "un": "pç", "coef": "25"},
            {"fonte": "SINAPI", "codigo": "200", "un": "h", "coef": "2", "componentes": [
                {"fonte": "SINAPI", "codigo": "20", "un": "h", "coef": "0.5"},
                {"fonte": "SINAPI", "codigo": "21", "un": "h", "coef": "1"},
            ]},
        ]
        g = item("g", fixture.servico["descricao"], fonte="PRÓPRIA", base=base, componentes=componentes,
                 bloco="A", grupo="Acabamentos", un="m²")
        metricas = cego._aferir(p, {"itens": [g]})["metricas"]
        self.assertEqual([metricas[k]["numerador"] for k in "be"], [1, 1])

    def test_propria_sem_coeficiente_fica_fora_apenas_de_b_e_e(self):
        base = {"fonte": "SINAPI", "codigo": "80000", "mes": "2026-08"}
        g = item("g", "Composição de alvenaria", fonte="PRÓPRIA", base=base,
                 componentes=[{"fonte": "SINAPI", "codigo": "77", "un": "h", "coef": None}])
        p = {**g, "id": "p", "componentes": [{**g["componentes"][0], "coef": "1"}]}
        m = cego._aferir({"itens": [p]}, {"itens": [g]})["metricas"]
        self.assertEqual({k: m[k]["denominador"] for k in "abcde"}, dict(a=1, b=0, c=1, d=1, e=0))
        for k in "be":
            self.assertIn("coeficientes", m[k]["excluidos"][0]["motivo"])

    def test_empate_por_uma_previsao_independe_da_ordem(self):
        origens = [{"documento": "037", "pagina": 2, "linha": 9}]
        p = item("p", "Porta de madeira", quant="50", origens=origens)
        refs = [item("g1", p["descricao"], quant="1", pagina=1),
                item("g2", p["descricao"], quant="50", pagina=2)]
        for itens in (refs, refs[::-1]):
            resultado = cego._aferir({"itens": [p]}, {"itens": itens})
            self.assertEqual(resultado["metricas"]["c"]["numerador"], 0)
            self.assertEqual(resultado["casamentos"], [])
            relatorio = cego._relatorio(resultado, {}, "fixture")
            for trecho in ("g1", "g2", "a confirmar", "037, página 2, linha 9"):
                self.assertIn(trecho, relatorio)

    def test_066_sem_marcas_preserva_folha_e_complementa_item(self):
        texto = self.raiz / "066_documento.txt"
        texto.write_text("\n".join(f"linha {i}" for i in range(101)), encoding="utf-8")
        imagem = self.raiz / "066_img_p2.png"
        imagem.write_bytes(b"imagem simulada")
        comum = item("base", "Porta de madeira", linha="3", item_planilha="1.2.1",
                     preco_sem_bdi=None)
        outro = item("outro", "Pintura acrílica", linha="5", item_planilha="1.2.2")

        def ler(entradas, pedido):
            if entradas:
                self.assertEqual(entradas, [(imagem, imagem.name)])
                self.assertEqual(pedido["pagina"], 2)
                self.assertEqual(pedido["texto"], "")
                imagem_comum = {**comum, "linha": "4", "preco_sem_bdi": "100", "quant": "2", "codigo": "12346"}
                return {"itens": [imagem_comum, outro], "grupos": []}
            return {"itens": [comum] if "linha 100" not in pedido["texto"] else [], "grupos": []}
        with patch.object(cego, "_transcrever_gabarito", side_effect=ler) as transcrever:
            g = cego._ler_gabarito(texto, self.raiz)
        self.assertEqual(transcrever.call_count, 3)
        self.assertEqual([(i["descricao"], i["pagina"], i["preco_sem_bdi"]) for i in g["itens"]],
                         [("Porta de madeira", 2, "100"), ("Pintura acrílica", 2, "100")])
        self.assertIsNone(g["itens"][0]["quant"])
        self.assertIsNone(g["itens"][0]["codigo"])
        self.assertIn("codigo a confirmar", g["paginas"][-1]["observacao"])

    def test_escopos_opostos_com_mesmo_codigo_ficam_a_confirmar(self):
        g = item("066-p2-l4", "Porta com fornecimento de ferragens", pagina=2)
        p = item("p", "Porta sem fornecimento de ferragens",
                 origens=[{"documento": "037", "pagina": 3, "linha": 9}])
        resultado = cego._aferir({"itens": [p]}, {"itens": [g]})
        self.assertEqual(resultado["metricas"]["a"]["numerador"], 0)
        self.assertEqual(resultado["casamentos"], [])
        relatorio = cego._relatorio(resultado, {}, "fixture")
        for trecho in ("escopo a confirmar", g["descricao"], p["descricao"], g["id"],
                       "037, página 3, linha 9"):
            self.assertIn(trecho, relatorio)

    def test_066_divergencia_de_grupo_nao_duplica_servico(self):
        texto = self.raiz / "066_documento.txt"
        texto.write_text("Orçamento sem marcas de página")
        (self.raiz / "066_img_p2.png").write_bytes(b"imagem simulada")
        linha = item("simulado", "Porta de madeira", grupo="Portas", linha="4")
        with patch.object(cego, "_transcrever_gabarito", side_effect=[
            {"itens": [linha], "grupos": []},
            {"itens": [{**linha, "grupo": "Esquadrias"}], "grupos": []},
        ]):
            gabarito = cego._ler_gabarito(texto, self.raiz)
        self.assertEqual(len(gabarito["itens"]), 1)
        recuperada, = gabarito["itens"]
        self.assertIsNone(recuperada["grupo"])
        self.assertEqual(recuperada["origens_066"], ["066-ptrecho 1-l4", "066-p2-l4"])
        resultado = cego._aferir({"itens": []}, gabarito)
        self.assertEqual(resultado["metricas"]["a"]["denominador"], 1)
        totais = resultado["metricas"]["f"]
        self.assertEqual(totais["geral"]["soma_linhas_pdf"], Decimal("12319"))
        self.assertEqual(totais["grupos"], [])
        relatorio = cego._relatorio(resultado, gabarito, "fixture")
        for trecho in ("grupo a confirmar", "Possível duplicidade", "Portas", "Esquadrias",
                       *recuperada["origens_066"]):
            self.assertIn(trecho, relatorio)

    def test_fluxo_066_so_com_imagens_verificadas_preserva_paginas(self):
        self.autos()
        doc = self.entrada[-1]
        (self.docs / doc["arquivo"]).unlink()
        doc["imagens"] = ["066_img_p10.png", "066_img_p2.png"]
        for nome in (*doc["imagens"], "066_img_p3.png"):
            (self.docs / nome).write_bytes(b"imagem simulada")
        gravar(self.docs / "_imagens.json", {"66": {"id": doc["id"]}})
        gravar(self.processo / "dados.json", {"numero": cego.NUMERO, "documentos": self.entrada,
                                             "andamentos": self.producao()})
        recorte = cego.preparar_recorte(self.processo, self.destino)
        previsao = cego._congelar(recorte.parent, {"itens": []})
        area = previsao.parent / "documento_066"
        area.mkdir()
        (area / "066_img_p3.png").write_bytes(b"copia sem vinculo no cadastro")
        with patch.object(cego, "_transcrever_gabarito", return_value={"itens": [], "grupos": []}) as ler:
            relatorio = cego.executar(self.processo, self.destino).read_text()
        self.assertTrue(previsao.is_file())
        self.assertEqual([(c.args[1]["pagina"], [nome for _, nome in c.args[0]]) for c in ler.call_args_list],
                         [(2, ["066_img_p2.png"]), (10, ["066_img_p10.png"])])
        self.assertIn("| 2 | 0 | 1 |", relatorio)

    def test_bdi_reconhece_clausula_de_contratacao_e_abreviatura(self):
        unitario = "Regime de execução: empreitada por preço unitário"
        global_ = "A contratação será por empreitada por preço global"

        def modalidade(*linhas):
            return cego._modalidade_bdi([(doc, f"{'=' * 70}\n{texto}") for doc, texto in linhas])

        with self.subTest(caso="cláusula conflitante"):
            valor, _, pergunta = modalidade(("034", unitario), ("035", global_))
            self.assertIsNone(valor)
            for doc, trecho in (("034", unitario), ("035", global_)):
                self.assertIn(f"{doc} — {trecho}", pergunta)
        with self.subTest(caso="abreviatura"):
            self.assertEqual(modalidade(("034", "Regime de execução: P.U."))[0], "P.U.")
        with self.subTest(caso="cláusula sem regime"):
            self.assertEqual(modalidade(("034", unitario),
                                        ("035", "A contratação será por meio de licitação"))[0], "P.U.")

    def test_quantidade_066_usa_evidencia_da_coluna_e_preserva_literal(self):
        texto = self.raiz / "066_documento.txt"
        texto.write_text("Orçamento sem marcas de página")
        porta = item("g", "Porta de madeira", quant="1.000", preco_sem_bdi="1.234,56")
        janela = item("g2", "Janela de alumínio", quant="1.000.000", linha="2")
        for caso, outras, denominador, acertos in (
            ("milhar-br", [janela], 2, (0, 1)),
            ("decimal-br", [{**janela, "quant": "2,5"}], 2, (0, 1)),
            ("decimal-ponto", [{**janela, "quant": "2.5"}], 2, (1, 0)),
            ("indeterminado", [], 0, (0, 0)),
            ("divergente", [janela, {**janela, "quant": "2.5", "linha": "3"}], 2, (0, 0)),
        ):
            with self.subTest(caso=caso):
                pasta = self.raiz / caso
                pasta.mkdir()
                with patch.object(cego, "_transcrever_gabarito",
                                  return_value={"itens": [porta, *outras], "grupos": []}):
                    gabarito = cego._ler_gabarito(texto, pasta)
                self.assertEqual(gabarito["itens"][0]["quant"], "1.000")
                for previsto, acerto in zip(("1", "1000"), acertos):
                    p = {**porta, "id": "p", "quant": previsto}
                    resultado = cego._aferir({"itens": [p]}, gabarito)
                    c = resultado["metricas"]["c"]
                    self.assertEqual((c["denominador"], c["numerador"]), (denominador, acerto))
                    if caso in {"indeterminado", "divergente"}:
                        relatorio = cego._relatorio(resultado, gabarito, "fixture")
                        for trecho in ("quantidade a confirmar", "066-ptrecho 1-l1", "1.000"):
                            self.assertIn(trecho, relatorio)

    def test_bdi_segue_modalidade_documentada_e_expoe_duvida(self):
        self.autos()
        textos = {"global": "Regime de execução: empreitada por preço global.",
                  "unitario": "Regime de execução: empreitada por preço unitário."}

        def insumos(destino, info):
            with cego.closing(cego.sqlite3.connect(destino / "catalogo.sqlite")) as banco:
                banco.execute("CREATE TABLE metadados (chave, valor)")
                banco.executemany("INSERT INTO metadados VALUES (?, ?)", [("pendencias", "{}"), ("assinatura", "x")])
                banco.execute("CREATE TABLE referencias (fonte, dados)")
                banco.commit()
            return contexto_original(destino, info)

        contexto_original = cego._insumos
        for caso, trechos, esperado in (
            ("global", [textos["global"]], "GLOBAL"),
            ("unitario", [textos["unitario"]], "P.U."),
            ("clausula", ["A obra será executada sob o regime de empreitada por preço global."], "GLOBAL"),
            ("sem-evidencia", ["Objeto: reforma da escola."], None),
            ("conflito", [textos["global"], textos["unitario"]], None),
            ("conflito-clausula", [textos["unitario"],
                                   "A contratação será por empreitada por preço global"], None),
            ("alternativas", ["Regime de execução: preço unitário ou global.", textos["global"]], None),
        ):
            with self.subTest(caso=caso):
                for doc, trecho in zip(self.entrada[:2], [*trechos, "Objeto: reforma da escola."]):
                    (self.docs / doc["arquivo"]).write_text(f"{doc['nome']}\n{'=' * 70}\n{trecho}")
                destino = self.destino / caso
                recorte = cego.preparar_recorte(self.processo, destino)
                (recorte.parent / "parciais").mkdir()
                with (patch.object(cego, "_insumos", side_effect=insumos),
                      patch.object(cego, "preparar_catalogo", side_effect=lambda caminho, *_: caminho),
                      patch("sei_composicoes.garantir", return_value=({}, [])),
                      patch("sei_goinfra_comp.garantir", return_value=({}, "fixture")),
                      patch("jasei.unidades.gercon._modelos_civis", return_value=[]),
                      patch("sei_normas_edificacao.ler_encargos_sinapi", return_value={}),
                      patch("sei_planilha_edificacao.ler_bdi_civil", return_value={"normal": 0.23}) as bdi,
                      patch.object(cego, "transcrever_remanescentes", return_value={"servicos": []}),
                      patch.object(cego, "montar_edificacao", return_value={"itens": [], "planilhas": {}})):
                    previsao = cego._ler(cego.gerar_previsao(recorte, destino))
                self.assertEqual([c.args[3] for c in bdi.call_args_list], [esperado] * 2 if esperado else [])
                if not esperado:
                    motivo = previsao["insumos"]["BDI"]
                    self.assertIn("a confirmar", motivo)
                    self.assertIn("034", motivo)
                    self.assertIn(trechos[0], motivo)
                    if len(trechos) == 2:
                        self.assertIn(f"036 — {trechos[1]}", motivo)

    def test_ia_recebe_apenas_recorte_sem_resumos_contaminados(self):
        cadastro = self.autos()
        self.entrada[0]["imagens"] = ["034_img_p1.png"]
        gravar(cadastro, {"numero": cego.NUMERO, "documentos": self.entrada, "andamentos": self.producao()})
        gravar(self.docs / "_imagens.json", {"34": {"id": self.entrada[0]["id"], "fonte": "original"}})
        with pymupdf.open() as pdf:
            pdf.new_page(width=100, height=100).get_pixmap().save(self.docs / "034_img_p1.png")
        marcador = "MARCADOR DO GABARITO"
        for relativo in ("analise.json", "indice_busca/066.txt", "cache/066.txt", "R1/resultado.json"):
            caminho = self.processo / relativo
            caminho.parent.mkdir(exist_ok=True)
            caminho.write_text(marcador, encoding="utf-8")
        (self.docs / "066_documento.txt").write_text(marcador, encoding="utf-8")
        recorte = cego.preparar_recorte(self.processo, self.destino)
        permitidos = {(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in recorte.iterdir()}
        entradas_ia = set()
        conteudo_visivel = []

        @contextmanager
        def admitir(*args, **kwargs):
            yield {"ok": True, "conta": "simulada", "id_cli": "simulado"}

        def responder(numero, instrucao, finalidade, entradas, saidas, *, insumos_json, **opcoes):
            entradas_ia.update((nome, hashlib.sha256(caminho.read_bytes()).hexdigest()) for caminho, nome in entradas)
            conteudo_visivel.append(json.dumps(insumos_json))
            self.assertEqual(saidas, ("transcricao.json",))
            return {"transcricao.json": json.dumps({"estado": "ilegivel", "linhas_fonte": ["1"],
                    "linhas": [{"linha": "1", "tipo": "pendente", "motivo": "fixture"}]})}

        with (patch("jasei.ia.piloto.no_piloto", return_value=True),
              patch("jasei.ia.piloto.chamada", side_effect=admitir),
              patch("jasei.analise.executar_arquivos_avulsos", side_effect=responder),
              patch.object(cego, "_insumos", return_value=(self.destino / "catalogo.sqlite", {}, {})),
              patch.object(cego, "montar_edificacao", return_value={"itens": [], "planilhas": {}})):
            cego.gerar_previsao(recorte, self.destino)
        self.assertEqual(len(conteudo_visivel), 5)
        self.assertTrue(entradas_ia)
        self.assertTrue(entradas_ia <= permitidos)
        self.assertNotIn(marcador, "\n".join(conteudo_visivel))

    def test_previsao_congelada_antes_de_abrir_066(self):
        cadastro = self.autos()
        ordem = []
        hash_antes = None
        previsao = self.destino / "R1/teste_cego/previsao.json"
        ler_original = cego._ler_gabarito

        def ler(*args, **kwargs):
            nonlocal hash_antes
            ordem.append("abrir_066")
            hash_antes = hashlib.sha256(previsao.read_bytes()).hexdigest()
            return ler_original(*args, **kwargs)

        def montar(*args, **kwargs):
            ordem.append("congelar_previsao")
            return {"itens": [], "planilhas": {}}

        with (patch.object(cego, "transcrever_remanescentes", return_value={"servicos": []}),
              patch.object(cego, "_insumos", return_value=(self.destino / "catalogo.sqlite", {}, {})),
              patch.object(cego, "montar_edificacao", side_effect=montar),
              patch.object(cego, "_ler_gabarito", side_effect=ler),
              patch.object(cego, "_transcrever_gabarito", side_effect=[
                  cego.analise.EsperaIA({"motivo": "cota simulada"}), {"itens": [], "grupos": []}])):
            with self.assertRaises(cego.analise.EsperaIA):
                cego.executar(cadastro.parent, self.destino)
            self.assertEqual(ordem, ["congelar_previsao", "abrir_066"])
            hash_pausado = hash_antes
            relatorio = cego.executar(cadastro.parent, self.destino)
            self.assertTrue(relatorio.is_file())
            self.assertEqual(hash_pausado, hashlib.sha256(previsao.read_bytes()).hexdigest())
            self.assertEqual(ordem.count("congelar_previsao"), 1)
            previsao.chmod(0o600)
            previsao.write_text("{}")
            with self.assertRaisesRegex(ValueError, "hash"):
                cego.executar(cadastro.parent, self.destino)
            self.assertEqual(ordem.count("abrir_066"), 2)

    def test_denominador_do_gabarito_e_casamento_varias_para_uma(self):
        origens = [{"documento": "037", "pagina": 1, "linha": i} for i in (3, 4, 5)]
        gabarito = [item("instalado", "Poste com duas luminárias instalado"),
                    item("repetido", "Poste com duas luminárias instalado", grupo="Apoios"),
                    item("ausente", "Lavatório inox", codigo="22222"),
                    item("outro", "Porta corta-fogo", codigo="33333"),
                    {"id": "ilegivel", "pagina": 2, "motivo_ilegivel": "imagem cortada"}]
        p = [item("p", gabarito[0]["descricao"], origens=origens, servicos=["poste", "luminárias", "lâmpadas"])]
        resultado = cego._aferir({"itens": p}, {"itens": gabarito})
        a = resultado["metricas"]["a"]
        self.assertEqual(a["denominador"], 4)
        self.assertEqual(a["numerador"], 1)
        self.assertEqual([i["id"] for i in a["excluidos"]], ["ilegivel"])
        self.assertEqual(resultado["casamentos"][0]["origens"], origens)

    def test_limites_inclusivos_e_afericao_por_metrica(self):
        base = {"fonte": "SINAPI", "codigo": "80000", "mes": "2026-08"}
        componentes = [{"fonte": "SINAPI", "codigo": "77", "un": "h", "coef": "100"}]
        g = item("g", "Composição de alvenaria", fonte="PRÓPRIA", base=base, componentes=componentes)
        p = {**g, "id": "p", "quant": "102", "preco_sem_bdi": "102",
             "componentes": [{**componentes[0], "coef": "105"}]}

        def aferir(prev=p, ref=g):
            return cego._aferir({"itens": [prev]}, {"itens": [ref]})["metricas"]

        m = aferir()
        self.assertTrue(all(m[k]["numerador"] == 1 for k in "bcde"))
        self.assertEqual(aferir({**p, "quant": "102.0001"})["c"]["numerador"], 0)
        self.assertEqual(aferir({**p, "bdi": "0.1865"})["d"]["numerador"], 0)
        self.assertEqual(aferir({**p, "base": {**base, "codigo": "80001"}})["b"]["numerador"], 0)
        self.assertEqual(aferir({**p, "base": {**base, "codigo": "80001"}})["e"]["numerador"], 0)
        ilegivel = aferir(ref={**g, "componentes": [{**componentes[0], "coef": None}]})
        self.assertEqual(ilegivel["e"]["denominador"], 0)
        self.assertTrue(all(ilegivel[k]["denominador"] == 1 for k in "acd"))
        self.assertEqual(ilegivel["b"]["denominador"], 0)
        self.assertEqual(aferir({**p, "quant": "0"}, {**g, "quant": "0"})["c"]["numerador"], 1)
        self.assertEqual(aferir({**p, "quant": "0.01"}, {**g, "quant": "0"})["c"]["numerador"], 0)

    def test_relatorio_totais_e_metas(self):
        g = item("g", "Porta de madeira")
        extra = item("novo", "Vidro comum", codigo="999", grupo="Vidraçaria")
        divergente = item("local", "Telha", fonte="GOINFRA", codigo="021399")
        previsao = {"itens": [extra], "total_onerado": "12319", "origem_recurso": {"tipo": "misto"}}
        gabarito = {"itens": [g, divergente, {"id": "x", "pagina": 1, "motivo_ilegivel": "borrado"}],
                    "total": "1794818.36", "grupos": [{"bloco": g["bloco"], "grupo": g["grupo"], "total": "24638"}]}
        resultado = cego._aferir(previsao, gabarito)
        self.assertEqual(resultado["total_referencia"], Decimal("1794818.36"))
        self.assertEqual(resultado["metas"], {"a": 80, "c": 80, "b": 70})
        self.assertEqual(set(resultado["metricas"]), set("abcdef"))
        self.assertEqual(resultado["metricas"]["a"]["denominador"], 1)
        self.assertEqual(resultado["metricas"]["f"]["geral"]["diferenca"], Decimal("-1782499.36"))

        pdf = self.raiz / "066.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 50), "Orcamento, revisao 03, onerado")
            doc.save(pdf)
        recorte = cego.preparar_recorte(self.autos().parent, self.destino)
        caminho = cego._congelar(recorte.parent, previsao)
        with patch.object(cego, "_transcrever_gabarito", return_value=gabarito) as ler:
            texto = cego.comparar_gabarito(caminho, pdf, self.destino).read_text()
        self.assertTrue(ler.call_args.args[0])
        for trecho in ("1.209", "108", "1.794.818,36", "Denominador", "Exclusivos da previsão",
                       "Não conferíveis", "borrado", "Divergência normativa", "021399", "Vidro comum"):
            self.assertIn(trecho, texto)
