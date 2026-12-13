import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from _pool_medicao import saida_no_carrossel
import unittest
from unittest.mock import Mock, patch

from jasei import analise as AN
from jasei.unidades import gercon


NUMERO = "26.18.000000001-1"


class RevisaoCodexOTests(unittest.TestCase):
    def test_a1_barreira_define_alertas_para_formatos_sem_campo(self):
        manual = (Path(__file__).resolve().parents[1] / "CLAUDE.md").read_text(encoding="utf-8")
        barreira = next(linha for linha in manual.splitlines() if "**Barreira contra ordens" in linha)
        self.assertIn("Quando o formato do comando não tiver `alertas`", barreira)
        self.assertIn("`alertas` (lista de textos) na raiz do JSON que o comando grava", barreira)

    def test_b1_fila_exige_a_chave_da_remessa_selecionada(self):
        remessas = [{"data": f"23/11/2026 {hora}:00", "destino": destino,
                     "chave": f"23/11/2026 {hora}:00|{destino}"}
                    for hora, destino in ((15, "GERCON"), (14, "DIRPPO"))]
        primeira, segunda = (rem["chave"] for rem in remessas)
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta = raiz / "coleta"
            pasta.mkdir()
            (pasta / "dados.json").write_text(json.dumps({"remessas_mantido_aberto": remessas}), encoding="utf-8")
            (raiz / "estado").mkdir()
            estado = raiz / "estado" / "processo.json"
            estado.write_text(json.dumps({"numero": NUMERO, "pasta": str(pasta), "em_caixa": True}), encoding="utf-8")
            arq = pasta / "revisao.json"
            chaves_gravadas = iter((primeira, primeira, segunda))

            def rodar(*args, **kwargs):
                revisao = {"revisado_em": "2026-11-23 16:00", "contexto": "saida",
                           "checklist": "geral + saida", "conclusao": "Envio conferido.",
                           "itens": [], "recomendacoes": [], "remessa_chave": next(chaves_gravadas)}
                return {arq.name: json.dumps(revisao)}

            resumo = SimpleNamespace(data_flex=lambda _: None, revisao_cartao=lambda _: {},
                                     estado_do_processo=lambda _: json.loads(estado.read_text()))
            with (
                patch.object(AN.sei_unidades, "raiz", return_value=raiz),
                patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, parar=False, ocupada=lambda: False)),
                patch.object(AN.N, "KILL", {"ativo": False}),
                patch.object(AN.N, "modulo_resumo", return_value=resumo),
                patch.object(AN.N, "enviar"),
                patch.object(AN, "pasta_do_processo", return_value=pasta),
                patch.object(AN, "instrucao_de", return_value="instrução simulada") as instrucao,
                patch.object(AN, "_entradas_revisao", return_value=[]),
                patch.object(AN, "metadados_ia_avulsa", return_value={}),
                AN.piloto.decisao_simulada(conta="agy", modelo="neon"),
                patch.object(AN, "executar_arquivos_avulsos", side_effect=rodar),
            ):
                self.assertEqual(AN.revisar_saidas(painel=Mock()), (1, []))
                pedido1 = instrucao.call_args.args[1]
                anterior = arq.read_bytes()
                self.assertEqual(AN.fila_revisoes_saida()[0][3], segunda)
                self.assertEqual(AN.revisar_saidas(painel=Mock()), (0, []))
                pedido2 = instrucao.call_args.args[1]
                self.assertEqual(arq.read_bytes(), anterior)
                self.assertEqual(json.loads(estado.read_text())["remessas_revisadas"], [primeira])
                self.assertEqual(AN.fila_revisoes_saida()[0][3], segunda)
                self.assertEqual(AN.revisar_saidas(painel=Mock()), (1, []))
                self.assertEqual(AN.fila_revisoes_saida(), [])
                self.assertEqual(json.loads(estado.read_text())["remessas_revisadas"], [primeira, segunda])
                for pedido, remessa in zip((pedido1, pedido2), remessas):
                    self.assertEqual(json.loads(pedido.split(" saida ", 1)[1]), remessa)

    def test_b2_pre_parecer_preserva_vigente_ate_execucao_valida(self):
        digitos = "2618000000011"
        itens_validos = [{"exigencia": "Documento localizado", "situacao": "ok"}]
        for codigo, parar, itens, valores, publicou in (
            (1, False, itens_validos, [], False),
            (0, True, itens_validos, [], False),
            (0, False, [{}], [], False),
            (0, False, itens_validos, [{"valor": []}], False),
            (0, False, itens_validos, [], True),
        ):
            with self.subTest(codigo=codigo, parar=parar, itens=itens, valores=valores), TemporaryDirectory() as tmp:
                raiz = Path(tmp)
                arq = raiz / "minutas" / "licitacao" / f"{digitos}_preparecer.json"
                arq.parent.mkdir(parents=True)
                anterior = b'{"itens": [{"exigencia": "Analise de riscos", "situacao": "falta"}]}'
                arq.write_bytes(anterior)
                tarefa = Mock(parar=False)
                tarefa.ocupada.return_value = False
                painel = Mock()
                travada = []

                def rodar(*args, **kwargs):
                    travada.append(AN.RT.trava_processo(NUMERO).locked())
                    self.assertEqual(arq.read_bytes(), anterior)
                    tarefa.parar = parar
                    if codigo:
                        raise ValueError("Falha simulada.")
                    return {"resultado.json": json.dumps({"itens": itens, "valores": valores, "alertas": []})}

                with (
                    patch.object(gercon.sei_unidades, "raiz", return_value=raiz),
                    patch.object(gercon, "ler_pacote", return_value=None),
                    patch.object(AN, "pasta_do_processo", return_value=None),
                    patch.object(AN, "acesso_processo_avulso", return_value=True),
                    patch.object(AN, "instrucao_de", return_value="instrução simulada"),
                    AN.piloto.decisao_simulada(conta="agy", modelo="neon"),
                    patch.object(AN, "executar_arquivos_avulsos", side_effect=rodar),
                    patch.object(AN, "metadados_ia_avulsa", return_value={}),
                    patch.object(AN.N, "tarefa_interrompida", side_effect=lambda: tarefa.parar),
                    patch.object(AN.N, "tarefa", tarefa),
                    patch.object(AN.N, "KILL", {"ativo": False}),
                    patch.object(AN.N, "Painel", return_value=painel),
                    patch.object(AN.N, "modulo_resumo", return_value=Mock(formatar_numero=lambda _: NUMERO)),
                    patch.object(AN.N, "em_thread", side_effect=lambda alvo, _entregar_tarefa=False: alvo()),
                    patch.object(AN.N, "enviar") as envio,
                ):
                    gercon.pre_parecer(digitos)
                if publicou:
                    self.assertEqual(json.loads(arq.read_text())["itens"], itens)
                    envio.assert_called_once()
                else:
                    self.assertEqual(arq.read_bytes(), anterior)
                    envio.assert_not_called()
                    self.assertEqual(painel.concluir.call_args.args[1], "⚠️")
                self.assertEqual(travada, [True])

    def test_b3_medicao_incompleta_restaura_conferencia_vigente(self):
        valido = {"resumo": "Medição conferida", "itens": [{"item": "Escavação", "situacao": "diverge"}],
                  "pendencias": []}
        for itens, aceita in (([{}], False), ([{"item": " ", "situacao": "confere"}], False),
                             ([{"item": 1, "situacao": "diverge"}], False),
                             ([{"item": "Escavação", "situacao": "pendente"}], False),
                             ([{"item": "Escavação", "situacao": "não verificável"}], True),
                             ([], True)):
            with self.subTest(itens=itens), TemporaryDirectory() as tmp:
                arq = Path(tmp) / "medicao.json"
                anterior = json.dumps(valido)
                arq.write_text(anterior, encoding="utf-8")

                def rodar(*args, **kwargs):
                    arq.write_text(json.dumps({**valido, "itens": itens}), encoding="utf-8")
                    return 0, ""

                with (
                    patch.object(AN, "instrucao_de", return_value="instrução simulada"),
                    saida_no_carrossel(AN, rodar, arq),
                    patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, parar=False, ocupada=lambda: False)),
                    patch.object(AN.N, "KILL", {"ativo": False}),
                    patch.object(AN.N, "modulo_resumo", return_value=Mock(formatar_numero=lambda _: NUMERO)),
                    AN.RT.trava_processo(NUMERO),
                ):
                    codigo, erro = AN._executar_saida_avulsa(NUMERO, "conferir-medicao.md", arq, Mock())
                    if not codigo and not erro:
                        erro = AN.medicoes_anteriores(NUMERO, arq, Mock())
                self.assertEqual(codigo, 0, erro)
                if aceita:
                    self.assertEqual(erro, "")
                    self.assertEqual(json.loads(arq.read_text())["itens"], itens)
                else:
                    self.assertIn("válido e completo", erro)
                    self.assertEqual(arq.read_text(), anterior)
