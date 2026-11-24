"""Duas remessas pendentes do mesmo processo recebem a mesma instrução."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from jasei import analise

NUMERO = "26.18.000000001-1"
REMESSAS = [
    {"data": "23/11/2026 15:00", "destino": "GERCON", "chave": "23/11/2026 15:00|GERCON"},
    {"data": "23/11/2026 14:00", "destino": "DIRPPO", "chave": "23/11/2026 14:00|DIRPPO"},
]

with TemporaryDirectory() as tmp:
    raiz = Path(tmp)
    pasta = raiz / "coleta"
    pasta.mkdir()
    (pasta / "dados.json").write_text(json.dumps({"remessas_mantido_aberto": REMESSAS}))
    (raiz / "estado").mkdir()
    estado = raiz / "estado" / "processo.json"
    estado.write_text(json.dumps({"numero": NUMERO, "pasta": str(pasta), "em_caixa": True}))
    revisao = pasta / "revisao.json"
    instrucoes = []

    def rodar(instrucao, *args, **kwargs):
        instrucoes.append(instrucao)
        # A remessa mais recente permanece a mesma na coleta entre as chamadas.
        revisao.write_text(json.dumps({
            "revisado_em": f"2026-11-23 16:0{len(instrucoes)}",
            "contexto": "saida", "checklist": "geral + saida",
            "itens": [{"eixo": "Resposta da unidade", "item": "Resposta juntada", "status": "conforme"}],
            "conclusao": "Envio à GERCON conferido.", "recomendacoes": [],
            "tramite": {"para": "GERCON", "enviado_em": "23/11/2026"},
        }))
        return 0, "execução simulada"

    resumo = SimpleNamespace(data_flex=lambda _: None, revisao_cartao=lambda _: {}, trechos_suspeitos=lambda _: [])
    with (
        patch.object(analise.sei_unidades, "raiz", return_value=raiz),
        patch.object(analise.N, "cwd_claude", return_value=raiz),
        patch.object(analise.N, "tarefa", SimpleNamespace(parar=False)),
        patch.object(analise.N, "KILL", {"ativo": False}),
        patch.object(analise.N, "modulo_resumo", return_value=resumo),
        patch.object(analise.N, "enviar"),
        patch.object(analise, "pasta_do_processo", return_value=pasta),
        patch.object(analise, "rodar_claude", side_effect=rodar),
    ):
        # Cada rodada seleciona primeiro uma chave pendente do mesmo processo.
        for remessa in REMESSAS:
            assert analise.fila_revisoes_saida()[0][3] == remessa["chave"]
            assert analise.revisar_saidas(painel=Mock()) == (1, [])
        assert not analise.fila_revisoes_saida()

    assert instrucoes[0] == instrucoes[1]
    assert json.loads(estado.read_text())["remessas_revisadas"] == [r["chave"] for r in REMESSAS]
    assert json.loads(revisao.read_text())["tramite"]["para"] == "GERCON"

print("Obtido: duas remessas marcadas, pedidos idênticos e só GERCON conferida.")
print("Esperado: identificar cada remessa no pedido e baixar a chave da remessa correspondente.")
