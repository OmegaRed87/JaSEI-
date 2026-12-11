import concurrent.futures
import fcntl
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

import sei_planilha
import sei_unidades
from ferramentas import pedido_curto

DIA = "2026-12-10"
RESUMO = "Licitação da obra do CMEI Barravento"


class PedidoCurtoTests(unittest.TestCase):
    def setUp(self):
        raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sei_unidades, "BASE", raiz))
        self.enterContext(patch.object(sei_unidades, "_PERFIS", sei_unidades.perfis()))
        self.enterContext(patch.object(sei_unidades, "PERFIS_DIR", raiz / "unidades"))
        self.enterContext(patch.object(pedido_curto.N, "BASE", raiz))
        self.enterContext(patch.object(pedido_curto.N, "evento"))
        self.enterContext(sei_unidades.usar("GEREST"))
        self.dia = raiz / "caixa" / DIA
        self.dia.mkdir(parents=True)
        (self.dia / "_indice.tsv").touch()
        self.analise = {"pedido": "A chefia pede a licitação da obra do CMEI Barravento.",
                        "classificacao": "Licitação", "pendencias": ["Conferir orçamento"]}

    def criar_processo(self, ordem, **campos):
        numero = f"26.18.{ordem:09d}-0"
        pasta = self.dia / numero
        pasta.mkdir()
        (pasta / "dados.json").write_text(json.dumps({"numero": numero, "unidade": "GEREST",
                                                    "marcadores": ["CMEIs", "Licitações SEINFRA"]}), encoding="utf-8")
        arq = pasta / "analise.json"
        arq.write_text(json.dumps({**self.analise, **campos}, ensure_ascii=False), encoding="utf-8")
        return numero, arq

    @staticmethod
    def gravar_dados(arq, **campos):
        dados = arq.with_name("dados.json")
        dados.write_text(json.dumps({**json.loads(dados.read_text()), **campos}))

    def test_planilha_coluna_e_formulas(self):
        _, arq = self.criar_processo(1, pedido_curto=RESUMO)
        _, outro = self.criar_processo(2, prazo_externo={"prazo": "2026-12-20", "orgao": "MPGO"},
                                      prioridade_motivo="mp_prazo")
        self.gravar_dados(arq, andamento_status="0 novo(s) andamento(s)", houve_andamento=True)
        self.gravar_dados(outro, andamento_status="2 novo(s) andamento(s) desde ontem",
                          andamentos=[{"data": "10/12/2026 15:00"}, {"data": "09/12/2026 15:00"}],
                          origem_unidade="SEINFRA/GERSOV", origem_unidade_nome="Gerência de Obras Viárias")
        with patch("sei_busca.atualizar_indice", return_value={}):
            self.assertEqual(sei_planilha.main(argv=[], diretorio=self.dia), 0)
        wb = load_workbook(sei_planilha.localizar_planilha(self.dia, "GEREST"))
        self.addCleanup(wb.close)
        caixa = wb["Caixa"]
        cabecalhos = [c.value for c in caixa[1]]
        self.assertEqual(cabecalhos[:11], ["Processo", "Servidor responsável", "Pedido", "Prioridade",
                                          "Prazo", "Dias na unidade", "Último andamento", "Competência",
                                          "Classificação", "Marcador", "Origem"])
        self.assertNotIn("Tempo na unidade", cabecalhos)
        self.assertNotIn(None, cabecalhos)
        self.assertEqual("CMEIs, Licitações SEINFRA", caixa["J2"].value)
        linhas = {linha[0].value: linha for linha in list(caixa.rows)[1:]}
        self.assertEqual(linhas[arq.parent.name][2].value, RESUMO)
        self.assertEqual(next(linha[2].value for n, linha in linhas.items() if n != arq.parent.name),
                         self.analise["pedido"])

        def letra(nome):
            return get_column_letter(cabecalhos.index(nome) + 1)

        def formula(nome):
            return caixa[f"{letra(nome)}2"].value

        for calculo, fonte in (("Dias de tramitação", "Autuação"), ("Dias na unidade", "Chegada na unidade"),
                               ("Dias atribuído", "Atribuído desde")):
            self.assertIn(f'IF({letra(fonte)}2=""', formula(calculo))
            self.assertIn("Painel!$B$2", formula(calculo))
        for fonte in ("Dias de tramitação", "Dias na unidade"):
            self.assertIn(f"{letra(fonte)}2", formula("Situação"))

        painel = {linha[0]: linha[1] for linha in wb["Painel"].values}
        self.assertEqual(painel["Prioridade alta"],
                         f'=COUNTIF(Caixa!{letra("Prioridade")}2:{letra("Prioridade")}3,"alta*")')
        self.assertEqual(painel["Sem responsável"], '=COUNTIFS(Caixa!A2:A3,"<>",Caixa!B2:B3,"")')
        self.assertEqual(painel["Movimentados desde a última leitura"], 1)
        self.assertEqual(caixa.auto_filter.ref, "A1:K3")
        regras = {str(cf.sqref): caixa.conditional_formatting[cf] for cf in caixa.conditional_formatting}
        self.assertIn(['$H2="Não"'], [regra.formula for regra in regras["A2:K3"]])
        self.assertIn(['AND($A2<>"",$B2="")'], [regra.formula for regra in regras["A2:K3"]])
        for fonte in ("Dias na unidade", "Marcador", "Prioridade"):
            self.assertIn(f"{letra(fonte)}2:{letra(fonte)}3", regras)
        processo = linhas[outro.parent.name]
        self.assertEqual(processo[4].value.strftime("%d/%m/%Y"), "20/12/2026")
        self.assertEqual(processo[6].value.strftime("%d/%m/%Y"), "10/12/2026")
        self.assertEqual(processo[10].value, "SEINFRA/GERSOV")
        self.assertIn("Gerência de Obras Viárias", processo[cabecalhos.index("Origem completa")].value)
        judiciais = wb["Judiciais"]
        self.assertEqual(judiciais["A2"].value, outro.parent.name)
        self.assertEqual(judiciais["E2"].value, processo[4].value)
        self.assertTrue(all("DataReferencia" in r.formula[0] for r in judiciais.conditional_formatting["E2"]))
        self.assertEqual(wb["Leia-me"]["A1"].value, "Tópico")
        self.assertIn("Colunas recolhidas (+)", [linha[0] for linha in wb["Leia-me"].values])

    def test_preenche_em_lotes_e_preserva_analises(self):
        esperados = {}
        resumos = [RESUMO, "Vistoria", "Vistoria\nna rua", "um dois três quatro cinco seis sete oito nove dez onze", 4]
        respostas = {}
        for i, resumo in enumerate(resumos, 1):
            numero, arq = self.criar_processo(i)
            respostas[numero] = resumo
            esperados[arq] = {**self.analise, "pedido_curto": RESUMO} if i == 1 else self.analise
        _, existente = self.criar_processo(6, pedido_curto="Texto anterior")
        original = existente.read_bytes()
        enviados = []

        @contextmanager
        def chamada(tarefa, *, interativo):
            self.assertEqual(tarefa, "pedido_curto")
            self.assertTrue(interativo)
            yield {"ok": True, "conta": "teste", "id_cli": "teste"}

        def responder(*args, **kwargs):
            lote = kwargs["insumos_json"]["pedidos.json"]
            self.assertTrue(all(set(item) == {"numero", "pedido", "classificacao"} for item in lote))
            enviados.append([item["numero"] for item in lote])
            return {pedido_curto.SAIDA: json.dumps({**respostas, "inventado": RESUMO})}

        with patch.object(pedido_curto, "TAMANHO_LOTE", 2), \
                patch.object(pedido_curto.AN.piloto, "chamada", side_effect=chamada), \
                patch.object(pedido_curto.AN, "executar_arquivos_avulsos", side_effect=responder), \
                patch.object(pedido_curto.AN, "acesso_processo_avulso", return_value=True):
            self.assertEqual(pedido_curto.preencher_pedidos_curtos("GEREST", manual=True), 1)

        self.assertEqual(enviados, [list(respostas)[:2], list(respostas)[2:4], list(respostas)[4:]])
        for arq, esperado in esperados.items():
            self.assertEqual(json.loads(arq.read_text(encoding="utf-8")), esperado)
        self.assertEqual(existente.read_bytes(), original)

    def test_planilha_exibe_sugestao_valida_somente_sem_marcador(self):
        self.catalogo()
        _, arq = self.criar_processo(1, marcador_sugerido="Convênios")
        self.gravar_dados(arq, marcadores=[])
        _, marcado = self.criar_processo(2, marcador_sugerido="Convênios")
        _, invalido = self.criar_processo(3, marcador_sugerido="Inventado")
        self.gravar_dados(invalido, marcadores=[])
        with patch("sei_busca.atualizar_indice", return_value={}):
            self.assertEqual(sei_planilha.main(argv=[], diretorio=self.dia), 0)
        wb = load_workbook(sei_planilha.localizar_planilha(self.dia, "GEREST"))
        self.addCleanup(wb.close)
        cabecalho, *corpo = wb["Caixa"].values
        linhas = {linha[0]: linha[cabecalho.index("Marcador")] for linha in corpo}
        self.assertEqual(linhas[arq.parent.name], "Convênios (sugerido)")
        self.assertEqual(linhas[marcado.parent.name], "CMEIs, Licitações SEINFRA")
        self.assertIsNone(linhas[invalido.parent.name])

    def test_contrato_do_resumo_e_catalogo_da_unidade_padrao(self):
        self.assertFalse(pedido_curto._resumo_valido("Duas palavras"))
        self.assertTrue(pedido_curto._resumo_valido("Apenas três palavras"))
        self.assertTrue(pedido_curto._resumo_valido("um dois três quatro cinco seis sete oito"))
        self.assertFalse(pedido_curto._resumo_valido("um dois três quatro cinco seis sete oito nove"))
        self.catalogo()
        self.assertEqual(pedido_curto.lista_de_marcadores("GEREST"), ["Convênios", "Obras"])

    def catalogo(self):
        pasta = sei_unidades.BASE / "unidades" / "GEREST"
        pasta.mkdir(parents=True)
        (pasta / "marcadores.json").write_text(json.dumps({"marcadores": ["Convênios", "Obras"]}))

    def test_revalida_todos_os_insumos_para_gravar_sugestao(self):
        pc = pedido_curto
        self.catalogo()
        processos = [self.criar_processo(i) for i in range(1, 8)]
        for _, arq in processos:
            self.gravar_dados(arq, marcadores=[])
        sem_lista = processos[0][1].with_name("dados.json")
        dados = json.loads(sem_lista.read_text())
        del dados["marcadores"]
        sem_lista.write_text(json.dumps(dados))
        self.gravar_dados(processos[1][1], marcadores=None)
        chamada = MagicMock()
        chamada.return_value.__enter__.return_value = {"ok": True, "conta": "codex", "id_cli": "teste"}

        def resposta(*args, **kw):
            enviados = [item["numero"] for item in kw["insumos_json"]["processos.json"]["processos"]]
            self.assertEqual(enviados, [numero for numero, _ in processos[2:]])
            self.gravar_dados(processos[2][1], marcadores=["Administrativo"])
            for (_, arq), mudanca in zip(processos[3:], (
                    {"classificacao": "Alterada"}, {"pedido_curto": RESUMO}, {"marcador_sugerido": "Obras"})):
                arq.write_text(json.dumps({**self.analise, **mudanca}))
            return {pc.SAIDA_MARCADOR: json.dumps({numero: "Convênios" for numero in enviados})}

        with (patch.object(pc.AN.piloto, "chamada", chamada),
              patch.object(pc.AN, "acesso_processo_avulso", return_value=True),
              patch.object(pc.AN, "executar_arquivos_avulsos", side_effect=resposta)):
            self.assertEqual(pc.preencher_marcadores("GEREST"), 1)
        self.assertEqual(json.loads(processos[5][1].read_text())["marcador_sugerido"], "Obras")
        self.assertEqual(json.loads(processos[6][1].read_text())["marcador_sugerido"], "Convênios")
        for _, arq in processos[:5]:
            self.assertNotIn("marcador_sugerido", json.loads(arq.read_text()))

    def test_cli_rele_analise_quando_obtem_a_trava(self):
        pc = pedido_curto
        numero, arq = self.criar_processo(1)
        observacao = {"nome": "Obras", "em": f"{DIA}T10:20"}
        trava_original = pc.RT.trava_campos_da_analise

        @contextmanager
        def trava(numero):
            with trava_original(numero):
                a = json.loads(arq.read_text())
                arq.write_text(json.dumps({**a, "marcador_aplicado": observacao}))
                yield

        chamada = MagicMock()
        chamada.return_value.__enter__.return_value = {"ok": True, "conta": "codex", "id_cli": "teste"}
        with (patch.object(pc.RT, "trava_campos_da_analise", side_effect=trava),
              patch.object(pc.AN.piloto, "chamada", chamada),
              patch.object(pc.AN, "acesso_processo_avulso", return_value=True),
              patch.object(pc.AN, "executar_arquivos_avulsos",
                           return_value={pc.SAIDA: json.dumps({numero: RESUMO})})):
            self.assertEqual(pc.preencher_pedidos_curtos("GEREST", manual=True), 1)
        self.assertEqual(json.loads(arq.read_text()),
                         {**self.analise, "marcador_aplicado": observacao, "pedido_curto": RESUMO})

    def test_trava_de_arquivo_funciona_em_outro_interpretador(self):
        numero, _ = self.criar_processo(1)
        programa = """import fcntl, sys
with open(sys.argv[1], 'ab') as trava:
    try:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(3)
"""
        with pedido_curto.RT.trava_campos_da_analise(numero):
            arquivo = next(sei_unidades.estado("_travas_analise").glob("*.lock"))
            comando = [sys.executable, "-c", programa, str(arquivo)]
            self.assertEqual(subprocess.run(comando, timeout=5).returncode, 3)
            with sei_unidades.usar("GERCON"), pedido_curto.RT.trava_campos_da_analise(numero):
                self.assertTrue((sei_unidades.estado("_travas_analise") / arquivo.name).is_file())
        self.assertEqual(subprocess.run(comando, timeout=5).returncode, 0)

    def test_carimbar_lote_espera_cli_e_preserva_pedido_curto(self):
        numero, arq = self.criar_processo(1)
        programa = """
import fcntl, json, sys
from pathlib import Path
with open(sys.argv[1], 'ab') as trava:
    fcntl.flock(trava, fcntl.LOCK_EX)
    print('travado', flush=True)
    if sys.stdin.readline():
        arq = Path(sys.argv[2])
        dados = json.loads(arq.read_text())
        dados['pedido_curto'] = sys.argv[3]
        arq.write_text(json.dumps(dados))
"""
        with pedido_curto.RT.trava_campos_da_analise(numero):
            arquivo = next(sei_unidades.estado("_travas_analise").glob("*.lock"))
        comando = [sys.executable, "-c", programa, str(arquivo), str(arq), RESUMO]
        tentativa = threading.Event()
        flock = fcntl.flock

        def disputar(*args):
            tentativa.set()
            return flock(*args)

        def carimbar_na_unidade():
            with sei_unidades.usar("GEREST"):
                pedido_curto.AN.carimbar_lote(0)

        with subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as cli:
            try:
                self.assertEqual(cli.stdout.readline().strip(), "travado")
                with (patch.object(fcntl, "flock", side_effect=disputar),
                      concurrent.futures.ThreadPoolExecutor() as executor):
                    carimbo = executor.submit(carimbar_na_unidade)
                    try:
                        self.assertTrue(tentativa.wait(timeout=2))
                        self.assertFalse(carimbo.done())
                    finally:
                        cli.communicate("gravar\n", timeout=5)
                    carimbo.result(timeout=5)
            finally:
                if cli.poll() is None:
                    cli.kill()
        dados = json.loads(arq.read_text())
        self.assertEqual(dados["pedido_curto"], RESUMO)
        self.assertIn("analisado_em", dados)

    def test_descarta_ambos_os_tipos_de_lote_se_perder_acesso_antes_do_consumo(self):
        pc = pedido_curto
        self.catalogo()
        _, primeiro = self.criar_processo(1)
        numero, segundo = self.criar_processo(2)
        self.gravar_dados(primeiro, marcadores=[])
        chamada = MagicMock()
        chamada.return_value.__enter__.return_value = {"ok": True, "conta": "codex", "id_cli": "teste"}

        def executar_sem_consumo(*args, acesso_ok, **kw):
            self.assertTrue(acesso_ok())
            self.gravar_dados(segundo, acesso_coletado="restrito")
            self.assertFalse(acesso_ok())
            raise pc.AN.AG.AcessoRevogado

        for preencher in (pc.preencher_pedidos_curtos, pc.preencher_marcadores):
            with self.subTest(preencher=preencher.__name__):
                self.gravar_dados(segundo, marcadores=[], acesso_coletado="publico")
                with (patch.object(pc.AN.piloto, "chamada", chamada),
                      patch.object(pc.AN, "acesso_processo_avulso", return_value=True) as acesso,
                      patch.object(pc.AN.AG, "executar_tarefa", side_effect=executar_sem_consumo) as executar):
                    self.assertEqual(preencher("GEREST"), 0)
                acesso.assert_any_call(numero)
                executar.assert_called_once()
                self.assertEqual(json.loads(segundo.read_text()), self.analise)

    def test_revalida_acesso_antes_de_repetir_em_outra_conta(self):
        pc = pedido_curto
        numero, arq = self.criar_processo(1)
        self.gravar_dados(arq, acesso_coletado="publico")

        def primeira_tentativa(*args, **kw):
            self.gravar_dados(arq, acesso_coletado="restrito")
            raise pc.AN.AG.SlotIndisponivel("Cota indisponível")

        with (patch.object(pc.AN, "acesso_processo_avulso", return_value=True),
              patch.object(pc.AN, "escolher_slot_avulso", return_value="codex2"),
              patch.object(pc.AN.AG, "executar_tarefa", side_effect=primeira_tentativa) as executar):
            with self.assertRaises(pc.AN.AcessoLoteRevogado):
                pc.AN.executar_arquivos_avulsos(
                    "", pc.INSTRUCAO, "pedido_curto", [], (pc.SAIDA,), slot="codex", modelo_pedido="teste",
                    insumos_json={"pedidos.json": [{"numero": numero}]},
                    acesso_lote=lambda: pc._acesso_lote(((numero, arq.parent),)))
        executar.assert_called_once()


class MarcadorSugerido20261210(unittest.TestCase):
    def test_sugere_so_da_lista_e_so_para_quem_nao_tem(self):
        import ferramentas.pedido_curto as PC
        raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sei_unidades, "BASE", raiz))
        self.enterContext(patch.object(sei_unidades, "_PERFIS", sei_unidades.perfis()))
        self.enterContext(patch.object(sei_unidades, "PERFIS_DIR", raiz / "unidades"))
        (raiz / "unidades" / "GERCON").mkdir(parents=True)
        (raiz / "unidades" / "GERCON" / "marcadores.json").write_text(
            json.dumps({"marcadores": ["CMEIs", "Pagamento"]}), encoding="utf-8")
        estado = sei_unidades.raiz("GERCON") / "estado"
        pastas = []
        numeros = [f"26.18.{i:09d}-0" for i in range(3)]
        for i, marc in enumerate(([], ["Pagamento"], [])):
            pasta = raiz / f"p{i}"
            pasta.mkdir()
            (pasta / "dados.json").write_text(json.dumps({"numero": numeros[i], "marcadores": marc}), encoding="utf-8")
            (pasta / "analise.json").write_text(json.dumps({"pedido": f"pedido {i}"}), encoding="utf-8")
            (estado / f"{numeros[i].replace(chr(46), chr(95))}.json").write_text(json.dumps({"numero": numeros[i], "pasta": str(pasta)}))
            pastas.append(pasta)
        resposta = dict(zip(numeros, ("CMEIs", "CMEIs", "Inventado")))
        decisao = {"ok": True}
        chamada = MagicMock()
        chamada.return_value.__enter__.return_value = decisao
        with patch.object(PC, "pastas_da_caixa", return_value=pastas), \
             patch.object(PC.AN.piloto, "chamada", chamada), \
             patch.object(PC.AN, "executar_arquivos_avulsos", return_value={PC.SAIDA_MARCADOR: json.dumps(resposta)}), \
             patch.object(PC.AN, "opcoes_ia_avulsa", return_value={}), \
             patch.object(PC.AN, "marcar_ia_ok"), \
             patch.object(PC.AN, "_pasta_avulsa_restrita", return_value=False), \
             patch.object(PC.AN, "acesso_processo_avulso", return_value=True):
            self.assertEqual(1, PC.preencher_marcadores("GERCON", manual=True))
        ler = lambda i: json.loads((pastas[i] / "analise.json").read_text())
        self.assertEqual("CMEIs", ler(0)["marcador_sugerido"])
        self.assertNotIn("marcador_sugerido", ler(1))      # já tem marcador no SEI
        self.assertNotIn("marcador_sugerido", ler(2))      # fora da lista


class PedidoCurtoNaRotinaTests(unittest.TestCase):
    """11/12/2026: a rotina completa o pedido curto de cada caixa analisada; erro não derruba a rotina."""

    def test_completa_e_engole_erro(self):
        import jasei.comandos as CM
        from unittest.mock import patch
        with patch("ferramentas.pedido_curto.preencher_pedidos_curtos", return_value=3) as preencher, \
                patch.object(CM.N, "evento") as evento:
            CM.completar_pedidos_curtos("GERCON", lambda: False)
        preencher.assert_called_once()
        self.assertEqual(evento.call_args.kwargs["preenchidos"], 3)
        with patch("ferramentas.pedido_curto.preencher_pedidos_curtos", side_effect=OSError("x")), \
                patch.object(CM.N, "evento") as evento:
            CM.completar_pedidos_curtos("GERCON", lambda: False)
        self.assertEqual(evento.call_args.args[0], "erro")
