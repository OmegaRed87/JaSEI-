"""Gera localmente o texto da conferência avulsa com um aviso já detectado."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from jasei import analise as an

numero = '26.18.000000001-1'
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    vistos = pasta / 'avisos.json'
    vistos.write_text(json.dumps({numero: ['Documento sintético']}))
    resumo = SimpleNamespace(trechos_suspeitos=lambda _: [('Documento sintético', 'Trecho de teste')])
    with (
        patch.object(an, 'ARQ_INJECAO', return_value=vistos),
        patch.object(an.N, 'modulo_resumo', return_value=resumo),
        patch.object(an.N, 'enviar', side_effect=AssertionError('envio externo')),
        patch.object(an.subprocess, 'run', return_value=SimpleNamespace(stdout='')),
    ):
        texto = an.instrucao_de('conferir-calculos.md', numero, pasta)

campos = texto.split('Formato (', 1)[1].split('Unidades:', 1)[0]
assert '"alertas"' not in campos
for trecho in (
    'Não mexa no `analise.json`',
    'só leia os arquivos e grave `calculos_entrada.json` e `pranchas_conferidas.md`',
    'registre o fato em "alertas"',
):
    assert trecho in texto, trecho
    print(trecho)
