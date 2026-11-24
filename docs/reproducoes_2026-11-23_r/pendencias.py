"""Exercita cartões e persistência da revisão com uma análise fictícia."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import redacao as rd

PROCESSO = "00180000000001"
MODELOS = [{"id": "at_correcoes"}, {"id": "at_aprovacao"}]


def publicar(pasta, pendencia, segundo):
    arq = pasta / "analise.json"
    arq.write_text(json.dumps({"pendencias": [pendencia], "profundidade": "minuciosa"}))
    os.utime(arq, (1790000040 + segundo,) * 2)


def executar(pasta, caso):
    with (
        patch.object(rd.AN, "pasta_do_processo", return_value=pasta),
        patch.object(rd.N, "enviar") as enviar,
        patch.object(rd.N, "editar"),
        patch.object(rd, "oferecer_peca") as oferecer,
        patch.object(rd.PN, "ler_modelos", return_value=MODELOS),
        patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
    ):
        publicar(pasta, "Anexar planta A", 1)
        rd.produzir_analise(PROCESSO)
        teclado = enviar.call_args.kwargs["botoes"]["inline_keyboard"]
        manter, _, descartar = [botao["callback_data"][3:] for botao in teclado[0]]
        if caso == "cartao":
            publicar(pasta, "Corrigir cálculo B", 35)
            rd.produzir_analise(PROCESSO)
            assert rd.ler_revisao(PROCESSO)["itens"][0]["status"] == "pendente"
            rd.tratar_botao_pend(descartar, 42)
            item = rd.ler_revisao(PROCESSO)["itens"][0]
            indice = oferecer.call_args.args[2]
            assert (item["texto"], item["status"], MODELOS[indice]["id"]) == (
                "Corrigir cálculo B", "descartada", "at_aprovacao"
            )
            print("Cartão A → B descartada e aprovação sugerida. Esperado: B pendente.")
        else:
            rd.tratar_botao_pend(descartar, 42)
            rd.tratar_botao_pend(f"rs:{PROCESSO}", 43)
            rd.tratar_botao_pend(manter, 44)
            item = rd.ler_revisao(PROCESSO)["itens"][0]
            texto = json.loads((pasta / "correcao.json").read_text())[0]["texto"]
            assert item["status"] == "mantida" and "NÃO PROCEDE: Anexar planta A" in texto
            print("Revisão mantém A e correcao.json manda não exigir A. Esperado: retirar a exclusão revogada.")


for caso in ("cartao", "correcao"):
    with TemporaryDirectory() as tmp:
        executar(Path(tmp), caso)
