"""Regressões dos nove achados da 11ª revisão, com dados sintéticos."""
import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

import sei_calculos
from jasei import analise, cota_claude as cota, rotinas

BASE = Path(__file__).resolve().parents[1]


class Revisao11(unittest.TestCase):
    def texto(self, caminho):
        return (BASE / ".claude" / caminho).read_text(encoding="utf-8")

    def test_a1_ligacao_predial_preserva_campos_comuns(self):
        linha = next(l for l in self.texto("commands/conferir-calculos.md").splitlines()
                     if "Um processo só de ligação predial" in l)
        for trecho in ('seções de cálculo', '"processo"', '"pranchas"', '"lancamentos"'):
            self.assertIn(trecho, linha)

    def test_a2_recobrimento_fora_da_via_fica_a_criterio_do_analista(self):
        for arquivo in ("commands/redigir-documento.md", "roteiros/empreendimento_profunda.md"):
            with self.subTest(arquivo=arquivo):
                linha = next(l for l in self.texto(arquivo).splitlines()
                             if "recobrimento" in l and "1,00 m" in l)
                self.assertIn("ATENÇÃO", linha)
                self.assertIn("o analista decide se cobra", linha)
                self.assertIn("posição desconhecida", linha)
                self.assertNotIn("continua cobrado", linha)
                self.assertNotIn("CONTINUE cobrando", linha)

    def test_a3_biblioteca_autoriza_citar_nbr_local(self):
        regra = self.texto("regras/biblioteca_normas.md")
        self.assertIn("podem ser citadas", regra)
        self.assertIn("normas/biblioteca/", regra)
        self.assertIn("NBR 8890:2020", regra)
        self.assertIn("texto integral", regra)

    def test_b1_teto_inclui_consumo_local_e_previsao(self):
        agora = datetime(2026, 11, 23, 14)
        estado = {
            "inicio": "2026-11-23T12:00",
            "fim": "2026-11-23T17:00",
            "obs_janela": [100.0],
            "leituras_janela": [
                {"em": "2026-11-23T13:50", "fim": "2026-11-23T17:00", "pct": .69},
                {"em": "2026-11-23T13:59", "fim": "2026-11-23T18:00", "pct": .01},
            ],
            "uso": [["2026-11-23T13:55:00", 2.0, "analise"]],
        }
        with patch.object(cota, "ler_cota", return_value=estado), patch.object(cota, "pausa_semanal", return_value=None):
            self.assertFalse(cota.cota_permite(agora, regra_manha=False)[0])
            estado["uso"].clear()
            self.assertFalse(cota.cota_permite(agora, previsto=2.0, regra_manha=False)[0])
            self.assertTrue(cota.cota_permite(agora, regra_manha=False)[0])

    def test_b2_mescla_rele_analise_publicada_sob_a_trava(self):
        numero = "26.18.000000001-4"
        terminou = Event()
        pediu_trava = Event()
        with TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            arq = pasta / "analise.json"
            cache = pasta / "conferencia_calculos.json"
            arq.write_text(json.dumps({"profundidade": "completa", "pendencias": ["antiga"]}))
            cache.write_text(json.dumps({"pendencias": ["🧮 cálculo"]}))
            trava_original = rotinas.trava_processo

            def travar(numero):
                pediu_trava.set()
                return trava_original(numero)

            def mesclar():
                try:
                    analise.aplicar_calculos(numero)
                finally:
                    terminou.set()

            with patch.object(analise, "pasta_do_processo", return_value=pasta), \
                    patch.object(rotinas, "trava_processo", side_effect=travar):
                with trava_original(numero):
                    trabalhador = Thread(target=mesclar, daemon=True)
                    trabalhador.start()
                    aguardava_trava = pediu_trava.wait(2)
                    terminou_antes = terminou.wait(.2)
                    arq.write_text(json.dumps({"profundidade": "minuciosa", "pendencias": ["nova"]}))
                trabalhador.join(5)
                self.assertTrue(aguardava_trava)
                self.assertFalse(terminou_antes)
                self.assertFalse(trabalhador.is_alive())
                self.assertEqual(json.loads(arq.read_text())["pendencias"], ["nova"])
                with trava_original(numero):
                    analise.aplicar_calculos(numero, processo_travado=True)
                final = json.loads(arq.read_text())
                self.assertEqual(final["profundidade"], "minuciosa")
                self.assertEqual(final["pendencias"], ["nova", "🧮 cálculo"])

    def secao(self, dados):
        rel, _ = sei_calculos.conferir(dados)
        return rel["secoes"][0]

    def test_c1_hut_calcula_chuva_de_1440_min(self):
        hut = {"area_km2": 1, "tc_min": 20, "CN": 86, "T": 10, "estrutura": "bueiro",
               "metodo": "HUT", "duracao_min": 1440, "q_proj": 27.6}
        sec = self.secao({"hut": hut})
        linha = next((l for l in sec["tabela"] if l["Duração (min)"] == 1440), None)
        self.assertIsNotNone(linha)
        self.assertAlmostEqual(linha["Qmax (m³/s)"], 26.320, places=3)
        self.assertFalse(any(i["ref"] == "Vazão máxima" and i["status"] == "VERIFICAR" for i in sec["itens"]))
        hut["duracao_min"] = 100000
        item = next(i for i in self.secao({"hut": hut})["itens"] if i["ref"] == "Vazão máxima")
        self.assertEqual(item["status"], "ALERTA")
        self.assertIn("inconclusiva", item["texto"])

    def test_c2_reservatorio_sem_tr_adotado_usa_minimo_com_alerta(self):
        sec = self.secao({"reservatorio": {"area_ha": 20, "c_pos": 0.6, "tc_min": 15, "kc": 1.1}})
        item = next(i for i in sec["itens"] if i["ref"] == "Período de retorno")
        self.assertEqual(item["status"], "ALERTA")
        self.assertIn("mínimo de 20 anos", item["texto"])
        self.assertEqual(sec["tabela"][0]["T (anos)"], 20)

    def test_c4_tubo_simples_preserva_classe_declarada(self):
        trecho = {"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 40, "dn": 600, "material": "concreto",
                  "classe_tubo": "PS-2", "q_proj_ls": 100, "cota_fundo_mont": 100, "cota_fundo_jus": 99,
                  "cota_terreno_mont": 102, "cota_terreno_jus": 101, "fora_da_via": False}
        sec = self.secao({"rede": [trecho]})
        self.assertEqual(sec["tabela"][0]["Classe do projeto"], "PS-2")
        self.assertTrue(any("concreto simples" in i["texto"] for i in sec["itens"]))
        self.assertFalse(any(i["texto"].startswith("O projeto não informa a classe") for i in sec["itens"]))

    def test_c3_tabela_dissipador_distingue_vazao_pendente(self):
        dados = {"tipo": "bacia SAF", "v_ms": 4, "lamina_m": 0.2}
        linha = self.secao({"dissipadores": [dados]})["tabela"][0]
        self.assertNotIn("bacia SAF", linha["Tipos adequados"])
        self.assertIn("bacia SAF (vazão)", linha["Tipos condicionais"])
        dados["q_m3s"] = 10
        linha = self.secao({"dissipadores": [dados]})["tabela"][0]
        self.assertIn("bacia SAF", linha["Tipos adequados"])
        self.assertNotIn("bacia SAF", linha["Tipos condicionais"])
