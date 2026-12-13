import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import sei_calculos as C
import sei_unidades
from jasei import analise as AN, rotinas as RT


NUMERO = "26.18.000000001-1"


class Programacao(unittest.TestCase):
    def test_a1_folha_indisponivel_na_saida_da_conferencia_avulsa(self):
        with TemporaryDirectory() as tmp, patch.object(AN, "aviso_roteiro", return_value=""), \
             patch.object(AN, "aviso_injecao", return_value=""), patch.dict(AN.N.KILL, ativo=False), \
             patch.object(AN.subprocess, "run", side_effect=[
                 SimpleNamespace(stdout="CORTADAS: 123"),
                 SimpleNamespace(stdout=""),
                 SimpleNamespace(stdout="IMAGENS: 1\nCORTADAS: 123"),
             ]):
            pedido = AN.instrucao_de("conferir-calculos.md", NUMERO, Path(tmp))
        lacuna = next(linha for linha in pedido.splitlines() if "anexos SEI 123" in linha)
        self.assertIn('`calculos_entrada.json`', lacuna)
        self.assertIn('"pranchas"', lacuna)
        self.assertIn('"não verificada"', lacuna)
        self.assertIn('"observacao"', lacuna)
        self.assertIn('"pranchas": [{', pedido)
        self.assertNotIn("registre em cobertura", lacuna)

    def test_a2_alertas_no_json_do_documento(self):
        with patch.object(AN, "aviso_roteiro", return_value=""), patch.object(AN, "aviso_injecao", return_value=""):
            pedido = AN.instrucao_de("analisar-documento.md", f"{NUMERO} 12")
        esquema = json.loads(pedido.split("```json\n", 1)[1].split("```", 1)[0])
        self.assertIn("alertas", esquema)
        self.assertIsInstance(esquema["alertas"], list)
        self.assertTrue(all(isinstance(alerta, str) for alerta in esquema["alertas"]))
        self.assertIn("só leia os arquivos e grave `analises_docs/NNN.json`", pedido)

    def test_b1_restaura_rascunhos_e_preserva_publicacao_valida(self):
        anterior = b'{"profundidade":"completa","resumo":"publicada"}'
        with TemporaryDirectory() as tmp, RT.trava_processo(NUMERO):
            arq = Path(tmp) / "analise.json"
            for rascunho in (None, b"\xff", b"[]", b"{}", b'{"resumo":"rascunho"}',
                             b'{"profundidade":null}', b'{"profundidade":["completa"]}',
                             b'{"profundidade":"desconhecida"}', b'{"profundidade":"minuciosa parcial"}'):
                with self.subTest(rascunho=rascunho):
                    arq.write_bytes(anterior)
                    vigente = RT.AnaliseVigente(arq)
                    if rascunho is None:
                        arq.unlink()
                    else:
                        arq.write_bytes(rascunho)
                    self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "", [], -9), "erro")
                    self.assertEqual(arq.read_bytes(), anterior)
            for profundidade in ("triagem", "completa", "rapida", "rápida"):
                with self.subTest(publicada=profundidade):
                    arq.write_bytes(anterior)
                    vigente = RT.AnaliseVigente(arq)
                    nova = json.dumps({"profundidade": profundidade, "resumo": "concorrente", "pedido": "Pedido sintético"}).encode()
                    arq.write_bytes(nova)
                    self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "", [], -9), "erro")
                    self.assertEqual(arq.read_bytes(), nova)

    def test_b2_exclui_pedido_manual_desde_a_releitura_e_libera_ao_final(self):
        tarefa = AN.N.Tarefa()
        digitos = RT.so_digitos(NUMERO)
        durante = []

        def reler_simulado(numero, painel):
            durante.append((tarefa.chave_analise, RT._candidatos_da_unidade()))
            tarefa.nome = "releitura"
            durante.append((tarefa.chave_analise, RT._candidatos_da_unidade()))
            with sei_unidades.usar("GEREST"):
                durante.append((tarefa.chave_analise, RT._candidatos_da_unidade()))

        with TemporaryDirectory() as tmp, sei_unidades.usar("GERCON"):
            pasta = Path(tmp)
            (pasta / "analise.json").write_text('{"profundidade":"triagem","classificacao":"Análise/aprovação de projeto"}')
            (pasta / "dados.json").write_text(json.dumps({"numero": NUMERO, "em_caixa": True}))
            resumo = SimpleNamespace(pastas_da_caixa=lambda: [pasta],
                                     profundidade_de=lambda a: a.get("profundidade"),
                                     formatar_numero=lambda _: NUMERO,
                                     prioridade_de=lambda a, reg=None: "", ORDEM_PRIORIDADE={})
            with patch.multiple(
                RT, correcoes_pendentes=lambda: set(), ler_profundas=lambda: {},
                pastas_recentes=lambda: {}, estado_parcial=lambda *a: "",
                dias_sem_andamento=lambda reg: 1,
            ), patch.multiple(
                AN, achar_claude=lambda: "/falso/claude", pasta_do_processo=lambda _: pasta,
                ler_interrompidas=lambda: set(), reler_antes_de_analisar=reler_simulado,
                analisar_processo_agora=lambda *a, **kw: (False, "fim da simulação"),
            ), patch.multiple(
                AN.N, modulo_resumo=lambda: resumo, tarefa=tarefa, em_thread=lambda alvo, _entregar_tarefa=False: alvo(),
                Painel=lambda *a: SimpleNamespace(atualizar=lambda *a, **kw: None,
                                                  concluir=lambda *a, **kw: None),
            ), patch.dict(RT.ROTINA, em_curso=False), patch.dict(RT.FUNDO, chave=None), \
                 patch.object(AN, "OPUS_PEDIDO", set()):
                self.assertEqual(RT._candidatos_da_unidade(), [NUMERO])
                AN.analise_minuciosa(digitos)
                self.assertIsNone(tarefa.chave_analise)
                self.assertEqual(RT._candidatos_da_unidade(), [NUMERO])
        chave = ("GERCON", digitos)
        self.assertEqual(durante, [(chave, []), (chave, []), (chave, [NUMERO])])


class Tecnica(unittest.TestCase):
    def test_c_vazoes_equivalentes_em_litros_e_metros_cubicos_por_segundo(self):
        casos = (
            ("reservatorio", dict(area_ha=20, c_pos=.60, tc_min=15, kc=1.1), "qs_proj", .15),
            ("hut", dict(area_km2=2.5, CN=86, tc_min=38, duracao_min=120, metodo="HUT"), "q_proj", 32.5),
            ("dissipadores", dict(tipo="bacia SAF", v_ms=6, lamina_m=.15), "q_m3s", 3),
            ("canais", dict(base_m=2, altura_m=1, n=.02, declividade="1%", revestimento="concreto"),
             "q_m3s", 2.403749),
            ("bueiros", dict(tipo="tubular", dn=1000), "q_m3s", 1.5),
        )
        for secao, dados, campo, vazao in casos:
            def conferir(valor):
                entrada = dados | {campo: valor}
                resultado, _ = C.conferir({secao: entrada if secao in ("reservatorio", "hut") else [entrada]})
                return next(s for s in resultado["secoes"] if s["id"] == secao)

            with self.subTest(secao=secao):
                esperado = conferir(vazao)
                self.assertTrue(esperado["tabela"])
                self.assertEqual(conferir(f"{vazao * 1000:.9g} L/s"), esperado)
                self.assertEqual(conferir(f"{vazao} m³/s"), esperado)
