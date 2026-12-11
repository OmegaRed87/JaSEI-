import json
import sqlite3
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import openpyxl

import sei_composicao_edificacao as C
from sei_catalogo_edificacao import preparar_catalogo
from sei_levantamento_edificacao import conciliar_linhas
import sei_tabelas as T
import sei_tabelas_unidade as U


MES = "2026-10"
REGIMES = ("onerado", "desonerado")
FIXTURES = Path(__file__).parent / "fixtures" / "levantamento_edificacao"


def chave(codigo, categoria="composicao", mes=MES, fonte="SINAPI"):
    return dict(fonte=fonte, mes=mes, categoria=categoria, codigo=codigo)


class TestComposicaoEdificacao(unittest.TestCase):
    def setUp(self):
        pasta = self.enterContext(TemporaryDirectory())
        self.raiz = Path(pasta)
        self.rev = self.raiz / "R1"
        for nome in ("INDICE", "DL", "BIBLIOTECA", "PASTA_UNIDADE", "ANALITICO"):
            self.enterContext(patch.object(T, nome, self.raiz / nome))
        self.enterContext(patch.object(U, "MOTIVO", {}))
        self.enterContext(patch.object(U, "TRAVA", self.raiz / "pesado.lock"))
        self.enterContext(patch.object(C.N, "BASE", Path(__file__).resolve().parents[1]))
        self.enterContext(patch.object(C.sei_unidades, "estado", side_effect=lambda nome: self.raiz / "estado" / nome))
        self.enterContext(patch.object(C.AN, "acesso_processo_avulso", return_value=True))
        self.ia = self.enterContext(patch.object(C.piloto, "chamada", side_effect=self.admissao))
        self.piloto_ativo = self.enterContext(patch.object(C.piloto, "no_piloto", return_value=True))
        self.executor = self.enterContext(patch.object(
            C.AN, "executar_arquivos_avulsos", return_value={"propostas.json": '{"propostas": []}'}))
        self.analitico = {
            "100": {"d": "Revestimento cerâmico", "u": "m2", "itens": [["I", "10", 1.05], ["C", "200", 2]]},
            "101": {"d": "Revestimento para área molhada", "u": "m²", "itens": [["C", "200", 1.25]]},
            "102": {"d": "Outro revestimento", "u": "m2", "itens": [["I", "11", 3]]},
            "200": {"d": "Assentador com encargos", "u": "h", "itens": [["I", "20", 0.5], ["I", "21", 1]]},
        }
        self.referencias = {
            "10": ("Placa de cerâmica", "m2", 2, 3),
            "11": ("Placa 0,20 × 0,20 m", "pç", 4, 5),
            "20": ("Mão de obra de assentador", "h", 10, 8),
            "21": ("Encargos de assentador", "h", 1, None),
        }
        self.catalogo = self.raiz / "catalogo.sqlite"
        self.servico = self.servico_de("s1", "Revestimento com placa 0,20 × 0,20 m")
        self.preparar()

    @contextmanager
    def admissao(self, tarefa, **opcoes):
        self.assertEqual(tarefa, "orcamento")
        yield {"ok": True, "conta": "simulada", "id_cli": "simulado"}

    def preparar(self, modelos=()):
        T.ANALITICO.mkdir(exist_ok=True)
        (T.ANALITICO / f"SINAPI_{MES}.json").write_text(json.dumps({"_mes": MES, **self.analitico}), encoding="utf-8")
        dados = {"_origem": "fixture"}
        for i, regime in enumerate(REGIMES):
            dados[regime] = {
                "composicao": {cod: [900, base["d"], base["u"]] for cod, base in self.analitico.items()
                               if not cod.startswith("_")},
                "insumo": {cod: [valores[2 + i], *valores[:2]] for cod, valores in self.referencias.items()
                           if valores[2 + i] is not None},
            }
        T._gravar_indice("SINAPI", MES, dados)
        preparar_catalogo(self.catalogo, list(modelos), {"SINAPI": MES})

    def servico_de(self, id_, descricao, un="m²"):
        return dict(id=id_, descricao=descricao, un=un, quant="2", bloco="A", grupo="Acabamentos",
                    origens=[{"documento": "levantamento", "pagina": 1, "linha": id_}])

    def adaptacao(self, *mudancas, base="100"):
        return {"base": chave(base), "mudancas": list(mudancas)}

    def troca(self):
        return dict(operacao="troca_material", componente=chave("10", "insumo"),
                    substituto=chave("11", "insumo"), origem=self.servico["origens"][0],
                    justificativa="Placa especificada no levantamento")

    def propor(self, **propostas):
        self.executor.return_value = {"propostas.json": json.dumps({"propostas": [
            {"servico_id": id_, **proposta} for id_, proposta in propostas.items()
        ]})}

    def validar(self, proposta):
        return C.validar_adaptacao(self.servico, proposta, self.catalogo)

    def resolver(self, *servicos):
        return C.resolver_grupo("202600000000001", list(servicos), self.catalogo, self.rev)

    def test_troca_material_por_dimensoes_preserva_mao_de_obra(self):
        resultado = self.validar(self.adaptacao(self.troca()))
        self.assertTrue(resultado["validada"], resultado.get("motivo"))
        antes, depois = resultado["componentes_antes"], resultado["componentes"]
        self.assertEqual(depois[0]["coeficiente"], Decimal("25"))
        self.assertEqual(depois[1], antes[1])
        self.assertEqual(depois[0]["fonte_coeficiente"], self.servico["origens"][0])
        self.assertEqual(resultado["estado"], "a decidir")
        self.assertEqual(resultado["custos"]["onerado"], Decimal("112"))

        troca = dict(self.troca(), origem={"documento": "sem fonte", "pagina": 1, "linha": "1"})
        self.assertFalse(self.validar(self.adaptacao(troca))["validada"])
        troca = dict(self.troca(), componente=chave("200"))
        self.assertFalse(self.validar(self.adaptacao(troca))["validada"])

    def test_medida_da_parede_nao_define_consumo_de_pastilha(self):
        self.referencias["11"] = ("Pastilha", "pç", 4, 5)
        self.preparar()
        self.servico["descricao"] = "Parede de 2 × 3 m revestida com pastilhas"
        self.assertFalse(self.validar(self.adaptacao(self.troca()))["validada"])

    def test_sinapi_sem_competencia_comprovada(self):
        with patch.object(C.sei_composicoes, "garantir", return_value=(self.analitico, [])):
            self.assertFalse(self.validar(self.adaptacao(self.troca()))["validada"])

    def test_produtividade_de_outra_oficial(self):
        mudanca = dict(operacao="produtividade_oficial", componente=chave("200"),
                       doadora=chave("101"), coeficiente="99", justificativa="Mesmo assentador em área molhada")
        resultado = self.validar(self.adaptacao(mudanca))
        comp = resultado["componentes"][1]
        self.assertEqual(comp["coeficiente"], Decimal("1.25"))
        self.assertEqual(comp["fonte_coeficiente"], ("SINAPI", MES, "101", "200"))
        ausente = self.validar(self.adaptacao(dict(mudanca, doadora=chave("102"))))
        self.assertFalse(ausente["validada"])

    def test_experiencia_tcpo_catalogo_e_outra_tabela_exigem_confirmacao(self):
        for tipo in ("experiencia", "tcpo", "catalogo_fabricante", "outra_tabela"):
            with self.subTest(tipo=tipo):
                mudanca = dict(operacao="referencia_tecnica", componente=chave("200"), coeficiente="1.8",
                               evidencia={"tipo": tipo, "referencia": "Edição de teste, página 2"},
                               justificativa="Condição especial de execução")
                resultado = self.validar(self.adaptacao(mudanca))
                self.assertTrue(resultado["validada"])
                self.assertEqual(resultado["estado"], "a decidir")
                self.assertTrue(resultado["confirmacao_expressa"])
        sem_fonte = self.validar(self.adaptacao(dict(mudanca, evidencia={})))
        self.assertFalse(sem_fonte["validada"])
        self.propor(s1={**self.adaptacao(mudanca), "estado": "confirmada", "custos": {"onerado": "1"}})
        grupo = self.resolver(self.servico)
        self.assertEqual(grupo["itens"][0]["custos"], dict.fromkeys(REGIMES))
        self.assertEqual(grupo["decididos"][0]["estado"], "a decidir")

    def test_validacao_recursiva_por_regime(self):
        resultado = self.validar(self.adaptacao(self.troca()))
        self.assertEqual(resultado["custos"]["onerado"], Decimal("25") * 4 + 2 * (Decimal("0.5") * 10 + 1))
        self.assertIsNone(resultado["custos"]["desonerado"])
        for base, troca, analitico, motivo in (
            (chave("100", mes="2026-09"), self.troca(), {}, "edição"),
            (chave("100"), dict(self.troca(), substituto=chave("999", "insumo")), {}, "código"),
            (chave("100"), self.troca(), {"200": {"u": "kg", "itens": [["I", "20", 1]]}}, "unidade"),
            (chave("100"), self.troca(), {"200": {"u": "h", "itens": [["C", "200", 1]]}}, "ciclo"),
            (chave("100"), self.troca(), {"_mes": "2026-09"}, "edição"),
        ):
            with self.subTest(motivo=motivo):
                dados = {"_mes": MES, **self.analitico, **analitico}
                with patch.object(C.sei_composicoes, "garantir", return_value=(dados, [])):
                    invalida = self.validar({"base": base, "mudancas": [troca]})
                self.assertFalse(invalida["validada"])
                self.assertIn(motivo, invalida["motivo"])
        self.referencias["21"] = ("Encargos de assentador", "h", 1, 3)
        self.preparar()
        custos = self.validar(self.adaptacao(self.troca()))["custos"]
        self.assertEqual(custos, {"onerado": Decimal("112"), "desonerado": Decimal("139")})

    def test_goinfra_e_orse_exigem_analiticos_da_edicao(self):
        for fonte, categoria, codigo in (("GOINFRA_CIVIS", "servico", "020001"), ("ORSE", "composicao", "300")):
            with self.subTest(fonte=fonte):
                dados = {r: {categoria: {codigo: [999, "Revestimento", "m2"]}} for r in REGIMES}
                T._gravar_indice(fonte, MES, dados)
                preparar_catalogo(self.catalogo, [], {"SINAPI": MES, fonte: MES})
                base = chave(codigo, categoria, fonte=fonte)
                categoria_material = "material" if fonte == "GOINFRA_CIVIS" else "insumo"
                troca = dict(self.troca(), componente=chave("0010", categoria_material, fonte=fonte))
                proposta = {"base": base, "mudancas": [troca]}
                sem_analitico = self.validar(proposta)
                self.assertFalse(sem_analitico["validada"])
                self.assertIn("analítico", sem_analitico["motivo"])

                if fonte == "GOINFRA_CIVIS":
                    bloco = {"d": "Revestimento", "u": "m2", "itens": [
                        {"s": "C", "c": "0010", "q": 1, "u": "m2", "d": "Material original"}
                    ]}
                    analitico = {r: {codigo: bloco} for r in REGIMES}
                    arquivo = T.ANALITICO / f"GOINFRA_CIVIL_{MES}.json"
                else:
                    analitico = {codigo: {"d": "Revestimento", "u": "m2", "itens": [["I", "0010", 1]]},
                                 "_itens": {"0010": ["Material original", "m2"]}, "_mes": MES}
                    arquivo = T.ANALITICO / f"ORSE_{MES}.json"
                arquivo.write_text(json.dumps(analitico), encoding="utf-8")
                if fonte == "GOINFRA_CIVIS":
                    self.assertFalse(self.validar(proposta)["validada"])
                    analitico["_meta"] = {r: {"data_base": "10/2026"} for r in REGIMES}
                    arquivo.write_text(json.dumps(analitico), encoding="utf-8")
                resultado = self.validar(proposta)
                self.assertTrue(resultado["validada"], resultado.get("motivo"))
                self.assertEqual(resultado["custos"], {"onerado": Decimal("100"), "desonerado": Decimal("125")})

    def test_preco_horario_goinfra_por_regime(self):
        fonte = "GOINFRA_CIVIS"
        T._gravar_indice(fonte, MES, {r: {"servico": {"020001": [999, "Revestimento", "m2"]}}
                                     for r in REGIMES})
        preparar_catalogo(self.catalogo, [], {"SINAPI": MES, fonte: MES})
        analitico = {"_meta": {r: {"data_base": "10/2026"} for r in REGIMES}}
        for regime, preco in zip(REGIMES, (60, 40)):
            analitico[regime] = {"020001": {"u": "m2", "itens": [
                {"s": "C", "c": "0010", "q": 1, "d": "Material", "u": "m2"},
                {"s": "A", "c": "401", "q": 2, "a": [0.25, 0.75, preco, 20], "d": "Máquina", "u": "h"},
            ]}}
        (T.ANALITICO / f"GOINFRA_CIVIL_{MES}.json").write_text(json.dumps(analitico), encoding="utf-8")
        troca = dict(self.troca(), componente=chave("0010", "material", fonte=fonte))
        r = self.validar({"base": chave("020001", "servico", fonte=fonte), "mudancas": [troca]})
        self.assertEqual(r["custos"], {"onerado": Decimal(160), "desonerado": Decimal(175)})

    def test_arredondamento_por_parcela_da_receita_propria_auxiliar(self):
        ref = {"precos": dict.fromkeys(REGIMES, 1)}
        partes = [{"referencia": ref, "coeficiente": Decimal(".005")}] * 2
        auxiliar = {"referencia": ref, "coeficiente": Decimal(1), "componentes": partes}
        r = C._Resultado()
        r.propria(self.servico, {"id": "modelo"}, [auxiliar])
        self.assertEqual(r.itens[0]["custos"]["onerado"], Decimal(".02"))

    def test_mesma_cotacao_com_motivos_de_regime_distintos(self):
        cotacoes = {}
        for motivo in ("Analítico A ausente", "Analítico B ausente"):
            C._cotacao(cotacoes, self.servico, "servico", self.servico, {"desonerado": motivo})
        self.assertEqual(len(cotacoes), 1)

    def linhas_037(self):
        texto = (FIXTURES / "037_eletrica.txt").read_text(encoding="utf-8").splitlines()
        linhas = [dict(tipo="residual", coluna="RESIDUAL", documento="037", pagina=1, linha=str(i + 1),
                       descricao=texto[i], un=texto[i + deslocamento], valor=texto[i + deslocamento + 2],
                       bloco="A", grupo="Iluminação", localizacao="Pátio")
                  for i, deslocamento in ((7, 1), (11, 1), (15, 2))]
        linhas[-1]["descricao"] += " " + texto[16]
        return conciliar_linhas(linhas)["servicos"]

    def modelo_instalado(self, servicos):
        modelo = self.raiz / "modelo.xlsx"
        with closing(openpyxl.Workbook()) as wb:
            aba = wb.active
            aba.title = "Composições"
            aba.append(["REF", "CJ1", "Poste com luminárias e lâmpadas — fornecimento e instalação", "un", "Consumo"])
            for i, servico in enumerate(servicos, 30):
                self.referencias[str(i)] = (servico["descricao"], servico["un"], 1, 2)
                consumo = int(servico["quant"]) // 7
                aba.append(["I-S", str(i), servico["descricao"], servico["un"], consumo])
            aba.append(["I-S", "20", self.referencias["20"][0], "h", 1])
            aba.append(["Custo total"])
            wb.save(modelo)
        return modelo

    def test_037_sete_postes_quatorze_luminarias_quatorze_lampadas(self):
        servicos = self.linhas_037()
        self.assertEqual(len(servicos), 3)
        resultado = self.resolver(*servicos)
        componentes = [d for d in resultado["decididos"] if d.get("exige_confirmacao")]
        self.assertEqual(len(componentes), 3)
        self.assertIn("instalação", componentes[0]["motivo"])
        self.assertEqual({i["id"] for i in resultado["itens"]}, {s["id"] for s in servicos})
        self.ia.assert_not_called()

        self.preparar([self.modelo_instalado(servicos)])
        item, = self.resolver(*servicos)["itens"]
        self.assertEqual((item["quant"], item["instalacoes"]), (7, 7))
        self.assertEqual(len(item["origens"]), 3)
        alterados = [dict(s, localizacao="") for s in servicos]
        self.assertEqual(len(self.resolver(*alterados)["itens"]), 1)
        alterados[0]["quant"] = "13"
        resultado = self.resolver(*alterados)
        self.assertEqual(sum(bool(d.get("exige_confirmacao")) for d in resultado["decididos"]), 3)
        self.ia.assert_not_called()

    def test_instalacao_de_luminarias_bloqueia_conjunto_no_mesmo_local(self):
        servicos = self.linhas_037()
        self.preparar([self.modelo_instalado(servicos)])
        sobreposta = dict(servicos[1], id="instalacao", descricao="Instalação de luminárias")
        resultado = self.resolver(*servicos, sobreposta)
        self.assertFalse(any(i.get("memoria_conjunto") for i in resultado["itens"]))
        self.assertEqual({i["id"] for i in resultado["itens"]}, {s["id"] for s in [*servicos, sobreposta]})
        self.assertEqual({d["servico_id"] for d in resultado["decididos"]},
                         {s["id"] for s in [*servicos, sobreposta]})

    def escolha(self, base=None):
        return {"base": base or chave("100"), "mudancas": [],
                "escolha": {"confianca": "média", "justificativa": "O levantamento pede revestimento em m²."}}

    def test_escolha_sem_mudancas_usa_preco_oficial_e_pede_conferencia(self):
        self.propor(s1=self.escolha())
        resultado = self.resolver(self.servico)
        item, = resultado["itens"]
        decisao, = resultado["decididos"]
        self.assertEqual((item["estado"], item["referencia"]["codigo"]), ("sugerido", "100"))
        self.assertEqual(item["custos"], dict.fromkeys(REGIMES, 900))
        self.assertEqual(item["decisao_id"], decisao["id"])
        self.assertIn("confiança média", decisao["motivo"])
        self.assertTrue(decisao["exige_confirmacao"])
        self.assertFalse(resultado["composicoes"])
        self.assertFalse(resultado["cotacoes"])
        pedido = self.executor.call_args.kwargs["insumos_json"]["pedido.json"]
        self.assertEqual(pedido["prioridade_fontes"], ["SINAPI"])

    def test_escolha_recusa_codigo_fora_do_recorte_ou_unidade_incompativel(self):
        self.analitico["099"] = {"d": "Drenagem superficial", "u": "m2", "itens": []}
        self.preparar()
        for codigo, motivo in (("200", "unidade produzida"), ("099", "fora do recorte")):
            with self.subTest(codigo=codigo):
                s = dict(self.servico, id=codigo)
                self.propor(**{codigo: self.escolha(chave(codigo))})
                resultado = self.resolver(s)
                self.assertEqual(resultado["itens"][0]["estado"], "a decidir")
                self.assertIn(motivo, resultado["decididos"][0]["motivo"])
                self.assertEqual(resultado["itens"][0]["custos"], dict.fromkeys(REGIMES))

    def test_escolha_respeita_regra_normativa_de_fonte(self):
        T._gravar_indice("ORSE", MES, {
            r: {"composicao": {"300": [22, "Revestimento em placas", "m²"]}} for r in REGIMES})
        preparar_catalogo(self.catalogo, [], {"SINAPI": MES, "ORSE": MES})
        self.propor(s1=self.escolha(chave("300", fonte="ORSE")))
        for origem in ("uniao", "sem_uniao"):
            with self.subTest(origem=origem):
                resultado = C.resolver_grupo("202600000000001", [self.servico], self.catalogo, self.rev,
                                            origem_recurso={"tipo": origem})
                item, = resultado["itens"]
                if origem == "uniao":
                    self.assertEqual(resultado["decididos"][0]["motivo"], C.AVISO_UNIAO)
                    self.assertEqual(item["custos"], dict.fromkeys(REGIMES))
                else:
                    self.assertEqual(item["estado"], "sugerido")
                    self.assertEqual(item["custos"], dict.fromkeys(REGIMES, 22))
                    norma = next(d for d in resultado["decididos"] if d["id"] == item["decisao_fonte"])
                    self.assertEqual(norma["tipo_normativo"], "adequacao_fonte")

    def test_retirada_de_escolha_orse_encerra_adequacao_da_fonte(self):
        import sei_planilha_edificacao as P

        T._gravar_indice("ORSE", MES, {
            r: {"composicao": {"300": [22, "Revestimento em placas", "m²"]}} for r in REGIMES})
        edicoes = {"SINAPI": MES, "ORSE": MES}
        origem = {"tipo": "sem_uniao"}
        preparar_catalogo(self.catalogo, [], edicoes)
        self.propor(s1=self.escolha(chave("300", fonte="ORSE")))
        grupo = C.resolver_grupo("202600000000001", [self.servico], self.catalogo, self.rev, origem_recurso=origem)
        item, = grupo["itens"]
        retirada = {"id": item["decisao_id"], "decisao": "retirar", "justificativa": "Serviço fora do escopo"}
        itens, _, decisoes, _, _ = P._preparar({}, [grupo], {"origem_recurso": origem, "decisoes": [retirada]}, edicoes)

        self.assertFalse(itens)
        self.assertEqual(decisoes[retirada["id"]]["decisao"], "retirar")
        adequacao = decisoes[item["decisao_fonte"]]
        self.assertEqual(adequacao["decisao"], "inaplicável")
        self.assertEqual(adequacao["retirada_id"], retirada["id"])
        self.assertIn(retirada["id"], adequacao["justificativa"])
        self.assertFalse(any(P._pendencia_preco_ou_escopo(d, set())
                             for d in decisoes.values() if d.get("servico_id") == item["id"]))

    def test_proposta_sinapi_invalida_preserva_divergencia_normativa_da_equivalencia_local(self):
        import sei_planilha_edificacao as P

        s = self.servico_de("s1", "Assentador com encargos e equipe")
        T._gravar_indice("ORSE", MES, {
            r: {"composicao": {"300": [22, s["descricao"], s["un"]]}} for r in REGIMES})
        preparar_catalogo(self.catalogo, [], {"SINAPI": MES, "ORSE": MES})
        self.propor(s1=self.escolha(chave("200")))
        origem = {"tipo": "uniao"}
        with patch.object(C, "gerar_candidatos", wraps=C.gerar_candidatos) as candidatos:
            resultado = C.resolver_grupo("202600000000001", [s], self.catalogo, self.rev,
                                        origem_recurso=origem)
        candidatos.assert_called_once()
        self.assertEqual(candidatos.call_args.kwargs["fontes"], {"SINAPI"})
        self.executor.assert_called_once()
        item, = resultado["itens"]
        decisao, = resultado["decididos"]
        self.assertEqual(item["custos"], dict.fromkeys(REGIMES))
        self.assertTrue(item["bloqueio_normativo"])
        self.assertEqual(item["referencias_rejeitadas"][0]["codigo"], "300")
        self.assertEqual(decisao["tipo_normativo"], "fonte_fora_da_ordem")
        self.assertIn(C.AVISO_UNIAO, decisao["motivo"])
        self.assertIn("unidade produzida", decisao["motivo"])
        _, _, registros, _, _ = P._preparar({}, [resultado], {"origem_recurso": origem}, {"SINAPI": MES})
        self.assertEqual(registros[decisao["id"]]["tipo_normativo"], "fonte_fora_da_ordem")

    def test_equivalencia_exata_dispensa_fts(self):
        s = self.servico_de("s1", self.analitico["100"]["d"])
        with patch.object(C, "gerar_candidatos") as candidatos:
            for origem in (None, {"tipo": "uniao"}, {"tipo": "sem_uniao"}):
                resultado = C.resolver_grupo("202600000000001", [s], self.catalogo, self.rev,
                                            origem_recurso=origem)
                self.assertEqual(resultado["itens"][0]["estado"], "oficial")
        candidatos.assert_not_called()
        self.executor.assert_not_called()

    def test_descricao_truncada_chega_ao_pedido_e_a_decisao_de_escolha(self):
        descricao = "Revestimento cerâmico " + "x" * (160 - len("Revestimento cerâmico "))
        self.analitico["100"]["d"] = descricao
        self.preparar()
        self.propor(s1=self.escolha())
        resultado = self.resolver(self.servico)
        decisao, = resultado["decididos"]
        self.assertTrue(decisao["referencia"]["descricao_truncada"])
        pedido = self.executor.call_args.kwargs["insumos_json"]["pedido.json"]
        self.assertTrue(next(r for r in pedido["pendentes"][0]["candidatos"] if r["codigo"] == "100")["descricao_truncada"])

    def test_sem_base_ou_sem_preco_abre_cotacao(self):
        s2 = dict(self.servico, id="s2")
        sem_base = self.servico_de("s3", "Serviço especificado sem equivalente")
        self.propor(s1=self.adaptacao(self.troca()), s2=self.adaptacao(self.troca()))
        resultado = self.resolver(self.servico, s2, sem_base)
        self.assertEqual(len(resultado["cotacoes"]), 2)
        cotacoes = {c["tipo"]: c for c in resultado["cotacoes"]}
        self.assertEqual(set(cotacoes), {"insumo", "servico"})
        for cotacao in cotacoes.values():
            self.assertIsNone(cotacao["preco"])
            self.assertTrue(cotacao["especificacao"])
        composicoes = resultado["composicoes"]
        self.assertEqual(len(composicoes), 2)
        self.assertEqual([c["cotacoes"] for c in composicoes], [[cotacoes["insumo"]["id"]]] * 2)
        self.assertEqual(cotacoes["insumo"]["regimes"], ["desonerado"])
        self.assertEqual(set(cotacoes["insumo"]["servicos"]), {"s1", "s2"})
        self.assertEqual(self.resolver(self.servico, s2, sem_base), resultado)
        self.ia.assert_called_once()
        self.executor.assert_called_once()
        self.assertEqual(self.executor.call_args.args[3], [])

    def test_cota_substituto_especificado_sem_codigo_de_tabela(self):
        substituto = {"fonte": "cotacao", "descricao": "placa 0,20 × 0,20 m", "un": "un"}
        troca = dict(self.troca(), substituto=substituto)
        self.propor(s1=self.adaptacao(troca))
        resultado = self.resolver(self.servico)
        cotacao, = [c for c in resultado["cotacoes"] if c["especificacao"] == substituto["descricao"]]
        self.assertEqual(cotacao["regimes"], list(REGIMES))
        self.assertEqual(resultado["itens"][0]["custos"], dict.fromkeys(REGIMES))
        troca["substituto"] = dict(substituto, descricao="Placa sem evidência")
        self.assertFalse(self.validar(self.adaptacao(troca))["validada"])

    def test_banco_so_incorpora_confirmada_uma_vez(self):
        self.propor(s1=self.adaptacao(self.troca()))
        resultado = self.resolver(self.servico)
        composicao, = resultado["composicoes"]
        decisao, = resultado["decididos"]
        contagens = []
        registros = []
        banco_duravel = self.raiz / "estado" / "orcamento" / "composicoes_edificacao.sqlite"
        for i, estado in enumerate(("a decidir", "confirmada", "confirmada")):
            C.incorporar_confirmada(self.catalogo, composicao, dict(decisao, estado=estado))
            if banco_duravel.is_file():
                with closing(sqlite3.connect(banco_duravel)) as banco:
                    registros.append(banco.execute("SELECT count(*) FROM receitas").fetchone()[0])
            else:
                registros.append(0)
            # Outra obra pode preparar um novo índice de fontes oficiais.
            self.catalogo = self.raiz / f"catalogo-{i}.sqlite"
            self.preparar()
            itens = self.resolver(self.servico)["itens"]
            contagens.append(sum(item["estado"] == "confirmada" for item in itens))
        self.assertEqual(contagens, [0, 1, 1])
        self.assertEqual(registros, [0, 1, 1])
        nova_obra = self.resolver(dict(self.servico, id="outro-servico"))
        self.assertEqual(nova_obra["itens"][0]["estado"], "confirmada")
        self.assertEqual(nova_obra["composicoes"][0]["decisao_origem"]["id"], decisao["id"])

    def test_duas_decisoes_da_mesma_receita_permitem_reuso(self):
        s2 = dict(self.servico, id="s2", origens=[{"documento": "outro", "pagina": 1, "linha": 2}])
        self.propor(s1=self.adaptacao(self.troca()),
                    s2=self.adaptacao(dict(self.troca(), origem=s2["origens"][0])))
        resultado = self.resolver(self.servico, s2)
        for comp, decisao in zip(resultado["composicoes"], resultado["decididos"]):
            C.incorporar_confirmada(self.catalogo, comp, dict(decisao, estado="confirmada"))
        with closing(sqlite3.connect(C._banco_confirmadas())) as banco:
            self.assertEqual(banco.execute("SELECT count(*) FROM receitas").fetchone()[0], 1)
        reuso, = self.resolver(dict(self.servico, id="s3"))["composicoes"]
        self.assertEqual(reuso["estado"], "confirmada")
        self.assertEqual({d["id"] for d in reuso["decisoes_origem"]},
                         {d["id"] for d in resultado["decididos"]})

    def test_fonte_local_so_entra_com_recurso_municipal_e_justificativa(self):
        s = self.servico
        T._gravar_indice("GOINFRA_CIVIS", MES, {
            **{r: {"servico": {"020001": [20, s["descricao"], s["un"]]}} for r in REGIMES},
            "_bdi": dict.fromkeys(REGIMES, 0)})
        T._gravar_indice("ORSE", MES, {
            r: {"composicao": {"300": [22, s["descricao"], s["un"]]}} for r in REGIMES})
        preparar_catalogo(self.catalogo, [], {"SINAPI": MES, "GOINFRA_CIVIS": MES, "ORSE": MES})
        from sei_normas_edificacao import divergencia_normativa, AVISO_UNIAO
        for origem in ("uniao", "misto", "nao_identificado"):
            resultado = C.resolver_grupo("202600000000001", [s], self.catalogo, self.rev,
                                        origem_recurso={"tipo": origem})
            self.assertEqual(resultado["decididos"][0]["motivo"], AVISO_UNIAO)
            pesquisa, = resultado["cotacoes"]
            self.assertEqual(pesquisa["situacao"], "pesquisa pendente")
            self.assertIsNone(pesquisa["preco"])
            self.assertIn(pesquisa["id"], resultado["itens"][0]["cotacoes"])
            self.assertEqual(resultado["itens"][0]["custos"], dict.fromkeys(REGIMES))
            self.assertTrue(divergencia_normativa({"fonte": "ORSE"}, {"tipo": origem}))
        municipal = C.resolver_grupo("202600000000001", [s], self.catalogo, self.rev,
                                     origem_recurso={"tipo": "sem_uniao"})
        self.assertEqual(municipal["itens"][0]["referencia"]["fonte"], "GOINFRA_CIVIS")
        self.assertEqual(municipal["itens"][0]["custos"], dict.fromkeys(REGIMES, 20))
        self.assertFalse(municipal["decididos"])
        self.assertFalse(divergencia_normativa({"fonte": "ORSE"}, {"tipo": "sem_uniao"}))

    def test_cotacao_normativa_exige_rastreio_das_fontes_prioritarias(self):
        resultado = C.resolver_grupo("202600000000001", [self.servico], self.catalogo, self.rev,
                                    origem_recurso={"tipo": "misto"})
        cotacao, = resultado["cotacoes"]
        self.assertIn("SINAPI", cotacao["consultas_locais"][0])
        self.assertIsNone(cotacao["pesquisa"]["II"])
        self.assertEqual(cotacao["situacao"], "pesquisa pendente")
        self.assertIsNone(cotacao["preco"])

    def test_codigo_local_exato_nao_impede_adaptacao_sinapi_com_uniao(self):
        s = self.servico
        T._gravar_indice("ORSE", MES, {
            r: {"composicao": {"300": [22, s["descricao"], s["un"]]}} for r in REGIMES})
        preparar_catalogo(self.catalogo, [], {"SINAPI": MES, "ORSE": MES})
        self.propor(s1=self.adaptacao(self.troca()))
        resultado = C.resolver_grupo("202600000000001", [s], self.catalogo, self.rev,
                                    origem_recurso={"tipo": "uniao"})
        composta, = resultado["composicoes"]
        self.assertEqual(composta["base"]["fonte"], "SINAPI")
        self.assertFalse(resultado["itens"][0].get("bloqueio_normativo"))

    def test_oficial_direto_vence_composicao_confirmada(self):
        self.propor(s1=self.adaptacao(self.troca()))
        resultado = self.resolver(self.servico)
        C.incorporar_confirmada(self.catalogo, resultado["composicoes"][0],
                               dict(resultado["decididos"][0], estado="confirmada"))
        self.analitico["103"] = {"d": self.servico["descricao"], "u": "m2", "itens": [["I", "11", 25]]}
        self.preparar()
        item, = self.resolver(self.servico)["itens"]
        self.assertEqual(item["referencia"]["codigo"], "103")
        self.ia.assert_called_once()

    def test_piloto_desligado_registra_espera_antes_de_chamada(self):
        self.piloto_ativo.return_value = False
        with self.assertRaises(C.AN.EsperaIA):
            self.resolver(self.servico)
        self.ia.assert_not_called()
