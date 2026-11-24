"""Confere as instruções montadas pelo robô com avisos sintéticos já registrados."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from jasei import analise

NUMERO = "26.18.000000001-1"
with TemporaryDirectory() as tmp:
    pasta = Path(tmp)
    avisos = pasta / "avisos.json"
    avisos.write_text(json.dumps({NUMERO: ["Documento sintético"], f"{NUMERO} saida": ["Documento sintético"]}))
    resumo = SimpleNamespace(trechos_suspeitos=lambda _: [("Documento sintético", "Trecho de teste")])
    with (
        patch.object(analise, "ARQ_INJECAO", return_value=avisos),
        patch.object(analise.N, "modulo_resumo", return_value=resumo),
        patch.object(analise.N, "enviar", side_effect=AssertionError("envio externo")),
        patch.object(analise, "aviso_roteiro", return_value=""),
        patch.object(analise, "e_empreendimento", return_value=False),
        patch.object(analise.subprocess, "run", return_value=SimpleNamespace(stdout="")),
    ):
        for comando in ("conferir-calculos.md", "conferir-medicao.md", "revisar-processo.md"):
            argumento = f"{NUMERO} saida" if comando == "revisar-processo.md" else NUMERO
            texto = analise.instrucao_de(comando, argumento, pasta)
            assert "registre o fato em \"alertas\"" in texto
            if comando == "conferir-calculos.md":
                assert 'no campo "alertas" da raiz' in texto
                print("Avulsa: raiz de calculos_entrada.json indicada.")
            else:
                esquema = texto.split("```json", 1)[1].split("```", 1)[0]
                assert '"alertas"' not in esquema
                assert "só leia os arquivos e grave o arquivo pedido" in texto
                print(f"{comando}: ordem de registrar alertas e esquema sem destino para o campo.")
