import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from jasei import analise as AN, antigravity as AG, redacao as RD
from jasei.unidades import gercon as G


NUMERO = "26.18.000000001-1"
DIGITOS = "26180000000011"


class ServicosAvulsos(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pasta = self.raiz / "caixa" / "2026-12-07" / DIGITOS
        self.pasta.mkdir(parents=True)
        self.gravar(self.pasta / "dados.json", {"numero": NUMERO, "documentos": []})
        self.rev = self.raiz / "minutas" / "orcamento" / DIGITOS / "R1"
        self.rev.mkdir(parents=True)
        self.gravar(self.rev / "sugestoes_pedido.json", {})
        self.minuta = {"id": DIGITOS + "_1", "numero": NUMERO, "texto": "Texto anterior", "versoes": []}
        self.minuta_arq = self.raiz / "minutas" / (self.minuta["id"] + ".json")
        self.gravar(self.minuta_arq, self.minuta)
        self.pre_arq = self.raiz / "minutas" / "licitacao" / (DIGITOS + "_preparecer.json")
        self.pre_arq.parent.mkdir()
        self.calc_arq = self.pasta / "calculos_entrada.json"
        self.orc_arq = self.rev / "sugestoes.json"
        for arq in (self.pre_arq, self.calc_arq, self.orc_arq):
            self.gravar(arq, {"anterior": True})

        self.mock(AN.N, "BASE", self.raiz)
        self.mock(AN.sei_unidades, "BASE", self.raiz)
        self.mock(RD.PN, "PASTA_MODELOS", self.raiz / "modelos")
        self.mock(AN.N, "CHAT_ID", AN.N.chat_atual())
        self.mock(AN.FP, "pedir", side_effect=lambda _, f, *a, processos, chave, permissao, **k: f(*a, **k))
        self.mock(AN.sei_unidades, "raiz", return_value=self.raiz)
        self.mock(AN.N, "tarefa", Mock(parar=False, ocupada=Mock(return_value=False)))
        self.mock(AN.N, "tarefa_interrompida", return_value=False)
        self.mock(AN.N, "Painel")
        self.mock(AN.N, "enviar")
        self.mock(AN.N, "em_thread", side_effect=lambda f, **_: f())
        self.mock(AN.N, "modulo_resumo", return_value=Mock(formatar_numero=lambda _: NUMERO))
        self.mock(AN, "pasta_do_processo", return_value=self.pasta)
        self.mock(AN, "inspecionar_coletas", return_value=(set(), set()))
        self.mock(AN.US, "pode_ver_processo", return_value=True)
        self.mock(AN, "instrucao_de", side_effect=lambda comando, *a, **k: comando)
        self.mock(AN, "aplicar_calculos", return_value={})
        self.mock(AN.CM, "modulo_conferencia", return_value=Mock(pranchas_faltando=lambda *a, **k: []))
        self.mock(AN.Q, "custo_previsto", return_value=0.1)
        self.mock(AN.CC, "atualizar_gemini")
        self.mock(AN.CC, "ativo", return_value="conta1")
        self.ordem = self.mock(AN.CC, "ordem", return_value=[
            {"pid": "conta1", "pode": False}, {"pid": "agy", "pode": True},
            {"pid": "codex2", "pode": True}, {"pid": "agy2", "pode": True},
        ])
        self.claude = self.mock(AN, "rodar_claude")
        self.mock(AG, "modelo", return_value="modelo-teste")
        self.executor = self.mock(AG, "executar_tarefa", side_effect=self.responder)
        self.mock(G, "ler_pacote", return_value={})
        montagem = self.mock(G, "_montagem").return_value
        montagem.pedir_sugestoes.return_value = self.orc_arq
        montagem.validar_sugestoes.side_effect = lambda sug, _: sug
        self.mock(G, "_precos_por_regime", side_effect=lambda sug, _: sug)
        self.oferta_orcamento = {"conta": "agy", "id_cli": "modelo-teste", "fabricante": "gemini"}
        admitir = AN.admitir_ia
        self.mock(AN, "admitir_ia", side_effect=lambda tarefa, **k: (
            nullcontext(self.oferta_orcamento) if tarefa == "orcamento" else admitir(tarefa, **k)))
        self.servicos = (
            ("minuta", self.minuta_arq, self.redigir, "redacao"),
            ("cálculos", self.calc_arq, self.conferir, "conferencia"),
            ("orçamento", self.orc_arq, lambda: G.sugestoes_do_claude(self.rev, {}), "orcamento"),
            ("pré-parecer", self.pre_arq, lambda: G.pre_parecer(DIGITOS), "conferencia"),
        )

    def mock(self, obj, nome, *args, **kwargs):
        return self.enterContext(patch.object(obj, nome, *args, **kwargs))

    def gravar(self, arq, dados):
        arq.write_text(json.dumps(dados), encoding="utf-8")

    def redigir(self):
        RD.processar_minuta(self.minuta["id"], "Redigir", depois=Mock())

    def conferir(self):
        AN.tarefa_claude("Conferir", "🧮", NUMERO, "conferir-calculos.md", "calculos_entrada.json", Mock())

    def responder(self, slot, numero, finalidade, prompt, entradas, *, saidas, **kwargs):
        self.assertTrue(kwargs["troca_so_antes"])
        self.assertTrue(kwargs["acesso_ok"]())
        payload = {
            "redigir-documento.md": {"texto": "Texto novo", "status": "no_sei", "id": "alterado"},
            "conferir-calculos.md": {"processo": NUMERO, "abrangencia_pranchas": "integral", "pranchas": []},
            "orcar-projeto.md": {"itens_sugeridos": []},
            "pre-parecer.md": {"itens": [{"exigencia": "Projeto", "situacao": "ok"}]},
        }[prompt.splitlines()[0]]
        return "", {nome: "" if nome.endswith(".md") else json.dumps(payload) for nome in saidas}

    def test_quatro_servicos_usam_agy_quando_claude_esta_sem_cota(self):
        for nome, arq, rodar, finalidade in self.servicos:
            with self.subTest(servico=nome):
                rodar()
                self.assertEqual(self.executor.call_args.args[0], "agy")
                self.assertEqual(self.executor.call_args.args[2], finalidade)
                salvo = json.loads(arq.read_text())
                self.assertEqual((salvo["conta_ia"], salvo["modelo_ia"]), ("agy", "modelo-teste"))
        self.claude.assert_not_called()
        minuta = json.loads(self.minuta_arq.read_text())
        self.assertEqual(minuta["id"], self.minuta["id"])
        self.assertEqual(minuta["status"], "rascunho")

    def test_quatro_servicos_nao_trocam_depois_de_consumir(self):
        self.executor.side_effect = ValueError("Falha depois do consumo")
        for nome, arq, rodar, _ in self.servicos:
            with self.subTest(servico=nome):
                antes = arq.read_bytes()
                self.executor.reset_mock()
                rodar()
                self.executor.assert_called_once()
                self.assertEqual(arq.read_bytes(), antes)
        self.claude.assert_not_called()

    def test_quatro_servicos_nao_gravam_saida_invalida(self):
        self.executor.side_effect = lambda *a, saidas, **k: ("", dict.fromkeys(saidas, "{}"))
        for nome, arq, rodar, _ in self.servicos:
            with self.subTest(servico=nome):
                antes = arq.read_bytes()
                self.executor.reset_mock()
                rodar()
                self.executor.assert_called_once()
                self.assertEqual(arq.read_bytes(), antes)
        AN.aplicar_calculos.assert_not_called()

    def test_apenas_uma_troca_quando_as_falhas_sao_anteriores_ao_consumo(self):
        self.mock(AN, "aviso_sem_ia_avulsa", return_value="Tente novamente às 18:00.")
        self.executor.side_effect = AG.SlotIndisponivel("Binário indisponível")
        self.redigir()
        self.assertEqual([c.args[0] for c in self.executor.call_args_list], ["agy", "codex2"])
        AN.N.Painel.return_value.concluir.assert_called_once_with("Tente novamente às 18:00.", "⚠️")

    def test_restrito_de_outra_unidade_nao_chega_ao_executor(self):
        self.gravar(self.pasta / "dados.json", {"numero": NUMERO, "acesso_restrito": True})
        AN.inspecionar_coletas.return_value = ({DIGITOS}, set())
        self.redigir()
        self.executor.assert_not_called()

    def test_restrito_da_propria_caixa_chega_ao_executor(self):
        # 2026-12-11 (dono): restrito que tramitou pela caixa ativa vai a qualquer IA.
        unidade = AN.sei_unidades.perfis()[AN.sei_unidades.ativa()]["sei"]
        self.gravar(self.pasta / "dados.json", {"numero": NUMERO, "acesso_restrito": "Acesso Restrito",
                                                "unidade": unidade})
        self.assertTrue(AN.acesso_processo_avulso(NUMERO))
        self.assertEqual(AN.inspecionar_coletas.call_args.args[0], {unidade})
        self.redigir()
        self.executor.assert_called_once()

    def test_restrito_sem_prova_de_tramite_pela_caixa_ativa_nunca_vai(self):
        # Mesmo fora da lista de ocultos: sem a caixa ativa no trâmite da pasta, ou com pasta de outro número.
        unidade = AN.sei_unidades.perfis()[AN.sei_unidades.ativa()]["sei"]
        for dados in ({"numero": NUMERO, "acesso_restrito": True, "unidade": "OUTRA/UNIDADE"},
                      {"numero": NUMERO, "acesso_coletado": "restrito", "unidade": "OUTRA/UNIDADE"},
                      {"numero": "26.18.000000002-2", "acesso_restrito": True, "unidade": unidade},
                      {"acesso_restrito": True, "unidade": unidade}):
            with self.subTest(dados=dados):
                self.gravar(self.pasta / "dados.json", dados)
                self.assertFalse(AN.acesso_processo_avulso(NUMERO))
                with self.assertRaises(ValueError):
                    AN.entradas_processo_avulso(NUMERO, self.pasta)
                with self.assertRaises(ValueError):
                    AN.entradas_processo_avulso("", self.pasta)

    def test_orcamento_restrito_de_outra_unidade_mesmo_com_permissao_no_bot(self):
        AN.inspecionar_coletas.return_value = ({DIGITOS}, set())
        for flags in ({"restrito": True}, {"acesso_restrito": True}, {"acesso_coletado": "restrito"}):
            with self.subTest(flags=flags):
                self.gravar(self.pasta / "dados.json", flags)
                self.assertEqual(G.sugestoes_do_claude(self.rev, {}), {})
                self.executor.assert_not_called()

    def test_orcamento_com_acesso_nao_lido_nunca_vai(self):
        self.gravar(self.pasta / "dados.json", {"acesso_restrito": None})
        self.assertEqual(G.sugestoes_do_claude(self.rev, {}), {})
        self.executor.assert_not_called()

    def test_recoleta_restrita_revoga_acesso_e_impede_publicacao(self):
        def responder(*args, **kwargs):
            resposta = self.responder(*args, **kwargs)
            self.gravar(self.pasta / "dados.json", {"restrito": True})
            AN.inspecionar_coletas.return_value = ({DIGITOS}, set())
            verificacoes.append(kwargs["acesso_ok"]())
            return resposta

        verificacoes = []
        self.executor.side_effect = responder
        antes = self.orc_arq.read_bytes()
        self.assertEqual(G.sugestoes_do_claude(self.rev, {}), {})
        self.assertEqual(verificacoes, [False])
        self.assertEqual(self.orc_arq.read_bytes(), antes)

    def test_orcamento_recebe_coleta_e_caminhos_locais(self):
        self.gravar(self.rev / "sugestoes_pedido.json", {"resultado": str(self.rev / "resultado.json")})
        self.gravar(self.rev / "resultado.json", {})
        self.gravar(self.rev / "levantamento.json", {})
        def responder(slot, numero, finalidade, prompt, entradas, **kwargs):
            entradas_por_nome = {nome: origem for origem, nome in entradas}
            self.assertTrue((entradas_por_nome["processo"] / "dados.json").is_file())
            pedido = json.loads(entradas_por_nome["sugestoes_pedido.json"].read_text())
            self.assertEqual(pedido["resultado"], "resultado.json")
            self.assertEqual(pedido["levantamento"], "levantamento.json")
            return self.responder(slot, numero, finalidade, prompt, entradas, **kwargs)

        self.executor.side_effect = responder
        self.assertTrue(G.sugestoes_do_claude(self.rev, {}))
        AN.instrucao_de.assert_called_once_with(
            "orcar-projeto.md", "sugestoes_pedido.json sugestoes.json", self.pasta, recorte=True, decisao_piloto=self.oferta_orcamento)

    def test_claude_troca_apos_falha_de_spawn(self):
        from contextlib import nullcontext

        self.ordem.return_value[0]["pode"] = True
        self.mock(AN, "slot_avulso_permitido", return_value=True)
        AN.N.tarefa.trava = nullcontext()
        self.mock(AN, "ambiente_claude", return_value={})
        self.mock(AN, "modelo_para", return_value=None)
        cli = self.mock(AN, "achar_claude")
        popen = self.mock(AN.subprocess, "Popen", side_effect=PermissionError("sem execução"))
        self.claude.side_effect = lambda instrucao, *a, **k: AN._executar_claude(instrucao, None, AN.N.tarefa)[:2]
        for rotulo, respostas in (("sumiu", ["claude", None]), ("sem permissão", ["claude", "claude"])):
            with self.subTest(rotulo=rotulo):
                self.claude.reset_mock()
                self.executor.reset_mock()
                popen.reset_mock()
                cli.side_effect = respostas
                self.redigir()
                self.claude.assert_called_once()
                self.executor.assert_called_once()
                self.assertEqual(self.executor.call_args.args[0], "agy")
                self.assertEqual(popen.call_count, int(respostas[-1] is not None))

    def test_ajuste_vazio_preserva_minuta_antiga_com_escolher_tipo(self):
        self.minuta["escolher_tipo"] = True
        self.gravar(self.minuta_arq, self.minuta)
        self.executor.side_effect = lambda *a, **k: ("", {"resultado.json": json.dumps(
            {"texto": "", "alertas": ["Nada a redigir"]})})
        self.redigir()
        self.assertEqual(json.loads(self.minuta_arq.read_text()), self.minuta)

    def test_primeira_redacao_grava_modelo_e_conclui_escolha(self):
        arquivo = RD.PN.PASTA_MODELOS / "oficio.md"
        arquivo.parent.mkdir()
        arquivo.touch()
        self.minuta.update(texto="", escolher_tipo=True, modelos=[{"id": "oficio", "arquivo": str(arquivo)}])
        self.gravar(self.minuta_arq, self.minuta)

        def responder(slot, numero, finalidade, prompt, entradas, **kwargs):
            recorte = dict((nome, origem) for origem, nome in entradas)
            insumo = json.loads(recorte["minuta.json"].read_text())
            self.assertEqual(insumo["modelos"][0]["arquivo"], "modelos/oficio.md")
            return "", {"resultado.json": json.dumps(
                {"texto": "Ofício novo", "tipo": "Ofício", "tipo_sei": "Ofício", "modelo_id": "oficio"})}

        self.executor.side_effect = responder
        self.redigir()
        salvo = json.loads(self.minuta_arq.read_text())
        self.assertNotIn("escolher_tipo", salvo)
        self.assertEqual(salvo["modelo"], "modelos/oficio.md")

    def test_primeira_redacao_sem_texto_grava_status(self):
        self.minuta.update(texto="", escolher_tipo=True)
        self.gravar(self.minuta_arq, self.minuta)
        self.executor.side_effect = lambda *a, **k: ("", {"resultado.json": json.dumps(
            {"texto": "", "alertas": ["Nada a redigir"]})})
        self.redigir()
        self.assertEqual(json.loads(self.minuta_arq.read_text())["status"], "rascunho")

    def test_redacao_preserva_html_novo(self):
        self.executor.side_effect = lambda *a, **k: ("", {"resultado.json": json.dumps(
            {"texto": "Texto novo", "html": "<p>Texto novo</p>"})})
        self.redigir()
        self.assertEqual(json.loads(self.minuta_arq.read_text())["html"], "<p>Texto novo</p>")

    def test_aceita_symlink_ancestral_mas_recusa_symlink_abaixo_da_raiz(self):
        disco = self.raiz / "disco"
        disco.mkdir()
        base = disco / "base"
        base.mkdir()
        (base / "CLAUDE.md").touch()
        montagem = self.raiz / "montagem"
        montagem.symlink_to(disco, target_is_directory=True)
        self.mock(AN.N, "BASE", montagem / "base")
        self.redigir()
        self.executor.assert_called_once()
        self.executor.reset_mock()
        (base / ".claude").symlink_to(disco, target_is_directory=True)
        (disco / "regras").mkdir()
        self.redigir()
        self.executor.assert_not_called()

    def test_servicos_aceitam_opcionais_nulos_e_rejeitam_obrigatorios_nulos(self):
        casos = (
            (self.minuta_arq, self.redigir, "texto", "Texto novo", {"destinatario": None, "alertas": None}),
            (self.orc_arq, lambda: G.sugestoes_do_claude(self.rev, {}), "itens_sugeridos", [],
             {"premissas": None, "pranchas": None, "resumo": None}),
            (self.pre_arq, lambda: G.pre_parecer(DIGITOS), "itens", [{"exigencia": "Projeto", "situacao": "ok"}],
             {"modalidade_motivo": None, "resumo": None, "pranchas": None, "valores": None}),
        )
        for arq, rodar, chave, valor, opcionais in casos:
            with self.subTest(chave=chave):
                dados = {**opcionais, chave: valor}
                self.executor.side_effect = lambda *a, **k: ("", {k["saidas"][0]: json.dumps(dados)})
                rodar()
                self.assertEqual(json.loads(arq.read_text())[chave], valor)
                antes = arq.read_bytes()
                dados[chave] = None
                rodar()
                self.assertEqual(arq.read_bytes(), antes)

    def test_executor_nao_troca_a_conta_quando_o_cli_retorna_limite_apos_iniciar(self):
        from contextlib import nullcontext

        area = self.raiz / "trabalho"
        area.mkdir()
        self.mock(AN.N, "vez_do_claude", side_effect=lambda _: nullcontext(True))
        self.mock(AN.N, "evento")
        self.mock(AN, "slot_avulso_permitido", return_value=True)
        self.mock(AN.CC, "ler", return_value={})
        self.mock(AN.US, "nivel_de", return_value="admin")
        self.mock(AG, "disponivel", return_value=True)
        self.mock(AG, "_preparar_estado_avulso")
        self.mock(AG, "_comando_avulso", return_value=["cli-simulado"])
        self.mock(AG, "_cotas", return_value={})
        self.mock(AG, "_avisar_chamada")
        self.mock(AG.ADM, "chamada", side_effect=lambda *a, **k: nullcontext())
        self.mock(AN.N, "_gravar_json_atomico")

        def iniciar(*args, stdout, **kwargs):
            stdout.write(b'trecho de resposta\nAGY_ERROR: {"status": "RESOURCE_EXHAUSTED"}')
            return Mock(returncode=1, poll=Mock(return_value=1), communicate=Mock(return_value=("", "")))

        iniciar_cli = self.mock(AG.subprocess, "Popen", side_effect=iniciar)
        AN.N.tarefa.prazo_claude = None
        AN.N.tarefa.trava = nullcontext()
        codigo, _, _ = AG.rodar(NUMERO, area, "conferencia", avulsa=("pedido", [], False), troca_so_antes=True)
        self.assertEqual(codigo, 1)
        iniciar_cli.assert_called_once()

    def test_sem_cota_informa_a_primeira_virada_conhecida(self):
        from datetime import datetime

        agora = datetime(2026, 12, 7, 16)
        self.mock(AN, "_periodo_avulsa", return_value=(agora, False))
        self.mock(AN.Q, "horario_para_tentar", return_value=agora.replace(hour=20))
        self.mock(AN.CC, "ler", return_value={"uso": {"agy": {
            "sessao_pct": 1.0, "sessao_reinicia": agora.replace(hour=18).isoformat(),
        }}})
        self.mock(AN.CC, "avaliar", return_value={"pode": False})
        self.mock(AG, "ligada", side_effect=lambda pid: pid == "agy")
        self.mock(AG, "volta_cota", return_value=None)
        self.assertIn("07/12 às 18:00", AN.aviso_sem_ia_avulsa())
