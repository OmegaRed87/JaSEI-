"""Executar com PYTHONPATH=./repo e HOME temporário com configuração fictícia."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import os

from jasei import analise as an

NUMERO = '26.18.000000001-1'
DIGITOS = '2618000000011'
T0 = 1_800_000_000


def tentativa(com_arquivo_preexistente, grava_rascunho):
    with TemporaryDirectory() as tmp:
        pasta = Path(tmp)
        arq = pasta / 'medicao.json'
        if com_arquivo_preexistente:
            arq.write_text('{"resumo":"Conferência anterior"}', encoding='utf-8')
            os.utime(arq, (T0 - 2, T0 - 2))
        painel = Mock()
        tarefa = Mock()
        tarefa.ocupada.return_value = False

        def executar(*args, **kwargs):
            if grava_rascunho:
                arq.write_text('{"resumo":"Rascunho antes da interrupção"}', encoding='utf-8')
                os.utime(arq, (T0 + 1, T0 + 1))
            return 1, 'Interrompido no leitor de documentos'

        with (
            patch.object(an, 'achar_claude', return_value='simulado'),
            patch.object(an, 'pasta_do_processo', return_value=pasta),
            patch.object(an.N, 'modulo_resumo', return_value=Mock(formatar_numero=lambda _: NUMERO, trechos_suspeitos=lambda _: [])),
            patch.object(an.N, 'Painel', return_value=painel),
            patch.object(an.N, 'tarefa', tarefa),
            patch.object(an.N, 'em_thread', side_effect=lambda alvo: alvo()),
            patch.object(an.N, 'enviar') as envio,
            patch.object(an.N, 'PLANO_APOS_ANALISE', False),
            patch.object(an.time, 'time', return_value=T0),
            patch.object(an, 'rodar_claude', side_effect=executar),
        ):
            an.conferir_medicao(DIGITOS, refazer=True)
        return painel.concluir.call_args.args[0], [ch.args[0] for ch in envio.call_args_list]


for existente, rascunho, resumo in [
    (True, False, 'Conferência anterior'),
    (False, True, 'Rascunho antes da interrupção'),
]:
    titulo, mensagens = tentativa(existente, rascunho)
    assert titulo.startswith('Concluído'), titulo
    assert any(resumo in msg for msg in mensagens), mensagens
    print(f'Código 1 → {titulo} Entregou: {resumo}. Esperado: sinalizar falha e não publicar.')
