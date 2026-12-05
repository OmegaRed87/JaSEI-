import json
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from jasei import pensar_modelos as PM
from jasei import roteador as RO


D = "26180000000010"
NUMERO = "26.18.000000001-0"


class PensarModelos(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(PM.sei_unidades, "raiz", return_value=self.raiz))
        self.enterContext(patch.object(PM.N, "chat_atual", return_value=125))
        self.enterContext(patch.object(PM.N, "com_assunto", side_effect=lambda texto: texto))
        self.enterContext(patch.object(PM.N, "registrar"))
        self.enterContext(patch.object(PM.N, "enviar"))
        self.editar = self.enterContext(patch.object(PM.N, "editar"))
        self.enterContext(patch.object(PM.N, "tarefa", Mock(trava=threading.Lock())))
        self.enterContext(patch.object(PM.N, "tarefa_interrompida", return_value=False))
        self.enterContext(patch.object(PM.US, "nome_de", return_value="Servidor"))
        self.enterContext(patch.object(PM.PJ, "_tem_acesso", return_value=True))
        self.enterContext(patch.object(PM.AN, "pasta_do_processo", return_value=self.raiz))
        self.enterContext(patch.object(PM.PG, "restritos_ocultos", return_value=set()))
        self.restritos = self.enterContext(patch.object(PM.sei_visibilidade, "inspecionar_coletas",
                                                       return_value=(set(), set())))
        self.em = datetime.now().isoformat()
        self.hist = {
            "turnos": [{"quem": "pessoa", "texto": "Fala", "em": self.em},
                       {"quem": "claude", "texto": "Resposta", "em": self.em}],
            "pontos": [{"ponto": "Ponto", "em": self.em, "estado": "aberto"}],
        }
        self.enterContext(patch.object(PM.PJ, "carregar", return_value=self.hist))
        self.na_trava = False
        self.enterContext(patch.object(PM.N, "vez_do_claude", self.trava))
        self.subprocesso = self.enterContext(patch.object(PM.subprocess, "Popen"))

    @contextmanager
    def trava(self, parar):
        self.na_trava = True
        try:
            yield True
        finally:
            self.na_trava = False

    def fila(self):
        return json.loads((self.raiz / PM.ARQ_A_CONFERIR).read_text())

    def ouvir_sem_modelos(self):
        with patch.object(PM, "perguntar_modelo", side_effect=lambda nome, cmd, **_: {
            "nome": nome, "procede": None, "motivo": "",
        }):
            PM.ouvir(D, 42)

    def test_limpeza_tira_cpf_tel_email_matricula_e_mantem_cnpj_e_sei(self):
        texto = ("CPF ***.537.271-** CPF 12345678901 RG 1.234.567-X tel (62) 99999-1234 "
                 "fixo 3333-3333 e (62) 33333333 celular 999991234 a@b.com matrícula nº 1526723 "
                 "CNPJ 63.777.307/0001-13 processo 25.18.000003075-0 doc 12268299")
        limpo = PM.limpar_dados_pessoais(texto)
        for fora in ("537.271", "12345678901", "1.234.567-X", "99999-1234", "3333-3333", "33333333",
                     "999991234", "a@b.com", "1526723"):
            self.assertNotIn(fora, limpo)
        for fica in ("63.777.307/0001-13", "25.18.000003075-0", "12268299"):
            self.assertIn(fica, limpo)

    def test_pacote_com_oculto_e_recusado(self):
        self.assertIsNone(PM.montar_pacote(NUMERO, "ponto", {"competencia": "ver 26.18.000000002-0"},
                                         self.hist, ocultos={"26180000000020"}))

    def test_pacote_preserva_contexto_sem_a_resposta_do_claude(self):
        self.hist["turnos"][0]["texto"] = "Fala da pessoa com teste@example.test"
        self.hist["turnos"][1]["texto"] = "Conclusão exclusiva do Claude."
        pacote = PM.montar_pacote(NUMERO, "Ponto em disputa", {"competencia": "Cabe à unidade"}, self.hist,
                                 ocultos=set())
        for trecho in (NUMERO, "Ponto em disputa", "Cabe à unidade", "Fala da pessoa com [removido]"):
            self.assertIn(trecho, pacote)
        for trecho in ("Resposta do Claude", "Conclusão exclusiva do Claude", "teste@example.test"):
            self.assertNotIn(trecho, pacote)

    def test_restrito_visivel_para_o_chat_nao_sai_para_modelos(self):
        self.restritos.return_value = ({D}, {D})
        with patch.object(PM, "perguntar_modelo") as perguntar:
            PM.ouvir(D, 42)
        perguntar.assert_not_called()
        self.assertFalse((self.raiz / PM.ARQ_A_CONFERIR).exists())

    def test_processo_de_pessoal_nao_consulta_modelos(self):
        (self.raiz / "dados.json").write_text('{"classificacao":"Gestão de pessoal"}')
        with patch.object(PM, "perguntar_modelo") as perguntar:
            PM.ouvir(D, 42)
        perguntar.assert_not_called()

    def test_todos_fora_do_ar_vai_para_noite(self):
        self.ouvir_sem_modelos()
        ponto, = self.fila()[D]["pontos"]
        self.assertEqual(ponto["placar"], "3 fora do ar")
        self.assertEqual(ponto["fala"], "Fala")
        self.assertEqual(self.editar.call_count, 4)
        for nome, _ in PM.MODELOS:
            self.assertIn(f"{nome}: fora do ar", self.editar.call_args.args[1])
        self.assertIn(PM.AVISO, self.editar.call_args.args[1])
        self.assertFalse((self.raiz / "correcao.json").exists())
        self.assertFalse((self.raiz / "aprendizados.md").exists())

    def test_quarto_ponto_do_dia_e_recusado(self):
        for i in range(3):
            self.hist["pontos"][0]["ponto"] = f"Ponto {i}"
            self.ouvir_sem_modelos()
        self.assertFalse(PM.pode_levantar(125, D, datetime.now())[0])
        self.hist["pontos"][0]["ponto"] = "Quarto ponto"
        self.ouvir_sem_modelos()
        self.assertEqual(len(self.fila()[D]["pontos"]), 3)

    def test_dois_servidores_mesmo_processo_juntam(self):
        self.ouvir_sem_modelos()
        with patch.object(PM.N, "chat_atual", return_value=126):
            self.ouvir_sem_modelos()
        fila = self.fila()
        self.assertEqual(list(fila), [D])
        self.assertEqual([ponto["chat"] for ponto in fila[D]["pontos"]], [125, 126])

    def test_modelos_rodam_dentro_da_trava(self):
        def perguntar(nome, cmd, **_):
            self.assertTrue(self.na_trava)
            return {"nome": nome, "procede": "sim", "motivo": "Motivo"}

        with patch.object(PM, "perguntar_modelo", side_effect=perguntar) as falso:
            PM.ouvir(D, 42)
        self.assertEqual([c.args[0] for c in falso.call_args_list], ["Codex", "agy", "Neon"])
        self.assertEqual(self.fila()[D]["pontos"][0]["placar"], "3 procede")

    def test_comandos_e_json_cercado_de_texto(self):
        pacote = PM.montar_pacote(NUMERO, "Ponto", {}, self.hist, ocultos=set())
        saida = 'Antes\n```json\n{"procede":"não","motivo":"Art. 17"}\n```\nDepois'

        def abrir(cmd, **kwargs):
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertTrue(kwargs["start_new_session"])
            self.assertEqual(list(Path(kwargs["cwd"]).iterdir()), [])
            if cmd[0] == "codex":
                self.assertEqual(cmd[1:7], ["exec", "-s", "read-only", "--skip-git-repo-check", "-C", str(kwargs["cwd"])])
                self.assertEqual(cmd[7], pacote)
            elif cmd[0] == "env":
                self.assertEqual(cmd[1:], ["DBUS_SESSION_BUS_ADDRESS=disabled:", "agy", "--mode", "plan",
                                           "--print-timeout", "170s", f"-p={pacote}"])
            else:
                self.assertEqual(cmd, ["agy2", "--model", "Gemini 4 Neon (High)", "--mode", "plan",
                                       "--print-timeout", "540s", f"-p={pacote}"])
            proc = Mock(returncode=0)
            proc.communicate.return_value = (saida, None)
            return proc

        self.subprocesso.side_effect = abrir
        for nome, montar in PM.MODELOS:
            with self.subTest(nome=nome), tempfile.TemporaryDirectory() as tmp:
                pasta = Path(tmp) / "execucao"
                pasta.mkdir()
                self.assertEqual(PM.perguntar_modelo(nome, montar(pacote, pasta), pasta=pasta),
                                 {"nome": nome, "procede": "não", "motivo": "Art. 17"})

    def test_neon_recusa_e_resposta_invalida(self):
        for texto in ("Não posso ajudar", "Sorry, something went wrong", '{"procede":"talvez","motivo":"x"}'):
            with self.subTest(texto=texto):
                with tempfile.TemporaryDirectory() as tmp:
                    pasta = Path(tmp) / "execucao"
                    pasta.mkdir()
                    cmd = dict(PM.MODELOS)["Neon"]("pacote", pasta)
                    self.assertNotIn("neon", cmd)      # o robô não chama o neon web
                    self.subprocesso.return_value.returncode = 0
                    self.subprocesso.return_value.communicate.return_value = (texto, None)
                    self.assertIsNone(PM.perguntar_modelo("Neon", cmd)["procede"])

    def test_timeout_mata_o_grupo(self):
        proc = self.subprocesso.return_value
        proc.pid = 321
        proc.communicate.side_effect = [subprocess.TimeoutExpired("agy", 180), ("", None)]
        with patch.object(PM.os, "killpg") as matar:
            self.assertIsNone(PM.perguntar_modelo("agy", ["agy"])["procede"])
        matar.assert_called_once_with(321, PM.signal.SIGKILL)

    def test_roteador_despacha_pjo(self):
        with patch.object(PM.N, "api"), patch.object(RO.RT, "avisar_rotina_em_curso"), \
                patch.object(PM.US, "nivel_de", return_value="servidor"), \
                patch.object(PM.US, "unidades_do_chat", return_value=[PM.sei_unidades.ativa()]), \
                patch.object(PM.US, "pode_ver_processo", return_value=True), \
                patch.object(PM.N, "em_thread") as despachar, patch.object(RO.FP, "entrada"), \
                patch.dict(vars(PM.N.ATUAL), chat=125):
            RO.tratar_botao({"id": "1", "data": f"pjo:{D}",
                            "message": {"chat": {"id": 125}, "message_id": 42}})
        despachar.assert_called_once_with(PM.ouvir, D, 42)


class LimpezaRevisaoAgy(unittest.TestCase):
    """Formatos apontados pelo agy em 01/12 que escapavam da limpeza."""

    def test_formatos_que_escapavam(self):
        for texto in ("CPF 123456789-00", "CPF XXX.456.789-00", "PIS 123.45678.90-1", "RG n.º 1234567-8/SSP",
                      "RG: MG-12.345.678", "matrícula SIAPE 1234567", "cel (11) 9 9123-4567"):
            limpo = PM.limpar_dados_pessoais(texto)
            self.assertIn("[removido]", limpo, texto)
            self.assertFalse(any(c.isdigit() for c in limpo.replace("11", "")), (texto, limpo))

    def test_continua_mantendo_cnpj_processo_documento_data_valor_cep(self):
        texto = ("CNPJ 63.777.307/0001-13 processo 25.18.000003075-0 doc 12268299 em 01/12/2026 "
                 "R$ 1.234,56 CEP 74000-000")
        self.assertEqual(PM.limpar_dados_pessoais(texto), texto)

    def test_parecer_aceita_sim_maiusculo_e_nao_sem_acento(self):
        self.assertEqual(PM._ler_parecer("Codex", '{"procede": "Sim", "motivo": "ok"}')["procede"], "sim")
        self.assertEqual(PM._ler_parecer("agy", '```json\n{"procede": "nao", "motivo": "x"}\n```')["procede"], "não")
