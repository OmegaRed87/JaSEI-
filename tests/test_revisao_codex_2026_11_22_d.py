"""Regressões sintéticas da quarta revisão de 22/11/2026."""
import json
import math
import os
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ezdxf
import openpyxl
import sei_bdi as B
import sei_calculos as C
import sei_dwg as D
import sei_manutencao as M
import sei_orcamento as O
from jasei import analise as A, cota_claude as Q, rotinas as R
from tests import test_revisao_codex_2026_11_22_b as revisao_b


class Revisao(unittest.TestCase):
    def setUp(self):
        pasta = TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)

    def test_a1_saidas_autorizadas_pelo_comando(self):
        for comando in ("analisar-processo.md", "analisar-minucioso.md"):
            with self.subTest(comando=comando), patch.object(A.N, "modulo_resumo"), \
                 patch.object(A, "modelo_da_minuciosa", return_value="sonnet"):
                texto = A.instrucao_de(comando, "processo")
                sufixo = texto.rsplit("Você está rodando sem terminal", 1)[1]
                self.assertIn("só leia os arquivos e grave o analise.json", sufixo)
                self.assertIn("demais arquivos de saída exigidos pelo comando", sufixo)
                self.assertIn("calculos_entrada.json", sufixo)

    def test_a2_calculo_manual_limitado(self):
        roteiro = Path(".claude/roteiros/empreendimento_profunda.md").read_text()
        calculo = next(l for l in roteiro.splitlines() if "- CÁLCULO:" in l)
        self.assertIn("só as contas que o 🧮 não confere", calculo)
        self.assertIn("premissas", calculo)
        self.assertIn("não refaça nem repita como 📐", calculo)
        self.assertNotIn("volume de reservatório", calculo)

    def test_b1_horario_invalido_preserva_estado(self):
        cota = self.raiz / "cota.json"
        anterior = '{"reset_semanal":"seg 04:00","semanal":"ativo"}'
        cota.write_text(anterior)
        with patch.object(Q, "ARQ_COTA", cota), patch.object(Q.N, "enviar") as enviar:
            for arg in ("semana qua 24:00", "semana qua 23:60", "24:00 70%", "23:60 70%"):
                with self.subTest(arg=arg):
                    Q.cmd_cota("/cota " + arg)
                    self.assertIn("formato", enviar.call_args.args[0])
                    self.assertEqual(cota.read_text(), anterior)

    def test_b2_retomada_preserva_historico_anterior(self):
        antes = {"email": "a@example.invalid", "org": "A", "plano": "pro"}
        nova = {"email": "b@example.invalid", "org": "B", "plano": "pro"}
        cota_a, cota_b = {"uso": [["2026-11-22T12:00:00", .1, "analise"]]}, {"semanal": "pausa"}
        ativa, cota, pasta = (self.raiz / n for n in ("conta.json", "cota.json", "cotas"))
        pasta.mkdir()
        ativa.write_text(json.dumps(antes))
        cota.write_text(json.dumps(cota_a))
        gravar = Q.N._gravar_json_atomico

        def disco(caminho, dados):
            if caminho == ativa and falhas:
                falhas.pop()
                raise OSError("falha simulada")
            return gravar(caminho, dados)

        falhas = [True]
        with patch.multiple(Q, ARQ_CONTA=ativa, ARQ_COTA=cota, PASTA_COTAS=pasta,
                            ARQ_CLAUDE=self.raiz / "config-sintetica.json"), \
             patch.object(Q, "conta_logada", return_value=nova), \
             patch.object(Q.N, "_gravar_json_atomico", side_effect=disco), \
             patch.multiple(Q.N, enviar=lambda *a, **k: None, evento=lambda *a, **k: None), \
             patch.object(Q.threading, "Thread"), patch.dict(Q.PLANO):
            gravar(Q.arq_cota_de(nova), cota_b)
            with self.assertRaises(OSError):
                Q.conferir_conta()
            self.assertTrue(Q.conferir_conta())
            self.assertEqual(json.loads(Q.arq_cota_de(antes).read_text()), cota_a)
            self.assertEqual(Q.ler_conta(), nova)
            self.assertEqual(Q.ler_cota(), cota_b)

    def test_b3_dossie_sem_identificadores_de_conta(self):
        evento = {"tipo": "conta_claude", "antes": "a@example.invalid", "agora": "id-nova",
                  "plano": "pro", "conhecida": True}
        exportado = R._evento_para_dossie(evento.copy())
        self.assertEqual(exportado, {"tipo": "conta_claude", "plano": "pro", "conhecida": True})

    def test_b4_regressao_do_aviso_de_pdf(self):
        revisao_b.Programacao("test_pdf_compartilhado_com_estado_ilegivel").debug()

    def test_b4_aviso_de_anexos(self):
        estado = self.raiz / "unidades/GERCON/estado"
        estado.mkdir(parents=True)
        (estado / "teste.json").write_text('{"em_caixa":true}')
        anexo = self.raiz / "cache_anexos/123.pdf"
        anexo.parent.mkdir()
        anexo.touch()
        agora = datetime.now()
        antigo = (agora - timedelta(days=M.LIMPEZA_ANEXOS_DIAS + 2)).timestamp()
        os.utime(anexo, (antigo, antigo))
        with patch.object(M, "BASE", self.raiz), patch("builtins.print") as aviso:
            self.assertNotIn(anexo, [p for _, p in M.candidatos_limpeza(agora)])
            aviso.assert_called_once_with("Limpeza de anexos adiada: estado sem a lista de documentos em GERCON/teste.json.")

    def test_c1_avisos_e_falhas_so_para_o_analista(self):
        entrada = {
            "bueiros": [{"id": "B1", "dn": 1000, "linhas": 2, "q_m3s": 20}],
            "canais": [{"id": "C1", "q_m3s": 1, "base_m": 1, "altura_m": .1,
                        "n": .02, "declividade": "1%"}],
            "dissipadores": [None], "pavimento": {"teste": True},
        }
        with patch.object(C, "conferir_lencol", side_effect=ValueError("simulado")):
            res, conf = C.conferir(entrada)
        secoes = {s["id"]: s for s in res["secoes"]}
        for ident in ("bueiros", "canais", "falha_dissipadores", "falha_lençol"):
            with self.subTest(secao=ident):
                itens = [i for i in secoes[ident]["itens"] if i["status"] == "VERIFICAR"]
                self.assertTrue(itens)
                for i in itens:
                    self.assertFalse(any(i["texto"] in p for p in res["pendencias"]))
        for ident in ("dissipadores", "lencol", "rede"):
            C.item(conf.secao(ident, ident), ident, "VERIFICAR", f"teste {ident}")
        pendencias = C.pendencias(conf)
        self.assertIn("🧮 rede: teste rede", pendencias)
        self.assertNotIn("🧮 dissipadores: teste dissipadores", pendencias)
        self.assertNotIn("🧮 lencol: teste lencol", pendencias)

    def test_c2_volume_sem_descarga_inconclusivo(self):
        dados = {"area_ha": 20, "c_pos": .6, "tc_min": 15, "kc": 1.1, "T": 20, "volume_proj": 11000}
        for qs, status in ((None, "ALERTA"), (.05, "VERIFICAR"), (1.3, "OK")):
            with self.subTest(qs=qs):
                res, _ = C.conferir({"reservatorio": dados | {"qs_proj": qs}})
                item = next(i for i in res["secoes"][0]["itens"] if i["ref"] == "Volume")
                self.assertEqual(item["status"], status)
                if qs is None:
                    self.assertIn(C.fmt(6421.4, 1), item["texto"])
                    self.assertIn("antes da ocupação", item["texto"])
                    self.assertIn("inconclusiv", item["texto"])

    def test_c3_area_de_contorno_com_arco(self):
        for bulge, area in ((1, 8 + 2 * math.pi), (-1, 8 - 2 * math.pi)):
            with self.subTest(bulge=bulge):
                arq = self.raiz / "contorno.dxf"
                doc = ezdxf.new()
                doc.units = 6
                doc.modelspace().add_lwpolyline([(0, 0, bulge), (4, 0, 0), (4, 2, 0), (0, 2, 0)],
                                               format="xyb", close=True)
                doc.saveas(arq)
                resumo = D.resumir(D.do_dxf(arq), arq.name)
                self.assertIn(f"soma {D.fmt_num(area)};", resumo)

    def test_c4_celulas_obrigatorias_em_branco(self):
        arq = self.raiz / "orcamento.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["BDI =", .2])
        for c, v in zip("ABCDEFGK", ("ITEM", "TABELA", "CÓD.", "DISCRIMINAÇÃO", "UN", "QUANT.", "",
                                      "MEMÓRIA DE CÁLCULO")):
            ws[f"{c}7"] = v
        for c, v in zip("GHIJ", ("UNIT.", "UNIT. C/ BDI", "PARCIAL", "TOTAL")):
            ws[f"{c}8"] = v
        ws.append(["1.1", None, None, "Grupo", None, None, None, None, None, None])
        for c, v in zip("ABCDEFGHIJK", ("1.1.1", "SINAPI", "100", "Serviço", "m", 2, 100, 120, 240, None, "2 m")):
            ws[f"{c}10"] = v
        for col in "FGHI":
            with self.subTest(col=col):
                celula = ws[f"{col}10"]
                valor = celula.value
                celula.value = None
                wb.save(arq)
                achados = O.conferir(arq)["achados"]
                celula.value = valor
                self.assertTrue(any(a["celula"] == celula.coordinate and "em branco" in a["texto"] for a in achados))
                self.assertFalse(any(a["celula"] in ("F9", "G9", "H9", "I9") for a in achados))

    def test_c5_quadro_bdi_incompleto(self):
        pasta = self.raiz / B.PASTAS["infra"]
        pasta.mkdir()
        arq = pasta / "BDI_TCU_MEDIO_2026_11.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "ONERADA"
        for col, rotulo, fator in ((1, "BDI RESÍDUO OBRA", 1.91), (5, "BDI OBRA", None),
                                   (9, "BDI RESÍDUO REDUZIDO", 1.81), (13, "BDI REDUZIDO", None)):
            ws.cell(1, col, rotulo)
            ws.cell(1, col + 2, fator)
        wb.save(arq)
        with patch.object(B.sei_tabelas, "PASTA_UNIDADE", self.raiz):
            dado = B.bdi_da_unidade("infra", "2026-11")
            self.assertEqual(dado["onerado"], {"obra": [], "reduzido": []})
            for celula in ("G1", "O1"):
                self.assertTrue(any(celula in a and "quadro de BDI incompleto" in a for a in dado["_alertas"]))
            ws["G1"], ws["O1"] = 1.2, 1.1
            wb.save(arq)
            self.assertEqual(B.bdi_da_unidade("infra", "2026-11")["onerado"], {"obra": [.2], "reduzido": [.1]})


class TitulosNaoSaoDefeito(unittest.TestCase):
    """Revisão (Claude): nas planilhas reais da GERCON, títulos de grupo trazem "-" em código/un e linhas de título
    do BDI trazem "BDI …" sem valor; nenhum dos dois pode virar aviso."""

    def test_titulo_de_bdi_sem_valor_nao_alerta(self):
        import sei_bdi as B2
        with TemporaryDirectory() as tmp, patch.object(B2.sei_tabelas, "PASTA_UNIDADE", Path(tmp)):
            arq = Path(tmp) / "x.xlsx"
            wb = openpyxl.Workbook(); ws = wb.active
            ws["A1"] = "BDI SEINFRA 04_2026_ONERADA"                       # título
            ws["A5"], ws["C5"], ws["E5"], ws["G5"] = "BDI OBRA", 1.22, "BDI REDUZIDO", 1.15
            wb.save(arq)
            achados, alertas = B2._ler(arq)
            self.assertEqual((achados, alertas), ([(ws.title, (0.22, 0.15))], []))
