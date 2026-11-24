"""Exercita callbacks reais com arquivos e mensagens fictícios."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import redacao as rd

DIGITOS = "00180000000001"
MODELOS = [
    {"id": "at_correcoes", "nome": "Correções", "arquivo": "correcoes.md"},
    {"id": "at_aprovacao", "nome": "Aprovação", "arquivo": "aprovacao.md"},
]

def botao(enviar, prefixo):
    return next(
        botao["callback_data"]
        for chamada in reversed(enviar.call_args_list)
        for linha in chamada.kwargs.get("botoes", {}).get("inline_keyboard", [])
        for botao in linha if botao["callback_data"].startswith(prefixo)
    )

with (
    TemporaryDirectory() as tmp,
    patch.object(rd.AN, "pasta_do_processo", return_value=Path(tmp)),
    patch.object(rd, "pasta_minutas", return_value=Path(tmp) / "minutas"),
    patch.object(rd.PN, "ler_modelos", return_value=MODELOS),
    patch.object(rd.US, "nome_de", return_value="Servidor fictício"),
    patch.object(rd.N, "enviar") as enviar,
    patch.object(rd.N, "editar"),
    patch.object(rd.CM, "_filtrar", side_effect=lambda linhas: {"inline_keyboard": linhas}),
    patch.object(rd, "pedir_numero_peca") as pedir,
):
    pasta = Path(tmp)
    (pasta / "analise.json").write_text(json.dumps({"pendencias": ["Anexar planta A"]}))
    rd.produzir_analise(DIGITOS)
    rd.tratar_botao_pend(botao(enviar, "pa:d:")[3:], 1)
    aprovar_antigo = botao(enviar, f"pt:{DIGITOS}:1")
    rd.produzir_analise(DIGITOS)
    rd.tratar_botao_pend(botao(enviar, "pa:rs:")[3:], 2)
    rd.tratar_botao_pend(botao(enviar, "pa:k:")[3:], 3)
    assert botao(enviar, f"pt:{DIGITOS}:0")
    rd.PN.tratar_botao_novo("pt", aprovar_antigo[3:], 4)
    m = pedir.call_args.args[0]
    item, = json.loads(Path(m["revisao_pendencias"]).read_text())["itens"]
    assert (m["modelo_id"], item["status"]) == ("at_aprovacao", "mantida")
    print("Botão antigo de aprovação aceito com a pendência vigente mantida.")
    modelo = f"pt:{DIGITOS}:1:20261124_123456:{'a' * 28}"
    assert len(modelo.encode()) == 64
    assert len(modelo.replace(":1:", ":10:", 1).encode()) == 65
    print("pt com revisão, processo de 14 dígitos, índice de 1 dígito e nid de 15: 64 bytes.")
