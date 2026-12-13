"""Piloto das quatro tarefas, com subprocessos e Telegram simulados."""
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import sei_bot  # noqa: F401
from jasei import analise as AN, antigravity as AG, contas_claude as CC
from jasei import dom as D, nucleo as N, pergunte as PG, pensar as PJ
from jasei.ia import catalogo, cotas, descoberta, historico, piloto, seletor


NUMERO = "26.18.000000001-1"
AGORA = datetime(2026, 12, 8, 14)


class PilotoTests(unittest.TestCase):
    def mock(self, objeto, nome, **kwargs):
        return self.enterContext(patch.object(objeto, nome, **kwargs))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mock(N, "BASE", new=self.base)
        self.mock(N, "evento")
        self.mock(N, "registrar")
        self.mock(N, "enviar", return_value=1)
        self.editar = self.mock(N, "editar")
        self.mock(N, "tarefa_interrompida", return_value=False)
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.enterContext(patch.dict(D.DOM, parar=False, proc=None))
        self.enterContext(patch.object(piloto, "_DEBITOS", {}))
        self.mock(AG, "ligada", return_value=True)
        self.mock(CC, "ligado", return_value=True)
        self.cfg = deepcopy(catalogo.PADRAO)
        self.mock(catalogo, "ler", return_value=self.cfg)
        self.mock(piloto, "contas_com_login", return_value=set(self.cfg["contas"]))  # login tem teste próprio
        self.inventario = self.mock(descoberta, "ler_inventario", return_value={"contas": {}})
        self.leituras = self.mock(cotas, "leituras", return_value={})
        self.prever_custo = historico.custo_previsto
        self.mock(historico, "custo_previsto", return_value={"janela": 0.04, "semana": 0.01})
        self.evento = self.mock(historico, "registrar")
        self.escolher = self.mock(seletor, "escolher")
        self.sonda = self.mock(piloto, "_renovar_sonda")
        self.ofertar("conta2", "sonnet")
        self.pasta = self.base / "processo"
        self.pasta.mkdir()

    def ofertar(self, conta, modelo):
        self.escolher.return_value = dict(ok=True, conta=conta, modelo=modelo,
                                         id_cli=self.cfg["modelos"][modelo]["id_cli"], camada="padrao",
                                         motivo="cabe na cota", descartes={})

    def preparar_contexto(self):
        comandos = self.base / ".claude" / "commands"
        comandos.mkdir(parents=True)
        (comandos / "contexto-relacionados.md").write_text("Resuma o trecho", encoding="utf-8")
        (self.pasta / "dados.json").write_text(json.dumps({"relacionados_sei": [{"processo": NUMERO}]}))
        (self.pasta / "para_analise.txt").write_text("Autos do processo")
        relacionado = self.base / "relacionado"
        relacionado.mkdir()
        (relacionado / "resumo.txt").write_text("Trecho a resumir")
        self.mock(AN, "achar_pasta_relacionada", return_value=relacionado)
        return self.pasta / "relacionados_contexto.md"

    def preparar_pergunta(self):
        self.mock(AN, "pasta_consulta", return_value=self.base)
        self.mock(PG, "_preparar_pergunta", return_value=(self.pasta, "pergunta pronta", {}, set()))
        self.mock(PG.US, "nivel_de", return_value="servidor")
        self.mock(PG.US, "unidades_do_chat", return_value=[])
        self.mock(PG, "_ocultos_atualizados", return_value=set())
        self.enterContext(patch.dict(PG.PERGUNTARAM, {}))

    def test_chave_e_botao_admin(self):
        self.assertFalse(piloto.ligado())
        self.assertCountEqual(piloto.tarefas(), catalogo.PADRAO["tarefas"])
        self.assertIn("minuciosa", piloto.tarefas())  # fase 4: todas as tarefas
        nivel = self.mock(PG.US, "nivel_de", return_value="servidor")
        tela = self.mock(CC, "tela")
        CC.tratar_botao("piloto", 7)
        self.assertFalse(piloto.ligado())
        tela.assert_not_called()
        nivel.return_value = "admin"
        CC.tratar_botao("piloto", 7)
        self.assertTrue(piloto.no_piloto("triagem"))
        arq = self.base / "estado" / "ia_piloto.json"
        self.assertTrue(json.loads(arq.read_text())["ligado"])
        CC.tratar_botao("piloto", 7)
        self.assertFalse(piloto.ligado())

    def test_tela_exibe_rotulo_e_callback_so_para_admin(self):
        self.mock(CC, "ler", return_value={"ativo": "conta1", "perfis": [
            {"id": "conta1", "dir": str(self.base / "perfil1")}]})
        self.mock(CC, "identidade", return_value={})
        self.mock(AG, "identidade", return_value={})
        self.mock(CC, "arq_aviso_ia", return_value=None)
        nivel = self.mock(PG.US, "nivel_de", return_value="admin")

        for ligado, rotulo in ((False, "❌"), (True, "✅")):
            with self.subTest(ligado=ligado):
                piloto.ligar(ligado)
                CC.tela()
                botoes = N.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
                self.assertIn([N.b(f"🎠 Carrossel {rotulo}", "ccl:piloto")], botoes)
        nivel.return_value = "servidor"
        CC.tela()
        botoes = N.enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertFalse(any(b["callback_data"] == "ccl:piloto" for linha in botoes for b in linha))

    def test_desligado_preserva_as_quatro_rotas(self):
        self.mock(AN, "_lote_individual", return_value=False)
        self.mock(AN, "instrucao_de", return_value="triagem em lote")
        self.mock(AN, "carimbar_lote")
        claude = self.mock(AN, "rodar_claude", return_value=(0, ""))
        AN._executar_lote("triagem", "", [(NUMERO, self.pasta)], None, lambda: True)
        self.assertIn("lote_noite", claude.call_args.kwargs)
        self.preparar_contexto()
        AN.preparar_contexto_relacionados(self.pasta)
        self.assertEqual(claude.call_args.kwargs["modelo"], "sonnet")
        dom = self.mock(D, "_dom_claude", return_value=(True, "diário"))
        self.assertEqual(D.dom_claude("instrução", "texto"), (True, "diário"))
        dom.assert_called_once_with("instrução", "texto", None, None, chat=None)
        self.preparar_pergunta()
        legado = self.mock(AN, "escolher_slot_avulso", return_value="agy")
        leitura = self.mock(PG, "ler_avulsa", return_value={"interrupcao": "antes_de_rodar"})
        PG._responder_ja_sei("pergunta")
        legado.assert_called_once()
        self.assertEqual(leitura.call_args.args[0], "agy")
        self.assertNotIn("modelo_pedido", leitura.call_args.kwargs)
        self.escolher.assert_not_called()

    def test_triagem_passa_modelo_e_pula_processo_ja_gravado(self):
        piloto.ligar(True)
        self.cfg["modelos"]["sonnet"]["id_cli"] = "sonnet-explicito"
        self.ofertar("conta2", "sonnet")
        chamada = self.mock(AN, "analisar_processo_agora", return_value=(True, ""))
        legado = self.mock(AN, "_lote_individual")
        pronta = self.base / "pronta"
        pronta.mkdir()
        (pronta / "analise.json").write_text("{}")
        self.assertEqual(AN._executar_lote("triagem", "", [("pronta", pronta), (NUMERO, self.pasta)],
                                          None, lambda: True), (0, ""))
        chamada.assert_called_once()
        pedido = chamada.call_args.kwargs["pedido_ia"]
        self.assertEqual(pedido, dict(conta="claude", slot="conta2", modelo="sonnet-explicito", esforco=None))
        self.assertNotIn("so_gemini", chamada.call_args.kwargs)
        legado.assert_not_called()

    def test_esperas_sem_rodizio_e_aviso_com_hora(self):
        piloto.ligar(True)
        self.escolher.return_value = dict(ok=False, espera_ate=AGORA, motivo="Sem oferta agora.")
        legado = self.mock(AN, "_lote_individual")
        chamada = self.mock(AN, "analisar_processo_agora")
        codigo, _ = AN._executar_lote("triagem", "", [(NUMERO, self.pasta)], None, lambda: True)
        self.assertEqual(codigo, 1)
        legado.assert_not_called()
        chamada.assert_not_called()
        self.preparar_pergunta()
        slot_antigo = self.mock(AN, "escolher_slot_avulso")
        leitura = self.mock(PG, "ler_avulsa")
        PG._responder_ja_sei("pergunta")
        slot_antigo.assert_not_called()
        leitura.assert_not_called()
        self.editar.assert_called_once_with(1, "Este pedido precisa esperar.\nTente de novo em 08/12, às 14:00.", html=False)
        self.assertTrue(self.escolher.call_args.kwargs["interativo"])
        self.evento.assert_not_called()

    def test_conta2_monta_ambiente_e_contabiliza_sem_trocar_ativa(self):
        perfil = self.base / "perfil2"
        perfil.mkdir()
        self.leituras.return_value = {"conta2": {
            "valida": True, "janela": .10, "semana": .10, "lido_em": datetime.now(),
        }}
        self.mock(CC, "ler", return_value={"ativo": "conta1", "perfis": [
            {"id": "conta1", "dir": str(self.base / "perfil1")}, {"id": "conta2", "dir": str(perfil)}]})
        usar = self.mock(CC, "usar")
        self.mock(AN, "achar_claude", return_value="claude-falso")
        self.mock(N, "cwd_claude", return_value=self.base)
        self.mock(N, "vez_do_claude", side_effect=lambda *_: nullcontext(True))
        self.mock(AN.Q, "cota_permite", return_value=(True, ""))
        registrar = self.mock(AN.Q, "registrar_uso_claude")
        processo = self.mock(AN.subprocess, "Popen")
        processo.return_value.returncode = 0
        processo.return_value.communicate.return_value = ('{"result":"ok"}', None)
        tarefa = N.tarefa_atual()
        with patch.object(tarefa, "proc", None), patch.dict(os.environ, CLAUDE_CONFIG_DIR="/outro"):
            with piloto.chamada("triagem", interativo=False) as d:
                with AN.usar_claude_pedido({"slot": "conta2", "piloto": d}):
                    self.assertEqual(AN.rodar_claude("Triagem", tipo="triagem", modelo=d["id_cli"])[0], 0)
                    d["resultado"] = "ok"
        cmd = processo.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(processo.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(perfil))
        self.assertEqual(registrar.call_args.kwargs["perfil"], "conta2")
        usar.assert_not_called()
        self.assertEqual(CC.ativo(), "conta1")
        processo.reset_mock()
        perfil.rmdir()
        with piloto.chamada("triagem", interativo=False) as d:
            with AN.usar_claude_pedido({"slot": "conta2", "piloto": d}):
                self.assertEqual(AN.rodar_claude("Triagem", tipo="triagem")[0], -3)
        processo.assert_not_called()
        self.assertEqual(self.evento.call_count, 1)

    def test_contexto_modelo_explicito_e_saida_invalida_preserva_anterior(self):
        piloto.ligar(True)
        self.ofertar("agy", "neon")
        destino = self.preparar_contexto()
        destino.write_text("contexto anterior")
        os.utime(destino, (1, 1))
        avulsa = self.mock(AN, "executar_arquivos_avulsos", return_value={destino.name: "sem o número"})
        AN.preparar_contexto_relacionados(self.pasta)
        self.assertEqual(destino.read_text(), "contexto anterior")
        self.assertEqual(avulsa.call_args.kwargs["slot"], "agy")
        self.assertEqual(avulsa.call_args.kwargs["modelo_pedido"], self.cfg["modelos"]["neon"]["id_cli"])
        self.assertEqual(avulsa.call_args.kwargs["insumos_json"]["relacionados.json"][0]["processo"], NUMERO)
        avulsa.return_value = {destino.name: f"{NUMERO} contexto novo"}
        AN.preparar_contexto_relacionados(self.pasta)
        self.assertEqual(destino.read_text(), f"{NUMERO} contexto novo")

    def test_avulso_ag_encaminha_modelo_com_prioridade(self):
        rodar = self.mock(AG, "rodar", return_value=(0, "resposta", None))
        resposta, _ = AG.executar_tarefa("agy", NUMERO, "pergunta", "instrução", [], texto_final=True,
                                         modelo_pedido="escolhido", modelo_configurado="legado")
        self.assertEqual(resposta, "resposta")
        self.assertEqual(rodar.call_args.kwargs["modelo_pedido"], "escolhido")
        self.assertEqual(rodar.call_args.kwargs["modelo_configurado"], "legado")

    def test_dom_ag_texto_prazo_parada_e_domteste(self):
        piloto.ligar(True)
        self.ofertar("agy", "neon")

        def executar(conta, numero, tarefa, instrucao, entradas, **opcoes):
            self.assertEqual((conta, tarefa), ("agy", "dom"))
            self.assertEqual(entradas[0][0].read_text(), "texto da parte")
            self.assertTrue(opcoes["texto_final"])
            self.assertEqual(opcoes["modelo_pedido"], self.cfg["modelos"]["neon"]["id_cli"])
            self.assertEqual(opcoes["timeout_s"], N.DOM_TIMEOUT_MIN * 60)
            self.assertFalse(opcoes["parar_extra"]())
            piloto.iniciar(opcoes["decisao_piloto"])
            return "resposta", {}

        executar_ag = self.mock(AG, "executar_tarefa", side_effect=executar)
        vaga = self.mock(N, "vez_do_claude")
        self.assertEqual(D.dom_claude("instrução", "texto da parte", chat=0), (True, "resposta"))
        self.assertFalse(self.escolher.call_args.kwargs["interativo"])
        vaga.assert_not_called()
        claude = self.mock(D, "_dom_claude", return_value=(True, "teste"))
        self.escolher.return_value = {"ok": False, "motivo": "sem oferta na camada", "espera_ate": None}
        ok, aviso = D.dom_claude("instrução", "texto", modelo="haiku")
        self.assertFalse(ok)
        self.assertIn("Sem oferta autorizada para o modelo haiku", aviso)
        self.assertFalse(self.escolher.call_args.kwargs["ofertas"])
        claude.assert_not_called()
        piloto.ligar(False)
        self.assertEqual(D.dom_claude("instrução", "texto", modelo="haiku"), (True, "teste"))
        claude.assert_called_once_with("instrução", "texto", "haiku", None, chat=None)
        self.assertEqual(self.escolher.call_count, 2)
        executar_ag.assert_called_once()

    def test_pergunte_usa_modelo_no_comando_e_nao_tenta_outro_slot(self):
        piloto.ligar(True)
        self.preparar_pergunta()
        self.mock(AN, "achar_claude", return_value="claude-falso")
        self.mock(PG, "negacoes_leitura", return_value=[])
        self.mock(PG.Q, "registrar_uso_claude")
        antigo = self.mock(AN, "executar_avulsa")
        escolher = self.mock(AN, "escolher_slot_avulso")
        rodar = self.mock(PG, "rodar_leitura", return_value={
            "resposta": "", "codigo": 1, "bruto": "sem resposta", "custo": None})
        PG._responder_ja_sei("pergunta")
        cmd = rodar.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")
        self.assertIn("--no-session-persistence", cmd)
        self.assertIn("Não consegui responder", self.editar.call_args.args[1])
        escolher.assert_not_called()
        antigo.assert_not_called()

    def test_pergunta_sobe_para_ponta_quando_cita_processo_judicial_visivel(self):
        piloto.ligar(True)
        self.preparar_pergunta()
        (self.pasta / "analise.json").write_text('{"prioridade_motivo": "decisao_prazo"}')
        self.escolher.return_value = {"ok": False, "motivo": "sem oferta", "espera_ate": None}
        atuais = {"GEREST": {NUMERO: self.pasta}}
        for ocultos, camada in ((set(), "ponta"), ({NUMERO.replace(".", "").replace("-", "")}, "padrao")):
            with self.subTest(camada=camada):
                PG._preparar_pergunta.return_value = self.pasta, "pergunta pronta", atuais, ocultos
                PG._responder_ja_sei(f"Qual o prazo do processo {NUMERO}?")
                cfg = self.escolher.call_args.kwargs["cfg"]
                self.assertEqual(cfg["tarefas"]["pergunta"], camada)
        self.assertEqual(self.cfg["tarefas"]["pergunta"], "padrao")

    def test_pensar_usa_leitura_sem_decisao_do_piloto(self):
        # 2026-12-09 (dono): a leitura sem decisão é o contrato do Pensar Junto com a chave desligada.
        piloto.ligar(False)
        self.mock(PJ, "_carregar_para_turno", return_value={"turnos": []})
        self.mock(PJ, "_dados_da_pasta", return_value=None)
        self.mock(PJ, "para_prompt", return_value="")
        self.mock(PJ, "_aviso_sem_acesso", return_value="")
        self.mock(AN, "pasta_consulta", return_value=self.base)
        self.mock(PG, "_base_pronta", return_value=(self.pasta, None, {}, set()))
        leitura = self.mock(PG, "ler_avulsa", return_value={"interrupcao": "antes_de_rodar"})
        PJ._responder_turno(1, "26180000000011", "pergunta", "GERCON", NUMERO,
                            self.pasta, "conta1", 0.01, None)
        self.assertEqual(leitura.call_args.kwargs["finalidade"], "pensar")
        self.assertNotIn("modelo_pedido", leitura.call_args.kwargs)
        self.assertNotIn("decisao_piloto", leitura.call_args.kwargs)
        self.escolher.assert_not_called()

    def test_historico_medidas_erro_e_ausencia_de_tentativa(self):
        antes = {"janela": 0.10, "semana": 0.20}
        depois = {"janela": 0.12, "semana": 0.21}
        # fase 4: decidir lê duas vezes (antes e depois da sonda)
        observado = {**depois, "lido_em": AGORA + timedelta(seconds=1)}
        self.leituras.side_effect = [{"conta2": m} for m in ({}, {}, antes, observado, {}, {}, antes, {}, {}, {}, antes)]
        with piloto.chamada("triagem", interativo=False, agora=AGORA) as d:
            d["resultado"] = "ok"
        evento = self.evento.call_args.args[0]
        esperado = dict(tarefa="triagem", conta="conta2", modelo="sonnet", id_cli="sonnet",
                        capacidade=1.0, resultado="ok", antes=antes, depois=depois, virada=False)
        self.assertEqual({k: evento.get(k) for k in esperado}, esperado)
        with self.assertRaises(RuntimeError):
            with piloto.chamada("triagem", interativo=False) as d:
                piloto.iniciar(d)
                raise RuntimeError("falhou")
        self.assertEqual(self.evento.call_args.args[0]["resultado"], "erro")
        self.assertEqual(self.evento.call_args.args[0]["depois"], {})
        self.assertEqual(piloto._RESERVAS, {})
        with piloto.chamada("triagem", interativo=False):
            pass
        self.assertEqual(self.evento.call_count, 2)

    def test_reservas_concorrentes_e_inventario_real(self):
        self.leituras.return_value = {"conta2": {}, "agy": {}}
        AG.ligada.return_value = False
        inventario = {"contas": {"conta2": {"modelos": ["sonnet"]}}}
        self.inventario.return_value = inventario
        barreira = Barrier(3)

        def decidir():
            d = piloto.decidir("triagem", interativo=False, agora=AGORA)
            try:
                barreira.wait(timeout=5)
                barreira.wait(timeout=5)
            finally:
                piloto.liberar(d["ident"])
            return d["ident"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            futuros = [executor.submit(decidir) for _ in range(2)]
            barreira.wait(timeout=5)
            try:
                self.assertEqual(piloto._RESERVAS, {"conta2": {"janela": 0.08, "semana": 0.02}})
                kwargs = self.escolher.call_args.kwargs
                self.assertEqual(kwargs["reservas"], {"conta2": {"janela": 0.04, "semana": 0.01}})
                self.assertEqual(set(kwargs["leituras"]), {("claude", "conta2", "")})
                self.assertIs(kwargs["inventario"], inventario)
            finally:
                barreira.wait(timeout=5)
            self.assertEqual(len({f.result() for f in futuros}), 2)
        self.assertEqual(piloto._RESERVAS, {})

    def test_consulta_reutiliza_seletor_sem_reservar_e_admissao_revalida(self):
        tamanho = {"arquivos": 25, "bytes": 350}
        d = piloto.consultar("minuciosa", interativo=False, agora=AGORA, tamanho=tamanho)
        self.assertTrue(d["ok"])
        self.assertNotIn("ident", d)
        self.assertEqual(piloto._POR_IDENT, {})
        self.assertEqual(piloto._RESERVAS, {})
        self.assertEqual(piloto._GRUPOS_VERIFICADOS, set())
        self.escolher.return_value = dict(ok=False, espera_ate=AGORA, motivo="Cota mudou")
        with piloto.chamada("minuciosa", interativo=False, agora=AGORA, tamanho=tamanho) as atual:
            self.assertFalse(atual["ok"])
        self.assertEqual(self.escolher.call_count, 2)
        self.evento.assert_not_called()

    def test_porte_conta_apenas_as_fontes_e_preserva_imagem_original(self):
        docs = self.pasta / "documentos"
        docs.mkdir()
        fontes = {"001.txt": b"oficio", "002.png": b"original", "03_img_p1.png": b"outro"}
        derivados = ("001_img_p1.png", "001_img_p1_q4.png", ".001_img_p1_q2.tmp.png", "002_dwg_p10.png",
                     "002_dwg.txt", "_cad.txt", "_imagens.json", "1000_img_p1.png")
        for nome, dados in fontes.items():
            (docs / nome).write_bytes(dados)
        for nome in derivados:
            (docs / nome).write_bytes(b"imagem derivada" * 100)
        self.assertEqual(AN.porte_ia(self.pasta), {"arquivos": 3, "bytes": sum(map(len, fontes.values()))})

    def test_estimador_nao_aprende_zero_na_semana_arredondada(self):
        amostra = {"modelo": "sonnet", "tarefa": "triagem", "resultado": "ok", "capacidade": 1.0,
                   "antes": {"janela": 0.1, "semana": 0.2}, "depois": {"janela": 0.12, "semana": 0.2}}
        self.mock(historico, "ler", return_value=[amostra] * 20)
        previsto = self.prever_custo("sonnet", "triagem", "conta2", 1.0)
        self.assertEqual(previsto, {"janela": 0.02, "semana": 0.008})

    def test_debito_estima_ate_uma_leitura_nova(self):
        leitura = {"janela": 0.1, "semana": 0.2, "valida": True,
                   "lido_em": datetime.now() - timedelta(minutes=1), "semana_vira": None, "janela_vira": None}
        self.leituras.return_value = {"conta2": leitura}
        with piloto.chamada("triagem", interativo=False) as d:
            d["resultado"] = "ok"
        self.assertEqual(self.evento.call_args.args[0]["depois"], {})
        d = piloto.decidir("triagem", interativo=False)
        piloto.liberar(d["ident"])
        medido = self.escolher.call_args.kwargs["leituras"][("claude", "conta2", "")]
        self.assertAlmostEqual(medido["janela"], 0.14)
        self.assertAlmostEqual(medido["semana"], 0.21)
        leitura["lido_em"] = datetime.now() + timedelta(seconds=1)
        d = piloto.decidir("triagem", interativo=False)
        piloto.liberar(d["ident"])
        self.assertEqual(self.escolher.call_args.kwargs["leituras"][("claude", "conta2", "")],
                         {**leitura, "conta": "conta2"})

    def test_virada_com_cache_repetido(self):
        leitura = dict(janela=0.3, semana=0.4, lido_em=AGORA, janela_vira=AGORA + timedelta(minutes=1))
        medidas = cotas.medidas_da_chamada(leitura, leitura, AGORA, AGORA + timedelta(minutes=2))
        self.assertTrue(medidas["virada"])
        self.assertEqual(medidas["depois"], {})
