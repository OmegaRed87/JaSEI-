"""Regressões da 31ª revisão, com dados sintéticos."""
import ast
from datetime import datetime
import json
import os
import re
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest

import sei_calculos

RAIZ = Path.cwd()
AVISO = "faltam as áreas das seções para conferir o volume declarado"


class Revisao31Tests(unittest.TestCase):
    def test_a1_incremental_preserva_relacionados_confirmados(self):
        for nome in ("CLAUDE.md", ".claude/regras/incremental.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ / nome).read_text(encoding="utf-8")
                self.assertIn("Só pesquise novos relacionados no serviço minuciosa", texto)
                self.assertIn('Na rápida ou completa incremental, conserve em "relacionados" '
                              "os vínculos confirmados na análise anterior que continuam válidos", texto)
                self.assertNotIn('"relacionados" fica de fora', texto)

    def test_b1_segunda_coleta_do_dia_usa_analise_publicada_e_sua_coleta(self):
        # Executa apenas o bloco local de novidades e seus auxiliares, sem importar a coleta.
        fonte = RAIZ / "sei_caixa.py"
        arvore = ast.parse(fonte.read_text(encoding="utf-8"))
        coleta = next(n for n in arvore.body if isinstance(n, ast.AsyncFunctionDef)
                      and n.name == "coletar_processo")
        bloco = next(n for n in coleta.body if isinstance(n, ast.If)
                     and any(isinstance(x, ast.Constant) and x.value == "_novidades_analise"
                             for x in ast.walk(n)))
        auxiliares = [n for n in arvore.body if isinstance(n, ast.FunctionDef)
                      and n.name in {"extra_mais_recente", "copiar_extras", "novidades_da_analise",
                                     "chaves_andamentos", "data_da_analise"}]
        constantes = [n for n in arvore.body if isinstance(n, ast.Assign)
                      and ast.unparse(n.targets[0]) in {"EXTRAS_DA_ANALISE", "IGNORAR_ANDAMENTO"}]
        programa = compile(ast.Module(body=[*constantes, *auxiliares, bloco], type_ignores=[]),
                           str(fonte), "exec")

        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            ontem, hoje = [raiz / "caixa" / dia / "26_18_000000001_1"
                           for dia in ("2026-11-22", "2026-11-23")]
            andamentos = [{"data": "23/11/2026 09:00", "unidade": "TESTE", "descricao": "ART juntada"},
                          {"data": "23/11/2026 11:00", "unidade": "TESTE", "descricao": "Encaminhado"}]
            docs = [{"id": "1"}, {"id": "2"}]
            for pasta, dia, pendencias, lidos in (
                (ontem, 22, ["Falta ART."], []), (hoje, 23, [], docs[:1]),
            ):
                pasta.mkdir(parents=True)
                analise = pasta / "analise.json"
                analise.write_text(json.dumps({"analisado_em": f"2026-11-{dia} 10:00",
                                               "pendencias": pendencias}))
                # Simula uma cópia tardia de ontem, cujo mtime não é a data da análise.
                os.utime(analise, (200 - dia, 200 - dia))
                (pasta / "dados.json").write_text(json.dumps({
                    "coletado_em": f"2026-11-{dia}T09:30", "documentos": lidos,
                    "andamentos": andamentos[:1] if lidos else [],
                }))
            chaves = [f"{a['data']}|{a['unidade']}|{a['descricao']}" for a in andamentos]
            anterior = {"coletado_em": "2026-11-23T09:30", "chaves": chaves[:1]}
            reg = {}
            ambiente = dict(json=json, re=re, shutil=shutil, datetime=datetime, reg=reg,
                            sei_unidades=SimpleNamespace(raiz=lambda: raiz),
                            pasta_ant=hoje, pasta_proc=hoje, anterior=anterior,
                            chaves=chaves, docs=docs)
            publicado = (hoje / "analise.json").read_bytes()
            exec(programa, ambiente)
            self.assertEqual((hoje / "analise_anterior.json").read_bytes(), publicado)
            self.assertEqual((hoje / "analise.json").read_bytes(), publicado)
            self.assertEqual(reg["_novidades_analise"], {
                "desde": "2026-11-23T09:30", "andamentos": ["Encaminhado"],
                "ids_novos": ["2"], "ids_antes_nao_lidos": [],
            })

            # Se a base de hoje sumir, a ART também é novidade em relação à base de ontem.
            (hoje / "analise.json").unlink()
            exec(programa, ambiente)
            self.assertEqual(json.loads((hoje / "analise_anterior.json").read_text())["pendencias"],
                             ["Falta ART."])
            self.assertEqual(reg["_novidades_analise"], {
                "desde": "2026-11-22T09:30", "andamentos": ["ART juntada", "Encaminhado"],
                "ids_novos": ["1", "2"], "ids_antes_nao_lidos": [],
            })

    def test_c1_alerta_por_volume_declarado_sem_areas(self):
        estacas = [{"estaca": "0", "dist_m": 0, "cota_terreno": 100, "cota_greide": 101},
                   {"estaca": "1", "dist_m": 20, "cota_terreno": 101, "cota_greide": 102}]
        via = {"via": "Via fictícia", "estacas": estacas,
               "volume_corte_m3": 60, "volume_aterro_m3": 80}

        def conferir():
            resultado, _ = sei_calculos.conferir({"terraplenagem": {"vias": [via]}})
            secao = next(s for s in resultado["secoes"] if s["id"] == "terraplenagem")
            return secao["tabela"][0], secao["itens"]

        linha, itens = conferir()
        for lado in ("corte", "aterro"):
            with self.subTest(lado=lado):
                self.assertIsNone(linha[f"{lado.capitalize()} semi-distância (m³)"])
                self.assertTrue(any(i["status"] == "ALERTA" and "Via fictícia" in i["ref"]
                                    and lado in i["texto"] and AVISO in i["texto"] for i in itens))

        estacas[1]["area_corte_m2"] = 4
        estacas.append({"estaca": "0b", "dist_m": 0, "area_corte_m2": 2})
        linha, itens = conferir()
        self.assertEqual(linha["Corte semi-distância (m³)"], 60)
        self.assertEqual(sum(AVISO in i["texto"] for i in itens), 1)

        estacas[0]["area_corte_m2"] = 3
        _, itens = conferir()
        self.assertTrue(any("Seções conflitantes" in i["texto"] for i in itens))
        self.assertFalse(any(AVISO in i["texto"] for i in itens))
