"""Dois atendimentos na mesma unidade, com ordem controlada entre validação e gravação."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from jasei import redacao as rd

DIGITOS = "00180000000001"
validado = Event()
prosseguir = Event()
marcar = rd.marcar_pendencia

def pausar_antes_de_marcar(*args, **kwargs):
    validado.set()
    assert prosseguir.wait(5)
    return marcar(*args, **kwargs)

with (
    TemporaryDirectory() as tmp,
    patch.object(rd.AN, "pasta_do_processo", return_value=Path(tmp)),
    patch.object(rd.N, "enviar"),
    patch.object(rd.N, "editar"),
    patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
    patch.object(rd.PN, "ler_modelos", return_value=[{"id": "at_aprovacao"}]),
    patch.object(rd, "oferecer_peca") as oferecer,
    patch.object(rd, "marcar_pendencia", side_effect=pausar_antes_de_marcar),
    ThreadPoolExecutor(max_workers=1) as executor,
):
    arq = Path(tmp) / "analise.json"
    arq.write_text(json.dumps({"pendencias": ["Anexar planta A"]}))
    rd.produzir_analise(DIGITOS)
    chave_a = rd.chave_revisao(rd.ler_revisao(DIGITOS))
    futuro = executor.submit(rd.tratar_botao_pend, f"d:{DIGITOS}:{chave_a}:0", 1)
    try:
        assert validado.wait(5)
        arq.write_text(json.dumps({"pendencias": ["Corrigir cálculo B"]}))
        rd.produzir_analise(DIGITOS)
        assert rd.ler_revisao(DIGITOS)["itens"][0]["status"] == "pendente"
    finally:
        prosseguir.set()
    futuro.result(timeout=5)
    item, = rd.ler_revisao(DIGITOS)["itens"]
    assert (item["texto"], item["status"]) == ("Corrigir cálculo B", "descartada")
    assert oferecer.call_args.args[2] == 0
    assert "NÃO PROCEDE: Corrigir cálculo B" in (Path(tmp) / "correcao.json").read_text()
    print("Descarte de A, pausado depois da validação, descartou B e recomendou aprovação.")
