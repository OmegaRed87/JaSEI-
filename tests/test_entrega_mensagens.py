"""Regressões de apresentação das mensagens e relatórios de 25/11/2026."""
import json
import tempfile
import unittest
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sei_bot  # noqa: F401
from jasei import analise, comandos, cota_claude, nucleo, pergunte, redacao, relatorios
from jasei.ia import saude
import sei_relatorio
import sei_relatorio_diario as diario
import sei_relatorio_periodo as periodo
import sei_resumo

NUM = "24.6.000009315-7"
OUTRO = "26.18.000000001-1"
ASSUNTO = "Obras - Reparo de galeria"
IDENT = f"<b>{NUM}</b> - {ASSUNTO}"
BLOCO = f"<code>{NUM}</code>\n\n🗂️ Obras\n<b>Reparo de galeria</b>"   # 2026-11-26.6: bloco de 3 linhas


class Tags(HTMLParser):
    def __init__(self, teste):
        super().__init__()
        self.teste = teste
        self.abertas = []

    def handle_starttag(self, tag, attrs):
        self.abertas.append(tag)

    def handle_endtag(self, tag):
        self.teste.assertTrue(self.abertas, tag)
        self.teste.assertEqual(self.abertas.pop(), tag)


class Mensagens(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        self.pasta = self.raiz / "caixa" / "2026-11-25" / NUM.replace(".", "_")
        self.pasta.mkdir(parents=True)
        estado = self.raiz / "estado"
        estado.mkdir()
        (estado / f"{NUM.replace('.', '_')}.json").write_text(json.dumps({"pasta": str(self.pasta)}))
        p = patch.object(sei_relatorio.sei_unidades, "raiz", return_value=self.raiz)
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(nucleo, "_ASSUNTO_CACHE", {})
        p.start()
        self.addCleanup(p.stop)
        self.gravar("dados", {"numero": NUM, "tipo": "Obras", "especificacao": "Reparo de galeria"})

    def gravar(self, nome, dados):
        (self.pasta / f"{nome}.json").write_text(json.dumps(dados), encoding="utf-8")

    def assert_html(self, texto, limite=4000):
        self.assertLess(len(texto), limite)
        tags = Tags(self)
        tags.feed(texto)
        tags.close()
        self.assertEqual(tags.abertas, [])

    def test_assunto_recuperado_e_campos_indisponiveis(self):
        self.gravar("dados", {"observacao": "Erro na coleta: histórico não carregou"})
        self.gravar("analise", {"classificacao": "Não é competência da unidade (encaminhar)"})
        ident = sei_resumo.identificacao_processo(NUM, com_origem=True)
        self.assertIn("\n📤 Encaminhar", ident)   # classificação curta; sem especificação: linha omitida
        self.assertIn("Não consegui ler o histórico do SEI.", ident)
        self.gravar("analise", {"pedido": "Reparo de galeria. Anexos."})
        ident = sei_resumo.identificacao_processo(NUM, com_origem=True)
        self.assertIn(f"<code>{NUM}</code>\n\n<b>Reparo de galeria</b>", ident)   # sem classificação: linha omitida
        self.assertIn("Objeto identificado na análise.", ident)
        anterior = self.raiz / "caixa" / "2026-11-22" / self.pasta.name
        anterior.mkdir(parents=True)
        (anterior / "dados.json").write_text('{"tipo": "Obras", "especificacao": "Leitura antiga"}')
        ident = sei_resumo.identificacao_processo(NUM, com_origem=True)
        self.assertIn("🗂️ Obras\n<b>Leitura antiga</b>", ident)
        self.assertIn("Especificação da última leitura disponível.", ident)

    def test_assunto_sem_registro_e_campos_incompletos(self):
        self.assertEqual(sei_relatorio.assunto_do_processo(OUTRO), "")
        self.assertEqual(nucleo.com_assunto(f"<b>{OUTRO}</b>"), f"<b>{OUTRO}</b>")
        self.assertEqual(nucleo.identificacao_processo(OUTRO), f"<code>{OUTRO}</code>")
        self.assertEqual(sei_resumo.identificacao_processo(OUTRO), f"<code>{OUTRO}</code>")
        self.assertEqual(sei_relatorio.num_tex(OUTRO), rf"\textbf{{{OUTRO}}}")
        self.gravar("dados", {"tipo": "Obras"})
        self.assertEqual(sei_relatorio.assunto_do_processo(NUM), "Obras")
        texto = nucleo.com_assunto(f"<b>{NUM}</b>")
        self.assertEqual(texto, f"<b>{NUM}</b> - Obras")
        self.assertEqual(nucleo.com_assunto(texto), texto)
        self.assertEqual(nucleo.identificacao_processo(NUM), f"<code>{NUM}</code>\n\n🗂️ Obras")
        self.assertEqual(sei_relatorio.num_tex(NUM), rf"\textbf{{{NUM}}} - Obras - Especificação indisponível")

    def test_assunto_independente_de_outra_citacao_e_negrito(self):
        with patch.object(nucleo, "assunto_do_processo", return_value=ASSUNTO):
            texto = f"{IDENT} e <b>{OUTRO}</b>"
            self.assertEqual(nucleo.com_assunto(texto), f"{texto} - {ASSUNTO}")
            self.assertEqual(nucleo.com_assunto(IDENT), IDENT)
            self.assertEqual(nucleo.com_assunto(f"<b>{NUM}</b>"), IDENT)

    def test_saida_telegram_pdf_e_alerta_diario(self):
        che = {"numero": NUM, "de": "SEINFRA/GEREST", "atribuido": "Ana"}
        sai = {"numero": NUM, "destino": "SEINFRA/DIRPPO", "usuario_nome": "Ana"}
        self.assertIn(f"<code>{NUM}</code>\n\n🗂️ Obras\n<b>Reparo de galeria</b>\n\n📥 De GEREST\n👤 Atribuído a Ana", diario.linha_chegada(che))
        self.assertIn(f"<code>{NUM}</code>\n\n🗂️ Obras\n<b>Reparo de galeria</b>\n\n📤 Enviado para DIRPPO por Ana", diario.linha_saida(sai, {}))
        self.assertEqual(diario.identificacao_tex(che), rf"\textbf{{{NUM}}} - {ASSUNTO}")
        saidas = [{**sai, "fonte_saida": "lista"} for _ in range(60)]
        aviso, = diario.pede_atencao({"saidas": saidas, "chegadas": [], "aviso_coleta": ""})
        self.assertIn("Saídas a confirmar no SEI", aviso)
        self.assertIn("… e mais ", aviso)
        self.assertNotIn("/relatorio", aviso)
        self.assert_html(aviso)

    def dados_diario(self):
        return {
            "ini_v": {"de": 1}, "fim_v": {"de": 1}, "chegadas": [], "saidas": [],
            "respostas": dict.fromkeys(("correta", "ressalvas", "incorreta", "nao_revisada"), 0),
            "nomes": {}, "aviso_coleta": "", "totais": {}, "sobrestados": [], "retomados": [],
            "atribuicoes": {}, "por_servidor": {}, "termos": [], "ausentes": [], "dias": [date(2026, 11, 25)],
            "ini": datetime(2026, 11, 25, 8), "fim": datetime(2026, 11, 25, 17),
            "gerado": datetime(2026, 11, 25, 18),
        }

    def test_pdf_diario_aprovacao_mostra_objeto_uma_vez(self):
        d = self.dados_diario()
        d["termos"] = [{"numero": OUTRO, "classe": "Obras", "objeto": "Reparo de talude",
                        "nome": "Termo de aprovação", "data_final": date(2026, 11, 25)}]
        tex = diario.gerar_tex(d)
        self.assertEqual(tex.count("Reparo de talude"), 1)
        self.assertIn(rf"\item \textbf{{{OUTRO}}} - Obras - Reparo de talude — Termo de aprovação, assinado em 25/11", tex)

    def test_diario_automatico_prazos_antes_das_movimentacoes_sem_pdf(self):
        """02/12 (dono): o automático vai só em mensagens: sem PDF diário e sem aviso de PDF."""
        d = self.dados_diario()
        d["saidas"] = [{"numero": NUM, "fonte_saida": "lista", "destino": "DIRPPO",
                        "usuario_nome": "Ana"}]
        d["chegadas"] = [{"numero": OUTRO, "de": "GEREST"}]
        pdf = Path("diario.pdf")
        rt = relatorios.RT
        unidades = {"GEREST": ["1", "2", "4"], "GERCON": ["3"], "DIRPPO": []}
        self.enterContext(patch.object(nucleo, "BASE", self.raiz))
        self.enterContext(patch.object(rt, "ROTINA", {"em_curso": False}))
        self.enterContext(patch.object(rt, "_em_curso_profundas", return_value={("GEREST", "4")}))

        def candidatos(*, com_chave, incluir_em_curso):
            self.assertTrue(com_chave and incluir_em_curso)
            return [(i, n) for i, n in enumerate(unidades[rt.sei_unidades.ativa()])]

        for arquivo, pdf_ok, chat in ((pdf, True, 123), (pdf, True, 456)):
            ordem = Mock()
            with (self.subTest(arquivo=arquivo, pdf_ok=pdf_ok, chat=chat),
                patch.object(relatorios, "ler_relatorio_diario", return_value={}),
                patch.object(relatorios, "gravar_relatorio_diario"),
                patch.object(relatorios, "modulo_relatorio_diario", return_value=diario),
                patch.object(diario, "janela", return_value=({}, {"corte": datetime.now()})),
                patch.object(diario, "dados", return_value=d),
                patch.object(diario, "gerar_pdf", return_value=(arquivo, "")),
                patch.object(nucleo, "modulo_resumo",
                             return_value=SimpleNamespace(alerta_prazos=lambda **_: "Prazos vencidos", UNIDADE="GEREST")),
                patch.object(nucleo, "CHAT_ID", 456),
                patch.object(relatorios, "enviar_gestao_tokens"),
                patch.object(relatorios, "pode_entregar_relatorio", return_value=True),
                patch.object(relatorios.US, "filtro_exportacao", return_value=None),
                patch.object(rt.CM, "unidades_coletadas", return_value=list(unidades)),
                patch.object(rt, "_candidatos_da_unidade", side_effect=candidatos) as listar,
                patch.object(saude, "problemas", return_value={"codex6": {"motivo": "login revogado"}}),
                patch.object(nucleo, "evento"),
                patch.object(nucleo, "enviar", ordem.enviar),
                patch.object(relatorios, "enviar_pdf", ordem.anexo),
            ):
                ordem.enviar.return_value = 1
                ordem.anexo.return_value = pdf_ok
                self.assertTrue(relatorios.gerar_e_enviar_relatorio_diario([chat], True))
                chegadas, saidas, equipe = ordem.enviar.call_args_list
                relatorio = chegadas.args[0]
                self.assertIn("Saíram", saidas.args[0])
                self.assertEqual(equipe.kwargs["botoes"]["inline_keyboard"][0][0]["callback_data"], "go:planilha")
                self.assertEqual(relatorio.count("Atenção hoje"), 1)
                self.assertLess(relatorio.index("Prazos vencidos"), relatorio.index("Saídas a confirmar no SEI"))
                self.assertLess(relatorio.index("Saídas a confirmar no SEI"), relatorio.index("Chegaram"))
                self.assertEqual(ordem.anexo.call_count, 0)
                if chat == 456:
                    texto = "\n".join(c.args[0] for c in ordem.enviar.call_args_list)
                    self.assertIn("🔬 Fila da análise detalhada: 3 processos (GEREST 2 · GERCON 1 · DIRPPO 0), 1 em andamento",
                                  texto)
                    self.assertIn("codex6: login revogado", texto)
                    self.assertEqual(listar.call_count, 3)
                else:
                    self.assertNotIn("Fila da análise detalhada", relatorio)
                    self.assertNotIn("login revogado", relatorio)
                    listar.assert_not_called()

    def test_diario_reusa_contagem_fresca_mede_recontagem_e_durante_noite_mostra_hora(self):
        rt = relatorios.RT
        relogio = Mock(return_value=100)
        with (patch.object(nucleo, "BASE", self.raiz), patch.object(nucleo, "evento") as evento,
              patch.object(rt, "ROTINA", {"em_curso": False}), patch.object(rt, "_FILA_PROFUNDAS", None),
              patch.object(rt, "time", SimpleNamespace(monotonic=relogio)),
              patch.object(rt.CM, "unidades_coletadas", return_value=["GEREST"]),
              patch.object(rt, "_candidatos_da_unidade", return_value=[(0, NUM)]) as listar):
            self.assertEqual(rt.resumo_fila_aprofundamento()["por_caixa"], {"GEREST": 1})
            self.assertEqual(rt.resumo_fila_aprofundamento()["por_caixa"], {"GEREST": 1})
            listar.assert_called_once()
            evento.assert_called_once_with("rotina", etapa="fila_aprofundamento_diario", segundos=0)
            relogio.return_value += 15 * 60
            listar.return_value = [(0, NUM), (1, OUTRO)]
            self.assertEqual(rt.resumo_fila_aprofundamento()["por_caixa"], {"GEREST": 2})
            self.assertEqual(listar.call_count, 2)
            self.assertEqual(evento.call_count, 2)

            rt.invalidar_fila_profundas()
            rt.ROTINA.update(em_curso=True, etapa="profundas")
            fila = rt.resumo_fila_aprofundamento()
            self.assertEqual(fila["por_caixa"], {"GEREST": 2})
            self.assertRegex(diario.linhas_gestao_ia({"fila": fila, "problemas": {}})[0], r"2 processos.* às \d\d:\d\d$")
            self.assertEqual(listar.call_count, 2)
            self.assertEqual(evento.call_count, 2)

    def test_cartao_saida_e_revisao(self):
        reg = {"numero": NUM, "em_caixa": False,
               "saida": {"destino": "DIRPPO", "data": "2026-11-25T14:30:00", "motivo": "Encaminhamento"}}
        self.gravar("revisao", {"contexto": "saida", "tramite": {"para": "DIRPPO"},
                                "conclusao": "Resposta adequada", "recomendacoes": ["Conferir a assinatura"]})
        with patch.object(sei_resumo, "carregar", return_value=(self.pasta, reg, {}, "")):
            cartao = sei_resumo.cartao_processo(NUM)["texto"]
            revisao = sei_resumo.revisao_cartao(NUM)["texto"]
            arquivo = sei_resumo.revisao_markdown(NUM)
        self.assertIn(f"Saída da unidade</b>\n{BLOCO}", cartao)   # cartão: linha em branco após o número
        self.assertIn("Enviado para <b>DIRPPO</b> em 25/11 às 14:30", cartao)
        self.assertLess(cartao.index("Motivo registrado"), cartao.index("Tramitação e documentos"))
        self.assertLess(revisao.index("Resposta adequada"), revisao.index("Detalhes da revisão"))
        self.assertIn(f"# Revisão da saída\n\n**{NUM}** - {ASSUNTO}", arquivo)
        self.assert_html(cartao)
        self.assert_html(revisao)

    def test_alerta_revisao_numa_mensagem_com_botao_por_processo(self):
        with patch.object(nucleo, "enviar") as enviar:
            analise.avisar_revisoes_saida([(OUTRO, None, 20), (NUM, 50, None)])
        enviar.assert_called_once()
        texto = enviar.call_args.args[0]
        self.assertIn(f"\n\n{BLOCO}\n🔴 Conformidade: 50 %\n⚪ Itens que pude verificar: Sem dados\n\n", texto)
        self.assertLess(texto.index(NUM), texto.index(OUTRO))
        self.assertEqual(enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]["callback_data"], "rr:2460000093157:GEREST")

    def test_conferencia_tecnica_edita_aviso_e_reserva_legenda(self):
        r = {"ok": 2, "nc": 1, "at": 3, "nv": 4}
        with (patch.object(comandos, "tem_conferencia", return_value=True),
              patch.object(comandos, "modulo_conferencia") as modulo,
              patch.object(relatorios, "enviar_pdf", return_value=True) as pdf,
              patch.object(nucleo, "editar") as editar,
              patch.object(nucleo, "evento")):
            modulo.return_value.gerar.return_value = (Path("conferencia.pdf"), "", r)
            self.assertTrue(comandos.enviar_relatorio_conferencia(NUM, aviso=15))
            editar.assert_called_once_with(15, "✅ Conferência técnica pronta. O PDF está abaixo.")
            legenda = pdf.call_args.args[2]
            self.assertIn(BLOCO, legenda)
            self.assertIn("4 sem dados para verificar", legenda)
            self.assert_html(legenda, 1000)
            modulo.return_value.gerar.return_value = (None, "/pasta/interna", {})
            self.assertFalse(comandos.enviar_relatorio_conferencia(NUM, aviso=15))
            self.assertIn("Relatório técnico indisponível", editar.call_args.args[1])
            self.assertNotIn("/pasta", editar.call_args.args[1])

    def test_calculos_abre_cartao_e_identifica_planilha(self):
        self.gravar("conferencia_calculos", {"contagem": {"OK": 2}})
        (self.pasta / "conferencia_calculos.xlsx").touch()
        with (patch.object(nucleo, "enviar") as enviar,
              patch.object(comandos, "_filtrar", side_effect=lambda b: {"inline_keyboard": b}),
              patch.object(nucleo, "enviar_arquivo") as anexo):
            analise.enviar_conferencia(NUM, self.pasta)
        self.assertIn(f"Conferência dos cálculos</b>\n\n{BLOCO}\n\n❌", enviar.call_args.args[0])
        self.assertEqual(enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][1]["callback_data"], "pc:2460000093157")
        self.assertIn(f"{NUM} - {ASSUNTO}", anexo.call_args.args[1])

    def test_painel_e_prazos_mantem_itens_inteiros(self):
        itens = [{"Processo": NUM, "_prazo": {"_data": datetime.now()}, "_resp": "R" * 60,
                  "_etapa": "chefia", "_assinar": "Des", "_etapa_desde": datetime(2026, 1, 1)}] * 40
        with (patch.object(sei_resumo, "processos_na_caixa", return_value=itens),
              patch.object(sei_resumo, "prazo_urgente", return_value=True),
              patch.object(sei_resumo, "prazo_txt", return_value="Prazo vencido"),
              patch.object(sei_resumo, "filtrar_caixa", return_value=([], ""))):
            for texto in (sei_resumo.painel()[0], sei_resumo.gargalos()[0],
                          sei_resumo.reuniao(), sei_resumo.alerta_prazos()):
                self.assert_html(texto)
                self.assertIn(BLOCO, texto)
        aviso = sei_resumo.limitar_itens("Título", [IDENT] * 100)
        self.assertIn("e mais ", aviso)
        self.assert_html(aviso)

    def test_acompanhamento_poe_atalho_abaixo_e_escapa(self):
        item = {"numero": NUM, "unidade_atual": "A & B", "nota": "Lote <3"}
        linhas = relatorios.acomp_texto_novidades([("2460000093157", item, [{"descricao": "<interno>"}])])
        self.assertIn(f"{BLOCO}\n📍 A &amp; B", linhas[0])
        self.assertIn("Lote &lt;3", linhas[0])
        self.assert_html(linhas[0])

    def test_erros_sem_detalhe_para_servidor(self):
        with patch.object(comandos.US, "nivel_de", return_value="servidor"):
            for codigo, bruto in ((127, "claude not found"), (1, "login"), (1, "/pasta <erro>")):
                texto = cota_claude.explicar_claude(codigo, bruto)
                for proibido in ("terminal", "CLAUDE_BIN", "/pasta", "Código"):
                    self.assertNotIn(proibido, texto)
            self.assertEqual(comandos.detalhe_erro("/pasta <erro>"), "")
        with patch.object(comandos.US, "nivel_de", return_value="admin"):
            self.assertEqual(comandos.detalhe_erro("<erro>"), "\n<code>&lt;erro&gt;</code>")

    def test_minutas_indice_e_emoji_inteiro(self):
        self.gravar("dados", {"tipo": "Projeto - Obras", "especificacao": "Reparo de galeria"})
        minutas = self.pasta / "minutas"
        minutas.mkdir()
        (minutas / "m1.json").write_text(json.dumps( {"status": "em_revisao", "numero": NUM, "tipo": "Despacho", "id": "m1"}))
        with (patch.object(redacao, "pasta_minutas", return_value=minutas),
              patch.object(redacao, "STATUS_MINUTA", {"em_revisao": "✍️ Em revisão"}),
              patch.object(nucleo, "enviar") as enviar):
            redacao.cmd_minutas()
        self.assertIn(f"1. <code>{NUM}</code>\n\n🗂️ Projeto - Obras\n<b>Reparo de galeria</b>", enviar.call_args.args[0])
        botao = enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]
        self.assertEqual(botao["text"], "✍️ 1. Despacho · Reparo de galeria")
        self.assertEqual(botao["callback_data"], "mm:m1")

    def test_minuta_com_status_vazio_e_processo_sem_especificacao(self):
        minutas = self.pasta / "minutas"
        minutas.mkdir()
        (minutas / "m1.json").write_text(json.dumps( {"status": "", "numero": OUTRO, "tipo": "Despacho", "id": "m1"}))
        with (patch.object(redacao, "pasta_minutas", return_value=minutas),
              patch.object(nucleo, "enviar") as enviar):
            redacao.cmd_minutas()
        self.assertEqual(enviar.call_args.kwargs["botoes"]["inline_keyboard"][0][0]["text"], "📝 1. Despacho")

    def test_botoes_da_leve_usam_especificacao_e_limite_de_20(self):
        self.gravar("dados", {"tipo": "Projeto - Obras", "especificacao": "Reparo de galeria na avenida"})
        with (patch.object(comandos, "_filtrar", side_effect=lambda b: {"inline_keyboard": b}),
              patch.object(nucleo, "enviar") as enviar):
            analise.cartoes_da_leve([NUM, OUTRO], [])
        botoes = enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        self.assertEqual(botoes[0][0]["text"], "🗂️ 1. Reparo de galeria")
        self.assertEqual(botoes[1][0]["text"], "🗂️ 2")

    def test_pergunte_escapa_html_formata_e_preserva_numero(self):
        resposta = ("**Prazo** <valor> & dados. " * 120) + f"\n\n**{NUM}** chegou.\n\nOutro parágrafo."
        pedacos = pergunte.formatar_resposta(resposta, 700)
        self.assertGreater(len(pedacos), 1)
        texto = "\n".join(pedacos)
        self.assertIn("<b>Prazo</b> &lt;valor&gt; &amp; dados.", texto)
        self.assertIn(IDENT, texto)
        for parte in pedacos:
            self.assert_html(parte, 701)

    def test_novidades_e_busca_identificam_processo_e_movem_atalho(self):
        novidades = {"dia": "2026-11-25", "comparado_com": "2026-11-24",
                     "novos": [{"numero": NUM, "remetente": "DIRPPO", "dias": 3}],
                     "sairam": [{"numero": NUM, "destino": "GEREST", "sem_documento": True}]}
        (self.pasta.parent / "_novidades.json").write_text(json.dumps(novidades))
        with (patch.object(sei_resumo, "caixa_dir", return_value=self.raiz / "caixa"),
              patch.object(sei_resumo, "processos_na_caixa", return_value=[
                  {"Processo": NUM, "Classificação": ""}])):
            textos = sei_resumo.novidades_mensagens()
        texto = "\n".join(textos)
        self.assertIn(f"{BLOCO}\n📥 Chegou há 3 dias\n↪️ Enviado por DIRPPO", texto)
        self.assertIn(f"Saída sem documento oficial da {sei_resumo.un()}", texto)
        self.assertIn("1 processo aguarda análise", texto)
        self.assertNotIn("/analisar", texto)
        for texto in textos:
            self.assert_html(texto)
        resultado = {"total": 1, "termos": ["galeria"], "resultados": [
            {"numero": NUM, "pasta": str(self.pasta), "onde": ["principal"], "trecho": "galeria"}]}
        with patch("sei_busca.buscar", return_value=resultado):
            texto = "\n".join(sei_resumo.busca_mensagens("galeria"))
        self.assertIn(f"{BLOCO}\n📍 Achei em:", texto)
        self.assertEqual(texto.count("Reparo de galeria"), 1)       # o assunto não se repete (bloco de 3 linhas)
        self.assert_html(texto)

    def test_mensal_abrevia_lista_por_processo_ja_com_assunto(self):
        saidas = [{"numero": OUTRO, "classe": "Obras", "assunto": "Projeto",
                   "resposta": {"nivel": "incorreta", "ponto": "<ponto> " * 20}}] * 50
        d = {"nome": "Ana", "funcao": "processamento", "uteis": 1, "fora": 0, "carga": 1,
             "antigos": 0, "vencidos": 0, "afast": [], "parcial": False, "tipos": {}, "saidas": saidas,
             "cont": {}, "rs": {"correta": 0, "ressalvas": 0, "incorreta": 50, "nao_revisada": 0},
             "em_curso": False, "processos": [OUTRO], "leads": []}
        with (patch.object(periodo, "_avaliacao", return_value=[]),
              patch.object(periodo, "_pares", return_value=[])):
            texto = periodo.servidor_mes("ana", 2026, 11, d)
        self.assertIn(f"<code>{OUTRO}</code>\n\n🗂️ Obras\n<b>Projeto</b>\n❌ Problema na resposta: <i>&lt;ponto&gt;", texto)
        self.assertIn("… e mais ", texto)
        for bloco in sei_resumo.juntar(texto.split("\n\n"), 3500):
            self.assert_html(nucleo.com_assunto(bloco))

    def test_leve_identifica_a_caixa_e_as_movimentacoes_no_painel(self):
        from jasei import rotinas
        mov = {"novos": [NUM], "subiram": [NUM, OUTRO], "sairam": [OUTRO]}
        painel = Mock()

        def rodar(nome, cmd, fim, *, ao_ler, **kwargs):
            ao_ler("LEVE: " + json.dumps(mov))
            fim(0, [])

        with (patch.object(comandos, "unidades_coletadas", return_value=["GERAAM"]),
              patch.object(nucleo, "rodar_em_segundo_plano", side_effect=rodar),
              patch.object(nucleo, "Painel", return_value=painel),
              patch.object(nucleo, "ANALISE_ATIVA", False),
              patch.object(nucleo, "identificacao_processo", side_effect=str),
              patch.object(nucleo, "tarefa", nucleo.Tarefa()),
              patch.object(nucleo, "evento"),
              patch.object(rotinas.AN, "cartoes_da_leve"),
              patch.object(comandos, "gerar_planilha_silenciosa")):
            rotinas.conferencia_leve()
        self.assertIn("GERAAM", painel.titulo)
        texto = painel.concluir.call_args.args[0]
        self.assertIn("Entradas (1)", texto)
        self.assertIn("Mudaram de posição na caixa (2)", texto)
        self.assertIn("Saídas (1)", texto)
