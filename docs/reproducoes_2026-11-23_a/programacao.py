"""Sondas sintéticas. Todos os subprocessos sondados são simulados."""
import io
import json
import os
import time
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import sei_resumo
from jasei import analise as AN, cota_claude as Q, nucleo as N, rotinas as RT


with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    arq = pasta / "analise.json"
    parcial = {"profundidade": "minuciosa", "confianca": "baixa: abri 15 de 93 documentos",
               "pranchas": [{"folha": "1/1", "resultado": "não verificada"}]}
    proc = Mock(returncode=0)

    def terminar(**_):
        arq.write_text(json.dumps(parcial), encoding="utf-8")
        futuro = time.time() + 1
        os.utime(arq, (futuro, futuro))
        return json.dumps({"result": "15 de 93; prancha não verificada", "total_cost_usd": 0.5}), ""

    proc.communicate.side_effect = terminar
    with (
        patch.object(AN, "pasta_do_processo", return_value=pasta),
        patch.object(AN, "instrucao_de", return_value="Faça a análise MINUCIOSA"),
        patch.object(AN, "achar_claude", return_value="simulado"),
        patch.object(AN, "comando_claude", return_value=["simulado"]),
        patch.object(AN, "ambiente_claude", return_value={}),
        patch.object(N, "cwd_claude", return_value=pasta),
        patch.object(N, "evento"),
        patch.dict(N.KILL, ativo=False),
        patch.dict(RT.FUNDO),
        patch.dict(RT.MINUC),
        patch.object(Q, "cota_permite", return_value=(True, "")),
        patch.object(Q, "registrar_uso_claude"),
        patch.object(N, "tarefa", Mock(proc=None)),
        patch.object(AN, "tokens_ultimos", return_value={}),
        patch.object(AN, "carimbar_modelo") as carimbo,
        patch.object(AN, "aplicar_calculos"),
        patch.object(RT.subprocess, "Popen", return_value=proc),
    ):
        fundo = RT._minuciosa_de_fundo(sei_resumo, "SINTETICO", "fundo", pasta)
        arq.unlink()

        def executar(*args, **kwargs):
            saida, _ = terminar()
            return 0, json.loads(saida)["result"]

        with patch.object(AN, "rodar_claude", side_effect=executar):
            noite = AN.analisar_processo_agora("SINTETICO", comando="analisar-minucioso.md")
        print("Cobertura parcial:", fundo, noite, "carimbos:", carimbo.call_count)
        assert (fundo, noite, carimbo.call_count) == ("ok", (True, ""), 2)

marca = "CONTEUDO_DOCUMENTAL_SINTETICO"
proc = Mock(returncode=0)
proc.communicate.return_value = (json.dumps({"result": marca}), "")
captura = io.StringIO()
with (
    patch.object(AN, "comando_claude", return_value=["simulado"]),
    patch.object(AN, "ambiente_claude", return_value={}),
    patch.object(N, "cwd_claude", return_value=Path.cwd()),
    patch.object(N, "tarefa", Mock(proc=None)),
    patch.object(AN.subprocess, "Popen", return_value=proc),
    redirect_stdout(captura),
):
    AN._rodar_claude("Faça a análise MINUCIOSA")
journal = "nov 23 04:04:00 dispositivo python[42]: " + captura.getvalue()
saneado = RT._journal_para_dossie(journal)
print("Saída livre da minuciosa da rotina presente no journal saneado:", marca in saneado)
assert marca in saneado

legado = "nov 22 10:00:00 host python[42]: "
controle = RT._journal_para_dossie(legado + f"[profunda fundo] SINTETICO: {marca}\n" + legado + marca)
assert marca not in controle
print("Controle do cabeçalho histórico de fundo: saída omitida")
