"""PYTHONPATH=./repo HOME=/caminho/temporario python reproducoes/b1_modelo_revisao_alterada.py"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repo" / "tests"))
from test_revisao_codex_2026_11_23_s import NID, PROCESSO, Revisao24, rd

caso = Revisao24()
try:
    caso.setUp()
    caso.preparar_revisao([
        {"id": "at_aprovacao", "nome": "Aprovação", "arquivo": "aprovacao.md"},
        {"id": "at_correcoes", "nome": "Correções", "arquivo": "correcoes.md"},
    ])
    manter = caso.botao("pa:k:")
    justificar = caso.botao("pa:j:")
    rd.tratar_botao_pend(justificar[3:], 1)
    extra = justificar.removeprefix("pa:j:")
    rd.PN.responder_novo("novo_justif", extra, "Justificativa técnica fictícia")
    escolha_antiga = caso.botao(f"pt:{PROCESSO}:0")
    assert rd.ler_revisao(PROCESSO)["itens"][0]["status"] == "justificada"
    # A resposta digitada deixa o cartão da pendência visível.
    rd.tratar_botao_pend(manter[3:], 1)
    assert rd.ler_revisao(PROCESSO)["itens"][0]["status"] == "mantida"
    with (
        patch.object(rd, "nova_minuta", return_value={}),
        patch.object(rd, "gravar_minuta") as gravar,
        patch.object(rd, "pedir_numero_peca"),
        patch.object(rd.PN, "caminho_novo", return_value=caso.pasta / NID),
    ):
        rd.PN.tratar_botao_novo("pt", escolha_antiga[3:], 2)
    minuta = gravar.call_args.args[0] if gravar.called else {}
    print("Obtido:", minuta.get("modelo_id"), "com pendência mantida")
    print("Esperado: botão de aprovação vencido, nenhuma minuta criada")
    print("Callback:", len(escolha_antiga.encode("utf-8")), "bytes")
    assert minuta.get("modelo_id") == "at_aprovacao"
finally:
    caso.doCleanups()
