import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from _pool_medicao import saida_no_carrossel
import unittest
from unittest.mock import Mock, patch

from jasei import analise as AN
import sei_resumo


NUMERO = "26.18.000000001-1"
CHAVE_REMESSA = "23/11/2026 14:00|GERCON"
REVISAO = {
    "contexto": "saida",
    "revisado_em": "2026-11-23 12:00",
    "checklist": "geral + saida",
    "tramite": {"resumo": "Encaminhado à unidade de teste."},
    "conclusao": "Conferência concluída.",
    "recomendacoes": [],
    "itens": [],
}


class RevisaoCodexNTests(unittest.TestCase):
    def test_a1_comandos_pedem_lista_de_alertas_na_raiz(self):
        comandos = Path(__file__).resolve().parents[1] / ".claude/commands"
        for nome in ("conferir-medicao.md", "revisar-processo.md"):
            with self.subTest(comando=nome):
                texto = (comandos / nome).read_text(encoding="utf-8")
                esquema = json.loads(texto.split("```json\n")[1].split("```")[0])
                self.assertIsInstance(esquema.get("alertas"), list)

    def executar_fila(self, novo, codigo=0, remessa=False, anterior=None):
        with TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            pasta = raiz / "coleta"
            pasta.mkdir()
            dados = {"remessas_mantido_aberto": [
                {"chave": CHAVE_REMESSA, "data": "23/11/2026 14:00", "destino": "GERCON"}
            ]} if remessa else {}
            (pasta / "dados.json").write_text(json.dumps(dados), encoding="utf-8")
            estado = raiz / "estado"
            estado.mkdir()
            marcador = estado / "processo.json"
            registro = {"numero": NUMERO, "pasta": str(pasta), "em_caixa": remessa, "saida": {"data": "23/11/2026"}}
            marcador.write_text(json.dumps(registro), encoding="utf-8")
            arq = pasta / "revisao.json"
            if anterior is not None:
                arq.write_text(json.dumps(anterior), encoding="utf-8")

            def rodar(*args, **kwargs):
                if codigo:
                    raise ValueError("executor indisponível")
                return {arq.name: json.dumps(novo)}


            def cartao(_):
                conf, cob, _ = sei_resumo.notas_revisao(json.loads(arq.read_text(encoding="utf-8")))
                return {"conformidade": conf, "cobertura": cob}

            resumo = SimpleNamespace(data_flex=lambda _: None, revisao_cartao=cartao,
                                      estado_do_processo=lambda _: registro)
            with (
                patch.object(AN.sei_unidades, "raiz", return_value=raiz),
                patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, parar=False, ocupada=lambda: False)),
                patch.object(AN.N, "KILL", {"ativo": False}),
                patch.object(AN.N, "modulo_resumo", return_value=resumo),
                patch.object(AN.N, "enviar") as envio,
                patch.object(AN, "pasta_do_processo", return_value=pasta),
                patch.object(AN, "instrucao_de", return_value="instrução sintética"),
                patch.object(AN, "_entradas_revisao", return_value=[]),
                patch.object(AN, "metadados_ia_avulsa", return_value={}),
                AN.piloto.decisao_simulada(conta="agy", modelo="neon"),
                patch.object(AN, "executar_arquivos_avulsos", side_effect=rodar) as executar,
                patch.object(AN.RT, "trava_processo", wraps=AN.RT.trava_processo) as trava,
            ):
                resultado = AN.revisar_saidas(painel=Mock())
                fila = AN.fila_revisoes_saida()
            atual = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None
            return (resultado, len(fila), atual, envio.call_count,
                    json.loads(marcador.read_text(encoding="utf-8")), (executar.call_args.kwargs if executar.called else {}), trava.call_args)

    def test_b1_fila_preserva_revisao_e_marcador_em_execucao_invalida(self):
        rascunho = {"contexto": "saida"}
        for remessa in (False, True):
            for codigo, novo, anterior in ((0, None, None), (0, None, REVISAO), (0, rascunho, REVISAO),
                                           (1, REVISAO, None), (1, rascunho, REVISAO)):
                with self.subTest(remessa=remessa, codigo=codigo, novo=novo, anterior=anterior):
                    resultado, fila, atual, avisos, estado, _, _ = self.executar_fila(novo, codigo, remessa, anterior)
                    self.assertEqual((resultado, fila, atual, avisos), ((0, []), 1, anterior, 0))
                    self.assertNotIn("saida_revisada", estado)
                    self.assertNotIn("remessas_revisadas", estado)

    def test_b1_fila_publica_revisao_valida_sob_trava_com_restauracao(self):
        for remessa in (False, True):
            with self.subTest(remessa=remessa):
                revisao = {**REVISAO, "remessa_chave": CHAVE_REMESSA} if remessa else REVISAO
                resultado, fila, atual, _, estado, args, trava = self.executar_fila(revisao, remessa=remessa)
                self.assertEqual((resultado, fila, atual), ((1, []), 0, {**revisao, **({"remessa_confirmada": True} if remessa else {})}))
                self.assertTrue(estado.get("remessas_revisadas" if remessa else "saida_revisada"))
                self.assertEqual(args["decisao_piloto"]["conta"], "agy")
                self.assertEqual(trava.args, (NUMERO,))

    def test_b2_medicao_e_revisao_manuais_validam_antes_de_publicar(self):
        medicao = {"resumo": "Conferência concluída.", "itens": [], "pendencias": []}
        revisao = {k: v for k, v in REVISAO.items() if k != "tramite"}
        revisao["contexto"] = "processo"
        casos = (
            ("conferir-medicao.md", "medicao.json", medicao,
             ({"resumo": "Leitura iniciada."}, {**medicao, "itens": {}}, {**medicao, "pendencias": ""})),
            ("revisar-processo.md", "revisao.json", revisao,
             ({"contexto": "processo", "itens": []}, {**revisao, "itens": [{"status": []}]})),
        )
        for comando, arquivo, valido, invalidos in casos:
            for novo in (*invalidos, valido):
                with self.subTest(arquivo=arquivo, novo=novo), TemporaryDirectory() as tmp:
                    pasta = Path(tmp)
                    arq = pasta / arquivo
                    anterior = json.dumps({**valido, "alertas": ["Resultado vigente"]})
                    arq.write_text(anterior, encoding="utf-8")
                    depois = Mock()
                    painel = Mock()
                    tarefa = Mock(parar=False)
                    tarefa.ocupada.return_value = False

                    def rodar(*args, **kwargs):
                        arq.write_text(json.dumps(novo), encoding="utf-8")
                        return 0, ""

                    with (
                        patch.object(AN, 'pasta_do_processo', return_value=pasta),
                        patch.object(AN, 'achar_claude', return_value='simulado'),
                        patch.object(AN, 'instrucao_de', return_value='instrução sintética'),
                        saida_no_carrossel(AN, rodar, arq),
                        patch.object(AN.N, 'modulo_resumo', return_value=Mock(formatar_numero=lambda _: NUMERO)),
                        patch.object(AN.N, 'Painel', return_value=painel),
                        patch.object(AN.N, 'KILL', {'ativo': False}),
                        patch.object(AN.N, 'tarefa', tarefa),
                        patch.object(AN.N, 'em_thread', side_effect=lambda alvo, _entregar_tarefa=False: alvo()),
                    ):
                        AN.tarefa_claude("Teste", "", NUMERO, comando, arquivo, depois)
                    if novo == valido:
                        self.assertEqual(depois.call_count, 1, painel.concluir.call_args)
                        esperado = ({"buscar": [], **novo, "assinatura_insumos": AN._assinatura_medicao(pasta)}
                                    if arquivo == "medicao.json" else novo)
                        self.assertEqual(json.loads(arq.read_text(encoding="utf-8")), esperado)
                    else:
                        depois.assert_not_called()
                        self.assertEqual(arq.read_text(encoding="utf-8"), anterior)
                        self.assertEqual(painel.concluir.call_args.args[1], "⚠️")

    def test_b3_zero_por_cento_gera_aviso_e_nota_ausente_nao(self):
        casos = (("nao_conforme", [(NUMERO, 0, 100)]),
                 ("nao_verificavel", [(NUMERO, None, 0)]),
                 (None, []))
        for status, problemas in casos:
            with self.subTest(status=status):
                itens = [{"eixo": "Geral", "item": "Anexo", "status": status}] if status else []
                resultado, fila, _, avisos, *_ = self.executar_fila({**REVISAO, "itens": itens})
                self.assertEqual((resultado, fila, avisos), ((1, problemas), 0, int(bool(problemas))))
