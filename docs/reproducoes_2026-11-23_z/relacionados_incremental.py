"""Demonstra o efeito no cartão das duas ordens de preservação, sem executar o Claude."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jasei import analise
import sei_resumo
import sei_unidades

raiz = analise.N.BASE
manual = (raiz / "CLAUDE.md").read_text()
regra = (raiz / ".claude/regras/incremental.md").read_text()
anterior = {"pedido": "Conferir a rede de drenagem.", "profundidade": "minuciosa",
            "relacionados": [{"processo": "26.18.000000002-0", "motivo": "mesma rede",
                              "situacao": "na caixa"}]}
with TemporaryDirectory() as tmp, patch.object(analise, "aviso_injecao", return_value=""):
    for unidade in ("GEREST", "DIRPPO", "GERAAM", "GERCON"):
        with patch.object(sei_unidades, "ativa", return_value=unidade):
            perfil = Path(analise.argumentos_perfil_claude()[-1])
            assert perfil.parent.name == unidade
            for comando in ("analisar-processo.md", "atualizar-analise.md"):
                pedido = analise.instrucao_de(comando, "Processo fictício", Path(tmp))
                contexto = "\n".join((manual, perfil.read_text(), pedido, regra))
                assert 'Nas demais análises, "relacionados" fica de fora.' in contexto
                assert "Mantenha o que continua válido" in contexto
                assert "A incremental mantém a profundidade da anterior" in contexto

mantida = anterior | {"situacao": "Despacho novo aguarda assinatura."}
omitida = {k: v for k, v in mantida.items() if k != "relacionados"}
assert "Processos relacionados (1)" in sei_resumo.linhas_relacionados(mantida)
assert not sei_resumo.linhas_relacionados(omitida)
print("Quatro perfis, rápida e completa: manter → vínculo confirmado; omitir → vínculo some.")
