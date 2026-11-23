import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import sei_calculos
from jasei import analise as AN, pergunte, rotinas as RT

NUMERO = "26.18.000000001-1"


def gravar(pasta, nome, valor):
    arq = pasta / nome
    arq.write_text(json.dumps(valor), encoding="utf-8")
    return arq


class Revisao15(unittest.TestCase):
    def test_a1_filtro_so_na_selecao_automatica(self):
        base = Path(AN.__file__).resolve().parents[1]
        manual = (base / "CLAUDE.md").read_text(encoding="utf-8")
        filtro = next(linha for linha in manual.splitlines() if "_novidades.txt" in linha and "andamento" in linha)
        self.assertIn("seleção automática", filtro)
        self.assertIn("/analisar <número>", filtro)
        comando = (base / ".claude/commands/analisar-processo.md").read_text(encoding="utf-8")
        self.assertIn('mesmo que esteja "sem mudança"', comando)

    def test_b1_minuciosa_invalida_restaura_analise_insumos_e_continuacao(self):
        with TemporaryDirectory() as tmp, RT.trava_processo(NUMERO):
            pasta = Path(tmp)
            parcial = gravar(pasta, "parcial.json", {"ids": ["123456"], "continuada": False})
            anterior = {"pedido": "Pedido vigente", "profundidade": "completa"}
            for campos in ({}, {"pedido": "  "}, {"pedido": 42}):
                with self.subTest(campos=campos), patch.object(RT, "arq_parcial", return_value=parcial):
                    arq = gravar(pasta, "analise.json", anterior)
                    entrada = gravar(pasta, "calculos_entrada.json", {"rede": []})
                    vigente = RT.AnaliseVigente(arq)
                    gravar(pasta, arq.name, {"profundidade": "minuciosa", **campos})
                    gravar(pasta, entrada.name, {})
                    with patch.object(RT, "cobertura_suficiente", return_value=True) as cobertura:
                        self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "continuar", ["123456"], 0), "erro")
                    cobertura.assert_not_called()
                    self.assertEqual(json.loads(arq.read_text()), anterior)
                    self.assertEqual(json.loads(entrada.read_text()), {"rede": []})
                    self.assertEqual(json.loads(parcial.read_text()), {"ids": ["123456"], "continuada": False})

    def test_b2_rapida_so_mescla_com_entrada_regravada(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            dados = {"pavimento": [{"via": "Via sintética", "cbr_subleito": 1.5}]}
            entrada = gravar(pasta, "calculos_entrada.json", dados)
            conf = sei_calculos.rodar(entrada)
            for regravar in (False, True):
                with self.subTest(regravar=regravar):
                    gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": conf["pendencias"]})

                    def escritor(*args, **kwargs):
                        gravar(pasta, "analise.json", {"pedido": "Pedido", "pendencias": []})
                        if regravar:
                            gravar(pasta, entrada.name, dados)
                        return 0, ""

                    with (patch.object(AN, "pasta_do_processo", return_value=pasta),
                          patch.object(AN, "achar_claude", return_value="simulado"),
                          patch.object(AN, "instrucao_de", return_value="simulada"),
                          patch.object(AN, "rodar_claude", side_effect=escritor),
                          patch.object(AN.N, "tarefa", SimpleNamespace(nome="", parar=False))):
                        resultado = AN.analisar_processo_agora(NUMERO, comando="atualizar-analise.md", manual=True)
                    self.assertEqual(resultado, (True, ""))
                    atual = json.loads((pasta / "analise.json").read_text())
                    self.assertEqual(atual["pendencias"], conf["pendencias"] if regravar else [])

    def test_b3_previa_exige_registro_unico_das_folhas_declaradas(self):
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            documentos = pasta / "documentos"
            documentos.mkdir()
            nome = "Projeto (123456)"
            arquivo = "001_projeto.txt"
            (documentos / arquivo).write_text("[Desenho/prancha: 1 de 2 folhas]\n", encoding="utf-8")
            gravar(pasta, "dados.json", {"documentos": [{
                "id": "123456", "ordem": 1, "nome": nome, "arquivo": arquivo, "desenho": True,
                "imagens": ["001_img_p1.png"],
            }]})
            primeira = {"documento": nome, "folha": "pág. 1", "resultado": "confere"}
            segunda = {"documento": nome, "folha": "pág. 2", "resultado": "não verificada"}
            for extra, aceita in (([], False), ([{**primeira, "folha": "Pág. 01"}], False),
                                  ([{**primeira, "folha": "01/02"}], False),
                                  ([{**primeira, "folha": "pág. 3"}], False),
                                  ([segunda], False), ([{**segunda, "observacao": "Prévia cortada"}], True)):
                with self.subTest(extra=extra):
                    gravar(pasta, "calculos_entrada.json", {
                        "abrangencia_pranchas": "integral", "pranchas": [primeira, *extra],
                    })
                    self.assertEqual(AN.cobertura_integral_vigente(pasta), aceita)

    def test_b4_previsao_da_pergunta_conta_no_teto_diurno(self):
        agora = datetime(2026, 11, 23, 14)
        cota = {"inicio": "2026-11-23T12:00:00", "fim": "2026-11-23T17:00:00",
                "obs_janela": [100], "uso": [["2026-11-23T11:00:00", 2, "pergunta"]],
                "leituras_janela": [{"em": "2026-11-23T13:55:00", "fim": "2026-11-23T17:00:00",
                                     "pct": 0.69, "uso_robo": 0}]}
        q = pergunte.Q
        cota_permite = q.cota_permite
        with (patch.object(q, "ler_cota", return_value=cota),
              patch.object(q, "cota_permite", side_effect=lambda **kw: cota_permite(agora, **kw)),
              patch.object(pergunte.N, "enviar"),
              patch.object(pergunte.N, "registrar"),
              patch.object(AN, "pasta_consulta", side_effect=AssertionError("Começou a preparar a pergunta")) as preparo):
            pergunte._responder_ja_sei("Pergunta sintética")
            preparo.assert_not_called()

