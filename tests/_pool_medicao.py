"""Simula a saída isolada do carrossel nos testes de medição e revisão."""
import contextlib
from unittest.mock import patch


@contextlib.contextmanager
def saida_no_carrossel(AN, simular, arq):
    def executar(numero, instrucao, finalidade, entradas, saidas, **kw):
        antes = arq.read_bytes() if arq.exists() else None
        codigo, saida = simular(instrucao)
        novo = arq.read_text(encoding="utf-8") if arq.exists() else None
        if antes is None:
            arq.unlink(missing_ok=True)
        else:
            arq.write_bytes(antes)
        if codigo or getattr(AN.N.tarefa_atual(), "parar", False) or AN.N.KILL["ativo"]:
            raise ValueError(saida or "falhou")
        if novo is None or (antes is not None and novo.encode() == antes):
            raise ValueError("sem saída")
        return {saidas[0]: novo}
    with patch.object(AN, "executar_arquivos_avulsos", side_effect=executar), \
         patch.object(AN.sei_unidades, "raiz", return_value=arq.parent), \
         patch.object(AN, "entradas_processo_avulso", return_value=[]), \
         patch.object(AN, "metadados_ia_avulsa", return_value={}), \
         AN.piloto.decisao_simulada(conta="agy", modelo="neon"):
        yield
