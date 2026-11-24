"""Duas correções aceitas em processos distintos, com gravação concorrente do histórico."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from jasei import analise as an

correcoes = {"00180000000001": "Verificar a travessia do trecho A",
             "00180000000002": "Conferir a seção do trecho B"}
with TemporaryDirectory() as diretorio:
    raiz = Path(diretorio)
    for processo in correcoes:
        (raiz / processo).mkdir()
    historico = raiz / "aprendizados.md"
    historico.write_text("# Aprendizados\n\n", encoding="utf-8")
    barreira = Barrier(2)
    gravar = an._gravar_aprendizados

    def sincronizar(texto):
        barreira.wait(timeout=5)
        gravar(texto)

    with (
        patch.object(an, "ARQ_APRENDIZADOS", historico),
        patch.object(an, "_gravar_aprendizados", side_effect=sincronizar),
        patch.object(an, "pasta_do_processo", side_effect=lambda processo: raiz / processo),
        patch.object(an.US, "nome_de", return_value="Servidor fictício"),
        patch.object(an.N, "registrar"),
        patch.object(an.N, "enviar") as enviar,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        trabalhos = [executor.submit(an.salvar_correcao, processo, texto)
                     for processo, texto in correcoes.items()]
        for trabalho in trabalhos:
            trabalho.result(timeout=10)
        assert enviar.call_count == 2
    for processo, texto in correcoes.items():
        registro, = json.loads((raiz / processo / "correcao.json").read_text())
        assert registro["texto"] == texto
    aprendizados = sum(texto in historico.read_text() for texto in correcoes.values())
    print(f"Obtido: 2 correções locais e 2 confirmações, mas {aprendizados} aprendizado global.")
    print("Esperado: as 2 correções também aparecem em aprendizados.md.")
    assert aprendizados == 1
