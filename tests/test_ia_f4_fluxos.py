"""Chamadas de negócio da fase 4 com seleção e executores simulados."""
import inspect
import json
import tempfile
import unittest
from sei_levantamento import norm_rotulo
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sei_bot  # noqa: F401
from jasei import analise as AN, nucleo as N, rotinas as RT
from jasei.ia import piloto
from jasei.unidades import gercon


NUMERO = "26.18.000000001-1"
VOLTA = datetime(2026, 12, 9, 14, 20)
RECUSA = dict(ok=False, motivo="Cota em espera", espera_ate=VOLTA)


def oferta(conta="codex2", fabricante="codex", modelo="sol", id_cli="modelo-ofertado", esforco="high"):
    return dict(ok=True, ident="reserva", conta=conta, fabricante=fabricante, modelo=modelo,
                id_cli=id_cli, esforco=esforco)


class BaseF4(unittest.TestCase):
    def mock(self, objeto, nome, **kwargs):
        return self.enterContext(patch.object(objeto, nome, **kwargs))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pasta = self.base / NUMERO
        self.pasta.mkdir()
        self.mock(N, "BASE", new=self.base)
        self.mock(N, "tarefa", new=N.Tarefa())
        self.mock(N, "evento")
        self.mock(N, "tarefa_interrompida", return_value=False)
        self.mock(RT, "ROTINA", new={"em_curso": False})
        self.enterContext(patch.dict(N.KILL, ativo=False))
        self.ativa = self.mock(piloto, "no_piloto", return_value=True)
        self.decidir = self.mock(piloto, "decidir", side_effect=lambda tarefa, **_: {
            **oferta(), "tarefa": tarefa,
        })
        self.mock(piloto, "preparar_tentativa")
        self.mock(piloto, "liberar")
        self.historico = []
        self.mock(piloto, "concluir", side_effect=lambda d, **_: self.historico.append(dict(d)))
        # A worktree da Parte B também roda antes de receber o contrato da Parte A.
        if "tamanho" not in inspect.signature(piloto.chamada).parameters:
            @contextmanager
            def chamada(tarefa, *, interativo, tamanho=None, restricoes=None):
                d = piloto.decidir(tarefa, interativo=interativo, tamanho=tamanho, restricoes=restricoes)
                try:
                    yield d
                finally:
                    if d["ok"]:
                        piloto.concluir(d)
                        piloto.liberar(d["ident"])

            self.mock(piloto, "chamada", new=chamada)

    def gravar(self, nome, dados):
        p = self.pasta / nome
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dados), encoding="utf-8")
        return p


class FluxosF4(BaseF4):
    def preparar_analise(self):
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "preparar_contexto_relacionados")
        self.mock(AN, "instrucao_de", return_value="Análise do processo")
        self.mock(AN, "aplicar_calculos")
        self.mock(AN, "carimbar_modelo")
        self.legado = self.mock(AN, "escolher_motor", return_value="claude")
        self.mock(AN, "achar_claude", return_value="/claude")
        self.mock(RT, "trava_processo", side_effect=lambda _: nullcontext())
        self.gravar("dados.json", {"documentos": [{"paginas_pdf": "10-14"}]})
        (self.pasta / "documentos").mkdir()
        (self.pasta / "documentos" / "anexo.pdf").write_bytes(b"1234")
        self.mock(AN.AG, "ler_analise", return_value={"pedido": "Pedido"})
        self.mock(AN.AG, "importar", side_effect=lambda *a, **kw: self.gravar("analise.json", {"pedido": "Pedido"}))
        self.ag = self.mock(AN.AG, "rodar", return_value=(0, "", self.pasta))

    def test_contexto_legado_so_depois_de_motor_disponivel(self):
        self.preparar_analise()
        self.ativa.return_value = False
        AN.achar_claude.return_value = None
        self.mock(AN, "aviso_claude_indisponivel", return_value="sem Claude")
        classificar = self.mock(AN, "e_empreendimento")
        self.assertEqual(AN.analisar_processo_agora(NUMERO), (False, "sem Claude"))
        classificar.assert_not_called()
        AN.preparar_contexto_relacionados.assert_not_called()
        self.decidir.assert_not_called()

    def test_claude_avulso_tem_recorte_privado_fora_das_negacoes(self):
        d = oferta("conta2", "claude", "sonnet")
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN, "achar_claude", return_value="claude")
        self.mock(AN.CC, "ler", return_value={"perfis": [{"dir": str(self.base / "conta2")}]})
        documento = self.gravar("correcao.json", {"item": "Corrigir"})

        def rodar(prompt, *_args, **opcoes):
            pedido = AN.CLAUDE_PEDIDO.valor
            area = pedido["area"]
            self.assertFalse(area.resolve().is_relative_to(N.BASE.resolve()))
            self.assertEqual(area.stat().st_mode & 0o777, 0o700)
            cmd = AN.comando_claude(prompt, modelo=opcoes["modelo"])
            self.assertIn(f"Read(/{N.BASE}/**)", ",".join(cmd))
            self.assertTrue((area / "correcao.json").is_file())
            (area / "revisao.json").write_text("{}")
            return 0, ""

        self.mock(AN, "rodar_claude", side_effect=rodar)
        self.assertEqual(AN.executar_arquivos_avulsos(
            NUMERO, "Revise", "revisao", [(documento, documento.name)], ("revisao.json",),
            **AN.opcoes_ia_avulsa(d)), {"revisao.json": "{}"})

    def test_aq_oferece_conta_claude_inativa_no_piloto(self):
        from jasei.ia import catalogo, descoberta

        registro = {"ativo": "conta1"}
        self.mock(AN.CC, "ler", return_value=registro)
        self.mock(AN.CC, "ativo", return_value="conta1")
        self.mock(AN.CC, "_slots", return_value=["conta1", "conta2"])
        self.mock(AN.CC, "ligado", return_value=True)
        self.mock(AN.CC, "limite_real", return_value="")
        self.mock(AN.US, "nivel_de", return_value="admin")
        self.mock(catalogo, "ler", return_value={"modelos": {"sonnet": {"id_cli": "sonnet"}}})
        self.mock(catalogo, "ofertas", return_value=[("conta1", "sonnet"), ("conta2", "sonnet")])
        self.mock(descoberta, "ler_inventario", return_value={})
        self.mock(AN, "MODELOS_APROFUNDAR", new=[])
        self.mock(N, "b", side_effect=lambda texto, callback: (texto, callback))
        enviar = self.mock(N, "enviar")
        AN.escolher_ia_aprofundar("123")
        botoes = enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        pedidos = [AN.pedido_aprofundar("aqm", cb.split(":", 1)[1]) for [(_, cb)] in botoes]
        self.assertEqual([(p["slot"], p["modelo"]) for p in pedidos],
                         [("conta1", "sonnet"), ("conta2", "sonnet")])

    def test_esforco_chega_ao_comando_codex_avulso_e_pensar(self):
        from jasei import pergunte as PG

        d = oferta()
        ag = AN.AG
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(ag, "disponivel", return_value=True)
        self.mock(ag, "_preparar_estado_avulso")
        self.mock(ag, "_tokens_codex", return_value={})
        self.mock(ag, "HOME", new=self.base)
        self.mock(ag, "ler_saida_tarefa", return_value="Resposta")
        self.mock(N, "enviar")
        self.mock(N, "editar")
        self.mock(N, "vez_do_claude", return_value=nullcontext(True))
        self.mock(PG, "_entradas_leitura")
        self.mock(PG, "_cita_oculto", return_value=False)
        (self.base / "normas").mkdir()
        binario = self.base / ".codex/packages/standalone/releases/r/bin/codex"
        binario.parent.mkdir(parents=True)
        binario.touch(mode=0o700)
        popen = self.mock(ag.subprocess, "Popen")
        popen.return_value.returncode = 0
        popen.return_value.poll.return_value = 0
        popen.return_value.communicate.return_value = (None, None)
        self.mock(ag, "classificar", return_value=("ok", ""))
        with patch.dict(ag.CONTAS, {"codex2": {**ag.CONTAS["codex2"], "bin": binario}}):
            caminhos = (
                lambda: AN.executar_arquivos_avulsos(NUMERO, "Revise", "revisao", [], ("revisao.json",),
                                                      **AN.opcoes_ia_avulsa(d)),
                lambda: PG.ler_avulsa("codex2", 1, "Pense", self.pasta, self.base / "consulta",
                                      {}, set(), 1, "Consulta", lambda: True, 0, finalidade="pensar",
                                      modelo_pedido=d["id_cli"], decisao_piloto=d),
            )
            for caminho in caminhos:
                with self.subTest(caminho=caminho):
                    popen.reset_mock()
                    caminho()
                    popen.assert_called_once()
                    argv = popen.call_args.args[0]
                    self.assertTrue('model_reasoning_effort="high"' in argv)

    def test_esforco_chega_ao_comando_claude_do_pensar(self):
        from jasei import pergunte as PG

        self.mock(AN, "achar_claude", return_value="claude")
        rodar = self.mock(PG, "rodar_leitura", return_value={"interrupcao": "antes_de_rodar"})
        d = oferta("conta2", "claude", "sonnet")
        PG.ler_avulsa("conta2", 1, "Pense", self.pasta, self.base / "consulta", {}, set(), 1, "Consulta",
                     lambda: True, 0, finalidade="pensar", modelo_pedido=d["id_cli"], decisao_piloto=d)
        cmd = rodar.call_args.args[0]
        self.assertTrue("--effort" in cmd)
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")

    def test_completa_e_atualizacao_com_oferta_e_espera(self):
        self.preparar_analise()
        for comando, especificacao, tarefa in (
            ("analisar-processo.md", "", "analise"),
            ("atualizar-analise.md", "loteamento", "analise_empreendimento"),
        ):
            with self.subTest(tarefa=tarefa):
                self.gravar("dados.json", {"especificacao": especificacao, "documentos": [{"paginas_pdf": "10-14"}]})
                self.decidir.side_effect = None
                self.decidir.return_value = {**oferta(), "tarefa": tarefa}
                self.assertTrue(AN.analisar_processo_agora(NUMERO, comando=comando, interativo=True)[0])
                self.assertEqual(tarefa, self.decidir.call_args.args[0])
                self.assertTrue(self.decidir.call_args.kwargs["interativo"])
                self.assertEqual(self.decidir.call_args.kwargs["tamanho"], {"arquivos": 1, "bytes": 4, "paginas": 5})
                opcoes = self.ag.call_args.kwargs
                self.assertEqual((opcoes["conta"], opcoes["modelo_pedido"], opcoes["esforco"]),
                                 ("codex2", "modelo-ofertado", "high"))
                self.decidir.return_value = RECUSA
                ok, espera = AN.analisar_processo_agora(NUMERO, comando=comando, interativo=True)
                self.assertFalse(ok)
                self.assertIn("Tente de novo em 09/12, às 14:20", str(espera))
        self.legado.assert_not_called()
        self.assertEqual(self.ag.call_count, 2)

    def test_minuciosa_em_duas_rodadas_com_restricoes(self):
        from test_ia_f5_minuciosa import etapas_simuladas

        self.preparar_analise()
        (self.pasta / "documentos").mkdir(exist_ok=True)
        (self.pasta / "documentos" / "oficio.txt").write_text("O ofício pede a revisão das medições.")
        self.gravar("dados.json", {"documentos": [{"nome": "Ofício (1234567)", "id": 1, "arquivo": "oficio.txt"}]})
        self.mock(RT.sei_unidades, "BASE", new=self.base)
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(AN, "carimbar_arquivo")
        self.enterContext(etapas_simuladas())

        def rodar(numero, area, tarefa, *, avulsa, decisao_piloto, ao_iniciar, **opcoes):
            piloto.iniciar(decisao_piloto)
            ao_iniciar()
            entradas = {nome: arquivo for arquivo, nome in avulsa[1]}
            pendentes = json.loads(entradas["itens_pendentes.json"].read_text())
            if self.ag.call_count == 1:
                item = pendentes["doc/1"]
                N._gravar_json_atomico(area / item["saida"],
                                       {"chave": "doc/1", "evidencia": {"fonte": "processo/documentos/oficio.txt",
                                                                       "localizacao": "página 1"},
                                        "achado": "O ofício pede a revisão das medições."})
                return 1, "limite", area
            self.assertEqual(pendentes, {})
            self.assertIn("doc/1", json.loads(entradas["itens_confirmados.json"].read_text()))
            N._gravar_json_atomico(area / "analise.json", {"pedido": "Pedido", "profundidade": "minuciosa"})
            return 0, "", area

        self.ag.side_effect = rodar
        pedido = dict(conta="codex2", slot="codex2", modelo="modelo-ofertado", esforco="high")
        ok, _ = AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True, pedido_ia=pedido)
        self.assertTrue(ok)
        self.assertEqual([c.args[0] for c in self.decidir.call_args_list], ["minuciosa", "minuciosa"])
        self.assertEqual(self.decidir.call_args.kwargs["restricoes"],
                         {"contas": ["codex2"], "modelos": ["modelo-ofertado"], "esforco": "high"})
        self.assertEqual(self.ag.call_count, 2)

    def test_conta2_fixa_ambiente_modelo_esforco_e_contabilizacao(self):
        self.preparar_analise()
        perfil = self.base / "conta2"
        perfil.mkdir()
        self.mock(AN.CC, "ler", return_value={"ativo": "conta1", "perfis": [
            {"id": "conta1", "dir": str(self.base / "conta1")}, {"id": "conta2", "dir": str(perfil)}]})
        self.mock(piloto, "validar_claude", return_value="")
        usar = self.mock(AN.CC, "usar")
        self.mock(N, "cwd_claude", return_value=self.base)
        self.mock(N, "vez_do_claude", side_effect=lambda *_: nullcontext(True))
        self.mock(N.tarefa_atual(), "proc", new=None)
        consumo = self.mock(AN.Q, "registrar_uso_claude")
        self.decidir.side_effect = None
        self.decidir.return_value = oferta("conta2", "claude", "sonnet")
        popen = self.mock(AN.subprocess, "Popen")
        popen.return_value.returncode = 0

        def executar(**_):
            self.gravar("analise.json", {"pedido": "Pedido"})
            return '{"result":"ok"}', None

        popen.return_value.communicate.side_effect = executar
        self.assertTrue(AN.analisar_processo_agora(NUMERO, interativo=True)[0])
        comando = popen.call_args.args[0]
        self.assertEqual(comando[comando.index("--model") + 1], "modelo-ofertado")
        self.assertEqual(comando[comando.index("--effort") + 1], "high")
        self.assertEqual(popen.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(perfil))
        self.assertEqual(consumo.call_args.kwargs["perfil"], "conta2")
        usar.assert_not_called()
        self.legado.assert_not_called()

    def preparar_avulsos(self):
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "entradas_processo_avulso", return_value=[])
        self.mock(AN, "instrucao_de", return_value="Roteiro do recorte")
        self.mock(AN, "metadados_ia_avulsa", return_value={"motor": "codex2"})
        return self.mock(AN, "executar_arquivos_avulsos")

    def validar_oferta_avulsa(self, executar, tarefa):
        self.assertEqual(self.decidir.call_args.args[0], tarefa)
        params = executar.call_args.kwargs
        self.assertEqual((params["slot"], params["modelo_pedido"], params["esforco"]),
                         ("codex2", "modelo-ofertado", "high"))

    def test_executor_avulso_encaminha_esforco_e_carimba_a_oferta(self):
        d = oferta()
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        recebidos = []

        def executar(pid, numero, finalidade, prompt, entradas, *, modelo_pedido, esforco, decisao_piloto, **_):
            recebidos.append((pid, modelo_pedido, esforco, decisao_piloto))
            return "", {"resultado.json": "{}"}

        self.mock(AN.AG, "executar_tarefa", new=executar)
        self.assertEqual(AN.executar_arquivos_avulsos(NUMERO, "Revise", "revisao", [], ("resultado.json",),
                                                     **AN.opcoes_ia_avulsa(d)), {"resultado.json": "{}"})
        self.assertEqual(recebidos, [("codex2", "modelo-ofertado", "high", d)])
        self.assertEqual(AN.metadados_ia_avulsa(), {
            "conta_ia": "codex2", "modelo_ia": "modelo-ofertado", "esforco_ia": "high",
        })

    def test_medicao_retoma_segunda_passada_sem_publicar_parcial(self):
        executar = self.preparar_avulsos()
        self.mock(AN.sei_unidades, "raiz", return_value=self.base)
        arquivo = self.gravar("medicao.json", {"total": 10})
        validar = self.mock(AN, "_saida_avulsa_valida", return_value=True)
        anterior = "26.18.000000002-1"
        self.mock(AN, "pasta_do_processo", side_effect=lambda n: self.pasta if n == NUMERO else None)
        self.mock(N, "verificar_sessao", return_value=0)
        ler_sei = self.mock(AN.subprocess, "run", return_value=SimpleNamespace(returncode=0))
        self.mock(AN, "arquivo_medicoes", return_value=self.base / "medicoes")
        self.decidir.side_effect = [oferta(), RECUSA, oferta()]
        executar.side_effect = [{arquivo.name: json.dumps({"buscar": [anterior]})},
                                 {arquivo.name: json.dumps({"total": 20})}]
        args = (NUMERO, "conferir-medicao.md", arquivo, Mock())
        self.assertEqual(AN._executar_saida_avulsa(*args), (0, ""))
        self.validar_oferta_avulsa(executar, "medicao")
        self.assertIn("14:20", str(AN.medicoes_anteriores(NUMERO, arquivo, Mock())))
        self.assertEqual(json.loads(arquivo.read_text()), {"total": 10})
        self.assertFalse((self.base / "medicoes").exists())
        tarefa = self.mock(AN, "tarefa_claude")
        self.mock(N, "enviar")
        self.mock(AN, "apta_para_minuta", return_value=True)
        minuta = self.mock(AN, "minuta_da_medicao")
        AN.conferir_medicao("26180000000011")
        AN.responder_medicao("26180000000011")
        self.assertEqual(tarefa.call_count, 2)
        minuta.assert_not_called()
        self.assertEqual(AN._executar_saida_avulsa(*args), (0, ""))
        self.assertEqual(AN.medicoes_anteriores(NUMERO, arquivo, Mock()), "")
        self.assertEqual(self.decidir.call_count, 3)
        self.assertEqual(executar.call_count, 2)
        ler_sei.assert_called_once()
        self.assertIn("2ª passada", validar.call_args.args[2])
        self.assertEqual(json.loads(arquivo.read_text())["total"], 20)

    def test_revisao_valida_remessa_e_preserva_saida_invalida(self):
        executar = self.preparar_avulsos()
        arquivo = self.gravar("revisao.json", {"anterior": True})
        self.mock(AN, "_saida_avulsa_valida", side_effect=lambda dados, *_: bool(dados.get("validada")))
        executar.return_value = {arquivo.name: '{"validada":true,"remessa_chave":"outra"}'}
        args = (NUMERO, "revisar-processo.md", arquivo, None)
        self.assertTrue(AN._executar_saida_avulsa(*args, remessa={"chave": "esta"})[1])
        self.assertEqual(json.loads(arquivo.read_text()), {"anterior": True})
        executar.return_value = {arquivo.name: '{"validada":true}'}
        self.assertTrue(AN._executar_saida_avulsa(*args, remessa={"chave": "esta"})[1])
        self.assertEqual(json.loads(arquivo.read_text()), {"anterior": True})
        executar.return_value = {arquivo.name: '{"validada":true,"remessa_chave":"esta"}'}
        self.assertEqual(AN._executar_saida_avulsa(*args, remessa={"chave": "esta"}), (0, ""))
        self.validar_oferta_avulsa(executar, "revisao")
        self.assertEqual(json.loads(arquivo.read_text())["remessa_chave"], "esta")
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        self.assertIn("Tente de novo em 09/12, às 14:20", str(AN._executar_saida_avulsa(*args)[1]))

    def test_revisao_recorta_correcao_e_documento_da_saida(self):
        import sei_unidades

        executar = self.preparar_avulsos()
        self.mock(sei_unidades, "raiz", return_value=self.base)
        correcao = self.gravar("correcao.json", {"item": "Correção"})
        saida = self.base / "estado" / "saidas" / "despacho.txt"
        saida.parent.mkdir(parents=True)
        saida.write_text("Despacho de saída")
        self.mock(N.modulo_resumo(), "estado_do_processo", return_value={
            "saida": {"arquivo_motivo": str(saida)},
        })
        arquivo = self.pasta / "revisao.json"
        executar.return_value = {arquivo.name: json.dumps({
            "contexto": "saida", "itens": [], "revisado_em": "hoje", "checklist": "",
            "conclusao": "", "recomendacoes": [],
        })}
        self.assertEqual(AN._executar_saida_avulsa(NUMERO, "revisar-processo.md", arquivo, None,
                                                  contexto="saida"), (0, ""))
        entradas = {origem: str(relativo) for origem, relativo, *_ in executar.call_args.args[3]}
        self.assertEqual(entradas, {correcao: "processo/correcao.json", saida: "estado/saidas/despacho.txt"})

    def test_calculos_admite_extracao_e_pre_parecer_usa_conferencia(self):
        executar = self.preparar_avulsos()
        legado = self.mock(AN, "escolher_slot_avulso")
        self.mock(AN, "_cobertura_integral", return_value=True)
        self.mock(AN, "aplicar_calculos", return_value={})
        executar.return_value = {"calculos_entrada.json": json.dumps({"processo": NUMERO, "pranchas": []}),
                                  "pranchas_conferidas.md": ""}
        AN._conferir_calculos_avulsa(NUMERO, self.pasta, None)
        self.validar_oferta_avulsa(executar, "conferencia")
        self.mock(gercon, "_pre_parecer_valido", return_value=True)
        executar.return_value = {"resultado.json": "{}"}
        self.assertEqual(gercon._pre_parecer_avulso(NUMERO, {"minutas": [], "modalidade": ""}, None)["motor"],
                         "codex2")
        self.validar_oferta_avulsa(executar, "conferencia")
        legado.assert_not_called()
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        with self.assertRaisesRegex(AN.EsperaIA, "Tente de novo em 09/12, às 14:20"):
            AN._conferir_calculos_avulsa(NUMERO, self.pasta, None)
        with self.assertRaisesRegex(AN.EsperaIA, "Tente de novo em 09/12, às 14:20"):
            gercon._pre_parecer_avulso(NUMERO, {"minutas": [], "modalidade": ""}, None)

    def test_economica_uma_reserva_um_historico_e_item_fica_na_espera(self):
        self.preparar_analise()
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(AN, "so_triagem", return_value=True)
        self.mock(N, "modulo_resumo", return_value=SimpleNamespace(estado_do_processo=lambda _: {}, ler_json=lambda _: {}))
        self.mock(RT, "trava_processo", return_value=Mock(acquire=Mock(return_value=True)))
        antiga = self.mock(AN, "_escolher_economica")
        fila = self.gravar("fila.json", [{"numero": NUMERO}])
        self.mock(AN, "arq_fila_economica", return_value=fila)
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        AN.analise_economica_proxima()
        self.assertEqual(json.loads(fila.read_text()), [{"numero": NUMERO}])
        self.decidir.reset_mock()
        self.decidir.return_value = {**oferta(), "tarefa": "analise_economica"}
        self.ag.side_effect = lambda *a, **kw: (piloto.iniciar(kw["decisao_piloto"]) or 0, "", self.pasta)
        AN.analise_economica_proxima()
        self.decidir.assert_called_once()
        self.assertEqual(len(self.historico), 1)
        self.assertEqual(self.historico[0]["resultado"], "ok")
        self.assertEqual(json.loads((self.pasta / "analise.json").read_text())["economica"]["conta"], "codex2")
        self.assertEqual(json.loads(fila.read_text()), [])
        antiga.assert_not_called()

    def test_orcamento_mantem_planilha_e_refaz_so_sugestoes(self):
        from sei_levantamento import levantamento

        executar = self.preparar_avulsos()
        executar.return_value = {"sugestoes.json": '{"itens_sugeridos":[]}'}
        self.mock(AN, "acesso_processo_avulso", return_value=True)
        self.mock(gercon, "numero_do_processo", return_value=NUMERO)
        self.mock(gercon, "arquivos_do_projeto", return_value=[self.pasta / "projeto.pdf"])
        self.mock(gercon, "modelos_para_orcar", return_value={"onerado": "modelo"})
        self.mock(gercon, "escopo_do_orcamento", return_value=(None, None, "Escopo"))
        self.mock(gercon, "data_base_atual", return_value={})
        self.mock(gercon, "_precos_por_regime", side_effect=lambda s, _: s)
        self.mock(gercon, "_enviar_orcamento")
        self.mock(N, "Painel", return_value=Mock())
        self.mock(N, "enviar")
        self.mock(N, "enviar_arquivo")
        self.mock(N, "registrar")
        self.mock(gercon.sei_unidades, "BASE", new=self.base)
        pasta_obra = self.base / "orcamento" / "26180000000011"
        pasta_obra.mkdir(parents=True)
        dir_rev = pasta_obra / "R1"
        planilha = dir_rev / "onerado.xlsx"
        estado = {}
        r = {"rev": 1, "planilhas": {"onerado": str(planilha)}}
        lev = levantamento([])

        def montar(*_, **__):
            dir_rev.mkdir()
            planilha.write_bytes(b"planilha")
            (dir_rev / "resultado.json").write_text(json.dumps(r))
            (dir_rev / "levantamento.json").write_text(json.dumps(lev))
            estado["rev"] = 1
            return r

        def preparar(*_):
            (dir_rev / "sugestoes_pedido.json").write_text(json.dumps({"levantamento_dados": lev}))
            return dir_rev / "sugestoes.json"

        montagem = Mock(PAPEIS=("onerado",), estado_obra=Mock(return_value=estado),
                        pasta_obra=Mock(return_value=pasta_obra),
                        montar_orcamento=Mock(side_effect=montar), pedir_sugestoes=Mock(side_effect=preparar),
                        validar_sugestoes=Mock(side_effect=lambda s, *_, **__: s), norm_rotulo=norm_rotulo)
        self.mock(gercon, "_montagem", return_value=montagem)
        self.decidir.side_effect = [RECUSA, oferta()]
        gercon._orcar_projeto("26180000000011")
        self.assertIn("Tente de novo em 09/12, às 14:20", N.Painel.return_value.concluir.call_args.args[0])
        self.assertTrue((dir_rev / "_sugestoes_pendentes.json").exists())
        self.assertTrue(estado["assinatura"])
        executar.assert_not_called()
        gercon._orcar_projeto("26180000000011")
        self.validar_oferta_avulsa(executar, "orcamento")
        self.assertFalse((dir_rev / "_sugestoes_pendentes.json").exists())
        self.assertEqual(planilha.read_bytes(), b"planilha")
        self.assertTrue((dir_rev / "sugestoes.json").exists())
        montagem.montar_orcamento.assert_called_once()
        montagem.revisar.assert_not_called()

    def test_redacao_e_documento_com_oferta_e_espera(self):
        from jasei import documentos, redacao

        executar = self.preparar_avulsos()
        self.mock(redacao.PN, "PASTA_MODELOS", new=self.base / "modelos")
        minuta = {"numero": NUMERO, "status": "rascunho"}
        executar.return_value = {"resultado.json": '{"texto":"Minuta pronta"}'}
        self.assertEqual(redacao._redigir_avulsa(minuta, None)["texto"], "Minuta pronta")
        self.validar_oferta_avulsa(executar, "redacao")
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        with self.assertRaisesRegex(AN.EsperaIA, "Tente de novo em 09/12, às 14:20"):
            redacao._redigir_avulsa(minuta, None)
        self.assertNotIn("texto", minuta)

        self.mock(N, "Painel", return_value=Mock())
        self.mock(N, "modulo_resumo", return_value=Mock(formatar_numero=Mock(return_value=NUMERO)))
        self.mock(N, "em_thread", side_effect=lambda fn, **_: fn())
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(AN.US, "pode_ver_processo", return_value=True)
        self.mock(documentos, "cmd_documento")
        self.gravar("dados.json", {"documentos": [{"ordem": 1, "arquivo": "doc.txt"}]})
        anexos = self.pasta / "documentos"
        anexos.mkdir()
        (anexos / "doc.txt").write_text("doc")
        comandos = self.base / ".claude" / "commands"
        comandos.mkdir(parents=True)
        (comandos / "analisar-documento.md").write_text("Analise o documento")
        executar.return_value = {"001.json": '{"resumo":"Documento conferido"}'}
        acao = documentos.analisar_documento.__wrapped__
        self.decidir.return_value = oferta()
        acao("26180000000011", 1)
        self.validar_oferta_avulsa(executar, "analise")
        publicado = self.pasta / "analises_docs" / "001.json"
        self.assertEqual(json.loads(publicado.read_text())["resumo"], "Documento conferido")
        self.decidir.return_value = RECUSA
        acao("26180000000011", 1)
        self.assertIn("Tente de novo em 09/12, às 14:20", N.Painel.return_value.concluir.call_args.args[0])
        self.assertEqual(json.loads(publicado.read_text())["resumo"], "Documento conferido")

    def test_classificar_novo_mantem_o_pedido_na_espera(self):
        from jasei import processo_novo

        executar = self.preparar_avulsos()
        nid = "pedido"
        arq = self.pasta / "novo.json"
        (self.pasta / "arquivos").mkdir()
        anexo = self.pasta / "arquivos" / "doc.txt"
        anexo.write_text("doc")
        pedido = {"id": nid, "numero": NUMERO, "arquivos": [{"caminho": str(anexo), "arquivo": anexo.name}]}
        comandos = self.base / ".claude" / "commands"
        comandos.mkdir(parents=True)
        (comandos / "classificar-anexos.md").write_text("Classifique os anexos")
        self.mock(processo_novo, "caminho_novo", return_value=arq)
        self.mock(processo_novo, "ler_novo", side_effect=lambda _: json.loads(arq.read_text()))
        self.mock(processo_novo, "gravar_novo", side_effect=lambda p: arq.write_text(json.dumps(p)))
        self.mock(processo_novo, "mostrar_novo")
        legado = self.mock(AN, "escolher_slot_avulso")
        self.mock(N, "Painel", return_value=Mock())
        self.mock(N, "em_thread", side_effect=lambda fn, **_: fn())
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        arq.write_text(json.dumps(pedido))
        executar.return_value = {"novo.json": json.dumps({
            **pedido, "classificacao": [{"tipo_sei": "Ofício", "arquivo": "arquivos/doc.txt"}],
        })}
        processo_novo.classificar_novo.__wrapped__(nid)
        self.validar_oferta_avulsa(executar, "triagem")
        antes = arq.read_text()
        self.assertIn("Ofício", json.loads(antes)["classificacao"][0]["tipo_sei"])
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        processo_novo.classificar_novo.__wrapped__(nid)
        self.assertIn("Tente de novo em 09/12, às 14:20", N.Painel.return_value.concluir.call_args.args[0])
        self.assertEqual(arq.read_text(), antes)
        legado.assert_not_called()

    def test_pensar_passa_modelo_e_grava_turno_pendente_na_recusa(self):
        import sei_unidades
        from jasei import pensar, pergunte

        unidade = sei_unidades.ativa()
        self.mock(AN, "pasta_consulta", return_value=self.base / "consulta")
        self.mock(pensar, "_carregar_para_turno", return_value={"turnos": [], "resumo_antigo": ""})
        self.mock(pensar, "_dados_da_pasta", return_value=None)
        self.mock(pensar, "_aviso_sem_acesso", return_value="")
        self.mock(pensar, "_tem_acesso", return_value=True)
        self.mock(pensar, "montar_instrucao", return_value="Recorte da conversa")
        self.mock(pergunte, "_base_pronta", return_value=(self.pasta, None, {}, set()))
        self.mock(pergunte, "_ocultos_atualizados", return_value=set())
        self.mock(N, "enviar", return_value=1)
        editar = self.mock(N, "editar")
        leitura = self.mock(pergunte, "ler_avulsa", return_value={"resposta": "Resposta"})
        self.mock(pensar, "_gravar_turno")
        self.mock(pergunte, "formatar_resposta", return_value=[])
        guardar = self.mock(pensar, "guardar_pendente")
        args = (1, "26180000000011", "Pergunta", unidade, NUMERO, self.pasta, None, 1, None)
        pensar._responder_turno(*args)
        self.assertEqual(leitura.call_args.args[0], "codex2")
        self.assertEqual(leitura.call_args.kwargs["modelo_pedido"], "modelo-ofertado")
        self.assertEqual(leitura.call_args.kwargs["decisao_piloto"]["esforco"], "high")
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        self.assertFalse(pensar._responder_turno(*args))
        guardar.assert_called_once()
        self.assertEqual(guardar.call_args.kwargs["espera_ate"], VOLTA)
        self.assertIn("Guardei sua mensagem para tentar de novo em 09/12, às 14:20", editar.call_args.args[1])
        leitura.assert_called_once()

    def test_ponto_e_pareceres_com_ofertas_distintas(self):
        import sei_unidades
        from jasei import pensar_modelos, pensar_ponto, pergunte

        unidade = sei_unidades.ativa()
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "pasta_consulta", return_value=self.base / "consulta")
        self.mock(pergunte, "_base_pronta", return_value=(self.base, None, {}, set()))
        argumentos = ("26180000000011", NUMERO, self.pasta, [{"ponto": "Questão"}], None)
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        with self.assertRaisesRegex(AN.EsperaIA, "Tente de novo em 09/12, às 14:20"):
            pensar_ponto._conferir(*argumentos)
        popen = self.mock(pergunte, "rodar_leitura", return_value={
            "codigo": 0, "bruto": "", "custo": 0, "resposta": '{"procede":"sim","motivo":"Confere","correcao_proposta":""}',
        })
        self.mock(AN, "achar_claude", return_value="claude")
        self.mock(AN.Q, "registrar_uso_claude")
        self.mock(N, "registrar")
        self.decidir.return_value = oferta("conta2", "claude", "opus")
        pensar_ponto._conferir(*argumentos)
        comando = popen.call_args.args[0]
        self.assertEqual(comando[comando.index("--model") + 1], "modelo-ofertado")
        self.assertEqual(comando[comando.index("--effort") + 1], "high")
        self.assertEqual(popen.call_args.kwargs["slot_avulso"], "conta2")

        self.mock(pensar_modelos.PJ, "_tem_acesso", return_value=True)
        self.mock(pensar_modelos.PJ, "carregar", return_value={"pontos": [
            {"estado": "aberto", "em": "agora", "ponto": "Questão"},
        ], "turnos": [{"em": "agora", "quem": "pessoa", "texto": "Questão"},
                      {"em": "agora", "quem": "claude", "texto": "Resposta"}]})
        self.mock(pensar_modelos.PJ, "_ler_analise", return_value=({}, None))
        marcar = self.mock(pensar_modelos.PJ, "marcar_ponto")
        self.mock(pensar_modelos.PJ, "_atualizar_ponto")
        self.mock(pensar_modelos, "montar_pacote", return_value="Pacote filtrado")
        self.mock(pensar_modelos, "_ocultos_no_envio", return_value=set())
        self.mock(pensar_modelos, "pode_levantar", return_value=(True, ""))
        self.mock(pensar_modelos, "_contar_consulta")
        self.mock(pensar_modelos, "_gravar_ponto")
        self.mock(pensar_modelos, "_mostrar", return_value=1)
        enviar = self.mock(N, "enviar")
        self.mock(pensar_modelos.catalogo, "ler", return_value={"modelos": {"a": {}, "b": {}, "c": {}}})
        executar = self.mock(AN, "executar_arquivos_avulsos", return_value={
            "parecer.json": '{"procede":"sim","motivo":"Confere"}',
        })
        self.decidir.reset_mock()
        self.decidir.side_effect = [oferta(modelo=m, id_cli=m) for m in ("a", "b", "c")]
        pensar_modelos._ouvir_na_vez(1, unidade, argumentos[0], NUMERO, 1)
        self.assertEqual([c.kwargs["restricoes"]["modelos"] for c in self.decidir.call_args_list],
                         [["a", "b", "c"], ["b", "c"], ["c"]])
        self.assertEqual([c.kwargs["modelo_pedido"] for c in executar.call_args_list], ["a", "b", "c"])
        marcar.assert_called_once()
        self.decidir.side_effect = [RECUSA]
        pensar_modelos._ouvir_na_vez(1, unidade, argumentos[0], NUMERO, 1)
        self.assertIn("Tente de novo em 09/12, às 14:20", enviar.call_args.args[0])
        marcar.assert_called_once()

    def test_pareceres_retomam_resultado_gravado_com_rotulo_de_modelo(self):
        import sei_unidades
        from jasei import pensar as PJ, pensar_modelos as PM

        digitos, unidade = "26180000000011", sei_unidades.ativa()
        agora = datetime.now().isoformat()
        hist = self.gravar("historico.json", {"pontos": [{"estado": "aberto", "em": agora, "ponto": "Questão"}],
                            "turnos": [{"em": agora, "quem": "pessoa", "texto": "Questão"},
                                       {"em": agora, "quem": "claude", "texto": "Resposta"}]})
        self.mock(PJ, "arquivo", return_value=hist)
        self.mock(PJ, "_tem_acesso", return_value=True)
        self.mock(PJ, "_ler_analise", return_value=({}, None))
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(PM, "montar_pacote", return_value="Pacote")
        self.mock(PM, "_ocultos_no_envio", return_value=set())
        self.mock(PM, "pode_levantar", side_effect=[(True, ""), (False, "Limite diário")])
        contar = self.mock(PM, "_contar_consulta")
        self.mock(PM, "_gravar_ponto")
        mostrar = self.mock(PM, "_mostrar", return_value=1)
        self.mock(N, "enviar")
        self.mock(AN.US, "nivel_de", return_value="servidor")
        self.mock(AN.CC, "rotulo_ia", return_value="Slot físico · modelo")
        self.mock(PM.catalogo, "ler", return_value={"modelos": {"a": {}, "b": {}, "c": {}}})
        executar = self.mock(AN, "executar_arquivos_avulsos", return_value={
            "parecer.json": '{"procede":"sim","motivo":"Confere"}',
        })
        a, b, c = [oferta(modelo=m, id_cli=m) for m in ("a", "b", "c")]
        self.decidir.side_effect = [a, RECUSA, b, c]
        PM._ouvir_na_vez(1, unidade, digitos, NUMERO, 1)
        self.assertEqual(mostrar.call_args.args[3][0]["nome"], "a")
        PM._ouvir_na_vez(1, unidade, digitos, NUMERO, 1)
        self.assertEqual([call.kwargs["modelo_pedido"] for call in executar.call_args_list], ["a", "b", "c"])
        self.assertEqual(self.decidir.call_args_list[2].kwargs["restricoes"]["modelos"], ["b", "c"])
        contar.assert_called_once()
        self.assertEqual(PJ.carregar(1, digitos)["pontos"][0]["estado"], "enviado")

    def test_espelho_restringe_conta_e_avisa_na_espera(self):
        self.preparar_analise()
        self.mock(N, "numeros_do_texto", return_value=[NUMERO])
        self.mock(N, "AGY_CONTA", new="codex2")
        self.mock(N, "em_thread", side_effect=lambda fn, **_: fn())
        self.mock(N, "enviar")
        self.mock(N, "Painel", return_value=Mock())
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(RT, "_documentos_da_pasta", return_value=({}, []))
        self.mock(RT, "estado_parcial", return_value="")
        self.mock(N, "modulo_resumo", return_value=Mock(analise_de=Mock(return_value=({}, None))))
        self.mock(AN, "_comparar_espelho", return_value="Comparação")
        AN.cmd_agy(f"/agy {NUMERO}")
        self.assertEqual(self.decidir.call_args.kwargs["restricoes"], {"contas": ["codex2"]})
        args = self.ag.call_args.kwargs
        self.assertEqual((args["conta"], args["modelo_pedido"], args["esforco"]),
                         ("codex2", "modelo-ofertado", "high"))
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        AN.cmd_agy(f"/agy {NUMERO}")
        self.assertIn("Tente de novo em 09/12, às 14:20", N.Painel.return_value.concluir.call_args.args[0])
        self.ag.assert_called_once()

    def test_melhoria_admite_dossie_e_conserva_avaliacao_na_espera(self):
        import zipfile

        arq_zip = self.base / "dossie.zip"
        with zipfile.ZipFile(arq_zip, "w") as z:
            z.writestr("resumo.md", "Resumo simulado")
        self.mock(RT, "PASTA_MELHORIAS", new=self.base / "melhorias")
        self.mock(RT, "gerar_log_estudo", return_value=arq_zip)
        self.mock(RT, "dossie_qualidade", return_value="Qualidade")
        self.mock(RT, "gravar_melhoria")
        self.mock(RT, "enviar_melhorias", return_value=True)
        self.mock(N.tarefa, "ocupar", return_value=True)
        self.mock(N.tarefa, "liberar")
        self.mock(N, "Painel", return_value=Mock())
        self.mock(AN, "instrucao_de", return_value="Proponha melhorias")
        executar = self.mock(AN, "executar_arquivos_avulsos", return_value={
            "sugestoes.json": '{"semana":"2026-W50","resumo":"Pronto","saude":[],"sugestoes":[]}',
        })
        RT.avaliar_agentes(manual=True)
        self.validar_oferta_avulsa(executar, "melhoria")
        publicado, = RT.PASTA_MELHORIAS.glob("*/sugestoes.json")
        self.decidir.side_effect = None
        self.decidir.return_value = RECUSA
        RT.avaliar_agentes(manual=True)
        self.assertIn("Tente de novo em 09/12, às 14:20", N.Painel.return_value.concluir.call_args.args[0])
        self.assertEqual(json.loads(publicado.read_text())["resumo"], "Pronto")
        executar.assert_called_once()

    def test_chave_desligada_nao_consulta_seletor(self):
        self.preparar_analise()
        self.ativa.return_value = False
        self.mock(AN, "rodar_claude", side_effect=lambda *a, **kw: (
            self.gravar("analise.json", {"pedido": "Pedido"}) and 0, ""))
        self.assertTrue(AN.analisar_processo_agora(NUMERO, interativo=True)[0])
        self.legado.assert_called_once()
        self.decidir.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class FilaEconomicaNome20261210(unittest.TestCase):
    def test_fila_antiga_migra_para_nome_com_sublinhado(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from jasei import analise as AN
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "estado").mkdir()
            (Path(d) / "estado" / "fila_economica.json").write_text('[{"numero": "1"}]')
            with mock.patch.object(AN.sei_unidades, "raiz", return_value=Path(d)):
                self.assertEqual("_fila_economica.json", AN.arq_fila_economica().name)
                self.assertEqual([{"numero": "1"}], AN.ler_fila_economica())
                self.assertFalse((Path(d) / "estado" / "fila_economica.json").exists())
