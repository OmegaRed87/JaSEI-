import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import sei_bot
import sei_resumo as R
import sei_unidades

AN, RD = sei_bot.AN, sei_bot.RD


class ConfiancaAnalisesTests(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pasta = self.raiz / "26.18.000000001-1"
        self.pasta.mkdir()
        self.arq = self.pasta / "analise.json"
        self.enterContext(patch.object(sei_unidades, "raiz", return_value=self.raiz))

    def test_inscricao_filtra_ordena_e_limita(self):
        def item(n, dias=30, **extras):
            return {"Processo": str(n), "_dias": dias, **extras}

        caixa = [item(1, dias=100), item(2, dias=20), item(3, dias=40),
                 item(4, dias=200), item(5, _nao_vis=True), item(6, _erro=True),
                 item(7, _fora_comp="outra unidade"), item(8, dias=200), item(9, dias=300)]
        triagens = {"1": {"prioridade_motivo": "cobranca"}, "2": {"prioridade_motivo": "mp_prazo"},
                    "3": {"prioridade_motivo": "decisao_prazo", "prazo_externo": {"prazo": "2026-12-13"}}}
        with (patch.object(AN.N, "modulo_resumo", return_value=R),
              patch.object(R, "processos_na_caixa", return_value=caixa),
              patch.object(AN, "ler_fila_da_noite", return_value={"8": "já inscrita"}),
              patch.object(AN, "pendentes_da_noite", return_value={}),
              patch.object(AN, "so_triagem", side_effect=lambda n: n != "9") as triagem,
              patch.object(AN, "_ler_analise_do_processo", side_effect=lambda n: triagens.get(n, {})),
              patch.object(AN, "guardar_para_a_noite") as guardar):
            self.assertEqual(AN.inscrever_triagens_antigas(3), ["3", "2", "1"])
            guardar.assert_called_once_with(["3", "2", "1"])
            self.assertEqual([c.args[0] for c in triagem.call_args_list], ["1", "2", "3", "4", "9"])

    def test_inscricao_respeita_vagas_e_numero_formatado(self):
        caixa = [{"Processo": "26.18.000000008-8", "_prio": "alta", "_dias": 9, "_prazo": None},
                 {"Processo": "26.18.000000009-9", "_prio": "alta", "_dias": 5, "_prazo": None},
                 {"Processo": "26.18.000000010-1", "_prio": "baixa", "_dias": 1, "_prazo": None}]
        with (patch.object(AN.N, "modulo_resumo", return_value=R),
              patch.object(R, "processos_na_caixa", return_value=caixa),
              patch.object(AN, "ler_fila_da_noite", return_value={"26.18.000000008-8": "já inscrita"}),
              patch.object(AN, "pendentes_da_noite", return_value={"26.18.000000008-8": "x"}),
              patch.object(AN, "so_triagem", return_value=True),
              patch.object(AN, "guardar_para_a_noite") as guardar):
            self.assertEqual(AN.inscrever_triagens_antigas(2), ["26.18.000000009-9"])   # 1 vaga; o 8 já está na fila
            guardar.assert_called_once_with(["26.18.000000009-9"])
        with (patch.object(AN, "pendentes_da_noite", return_value={"a": 1, "b": 2}),
              patch.object(AN, "guardar_para_a_noite") as guardar):
            self.assertEqual(AN.inscrever_triagens_antigas(2), [])
            guardar.assert_not_called()

    def test_estoque_de_triagens_no_painel(self):
        caixa = [{"Processo": "1"}, {"Processo": "2"}, {"Processo": "3", "_erro": True}, {"Processo": "4"}]
        with (patch.object(AN.N, "modulo_resumo", return_value=R),
              patch.object(R, "processos_na_caixa", return_value=caixa),
              patch.object(AN, "ler_fila_da_noite", return_value={"1": "x"}),
              patch.object(AN, "so_triagem", side_effect=lambda n: n != "4")):
            self.assertEqual(AN._estoque_triagens(), " · estoque: 1 triagem antiga fora da fila")
            with patch.object(AN, "so_triagem", return_value=False):
                self.assertEqual(AN._estoque_triagens(), "")
        with patch.object(AN, "triagens_antigas_fora_da_fila", side_effect=OSError("caixa")):
            self.assertEqual(AN._estoque_triagens(), "")      # falha na contagem não derruba o painel

    def test_inscricao_so_na_rotina_noturna_e_falha_nao_interrompe(self):
        with (patch.object(AN, "inscrever_triagens_antigas", side_effect=OSError("teste")) as inscrever,
              patch.object(AN, "pendentes_da_noite", return_value={}) as pendentes,
              patch("builtins.print") as imprimir):
            AN.analisar_fila_da_noite(recuperacao_diurna=True)
            inscrever.assert_not_called()
            AN.analisar_fila_da_noite()
            inscrever.assert_called_once_with()
            imprimir.assert_called_once()
            self.assertEqual(pendentes.call_count, 2)

    def test_trava_triagem_e_leituras_faltantes(self):
        a = {"profundidade": "Triagem inicial", "confianca": "media: motivo original"}
        self.assertEqual(AN.travar_confianca(a), "triagem")
        self.assertEqual(a["confianca"], "baixa — triagem; motivo original")
        self.assertEqual(AN.travar_confianca(a), "")

        for motivo, extra in [
            ("O SEI NÃO ABRIU a folha", {}),
            ("Pedido ILEGÍVEL", {}),
            ("Pedido lido", {"cobertura": {"nao_lidos": [{"documento": "Folha 2", "motivo": "indisponível: ilegível"}]}}),
        ]:
            with self.subTest(motivo=motivo):
                a = {"profundidade": "minuciosa", "confianca": f"Alta - {motivo}", **extra}
                trava = AN.travar_confianca(a)
                self.assertTrue(trava)
                self.assertEqual(a["confianca"], f"média — {motivo} (rebaixada: {trava})")

        a = {"profundidade": "completa", "confianca": "alta — pedido lido"}
        self.assertEqual(AN.travar_confianca(a), "")
        self.assertEqual(a["confianca"], "alta — pedido lido")

    def test_carimbo_grava_historico_depois_de_mover_leituras(self):
        a = {"confianca": "alta", "pendencias": ["Ler o Despacho 572"], "profundidade": "completa",
             "modelo": "sonnet", "unidade": "GERCON"}
        self.arq.write_text(json.dumps(a), encoding="utf-8")
        with (patch.object(AN.R, "avisar_pessoal_da_analise"), patch.object(AN, "aprender_exigencias")):
            AN.carimbar_arquivo(self.arq, modelo_se_faltar=True, profunda=False)
            gravada = R.ler_json(self.arq)
            AN.carimbar_arquivo(self.arq, modelo_se_faltar=True, profunda=False)

        linhas = (self.raiz / "estado" / "_confianca_historico.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(linhas), 2)
        self.assertEqual(gravada["pendencias"], [])
        self.assertEqual(json.loads(linhas[0]), {
            "numero": "26180000000011", "unidade": "GERCON", "em": gravada["analisado_em"],
            "profundidade": "completa", "nivel": "média", "modelo": "sonnet",
            "travada": "a própria análise cita leitura que faltou",
        })
        self.assertEqual(json.loads(linhas[1])["travada"], "")

    def test_correcao_registra_analise_anterior_nos_dois_caminhos(self):
        arq = self.pasta / "correcao.json"
        AN._gravar_correcao_do_processo(self.pasta, "Sem análise", "Servidor")
        self.arq.write_text(json.dumps({"confianca": "alta — pedido lido", "profundidade": "completa"}), encoding="utf-8")
        AN._gravar_correcao_do_processo(self.pasta, "Corrigir destino", "Servidor")
        revisao = {"itens": [{"status": "descartada", "texto": "Exigir documento"}]}
        with (patch.object(RD, "ler_revisao", return_value=revisao), patch.object(RD, "gravar_revisao"),
              patch.object(RD, "oferecer_peca"), patch.object(AN, "pasta_do_processo", return_value=self.pasta),
              patch.object(RD.US, "nome_de", return_value="Servidor"), patch.object(RD.N, "enviar"),
              patch.object(RD.PN, "ler_modelos", return_value=[])):
            RD.fechar_revisao("26180000000011")
        sem_analise, direta, revisada = R.ler_json(arq)
        self.assertNotIn("confianca_antes", sem_analise)
        self.assertNotIn("profundidade_antes", sem_analise)
        for item in (direta, revisada):
            self.assertEqual(item["confianca_antes"], "alta — pedido lido")
            self.assertEqual(item["profundidade_antes"], "completa")

    def test_leitura_na_caixa_e_no_cartao(self):
        numero = self.pasta.name
        a = {"profundidade": "completa", "confianca": "baixa — documento não foi lido"}
        reg = {"numero": numero, "em_caixa": True}
        (self.pasta / "dados.json").write_text(json.dumps(reg), encoding="utf-8")
        self.arq.write_text(json.dumps(a), encoding="utf-8")
        with (patch.object(R, "pastas_da_caixa", return_value=[self.pasta]),
              patch.object(R, "carregar", return_value=(self.pasta, reg, a, ""))):
            v, = R.processos_na_caixa()
            cartao = R.cartao_processo(numero)["texto"]
        self.assertEqual(v["_leitura"], "parcial")
        self.assertIn("🎯 Confiança da análise: 🔴⚪⚪ baixa\n📖 Leitura: parcial", R.linha_da_lista(v))
        self.assertIn("Confiança baixa: confira antes de usar</i>\n📖 Leitura: parcial", cartao)
        self.assertEqual(R.leitura_de({"profundidade": "triagem"}), "só a triagem")
        self.assertEqual(R.leitura_de({"confianca": "baixa — triagem"}), "só a triagem")
        self.assertEqual(R.leitura_de({"profundidade": "minuciosa parcial"}), "parcial")
        self.assertEqual(R.leitura_de({"profundidade": "completa",
                                      "cobertura": {"pranchas_total": 2, "pranchas_conferidas": 1}}), "parcial")
        self.assertEqual(R.leitura_de({"profundidade": "completa", "confianca": "alta — confirmou a triagem"}), "completa")
        self.assertEqual(R.leitura_de(None), "")
