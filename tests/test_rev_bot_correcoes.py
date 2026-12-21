"""Revisão geral de 2026-11-14: correções do sei_bot.py (cada teste falhava antes da correção)."""
import json
import os
import re
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import sei_bot as B
import sei_unidades as U


def fonte_do_robo():
    """Texto do robô inteiro: sei_bot.py e os módulos de jasei/, sem o prefixo do módulo nas chamadas (N.enviar →
    enviar), para os testes que conferem o texto do código não dependerem de onde cada função mora."""
    raiz = Path(B.__file__).parent
    arquivos = [raiz / "sei_bot.py"] + sorted((raiz / "jasei").rglob("*.py"))
    return re.sub(r"(?<![\w.])[A-Z]{1,3}\.(?=[A-Za-z_])", "", "\n".join(a.read_text(encoding="utf-8") for a in arquivos))


class _Painel:
    def __init__(self, *a, **k):
        self.fim = None

    def atualizar(self, *a, **k):
        pass

    def concluir(self, texto, *a, **k):
        self.fim = texto


class Base(unittest.TestCase):
    """Pasta temporária no lugar de ~/sei_coleta e nenhuma mensagem enviada."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rev_bot_"))
        for s in ("estado", "envios", "minutas", "caixa"):
            (self.tmp / s).mkdir()
        self.enviadas = []
        for alvo, nome, valor in (
                (U, "BASE", self.tmp), (B.N, "BASE", self.tmp),
                (B.N, "api", lambda *a, **k: {"ok": True, "result": {"message_id": 1}}),     # nada sai para o Telegram
                (B.N, "enviar", lambda t, **k: self.enviadas.append(t) or 1),
                (B.N, "editar", lambda m, t, **k: self.enviadas.append(t) or 1),
                (B.N, "Painel", _Painel), (B.N, "registrar", lambda *a, **k: None)):
            p = patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [setattr(B.N.tarefa, k, v) for k, v in (("proc", None), ("nome", ""), ("painel", None))])
        self.addCleanup(B.N.ESPERAS.clear)


class PrepararOcupado(Base):
    """Achado 1: com o navegador ocupado (código 6) sobra o _preparar.json de outra execução."""

    def _sobra(self, acao="criar"):
        (self.tmp / "envios" / "_preparar.json").write_text(json.dumps(
            {"ok": True, "acao": acao, "documento": "Despacho 999 (outro processo)", "numero_sei": "99999999"}))

    def test_codigo_6_nao_mostra_resultado_de_outra_execucao(self):
        self._sobra()
        r = B.RD.resultado_do_preparar(6, ["OCUPADO: outra execução está usando o Chrome agora."], "criar")
        self.assertFalse(r["ok"])
        self.assertIn(B.N.MSG_NAVEGADOR_OCUPADO, r["mensagem"])

    def test_resultado_de_outra_acao_nao_vale(self):
        self._sobra("assinar")
        self.assertFalse(B.RD.resultado_do_preparar(1, ["erro"], "criar")["ok"])

    def test_resultado_da_propria_acao_vale(self):
        self._sobra()
        self.assertTrue(B.RD.resultado_do_preparar(0, [], "criar")["ok"])

    def test_minuta_nao_recebe_documento_de_outro_processo(self):
        self.addCleanup(setattr, B.N.ATUAL, "chat", getattr(B.N.ATUAL, "chat", None))
        B.N.ATUAL.chat = B.N.CHAT_ID
        self._sobra()
        m = {"id": "26180000011112_1", "numero": "26.18.000001111-2", "tipo": "Despacho", "tipo_sei": "Despacho",
             "modo": "redigir", "status": "aprovada", "texto": "texto A", "nivel_acesso": "Público", "versoes": []}
        B.RD.MI.aprovar(m)
        token = B.RD.MI.preparar_confirmacao(m, B.N.chat_atual())
        B.RD.gravar_minuta(m)
        depois = []

        def falso_rodar(nome, cmd, fim, **k):
            fim(6, ["OCUPADO: outra execução está usando o Chrome agora."])
        with patch.object(B.N, "rodar_em_segundo_plano", falso_rodar), patch.object(B.SC, "modo_chrome", lambda: "visivel"), \
                patch.object(B.N, "em_thread", lambda f, *a, **k: depois.append(getattr(f, "__name__", f))), \
                patch.object(B.N, "modulo_resumo", lambda: type("R", (), {
                    "formatar_numero": staticmethod(lambda d: "26.18.000001111-2")})):
            B.RD.preparar_no_sei("criar", "26180000011112", "26180000011112_1", token)
        lida = B.RD.ler_minuta("26180000011112_1")
        self.assertEqual(lida["status"], "aprovada")
        self.assertNotEqual(lida.get("numero_sei"), "99999999")
        self.assertEqual(depois, [])


class BotaoAskForjado(Base):
    """Achado 4: ask:<tipo> forjado abria perguntas que só o código pode abrir."""

    def _usuarios(self, nivel="observador"):
        arq = self.tmp / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {"555": {"nome": "Obs", "nivel": nivel}}}), encoding="utf-8")
        return arq

    def test_ask_edit_usuario_nao_grava_espera_nem_muda_nivel(self):
        arq = self._usuarios()
        with patch.object(B.US, "ARQ_USUARIOS", arq), patch.object(B.N, "ARQ_ATIVIDADE", self.tmp / "ativ.jsonl"), \
                patch.object(B.MN, "garantir_teclado", lambda *a, **k: None), \
                patch.object(B.PG, "responder_ja_sei", lambda *a, **k: None), \
                patch.object(B.RT, "avisar_rotina_em_curso", lambda *a, **k: None):   # texto solto vira pergunta: sem Claude
            try:
                B.RO.tratar_botao({"id": "1", "data": "ask:edit_usuario:555:nivel",
                                "message": {"chat": {"id": 555}, "message_id": 9}, "from": {}})
            except KeyError:
                pass
            self.assertNotIn(555, B.N.ESPERAS)
            B.RO.tratar({"chat": {"id": 555, "type": "private"}, "text": "diretor", "message_id": 10, "from": {}})
            self.assertEqual(B.US.nivel_de(555), "observador")

    def test_perguntar_tipo_desconhecido_nao_deixa_espera(self):
        with patch.object(B.N, "chat_atual", return_value=777):
            B.MN.perguntar("tipo_que_nao_existe", "x")
        self.assertNotIn(777, B.N.ESPERAS)

    def test_tipos_dos_botoes_existentes_continuam_aceitos(self):
        for tipo in ("processo", "buscar", "varrer", "analisar", "doc", "destino", "pergunta", "acompanhar",
                     "desacompanhar", "msg_usuario", "aviso_todos"):
            self.assertIn(tipo, B.US.ASK_POR_BOTAO)
            self.assertIn(tipo, B.MN.PERGUNTAS)

    @patch.object(B.US, "sem_caixa", return_value=False)
    def test_decisao_da_queda_de_conexao_so_do_administrador(self, _):
        for nivel in ("observador", "servidor", "gerente", "diretor"):
            self.assertFalse(B.US.permitido(nivel, botao="cx:encerrar"))
            self.assertFalse(B.US.permitido(nivel, botao="cx:continuar"))
            self.assertTrue(B.US.permitido(nivel, botao="cx:1:todos"))       # paginação da caixa segue aberta
        self.assertTrue(B.US.permitido("admin", botao="cx:encerrar"))


class UsuariosIlegivel(Base):
    """Achado 10: cadastro truncado era lido como vazio e regravado vazio."""

    def setUp(self):
        super().setUp()
        self.arq = self.tmp / "usuarios.json"
        bom = {"usuarios": {str(n): {"nome": f"U{n}", "nivel": "servidor"} for n in range(100, 140)}}
        self.truncado = json.dumps(bom)[:-7]
        self.arq.write_text(self.truncado, encoding="utf-8")
        p = patch.object(B.US, "ARQ_USUARIOS", self.arq)
        p.start()
        self.addCleanup(p.stop)

    def test_ilegivel_fecha_o_acesso_sem_virar_desconhecido(self):
        self.assertEqual(B.US.nivel_de(100), "suspenso")

    def test_gravacao_recusada_e_copia_guardada(self):
        d = B.US.ler_usuarios()
        d["usuarios"]["999"] = {"nome": "Novo", "nivel": "servidor"}
        B.US.gravar_usuarios(d)
        self.assertEqual(self.arq.read_text(encoding="utf-8"), self.truncado)
        self.assertEqual((self.tmp / "usuarios.json.corrompido").read_text(encoding="utf-8"), self.truncado)

    def test_arquivo_que_nao_existe_continua_cadastro_vazio(self):
        self.arq.unlink()
        d = B.US.ler_usuarios()
        self.assertNotIn("_ilegivel", d)
        d["usuarios"]["1"] = {"nome": "A", "nivel": "servidor"}
        B.US.gravar_usuarios(d)
        self.assertIn("1", json.loads(self.arq.read_text(encoding="utf-8"))["usuarios"])


class SaidaNaoRevisada(Base):
    """Achado 11: a saída era marcada como revisada mesmo sem o Claude ter rodado."""

    def _preparar(self):
        pasta = self.tmp / "caixa" / "2026-11-14" / "26_18_000000001-0"
        pasta.mkdir(parents=True)
        (pasta / "dados.json").write_text(json.dumps({"numero": "26.18.000000001-0"}), encoding="utf-8")
        est = self.tmp / "estado" / "26.18.000000001-0.json"
        est.write_text(json.dumps({"numero": "26.18.000000001-0", "pasta": str(pasta), "em_caixa": False,
                                   "saida": {"data": "13/11/2026", "acao": "enviado"}}), encoding="utf-8")
        return pasta, est

    def test_limite_esgotado_deixa_a_saida_na_fila(self):
        pasta, est = self._preparar()
        with patch.object(B.AN, "rodar_claude", return_value=(-3, "COTA_RESERVADA: limite esgotado")), \
                patch.object(B.AN, "instrucao_de", return_value="x"), patch.object(B.AN, "pasta_do_processo", return_value=pasta):
            self.assertEqual(len(B.AN.fila_revisoes_saida()), 1)
            B.AN.revisar_saidas(0)
            self.assertNotIn("saida_revisada", json.loads(est.read_text(encoding="utf-8")))
            self.assertEqual(len(B.AN.fila_revisoes_saida()), 1)

    def test_claude_rodou_sem_gravar_mantem_a_saida_na_fila(self):
        pasta, est = self._preparar()
        with patch.object(B.AN, "rodar_claude", return_value=(0, "ok")), \
                patch.object(B.AN, "instrucao_de", return_value="x"), patch.object(B.AN, "pasta_do_processo", return_value=pasta):
            B.AN.revisar_saidas(0)
            self.assertNotIn("saida_revisada", json.loads(est.read_text(encoding="utf-8")))
            self.assertEqual(len(B.AN.fila_revisoes_saida()), 1)


class ProcessoDoClaude(Base):
    """Achado 5: _rodar_claude relia a global tarefa.proc a cada volta."""

    def _rodar(self, mexer):
        res = {}

        def alvo():
            try:
                with B.AN.usar_claude_pedido({"slot": "conta1", "piloto": {"conta": "conta1", "id_cli": "sonnet", "_simulada": True}}):
                    res["r"] = B.AN._rodar_claude("Analise o processo", modelo="sonnet")
            except Exception as e:
                res["r"] = repr(e)
        with patch.object(B.N, "INTERVALO_EDICAO_S", 0.1), patch.object(B.N, "cwd_claude", return_value=self.tmp), \
                patch.object(B.AN, "comando_claude", return_value=["sh", "-c", "sleep 0.8; echo SAIDA_DA_ANALISE"]), \
                patch.object(B.AN, "ambiente_claude", return_value=None), \
                patch.object(B.AN.piloto, "validar_claude", return_value=""):
            t = threading.Thread(target=alvo)
            t.start()
            time.sleep(0.3)
            mexer()
            t.join()
        return res["r"]

    def test_outra_tarefa_zera_o_processo(self):
        def zerar():
            B.N.tarefa.proc = None
        r = self._rodar(zerar)
        self.assertEqual(r[0], 0, r)
        self.assertIn("SAIDA_DA_ANALISE", r[1])

    def test_outra_tarefa_troca_o_processo(self):
        def trocar():
            B.N.tarefa.proc = subprocess.Popen(["sh", "-c", "echo SAIDA_DA_OUTRA_TAREFA"], stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True)
        r = self._rodar(trocar)
        self.assertIn("SAIDA_DA_ANALISE", r[1])
        self.assertNotIn("OUTRA_TAREFA", r[1])

    def test_claude_fora_da_vaga_nao_troca_processo_vivo_de_outra_tarefa(self):
        vivo = subprocess.Popen(["sleep", "5"])
        self.addCleanup(vivo.kill)
        B.N.tarefa.proc = vivo
        with patch.object(B.N, "cwd_claude", return_value=self.tmp), patch.object(B.AN, "ambiente_claude", return_value=None), \
                patch.object(B.AN, "comando_claude", return_value=["sh", "-c", "echo ok"]):
            B.AN._rodar_claude("Sugestões do orçamento")
        self.assertIs(B.N.tarefa.proc, vivo)

    def test_liberar_solta_a_vaga(self):
        self.assertTrue(B.N.tarefa.ocupar("teste", _Painel()))
        B.N.tarefa.progresso = "1 de 2"
        B.N.tarefa.liberar()
        self.assertFalse(B.N.tarefa.ocupada())
        self.assertEqual((B.N.tarefa.proc, B.N.tarefa.progresso, B.N.tarefa.painel), (None, "", None))


class FilaDaNoite(Base):
    """Achados 5 e 13: a fila perdia quem entrava no meio e deixava a vaga presa."""

    def test_nao_perde_quem_entra_no_meio_e_solta_a_vaga(self):
        nums = ("26.18.000000001-0", "26.18.000000002-0", "26.18.000000003-0")
        pastas = {}
        for n in nums:
            pastas[n] = self.tmp / "caixa" / n
            pastas[n].mkdir(parents=True)
            (pastas[n] / 'dados.json').write_text(json.dumps({'numero': n}))
        B.AN.guardar_para_a_noite(list(nums[:2]))
        vaga = []

        def analisar(n, painel=None):
            vaga.append(B.N.tarefa.ocupada())
            if n == nums[0]:
                B.AN.guardar_para_a_noite([nums[2]])
            return False, "limite"
        with (
            patch.object(B.AN, 'pasta_do_processo', side_effect=lambda n: pastas.get(n)),
            patch.object(B.AN, 'analisar_processo_agora', side_effect=analisar),
            patch.object(B.AN, 'dentro_da_rotina', return_value=True),
            patch.object(B.AN.piloto, 'consultar', return_value={'ok': True}),
        ):
            B.AN.analisar_fila_da_noite()
        self.assertEqual(sorted(B.AN.ler_fila_da_noite()), sorted(nums))
        self.assertEqual(vaga, [True, True])
        self.assertFalse(B.N.tarefa.ocupada())

    def test_analisado_sai_da_fila(self):
        from dados_analise import cartao

        def publicar(*args):
            B.N._gravar_json_atomico(pasta / "analise.json", cartao())
            return True, ""

        n = "26.18.000000001-0"
        pasta = self.tmp / "caixa" / n
        pasta.mkdir(parents=True)
        (pasta / 'dados.json').write_text(json.dumps({'numero': n}))
        B.AN.guardar_para_a_noite([n])
        with (
            patch.object(B.AN, 'pasta_do_processo', return_value=pasta),
            patch.object(B.AN, 'analisar_processo_agora', side_effect=publicar),
            patch.object(B.AN, 'dentro_da_rotina', return_value=True),
            patch.object(B.AN.piloto, 'consultar', return_value={'ok': True}),
        ):
            B.AN.analisar_fila_da_noite()
        self.assertEqual(B.AN.ler_fila_da_noite(), {})

    def test_vaga_ocupada_deixa_a_fila_para_depois(self):
        n = "26.18.000000001-0"
        pasta = self.tmp / "caixa" / n
        pasta.mkdir(parents=True)
        (pasta / 'dados.json').write_text(json.dumps({'numero': n}))
        B.AN.guardar_para_a_noite([n])
        B.N.tarefa.ocupar("pedido de um usuário")
        with patch.object(B.AN, "pasta_do_processo", return_value=pasta), \
                patch.object(B.AN, "analisar_processo_agora") as analisar:
            B.AN.analisar_fila_da_noite()
        analisar.assert_not_called()
        self.assertEqual(B.N.tarefa.nome.split("] ")[-1], "pedido de um usuário")
        self.assertIn(n, B.AN.ler_fila_da_noite())


class ParadaTotal(Base):
    """Achado 6: com 🛑 Finalizar tudo ligado, nada de SEI nem de Claude, nem pedido."""

    def setUp(self):
        super().setUp()
        p = patch.dict(B.N.KILL, {"ativo": True})
        p.start()
        self.addCleanup(p.stop)

    def test_nao_abre_subprocesso_do_sei(self):
        with patch.object(B.subprocess, "Popen", side_effect=AssertionError("abriu subprocesso")):
            r = B.PN.rodar_preparar(["iniciar", "x.json"], _Painel())
            self.assertFalse(r["ok"])
            self.assertEqual(r["mensagem"], B.N.MSG_TRAVADO)
            self.assertEqual(B.SC.coletar_processo("26.18.000000001-0", _Painel()), -1)

    def test_nao_entra_no_sei(self):
        with patch.object(B.SC, "tem_credencial", return_value=True), \
                patch.object(B.subprocess, "run", side_effect=AssertionError("tentou entrar")):
            self.assertFalse(B.SC.entrar_no_sei(avisar=False))

    def test_pergunta_nao_chama_o_claude(self):
        with patch.object(B.N, "chat_atual", return_value=1), \
                patch.object(B.PG, "_responder_ja_sei", side_effect=AssertionError("chamou o Claude")):
            B.PG.responder_ja_sei("qual o prazo?")
        self.assertEqual(self.enviadas, [B.N.MSG_TRAVADO])


class PerguntaComClaudeMudo(Base):
    """Achado 12: o tempo-limite só era conferido quando chegava uma linha."""

    def test_claude_mudo_e_encerrado_no_tempo_limite(self):
        falso = self.tmp / "claude_mudo.sh"
        falso.write_text("#!/bin/sh\nsleep 6\n")
        falso.chmod(falso.stat().st_mode | stat.S_IEXEC)
        with patch.object(B.AN, "achar_claude", lambda: str(falso)), patch.object(B.PG, "_suporta_parciais", lambda: False), \
                patch.object(B.AN, "proteger_claude", lambda: None), patch.object(B.AN, "pasta_consulta", lambda: str(self.tmp)), \
                patch.object(B.AN, "ambiente_claude", lambda: None), patch.object(B.Q, "registrar_uso_claude", lambda *a, **k: None), \
                patch.object(B.PG, "PERGUNTA_TIMEOUT_MIN", 0.01), patch.object(B.PG, "instrucao_pergunta", lambda p, caixas: p), \
                patch.object(B.N, "chat_atual", return_value=1):
            inicio = time.time()
            B.PG._responder_ja_sei("qual o prazo?")
        self.assertLess(time.time() - inicio, 4)


class Orcamento(Base):
    """Achado 8 (lado do robô) e 30: formulário durante o orçamento e número forjado no botão."""

    def test_formulario_recusado_enquanto_o_orcamento_roda(self):
        class M:
            gravou = False

            @staticmethod
            def ler_info(texto):
                return {"prazo": 12}, []

            @staticmethod
            def estado_obra(d):
                return {"info": {"prazo": 8}}

            @classmethod
            def gravar_estado_obra(cls, d, est):
                cls.gravou = True
        B.G.ORCANDO.add("2618000000011")
        self.addCleanup(B.G.ORCANDO.discard, "2618000000011")
        with patch.object(B.G, "_montagem", lambda: M), patch.object(B.G, "menu_orcar", lambda *a, **k: None):
            B.G.gravar_info_obra("2618000000011", "prazo: 12")
        self.assertFalse(M.gravou)
        self.assertTrue(any("refazendo o orçamento" in t for t in self.enviadas))

    def test_numero_forjado_no_botao_nao_chega_ao_caminho(self):
        with U.usar("GERCON"), patch.object(B.G, "menu_pacote") as pacote, patch.object(B.G, "menu_orcar") as orcar:
            B.G.tratar_botao_licitacao("lp", "../../fora", 1)
            B.G.tratar_botao_orcar("op", "ini:../../fora", 1)
            pacote.assert_not_called()
            orcar.assert_not_called()
            B.G.tratar_botao_licitacao("lp", "2618000000011", 1)
            B.G.tratar_botao_orcar("op", "ini:2618000000011", 1)
            pacote.assert_called_once()
            orcar.assert_called_once()


class ListaIncompleta(Base):
    """Achado 2 (lado do robô): a interrupção do sei_caixa vira aviso ao administrador, sem repetição."""

    def test_aviso_ao_administrador_um_por_periodo(self):
        B.CM._AVISOU_LISTA.clear()
        linhas = ["x", "LISTA INCOMPLETA: 100 processos lidos, eram 400. Varredura interrompida sem marcar saídas"]
        self.assertTrue(B.CM.lista_incompleta(linhas, "GEREST"))
        self.assertTrue(B.CM.lista_incompleta(linhas, "GEREST"))
        self.assertEqual(len(self.enviadas), 1)
        self.assertIn("/varrer aceitar", self.enviadas[0])
        self.assertFalse(B.CM.lista_incompleta(["Coleta concluída"], "GEREST"))

    def test_varrer_aceitar_passa_a_liberacao_ao_coletor(self):
        visto = {}

        def falso(nome, cmd, fim, **k):
            visto.update(k)
        with patch.object(B.N, "rodar_em_segundo_plano", falso):
            B.CM.cmd_varrer("/varrer aceitar")
            self.assertEqual(visto["env"]["SEI_ACEITAR_LISTA_MENOR"], "1")
            B.CM.cmd_varrer("/varrer")
            self.assertIsNone(visto["env"])

    def test_so_o_botao_da_completa_abre_todos(self):
        """2026-11-26.13: a completa da madrugada abre só quem se mexeu; "todos" (botão) força abrir tudo."""
        cmds = []
        with patch.object(B.N, "rodar_em_segundo_plano", lambda nome, cmd, fim, **k: cmds.append(cmd)):
            B.CM.cmd_varrer("/varrer completa sem limite")
            B.CM.cmd_varrer("/varrer completa todos")
        self.assertIn("--completa", cmds[0])
        self.assertNotIn("--todos", cmds[0])
        self.assertIn("--todos", cmds[1])
        self.assertEqual("/varrer completa todos", B.MN.CONFIRMAR["varrer_completa"][1])


class Diversos(Base):
    def test_modulo_so_recarrega_quando_o_arquivo_muda(self):
        mod = self.tmp / "rev_modulo_teste.py"
        mod.write_text("VALOR = 1\n")
        import importlib
        import sys
        sys.path.insert(0, str(self.tmp))
        self.addCleanup(sys.path.remove, str(self.tmp))
        self.addCleanup(sys.modules.pop, "rev_modulo_teste", None)
        m = importlib.import_module("rev_modulo_teste")
        B.N._recarregar(m)                          # primeira vez: carrega e guarda a marca
        m.VALOR = "em memória"
        self.assertEqual(B.N._recarregar(m).VALOR, "em memória")     # arquivo igual: não recarrega
        mod.write_text("VALOR = 2\n")
        os.utime(mod, ns=(time.time_ns() + 10 ** 9, time.time_ns() + 10 ** 9))
        self.assertEqual(B.N._recarregar(m).VALOR, 2)

    def test_modulo_recarrega_quando_a_unidade_ativa_muda(self):
        """sei_relatorio fixa UNIDADE ao carregar: o relatório pedido na GERCON não pode sair com a sigla da GEREST."""
        with U.usar("GEREST"):
            self.assertIn("GEREST", B.R.modulo_relatorio().UNIDADE)
        with U.usar("GERCON"):
            self.assertIn("GERCON", B.R.modulo_relatorio().UNIDADE)
            self.assertIn("GERCON", B.R.modulo_relatorio_diario().UNIDADE)
        with U.usar("GEREST"):
            self.assertIn("GEREST", B.R.modulo_relatorio().UNIDADE)
            self.assertIn("GEREST", B.R.modulo_relatorio_diario().UNIDADE)
            self.assertIn("GEREST", B.R.modulo_relatorio().RE_REMESSA.pattern)

    def test_gravacoes_de_estado_sao_atomicas(self):
        """Nenhum JSON de estado é gravado com write_text direto (meio arquivo se o Pi reinicia)."""
        fonte = fonte_do_robo()
        diretas = [l.strip() for l in fonte.splitlines()
                   if ".write_text(json.dumps(" in l and not l.strip().startswith(("tmp.", "temporario."))]
        self.assertEqual(diretas, [])

    def test_claude_nao_grava_nos_modulos_do_robo(self):
        """A pasta jasei/ é código do robô: o Claude das análises não pode gravar nela (como já não grava em *.py)."""
        regras = B.AN._regras_bloqueio("/home/x", "/home/x/sei_coleta")
        self.assertIn("Edit(//home/x/sei_coleta/jasei/**)", regras)
        self.assertIn("Edit(//home/x/sei_coleta/*.py)", regras)

    def test_claude_nao_mexe_no_painel_do_gestor(self):
        """Os arquivos do painel (painel/) e os dados dele (~/.config/sei_coleta/painel, logs/) ficam fora do Claude."""
        regras = B.AN._regras_bloqueio("/home/x", "/home/x/sei_coleta")
        self.assertIn("Edit(//home/x/sei_coleta/painel/**)", regras)
        for t in ("Read", "Edit"):
            self.assertIn(f"{t}(//home/x/.config/sei_coleta/**)", regras)   # inclui painel/ (convites, sessões)
            self.assertIn(f"{t}(//home/x/sei_coleta/logs/**)", regras)      # inclui painel_acessos.jsonl

    def test_trabalhos_de_fundo_aparecem_no_status(self):
        """As três funções de segundo plano ficam embrulhadas (📈 Status), morem no sei_bot.py ou em jasei/."""
        import sys
        for nome in ("ler_plano_auto", "conferencia_leve", "gerar_e_enviar_relatorio_diario"):
            donos = [m for n, m in sys.modules.items() if (n == "sei_bot" or n.startswith("jasei.")) and nome in vars(m)]
            self.assertEqual(len(donos), 1, nome)
            self.assertTrue(hasattr(vars(donos[0])[nome], "__wrapped__"), nome)

    def test_log_de_estudo_le_a_configuracao_do_nucleo(self):
        """A lista de configurações do log de estudo busca cada constante no núcleo (em globals() viria vazio)."""
        self.assertNotIn("globals().get(k)", fonte_do_robo())
        for k in ("ROTINA_HORA", "LEITURA_USO_MIN", "ACOMP_DIAS"):
            self.assertIsNotNone(getattr(B.N, k, None), k)

    def test_texto_diario_abre_a_tela_do_diario(self):
        """Pedido em texto livre sobre o Diário chega à tela do Diário (o caminho não tinha teste)."""
        with patch.object(B.D, "dom_tela") as tela:
            self.assertTrue(B.D.texto_do_diario("diário"))
        tela.assert_called_once()

    def test_texto_da_rotina_sem_palavra_repetida(self):
        fonte = fonte_do_robo()
        self.assertNotIn("plural(qtd_saidas_noite()", fonte)

    def test_sessao_para_tarefa_entra_tambem_sem_aba_logada(self):
        for codigo in (2, 3):
            with patch.object(B.N, "verificar_sessao", return_value=codigo), patch.object(B.SC, "tem_credencial", return_value=True), \
                    patch.object(B.SC, "entrar_no_sei", return_value=True):
                self.assertEqual(B.SC.sessao_para_tarefa(), 0)
        fonte = fonte_do_robo()
        self.assertEqual(fonte.count("sessao = verificar_sessao()"), 1)      # só dentro de sessao_para_tarefa


class PermissoesDeUsuario(Base):
    def test_todo_servidor_com_matricula_assina(self):
        # 2026-12-05.7 (dono): todos os servidores assinam com a própria matrícula e senha; não há botão para tirar.
        chat = 125
        arq = self.tmp / "usuarios.json"
        arq.write_text(json.dumps({"usuarios": {str(chat): {"nivel": "servidor", "matricula": "123", "pode_assinar": False}}}))
        with patch.object(B.US, "ARQ_USUARIOS", arq):
            self.assertTrue(B.US.pode_assinar(chat))

    def test_aprovacao_executa_sem_privilegio_admin_inclusive_na_thread(self):
        chat = 125
        observado = []
        executou = threading.Event()

        def na_thread():
            observado.append(B.N.pedido_do_admin())
            executou.set()

        def tratar(_):
            observado.append(B.N.pedido_do_admin())
            B.N.em_thread(na_thread)

        with patch.multiple(B.N.ATUAL, pedido_admin=True, chat=B.N.CHAT_ID, aprovado=False, create=True), \
                patch.object(B.N, "evento"), patch.object(B.US, "ARQ_APROVACOES", self.tmp / "aprovacoes.json"), \
                patch.object(B.US, "nome_de", return_value="Servidor"), \
                patch.object(B.US, "nivel_de", return_value="servidor"), \
                patch.object(B.US, "unidades_do_chat", return_value=[U.PADRAO]):
            for rota, entrada in (("tratar", {"texto": "/analisar"}), ("tratar_botao", {"botao": "aqm:123"})):
                with self.subTest(rota=rota):
                    observado.clear()
                    executou.clear()
                    pedido = {"chat": chat, "o_que": "pediu uma análise", "unidade": U.PADRAO, **entrada}
                    with patch.object(B.US, "ler_aprovacoes", return_value={"p": pedido}), \
                            patch.object(B.US.RO, rota, side_effect=tratar) as executar:
                        B.US.decidir_aprovacao("s:p", None)
                    executar.assert_called_once()
                    self.assertTrue(B.N.pedido_do_admin())
                    self.assertTrue(executou.wait(2))
                    self.assertEqual(observado, [False, False])


if __name__ == "__main__":
    unittest.main()


class RespostaDaRevisao(Base):
    def test_resposta_invalida_nao_grava_nem_edita(self):
        with patch.object(B.RO.N, "BASE", self.tmp), patch.object(B.RO.N, "editar") as editar:
            B.RO.responder_revisao("c7:talvez", 10, "Corrigir X?")
        self.assertFalse((self.tmp / "estado" / "_neon_respostas.jsonl").exists())
        editar.assert_not_called()

    def test_sim_e_nao_gravados_e_mensagem_marcada(self):
        with patch.object(B.RO.N, "BASE", self.tmp), patch.object(B.RO.N, "editar") as editar:
            B.RO.responder_revisao("c7:s", 10, "Corrigir X?")
            B.RO.responder_revisao("c8:n", 11, "Corrigir Y?")
        linhas = [json.loads(x) for x in (self.tmp / "estado" / "_neon_respostas.jsonl").read_text().splitlines()]
        self.assertEqual([(x["id"], x["resposta"]) for x in linhas], [("c7", "sim"), ("c8", "nao")])
        self.assertIn("✅ Sim", editar.call_args_list[0].args[1])
        self.assertIn("❌ Não", editar.call_args_list[1].args[1])
