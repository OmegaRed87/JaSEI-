import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from sei_visibilidade import CAMPO_SERVIDORES_DONO
from jasei import analise as AN, cota_claude as Q, fila_pedidos as FP
from jasei import nucleo as N, pensar as PJ, pergunte as PG, usuarios as US


CHAT = 125
D = "26180000000010"
NUMERO = "26.18.000000001-0"
UNIDADE = "GERCON"
MARCA = "PONTO_CONTESTADO: dono do SCC é a GERPFC"


class PensarTurno(unittest.TestCase):
    def setUp(self):
        raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pasta = raiz / "caixa" / "dia" / NUMERO
        self.pasta.mkdir(parents=True)
        (self.pasta / "dados.json").write_text(json.dumps({"numero": NUMERO}), encoding="utf-8")
        self.enterContext(patch.object(PJ.sei_unidades, "raiz", return_value=raiz))
        self.base = raiz / "consulta" / "pergunta-base-teste"
        self.enterContext(PJ.sei_unidades.usar(UNIDADE))
        self.enterContext(patch.dict(vars(N.ATUAL), chat=CHAT))
        self.enterContext(patch.dict(N.ESPERAS, {CHAT: dict(
            acao="pensar", extra=D, unidade=UNIDADE, ate=PJ.time.time() + 60)}, clear=True))
        self.enterContext(patch.dict(PJ.BUFFER, clear=True))
        self.enterContext(patch.dict(PJ.RODANDO, clear=True))
        self.enterContext(patch.dict(PJ._temporizadores, clear=True))
        self.enterContext(patch.multiple(FP, pendentes=[], reserva=None, worker=None))
        self.enterContext(patch.object(FP, "_gravar"))
        self.enterContext(patch.object(FP, "_livre", side_effect=lambda: FP.reserva is None))
        self.enterContext(patch.object(PJ, "arquivo", return_value=raiz / "historico.json"))
        self.enterContext(patch.object(AN, "pasta_do_processo", return_value=self.pasta))
        self.enterContext(patch.object(AN, "pasta_consulta", return_value=self.base.parent))
        self.enterContext(patch.object(AN, "achar_claude", return_value="claude-falso"))
        self.enterContext(patch.object(US, "nivel_de", return_value="servidor"))
        self.enterContext(patch.object(US, "unidades_do_chat", return_value=[UNIDADE]))
        self.acesso = self.enterContext(patch.object(US, "pode_ver_processo", return_value=True))
        self.enterContext(patch.object(US, "permitido", return_value=True))
        oferta = {"conta": "conta1", "fabricante": "claude", "id_cli": "sonnet"}
        self.admitir = self.enterContext(patch.object(AN, "admitir_ia", side_effect=lambda *a, **k: nullcontext(oferta)))
        self.uso = self.enterContext(patch.object(Q, "registrar_uso_claude"))
        self.enterContext(patch.object(PG, "_pergunta_bloqueada", return_value=False))
        self.enterContext(patch.object(PG, "_base_pronta", return_value=(
            self.base, {UNIDADE: self.base / UNIDADE}, {UNIDADE: {NUMERO: self.pasta}}, set())))
        self.ocultos = self.enterContext(patch.object(PG, "restritos_ocultos", return_value=set()))
        self.enterContext(patch.object(PG, "negacoes_leitura", return_value=["Write"]))
        self.rodar = self.enterContext(patch.object(PG, "rodar_leitura"))
        self.enviar = self.enterContext(patch.object(N, "enviar", return_value=123))
        self.editar = self.enterContext(patch.object(N, "editar"))
        self.enterContext(patch.object(N, "conversa"))
        self.enterContext(patch.object(N, "evento"))
        self.enterContext(patch.object(N, "com_assunto", side_effect=lambda texto, **_: texto))
        self.resposta("Confira o Regimento.")

    def resposta(self, texto):
        self.rodar.return_value = dict(resposta=texto, codigo=0, bruto="", custo=0.25)

    def botoes(self):
        return str(self.editar.call_args.kwargs["botoes"])

    def gravar_analise(self, analise):
        (self.pasta / "analise.json").write_text(json.dumps(analise), encoding="utf-8")

    def test_marca_ponto_some_do_texto(self):
        texto, ponto = PJ.separar_ponto(f"A análise errou.\n{MARCA}\n")
        self.assertEqual(texto, "A análise errou.")
        self.assertEqual(ponto, "dono do SCC é a GERPFC")
        self.assertEqual(PJ.separar_ponto(f"{MARCA}\nMais texto"), ("Mais texto", None))

    def test_streaming_omite_marca_incompleta_e_linha_marcada(self):
        for trecho in ("P", "PONTO_CON", MARCA, MARCA + "\n"):
            with self.subTest(trecho=trecho):
                self.assertEqual(PJ._filtrar_parcial(f"Resposta.\n{trecho}"), "Resposta.")
        self.assertEqual(PJ._filtrar_parcial(f"Resposta.\n{MARCA}\nContinuação"),
                         "Resposta.\nContinuação")

    def test_perda_de_acesso_durante_resposta_apaga_historico(self):
        PJ.acrescentar(CHAT, D, "pessoa", "antes", set())
        resultado = self.rodar.return_value

        def responder(*args, **opcoes):
            self.acesso.return_value = False
            self.assertFalse(args[5]())
            return resultado

        self.rodar.side_effect = responder
        PJ.turno(CHAT, D, "e agora?")
        self.assertFalse(PJ.arquivo(CHAT, D).exists())
        self.assertEqual(self.editar.call_args.args[1], US.NEGADO_RESTRITO)

    def test_sair_com_turno_na_fila_descarta_sem_consultar_cota(self):
        with patch.object(FP, "_livre", return_value=False), patch.object(FP.threading, "Thread"):
            PJ.turno(CHAT, D, "primeira")
            self.assertEqual(len(FP.pendentes), 1)
            PJ.sair(CHAT)
        self.enviar.reset_mock()
        FP._trabalhar()
        self.rodar.assert_not_called()
        self.admitir.assert_not_called()
        self.uso.assert_not_called()
        self.enviar.assert_not_called()

    def test_relacionado_que_virou_oculto_nao_encerra_conversa(self):
        relacionado = "26.18.000000002-8"
        self.gravar_analise({"relacionado": relacionado})
        PG._base_pronta.return_value[2][UNIDADE][relacionado] = self.pasta.with_name(relacionado)
        PJ.acrescentar(CHAT, D, "pessoa", "antes", set())
        self.resposta(f"Confira o processo {relacionado}.")
        resultado = self.rodar.return_value

        def responder(*args, **opcoes):
            self.ocultos.return_value = {"26180000000028"}
            self.assertTrue(args[5]())
            self.assertIsNone(opcoes["conferir_visibilidade"]())
            return resultado

        self.rodar.side_effect = responder
        PJ.turno(CHAT, D, "e agora?")
        texto = self.editar.call_args.args[1]
        self.assertNotIn(relacionado, texto)
        self.assertEqual(texto, US.NEGADO_RESTRITO)
        self.assertIn(CHAT, N.ESPERAS)
        self.assertEqual([t["texto"] for t in PJ.carregar(CHAT, D)["turnos"]], ["antes"])

    def test_apagar_durante_turno_impede_regravar_historico(self):
        resultado = self.rodar.return_value

        def responder(*args, **opcoes):
            PJ.apagar(CHAT, D)
            return resultado

        self.rodar.side_effect = responder
        for com_historico in (False, True):
            with self.subTest(com_historico=com_historico):
                if com_historico:
                    PJ.acrescentar(CHAT, D, "pessoa", "antes", set())
                PJ.turno(CHAT, D, "e agora?")
                self.assertFalse(PJ.arquivo(CHAT, D).exists())

    def test_turno_interrompido_guarda_pendente_sem_registrar_uso(self):
        self.rodar.return_value = dict(interrupcao="na_fila", resposta="", codigo=None, bruto="", custo=None)
        with patch.object(PJ, "guardar_pendente") as guardar:
            PJ.turno(CHAT, D, "e agora?")
        guardar.assert_called_once_with(CHAT, D, "e agora?", avisar=False)
        self.uso.assert_not_called()
        self.assertIn("Sua mensagem ficou guardada", self.editar.call_args.args[1])

    def test_perda_de_nivel_ou_caixa_avisa_sobre_acesso_a_caixa(self):
        aviso = "🔒 O acesso à caixa deste processo mudou. Abra o cartão com o acesso atual."
        for atributo, valor in (("nivel_de", "observador"), ("unidades_do_chat", [])):
            with self.subTest(atributo=atributo):
                N.ESPERAS[CHAT] = dict(acao="pensar", extra=D, unidade=UNIDADE, ate=PJ.time.time() + 60)
                with patch.object(US, atributo, return_value=valor):
                    PJ.turno(CHAT, D, "e agora?")
                self.assertEqual(self.enviar.call_args.args[0], aviso)
        self.rodar.assert_not_called()

    def test_sem_marca_nao_ha_botao_ouvir(self):
        PJ.turno(CHAT, D, "qual é a regra?")
        self.assertIn("pjs:", self.botoes())
        self.assertIn("pjd:", self.botoes())
        self.assertNotIn("pjo:", self.botoes())

    def test_analise_atualizada_avisa(self):
        self.gravar_analise({CAMPO_SERVIDORES_DONO: "dado interno"})
        PJ.acrescentar(CHAT, D, "pessoa", "antes", set())
        caminho = PJ.arquivo(CHAT, D)
        hist = PJ.carregar(CHAT, D)
        hist["analise_mtime"] = 1
        caminho.write_text(json.dumps(hist), encoding="utf-8")
        PJ.turno(CHAT, D, "mudou?")
        self.assertTrue(self.editar.call_args.args[1].startswith("ℹ️ A análise foi atualizada"))
        cmd = self.rodar.call_args.args[0]
        self.assertIn("--no-session-persistence", cmd)
        self.assertNotIn("--resume", cmd)
        self.assertIn("Pessoa: antes", cmd[2])
        self.assertNotIn("dado interno", cmd[2])

    def test_processo_de_pessoal_sem_ouvir_modelos(self):
        self.gravar_analise({"pessoal": {"tipo": "férias"}})
        self.resposta(f"A análise errou.\n{MARCA}")
        PJ.turno(CHAT, D, "qual é a regra?")
        self.assertNotIn("pjo:", self.botoes())
        self.assertNotIn(MARCA, self.editar.call_args.args[1])

    def test_turno_grava_historico_e_registra_uso_pensar(self):
        self.resposta(f"A análise errou.\n{MARCA}")
        PJ.turno(CHAT, D, "qual é a regra?")
        hist = PJ.carregar(CHAT, D)
        self.assertEqual([(t["quem"], t["texto"]) for t in hist["turnos"]],
                         [("pessoa", "qual é a regra?"), ("claude", "A análise errou.")])
        self.assertEqual(hist["pontos"][0]["ponto"], "dono do SCC é a GERPFC")
        self.assertEqual(hist["pontos"][0]["estado"], "aberto")
        self.assertIn("pjo:", self.botoes())
        self.assertEqual(self.uso.call_args.args[-1], "pensar")

    def test_dois_turnos_do_mesmo_processo_entram_na_fila(self):
        with patch.object(FP, "_livre", return_value=False), patch.object(FP.threading, "Thread"):
            PJ.turno(CHAT, D, "primeira")
            PJ.turno(CHAT, D, "segunda")
            self.assertEqual(len(FP.pendentes), 2)
        FP._trabalhar()
        self.assertEqual(self.rodar.call_count, 2)

    def test_mensagem_com_turno_na_fila_espera_a_resposta(self):
        PJ.N.ESPERAS[CHAT] = dict(acao="pensar", extra=D, unidade=UNIDADE, ate=PJ.time.time() + 60)
        with patch.object(FP, "_livre", return_value=False), patch.object(FP.threading, "Thread"), \
                patch.object(PJ.threading, "Timer", return_value=Mock()) as timer:
            PJ.receber("primeira")
            _, chamar, args = timer.call_args.args
            chamar(*args)
            self.assertEqual(len(FP.pendentes), 1)
            self.assertTrue(PJ.RODANDO[CHAT])
            PJ.receber("segunda")
            _, chamar, args = timer.call_args.args
            chamar(*args)
            self.assertEqual(PJ.BUFFER[CHAT], ["segunda"])
            self.rodar.assert_not_called()
        FP._trabalhar()
        self.assertEqual([t["texto"] for t in PJ.carregar(CHAT, D)["turnos"] if t["quem"] == "pessoa"],
                         ["primeira", "segunda"])
        self.assertNotIn(CHAT, PJ.RODANDO)

    def test_cancelar_turno_na_fila_libera_conversa(self):
        N.ESPERAS[CHAT] = dict(acao="pensar", extra=D, unidade=UNIDADE, ate=PJ.time.time() + 60)
        PJ.BUFFER[CHAT] = ["primeira"]
        with patch.object(FP, "_livre", return_value=False), patch.object(FP.threading, "Thread"):
            PJ._disparar(CHAT)
            self.assertTrue(PJ.RODANDO[CHAT])
            FP.cancelar(FP.pendentes[0].id, CHAT)
        self.assertNotIn(CHAT, PJ.RODANDO)
        self.rodar.assert_not_called()
