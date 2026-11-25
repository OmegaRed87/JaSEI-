"""Registra 80% ou 100% via /cota e simula a admissão do Diário, sem subprocessos."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from jasei import cota_claude as Q, dom as D

agora = datetime(2026, 11, 24, 14)
def reproduzir():
    for limite, pct in (("janela", 80), ("janela", 100), ("semana", 100)):
        estado = {"semanal": "ativo", "reset_semanal": "qui 16:00"} if limite == "semana" else {}
        with TemporaryDirectory() as tmp, \
                patch.object(Q, "ler_cota", side_effect=lambda: estado.copy()), \
                patch.object(Q, "gravar_cota", side_effect=lambda c: estado.update(c) or True), \
                patch.object(D, "PASTA_DOM_CLAUDE", Path(tmp)), \
                patch.object(D.AN, "resultado_claude", return_value=(
                    "usage limit reached; resets 4pm" if pct == 100 else "Resultado fictício", 0
                )), patch.object(D.subprocess, "Popen") as abrir:
            abrir.return_value = Mock(returncode=int(pct == 100),
                                      communicate=Mock(return_value=("{}", None)))
            if limite == "janela":
                Q.cmd_cota(f"/cota 16:00 {pct}%")
                assert estado["leituras_janela"][-1]["pct"] == pct / 100
                assert not Q.cota_permite()[0]
            else:
                Q.cmd_cota(f"/cota semana {pct}%")
                assert Q.fracao_semana(agora, estado) == 1
            assert "bloqueado_ate" not in estado
            resultado, mensagem = D.dom_claude("Instrução", "Texto fictício")
            assert resultado == (pct == 80)
            assert abrir.called
            if pct == 100:
                assert mensagem == "o limite de uso do Claude acabou"
            print(f"{limite} {pct}% → chamou: {abrir.called}; esperado: {pct < 100}; retorno: {mensagem}")


with patch.object(Q, "datetime", wraps=datetime) as relogio, \
        patch.object(Q.N, "PROTEGER_COTA", True), patch.object(Q.N, "enviar"), \
        patch.object(Q.N, "evento"), patch.object(Q, "uso_desde", return_value=0), \
        patch.object(Q, "custo_previsto", return_value=0), \
        patch.object(Q, "linhas_cota", return_value=[]), \
        patch.object(Q, "linhas_tokens", return_value=[]), \
        patch.object(Q, "linha_leitura_plano", return_value=""), \
        patch.object(D.AN, "achar_claude", return_value="programa_simulado"), \
        patch.object(D.AN, "ambiente_claude", return_value={}), \
        patch.object(D.AN, "tokens_ultimos", return_value={}), \
        patch.object(Q, "registrar_uso_claude"), \
        patch.dict(D.DOM, parar=False), patch.dict(D.N.KILL, ativo=False):
    relogio.now.return_value = agora
    reproduzir()
