"""Casos sintéticos de reaproveitamento, atribuição e versões das análises."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import sei_caixa as C
import sei_painel_dados as painel
import sei_planilha as planilha
import sei_resumo as R
import sei_unidades as U


NUM = "26.18.000000001-0"
SLUG = "26_18_000000001-0"
ANTIGO = "2026-12-17T10:00"
NOVO = "2026-12-18T10:00"
AND = {"descricao": "Processo atribuído para m111", "usuario": "m999",
       "unidade": "SEINFRA/GEREST", "data": "17/12/2026 09:30"}


def gravar(arq, dados):
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_text(json.dumps(dados), encoding="utf-8")


class RegistroAtual(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for modulo in (U, C, R):
            self.enterContext(patch.object(modulo, "BASE", self.base))
        self.enterContext(U.usar("GEREST"))
        self.enterContext(patch("sei_busca.atualizar_indice", return_value={}))
        self.enterContext(patch.object(R, "chaves_da_pasta", return_value=[]))
        self.ant = self.base / "caixa" / "2026-12-17" / SLUG
        self.nova = self.base / "caixa" / "2026-12-18" / SLUG
        self.estado = self.base / "estado" / (SLUG + ".json")
        self.dados = {"numero": NUM, "em_caixa": True, "coletado_em": ANTIGO, "houve_andamento": True,
                      "atribuido_a": "m111", "andamentos": [AND], "documentos": [],
                      "marcadores": ["Anterior"], "especificacao": "Primeiro assunto",
                      "atribuicao": {"atribuido_a": "Pessoa Antiga (m111)", "atribuido_por": "m999",
                                     "atribuido_desde": "17/12/2026 09:30"}}
        self.analise = {"pedido": "Pedido primeiro", "classificacao": "Anterior", "prioridade_motivo": "mp_prazo"}
        gravar(self.ant / "dados.json", self.dados)
        gravar(self.ant / "analise.json", self.analise)
        gravar(self.estado, {"numero": NUM, "pasta": str(self.ant), "pasta_lista": str(self.nova), "em_caixa": True})
        self.nova.mkdir(parents=True)
        (self.nova.parent / "_indice.tsv").write_text("Processo\n", encoding="utf-8")

    def conferir(self, matricula, nome):
        pasta, reg, a, origem = R.carregar(NUM)
        v, = R._processos_na_caixa()
        self.assertEqual(v["Atribuído a"], R.valores_das_colunas(reg, a, origem)["Atribuído a"])
        self.assertEqual(R.atribuido(v), nome)
        for m in ("m111", "m222"):
            meus, _ = R.filtrar_caixa([v], "@meus", {"matricula": m.upper()})
            self.assertEqual(bool(meus), m == matricula)
        cartao = R.cartao_processo(NUM)["texto"]
        self.assertIn("Atribuído a " + nome if nome else "Sem atribuição", cartao)
        self.assertIn(a["pedido"], cartao)
        self.assertEqual(v["_pedido"], a["pedido"])
        self.assertEqual(v["Classificação"], a["classificacao"])
        self.assertEqual(v["_andamento"], bool(reg["houve_andamento"]))
        self.assertEqual(v["_prio"], R.prioridade_de(a, reg))
        with patch.object(R, "processos_na_caixa", return_value=[v]):
            item, = painel.unidade("GEREST", True)["prioritarios"]
            self.assertEqual(item["responsavel"], nome)
            self.assertNotIn("responsavel", painel.unidade("GEREST", False)["prioritarios"][0])
        return pasta, reg, v

    def test_reaproveitamento_inclui_analise_mais_nova_e_troca_de_responsavel(self):
        gravar(self.nova / "dados.json", {**self.dados, "atribuido_a": "m222", "houve_andamento": False,
                                          "listado_em": NOVO, "especificacao": "Atualizado"})
        gravar(self.nova / "analise.json", {**self.analise, "pedido": "Pedido novo", "classificacao": "Nova"})
        pasta, reg, v = self.conferir("m222", "m222")
        self.assertEqual((pasta, reg["coletado_em"]), (self.nova, ANTIGO))
        self.assertEqual(reg["_origens"]["atribuido_a"]["em"], NOVO)
        self.assertEqual(reg["_origens"]["documentos"]["em"], ANTIGO)
        self.assertEqual((v["Classificação"], v["_espec"], v["_andamento"]), ("Nova", "Atualizado", False))
        self.assertFalse(v["Atribuído desde"] or v["Atribuído por"])

    def test_remocao_vence_historico_e_distribuicao_antiga(self):
        gravar(R.arquivo_distribuicao(NUM), {"atribuicao_aplicada": {"valor": "m111", "em": ANTIGO}})
        reg = {**self.dados, "atribuido_a": "", "marcadores": [], "houve_andamento": False}
        gravar(self.nova / "dados.json", reg)
        _, dados, _ = self.conferir("", "")
        self.assertEqual(dados["marcadores"], [])
        C.analisar_atribuicao(reg, "SEINFRA/GEREST")
        self.assertEqual(reg["atribuicao"]["atribuido_a"], "")
        self.assertIn("m111", reg["atribuicao"]["historico"])
        del reg["atribuido_a"]
        C.analisar_atribuicao(reg, "SEINFRA/GEREST")
        self.assertEqual(reg["atribuicao"]["atribuido_a"], "m111")

    def test_listagem_com_falha_atualiza_so_campos_presentes(self):
        reg = {"numero": NUM, "coletado_em": NOVO, "observacao": "Erro na coleta: demora", "marcadores": []}
        gravar(self.nova / "dados.json", reg)
        pasta, _, v = self.conferir("m111", "Pessoa Antiga")
        self.assertEqual(pasta, self.ant)
        self.assertTrue(v["_erro"])
        self.assertFalse(v["_andamento"])
        gravar(self.nova / "dados.json", {**reg, "atribuido_a": ""})
        self.conferir("", "")
        gravar(R.arquivo_distribuicao(NUM), {"atribuicao_aplicada": {"valor": "m222", "em": NOVO + ":01"}})
        self.conferir("m222", "m222")

    def test_novo_andamento_anterior_e_saida_confirmada(self):
        gravar(self.nova / "dados.json", {**self.dados, "coletado_em": NOVO, "houve_andamento": True})
        for arquivo in ("analise.json", "analise_anterior.json"):
            gravar(self.nova / arquivo, self.analise)
        _, _, linha = self.conferir("m111", "Pessoa Antiga")
        self.assertFalse(R.tem_analise(self.nova))
        self.assertTrue(linha["_anterior"])
        self.assertIn("Análise anterior", R.linha_da_lista(linha))
        self.assertIn("novidades ainda não analisadas", R.cartao_processo(NUM)["texto"])
        gravar(self.nova / "analise.json", {**self.analise, "analisado_em": NOVO})
        self.assertTrue(R.tem_analise(self.nova))
        gravar(self.estado, {**R.ler_json(self.estado), "em_caixa": False, "saida": {"data": NOVO}})
        self.assertEqual(R._processos_na_caixa(), [])
        self.assertFalse(R.carregar(NUM)[1]["em_caixa"])

    def test_nao_visualizado_nao_recupera_conteudo_ou_atribuicao_antigos(self):
        gravar(self.nova / "dados.json", {"numero": NUM, "em_caixa": True, "nao_visualizado": True})
        self.assertEqual(R.carregar(NUM)[2], {})
        v, = R._processos_na_caixa()
        self.assertTrue(v["_nao_vis"])
        self.assertFalse(v["_resp"] or R.atribuido_a_mim(v, {"matricula": "m111"}))

    def test_nao_importa_pasta_da_outra_unidade(self):
        outra = U.raiz("GERCON") / "caixa" / "2026-12-18" / SLUG
        gravar(outra / "dados.json", {**self.dados, "atribuido_a": "m222"})
        gravar(self.estado, {**R.ler_json(self.estado), "pasta_lista": str(outra)})
        self.conferir("m111", "Pessoa Antiga")

    def test_gestao_manual_preservada(self):
        gravar(self.base / "estado" / "_gestao.json", {R.so_digitos(NUM): {"responsavel": "Escolha manual"}})
        v, = R._processos_na_caixa()
        self.assertEqual(v["_resp"], "Escolha manual")
        self.assertTrue(R.atribuido_a_mim(v, {"matricula": "m111"}))

    def test_arquivo_ilegivel_ou_vazio_nao_suprime_analise_anterior(self):
        gravar(self.nova / "dados.json", {**self.dados, "houve_andamento": False})
        for texto in ("{", "null", "[]", "{}", '{"pedido":" "}', '{"atribuicao_aplicada":{"valor":"m222"}}',
                      json.dumps({R.CAMPO_SERVIDORES_DONO: ["reservado"]})):
            with self.subTest(texto=texto):
                (self.nova / "analise.json").write_text(texto, encoding="utf-8")
                self.assertFalse(R.tem_analise(self.nova))
                self.assertEqual(R.carregar(NUM)[2], self.analise)
                self.assertEqual(planilha.analise_de(self.nova, self.nova.parent.name, "sem andamento")[0], self.analise)

    def test_pedido_ou_identidade_invalida_nao_dispensa_analise(self):
        for a in ({"pedido": []}, {"qualquer": True}, {"profundidade": "completa"},
                  {"pedido": "Vistoria", "unidade": "GERCON"}, {"pedido": "Vistoria", "numero": "1"}):
            gravar(self.ant / "analise.json", a)
            self.assertFalse(R.tem_analise(self.ant))

    def test_versao_de_texto_divergente_nao_conta_como_completa(self):
        docs = [{"id": 1, "versao_texto": "nova"}]
        gravar(self.ant / "dados.json", {**self.dados, "documentos": docs})
        gravar(self.ant / "analise.json", {**self.analise, "versoes_texto": {"1": "antiga"}})
        self.assertFalse(R.tem_analise(self.ant))
        self.assertEqual(R.leitura_de(R.carregar(NUM)[2]), "parcial")
        gravar(self.ant / "analise.json", {**self.analise, "versoes_texto": {"1": "nova"}})
        self.assertTrue(R.tem_analise(self.ant))


class OrdemDaColeta(unittest.TestCase):
    @staticmethod
    def itens(*numeros):
        return [{"numero": str(n), "coluna": "Recebidos"} for n in numeros]

    def test_reabre_quem_passou_a_frente_em_inversoes_ambiguas(self):
        antes = {"ordem": self.itens(1, 2, 3, 4, 5)}
        agora = self.itens(2, 3, 1, 4, 5)
        self.assertEqual(C.mudancas_na_ordem(agora, antes), ([], ["2", "3"], []))
        self.assertEqual(C.CORTE_ORDEM["Recebidos"]["iguais_ate_o_fim"], 2)
        self.assertEqual(C.mudancas_na_ordem(self.itens(5, 1, 2, 3, 4), antes), ([], ["5"], []))
        self.assertEqual(C.mudancas_na_ordem(self.itens(7, 2, 3, 4), antes), (["7"], [], ["1", "5"]))

    def test_mudanca_de_coluna_independe_da_posicao(self):
        antes = {"ordem": self.itens(1, 2, 3)}
        depois = self.itens(1, 2, 3)
        depois[1]["coluna"] = "Gerados"
        self.assertEqual(C.mudancas_na_ordem(depois, antes), ([], ["2"], []))

    def test_amostra_antiga_limitada_e_rotativa(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(U, "raiz", return_value=base))
        agora = datetime(2026, 12, 18, 12)
        itens = self.itens(*range(1, 10))
        itens[-1]["nao_visualizado"] = True
        for i, it in enumerate(itens, 1):
            gravar(base / "estado" / f"{i}.json", {"pasta": str(base / str(i)), "em_caixa": True,
                   "verificado_em": (agora - timedelta(days=i * 3)).isoformat()})
        self.assertEqual(C.antigos_para_conferir(itens, {"8"}, {"7"}, agora=agora), {"6", "5", "4"})
        gravar(base / "estado" / "6.json", {"pasta": "6", "verificado_em": agora.isoformat()})
        self.assertEqual(C.antigos_para_conferir(itens, {"8"}, {"7"}, agora=agora), {"5", "4", "3"})

    def test_erro_pendente_nao_e_descartado_pela_ordem(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(U, "raiz", return_value=base))
        dados = base / "caixa" / SLUG
        (dados / "documentos").mkdir(parents=True)
        gravar(dados / "dados.json", {"andamentos": [AND]})
        gravar(base / "estado" / f"{SLUG}.json", {"pasta": str(dados), "sem_coleta": "erro na coleta",
                                                   "verificado_em": datetime.now().isoformat()})
        self.assertIsNone(C.pular_pela_ordem(NUM))
        self.assertIsNone(C.pode_pular(NUM))
