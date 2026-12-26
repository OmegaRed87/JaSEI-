"""Queima da sobra semanal com relógio, leituras e executores simulados."""
import json
import os
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_bot  # noqa: F401
import sei_unidades
from ferramentas import pedido_curto
from jasei import analise as AN, nucleo as N, rotinas as RT
from jasei.ia import catalogo, cotas, piloto
from dados_analise import cartao


DIA = datetime(2026, 12, 13)
VIRA = DIA.replace(hour=15)
NUMERO = "26.18.000000001-1"
OUTRO = "26.18.000000002-2"
CONTAS = {"conta1": VIRA}
RESTRICOES = {"contas": ["conta1"], "queima_diurna": True}


class QueimaDiurnaTests(unittest.TestCase):
    def trocar(self, alvo, nome, *args, **kwargs):
        return self.enterContext(patch.object(alvo, nome, *args, **kwargs))

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.agora = DIA.replace(hour=8)
        self.leituras = {}
        self.pastas = {}
        self.trocar(N, "BASE", self.base)
        self.trocar(sei_unidades, "BASE", self.base)
        self.enterContext(sei_unidades.usar("GEREST"))
        self.trocar(N, "tarefa", N.Tarefa())
        self.trocar(N, "analise_da_fila", N.Tarefa())
        self.trocar(N, "analise_de_fundo", N.Tarefa())
        self.trocar(N, "ANALISE_ATIVA", True)
        self.trocar(N, "KILL", {"ativo": False})
        self.trocar(N, "ROTINA_DIAS", tuple(range(7)))
        self.eventos = self.trocar(N, "evento")
        self.trocar(RT, "ROTINA", {})
        self.trocar(RT, "MINUC", {"ativa": False})
        self.trocar(RT, "RECUSAS_QUEIMA_DIURNA", {})
        self.trocar(RT, "_ESTOQUE_QUEIMA", {})
        self.trocar(RT, "ULTIMA_CAIXA_TRIAGEM_DIURNA", None)
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST"])
        self.trocar(RT.CM, "fundo_pausado_ate", return_value=0)
        self.trocar(AN, "rotina_estendida", return_value=None)
        self.trocar(AN, "pasta_do_processo", side_effect=lambda n: self.pastas.get((sei_unidades.ativa(), n)))
        self.trocar(AN, "acesso_processo_avulso", return_value=True)
        self.trocar(piloto, "ligado", return_value=True)
        self.trocar(piloto, "no_piloto", return_value=True)
        self.trocar(piloto, "contas_com_login", return_value={"conta1", "conta2", "conta3"})
        self.trocar(cotas, "leituras", side_effect=lambda agora: self.leituras)
        self.trocar(piloto.descoberta, "ler_inventario", return_value={})
        self.trocar(piloto.historico, "custo_previsto", return_value={"janela": 0.05, "semana": 0.05})
        self.trocar(piloto.historico, "registrar")
        self.trocar(piloto, "_renovar_sonda")
        self.trocar(piloto, "_sincronizar_reinicio")
        for nome in ("_DEBITOS", "_RESERVAS", "_POR_IDENT", "_BLOQUEIOS", "_PROXIMA_SONDA"):
            self.trocar(piloto, nome, {})
        for nome in ("_GRUPOS_VERIFICADOS", "_SONDAS_ATIVAS"):
            self.trocar(piloto, nome, set())
        self.cfg = deepcopy(catalogo.PADRAO)
        self.trocar(catalogo, "ler_piloto", return_value=self.cfg)

        teste = self

        class Relogio(datetime):
            @classmethod
            def now(cls, tz=None):
                return teste.agora if tz is None else teste.agora.astimezone(tz)

        for modulo in (RT, AN, piloto):
            self.trocar(modulo, "datetime", Relogio)

    def leitura(self, conta, vira=VIRA, **campos):
        self.leituras[conta] = dict(
            {"valida": True, "janela": 0.41, "semana": 0.50, "janela_vira": self.agora + timedelta(hours=3),
             "semana_vira": vira, "lido_em": self.agora}, **campos)

    def coletado(self, numero, *, em_caixa=True, **dados):
        pasta = sei_unidades.raiz() / "caixa" / DIA.date().isoformat() / numero
        pasta.mkdir(parents=True, exist_ok=True)
        N._gravar_json_atomico(pasta / "dados.json", {"numero": numero, "em_caixa": em_caixa, **dados})
        (pasta / "para_analise.txt").write_text("Coleta local.", encoding="utf-8")
        self.pastas[sei_unidades.ativa(), numero] = pasta
        return pasta

    def publicar(self, pasta, profundidade="completa"):
        arq = pasta / "analise.json"
        N._gravar_json_atomico(arq, cartao(pedido="Analisar o projeto", profundidade=profundidade))
        os.utime(arq, (self.agora.timestamp(), self.agora.timestamp()))

    def passagem(self):
        class FimDaPassagem(BaseException):
            pass

        with patch.object(RT.time, "sleep", side_effect=[None, FimDaPassagem]):
            with self.assertRaises(FimDaPassagem):
                RT.laco_fundo()

    def test_horario_da_queima_e_tetos(self):
        for hora, minuto, esperado in [(4, 59, {}), (5, 0, {}), (6, 59, {}), (7, 0, CONTAS),
                                       (8, 0, CONTAS), (14, 59, CONTAS), (15, 0, {})]:
            with self.subTest(hora=hora, minuto=minuto):
                self.agora = DIA.replace(hour=hora, minute=minuto)
                self.leitura("conta1")
                self.leitura("conta2", VIRA + timedelta(days=1))
                self.leitura("conta3", valida=False)
                self.assertEqual(RT.contas_da_queima_diurna(self.agora), esperado)
        for horario, janela, semana in [(DIA.replace(hour=9, minute=59), 0.60, 0.99),
                                        (DIA.replace(hour=10), 0.60, 0.99)]:
            with self.subTest(horario=horario):
                comum = cotas.tetos({"semana_vira": VIRA}, horario, noite=False, interativo=False)
                queima = cotas.tetos({"semana_vira": VIRA}, horario, noite=False, interativo=False,
                                    queima_diurna=True)
                self.assertEqual(comum, queima)
                self.assertEqual((queima["janela"], queima["semana"]), (janela, semana))
        self.agora = DIA.replace(hour=19)
        self.leitura("conta1", (DIA + timedelta(days=1)).replace(hour=3, minute=35))
        self.assertEqual(RT.contas_da_queima_diurna(self.agora), {})
        # 13/12/2026: conta já no limite da semana não entra na queima (não suspende o fundo das outras).
        self.agora = DIA.replace(hour=11)
        self.leitura("conta1", semana=1.0)
        self.assertEqual(RT.contas_da_queima_diurna(self.agora), {})

    def test_duas_contas_em_reta_e_virada_durante_o_processo(self):
        self.leitura("conta1")
        self.leitura("conta2", VIRA + timedelta(hours=1), janela_vira=self.agora + timedelta(minutes=20))
        contas = RT.contas_da_queima_diurna(self.agora)
        self.assertEqual(contas, {"conta1": VIRA, "conta2": VIRA + timedelta(hours=1)})
        restricoes = {"contas": list(contas), "queima_diurna": True}
        with piloto.chamada("analise", interativo=False, restricoes=restricoes) as d:
            self.assertEqual(d.get("conta"), "conta1")
            self.assertEqual(N.tarefa_atual().prazo_claude, VIRA.timestamp())
        self.assertIsNone(N.tarefa_atual().prazo_claude)
        self.agora = VIRA
        self.leitura("conta1", VIRA + timedelta(days=7), janela=0.01)
        self.leitura("conta2", VIRA + timedelta(hours=1))
        with piloto.chamada("analise", interativo=False, restricoes=restricoes) as d:
            self.assertEqual(d.get("conta"), "conta2")

    def test_conta_sem_folga_nao_entra_e_deixa_o_fundo_rodar_sem_acesso_ao_sei(self):
        self.coletado(NUMERO)
        fila = AN.guardar_para_a_noite([NUMERO])
        self.leitura("conta1", janela=0.01, semana=0.989)
        self.leitura("conta2", VIRA + timedelta(days=2), janela=0.01, semana=0.01)
        claude = self.trocar(AN, "rodar_claude")
        ag = self.trocar(AN.AG, "rodar")
        fundo = self.trocar(RT, "_fundo_pelo_piloto")
        coleta = self.trocar(RT.CM, "coletar_unidade")
        self.assertEqual(RT.contas_da_queima_diurna(self.agora), {})
        self.passagem()
        claude.assert_not_called()
        ag.assert_not_called()
        fundo.assert_called_once()
        coleta.assert_not_called()
        self.assertEqual(AN.ler_fila_da_noite(), fila)
        eventos = [c.kwargs for c in self.eventos.call_args_list if c.args == ("queima_diurna",)]
        self.assertEqual(eventos, [])
        self.agora = DIA.replace(hour=10)
        self.leitura("conta1", janela=0.58)          # 26/12/2026: 0,58 + 0,05 passa dos 60 % também na reta final
        with piloto.chamada("analise", interativo=False, restricoes=RESTRICOES) as d:
            self.assertFalse(d["ok"])
        self.leitura("conta1", janela=0.50)
        with piloto.chamada("analise", interativo=False, restricoes=RESTRICOES) as d:
            self.assertEqual(d.get("conta"), "conta1")
        self.leitura("conta1", bloqueado_ate=VIRA)
        with piloto.chamada("analise", interativo=False, restricoes=RESTRICOES) as d:
            self.assertFalse(d["ok"])

    def test_fundo_roda_na_mesma_passagem_se_queima_sem_alvo_ou_oferta(self):
        self.leitura("conta1")
        self.assertEqual(RT.contas_da_queima_diurna(self.agora), CONTAS)
        fundo = self.trocar(RT, "_fundo_pelo_piloto")
        self.passagem()
        fundo.assert_called_once()
        self.coletado(NUMERO)
        AN.guardar_para_a_noite([NUMERO])
        tentar = self.trocar(AN, "analisar_processo_agora", return_value=(
            False, AN.EsperaIA({"motivo": "sem oferta para este porte"}, item=NUMERO)))
        self.passagem()
        tentar.assert_called_once()
        self.assertEqual(fundo.call_count, 2)

    def test_queima_escolhe_a_prioridade_global_da_fila_guardada(self):
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        self.coletado(NUMERO, dias_na_unidade=20)
        AN.guardar_para_a_noite([NUMERO])
        with sei_unidades.usar("GERCON"):
            pasta = self.coletado(OUTRO)
            analise = pasta / "analise.json"
            analise.write_text(json.dumps({"prioridade_motivo": "decisao_prazo", "pedido": "Decisão judicial"}))
            anterior = (self.agora - timedelta(days=1)).timestamp()
            os.utime(analise, (anterior, anterior))
            AN.guardar_para_a_noite([OUTRO])
        self.assertEqual(RT._alvo_da_queima_diurna(), ("GERCON", OUTRO, "analisar-processo.md"))

    def test_analise_contexto_e_pedido_curto_usam_so_a_conta_em_reta(self):
        pasta = self.coletado(NUMERO, relacionados_sei=[{"processo": OUTRO}])
        relacionada = self.coletado(OUTRO)
        AN.guardar_para_a_noite([NUMERO])
        self.agora += timedelta(minutes=1)
        self.leitura("conta1")
        self.leitura("conta2", VIRA + timedelta(days=1), janela=0.0, semana=0.0)
        roteiro = self.base / ".claude/commands/contexto-relacionados.md"
        roteiro.parent.mkdir(parents=True)
        roteiro.write_text("Faça o contexto.", encoding="utf-8")
        self.trocar(AN, "achar_pasta_relacionada", return_value=relacionada)
        self.trocar(pedido_curto, "pasta_vigente_da_caixa", return_value=pasta)
        self.trocar(AN, "_pasta_avulsa_restrita", return_value=False)
        self.trocar(AN, "achar_claude", return_value="claude")
        self.trocar(AN, "instrucao_de", return_value="Faça a análise.")
        self.trocar(AN, "carimbar_modelo")
        self.trocar(piloto, "decidir", wraps=piloto.decidir)
        executados = []

        def avulsa(*args, decisao_piloto, **kwargs):
            executados.append((decisao_piloto["tarefa"], decisao_piloto["conta"]))
            self.assertFalse(N.tarefa_atual().chrome)
            if decisao_piloto["tarefa"] == "contexto":
                return {"relacionados_contexto.md": f"Contexto de {OUTRO}"}
            return {pedido_curto.SAIDA: json.dumps({NUMERO: "Análise de projeto"})}

        def analisar(*args, **kwargs):
            executados.append(("analise", AN.CLAUDE_PEDIDO.valor["piloto"]["conta"]))
            self.publicar(AN.CLAUDE_PEDIDO.valor["pasta_saida"])
            return 0, "ok"

        self.trocar(AN, "executar_arquivos_avulsos", side_effect=avulsa)
        self.trocar(AN, "rodar_claude", side_effect=analisar)
        self.passagem()
        self.assertEqual(executados, [("contexto", "conta1"), ("analise", "conta1"), ("pedido_curto", "conta1")])
        self.assertEqual(AN.ler_fila_da_noite(), {})
        for chamada in piloto.decidir.call_args_list:
            self.assertEqual(chamada.kwargs["restricoes"], RESTRICOES)


    def test_profunda_recolhe_um_lote_e_libera_vaga_e_trava_entre_passagens(self):
        documentos = [{"nome": f"Memorial {i}", "id": str(i), "arquivo": f"{i:03d}.txt"}
                      for i in range(1, N.MINUCIOSA_LOTE_ITENS + 2)]
        pasta = self.coletado(NUMERO, documentos=documentos)
        (pasta / "documentos").mkdir()
        for doc in documentos:
            (pasta / "documentos" / doc["arquivo"]).write_text(doc["nome"])
        self.leitura("conta1")
        self.trocar(RT, "_alvo_da_queima_diurna", return_value=("GEREST", NUMERO, "analisar-minucioso.md"))
        self.trocar(AN, "_prazo_claude", return_value=float("inf"))
        self.trocar(AN, "instrucao_de", return_value="Faça a profunda.")
        self.trocar(piloto, "no_piloto", side_effect=lambda t: t != "pedido_curto")
        self.trocar(AN, "carimbar_arquivo")
        vistos = []

        def rodada(trabalho, instrucao, painel, decisao, *, manual):
            self.assertTrue(N.analise_de_fundo.ocupada())
            self.assertEqual(decisao["conta"], "conta1")
            vistos.append(list(trabalho.lote()))
            trabalho.iniciar(json.loads((trabalho.rodada / "tentativa.json").read_text()))
            for chave, item in trabalho.lote().items():
                N._gravar_json_atomico(trabalho.area / "itens" / trabalho.nome_item(chave), {
                    "chave": chave, "achado": f"Achado do {item['documento']}",
                    "evidencia": {"fonte": f"processo/documentos/{item['fonte']}", "localizacao": "página 1"},
                })
            self.publicar(trabalho.area, "minuciosa")
            return 0, ""

        rodar = self.trocar(AN, "_rodar_etapas_minuciosa", side_effect=rodada)
        self.assertTrue(RT.queima_diurna(CONTAS))   # 13/12 (Astra): lote com progresso conta como feito (volta em 20 s)
        rodar.assert_called_once()
        self.assertFalse(N.analise_de_fundo.ocupada())
        trava = RT.trava_processo(NUMERO)
        self.assertTrue(trava.acquire(blocking=False))
        trava.release()
        manifesto = AN.etapas.ler(NUMERO, "minuciosa")
        self.assertEqual(len(manifesto["concluidos"]), N.MINUCIOSA_LOTE_ITENS)
        self.assertEqual(len(manifesto["pendentes"]), 1)
        self.assertTrue(RT.queima_diurna(CONTAS))
        self.assertEqual(vistos[1], manifesto["pendentes"])
        self.assertFalse(N.analise_de_fundo.ocupada())

    def test_recusa_pula_candidato_e_avanca_para_outra_caixa_ate_o_prazo(self):
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        self.coletado(NUMERO)
        AN.guardar_para_a_noite([NUMERO])
        with sei_unidades.usar("GERCON"):
            outro = self.coletado(OUTRO)
            AN.guardar_para_a_noite([OUTRO])
        self.leitura("conta1")
        prazo = self.agora + timedelta(minutes=20)
        execucoes = []

        def analisar(numero, **kwargs):
            execucoes.append((sei_unidades.ativa(), numero))
            if numero == NUMERO:
                return False, AN.EsperaIA({"motivo": "Sem oferta para empreendimento", "espera_ate": VIRA,
                                           "proxima_tentativa": prazo}, item=numero)
            self.publicar(outro)
            return True, ""

        self.trocar(piloto, "no_piloto", side_effect=lambda t: t != "pedido_curto")
        self.trocar(AN, "analisar_processo_agora", side_effect=analisar)
        self.passagem()
        self.agora += timedelta(minutes=5)
        self.passagem()
        self.agora = prazo
        self.leitura("conta1")
        self.passagem()
        self.assertEqual(execucoes, [("GEREST", NUMERO), ("GERCON", OUTRO), ("GEREST", NUMERO)])
        self.assertIn(NUMERO, AN.pendentes_da_noite())

    def test_readmissao_gemini_restringe_os_slots_da_mesma_cota(self):
        self.trocar(piloto, "contas_com_login", return_value={"agy", "agy2"})
        self.cfg["contas"]["agy2"]["grupo_cota"] = "agy"
        self.leitura("agy", grupo="Gemini Models")
        self.leitura("agy2", VIRA + timedelta(days=1), grupo="Gemini Models")
        restricoes = {"contas": ["agy"], "queima_diurna": True}
        with piloto.chamada("analise", interativo=False, restricoes=restricoes) as d:
            self.assertEqual(d.get("conta"), "agy")
            piloto.encerrar_tentativa(d)
            with patch.object(piloto, "decidir", wraps=piloto.decidir) as decidir:
                nova = piloto.readmitir(d, contas=["agy", "agy2"], grupo=("gemini", "agy", "Gemini Models"),
                                        leitura_minima=self.agora)
                self.assertEqual(nova.get("conta"), "agy")
                self.assertEqual(decidir.call_args.kwargs["restricoes"], restricoes)

    def test_profunda_diurna_recusa_previa_cortada_e_inventario_conta_folhas_faltantes(self):
        import sei_dwg

        pasta = self.coletado(NUMERO, documentos=[
            {"id": "123", "ordem": 1, "nome": "Projeto (1234567)", "desenho": True,
             "arquivo": "001.txt", "imagens": ["001_img_p1.png"], "formato": "pdf"},
        ])
        (pasta / "documentos").mkdir()
        (pasta / "documentos" / "001.txt").write_text("[Desenho/prancha: 1 de 3 folhas]")
        (pasta / "documentos" / "001_img_p1.png").write_bytes(b"imagem")
        self.leitura("conta1")
        roteiro = self.base / ".claude/commands/analisar-minucioso.md"
        roteiro.parent.mkdir(parents=True)
        roteiro.write_text("Faça a análise de $ARGUMENTS.", encoding="utf-8")
        resumo = N.modulo_resumo()
        self.trocar(N, "modulo_resumo", return_value=resumo)
        self.trocar(resumo, "gerar_mapa")
        self.trocar(resumo, "relacionados_auto", return_value=[])
        self.trocar(AN, "aviso_roteiro", return_value="")
        cad = self.trocar(sei_dwg, "preparar", return_value={"total": 1, "lidos": ["001"], "sem_arquivo": [],
                                                            "falhas": [], "pendentes_tempo": [], "incertos": []})
        self.trocar(N, "_recarregar", side_effect=lambda modulo: modulo)
        cortada = AN.subprocess.CompletedProcess([], 0, stdout="CORTADAS: 123")
        subprocesso = self.trocar(AN.subprocess, "run", return_value=cortada)
        rodar = self.trocar(AN, "_rodar_etapas_minuciosa", return_value=(1, "falha"))
        ok, espera = AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", restricoes=RESTRICOES)
        rodar.assert_not_called()
        self.assertFalse(ok)
        self.assertIsInstance(espera, AN.EsperaIA)
        self.assertFalse((pasta / "analise.json").exists())
        cad.assert_called_once_with(pasta, baixar=None)
        self.assertEqual([c.args[0][2:] for c in subprocesso.call_args_list], [["--mais-imagens", NUMERO, "--integral"]])
        folhas = [item["fonte"] for item in RT.inventario_minuciosa(pasta).values() if "folha" in item]
        self.assertEqual(folhas, ["001_img_p1.png", None, None])

        subprocesso.reset_mock()
        completa = AN.subprocess.CompletedProcess([], 0, stdout="IMAGENS: 3")
        subprocesso.side_effect = [cortada, completa, completa]
        AN.instrucao_de("analisar-minucioso.md", NUMERO, pasta, recorte=True, por_etapas=True)
        self.assertEqual([c.args[0][2:] for c in subprocesso.call_args_list],
                         [["--mais-imagens", NUMERO, "--integral"], ["--guardar-desenhos", NUMERO, "123"],
                          ["--mais-imagens", NUMERO, "--integral"]])

    def test_inventario_de_pdf_misto_completo_so_conta_as_pranchas(self):
        imagens = [f"001_img_p{i}.png" for i in range(1, 4)]
        pasta = self.coletado(NUMERO, documentos=[
            {"id": "123", "ordem": 1, "nome": "Projeto (1234567)", "desenho": True,
             "arquivo": "001.txt", "imagens": imagens, "formato": "pdf"},
        ])
        docs = pasta / "documentos"
        docs.mkdir()
        (docs / "001.txt").write_text("[Desenho/prancha: 1 de 3 folhas]\n"
                                      "--- página 1 ---\nTexto\n--- página 2 ---\nTexto\n--- página 3 ---\n")
        for imagem, tamanho in zip(imagens, (100, 100, 200)):
            cabecalho = bytes(16) + tamanho.to_bytes(4, "big") * 2
            (docs / imagem).write_bytes(cabecalho)
        folhas = [item["fonte"] for item in RT.inventario_minuciosa(pasta).values() if "folha" in item]
        self.assertEqual(folhas, ["001_img_p3.png"])

    def test_processo_analisado_as_11_sai_da_fila_sem_ia(self):
        pasta = self.coletado(NUMERO)
        AN.guardar_para_a_noite([NUMERO])
        self.agora = DIA.replace(hour=11)
        self.publicar(pasta)
        self.leitura("conta1")
        self.trocar(RT, "candidatos_minuciosa", return_value=[("GEREST", NUMERO)])
        decidir = self.trocar(piloto, "decidir")
        self.passagem()
        decidir.assert_not_called()
        self.assertEqual(AN.ler_fila_da_noite(), {})

    def test_lacuna_sem_solucao_nao_repete_a_analise_no_mesmo_dia(self):
        # 21/12/2026: um despacho sem acesso deixava a leitura parcial e a queima refez a análise 13 vezes.
        pasta = self.coletado(NUMERO)
        AN.guardar_para_a_noite([NUMERO])
        self.leitura("conta1")

        def analisar(numero, **kwargs):
            N._gravar_json_atomico(pasta / "analise.json", cartao(
                pedido="Analisar o projeto", profundidade="completa",
                cobertura={"documentos_total": 2, "documentos_lidos": 1, "pranchas_total": 0, "pranchas_conferidas": 0, "nao_lidos": [
                    {"documento": "Despacho 1", "motivo": "sem acesso"}]}))
            os.utime(pasta / "analise.json", (self.agora.timestamp(),) * 2)
            return True, ""

        self.trocar(piloto, "no_piloto", side_effect=lambda t: t != "pedido_curto")
        analises = self.trocar(AN, "analisar_processo_agora", side_effect=analisar)
        self.trocar(RT, "candidatos_minuciosa", return_value=[])
        for _ in range(3):
            self.passagem()
            self.agora += timedelta(minutes=5)
        self.assertEqual(analises.call_count, 1)
        self.assertEqual(AN.pendentes_da_noite(), {})
        AN.guardar_para_a_noite([NUMERO])           # movimentação nova reabre o processo
        self.assertIn(NUMERO, AN.pendentes_da_noite())

    def test_lacuna_so_reabre_com_documento_novo_e_aprofundada_pela_metade_continua(self):
        pasta = self.coletado(NUMERO, documentos=[{"id": "1", "versao_texto": "a"}])
        inscricao = AN.guardar_para_a_noite([NUMERO])[NUMERO]
        lacuna = {"documentos_total": 2, "documentos_lidos": 1, "pranchas_total": 0, "pranchas_conferidas": 0,
                  "nao_lidos": [{"documento": "Despacho 1", "motivo": "sem acesso"}]}

        def atende(**campos):
            N._gravar_json_atomico(pasta / "analise.json", cartao(
                pedido="Analisar o projeto", cobertura=lacuna, versoes_texto={"1": "a"}, **campos))
            os.utime(pasta / "analise.json", (self.agora.timestamp(),) * 2)
            return AN._fila_noite_validada(NUMERO, inscricao)

        self.assertFalse(atende(profundidade="minuciosa parcial"))
        self.assertFalse(atende(profundidade="triagem"))
        self.assertTrue(atende(profundidade="completa"))
        self.assertTrue(atende(profundidade="minuciosa"))
        N._gravar_json_atomico(pasta / "dados.json", {"numero": NUMERO, "em_caixa": True, "documentos": [
            {"id": "1", "versao_texto": "a"}, {"id": "2", "versao_texto": "b"}]})
        self.assertFalse(AN._fila_noite_validada(NUMERO, inscricao))

    def test_reinscricao_atualiza_so_a_entrada_ja_atendida(self):
        pasta = self.coletado(NUMERO)
        outra = self.coletado(OUTRO)
        self.agora = self.agora.replace(microsecond=100_000)
        entradas = AN.guardar_para_a_noite([NUMERO, OUTRO])
        self.agora = self.agora.replace(microsecond=200_000)
        self.publicar(pasta)
        self.publicar(outra, "triagem")
        self.agora = self.agora.replace(microsecond=800_000)
        atual = AN.guardar_para_a_noite([NUMERO, OUTRO])
        self.assertEqual(atual, {NUMERO: self.agora.isoformat(), OUTRO: entradas[OUTRO]})
        self.assertEqual(AN.pendentes_da_noite(), atual)

    def test_ordem_das_caixas_triagens_e_profundas(self):
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        saiu = self.coletado(NUMERO)
        N._gravar_json_atomico(N.modulo_resumo()._arquivo_estado_processo(NUMERO), {"em_caixa": False})
        AN.guardar_para_a_noite([NUMERO])
        antiga = self.coletado(OUTRO)
        self.publicar(antiga, "triagem")
        with sei_unidades.usar("GERCON"):
            pendente = self.coletado(NUMERO)
            AN.guardar_para_a_noite([NUMERO])
        self.agora += timedelta(minutes=1)
        self.leitura("conta1")
        N._gravar_json_atomico(N.modulo_resumo()._arquivo_estado_processo(OUTRO),
                               {"numero": OUTRO, "em_caixa": True, "pasta": str(antiga)})
        self.trocar(RT, "candidatos_minuciosa", return_value=[("GEREST", NUMERO), ("GERCON", NUMERO)])
        self.trocar(piloto, "no_piloto", side_effect=lambda t: t != "pedido_curto")

        def analisar(numero, **kwargs):
            self.assertFalse(N.tarefa_atual().chrome)
            pasta = AN.pasta_do_processo(numero)
            self.assertNotEqual(pasta, saiu)
            self.publicar(pasta, "minuciosa" if kwargs["comando"] == "analisar-minucioso.md" else "completa")
            return True, ""

        executar = self.trocar(AN, "analisar_processo_agora", side_effect=analisar)
        com_cedencia = self.trocar(RT.FP, "ceder", wraps=RT.FP.ceder)
        for i, pasta in enumerate([pendente, antiga, pendente], 1):
            self.passagem()
            self.assertEqual(executar.call_count, i)
            self.assertEqual(com_cedencia.call_count, i)
            self.assertEqual(json.loads((pasta / "analise.json").read_text())["profundidade"],
                             "minuciosa" if i == 3 else "completa")
        self.assertNotIn("chrome", executar.call_args.kwargs)

    def test_vaga_ocupada_nao_inicia_queima(self):
        self.coletado(NUMERO)
        AN.guardar_para_a_noite([NUMERO])
        self.leitura("conta1")
        executar = self.trocar(AN, "analisar_processo_agora")
        self.assertTrue(N.tarefa.ocupar("pedido de servidor"))
        try:
            self.passagem()
        finally:
            N.tarefa.liberar()
        executar.assert_not_called()

    def test_rodizio_diurno_retorna_ao_estoque_ja_inscrito(self):
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        execucoes = []
        for unidade, dias in (("GEREST", 100), ("GERCON", 1)):
            with sei_unidades.usar(unidade):
                for numero, idade in ((NUMERO, dias), (OUTRO, dias + 1)):
                    pasta = self.coletado(numero, dias_na_unidade=idade)
                    self.publicar(pasta, "triagem")
                    estado = N.modulo_resumo()._arquivo_estado_processo(numero)
                    N._gravar_json_atomico(estado, {"numero": numero, "em_caixa": True, "pasta": str(pasta)})
                self.assertEqual(AN.inscrever_triagens_antigas(), [OUTRO, NUMERO])

        def analisar(numero, **_):
            unidade = sei_unidades.ativa()
            execucoes.append((unidade, numero))
            pasta = self.pastas[unidade, numero]
            self.publicar(pasta)
            AN.carimbar_arquivo(pasta / "analise.json")
            return True, ""

        self.trocar(AN, "analisar_processo_agora", side_effect=analisar)
        self.trocar(RT, "candidatos_minuciosa", return_value=[])
        self.trocar(pedido_curto, "preencher_pedidos_curtos")
        inscrever = self.trocar(AN, "inscrever_triagens_antigas", wraps=AN.inscrever_triagens_antigas)
        listar = self.trocar(AN, "triagens_antigas_pendentes", wraps=AN.triagens_antigas_pendentes)
        for _ in range(4):
            self.assertTrue(RT.queima_diurna(CONTAS))
        self.assertEqual(execucoes, [("GEREST", OUTRO), ("GERCON", OUTRO),
                                     ("GEREST", NUMERO), ("GERCON", NUMERO)])
        self.assertEqual(inscrever.call_count, 2)
        self.assertEqual(listar.call_count, 2)

    def test_nova_triagem_invalida_so_a_caixa_da_queima(self):
        self.trocar(RT.CM, "unidades_coletadas", return_value=["GEREST", "GERCON"])
        self.trocar(RT, "candidatos_minuciosa", return_value=[])
        with sei_unidades.usar("GERCON"):
            pasta = self.coletado(NUMERO)
            N._gravar_json_atomico(N.modulo_resumo()._arquivo_estado_processo(NUMERO),
                                   {"numero": NUMERO, "em_caixa": True, "pasta": str(pasta)})
        self.assertIsNone(RT._alvo_da_queima_diurna())

        with sei_unidades.usar("GERCON"):
            self.publicar(pasta, "triagem")
            AN.carimbar_arquivo(pasta / "analise.json")
        caixas = []
        inscrever = AN.inscrever_triagens_antigas

        def inscrever_na_caixa(**kw):
            caixas.append(sei_unidades.ativa())
            return inscrever(**kw)

        self.trocar(AN, "inscrever_triagens_antigas", side_effect=inscrever_na_caixa)
        self.assertEqual(RT._alvo_da_queima_diurna(), ("GERCON", NUMERO, "analisar-processo.md"))
        self.assertEqual(caixas, ["GERCON"])
