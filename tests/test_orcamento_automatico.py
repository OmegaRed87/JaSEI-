"""Do cartão da GERCON à prévia local. Nunca contata o SEI, o Telegram ou modelos de IA."""
import io
import json
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook, Workbook

import sei_resumo as R
import sei_tabelas as T
import sei_catalogo_edificacao as CE
from tests.test_bot_orcar_projeto import Base, DIG, M, NUM, U, sei_bot
from jasei import orcamento_automatico as A

G = sei_bot.G
MES = "2026-08"


class TestFila(Base):
    def setUp(self):
        super().setUp()
        self.pasta = U.raiz() / "caixa" / "2026-12-20" / NUM
        self.docs = self.pasta / "documentos"
        self.docs.mkdir(parents=True)
        self.demanda = {"peca": "orçamento de obra nova", "obra": "civil",
                        "escopo": "tudo", "fonte": "Despacho 1", "intervencao": "obra nova"}
        self.analise = {"numero": NUM, "unidade": "GERCON", "pedido": "Orçamento de construção da escola",
                        "classificacao": A.N.CLASSES_GERCON_ORCAMENTO[0], "prioridade": "média",
                        "profundidade": "completa", "demanda": self.demanda, "pendencias": [],
                        "provavel_resposta": "Orçamento e memória"}
        self.dados = {"numero": NUM, "documentos": [{"ordem": 1, "titulo": "Despacho", "arquivo": "001.txt"},
                                                    {"ordem": 2, "titulo":"Levantamento de quantitativos",
                                                     "original":"documentos/002_quadro.csv"}]}
        (self.docs / "001.txt").write_text("Solicito orçamento de construção da escola.\nRegime de execução: preço global")
        self.quadro = self.docs / "002_quadro.csv"
        self.quadro.write_text("Bloco;Grupo;Descrição;Localização;Unidade;Quantidade\nA;Pintura;Pintura interna;Sala;m2;42")
        self.gravar()
        A.N._gravar_json_atomico(R._arquivo_estado_processo(NUM), {
            "numero": NUM, "em_caixa": True, "pasta": str(self.pasta)})
        self.enterContext(patch.object(A.AN, "pasta_do_processo", return_value=self.pasta))
        self.acesso = self.enterContext(patch.object(A.AN, "acesso_processo_avulso", return_value=True))
        self.enterContext(patch.object(A.N, "evento"))
        self.enterContext(patch.object(A.N, "KILL", {"ativo":False}))
        self.enterContext(patch.object(A.US, "tem_ferramenta", return_value=True))
        self.enterContext(patch.object(R, "pastas_da_caixa", return_value=[self.pasta]))
        self.enterContext(patch.object(R, "pasta_vigente_da_caixa", return_value=self.pasta))
        self.enterContext(patch.object(G, "_origem_do_orcamento", return_value={"tipo":"nao_confirmado"}))
        self.enterContext(patch.object(G, "_modelos_civis", return_value=[]))
        self.enterContext(patch.dict(A.os.environ, {"JASEI_ORCAMENTO_AUTOMATICO":"1"}))
        self.ia = self.enterContext(patch.object(A.AN, "executar_arquivos_avulsos", side_effect=AssertionError("IA")))
        self.rodar_real = A.FP.rodar_automatico
        self.vaga = self.enterContext(patch.object(A.FP, "rodar_automatico", side_effect=lambda f,*a,**kw: f(*a)))
        self.assertIsNotNone(A._candidata(self.pasta))

    def gravar(self):
        for nome, conteudo in (("dados", self.dados), ("analise", self.analise)):
            (self.pasta / (nome+".json")).write_text(json.dumps(conteudo, ensure_ascii=False))

    def test_status_distingue_servico_de_passagem_local(self):
        agora = datetime(2026, 12, 20, 15, 30)
        ciclo = {"ultima_conferencia": agora.isoformat(), "em_curso": False,
                 "estados": {"previa": 1, "pendente": 2}}
        fila = A.pasta_fila()
        servico = fila / "_servico.json"
        A.N._gravar_json_atomico(fila / "_local.json", ciclo)
        self.assertIn("sem registro recente", A.resumo_servico(agora))
        A.N._gravar_json_atomico(servico, ciclo)
        self.assertIn("1 prévia · 2 com pendência", A.resumo_servico(agora))
        self.assertIn("sem registro recente", A.resumo_servico(agora + timedelta(minutes=11)))
        self.assertFalse(A.atividade_servico(agora - timedelta(seconds=1))[1])
        for invalido in (dict(ciclo, em_curso=True), {"inicio": agora.isoformat()},
                         dict(ciclo, ultima_conferencia="ontem"), dict(ciclo, em_curso="false")):
            A.N._gravar_json_atomico(servico, invalido)
            self.assertIn("sem registro recente", A.resumo_servico(agora))
        A.N._gravar_json_atomico(servico, {"inicio": agora.isoformat(), "em_curso": True})
        self.assertIn("em conferência", A.resumo_servico(agora + timedelta(minutes=12)))
        self.assertFalse(A.atividade_servico(agora + timedelta(hours=2))[1])
        (fila / "_pausado").touch()
        self.assertIn("pausados", A.resumo_servico(agora))

    def test_filtros(self):
        for alvo, chave, valor in ((self.analise, "classificacao", A.N.CLASSES_GERCON_ORCAMENTO[1]),
                                   (self.analise, "profundidade", "triagem"), (self.analise, "_anterior", True),
                                   (self.analise, "unidade", "GEREST"), (self.analise, "numero", "01"),
                                   (self.demanda, "escopo", "a confirmar"), (self.demanda, "peca", "outra"),
                                   (self.demanda, "peca", "orçamento de remanescente"),
                                   (self.dados, "nao_visualizado", True), (self.dados, "em_caixa", False),
                                   (self.dados, "restrito", True), (self.dados, "acesso_restrito", "sim"),
                                   (self.dados, "acesso_restrito", None), (self.dados, "acesso_coletado", "restrito"),
                                   (self.analise, "pedido", "A GERCON já fez o orçamento. Processo sem pedido novo."),
                                   (self.analise, "pedido", "O orçamento foi entregue e não há nova solicitação."),
                                   (self.analise, "pedido", None), (self.analise, "pedido", "  ")):
            with self.subTest(chave=chave), patch.dict(alvo, {chave:valor}):
                self.gravar()
                self.assertEqual(A.ciclo(), {})
        self.gravar()
        for marcador in (False, ""):
            with patch.dict(self.dados, {"acesso_restrito": marcador}):
                self.gravar()
                self.assertTrue(A._candidata(self.pasta))
        self.acesso.return_value = False
        self.assertEqual(A.ciclo(), {})
        self.vaga.assert_not_called()

    def test_nao_usa_arquivo_de_outro_processo(self):
        doc = self.dados["documentos"][1]
        doc.update(id="123", original=str(self.p/"cache_anexos"/"123.xlsx"))
        self.gravar()
        self.assertTrue(A._candidata(self.pasta))
        doc["original"] = str(self.p/"cache_anexos"/"456.xlsx")
        self.gravar()
        self.assertIsNone(A._candidata(self.pasta))
        doc["original"] = "../outro.xlsx"
        self.gravar()
        self.assertIsNone(A._candidata(self.pasta))

    def test_nao_substitui_trabalho_manual(self):
        for est in ({"rev": 3}, {"aprovada":{"onerado":"manual"}}, {"decisoes":[{}]}, {"devolucoes":[{}]}):
            M.gravar_estado_obra(DIG, est)
            self.assertEqual(A.ciclo(), {})
            self.assertEqual(est,M.estado_obra(DIG))
        self.vaga.assert_not_called()

    def test_envio_interrompido_so_libera_apos_reenvio(self):
        obra = M.pasta_obra(DIG)
        msg = {"caption": f"orçar automático {NUM}", "document": {"file_id": "1", "file_name": "escola.zip"}}
        dados = io.BytesIO()
        with zipfile.ZipFile(dados, "w") as pacote:
            pacote.writestr("lote/levantamento.csv", b"quadro")
            pacote.writestr("lote/projeto.pdf", b"A" * 120)
        with patch.object(G.PN, "baixar_do_telegram", return_value=dados.getvalue()) as baixar, \
             patch.object(G, "MAX_MEMBRO_ZIP", 90), patch.object(G, "_orcar_projeto") as orcar, \
             patch.object(G, "menu_orcar"):
            G.receber_projeto(msg, DIG)
            self.assertEqual(G._arquivos_pendentes(obra), {"projeto.pdf"})
            self.assertEqual(A.ciclo(), {})
            orcar.assert_not_called()
            self.assertEqual((obra / "projeto" / "levantamento.csv").read_bytes(), b"quadro")
            baixar.return_value = b"PDF"
            msg["document"]["file_name"] = "projeto.pdf"
            G.receber_projeto(msg, DIG)
            orcar.assert_called_once_with(DIG)
            self.assertFalse(G._arquivos_pendentes(obra))
            self.assertIsNotNone(A._candidata(self.pasta))
            self.assertNotIn(DIG, G.ORCANDO)
            with patch.object(G, "ORCANDO", {DIG}):
                G.receber_projeto(msg, DIG)
            self.acesso.return_value = False
            G.receber_projeto(msg, DIG)
            self.assertEqual(baixar.call_count, 2)

    def test_formulario_com_erro_preserva_informacoes(self):
        anterior = {"info": {"obra": "Escola"}}
        M.gravar_estado_obra(DIG, anterior)
        with patch.object(G, "menu_orcar"):
            G.gravar_info_obra(DIG, "obra: Outra\nmodalidade bdi: ignorada")
            self.assertEqual(M.estado_obra(DIG), anterior)
            self.assertIn("Mantive", self.msgs[-1][0])
            G.gravar_info_obra(DIG, "obra: Outra\nmodalidade bdi: GLOBAL")
            self.assertEqual(M.estado_obra(DIG)["info"]["obra"], "Outra")

    def test_consolidacao_civil_e_expressa(self):
        self.dados["documentos"].append({"ordem": 3, "titulo": "Projeto", "original": "documentos/projeto.pdf"})
        desenho = self.docs / "projeto.pdf"
        desenho.write_bytes(b"Desenho")
        self.gravar()
        self.assertEqual(set(G._fontes_civis(DIG, NUM, {})), {desenho, self.quadro})
        info, erros = M.ler_info("levantamento: quadro", civil=True)
        self.assertFalse(erros)
        est = {"info": info}
        self.assertEqual(G._fontes_civis(DIG, NUM, est), [self.quadro])
        self.assertTrue(est["_escopo_civil"]["quadro_consolidado"])
        self.quadro.unlink()
        with self.assertRaisesRegex(G.EscopoCivilIncompleto, "ausente"):
            G._fontes_civis(DIG, NUM, est)

    def test_rotina_em_segundo_plano_reavalia_o_projeto_sem_notificar(self):
        self.quadro.unlink()
        estados = []

        def entre_ciclos(segundos):
            self.assertEqual(segundos, A.INTERVALO)
            estados.append(A._ler(A.pasta_fila() / "_servico.json"))
            if len(estados) == 1:
                self.quadro.touch()
            elif len(estados) == 3:
                raise StopIteration

        with patch.object(A, "time") as relogio:
            relogio.time.side_effect = time.time
            relogio.sleep.side_effect = entre_ciclos
            with self.assertRaises(StopIteration):
                A.laco()
        self.assertEqual([e["estados"] for e in estados], [{"pendente": 1}] * 3)
        self.assertFalse(any(e["em_curso"] for e in estados))
        self.assertEqual(self.vaga.call_count, 2)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)
        self.assertFalse((A.pasta_fila() / "_local.json").exists())

    def test_texto_com_e_sem_permissao(self):
        from jasei import roteador
        msg = {"chat": {"id": 123}, "text": f"Orçar automático {NUM}"}
        self.enterContext(patch.object(A.N, "ATUAL", threading.local()))
        self.enterContext(patch.object(A.N, "ESPERAS", {}))
        self.enterContext(patch.object(A.N, "liberar_envio"))
        self.enterContext(patch.object(A.N, "marcar_ultima_msg"))
        self.enterContext(patch.object(roteador.MN, "garantir_teclado"))
        self.enterContext(patch.object(roteador.RT, "avisar_rotina_em_curso"))
        self.enterContext(patch.object(A.US, "precisa_aprovacao", return_value=False))
        nivel = self.enterContext(patch.object(A.US, "nivel_de", return_value="admin"))
        liberar = self.enterContext(patch.object(A.US, "pode_ver_processo", return_value=True))
        permitir = self.enterContext(patch.object(A.US, "permitido", return_value=True))
        bloqueio = self.enterContext(patch.object(A.US, "avisar_bloqueio"))
        with patch.object(G, "abrir_previa") as abrir, patch.object(G, "receber_projeto") as receber:
            roteador.tratar(msg)
            abrir.assert_called_once_with(DIG)
            abrir.reset_mock()
            liberar.return_value = False
            roteador.tratar(msg)
            self.assertEqual(self.msgs[-1][0], A.US.NEGADO_RESTRITO)
            liberar.return_value = True
            nivel.return_value = "observador"
            roteador.tratar(msg)
            bloqueio.assert_called_once_with("op:")
            nivel.return_value = "admin"
            permitir.side_effect = lambda *a, **kw: not kw.get("botao")
            roteador.tratar(msg)
            roteador.tratar({"chat": msg["chat"], "document": {"file_name": "Projeto.csv"}, "caption": msg["text"]})
            self.assertEqual(bloqueio.call_count, 3)
            abrir.assert_not_called()
            receber.assert_not_called()

    def test_modelos_disponiveis_no_cartao(self):
        cabecalhos = []

        def conferir(arquivo, legenda):
            with closing(load_workbook(arquivo, read_only=True)) as wb:
                cabecalhos.append(wb.active["B1"].value)
                self.assertIn(NUM, legenda)

        with patch.object(A.N, "enviar_arquivo", side_effect=conferir):
            for tipo in ("civil", "infra", "invalido"):
                G.tratar_botao_orcar("op", f"modelo:{DIG}:{tipo}", 1)
            self.acesso.return_value = False
            G.tratar_botao_orcar("op", f"modelo:{DIG}:infra", 1)
        self.assertEqual(cabecalhos, ["Bloco", "Lote"])

    def test_infraestrutura_direta_exige_consolidacao_se_ha_desenhos(self):
        self.analise["pedido"] = "Orçamento de remanescente da drenagem"
        self.demanda.update(obra="infraestrutura", escopo="remanescente", peca="orçamento de remanescente",
                            intervencao="retomada")
        (self.docs / "001.txt").write_text("Solicito orçamento de remanescente da drenagem da avenida.")
        self.quadro.write_text("Lote;Disciplina;Código;Tabela;Descrição;Trecho;Und.;Projeto;Executado;Saldo\n"
                               "A;Drenagem;101;SINAPI;Caixa de drenagem;Rua A;un;15;10;5")
        self.dados["documentos"].append({"ordem": 3, "titulo": "Projeto", "original": "documentos/projeto.dwg"})
        (self.docs / "projeto.dwg").write_bytes(b"DWG")
        self.gravar()
        self.assertEqual(A.ciclo(local=True), {"pendente": 1})
        self.assertIn("levantamento: quadro", A.registro(DIG)["motivo"])
        with patch.object(G, "menu_orcar"):
            G.gravar_info_obra(DIG, "levantamento: quadro\nbdi onerado: 20 | 15\nbdi desonerado: 23 | 18\n"
                                   f"fonte bdi: teste\ndata bdi: {MES}")
        indice = {reg: {"composicao": {"101": [v, "Caixa de drenagem", "un"]}}
                  for reg, v in (("onerado", 15), ("desonerado", 12))}
        with patch.object(T, "meses_no_indice", return_value=[MES]), patch.object(T, "indice", return_value=indice), \
             patch("sei_quantitativos_infra.ler_encargos_sinapi", return_value={}), \
             patch.object(G, "modelos_para_orcar", side_effect=AssertionError("R07")):
            self.assertEqual(A.ciclo(local=True), {"previa": 1}, A.registro(DIG))
            r = A.previa_vigente(DIG)
            self.assertEqual(r["modalidade"], "infraestrutura_quantitativos")
            self.assertEqual(r["itens"][0]["quant"], 5)
            self.assertEqual(r["total_onerado"], 90)
            self.assertEqual(r["total_desonerado"], 73.8)
            self.assertTrue(M.impedimentos_juntada(r))
            self.assertFalse(self.msgs or self.arquivos or self.preparar)
            G.menu_orcar(DIG)
            self.assertIn(f"op:modelo:{DIG}:infra", self.botoes())
            G.abrir_previa(DIG, r["rev"])
            self.assertEqual(len(self.arquivos), 4)
            self.assertFalse(any(x.startswith("oj:") for x in self.botoes()))
            self.ia.assert_not_called()

    def test_pendente_reabre_com_documento(self):
        self.quadro.unlink()
        self.assertEqual(A.ciclo(), {"pendente":1})
        self.assertIn("quantitativos", A.registro(DIG)["motivo"])
        self.assertEqual(A.ciclo(), {"pendente":1})
        self.assertEqual(self.vaga.call_count, 1)
        self.quadro.touch()
        self.assertEqual(A.ciclo(), {"pendente":1})
        self.assertEqual(self.vaga.call_count, 2)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)

    def test_recupera_queda_mas_limita_falhas(self):
        caso = A._candidata(self.pasta)
        A._gravar(caso, "executando")
        with patch.object(A, "_gerar", side_effect=RuntimeError("erro sem expor dados")) as gerar:
            for i in range(A.MAX_FALHAS):
                with patch.object(A.time, "time", return_value=1000000*(i+1)):
                    A.ciclo()
                    A.ciclo()
            self.assertEqual(gerar.call_count, A.MAX_FALHAS)
            self.assertEqual(A.registro(DIG)["estado"], "falha")
            self.assertNotIn("erro sem expor", str(A.registro(DIG)))
            self.assertNotIn(DIG, G.ORCANDO)

    def test_acesso_deve_valer_na_publicacao(self):
        caso = A._candidata(self.pasta)
        self.acesso.return_value = False
        with self.assertRaises(InterruptedError):
            A._conferir(caso, {})

    def test_interrupcao_e_concorrencia(self):
        with patch.object(G, "ORCANDO", {DIG}):
            A.ciclo()
        self.assertEqual(A.registro(DIG), {})
        A.N.KILL["ativo"] = True
        self.assertEqual(A.ciclo(), {})
        A.N.KILL["ativo"] = False
        with U.usar("GEREST"):
            self.assertEqual(A.ciclo(), {})
        (A.pasta_fila()/"_pausado").touch()
        self.assertEqual(A.ciclo(), {})

    def test_espera_ia_retentativa(self):
        espera = A.AN.EsperaIA({"motivo":"limite", "espera_ate":"2099-01-01T18:30:00"})
        with patch.object(A, "_gerar", side_effect=espera) as gerar:
            self.assertEqual(A.ciclo(), {"aguardando":1})
            A.ciclo()
            self.assertEqual(gerar.call_count, 1)
        self.assertGreater(A.registro(DIG)["retomar_em"], 4000000000)

    def test_servico_ocupado_atualiza_status_sem_prender_fila(self):
        self.vaga.side_effect = self.rodar_real
        with (patch.object(A.FP, "reserva", object()), patch.object(A.FP.trava, "wait",
                side_effect=AssertionError("não cabe esperar uma varredura inteira"))):
            self.assertEqual(A.ciclo(), {"ocupado": 1})
        self.assertIn("1 aguardando vez", A.resumo_servico())
        self.assertFalse(A.registro(DIG))
        with (patch.object(A.FP, "_livre", return_value=True),
              patch.object(A, "_gerar", side_effect=A.Pendente("falta a medida"))):
            self.assertEqual(A.ciclo(), {"pendente": 1})
        self.assertIn("falta a medida", A.registro(DIG)["motivo"])

    def test_analitico_estadual_so_e_preparado_se_a_fonte_se_aplica(self):
        import sqlite3

        edicoes = {"SINAPI": MES, "GOINFRA_CIVIS": "2026-06"}
        catalogo = self.p / "edicoes.sqlite"
        with closing(sqlite3.connect(catalogo)) as banco:
            banco.execute("CREATE TABLE metadados(chave TEXT PRIMARY KEY, valor TEXT)")
            banco.executemany("INSERT INTO metadados VALUES (?, ?)", (
                ("edicoes", json.dumps(edicoes)), ("assinatura", "teste"), ("pendencias", "{}")))
            banco.commit()
        with (patch.object(CE, "_selecionar_edicoes", return_value=edicoes),
              patch.object(CE, "preparar_catalogo", return_value=catalogo),
              patch("sei_composicoes.garantir") as sinapi,
              patch("sei_goinfra_comp.garantir") as goinfra,
              patch("sei_normas_edificacao.ler_encargos_sinapi", return_value={}),
              patch.object(T, "ANALITICO", self.p / "analiticos")):
            for tipo in ("uniao", "misto", "nao_confirmado", "sem_uniao"):
                goinfra.reset_mock()
                _, db, _, _ = G._insumos_civis([], {"origem_recurso": {"tipo": tipo}})
                self.assertEqual(db, edicoes)
                sinapi.assert_called_with("SINAPI", MES)
                if tipo == "sem_uniao":
                    self.assertEqual({c.args for c in goinfra.call_args_list},
                                     {("civil", "2026-06", reg) for reg in CE.REGIMES})
                else:
                    goinfra.assert_not_called()

    def test_civil_da_analise_ate_as_planilhas(self):
        catalogo = self.p/"catalogo.sqlite"
        indice = {reg:{"composicao":{"123":[preco,"Pintura interna","m2"]}}
                  for reg,preco in (("onerado",10),("desonerado",9))}
        with patch.object(CE, "_carregar_indice", return_value=indice), patch.object(CE, "_selecionar_edicoes", return_value={"SINAPI":MES}):
            CE.preparar_catalogo(catalogo, [], {"SINAPI":MES})
        taxas = {r:{"mes":MES, "normal":0.2,"reduzido":0.1} for r in ("onerado","desonerado")}
        def insumos(modelos,info):
            self.assertEqual(info["escopo_civil"]["modalidade_bdi"],"GLOBAL")
            return catalogo, {"SINAPI":MES}, taxas, {"mes_planilha":MES,"encargos":{}, "pendencias_edicao":{}}
        with patch.object(G, "_insumos_civis", side_effect=insumos) as preparar:
            self.assertEqual(A.ciclo(), {"previa":1}, A.registro(DIG))
            self.assertEqual(A.ciclo(), {"previa":1})
            self.assertEqual(preparar.call_count, 1)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)
        self.ia.assert_not_called()
        estado = M.estado_obra(DIG)
        self.assertEqual(estado['rev'],1)
        pasta = M.pasta_obra(DIG)/"R1"
        res = json.loads((pasta/"resultado.json").read_text())
        self.assertEqual(res["itens"][0]["quant"], 42)
        self.assertEqual(res["itens"][0]["referencia"]["codigo"], "123")
        self.assertEqual(res["total_onerado"],504)
        self.assertEqual(res["total_desonerado"],453.6)
        self.assertEqual(M.hashes_planilhas(estado["ultima"]),res["hashes_planilhas"])
        for arq in estado["ultima"].values():
            with closing(load_workbook(arq, read_only=True)) as livro:
                self.assertIn("Escopo", livro.sheetnames)
        # O processo parou depois de publicar R1 e antes de gravar a baixa na fila.
        caso = A._candidata(self.pasta)
        A._gravar(caso, "executando")
        with patch.object(A, "_gerar", side_effect=AssertionError("não refazer a revisão")) as gerar:
            self.assertEqual(A.ciclo(local=True), {"previa": 1})
            self.assertEqual(A.registro(DIG)["rev"], 1)
            self.assertTrue((A.pasta_fila() / "_local.json").is_file())
            self.assertIsNone(A.previa_vigente(DIG, 2))
            self.assertTrue(A.previa_vigente(DIG, 1))
            G.menu_orcar(DIG)
            self.assertIn(f"op:previa:{DIG}:1", self.botoes())
            G.tratar_botao_orcar("op", f"previa:{DIG}:1", 1)
            self.assertEqual(len(self.arquivos), 4)
            self.assertFalse(self.preparar)
            self.acesso.return_value = False
            self.assertIsNone(A.previa_vigente(DIG, 1))
            self.acesso.return_value = True
            (pasta / "justificativa_preco_referencial.md").write_text("alterado")
            self.assertIsNone(A.previa_vigente(DIG, 1))
            G.abrir_previa(DIG, 1)
            self.assertEqual(len(self.arquivos), 4)
            gerar.assert_not_called()

    def test_infra_monta_uma_vez_sem_enviar(self):
        from tests.test_infra_normas import _modelo_infra_normas
        self.analise["pedido"]="Elaborar orçamento da drenagem da avenida"
        self.demanda.update(obra="infraestrutura")
        self.dados["documentos"][1].update(titulo="Projeto GAP",original="documentos/gap.xlsx")
        (self.docs/"001.txt").write_text("Solicito orçamento de drenagem da avenida.")
        self.gravar()
        wb = Workbook()
        ws = wb.active
        ws.append(["Trecho",None,None,None,None,"Logradouro","Comprimento","Seção","Profundidade"])
        for i in range(1,4):
            ws.append(["PV",i,None,"PV",i+1,"Avenida",20+i,0.8,1.5])
        wb.save(self.docs/"gap.xlsx")
        wb.close()
        modelos = {p:_modelo_infra_normas(self.p,p+".xlsx") for p in M.PAPEIS}
        with patch.object(G, "modelos_para_orcar",return_value=modelos),patch.object(T,"INDICE",self.p), \
             patch.object(M, "recalcular", side_effect=lambda x:x),patch.object(M,"total_geral",return_value=600), \
             patch("sei_orcamento.conferir",return_value={"achados":[]}):
            self.assertEqual(A.ciclo(),{"previa":1},A.registro(DIG))
            self.assertEqual(A.ciclo(),{"previa":1})
            self.assertEqual(self.vaga.call_count,1)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)
        estado=M.estado_obra(DIG)
        self.assertEqual(estado["rev"],1)
        resultado=json.loads((M.pasta_obra(DIG)/"R1"/"levantamento.json").read_text())
        self.assertEqual([t["comp"] for t in resultado["gap"]["trechos"]],[21,22,23])
        self.assertEqual(set(estado["ultima"]),set(M.PAPEIS))
