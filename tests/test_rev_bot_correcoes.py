"""Revisão geral de 2026-11-14: correções do sei_bot.py (cada teste falhava antes da correção)."""
import json
import os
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
                (U, "BASE", self.tmp), (B, "BASE", self.tmp),
                (B, "api", lambda *a, **k: {"ok": True, "result": {"message_id": 1}}),     # nada sai para o Telegram
                (B, "enviar", lambda t, **k: self.enviadas.append(t) or 1),
                (B, "editar", lambda m, t, **k: self.enviadas.append(t) or 1),
                (B, "Painel", _Painel), (B, "registrar", lambda *a, **k: None)):
            p = patch.object(alvo, nome, valor)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [setattr(B.tarefa, k, v) for k, v in (("proc", None), ("nome", ""), ("painel", None))])
        self.addCleanup(B.ESPERAS.clear)


class PrepararOcupado(Base):
    """Achado 1: com o navegador ocupado (código 6) sobra o _preparar.json de outra execução."""

    def _sobra(self, acao="criar"):
        (self.tmp / "envios" / "_preparar.json").write_text(json.dumps(
            {"ok": True, "acao": acao, "documento": "Despacho 999 (outro processo)", "numero_sei": "99999999"}))

    def test_codigo_6_nao_mostra_resultado_de_outra_execucao(self):
        self._sobra()
        r = B.resultado_do_preparar(6, ["OCUPADO: outra execução está usando o Chrome agora."], "criar")
        self.assertFalse(r["ok"])
        self.assertIn(B.MSG_NAVEGADOR_OCUPADO, r["mensagem"])

    def test_resultado_de_outra_acao_nao_vale(self):
        self._sobra("assinar")
        self.assertFalse(B.resultado_do_preparar(1, ["erro"], "criar")["ok"])

    def test_resultado_da_propria_acao_vale(self):
        self._sobra()
        self.assertTrue(B.resultado_do_preparar(0, [], "criar")["ok"])

    def test_minuta_nao_recebe_documento_de_outro_processo(self):
        self._sobra()
        m = {"id": "26180000011112_1", "numero": "26.18.000001111-2", "tipo": "Despacho", "tipo_sei": "Despacho",
             "modo": "redigir", "status": "aprovada", "texto": "texto A", "nivel_acesso": "Público", "versoes": []}
        B.gravar_minuta(m)
        depois = []

        def falso_rodar(nome, cmd, fim, **k):
            fim(6, ["OCUPADO: outra execução está usando o Chrome agora."])
        with patch.object(B, "rodar_em_segundo_plano", falso_rodar), patch.object(B, "modo_chrome", lambda: "visivel"), \
                patch.object(B, "em_thread", lambda f, *a, **k: depois.append(getattr(f, "__name__", f))), \
                patch.object(B, "modulo_resumo", lambda: type("R", (), {
                    "formatar_numero": staticmethod(lambda d: "26.18.000001111-2")})):
            B.preparar_no_sei("criar", "26180000011112", "26180000011112_1")
        lida = B.ler_minuta("26180000011112_1")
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
        with patch.object(B, "ARQ_USUARIOS", arq), patch.object(B, "ARQ_ATIVIDADE", self.tmp / "ativ.jsonl"), \
                patch.object(B, "garantir_teclado", lambda *a, **k: None), \
                patch.object(B, "responder_ja_sei", lambda *a, **k: None), \
                patch.object(B, "avisar_rotina_em_curso", lambda *a, **k: None):   # texto solto vira pergunta: sem Claude
            try:
                B.tratar_botao({"id": "1", "data": "ask:edit_usuario:555:nivel",
                                "message": {"chat": {"id": 555}, "message_id": 9}, "from": {}})
            except KeyError:
                pass
            self.assertNotIn(555, B.ESPERAS)
            B.tratar({"chat": {"id": 555, "type": "private"}, "text": "diretor", "message_id": 10, "from": {}})
            self.assertEqual(B.nivel_de(555), "observador")

    def test_perguntar_tipo_desconhecido_nao_deixa_espera(self):
        with patch.object(B, "chat_atual", return_value=777):
            B.perguntar("tipo_que_nao_existe", "x")
        self.assertNotIn(777, B.ESPERAS)

    def test_tipos_dos_botoes_existentes_continuam_aceitos(self):
        for tipo in ("processo", "buscar", "varrer", "analisar", "doc", "destino", "pergunta", "acompanhar",
                     "desacompanhar", "msg_usuario", "aviso_todos"):
            self.assertIn(tipo, B.ASK_POR_BOTAO)
            self.assertIn(tipo, B.PERGUNTAS)

    def test_decisao_da_queda_de_conexao_so_do_administrador(self):
        for nivel in ("observador", "servidor", "gerente", "diretor"):
            self.assertFalse(B.permitido(nivel, botao="cx:encerrar"))
            self.assertFalse(B.permitido(nivel, botao="cx:continuar"))
            self.assertTrue(B.permitido(nivel, botao="cx:1:todos"))       # paginação da caixa segue aberta
        self.assertTrue(B.permitido("admin", botao="cx:encerrar"))


class UsuariosIlegivel(Base):
    """Achado 10: cadastro truncado era lido como vazio e regravado vazio."""

    def setUp(self):
        super().setUp()
        self.arq = self.tmp / "usuarios.json"
        bom = {"usuarios": {str(n): {"nome": f"U{n}", "nivel": "servidor"} for n in range(100, 140)}}
        self.truncado = json.dumps(bom)[:-7]
        self.arq.write_text(self.truncado, encoding="utf-8")
        p = patch.object(B, "ARQ_USUARIOS", self.arq)
        p.start()
        self.addCleanup(p.stop)

    def test_ilegivel_fecha_o_acesso_sem_virar_desconhecido(self):
        self.assertEqual(B.nivel_de(100), "suspenso")

    def test_gravacao_recusada_e_copia_guardada(self):
        d = B.ler_usuarios()
        d["usuarios"]["999"] = {"nome": "Novo", "nivel": "servidor"}
        B.gravar_usuarios(d)
        self.assertEqual(self.arq.read_text(encoding="utf-8"), self.truncado)
        self.assertEqual((self.tmp / "usuarios.json.corrompido").read_text(encoding="utf-8"), self.truncado)

    def test_arquivo_que_nao_existe_continua_cadastro_vazio(self):
        self.arq.unlink()
        d = B.ler_usuarios()
        self.assertNotIn("_ilegivel", d)
        d["usuarios"]["1"] = {"nome": "A", "nivel": "servidor"}
        B.gravar_usuarios(d)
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
        with patch.object(B, "rodar_claude", return_value=(-3, "COTA_RESERVADA: limite esgotado")), \
                patch.object(B, "instrucao_de", return_value="x"), patch.object(B, "pasta_do_processo", return_value=pasta):
            self.assertEqual(len(B.fila_revisoes_saida()), 1)
            B.revisar_saidas(0)
            self.assertNotIn("saida_revisada", json.loads(est.read_text(encoding="utf-8")))
            self.assertEqual(len(B.fila_revisoes_saida()), 1)

    def test_claude_rodou_sem_gravar_sai_da_fila(self):
        pasta, est = self._preparar()
        with patch.object(B, "rodar_claude", return_value=(0, "ok")), \
                patch.object(B, "instrucao_de", return_value="x"), patch.object(B, "pasta_do_processo", return_value=pasta):
            B.revisar_saidas(0)
            self.assertIn("saida_revisada", json.loads(est.read_text(encoding="utf-8")))


class ProcessoDoClaude(Base):
    """Achado 5: _rodar_claude relia a global tarefa.proc a cada volta."""

    def _rodar(self, mexer):
        res = {}

        def alvo():
            try:
                res["r"] = B._rodar_claude("Analise o processo")
            except Exception as e:
                res["r"] = repr(e)
        with patch.object(B, "INTERVALO_EDICAO_S", 0.1), patch.object(B, "cwd_claude", return_value=self.tmp), \
                patch.object(B, "comando_claude", return_value=["sh", "-c", "sleep 0.8; echo SAIDA_DA_ANALISE"]), \
                patch.object(B, "ambiente_claude", return_value=None):
            t = threading.Thread(target=alvo)
            t.start()
            time.sleep(0.3)
            mexer()
            t.join()
        return res["r"]

    def test_outra_tarefa_zera_o_processo(self):
        def zerar():
            B.tarefa.proc = None
        r = self._rodar(zerar)
        self.assertEqual(r[0], 0, r)
        self.assertIn("SAIDA_DA_ANALISE", r[1])

    def test_outra_tarefa_troca_o_processo(self):
        def trocar():
            B.tarefa.proc = subprocess.Popen(["sh", "-c", "echo SAIDA_DA_OUTRA_TAREFA"], stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, text=True)
        r = self._rodar(trocar)
        self.assertIn("SAIDA_DA_ANALISE", r[1])
        self.assertNotIn("OUTRA_TAREFA", r[1])

    def test_claude_fora_da_vaga_nao_troca_processo_vivo_de_outra_tarefa(self):
        vivo = subprocess.Popen(["sleep", "5"])
        self.addCleanup(vivo.kill)
        B.tarefa.proc = vivo
        with patch.object(B, "cwd_claude", return_value=self.tmp), patch.object(B, "ambiente_claude", return_value=None), \
                patch.object(B, "comando_claude", return_value=["sh", "-c", "echo ok"]):
            B._rodar_claude("Sugestões do orçamento")
        self.assertIs(B.tarefa.proc, vivo)

    def test_liberar_solta_a_vaga(self):
        self.assertTrue(B.tarefa.ocupar("teste", _Painel()))
        B.tarefa.progresso = "1 de 2"
        B.tarefa.liberar()
        self.assertFalse(B.tarefa.ocupada())
        self.assertEqual((B.tarefa.proc, B.tarefa.progresso, B.tarefa.painel), (None, "", None))


class FilaDaNoite(Base):
    """Achados 5 e 13: a fila perdia quem entrava no meio e deixava a vaga presa."""

    def test_nao_perde_quem_entra_no_meio_e_solta_a_vaga(self):
        nums = ("26.18.000000001-0", "26.18.000000002-0", "26.18.000000003-0")
        pastas = {}
        for n in nums:
            pastas[n] = self.tmp / "caixa" / n
            pastas[n].mkdir(parents=True)
        B.guardar_para_a_noite(list(nums[:2]))
        vaga = []

        def analisar(n, painel=None):
            vaga.append(B.tarefa.ocupada())
            if n == nums[0]:
                B.guardar_para_a_noite([nums[2]])
            return False, "limite"
        with patch.object(B, "pasta_do_processo", side_effect=lambda n: pastas.get(n)), \
                patch.object(B, "analisar_processo_agora", side_effect=analisar), \
                patch.object(B, "dentro_da_rotina", return_value=True), \
                patch.object(B, "cota_permite", return_value=(True, "")):
            B.analisar_fila_da_noite()
        self.assertEqual(sorted(B.ler_fila_da_noite()), sorted(nums))
        self.assertEqual(vaga, [True, True])
        self.assertFalse(B.tarefa.ocupada())

    def test_analisado_sai_da_fila(self):
        n = "26.18.000000001-0"
        pasta = self.tmp / "caixa" / n
        pasta.mkdir(parents=True)
        B.guardar_para_a_noite([n])
        with patch.object(B, "pasta_do_processo", return_value=pasta), \
                patch.object(B, "analisar_processo_agora", return_value=(True, "")), \
                patch.object(B, "dentro_da_rotina", return_value=True), \
                patch.object(B, "cota_permite", return_value=(True, "")):
            B.analisar_fila_da_noite()
        self.assertEqual(B.ler_fila_da_noite(), {})

    def test_vaga_ocupada_deixa_a_fila_para_depois(self):
        n = "26.18.000000001-0"
        pasta = self.tmp / "caixa" / n
        pasta.mkdir(parents=True)
        B.guardar_para_a_noite([n])
        B.tarefa.ocupar("pedido de um usuário")
        with patch.object(B, "pasta_do_processo", return_value=pasta), \
                patch.object(B, "analisar_processo_agora") as analisar:
            B.analisar_fila_da_noite()
        analisar.assert_not_called()
        self.assertEqual(B.tarefa.nome.split("] ")[-1], "pedido de um usuário")
        self.assertIn(n, B.ler_fila_da_noite())


class ParadaTotal(Base):
    """Achado 6: com 🛑 Finalizar tudo ligado, nada de SEI nem de Claude, nem pedido."""

    def setUp(self):
        super().setUp()
        p = patch.dict(B.KILL, {"ativo": True})
        p.start()
        self.addCleanup(p.stop)

    def test_nao_abre_subprocesso_do_sei(self):
        with patch.object(B.subprocess, "Popen", side_effect=AssertionError("abriu subprocesso")):
            r = B.rodar_preparar(["iniciar", "x.json"], _Painel())
            self.assertFalse(r["ok"])
            self.assertEqual(r["mensagem"], B.MSG_TRAVADO)
            self.assertEqual(B.coletar_processo("26.18.000000001-0", _Painel()), -1)

    def test_nao_entra_no_sei(self):
        with patch.object(B, "tem_credencial", return_value=True), \
                patch.object(B.subprocess, "run", side_effect=AssertionError("tentou entrar")):
            self.assertFalse(B.entrar_no_sei(avisar=False))

    def test_pergunta_nao_chama_o_claude(self):
        with patch.object(B, "pergunta_indisponivel", return_value=False), patch.object(B, "chat_atual", return_value=1), \
                patch.object(B, "_responder_ja_sei", side_effect=AssertionError("chamou o Claude")):
            B.responder_ja_sei("qual o prazo?")
        self.assertEqual(self.enviadas, [B.MSG_TRAVADO])


class PerguntaComClaudeMudo(Base):
    """Achado 12: o tempo-limite só era conferido quando chegava uma linha."""

    def test_claude_mudo_e_encerrado_no_tempo_limite(self):
        falso = self.tmp / "claude_mudo.sh"
        falso.write_text("#!/bin/sh\nsleep 6\n")
        falso.chmod(falso.stat().st_mode | stat.S_IEXEC)
        with patch.object(B, "achar_claude", lambda: str(falso)), patch.object(B, "_suporta_parciais", lambda: False), \
                patch.object(B, "proteger_claude", lambda: None), patch.object(B, "pasta_consulta", lambda: str(self.tmp)), \
                patch.object(B, "ambiente_claude", lambda: None), patch.object(B, "registrar_uso_claude", lambda *a, **k: None), \
                patch.object(B, "PERGUNTA_TIMEOUT_MIN", 0.01), patch.object(B, "instrucao_pergunta", lambda p: p), \
                patch.object(B, "chat_atual", return_value=1):
            inicio = time.time()
            B._responder_ja_sei("qual o prazo?")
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
        B.ORCANDO.add("2618000000011")
        self.addCleanup(B.ORCANDO.discard, "2618000000011")
        with patch.object(B, "_montagem", lambda: M), patch.object(B, "menu_orcar", lambda *a, **k: None):
            B.gravar_info_obra("2618000000011", "prazo: 12")
        self.assertFalse(M.gravou)
        self.assertTrue(any("refazendo o orçamento" in t for t in self.enviadas))

    def test_numero_forjado_no_botao_nao_chega_ao_caminho(self):
        with U.usar("GERCON"), patch.object(B, "menu_pacote") as pacote, patch.object(B, "menu_orcar") as orcar:
            B.tratar_botao_licitacao("lp", "../../fora", 1)
            B.tratar_botao_orcar("op", "ini:../../fora", 1)
            pacote.assert_not_called()
            orcar.assert_not_called()
            B.tratar_botao_licitacao("lp", "2618000000011", 1)
            B.tratar_botao_orcar("op", "ini:2618000000011", 1)
            pacote.assert_called_once()
            orcar.assert_called_once()


class ListaIncompleta(Base):
    """Achado 2 (lado do robô): a interrupção do sei_caixa vira aviso ao administrador, sem repetição."""

    def test_aviso_ao_administrador_um_por_periodo(self):
        B._AVISOU_LISTA.clear()
        linhas = ["x", "LISTA INCOMPLETA: 100 processos lidos, eram 400. Varredura interrompida sem marcar saídas"]
        self.assertTrue(B.lista_incompleta(linhas, "GEREST"))
        self.assertTrue(B.lista_incompleta(linhas, "GEREST"))
        self.assertEqual(len(self.enviadas), 1)
        self.assertIn("/varrer aceitar", self.enviadas[0])
        self.assertFalse(B.lista_incompleta(["Coleta concluída"], "GEREST"))

    def test_varrer_aceitar_passa_a_liberacao_ao_coletor(self):
        visto = {}

        def falso(nome, cmd, fim, **k):
            visto.update(k)
        with patch.object(B, "rodar_em_segundo_plano", falso):
            B.cmd_varrer("/varrer aceitar")
            self.assertEqual(visto["env"]["SEI_ACEITAR_LISTA_MENOR"], "1")
            B.cmd_varrer("/varrer")
            self.assertIsNone(visto["env"])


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
        B._recarregar(m)                          # primeira vez: carrega e guarda a marca
        m.VALOR = "em memória"
        self.assertEqual(B._recarregar(m).VALOR, "em memória")     # arquivo igual: não recarrega
        mod.write_text("VALOR = 2\n")
        os.utime(mod, ns=(time.time_ns() + 10 ** 9, time.time_ns() + 10 ** 9))
        self.assertEqual(B._recarregar(m).VALOR, 2)

    def test_modulo_recarrega_quando_a_unidade_ativa_muda(self):
        """sei_relatorio fixa UNIDADE ao carregar: o relatório pedido na GERCON não pode sair com a sigla da GEREST."""
        with U.usar("GEREST"):
            self.assertIn("GEREST", B.modulo_relatorio().UNIDADE)
        with U.usar("GERCON"):
            self.assertIn("GERCON", B.modulo_relatorio().UNIDADE)
            self.assertIn("GERCON", B.modulo_relatorio_diario().UNIDADE)
        with U.usar("GEREST"):
            self.assertIn("GEREST", B.modulo_relatorio().UNIDADE)
            self.assertIn("GEREST", B.modulo_relatorio_diario().UNIDADE)
            self.assertIn("GEREST", B.modulo_relatorio().RE_REMESSA.pattern)

    def test_gravacoes_de_estado_sao_atomicas(self):
        """Nenhum JSON de estado é gravado com write_text direto (meio arquivo se o Pi reinicia)."""
        fonte = Path(B.__file__).read_text(encoding="utf-8")
        diretas = [l.strip() for l in fonte.splitlines()
                   if ".write_text(json.dumps(" in l and not l.strip().startswith(("tmp.", "temporario."))]
        self.assertEqual(diretas, [])

    def test_texto_da_rotina_sem_palavra_repetida(self):
        fonte = Path(B.__file__).read_text(encoding="utf-8")
        self.assertNotIn("plural(qtd_saidas_noite()", fonte)

    def test_sessao_para_tarefa_entra_tambem_sem_aba_logada(self):
        for codigo in (2, 3):
            with patch.object(B, "verificar_sessao", return_value=codigo), patch.object(B, "tem_credencial", return_value=True), \
                    patch.object(B, "entrar_no_sei", return_value=True):
                self.assertEqual(B.sessao_para_tarefa(), 0)
        fonte = Path(B.__file__).read_text(encoding="utf-8")
        self.assertEqual(fonte.count("sessao = verificar_sessao()"), 1)      # só dentro de sessao_para_tarefa


if __name__ == "__main__":
    unittest.main()
