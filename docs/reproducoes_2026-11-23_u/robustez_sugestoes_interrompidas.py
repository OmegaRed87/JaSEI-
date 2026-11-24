"""Uma saída parcial de orçamento é publicada mesmo com execução interrompida."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sei_montagem as M
from jasei.unidades import gercon as G

with TemporaryDirectory() as pasta:
    alvo = Path(pasta) / "sugestoes.json"

    def responder(_):
        alvo.write_text('{"itens_sugeridos":[{"descricao":"Item provisório","quant":9}]}')
        return 1, "execução interrompida"

    with (patch.object(M, "pedir_sugestoes", return_value=alvo),
          patch.object(G.AN, "achar_claude", return_value="simulado"),
          patch.object(G.AN, "rodar_claude", side_effect=responder),
          patch.object(G, "_precos_por_regime", side_effect=lambda sug, _: sug)):
        obtido = G.sugestoes_do_claude(Path(pasta), {})
    assert obtido["itens_sugeridos"][0]["quant"] == 9
    print("Obtido: uma sugestão provisória; esperado: nenhuma sugestão da execução interrompida.")
