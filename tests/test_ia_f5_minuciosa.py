"""Retomada da minuciosa com o contrato de etapas e os executores simulados."""
import json
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import analise as AN, nucleo as N, rotinas as RT
from jasei import ia
from jasei.ia import piloto
from dados_analise import cartao

NUMERO = "26.18.000000001-1"
COMANDO = "analisar-minucioso.md"
CLAUDE = ("conta2", "claude")
GEMINI = ("agy", "gemini")
CODEX = ("codex", "codex")


class EtapasFalsas:
    """Implementa somente a API pública da fase 5."""

    def __init__(self):
        self.manifestos = {}
        self.tentativas = []

    def ler(self, processo, tarefa):
        return deepcopy(self.manifestos.get((processo, tarefa)))

    def abrir(self, processo, tarefa, *, assinatura, pendentes):
        antes = self.ler(processo, tarefa) or {}
        anterior = antes.get("assinatura_insumos", {})
        if anterior != assinatura or not antes:
            confirmados = {k: v for k, v in antes.get("concluidos", {}).items() if k in pendentes}
            self.manifestos[processo, tarefa] = {
                "assinatura_insumos": deepcopy(assinatura), "concluidos": confirmados,
                "pendentes": [k for k in pendentes if k not in confirmados], "sem_avanco": 0,
            }
        return self.ler(processo, tarefa)

    def faltam(self, processo, tarefa):
        return self.ler(processo, tarefa)["pendentes"]

    def confirmar(self, processo, tarefa, chave, *, ref, conta=None, modelo=None):
        manifesto = self.manifestos[processo, tarefa]
        if chave in manifesto["pendentes"]:
            manifesto["pendentes"].remove(chave)
        manifesto["concluidos"][chave] = dict(ref=ref, conta=conta, modelo=modelo)

    def registrar_tentativa(self, processo, tarefa, *, avancou, espera_ate=None, motivo="", previsao_virada=None,
                            diagnostico=None):
        manifesto = self.manifestos[processo, tarefa]
        self.tentativas.append((avancou, espera_ate))
        if avancou is not None:
            manifesto["sem_avanco"] = 0 if avancou else manifesto["sem_avanco"] + 1
        manifesto.update(espera_ate=espera_ate.isoformat() if isinstance(espera_ate, datetime) else espera_ate,
                         motivo=motivo, previsao_virada=previsao_virada, diagnostico_espera=diagnostico)

    def concluido(self, processo, tarefa):
        return not self.faltam(processo, tarefa)

    def encerrar(self, processo, tarefa):
        self.manifestos.pop((processo, tarefa))


@contextmanager
def etapas_simuladas():
    etapas = EtapasFalsas()
    with (patch.dict(sys.modules, {"jasei.ia.etapas": etapas}),
          patch.object(ia, "etapas", etapas, create=True), patch.object(AN, "etapas", etapas)):
        yield etapas


class MinuciosaF5(unittest.TestCase):
    def mock(self, alvo, nome, **opcoes):
        return self.enterContext(patch.object(alvo, nome, **opcoes))

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.tmp / "base"
        self.pasta = self.base / NUMERO
        (self.pasta / "documentos").mkdir(parents=True)
        self.mock(N, "BASE", new=self.base)
        self.mock(RT.sei_unidades, "BASE", new=self.base)
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN, "preparar_contexto_relacionados")
        self.mock(AN, "instrucao_de", return_value="Faça a análise MINUCIOSA")
        self.mock(AN, "carimbar_arquivo")
        self.mock(N, "evento")
        self.mock(N, "tarefa", new=N.Tarefa())
        self.parado = self.mock(N, "tarefa_interrompida", return_value=False)
        self.ligado = self.mock(piloto, "no_piloto", return_value=True)
        self.etapas = self.enterContext(etapas_simuladas())
        self.ofertas = []
        self.reservada = False
        self.opcoes = []
        self.proximas = []
        self.mock(piloto, "chamada", new=self.chamada)
        self.consultar = self.mock(piloto, "consultar", return_value={"ok": True})
        self.mock(AN, "rodar_claude", side_effect=self.claude)
        self.mock(AN.AG, "rodar", side_effect=self.ag)
        self.vigente = {"pedido": "Resultado anterior", "profundidade": "completa"}
        N._gravar_json_atomico(self.pasta / "analise.json", self.vigente)
        doc = {"nome": "Desenho (1234567)", "ordem": 1, "desenho": True, "formato": "pdf",
               "imagens": ["001_img_p1.png", "001_img_p2.png"], "arquivo": "001.txt", "id": "1"}
        self.documentos = [doc]
        self.gravar_coleta()
        for arquivo in doc["imagens"]:
            (self.pasta / "documentos" / arquivo).write_bytes(b"imagem")
        (self.pasta / "documentos" / "001.txt").write_text("[Desenho/prancha: 2 de 2 folhas]")
        self.chaves = ["doc/1", "doc/1/pág. 1", "doc/1/pág. 2"]

    def gravar_coleta(self):
        N._gravar_json_atomico(self.pasta / "dados.json", {"documentos": self.documentos})

    @contextmanager
    def chamada(self, tarefa, **opcoes):
        self.assertEqual(tarefa, "minuciosa")
        self.assertFalse(self.reservada)
        self.opcoes.append(opcoes)
        oferta = self.ofertas.pop(0)
        if isinstance(oferta, dict):
            yield oferta
            return
        conta, fabricante = oferta
        d = dict(ok=True, conta=conta, fabricante=fabricante, id_cli=f"modelo-{fabricante}")
        self.reservada = True
        try:
            yield d
        finally:
            self.reservada = False

    @staticmethod
    def ler(arq):
        return json.loads(arq.read_text(encoding="utf-8"))

    def executar(self, area, insumos, d, prompt):
        self.assertTrue(self.reservada)
        self.assertEqual(self.ler(self.pasta / "analise.json"), self.vigente)
        pendentes = self.ler(insumos / "itens_pendentes.json")
        anteriores = self.ler(insumos / "itens_confirmados.json")
        diario = (insumos / "pranchas_conferidas.md").read_text(encoding="utf-8")
        self.assertIn("itens_pendentes.json", prompt)
        self.assertIn("grave imediatamente", prompt)
        d["resultado"] = "erro"
        return self.proximas.pop(0)(area, pendentes, anteriores, diario, d)

    def claude(self, prompt, *args, **kwargs):
        pedido = AN.CLAUDE_PEDIDO.valor
        pedido["ao_iniciar"]()
        return self.executar(pedido["area"], pedido["area"], pedido["piloto"], prompt)

    def ag(self, numero, area, tarefa, *, decisao_piloto, avulsa, ao_iniciar, **kwargs):
        self.assertEqual(tarefa, "minuciosa")
        entradas = dict((nome, local) for local, nome in avulsa[1])
        insumos = entradas["itens_pendentes.json"].parent
        self.assertFalse((area / "itens_pendentes.json").exists())
        ao_iniciar()
        codigo, saida = self.executar(area, insumos, decisao_piloto, avulsa[0])
        return codigo, saida, area

    def item(self, area, pendentes, chave):
        dados = pendentes[chave]
        registro = {"chave": chave, "evidencia": f"Fonte {dados.get('fonte', '001.txt')}", "achado": f"Achado {chave}"}
        if "folha" in dados:
            registro["prancha"] = {"documento": dados["documento"], "folha": dados["folha"], "titulo": "Perfil",
                                  "conferido": "Cotas conferidas", "resultado": "confere"}
        else:
            registro["evidencia"] = {"fonte": f"processo/documentos/{dados['fonte']}", "localizacao": "página 1"}
        N._gravar_json_atomico(area / dados["saida"], registro)

    def analisar(self, **opcoes):
        return AN.analisar_processo_agora(NUMERO, comando=COMANDO, **opcoes)

    def publicar(self, area):
        N._gravar_json_atomico(area / "analise.json", cartao(pedido="Resultado novo", profundidade="minuciosa"))

    def test_troca_nas_duas_ordens_preserva_folhas_e_reduz_porte(self):
        for ordem in ((CLAUDE, GEMINI, CODEX), (CODEX, GEMINI, CLAUDE)):
            with self.subTest(ordem=ordem):
                def rodada1(area, pendentes, anteriores, diario, d):
                    self.assertEqual(set(pendentes), set(self.chaves))
                    self.item(area, pendentes, self.chaves[1])
                    d["resultado"] = "limite"
                    return 1, "limite"

                def rodada2(area, pendentes, anteriores, diario, d):
                    self.assertNotIn(self.chaves[1], pendentes)
                    self.assertIn(self.chaves[1], anteriores)
                    self.assertIn("001_img_p1.png", diario)
                    self.item(area, pendentes, self.chaves[2])
                    self.publicar(area)
                    return 0, ""

                def rodada3(area, pendentes, anteriores, diario, d):
                    self.assertEqual(list(pendentes), [self.chaves[0]])
                    self.assertEqual(set(anteriores), set(self.chaves[1:]))
                    insumos = area if d["fabricante"] == "claude" else area.parent / "insumos"
                    self.assertTrue((insumos / "minuciosa_parcial.json").is_file())
                    self.item(area, pendentes, self.chaves[0])
                    self.publicar(area)
                    return 0, ""

                self.ofertas = list(ordem)
                self.proximas = [rodada1, rodada2, rodada3]
                self.opcoes.clear()
                pedido = {"restricoes": {"modelos": ["modelo-de-teste"], "esforco": "high"}}
                self.assertEqual(self.analisar(manual=True, pedido_ia=pedido), (True, ""))
                self.assertEqual([o["restricoes"] for o in self.opcoes], [pedido["restricoes"]] * 3)
                self.assertTrue(all(o["interativo"] for o in self.opcoes))
                self.assertEqual([o["tamanho"]["arquivos"] for o in self.opcoes], [3, 2, 1])
                publicado = self.ler(self.pasta / "analise.json")
                self.assertEqual(len(publicado["pranchas"]), 2)
                self.assertEqual(set(publicado["achados_por_item"]), set(self.chaves))
                self.assertIsNone(self.etapas.ler(NUMERO, "minuciosa"))
                N._gravar_json_atomico(self.pasta / "analise.json", self.vigente)

    def test_lotes_de_25_retomam_100_itens_e_so_publicam_ao_conferir_as_pranchas(self):
        for i in range(2, 99):
            arquivo = f"{i:03d}.txt"
            self.documentos.append({"nome": f"Documento {i}", "arquivo": arquivo, "id": str(i)})
            (self.pasta / "documentos" / arquivo).write_bytes(b"x" * i)
        self.gravar_coleta()
        visitados = []

        def rodada(area, pendentes, anteriores, diario, d):
            self.assertEqual(len(pendentes), 25)
            self.assertEqual(list(anteriores), visitados)
            for chave in pendentes:
                self.assertNotIn(chave, visitados)
                self.item(area, pendentes, chave)
                visitados.append(chave)
            self.publicar(area)
            return 0, ""

        self.ofertas = [GEMINI, {"ok": False, "motivo": "cota", "espera_ate": None}]
        self.proximas = [rodada] * 4
        ok, espera = self.analisar()
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertEqual(len(visitados), 25)
        primeiro = {"arquivos": 25, "bytes": (self.pasta / "documentos" / "001.txt").stat().st_size + sum(range(2, 26))}
        self.assertEqual(self.consultar.call_args.kwargs["tamanho"], primeiro)
        self.assertEqual(self.opcoes[0]["tamanho"], primeiro)
        segundo = {"arquivos": 25, "bytes": sum(range(26, 51))}
        self.assertEqual(self.opcoes[1]["tamanho"], segundo)
        self.assertEqual(len(self.etapas.ler(NUMERO, "minuciosa")["pendentes"]), 75)
        self.assertEqual(self.ler(self.pasta / "analise.json"), self.vigente)

        self.mock(AN, "datetime", wraps=datetime).now.return_value = espera.proxima_tentativa + timedelta(seconds=1)
        self.ofertas = [GEMINI] * 3
        self.assertEqual(self.analisar(), (True, ""))
        self.assertEqual(self.consultar.call_args.kwargs["tamanho"], segundo)
        self.assertEqual(len(visitados), 100)
        cobertura = self.ler(self.pasta / "analise.json")["cobertura"]
        self.assertEqual(cobertura["documentos_lidos"], 98)
        self.assertEqual(cobertura["pranchas_total"], 2)
        self.assertEqual(cobertura["pranchas_conferidas"], 2)

    def test_queda_antes_e_depois_de_gravar_diario_truncado(self):
        for gravado in (False, True):
            with self.subTest(gravado=gravado):
                trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
                registro = trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
                trabalho.iniciar(registro)
                (trabalho.area / "pranchas_conferidas.md").write_bytes(b"- parcial \xe3")
                pendentes = self.ler(trabalho.area / "itens_pendentes.json")
                if gravado:
                    self.item(trabalho.area, pendentes, self.chaves[1])
                else:
                    (trabalho.area / pendentes[self.chaves[1]]["saida"]).write_text('{"chave":')
                self.ofertas = [dict(ok=False, motivo="cota", espera_ate=datetime(2026, 12, 9, 14))]
                ok, espera = self.analisar()
                self.assertFalse(ok)
                self.assertIsInstance(espera, AN.EsperaIA)
                self.assertEqual(self.etapas.tentativas[-2:], [(gravado, None), (None, espera.proxima_tentativa)])
                self.assertEqual(self.chaves[1] not in trabalho.faltam(), gravado)
                self.assertEqual(self.ler(self.pasta / "analise.json"), self.vigente)
                trabalho.encerrar()

    def test_recusa_da_consulta_adia_recuperacao_de_rodada_sem_sintese(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        trabalho.iniciar(trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus")))
        inventariar = self.mock(RT, "inventario_minuciosa", side_effect=AssertionError("Inventário sem oferta"))
        self.consultar.return_value = {"ok": False, "motivo": "cota", "espera_ate": None}

        ok, espera = self.analisar()
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertTrue(trabalho.rodada.is_dir())
        self.assertEqual(trabalho.faltam(), self.chaves)
        inventariar.assert_not_called()
        AN.instrucao_de.assert_not_called()

    def test_consulta_inclui_folhas_ja_coletadas_no_primeiro_lote(self):
        self.consultar.return_value = {"ok": False, "motivo": "cota", "espera_ate": None}
        ok, espera = self.analisar()
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertEqual(self.consultar.call_args.kwargs["tamanho"],
                         {"arquivos": 3, "bytes": len("[Desenho/prancha: 2 de 2 folhas]") + 2 * len(b"imagem")})
        self.assertFalse(self.opcoes)
        AN.instrucao_de.assert_not_called()

    def test_cota_no_meio_nao_conta_como_falta_de_avanco(self):
        for motivo, total in (("erro", 1), ("limite", 1), ("erro", 2)):
            trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
            trabalho.iniciar(trabalho.preparar_rodada(dict(conta="codex7", id_cli="gpt")))
            self.assertFalse(trabalho.recolher(motivo=motivo))
            self.assertEqual(trabalho.manifesto()["sem_avanco"], total)

    def test_documento_novo_poe_so_ele_na_fila(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        registro = trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
        trabalho.iniciar(registro)
        pendentes = self.ler(trabalho.area / "itens_pendentes.json")
        for chave in self.chaves:
            self.item(trabalho.area, pendentes, chave)
        trabalho.recolher(executou=True)
        self.documentos.append({"nome": "Memorial (2345678)", "id": "2"})
        self.gravar_coleta()
        novo = RT.EtapasMinuciosa(NUMERO, self.pasta)
        self.assertEqual(novo.faltam(), ["doc/2"])
        self.assertEqual(set(novo.confirmados()), set(self.chaves))

    def test_duas_rodadas_executadas_sem_avanco_com_espera_no_meio(self):
        def vazia(area, pendentes, anteriores, diario, d):
            return 1, "falha após iniciar"

        liberado = datetime(2000, 1, 1)
        self.ofertas = [GEMINI, dict(ok=False, motivo="cota", espera_ate=liberado)]
        self.proximas = [vazia]
        espera = self.analisar()[1]
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertEqual(self.etapas.ler(NUMERO, "minuciosa")["sem_avanco"], 1)
        self.mock(AN, "datetime", wraps=datetime).now.return_value = espera.proxima_tentativa + timedelta(seconds=1)
        self.ofertas = [CODEX]
        self.proximas = [vazia]
        self.assertEqual(self.analisar(), (False, "parcial"))
        self.assertEqual(self.analisar(), (False, "parcial"))
        self.assertEqual(self.etapas.tentativas[-3:], [(False, None), (None, espera.proxima_tentativa), (False, None)])
        self.assertEqual(self.ler(self.pasta / "analise.json"), self.vigente)

    def test_fundo_retoma_pedido_com_restricao_e_prioridade(self):
        espera = dict(ok=False, motivo="cota", espera_ate=datetime(2000, 1, 1))
        self.ofertas = [espera, espera]
        pedido = {"restricoes": {"modelos": ["opus"]}}
        primeira = self.analisar(manual=True, pedido_ia=pedido)[1]
        self.assertIsInstance(primeira, AN.EsperaIA)
        self.mock(AN, "datetime", wraps=datetime).now.return_value = primeira.proxima_tentativa + timedelta(seconds=1)
        self.assertIsInstance(self.analisar()[1], AN.EsperaIA)
        self.assertEqual([opcoes["restricoes"] for opcoes in self.opcoes], [pedido["restricoes"]] * 2)
        self.assertTrue(all(opcoes["interativo"] for opcoes in self.opcoes))

    def test_queima_respeita_conta_modelo_e_esforco_do_pedido_salvo(self):
        pedido = {"contas": ["conta2", "conta3"], "modelos": ["modelo-claude"], "esforco": "alto"}
        RT.EtapasMinuciosa.pedido(NUMERO, interativo=True, restricoes=pedido)
        oferta_negada = {"ok": False, "motivo": "Sem oferta", "espera_ate": None}
        self.ofertas = [oferta_negada]
        ok, espera = self.analisar(restricoes={"contas": ["agy"], "queima_diurna": True})
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertFalse(self.opcoes, "não deve admitir uma conta fora do pedido")

        def concluir(area, pendentes, anteriores, diario, d):
            self.assertEqual(d["esforco"], "alto")
            for chave in pendentes:
                self.item(area, pendentes, chave)
            self.publicar(area)
            return 0, ""

        self.ofertas = [CLAUDE]
        self.proximas = [concluir]
        self.assertEqual(self.analisar(restricoes={"contas": ["agy", "conta2"], "queima_diurna": True}), (True, ""))
        esperado = {"contas": ["conta2"], "modelos": ["modelo-claude"], "esforco": "alto", "queima_diurna": True}
        self.assertEqual(self.consultar.call_args.kwargs["restricoes"], esperado)
        self.assertEqual(self.opcoes[-1]["restricoes"], esperado)
        self.assertFalse(self.opcoes[-1]["interativo"])

    def test_parcial_antiga_precisa_de_evidencia_para_confirmar(self):
        atual = {"pedido": "Parcial antiga", "profundidade": "minuciosa parcial", "cobertura": {
            "documentos_total": 1, "documentos_lidos": 1, "documentos_conferidos": ["Desenho (1234567)"],
            "pranchas_total": 2, "pranchas_conferidas": 0, "nao_lidos": [],
        }}
        N._gravar_json_atomico(self.pasta / "analise.json", atual)
        N._gravar_json_atomico(RT.arq_parcial(NUMERO), {"ids": ["1"], "pendentes": [self.chaves[1]]})
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        self.assertEqual(trabalho.confirmados(), {})
        self.assertEqual(set(trabalho.faltam()), set(self.chaves))
        self.assertEqual(self.ler(self.pasta / "analise.json"), atual)

    def test_documento_sem_evidencia_verificavel_fica_pendente(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        chave = self.chaves[0]
        for evidencia, achado in (
            ("001.txt", "Dimensões da seção-tipo"),
            ({"fonte": "processo/documentos/outro.txt", "localizacao": "página 1"}, "Dimensões da seção-tipo"),
            ({"fonte": "processo/documentos/001.txt", "localizacao": "página 1"}, "Conferido"),
        ):
            with self.subTest(evidencia=evidencia, achado=achado):
                trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
                N._gravar_json_atomico(trabalho.area / "itens" / trabalho.nome_item(chave),
                                      {"chave": chave, "evidencia": evidencia, "achado": achado})
                trabalho.recolher(executou=True)
                self.assertIn(chave, trabalho.faltam())

    def recolher_item(self, trabalho, chave, dado):
        trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
        trabalho.iniciar(self.ler(trabalho.rodada / "tentativa.json"))
        if dado is not None:
            (trabalho.area / "itens" / trabalho.nome_item(chave)).write_text(json.dumps({"chave": chave, **dado}))
        (trabalho.registros / "recusas.json").unlink(missing_ok=True)
        N.evento.reset_mock()
        trabalho.recolher()
        recusas = RT._ler_objeto(trabalho.registros / "recusas.json")
        eventos = [c.kwargs for c in N.evento.call_args_list if c.args == ("itens_recusados",)]
        self.assertEqual(sum(e["total"] for e in eventos), len(recusas))
        self.assertEqual(sum((RT.Counter(e["motivos"]) for e in eventos), RT.Counter()),
                         RT.Counter(r["motivo"] for r in recusas.values()))
        self.assertNotIn("Desenho (1234567)", str(eventos))       # o texto da IA não vai ao log geral
        return recusas.get(chave, {}).get("motivo")

    def test_documento_com_prancha_junto_e_aceito_sem_guardar_a_prancha(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        chave = self.chaves[0]
        dado = {"achado": "Implantação do prédio", "prancha": {"documento": "Desenho (1234567)", "resultado": "confere"},
                "evidencia": {"fonte": "processo/documentos/001_img_p1.png", "localizacao": "página 1"}}
        self.assertIsNone(self.recolher_item(trabalho, chave, dado))
        self.assertNotIn(chave, trabalho.faltam())
        self.assertNotIn("prancha", trabalho.confirmados()[chave])

    def test_folha_escrita_de_outro_jeito_confirma_e_a_errada_diz_o_motivo(self):
        prancha = {"documento": "Desenho (1234567)", "titulo": "Perfil", "conferido": "Cotas", "resultado": "confere"}
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        chave = self.chaves[1]
        base = {"achado": "Perfil da rede", "evidencia": "001_img_p1.png, carimbo"}
        self.assertEqual(self.recolher_item(trabalho, chave, None), "sem saída legível")
        for folha in ("pág. 2", "folha página 2", "página 1 (pág. 2)", "página 1 (página 2)", "\ud800", "Layout1"):
            with self.subTest(folha=folha):
                self.assertEqual(self.recolher_item(trabalho, chave, {**base, "prancha": {**prancha, "folha": folha}}),
                                 "outra folha")
        self.assertEqual(RT._ler_objeto(trabalho.registros / "recusas.json")[chave]["folha"], "Layout1")
        self.assertEqual(self.recolher_item(trabalho, chave, {**base, "prancha": {**prancha, "folha": " "}}),
                         "prancha sem folha")
        for folha in ("página 1 (pág. 2)", "página nº 1 (pág. 2)"):
            with self.subTest(folha=folha):
                self.assertEqual(self.recolher_item(trabalho, self.chaves[2], {
                    **base, "prancha": {**prancha, "folha": folha}}), "outra folha")
        self.assertIn(chave, trabalho.faltam())
        self.assertIsNone(self.recolher_item(trabalho, self.chaves[2], {
            **base, "prancha": {**prancha, "folha": "pág. 2 (folha 02/02)"}}))
        self.assertIsNone(self.recolher_item(trabalho, chave, {**base, "prancha": {**prancha, "folha": "folha página 1"}}))
        self.assertNotIn(chave, trabalho.faltam())

    def test_folha_do_dwg_sem_nome_pode_ser_confirmada(self):
        self.documentos[:] = [{"nome": "Anexo 019 (7654321)", "ordem": 2, "desenho": True, "formato": "dwg",
                               "arquivo": "002.txt", "id": "2", "imagens": []}]
        self.gravar_coleta()
        docs = self.pasta / "documentos"
        (docs / "002.txt").write_text("desenho")
        (docs / "002_dwg.txt").write_text("Imagens: p1 folha  (prancha ativa) inteira, com o modelo nas viewports; "
                                          "p2 folha:Layout1 inteira; p3 folha:Folha Layout1 inteira; "
                                          "p4 folha:Layout1 (Norte) inteira; p5 modelo, visão geral.")
        for n in (1, 2, 3, 4):
            (docs / f"002_dwg_p{n}.png").write_bytes(b"imagem")
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        chaves = {i["folha"]: k for k, i in trabalho.itens.items() if "folha" in i}
        self.assertEqual({f: trabalho.itens[k]["fonte"] for f, k in chaves.items()}, {
            "sem nome p1": "002_dwg_p1.png", "Layout1": "002_dwg_p2.png", "Folha Layout1": "002_dwg_p3.png",
            "Layout1 (Norte)": "002_dwg_p4.png"})

        def ler_folha(folha, escrita):
            return self.recolher_item(trabalho, chaves[folha], {
                "achado": "Planta da ponte", "evidencia": "carimbo", "prancha": {
                    "documento": "Anexo 019 (7654321)", "folha": escrita, "titulo": "Planta",
                    "conferido": "Cotas", "resultado": "confere"}})
        self.assertEqual(ler_folha("Layout1", "Folha Layout1"), "outra folha")
        self.assertEqual(ler_folha("Layout1", "folha Layout1 (Norte)"), "outra folha")
        self.assertEqual(ler_folha("Layout1", "Layout1 (Norte)"), "outra folha")
        self.assertIsNone(ler_folha("Layout1", "Layout1"))
        self.assertIsNone(ler_folha("Layout1 (Norte)", "Layout1 (Norte)"))
        self.assertIsNone(ler_folha("Folha Layout1", "Folha Layout1 (planta geral)"))
        self.assertIsNone(ler_folha("sem nome p1", "folha sem nome p1"))
        self.assertIsNone(self.recolher_item(trabalho, "doc/2", {
            "achado": "Ponte sobre o córrego", "evidencia": {"fonte": "processo/documentos/002.txt", "localizacao": "página 1"}}))
        atual = trabalho.consolidar({"pedido": "Conferir a ponte", "profundidade": "minuciosa"})
        self.assertEqual((atual["cobertura"]["pranchas_total"], atual["cobertura"]["pranchas_conferidas"]), (4, 4))

    def test_retomada_publica_sintese_e_calculos_sem_outro_cli(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        trabalho.iniciar(trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus")))
        pendentes = self.ler(trabalho.area / "itens_pendentes.json")
        for chave in self.chaves:
            self.item(trabalho.area, pendentes, chave)
        self.publicar(trabalho.area)
        calculos = {"medicoes": [1]}
        N._gravar_json_atomico(trabalho.area / "calculos_entrada.json", calculos)
        aplicar = self.mock(AN, "aplicar_calculos")
        self.consultar.return_value = {"ok": False, "motivo": "cota", "espera_ate": None}
        self.assertEqual(self.analisar(), (True, ""))
        self.assertEqual(self.ler(self.pasta / "calculos_entrada.json"), calculos)
        self.assertEqual(self.ler(self.pasta / "analise.json")["pedido"], "Resultado novo")
        aplicar.assert_called_once_with(NUMERO, processo_travado=True)
        self.consultar.assert_called_once()
        AN.instrucao_de.assert_not_called()
        self.assertFalse(self.opcoes)

    def test_calculos_sobrevivem_a_rodada_sem_sintese_e_falha_na_publicacao(self):
        calculos = {"medicoes": [1]}

        def primeira(area, pendentes, anteriores, diario, d):
            N._gravar_json_atomico(area / "calculos_entrada.json", calculos)
            self.item(area, pendentes, self.chaves[0])
            return 1, "limite"

        def segunda(area, pendentes, anteriores, diario, d):
            self.assertEqual(self.ler(area / "calculos_parciais.json"), calculos)
            for chave in pendentes:
                self.item(area, pendentes, chave)
            self.publicar(area)
            return 0, ""

        self.ofertas = [GEMINI, CLAUDE]
        self.proximas = [primeira, segunda]
        aplicar = self.mock(AN, "aplicar_calculos")
        AN.carimbar_arquivo.side_effect = [OSError("publicação interrompida"), None]
        self.assertFalse(self.analisar()[0])
        self.assertFalse(self.ofertas)
        self.assertEqual(self.analisar(), (True, ""))
        self.assertEqual(self.ler(self.pasta / "calculos_entrada.json"), calculos)
        aplicar.assert_called_once_with(NUMERO, processo_travado=True)
        self.assertEqual(len(self.opcoes), 2)

    def test_espera_da_vaga_nao_marca_rodada_iniciada(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        decisao = dict(conta="agy", fabricante="gemini", id_cli="pro")
        trabalho.preparar_rodada(decisao)

        def esperando(*args, **kwargs):
            registro = self.ler(trabalho.rodada / "tentativa.json")
            self.assertFalse(registro.get("iniciada"))
            kwargs["ao_iniciar"]()
            self.assertTrue(self.ler(trabalho.rodada / "tentativa.json")["iniciada"])
            return 1, "falha", trabalho.area

        AN.AG.rodar.side_effect = esperando
        AN._rodar_etapas_minuciosa(trabalho, "instrução", None, decisao, manual=False)

    def test_tentativa_de_inventario_maior_que_2_mib_recolhe_e_avanca_lote_noturno(self):
        itens = {
            f"doc/{i}": {"documento": f"Memorial {i} " + "x" * 600, "fonte": "001.txt",
                         "versoes": {"001.txt": "digest"}}
            for i in range(3681)
        }
        self.assertGreater(len(json.dumps(itens)), AN.AG.LIMITE_SAIDA)
        self.mock(RT, "inventario_minuciosa", return_value=itens)
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        d = dict(conta="agy", fabricante="gemini", id_cli="pro")
        trabalho.preparar_rodada(d)
        registro = trabalho.rodada / "tentativa.json"
        tamanho = registro.stat().st_size
        primeiro = trabalho.lote()

        def rodar(numero, area, tarefa, *, ao_iniciar, **kwargs):
            ao_iniciar()
            for chave in primeiro:
                pendente = dict(primeiro[chave], saida=f"itens/{trabalho.nome_item(chave)}")
                self.item(area, {chave: pendente}, chave)
            return 0, "", area

        AN.AG.rodar.side_effect = rodar
        AN._rodar_etapas_minuciosa(trabalho, "instrução", None, d, manual=False)
        self.assertTrue(trabalho.recolher())
        self.assertLess(tamanho, AN.AG.LIMITE_SAIDA)
        self.assertEqual(len(trabalho.lote()), N.MINUCIOSA_LOTE_ITENS)
        self.assertFalse(primeiro.keys() & trabalho.lote().keys())

    def test_tentativa_ilegivel_impede_iniciar_cli(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        d = dict(conta="agy", fabricante="gemini", id_cli="pro")
        trabalho.preparar_rodada(d)
        (trabalho.rodada / "tentativa.json").write_text("{")
        AN.AG.rodar.side_effect = None
        AN.AG.rodar.return_value = (1, "falha", trabalho.area)
        with self.assertRaises(ValueError):
            AN._rodar_etapas_minuciosa(trabalho, "instrução", None, d, manual=False)
        AN.AG.rodar.assert_not_called()

    def test_recoleta_no_mesmo_caminho_invalida_so_as_fontes_alteradas(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
        pendentes = self.ler(trabalho.area / "itens_pendentes.json")
        for chave in self.chaves:
            self.item(trabalho.area, pendentes, chave)
        trabalho.recolher(executou=True)
        (self.pasta / "documentos" / "001_img_p1.png").write_bytes(b"nova imagem")
        novo = RT.EtapasMinuciosa(NUMERO, self.pasta)
        self.assertIn(self.chaves[1], novo.faltam())
        self.assertIn(self.chaves[2], novo.confirmados())

    def test_documentos_com_mesmo_nome_normalizado_tem_chaves_distintas(self):
        self.documentos.append({"nome": self.documentos[0]["nome"], "id": "2", "arquivo": "002.txt"})
        self.gravar_coleta()
        itens = RT.inventario_minuciosa(self.pasta)
        docs = [i for i in itens.values() if "folha" not in i]
        self.assertEqual(len(docs), 2)

    def test_documentos_homonimos_indisponiveis_contam_como_lacunas_distintas(self):
        self.documentos = [{"nome": "Memorial (2345678)", "id": str(i)} for i in (1, 2)]
        self.gravar_coleta()

        def rodada(area, pendentes, anteriores, diario, d):
            for chave, item in pendentes.items():
                N._gravar_json_atomico(area / item["saida"], {
                    "chave": chave, "evidencia": {"fonte": "processo/dados.json", "localizacao": f"ID {item['id']}"},
                    "achado": "A coleta não contém o anexo do memorial", "indisponivel": "anexo ausente da coleta",
                })
            self.publicar(area)
            return 0, ""

        self.ofertas = [GEMINI]
        self.proximas = [rodada]
        self.assertEqual(self.analisar(), (True, ""))
        cobertura = self.ler(self.pasta / "analise.json")["cobertura"]
        self.assertEqual(cobertura["documentos_total"], 2)
        self.assertEqual(cobertura["documentos_lidos"], 0)
        self.assertEqual(len({item["documento"] for item in cobertura["nao_lidos"]}), 2)

    def test_folhas_sem_imagem_tem_chaves_distintas(self):
        relatorio = RT.CM.modulo_conferencia()
        faltando = [{"desenho": self.documentos[0]["nome"], "esperado": 2, "achado": 0}]
        self.mock(relatorio, "pranchas_faltando", return_value=faltando)
        itens = RT.inventario_minuciosa(self.pasta)
        self.assertEqual({i["folha"] for i in itens.values() if "folha" in i},
                         {"? (inventário 1/2)", "? (inventário 2/2)"})

    def test_confirmados_limitam_contexto_e_guardam_artefatos_completos(self):
        trabalho = RT.EtapasMinuciosa(NUMERO, self.pasta)
        trabalho.preparar_rodada(dict(conta="conta2", id_cli="opus"))
        pendentes = self.ler(trabalho.area / "itens_pendentes.json")
        achado = "Dimensão de projeto " * 35_000
        for chave in self.chaves:
            self.item(trabalho.area, pendentes, chave)
            arq = trabalho.area / pendentes[chave]["saida"]
            N._gravar_json_atomico(arq, {**self.ler(arq), "achado": achado})
        trabalho.recolher(executou=True)
        self.assertLess(len(json.dumps(trabalho.confirmados())), 512 * 1024)
        self.assertEqual(set(trabalho.confirmados()), set(self.chaves))
        for info in trabalho.manifesto()["concluidos"].values():
            self.assertEqual(self.ler(trabalho.registros.parent / info["ref"])["achado"], achado)

    def test_trava_do_fundo_tambem_serializa_pedido(self):
        trava = RT.trava_processo(NUMERO)
        adquirido = threading.Event()
        self.mock(AN, "_minuciosa_por_etapas", side_effect=lambda *a, **k: (adquirido.set(), ""))
        with trava:
            pedido = threading.Thread(target=self.analisar)
            pedido.start()
            self.assertFalse(adquirido.wait(0.05))
        pedido.join(2)
        self.assertTrue(adquirido.is_set())



if __name__ == "__main__":
    unittest.main()
