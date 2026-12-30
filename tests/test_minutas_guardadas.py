import json
import sys
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import sei_painel_dados
import sei_unidades as U
from sei_visibilidade import filtro_sem
from sei_texto import so_digitos
from jasei import minutas_guardadas as MG
from jasei import analise as AN, comandos as CM, nucleo as N, redacao as RD, rotinas as RT, usuarios as US
from test_ia_f4_fluxos import BaseF4, NUMERO, oferta

DIG = so_digitos(NUMERO)
OK = dict(cabe_a_unidade=True, motivo="", ja_respondido=False, onde="", problemas=[])


class Guardadas(BaseF4):
    def setUp(self):
        super().setUp()
        self.enterContext(U.usar("GEREST"))
        self.mock(U, "BASE", new=self.base)
        self.mock(N, "ANALISE_ATIVA", new=True)
        self.mock(N, "analise_de_fundo", new=N.Tarefa())
        self.mock(N, "chat_atual", return_value=N.CHAT_ID)
        self.mock(N, "identificacao_processo", side_effect=str)
        self.mock(N, "especificacao_processo", return_value="")
        self.mock(N, "em_thread", side_effect=lambda f, **kw: f())
        self.painel = self.mock(N, "Painel").return_value
        self.enviar = self.mock(N, "enviar")
        self.editar = self.mock(N, "editar")
        self.criar = self.mock(RD, "preparar_no_sei")
        self.orientar = self.mock(RD, "pedir_orientacao")
        self.nivel = self.mock(US, "nivel_de", return_value="admin")
        self.mock(US, "nome_de", return_value="Pessoa")
        self.mock(US, "quem_sou", return_value={"nome": "Maria Silva"})
        self.mock(US, "pode_ver_processo", return_value=True)
        self.mock(CM, "fundo_pausado_ate", return_value=0)
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(N.modulo_resumo(), "pastas_da_caixa", side_effect=lambda: [self.pasta] if U.ativa() == "GEREST" else [])
        self.mock(AN, "entradas_processo_avulso", return_value=[])
        self.mock(AN, "instrucao_de", return_value="Redija")
        self.mock(AN.piloto, "_ler_depois")
        self.mock(MG, "_ADIADAS", new={})
        self.mock(MG, "_FILA", new={"ate": 0.0, "itens": []})
        self.mock(MG.catalogo, "ler_piloto", return_value={"contas": {"codex": {}, "codex2": {}}})
        self.enterContext(patch.dict(sys.modules, sei_historia=SimpleNamespace(para_ia=lambda n: "História pública")))
        self.mock(RD, "ARQ_TIPOS_DOCUMENTO", new=self.gravar("tipos.json", {"tipos": ["Despacho"]}))
        self.reg = dict(numero=NUMERO, em_caixa=True, data_chegada="20/12/2026 12:00")
        self.a = dict(pedido="Informar o prazo", resposta={"tipo_sei": "Despacho"}, profundidade="completa")
        self.gravar("dados.json", self.reg)
        self.gravar("analise.json", self.a)
        self.decidir.side_effect = lambda t, **kw: oferta("codex2" if kw.get("restricoes") else "codex")
        self.saidas = []
        self.executor = AN.executar_arquivos_avulsos
        self.executar = self.mock(AN, "executar_arquivos_avulsos", side_effect=self.ia)

    def ia(self, *args, **kw):
        d = kw["decisao_piloto"]
        AN.USO_MODELO.conta, AN.USO_MODELO.nome = d["conta"], d["id_cli"]
        if d["conta"] == "codex":
            return {"resultado.json": json.dumps({"texto": "Resposta simples."})}
        saida = self.saidas.pop(0) if self.saidas else OK
        if isinstance(saida, Exception):
            raise saida
        return {"resultado.json": json.dumps(saida) if isinstance(saida, dict) else saida}

    def tearDown(self):
        self.criar.assert_not_called()
        self.orientar.assert_not_called()
        self.assertFalse(N.tarefa.ocupada())
        self.assertFalse(N.analise_de_fundo.ocupada())
        super().tearDown()

    def test_elegibilidade(self):
        def aceita(**kw):
            return MG.elegivel(self.pasta, self.reg, dict(self.a, **kw))

        self.assertTrue(aceita())
        self.assertTrue(aceita(resposta={"modelo_id": "despacho"}))
        for mudanca in (dict(profundidade="triagem"), dict(resposta={"motivo": "ciência"}),
                        dict(pedido="Só ciência"), dict(classificacao="Ciência / arquivamento"),
                        dict(documento_gerest={"situacao": "em construção"}),
                        dict(documento_gerest={"situacao": "pronto para assinar"})):
            self.assertFalse(aceita(**mudanca))
        self.assertFalse(MG.elegivel(self.pasta, dict(self.reg, em_caixa=False), self.a))
        with U.usar("GERAAM"):
            self.assertFalse(aceita(resposta={"modelo_id": AN.MODELO_MEDICAO}))
            with patch.object(AN, "e_medicao", return_value=True):
                self.assertFalse(aceita())
        self.gravar("analise.json", dict(self.a, _anterior=True))
        self.assertFalse(aceita())

    def test_pessoa_e_chegada(self):
        m = RD.nova_minuta(DIG, "Despacho", "redigir")
        self.assertIsNone(MG._alvo())
        m.update(status="no_sei", criado_em="2026-12-19T13:00")
        RD.gravar_minuta(m)
        self.assertTrue(MG._alvo())
        m["criado_em"] = "2026-12-21T13:00"
        RD.gravar_minuta(m)
        self.assertIsNone(MG._alvo())

    def test_ordem(self):
        def dia(n):
            return (date.today() + timedelta(days=n)).isoformat()

        def chave(sigla, pessoa="", prioridade="baixa", prazo=""):
            with U.usar(sigla):
                return MG._ordem(dict(self.reg, atribuido_a=pessoa), dict(self.a, prioridade=prioridade, prazo=prazo),
                                 {"nome": "Maria Silva"}, {})
        ordem = [chave("GERAAM", "Maria da Silva"), chave("DIRPPO", prazo=dia(1)),
                 chave("DIRPPO", prazo=dia(2)), chave("DIRPPO", prazo=dia(-1)), chave("DIRPPO", prazo=dia(-900)),
                 chave("DIRPPO", prioridade="alta"),
                 chave("DIRPPO", prioridade="média"), chave("DIRPPO"), chave("GEREST"), chave("GERCON"), chave("GERAAM")]
        self.assertEqual(ordem, sorted(set(ordem)))

    def test_silenciosa_ate_abrir(self):
        self.assertEqual(MG._uma_minuta(), 5)
        m = MG._guardada(DIG, self.pasta)
        self.assertEqual(m["por"], "Já SEI!")
        self.assertEqual(sei_painel_dados._total_minutas(RD.pasta_minutas(), None), 0)
        self.assertEqual(m["conferencia_guardada"]["conta_ia"], "codex2")
        self.assertIsNone(MG._alvo())
        self.assertTrue(all(not c.kwargs["interativo"] for c in self.decidir.call_args_list))
        self.assertEqual(self.decidir.call_args.kwargs["restricoes"], {"contas": ["codex2"]})
        self.enviar.assert_not_called()
        self.editar.assert_not_called()
        RD.cmd_minutas()
        self.assertIn("Nenhuma", self.enviar.call_args.args[0])
        MG.responder(DIG, 7)
        self.assertIn("✅ Conferida por", self.editar.call_args.args[1])
        self.assertEqual(self.executar.call_count, 2)
        self.assertFalse(MG._arquivo(DIG).exists())
        aberta = RD.ler_minuta(m["id"])
        self.assertEqual(aberta["por"], "Pessoa")
        self.assertEqual(sei_painel_dados._total_minutas(RD.pasta_minutas(), None), 1)
        aberta["texto"] = "Texto editado"
        self.assertEqual(MG.linha_conferencia(aberta), "🔎 Não conferida")
        self.assertNotIn("guardada", aberta)
        RD.cmd_minutas()
        self.assertIn(NUMERO, self.enviar.call_args.args[0])

    def test_citado_que_virou_restrito_vence_a_minuta(self):
        MG._uma_minuta()
        m = dict(json.loads(MG._arquivo(DIG).read_text()), texto="Já respondido no 26.18.000000002-2.")
        MG._arquivo(DIG).write_text(json.dumps(m))
        self.assertTrue(MG._guardada(DIG, self.pasta))
        with patch.object(MG, "filtro_restritos", lambda n: filtro_sem({"26180000000022"})):
            self.assertIsNone(MG._guardada(DIG, self.pasta))

    def test_pausa_no_meio_nao_joga_fora_a_redacao(self):
        with patch.object(MG, "_pausada", side_effect=[False, False] + [True] * 9):
            self.assertEqual(MG._uma_minuta(), 5)
        self.assertTrue(MG._arquivo(DIG).exists())

    def test_nao_comeca_perto_da_rotina_e_devolve_o_prazo(self):
        with patch.object(MG.Q, "proxima", return_value=datetime.now() + timedelta(minutes=20)):
            self.assertEqual(MG._uma_minuta(), 60)
        self.executar.assert_not_called()
        antes = N.analise_de_fundo.prazo_claude
        MG._uma_minuta()
        self.assertEqual(N.analise_de_fundo.prazo_claude, antes)

    def test_medicao_e_analise_vencida_nao_passam_pelo_botao_novo(self):
        with patch.object(MG, "_medicao", return_value=True), patch.object(AN, "responder_medicao") as medicao:
            MG.responder(DIG, 3)
            medicao.assert_called_once_with(DIG, 3)
        with patch.object(N.modulo_resumo(), "tem_analise", return_value=False):
            MG.responder(DIG)
        self.assertIn("anl:" + DIG, str(self.enviar.call_args))
        self.executar.assert_not_called()

    def test_troca_e_refaz_no_toque(self):
        MG._uma_minuta()
        velha = MG._guardada(DIG, self.pasta)
        self.gravar("analise.json", dict(self.a, pedido="Outro pedido"))
        MG._uma_minuta()
        nova = MG._guardada(DIG, self.pasta)
        self.assertNotEqual(velha["id"], nova["id"])
        self.assertEqual(len(list(MG._arquivo(DIG).parent.glob("*.json"))), 1)
        self.gravar("dados.json", dict(self.reg, documentos=[{"id": 7}]))
        MG.responder(DIG)
        self.assertIn("O processo mudou", self.enviar.call_args_list[0].args[0])
        self.assertIn("✅ Conferida", self.enviar.call_args.args[0])
        self.assertTrue(all(c.kwargs["interativo"] for c in self.decidir.call_args_list[-2:]))
        self.painel.concluir.assert_called_once()

    def test_corrige_uma_vez_e_mostra_se_persistir(self):
        problema = dict(OK, problemas=["Falta o segundo item"])
        self.saidas = [problema, problema]
        MG.responder(DIG)
        self.assertEqual(self.executar.call_count, 4)
        caso = self.executar.call_args_list[2].kwargs["insumos_json"]["caso.json"]
        self.assertEqual(caso["apontamentos_para_corrigir"], problema["problemas"])
        self.assertIn("⚠️ Veja este ponto: Falta o segundo", self.enviar.call_args.args[0])

    def test_correcao_resolve(self):
        self.saidas = [dict(OK, ja_respondido=True, onde="no despacho"), OK]
        MG.responder(DIG)
        self.assertEqual(self.executar.call_count, 4)
        self.assertIn("✅ Conferida", self.enviar.call_args.args[0])

    def test_indisponivel_ou_json_invalido(self):
        for erro in (ValueError(), "incompleto", {}, dict(OK, ja_respondido=0), dict(OK, problemas="não")):
            self.saidas = [erro]
            m = MG._redigir(NUMERO, self.pasta, self.painel)
            self.assertEqual(MG.linha_conferencia(m), "🔎 Não conferida")

    def sem_objeto(self, *args, **kw):
        AN.USO_MODELO.conta, AN.USO_MODELO.nome = "codex", "gpt"
        return {"resultado.json": json.dumps({"texto": "", "alertas": ["O Prefeito vetou <o projeto>."]})}

    def test_sem_objeto_guarda_o_motivo_e_so_volta_se_o_processo_mudar(self):
        self.executar.side_effect = self.sem_objeto
        self.assertEqual(MG._uma_minuta(), 5)
        self.assertFalse(MG._ADIADAS)
        self.assertFalse(MG.elegivel(self.pasta, self.reg, self.a))
        self.enviar.assert_not_called()
        self.assertIn("vetou &lt;o projeto&gt;", MG.linha_sem_resposta(DIG))
        MG.responder(DIG)
        self.assertEqual(self.executar.call_count, 1)                 # mostra o motivo sem gastar outra chamada
        self.assertIn("vetou", self.enviar.call_args.args[0])
        self.assertEqual(list(RD.pasta_minutas().glob("*.json")), [])
        self.gravar("correcao.json", [{"texto": "Novo dado"}])
        self.assertTrue(MG.elegivel(self.pasta, self.reg, self.a))
        self.assertEqual(MG.linha_sem_resposta(DIG), "")

    def test_sem_objeto_no_pedido_da_pessoa(self):
        self.executar.side_effect = self.sem_objeto
        MG.responder(DIG)
        self.assertIn("vetou", self.enviar.call_args.args[0])
        self.assertTrue(MG._guardada(DIG, self.pasta)["sem_resposta"])

    def test_texto_vazio_sem_motivo_continua_erro(self):
        for extra in ({}, {"html": "<p>outro</p>"}):
            MG._ADIADAS.clear()
            MG._FILA["itens"] = []
            self.executar.side_effect = lambda *a, **k: {"resultado.json": json.dumps({"texto": "", "alertas": [], **extra})}
            MG._uma_minuta()
            self.assertTrue(MG._ADIADAS)
            self.assertFalse(MG._arquivo(DIG).exists())

    def test_motivo_que_cita_processo_agora_restrito_ou_de_evidencia_antiga_nao_vale(self):
        outro = "26.18.000000777-7"
        MG._guardar_motivo(NUMERO, MG.SemResposta(f"Atendido no {outro}.", RD._versao_evidencias(self.pasta)))
        self.assertIn("Atendido", MG.linha_sem_resposta(DIG))
        with patch.object(MG, "filtro_restritos", side_effect=lambda n: filtro_sem({so_digitos(outro)})):
            self.assertEqual(MG.linha_sem_resposta(DIG), "")
        MG._guardar_motivo(NUMERO, MG.SemResposta("Vetado.", "versão de antes"))
        self.assertEqual(MG.linha_sem_resposta(DIG), "")

    def test_redige_com_os_documentos_e_a_historia(self):
        AN.entradas_processo_avulso.return_value = [(self.pasta / "dados.json", MG.RD.Path("processo/dados.json"))]
        MG.responder(DIG)
        redigir, conferir = self.executar.call_args_list
        for chamada in (redigir, conferir):
            self.assertIn("processo/dados.json", [str(e[1]) for e in chamada.args[3]])
        for chamada in (redigir, conferir):
            self.assertEqual(chamada.kwargs["insumos_json"]["caso.json"]["historia"], "História pública")

    def test_processo_sem_analise_nao_segura_a_fila(self):
        outro = self.pasta.parent / "26_18_000000009-9"
        outro.mkdir()
        (outro / "dados.json").write_text(json.dumps(dict(self.reg, numero="26.18.000000009-9", andamentos=[{"x": 1}])))
        AN.pasta_do_processo.side_effect = lambda n: outro if so_digitos(n) == "26180000000099" else self.pasta
        N.modulo_resumo().pastas_da_caixa.side_effect = lambda: [outro, self.pasta] if U.ativa() == "GEREST" else []
        self.assertEqual(MG._uma_minuta(), 5)
        self.assertTrue(MG._arquivo(DIG).exists())
        self.assertEqual(MG._uma_minuta(), 900)

    def test_mudou_durante_a_conferencia(self):
        def executar(*args, **kw):
            if kw["decisao_piloto"]["conta"] == "codex2":
                self.gravar("correcao.json", [{"texto": "Novo dado"}])
            return self.ia(*args, **kw)

        self.executar.side_effect = executar
        MG._uma_minuta()
        self.assertEqual(self.executar.call_count, 2)
        self.assertFalse(MG._arquivo(DIG).exists())
        self.enviar.assert_not_called()

    def test_texto_longo_mantem_conferencia_e_html(self):
        m = MG._redigir(NUMERO, self.pasta, self.painel)
        m["alertas"] = ["<" * 200] * 8
        RD.gravar_minuta(m)
        RD.mostrar_minuta(m["id"])
        texto = self.enviar.call_args.args[0]
        self.assertLessEqual(len(texto), 3800)
        self.assertIn("✅ Conferida", texto)
        self.assertIn(m["texto"], texto)
        self.assertTrue(N._tags_fechadas(texto))

    def test_pausas(self):
        with patch.object(N, "reinicio_pedido", return_value=True):
            self.assertEqual(MG._uma_minuta(), 60)
        with patch.dict(RT.ROTINA, em_curso=True):
            self.assertEqual(MG._uma_minuta(), 60)
        with patch.object(N.tarefa, "ocupada", return_value=True):
            self.assertEqual(MG._uma_minuta(), 60)
        self.executar.assert_not_called()

    def test_sem_outra_conta(self):
        MG.catalogo.ler_piloto.return_value = {"contas": {"codex": {}}}
        self.assertEqual(MG._uma_minuta(), 600)
        self.assertEqual(MG.linha_conferencia(MG._guardada(DIG, self.pasta)), "🔎 Não conferida")
        self.assertEqual(self.executar.call_count, 1)

    def test_executor_recebe_perfil_e_usa_vaga_de_fundo(self):
        chamadas = []

        def simular(conta, numero, finalidade, prompt, entradas, **kw):
            with N.vez_do_claude(lambda: False) as livre:
                arquivos = {nome: p for p, nome in entradas}
                chamadas.append((conta, livre, N.analise_de_fundo in N.CHAMADAS_IA, N.tarefa.ocupada(),
                                 "Fazemos" in arquivos["perfil.md"].read_text(), str(CM.trabalhos_ativos())))
                return "", {"resultado.json": json.dumps(OK if conta == "codex2" else {"texto": "Minuta"})}

        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN.AG, "executar_tarefa", side_effect=simular)
        self.executar.side_effect = self.executor
        self.assertEqual(MG._uma_minuta(), 5)
        self.assertEqual([c[0] for c in chamadas], ["codex", "codex2"])
        for c in chamadas:
            self.assertEqual(c[1:5], (True, True, False, True))
            self.assertIn("minuta de", c[5])
        self.assertNotIn(N.analise_de_fundo, N.CHAMADAS_IA)
        self.enviar.assert_not_called()

    def test_espera_e_adiamento(self):
        with patch.object(MG, "_redigir", side_effect=AN.AG.SlotIndisponivel):
            self.assertEqual(MG._uma_minuta(), 600)
        self.assertFalse(MG._ADIADAS)
        with patch.object(MG, "_redigir", side_effect=ValueError):
            MG._uma_minuta()
        self.assertAlmostEqual(MG._ADIADAS["GEREST", NUMERO] - time.time(), 43200, delta=2)
        self.assertIsNone(MG._alvo())

    def test_botao_so_admin_com_analise(self):
        self.mock(CM, "botoes_mais_acoes", return_value={"inline_keyboard": []})
        self.assertIn("rg:" + DIG, str(CM.botoes_processo(DIG, True)))
        self.assertNotIn("rg:", str(CM.botoes_processo(DIG, False)))
        self.nivel.return_value = "servidor"
        self.assertNotIn("rg:", str(CM.botoes_processo(DIG, True)))
        self.assertFalse(US.permitido("servidor", botao="rg:" + DIG))
        MG.responder(DIG)
        self.executar.assert_not_called()
