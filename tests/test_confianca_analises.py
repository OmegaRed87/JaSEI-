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

    def test_inscricao_ordena_todas_as_triagens_sem_reler_analise(self):
        pastas = []
        frequencia = ["normal"] * 24 + ["cobranca", "mp_prazo", "normal", "normal"]
        for n, motivo in enumerate(frequencia, 1):
            pasta = self.raiz / str(n)
            pasta.mkdir()
            dados = {"numero": f"26.18.{n:09d}-1", "dias_na_unidade": n}
            if n == 28:
                dados["nao_visualizado"] = True
            (pasta / "dados.json").write_text(json.dumps(dados))
            analise = {"profundidade": "triagem" if n != 27 else "completa", "prioridade_motivo": motivo}
            (pasta / "analise.json").write_text(json.dumps(analise))
            pastas.append(pasta)

        ja_inscrita = "26.18.000000001-1"
        AN.guardar_para_a_noite([ja_inscrita])
        esperadas = [f"26.18.{n:09d}-1" for n in range(26, 1, -1)]
        with (patch.object(AN.N, "modulo_resumo", return_value=R),
              patch.object(R, "pastas_da_caixa", return_value=pastas),
              patch.object(AN, "ler_json_objeto", wraps=AN.ler_json_objeto) as ler):
            self.assertEqual(AN.inscrever_triagens_antigas(), esperadas)
            self.assertEqual(sum(c.args[0].name == "analise.json" for c in ler.call_args_list), 26)
            self.assertEqual(list(AN.ler_fila_da_noite()), [ja_inscrita, esperadas[0]])
            self.assertEqual(list(AN.ler_triagens_antigas()), esperadas[1:])
            self.assertEqual(AN.inscrever_triagens_antigas(), [])

    def test_inscricao_so_na_rotina_noturna_e_falha_nao_interrompe(self):
        with (patch.object(AN, "inscrever_triagens_antigas", side_effect=OSError("teste")) as inscrever,
              patch.object(AN, "_classificar_fila_da_noite", return_value=({}, [])) as classificar,
              patch("builtins.print") as imprimir):
            AN.analisar_fila_da_noite(recuperacao_diurna=True)
            inscrever.assert_not_called()
            AN.analisar_fila_da_noite()
            inscrever.assert_called_once_with(com_chave=True, ordenar=False)
            imprimir.assert_called_once()
            self.assertEqual(classificar.call_count, 2)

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
        from tests.dados_analise import cartao
        a = cartao(confianca="alta — pedido lido", pendencias=["Exigir documento"])
        self.arq.write_text(json.dumps(a), encoding="utf-8")
        AN._gravar_correcao_do_processo(self.pasta, "Corrigir destino", "Servidor")
        marca = RD.pendencias_da_analise(self.pasta, "26180000000011")[2]
        revisao = {"itens": [{"status": "descartada", "texto": "Exigir documento"}],
                   "numero": "26180000000011", "unidade": RD.sei_unidades.ativa(),
                   "cartao_id": "abc", "pendencias_hash": marca}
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
        self.assertEqual(R.leitura_de({"profundidade": "triagem"}), "análise geral pendente")
        self.assertEqual(R.leitura_de({"confianca": "baixa — triagem"}), "análise geral pendente")
        self.assertEqual(R.leitura_de({"profundidade": "minuciosa parcial"}), "parcial")
        self.assertEqual(R.leitura_de({"profundidade": "completa",
                                      "cobertura": {"pranchas_total": 2, "pranchas_conferidas": 1}}), "parcial")
        self.assertEqual(R.leitura_de({"profundidade": "completa", "confianca": "alta — confirmou a triagem"}), "completa")
        self.assertEqual(R.leitura_de(None), "")
