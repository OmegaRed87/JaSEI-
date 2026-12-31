"""2026-11-09: modelo por tarefa (conferir cálculos, orçar e redigir em empreendimento → Opus) e fila automática de
profundas só nas CLASSES_PROFUNDA_AUTO."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch, MagicMock

import sei_bot


class ModeloTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name)
        cmd = self.p / ".claude" / "commands"
        cmd.mkdir(parents=True)
        for n in ("conferir-calculos", "orcar-projeto", "redigir-documento"):
            (cmd / f"{n}.md").write_text("faça $ARGUMENTS", encoding="utf-8")
        self.emp, self.outro = self.p / "emp", self.p / "outro"
        for d, cls in ((self.emp, "Análise/aprovação de projeto"), (self.outro, "Ciência / arquivamento")):
            d.mkdir()
            (d / "analise.json").write_text(json.dumps({"classificacao": cls}), encoding="utf-8")
        self.pastas = {"26.18.000000001-1": self.emp, "26.18.000000002-2": self.outro}
        self.ps = [patch.object(sei_bot.N, "BASE", self.p),
                   patch.object(sei_bot.AN, "pasta_do_processo", side_effect=lambda n: self.pastas.get(n)),
                   patch.object(sei_bot.N, "cwd_claude", return_value=self.p),
                   patch.object(sei_bot.AN, "aviso_injecao", return_value=""),
                   patch.object(sei_bot.AN.subprocess, "run", return_value=MagicMock(stdout=""))]
        for x in self.ps:
            x.start()

    def tearDown(self):
        for x in self.ps:
            x.stop()
        self.tmp.cleanup()





    def test_redigir_em_empreendimento_grava_modelo_na_minuta(self):
        m = {"id": "1", "numero": "26.18.000000001-1"}
        guardada = {}
        arq = self.p / (m["id"] + ".json")
        arq.write_text(json.dumps({**m, "texto": ""}), encoding="utf-8")

        def claude(instr, painel, *, modelo, **_):
            pedido = sei_bot.AN.CLAUDE_PEDIDO.valor
            cmd = sei_bot.AN.comando_claude(instr, modelo=modelo)
            self.assertEqual(cmd[cmd.index("--model") + 1], "opus")
            self.assertNotIn("--add-dir", cmd)
            (pedido["area"] / "resultado.json").write_text(json.dumps({"texto": "novo"}), encoding="utf-8")
            sei_bot.AN.USO_MODELO.conta = pedido["slot"]
            return 0, ""
        with (
            patch.object(sei_bot.AN, 'achar_claude', return_value='simulado'),
            patch.object(sei_bot.AN, 'entradas_processo_avulso', return_value=[]),
            patch.object(sei_bot.AN, 'acesso_processo_avulso', return_value=True),
            patch.object(sei_bot.RD.PN, 'PASTA_MODELOS', self.p / 'modelos'),
            patch.object(sei_bot.N, 'Painel', MagicMock()),
            patch.object(sei_bot.N, 'em_thread', side_effect=lambda f, _entregar_tarefa=False: f()),
            patch.object(sei_bot.RD, 'caminho_minuta', return_value=arq),
            patch.object(sei_bot.RD, 'gravar_minuta', side_effect=lambda x, *, vigente: guardada.update(m=x)),
            patch.object(sei_bot.AN, 'rodar_claude', side_effect=claude),
            sei_bot.AN.piloto.decisao_simulada(conta="conta1", modelo="opus"),
        ):
            sei_bot.RD.processar_minuta("1", "t", depois=lambda mid: None)
        self.assertEqual(guardada["m"]["modelo_ia"], "opus")

    def test_camada_ponta_por_classe_e_motivo(self):
        arquivo = self.emp / "analise.json"
        todos = ("analise", "redacao", "pergunta", "pensar")
        for analise, sobem in (
            ({"classificacao": "Análise/aprovação de projeto"}, ("analise",)),
            ({"classificacao": "Medição: análise e aferição"}, todos),
            ({"classificacao": "Diligência de órgão de controle"}, todos),
            ({"classificacao": "Outros", "prioridade_motivo": "decisao_prazo"}, todos),
            ({"classificacao": "Outros", "prioridade_motivo": "externo_sem_prazo"}, todos),
            ({"classificacao": "Outros", "prioridade_motivo": "cobranca"}, ()),
            ({"classificacao": "Outros", "profundidade": "minuciosa"}, ("redacao",)),
            ({"classificacao": "Outros", "profundidade": "minuciosa parcial"}, ("redacao",)),
            ({"classificacao": "Análise/aprovação de projeto", "profundidade": "minuciosa"}, ("analise", "redacao")),
            ({"classificacao": "Outros", "profundidade": "completa"}, ()),
        ):
            with self.subTest(analise=analise):
                arquivo.write_text(json.dumps(analise))
                tarefas = todos + ("triagem", "revisao", "contexto")
                self.assertEqual([t for t in tarefas if sei_bot.AN.camada_por_processo(t, self.emp) == "ponta"],
                                 list(sobem))

    def test_chave_da_fila_grupos_prazo_e_tempo_na_unidade(self):
        casos = [
            ("normal", "Outros", "2026-12-01", 900),
            ("prazo_proximo", "Outros", "2026-12-05", 500),
            ("cobranca", "Outros", "2026-12-10", 12),
            ("cobranca", "Outros", "2026-12-10", 90),
            ("cobranca", "Outros", "2026-12-08", 1),
            ("normal", "Diligência de órgão de controle", None, 3),
            ("externo_sem_prazo", "Outros", "2026-12-20", 1),
            ("mp_prazo", "Outros", "2026-12-18", 3),
            ("licitacao_prazo", "Outros", "2026-12-05", 600),
        ]

        def chave(i):
            motivo, classe, prazo, dias = casos[i]
            return sei_bot.AN.chave_fila({"profundidade": "triagem", "classificacao": classe,
                                          "prioridade_motivo": motivo, "prazo_externo": {"prazo": prazo}},
                                         {"dias_na_unidade": dias})

        with patch.object(sei_bot.AN, "date", wraps=date) as relogio:
            relogio.today.return_value = date(2026, 12, 8)
            relogio.max = date.max
            self.assertEqual(sorted(range(len(casos)), key=chave), [7, 6, 5, 4, 3, 2, 0, 8, 1])

    def test_prazo_da_analise_normal_passa_ao_grupo_dois_em_cinco_dias_uteis(self):
        hoje = date(2026, 6, 8)  # segunda-feira
        with patch.object(sei_bot.AN, "date", wraps=date) as relogio:
            relogio.today.return_value = hoje
            for analise in ({"prazo": "2026-06-15"}, {"fase_licitacao": {"prazo": "2026-06-15"}},
                            {"prazo_externo": {"prazo": "2026-06-15"}}):
                self.assertEqual(sei_bot.AN.chave_fila(analise, {})[:2], (2, date(2026, 6, 15)))
            self.assertEqual(sei_bot.AN.chave_fila({"prazo": "2026-06-16"}, {})[0], 3)

    def test_revisao_usa_padrao_mesmo_em_processo_judicial(self):
        from jasei.ia import catalogo

        (self.p / "analise.json").write_text(json.dumps({"prioridade_motivo": "decisao_prazo"}))
        self.assertEqual(catalogo.camada_da_tarefa(catalogo.PADRAO, "revisao"), "padrao")
        self.assertIsNone(sei_bot.AN.camada_por_processo("revisao", self.p))
        self.assertEqual(sei_bot.AN.camada_por_processo("analise", self.p), "ponta")

    def test_fila_automatica_so_com_classe_tecnica(self):
        casos = {"a": "Ciência / arquivamento", "b": "Elaboração de estudo, projeto ou termo de referência",
                 "c": "Sem classificação", "d": "Vistoria / laudo técnico"}
        pastas = []
        for k, cls in casos.items():
            d = self.p / k
            d.mkdir()
            (d / "analise.json").write_text(json.dumps({"classificacao": cls, "profundidade": "completa"}), encoding="utf-8")
            (d / "dados.json").write_text(json.dumps({"numero": str(ord(k) - 96), "dias_na_unidade": "1"}), encoding="utf-8")
            pastas.append(d)
        r = MagicMock()
        r.pastas_da_caixa.return_value = pastas
        r.profundidade_de.side_effect = lambda a: a.get("profundidade")
        with patch.object(sei_bot.N, "modulo_resumo", return_value=r), \
                patch.object(sei_bot.RT, "correcoes_pendentes", return_value=set()), \
                patch.object(sei_bot.RT, "ler_profundas", return_value={}), \
                patch.object(sei_bot.AN, "ler_interrompidas", return_value=set()), \
                patch.object(sei_bot.RT, "pastas_recentes", return_value={}), \
                patch.object(sei_bot.RT, "projeto_novo", return_value=[]):
            self.assertEqual(sei_bot.RT._candidatos_da_unidade(), ["2", "4"])   # 24/12/2026 (dono)
            arquivo = pastas[0] / "analise.json"
            arquivo.write_text(json.dumps({"classificacao": casos["a"], "prioridade_motivo": "decisao_prazo", "profundidade": "completa"}))
            self.assertEqual(sei_bot.RT._candidatos_da_unidade(), ["2", "4"])
            arquivo.write_text(json.dumps({"pedido": "Correção pendente", "profundidade": "triagem", "economica": True}))
            self.assertEqual(sei_bot.RT._candidatos_da_unidade(), ["2", "4"])
            with patch.object(sei_bot.RT, "correcoes_pendentes", return_value={"1"}), \
                    patch.object(sei_bot.AN.piloto, "no_piloto", return_value=True), \
                    patch.object(sei_bot.AN.etapas, "ler", side_effect=lambda n, _: {"versao": 1} if n == "3" else {}):
                self.assertEqual(sei_bot.RT._candidatos_da_unidade(), ["1", "2", "3", "4"])   # corrigida e pela metade

    def test_fila_automatica_classes_da_gercon(self):
        casos = {"a": "Orçamento: elaboração a partir de projeto", "b": "Orçamento: análise/aprovação",
                 "c": "Orçamento: atualização de data-base / revisão",
                 "d": "TR / ETP / ECO / Projeto Básico / instrução de licitação", "e": "Acompanhamento de contrato",
                 "f": "Análise/aprovação de projeto", "g": "Ciência / arquivamento"}
        pastas = []
        for k, cls in casos.items():
            d = self.p / k
            d.mkdir()
            (d / "analise.json").write_text(json.dumps({"classificacao": cls, "profundidade": "completa"}), encoding="utf-8")
            (d / "dados.json").write_text(json.dumps({"numero": str(ord(k) - 96), "dias_na_unidade": "1"}), encoding="utf-8")
            pastas.append(d)
        r = MagicMock()
        r.pastas_da_caixa.return_value = pastas
        r.profundidade_de.side_effect = lambda a: a.get("profundidade")
        with patch.object(sei_bot.N, "modulo_resumo", return_value=r), \
                patch.object(sei_bot.RT, "correcoes_pendentes", return_value=set()), \
                patch.object(sei_bot.RT, "ler_profundas", return_value={}), \
                patch.object(sei_bot.AN, "ler_interrompidas", return_value=set()), \
                patch.object(sei_bot.RT, "pastas_recentes", return_value={}), \
                patch.object(sei_bot.RT, "projeto_novo", return_value=[]):
            self.assertEqual(sei_bot.RT._candidatos_da_unidade(), ["1", "2", "3", "4", "6"])
        for cls in list(casos.values())[:4]:
            self.assertIn(cls, sei_bot.N.CLASSES_PROFUNDA_AUTO)

    def test_roteiro_da_gercon_pela_classificacao(self):
        rot = self.p / ".claude" / "roteiros"
        rot.mkdir(parents=True)
        (rot / "orcamento_gercon.md").write_text("roteiro", encoding="utf-8")
        d = self.p / "orc"
        d.mkdir()
        (d / "analise.json").write_text(json.dumps({"classificacao": "Orçamento: análise/aprovação"}), encoding="utf-8")
        txt = sei_bot.AN.aviso_roteiro(d, "analisar-minucioso.md")
        self.assertIn(".claude/roteiros/orcamento_gercon.md", txt)
        self.assertNotIn("orcamento_gercon_profunda", txt)          # não existe: não manda ler
        self.assertIn("(primeiro passo: o que está sendo pedido)", txt)
        self.assertNotIn("documentos de protocolo", txt)


if __name__ == "__main__":
    unittest.main()
