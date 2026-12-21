"""Métricas de uso por janela. As entradas são inteiramente artificiais."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ferramentas import medir_ia as M


def uso(**campos):
    return dict({"t": "2026-12-20T09:00:00", "tarefa": "triagem", "modelo": "modelo", "conta": "teste",
                 "capacidade": 0.5, "faixa": "M", "resultado": "ok", "virada": False, "concorrente": False,
                 "antes": {"janela": .25, "semana": .51}, "depois": {"janela": .27, "semana": .51},
                 "custo_previsto": {"janela": .01, "semana": .005},
                 "viradas_previstas": {"janela": "2026-12-20T10:00:00", "semana": "2026-12-21T14:00:00"}},
                **campos)


class Consumo(unittest.TestCase):
    def test_soma_por_periodo_sem_tratar_zero_como_chamada_gratuita(self):
        totais, grupos = M.comparar([uso(), uso(), uso(virada=True), uso(concorrente=True),
                                     uso(resultado="limite", depois={}), uso(antes={"janela": True})])
        self.assertEqual(totais, dict(tentativas=6, comparaveis=2, resultado_ok=5, recusas=1))
        janela, semana = grupos
        self.assertEqual((janela["acima"], janela["previsto_pp"], janela["medido_pp"]), (2, 2, 4))
        self.assertEqual((semana["sem_variacao"], semana["previsto_pp"], semana["medido_pp"]), (2, 1, 0))

    def test_separa_modelos_e_viradas_sem_inventar_janelas_antigas(self):
        totais, grupos = M.comparar([uso(), uso(faixa="G"), uso(modelo="m2"), uso(conta="outra"),
                                     uso(viradas_previstas={})], detalhar=True, janelas=True)
        self.assertEqual(len(grupos), 8)
        self.assertEqual(totais["janela_sem_virada"], 1)
        self.assertEqual(totais["semana_sem_virada"], 1)
        self.assertIn(["janela", "teste", "2026-12-20T10:00", "triagem", "modelo", "M", "0.5"],
                      [g["grupo"] for g in grupos])

    def test_operacao_p95_espera_e_consultas_por_entrega(self):
        eventos = [{"tipo": "inicio_pedido", "espera_s": n} for n in range(1, 21)]
        eventos += [{"tipo": "chamada_ia", "finalidade": "plano", "executada": False},
                    {"tipo": "claude", "finalidade": "plano"}, {"tipo": "chamada_ia", "finalidade": "plano"},
                    {"tipo": "contexto_ia", "roteiro": "triagem", "bytes": 50, "outros_bytes": 0},
                    {"tipo": "analise_noite", "resultado": "espera"},
                    {"tipo": "analise_processo", "resultado": "ok", "unidade": "GERCON", "analise":"completa"},
                    {"tipo": "consultas_ia", "etapa": "previa", "candidatas": 2, "poupadas": 1}]
        r = M.operacao(eventos)
        self.assertEqual(r["espera_ate_inicio_p95_s"], 19)
        self.assertEqual(r["consultas_por_entrega"], 2)
        self.assertEqual(r["poupadas"], 1)
        self.assertEqual(r["contextos"]["triagem"]["bytes"], 50)
        self.assertIsNone(M.operacao([])["consultas_por_entrega"])

    def test_periodo_inclusivo_ignora_linha_truncada(self):
        with TemporaryDirectory() as t:
            a = Path(t) / "eventos"
            a.write_text('{"t":"2026-12-19T20:00:00"}\n{"t":"2026-12-20T23:59:59"}\n{"')
            cobertura = {}
            d = date(2026, 12, 20)
            self.assertEqual(len(list(M.registros(a, d, d, cobertura))), 1)
            self.assertEqual(cobertura, {"inicio":"2026-12-19T20:00:00", "fim":"2026-12-20T23:59:59"})
