"""Reproduções locais. As fronteiras de coleta e subprocesso são simuladas."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import sei_unidades
from jasei import analise as AN, rotinas as RT

NUMERO = "26.18.000000001-1"


def candidata_no_pedido_manual(pasta):
    (pasta / "analise.json").write_text('{"profundidade":"triagem"}')
    (pasta / "dados.json").write_text(json.dumps({"numero": NUMERO, "em_caixa": True}))
    resumo = SimpleNamespace(pastas_da_caixa=lambda: [pasta],
                             profundidade_de=lambda a: a.get("profundidade"),
                             formatar_numero=lambda _: NUMERO)
    tarefa = AN.N.Tarefa()
    com_pedido = []

    def reler_simulado(numero, painel):
        com_pedido.append((tarefa.nome, tarefa.chave_analise, RT.candidatos_minuciosa()))

    with sei_unidades.usar("GERCON"), patch.multiple(
        RT, correcoes_pendentes=lambda: set(), ler_profundas=lambda: {},
        pastas_recentes=lambda: {}, estado_parcial=lambda *a: "",
        dias_sem_andamento=lambda reg: 1,
    ), patch.multiple(
        AN, achar_claude=lambda: "/falso/claude", pasta_do_processo=lambda _: pasta,
        ler_interrompidas=lambda: set(), reler_antes_de_analisar=reler_simulado,
        analisar_processo_agora=lambda *a, **kw: (False, "fim da simulação"),
    ), patch.multiple(
        AN.N, modulo_resumo=lambda: resumo, tarefa=tarefa, em_thread=lambda alvo: alvo(),
        Painel=lambda *a: SimpleNamespace(atualizar=lambda *a, **kw: None,
                                          concluir=lambda *a, **kw: None),
    ), patch.dict(RT.ROTINA, em_curso=False), patch.dict(RT.FUNDO, chave=None), patch.object(AN, "OPUS_PEDIDO", set()):
        assert RT.candidatos_minuciosa() == [NUMERO]
        AN.analise_minuciosa(RT.so_digitos(NUMERO))
        print("B1 | durante a releitura:", com_pedido, "| esperado: candidata excluída na GERCON")
        assert len(com_pedido) == 1 and com_pedido[0][1:] == (None, [NUMERO])


def lacuna_avulsa(pasta):
    with patch.multiple(AN, aviso_roteiro=lambda *a: "", aviso_injecao=lambda *a: ""), \
         patch.object(AN.subprocess, "run", side_effect=[
             SimpleNamespace(stdout="CORTADAS: 123"),
             SimpleNamespace(stdout=""),
             SimpleNamespace(stdout="IMAGENS: 1\nCORTADAS: 123"),
         ]) as executar, patch.dict(AN.N.KILL, ativo=False):
        pedido = AN.instrucao_de("conferir-calculos.md", NUMERO, pasta)
    chamadas = [c.args[0][2:] for c in executar.call_args_list]
    assert chamadas == [["--mais-imagens", NUMERO, "--integral"],
                        ["--guardar-desenhos", NUMERO, "123"],
                        ["--mais-imagens", NUMERO, "--integral"]]
    assert "registre em cobertura cada folha indisponível" in pedido
    assert "Formato (todas as chaves são opcionais, menos" in pedido
    print("A1 | preparo integral inicial e repetido:", chamadas)
    print("A1 | obtido: pede cobertura sem formato para o resultado avulso")


with TemporaryDirectory() as diretorio:
    pasta = Path(diretorio)
    candidata_no_pedido_manual(pasta)
    lacuna_avulsa(pasta)


def objeto_vazio(pasta):
    arq = pasta / "analise.json"
    anterior = b'{"profundidade":"completa","resumo":"publicada"}'
    arq.write_bytes(anterior)
    with RT.trava_processo(NUMERO):
        vigente = RT.AnaliseVigente(arq)
        arq.write_bytes(b"{}")
        resultado = RT.resultado_minuciosa(vigente, NUMERO, "", [], -9)
    obtido = arq.read_bytes()
    print("B2 | interrupção com objeto vazio:", resultado, obtido, "| esperado:", anterior)
    assert resultado == "erro" and obtido == b"{}"


with TemporaryDirectory() as diretorio:
    objeto_vazio(Path(diretorio))
