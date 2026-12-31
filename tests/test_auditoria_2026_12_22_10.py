import asyncio
import json
import subprocess
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import sei_bot
import sei_dom as dm
import sei_plano as plano
from jasei import antigravity as AG, contas_claude as CC, cota_claude as Q
from jasei import dom as D, nucleo as N, rotinas, usuarios as US
from jasei.ia import saude

DIA = date(2026, 12, 18)
ISO = str(DIA)
HORA = datetime(2026, 12, 18, 10, 5)
PARTE = "A01 | ★ | Portaria muda a chefia da GEREST.\nFIM DA PARTE 1/1"


class Queda(BaseException):
    pass


class Auditoria10(unittest.TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.base = Path(pasta.name)
        self.enterContext(patch.multiple(dm, PASTA=self.base / "dom", ARQ_ESTADO=self.base / "estado.json"))
        self.enterContext(patch.multiple(N, CHAT_ID=1, tarefa=N.Tarefa(), DOM_ATIVO=True,
                                         DOM_LER_SOZINHO=True, ANALISE_ATIVA=True))
        self.enterContext(patch.object(N.ATUAL, "chat", 1, create=True))
        self.enterContext(patch.object(D, "DOM", dict(D.DOM, ativo=False, fila=[], ultima_retomada=0)))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=0))
        self.evento = self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(N, "editar"))
        self.enterContext(patch.object(N, "em_thread", side_effect=lambda f, *a: f(*a)))
        self.enterContext(patch.object(CC, "arq", return_value=self.base / "contas.json"))
        self.enterContext(patch.object(AG, "identidade", return_value={"email": "a@example.invalid"}))
        self.enterContext(patch.object(saude, "registrar_leitura_valida"))

    def edicao(self):
        pasta = dm.pasta_do_dia(DIA)
        pasta.mkdir(parents=True)
        ed = dict(dia=ISO, num=8925, suf="", url="local", paginas=["Portaria de troca de chefia. " * 3],
                  atos=[dict(titulo="Portaria", secao="", pag=1)], sem_texto=[])
        (pasta / "edicao-8925.json").write_text(json.dumps(ed))
        usuarios = {str(i): dict(nivel="servidor", lotacao="GEREST", dom_auto=True) for i in (2, 3, 4)}
        self.enterContext(patch.object(US, "ler_usuarios", return_value={"usuarios": usuarios}))
        self.impacto = self.enterContext(patch.object(D, "dom_avisos_de_impacto"))
        self.ia = self.enterContext(patch.object(D, "dom_claude", side_effect=[(True, PARTE), (True, "Resumo.")]))

    def test_01_reinicio(self):
        self.edicao()
        with patch.object(D, "datetime", wraps=datetime) as dt, patch.object(D.time, "sleep", side_effect=[None, Queda]):
            dt.now.return_value = HORA
            self.ia.side_effect = Queda
            with self.assertRaises(Queda):
                D.relogio_dom()
        self.ia.side_effect = [(True, PARTE), (True, "Resumo.")]
        self.assertTrue(D.dom_retomar_automatica(dm, dm.ler_estado(), HORA))
        self.assertEqual(dm.ler_estado()["lido_ok"], ISO)

    def test_02_pendencias(self):
        self.edicao()
        dm.gravar_estado({"dia_ok": ISO})
        self.enviar.side_effect = [10, 0, None, Queda]
        with self.assertRaises(Queda):
            D.dom_ler("padrao", ISO, True)
        self.enviar.side_effect = None
        self.enviar.reset_mock()
        D.dom_retomar_automatica(dm, dm.ler_estado(), HORA)
        self.assertEqual([c.kwargs.get("chat") for c in self.enviar.call_args_list], [3, 4])
        self.assertEqual(dm.ler_estado()["lido_ok"], ISO)

    def test_02_quem_bloqueou_nao_segura_a_leitura(self):
        self.edicao()
        dm.gravar_estado({"dia_ok": ISO})
        self.enviar.side_effect = lambda *a, **k: None if k.get("chat") == 3 else 1
        for vez in range(4):
            self.assertNotEqual(dm.ler_estado().get("lido_ok"), ISO, vez)
            D.dom_ler("padrao", ISO, True)
        self.assertEqual(dm.ler_estado()["lido_ok"], ISO)

    def test_rascunho_truncado_recomeca(self):
        eds = [dict(dia=ISO, num=8925, suf="")]
        arq = dm.caminho_leitura(eds, "x")
        arq.parent.mkdir(parents=True)
        arq.write_text("{")
        self.assertIsNone(dm.ler_leitura(eds, "x"))

    def test_03_pdf_ilegivel(self):
        with patch.object(dm, "extrair", return_value=dict(paginas=[], atos=[], sem_texto=[])):
            with self.assertRaises(ValueError):
                dm.guardar_edicao(DIA, 1, "", b"%PDF")
        self.assertFalse(dm.edicoes_locais(DIA))
        ed = dict(dia=ISO, letra="A", num=1, paginas=[], atos=[])
        self.assertFalse(dm.ler_completo([ed], "padrao", [], Mock())["ok"])

    def executar_ia(self):
        for nome in ("disponivel", "_preparar_estado_avulso", "_comando_avulso", "_avisar_chamada"):
            self.enterContext(patch.object(AG, nome, return_value=["falso"]))
        self.enterContext(patch.object(saude, "registrar_chamada"))
        decisao = dict(conta="agy", id_cli="Gemini Neon (High)", fabricante="gemini", ok=True)
        D._dom_ag("instrucao", "parte", decisao, fundo=True)

    def test_04_coleta_viva(self):
        coleta = N.tarefa.proc = Mock()
        coleta.poll.return_value = None
        ia = Mock()
        ia.poll.return_value = 0
        ia.communicate.side_effect = lambda **kw: (D.CM.cmd_parar(""), None)
        N.tarefa.ocupar("conferência", chrome=True)
        with (patch.object(subprocess, "Popen", return_value=ia),
              patch.object(D.CM, "ARQ_FUNDO_PAUSA", self.base / "estado" / "_fundo_pausa.json")):
            self.executar_ia()
        self.assertIs(N.tarefa.proc, coleta)
        coleta.send_signal.assert_called_once()
        ia.send_signal.assert_called_once()
        self.assertFalse(N.tarefa.acompanhados)

    def test_05_pedido_privado(self):
        self.edicao()
        vistos = []
        self.ia.side_effect = lambda *a, **kw: (False, vistos.append(D.DOM["atual"]) or "fim")
        D.dom_ler("SIGILO42", ISO)
        self.assertTrue(vistos)
        self.assertNotIn("SIGILO42", str(vistos))

    def test_06_cota_ilegivel(self):
        arq = self.base / "cota.json"
        arq.write_text('{"uso":')
        with patch.object(Q, "_arq_cota_do_perfil", return_value=arq):
            self.assertFalse(Q.registrar_leitura_da_conta("conta1", {"semana_pct": .97}))
        self.assertEqual(arq.read_text(), '{"uso":')
        self.assertEqual(self.evento.call_args.args[0], "erro")

    def test_07_medicao_antiga(self):
        CC.guardar_uso("codex", dict(semana_pct=.97, lido_em=HORA.isoformat()))
        CC.guardar_uso("codex", dict(semana_pct=.50, lido_em=ISO))
        self.assertEqual(CC.ler()["uso"]["codex"]["semana_pct"], .97)

    def test_08_expediente(self):
        estado = {}
        for dia, texto in [(ISO, "Fica decretado ponto facultativo"), ("2026-12-15", "Haverá expediente normal")]:
            ed = dict(dia=dia, paginas=[texto + " no dia 24 de dezembro de 2026."])
            dm.anotar_expediente_das_edicoes([ed], estado)
        self.assertIn("2026-12-24", estado["extras"])

    def test_09_continuacao_manual(self):
        self.edicao()
        dm.gravar_estado({"dia_ok": ISO})
        D.dom_auto_marcar(DIA, parou="cota")
        D.dom_ler("padrao", ISO)
        D.dom_ler("padrao", ISO)
        self.impacto.assert_called_once()

    def test_10_recusa(self):
        self.edicao()
        self.ia.side_effect = [(True, PARTE), (True, "Não recebi as anotações para escrever o resumo.")]
        D.dom_ler("padrao", ISO, True)
        self.assertNotEqual(dm.ler_estado().get("lido_ok"), ISO)
        self.enviar.assert_not_called()

    def test_11_historico(self):
        num, dia = dm.REF
        self.assertIn(num, dm.candidatos(dia, dict(num=9000, ultimo=ISO)))
        self.assertIn(num, dm.candidatos(dia, dict(num=8925)))

    def test_12_prazo_da_vaga(self):
        tempo = [0]

        def esperar(timeout):
            tempo[0] += timeout
            if tempo[0] >= 900:
                trava.release()

        relogio = SimpleNamespace(monotonic=lambda: tempo[0], time=lambda: tempo[0])
        with patch.object(N, "TRAVA_CLAUDE") as trava, patch.object(N.FP.trava, "wait", side_effect=esperar), \
                patch.object(AG, "time", relogio), patch.object(subprocess, "Popen") as iniciar:
            trava.acquire.side_effect = lambda *a, **kw: tempo[0] >= 900
            self.executar_ia()
        self.assertLessEqual(tempo[0], N.DOM_TIMEOUT_MIN * 60 + 1)
        iniciar.assert_not_called()

    def test_13_conversa(self):
        conversa = SimpleNamespace(url=plano.URL + "/chat/conversa")
        self.assertFalse(plano.abas_sobrando([conversa]))

    def test_14_captura_login(self):
        page = AsyncMock(url=plano.URL_LOGIN)
        page.locator = Mock()
        with patch.object(plano, "BASE", self.base), patch.multiple(N, BASE=self.base, PASTA_LOGS=self.base / "logs"), \
                patch.object(subprocess, "run", return_value=SimpleNamespace(stdout="")), \
                patch.object(Q, "linhas_tetos_por_conta", return_value=[]):
            asyncio.run(plano.guardar_tela(page, "claude_login"))
            (self.base / "logs/claude_login.png").write_bytes(b"antiga")
            with zipfile.ZipFile(rotinas.gerar_log_estudo()) as z:
                self.assertNotIn("claude_login.png", z.namelist())
        self.assertTrue(page.screenshot.await_args.kwargs.get("mask"))

    def test_15_historico_externo(self):
        CC.guardar_uso("codex", dict(semana_pct=.4, lido_em=datetime.now().isoformat()))
        ev = dict(self.evento.call_args.kwargs, tipo="cota", t=ISO)
        antigo = {k: v for k, v in ev.items() if k != "ok"}
        self.assertIn("2 leituras ok", "\n".join(Q.linhas_leituras_plano([ev, antigo])))
        self.assertTrue(ev["ok"])
