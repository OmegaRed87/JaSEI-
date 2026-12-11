import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

import openpyxl

import sei_afastamentos
import sei_calculos
import sei_desenho
import sei_dwg
import sei_goinfra_comp
import sei_ligante
import sei_montagem
import sei_orcamento
import sei_portal
import sei_projetos_preco
import sei_seinfra
import sei_unidades
from jasei import analise, dom, processo_novo, redacao, rotinas


class RevisaoCodexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)

    def test_modulos_dos_regressivos_vem_da_worktree(self):
        import sei_dom
        import sei_normas
        import sei_plano

        raiz = Path(__file__).resolve().parents[1]
        for modulo in (sei_afastamentos, sei_desenho, sei_dom, sei_ligante, sei_normas, sei_plano, sei_projetos_preco):
            with self.subTest(modulo=modulo.__name__):
                self.assertEqual(raiz / f"{modulo.__name__}.py", Path(modulo.__file__).resolve())

    def test_afastamentos_de_outra_caixa_permanecem(self):
        def ler(pasta):
            return {"numero": pasta.name}

        with patch.object(sei_afastamentos, "ARQ", self.pasta / "_afastamentos.json"), \
             patch.object(sei_afastamentos.R, "pastas_da_caixa", side_effect=[[Path("26.1")], [Path("26.2")]]), \
             patch.object(sei_afastamentos, "ler_processo", side_effect=ler):
            with sei_unidades.usar("GERCON"):
                sei_afastamentos.atualizar()
            with sei_unidades.usar("GEREST"):
                self.assertEqual(["26.2"], [r["numero"] for r in sei_afastamentos.atualizar()])
            self.assertEqual({"26.1", "26.2"}, {r["numero"] for r in sei_afastamentos.registros()})

    def test_preparar_falha_com_resultado_antigo_da_mesma_acao(self):
        pasta = self.pasta / "envios"
        pasta.mkdir()
        arq = pasta / "_preparar.json"
        proc = Mock(stdout=io.StringIO("erro\n"))
        proc.wait.return_value = 1
        with patch.object(sei_unidades, "raiz", return_value=self.pasta), \
             patch.dict(processo_novo.N.KILL, ativo=False), \
             patch.object(processo_novo.subprocess, "Popen", return_value=proc):
            arq.write_text(json.dumps({"ok": True, "acao": "iniciar", "numero": "antigo"}))
            self.assertFalse(processo_novo.rodar_preparar(["iniciar"], Mock())["ok"])
            arq.write_text(json.dumps({"ok": True, "acao": "assinar"}))
            self.assertFalse(redacao.resultado_do_preparar(1, ["erro"], "assinar")["ok"])

    def test_expressao_aritmetica_invalida(self):
        self.assertEqual(43, sei_montagem._conta("=37+6"))
        self.assertIsNone(sei_montagem._conta("=1()"))
        self.assertIsNone(sei_montagem._conta("=2**3"))

    def test_viewport_degenerada(self):
        self.assertIsNone(sei_dwg.inverter((0, 0, 0, 0, 0, 0)))

    def test_ligante_sem_coluna_custo(self):
        arq = self.pasta / "ligante.xlsx"
        wb = openpyxl.Workbook()
        wb.active.append(["Referencial", "Produto"])
        wb.active.append(["CÓDIGO"])
        wb.active.append(["MB 01"])
        wb.save(arq)
        dados, motivo = sei_ligante.ler(arq)
        self.assertIsNone(dados)
        self.assertIn("Custo", motivo)

    def test_goinfra_ignora_cabecalho_de_servico_incompleto(self):
        arq = self.pasta / "goinfra.xlsx"
        wb = openpyxl.Workbook()
        wb.active.append(["Tabela de preços", "Data base: 01/04/2026"])
        wb.active.append(["Serviço: 123"])
        wb.active.append(["Serviço:"])
        wb.active.append(["Serviço: 456"])
        wb.save(arq)
        indice = self.pasta / "indice.json"
        with patch.object(sei_goinfra_comp, "_arq", return_value=indice):
            sei_goinfra_comp.indexar(arq, "civil", "2026-04", "onerado")
        self.assertEqual({"000123", "000456"}, set(json.loads(indice.read_text())["onerado"]))

    def test_soma_zero_diverge_do_resumo(self):
        formulas = openpyxl.Workbook()
        valores = openpyxl.Workbook()
        for wb in (formulas, valores):
            ws = wb.active
            ws.title = "OBRA"
            ws.append(["ITEM", "TABELA", "CÓD", "DISCRIMINAÇÃO DOS SERVIÇOS", "UN", "DT (km)", "QUANT.",
                       "PREÇO R$", None, None, None, "MEMÓRIA DE CÁLCULO"])
            ws.append([None] * 7 + ["UNITÁRIO", "UNITÁRIO C/ BDI", "PARCIAL", "TOTAL"])
            ws["K3"] = 0
            wb.create_sheet("RESUMO")
        formulas["RESUMO"]["E10"] = "=OBRA!K3"
        valores["RESUMO"]["E10"] = 100
        arq = self.pasta / "orc.xlsx"
        formulas.save(arq)
        with patch.object(sei_orcamento, "recalcular_se_preciso", return_value=(valores, None)):
            res = sei_orcamento.conferir(arq)
        self.assertEqual(0, res["totais_abas"]["OBRA"])
        self.assertTrue(any(a["aba"] == "RESUMO" and a["celula"] == "E10" and a["nivel"] == "erro"
                            for a in res["achados"]))

    def test_portal_responde_400_com_comprimento_invalido(self):
        from email.message import Message

        handler = SimpleNamespace(headers=Message(), _responder=Mock())
        handler.headers["Content-Length"] = "inválido"
        acao = Mock()
        sei_portal.Atendente._atender(handler, acao)
        self.assertEqual(400, handler._responder.call_args.args[0])
        acao.assert_not_called()

    def test_trava_de_projeto_cria_pasta(self):
        arq = self.pasta / "nova" / "pesado.lock"
        with patch.object(sei_projetos_preco, "TRAVA", arq), sei_projetos_preco._trava():
            self.assertTrue(arq.is_file())

    def test_reprecificacao_sem_mes(self):
        self.assertIsNone(sei_seinfra.reprecificar("123", {"SINAPI": ""}, "onerado", None))

    def test_desenho_aceita_cbr_nulo(self):
        desenho = sei_desenho.camadas({"secoes": [{"camadas": [{"camada": "base", "espessura_cm": 20}], "cbr": None}]})
        self.assertIn("subleito", desenho)

    def test_calculo_aceita_dados_invalidos_sem_abortar_conferencia(self):
        res = sei_calculos.conferir({
            "hut": {"area_km2": 2, "talvegue_km": -1, "desnivel_m": 10, "tc_min": 0},
            "pavimento": [{"via": "A", "classe": "arterial", "N": -1}],
        })
        self.assertTrue(res)

    def test_lista_vazia_de_palavras_nao_restaura_padrao(self):
        usuario = {"dom_palavras": [], "dom_nome_fora": True}
        with patch.object(dom.US, "ler_usuarios", return_value={"usuarios": {"99": usuario}}):
            self.assertFalse(dom.dom_palavras_padrao(99))
            self.assertEqual([], dom.dom_palavras_de(99))

    def test_execucao_claude_interrompida_antes_do_subprocesso_nao_conta_uso(self):
        with patch.object(analise, "_rodar_claude", return_value=(-3, "Análise interrompida.", None)), \
             patch.object(analise, "corte_de_memoria", return_value=None), \
             patch.object(analise.RT, "tem_internet", return_value=True), \
             patch.object(analise.Q, "cota_permite", return_value=(True, "")), \
             patch.object(analise.Q, "registrar_uso_claude") as uso:
            self.assertEqual(-3, analise.rodar_claude("teste", tipo="triagem")[0])
        uso.assert_not_called()

    def test_continua_respeita_decisao_de_parar(self):
        with patch.dict(rotinas.MINUC), patch.dict(rotinas.N.KILL, ativo=False), \
             patch.object(rotinas, "gravar_execucao"), patch.object(rotinas, "_painel_minuc"), \
             patch.object(rotinas.N, "enviar"), \
             patch.object(rotinas, "candidatos_minuciosa", side_effect=[[("GEREST", "26.1")], []]), \
             patch.object(rotinas, "minuciosa_de_fundo", return_value="parado"):
            rotinas.minuciosa_continua()
            self.assertTrue(rotinas.MINUC["parar"])

    def test_trava_de_processo_cobre_carimbo_do_lote(self):
        arq = self.pasta / "caixa" / "2026-11-28" / "26.1" / "analise.json"
        arq.parent.mkdir(parents=True)
        arq.write_text("{}")
        trava = rotinas.trava_processo(arq.parent.name)

        def carimbar(*args, **kwargs):
            self.assertTrue(trava.locked())

        with patch.object(sei_unidades, "raiz", return_value=self.pasta), \
             patch.object(analise, "carimbar_arquivo", side_effect=carimbar) as fn:
            analise.carimbar_lote(0)
        fn.assert_called_once()

    def test_banco_de_exigencias_em_pasta_nova(self):
        banco = self.pasta / "estado" / "exigencias.md"
        exigencia = {"exigencias_novas": [{"exigencia": "Anexar a memória", "quem": "PGM"}]}
        with patch.object(sei_unidades, "estado", return_value=banco):
            self.assertEqual(1, analise.aprender_exigencias(Path("26.1/analise.json"), exigencia))
            self.assertEqual(0, analise.aprender_exigencias(Path("26.1/analise.json"), exigencia))
        self.assertIn("Anexar a memória", banco.read_text())

    def test_rotacao_mantem_log_anterior_se_replace_falhar(self):
        arq = self.pasta / "atividade.jsonl"
        arq.write_text("antigo\n")
        with patch.object(analise.N.os, "replace", side_effect=OSError("disco cheio")):
            with self.assertRaises(OSError):
                analise.N._anexar_log(arq, "novo", 0, 1, 0o600)
        self.assertEqual("antigo\n", arq.read_text())

    def test_parada_bloqueia_verificacao_de_cota_da_vaga_principal(self):
        tarefa = Mock(parar=True, prazo_claude=None)
        with patch.object(analise.N, "tarefa_atual", return_value=tarefa), \
             patch.object(analise.Q, "cota_permite") as permitir:
            self.assertEqual(-3, analise.rodar_claude("teste", tipo="triagem")[0])
        permitir.assert_not_called()

    def test_relogio_de_contas_aguarda_parada_total(self):
        from jasei import cota_claude

        with patch.dict(cota_claude.N.KILL, ativo=True), \
             patch.object(cota_claude, "assinatura_login") as assinatura, \
             patch.object(cota_claude.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                cota_claude.relogio_conta()
        assinatura.assert_not_called()

    def test_pergunta_seguinte_roda_mesmo_se_aviso_anterior_falhar(self):
        from jasei import pergunte

        N, fila = pergunte.N, pergunte.FP
        with (patch.object(N, "tarefa", N.Tarefa()), patch.dict(N.KILL, ativo=False),
              patch.dict(vars(N.ATUAL), chat=98), patch.object(N, "api"),
              patch.object(pergunte, "_pergunta_bloqueada", return_value=False),
              patch.object(pergunte.AN, "achar_claude", return_value=True),
              patch.object(pergunte.US, "nivel_de", return_value="servidor"),
              patch.object(pergunte.US, "unidades_do_chat", return_value=["GEREST"]),
              patch.object(N, "enviar", side_effect=OSError("Telegram")),
              patch.object(pergunte, "_responder_ja_sei", side_effect=[RuntimeError("Claude"), None]) as responder):
            N.tarefa.ocupar("rotina")
            pergunte.responder_ja_sei("primeira")
            N.ATUAL.chat = 99
            pergunte.responder_ja_sei("segunda")
            worker = fila.worker
            N.tarefa.liberar()
            worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
            self.assertEqual([("primeira",), ("segunda",)], [c.args for c in responder.call_args_list])

    def test_teclado_fixo_cancela_espera_da_senha(self):
        from jasei import menu

        with patch.dict(menu.N.ESPERAS, {99: {"acao": "senha_assinatura"}}), \
             patch.object(menu.N, "chat_atual", return_value=99), \
             patch.object(menu, "botao_do_rotulo", return_value="aj:inicio"), \
             patch.object(menu.RO, "tratar_botao"):
            menu.texto_livre("🏠 Início")
            self.assertNotIn(99, menu.N.ESPERAS)

    def test_minuta_descartada_nao_dispara_chrome(self):
        with patch.object(redacao.N.tarefa, "ocupada", return_value=False), \
             patch.object(redacao, "ler_minuta", return_value=None), \
             patch.object(redacao.N, "enviar") as enviar:
            redacao.preparar_no_sei("criar", "26180000001111", "descartada")
        self.assertIn("minuta não está mais", enviar.call_args.args[0])

    def test_gestao_ilegivel_nao_sobrescreve_estado(self):
        from jasei import gestao

        resumo = Mock()
        resumo.ler_json_estrito.side_effect = ValueError("ilegível")
        with patch.object(gestao.N, "modulo_resumo", return_value=resumo), patch.object(gestao.N, "enviar") as enviar:
            self.assertFalse(gestao.alterar_gestao("26.1", "etapa", "Análise"))
            gestao.anotar_obs_gestao("26.1", "observação")
        self.assertEqual(2, enviar.call_count)

    def test_indices_parciais_nao_avancam_versao_da_lista(self):
        import sei_busca

        indice = {"_lista": "antiga", "processos": {}}
        with patch.object(sei_busca, "pasta_indice", return_value=self.pasta), \
             patch.object(sei_busca, "arq_indice", return_value=self.pasta / "indice.json"), \
             patch.object(sei_busca, "ler_lista", return_value=[]), \
             patch.object(sei_busca, "carregar_indice", return_value=indice):
            self.assertEqual("antiga", sei_busca.atualizar_indice([])["_lista"])

    def test_planilha_ignora_pasta_que_nao_e_data(self):
        import sei_planilha

        (self.pasta / "caixa" / "zenviado").mkdir(parents=True)
        with patch.object(sei_unidades, "raiz", return_value=self.pasta), \
             patch.object(sei_planilha.sys, "argv", ["sei_planilha.py"]):
            self.assertEqual(1, sei_planilha.main())

    def test_anp_aceita_date_e_datetime(self):
        from datetime import date, datetime
        import sei_tabelas

        wb = Mock()
        wb.worksheets = [Mock()]
        wb.worksheets[0].iter_rows.return_value = [(datetime(2026, 4, 1), date(2026, 5, 1))]
        with patch.object(openpyxl, "load_workbook", return_value=wb):
            self.assertEqual("2026-05", sei_tabelas._mes_anp_asfalto("anp.xlsx"))
        wb.close.assert_called_once()

    def test_total_goinfra_incompleto_nao_e_preco(self):
        bloco = {"d": "Serviço", "u": "m²", "l": 1, "cd": 11, "itens": [
            {"s": "A", "c": "1", "d": "Equipamento", "u": "h", "q": 1, "v": 10},
            {"s": "D", "c": "2", "d": "Material", "u": "kg", "q": 1, "v": 1},
        ]}
        with patch.object(sei_goinfra_comp, "_carregar", return_value={"onerado": {"1": bloco}}):
            comp = sei_goinfra_comp.abrir("infra", "2026-04", "1")
        self.assertIsNone(comp["total"])
        self.assertEqual(11, comp["oficial"])

    def test_tokens_aceitam_janela_naive(self):
        from datetime import datetime, timedelta
        import sei_tokens

        pasta = self.pasta / "projeto"
        pasta.mkdir()
        ts = datetime.now()
        (pasta / "sessao.jsonl").write_text(json.dumps({"type": "assistant", "timestamp": ts.astimezone().isoformat(),
            "message": {"id": "a", "model": "sonnet", "usage": {"input_tokens": 2}}}) + "\n")
        origens, _ = sei_tokens._coletar(ts - timedelta(seconds=1), ts + timedelta(seconds=1), pastas=[self.pasta])
        self.assertEqual(2, next(iter(origens.values()))["modelos"]["sonnet"]["in"])

    def test_decisao_de_rede_pertence_a_queda_que_acordou(self):
        evento = Mock()

        def esperar(timeout=None):
            rotinas.resolver_queda("continuar")
            rotinas.QUEDA.update(id=2, decisao="")
            return True

        evento.wait.side_effect = esperar
        with patch.dict(rotinas.QUEDA, id=1, evento=evento, decisao="", o_que=[], msg=None), \
             patch.dict(rotinas.N.KILL, ativo=False), patch.object(rotinas, "tem_internet", return_value=False), \
             patch.object(rotinas.N, "enviar"):
            self.assertTrue(rotinas.aguardar_conexao("uma análise"))

    def test_subprocesso_recolhido_se_painel_falhar(self):
        proc = Mock(stdout=io.StringIO("ETAPA: iniciando\n"))
        proc.poll.return_value = None
        with patch.dict(processo_novo.N.KILL, ativo=False), \
             patch.object(processo_novo.subprocess, "Popen", return_value=proc):
            painel = Mock()
            painel.atualizar.side_effect = OSError("painel")
            with self.assertRaises(OSError):
                processo_novo.rodar_preparar(["iniciar"], painel)
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once()
        self.assertTrue(proc.stdout.closed)
        self.assertIsNone(processo_novo.N.tarefa.proc)

    def test_orcamento_grava_formulario_antes_de_liberar_trava(self):
        from jasei.unidades import gercon

        montagem = Mock()
        montagem.ler_info.return_value = ({"obra": "Teste"}, [])
        montagem.estado_obra.return_value = {}
        montagem.gravar_estado_obra.side_effect = lambda *a: self.assertTrue(gercon._TRAVA_ORCANDO.locked())
        with patch.object(gercon, "_montagem", return_value=montagem), patch.object(gercon, "menu_orcar"):
            gercon.gravar_info_obra("26.1", "obra: Teste")
        montagem.gravar_estado_obra.assert_called_once()

    def test_conferencia_de_posicao_do_upload_ocorre_sob_trava(self):
        p = self.pasta / "recebendo" / "20261128-00000001"
        p.mkdir(parents=True)
        doc = {"id": "proj", "nome": "Projeto", "varios": False, "ext": ["pdf"], "padrao": "Projeto", "restrito": False}
        pedido = {"requerimento": {"empreendimento": "Obra"}, "arquivos": {}}

        def abrir(*args):
            self.assertTrue(sei_portal._trava.locked())
            return p, pedido

        from tests.test_portal import PDF, disco_com_espaco

        class Entrada(io.BytesIO):
            def read(self, tamanho):
                self_teste.assertFalse(sei_portal._trava.locked())
                return super().read(tamanho)

        self_teste = self
        with disco_com_espaco(), patch.object(sei_portal, "abrir_pedido", side_effect=abrir), \
             patch.object(sei_portal, "documentos_esperados", return_value=[doc]):
            r = sei_portal.receber_parte(p.name, "token", "proj", 0, 0, len(PDF), "anexo.pdf", Entrada(PDF), len(PDF))
        self.assertEqual(len(PDF), r["recebido"])

    def test_alineas_no_plural_nao_viram_incisos(self):
        import sei_normas

        self.assertEqual("inc. II, al. b, c", sei_normas._junta_detalhes(["II, alíneas b, c"]))

    def test_indice_de_projeto_fecha_pasta_da_conversao(self):
        xls = self.pasta / "origem.xls"
        xls.write_bytes(b"planilha")
        visiveis = []

        def converter(arq, pasta):
            visiveis.append(pasta)
            return pasta / "origem.xlsx"

        with patch.object(sei_projetos_preco, "_arq", side_effect=lambda k: xls if k == "DERMG" else None), \
             patch.object(sei_projetos_preco, "_goinfra", return_value=([], [])), \
             patch.object(sei_projetos_preco, "_xlsx_de", side_effect=converter), \
             patch.object(sei_projetos_preco, "ler_dermg", return_value=([], [])), \
             patch.object(sei_projetos_preco.T, "ANALITICO", self.pasta):
            sei_projetos_preco.indexar()
        self.assertEqual(1, len(visiveis))
        self.assertFalse(visiveis[0].exists())

    def test_dom_preserva_palavras_depois_de_atualizacao_do_relogio(self):
        import sei_dom

        arq = self.pasta / "_dom.json"
        arq.write_text(json.dumps({"palavras": ["GEREST"]}))
        with patch.object(sei_dom, "ARQ_ESTADO", arq):
            relogio = sei_dom.ler_estado()
            menu = sei_dom.ler_estado()
            menu["palavras"] = []
            sei_dom.gravar_estado(menu)
            relogio["dia_ok"] = "2026-11-28"
            sei_dom.gravar_estado(relogio)
            final = sei_dom.ler_estado()
        self.assertEqual([], final["palavras"])
        self.assertEqual("2026-11-28", final["dia_ok"])

    def test_resultado_atomico_mantem_arquivo_anterior_ao_falhar(self):
        from sei_arquivo import caminho_atomico

        alvo = self.pasta / "resultado.json"
        alvo.write_text("anterior")
        with self.assertRaises(RuntimeError), caminho_atomico(alvo) as temporario:
            temporario.write_text("incompleto")
            raise RuntimeError("produção interrompida")
        self.assertEqual("anterior", alvo.read_text())
        self.assertEqual([alvo], list(self.pasta.iterdir()))

    def test_callback_admin_malformado_nao_altera_estado(self):
        from jasei import usuarios

        with patch.object(usuarios, "ler_usuarios") as ler, patch.object(usuarios, "cmd_atividade") as atividade:
            usuarios.tratar_botao_admin("ur", "abc", 1)
            usuarios.tratar_botao_admin("at", "all:abc", 1)
        ler.assert_not_called()
        atividade.assert_not_called()

    def test_historico_incremental_conta_repeticoes_validadas(self):
        import asyncio
        from unittest.mock import AsyncMock
        import sei_caixa

        anteriores = [{"data": str(i), "descricao": "andamento"} for i in range(3)]
        estado = {}
        with patch.object(sei_caixa, "contar_na_tela", AsyncMock(return_value=1)), \
             patch.object(sei_caixa, "clicar", AsyncMock()), \
             patch.object(sei_caixa, "esperar_troca", AsyncMock(return_value=True)), \
             patch.object(sei_caixa, "procurar", AsyncMock(return_value=None)), \
             patch.object(sei_caixa, "urls_vis", return_value=()), \
             patch.object(sei_caixa, "historico_nos_quadros", AsyncMock(return_value=anteriores)), \
             patch.object(sei_caixa, "total_do_historico", AsyncMock(return_value=4)):
            andamentos = asyncio.run(sei_caixa.ler_andamentos(None, Mock(), estado, anteriores=anteriores, repetidas_antes=1))
        self.assertEqual(anteriores, andamentos)
        self.assertEqual(4, estado["historico_parada"]["total_sei"])

    def test_minuciosa_continua_reserva_vaga_antes_de_iniciar(self):
        def executar():
            rotinas.minuciosa_continua()

        with patch.object(rotinas, "_minuciosa_continua", side_effect=executar) as rodar, patch.object(rotinas.N, "enviar") as enviar:
            rotinas.minuciosa_continua()
        rodar.assert_called_once()
        self.assertIn("já estão rodando", enviar.call_args.args[0])

    def test_plano_reserva_leitura_ate_publicar(self):
        from jasei import cota_claude

        def ler(*args):
            self.assertTrue(cota_claude.PLANO_TRAVA.locked())
            self.assertTrue(cota_claude.PLANO["rodando"])
            return True

        with patch.object(cota_claude, "_ler_plano_auto", side_effect=ler) as leitura:
            self.assertTrue(cota_claude.ler_plano_auto(forcar=True))
        leitura.assert_called_once()
        self.assertFalse(cota_claude.PLANO["rodando"])

    def test_plano_sem_organizacao_nao_consulta_endpoint_de_uso(self):
        import asyncio
        from unittest.mock import AsyncMock
        import playwright.async_api
        import sei_plano

        ctx = SimpleNamespace(pages=[], cookies=AsyncMock(return_value=[]))
        browser = SimpleNamespace(contexts=[ctx])
        page = SimpleNamespace(close=AsyncMock())
        with patch.object(playwright.async_api, "async_playwright", return_value=AsyncMock()), \
             patch.object(sei_plano, "conectar", AsyncMock(return_value=browser)), \
             patch.object(sei_plano, "abas_sobrando", return_value=[]), \
             patch.object(sei_plano, "nova_aba", AsyncMock(return_value=page)), \
             patch.object(sei_plano, "email_esperado", return_value=""), \
             patch.object(sei_plano, "org_do_claude_code", return_value=""), \
             patch.object(sei_plano, "BASE", self.pasta), \
             patch.object(sei_plano, "dados_de", AsyncMock(return_value=({"email_address": "x@exemplo.test"}, False))) as dados:
            codigo, res = asyncio.run(sei_plano.ler_pagina())
        self.assertEqual(1, codigo)
        self.assertIn("organização", res["motivo"])
        dados.assert_awaited_once_with(page, "/api/account")

    def test_continuacao_dom_antes_do_ato_entra_no_texto(self):
        import sei_dom

        eds = [{"dia": "2026-11-28", "paginas": ["página 1", "página 2"]}]
        partes = [{"n": 1, "total": 2, "ids": ["A01"], "texto": "1"},
                  {"n": 2, "total": 2, "ids": ["A02"], "texto": "2"}]
        respostas = [
            (True, "A01 | · | outro ato\nFIM DA PARTE 1/2"),
            (True, "A02 | · | + continuação\nFIM DA PARTE 2/2"),
            (True, "A02 | · | texto base\nFIM DA PARTE 2/2"),
        ]
        arq = self.pasta / "teste.json"
        with patch.object(sei_dom, "chave_leitura", return_value="simulacao"), \
             patch.object(sei_dom, "montar_partes", return_value=(partes, {"A01": {}, "A02": {}})), \
             patch.object(sei_dom, "instrucao_parte", return_value="leia a parte"), \
             patch.object(sei_dom, "gravar_leitura", wraps=sei_dom.gravar_leitura) as gravar:
            res = sei_dom.ler_completo(eds, "padrao", [], Mock(side_effect=respostas), refazer=True, arq=arq)
        self.assertTrue(res["ok"])
        self.assertEqual([False, "texto base (continua:) continuação"], res["linhas"]["A02"])
        self.assertTrue(all(c.kwargs["arq"] == arq for c in gravar.call_args_list))

    def test_pacote_reutiliza_minuta_da_peca_que_falhou(self):
        from jasei.unidades import gercon

        pac = {"nome": "obra", "fila": [{"livre": "Ofício"}], "feitos": [], "em_redacao": "pendente"}
        with patch.object(gercon, "ler_pacote", return_value=pac), \
             patch.object(gercon.RD, "caminho_minuta", return_value=self.pasta / "pendente.json"), \
             patch.object(gercon.RD, "ler_minuta", return_value={"id": "pendente"}), \
             patch.object(gercon.RD, "nova_minuta") as criar, \
             patch.object(gercon.RD, "processar_minuta") as processar, \
             patch.object(gercon.N.tarefa, "ocupada", return_value=False), \
             patch.object(gercon.N, "_gravar_json_atomico"):
            gercon.proxima_peca_pacote("26180000000110")
        criar.assert_not_called()
        self.assertEqual("pendente", processar.call_args.args[0])

    def test_dwg_repete_depois_de_erro_transitorio(self):
        orig = self.pasta / "original.dwg"
        orig.write_bytes(b"original")
        cache = self.pasta / "cache"
        docs = self.pasta / "documentos"
        docs.mkdir()
        codigos = iter([1, 0])

        def popen(args, **kwargs):
            p = Mock(returncode=next(codigos))
            p.communicate.return_value = ("", "erro transitório" if p.returncode else "")
            p.__enter__ = Mock(return_value=p)
            p.__exit__ = Mock(return_value=False)
            if not p.returncode:
                Path(args[5]).with_suffix(".txt").write_text("resumo")
            return p

        doc = {"ordem": 1, "id": "11"}
        with patch.object(sei_dwg, "CACHE", cache), patch.object(sei_dwg.subprocess, "Popen", side_effect=popen) as rodar:
            self.assertIn("erro transitório", sei_dwg.processar(doc, str(orig), docs, 180)["erro"])
            self.assertNotIn("erro", sei_dwg.processar(doc, str(orig), docs, 180))
        self.assertEqual(2, rodar.call_count)
        self.assertEqual("resumo", (docs / "001_dwg.txt").read_text())

    def test_cad_fora_do_pdf_entra_no_manifesto(self):
        import asyncio
        from unittest.mock import AsyncMock
        import sei_caixa

        (self.pasta / "cache_pdf").mkdir()
        reg = {"numero": "26.1"}
        docs = [{"id": "11", "riscado": False}]
        cad = {"tipo": "nao_lido", "desenho": True, "original": "projeto.dwg"}
        with patch.object(sei_caixa, "BASE", self.pasta), \
             patch.object(sei_caixa, "gerar_pdf_processo", AsyncMock(return_value=b"pdf")), \
             patch.object(sei_caixa, "dividir_pdf", return_value=[]), \
             patch.object(sei_caixa, "mapear_documentos", return_value={"11": {"tipo": "fora_do_pdf"}}), \
             patch.object(sei_caixa, "ler_digitalizados"), patch.object(sei_caixa, "reabrir", AsyncMock()), \
             patch.object(sei_caixa, "ler_um_a_um", AsyncMock(return_value={"11": cad})):
            _, textos = asyncio.run(sei_caixa.obter_textos(None, None, reg, None, docs, {}, True))
        manifest = json.loads((self.pasta / "cache_pdf" / "26_1.json").read_text())
        self.assertEqual(cad, textos["11"])
        self.assertEqual(cad, manifest["fora"]["11"])

    def test_conversao_com_falha_nao_reaproveita_xlsx_desatualizado(self):
        import os
        import sei_tabelas

        antigo = self.pasta / "fonte.xlsx"
        antigo.write_bytes(b"antigo")
        os.utime(antigo, (1, 1))
        fonte = self.pasta / "fonte.xls"
        fonte.write_bytes(b"atual")
        with patch.object(sei_tabelas, "rodar_em_grupo"):
            self.assertIsNone(sei_tabelas.converter_xlsx(fonte))
        self.assertEqual(b"antigo", antigo.read_bytes())

    def test_repeticao_do_semanal_mantem_a_caixa_e_e_daemon(self):
        from datetime import date
        from jasei import relatorios

        unidades = []
        rel = Mock()
        rel.texto_semana.return_value = "Resumo"

        def gerar(_):
            unidades.append(sei_unidades.ativa())
            if len(unidades) == 1:
                raise OSError("sem PDF")
            return None, "sem PDF"

        rel.gerar.side_effect = gerar
        timer = Mock()
        with patch.object(relatorios, "modulo_relatorio", return_value=rel), \
             patch.object(relatorios, "destinatarios_relatorio", return_value=[relatorios.N.CHAT_ID]), \
             patch.object(relatorios.N, "enviar"), \
             patch.object(relatorios.threading, "Timer", return_value=timer) as agendar:
            with sei_unidades.usar("GERCON"):
                relatorios.gerar_e_enviar_relatorio(date(2026, 11, 23), automatico=True)
            with sei_unidades.usar("GEREST"):
                agendar.call_args.args[1]()
        self.assertEqual(["GERCON", "GERCON"], unidades)
        self.assertEqual(2, rel.texto_semana.call_count)
        self.assertEqual(3600, agendar.call_args.args[0])
        agendar.assert_called_once()
        self.assertIs(timer.daemon, True)

    def test_varredura_mantem_vaga_e_consumo_da_fila_da_noite(self):
        from datetime import datetime

        tarefa = analise.N.Tarefa()
        tarefa.ocupar("análise da caixa")
        numero = "26.18.000000001-0"
        fila = {numero: {"motivo": "movimentação"}}
        with patch.object(analise.N, "tarefa_atual", return_value=tarefa), \
             patch.dict(analise.RT.ROTINA, em_curso=True, analisando_caixas=False), \
             patch.dict(analise.N.KILL, ativo=False), patch.object(analise.RT, "gravar_rotina"), \
             patch.object(analise, "_analisar_caixa_em_lotes"), patch.object(analise.N, "Painel"), \
             patch.object(analise, "ler_fila_da_noite", side_effect=lambda: fila.copy()), \
             patch.object(analise, "pendentes_da_noite", return_value=[numero]), \
             patch.object(analise, "arq_fila_noite", return_value=self.pasta / "fila.json"), \
             patch.object(analise, "fim_da_noite", return_value=datetime(2026, 11, 29, 5)), \
             patch.object(analise, "dentro_da_rotina", return_value=True), \
             patch.object(analise.CC, "permite_com_troca", return_value=(True, "")), \
             patch.object(analise, "analisar_processo_agora", return_value=(True, "")) as analisar, \
             patch.object(analise.N, "em_thread") as continuar:
            analise.analisar_caixa_em_lotes(manter_tarefa=True)
        analisar.assert_called_once_with(numero, ANY)
        self.assertEqual({"processos": {}}, json.loads((self.pasta / "fila.json").read_text()))
        self.assertTrue(tarefa.ocupada())
        continuar.assert_called_once_with(analise.RT.depois_da_tarefa, analise.RT.rotina_continuar)

    def test_planilha_publicada_com_sairam_ilegivel_ou_fora_do_formato(self):
        import sei_busca
        import sei_planilha

        dia = "2026-11-28"
        pasta = self.pasta / "caixa" / dia
        pasta.mkdir(parents=True)
        for bruto in ("[{", "null", '{"numero": "26.1"}', '[{"numero": "26.1"}]'):
            with self.subTest(bruto=bruto), patch.object(sei_unidades, "raiz", return_value=self.pasta), \
                 patch.object(sei_planilha.sys, "argv", ["sei_planilha.py", dia]), \
                 patch.object(sei_busca, "atualizar_indice", return_value={}):
                (pasta / "_sairam.json").write_text(bruto, encoding="utf-8")
                self.assertEqual(0, sei_planilha.main())
                wb = openpyxl.load_workbook(sei_planilha.localizar_planilha(pasta, sei_unidades.ativa()))
                try:
                    vals = list(wb["Painel"].values)
                    linha = next(l for l in vals if l[0] == "Saíram nos últimos 7 dias")
                    self.assertEqual(linha[1], """=COUNTIFS('Saíram da unidade'!C2:C2,">="&($B$2-7),"""
                                               """'Saíram da unidade'!C2:C2,"<"&($B$2+1))""")
                    self.assertEqual(sum(c.value is not None for c in wb["Saíram da unidade"]["A"][1:]), 0)
                finally:
                    wb.close()

    def test_duplo_clique_na_retomada_antes_da_thread_de_redacao(self):
        from jasei.unidades import gercon

        numero = "26180000000110"
        pac = {"nome": "obra", "fila": [{"livre": "Ofício"}], "feitos": [], "em_redacao": "pendente"}
        tarefa = analise.N.Tarefa()

        def agendar(alvo, *, _entregar_tarefa=False):
            # A vaga está tomada, mas o trabalhador ainda não adquiriu a trava do processo.
            gercon.proxima_peca_pacote(numero)

        with patch.object(gercon, "ler_pacote", return_value=pac), \
             patch.object(redacao, "ler_minuta", return_value={"id": "pendente", "numero": numero}) as ler, \
             patch.object(redacao, "caminho_minuta", return_value=self.pasta / "pendente.json"), \
             patch.object(analise.N, "tarefa", tarefa), patch.object(analise, "achar_claude", return_value=True), \
             patch.object(analise.N, "Painel"), patch.object(analise.N, "enviar") as enviar, \
             patch.object(gercon.time, "sleep") as esperar, patch.object(analise.N, "em_thread", side_effect=agendar) as thread:
            gercon.proxima_peca_pacote(numero)
            gercon.proxima_peca_pacote(numero)  # o disparo voltou, mas o trabalhador ainda não começou
            thread.assert_called_once()
            esperar.assert_not_called()
            self.assertEqual(2, enviar.call_count)
            self.assertIn("Já há um pedido para redigir", enviar.call_args.args[0])
            ler.return_value = None
            thread.call_args.args[0]()  # simula a saída do trabalhador quando a minuta já não existe
            self.assertFalse(redacao.redacao_em_andamento("pendente"))
            self.assertFalse(tarefa.ocupada())
