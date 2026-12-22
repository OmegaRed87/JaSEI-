import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from openpyxl import load_workbook

from jasei import analise as AN
from dados_analise import cartao
import sei_calculos


RAIZ = Path(AN.__file__).resolve().parents[1]
NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, dados):
    arq = pasta / nome
    arq.write_text(json.dumps(dados), encoding="utf-8")
    return arq


class TestRevisao14(unittest.TestCase):
    def test_a1_imagem_dwg_tem_uma_regra_de_abertura(self):
        regra = (RAIZ / ".claude/regras/pranchas.md").read_text(encoding="utf-8")
        roteiro = (RAIZ / ".claude/roteiros/empreendimento_profunda.md").read_text(encoding="utf-8")
        passo1 = next(l for l in regra.splitlines() if l.startswith("1. "))
        passo2 = next(l for l in regra.splitlines() if l.startswith("2. "))
        cad = next(l for l in roteiro.splitlines() if "COM DWG lido" in l)
        self.assertNotIn("NNN_dwg_pN.png", passo1)
        self.assertIn("NNN_dwg_pN.png", passo2)
        self.assertIn("quando o PDF não der leitura ou quando a folha não existir em PDF", passo2)
        self.assertIn("item 2 de `.claude/regras/pranchas.md`", cad)
        self.assertIn("Uma prancha por vez, com registro imediato", regra)

    def test_b1_restaura_completa_e_calculos_e_exige_publicacao_nova(self):
        for codigo, publica, parar, aceita in (
            (-9, False, False, False), (-9, True, False, False),
            (0, False, False, False), (0, True, True, False), (0, True, False, True),
        ):
            with self.subTest(codigo=codigo, publica=publica, parar=parar), TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                anterior = {"profundidade": "completa", "pedido": "Pedido anterior", "pendencias": []}
                nova = cartao(pedido="Pedido atualizado")
                gravar(pasta, "dados.json", {"numero": NUMERO})
                analise = gravar(pasta, "analise.json", anterior)
                entrada = gravar(pasta, "calculos_entrada.json", {"pavimento": []})
                cache = pasta / "conferencia_calculos.xlsx"

                def executar(*args, **kwargs):
                    destino = AN.CLAUDE_PEDIDO.valor["pasta_saida"]
                    if publica:
                        gravar(destino, "analise.json", nova)
                    gravar(destino, entrada.name, {"pavimento": [{"via": "Via sintética", "cbr_subleito": 1}]})
                    (destino / cache.name).write_bytes(b"cache da tentativa")
                    self.assertEqual(json.loads(analise.read_text()), anterior)
                    return codigo, "saída simulada"

                with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                      patch.object(AN, "achar_claude", return_value="simulado"),
                      patch.object(AN, "instrucao_de", return_value="simulada"),
                      patch.object(AN, "rodar_claude", side_effect=executar),
                      AN.piloto.decisao_simulada(conta="conta1", modelo="sonnet"),
                      patch.object(AN, "carimbar_modelo"),
                      patch.object(AN, "aplicar_calculos") as aplicar,
                      patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, nome="", parar=parar))):
                    ok, _ = AN.analisar_processo_agora(NUMERO)
                self.assertEqual(ok, aceita)
                atual = json.loads(analise.read_text())
                if aceita:
                    self.assertEqual({k: atual[k] for k in nova}, nova)
                else:
                    self.assertEqual(atual, anterior)
                self.assertEqual(aplicar.call_count, int(aceita))
                if not aceita:
                    self.assertEqual(json.loads(entrada.read_text()), {"pavimento": []})
                    self.assertFalse(cache.exists())

    def test_b2_cache_legado_ou_limitado_pede_extracao_integral(self):
        for abrangencia in ({}, {"abrangencia_pranchas": "limitada"}):
            with self.subTest(abrangencia=abrangencia), TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                folha = {"documento": "Projeto (SEI 123456)", "folha": "1/2", "resultado": "confere"}
                entrada = gravar(pasta, "calculos_entrada.json", {"pranchas": [folha], **abrangencia})
                sei_calculos.rodar(entrada)
                with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                      patch.object(AN.N, "modulo_resumo",
                                   return_value=SimpleNamespace(formatar_numero=lambda _: NUMERO)),
                      patch.object(AN, "enviar_conferencia") as enviar,
                      patch.object(AN, "tarefa_claude") as extrair):
                    AN.conferir_calculos(NUMERO)
                self.assertTrue(extrair.called)
                self.assertEqual(extrair.call_args.args[3], "conferir-calculos.md")

    def test_b2_avulsa_publica_duas_folhas_e_so_reusa_coleta_vigente(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            coleta = gravar(pasta, "dados.json", {})
            folha = {"documento": "Projeto (SEI 123456)", "folha": "1/2", "resultado": "confere"}
            entrada = gravar(pasta, "calculos_entrada.json", {"pranchas": [folha]})
            sei_calculos.rodar(entrada)
            saida = {"processo": NUMERO, "abrangencia_pranchas": "integral", "pranchas": [folha]}

            def extrair(*args, **kwargs):      # IA devolve o conteúdo; o robô valida e grava
                return {entrada.name: json.dumps(saida), "pranchas_conferidas.md": "- folhas conferidas\n"}

            tarefa = MagicMock(parar=False)
            tarefa.ocupada.return_value = False
            with (
                patch.object(AN, 'pasta_do_processo', return_value=pasta),
                patch.object(AN, 'instrucao_de', return_value='simulada'),
                patch.object(AN, 'entradas_processo_avulso', return_value=[]),
                patch.object(AN, 'metadados_ia_avulsa', return_value={}),
                AN.piloto.decisao_simulada(conta='agy', modelo='neon'),
                patch.object(AN, 'executar_arquivos_avulsos', side_effect=extrair) as rodar,
                patch.object(AN.N, 'modulo_resumo', return_value=SimpleNamespace(formatar_numero=lambda _: NUMERO, ler_json=lambda _: {}, limitar_itens=lambda t, i, *a, **k: '\n'.join([t, *i]))),
                patch.object(AN.N, 'tarefa', tarefa),
                patch.object(AN.N, 'Painel'),
                patch.object(AN.N, 'em_thread', side_effect=lambda alvo, _entregar_tarefa=False: alvo()),
                patch.object(AN.N, 'enviar') as enviar,
                patch.object(AN.N, 'enviar_arquivo') as planilha,
                patch.object(AN.CM, '_filtrar', side_effect=lambda botoes: botoes),
            ):
                AN.conferir_calculos(NUMERO)
                enviar.assert_not_called()
                self.assertEqual(json.loads(entrada.read_text()), {"pranchas": [folha]})
                saida["pranchas"].append(dict(folha, folha="2/2", resultado="não verificada",
                                               observacao="Página indisponível na fonte"))
                AN.conferir_calculos(NUMERO)
                self.assertIn("1 de 2 folhas conferidas", enviar.call_args.args[0])
                self.assertIn("Página indisponível na fonte", enviar.call_args.args[0])
                wb = load_workbook(planilha.call_args.args[0], read_only=True)
                try:
                    linhas = list(wb["Pranchas"].values)
                    self.assertEqual(linhas[0][:4], ("Folhas registradas", 2, "Conferidas", 1))
                    self.assertEqual(linhas[-1][1], "2/2")
                finally:
                    wb.close()
                AN.conferir_calculos(NUMERO)
                self.assertEqual(rodar.call_count, 2)
                posterior = entrada.stat().st_mtime_ns + 1
                os.utime(coleta, ns=(posterior, posterior))
                AN.conferir_calculos(NUMERO)
                self.assertEqual(rodar.call_count, 3)

    def test_c1_sem_area_preserva_recobrimento_e_carga_rodoviaria(self):
        trecho = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 50,
                  "cota_terreno_mont": 102, "cota_terreno_jus": 101,
                  "cota_fundo_mont": 100.2, "cota_fundo_jus": 100,
                  "dn": 600, "q_proj_ls": 100}
        for local, status, carga in (
            ({}, "VERIFICAR", 70.7), ({"fora_da_via": False}, "VERIFICAR", 70.7),
            ({"fora_da_via": True}, "ALERTA", 15.9), ({"pv_jus": "PVEL"}, "ALERTA", 70.7),
        ):
            with self.subTest(local=local):
                res, _ = sei_calculos.conferir({"rede": [trecho | local]})
                secao = next(s for s in res["secoes"] if s["id"] == "rede")
                rec = next(i for i in secao["itens"] if i["texto"].startswith("Recobrimento estimado"))
                self.assertEqual(rec["status"], status)
                self.assertIn("0,34 m", rec["texto"])
                self.assertEqual(secao["tabela"][0]["Carga estimada (kN/m)"], carga)
