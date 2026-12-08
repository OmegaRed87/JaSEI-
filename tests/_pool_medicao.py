"""2026-12-08.16: a medição passou ao pool (executar_arquivos_avulsos). Os testes antigos simulam o Claude gravando
no arquivo; este adaptador leva a mesma simulação ao pool: o que foi gravado vira a saída e o arquivo volta ao que era
(no pool, a IA grava numa área à parte, e só o robô publica)."""
import contextlib
from unittest.mock import patch


@contextlib.contextmanager
def medicao_no_pool(AN, simular, arq):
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
         patch.object(AN, "entradas_processo_avulso", return_value=[]), \
         patch.object(AN, "metadados_ia_avulsa", return_value={}):
        yield
