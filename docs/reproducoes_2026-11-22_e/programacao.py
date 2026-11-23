"""Reproduções locais da cota e da exportação de eventos, com todas as integrações simuladas."""
import contextlib
import io
import json
from datetime import datetime
from zipfile import ZipFile
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from jasei import analise as AN, cota_claude as Q, nucleo as N, pergunte as P, rotinas as RT


class Programacao(unittest.TestCase):
    def test_b1_minuciosa_continua(self):
        cota = {"semanal": "pausa"}
        with TemporaryDirectory() as pasta, contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(Q, "ler_cota", return_value=cota))
            stack.enter_context(patch.dict(N.KILL, ativo=False))
            stack.enter_context(patch.object(N, "evento"))
            stack.enter_context(patch.object(AN, "instrucao_de", return_value="instrução sintética"))
            stack.enter_context(patch.object(AN, "comando_claude", return_value=["simulado"]))
            stack.enter_context(patch.object(AN, "ambiente_claude", return_value={}))
            stack.enter_context(patch.object(AN, "pasta_do_processo", return_value=None))
            stack.enter_context(patch.object(Q, "registrar_uso_claude"))
            stack.enter_context(patch.object(RT, "falha_de_conexao", return_value=False))
            proc = Mock(returncode=0)
            proc.communicate.return_value = ("", "")
            iniciar = stack.enter_context(patch.object(RT.subprocess, "Popen", return_value=proc))
            self.assertFalse(Q.cota_permite()[0])
            with contextlib.redirect_stdout(io.StringIO()):
                resultado = RT._minuciosa_de_fundo(Mock(), "PROCESSO_SINTETICO", "continua", Path(pasta))
            print(f"B1 pausa semanal: retorno={resultado}; início de subprocesso={iniciar.call_count}; esperado=reservada/0")
            self.assertEqual(iniciar.call_count, 1)

    def test_b2_pergunta_enfileirada(self):
        estado = {}
        responder = P._responder_ja_sei
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(Q, "ler_cota", side_effect=lambda: estado.copy()))
            stack.enter_context(patch.dict(N.KILL, ativo=False))
            stack.enter_context(patch.object(N, "evento"))
            stack.enter_context(patch.object(N, "enviar"))
            stack.enter_context(patch.object(N, "registrar"))
            stack.enter_context(patch.object(RT, "pergunta_indisponivel", return_value=False))
            stack.enter_context(patch.object(AN, "achar_claude", return_value="simulado"))
            preparar = stack.enter_context(patch.object(AN, "pasta_consulta", side_effect=RuntimeError("fim da sonda")))
            def primeira_ou_seguinte(pergunta):
                if pergunta == "primeira pergunta":
                    P.responder_ja_sei("segunda pergunta")
                    self.assertEqual(len(P.PERGUNTA["fila"]), 1)
                    estado["semanal"] = "pausa"
                    self.assertFalse(Q.cota_permite()[0])
                else:
                    responder(pergunta)

            with patch.dict(P.PERGUNTA, ativa=False, fila=[]), patch.object(
                P, "_responder_ja_sei", side_effect=primeira_ou_seguinte
            ):
                P.responder_ja_sei("primeira pergunta")
                self.assertFalse(P.PERGUNTA["fila"])
            print(f"B2 pergunta enfileirada antes da pausa: preparação iniciada={preparar.called}; esperado=False")
            self.assertTrue(preparar.called)

    def test_b3_saida_modelo_no_dossie(self):
        marca = "DADO_DOCUMENTAL_SINTETICO"
        evento = {"t": datetime.now().isoformat(), "tipo": "minuciosa_continua",
                  "ok": False, "erro": f"Erro com trecho de documento: {marca}"}
        journal = f"[profunda continua] PROCESSO_SINTETICO: Erro com trecho de documento: {marca}"
        with TemporaryDirectory() as pasta, contextlib.ExitStack() as stack:
            raiz = Path(pasta)
            (raiz / "eventos.jsonl").write_text(json.dumps(evento), encoding="utf-8")
            stack.enter_context(patch.object(N, "BASE", raiz))
            stack.enter_context(patch.object(N, "PASTA_LOGS", raiz))
            stack.enter_context(patch.object(N, "ARQ_ATIVIDADE", raiz / "atividade.jsonl"))
            stack.enter_context(patch.object(RT.subprocess, "run", return_value=Mock(stdout=journal)))
            stack.enter_context(patch.object(Q, "ler_cota", return_value={}))
            stack.enter_context(patch.object(Q, "linha_leitura_plano", return_value=""))
            stack.enter_context(patch.object(Q, "linhas_cota", return_value=[]))
            with ZipFile(RT.gerar_log_estudo()) as dossie:
                for nome in ("eventos_7dias.jsonl", "journal_72h.txt", "resumo.md"):
                    presente = marca.encode() in dossie.read(nome)
                    print(f"B3 {nome}: marcador presente={presente}; esperado=False")
                    self.assertTrue(presente)


if __name__ == "__main__":
    unittest.main()
