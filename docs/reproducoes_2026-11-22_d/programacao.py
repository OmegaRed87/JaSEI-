"""Execute com PYTHONPATH=./repo e HOME temporário configurado."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import cota_claude as Q, rotinas as R


def horario_invalido(raiz):
    arquivo = raiz / "cota.json"
    anterior = {"reset_semanal": "seg 04:00", "semanal": "ativo"}
    arquivo.write_text(json.dumps(anterior), encoding="utf-8")
    with patch.object(Q, "ARQ_COTA", arquivo), patch.object(Q.N, "enviar") as enviar:
        Q.cmd_cota("/cota semana qua 99:99")
        assert "Não entendi o horário" in enviar.call_args.args[0]
        assert Q.ler_cota()["reset_semanal"] == "qua 99:99"
        assert Q.proximo_reset_semanal() is None
        print("B1 | qua 99:99 rejeitado na resposta, gravado no estado | esperado: manter seg 04:00")
        try:
            Q.cmd_cota("/cota 99:99 70%")
        except ValueError:
            print("B1 | 99:99 70% levanta ValueError | esperado: erro de formato ao usuário")
        else:
            raise AssertionError("esperava ValueError nesta revisão")


def troca_parcial(raiz):
    conta_a = {"email": "a@example.invalid", "org": "A", "plano": "Pro"}
    conta_b = {"email": "b@example.invalid", "org": "B", "plano": "Pro"}
    cota_a, cota_b = {"uso": [["2026-11-22T12:00:00", 0.1, "analise"]]}, {"semanal": "pausa"}
    ativa, cota, pasta = raiz / "conta.json", raiz / "cota-troca.json", raiz / "cotas"
    pasta.mkdir()
    ativa.write_text(json.dumps(conta_a), encoding="utf-8")
    cota.write_text(json.dumps(cota_a), encoding="utf-8")
    gravar = Q.N._gravar_json_atomico

    falhas = [True]

    def disco(caminho, dados):
        if caminho == ativa and falhas:
            falhas.pop()
            raise OSError("falha simulada")
        return gravar(caminho, dados)

    with patch.multiple(Q, ARQ_CONTA=ativa, ARQ_COTA=cota, PASTA_COTAS=pasta,
                        ARQ_CLAUDE=raiz / "config-sintetica.json"), \
         patch.object(Q, "conta_logada", return_value=conta_b), \
         patch.object(Q.N, "_gravar_json_atomico", side_effect=disco), \
         patch.object(Q.N, "enviar"), patch.object(Q.N, "evento") as evento, \
         patch.object(Q.threading, "Thread"):
        gravar(Q.arq_cota_de(conta_b), cota_b)
        try:
            Q.conferir_conta()
        except OSError:
            pass
        else:
            raise AssertionError("esperava falha de escrita")
        assert Q.ler_conta() == conta_a and Q.ler_cota() == cota_b
        assert json.loads(Q.arq_cota_de(conta_a).read_text()) == cota_a
        assert Q.conferir_conta()
        assert json.loads(Q.arq_cota_de(conta_a).read_text()) == cota_b
        print("B2 | retentativa sobrescreve a cota arquivada de A pela cota de B | esperado: preservar A")
        registro = next(c for c in evento.call_args_list if c.args == ("conta_claude",))
        exportado = R._evento_para_dossie({"tipo": registro.args[0], **registro.kwargs})
        assert (exportado["antes"], exportado["agora"]) == (conta_a["email"], conta_b["email"])
        print("B3 | identificadores das duas contas preservados no evento exportável | esperado: omiti-los")


with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    horario_invalido(raiz)
    troca_parcial(raiz)
