"""Testes do novo sistema de prioridade (04/12/2026) e cálculo de multa diária."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import openpyxl

import sei_dom
import sei_painel_dados as PD
import sei_planilha
import sei_relatorio
import sei_relatorio_diario
import sei_resumo as R
import sei_unidades as U
from jasei import analise as AN, nucleo as N, rotinas as RT

RAIZ = Path(__file__).resolve().parent.parent


class _ValidadorHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.abertas = []

    def handle_starttag(self, tag, attrs):
        self.abertas.append(tag)

    def handle_endtag(self, tag):
        assert self.abertas and self.abertas.pop() == tag, f"tag {tag} desbalanceada"


def _gravar(arq, dado):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dado, ensure_ascii=False), encoding="utf-8")


class PrioridadeEfetivaTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sei_dom, "ler_estado", return_value={"extras": [], "com_expediente": []}))

    def test_nove_motivos(self):
        hoje = date(2026, 12, 4)   # sexta-feira
        pe_mp = {"orgao": "Ministério Público de Goiás", "documento": "Ofício 123/2026 (SEI 11700000)", "prazo": "2026-12-10"}
        self.assertEqual(
            R.prioridade_efetiva({"prioridade_motivo": "mp_prazo", "prazo_externo": pe_mp}, {"dias_na_unidade": 5}, hoje=hoje),
            ("alta", "MP pede resposta"),
        )
        pe_multa = {"orgao": "2ª Vara da Fazenda", "documento": "Decisão 9/2026 (SEI 11800000)", "multa_diaria": 1000.0}
        nivel, motivo = R.prioridade_efetiva({"prioridade_motivo": "multa_diaria", "prazo_externo": pe_multa},
                                             {"dias_na_unidade": 2}, hoje=hoje)
        self.assertEqual(nivel, "alta")
        self.assertIn("multa diária", motivo)

        pe_dec = {"orgao": "1ª Vara Cível", "documento": "Sentença 45/2026 (SEI 11900000)", "prazo": "2026-12-15"}
        nivel, motivo = R.prioridade_efetiva({"prioridade_motivo": "decisao_prazo", "prazo_externo": pe_dec},
                                             {"dias_na_unidade": 3}, hoje=hoje)
        self.assertEqual((nivel, motivo), ("alta", "decisão judicial com prazo"))

        pe_ctrl = {"orgao": "TCM-GO", "documento": "Diligência 10/2026", "prazo": "2026-12-20"}
        nivel, motivo = R.prioridade_efetiva({"prioridade_motivo": "controle_prazo", "prazo_externo": pe_ctrl},
                                             {"dias_na_unidade": 1}, hoje=hoje)
        self.assertEqual((nivel, motivo), ("alta", "TCM-GO pede resposta"))

        pe_cob = {"orgao": "Ministério Público de Goiás", "documento": "Ofício 200/2026", "prazo": "2026-12-10"}
        self.assertEqual(
            R.prioridade_efetiva({"prioridade_motivo": "cobranca", "prazo_externo": pe_cob},
                                 {"dias_na_unidade": 900}, hoje=hoje),
            ("alta", "cobrança do MP"),
        )
        self.assertEqual(
            R.prioridade_efetiva({"prioridade_motivo": "cobranca"}, {"dias_na_unidade": 50}, hoje=hoje),
            ("alta", "cobrança / reiteração"),
        )

        pe_lic = {"orgao": "GERCON", "documento": "Edital 12/2026", "prazo": "2026-12-09"}
        self.assertEqual(
            R.prioridade_efetiva({"prioridade_motivo": "licitacao_prazo", "prazo_externo": pe_lic},
                                 {"dias_na_unidade": 12}, hoje=hoje),
            ("alta", "licitação com prazo"),
        )

        pe_prox = {"documento": "Despacho 88/2026", "prazo": "2026-12-09"}   # 3 dias úteis (seg 7, ter 8, qua 9)
        self.assertEqual(
            R.prioridade_efetiva({"prioridade_motivo": "prazo_proximo", "prazo_externo": pe_prox},
                                 {"dias_na_unidade": 3}, hoje=hoje),
            ("alta", "prazo vence em 3 dias úteis"),
        )

        pe_sem = {"orgao": "CGM", "documento": "Ofício 77/2026"}
        nivel, motivo = R.prioridade_efetiva({"prioridade_motivo": "externo_sem_prazo", "prioridade": "alta", "prazo_externo": pe_sem},
                                             {"dias_na_unidade": 10}, hoje=hoje)
        self.assertEqual((nivel, motivo), ("média", "CGM sem prazo definido (Ofício 77/2026)"))

        self.assertEqual(R.prioridade_efetiva({"prioridade_motivo": "normal", "prioridade": "alta"},
                                              {"dias_na_unidade": 40}, hoje=hoje),
                         ("baixa", "40 dias na unidade"))

    def test_prazo_comum_vira_alta_a_5_dias_uteis_com_feriado_e_fds(self):
        # 2026-12-25 é Natal (sexta) e há dois fins de semana entre 17/12 e 28/12 (segunda):
        # a partir de 17/12 (qui): 18(1), 21(2), 22(3), 23(4), 24(5), [25 Natal], [26-27 fds], 28(6) -> 6 dias úteis
        # a partir de 18/12 (sex): 21(1), 22(2), 23(3), 24(4), [25 Natal], [26-27 fds], 28(5) -> 5 dias úteis!
        a = {"prioridade_motivo": "normal", "prioridade": "baixa",
             "prazo_externo": {"documento": "Despacho 10/2026", "prazo": "2026-12-28"}}
        reg = {"dias_na_unidade": 20}
        self.assertEqual(R.prioridade_efetiva(a, reg, hoje=date(2026, 12, 17)), ("baixa", "20 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, reg, hoje=date(2026, 12, 18)), ("alta", "prazo vence em 5 dias úteis"))

        # Com ponto facultativo extra em 24/12, já fica a 5 dias úteis em 17/12
        with patch.object(sei_dom, "ler_estado", return_value={"extras": ["2026-12-24"], "com_expediente": []}):
            self.assertEqual(R.prioridade_efetiva(a, reg, hoje=date(2026, 12, 17)), ("alta", "prazo vence em 5 dias úteis"))

        # Acima de 5 dias úteis com 600 dias na unidade continua média; vencido ou hoje vira alta
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 600}, hoje=date(2026, 12, 17)),
                         ("média", "600 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, reg, hoje=date(2026, 12, 28)), ("alta", "prazo vence hoje"))
        self.assertEqual(R.prioridade_efetiva(a, reg, hoje=date(2027, 1, 1)), ("alta", "prazo vencido há 4 dias"))

    def test_limiar_500_dias(self):
        self.assertEqual(N.DIAS_PRIORIDADE_MEDIA, 500)
        a = {"prioridade_motivo": "normal", "prioridade": "baixa"}
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 499}), ("baixa", "499 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 500}), ("média", "500 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 612}), ("média", "612 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 0}), ("baixa", "0 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 1}), ("baixa", "1 dia na unidade"))

        with patch.object(N, "DIAS_PRIORIDADE_MEDIA", 100):
            self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 99})[0], "baixa")
            self.assertEqual(R.prioridade_efetiva(a, {"dias_na_unidade": 100})[0], "média")

    def test_analise_antiga_sem_motivo(self):
        # 11/12/2026: alta antiga sem motivo nem evidência deixa de ser alta (vale a regra dos dias)
        self.assertEqual(R.prioridade_efetiva({"prioridade": "alta"}, {"dias_na_unidade": 10}),
                         ("baixa", "10 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva({"prioridade": "média"}, {"dias_na_unidade": 40}),
                         ("baixa", "40 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva({"prioridade": "baixa"}, {"dias_na_unidade": 520}),
                         ("média", "520 dias na unidade"))
        self.assertEqual(R.prioridade_efetiva({"prioridade": "media"}, {}),
                         ("média", "pela análise anterior"))

    def test_sem_dias_usa_gravada_e_vazio(self):
        self.assertEqual(R.prioridade_efetiva({}, {"dias_na_unidade": 600}), ("", ""))
        self.assertEqual(R.prioridade_efetiva(None, {"dias_na_unidade": 600}), ("", ""))
        self.assertEqual(R.prioridade_efetiva({"prioridade_motivo": "normal", "prioridade": "média"}, {}), ("média", ""))
        self.assertEqual(R.prioridade_de({"prioridade_motivo": "normal", "prioridade": "baixa"}, {"dias_na_unidade": 500}), "média")
        # Fallback para data_chegada quando dias_na_unidade não veio no reg
        self.assertEqual(R.prioridade_de({"prioridade_motivo": "normal"}, {"data_chegada": "01/01/2020"}), "média")


class MultaAcumuladaTests(unittest.TestCase):
    def test_entradas_invalidas_ou_sem_datas(self):
        self.assertIsNone(R.multa_acumulada(None, date(2026, 12, 4)))
        self.assertIsNone(R.multa_acumulada({}, date(2026, 12, 4)))
        self.assertIsNone(R.multa_acumulada({"multa_diaria": 0, "multa_desde": "2026-11-10"}, date(2026, 12, 4)))
        self.assertIsNone(R.multa_acumulada({"multa_diaria": -100, "multa_desde": "2026-11-10"}, date(2026, 12, 4)))
        self.assertIsNone(R.multa_acumulada({"multa_diaria": 1000.0}, date(2026, 12, 4)))

    def test_antes_de_correr_e_no_dia_inicial(self):
        pe = {"multa_diaria": 1000.0, "multa_desde": "2026-12-10", "multa_teto": 50000.0}
        antes = R.multa_acumulada(pe, date(2026, 12, 4))
        self.assertEqual(antes, {"valor_dia": 1000.0, "desde": date(2026, 12, 10), "dias": 0,
                                 "total": 0.0, "teto": 50000.0, "atingiu_teto": False})
        no_dia = R.multa_acumulada(pe, date(2026, 12, 10))
        self.assertEqual(no_dia["dias"], 0)
        self.assertEqual(no_dia["total"], 0.0)
        self.assertFalse(no_dia["atingiu_teto"])

    def test_durante_e_teto(self):
        pe = {"multa_diaria": 1000.0, "multa_desde": "2026-11-10", "multa_teto": 50000.0}
        durante = R.multa_acumulada(pe, date(2026, 12, 4))
        self.assertEqual(durante, {"valor_dia": 1000.0, "desde": date(2026, 11, 10), "dias": 24,
                                   "total": 24000.0, "teto": 50000.0, "atingiu_teto": False})
        no_teto = R.multa_acumulada(pe, date(2026, 12, 30))   # 50 dias
        self.assertEqual((no_teto["dias"], no_teto["total"], no_teto["atingiu_teto"]), (50, 50000.0, True))
        passou_teto = R.multa_acumulada(pe, date(2027, 1, 19))  # 70 dias
        self.assertEqual((passou_teto["dias"], passou_teto["total"], passou_teto["atingiu_teto"]), (70, 50000.0, True))

        sem_teto = R.multa_acumulada({"multa_diaria": 500.0, "multa_desde": "2026-11-10"}, date(2026, 12, 4))
        self.assertEqual((sem_teto["dias"], sem_teto["total"], sem_teto["teto"], sem_teto["atingiu_teto"]),
                         (24, 12000.0, None, False))

    def test_sem_multa_desde_usa_dia_seguinte_ao_prazo(self):
        pe = {"multa_diaria": 1000.0, "multa_desde": None, "prazo": "2026-12-10", "multa_teto": None}
        antes = R.multa_acumulada(pe, date(2026, 12, 4))
        self.assertEqual((antes["desde"], antes["dias"], antes["total"]), (date(2026, 12, 11), 0, 0.0))
        no_prazo = R.multa_acumulada(pe, date(2026, 12, 10))
        self.assertEqual((no_prazo["dias"], no_prazo["total"]), (0, 0.0))
        depois = R.multa_acumulada(pe, date(2026, 12, 13))
        self.assertEqual((depois["dias"], depois["total"]), (2, 2000.0))


class CartaoPrioridadeTests(unittest.TestCase):
    def _cartao(self, a, reg, hoje=date(2026, 12, 4)):
        class FakeDate(date):
            @classmethod
            def today(cls):
                return hoje

        with patch.object(sei_dom, "ler_estado", return_value={"extras": [], "com_expediente": []}), \
                patch.object(R, "carregar", return_value=(Path("/tmp/x"), reg, a, "")), \
                patch.object(R, "chaves_da_pasta", return_value=[]), \
                patch.object(R, "prazo_de", return_value=None), \
                patch.object(R, "gestao_de", return_value={"etapa": "analise", "auto": True, "desde": None, "responsavel": "", "historico": []}), \
                patch.object(R, "date", FakeDate):
            texto = R.cartao_processo(reg["numero"])["texto"]
        v = _ValidadorHTML()
        v.feed(texto)
        v.close()
        self.assertEqual(v.abertas, [])
        return texto

    def test_linhas_do_cartao_mp_e_multas(self):
        reg = {"numero": "26.18.000000001-1", "em_caixa": True, "documentos": [], "dias_na_unidade": 15}
        a_mp = {
            "pedido": "Responder ao MP",
            "profundidade": "completa",
            "analisado_em": "2026-12-04 10:00",
            "prioridade": "alta",
            "prioridade_motivo": "mp_prazo",
            "prazo_externo": {
                "orgao": "Ministério Público de Goiás",
                "documento": "Ofício 123/2026 (SEI 11700000)",
                "prazo": "2026-12-10",
                "multa_diaria": 1000.0,
                "multa_desde": "2026-11-10",
                "multa_teto": 50000.0,
                "trecho": "prazo até 10/12/2026",
            },
        }
        t1 = self._cartao(a_mp, reg)
        self.assertIn("🔴 <b>Prioridade alta:</b> MP pede resposta", t1)
        self.assertIn("📅 <b>Prazo:</b> qui 10/12/2026 · vence em 4 dias úteis (Ofício 123/2026 do MP)", t1)
        self.assertIn("💸 <b>Multa diária:</b> R$ 1.000,00 desde 10/11/2026 · <b>R$ 24.000,00 até hoje</b> (teto R$ 50.000,00)", t1)
        self.assertLess(t1.index("Tipo de análise:"), t1.index("Prioridade alta:"))
        self.assertLess(t1.index("Prioridade alta:"), t1.index("📅 <b>Prazo:</b>"))
        self.assertLess(t1.index("📅 <b>Prazo:</b>"), t1.index("💸 <b>Multa diária:</b>"))

        a_fut = {
            **a_mp,
            "prazo_externo": {"orgao": "Ministério Público de Goiás", "documento": "Ofício 123/2026",
                              "prazo": "2026-12-10", "multa_diaria": 1000.0, "multa_desde": None, "multa_teto": None},
        }
        t2 = self._cartao(a_fut, reg)
        self.assertIn("💸 Multa diária de R$ 1.000,00 se não cumprir; corre a partir de 11/12/2026", t2)

    def test_tres_formas_da_linha_do_prazo_e_novos_motivos(self):
        reg = {"numero": "26.18.000000009-9", "em_caixa": True, "documentos": [], "dias_na_unidade": 12}
        # 1. Futuro em dias úteis (seg 07/12 -> qui 10/12 = 3 dias úteis) com cobrança do MP
        a_fut = {
            "pedido": "Responder cobrança", "profundidade": "completa", "prioridade_motivo": "cobranca",
            "prazo_externo": {"orgao": "Ministério Público de Goiás", "documento": "Ofício 123/2026 (SEI 11700000)",
                              "prazo": "2026-12-10"},
        }
        tf = self._cartao(a_fut, reg, hoje=date(2026, 12, 7))
        self.assertIn("🔴 <b>Prioridade alta:</b> cobrança do MP", tf)
        self.assertIn("📅 <b>Prazo:</b> qui 10/12/2026 · vence em 3 dias úteis (Ofício 123/2026 do MP)", tf)
        self.assertLess(tf.index("Prioridade alta:"), tf.index("📅 <b>Prazo:</b>"))

        # 2. Vencido (sex 04/12, prazo seg 30/11 = venceu há 4 dias) com licitação
        a_venc = {
            "pedido": "Sessão de pregão", "profundidade": "completa", "prioridade_motivo": "licitacao_prazo",
            "prazo_externo": {"documento": "Edital 12/2026", "prazo": "2026-11-30"},
        }
        tv = self._cartao(a_venc, reg, hoje=date(2026, 12, 4))
        self.assertIn("🔴 <b>Prioridade alta:</b> licitação com prazo", tv)
        self.assertIn("📅 <b>Prazo:</b> seg 30/11/2026 · <b>venceu há 4 dias</b> (Edital 12/2026)", tv)

        # 3. Hoje (sex 04/12)
        a_hoje = {
            "pedido": "Responder diligência", "profundidade": "completa", "prioridade_motivo": "normal",
            "prazo_externo": {"documento": "Despacho 88/2026", "prazo": "2026-12-04"},
        }
        th = self._cartao(a_hoje, reg, hoje=date(2026, 12, 4))
        self.assertIn("🔴 <b>Prioridade alta:</b> prazo vence hoje", th)
        self.assertIn("📅 <b>Prazo:</b> hoje, sex 04/12/2026 (Despacho 88/2026)", th)

        # 4. Normal com prazo mais longo mostra baixa + linha de prazo
        a_longo = {
            "pedido": "Responder interessado", "profundidade": "completa", "prioridade_motivo": "normal",
            "prazo_externo": {"documento": "Notificação 5/2026", "prazo": "2026-12-22"},
        }
        tl = self._cartao(a_longo, reg, hoje=date(2026, 12, 4))
        self.assertIn("🟢 <b>Prioridade baixa:</b> 12 dias na unidade", tl)
        self.assertIn("📅 <b>Prazo:</b> ter 22/12/2026 · vence em 12 dias úteis (Notificação 5/2026)", tl)

    def test_linhas_do_cartao_media_baixa_e_escape(self):
        a_norm = {"pedido": "Analisar projeto", "profundidade": "completa", "prioridade": "baixa", "prioridade_motivo": "normal"}
        t_media = self._cartao(a_norm, {"numero": "26.18.000000002-2", "em_caixa": True, "documentos": [], "dias_na_unidade": 612})
        self.assertIn("🟡 <b>Prioridade média:</b> 612 dias na unidade", t_media)

        t_baixa = self._cartao(a_norm, {"numero": "26.18.000000003-3", "em_caixa": True, "documentos": [], "dias_na_unidade": 40})
        self.assertIn("🟢 <b>Prioridade baixa:</b> 40 dias na unidade", t_baixa)

        a_xss = {
            "pedido": "x", "profundidade": "completa", "prioridade_motivo": "controle_prazo",
            "prazo_externo": {"orgao": "Órgão <A&B>", "documento": "Ofício <1>", "prazo": "2026-12-10"},
        }
        t_xss = self._cartao(a_xss, {"numero": "26.18.000000004-4", "em_caixa": True, "documentos": []})
        self.assertIn("Órgão &lt;A&amp;B&gt; pede resposta", t_xss)
        self.assertIn("📅 <b>Prazo:</b> qui 10/12/2026 · vence em 4 dias úteis (Ofício &lt;1&gt; · Órgão &lt;A&amp;B&gt;)", t_xss)


class PropagacaoPrioridadeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        for p in (patch.object(U, "BASE", self.base), patch.object(R, "BASE", self.base),
                  patch.object(N, "BASE", self.base), U.usar("GEREST")):
            self.enterContext(p)
        self.dia = self.base / "caixa" / "2026-12-04"
        (self.dia / "_indice.tsv").parent.mkdir(parents=True, exist_ok=True)
        (self.dia / "_indice.tsv").write_text("Processo\n", encoding="utf-8")
        (self.base / "estado").mkdir(parents=True, exist_ok=True)
        self.p_alta = "26.18.000000001-1"
        self.p_media = "26.18.000000002-2"
        self.p_baixa = "26.18.000000003-3"
        # p_media tem gravada "baixa" mas 600 dias → vira média
        # p_baixa tem gravada "alta" mas motivo "normal" e 20 dias → vira baixa
        # p_alta tem gravada "baixa" mas motivo "mp_prazo" → vira alta
        dados = [
            (self.p_alta, 5, {"classificacao": "Diligência de órgão de controle", "prioridade": "baixa",
                              "prioridade_motivo": "mp_prazo", "pedido": "Responder MP",
                              "prazo_externo": {"orgao": "MPGO", "documento": "Ofício 1", "prazo": "2026-12-10"}}),
            (self.p_media, 600, {"classificacao": "Outros", "prioridade": "baixa", "prioridade_motivo": "normal", "pedido": "P2"}),
            (self.p_baixa, 20, {"classificacao": "Outros", "prioridade": "alta", "prioridade_motivo": "normal", "pedido": "P3"}),
        ]
        for num, dias, an in dados:
            slug = num.replace(".", "_")
            _gravar(self.dia / slug / "dados.json", {"numero": num, "em_caixa": True, "dias_na_unidade": dias,
                                                      "andamentos": [{"data": "01/12/2026 10:00", "unidade": "SEINFRA/GEREST",
                                                                      "descricao": "Processo remetido pela unidade SEINFRA/DIRPPO"}]})
            _gravar(self.dia / slug / "analise.json", an)
            _gravar(self.base / "estado" / f"{slug}.json", {"numero": num, "em_caixa": True, "pasta": str(self.dia / slug)})

    def test_inscreve_triagens_antigas_com_a_ordem_da_fila(self):
        for pasta in self.dia.iterdir():
            arquivo = pasta / "analise.json"
            if arquivo.is_file():
                analise = R.ler_json(arquivo)
                _gravar(arquivo, {**analise, "profundidade": "triagem"})
        # 13/12/2026 (dono): uma instalação antiga ainda pode ter a fila desativada no estado da caixa.
        _gravar(self.base / "estado" / "fila_economica.json", [{"numero": self.p_alta}])
        self.assertEqual(RT.AN.inscrever_triagens_antigas(), [self.p_alta, self.p_media, self.p_baixa])
        self.assertEqual(list(RT.AN.ler_fila_da_noite()), [self.p_alta])
        self.assertEqual(list(RT.AN.ler_triagens_antigas()), [self.p_media, self.p_baixa])

    def test_caixa_filtros_planilha_painel_rotinas_relatorios(self):
        todas = R.processos_na_caixa()
        por_num = {v["Processo"]: v for v in todas}
        self.assertEqual((por_num[self.p_alta]["_prio"], por_num[self.p_media]["_prio"], por_num[self.p_baixa]["_prio"]),
                         ("alta", "média", "baixa"))
        self.assertEqual([v["Processo"] for v in R.filtrar_caixa(todas, "@alta")[0]], [self.p_alta])
        self.assertEqual([v["Processo"] for v in R.filtrar_caixa(todas, "@media")[0]], [self.p_media])
        self.assertEqual([v["Processo"] for v in R.filtrar_caixa(todas, "@baixa")[0]], [self.p_baixa])
        # Ordenação sem _ordem_caixa: alta -> média -> baixa
        self.assertEqual([v["Processo"] for v in todas], [self.p_alta, self.p_media, self.p_baixa])

        # Painel
        with patch.object(PD, "_serie", return_value=[]), patch.object(PD, "_afastamentos", return_value=[]):
            painel = PD.unidade("GEREST", False, datetime(2026, 12, 4, 12))
        self.assertEqual([x["processo"] for x in painel["prioritarios"]], [self.p_alta])

        # Planilha
        with patch("sei_busca.atualizar_indice", return_value={}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sei_planilha.main(argv=[]), 0)
        wb = openpyxl.load_workbook(sei_planilha.localizar_planilha(self.dia, "GEREST"))
        try:
            linhas = list(wb["Caixa"].values)
            idx_p, idx_pr = linhas[0].index("Processo"), linhas[0].index("Prioridade")
            mapa_pl = {l[idx_p]: l[idx_pr] for l in linhas[1:] if l[idx_p]}
            self.assertEqual(mapa_pl, {self.p_alta: "alta", self.p_media: "média", self.p_baixa: "baixa"})
        finally:
            wb.close()

        # Rotinas (_candidatos_da_unidade): p_alta na fila antes de p_media e p_baixa
        with patch.object(N, "CLASSES_PROFUNDA_AUTO", ("Diligência de órgão de controle", "Outros")), \
                patch.object(RT, "correcoes_pendentes", return_value=set()), \
                patch.object(RT, "ler_profundas", return_value={}), \
                patch.object(RT.AN, "ler_interrompidas", return_value=set()), \
                patch.object(RT, "pastas_recentes", return_value={}), \
                patch.object(RT, "estado_parcial", return_value=""):
            fila = RT._candidatos_da_unidade()
        self.assertEqual(fila, [self.p_alta, self.p_media, self.p_baixa])

        # sei_relatorio.ler_tudo
        passagens, _, _, _ = sei_relatorio.ler_tudo()
        prios_rel = {p["numero"]: p["prioridade"] for p in passagens}
        self.assertEqual(prios_rel, {self.p_alta: "alta", self.p_media: "média", self.p_baixa: "baixa"})

        # sei_relatorio_diario.dados
        ini = datetime(2026, 12, 1, 0, 0)
        fim = datetime(2026, 12, 4, 23, 0)
        diario = sei_relatorio_diario.dados(
            {"corte": ini, "processos": set(), "de": 3, "erros": 0, "modos": {}},
            {"corte": fim, "processos": {self.p_alta, self.p_media, self.p_baixa}, "de": 3, "erros": 0, "modos": {}},
            caixa=todas,
        )
        prios_d = {c["numero"]: c["prioridade"] for c in diario["chegadas"]}
        self.assertEqual(prios_d, {self.p_alta: "alta", self.p_media: "média", self.p_baixa: "baixa"})

        # _comparar_espelho
        reg_m = {"dias_na_unidade": 600}
        comp = AN._comparar_espelho(self.p_media, {"classificacao": "Outros", "prioridade": "alta",
                                                   "pedido": "A PGM reitera o pedido."},
                                    {"classificacao": "Outros", "prioridade": "baixa", "prioridade_motivo": "normal"},
                                    10, reg=reg_m)
        self.assertIn("Prioridade: alta → média", comp)

    def test_sei_painel_nao_importa_jasei_nem_sei_bot(self):
        code = (
            "import sys, sei_painel, sei_resumo; "
            "sei_resumo.prioridade_efetiva({'prioridade_motivo': 'normal', "
            "'prazo_externo': {'prazo': '2026-12-28'}}, {'dias_na_unidade': 10}); "
            "assert 'jasei' not in sys.modules and 'sei_bot' not in sys.modules"
        )
        r = subprocess.run([sys.executable, "-c", code], cwd=str(RAIZ), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class ManualEPerfisTests(unittest.TestCase):
    def test_claude_md_e_perfil_gercon_atualizados(self):
        manual = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn("Os dias na unidade **não** definem a prioridade", manual)
        for campo in ("mp_prazo", "multa_diaria", "decisao_prazo", "controle_prazo",
                      "cobranca", "licitacao_prazo", "prazo_proximo", "externo_sem_prazo", "normal",
                      "prioridade_motivo", "prazo_externo"):
            self.assertIn(campo, manual)
        perfil = (RAIZ / "unidades" / "GERCON" / "perfil.md").read_text(encoding="utf-8")
        self.assertIn("## Prioridade", perfil)
        self.assertIn("licitacao_prazo", perfil)
        self.assertIn("500+", perfil)
        self.assertNotIn("não tornam a prioridade alta", perfil)


if __name__ == "__main__":
    unittest.main()


class PrioridadeAnaliseAntigaTests(unittest.TestCase):
    """11/12/2026: análise antiga (sem prioridade_motivo) gravada como alta não fica alta às cegas."""

    def test_reclassifica_pelas_evidencias(self):
        import sei_resumo as SR
        reg = {"dias_na_unidade": 100}
        cobranca = {"prioridade": "alta", "pedido": "A PGM reitera pela 3ª vez o Ofício 12/2026."}
        externo = {"prioridade": "alta", "pedido": "Interessado: Ministério Público pede informações."}
        nada = {"prioridade": "alta", "pedido": "Chefia: elaborar projeto de drenagem. Sem resposta ao requerente."}
        self.assertEqual(SR.prioridade_efetiva(cobranca, reg)[0], "alta")
        self.assertEqual(SR.prioridade_efetiva(externo, reg)[0], "média")
        self.assertIn(SR.prioridade_efetiva(nada, reg)[0], ("baixa", "média"))
        self.assertNotEqual(SR.prioridade_efetiva(nada, reg)[0], "alta")
