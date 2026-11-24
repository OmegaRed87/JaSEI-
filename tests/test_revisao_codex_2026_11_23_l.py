import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook

import sei_calculos
import sei_unidades
from jasei import analise as AN, rotinas as RT

NUMERO = "26.18.000000001-1"
RAIZ = Path(__file__).resolve().parents[1]


def gravar(pasta, nome, dados):
    arq = pasta / nome
    arq.write_text(json.dumps(dados), encoding="utf-8")
    return arq


class Revisao17(unittest.TestCase):
    def test_a1_instrucao_e_manual_autorizam_registro_de_pranchas(self):
        manual = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
        with (sei_unidades.usar("GERCON"),
              patch.object(AN, "aviso_roteiro", return_value=""),
              patch.object(AN, "aviso_injecao", return_value=""),
              patch.object(AN, "e_empreendimento", return_value=False)):
            for comando, arg in (
                ("pre-parecer.md", f"{NUMERO} minutas/preparecer.json"),
                ("orcar-projeto.md", "projeto/sugestoes_pedido.json projeto/sugestoes.json"),
            ):
                with self.subTest(comando=comando):
                    pedido = AN.instrucao_de(comando, arg).split("a pedido do robô do Telegram.")[-1]
                    for texto in (pedido, manual):
                        self.assertIn("`pranchas_conferidas.md`", texto)
                        self.assertIn(".claude/regras/pranchas.md", texto)
                        self.assertIn("pasta do processo", texto)
                        self.assertIn("pasta do trabalho do orçamento", texto)

    def test_a2_rapida_gercon_reaproveita_demanda_conferida(self):
        with (sei_unidades.usar("GERCON"),
              patch.object(AN, "pasta_do_processo", return_value=None),
              patch.object(AN, "aviso_roteiro", return_value=""),
              patch.object(AN, "aviso_injecao", return_value="")):
            perfil = Path(AN.argumentos_perfil_claude()[-1]).read_text(encoding="utf-8")
            pedido = AN.instrucao_de("atualizar-analise.md", NUMERO)
        self.assertIn("só os documentos que não constavam na análise anterior", pedido)
        self.assertIn("reaproveite a demanda já conferida", perfil)
        self.assertIn("só reabra a instrução original se o documento novo mudar o objeto ou o escopo", perfil)
        self.assertNotIn("O primeiro passo dele vale em toda análise", perfil)

    def test_b1_minuciosa_parcial_atualiza_so_o_par_da_entrada_vigente(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            gravar(pasta, "dados.json", {"documentos": [
                {"nome": "Memorial", "ordem": 1, "tipo": "externo", "id": "100001"},
                {"nome": "Despacho", "ordem": 2, "tipo": "interno", "id": "100002"},
            ]})
            anterior = {"abrangencia_pranchas": "integral", "pranchas": [],
                        "pavimento": [{"via": "Via sintética", "cbr_subleito": 20}]}
            entrada = gravar(pasta, "calculos_entrada.json", anterior)
            sei_calculos.rodar(entrada)
            arq_json = pasta / "conferencia_calculos.json"
            arq_xlsx = pasta / "conferencia_calculos.xlsx"
            planilha_anterior = arq_xlsx.read_bytes()
            analise = gravar(pasta, "analise.json", {"pedido": "Conferir pavimento", "profundidade": "completa"})

            def extrair(*args, **kwargs):
                gravar(pasta, entrada.name, {
                    **anterior, "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}],
                })
                gravar(pasta, analise.name, {
                    "pedido": "Conferir pavimento", "profundidade": "minuciosa",
                    "cobertura": {"documentos_total": 2, "documentos_lidos": 1,
                                  "pranchas_total": 0, "pranchas_conferidas": 0,
                                  "nao_lidos": [{"documento": "Despacho", "motivo": "Leitura pendente"}]},
                })
                return 0, ""

            with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                  patch.object(AN, "achar_claude", return_value="simulado"),
                  patch.object(AN, "instrucao_de", return_value="simulada"),
                  patch.object(AN, "rodar_claude", side_effect=extrair),
                  patch.object(AN.N, "tarefa", SimpleNamespace(nome="", parar=False)),
                  patch.object(RT, "arq_parcial", return_value=pasta / "parcial.json"),
                  patch.object(AN.CM, "_filtrar", return_value=[]),
                  patch.object(AN.N, "enviar") as enviar,
                  patch.object(AN.N, "enviar_arquivo") as anexar,
                  patch.object(AN, "tarefa_claude") as nova_tarefa):
                self.assertEqual(AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md",
                                                            manual=True), (False, "parcial"))
                antes = analise.read_bytes()
                self.assertEqual(json.loads(antes)["profundidade"], "minuciosa parcial")
                self.assertTrue(AN.cobertura_integral_vigente(pasta))
                # Datas distintas mesmo em um sistema de arquivos com resolução de um segundo.
                antigo = entrada.stat().st_mtime_ns - 1_000_000_000
                for arquivo in (arq_json, arq_xlsx):
                    os.utime(arquivo, ns=(antigo, antigo))
                AN.conferir_calculos(NUMERO)
                nova_tarefa.assert_not_called()
                self.assertIn("2 a verificar", enviar.call_args.args[0])
                self.assertIn("substituir pelo menos 1,00 m", enviar.call_args.args[0])
                anexar.assert_called_once()
                self.assertEqual(anexar.call_args.args[0], arq_xlsx)
                self.assertNotEqual(arq_xlsx.read_bytes(), planilha_anterior)
                with arq_xlsx.open("rb") as arquivo:
                    wb = load_workbook(arquivo, read_only=True)
                    try:
                        self.assertTrue(any("substituir pelo menos 1,00 m" in str(linha) for linha in wb["Resumo"].values))
                    finally:
                        wb.close()
                self.assertEqual(analise.read_bytes(), antes)

    def test_b1_regenera_par_ao_encontrar_versao_antiga_em_qualquer_saida(self):
        for desatualizado in ("json", "xlsx"):
            with self.subTest(desatualizado=desatualizado), TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                entrada = gravar(pasta, "calculos_entrada.json", {"abrangencia_pranchas": "integral", "pranchas": []})
                sei_calculos.rodar(entrada)
                arq_json = pasta / "conferencia_calculos.json"
                arq_xlsx = pasta / "conferencia_calculos.xlsx"
                if desatualizado == "json":
                    conf = json.loads(arq_json.read_bytes())
                    gravar(pasta, arq_json.name, {**conf, "versao": "antiga"})
                else:
                    wb = load_workbook(arq_xlsx)
                    try:
                        wb["Resumo"]["B1"] = "versão antiga"
                        wb.save(arq_xlsx)
                    finally:
                        wb.close()
                with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                      patch.object(AN, "modulo_calculos", return_value=sei_calculos),
                      patch.object(sei_calculos, "rodar", wraps=sei_calculos.rodar) as rodar,
                      patch.object(AN, "enviar_conferencia") as enviar,
                      patch.object(AN, "tarefa_claude") as nova_tarefa):
                    AN.conferir_calculos(NUMERO)
                    rodar.assert_called_once()
                    enviar.assert_called_once_with(NUMERO, pasta)
                    nova_tarefa.assert_not_called()
                self.assertEqual(json.loads(arq_json.read_bytes())["versao"], sei_calculos.VERSAO)
                wb = load_workbook(arq_xlsx, read_only=True)
                try:
                    self.assertEqual(wb["Resumo"]["B1"].value, f"versão {sei_calculos.VERSAO}")
                finally:
                    wb.close()
