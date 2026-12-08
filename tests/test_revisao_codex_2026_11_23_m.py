import os
from pathlib import Path
from tempfile import TemporaryDirectory
import contextlib
import json
from _pool_medicao import medicao_no_pool
import unittest
from unittest.mock import Mock, patch

from jasei import analise as AN
import sei_calculos


class RevisaoCodexMTests(unittest.TestCase):
    def test_a1_avulsa_indica_campo_de_alertas_na_raiz(self):
        comando = Path(__file__).resolve().parent.parent / ".claude/commands/conferir-calculos.md"
        self.assertRegex(comando.read_text(encoding="utf-8"),
                         r'Na conferência avulsa, registre os alertas em `calculos_entrada\.json`, no campo "alertas" da raiz\.')

    def test_b1_so_publica_saida_nova_valida_de_execucao_bem_sucedida(self):
        numero = "26.18.000000001-1"
        inicio = 1_800_000_000
        anterior = '{"resumo":"Resultado anterior"}'
        medicoes = '{"resumo":"Resultado novo","itens":[],"pendencias":[]}'
        revisao = ('{"contexto":"processo","revisado_em":"2026-11-23 12:00","checklist":"geral",'
                   '"itens":[],"conclusao":"Resultado novo","recomendacoes":[]}')
        for comando, arquivo, novo in (("conferir-medicao.md", "medicao.json", medicoes),
                                       ("revisar-processo.md", "revisao.json", revisao)):
            casos = (
                (1, False, anterior, None, False),
                (1, False, anterior, novo, False),
                (1, False, None, novo, False),
                (0, True, anterior, novo, False),
                (0, False, anterior, None, False),
                (0, False, anterior, "rascunho", False),
                (0, False, anterior, novo, True),
            )
            for codigo, parar, vigente, gravar, publica in casos:
                with self.subTest(arquivo=arquivo, codigo=codigo, parar=parar, vigente=vigente, gravar=gravar):
                    with TemporaryDirectory() as tmp:
                        pasta = Path(tmp)
                        saida = pasta / arquivo
                        if vigente is not None:
                            saida.write_text(vigente, encoding="utf-8")
                            os.utime(saida, (inicio - 2, inicio - 2))
                        painel = Mock()
                        tarefa = Mock(parar=False)
                        tarefa.ocupada.return_value = False
                        depois = Mock()

                        def executar(*args, **kwargs):
                            if gravar is not None:
                                saida.write_text(gravar, encoding="utf-8")
                                os.utime(saida, (inicio + 1, inicio + 1))
                            tarefa.parar = parar
                            return codigo, ""

                        with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                              patch.object(AN, "achar_claude", return_value="simulado"),
                              patch.object(AN, "instrucao_de", return_value="instrução sintética"),
                              patch.object(AN, "rodar_claude", side_effect=executar),
                              (medicao_no_pool(AN, executar, saida) if arquivo == "medicao.json"
                               else contextlib.nullcontext()),
                              patch.object(AN, "carimbar_revisao") as carimbar,
                              patch.object(AN.time, "time", return_value=inicio),
                              patch.object(AN.N, "modulo_resumo", return_value=Mock(formatar_numero=lambda _: numero)),
                              patch.object(AN.N, "Painel", return_value=painel),
                              patch.object(AN.N, "KILL", {"ativo": False}),
                              patch.object(AN.N, "tarefa", tarefa),
                              patch.object(AN.N, "em_thread", side_effect=lambda alvo, _entregar_tarefa=False: alvo()),
                              patch.object(AN.N, "PLANO_APOS_ANALISE", False)):
                            AN.tarefa_claude("Teste", "", numero, comando, arquivo, depois)

                        painel.concluir.assert_called_once()
                        self.assertEqual(painel.concluir.call_args.args[0].startswith("Concluído"), publica)
                        self.assertEqual(depois.call_count, int(publica))
                        self.assertEqual(carimbar.call_count, int(publica and arquivo == "revisao.json"))
                        lido = saida.read_text(encoding="utf-8") if saida.exists() else None
                        esperado = gravar if publica else vigente
                        if arquivo == "medicao.json" and publica:   # o pool regrava o JSON publicado (indentado)
                            lido, esperado = json.loads(lido), json.loads(esperado)
                        self.assertEqual(lido, esperado)

    def test_c1_hm_usa_menor_cbr_salvo_troca_valida_ou_adocao_explicita(self):
        casos = (
            ({}, 12, "OK"),
            ({"cbr_substituicao": 10}, 10, "VERIFICAR"),
            ({"cbr_substituicao": 14}, 12, "OK"),
            ({"cbr_subleito": 6, "cbr_substituicao": 12}, 12, "OK"),
            ({"cbr_substituicao": 10, "cbr_dimensionamento": 12}, 12, "OK"),
        )
        for campos, cbr, status in casos:
            with self.subTest(campos=campos):
                resultado, _ = sei_calculos.conferir({"pavimento": [{
                    "via": "Via de teste",
                    "N": "1,1 x 10^6",
                    "cbr_subleito": 12,
                    "camadas": [
                        {"camada": "revestimento", "material": "CBUQ faixa C", "espessura_cm": 5},
                        {"camada": "base", "material": "BGS", "espessura_cm": 12},
                        {"camada": "sub-base", "material": "BGS", "espessura_cm": 13},
                    ],
                    **campos,
                }]})
                pavimento = next(s for s in resultado["secoes"] if s["id"] == "pavimento")
                hm = next(i for i in pavimento["itens"] if i["ref"] == "Via de teste: Hm")
                self.assertEqual(hm["status"], status)
                self.assertIn(f"para CBR {cbr}%", hm["texto"])
