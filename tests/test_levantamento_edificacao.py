"""Recortes do Barravento e, para a ausência de levantamento, cabeçalhos do
Jardim Petrópolis R12 (RESUMO) e do SINAPI ORSE 08-2026 (aba ORSE).
As fichas de transcrição simulam a IA, sem acesso à coleta ou aos catálogos.
"""
from contextlib import contextmanager
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sei_levantamento_edificacao as L


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "levantamento_edificacao"
PROCESSO = "25.24.000019313-3"


def linha(documento, numero, tipo, descricao, *, bloco="Implantação", grupo="Serviços",
          un="m²", pagina=1, **dados):
    return dict(id=f"{documento}:{pagina}:{numero}", documento=documento, pagina=pagina,
                linha=str(numero), tipo=tipo, descricao=descricao, bloco=bloco,
                grupo=grupo, un=un, **dados)


class LevantamentoEdificacaoTest(unittest.TestCase):
    def test_area_de_demolicao_exige_texto_e_vinculo_com_o_servico_na_planta(self):
        escopo = {"saldo": False, "tipo": "reforma"}
        fonte = ["DEMOLIR", "A=", "PISO", "12,50m2", "CERÂMICO"]
        parcela = {"linha": "4", "tipo": "parcela", "descricao": "Demolição de piso cerâmico", "bloco": "A",
                   "grupo": "Retiradas", "ambiente": "Térreo", "un": "m²", "valor": "12,50",
                   "memoria": "Demolição de piso", "coluna": "A=", "operacao": "valor", "operandos": ["12,50"]}

        def ler(texto=fonte, dados=parcela, motivo="Demolir piso cerâmico, linha 4", imagens=True):
            pedido = {"documento": "010", "pagina": 1, "intervencao": "reforma",
                      "imagens": ["p1.png"] if imagens else [], "texto": L._numerar(texto)}
            excluidas = [dict(linha=str(i), tipo="excluir", motivo=motivo) for i in (1, 2, 3, 5)]
            resposta = dict(estado="legivel", linhas_fonte=["4"], linhas=[dados, *excluidas])
            return L._linhas_da_pagina(resposta, pedido)

        l = ler()
        L._aplicar_escopo(l, escopo)
        item, = L.conciliar_linhas(l)["servicos"]
        self.assertEqual(item["quant"], Decimal("12.50"))
        self.assertEqual(item["origens"][0]["linhas_da_nota"], [1, 2, 3, 4, 5])
        for linhas in (ler(motivo="Demolir piso cerâmico, linha 44"), ler(imagens=False),
                       ler(texto=["MANTER", *fonte[1:]]), ler(texto=["NÃO DEMOLIR", *fonte[1:]]),
                       ler(texto=[*fonte[:3], "12,50 m2 e 22 m2", fonte[-1]]),
                       ler(texto=["DEMOLIR", "A=17,20", *fonte[2:]]),
                       ler(texto=[*fonte[:3], "- 12,50 m2", fonte[-1]]),
                       ler(texto=[*fonte[:3], "2 x 12,50 m2", fonte[-1]]),
                       ler(dados=dict(parcela, valor="13")), ler(dados=dict(parcela, operandos=["11"])),
                       ler(dados=dict(parcela, un="m")), ler(dados=dict(parcela, ambiente="")),
                       ler(dados=dict(parcela, descricao="Pintura de parede")),
                       ler(dados=dict(parcela, remanescente=True)), ler(dados=dict(parcela, multiplicador="2")),
                       ler() + [dict(i, pagina=2) for i in ler()]):
            L._aplicar_escopo(linhas, escopo)
            self.assertFalse(L.conciliar_linhas(linhas)["servicos"])
        for outro in ({"saldo": True}, dict(escopo, infraestrutura=True), dict(escopo, grupo="Estrutura")):
            linhas = ler()
            L._aplicar_escopo(linhas, outro)
            self.assertFalse(L.conciliar_linhas(linhas)["servicos"])

    def test_milhar_pt_br_e_numero_decimal_tipado(self):
        self.assertEqual(L._decimal("1.200"), Decimal("1200"))
        self.assertEqual(L._decimal("1.200,25"), Decimal("1200.25"))
        self.assertEqual(L._decimal(Decimal("1.200")), Decimal("1.200"))

    def test_parcela_arredondada_e_residual_com_memoria_alternativa(self):
        dados = {"divergencias": [], "pendencias": [], "avisos": [], "servicos": []}
        parcela = linha("034", 1, "parcela", "Piso", operacao="produto",
                        operandos=["3,333", "3"], valor="10,00", remanescente=True)
        resultado = L._medida([parcela], dados)
        self.assertEqual(resultado["escolha"]["quant"], Decimal("9.999"))
        residual = linha("034", 2, "residual", "Piso", valor="11")
        resultado = L._medida([parcela, residual], dados)
        L._conciliar_local(("piso", "", "m2"), "pátio", [resultado], dados, False)
        item, = dados["servicos"]
        self.assertEqual(item["quant"], Decimal("11"))
        self.assertEqual(item["origem_quantidade"]["tipo"], "residual")
        from sei_planilha_edificacao import _parcelas_adotadas
        self.assertEqual([p["quant"] for p in _parcelas_adotadas(item)], [Decimal("11")])

    def test_total_arredondado_confirma_memoria_com_quantidade_exata(self):
        parcela = linha("034", 1, "parcela", "Piso", memoria="piso", operacao="produto",
                        operandos=["2,33", "1,45"], valor="3,38", remanescente=True)
        total = linha("034", 2, "total", "Piso", memoria="piso", valor="3,38", remanescente=True)
        resultado = L.conciliar_linhas([parcela, total])
        self.assertEqual([s["quant"] for s in resultado["servicos"]], [Decimal("3.3785")])
        self.assertFalse(resultado["divergencias"])
        divergente = L.conciliar_linhas([parcela, {**total, "valor": "3,37"}])
        self.assertFalse(divergente["servicos"])
        self.assertTrue(divergente["divergencias"])

    def test_documento_confirma_memoria_na_precisao_publicada(self):
        comum = {"localizacao": "Pátio", "remanescente": True, "memoria": "piso"}
        parcela = linha("034", 1, "parcela", "Piso", operacao="produto",
                        operandos=["2,33", "1,45"], valor="3,38", **comum)
        total = linha("034", 2, "total", "Piso", valor="3,38", **comum)
        confirmacao = linha("037", 1, "total", "Piso", valor="3,38", **comum)
        r = L.conciliar_linhas([parcela, total, confirmacao])
        item, = r["servicos"]
        self.assertEqual(item["quant"], Decimal("3.3785"))
        self.assertEqual(len(item["origens"]), 3)
        self.assertFalse(r["divergencias"])
        self.assertFalse(L.conciliar_linhas([parcela, total, {**confirmacao, "valor": "3,37"}])["servicos"])

    def test_confirmacao_por_parcela_direta_e_precisao_publicada(self):
        comum = {"localizacao": "Pátio", "remanescente": True, "memoria": "piso"}
        for publicado in ("3,4", "3,38"):
            with self.subTest(publicado=publicado):
                parcela = linha("034", 1, "parcela", "Piso", operacao="produto",
                                operandos=["2,33", "1,45"], valor=publicado, **comum)
                confirmacao = linha("037", 1, "parcela", "Piso", valor=publicado, **comum)
                for dados in ([parcela], [confirmacao, parcela]):
                    r = L.conciliar_linhas(dados)
                    item, = r["servicos"]
                    self.assertEqual(item["quant"], Decimal("3.3785"))
                    self.assertFalse(r["divergencias"])
                r = L.conciliar_linhas([parcela, {**confirmacao, "valor": "3,5"}])
                self.assertFalse(r["servicos"])
                self.assertTrue(r["divergencias"])
                pendencias = [p for p in r["pendencias"] if isinstance(p, dict)]
                self.assertEqual({p["id"] for p in pendencias}, {parcela["id"], confirmacao["id"]})
                self.assertTrue(all("divergência" in p["motivo"] for p in pendencias))

    def test_confirmacao_preserva_zeros_da_precisao_publicada(self):
        comum = {"localizacao": "Pátio", "remanescente": True, "memoria": "piso"}
        parcela = linha("034", 1, "parcela", "Piso", operacao="produto",
                        operandos=["2,33", "1,45"], valor="3,4", **comum)
        total = linha("034", 2, "total", "Piso", valor="3,4", **comum)
        for tipo in ("parcela", "total"):
            with self.subTest(tipo=tipo):
                confirmacao = linha("037", 1, tipo, "Piso", valor="3,40", **comum)
                r = L.conciliar_linhas([parcela, total, confirmacao])
                self.assertFalse(r["servicos"])
                self.assertTrue(r["divergencias"])
                self.assertEqual({p["id"] for p in r["pendencias"] if isinstance(p, dict)},
                                 {parcela["id"], total["id"], confirmacao["id"]})
        r = L.conciliar_linhas([parcela, {**total, "valor": "3,40"}])
        self.assertFalse(r["servicos"])
        self.assertTrue(r["pendencias"])

    def test_publicacoes_diretas_compativeis_conservam_a_mais_precisa(self):
        comum = {"localizacao": "Pátio", "remanescente": True, "memoria": "piso"}
        for tipos in (("parcela", "parcela"), ("total", "total"), ("parcela", "total")):
            for valores in (("3,4", "3,38"), ("3,38", "3,4")):
                with self.subTest(tipos=tipos, valores=valores):
                    dados = [linha(doc, 1, tipo, "Piso", valor=valor, **comum)
                             for doc, tipo, valor in zip(("034", "037"), tipos, valores)]
                    r = L.conciliar_linhas(dados)
                    self.assertEqual([s["quant"] for s in r["servicos"]], [Decimal("3.38")])
                    self.assertEqual({o["documento"] for o in r["servicos"][0]["origens"]}, {"034", "037"})
                    self.assertFalse(r["divergencias"])
                    self.assertFalse(r["pendencias"])

    def test_soma_publicada_nao_herda_a_precisao_da_parcela_mais_precisa(self):
        comum = {"localizacao": "Pátio", "remanescente": True, "memoria": "piso"}
        parcelas = [
            linha("034", 1, "parcela", "Piso", operacao="produto", operandos=["2,33", "1,45"],
                  valor="3,4", **comum),
            linha("034", 2, "parcela", "Piso", valor="1,00", **comum),
        ]
        total = linha("037", 1, "total", "Piso", valor="4,40", **comum)
        r = L.conciliar_linhas([*parcelas, total])
        self.assertFalse(r["servicos"])
        self.assertTrue(r["divergencias"])
        self.assertEqual({p["id"] for p in r["pendencias"] if isinstance(p, dict)},
                         {item["id"] for item in [*parcelas, total]})
        for publicado in ("4,4", "4,38"):
            with self.subTest(publicado=publicado):
                r = L.conciliar_linhas([*parcelas, {**total, "valor": publicado}])
                self.assertEqual([s["quant"] for s in r["servicos"]], [Decimal("4.3785")])
                self.assertFalse(r["divergencias"])

    def test_total_confere_pela_soma_das_parcelas_publicadas(self):
        comum = {"remanescente": True, "memoria": "piso"}
        parcelas = [linha("034", n, "parcela", "Piso", operacao="produto",
                          operandos=["3,334", "1"], valor="3,33", **comum) for n in (1, 2)]
        total = linha("034", 3, "total", "Piso", valor="6,66", **comum)
        r = L.conciliar_linhas([*parcelas, total])
        self.assertEqual([s["quant"] for s in r["servicos"]], [Decimal("6.668")])
        self.assertFalse(r["divergencias"])
        self.assertFalse(L.conciliar_linhas([*parcelas, {**total, "valor": "6,65"}])["servicos"])

    def test_verba_na_descricao_e_unidade_mensuravel(self):
        placa = linha("034", 1, "residual", "Instalação de placa de identificação da verba federal",
                      coluna="A concluir", valor="3")
        self.assertEqual([s["quant"] for s in L.conciliar_linhas([placa])["servicos"]], [Decimal(3)])
        for unidade in ("VB.", "global"):
            self.assertFalse(L.conciliar_linhas([{**placa, "un": unidade}])["servicos"])

    def test_034_soma_parcelas_da_limpeza(self):
        texto = (FIXTURES / "034_limpeza.txt").read_text().splitlines()
        parcelas = [
            linha("034", n, "parcela", texto[5], memoria="limpeza", ambiente=texto[n - 1],
                  operacao="produto", operandos=[texto[n + deslocamento], "1"],
                  valor=texto[n + deslocamento + 2], remanescente=True)
            for n, deslocamento in [(15, 1), (21, 0), (26, 0), (31, 0)]
        ]
        total = linha("034", 36, "total", texto[5], memoria="limpeza", valor=texto[36])
        resultado = L.conciliar_linhas(parcelas + [total])
        item, = resultado["servicos"]
        self.assertEqual(item["quant"], Decimal("2015.65"))
        self.assertEqual(len(item["parcelas"]), 4)
        self.assertEqual([p["origem"]["linha"] for p in item["parcelas"]], ["15", "21", "26", "31"])
        self.assertEqual(item["parcelas"][0]["operandos"], ["87,70", "1"])
        self.assertEqual(item["parcelas"][0]["valor_transcrito"], "87,70")
        self.assertEqual(resultado["divergencias"], [])

    def test_036_traco_e_celula_ilegivel(self):
        texto = (FIXTURES / "036_hidrossanitario.txt").read_text().splitlines()
        # A quantidade de projeto sentinela e a marca "ilegível" exercitam
        # os dois destinos sem presumir valores em células vazias do recorte.
        traco = linha("036", 7, "residual", texto[6], un="UN", coluna=texto[3],
                      valor=texto[9], projeto="99")
        ilegivel = linha("036", 15, "residual", texto[14], un="UN", coluna=texto[3],
                         valor="ilegível", projeto="99")
        resultado = L.conciliar_linhas([traco, ilegivel])
        self.assertIn(traco["id"], {x.get("id") for x in resultado["excluidas"]})
        self.assertIn(ilegivel["id"], {x.get("id") for x in resultado["pendencias"] if isinstance(x, dict)})
        self.assertEqual(resultado["servicos"], [])

    def test_038_residual_negativo_nao_compensa_vizinho(self):
        texto = (FIXTURES / "038_caixas.txt").read_text().splitlines()
        linhas = [linha("038", n, "residual", texto[n - 1], un=texto[n], coluna="RESIDUAL",
                        projeto=texto[n + 1], executado=texto[n + 2], valor=texto[n + 3])
                  for n in (4, 9)]
        resultado = L.conciliar_linhas(linhas)
        self.assertEqual([i["quant"] for i in resultado["servicos"]], [Decimal("0"), Decimal("24")])
        self.assertIn("-19,00", resultado["avisos"][0]["mensagem"])

    def test_remanescente_prevalece_sobre_total_e_memoria_043(self):
        texto = (FIXTURES / "043_chapisco.txt").read_text().splitlines()
        ambientes = ["Ed. infantil A,B", "Lactário", "Bebês", "Ed. infantil C", "B. inf. fem.",
                     "B. inf. masc.", "Repouso", "Repouso", "Ed. infantil D", "Circ. ext."]
        base = dict(bloco="Educação infantil A,B,C,D", grupo="Revestimentos",
                    localizacao="Paredes do bloco")
        parcelas = [linha("043", n, "parcela", texto[23], pagina=6, memoria="chapisco", ambiente=ambiente,
                          operacao="valor", operandos=[texto[n - 1]], valor=texto[n - 1], **base)
                    for n, ambiente in enumerate(ambientes, 26)]
        total = linha("043", 36, "total", texto[23], pagina=6, memoria="chapisco", valor=texto[35], **base)
        # Residual sentinela para a mesma localização, não transcrito do 043.
        residual = linha("034", 10, "residual", "Chapisco", coluna="A CONCLUIR", valor="350,00", **base)
        resultado = L.conciliar_linhas([*parcelas, total, residual])
        item, = resultado["servicos"]
        self.assertEqual(item["quant"], Decimal("350"))
        self.assertEqual({v["quant"] for d in resultado["divergencias"] for v in d["valores"]},
                         {Decimal("350"), Decimal("514.44"), Decimal("514.43")})
        self.assertEqual([p["ambiente"] for p in item["parcelas"] if p["origem"]["documento"] == "043"],
                         ambientes)

    def test_duplicata_preserva_origens_e_blocos_distintos(self):
        base = dict(localizacao="Forro do corredor", coluna="RESIDUAL", valor="12,50")
        a = linha("034", 8, "residual", "Pintura", bloco="A", **base)
        repetida = linha("043", 5, "residual", "PINTURA", bloco="A", **base)
        b = linha("043", 6, "residual", "Pintura", bloco="B", **base)
        incerta = linha("038", 7, "residual", "Pintura", bloco="B", coluna="RESIDUAL", valor="12,50")
        resultado = L.conciliar_linhas([a, repetida, b, incerta])
        item, outro = resultado["servicos"]
        self.assertEqual(len(item["origens"]), 2)
        self.assertEqual(item["quant"], Decimal("12.50"))
        self.assertNotEqual(item["id"], outro["id"])
        self.assertIn(incerta["id"], {p["id"] for p in resultado["pendencias"]})

        # A mesma memória também pode estar reproduzida em outro documento.
        parcelas = [linha(doc, 3, "parcela", "Pintura", localizacao="Forro do corredor", memoria=doc,
                          operacao="produto", operandos=["2,40", "3,50"], desconto="0,25",
                          multiplicador="2", valor="16,30", remanescente=True)
                    for doc in ("034", "043")]
        memoria, = L.conciliar_linhas(parcelas)["servicos"]
        self.assertEqual(memoria["quant"], Decimal("16.30"))
        self.assertEqual(len(memoria["origens"]), 2)
        self.assertEqual(len(memoria["parcelas"]), 2)

    def test_cobertura_em_intervalo_nao_quita_postes_omitidos(self):
        amostra = (FIXTURES / "037_eletrica.txt").read_text()
        pagina, texto = next(L._paginas_texto(amostra))
        pedido = dict(documento="037", pagina=pagina, texto=texto, imagens=[])
        resposta = dict(estado="legivel", linhas_fonte=["8", "12"],
                        linhas=[{"linha": n, "tipo": "excluir", "motivo": "exemplo"} for n in ("8", "12")],
                        cobertura_texto=["2-20"])
        resultado = L.conciliar_linhas(L._linhas_da_pagina(resposta, pedido))
        self.assertIn("037:1:texto:16", {p["id"] for p in resultado["pendencias"] if isinstance(p, dict)})

    def test_imagem_sem_texto_deixa_cobertura_pendente(self):
        pedido = dict(documento="037", pagina=1, texto="", imagens=["037_img_p1.png"])
        resposta = dict(estado="legivel", linhas_fonte=["tabela1:linha1"],
                        linhas=[{"linha": "tabela1:linha1", "tipo": "excluir", "motivo": "cabeçalho"}])
        resultado = L.conciliar_linhas(L._linhas_da_pagina(resposta, pedido))
        self.assertIn("037:1:página", {p["id"] for p in resultado["pendencias"] if isinstance(p, dict)})

    def test_total_residual_nao_autoriza_parcelas_de_projeto(self):
        base = dict(memoria="pintura", localizacao="Parede A")
        parcelas = [linha("043", n, "parcela", "Pintura", valor=v, **base)
                    for n, v in [(1, "60"), (2, "40")]]
        total = linha("043", 3, "total", "Pintura", valor="30", remanescente=True, **base)
        resultado = L.conciliar_linhas([*parcelas, total])
        self.assertEqual(resultado["servicos"][0]["quant"], Decimal("30"))
        self.assertEqual({v["quant"] for v in resultado["divergencias"][0]["valores"]},
                         {Decimal("100"), Decimal("30")})

    def test_duas_medidas_remanescentes_divergentes_ficam_pendentes(self):
        base = dict(memoria="pintura", localizacao="Parede A", remanescente=True)
        resultado = L.conciliar_linhas([
            linha("043", 1, "parcela", "Pintura", valor="100", **base),
            linha("043", 2, "total", "Pintura", valor="30", **base),
        ])
        self.assertEqual(resultado["servicos"], [])
        self.assertEqual(len([p for p in resultado["pendencias"] if isinstance(p, dict)]), 2)

    def test_cobertura_e_retomada_por_pagina(self):
        chamadas = []
        dados = [{"linha": "8", "tipo": "residual", "descricao": "Lâmpada LED", "un": "pç", "bloco": "Implantação",
                  "grupo": "Iluminação", "coluna": "RESIDUAL", "valor": "14"},
                 {"linha": "12", "tipo": "residual", "descricao": "Luminária", "un": "pç", "bloco": "Implantação",
                  "grupo": "Iluminação", "coluna": "RESIDUAL", "valor": "14"}]

        @contextmanager
        def admitir(tarefa, *, interativo, tamanho):
            self.assertEqual(tarefa, "orcamento")
            yield {"ok": True, "conta": "teste", "id_cli": "modelo"}

        def executar(numero, instrucao, finalidade, entradas, saidas, *, insumos_json, **opcoes):
            pedido = insumos_json["pedido.json"]
            pagina = pedido["pagina"]
            self.assertEqual(pedido["documento"], "037")
            self.assertEqual(entradas, [])
            self.assertEqual(finalidade, "orcamento")
            self.assertEqual(opcoes["decisao_piloto"]["conta"], "teste")
            chamadas.append(pagina)
            if pagina == 1:
                self.assertIn("Lâmpada LED", pedido["texto"])
                contexto = [{"linha": str(n), "tipo": "excluir", "motivo": destino}
                            for numeros, destino in ((range(2, 8), "cabeçalhos"),
                                                       (range(9, 12), "células da linha 8"),
                                                       (range(13, 16), "células da linha 12"),
                                                       (range(17, 20), "células da linha 16"))
                            for n in numeros]
                resposta = dict(estado="legivel", linhas_fonte=["8", "12", "16"],
                                linhas=dados + contexto)
            elif chamadas.count(2) == 1:
                raise RuntimeError("queda")
            else:
                self.assertNotIn("Lâmpada LED", pedido["texto"])
                resposta = dict(estado="ilegivel", linhas_fonte=[], linhas=[])
            return {saidas[0]: json.dumps(resposta)}

        with (TemporaryDirectory() as tmp,
              patch.object(L.sei_unidades, "estado", side_effect=lambda caminho: Path(tmp) / caminho),
              patch.object(L.N, "BASE", FIXTURES.parents[2]),
              patch.object(L.AN, "acesso_processo_avulso", return_value=True),
              patch.object(L.AN, "executar_arquivos_avulsos", side_effect=executar),
              patch.object(L.piloto, "no_piloto", return_value=True),
              patch.object(L.piloto, "chamada", side_effect=admitir)):
            rev = Path(tmp) / "R1"
            fontes = [FIXTURES / "037_eletrica.txt"]
            with self.assertRaisesRegex(RuntimeError, "queda"):
                L.transcrever_remanescentes(PROCESSO, fontes, rev)
            self.assertEqual(chamadas, [1, 2])
            from jasei.orcamento_automatico import Reagendar
            with self.assertRaises(Reagendar):
                L.reler_transcricoes_salvas(PROCESSO, fontes, rev)
            self.assertEqual(chamadas, [1, 2])
            self.assertFalse((rev / "levantamento.json").exists())
            manifesto = L.etapas.ler(PROCESSO, "levantamento_edificacao")
            ref, = (v["ref"] for v in manifesto["concluidos"].values())
            self.assertTrue((rev / ref).is_file())
            # A segunda página chega ao disco, mas a confirmação da etapa é interrompida.
            with patch.object(L.etapas, "confirmar", side_effect=RuntimeError("queda antes de confirmar")):
                with self.assertRaisesRegex(RuntimeError, "queda antes de confirmar"):
                    L.transcrever_remanescentes(PROCESSO, fontes, rev)
            self.assertEqual(chamadas, [1, 2, 2])
            self.assertEqual(len(list((rev / "_transcricoes_remanescentes").glob("*.json"))), 2)
            resultado = L.transcrever_remanescentes(PROCESSO, fontes, rev)
            antes = {f: f.stat().st_mtime_ns for f in rev.rglob("*")}
            self.assertEqual(L.reler_transcricoes_salvas(PROCESSO, fontes, rev), resultado)
            self.assertEqual(antes, {f: f.stat().st_mtime_ns for f in rev.rglob("*")})
            self.assertEqual(chamadas[2:], [2])
            self.assertEqual(json.loads((rev / "levantamento.json").read_text())["servicos"][0]["quant"], "14")

        ids = {p["id"] for p in resultado["pendencias"] if isinstance(p, dict)}
        ids.update(i for s in resultado["servicos"] for i in s["linhas"])
        ids.update(e["id"] for e in resultado["excluidas"])
        self.assertEqual(ids, {*(f"037:1:{n}" for n in range(2, 20)), "037:1:texto:20", "037:2:página"})
        self.assertIn("037:1:16", {p["id"] for p in resultado["pendencias"] if isinstance(p, dict)})

    def test_sem_levantamento_legivel(self):
        amostra = FIXTURES / "orcamento_r12_e_orse.txt"
        self.assertIn("CUSTO PARCIAL", amostra.read_text())
        @contextmanager
        def admitir(*args, **kwargs):
            yield {"ok": True, "conta": "teste", "id_cli": "modelo"}

        def executar(*args, insumos_json, **kwargs):
            texto = insumos_json["pedido.json"]["texto"]
            referencias = [n for linha in texto.splitlines()
                           for n, _, conteudo in [linha.partition("\t")] if conteudo.strip()]
            exclusoes = [dict(linha=n, tipo="excluir", motivo="catálogo ou modelo de orçamento")
                         for n in referencias]
            return {"transcricao.json": json.dumps(dict(estado="sem_levantamento",
                                                        linhas_fonte=referencias, linhas=exclusoes))}
        with (TemporaryDirectory() as tmp,
              patch.object(L.sei_unidades, "estado", side_effect=lambda caminho: Path(tmp) / caminho),
              patch.object(L.N, "BASE", FIXTURES.parents[2]),
              patch.object(L.AN, "acesso_processo_avulso", return_value=True),
              patch.object(L.AN, "executar_arquivos_avulsos", side_effect=executar),
              patch.object(L.piloto, "no_piloto", return_value=True),
              patch.object(L.piloto, "chamada", side_effect=admitir)):
            resultado = L.transcrever_remanescentes(PROCESSO, [amostra], Path(tmp) / "R1")
        self.assertEqual(resultado["pendencias"], ["falta o levantamento do que resta executar"])
        self.assertEqual(resultado["servicos"], [])

    def test_originais_entram_no_recorte_por_pagina_ou_aba(self):
        import pymupdf
        from openpyxl import Workbook

        @contextmanager
        def admitir(*args, **kwargs):
            yield {"ok": True, "conta": "teste", "id_cli": "modelo"}

        lidos = []

        def executar(numero, instrucao, finalidade, entradas, saidas, *, insumos_json, **opcoes):
            pedido = insumos_json["pedido.json"]
            lidos.append((pedido["documento"], pedido["pagina"], pedido.get("aba"), pedido["texto"]))
            self.assertEqual(pedido["imagens"], [nome for _, nome in entradas])
            if pedido["documento"] == "034":
                imagem, = entradas
                self.assertTrue(imagem[0].read_bytes().startswith(b"\x89PNG"))
            else:
                self.assertEqual(entradas, [])
            return {saidas[0]: json.dumps(dict(estado="sem_levantamento", linhas_fonte=[], linhas=[]))}

        with (TemporaryDirectory() as tmp,
              patch.object(L.sei_unidades, "estado", side_effect=lambda caminho: Path(tmp) / caminho),
              patch.object(L.N, "BASE", FIXTURES.parents[2]),
              patch.object(L.AN, "acesso_processo_avulso", return_value=True),
              patch.object(L.AN, "executar_arquivos_avulsos", side_effect=executar),
              patch.object(L.piloto, "no_piloto", return_value=True),
              patch.object(L.piloto, "chamada", side_effect=admitir)):
            pasta = Path(tmp)
            arquivo_pdf = pasta / "034_original.pdf"
            arquivo_xlsx = pasta / "038_original.xlsx"
            (pasta / "066_fora_da_selecao.txt").write_text("fora da seleção")
            with pymupdf.open() as pdf:
                for texto in ("Primeira folha", "Segunda folha"):
                    pdf.new_page().insert_text((55, 55), texto)
                pdf.save(arquivo_pdf)
            livro = Workbook()
            livro.active.title = "Elétrica"
            livro.active.append(["Caixa de passagem", "RESIDUAL", 24])
            livro.save(arquivo_xlsx)
            livro.close()
            L.transcrever_remanescentes(PROCESSO, [arquivo_pdf, arquivo_xlsx], pasta / "R1")

        self.assertEqual(lidos, [
            ("034", 1, None, "1\tPrimeira folha"),
            ("034", 2, None, "1\tSegunda folha"),
            ("038", 1, "Elétrica", "1\tCaixa de passagem\tRESIDUAL\t24"),
        ])

class TabelaResidualTest(unittest.TestCase):
    def test_quantidade_e_origem(self):
        texto = "Bloco;Grupo;Descrição;Localização;Unidade;A concluir\nA;Pisos;Cerâmica;Sala;M2;12,50"
        pagina = dict(arquivo="obra.csv", documento="obra", pagina=1, texto=L._numerar(texto.splitlines()))
        resultado = L.conciliar_linhas(L._tabela_residual(pagina))
        self.assertEqual(len(resultado["servicos"]), 1)
        self.assertEqual(resultado["servicos"][0]["quant"], Decimal("12.50"))
        self.assertIn("obra:1:2", resultado["servicos"][0]["linhas"])
        self.assertIsNone(L._tabela_residual(dict(pagina, texto=pagina["texto"].replace("A concluir", "Executado"))))

    def test_csv_sem_transcricao_externa(self):
        with TemporaryDirectory() as tmp, \
             patch.object(L.sei_unidades, "estado", side_effect=lambda nome: Path(tmp) / nome), \
             patch.object(L.AN, "acesso_processo_avulso", return_value=True), \
             patch.object(L.AN, "_validar_origem_recorte"), \
             patch.object(L, "_transcrever_pagina") as transcricao:
            fonte = Path(tmp) / "CMEI_remanescentes.csv"
            fonte.write_text("Bloco;Grupo;Descrição;Localização;Unidade;A concluir\nA;Pisos;Cerâmica;Sala;M2;12,50")
            resultado = L.transcrever_remanescentes(PROCESSO, [fonte], Path(tmp))
            self.assertEqual(resultado["servicos"][0]["quant"], Decimal("12.50"))
            transcricao.assert_not_called()
