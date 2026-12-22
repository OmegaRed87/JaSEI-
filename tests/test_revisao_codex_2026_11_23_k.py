import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import sei_calculos
import sei_unidades
from jasei import analise as AN, rotinas as RT
from dados_analise import cartao

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, dados):
    arq = pasta / nome
    arq.write_text(json.dumps(dados), encoding="utf-8")
    return arq


class Revisao16(unittest.TestCase):
    def test_a1_avulsa_autoriza_registro_imediato_nos_quatro_perfis(self):
        with (
            patch.object(AN, 'pasta_do_processo', return_value=None),
            patch.object(AN, 'aviso_roteiro', return_value=''),
            patch.object(AN, 'aviso_injecao', return_value=''),
        ):
            for sigla in ("DIRPPO", "GERAAM", "GERCON", "GEREST"):
                with self.subTest(sigla=sigla), sei_unidades.usar(sigla):
                    prompt = AN.instrucao_de("conferir-calculos.md", NUMERO)
                    self.assertIn("só leia os arquivos e grave `calculos_entrada.json` e `pranchas_conferidas.md`", prompt)
                    self.assertIn("registro imediato", prompt)

    def test_b1_consulta_guardada_apos_rapida_so_envia(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            gravar(pasta, "dados.json", {"numero": NUMERO})
            entrada = gravar(pasta, "calculos_entrada.json", {
                "abrangencia_pranchas": "integral", "pranchas": [],
                "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}],
            })
            conf = sei_calculos.rodar(entrada)
            self.assertTrue(conf["pendencias"])
            analise = gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": conf["pendencias"]})

            def atualizar(*args, **kwargs):
                gravar(AN.CLAUDE_PEDIDO.valor["pasta_saida"], analise.name, cartao())
                return 0, ""

            with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                  patch.object(AN, "achar_claude", return_value="simulado"),
                  patch.object(AN, "instrucao_de", return_value="simulada"),
                  patch.object(AN, "rodar_claude", side_effect=atualizar) as escritor,
                  AN.piloto.decisao_simulada(conta="conta1", modelo="sonnet"),
                  patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, nome="", parar=False)),
                  patch.object(AN.CM, "_filtrar", return_value=[]),
                  patch.object(AN.N, "enviar") as enviar,
                  patch.object(AN.N, "enviar_arquivo") as enviar_arquivo,
                  patch.object(AN, "tarefa_claude", side_effect=AssertionError("Nova extração"))):
                self.assertEqual(AN.analisar_processo_agora(NUMERO, comando="atualizar-analise.md", manual=True), (True, ""))
                self.assertEqual(json.loads(analise.read_bytes())["pendencias"], [])
                arquivos = [analise, entrada, pasta / "conferencia_calculos.json", pasta / "conferencia_calculos.xlsx"]
                antes = [(arq.read_bytes(), arq.stat().st_mtime_ns) for arq in arquivos]
                AN.conferir_calculos("26180000000011")
                escritor.assert_called_once()
                self.assertEqual([(arq.read_bytes(), arq.stat().st_mtime_ns) for arq in arquivos], antes)
                self.assertIn("Conferência dos cálculos", enviar.call_args.args[0])
                self.assertEqual(enviar_arquivo.call_args.args[0], arquivos[-1])

    def test_b2_minuciosa_rejeitada_restaura_analise_e_insumos(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            analise = gravar(pasta, "analise.json", {"pedido": "Pedido vigente", "profundidade": "completa"})
            entrada = gravar(pasta, "calculos_entrada.json", {"processo": NUMERO})
            antes = analise.read_bytes(), entrada.read_bytes()

            def escrever(*args, **kwargs):
                gravar(pasta, analise.name, {"profundidade": "completa", "pedido": ""})
                gravar(pasta, entrada.name, {"pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}]})
                return -9, ""

            with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                  patch.object(AN, "achar_claude", return_value="simulado"),
                  patch.object(AN, "instrucao_de", return_value="simulada"),
                  patch.object(AN, "rodar_claude", side_effect=escrever),
                  patch.object(AN.N, "tarefa", SimpleNamespace(prazo_claude=None, nome="", parar=False))):
                ok, _ = AN.analisar_processo_agora(NUMERO, comando="analisar-minucioso.md", manual=True)
            self.assertFalse(ok)
            self.assertEqual((analise.read_bytes(), entrada.read_bytes()), antes)

    def test_b1_extracao_nova_publica_e_envia_a_conferencia(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            analise = gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": []})
            entrada = gravar(pasta, "calculos_entrada.json", {"pranchas": []})
            sei_calculos.rodar(entrada)

            def extrair(*args, **kwargs):
                candidato = {
                    "processo": NUMERO, "abrangencia_pranchas": "integral", "pranchas": [],
                    "pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}],
                }
                return {entrada.name: json.dumps(candidato), "pranchas_conferidas.md": ""}

            tarefa = SimpleNamespace(ocupada=lambda: False, ocupar=lambda *a, **kw: True,
                                     parar=False, prazo_claude=None, liberar=Mock())
            with (
                patch.object(AN, 'pasta_do_processo', return_value=pasta),
                patch.object(AN, 'entradas_processo_avulso', return_value=[]),
                patch.object(AN, 'metadados_ia_avulsa', return_value={'conta_ia': 'agy', 'modelo_ia': 'Gemini'}),
                patch.object(AN, 'instrucao_de', return_value='simulada'),
                patch.object(AN, 'executar_arquivos_avulsos', side_effect=extrair),
                AN.piloto.decisao_simulada(conta='agy', modelo='neon'),
                patch.object(AN.N, 'tarefa', tarefa),
                patch.object(AN.N, 'Painel'),
                patch.object(AN.N, 'em_thread', side_effect=lambda fn, _entregar_tarefa=False: fn()),
                patch.object(AN.CM, '_filtrar', return_value=[]),
                patch.object(AN.N, 'enviar') as enviar,
                patch.object(AN.N, 'enviar_arquivo'),
            ):
                AN.conferir_calculos("26180000000011", refazer=True)
            conf = json.loads((pasta / "conferencia_calculos.json").read_bytes())
            self.assertTrue(conf["pendencias"])
            self.assertEqual(json.loads(analise.read_bytes())["pendencias"], conf["pendencias"])
            enviar.assert_called_once()
            self.assertIn("Conferência dos cálculos", enviar.call_args.args[0])

    def test_b3_texto_cobre_paginas_sem_contar_como_prancha(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            documentos = pasta / "documentos"
            documentos.mkdir()
            nome = "Memorial e projeto (123456)"
            arquivo = "001_projeto.txt"
            (documentos / arquivo).write_text("[PDF de 10 páginas]\n", encoding="utf-8")
            gravar(pasta, "dados.json", {"documentos": [{
                "nome": nome, "arquivo": arquivo, "desenho": True,
                "imagens": ["001_img_p9.png", "001_img_p10.png"],
            }]})
            for marcador in ({}, {"tipo": "texto"}):
                with self.subTest(marcador=marcador):
                    texto = {"documento": nome, "folha": "págs. 1–8", "titulo": "memorial e planilhas (texto)",
                             "resultado": "confere", **marcador}
                    entrada = {"abrangencia_pranchas": "integral", "pranchas": [
                        texto,
                        {"documento": nome, "folha": "HID-003 (pág. 9)", "titulo": "Planta", "resultado": "confere"},
                        {"documento": nome, "folha": "HID-004 (pág. 10)", "titulo": "Perfil",
                         "resultado": "não verificada", "observacao": "Imagem ilegível após recortes"},
                    ]}
                    gravar(pasta, "calculos_entrada.json", entrada)
                    self.assertTrue(AN.cobertura_integral_vigente(pasta))
                    conf, _ = sei_calculos.conferir(entrada)
                    resumo = AN.texto_conferencia(NUMERO, conf)
                    self.assertIn("1 de 2 folhas conferidas", resumo)
                    self.assertIn("Perfil: Imagem ilegível após recortes", resumo)
                    entrada["pranchas"].remove(texto)
                    gravar(pasta, "calculos_entrada.json", entrada)
                    self.assertFalse(AN.cobertura_integral_vigente(pasta))
