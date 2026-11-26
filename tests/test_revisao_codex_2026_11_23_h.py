"""Regressões da 13ª revisão, com dados e chamadas sintéticos."""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from jasei import analise as AN, cota_claude as Q, rotinas as RT
import sei_calculos as calc


NUMERO = "26.18.000000001-1"
RAIZ = Path(__file__).resolve().parents[1]


class TestRevisaoCodex20261123H(unittest.TestCase):
    def test_a1_precedencia_do_recobrimento(self):
        for nome in ("roteiros/empreendimento_profunda.md", "commands/redigir-documento.md"):
            with self.subTest(arquivo=nome):
                texto = (RAIZ / ".claude" / nome).read_text(encoding="utf-8")
                self.assertIn('sob o pavimento ("fora_da_via": false), classifique como VERIFICAR', texto)
                self.assertIn("ponta rasa de lançamento identificado, classifique como ALERTA", texto)
                self.assertIn("Nos demais trechos com posição desconhecida, classifique como VERIFICAR", texto)

    def test_b1_restaura_insumos_da_analise(self):
        for com_entrada in (False, True):
            with self.subTest(entrada_anterior=com_entrada), TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                publicacao = pasta / "analise.json"
                entrada = pasta / "calculos_entrada.json"
                anterior = b'{"profundidade":"completa","pendencias":[]}'
                publicacao.write_bytes(anterior)
                if com_entrada:
                    entrada.write_text("{}", encoding="utf-8")
                    calc.rodar(entrada)
                arquivos = [entrada, pasta / "conferencia_calculos.json", pasta / "conferencia_calculos.xlsx"]
                originais = [arq.read_bytes() if arq.exists() else None for arq in arquivos]
                with RT.trava_processo(NUMERO):
                    vigente = RT.AnaliseVigente(publicacao)
                    entrada.write_text('{"pavimento":[{"via":"Rua sintética","cbr_subleito":1}]}', encoding="utf-8")
                    calc.rodar(entrada)
                    publicacao.write_text('{"profundidade":"minuciosa"}', encoding="utf-8")
                    self.assertEqual(RT.resultado_minuciosa(vigente, NUMERO, "", [], -9), "erro")
                self.assertEqual(publicacao.read_bytes(), anterior)
                with patch.object(AN, "pasta_do_processo", return_value=pasta):
                    AN.aplicar_calculos(NUMERO)
                self.assertEqual(json.loads(publicacao.read_bytes())["pendencias"], [])
                self.assertEqual([arq.read_bytes() if arq.exists() else None for arq in arquivos], originais)

    def test_b2_previsao_impede_lancamento_acima_do_teto(self):
        agora = datetime(2026, 11, 23, 3)
        fim = "2026-11-23T05:00"
        cota = {"inicio": "2026-11-23T00:00", "fim": fim, "leituras_janela": [
            {"em": "2026-11-23T02:55", "fim": fim, "pct": .89, "uso_robo": 89}],
            "uso": [["2026-11-22T01:00:00", 4, "minuciosa"]]}
        with (TemporaryDirectory() as tmp, patch.dict(RT.MINUC), patch.dict(RT.FUNDO),
              patch.dict(RT.N.KILL, ativo=False), patch.object(RT.N, "PROTEGER_COTA", True),
              patch.object(Q, "ler_cota", return_value=cota), patch.object(Q, "datetime", wraps=datetime) as relogio,
              patch.object(Q, "periodo_atual", return_value="noturna"), patch.object(Q, "registrar_uso_claude"),
              patch.object(RT.N, "evento"), patch.object(AN, "instrucao_de", return_value="simulada") as preparar,
              patch.object(AN, "comando_claude", return_value=["simulado"]),
              patch.object(AN, "ambiente_claude", return_value={}), patch.object(RT.N, "cwd_claude", return_value=tmp),
              patch.object(RT.subprocess, "Popen", side_effect=OSError("simulado")) as abrir):
            relogio.now.return_value = agora
            self.assertEqual(Q.custo_previsto("minuciosa"), 4)
            self.assertEqual(RT._minuciosa_de_fundo(None, NUMERO, "fundo", Path(tmp)), "reservada")
            abrir.assert_not_called()
            self.assertTrue(RT._cota_minuciosa_de_fundo("continua"))   # Aprofundar todas: sem o teto da janela
            preparar.assert_not_called()

            leitura = cota["leituras_janela"][0]
            leitura.update(pct=.85, uso_robo=85)

            def preparar_com_nova_leitura(*args):
                leitura.update(pct=.89, uso_robo=89)
                return "simulada"

            preparar.side_effect = preparar_com_nova_leitura
            self.assertEqual(RT._minuciosa_de_fundo(None, NUMERO, "fundo", Path(tmp)), "reservada")
            preparar.assert_called_once()
            abrir.assert_not_called()

    def test_b3_cobertura_no_cache_no_resumo_e_na_planilha(self):
        folha = {"documento": "Projeto (SEI 123)", "folha": "2/2", "titulo": "Perfil",
                 "resultado": "não verificada", "observacao": "Página ausente da fonte local"}
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            entrada = pasta / "calculos_entrada.json"
            entrada.write_text(json.dumps({"pranchas": [{"folha": "1/2", "resultado": "confere"}, folha]}),
                               encoding="utf-8")
            cache = pasta / "conferencia_calculos.json"
            cache.write_text(json.dumps({"versao": calc.VERSAO}), encoding="utf-8")
            with patch.object(AN, "pasta_do_processo", return_value=pasta):
                conf = AN.aplicar_calculos(NUMERO)
            self.assertEqual(conf.get("pranchas", [])[-1:], [folha])
            self.assertEqual(json.loads(cache.read_bytes()), conf)
            resumo = AN.texto_conferencia(NUMERO, conf)
            wb = load_workbook(pasta / "conferencia_calculos.xlsx", read_only=True)
            try:
                linhas = list(wb["Pranchas"].values)
            finally:
                wb.close()
            self.assertIn("1 de 2", resumo)
            for trecho in (folha["documento"], folha["folha"], folha["observacao"]):
                self.assertIn(trecho, resumo)
                self.assertTrue(any(trecho in linha for linha in linhas))
            self.assertEqual(linhas[0][:4], ("Folhas registradas", 2, "Conferidas", 1))

    def test_c1_pv_terminal_raso_nao_identifica_lancamento(self):
        trecho = {"pv_mont": "PV1", "extensao": 40, "dn": 600, "area_ha": .5,
                  "cota_fundo_mont": 100, "cota_fundo_jus": 99.6,
                  "cota_terreno_mont": 102, "cota_terreno_jus": 100.6}
        for destino, posicao, esperado in (("PV2", {}, "VERIFICAR"), ("LANÇAMENTO", {}, "ALERTA"),
                                           ("LANÇAMENTO", {"fora_da_via": False}, "VERIFICAR")):
            with self.subTest(destino=destino, posicao=posicao):
                conf, _ = calc.conferir({"rede": [dict(trecho, pv_jus=destino, **posicao)]})
                item, = [i for s in conf["secoes"] for i in s["itens"] if i["texto"].startswith("Recobrimento estimado")]
                self.assertIn("0,34 m", item["texto"])
                self.assertEqual("na chegada ao lançamento" in item["texto"], destino == "LANÇAMENTO")
                self.assertEqual(item["status"], esperado)
                self.assertEqual(any("Recobrimento estimado" in p for p in conf["pendencias"]), esperado == "VERIFICAR")

    def test_c2_notacao_cientifica_preserva_a_mantissa(self):
        via = {"via": "Avenida sintética", "classe": "arterial pesado", "classe_comprovada": True,
               "cbr_subleito": 8}
        for valor in ("5,10E+06", "5.10e6", "5,10×10⁶", "5,10 x 10^6", 5100000):
            with self.subTest(valor=valor):
                conf, _ = calc.conferir({"pavimento": [dict(via, N=valor)]})
                secao = conf["secoes"][0]
                self.assertEqual(secao["tabela"][0]["N"], 5100000)
                item, = [i for i in secao["itens"] if i["ref"].endswith("item 2.2.4")]
                self.assertEqual(item["status"], "OK")
        for valor in ("1,1×10⁶", "1.1e6", "1,1 x 10^6"):
            with self.subTest(valor=valor):
                self.assertAlmostEqual(calc.num_n(valor), 1100000)


class DestinoPorNome(unittest.TestCase):
    def test_nomes_reais_de_destino(self):
        import sei_calculos
        for nome in ("R2-EL", "PV EL", "PVEL", "EL1", "PVBacia2"):
            self.assertTrue(sei_calculos.DESTINO_NOME.search(nome.upper()), nome)
        for nome in ("PV5", "PV-10", "CANAL", "CELULA"):
            self.assertFalse(sei_calculos.DESTINO_NOME.search(nome.upper()), nome)
