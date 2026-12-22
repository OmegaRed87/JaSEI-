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
        self.avisar_real = A._avisar
        self.avisar = self.enterContext(patch.object(A, "_avisar"))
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

    def test_progresso_de_rodada_longa_usa_apenas_a_etapa_deste_pedido(self):
        inicio = datetime(2026, 12, 21, 8, 30)
        agora = inicio + timedelta(minutes=75)
        fila = A.pasta_fila()
        A.N._gravar_json_atomico(fila / "_servico.json", {"inicio": inicio.isoformat(), "em_curso": True})
        A.N._gravar_json_atomico(fila / f"{DIG}.json", {"estado": "executando", "atualizado": inicio.isoformat()})
        etapa = U.estado(f"ia_etapas/{DIG}/levantamento_edificacao.json")
        modelo = {"tarefa": "levantamento_edificacao", "unidade": "GERCON", "processo": NUM,
                  "ultima_tentativa": (agora - timedelta(minutes=2)).isoformat(),
                  "pendentes": ["b", "c"], "concluidos": {"a": {"ref": "privado"}}}
        for campo, valor in (("ultima_tentativa", inicio.isoformat()),
                             ("ultima_tentativa", (agora + timedelta(minutes=1)).isoformat()),
                             ("processo", "11111111111111"), ("unidade", "GEREST"), ("pendentes", None)):
            A.N._gravar_json_atomico(etapa, {**modelo, campo: valor})
            self.assertFalse(A.atividade_servico(agora)[1])
        A.N._gravar_json_atomico(etapa, modelo)
        servico, recente = A.atividade_servico(agora)
        self.assertTrue(recente)
        self.assertIn("1 de 3 páginas", A.resumo_servico(agora))
        self.assertNotIn(NUM, str(servico))
        self.assertNotIn("privado", str(servico))
        self.assertIsNone(A._progresso_em_curso(inicio, agora, "11111111111111"))
        self.assertEqual(A._progresso_em_curso(inicio, agora, DIG), servico["progresso"])
        self.assertFalse(A.atividade_servico(agora + timedelta(minutes=61))[1])
        A.N._gravar_json_atomico(etapa.with_name("grupos_edificacao.json"),
                                 {**modelo, "tarefa": "grupos_edificacao", "pendentes": [],
                                  "ultima_tentativa": agora.isoformat()})
        self.assertIn("1 de 1 grupo", A.resumo_servico(agora))
        A.N._gravar_json_atomico(fila / f"{DIG}.json", {"estado": "pendente", "atualizado": inicio.isoformat()})
        self.assertFalse(A.atividade_servico(agora)[1])

    def test_cartao_exibe_cotacoes_e_horario_sem_revelar_erros_internos(self):
        futuro = datetime(2099, 1, 1, 18, 30).timestamp()
        for reg, esperado in (
                ({"estado": "executando", "progresso": {"concluidos": 3, "total": 11,
                   "etapa": "páginas", "atualizado": "2026-12-21T08:21:01"}}, "3 de 11 páginas"),
                ({"estado": "previa", "cotacoes": 1, "rev": 2}, "1 cotação aberta"),
                ({"estado": "previa", "cotacoes": 3, "rev": 2}, "3 cotações abertas"),
                ({"estado": "aguardando", "retomar_em": futuro}, "a partir de 01/01 às 18:30"),
                ({"estado": "aguardando", "motivo": "Projeto <incompleto>"}, "Projeto &lt;incompleto&gt;"),
                ({"estado": "erro_temporario", "erro": "interno", "retomar_em": 0}, "na próxima rodada livre")):
            with patch.object(A, "situacao", return_value=reg):
                linhas, teclado = [], []
                G._incluir_previa(DIG, linhas, teclado)
                self.assertIn(esperado, linhas[0])
                self.assertNotIn("interno", linhas[0])
                self.assertEqual(bool(teclado), reg["estado"] == "previa")

    def test_decisao_de_levantamento_indica_local_da_linha_e_acoes_aceitas(self):
        item = {"id": "levantamento-025:2:3", "descricao": "Pintura", "motivo": "Confira o saldo",
                "origem": json.dumps({"documento": "025", "pagina": 2, "linha": 3, "arquivo": "/pasta/Quadro.xlsx"})}
        raiz = M.pasta_obra(DIG)
        M.gravar_estado_obra(DIG, {"rev": 1, "modalidade": "retomada_edificacao"})
        A.N._gravar_json_atomico(raiz / "R1/resultado.json", {"decididos": [item], "itens": []})
        registro = {"id": "025:2:3", "motivo": item["motivo"], "origem": json.loads(item["origem"]),
                    "linha_transcrita": {"descricao": item["descricao"]}}
        A.N._gravar_json_atomico(raiz / "R1/levantamento.json", {"pendencias": [registro]})
        A.N._gravar_json_atomico(raiz / "_civil/levantamento.json", {"pendencias": []})
        with patch.object(G.CM, "_filtrar", side_effect=lambda t: {"inline_keyboard": t}):
            G.tela_item_decisao(DIG, 1, 0)
        texto, _ = self.msgs[-1]
        self.assertIn("Documento 025 · página 2 · linha 3 · Quadro.xlsx", texto)
        self.assertIn("Confira o saldo", texto)
        self.assertNotIn("/pasta/", texto)
        self.assertNotIn("Valor que calculei", texto)
        self.assertIn(f"op:ini:{DIG}", self.botoes())
        self.assertIn(f"od:r:{DIG}:1:0", self.botoes())
        self.assertFalse(any(b.startswith(("od:m:", "od:a:")) for b in self.botoes()))
        with patch.dict(G.N.ESPERAS):
            G.pedir_texto_decisao(DIG, 1, 0, "r")
            self.assertIn("Quadro.xlsx", self.msgs[-1][0])
            self.assertNotIn("zero na planilha", self.msgs[-1][0])
        with patch.object(G.US, "nome_de", return_value="Teste"):
            self.assertTrue(G.gravar_decisao(DIG, item, 1, "manter"))
            self.assertTrue(G.gravar_decisao(DIG, item, 1, "retirar"))
            self.assertFalse(G.gravar_decisao(DIG, item, 1, "retirar", justificativa="linha duplicada"))
        gravada, = M.estado_obra(DIG)["decisoes"]
        self.assertEqual(gravada["justificativa"], "linha duplicada")
        self.assertTrue(gravada["base_levantamento"])
        _, (original,) = G._decididos(DIG)
        self.assertEqual(G._decisao_atual(original, [gravada]), (gravada, False))
        self.assertEqual(G._decisao_atual(dict(original, base_levantamento="nova"), [gravada]), (None, False))
        self.assertNotIn("base_levantamento", (raiz / "R1/resultado.json").read_text())

    def test_metodo_da_demolicao_exige_codigo_da_revisao_e_justificativa(self):
        origem = {"documento": "025", "linha": "4", "linhas_da_nota": [1, 2, 3, 4]}
        servico = {"id": "demolicao", "descricao": "Demolição de piso cerâmico", "un": "m²",
                   "quant": "12.5", "origens": [origem]}
        metodos = [dict(codigo=cod, mes=MES, fonte="SINAPI", categoria="composicao", un="m2",
                        descricao="Demolição de revestimento cerâmico, " + como)
                   for cod, como in (("131", "manual"), ("132", "mecanizada"))]
        it = {"id": "decisao-1", "valor": 12.5, "descricao": servico["descricao"], "servico": servico,
              "servico_id": servico["id"], "alternativas_sinapi": metodos}
        M.gravar_estado_obra(DIG, {"rev": 1, "modalidade": "retomada_edificacao"})
        resultado = {"decididos": [it], "itens": [servico], "fontes_civis": {"Projeto.pdf": "v1"}}
        A.N._gravar_json_atomico(M.pasta_obra(DIG) / "R1/resultado.json", resultado)
        with (patch.dict(G.N.ESPERAS, clear=True), patch.object(G.US, "nome_de", return_value="Teste"),
              patch.object(G.US, "sem_caixa", return_value=False),
              patch.object(G.US, "nivel_de", return_value="observador") as nivel):
            botao = f"od:sin:{DIG}:1:0:131"
            self.assertFalse(G.US.permitido("observador", botao=botao))
            G.tela_item_decisao(DIG, 1, 0)
            self.assertNotIn(botao, self.botoes())
            G.tratar_botao_orcar("od", f"sin:{DIG}:1:0:131", 1)
            self.assertFalse(G.N.ESPERAS)
            nivel.return_value = "servidor"
            G.tela_item_decisao(DIG, 1, 0)
            self.assertIn(f"od:sin:{DIG}:1:0:131", self.botoes())
            self.assertIn(f"od:sin:{DIG}:1:0:132", self.botoes())
            self.assertFalse(any(b.startswith(("od:m:", "od:a:")) for b in self.botoes()))
            self.assertTrue(G.gravar_decisao(DIG, it, 1, "manter", justificativa="sem código"))
            self.assertTrue(G.gravar_decisao(DIG, it, 1, "manter", codigo_metodo="131"))
            self.assertTrue(G.gravar_decisao(DIG, it, 1, "manter", justificativa="inválido", codigo_metodo="123"))
            for carga in ("1:0:123", "2:0:131", "1:0:131:0"):
                G.tratar_botao_orcar("od", f"sin:{DIG}:{carga}", 1)
            self.assertFalse(G.N.ESPERAS)
            for texto in ("cancelar", "Projeto revisado define o método manual"):
                G.tratar_botao_orcar("od", f"sin:{DIG}:1:0:131", 1)
                self.assertIn("manual", self.msgs[-1][0])
                extra = G.N.ESPERAS.pop(G.N.chat_atual())["extra"]
                G.responder_decisao(extra, texto)
                if texto == "cancelar":
                    self.assertFalse(M.estado_obra(DIG).get("decisoes"))
            dec, = M.estado_obra(DIG)["decisoes"]
            self.assertEqual(dec["codigo_metodo"], "131")
            self.assertIn("SINAPI 131", dec["justificativa"])
            self.assertTrue(dec["base_metodo"])
            G.tratar_botao_orcar("od", f"sin:{DIG}:1:0:132", 1)
            extra = G.N.ESPERAS.pop(G.N.chat_atual())["extra"]
            nivel.return_value = "observador"
            G.responder_decisao(extra, "Método mecanizado no projeto")
            self.assertFalse(G.N.ESPERAS)
            self.assertEqual(M.estado_obra(DIG)["decisoes"], [dec])
            nivel.return_value = "servidor"
            self.acesso.return_value = False
            self.assertTrue(G.gravar_decisao(DIG, it, 1, "manter", justificativa="outro", codigo_metodo="132"))
            self.assertEqual(M.estado_obra(DIG)["decisoes"], [dec])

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
        self.assertTrue(all(e["versao"] == A.N.VERSAO for e in estados))
        self.assertEqual(self.vaga.call_count, 2)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)
        self.assertFalse((A.pasta_fila() / "_local.json").exists())

    def test_aviso_repete_so_se_o_envio_falhou_ou_o_resultado_mudou(self):
        caso = A._candidata(self.pasta)
        with patch.object(A.N, "CHAT_ID", 1), patch.object(A.N, "enviar", side_effect=[None, 10, 11]) as enviar:
            A._gravar(caso, "pendente", motivo="Falta <projeto>")
            self.avisar_real(caso)
            self.avisar_real(caso)
            self.avisar_real(caso)
            self.assertEqual(enviar.call_count, 2)
            self.assertIn("Falta &lt;projeto&gt;", enviar.call_args.args[0])
            self.assertEqual(enviar.call_args.kwargs["chat"], 1)
            A._gravar(caso, "executando")
            self.avisar_real(caso)
            A._gravar(caso, "previa", rev=1, cotacoes=2)
            self.avisar_real(caso)
            self.avisar_real(caso)
            self.assertEqual(enviar.call_count, 3)
            self.assertIn("Prévia R1", enviar.call_args.args[0])

    def test_ciclo_do_servico_avisa_uma_vez_e_a_passagem_local_nao_avisa(self):
        self.quadro.unlink()
        self.avisar.side_effect = self.avisar_real
        with patch.object(A.N, "CHAT_ID", 1), patch.object(A.N, "enviar", return_value=10) as enviar:
            A.ciclo(local=True)
            enviar.assert_not_called()
            for _ in range(3):
                self.assertEqual(A.ciclo(), {"pendente": 1})
            enviar.assert_called_once()

    def test_instrucao_de_licitacao_so_entra_com_remanescente(self):
        self.analise["classificacao"] = A.N.CLASSES_GERCON_ORCAMENTO[-1]
        self.assertFalse(A.demanda_elegivel(self.analise))
        self.demanda.update(peca="orçamento de remanescente", escopo="remanescente")
        self.assertTrue(A.demanda_elegivel(self.analise))
        self.demanda["peca"] = "outra"
        self.assertFalse(A.demanda_elegivel(self.analise))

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

    def test_planilha_de_pendencias_sob_pedido_protege_a_fonte_e_acesso(self):
        original = self.quadro.read_text()
        self.quadro.write_text(original.replace("42", "?") + "\nB;Pintura;=1+2;Garagem;m2;?")
        self.assertEqual(A.ciclo(), {"pendente": 1}, A.registro(DIG))
        self.assertEqual(A.ciclo(), {"pendente": 1})
        self.assertFalse(self.msgs or self.arquivos)
        self.assertNotIn("Garagem", str(A.registro(DIG)))
        G.menu_orcar(DIG)
        botao, = [b for b in self.botoes() if b.startswith("op:medicoes:")]
        self.assertLessEqual(len(botao.encode()), 64)
        self.assertIn("2 linhas pendentes", str(self.msgs[-1]))
        carga = botao.removeprefix("op:")
        enviadas = []

        def conferir(arquivo, legenda):
            self.assertIn(NUM, legenda)
            enviadas.append(arquivo)
            with closing(load_workbook(arquivo)) as wb:
                self.assertEqual(wb.sheetnames, ["Resumo", "Pendências"])
                self.assertEqual(list(wb["Resumo"].values)[-1][1], 2)
                ws = wb["Pendências"]
                self.assertEqual(ws.auto_filter.ref, "A1:M3")
                self.assertEqual(ws["D3"].value, "=1+2")
                self.assertEqual(ws["D3"].data_type, "s")
                self.assertEqual(ws["G3"].value, "Garagem")
                self.assertEqual(ws["K3"].value, self.quadro.name)

        with patch.object(A.N, "enviar_arquivo", side_effect=conferir):
            G.tratar_botao_orcar("op", carga, 1)
            self.assertEqual(len(enviadas), 1)
            self.assertFalse(enviadas[0].exists())
            from sei_planilha_edificacao import relatorio_medicoes

            def revogar_na_montagem(*args):
                planilha = relatorio_medicoes(*args)
                self.acesso.return_value = False
                return planilha

            with patch("sei_planilha_edificacao.relatorio_medicoes", side_effect=revogar_na_montagem) as gerar:
                G.tratar_botao_orcar("op", carga, 1)
                gerar.assert_called_once()
            self.assertFalse(self.acesso.return_value)
            G.tratar_botao_orcar("op", carga, 1)
            self.acesso.return_value = True
            G.tratar_botao_orcar("op", f"medicoes:{DIG}:../erro", 1)
            lev = M.pasta_obra(DIG) / "_civil/levantamento.json"
            anterior = lev.read_text()
            lev.write_text(anterior.replace("Garagem", "Outra obra"))
            G.tratar_botao_orcar("op", carga, 1)
            lev.write_text(anterior)
            self.quadro.write_text(original)
            G.tratar_botao_orcar("op", carga, 1)
        self.assertEqual(len(enviadas), 1)
        self.assertEqual(self.vaga.call_count, 1)
        self.ia.assert_not_called()

    def test_reconfere_uma_unica_vez_leitura_antiga_sem_selo(self):
        self.quadro.write_text(self.quadro.read_text().replace("42", "?"))
        self.assertEqual(A.ciclo(), {"pendente": 1})
        antigo = A.registro(DIG)
        antigo.pop("leitura_conferida")
        antigo.pop("selo_levantamento")
        A.N._gravar_json_atomico(A.pasta_fila() / f"{DIG}.json", antigo)
        self.assertEqual(A.medicoes_para_conferencia(DIG), ("", []))
        self.assertEqual(A.ciclo(local=True), {"pendente": 1})
        self.assertEqual(len(A.medicoes_para_conferencia(DIG)[1]), 1)
        self.assertEqual(A.ciclo(), {"pendente": 1})
        self.assertEqual(self.vaga.call_count, 2)
        self.assertFalse(self.msgs or self.arquivos)
        self.ia.assert_not_called()

    def test_local_sem_transcricao_preserva_a_leitura_e_reagenda(self):
        trabalho = M.pasta_obra(DIG) / "_civil"
        A.N._gravar_json_atomico(trabalho / "levantamento.json", {"anterior": True})
        fonte = self.quadro.with_name("002_Projeto.txt")
        fonte.write_text("Uma página ainda sem transcrição", encoding="utf-8")
        self.quadro.unlink()
        self.dados["documentos"][1] = {"ordem": 2, "titulo": "Projeto", "arquivo": fonte.name}
        self.gravar()
        self.assertEqual(A.ciclo(local=True), {"aguardando": 1}, A.registro(DIG))
        self.assertIn("transcrever", A.registro(DIG)["motivo"])
        self.assertEqual(json.loads((trabalho / "levantamento.json").read_text()), {"anterior": True})
        self.assertFalse(self.msgs or self.arquivos)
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

    def test_previa_parcial_separa_a_medicao_pendente_e_usa_apenas_a_copia_publicada(self):
        self.quadro.write_text(self.quadro.read_text() + "\nB;Pintura;Parede externa;Pátio;m2;?")
        self._montar_previa_civil()
        pasta = M.pasta_obra(DIG)
        resultado = A.previa_vigente(DIG, 1)
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado["total_onerado"], 504)
        self.assertFalse(resultado["comparaveis"])
        self.assertFalse(resultado["vantajoso"])
        codigo, (pendencia,) = A.medicoes_para_conferencia(DIG)
        self.assertEqual(pendencia["linha_transcrita"]["localizacao"], "Pátio")
        from ferramentas.orcamento_gercon import diagnostico
        resumo = diagnostico()
        self.assertEqual(resumo["versao_do_servico"], A.N.VERSAO)
        self.assertEqual(resumo["conferencia_das_previas"], {
            "com_impedimentos": 1, "cotacoes_abertas": 0, "linhas_de_medicao_pendentes": 1})
        self.assertNotIn(DIG, json.dumps(resumo))
        self.assertNotIn(NUM, json.dumps(resumo))
        for papel in ("onerado", "desonerado"):
            with closing(load_workbook(resultado["planilhas"][papel], read_only=True)) as wb:
                registro, = [r for r in wb["DECISÕES"].values if str(r[0]).startswith("levantamento-")]
                self.assertEqual(registro[3], "a decidir")
                self.assertEqual(registro[13], self.quadro.name)
                self.assertEqual(registro[16], "Pátio")
        G.menu_orcar(DIG)
        self.assertIn(f"op:previa:{DIG}:1", self.botoes())
        self.assertIn(f"op:medicoes:{DIG}:{codigo}", self.botoes())
        (pasta / "_civil/levantamento.json").write_text("{}")
        self.assertEqual(A.medicoes_para_conferencia(DIG), (codigo, [pendencia]))
        (pasta / "R1/levantamento.json").write_text("{}")
        self.assertEqual(A.medicoes_para_conferencia(DIG), ("", []))
        resumo = diagnostico()
        self.assertEqual(resumo["conferencia_das_previas"], {})
        self.assertEqual(resumo["elegiveis_por_estado"], {"reconferir": 1})
        G.tratar_botao_orcar("op", f"medicoes:{DIG}:{codigo}", 1)
        self.assertFalse(self.arquivos)

    def test_revisa_uma_vez_o_rascunho_antigo_com_zero_sem_alterar_a_previa_original(self):
        import sei_planilha_edificacao as P

        with patch.object(P, "VERSAO_PLANILHA", None), patch.object(A, "_rascunho_desatualizado", return_value=False):
            self._montar_previa_civil(sem_bdi=True)
        caso = A._candidata(self.pasta)
        pasta = M.pasta_obra(DIG)
        selo = A._selo(DIG, 1, "civil")
        self.assertTrue(A._precisa(caso, A.registro(DIG)))
        self.assertIsNone(A._recuperar(caso, DIG))
        self.assertFalse(A._rascunho_desatualizado(
            {"modalidade": P.MODALIDADE, "comparaveis": True, "total_onerado": 0}))
        self.assertFalse(A._rascunho_desatualizado(
            {"modalidade": P.MODALIDADE, "comparaveis": False, "total_onerado": 40, "total_desonerado": 35}))
        self._montar_previa_civil(sem_bdi=True)
        self.assertEqual(A._selo(DIG, 1, "civil"), selo)
        self.assertIsNone(A.previa_vigente(DIG, 1))
        r = A.previa_vigente(DIG, 2)
        self.assertFalse(r["comparaveis"])
        self.assertEqual(r["versao_planilha"], P.VERSAO_PLANILHA)
        self.assertIn("Onerado: pendente. Desonerado: pendente.",
                      Path(r["justificativa_preco_referencial"]).read_text())
        self.assertFalse(A._precisa(caso, A.registro(DIG)))
        # Uma nova queda durante a baixa reaproveita a revisão atual.
        A._gravar(caso, "executando")
        self.assertEqual(A.ciclo(local=True), {"previa": 1})
        self.assertEqual(A.registro(DIG)["rev"], 2)
        self.assertFalse((pasta / "R3").exists())

    def _montar_previa_civil(self, *, sem_bdi=False):
        catalogo = self.p/"catalogo.sqlite"
        indice = {reg:{"composicao":{"123":[preco,"Pintura interna","m2"]}}
                  for reg,preco in (("onerado",10),("desonerado",9))}
        with patch.object(CE, "_carregar_indice", return_value=indice), patch.object(CE, "_selecionar_edicoes", return_value={"SINAPI":MES}):
            CE.preparar_catalogo(catalogo, [], {"SINAPI":MES})
        taxas = {r:{"mes":MES, "normal":0.2,"reduzido":0.1} for r in ("onerado","desonerado")}
        if sem_bdi:
            taxas = {}
        def insumos(modelos,info):
            self.assertEqual(info["escopo_civil"]["modalidade_bdi"],"GLOBAL")
            return catalogo, {"SINAPI":MES}, taxas, {"mes_planilha":MES,"encargos":{}, "pendencias_edicao":{}}
        with patch.object(G, "_insumos_civis", side_effect=insumos) as preparar:
            self.assertEqual(A.ciclo(), {"previa":1}, A.registro(DIG))
            self.assertEqual(A.ciclo(), {"previa":1})
            self.assertEqual(preparar.call_count, 1)
        self.assertFalse(self.msgs or self.arquivos or self.preparar)
        self.ia.assert_not_called()

    def test_civil_da_analise_ate_as_planilhas(self):
        self._montar_previa_civil()
        self.assertEqual(A.medicoes_para_conferencia(DIG), ("", []))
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
