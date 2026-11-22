"""Somente funções locais, com estado e destinos simulados."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_bot
import sei_unidades as U
from jasei import analise as A, cota_claude as Q, nucleo as N, rotinas as R

agora = datetime(2026, 11, 23, 15)
fim = agora + timedelta(minutes=1)
cota = {"inicio": (fim - timedelta(hours=5)).isoformat(), "fim": fim.isoformat(),
        "leituras_janela": [{"em": agora.isoformat(), "pct": .70}]}
with patch.object(Q, "ler_cota", return_value=cota), patch.object(Q, "janela_atual", return_value=(agora, fim)), patch.object(Q, "periodo_atual", return_value="diurna"), patch.object(N, "ANALISE_ATIVA", True), patch.object(N, "VIRADA_MAX", 2):
    pode, motivo = Q.virada_permite(agora)
    print("B1 virada:", repr(pode), repr(motivo), "| esperado False e motivo textual")
    assert pode and isinstance(motivo, datetime)

with TemporaryDirectory() as tmp, patch.object(N.US, "nome_de", return_value="Pessoa Sintética"), patch.object(N.US, "alertar_uso"), patch.object(N, "ARQ_ATIVIDADE", Path(tmp) / "atividade.jsonl"), patch("builtins.print") as log:
    N.registrar("pergunta", "MARCADOR_SINTETICO")
    linha = log.call_args.args[0]
exportada = R._journal_para_dossie(linha)
print("B2 journal:", exportada, "| esperado sem texto livre")
assert "MARCADOR_SINTETICO" in exportada

for sigla in ("GEREST", "DIRPPO", "GERCON", "GERAAM"):
    with U.usar(sigla):
        argumentos = A.argumentos_perfil_claude()
        assert Path(argumentos[-1]).parent.name == sigla
        regras = A.regras_da_pasta(sigla)
        assert any(l.endswith("/unidades/*/perfil.md)") for l in regras)
        print("Perfil e deny gerado:", sigla)
with TemporaryDirectory() as tmp, U.usar("GERCON"), patch.object(U, "PERFIS_DIR", Path(tmp)), patch.object(N, "evento") as evento:
    assert A.argumentos_perfil_claude() == []
    evento.assert_called_once()

with TemporaryDirectory() as tmp, patch.object(Q, "ARQ_COTA", Path(tmp) / "cota.json"), patch.object(N, "evento"), patch.object(Q, "proximo_reset_semanal", return_value=None):
    Q.gravar_cota({"semanal": "pausa"})
    with patch.object(N, "_gravar_json_atomico", side_effect=OSError("disco simulado")):
        mensagem = Q.retomar_semanal()
    estado = Q.ler_cota()["semanal"]
    print("B3 retomar com disco indisponível:", mensagem, "| estado persistido:", estado)
    assert "retomado" in mensagem and estado == "pausa"
